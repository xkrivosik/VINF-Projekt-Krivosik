"""
INDEXER: stavitel invertovaného indexu + TF-IDF ranking (IDF metódy).

Index sa stavia VÝHRADNE nad fish_data.csv (sem extractor scrapnuté dáta extrahuje).
Vyhľadávanie sa robí cez otázky v qa.py; tento modul poskytuje iba build,
porovnanie IDF metód a štatistiky.

Spustenie:
    python indexer.py build                     # postaví index z fish_data.csv
    python indexer.py build --limit 500         # len prvých N riadkov (na skúšku)
    python indexer.py compare salmon farming    # ROVNAKÝ dopyt pod VŠETKÝMI IDF metódami
    python indexer.py stats                     # štatistiky indexu + tabuľka IDF

Menu (cez scraper.py):
    python scraper.py                                # položka "3 - INDEXER"

--------------------------------------------------------------------------------------------
METÓDY VÝPOČTU IDF (výber cez --idf / parametre, predvolená je "classic")

    1) classic  – Saltonovo klasické IDF
                  idf(t) = ln( N / df(t) )
                  N = počet dokumentov, df = počet dokumentov s termom t.

    2) smooth   – hladké IDF (sklearn "smooth_idf"), nikdy neklesne pod 1
                  idf(t) = ln( (N + 1) / (df(t) + 1) ) + 1

    3) linear   – nelogaritmický (lineárny) pomer vzácnosti
                  idf(t) = N / df(t)
                  vzácne termy dostanú lineárne vyššiu váhu ako pri logaritme.
                  Pozn.: je agresívny – term s df = 1 dostane váhu N (13 764),
                  preto v praxi víťazia veľmi vzácne termy aj v slabších
                  dokumentoch; práve preto sa v praxi používa logaritmus.
                  Porovnanie oboch metód je zmysluplné (ukazuje, prečo).

Každá metóda mení váhu termu, a tým aj PORADIE (rank) výsledkov – preto `compare`
vypíše top-K pre každú metódu naraz a ukáže prekrytie top-10.

ZOBRAZOVANIE: ranking je typu OR (dokument môže obsahovať aj časť dopytu,
    skóre sa sčíta len cez obsiahnuté termy); zhoda sa ukazuje ako "n/m"
    (pri otázkach v qa.py je možné vyžadovať všetky termy cez --all).

ZAKÁZANÉ: probability IDF (poznámka v poznamky.txt: "probabillity IDF zakazane").
    Nepoužíva sa teda Robertsonova/Okapi/BM25 forma ln((N - df + 0.5)/(df + 0.5))
    ani jej odvodeniny (BM25+ a pod.) – všetky tri metódy vyššie sú čisto
    algebické/logaritmické, bez pravdepodobnostného odvodu.

SCORING (rank dokumentu d pre dopyt q):
    score(d, q) = Σ  idf(t) * tf(t, d) / ||d||
                  t ∈ q ∩ d
    tf(t, d)  = počet výskytov termu v dokumente
                (s --sublinear: 1 + ln(tf) – sublineárne zosilnenie TF)
    ||d||     = euklidovska norma TF vektora dokumentu = sqrt( Σ tf(t,d)² )
                (normácia dĺžky dokumentu, aby dlhé stránky nemali výhodu)

Závislosti: len knižnica štandardnej knižnice Pythona (csv, re, pickle, ...).
"""

import argparse
import csv
import math
import os
import pickle
import re
import sys
import time
import unicodedata
from array import array
from pathlib import Path


# =====================================================================
#  KONFIGURÁCIA
# =====================================================================

INDEX_DIR = "index_data"        # sem sa ukladá hotový index
INDEX_VERSION = 1

CSV_FILE = "fish_data.csv"      # jediný zdroj dokumentov (výstup extractora)

CSV_DELIMITER = ";"
PROGRESS_EVERY = 2000           # ako často vypisovať priebeh stavby indexu
TITLE_WIDTH = 58                # šírka stĺpca názvu vo výsledkoch
DEFAULT_TOP = 10

FISHBASE_URL = "https://fishbase.se/summary/"

# ID/atribúty, ktoré sa z CSV neindexujú (samé o sebe nie sú obsah)
CSV_SKIP_FIELDS = ("id", "status")

# ---- tokenizácia ----

