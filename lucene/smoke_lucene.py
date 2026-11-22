"""Smoke test: JPype -> Apache Lucene 10 (index + všetky typy dopytov)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lucene_core import bootstrap_jvm  # najde JVM + classpath

bootstrap_jvm()

from java.nio.file import Paths
from org.apache.lucene.analysis.standard import StandardAnalyzer
from org.apache.lucene.document import (Document, Field, StringField,
                                        TextField, StoredField, DoublePoint,
                                        DoubleDocValuesField)
from org.apache.lucene.index import (IndexWriter, IndexWriterConfig,
                                     DirectoryReader, Term)
from org.apache.lucene.store import ByteBuffersDirectory
from org.apache.lucene.search import (IndexSearcher, BooleanQuery,
                                      BooleanClause, TermQuery, PhraseQuery,
                                      FuzzyQuery)
from org.apache.lucene.queryparser.classic import QueryParser
from org.apache.lucene.search.similarities import BM25Similarity

print("Lucene 10 imports OK, QueryParser:", QueryParser.class_.getName())

dir_ = ByteBuffersDirectory()
cfg = IndexWriterConfig(StandardAnalyzer())
cfg.setSimilarity(BM25Similarity())
w = IndexWriter(dir_, cfg)


def doc(name, body, length_cm, iucn):
    d = Document()
    d.add(StringField("scientific_name", name, Field.Store.YES))
    d.add(TextField("body", body, Field.Store.NO))
    d.add(DoublePoint("max_length_cm", length_cm))
    d.add(DoubleDocValuesField("max_length_cm", length_cm))
    d.add(StoredField("max_length_cm", length_cm))
    d.add(StringField("iucn_code", iucn, Field.Store.YES))
    return d


w.addDocument(doc("Esox lucius", "Northern pike eats fishes frogs", 137.0, "LC"))
w.addDocument(doc("Salmo salar", "Atlantic salmon migrate rivers", 150.0, "LC"))
w.addDocument(doc("Esox americanus", "Redfin pickerel small pike", 30.0, "LC"))
w.commit()
print("docs written: 3")
w.close()

reader = DirectoryReader.open(dir_)
s = IndexSearcher(reader)
s.setSimilarity(BM25Similarity())
print("similarity:", s.getSimilarity().getClass().getSimpleName())


def hits(q, label, n=5):
    top = s.search(q, n)
    sf = s.storedFields()
    total = top.totalHits.value()
    print(f"{label}: {int(total)} hits ->",
          [sf.document(td.doc).get("scientific_name") for td in top.scoreDocs])


# 1) TermQuery
hits(TermQuery(Term("body", "pike")), "Term 'pike'")
# 2) BooleanQuery MUST+SHOULD
bq = BooleanQuery.Builder()
bq.add(TermQuery(Term("body", "pike")), BooleanClause.Occur.MUST)
bq.add(TermQuery(Term("body", "salmon")), BooleanClause.Occur.SHOULD)
hits(bq.build(), "Boolean MUST pike SHOULD salmon")
# 3) MUST_NOT
bq2 = BooleanQuery.Builder()
bq2.add(TermQuery(Term("body", "pike")), BooleanClause.Occur.MUST)
bq2.add(TermQuery(Term("body", "frogs")), BooleanClause.Occur.MUST_NOT)
hits(bq2.build(), "Boolean pike NOT frogs")
# 4) PhraseQuery ('eats fishes' ako fraza)
pq = PhraseQuery.Builder().add(Term("body", "eats")).add(Term("body", "fishes")).build()
hits(pq, "Phrase 'eats fishes'")
# 5) FuzzyQuery (typo 'atlantik' -> atlantic; standard analyzer lowercases)
hits(FuzzyQuery(Term("body", "atlantik")), "Fuzzy 'atlantik'")
# 6) Range query (DoublePoint)
hits(DoublePoint.newRangeQuery("max_length_cm", 100.0, 200.0), "Range 100..200 cm")
# 7) QueryParser (boolean + phrase + fuzzy syntax)
qp = QueryParser("body", StandardAnalyzer())
hits(qp.parse('body:pike OR body:salmon'), "QP boolean")
hits(qp.parse('body:"migrate rivers"'), "QP phrase")
hits(qp.parse('body:atlantik~'), "QP fuzzy")

reader.close()
dir_.close()
print("SMOKE OK")
