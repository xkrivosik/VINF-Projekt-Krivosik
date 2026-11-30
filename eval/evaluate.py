"""
KROK 6 – EVALUÁCIA výsledkov vyhľadávania.

Porovnáva 5 systémov nad rovnakou sadou dopytov (eval/queries.py):

  TF-IDF   – vlastný invertovaný index z 1. fázy (indexer.py, IDF classic, OR)
  Lucene   – Lucene 10 fulltext (BM25, DisjunctionMax s boostmi polí)
  QA app   – celá aplikácia qa_lucene.py: rozpoznanie zámeru (druh / región /
             veľkosť) + Lucene rezolúcia druhu (fuzzy) + fulltext ako fallback
  FishBase – vyhľadávanie priamo na crawlovanej doméne (eval/fishbase_search.py)
  Google   – výsledky z google.com zapísané do eval/google_results.txt

Metriky (top-10, binárna relevancia):
  P@5, P@10   – presnosť v prvých 5 / 10 výsledkoch
  RR          – 1 / pozícia prvého relevantného (MRR = priemer)
  S@1         – je prvý výsledok relevantný (known-item)
  nDCG@10     – normalizovaný DCG; ideálny zoznam = min(|R|, 10) relevantných

Výstup: textový report eval/EVALUATION.md + eval/results/eval_results.json

Spustenie (z koreňa projektu; vyžaduje oba indexy – pozri README):
    python eval/evaluate.py
"""
import csv
import io
import json
import math
import os
import re
import statistics
import sys
import time
import urllib.parse
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVAL = ROOT / "eval"
RES = EVAL / "results"
sys.path.insert(0, str(EVAL))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "lucene"))
os.chdir(ROOT)                       # qa.py / indexer.py majú CWD-relatívne cesty

from queries import QUERIES, KIND_LABEL, relevant_ids  # noqa: E402

TOP = 10
REPS = 5                             # opakovania pri meraní latencie (medián)
SYSTEMS = ["TF-IDF", "Lucene", "QA app", "FishBase", "Google"]


# ============================================================ dáta ==========
def load_rows():
    text = (ROOT / "fish_data.csv").read_bytes().decode("utf-8-sig")
    return [r for r in csv.DictReader(io.StringIO(text), delimiter=";")
            if r["status"] == "ok"]


def load_wiki_titles():
    """wiki title (normalizovaný) -> FishBase ID, pre mapovanie Google URL."""
    d = ROOT / "data" / "wiki" / "enwiki_joined" / "fish_wiki_joined"
    if not d.is_dir():
        return {}
    import pyarrow.dataset as ds
    out = {}
    for rec in ds.dataset(str(d), format="parquet").to_table(
            columns=["id", "title"]).to_pylist():
        if rec["title"]:
            out.setdefault(_norm_title(rec["title"]), rec["id"])
    return out


def _norm_title(t):
    return urllib.parse.unquote(t).replace("_", " ").strip().lower()


# ======================================================= naše systémy =======
class OurSystems:
    def __init__(self):
        import indexer
        import qa
        import qa_lucene
        self.indexer = indexer
        self.qa = qa
        self.qal = qa_lucene
        self.tfidf_idx = indexer.load_index(indexer.index_path())
        self.fs = qa_lucene.fs()
        qa.load_rows()
        # QA app = qa.py s Lucene vyhľadávaním (ako `python qa_lucene.py ask`)
        qa.tfidf_search = qa_lucene.lucene_search
        qa.answer_search = qa_lucene.lucene_answer_search

    def tfidf(self, text):
        res, _, _, _ = self.indexer.search(self.tfidf_idx, text,
                                           method="classic", top=TOP)
        return [self.tfidf_idx["docs"][d]["ref"].split(":", 1)[1]
                for _, d, _ in res]

    def lucene(self, text):
        return [h.id for h in self.fs.free_text(text, TOP)]

    def qa_app(self, text):
        """Rovnaké smerovanie ako qa.answer(), ale vráti poradie ID namiesto
        výpisu: druh -> 1 odpoveď, región/veľkosť -> zoznam, inak fulltext."""
        qa = self.qa
        rows = qa.load_rows()
        region, size_cm, size_mode, tokens = qa.parse_query(qa.norm(text))
        species = None
        if tokens:
            species, _ = self.qal._wrap_resolve(text)(" ".join(tokens), rows)
        if species:
            return [species["id"]], "druh"
        if region is not None and size_cm is not None:
            allowed = {id(r) for r, _ in qa.match_size(rows, size_cm, size_mode)}
            m = [r for r, _, _ in qa.match_region(rows, region)
                 if id(r) in allowed]
            return [r["id"] for r in m[:TOP]], "región+veľkosť"
        if region is not None:
            return [r["id"] for r, _, _ in qa.match_region(rows, region)[:TOP]], \
                f"región ({region['label']})"
        if size_cm is not None:
            return [r["id"] for r, _ in qa.match_size(rows, size_cm, size_mode)[:TOP]], \
                f"veľkosť {size_mode} {size_cm:g} cm"
        if not tokens:
            return [], "nerozpoznané"
        return [h.id for h in self.fs.free_text(text, TOP)], "fulltext"


