"""
KROK 5 – build / info Lucene indexu nad FishBase + wiki join dátami.

Použitie:
    python lucene/lucene_index.py build [--csv fish_data.csv]
                                       [--wiki data/wiki/enwiki_joined/fish_wiki_joined]
                                       [--index data/lucene/fish_idx]
    python lucene/lucene_index.py info  [--index ...]
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lucene_core import DEFAULT_INDEX_DIR, FishLuceneIndex, ROOT


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("cmd", choices=["build", "info"])
    ap.add_argument("--csv", default=str(ROOT / "fish_data.csv"))
    ap.add_argument("--wiki",
                    default=str(ROOT / "data" / "wiki" / "enwiki_joined" /
                                "fish_wiki_joined"))
    ap.add_argument("--index", default=str(DEFAULT_INDEX_DIR))
    a = ap.parse_args()

    idx = FishLuceneIndex(a.index)
    if a.cmd == "build":
        t0 = time.time()
        n = idx.build(a.csv, a.wiki)
        size_mb = sum(p.stat().st_size for p in Path(a.index).glob("*")) / 1e6
        print(f"INDEX BUILT: {n} docs -> {a.index} "
              f"({size_mb:.1f} MB, {time.time()-t0:.1f}s)")
    else:
        t0 = time.time()
        s = idx.searcher()
        reader = s.getIndexReader()
        print(f"docs: {reader.maxDoc()} (reader open {time.time()-t0:.2f}s)")
        print("docCount according to field:")
        allf = FishLuceneIndex.TEXT_FIELDS + FishLuceneIndex.KEYWORD_FIELDS \
            + FishLuceneIndex.NUMERIC_FIELDS
        for fld in allf:
            print(f"   {fld:18s} {reader.getDocCount(fld)}")


if __name__ == "__main__":
    main()
