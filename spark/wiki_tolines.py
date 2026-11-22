"""
KROK 0b – PRÍPRAVA shardov pre pure-Spark (JVM) extrakciu.

Prečo existuje: výstup KROKU 0 (part-*.xml.gz) má každú wiki stránku
roztiahnutú do VEĽA RIADKOV (wikitext obsahuje skutočné newlines). Spark
číta text PO RIADKOCH, takže "1 stránka = 1 riadok" sa v PySpark 4.3 získať
nedá – overené: možnosti wholetext aj separator sa v tomto buildi ignorujú
a SQL funkcia decompress/try_decompress neexistuje (detaily a merania v README).

Riešenie: pripravíme shards, kde JE JEDNA WIKI STRÁNKA JEDEN RIADOK.
Bežné spark.read.text() potom dá presne 1 row = 1 stránku a celá
extrakcia môže bežať ako SQL výrazy (regexy v JVM).

Táto fáza STRÁNKY NEPARSUJE – žiadne regexy na atribúty. Len prepíše
každý newline vnútri stránky na sentinel a stránky oddelí newline.
Dekóduje sa už v Sparku lacným translate().

Vstup:  <in_dir>/part-*.xml.gz         (z wiki_ingest.py)
Výstup: <out_dir>/part-NNNNN-lines.txt.gz  (1 riadok = 1 <page>…</page>)
        <out_dir>/_manifest.json       (podčiarkniková predpona, pretože
         Spark pri caches adresára preskakuje súbory na '_' – inak by sa
         manifest dostal do DataFrame ako riadok)

Rez je deterministický a resume-safe (hotové súbory preskočia),
rovnako ako wiki_ingest.py.

Použitie:
    python wiki_tolines.py <in_dir> <out_dir>
"""

import gzip
import json
import sys
import time
from pathlib import Path

NL = "\n"
SENTINEL = "\x01"          # XML nesmie obsahovať riadiace znaky -> bezpečný


def convert_one(src: Path, dst: Path) -> int:
    """Jeden gz shard -> riadkový formát. Vráti počet zapísaných stránok."""
    with gzip.open(src, "rt", encoding="utf-8", errors="replace") as fin:
        content = fin.read()

    # hranica stránky = </page>, presne to isté razítko ako v Spark extraktore
    lines = []
    for rec in content.split("</page>"):
        if "<title>" not in rec:
            continue                       # prázdny medziblok / koncový šum
        lines.append(rec.replace(NL, SENTINEL) + NL)

    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.parent / (dst.name + ".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=1) as fout:
        fout.writelines(lines)
    tmp.replace(dst)
    return len(lines)


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 1
    in_dir, out_dir = Path(sys.argv[1]), Path(sys.argv[2])
    shards = sorted(in_dir.glob("part-*.xml.gz"))
    if not shards:
        print(f"Chyba: v {in_dir} nie su part-*.xml.gz")
        return 1

    started, pages, reused = time.time(), 0, 0
    out_dir.mkdir(parents=True, exist_ok=True)
    for i, src in enumerate(shards):
        base = src.name.split(".")[0]                  # part-00000
        dst = out_dir / f"{base}-lines.txt.gz"
        if dst.is_file() and dst.stat().st_size > 0:
            reused += 1
            continue
        pages += convert_one(src, dst)
        if (i + 1) % 25 == 0 or i + 1 == len(shards):
            print(f"  {i + 1}/{len(shards)} shardov  ({time.time() - started:.0f} s)")

    # podtrznikova predpona: Spark pri caches directory listing preskace
    # subory zacinajuce na '_' alebo '.' -> manifest sa nedostane do DF
    (out_dir / "_manifest.json").write_text(json.dumps(
        {"shards": len(shards), "reused": reused,
         "pages_written_this_run": pages, "sentinel": "U+0001",
         "record_format": "1 line = 1 <page>...</page>"}, indent=2),
        encoding="utf-8")
    print(f"Hotovo: {len(shards)} shardov (prevzatych {reused}), "
          f"stranok v tomto behu {pages}, {time.time() - started:.0f} s -> {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
