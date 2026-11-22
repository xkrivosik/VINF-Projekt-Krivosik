"""
Test: je join nad JVM extrakciou (wiki_extract_native.py) totozny s joinom
nad Python extrakciou (wiki_extract.py)?

Porovnavaju sa obe vystupove tabulky KROKU 3 ako MULTIMNOZINY celych
riadkov (nezhoda hocijedneho stlpca = nezhoda riadku). Tym sa dokazuje, ze
wiki_extract_native.py je drop-in nahradenie – join_fish_wiki.py sa
nemusel nijako menit.

Pouzitie:
    python test_native_join.py [joined_python] [joined_jvm]
kde predvolene
    joined_python = data/wiki/joined_simple   (nad vystupom wiki_extract.py)
    joined_jvm    = data/wiki/joined_native   (nad vystupom wiki_extract_native.py)
"""

import sys
from collections import Counter
from pathlib import Path

import pyarrow.dataset as ds

TABLES = ("fish_wiki_joined", "fish_wiki_unmatched")


def _safe(v, limit=110):
    """Windows konzola je cp1250 – tlačíme len ASCII-safe znaky."""
    return str(v)[:limit].encode("ascii", "backslashreplace").decode("ascii")


def multiset(path):
    """Cele riadky ako hashovateľná multiznacka (porovnava sa cely riadok)."""
    rows = ds.dataset(str(path), format="parquet").to_table().to_pylist()
    return Counter(repr(sorted(r.items())) for r in rows), rows


def main() -> int:
    a_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "data/wiki/joined_simple")
    b_dir = Path(sys.argv[2] if len(sys.argv) > 2 else "data/wiki/joined_native")
    for d in (a_dir, b_dir):
        if not d.is_dir():
            print(f"Chyba: {d} neexistuje")
            return 1

    total_diff = 0
    for name in TABLES:
        ca, rows_a = multiset(a_dir / name)
        cb, rows_b = multiset(b_dir / name)
        only_a = sum((ca - cb).values())
        only_b = sum((cb - ca).values())
        total_diff += only_a + only_b
        print(f"\n== {name} ==  python={len(rows_a)}  jvm={len(rows_b)}")
        print(f"  riadkov len v python: {only_a}   len v jvm: {only_b}")
        for probe in sorted((ca - cb))[:2]:
            print(f"    riadok, ktory je LEN v python: {_safe(probe)[:150]}")
        for probe in sorted((cb - ca))[:2]:
            print(f"    riadok, ktory je LEN v jvm:    {_safe(probe)[:150]}")

    print("\n" + ("ALL OK - join nad JVM extrakciou je totozny s Python variantou"
                  if total_diff == 0 else f"NEZHODY: {total_diff} riadkov"))
    return 0 if total_diff == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
