"""
KROK 5 – dopytovacia knižnica nad Lucene indexom (typy dopytov zo zadania).

Typy dopytov implementované (každý ako samostatná metóda + CLI podpríkaz):
  * BooleanQuery  – AND / OR / MUST_NOT  (filtery: family, iucn, uses_*, has_wiki)
  * Range         – DoublePoint.newRangeQuery (max_length_cm, hĺbky, teploty)
  * Phrase        – PhraseQuery so slop-om (presné slovné spojenia)
  * Fuzzy         – FuzzyQuery (preklepy, Levenshtein do 2)
  * Term          – presný kľúč (sci_exact, iucn_code, ...)
  * free_text     – DisjunctionMax(BM25) cez analyzované polia s boostmi
  * sorting       – SortField cez DocValues ("10 najväčších rýb")

Výsledky vracia ako zoznam hitov s prístupom k FishBase riadku (id -> CSV),
teda pripravené na napojenie na aplikáciu z 1. odovzdania.
"""
import csv
import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lucene_core import DEFAULT_INDEX_DIR, FishLuceneIndex, ROOT, bootstrap_jvm

TEXT_BOOSTS = {           # váha poľa pri voľnom texte (BM25DisjunctionMax)
    "scientific_name": 12.0,
    "common_name": 8.0,
    "abstract": 3.0,
    "distribution": 2.0,
    "title_tags": 2.0,
    "biology": 1.5,
    "description": 1.2,
    "etymology": 1.0,
    "traits": 2.0,        # threat_to_humans, IUCN, použitia, habitat, zóna
}


# slová dopytu bez informačnej hodnoty pre fulltext (KROK 6 – evaluácia)
QUERY_STOP = frozenset("""
a an the of in on at to from for with and or by is are what which that this
fish fishes species kind kinds type types living live lives found
""".split())


def word_forms(tok):
    """Analyzér indexu nestemuje – množné číslo zjednotíme v dopyte:
    sharks -> shark, fisheries -> fishery, rays -> ray."""
    forms = [tok]
    if len(tok) > 4 and tok.endswith("ies"):
        forms.append(tok[:-3] + "y")
    elif len(tok) > 3 and tok.endswith("s") and not tok.endswith("ss"):
        forms.append(tok[:-1])
    return forms


class Hit:
    __slots__ = ("score", "id", "sci", "common", "wiki_title", "abstract", "row")

    def __str__(self):
        return f"[{self.score:7.3f}] {self.sci} ({self.common})"


