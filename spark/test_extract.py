# -*- coding: utf-8 -*-
"""Rýchly unit-test regex extrakcie nad reálnymi simplewiki shardami (bez Sparku)."""
import sys
import glob

from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import wiki_extract as we  # noqa: E402

rows = []
for s in sorted(glob.glob(str(HERE.parent / "data" / "wiki" / "shards" / "part-*.xml.gz"))):
    rows.extend(we.parse_shard(s))
print("riadkov:", len(rows))

main = [r for r in rows if r[1] == 0 and not r[3]]
print("clankov ns0:", len(main))
with_abs = sum(1 for r in main if r[6])
with_iucn = [r for r in main if r[7]]
with_cat = sum(1 for r in main if r[8])
print("s abstractom:", with_abs, "| s IUCN:", len(with_iucn), "| s kategoriou:", with_cat)

fish = [r for r in main if "tilapia" in r[2].lower() or r[2] == "Shark"]
for r in fish[:3]:
    print("---", r[2], "| IUCN:", r[7], "| cats:", r[8][:4], "| links:", r[9])
    print("abstract:", r[6][:220])

# unit sanity: cisty regexovy vstup
sample = ("'''Nile tilapia''' is {{convert|100|lb}} of [[fish]].\n\n"
          "It is a [[freshwater]] species.<ref>x</ref> See [http://a.b site here].\n\n"
          "== Habitat ==\ntext")
a = we.extract_abstract(sample)
assert "freshwater species" in a and "site here" in a and "Habitat" not in a, a
assert we.extract_iucn("{{Taxobox\n| IUCNStatus = VU\n}}") == "VU"
assert we.extract_iucn("{{IUCNStatus|NT|Least Concern}}") == "NT"
assert we.extract_iucn("{{Taxobox | name = Cod | status = LC | status_system = IUCN3.1 }}") == "LC"
assert we.extract_iucn("{{Autoprotect | status = fully }}") is None   # nie IUCN kod
assert we.extract_iucn("ziadny infobox") is None
assert we.extract_categories("[[Category:Fish of Africa]] [[Category: Perciformes|p]]") == \
    ["Fish of Africa", "Perciformes"]
print("UNIT OK")
