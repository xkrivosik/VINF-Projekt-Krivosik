"""
KROK 1 – FÁZA 0: PRÍPRAVA WIKI DUMPU PRE DISTRIBUOVANÉ SPRACOVANIE (Spark).

Problém: MediaWiki dump je jeden obrovský .xml.bz2 súbor. BZ2 prúd nie je
v Hadoop/Spark splititeľný (nedá sa začať dekódovať z ľubovoľného bajtu), takže
by celý dump spracovával iba JEDEN Spark task = žiadna paralelizácia.

Riešenie: tento skript jedenkrát sekvenciálne prejde bz2 prúd (streamovo,
bez uloženia rozbaleného XML na disku) a rozreže ho po hraniciach stránok
</page> na malé gzipnuté shardy surového XML.

Výstup (napr. data/wiki/shards/):
    part-00000.xml.gz ... part-XXXXX.xml.gz   (surové XML, rezané po </page>)
    manifest.json                             (metadá: stránky, shary, ...)

Každý shard je samostatný súbor => Spark ich môže čítať paralelne
(jeden shard = jeden task). Rez prebieha VŽDY po kompletnej stránke,
žiadna stránka preto nevetší cez hranicu dvoch shardov.

RESUME: rez shardov je deterministickeň závislý len od bajtov dumpu (cieľová
veľkosť + hranice </page>). Pri opakovanom spustení (napr. po vypnutí PC) sa
dekompresia síce musí zopakovať od začiatku (bz2 nevie seek), ale už VYPÍSANÉ
shardy sa len overia podľa veľkosti a ZNOVA NEZAPÍŠU – ušetrí sa TL/K zápis.

Použitie:
    python wiki_ingest.py <dump.xml.bz2> <vystupny_adresar> [max_MB_na_shard]

Závislosti: iba štandardná knižnica (bz2, gzip, json, pathlib, time).
"""

import bz2
import gzip
import json
import os
import sys
import time
from pathlib import Path

PAGE_END = b"</page>"                # hranica, po ktorej rezeme; ako bajtová
                                     # sekvencia sa v escapovanom XML nedá
                                     # vymedziť inak než skutočne koncom stránky
CHUNK = 8 * 1024 * 1024              # veľkosť bloku pri čítaní z bz2
DEFAULT_SHARD_MB = 64                # cieľová veľkosť shardu (nesbaleného XML)


def iter_decompressed(path: Path):
    """Streamuje rozbalený XML po chunkoch (celý súbor sa nikdy nedrží v RAM)."""
    with bz2.open(path, "rb") as fh:
        while True:
            chunk = fh.read(CHUNK)
            if not chunk:
                return
            yield chunk


def ingest(dump_path: Path, out_dir: Path, shard_target: int) -> dict:
    """Rozreče bz2 dump na gzipnuté shary po hraniciach stránok. Vráti manifest."""
    out_dir.mkdir(parents=True, exist_ok=True)
    state = {"shards": 0, "pages": 0, "reused": 0}
    started = time.time()
    total_bytes = 0
    pending = bytearray()            # celé stránky + prípadný nedokončený chvost

    def emit(data: bytes) -> None:
        """Zapíše jeden shard (obsahuje len celé stránky); existujúci shard
        z predchádzajúceho behu sa preskočí (deterministický rez)."""
        target = out_dir / f"part-{state['shards']:05d}.xml.gz"
        if target.is_file() and abs(target.stat().st_size - _gzip_size(data)) <= 64:
            state["reused"] += 1     # zodpovedá predchádzajúcemu behu (tlacitka)
        else:
            tmp = target.with_suffix(".tmp")
            # GzipFile(filename="") => v hlavičke nie je FNAME, veľkosť
            # súboru je deterministická a porovnateľná s _gzip_size()
            with open(tmp, "wb") as raw, gzip.GzipFile(
                    filename="", mode="wb", fileobj=raw, compresslevel=1) as out:
                out.write(data)
            tmp.replace(target)
        state["shards"] += 1
        state["pages"] += data.count(PAGE_END)

    def progress():
        dt = time.time() - started
        mb = total_bytes / 1e6
        print(f"  ... {state['pages']:>8} stránok, {state['shards']:>5} shardov "
              f"({state['reused']} prevzatých), "
              f"{mb:>8.0f} MB rozbalené, {dt:>6.0f} s", flush=True)

    for chunk in iter_decompressed(dump_path):
        total_bytes += len(chunk)
        pending.extend(chunk)

        # Všetko po posledné </page> sú kompletné stránky; chvost bez
        # ukončenia je rozpracovaná stránka – necháme ju čakať v buffri.
        last = pending.rfind(PAGE_END)
        if last == -1:
            if len(pending) > 4 * shard_target:
                raise RuntimeError(
                    "v buffri nie je jediná hranica </page> – pokazeny dump?")
            continue
        boundary = last + len(PAGE_END)
        tail = bytes(pending[boundary:])        # nedokončená stránka (malá)

        # kompletné stránky [0, boundary) ukladáme do shardov po cieľovej
        # veľkosti, strihnutím znova na hranici stránky
        pos = 0
        while boundary - pos >= shard_target:
            cut = pending.rfind(PAGE_END, pos, pos + shard_target)
            if cut == -1:
                break                            # jedna stránka > cieľová veľkosť
            end = cut + len(PAGE_END)
            emit(bytes(pending[pos:end]))
            pos = end
            if state["shards"] % 25 == 0:
                progress()

        pending = bytearray(pending[pos:])       # zvyšok celých stránok
        pending.extend(tail)

    # záverečný flush: vypíšeme len celé stránky, nedokončený chvost zahodíme
    last = pending.rfind(PAGE_END)
    if last != -1:
        pending = pending[: last + len(PAGE_END)]
    if pending:
        emit(bytes(pending))

    manifest = {
        "source": dump_path.name,
        "source_size": dump_path.stat().st_size,
        "pages": state["pages"],
        "shards": state["shards"],
        "reused_from_previous_run": state["reused"],
        "decompressed_bytes": total_bytes,
        "shard_target_bytes": shard_target,
        "elapsed_sec": round(time.time() - started, 1),
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def _gzip_size(data: bytes) -> int:
    """Veľkosť gzip(level=1) výstupu bez zápisu na disk – slúži na kontrolu,
    či existujúci shard zodpovedá aktuálnemu behu (bez FNAME v hlavičke je
    veľkosť deterministická). Pri výraznej nezhode sa shard prepíše."""
    return len(gzip.compress(data, compresslevel=1))


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 1
    dump_path = Path(sys.argv[1])
    out_dir = Path(sys.argv[2])
    shard_mb = int(sys.argv[3]) if len(sys.argv) > 3 else DEFAULT_SHARD_MB
    if not dump_path.is_file():
        print(f"Chyba: dump neexistuje: {dump_path}")
        return 1

    exist = len(list(out_dir.glob("part-*.xml.gz")))
    print(f"Vstup : {dump_path}  ({dump_path.stat().st_size / 1e9:.2f} GB bz2)")
    print(f"Výstup: {out_dir}"
          + (f"  (resume: {exist} existujúcich shardov sa skontroluje)" if exist else ""))
    print(f"Cieľová veľkosť shardu: {shard_mb} MB")
    manifest = ingest(dump_path, out_dir, shard_mb * 1024 * 1024)
    print("\nHotovo:")
    for key, val in manifest.items():
        print(f"  {key}: {val}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