# Štandardné anglické stopwords (bez doménových slov: fish, sea, ocean, water...)
STOPWORDS = frozenset("""
a about above after again against all am an and any are aren't as at be because
been before being below between both but by can cannot could couldn't did didn't
do does doesn't doing don't down during each few for from further had hadn't has
hasn't have haven't having he her here hers herself him himself his how i if in
into is isn't it its itself let's me more most mustn't my myself no nor not of
off on once only or other ought our ours ourselves out over own same shan't she
should shouldn't so some such than that the their theirs them themselves then
there these they this those through to too under until up very was wasn't we
were weren't what when where which while who whom why with won't would wouldn't
you your yours yourself yourselves also may might must shall will just even
etc ie eg eg. one two three
""".split())

TOKEN_RE = re.compile(r"[a-z0-9]+")
WS_RE = re.compile(r"\s+")


# =====================================================================
#  IDF METÓDY  (probability IDF je ZAKÁZANÝ - pozri poznamky.txt)
# =====================================================================

def idf_classic(n_docs, df):
    """idf = ln(N / df)  – Saltonovo klasické IDF."""
    return math.log(n_docs / df)


def idf_smooth(n_docs, df):
    """idf = ln((N + 1) / (df + 1)) + 1  – hladké IDF, vždy >= 1."""
    return math.log((n_docs + 1) / (df + 1)) + 1.0


def idf_linear(n_docs, df):
    """idf = N / df  – lineárny (nelogaritmický) pomer vzácnosti."""
    return n_docs / df


# názov metódy -> (vzorec pre človeka, funkcia)
IDF_METHODS = {
    "classic": ("ln(N / df)", idf_classic),
    "smooth": ("ln((N + 1) / (df + 1)) + 1", idf_smooth),
    "linear": ("N / df", idf_linear),
}

IDF_DEFAULT = "classic"

# Kvôli "probabillity IDF zakazane" tieto tvary VÝSLOVNE neposkytujeme:
FORBIDDEN_IDF = (
    "probability IDF (Robertson/Okapi): ln((N - df + 0.5) / (df + 0.5)), "
    "prípadne s +1 (BM25/BM25+ jadro) – ZAKÁZANÉ"
)


# =====================================================================
#  TEXT Z DOKUMENTOV
# =====================================================================

def clean_ws(text):
    return WS_RE.sub(" ", text).strip()


def strip_diacritics(text):
    """NFKD + odstránenie kombinujúcich znamienok (diakritika, kódové artefakty)."""
    text = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def tokenize(text):
    """Tokenizácia: fold diakritiky -> lowercase -> slová -> bez stopwords."""
    text = strip_diacritics(text).lower()
    return [t for t in TOKEN_RE.findall(text) if t not in STOPWORDS]


# =====================================================================
#  ZDROJ DOKUMENTOV  (jediný: fish_data.csv)
# =====================================================================

def iter_csv_documents(limit=None):
    path = Path(CSV_FILE)
    if not path.exists():
        print(f"Chýba {CSV_FILE}. Najprv spusti EXTRACTOR (python scraper.py extractor).")
        return

    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, delimiter=CSV_DELIMITER)

        for i, row in enumerate(reader):
            if limit is not None and i >= limit:
                return

            fish_id = (row.get("id") or "").strip()
            if not fish_id:
                continue

            # celý riadok okrem id/status = text dokumentu
            text = " ".join(
                (v or "") for k, v in row.items()
                if k not in CSV_SKIP_FIELDS and v
            )
            if not text.strip():
                continue

            name = (row.get("scientific_name") or "").strip()
            common = (row.get("common_name") or "").strip()
            title = f"{name} ({common})" if common else name or f"FishBase {fish_id}"

            yield {
                "ref": f"fishbase:{fish_id}",
                "title": title,
                "url": f"{FISHBASE_URL}{fish_id}",
                "text": text,
            }


def term_frequencies(tokens):
    tf = {}
    for t in tokens:
        tf[t] = tf.get(t, 0) + 1
    return tf


# =====================================================================
#  STAVBA INDEXU
# =====================================================================

def index_path():
    """Cesta k jedinému indexu (stavia sa výhradne nad fish_data.csv)."""
    return os.path.join(INDEX_DIR, "csv.pkl")