def timed(fn, *args):
    ts, out = [], None
    for _ in range(REPS):
        t0 = time.perf_counter()
        out = fn(*args)
        ts.append((time.perf_counter() - t0) * 1000)
    return out, statistics.median(ts)


# ===================================================== externé systémy ======
def load_fishbase():
    p = RES / "fishbase_results.json"
    if not p.exists():
        return {}
    data = json.loads(p.read_text(encoding="utf-8"))
    return {k: v for k, v in data.items() if not k.startswith("_")}


FB_ID_RE = re.compile(r"(?:SpeciesSummary\.php\?(?:.*&)?id=|/summary/)(\d+)",
                      re.I)
FB_NAME_RE = re.compile(r"/summary/([A-Z][a-z]+)-([a-z]+)\.html")


def map_url(url, by_sci, wiki):
    """URL -> FishBase ID, ak ide o stránku konkrétneho druhu (FishBase/Wiki)."""
    m = FB_ID_RE.search(url)
    if m and "fishbase" in url:
        return m.group(1)
    m = FB_NAME_RE.search(url)
    if m and "fishbase" in url:
        return by_sci.get(f"{m.group(1)} {m.group(2)}".lower())
    if "wikipedia.org/wiki/" in url:
        title = _norm_title(url.split("/wiki/", 1)[1].split("#")[0])
        return wiki.get(title) or by_sci.get(title)
    return None


def load_google(by_sci, wiki, rel_sets):
    """Parsuje eval/google_results.txt.

    Formát:   ## q01 | Northern pike
              1 | https://en.wikipedia.org/wiki/Northern_pike | 1 | poznámka
    3. stĺpec = ručná relevancia (1/0). Ak chýba, URL stránky druhu na
    FishBase/Wikipédii sa vyhodnotí automaticky; ostatné ostanú neposúdené.
    """
    p = EVAL / "google_results.txt"
    if not p.exists():
        return {}
    out, cur = {}, None
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") and not line.startswith("##"):
            continue
        if line.startswith("##"):
            cur = line[2:].split("|")[0].strip()
            continue
        parts = [x.strip() for x in line.split("|")]
        if cur is None or len(parts) < 2 or not parts[1]:
            continue
        url = parts[1]
        rel = parts[2] if len(parts) > 2 else ""
        fid = map_url(url, by_sci, wiki)
        if rel in ("0", "1"):
            r, how = int(rel), "ručne"
        elif fid is not None:
            r, how = int(fid in rel_sets[cur]), "auto"
        else:
            r, how = 0, "neposúdené"
        out.setdefault(cur, []).append({"url": url, "rel": r, "how": how,
                                        "fid": fid})
    return {k: v[:TOP] for k, v in out.items() if v}


# ============================================================ metriky =======
def metrics(rels, n_relevant, kind):
    rels = (rels + [0] * TOP)[:TOP]
    p5 = sum(rels[:5]) / 5
    p10 = sum(rels) / TOP
    rr = next((1 / (i + 1) for i, r in enumerate(rels) if r), 0.0)
    dcg = sum(r / math.log2(i + 2) for i, r in enumerate(rels))
    ideal = min(n_relevant, TOP)
    idcg = sum(1 / math.log2(i + 2) for i in range(ideal))
    ndcg = min(dcg / idcg, 1.0) if idcg else 0.0
    return {"P@5": p5, "P@10": p10, "RR": rr, "S@1": float(rels[0]),
            "nDCG@10": ndcg}


# ============================================================= report =======
def fmt(v):
    return "—" if v is None else f"{v:.2f}"