class FishSearch:
    def __init__(self, index_dir=None, csv_path=None):
        bootstrap_jvm()
        import jpype.imports  # noqa: F401
        from java.lang import Double as JDouble
        from org.apache.lucene.index import Term
        from org.apache.lucene.search import (BooleanQuery, BooleanClause,
                                              TermQuery, PhraseQuery,
                                              FuzzyQuery, BoostQuery,
                                              DisjunctionMaxQuery, Sort,
                                              SortField)
        from org.apache.lucene.document import DoublePoint
        self.Term = Term
        self.BQ = BooleanQuery
        self.BC = BooleanClause
        self.TQ = TermQuery
        self.PQ = PhraseQuery
        self.FQ = FuzzyQuery
        self.BQry = BoostQuery
        self.DMX = DisjunctionMaxQuery
        self.Sort = Sort
        self.SortField = SortField
        self.JDouble = JDouble
        self.DP = DoublePoint

        self.idx = FishLuceneIndex(index_dir or DEFAULT_INDEX_DIR)
        self.s = self.idx.searcher()
        self.sf = self.s.storedFields()
        self.J = self.idx._j()

        # id -> riadok CSV (zobrazenie odpovede; index úmyselne neukladá texty)
        csv_path = Path(csv_path) if csv_path else ROOT / "fish_data.csv"
        text = csv_path.read_bytes().decode("utf-8-sig")
        self.rows = {r["id"]: r for r in csv.DictReader(io.StringIO(text), delimiter=";")}

    # ---------------------------------------------------------- helpers ----
    def _mk_hit(self, td):
        d = self.sf.document(td.doc)
        fid = d.get("id")
        row = self.rows.get(fid, {})
        h = Hit()
        h.score = float(td.score)
        h.id = str(fid)
        h.sci = row.get("scientific_name", "")
        h.common = row.get("common_name", "")
        h.wiki_title = str(d.get("wiki_title") or "")
        h.abstract = str(d.get("abstract") or "")
        h.row = row
        return h

    def _run(self, q, n=10, sort=None):
        if sort is not None:
            top = self.s.search(q, n, sort)
        else:
            top = self.s.search(q, n)
        out = []
        for td in top.scoreDocs:
            h = self._mk_hit(td)
            h.score = float(td.score)
            out.append(h)
        return out

    # ---------------------------------------------------- voľný text ------
    def free_text(self, query, n=10):
        """BM25 DisjunctionMax: každý token skúsí v každom textovom poli
        (s boostom); tokeny sa spájajú OR-om – ekvivalent starého OR ranku,
        ale s TF saturáciou a dĺžkovou normalizáciou BM25."""
        import re
        toks = re.findall(r"[a-z0-9]+", query.lower())
        # KROK 6: "fish"/"species" v kolekcii rýb nič nehovorí, ale s boostom
        # common_name 8x ťahalo hore "Rabbit fish", "Elephant Fish"…
        content = [t for t in toks if t not in QUERY_STOP]
        toks = content or toks
        if not toks:
            return []
        bq = self.BQ.Builder()
        for t in toks:
            clauses = []
            for form in word_forms(t):
                for fld, boost in TEXT_BOOSTS.items():
                    clauses.append(self.BQry(self.TQ(self.Term(fld, form)),
                                             float(boost)))
            dm = self.DMX(clauses, 0.1)
            bq.add(dm, self.BC.Occur.SHOULD)
        return self._run(bq.build(), n)

    # ------------------------------------------------ rezolúcia druhu -----
    def species(self, name, n=5):
        """3. úroveň istoty: presný kľúč -> fráza (slop 1) -> fuzzy preklepy."""
        key = name.lower().strip()
        exact = self._run(self.TQ(self.Term("sci_exact", key)), n)
        if exact:
            return exact, "exact"
        toks = key.split()
        bq = self.BQ.Builder()
        if len(toks) >= 2:
            pq = self.PQ.Builder()
            for t in toks:
                pq.add(self.Term("scientific_name", t))
            pq.setSlop(1)
            bq.add(self.BQry(pq.build(), 8.0), self.BC.Occur.SHOULD)
            pqc = self.PQ.Builder()
            for t in toks:
                pqc.add(self.Term("common_name", t))
            pqc.setSlop(0)
            bq.add(self.BQry(pqc.build(), 6.0), self.BC.Occur.SHOULD)
        for t in toks:
            bq.add(self.BQry(self.TQ(self.Term("scientific_name", t)),
                             4.0), self.BC.Occur.SHOULD)
            bq.add(self.BQry(self.FQ(self.Term("scientific_name", t), 1),
                             3.0), self.BC.Occur.SHOULD)
            bq.add(self.BQry(self.TQ(self.Term("common_name", t)),
                             2.0), self.BC.Occur.SHOULD)
            # preklep v bežnom názve ("nothern pike") – doplnené po evaluácii
            bq.add(self.BQry(self.FQ(self.Term("common_name", t), 1),
                             1.5), self.BC.Occur.SHOULD)
        return self._run(bq.build(), n), "ranked"

    # -------------------------------------------------------- boolovské ----
    def filtered(self, must=(), must_not=(), ranges=(), text=(), n=10):
        """BooleanQuery: MUST = [(field, hodnota)], MUST_NOT likewise,
        ranges = [(field, lo, hi)], text = [(field, token)]; AND-sémantika."""
        bq = self.BQ.Builder()
        for fld, val in must:
            bq.add(self.TQ(self.Term(fld, str(val).lower())), self.BC.Occur.MUST)
        for fld, val in must_not:
            bq.add(self.TQ(self.Term(fld, str(val).lower())), self.BC.Occur.MUST_NOT)
        for fld, lo, hi in ranges:
            bq.add(self.DP.newRangeQuery(fld, float(lo), float(hi)),
                   self.BC.Occur.MUST)
        for fld, tok in text:
            bq.add(self.TQ(self.Term(fld, tok.lower())), self.BC.Occur.SHOULD)
        return self._run(bq.build(), n)

    def top_sorted(self, field, n=10, filters=None):
        """'N najväčších / najdravejších…' – reverse SortField cez DocValues
        (chýbajúca hodnota radí dokument až na koniec), s voliteľnými filtermi."""
        filters = filters or {}
        sf = self.SortField(field, self.SortField.Type.DOUBLE, True)  # reverse
        sf.setMissingValue(self.JDouble.MIN_VALUE)
        bq = self.BQ.Builder()
        bq.add(self.DP.newRangeQuery(field, -1e30, 1e30), self.BC.Occur.MUST)
        for fld, val in filters.get("must", ()):
            bq.add(self.TQ(self.Term(fld, str(val).lower())), self.BC.Occur.MUST)
        for fld, lo, hi in filters.get("ranges", ()):
            bq.add(self.DP.newRangeQuery(fld, float(lo), float(hi)),
                   self.BC.Occur.MUST)
        sort = self.Sort([sf])
        return self._run(bq.build(), n, sort)

    # ------------------------------------------------------- phrase/fuzzy --
    def phrase(self, field, text, slop=0, n=10):
        builder = self.PQ.Builder()
        for t in text.lower().split():
            builder.add(self.Term(field, t))
        builder.setSlop(slop)
        return self._run(builder.build(), n)

    def fuzzy(self, field, token, max_edits=2, n=10):
        return self._run(self.FQ(self.Term(field, token.lower()), int(max_edits)), n)

    def numeric_range(self, field, lo, hi, n=10):
        return self._run(self.DP.newRangeQuery(field, float(lo), float(hi)), n)
