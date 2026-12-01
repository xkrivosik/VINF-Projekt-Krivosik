"""
KROK 5 – aplikácia s LUCENE indexom (náhrada TF-IDF vyhľadávania z 1. fázy).

Ako to zapadá do aplikácie:
  * Pôvodné `qa.py` (1. odovzdanie) zostáva nedotknuté. Tento most
      - naimportí qa.py (načíta riadky, regulárne extraktory, odpovede),
      - VYMENÍ v ňom funkciu `tfidf_search` za Lucene verziu (rovnaký rozhranie
        výstupu), takže VŠETKY príkazy z 1. fázy (diet/chars/name/lives/
        region/size/ask) automaticky používajú na rezolúciu druhu a plnotextové
        hľadanie Lucene (BM25 + boosty + fuzzy),
      - pridáva nové príkazy, ktoré TF-IDF index nevedel:
          search  – voľný text (BM25 DisjunctionMax s boostmi poľí)
          species – rezolúcia druhu incl. PREKLEPOV (FuzzyQuery)
          range   – numerický Range dopyt (veľkosť/hĺbka/teplota)
          fuzzy   – FuzzyQuery (Levenshtein) nad konkrétnym poľom
          bool    – BooleanQuery MUST/MUST_NOT nad keyword poľami
          top     – sort cez DocValues ("N najväčších", s filtrami)

Spustenie (z koreňa projektu):
    python qa_lucene.py search "pike river Europe"
    python qa_lucene.py species "Esox luciis"          # preklep -> Esox lucius
    python qa_lucene.py range max_length_cm 100 500
    python qa_lucene.py fuzzy scientific_name saimo
    python qa_lucene.py bool iucn_code=VU family=salmonidae
    python qa_lucene.py top max_length_cm --filter family=Salmonidae
    python qa_lucene.py ask "what fish live in the Black Sea"
    python qa_lucene.py chars "Northern pike"          # odpovede z 1. fázy
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP_DIR = ROOT
sys.path.insert(0, str(APP_DIR))     # qa.py/indexer.py (počítajú CWD)
sys.path.insert(0, str(ROOT / "lucene"))

import os
os.chdir(APP_DIR)                     # qa.py/indexer.py používajú CWD-relatívne cesty

import qa                              # noqa: E402  (pôvodná aplikácia)
from lucene_search import FishSearch   # noqa: E402

FS = None                             # lazy, kvôli naštartovaniu JVM
import re as _re
_WORD_RE = _re.compile(r"[a-z0-9]+")


def fs():
    global FS
    if FS is None:
        FS = FishSearch(csv_path=str(ROOT / "fish_data.csv"))
    return FS


# ------------------------------------------------ Lucene verzia vyhľadávania --
def lucene_search(text, top=5):
    """Drop-in náhrada qa.tfidf_search – rovnaký formát návratovej hodnoty:
    ([(score, row, matched_terms, ref)], použité_termy, chýbajúce_termy)."""
    rows = qa.load_rows()
    toks = qa.species_tokens(qa.norm(text))
    hits = fs().free_text(text, top)
    out = []
    for h in hits:
        hay = (h.sci + " " + h.common + " " +
               h.row.get("distribution", "") + " " +
               h.row.get("biology", "") + " " +
               h.row.get("description", "") + " " +
               h.row.get("etymology", "") + " " +
               h.row.get("title_tags", "") + " " +
               h.abstract + " " + h.wiki_title).lower()
        hay_words = set(_WORD_RE.findall(hay))
        matched = [t for t in toks if t in hay_words]
        row = qa._BY_ID.get(h.id)
        if row is not None:
            out.append((h.score, row, matched, f"lucene:{h.id}"))
    return out, toks, []


def lucene_answer_search(query, top):
    """Náhrada qa.answer_search – igualné zobrazenie, ale s Lucene BM25
    a krátkym úryvkom z wiki abstraktu (ak je druh spojený s Wikipédiou)."""
    print("INTENT: full-text search (Lucene BM25, field-boosted dismax)")
    results, used, missing = lucene_search(query, top=top)
    if not results:
        print("No results.")
        return
    print(f"Most relevant documents (BM25, top {len(results)}):\n")
    for rank, (score, row, matched, ref) in enumerate(results, 1):
        name = f"{row['scientific_name']} ({row['common_name']})"
        print(f"  {rank:>2}. {score:>7.3f}  {len(matched)}/{len(used)}  {name}")
        abs_ = _abs_for(row.get("id"))
        if abs_:
            print(f"      wiki: {abs_[:110]}...")


def _load_abstracts():
    """id -> wiki abstract (z join Parquetu) pre zobrazenie pri full-texte."""
    import pyarrow.dataset as ds
    d = ROOT / "data" / "wiki" / "enwiki_joined" / "fish_wiki_joined"
    out = {}
    if d.is_dir():
        for rec in ds.dataset(str(d), format="parquet").to_table(
                columns=["id", "abstract"]).to_pylist():
            if rec["abstract"] and rec["id"] not in out:
                out[rec["id"]] = rec["abstract"]
    return out


_ABSTRACTS = {}


def _abs_for(fish_id):
    global _ABSTRACTS
    if not _ABSTRACTS:
        _ABSTRACTS = _load_abstracts()
    return _ABSTRACTS.get(fish_id)


def lucene_species_resolution(text):
    """Rezolúcia druhu cez Lucene: presný kľúč -> fráza -> fuzzy (preklepy).
    Vráti (row, how) v tvare ako qa.resolve_species."""
    qa.load_rows()
    hits, how = fs().species(text, n=10)
    if how == "exact":
        row = qa._BY_ID.get(hits[0].id)
        return (row, "lucene exact") if row else (None, None)
    # pri "ranked" akceptuj prvý kandidát, ktorého NÁZOV dopytu zodpovedá
    # (KROK 6: predtým stačil jeden spoločný token -> "nothern pike" dalo
    #  Pomacentrus pikei, "venomous fish" náhodný druh)
    toks = qa.species_tokens(qa.norm(text))
    for h in hits:
        row = qa._BY_ID.get(h.id)
        if row is not None and name_matches(row, toks):
            return row, f"lucene {how}"
    return None, None


def _edit_distance(a, b):
    """Damerau-Levenshtein (OSA) – transpozícia 'shrak'/'shark' = 1 krok."""
    d = [[i + j if i * j == 0 else 0 for j in range(len(b) + 1)]
         for i in range(len(a) + 1)]
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            cost = a[i - 1] != b[j - 1]
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + cost)
            if (i > 1 and j > 1 and a[i - 1] == b[j - 2]
                    and a[i - 2] == b[j - 1]):
                d[i][j] = min(d[i][j], d[i - 2][j - 2] + 1)
    return d[-1][-1]


def _tok_match(q, n):
    if q == n:
        return True
    allowed = 0 if len(q) < 4 else (1 if len(q) < 8 else 2)
    return allowed > 0 and abs(len(q) - len(n)) <= allowed \
        and _edit_distance(q, n) <= allowed


def name_matches(row, toks):
    """Zodpovedá dopyt názvu druhu? (tolerancia preklepov)

    Každý token dopytu musí byť v názve (bežnom alebo vedeckom) a zároveň
    musí sedieť hlavné slovo názvu – pri bežnom názve posledné slovo
    ("pike" v "Northern pike"), pri vedeckom rod. Tak "pike" -> Northern
    pike prejde, ale "black sea" -> "Black sea shad" alebo "deep" ->
    "Deep-sea smelt" nie."""
    if not toks:
        return False
    for field, head_idx in (("common_name", -1), ("scientific_name", 0)):
        name = qa.WORD_RE.findall(qa.norm(row.get(field)))
        if not name:
            continue
        if not all(any(_tok_match(t, n) for n in name) for t in toks):
            continue
        if any(_tok_match(t, name[head_idx]) for t in toks):
            return True
    return False


# ------------------------------------------------------------- príkazy ------

def cmd_search(text, top=8):
    print(f"\nLUCENE free-text (BM25, dismax+boosty): \"{text}\"")
    for h in fs().free_text(text, top):
        w = f"  [wiki: {h.wiki_title}]" if h.wiki_title else ""
        print(f"   {h}{w}")


def cmd_species(text):
    qa.load_rows()
    hits, how = fs().species(text, n=5)
    print(f"\nLUCENE species resolution \"{text}\" ({how}):")
    for i, h in enumerate(hits, 1):
        print(f"   {i}. {h}")
    if hits:
        row = qa._BY_ID.get(hits[0].id)
        if row:
            print()
            qa.answer_characteristics(row)


def cmd_range(field, lo, hi, top=10):
    print(f"\nLUCENE RangeQuery {field}:[{lo} TO {hi}]:")
    for h in fs().numeric_range(field, float(lo), float(hi), top):
        print(f"   {h}   {field}={h.row.get(field, '')}")


def cmd_fuzzy(field, token, top=10):
    print(f"\nLUCENE FuzzyQuery {field}:{token}~ (Levenshtein<=2):")
    for h in fs().fuzzy(field, token, 2, top):
        print(f"   {h}")


def cmd_bool(pairs, top=10):
    must = []
    for p in pairs:
        if "=" not in p:
            print(f"(preskočené '{p}', čakám field=hodnota)")
            continue
        k, v = p.split("=", 1)
        must.append((k, v))
    print(f"\nLUCENE BooleanQuery MUST " +
          " AND ".join(f"{k}:{v}" for k, v in must) + ":")
    for h in fs().filtered(must=must, n=top):
        print(f"   {h}   iucn={h.row.get('iucn_code', '')}")


def cmd_top(field, filters, top=10):
    f = {"must": [], "ranges": []}
    for p in filters:
        if "=" in p:
            k, v = p.split("=", 1)
            f["must"].append((k, v))
    print(f"\nLUCENE sort {field} DESC " +
          (f"filter {filters}" if filters else "") + ":")
    for h in fs().top_sorted(field, n=top, filters=f):
        print(f"   {h.sci} ({h.common})   {field}={h.row.get(field, '')}")


USAGE = """\
qa_lucene.py – aplikácia nad Lucene indexom (FishBase + wiki join dáta)

  search "<text>"              voľný text: BM25 s boostmi poľí (Boolean OR)
  species "<meno>"             rezolúcia druhu, znesie aj preklep
  range <pole> <lo> <hi>       numerický RangeQuery (max_length_cm, temp_*, depth_*)
  fuzzy <pole> <slovo>         FuzzyQuery (Levenshtein do 2)
  bool k=v [k=v ...]           BooleanQuery MUST (iucn_code=, family=, uses_gamefish=)
  top <pole> [--filter k=v]    sort cez DocValues, N najväčších
  ask "<otázka>"               plná QA z 1. fázy, ale vyhľadávanie beží v Lucene
  diet|chars|name|lives|region|size ...   odpovede z 1. fázy (s Lucene rezolúciou)

  --limit N                    koľko rýb ukázať v zozname (default 15)
  --top N                      koľko BM25 výsledkov pri fulltexte (default 5)