def build_index(out_path=None, limit=None, quiet=False):
    """
    Postaví invertovaný index nad fish_data.csv a uloží ho (pickle, atomicky).

    Štruktúra:
        postings[term] = (array docid, array tf)     # zoradené podľa docid
        docs[i]        = {ref, title, url, len, norm}
        N, avg_len, source, version, created, tokens, terms

    IDF sa NEPOČÍTA tu – počíta sa až pri vyhľadávaní, takže jeden index
    podporuje všetky IDF metódy naraz.
    """
    out_path = out_path or index_path()
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)

    started = time.time()
    postings = {}
    docs = []
    total_tokens = 0

    if not quiet:
        print(f"Staviam index z {CSV_FILE} "
              f"(IDF metódy sa počítajú až pri vyhľadávaní)...")

    def add_document(ref, title, url, tf, token_count):
        """Prilepí dokument do postings/doc tabuliek."""
        nonlocal total_tokens

        doc_id = len(docs)
        for term, count in tf.items():
            entry = postings.get(term)
            if entry is None:
                entry = (array("I"), array("H"))     # docidy, tf (max 65535)
                postings[term] = entry
            entry[0].append(doc_id)
            entry[1].append(min(count, 65535))

        norm = math.sqrt(sum(c * c for c in tf.values()))
        docs.append({
            "ref": ref,
            "title": clean_ws(title)[:300],
            "url": url,
            "len": token_count,
            "norm": norm or 1.0,
        })
        total_tokens += token_count

        if not quiet and len(docs) % PROGRESS_EVERY == 0:
            elapsed = time.time() - started
            print(f"  [{len(docs):>7} dok., {len(postings):>7} termov, {elapsed:5.1f}s] ...")

    # ---- CSV: jeden riadok = jeden dokument ----
    for doc in iter_csv_documents(limit):
        tokens = tokenize(doc["text"])
        if not tokens:
            continue
        add_document(doc["ref"], doc["title"], doc["url"],
                     term_frequencies(tokens), len(tokens))

    if not docs:
        print("Index zostal prázdny – skontroluj fish_data.csv.")
        return None

    index = {
        "version": INDEX_VERSION,
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source": "csv",
        "N": len(docs),
        "avg_len": total_tokens / len(docs),
        "tokens": total_tokens,
        "terms": len(postings),
        "docs": docs,
        "postings": postings,
    }

    _save_index(index, out_path)

    elapsed = time.time() - started
    size_mb = os.path.getsize(out_path) / 1024 / 1024

    if not quiet:
        print(f"\nHotovo: {len(docs)} dokumentov, {len(postings)} unikátnych termov, "
              f"{total_tokens} tokenov")
        print(f"Priemerná dĺžka dokumentu: {index['avg_len']:.0f} tokenov")
        print(f"Čas: {elapsed:.1f} s, veľkosť indexu: {size_mb:.1f} MB -> {out_path}")

    return index


def load_index(path):
    if not os.path.exists(path):
        available = []
        if os.path.isdir(INDEX_DIR):
            available = sorted(
                os.path.splitext(name)[0] for name in os.listdir(INDEX_DIR)
                if name.endswith(".pkl")
            )
        hint = (f" Postavené indexy: {', '.join(available)}." if available else
                " Najprv postav index: python indexer.py build")
        raise SystemExit(f"Index {path} neexistuje.{hint}")

    with open(path, "rb") as f:
        return pickle.load(f)


def _save_index(index, out_path):
    """Zapíše index atomicky (dočasný súbor + replace)."""
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    tmp = out_path + ".tmp"
    with open(tmp, "wb") as f:
        pickle.dump(index, f, protocol=pickle.HIGHEST_PROTOCOL)
    os.replace(tmp, out_path)
    return out_path


# =====================================================================
#  VYHĽADÁVANIE + RANKING
# =====================================================================

def parse_query(index, query):
    """
    Vráti (použité_terms, chýbajúce_terms).
    Použité_terms: zoznam (originál, term_v_indexe) bez duplicitného termu.
    Jednoduchá náhrada množného čísla: ak "sharks" nie je v indexe, skúsi "shark".
    """
    postings = index["postings"]
    used, missing, seen = [], [], set()

    for original in tokenize(query):
        term = None
        if original in postings:
            term = original
        elif original.endswith("es") and original[:-2] in postings:
            term = original[:-2]
        elif original.endswith("s") and original[:-1] in postings:
            term = original[:-1]

        if term is None:
            if original not in missing:
                missing.append(original)
            continue

        if term in seen:
            continue
        seen.add(term)
        used.append((original, term))

    return used, missing


