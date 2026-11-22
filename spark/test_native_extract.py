"""
Test: wiki_extract_native.py (regexy v JVM) vs. wiki_extract.py (regexy v Pythone).

Porovná dve Parquet tabulky POSTA VER POSTU a vypíše, kde sa nezhodujú.
Ciel: dokázať, že presun regexov do Spark SQL mení SPIESOBAK výpočtu,
NIE výsledok.

Použitie:
    python test_native_extract.py [python_out] [native_out]
kde predvolene
    python_out = data/wiki/out           (wiki_extract.py)
    native_out = data/wiki/out_native    (wiki_extract_native.py)
"""

import sys
from pathlib import Path

import pyarrow.dataset as ds

MAIN_COLS = ["page_id", "title", "text_len", "abstract",
             "iucn_status", "categories", "link_count"]
RAW_COLS = ["page_id", "ns", "title", "is_redirect",
            "redirect_target", "text_len"]


def load(d, name, cols=None):
    t = ds.dataset(str(Path(d) / name), format="parquet").to_table(
        columns=cols)
    return t.to_pylist()


def index_by_id(rows):
    return {r["page_id"]: r for r in rows}


def compare(name, cols, ref, new):
    """Vráti (celkom, zhodnych, zoznam (stĺpec, page_id, ref_hodnota, new_hodnota))."""
    ref_i, new_i = index_by_id(ref), index_by_id(new)
    common = set(ref_i) & set(new_i)
    only_ref, only_new = set(ref_i) - set(new_i), set(new_i) - set(ref_i)
    diffs, same = [], 0
    for pid in common:
        a, b = ref_i[pid], new_i[pid]
        if all(a.get(c) == b.get(c) for c in cols):
            same += 1
        else:
            for c in cols:
                if a.get(c) != b.get(c):
                    diffs.append((c, pid, a.get(c), b.get(c)))
    print(f"\n== {name} ==")
    print(f"  riadkov: python {len(ref_i)}  jvm {len(new_i)}  "
          f"spolocnych {len(common)}  len v python {len(only_ref)}  len v jvm {len(only_new)}")
    print(f"  riadkov sa zhoduje v plnosti: {same}/{len(common)} "
          f"({100.0 * same / max(len(common), 1):.3f} %)")
    per_col = {}
    for c, *_ in diffs:
        per_col[c] = per_col.get(c, 0) + 1
    if per_col:
        print("  nezhody po stlpcach: " +
              "  ".join(f"{k}={v}" for k, v in sorted(per_col.items())))
    return diffs, len(common), len(only_ref), len(only_new)


def _safe(s, limit=220):
    """Windows konzola je cp1250 – tiriskaj len ASCII-safe znaky."""
    return str(s)[:limit].encode("ascii", "backslashreplace").decode("ascii")


def preview(diffs, limit=3):
    for c, pid, a, b in diffs[:limit]:
        sa = "" if a is None else (a if isinstance(a, list) else str(a))
        sb = "" if b is None else (b if isinstance(b, list) else str(b))
        print(f"  [{c}] page_id={pid}")
        print(f"    python: {_safe(sa)!r}")
        print(f"    jvm   : {_safe(sb)!r}")


def main() -> int:
    ref_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "data/wiki/out")
    new_dir = Path(sys.argv[2] if len(sys.argv) > 2 else "data/wiki/out_native")
    for d in (ref_dir, new_dir):
        if not d.is_dir():
            print(f"Chyba: {d} neexistuje")
            return 1

    bad = 0
    d_raw, n_raw, or_, on_ = compare(
        "wiki_pages_raw", RAW_COLS,
        load(ref_dir, "wiki_pages_raw", RAW_COLS),
        load(new_dir, "wiki_pages_raw", RAW_COLS))
    d_main, n_main, or_, on_ = compare(
        "wiki_main", MAIN_COLS,
        load(ref_dir, "wiki_main", MAIN_COLS),
        load(new_dir, "wiki_main", MAIN_COLS))
    for label, dd in (("pages_raw", d_raw), ("main", d_main)):
        if dd:
            preview(dd)

    # redirecty: porovname ako množinu dvojíc from->to
    ref_r = {(r["from_title"], r["to_title"])
             for r in load(ref_dir, "wiki_redirects")}
    new_r = {(r["from_title"], r["to_title"])
             for r in load(new_dir, "wiki_redirects")}
    print("\n== wiki_redirects (mnozina dvojic) ==")
    print(f"  python {len(ref_r)}  jvm {len(new_r)}  "
          f"len v python {len(ref_r - new_r)}  len v jvm {len(new_r - ref_r)}")
    if ref_r - new_r:
        print("  priklad chybajucej:" + repr(sorted(ref_r - new_r)[0]))

    bad += len(d_raw) + len(d_main) + len(ref_r ^ new_r)
    bad += or_ + on_
    print("\n" + ("ALL OK – JVM extrakcia je vysledkovo totozna s Python"
                  if bad == 0 else f"NEZHODY: {bad}"))
    return 0 if bad == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
