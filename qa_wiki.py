"""
KROK 4 – most QA ⇥ Wikipedia: rozširuje odpovede z 1. odovzdania (qa.py)
o wiki abstrakt, titulok a IUCN status z Parquet výstupov z KROKU 3.

qa.py (1. odovzdanie) ostáva nedotknutý – qa_wiki.py iba importuje qa.py a pridáva
nový príkaz "wiki"; ostatné príkazy deleguje na qa.py.

Použitie:
    python qa_wiki.py wiki "Northern pike"          -> FishBase + wiki abstract
    python qa_wiki.py wiki "Esox lucius"
    python qa_wiki.py diet "Northern pike"          -> spracuje qa.py (pôvodné)
    python qa_wiki.py                               -> menu qa.py

Zdroj wiki údajov (poradie): data/wiki/enwiki_joined, data/wiki/joined_simple
"""

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_APP = _HERE

# qa.py/indexer.py počítajú s relatívnym "fish_data.csv" (+ TF-IDF index) => pracujeme z koreňa projektu
sys.path.insert(0, _APP)
os.chdir(_APP)
import qa                                                          # noqa: E402

WIKI_SOURCES = (
    os.path.join(_HERE, "data", "wiki", "enwiki_joined", "fish_wiki_joined"),
    os.path.join(_HERE, "data", "wiki", "joined_simple", "fish_wiki_joined"),
)

_BY_FISH = None          # fish id -> [wiki pár,...]
_SOURCE = None


def load_wiki():
    """Načíta fish_wiki_joined Parquet (pyarrow) a indexuje podľa fish id."""
    global _BY_FISH, _SOURCE
    if _BY_FISH is not None:
        return _BY_FISH

    import pyarrow.dataset as ds
    for src in WIKI_SOURCES:
        if os.path.isdir(src):
            tbl = ds.dataset(src, format="parquet").to_table(
                columns=["id", "join_stage", "title", "abstract",
                         "iucn_status", "link_count"])
            _SOURCE = src
            _BY_FISH = {}
            for rec in tbl.to_pylist():
                _BY_FISH.setdefault(rec["id"], []).append(rec)
            return _BY_FISH

    print("Pozor: nájdený žiadny fish_wiki_joined Parquet – spusti najprv")
    print("  python spark\\join_fish_wiki.py ...")
    _BY_FISH = {}
    return _BY_FISH


def wiki_url(title):
    return "https://en.wikipedia.org/wiki/" + title.replace(" ", "_")


def answer_wiki(query):
    """Rovnaká rezolúcia druhu ako qa.py, plus wiki abstrakt + IUCN porovnanie."""
    rows = qa.load_rows()
    row, how = qa.resolve_species(query, rows)
    if row is None:
        print(f"Species not recognized: {query!r} "
              f"(try 'Northern pike' or 'Esox lucius')")
        return

    wiki = load_wiki().get(row["id"], [])
    qa.answer_characteristics(row)          # odpoveď z 1. odovzdania

    print("=" * 74)
    if not wiki:
        print("WIKI: tohto druhu sa nepodarilo spojiť s Wikipedia článkom "
              "(pozri fish_wiki_unmatched).")
        return
    print(f"WIKI (zdroj joinu: {_SOURCE})")
    # najbohatší článok podľa počtu wikilinkov
    for rec in sorted(wiki, key=lambda r: -(r["link_count"] or 0))[:3]:
        print(f"  [{rec['join_stage']}] {rec['title']}  "
              f"(wikilinks: {rec['link_count']})")
        fb, wk = (row.get("iucn_code") or "").upper(), (rec["iucn_status"] or "")
        if fb and wk:
            flag = "SHODA" if fb == wk else f"NEZHLADA! FishBase={fb} vs wiki={wk}"
            print(f"    IUCN: FishBase {fb} vs wiki {wk} -> {flag}")
        abstract = (rec["abstract"] or "").strip()
        if abstract:
            print(f"    {qa.clip(abstract, 500)}")
        print(f"    {wiki_url(rec['title'])}")
    print()


def main(argv):
    if argv and argv[0].lower() == "wiki":
        text = " ".join(argv[1:]).strip()
        if not text:
            print('Usage: python qa_wiki.py wiki "Northern pike"')
            return
        answer_wiki(text)
        return
    qa.main(argv)                            # pôvodné správanie qa.py


if __name__ == "__main__":
    main(sys.argv[1:])