def main():
    rows = load_rows()
    by_id = {r["id"]: r for r in rows}
    by_sci = {r["scientific_name"].lower(): r["id"] for r in rows}
    rel_sets = {q["qid"]: relevant_ids(q, rows) for q in QUERIES}

    print("Načítavam indexy (TF-IDF + Lucene) …")
    ours = OurSystems()
    wiki = load_wiki_titles()
    fishbase = load_fishbase()
    google = load_google(by_sci, wiki, rel_sets)

    def name(fid):
        r = by_id.get(fid)
        if not r:
            return f"#{fid}"
        return f"{r['scientific_name']} ({r['common_name'] or '-'})"

    results = {}
    for q in QUERIES:
        qid, text, R = q["qid"], q["text"], rel_sets[q["qid"]]
        n_rel = len(R)
        entry = {"text": text, "kind": q["kind"], "n_relevant": n_rel,
                 "heldout": bool(q.get("heldout")), "systems": {}}

        def add(sysname, ids, ms, note="", rels=None, extra=None):
            if rels is None:
                rels = [int(i in R) for i in ids]
            # Google: relevantných stránok na webe je "dosť" -> ideál 10
            nr = TOP if sysname == "Google" and q["kind"] == "topic" else n_rel
            m = metrics(rels, nr, q["kind"])
            entry["systems"][sysname] = {"ids": ids, "rels": rels[:TOP],
                                         "ms": ms, "note": note,
                                         "metrics": m, **(extra or {})}

        ids, ms = timed(ours.tfidf, text)
        add("TF-IDF", ids, ms)
        ids, ms = timed(ours.lucene, text)
        add("Lucene", ids, ms)
        (ids, route), ms = timed(ours.qa_app, text)
        add("QA app", ids, ms, note=route)
        if qid in fishbase:
            fb = fishbase[qid]
            add("FishBase", fb["ids"], fb["ms"], note=fb["steps"][-1]["form"])
        if qid in google:
            g = google[qid]
            add("Google", [x["fid"] or x["url"] for x in g], None,
                rels=[x["rel"] for x in g],
                extra={"urls": [x["url"] for x in g],
                       "how": [x["how"] for x in g]})
        results[qid] = entry
        line = "  ".join(f"{s}:{entry['systems'][s]['metrics']['P@10']:.1f}"
                         for s in SYSTEMS if s in entry["systems"])
        print(f"{qid} {text:<34} |R|={n_rel:<5} P@10  {line}")

    RES.mkdir(parents=True, exist_ok=True)
    (RES / "eval_results.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    write_report(results, name, google)
    print(f"\nreport:    {EVAL / 'EVALUATION.md'}")
    print(f"json:      {RES / 'eval_results.json'}")


def summary_tables(w, results, present, heldout, title):
    sel = [e for e in results.values() if e.get("heldout", False) == heldout]
    if not sel:
        return
    n_ki = sum(e["kind"] in ("known", "typo") for e in sel)
    n_tp = sum(e["kind"] == "topic" for e in sel)
    w(f"### {title}")
    w("")
    w(f"**Známy druh + preklepy ({n_ki} dopytov)** – nájde systém správny druh?")
    w("")
    w("| Systém | S@1 známy | S@1 preklep | MRR známy | MRR preklep | MRR spolu |")
    w("|---|---:|---:|---:|---:|---:|")
    for s in present:
        cells = [agg(results, k, s, m, heldout)[0] for k, m in (
            (("known",), "S@1"), (("typo",), "S@1"), (("known",), "RR"),
            (("typo",), "RR"), (("known", "typo"), "RR"))]
        w(f"| {s} | " + " | ".join(fmt(v) for v in cells) + " |")
    w("")
    w(f"**Tematické dopyty ({n_tp} dopytov)** – kvalita zoznamu")
    w("")
    w("| Systém | P@5 | P@10 | MRR | nDCG@10 |")
    w("|---|---:|---:|---:|---:|")
    for s in present:
        vals = [agg(results, ("topic",), s, m, heldout)[0]
                for m in ("P@5", "P@10", "RR", "nDCG@10")]
        w(f"| {s} | " + " | ".join(fmt(v) for v in vals) + " |")
    w("")


def baseline_section(w, results):
    """Porovnanie so stavom PRED úpravami, ktoré evaluácia vyvolala."""
    p = RES / "eval_results_baseline.json"
    if not p.exists():
        return
    base = json.loads(p.read_text(encoding="utf-8"))
    common = [q for q in base if q in results]
    w("### Vplyv úprav vyvolaných evaluáciou (hlavná sada, pred → po)")
    w("")
    w("Prvý beh evaluácie odhalil chyby v QA aplikácii a v Lucene "
      "fulltexte (sekcia 5). Stav pred úpravami je uložený v "
      "`eval/results/eval_results_baseline.json`.")
    w("")
    w("| Systém | S@1 známy+preklep | P@10 tematické | nDCG@10 tematické |")
    w("|---|---|---|---|")

    def mean(src, sysname, kinds, m):
        v = [src[q]["systems"][sysname]["metrics"][m] for q in common
             if src[q]["kind"] in kinds and sysname in src[q]["systems"]]
        return sum(v) / len(v) if v else None

    for sysname in ("TF-IDF", "Lucene", "QA app"):
        cells = []
        for kinds, m in ((("known", "typo"), "S@1"), (("topic",), "P@10"),
                         (("topic",), "nDCG@10")):
            a, b = mean(base, sysname, kinds, m), mean(results, sysname, kinds, m)
            cells.append(f"{fmt(a)} → {fmt(b)}")
        w(f"| {sysname} | " + " | ".join(cells) + " |")
    w("")


def agg(results, kinds, system, metric, heldout=False):
    vals = [e["systems"][system]["metrics"][metric]
            for e in results.values()
            if e["kind"] in kinds and system in e["systems"]
            and e.get("heldout", False) == heldout]
    return (sum(vals) / len(vals), len(vals)) if vals else (None, 0)


def write_report(results, name, google):
    L = []
    w = L.append
    present = [s for s in SYSTEMS
               if any(s in e["systems"] for e in results.values())]
    n_google = sum("Google" in e["systems"] for e in results.values())

    w("# Evaluácia vyhľadávania – FishBase + Wikipedia")
    w("")
    w(f"Vygenerované: {date.today().isoformat()} príkazom "
      "`python eval/evaluate.py`. Všetky výsledky sú v textovej podobe; "
      "strojovo čitateľné dáta sú v `eval/results/eval_results.json`.")
    w("")
    w("## 1. Metodika")
    w("")
    w(f"* **Sada dopytov:** {len(results)} anglických dopytov "
      "(`eval/queries.py`) v troch skupinách:")
    for k in ("known", "typo", "topic"):
        n = sum(e["kind"] == k for e in results.values())
        desc = {"known": "hľadá sa jeden konkrétny druh podľa bežného alebo "
                         "vedeckého názvu",
                "typo": "to isté, ale s preklepom",
                "topic": "tematická otázka, relevantných je veľa druhov"}[k]
        w(f"  * {KIND_LABEL[k]} ({n}×) – {desc}")
    w("* **Relevancia:** pri známom druhu je relevantný práve jeden FishBase "
      "záznam. Pri tematických dopytoch je relevantný každý druh, ktorý "
      "spĺňa kritérium nad štruktúrovanými poľami FishBase (tabuľka nižšie) – "
      "tzv. *silver standard*, ktorý nevyžaduje ručné značkovanie 13 764 druhov.")
    w("* **Systémy:**")
    w("  * **TF-IDF** – vlastný invertovaný index z 1. fázy "
      "(`indexer.py`, IDF classic, OR ranking)")
    w("  * **Lucene** – Lucene 10, BM25, DisjunctionMax s boostmi polí "
      "(`lucene_search.FishSearch.free_text`)")
    w("  * **QA app** – celá aplikácia `qa_lucene.py ask`: rozpozná zámer "
      "(druh / región / veľkosť), druh rezolvuje cez Lucene (term → fráza → "
      "fuzzy), región a veľkosť filtruje nad dátami, inak fulltext")
    w("  * **FishBase** – vyhľadávanie priamo na crawlovanej doméne "
      "fishbase.se (`eval/fishbase_search.py`): formulár *Common name* "
      "(operátor „is“, pri nule „contains“), pre vedecký názov formulár "
      "*Genus + Species*")
    w("  * **Google** – prvých 10 organických výsledkov google.com "
      "(`eval/google_results.txt`); relevancia stránky = stránka je o "
      "hľadanom druhu / odpovedá na tematickú otázku (obe časti dopytu); "
      "zber 30. 11. 2026 v Chrome (hl=en, gl=us, bez personalizácie), "
      "relevanciu posúdil ručne jeden hodnotiteľ podľa titulku a URL. "
      "Pri q20–q22 a h01–h08 je k dispozícii len 1. strana výsledkov "
      "(7–11 výsledkov), chýbajúce pozície sa rátajú ako nerelevantné")
    w(f"* **Metriky** (top-{TOP}, binárne): P@5, P@10, MRR, S@1 "
      "(prvý výsledok je správny), nDCG@10. Chýbajúce pozície (systém vrátil "
      "menej ako 10 výsledkov) sa rátajú ako nerelevantné.")
    w("")
    w("Relevančné kritériá tematických dopytov:")
    w("")
    w("| ID | Dopyt | Kritérium | Počet relevantných |")
    w("|---|---|---|---:|")
    for q in QUERIES:
        if q["kind"] == "topic":
            w(f"| {q['qid']} | {q['text']} | {q['rel_desc']} | "
              f"{results[q['qid']]['n_relevant']} |")
    w("")

    # ---- súhrn ------------------------------------------------------------
    w("## 2. Súhrnné výsledky")
    w("")
    summary_tables(w, results, present, heldout=False,
                   title="Hlavná sada (q01–q22)")
    summary_tables(w, results, present, heldout=True,
                   title="Kontrolná sada (h01–h08) – pridaná až po úpravách, "
                         "bez ďalšieho ladenia")
    if n_google < len(results):
        w(f"Pozn.: Google výsledky sú vyplnené pre {n_google} z "
          f"{len(results)} dopytov; priemery Google sú len z nich.")
        w("")
    baseline_section(w, results)

    w("### Latencia (medián, ms)")
    w("")
    w("| Systém | známy druh | preklep | tematický |")
    w("|---|---:|---:|---:|")
    for s in ("TF-IDF", "Lucene", "QA app", "FishBase"):
        cells = []
        for k in ("known", "typo", "topic"):
            v = [e["systems"][s]["ms"] for e in results.values()
                 if e["kind"] == k and s in e["systems"]
                 and e["systems"][s]["ms"] is not None]
            cells.append(f"{statistics.median(v):.1f}" if v else "—")
        w(f"| {s} | " + " | ".join(cells) + " |")
    w("")
    w("TF-IDF / Lucene / QA app bežia lokálne (medián z "
      f"{REPS} behov), FishBase je čas HTTP požiadavky vrátane siete "
      "(pri „contains“ súčet oboch pokusov).")
    w("")

    # ---- per query --------------------------------------------------------
    w("## 3. Výsledky po dopytoch")
    w("")
    w("Pri známom druhu je uvedená pozícia správneho druhu (— = nie je v "
      "top-10), pri tematickom dopyte P@10.")
    w("")
    w("| ID | Typ | Dopyt | " + " | ".join(present) + " |")
    w("|---|---|---|" + "---:|" * len(present))
    for qid, e in results.items():
        cells = []
        for s in present:
            se = e["systems"].get(s)
            if se is None:
                cells.append("n/a")
            elif e["kind"] == "topic":
                cells.append(f"{se['metrics']['P@10']:.1f}")
            else:
                pos = next((i + 1 for i, r in enumerate(se["rels"]) if r), None)
                cells.append(str(pos) if pos else "—")
        w(f"| {qid} | {KIND_LABEL[e['kind']]} | {e['text']} | "
          + " | ".join(cells) + " |")
    w("")

    # ---- top-5 výpisy ------------------------------------------------------
    w("## 4. Top-5 výsledkov každého systému")
    w("")
    w("Značka `[+]` = relevantný, `[-]` = nerelevantný.")
    w("")
    for qid, e in results.items():
        w(f"### {qid} – „{e['text']}“ ({KIND_LABEL[e['kind']]}, "
          f"relevantných: {e['n_relevant']})")
        w("")
        w("```")
        for s in present:
            se = e["systems"].get(s)
            if se is None:
                w(f"{s:<9} (nezozbierané)")
                continue
            head = f"{s:<9}"
            if se.get("note"):
                head += f" [{se['note']}]"
            w(head)
            if not se["ids"]:
                w("    (žiadne výsledky)")
            for i, fid in enumerate(se["ids"][:5]):
                mark = "+" if se["rels"][i] else "-"
                if s == "Google":
                    label = se["urls"][i]
                    if se["how"][i] == "neposúdené":
                        mark = "?"
                else:
                    label = name(fid)
                w(f"    {i + 1}. [{mark}] {label}")
        w("```")
        w("")

    # ---- závery -----------------------------------------------------------
    w("## 5. Zistenia")
    w("")
    for line in findings(results, present):
        w(f"* {line}")
    w("")
    (EVAL / "EVALUATION.md").write_text("\n".join(L) + "\n", encoding="utf-8")


def findings(results, present):
    """Zistenia. Čísla sa dopĺňajú z meraní; vysvetlenia odkazujú na
    konkrétne dopyty v sekcii 4, kde sa dajú overiť."""
    out = []

    def m(kinds, s, metric, heldout=False):
        return agg(results, kinds, s, metric, heldout)[0]

    def row(kinds, metric, heldout=False):
        return ", ".join(f"{s} {fmt(m(kinds, s, metric, heldout))}"
                         for s in present
                         if m(kinds, s, metric, heldout) is not None)

    out.append(
        "**Známy druh (S@1: " + row(("known",), "S@1") + ").** Lucene a QA app "
        "nájdu druh vždy na 1. mieste vďaka boostu polí s názvom (vedecký 12×, "
        "bežný 8×) a presnému kľúču `sci_exact`. TF-IDF nemá váhy polí, takže "
        "vyhrávajú krátke dokumenty, ktoré názov len spomínajú – pri "
        "„Northern pike“ (q01) je prvá *Esox reichertii (Amur pike)*. "
        "FishBase je pri presnom bežnom názve presné; pri „neon tetra“ (q07) "
        "dá prvý *Cardinal tetra*, lebo názov „neon tetra“ má v databáze viac "
        "druhov (v rôznych jazykoch/krajinách).")
    out.append(
        "**Preklepy (S@1: " + row(("typo",), "S@1") + ").** FishBase pri "
        "preklepe nevráti nič ani s operátorom „contains“. TF-IDF neznámy "
        "token zahodí. Lucene fulltext preklep neopravuje (fuzzy je len v "
        "rezolúcii druhu). QA app používa FuzzyQuery nad vedeckým aj bežným "
        "názvom a výsledok overí tolerantným porovnaním názvu "
        "(Damerau-Levenshtein ≤ 1–2), preto uspeje vo všetkých prípadoch "
        "vrátane kontrolnej sady (h03 „comon carp“, h04 „red lionfsh“).")
    if "FishBase" in present:
        topics = [e for e in results.values() if e["kind"] == "topic"
                  and "FishBase" in e["systems"]]
        zero = sum(not e["systems"]["FishBase"]["ids"] for e in topics)
        fb_ms = [e["systems"]["FishBase"]["ms"] for e in topics]
        out.append(
            f"**Doména FishBase.** Vyhľadávacie pole hľadá iba podľa názvu: "
            f"pri {zero} z {len(topics)} tematických dopytov nevrátilo nič "
            f"(jediný zásah, q13 „electric fish“, je druh s bežným názvom "
            f"„electric fish“). Na tematické otázky FishBase ponúka "
            f"samostatné formuláre (krajina, ekosystém, pokročilé "
            f"vyhľadávanie), nie fulltext. Odozva je pomalá – medián "
            f"{statistics.median(fb_ms) / 1000:.1f} s pri dvoch pokusoch "
            f"(„is“ + „contains“), náš index odpovedá v jednotkách ms.")
    out.append(
        "**Tematické dopyty – hlavná sada (P@10: " + row(("topic",), "P@10")
        + ").** QA app je najlepšia tam, kde rozpozná región alebo veľkosť "
        "(q16 Black Sea, q17 Danube, q19 > 3 m: P@10 = 1.0) a filtruje priamo "
        "nad poľami `distribution` / `max_length_cm`. Číselnú podmienku "
        "(q19) nevie vyriešiť žiadny fulltext. TF-IDF je prekvapivo silný, "
        "lebo jeho dokument je **celý riadok CSV** vrátane polí "
        "`threat_to_humans` (Venomous, ciguatera), `iucn_status` či "
        "`human_uses` – teda tých istých polí, z ktorých je odvodená "
        "relevancia (q14, q15, q21: P@10 0.9–1.0).")
    out.append(
        "**Tematické dopyty – kontrolná sada (P@10: "
        + row(("topic",), "P@10", True) + ").** Na dopytoch, na ktorých "
        "sa neladilo, je QA app slabšia ako TF-IDF. Príčiny: (1) h06 "
        "„cichlids of Lake Victoria“ – množné číslo skupiny „cichlids“ sa "
        "rezolvuje na druh s bežným názvom „Cichlid“; (2) ak sa rozpozná "
        "región, zvyšok dopytu („game fish“, h07) sa ignoruje a zoznam sa "
        "radí podľa veľkosti – P@10 0.7 je tam skôr náhoda (veľké "
        "stredomorské ryby bývajú športové); (3) h08 „endangered freshwater fish“ – boost "
        "bežného názvu (8×) uprednostní druhy s „freshwater“ v názve pred "
        "druhmi so statusom Endangered. Sú to známe obmedzenia "
        "pravidlovej analýzy dopytu; ich oprava by vyžadovala kombináciu "
        "regiónu a fulltextu v jednom Lucene BooleanQuery.")
    out.append(
        "**Úpravy vyvolané evaluáciou.** Prvý beh (baseline) ukázal, že QA "
        "app pri tematickom dopyte takmer vždy „našla“ jediný náhodný druh "
        "(„venomous fish“ → *Scorpaenopsis diabolus*, „fish living in the "
        "Black Sea“ → *Black sea shad*), „3 meters“ chápala ako 3 cm a "
        "„nothern pike“ rezolvovala na *Pomacentrus pikei*. Opravy: "
        "prísnejšie overenie názvu druhu (`qa_lucene.name_matches`), fuzzy aj "
        "nad bežným názvom, jednotky slovom (meters, feet, …), moria / rieky "
        "/ jazerá ako regióny, nové Lucene pole `traits` (threat_to_humans, "
        "IUCN, použitie, habitat, zóna), vynechanie slov „fish/species“ a "
        "zjednotenie množného čísla vo fulltexte.")
    out.append(
        "**Férovosť porovnania.** Relevancia tematických dopytov pochádza zo "
        "štruktúrovaných polí FishBase – QA app (región/veľkosť) a TF-IDF "
        "(celý riadok) ich využívajú priamo, takže sú zvýhodnené oproti "
        "čistému fulltextu nad opisnými textami. Google hodnotíme po "
        "stránkach (aj prehľadové články), jeho P@10 teda vyjadruje "
        "užitočnosť stránky, nie zhodu na úrovni druhu.")
    if "Google" in present:
        out.append(
            "**Google (S@1 známy+preklep: " + row(("known", "typo"), "S@1")
            + "; P@10 tematické: " + row(("topic",), "P@10") + ").** "
            "Pri známom druhu aj s preklepom je Google bezchybný – preklep "
            "(„nothern pike“, „Salmo salr“, „red lionfsh“) potichu opraví a "
            "vráti tie isté stránky ako pre správny názov. Pri tematických "
            "dopytoch je P@10 najvyššia, ale ide o iný typ výsledku: "
            "prehľadové články a zoznamy (Wikipedia „List of fishes of the "
            "Black Sea“, „10 most dangerous fish“), nie konkrétne druhy s "
            "údajmi. Pri regiónoch Google odkazuje priamo na zoznamy FishBase "
            "(RegionSpeciesList, FishEcoList) – FishBase tieto dáta má, len "
            "ich jeho vyhľadávacie pole nesprístupní. Google zlyháva na "
            "homonymách: „electric fish“ → nabíjačky ElectricFish (q13), "
            "„electric eel“ → výrobca nástrojov (q05), „Amazon“ → e-shop "
            "amazon.com (q21), „deep sea fish“ → sprievodca rybolovom (q20). "
            "Náš systém tieto chyby nerobí, lebo kolekcia obsahuje iba ryby. "
            "Na číselnú podmienku (q19 „> 3 m“) Google vracia články o "
            "najväčších rybách, QA app presný zoznam druhov ≥ 300 cm.")
        out.append(
            "**Celkové porovnanie.** Pre otázku „ktoré druhy spĺňajú X“ je "
            "náš systém (QA app) jediný, ktorý vráti priamo zoznam druhov "
            "s overiteľnými údajmi FishBase; Google vráti stránky, z ktorých "
            "si zoznam musí poskladať používateľ, a doména FishBase pri "
            "voľnom dopyte nevráti nič. Pri známom druhu sú QA app a Google "
            "rovnocenné (S@1 = 1.00), FishBase zlyháva na preklepoch.")
    return out


if __name__ == "__main__":
    main()
