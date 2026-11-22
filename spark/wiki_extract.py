"""
KROK 1+2 – DISTRIBUOVANÁ REGEX EXTRAKCIA Z WIKI DUMPU (PySpark).

Vstup: shardy surového XML z wiki_ingest.py (part-*.xml.gz).
Každý shard je samostatný súbor => Spark ho spracúva ako jeden task,
paralelizmus = počet shardov. (Priamy bz2 dump by sa paralelizovať nedal.)

Z každej stránky (<page>...</page>) vyťahujeme REGEXMI (wikitext je plochý
escapovaný XML text, takže regexy stačia – netrebujeme XML DOM parser):

  štruktúra stránky : <id>, <ns>, <title>, <redirect title="..."/>, <text>
  zaujímavé atribúty:
    abstract     – prvý skutočný odsek článku (bez šablón/odkazového šumu),
                   prepúšťaný do QA systému z 1. odovzdania
    iucn_status  – IUCN kód (LC/NT/VU/...) vyтiahnutý REGEXOM z infoboxu
                   ({{IUCNStatus|LC}} alebo | IUCNStatus = LC v {{Taxobox}})
                   => cross-check proti FishBase iucn_code v kroku JOIN
    categories   – pole [[Category:...]] linkov (taxonómia, common-name triedenie)
    link_count   – počet wikilinkov = proxy popularitu/obsahovú bohatosť

Výstupy (Parquet):
    out/wiki_pages_raw/   všetky stránky: page_id, ns, title, is_redirect,
                          redirect_target, text_len   (bez wikitextu – malé)
    out/wiki_main/        ns=0 bez redirectov + abstract, iucn_status,
                          categories, link_count      (HLAVNÝ výstup pre JOIN)
    out/wiki_redirects/   ns=0 redirecty: from_title -> to_title   (pre JOIN)
    (--keep-wikitext pridá do wiki_main aj stĺpec wikitext – len pre vývoj
     na malom dumpe; pri enwiki by Parquet zbytočne zjediel desiatky GB)

Použitie:
    python wiki_extract.py <shards_dir> <out_dir> [--keep-wikitext]
"""

import glob
import gzip
import html
import os
import re
import sys
import time
from pathlib import Path

# PySpark importy sú až v main() – regexová časť sa dá otestovať aj bez Sparku

# =====================================================================
#  REGEXY – plochý text, bez DOM parsera (rovnaká filozofia ako
#  extractor_regex.py z 1. odovzdania, len nad wikitextom namiesto HTML)
# =====================================================================

# --- štruktúra stránky (XML hlavičky) ---------------------------------
SPLIT_RE = re.compile(r"</page>")
PAGE_ID_RE = re.compile(r"<id>(\d+)</id>")                       # prvý <id> = page id
NS_RE = re.compile(r"<ns>(-?\d+)</ns>")
TITLE_RE = re.compile(r"<title>(.*?)</title>", re.DOTALL)
REDIRECT_RE = re.compile(r"<redirect\s+title=\"([^\"]*)\"")
TEXT_RE = re.compile(r"<text[^>]*>(.*?)</text>", re.DOTALL)
# ^ wikitext je v dane XML escapovaný (&lt; ...), preto sa vnútri textu
#   nemôže objaviť literal "</text>" a ne-naviazny regex je bezpečný

# --- čistenie abstractu ------------------------------------------------
COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
REF_RE = re.compile(r"<ref[^>]*>.*?</ref>|<ref[^>]*/>", re.DOTALL)
TEMPLATE_RE = re.compile(r"\{\{[^{}]*\}\}")            # iteratívne (zvonku dovnútra)
TABLE_RE = re.compile(r"^\{\|.*?\|\}", re.DOTALL | re.MULTILINE)
FILE_RE = re.compile(r"\[\[\s*(?:File|Image)\s*:[^\]]*\]\]", re.IGNORECASE)
THUMB_RE = re.compile(r"\[\s*thumb\[[^\]]*\]\[[^\]]*\][^\]]*\]|\[\[thumb[^\]]*\]\]")
_EXT_SPACED_RE = re.compile(r"\[https?://[^\s\]]+\s+([^\]]*)\]")
_EXT_BARE_RE = re.compile(r"\[https?://[^\]]+\]")
LINK_PIPE_RE = re.compile(r"\[\[[^\[\]|]*\|([^\[\]]*)\]\]")   # [[target|display]] -> display
LINK_PLAIN_RE = re.compile(r"\[\[([^\[\]]*)\]\]")             # [[target]] -> target
BOLD_RE = re.compile(r"'+")
TAG_RE = re.compile(r"<[^>]+>")
HEADING_RE = re.compile(r"^\s*={2,}\s*[^=\n]*?\s*={2,}\s*$", re.MULTILINE)

