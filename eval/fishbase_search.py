"""
KROK 6 – EVALUÁCIA: zber výsledkov z vyhľadávania priamo na doméne FishBase.

FishBase nemá fulltextové vyhľadávanie. Na úvodnej stránke (search.php) ponúka
iba formuláre podľa názvu: Common name, Genus + Species, Family, SpecCode.
Simulujeme bežného používateľa, ktorý napíše dopyt do vyhľadávacieho poľa:

  1. dopyt vyzerá ako vedecký názov ("Esox lucius", "Salmo salr")
       -> formulár Genus + Species   (ScientificNameSearchList.php)
  2. inak -> formulár Common name s predvoleným operátorom "is"
       -> ak nič nenájde, druhý pokus s operátorom "contains"
          (používateľ skúsi voľnejšie hľadanie – zvýhodnenie FishBase)

Výsledky (poradie FishBase ID z tabuľky výsledkov) sa uložia do
eval/results/fishbase_results.json, aby evaluácia bežala aj bez siete.

Spustenie (z koreňa projektu):
    python eval/fishbase_search.py            # stiahne len chýbajúce dopyty
    python eval/fishbase_search.py --force    # stiahne všetko znova
"""
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "eval"))
from queries import QUERIES  # noqa: E402

OUT = ROOT / "eval" / "results" / "fishbase_results.json"
BASE = "https://www.fishbase.se"
DELAY = 5            # s medzi požiadavkami (slušné správanie voči serveru)
TOP = 10
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) VIS-evaluation (school project)"
ID_RE = re.compile(r"SpeciesSummary\.php\?ID=(\d+)")
BINOMIAL_RE = re.compile(r"^[A-Z][a-z]+ [a-z]+$")


def _genera():
    """Rody z fish_data.csv – 'Northern pike' nie je vedecký názov."""
    import csv, io
    text = (ROOT / "fish_data.csv").read_bytes().decode("utf-8-sig")
    return {r["genus"] for r in csv.DictReader(io.StringIO(text), delimiter=";")}


GENERA = _genera()


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=60) as resp:
        html = resp.read().decode("utf-8", errors="replace")
    return html, (time.perf_counter() - t0) * 1000


def parse_ids(html):
    out = []
    for fid in ID_RE.findall(html):
        if fid not in out:
            out.append(fid)
    return out[:TOP]


def common_url(text, operator):
    return (f"{BASE}/ComNames/CommonNameSearchList.php?"
            + urllib.parse.urlencode({"CommonName": text,
                                      "crit1_operator": operator}))


def scientific_url(genus, species):
    return (f"{BASE}/Nomenclature/ScientificNameSearchList.php?"
            + urllib.parse.urlencode({"Genus": genus, "Species": species}))


def search(text):
    """Vráti dict s krokmi (url, operátor, počet) a výsledným poradím ID."""
    steps = []
    if BINOMIAL_RE.match(text) and text.split()[0] in GENERA:
        genus, species = text.split()
        plan = [("Genus + Species", scientific_url(genus, species))]
    else:
        plan = [("Common name: is", common_url(text, "EQUAL")),
                ("Common name: contains", common_url(text, "CONTAINS"))]
    ids, total_ms = [], 0.0
    for i, (label, url) in enumerate(plan):
        if i:
            time.sleep(DELAY)
        html, ms = fetch(url)
        total_ms += ms
        ids = parse_ids(html)
        steps.append({"form": label, "url": url, "hits": len(ids),
                      "ms": round(ms, 1)})
        if ids:
            break
    return {"steps": steps, "ids": ids, "ms": round(total_ms, 1)}


def main(argv):
    force = "--force" in argv
    data = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    data.setdefault("_meta", {})
    first = True
    for q in QUERIES:
        if q["qid"] in data and not force:
            continue
        if not first:
            time.sleep(DELAY)
        first = False
        res = search(q["text"])
        res["text"] = q["text"]
        data[q["qid"]] = res
        print(f"{q['qid']}  {q['text']:<34} -> {len(res['ids']):>2} hits "
              f"[{res['steps'][-1]['form']}]  {res['ms']:.0f} ms")
        OUT.parent.mkdir(parents=True, exist_ok=True)
        data["_meta"] = {"fetched": date.today().isoformat(), "site": BASE,
                         "top": TOP}
        OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1),
                       encoding="utf-8")
    print(f"uložené: {OUT}")


if __name__ == "__main__":
    main(sys.argv[1:])