"""


def _pop_int_opt(argv, name, default):
    """Vytiahne z argv prepínač `--name N` (alebo `--name=N`) a vráti (hodnota, zvyšok)."""
    value, out, i = default, [], 0
    while i < len(argv):
        a = argv[i]
        if a == name and i + 1 < len(argv):
            value = int(argv[i + 1])
            i += 2
            continue
        if a.startswith(name + "="):
            value = int(a.split("=", 1)[1])
        else:
            out.append(a)
        i += 1
    return value, out


def main(argv):
    limit, argv = _pop_int_opt(list(argv), "--limit", qa.DEFAULT_LIST_LIMIT)
    top, argv = _pop_int_opt(argv, "--top", None)   # None = default príkazu
    if not argv:
        print(USAGE)
        return
    cmd, rest = argv[0], argv[1:]
    text = " ".join(rest)

    if cmd == "search":
        cmd_search(text, top=top or 8)
    elif cmd == "species":
        cmd_species(text)
    elif cmd == "range" and len(rest) >= 3:
        cmd_range(rest[0], rest[1], rest[2], top=int(rest[3]) if len(rest) > 3 else 10)
    elif cmd == "fuzzy" and len(rest) >= 2:
        cmd_fuzzy(rest[0], rest[1], top=int(rest[2]) if len(rest) > 2 else 10)
    elif cmd == "bool":
        cmd_bool(rest)
    elif cmd == "top":
        filters = [a for a in rest[1:] if "=" in a]
        cmd_top(rest[0], filters)
    elif cmd in ("diet", "chars", "name", "lives", "region", "size", "ask"):
        # zapnij Lucene do qa.py a nechaj ju odpovedať ako v 1. fáze
        qa.tfidf_search = lucene_search
        qa.answer_search = lucene_answer_search
        qa.resolve_species = _wrap_resolve(text)
        if cmd == "ask":
            qa.answer(text, limit=limit, top=top or 5)
        else:
            qa.run_cli_command(cmd, text, limit, top or 5)
    else:
        # voľná otázka bez príkazu
        qa.tfidf_search = lucene_search
        qa.answer_search = lucene_answer_search
        qa.resolve_species = _wrap_resolve(" ".join(argv))
        qa.answer(" ".join(argv), limit=limit, top=top or 5)


_ORIG_RESOLVE = qa.resolve_species


def _wrap_resolve(text):
    """resolve_species s Lucene: skúsi Lucene rezolúciu, pri neúspechu
    pôvodná logika z 1. fázy (region/size príkazy fungujú ďalej)."""
    def resolve(t, rows):
        row, how = lucene_species_resolution(t)
        if row is not None:
            return row, how
        row, how = _ORIG_RESOLVE(t, rows)
        if how == "TF-IDF match in text":
            # 3. krok (zhoda kdekoľvek v texte) prijmi len vtedy, ak sedí aj
            # názov – inak je dopyt tematický a ide do fulltextu (KROK 6)
            if not name_matches(row, qa.species_tokens(qa.norm(t))):
                return None, None
            how = "Lucene BM25 match in text"   # 3. krok ide po Lucene
        return row, how
    return resolve


if __name__ == "__main__":
    main(sys.argv[1:])