# odsek, ktorý ešte NIE JE obsah (šablóna, tabuľka, obrázok, …) – preskočí sa
NON_ABS_RE = re.compile(
    r"^\s*(\{\{|\{\||__|\[\[\s*(File|Image)\s*:|\[thumb|#redirect|#REDIRECT|<)",
    re.IGNORECASE)
MIN_ALPHA_IN_ABSTRACT = 30   # odsek musí mať aspoň toľko písmen, inak to nie je text

# --- attribúty zo stránky ----------------------------------------------
CATEGORY_RE = re.compile(r"\[\[\s*Category\s*:\s*([^\]\|#]+)", re.IGNORECASE)
# {{IUCNStatus|LC}} / {{IUCNStatus | LC | Least Concern}}
IUCN_TEMPLATE_RE = re.compile(r"IUCNStatus\s*(?:\{\{)?\s*\|+\s*([A-Z]{2})\b")
# {{Taxobox}} … | IUCNStatus = LC …   (starší fishbox štýl)
IUCN_FIELD_RE = re.compile(r"\|\s*IUCN\s*Status\s*=\s*([A-Z]{2})\b", re.IGNORECASE)
# moderný enwiki {{Taxobox}}: | status = LC | status_system = IUCN3.1
IUCN_TAXOBOX_RE = re.compile(r"\|\s*(?:status|IUCN)\s*=\s*([A-Z]{2})\b")
IUCN_CODES = {"EX", "EW", "CR", "EN", "VU", "NT", "LC", "DD", "NE"}
WIKILINK_RE = re.compile(r"\[\[(?!Category:|File:|Image:)", re.IGNORECASE)

MAX_ABSTRACT = 1200          # max znakov abstractu (QA potrebuje kus textu, nie článok)


def unescape_xml(value: str) -> str:
    """XML entity (&amp; &#39; ...) -> normálny text (titulky, wikitext)."""
    return html.unescape(value)


def extract_abstract(wikitext: str) -> str:
    """Prvý skutočný odsek článku, očistený REGEXMI od wiki markup šumu."""
    for para in wikitext.split("\n\n"):
        if not para.strip() or NON_ABS_RE.match(para):
            continue
        if sum(c.isalpha() for c in para) < MIN_ALPHA_IN_ABSTRACT:  # nadpisy/bodky nie sú abstract
            continue
        text = COMMENT_RE.sub(" ", para)
        text = REF_RE.sub(" ", text)
        for _ in range(6):                            # vnorené {{šablóny}}, zvonku dnu
            new = TEMPLATE_RE.sub(" ", text)
            if new == text:
                break
            text = new
        text = TABLE_RE.sub(" ", text)
        text = THUMB_RE.sub(" ", text)
        text = FILE_RE.sub(" ", text)
        text = HEADING_RE.sub(" ", text)
        text = _EXT_SPACED_RE.sub(r"\1", text)        # [http url text] -> text
        text = _EXT_BARE_RE.sub(" ", text)
        text = LINK_PIPE_RE.sub(r"\1", text)          # [[a|b]] -> b
        text = LINK_PLAIN_RE.sub(r"\1", text)         # [[a]] -> a
        text = BOLD_RE.sub("", text)                  # '''tučné'''
        text = TAG_RE.sub(" ", text)                  # zostávajúce HTML tagy
        text = re.sub(r"\s+", " ", text).strip()
        if len(text) > MAX_ABSTRACT:
            cut = text.rfind(" ", 0, MAX_ABSTRACT)    # orezať po slovnej hranici
            text = text[: cut if cut > 0 else MAX_ABSTRACT].rstrip(" ,;:") + "…"
        return text
    return ""


