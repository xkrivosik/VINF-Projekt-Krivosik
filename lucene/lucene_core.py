"""
KROK 5 – Lucene index zdieľaná knižnica (JPype -> Apache Lucene).

Poznámka k PyLucene: oficiálny Apache PyLucene je viazaný cez JCC na špecifické
verzie CPython (pre 3.14 neexistuje build ani na PyPI, ani v oficiálnych
release). Preto indexujeme tou ISTOU Apache Lucenou (rovnaké JVM API a
rovnaký formát indexu, ktorý PyLucene len viaže) priamo z Pythonu cez JPype.
Výsledný index je klasický Lucene index (SegmentInfos, .cfs/.dii/...),
čitateľný akýmkoľvek Lucene klientom.

Dve časti:
  * bootstrap_jvm()      – nájde JDK, naštartuje JVM s lucene-core JARom
  * FishLuceneIndex      – schéma indexu (dôvody polí v docstringu triedy),
                           build() z fish_data.csv + fish_wiki_joined Parquet,
                           open()/searcher() na dopytovanie
"""

import glob
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JARS_DIR = ROOT / "lib"
DEFAULT_INDEX_DIR = ROOT / "data" / "lucene" / "fish_idx"
# stĺpce CSV spojené do textového poľa "traits"
TRAIT_SOURCES = ("threat_to_humans", "iucn_status", "human_uses", "habitat",
                 "zone", "climate_zone")


# ---------------------------------------------------------------- JVM -------

def find_jvm_dll() -> str:
    """Cesta k jvm.dll: JAVA_HOME -> `where java` -> bežné inštalačné umiestnenia."""
    def _ok(p):
        return p and os.path.isfile(p)

    home = os.environ.get("JAVA_HOME")
    if home:
        p = os.path.join(home, "bin", "server", "jvm.dll")
        if _ok(p):
            return p

    where = subprocess.run(["where", "java"], capture_output=True, text=True)
    for line in where.stdout.splitlines():
        # bin\java.exe -> bin\server\jvm.dll
        p = os.path.join(os.path.dirname(line), "server", "jvm.dll")
        if _ok(p):
            return p

    import glob as g
    for pat in (r"C:\Program Files\Eclipse Adoptium\*\bin\server\jvm.dll",
                r"C:\Program Files\Java\*\bin\server\jvm.dll",
                r"C:\hadoop\..\Java\*\bin\server\jvm.dll"):
        for p in g.glob(pat):
            if _ok(p):
                return p
    raise RuntimeError("jvm.dll nenájdená – nainštaluj JDK 21+ a/alebo nastav JAVA_HOME")


def lucene_jars() -> list:
    jars = sorted(str(p) for p in JARS_DIR.glob("lucene-*.jar"))
    if not jars:
        raise RuntimeError(f"chýba {JARS_DIR}\\lucene-*.jar (stiahni z Maven Central)")
    return jars


def bootstrap_jvm():
    """Naštartuje JVM (jednorazovo na proces) s Lucene na classpath."""
    import jpype
    if jpype.isJVMStarted():
        return
    jpype.startJVM(find_jvm_dll(),
                   "-Xmx512m",
                   "-Djava.class.path=" + ";".join(lucene_jars()),
                   convertStrings=False)
    # registrovanie meta-path hooku, aby 'from java.../org... import X' fungovalo
    import jpype.imports  # noqa: F401


# -------------------------------------------------------------- schéma ------