def search(index, query, method=IDF_DEFAULT, top=DEFAULT_TOP,
           match_all=False, sublinear=False):
    """
    Vráti zoznam výsledkov [(score, doc_id, matched_terms)] zoradený zostupne
    podľa skóre (pri rovnosti podľa ref – stabilný, deterministický rank).
    """
    if method not in IDF_METHODS:
        raise SystemExit(f"Neznáma IDF metóda '{method}'. Možnosti: {', '.join(IDF_METHODS)}")

    idf_func = IDF_METHODS[method][1]
    n_docs = index["N"]
    postings = index["postings"]
    docs = index["docs"]

    used, missing = parse_query(index, query)
    if not used:
        return [], used, missing, {}

    scores = {}
    hits = {}
    idf_values = {}

    for original, term in used:
        docids, tfs = postings[term]
        df = len(docids)
        weight = idf_func(n_docs, df)
        idf_values[original] = (df, weight)

        for doc_id, tf in zip(docids, tfs):
            tf_weight = (1.0 + math.log(tf)) if sublinear else float(tf)
            scores[doc_id] = scores.get(doc_id, 0.0) + weight * tf_weight / docs[doc_id]["norm"]
            hits.setdefault(doc_id, []).append(original)

    if match_all:
        # AND: dokument musí obsahovať všetky termy dopytu
        required = len({t for _, t in used})
        results = [(s, d, hits[d]) for d, s in scores.items()
                   if len(set(hits[d])) == required]
    else:
        results = [(s, d, hits[d]) for d, s in scores.items()]

    results.sort(key=lambda item: (-item[0], docs[item[1]]["ref"]))

    return results[:top], used, missing, idf_values


def fmt_ref(ref):
    return ref.replace("fishbase:", "fish ").replace("linked:", "linked ")


def print_comparison(index, query, top, sublinear=False, match_all=False):
    """TOP-K pre každú IDF metódu naraz + prekrytie top-10 (aka ako sa mení rank)."""
    all_results = {}
    shared_terms = None
    missing = None

    print(f"\nDopyt: \"{clean_ws(query)}\"   N (dokumentov) = {index['N']}")
    print("Porovnanie metód IDF (ten istý dopyt, iná váha termov -> iné poradie):\n")

    for method in IDF_METHODS:
        results, used, miss, _ = search(
            index, query, method=method, top=top,
            match_all=match_all, sublinear=sublinear,
        )
        all_results[method] = results
        shared_terms = used
        missing = miss

    if shared_terms is None or not shared_terms:
        print("Žiadne použiteľné termy v dopyte.")
        return

    width = max(len(m) for m in IDF_METHODS)
    for method, results in all_results.items():
        formula = IDF_METHODS[method][0]
        print(f"  {method:<{width}}  idf = {formula}")
        if not results:
            print("      (bez výsledkov)")
        for rank, (score, doc_id, matched) in enumerate(results, 1):
            doc = index["docs"][doc_id]
            title = doc["title"][:TITLE_WIDTH - 6]
            print(f"      {rank:>2}. {score:>8.3f}  {len(matched)}/{len(shared_terms)}  {title}")
        print()

    # prekrytie top-10 medzi metódami (koľko dokumentov je na rovnakej pozícii v oboch zoznamoch)
    methods = list(all_results)
    print("Prekrytie top-10 medzi metódami (spoločné dokumenty / 10):")
    for i in range(len(methods)):
        for j in range(i + 1, len(methods)):
            a = [d for _, d, _ in all_results[methods[i]][:10]]
            b = [d for _, d, _ in all_results[methods[j]][:10]]
            common = len(set(a) & set(b))
            same_pos = sum(1 for x, y in zip(a, b) if x == y)
            print(f"  {methods[i]:<{width}} vs {methods[j]:<{width}}  "
                  f"spoločné: {common:>2}/10   na rovnakej pozícii: {same_pos}")

    if missing:
        print(f"\nBez zhody v indexe: {', '.join(missing)}")


def print_stats(index, method=IDF_DEFAULT):
    n_docs = index["N"]

    print(f"\nIndex: {index.get('source', '?')}   vytvorený: {index.get('created', '?')}")
    print(f"  dokumentov (N)      : {n_docs}")
    print(f"  unikátnych termov   : {index['terms']}")
    print(f"  tokenov celkom      : {index['tokens']}")
    print(f"  priem. dĺžka dok.   : {index['avg_len']:.1f} tokenov")
    print(f"  IDF metóda (vzorka) : {method} = {IDF_METHODS[method][0]}")

    top = sorted(index["postings"].items(), key=lambda kv: -len(kv[1][0]))[:20]
    print(f"\n  {'term':<20} {'df':>7} {'df/N':>7} " +
          " ".join(f"{m:>10}" for m in IDF_METHODS))

    for term, (docids, _) in top:
        df = len(docids)
        cells = " ".join(f"{IDF_METHODS[m][1](n_docs, df):>10.4f}" for m in IDF_METHODS)
        print(f"  {term:<20} {df:>7} {df / n_docs:>7.3f} {cells}")

    rare = [t for t, (d, _) in index["postings"].items() if len(d) == 1]
    print(f"\n  termov s df = 1 (unikátnych pre 1 dok.): {len(rare)}")
    print("  Všetky tri IDF metódy sú neurčité pre df = 0 (term sa v indexe nevyskytuje).")