def extract_iucn(wikitext: str):
    """IUCN kód z infoboxu: {{IUCNStatus|LC}}, | IUCNStatus = LC, alebo
    moderný enwiki {{Taxobox}} tvar | status = LC (len známe kódy)."""
    m = IUCN_TEMPLATE_RE.search(wikitext) or IUCN_FIELD_RE.search(wikitext)
    if m:
        return m.group(1)
    for m in IUCN_TAXOBOX_RE.finditer(wikitext):      # generický "status" – over bielym listom
        if m.group(1) in IUCN_CODES:
            return m.group(1)
    return None


def extract_categories(wikitext: str):
    return [c.strip().replace("_", " ") for c in CATEGORY_RE.findall(wikitext)]


def parse_shard(shard_path: str, keep_text: bool = False):
    """Task: prečíta celý gzipnutý XML shard a vydá rows pre každú stránku.

    Volené whole-file (nie po riadkoch), lebo jedna wiki stránka = veľa
    riadkov; hranice stránky <page>...</page> nájdeme regexom v celom
    obsahu naraz. Shard je max ~64 MB nesbaleného XML => do RAM sa zmestí.

    keep_text=False (produkčný režim): wikitext NEDÁVA do row – ušetrí sa
    ~100 GB v cache/šmyčke. text_len sa počíta still z plného wikitextu.
    """
    with gzip.open(shard_path, "rt", encoding="utf-8", errors="replace") as fh:
        content = fh.read()

    for record in SPLIT_RE.split(content):
        if "<title>" not in record:
            continue                                  # prázdny medziblok / šum
        m_id = PAGE_ID_RE.search(record)
        m_ns = NS_RE.search(record)
        m_title = TITLE_RE.search(record)
        if not (m_id and m_ns and m_title):
            continue                                  # neplatná stránka -> preč
        m_red = REDIRECT_RE.search(record)
        m_text = TEXT_RE.search(record)
        wikitext = unescape_xml(m_text.group(1)) if m_text else ""
        ns = int(m_ns.group(1))

        # drahšie regexy (abstract, cat, iucn) len pre main namespace
        if ns == 0 and not m_red:
            abstract = extract_abstract(wikitext)
            iucn = extract_iucn(wikitext)
            categories = extract_categories(wikitext)
            links = len(WIKILINK_RE.findall(wikitext))
        else:
            abstract, iucn, categories, links = "", None, [], 0

        yield (
            int(m_id.group(1)),
            ns,
            unescape_xml(m_title.group(1)),
            m_red is not None,
            html.unescape(m_red.group(1)) if m_red else None,
            len(wikitext),
            abstract,
            iucn,
            categories,
            links,
            wikitext if keep_text else "",            # do DF len keď treba
        )


def ensure_hadoop_env() -> None:
    """Windows: Spark potrebuje winutils.exe + hadoop.dll (HADOOP_HOME/bin v PATH).

    Bez toho padá zápis do Parquet na UnsatisfiedLinkError NativeIO$Windows.
    Na Linuxi (cluster) funkcia nič nerobí.
    """
    hadoop_home = os.environ.get("HADOOP_HOME") or (
        r"C:\hadoop" if os.name == "nt" and Path(r"C:\hadoop\bin").is_dir() else None)
    if hadoop_home and os.name == "nt":
        os.environ["HADOOP_HOME"] = hadoop_home
        bin_dir = str(Path(hadoop_home) / "bin")
        if bin_dir.lower() not in os.environ.get("PATH", "").lower():
            os.environ["PATH"] = os.environ.get("PATH", "") + ";" + bin_dir