class FishLuceneIndex:
    """
    Schéma indexu – každé pole má zdokumentovaný dôvod (zadanie: odôvodniť field).

    ANALYZOVANÉ (text, TF-index, hľadajú sa v nich fulltext/BM25):
      scientific_name   druhové meno; hľadané ako fráza aj po tokenoch
                        ("Esok lucius" s preklepom zachytí FuzzyQuery)
      common_name       bežné anglické meno; plnohodnotný fulltext kanál
                        (QA 1. odovzdania rezolvovalo druh aj cez neho)
      distribution      text rozšírenia – kľúčový pre otázky "žije v X?"
                        (regióny v 1. odovzdaní kľúčové slová v texte)
      biology           ekológia/potrava – otázky typu "čím sa živí"
      description       morfológia/identifikácia – otázky "ako vyzerá"
      etymology         pôvod názvu – otázky "prečo sa tak volá"
      abstract          abstrakt z Wikipédie (JOIN, KROK 3) – rozširuje
                        plnohodnotné odpovede o zdroj mimo FishBase
      title_tags        použitia (fisheries/aquaculture/gamefish) ako text
      traits            vlastnosti ako text: threat_to_humans (Venomous, ciguatera…),
                        iucn_status, human_uses, habitat, zone, climate_zone –
                        doplnené po evaluácii (KROK 6): "venomous fish" a pod.
                        predtým nemali v texte čo nájsť

    KEYWORD (neanalyzované termy – presné filtrovanie v BooleanQuery):
      id                FishBase id (back-reference na CSV pre zobrazenie)
      sci_exact         presný vedecký názov (lower) – istá rezolúcia druhu
      genus/species     binomické zložky samostatne (rod > desiatky druhov)
      class_name/order/family   taxonomické filtre (Boolean MUST)
      habitat/climate_zone/zone/migration   environmentálne filtre
      iucn_code         stav ohrozenia z FishBase (TermQuery + facets)
      wiki_iucn         IUCN z wiki infoboxu – cross-check pole
      uses_*            4 booleovské utilização pole z FishBase
      has_wiki          "1"/"0" – spojili sme druh s wiki článkom?

    NUMERIC (DoublePoint + DocValues + StoredField – range queries a sort):
      max_length_cm     "ryby väčšie ako 80 cm" => newRangeQuery, presné
                        (TF-IDF index 1. odovzdania na to NUMERO nevedel)
      depth_min_m / depth_max_m   "kde žije do 50 m?"
      temp_min_c / temp_max_c     teplotné nároky
      trophic_level     potravinová úroveň (range + sort)
    """

    TEXT_FIELDS = ("scientific_name", "common_name", "distribution", "biology",
                   "description", "etymology", "abstract", "title_tags",
                   "traits")
    KEYWORD_FIELDS = ("id", "sci_exact", "genus", "species", "class_name",
                      "order", "family", "habitat", "climate_zone", "zone",
                      "migration", "iucn_code", "wiki_iucn", "wiki_title",
                      "uses_fisheries", "uses_aquaculture", "uses_gamefish",
                      "uses_aquarium", "has_wiki")
    NUMERIC_FIELDS = ("max_length_cm", "depth_min_m", "depth_max_m",
                      "temp_min_c", "temp_max_c", "trophic_level")

    def __init__(self, index_dir=None):
        self.index_dir = Path(index_dir) if index_dir else DEFAULT_INDEX_DIR

    # -- Java triedy (po bootstrap_jvm) ------------------------------------
    @staticmethod
    def _j():
        bootstrap_jvm()
        import jpype.imports as ji   # noqa: F401
        from org.apache.lucene.analysis.standard import StandardAnalyzer
        from org.apache.lucene.document import (Document, Field, StringField,
                                                TextField, StoredField,
                                                DoublePoint,
                                                DoubleDocValuesField)
        from org.apache.lucene.index import (IndexWriter, IndexWriterConfig,
                                             DirectoryReader, Term)
        from org.apache.lucene.store import FSDirectory
        from org.apache.lucene.search import (IndexSearcher, BooleanQuery,
                                              BooleanClause, TermQuery,
                                              PhraseQuery, FuzzyQuery)
        from org.apache.lucene.queryparser.classic import QueryParser
        from org.apache.lucene.search import Sort, SortField
        from org.apache.lucene.search.similarities import BM25Similarity
        from java.nio.file import Paths
        return dict(StandardAnalyzer=StandardAnalyzer, Document=Document,
                    Field=Field, StringField=StringField, TextField=TextField,
                    StoredField=StoredField, DoublePoint=DoublePoint,
                    DoubleDocValuesField=DoubleDocValuesField,
                    IndexWriter=IndexWriter, IndexWriterConfig=IndexWriterConfig,
                    DirectoryReader=DirectoryReader, Term=Term,
                    FSDirectory=FSDirectory, IndexSearcher=IndexSearcher,
                    BooleanQuery=BooleanQuery, BooleanClause=BooleanClause,
                    TermQuery=TermQuery, PhraseQuery=PhraseQuery,
                    FuzzyQuery=FuzzyQuery, QueryParser=QueryParser,
                    Sort=Sort, SortField=SortField,
                    BM25Similarity=BM25Similarity, Paths=Paths)

    # -- build --------------------------------------------------------------
    def build(self, csv_path, wiki_joined_dir=None):
        """Postaví index z fish_data.csv (+ voliteľne wiki abstracts z joinu)."""
        import csv as _csv
        import io
        j = self._j()
        self.index_dir.mkdir(parents=True, exist_ok=True)

        wiki = self._load_wiki(wiki_joined_dir)

        with open(csv_path, "rb") as f:
            text = f.read().decode("utf-8-sig")
        rows = [r for r in _csv.DictReader(io.StringIO(text), delimiter=";")
                if r.get("status") == "ok"]

        cfg = j["IndexWriterConfig"](j["StandardAnalyzer"]())
        cfg.setSimilarity(j["BM25Similarity"]())
        dir_ = j["FSDirectory"].open(j["Paths"].get(str(self.index_dir)))
        w = j["IndexWriter"](dir_, cfg)
        w.deleteAll()                      # rebuild bez starých dokumentov
        J = j
        n = 0

        def num(v):
            try:
                return float(v)
            except (TypeError, ValueError):
                return None

        for r in rows:
            fish_id = r.get("id") or ""
            wk = wiki.get(fish_id, {})
            d = J["Document"]()
            # keyword
            d.add(J["StringField"]("id", fish_id, J["Field"].Store.YES))
            d.add(J["StringField"]("sci_exact",
                                   (r.get("scientific_name") or "").lower().strip(),
                                   J["Field"].Store.YES))
            for fld in ("genus", "species", "class_name", "order", "family",
                        "habitat", "climate_zone", "zone", "migration",
                        "iucn_code", "uses_fisheries", "uses_aquaculture",
                        "uses_gamefish", "uses_aquarium"):
                d.add(J["StringField"](fld, (r.get(fld) or "").lower().strip(),
                                       J["Field"].Store.NO))
            d.add(J["StringField"]("wiki_iucn", (wk.get("iucn_status") or "").lower(),
                                   J["Field"].Store.NO))
            d.add(J["StringField"]("wiki_title", wk.get("title") or "",
                                   J["Field"].Store.YES))
            d.add(J["StringField"]("has_wiki", "1" if wk else "0",
                                   J["Field"].Store.NO))
            # text (analyzované)
            d.add(J["TextField"]("scientific_name", r.get("scientific_name") or "",
                                 J["Field"].Store.NO))
            d.add(J["TextField"]("common_name", r.get("common_name") or "",
                                 J["Field"].Store.NO))
            for fld in ("distribution", "biology", "description", "etymology",
                        "title_tags"):
                d.add(J["TextField"](fld, r.get(fld) or "", J["Field"].Store.NO))
            traits = " ; ".join(r.get(f) or "" for f in TRAIT_SOURCES)
            d.add(J["TextField"]("traits", traits, J["Field"].Store.NO))
            d.add(J["TextField"]("abstract", wk.get("abstract") or "",
                                 J["Field"].Store.YES))
            # numeric
            for fld in self.NUMERIC_FIELDS:
                v = num(r.get(fld))
                if v is not None:
                    d.add(J["DoublePoint"](fld, v))
                    d.add(J["DoubleDocValuesField"](fld, v))
            w.addDocument(d)
            n += 1
        w.commit()
        w.close()
        dir_.close()
        return n

    @staticmethod
    def _load_wiki(wiki_joined_dir):
        """fish id -> najbohatší wiki záznam (max link_count) z join Parquet."""
        if not wiki_joined_dir or not Path(wiki_joined_dir).is_dir():
            return {}
        import pyarrow.dataset as ds
        t = ds.dataset(str(wiki_joined_dir), format="parquet").to_table(
            columns=["id", "iucn_status", "abstract", "link_count", "title"]).to_pylist()
        best = {}
        for rec in t:
            cur = best.get(rec["id"])
            if cur is None or (rec["link_count"] or 0) > (cur["link_count"] or 0):
                best[rec["id"]] = rec
        return best

    # -- search -------------------------------------------------------------
    def searcher(self):
        j = self._j()
        if not (self.index_dir / "segments_N").exists() and \
           not glob.glob(str(self.index_dir / "segments_*")):
            raise RuntimeError(f"index neexistuje v {self.index_dir} – spusti build")
        dir_ = j["FSDirectory"].open(j["Paths"].get(str(self.index_dir)))
        reader = j["DirectoryReader"].open(dir_)
        s = j["IndexSearcher"](reader)
        s.setSimilarity(j["BM25Similarity"]())
        return s