# =====================================================================
#  CLI
# =====================================================================

def build_parser():
    parser = argparse.ArgumentParser(
        prog="indexer.py",
        description="Inverzný index nad fish_data.csv + porovnanie IDF metód "
                    "(classic / smooth / linear; probability IDF je zakázaný). "
                    'Vyhľadávanie: python qa.py "<otázka po anglicky>".',
    )
    sub = parser.add_subparsers(dest="command")

    p_build = sub.add_parser("build", help="postaví invertovaný index z fish_data.csv")
    p_build.add_argument("--out", default=None, help="cesta pre výstupný index")
    p_build.add_argument("--limit", type=int, default=None,
                         help="indexovať len prvých N riadkov CSV (na skúšku)")

    p_cmp = sub.add_parser("compare", help="ten istý dopyt pod VŠETKÝMI IDF metódami")
    p_cmp.add_argument("query", nargs="+", help="dopyt (anglicky)")
    p_cmp.add_argument("--top", type=int, default=8)
    p_cmp.add_argument("--all", action="store_true", dest="match_all",
                       help="iba dokumenty obsahujúce VŠETKY termy dopytu (AND)")
    p_cmp.add_argument("--sublinear", action="store_true",
                       help="sublineárne TF: 1 + ln(tf) namiesto tf")
    p_cmp.add_argument("--index", default=None, help="cesta k indexu")

    p_stats = sub.add_parser("stats", help="štatistiky indexu + tabuľka IDF metód")
    p_stats.add_argument("--idf", choices=list(IDF_METHODS), default=IDF_DEFAULT,
                         help="metóda, ktorej IDF sa zobrazí v hlavičke")
    p_stats.add_argument("--index", default=None, help="cesta k indexu")

    return parser


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    parser = build_parser()
    args = parser.parse_args(argv)

    if not args.command:
        parser.print_help()
        print("\nIDF metódy: " + ", ".join(
            f"{name} = {formula}" for name, (formula, _) in IDF_METHODS.items()
        ))
        print(f"Zakázané: {FORBIDDEN_IDF}")
        return

    if args.command == "build":
        build_index(out_path=args.out, limit=args.limit)
        return

    index = load_index(args.index or index_path())

    if args.command == "compare":
        print_comparison(index, " ".join(args.query), top=args.top,
                         sublinear=args.sublinear, match_all=args.match_all)

    elif args.command == "stats":
        print_stats(index, method=args.idf)


# =====================================================================
#  MENU (volané zo scraper.py, položka 3 - INDEXER)
# =====================================================================

def cli_menu():
    while True:
        built = os.path.exists(index_path())

        print()
        print("=" * 52)
        print("                 INDEXER  (TF-IDF)")
        print("=" * 52)
        print(f"  index : {index_path()}" + (" (postavený)" if built else " (neexistuje)"))
        print(f"  zdroj : {CSV_FILE}")
        print("  1 - postaviť index (build)")
        print("  2 - porovnať IDF metódy (rank vedľa seba)")
        print("  3 - štatistiky indexu")
        print("  0 - späť do menu")
        print("=" * 52)
        print("  (vyhľadávanie = položka 4 / python qa.py '<otázka po anglicky>')")

        try:
            choice = input("Vyber (0-3): ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return

        try:
            if choice in ("0", "q", "back"):
                return

            elif choice in ("1", "build", "b"):
                limit = None
                extra = input("Limit počtu riadkov CSV (Enter = bez limitu): ").strip()
                if extra:
                    limit = int(extra)
                build_index(limit=limit)

            elif choice in ("2", "compare", "c", "idf"):
                if not built:
                    print("Najprv postav index (voľba 1).")
                    continue
                query = input("Dopyt (anglicky): ").strip()
                if not query:
                    continue
                top_str = input("Počet výsledkov na metódu [8]: ").strip()
                top = int(top_str) if top_str else 8
                print_comparison(load_index(index_path()), query, top=top)

            elif choice in ("3", "stats", "st"):
                if not built:
                    print("Najprv postav index (voľba 1).")
                    continue
                print_stats(load_index(index_path()))

            else:
                print("Neplatná voľba.")

        except KeyboardInterrupt:
            print("\nPrerušené.")
        except SystemExit as e:
            print(e)


if __name__ == "__main__":
    main()
