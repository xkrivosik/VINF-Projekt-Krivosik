r"""
KROK 1+2 (varianta B) – REGEX extrakcia wiki dumpu PRIAMO v Spark enginu.

Rozdiel oproti wiki_extract.py:
  wiki_extract.py       Spark len rozdeľuje prácu (1 shard = 1 task) a regexy
                        bežia v Python uzavretke (parse_shard) na workeri –
                        Spark do neho nevidí a nedá sa optimalizovať.
  wiki_extract_native.py  KAŽDÝ regex je Spark SQL výraz (regexp_extract /
                        regexp_replace / regexp_extract_all / rlike), teda beží
                        v JVM engine – Spark vidí celý plán, dokáže ho kodgenúť
                        a nevzniká žiadna Python serializácia funkcie.

Podmienka vstupu: shardy musia mať 1 wiki stránku = 1 RIADOK
(pripravené KROKOM 0b – spark/wiki_tolines.py). Dôvod: Spark číta text
PO RIADKOCH a whole-file režim sa v PySpark 4.3 nedá zapnúť (wholetext aj
separator možnosti sa ignorujú, SQL funkcia decompress neexistuje) –
detail a merania v README, oddiel „KNOWN LIMITS“.

Výstupná schéma aj HODNOTY sú ZÁMERNE 1:1 s wiki_extract.py, takže
join_fish_wiki.py funguje bez zmeny. Robota je overená nad simplewiki
(562 214 stránok): wiki_pages_raw aj wiki_main 100 % totožné riadok po
riadku, wiki_redirects ako množina zhodná, a join nad týmto výstupom dáva
tieto isté riadky. Overuje to
    python test_native_extract.py      (extrakcia)
    python test_native_join.py         (nadväzujúci join)

Pozor na dialekt: Spark používa java.util.regex, NIE python re.
  re.DOTALL      -> (?s)  na začiatku vzoru    (rovnako (?i), (?m))
  spätná referencia v nahradzovaní je $1, nie \1
  + ďalšie dva zádrhel (Unicode \s a entity) – vidia sa v blokoch nižšie.

Použitie:
    python wiki_extract_native.py <lines_shards_dir> <out_dir> [--keep-wikitext]
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wiki_extract import ensure_hadoop_env          # Windows winutils self-heal

# =====================================================================
#  REGEXY – Java dialekt, 1:1 s konštantami v wiki_extract.py
#
#  Pozor na dva rozdiely Java regex vs. python re, ktoré sme museli
#  osetrit, aby boli vysledky totozne:
#   a) re.DOTALL/IGNORECASE/MULTILINE -> priznakove skupiny (?s)(?i)(?m)
#   b) \s v Jave znamena IBA [ \t\n\x0B\f\r], kym python re \s je
#      Unicode-vedomy (zahrna napr. U+00A0 anielen a U+202F narrow
#      no-break space). Stac by jedno "&nbsp;" vo wikitexte a abstract
#      by sa cistil inak, preto VSETKY vzory pouziju explicitnu triedu
#      Unicode bielych znakov (_W / _WS_INNER) namiesto \s.
# =====================================================================

# Unicode biely znak = to, co v Pythone znamena \s pre str (isspace).
# PISEME \uXXXX ESCAPES, NIE \x{...}: Spark 4.3 \x{...} v znakovej triede
# ticho NEodpovedá (a samotné range zahodí chybovou hláškou), takže by sa
# abstracty nečistili a výsledky by boli pomýlené bez varovania.
_WS_INNER = (r"\u0009\u000A\u000B\u000C\u000D\u001C\u001D\u001E\u001F\u0020"
             r"\u0085\u00A0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006"
             r"\u2007\u2008\u2009\u200A\u2028\u2029\u202F\u205F\u3000")
_W = f"[{_WS_INNER}]"                  # "biely znak"
_NW = f"[^{_WS_INNER}]"                # "nie biely znak" (nahradza \S / [^\s])

# --- štruktúra stránky (XML) ------------------------------------------
R_PAGE_ID = r"<id>(\d+)</id>"                     # prvý <id> = page id
R_NS = r"<ns>(-?\d+)</ns>"
R_TITLE = r"(?s)<title>(.*?)</title>"
R_REDIRECT = f"<redirect{_W}+title=\"([^\"]*)\""
R_TEXT = r"(?s)<text[^>]*>(.*?)</text>"

# --- čistenie abstractu ------------------------------------------------
R_COMMENT = r"(?s)<!--.*?-->"
R_REF = r"(?s)<ref[^>]*>.*?</ref>|<ref[^>]*/>"
R_TEMPLATE = r"\{\{[^{}]*\}\}"                    # iteratívne, zvonku dnu
R_TABLE = f"(?sm)^\\{{\\|.*?\\|\\}}"
R_FILE = f"(?i)\\[\\[{_W}*(?:File|Image){_W}*:[^\\]]*\\]\\]"
R_THUMB = (f"\\[{_W}*thumb\\[[^\\]]*\\]\\[[^\\]]*\\][^\\]]*\\]"
           f"|\\[\\[thumb[^\\]]*\\]\\]")
R_EXT_DESC = f"\\[https?://[^{_WS_INNER}\\]]+{_W}+([^\\]]*)\\]"   # [url text] -> text
R_EXT_BARE = r"\[https?://[^\]]+\]"
R_LINK_PIPE = r"\[\[[^\[\]|]*\|([^\[\]]*)\]\]"    # [[a|b]] -> b
R_LINK_PLAIN = r"\[\[([^\[\]]*)\]\]"              # [[a]] -> a
R_BOLD = r"'+"
R_TAG = r"<[^>]+>"
R_HEAD = f"(?m)^{_W}*={{2,}}{_W}*[^=\\n]*?{_W}*={{2,}}{_W}*$"
R_NONABS = (f"(?i)^{_W}*(\\{{\\{{|\\{{\\||__|\\[\\[{_W}*(File|Image){_W}*:|"
            f"\\[thumb|#redirect|<)")
R_NONLETTER = r"[^\p{L}]"                         # "nie je písmeno" (Java \p{L})
R_WS = f"{_W}+"                                   # collapse bielych znakov
R_TRAIL_WORD = f"{_W}*(?:{_NW}*)$"                # posledné slovo (orez abstractu)

# --- atribúty zo stránky -----------------------------------------------
R_CATEGORY = f"(?i)\\[\\[{_W}*Category{_W}*:{_W}*([^\\]\\|#]+)"
R_IUCN_TPL = f"IUCNStatus{_W}*(?:\\{{\\{{)?{_W}*\\|+{_W}*([A-Z]{{2}})\\b"
R_IUCN_FIELD = f"(?i)\\|{_W}*IUCN{_W}*Status{_W}*={_W}*([A-Z]{{2}})\\b"
R_IUCN_TAXO = f"\\|{_W}*(?:status|IUCN){_W}*={_W}*([A-Z]{{2}})\\b"
R_WIKILINK = r"(?i)\[\[(?!Category:|File:|Image:)"

IUCN_CODES = ["EX", "EW", "CR", "EN", "VU", "NT", "LC", "DD", "NE"]

MIN_ALPHA = 30          # odsek musí mať aspoň toľko písmen
MAX_ABSTRACT = 1200     # max znakov abstractu
TEMPLATE_ITERS = 6      # toľko iterácií odstraňovania vnorených šablón
SENTINEL = "\x01"       # newline vnútri stránky (KROK 0b)


# =====================================================================
#  pomocníci – všetko sú Column výrazy, žiadna Python funkcia nad riadkom
# =====================================================================

def _sub(col, pattern, repl=" "):
    from pyspark.sql import functions as F
    return F.regexp_replace(col, F.lit(pattern), F.lit(repl))


def _first_group(col, pattern):
    """Prvé zhodenie vzoru, capture group 1 ('' ak vzor nesedí)."""
    from pyspark.sql import functions as F
    col = F.col(col) if isinstance(col, str) else col
    return F.call_function("regexp_extract", col, F.lit(pattern), F.lit(1))


def _all_groups(col, pattern, idx=1):
    """Všetky zhodenia ako pole (idx=0 celý vzor, 1.. capture groupy)."""
    from pyspark.sql import functions as F
    return F.call_function("regexp_extract_all", col, F.lit(pattern), F.lit(idx))


def _rlike(col, pattern):
    """Hľadanie vzoru v reťazci (Java regex). Cez call_function, lebo
    Column.rlike() v PySpark 4 očakáva čisté str, nie Column."""
    from pyspark.sql import functions as F
    return F.call_function("rlike", col, F.lit(pattern))


_AMP_GUARD = "\x02"       # dočasne chráni &amp; pred druhotným dekódovaním


def _trim_ws(col):
    """strip() ako Python: Java/Spark trim() ostriha len medzery, nie \\n/\\t.
    Ostrihneme preto explicitne Unicode biele znaky na oboch koncoch."""
    from pyspark.sql import functions as F
    return F.regexp_replace(col, F.lit(f"(?s)^[{_WS_INNER}]+|[{_WS_INNER}]+$"),
                            F.lit(""))


def xml_unescape(col):
    """XML entity -> text, ekvivalent html.unescape pre entity, ktoré sa
    v dumpoch vyskytujú. Dve podmienky správnosti:

    1. &amp; sa nesmie dekódovať spolu s ostatnými – inak by '&amp;#39;'
       skončilo ako ' namiesto správneho '&#39;'. Preto sa najprv
       schová za strážny znak a až na konci vráti ako '&'.
    2. MediaWiki pis číselné entity aj s nulou ('&#039;), preto je vzor
       r'&#0*39;' a nie literal '&#39;'.
    """
    from pyspark.sql import functions as F
    # &amp MUSI ist ako prvy a do strazneho znaku – inak by sa '&amp;lt;'
    # rozkódovalo na '<' namiesto správneho '&lt;' (dve pasy namiesto jedného)
    col = F.regexp_replace(col, F.lit(r"&amp;?"), F.lit(_AMP_GUARD))
    for ent, ch in ((r"&lt;?", "<"), (r"&gt;?", ">"),
                    (r"&quot;?", '"'), (r"&apos;", "'")):
        col = F.regexp_replace(col, F.lit(ent), F.lit(ch))
    col = F.regexp_replace(col, F.lit(r"&#0*39;?"), F.lit("'"))
    col = F.regexp_replace(col, F.lit(r"&#0*34;?"), F.lit('"'))
    return F.replace(col, F.lit(_AMP_GUARD), F.lit("&"))


def abstract_expr(wikitext):
    """Prvý skutočný odsek, očistený REGEXMI od wiki markupu.

    Výber odseku je higher-order funkcia filter() nad polom odsekov –
    to isté čo Python slučka 'prejde odseky, kým nájde prvý platný'.
    """
    from pyspark.sql import functions as F

    paras = F.split(wikitext, "\n\n")
    valid = F.filter(
        paras,
        lambda p: (F.length(F.trim(p)) > 0)
        & (~_rlike(p, R_NONABS))
        & (F.length(F.regexp_replace(p, F.lit(R_NONLETTER), F.lit(""))) >= MIN_ALPHA))
    first = F.when(F.size(valid) > 0, valid.getItem(0)).otherwise(F.lit(""))

    t = first
    t = _sub(t, R_COMMENT)
    t = _sub(t, R_REF)
    for _ in range(TEMPLATE_ITERS):               # vnorené {{šablóny}}
        t = _sub(t, R_TEMPLATE)
    t = _sub(t, R_TABLE)
    t = _sub(t, R_THUMB)
    t = _sub(t, R_FILE)
    t = _sub(t, R_HEAD)
    t = _sub(t, R_EXT_DESC, "$1")
    t = _sub(t, R_EXT_BARE)
    t = _sub(t, R_LINK_PIPE, "$1")
    t = _sub(t, R_LINK_PLAIN, "$1")
    t = _sub(t, R_BOLD, "")
    t = _sub(t, R_TAG)
    t = F.trim(_sub(t, R_WS))
    # orezať po slovnej hranici, zbaviť sa koncového interpunkcie
    # (Python: text[:cut].rstrip(" ,;:") + "…") a pridať elipsu
    cut = _sub(F.regexp_replace(F.substring(t, 1, MAX_ABSTRACT),
                                F.lit(R_TRAIL_WORD), F.lit("")),
               r"[ ,;:]+$", "")
    return F.when(F.length(t) <= F.lit(MAX_ABSTRACT), t) \
           .otherwise(F.concat(cut, F.lit("…")))


def iucn_expr(wikitext):
    """IUCN kód: dva presné vzory, potom generický 'status' overený
    bielym listom (poradie ako Python: prvý zásah vyhráva)."""
    from pyspark.sql import functions as F

    codes = F.array(*[F.lit(c) for c in IUCN_CODES])
    generic = F.filter(_all_groups(wikitext, R_IUCN_TAXO, 1),
                       lambda c: F.array_contains(codes, c))
    a = _first_group(wikitext, R_IUCN_TPL)
    b = _first_group(wikitext, R_IUCN_FIELD)
    return (F.when(a != F.lit(""), a)
            .when(b != F.lit(""), b)
            .when(F.size(generic) > 0, generic.getItem(0))
            .otherwise(F.lit(None)))


def categories_expr(wikitext):
    from pyspark.sql import functions as F
    raw = _all_groups(wikitext, R_CATEGORY, 1)
    return F.transform(raw, lambda c: F.regexp_replace(_trim_ws(c),
                                                      F.lit("_"), F.lit(" ")))


def link_count_expr(wikitext):
    from pyspark.sql import functions as F
    return F.size(_all_groups(wikitext, R_WIKILINK, 0))


# =====================================================================
#  pipeline
# =====================================================================

def build_pages_df(spark, lines_dir):
    """Celá extrakcia ako jeden DataFrame plán – regexy bežia v JVM."""
    from pyspark.sql import functions as F

    # citame CELY adresar; subory zacinajuce na '_'/'.' Spark preskoci,
    # takže _manifest.json sa do DataFrame nedostane
    raw = spark.read.text(str(lines_dir))
    rec = raw.select(F.translate("value", SENTINEL, "\n").alias("rec"))

    # --- vrstva A: rozobratie XML štruktúry ----------------------------
    pages = (rec
             .filter(F.col("rec").contains("<title>"))
             .withColumn("page_id", _first_group("rec", R_PAGE_ID).cast("bigint"))
             .withColumn("ns", _first_group("rec", R_NS).cast("int"))
             .withColumn("title", xml_unescape(_first_group("rec", R_TITLE)))
             .withColumn("redirect_target",
                         xml_unescape(_first_group("rec", R_REDIRECT)))
             .withColumn("is_redirect", _rlike("rec", R_REDIRECT))
             .withColumn("wikitext", xml_unescape(_first_group("rec", R_TEXT)))
             # <id>/<ns>/<title> musia existovat – neplatny blok zahodime
             # (cast "" -> bigint je NULL, takže tento filter pokryje aj prázdny id)
             .filter(F.col("page_id").isNotNull() & F.col("ns").isNotNull())
             .withColumn("redirect_target",
                         F.when(F.col("is_redirect"), F.col("redirect_target"))
                         .otherwise(F.lit(None))))

    # --- vrstva B: atribúty (drahé regexy len pre ns=0 bez redirectu) --
    main = (F.col("ns") == 0) & (~F.col("is_redirect"))
    pages = (pages
             .withColumn("text_len", F.length("wikitext"))
             .withColumn("abstract", F.when(main, abstract_expr(F.col("wikitext")))
                                      .otherwise(F.lit("")))
             .withColumn("iucn_status", F.when(main, iucn_expr(F.col("wikitext"))))
             .withColumn("categories", F.when(main, categories_expr(F.col("wikitext")))
                                        .otherwise(F.array()))
             .withColumn("link_count", F.when(main, link_count_expr(F.col("wikitext")))
                                        .otherwise(F.lit(0)))
             .drop("rec"))
    return pages


def main() -> int:
    from pyspark.sql import SparkSession

    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    keep_wikitext = "--keep-wikitext" in sys.argv
    if len(args) < 2:
        print(__doc__)
        return 1
    lines_dir, out_dir = Path(args[0]), Path(args[1])

    ensure_hadoop_env()
    spark = (SparkSession.builder
             .appName("VIS wiki REGEX extract v JVM (Krok 1+2, native)")
             .master("local[*]")
             .config("spark.driver.memory", "6g")
             .config("spark.ui.showConsoleProgress", "false")
             .getOrCreate())
    spark.sparkContext.setLogLevel("WARN")
    started = time.time()

    pages = build_pages_df(spark, lines_dir)

    raw_cols = ["page_id", "ns", "title", "is_redirect", "redirect_target",
                "text_len", "abstract", "iucn_status", "categories", "link_count"]
    main_cols = raw_cols + (["wikitext"] if keep_wikitext else [])

    from pyspark import StorageLevel
    pages = pages.persist(StorageLevel.DISK_ONLY)
    total = pages.count()
    print(f"\nStranok spolu: {total}  ({time.time() - started:.1f} s)")

    out_dir.mkdir(parents=True, exist_ok=True)
    (pages.select(*raw_cols).write.mode("overwrite")
     .parquet(str(out_dir / "wiki_pages_raw")))

    is_main = (pages.ns == 0) & (~pages.is_redirect)
    main_df = pages.filter(is_main).select(*main_cols).persist(StorageLevel.DISK_ONLY)
    red_df = (pages.filter((pages.ns == 0) & pages.is_redirect)
              .select(pages.title.alias("from_title"),
                      pages.redirect_target.alias("to_title")))

    n_main, n_red = main_df.count(), red_df.count()
    print(f"Cianky main namespace (bez redirectov): {n_main}")
    print(f"Presmerovania main namespace:          {n_red}")

    main_df.write.mode("overwrite").parquet(str(out_dir / "wiki_main"))
    red_df.write.mode("overwrite").parquet(str(out_dir / "wiki_redirects"))

    from pyspark.sql import functions as F
    print("\nAtributy main namespace:")
    main_df.agg(
        F.expr("sum(case when abstract <> '' then 1 else 0 end)").alias("s_abstractom"),
        F.expr("sum(case when iucn_status is not null then 1 else 0 end)").alias("s_IUCN"),
        F.expr("sum(case when size(categories) > 0 then 1 else 0 end)").alias("s_kategoriou"),
        F.expr("sum(case when link_count > 0 then 1 else 0 end)").alias("s_linkom"),
    ).show(1, False)

    print(f"\nVysledok za {time.time() - started:.1f} s; parquet v {out_dir}")
    spark.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
