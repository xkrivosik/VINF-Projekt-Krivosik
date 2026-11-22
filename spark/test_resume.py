# -*- coding: utf-8 -*-
"""Test resume-logiky wiki_ingest.py: determinizmus + prepisovanie zmeneného shardu."""
import bz2
import glob
import gzip
import os
import random
import shutil
import sys

sys.path.insert(0, os.path.dirname(__file__))
import wiki_ingest  # noqa: E402

TMP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "wiki", "_resume_test")
DUMP = os.path.join(TMP, "dump.xml.bz2")
SHARDS = os.path.join(TMP, "shards")


def make_dump():
    random.seed(42)
    pages = []
    for i in range(1, 601):
        body = ("Article %d text.\nWith lines and entities &amp; &lt;x&gt;.\n" % i) * (30 + i % 50)
        pages.append('<page>\n  <title>P %d</title>\n  <ns>0</ns>\n  <id>%d</id>\n'
                     '  <text xml:space="preserve">%s</text>\n</page>\n' % (i, i, body))
    xml = "<mediawiki>\n" + "".join(pages) + "</mediawiki>\n"
    os.makedirs(TMP, exist_ok=True)
    with bz2.open(DUMP, "wb") as f:
        f.write(xml.encode())


shutil.rmtree(TMP, ignore_errors=True)
make_dump()

# 1) čerstvý run
m1 = wiki_ingest.ingest(bz2_path := __import__("pathlib").Path(DUMP),
                        __import__("pathlib").Path(SHARDS), 256 * 1024)
assert m1["pages"] == 600 and m1["reused_from_previous_run"] == 0
sizes1 = {os.path.basename(p): os.path.getsize(p) for p in glob.glob(SHARDS + r"\part-*")}

# 2) resume run – všetky shardy sa majú prevziať, súbory sa nesmú meniť
mtimes = {p: os.path.getmtime(p) for p in glob.glob(SHARDS + r"\part-*")}
m2 = wiki_ingest.ingest(__import__("pathlib").Path(DUMP),
                        __import__("pathlib").Path(SHARDS), 256 * 1024)
assert m2["pages"] == 600
assert m2["reused_from_previous_run"] == m1["shards"], m2
for p, t in mtimes.items():
    assert os.path.getmtime(p) == t, ("súbor sa prepísal!", p)
print("resume: všetky shardy prevzaté bez prepisu OK")

# 3) poškodený (iný) shard sa má prepísať správny
bad = glob.glob(SHARDS + r"\part-00001.xml.gz")[0]
os.remove(bad)
with gzip.open(bad, "wb", compresslevel=1) as f:
    f.write(b"POSKODENE OBSAH" * 100)
m3 = wiki_ingest.ingest(__import__("pathlib").Path(DUMP),
                        __import__("pathlib").Path(SHARDS), 256 * 1024)
assert m3["pages"] == 600
assert m3["reused_from_previous_run"] == m1["shards"] - 1, m3
assert os.path.getsize(bad) == sizes1[os.path.basename(bad)], "neopravil sa"
print("poskodeny shard prepisany na spravnu velkost OK")

# 4) zlepené shardy = prefix pôvodného XML (veľkosť cieľa = hranice)
orig = bz2.open(DUMP, "rb").read()
rebuilt = b"".join(gzip.open(p, "rb").read()
                   for p in sorted(glob.glob(SHARDS + r"\part-*")))
assert orig.startswith(rebuilt) and orig.endswith(b"</mediawiki>\n")
assert orig[:len(rebuilt)] == rebuilt
print("zlepene shardy == prefix originalu OK")

shutil.rmtree(TMP)
print("RESUME TEST OK")