def main() -> int:
    from pyspark.sql import SparkSession
    from pyspark.sql.types import (ArrayType, BooleanType, IntegerType, LongType,
                                   StringType, StructField, StructType)

    schema_full = StructType([
        StructField("page_id", LongType(), False),
        StructField("ns", IntegerType(), False),
        StructField("title", StringType(), False),
        StructField("is_redirect", BooleanType(), False),
        StructField("redirect_target", StringType(), True),
        StructField("text_len", IntegerType(), False),
        StructField("abstract", StringType(), False),
        StructField("iucn_status", StringType(), True),
        StructField("categories", ArrayType(StringType()), False),
        StructField("link_count", IntegerType(), False),
        StructField("wikitext", StringType(), False),
    ])

    ensure_hadoop_env()

    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    keep_wikitext = "--keep-wikitext" in sys.argv
    if len(args) < 2:
        print(__doc__)
        return 1
    shards_dir, out_dir = Path(args[0]), Path(args[1])

    shards = sorted(glob.glob(str(shards_dir / "part-*.xml.gz")))
    if not shards:
        print(f"Chyba: v {shards_dir} nie sú žiadne part-*.xml.gz shardy")
        return 1

    spark = (SparkSession.builder
             .appName("VIS wiki regex extract (Krok 1+2)")
             .master("local[*]")                     # všetky jadrá = ilustrácia distribúcie
             .config("spark.driver.memory", "4g")
             .config("spark.ui.showConsoleProgress", "false")
             .getOrCreate())
    spark.sparkContext.setLogLevel("WARN")

    started = time.time()
    print(f"Shardov: {len(shards)}  (jeden shard = jeden task)")

    from pyspark import StorageLevel
    # DISK_ONLY: enwiki metadata bez wikitextu (~20 GB) sa do RAM nezmestia;
    # bez wikitextu v row je ale cache dostatočne malá a lacná na disk.
    # (Pozor: df.persist() bez úrovne = MEMORY_AND_DISK a s wikitextom v row
    #  by zaplavila disk – táto známa past bola príčinou prvého neúspechu.)
    rdd = (spark.sparkContext
           .parallelize(shards, numSlices=len(shards))
           .flatMap(lambda p: parse_shard(p, keep_wikitext)))
    df = spark.createDataFrame(rdd, schema_full)

    raw_dir = out_dir / "wiki_pages_raw"
    main_dir = out_dir / "wiki_main"
    red_dir = out_dir / "wiki_redirects"

    df = df.persist(StorageLevel.DISK_ONLY)          # jedno prechovávanie, viac filtrácií
    total = df.count()
    print(f"\nStránok spolu: {total}  ({time.time() - started:.1f} s)")

    print("\nRozdelenie podľa namespace (top 10):")
    df.groupBy("ns").count().orderBy("count", ascending=False).show(10, False)

    # uložiteľné: metadata všetkých stránok BEZ wikitextu
    df.drop("wikitext").write.mode("overwrite").parquet(str(raw_dir))

    main_cols = ["page_id", "title", "text_len", "abstract",
                 "iucn_status", "categories", "link_count"]
    if keep_wikitext:
        main_cols.append("wikitext")
    main_df = (df.filter((df.ns == 0) & (~df.is_redirect))
               .select(*main_cols).persist(StorageLevel.DISK_ONLY))
    red_df = (df.filter((df.ns == 0) & (df.is_redirect))
              .select(df.title.alias("from_title"),
                      df.redirect_target.alias("to_title")))

    n_main, n_red = main_df.count(), red_df.count()
    print(f"Články main namespace (bez redirectov): {n_main}")
    print(f"Presmerovania main namespace:          {n_red}")

    main_df.write.mode("overwrite").parquet(str(main_dir))
    red_df.write.mode("overwrite").parquet(str(red_dir))

    # --- metriky zaujímavých atribútov ----------------------------------
    from pyspark.sql import functions as F
    print("\nAtribúty main namespace:")
    main_df.agg(
        F.expr("sum(case when abstract <> '' then 1 else 0 end)").alias("s_abstractom"),
        F.expr("sum(case when iucn_status is not null then 1 else 0 end)").alias("s_IUCN"),
        F.expr("sum(case when size(categories) > 0 then 1 else 0 end)").alias("s_kategoriou"),
    ).show(1, False)

    print("Top IUCN statusy z infoboxov:")
    main_df.filter(main_df.iucn_status.isNotNull()) \
        .groupBy("iucn_status").count().orderBy("count", ascending=False) \
        .show(12, False)

    print("\nUkážka – články s IUCN kódom (náhľad):")
    main_df.filter(main_df.iucn_status.isNotNull()) \
        .select("title", "iucn_status", "link_count") \
        .orderBy("link_count", ascending=False).show(8, truncate=55)

    df.unpersist()
    main_df.unpersist()

    print("\nUložené Parquet:")
    for d in (raw_dir, main_dir, red_dir):
        print(f"  {d}")
    spark.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
