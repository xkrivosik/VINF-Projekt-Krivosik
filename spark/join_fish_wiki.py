"""
KROK 3 – JOIN: FishBase údaje × Wikipedia extrakcia (Spark).

Malá strana (fish_data.csv z 1. odovzdania, ~18 tis. riadkov) sa spája s
veľkou stranou (wiki_main / wiki_redirecty z KROKU 2 – milióny stránok).

Tri odôvodnené fázy joinu (každá rieši iný dôvod, prečo titulok nesedí):
  1. scientific_name == titulok článku
     – binomická nomenklatura je na enwiki bežný názov druhových článkov
       (Thunnus thynnus, Oreochromis niloticus, ...)
  2. scientific_name -> redirect -> článok
     – mnohé taxonomické názvy sú na wiki len presmerovania, dotiahneme
       cez wiki_redirecty na skutočný článok
  3. common_name == titulok (3a) / common_name -> redirect (3b)
     – bežné mená majú niekedy vlastné články (Nile tilapia), inokedy sú
       redirectom; slabšie mdulo ako binominka, preto až po fázach 1+2

Kľúče sa normalizujú REGEXOM (whitespace collapse) + lower.
Malá strana (fish, ~2 MB) sa pri joinoch vysiela BROADCAST-om – veľká strana
(wiki, milióny riadkov) tečie streamovo; fázy 2/3b potrebujú dva joiny,
preto aliasy (Spark inak hlási ambiguous self-join).

Výstupy (parquet):
    <out_dir>/fish_wiki_joined/     spojené páry fish↔wiki stránka + stage
    <out_dir>/fish_wiki_unmatched/  fish záznamy bez joinu (na dokumentáciu)

Metriky na konzolu:
    * koľko sa spojilo v každej fáze (odôvodnenie postupnosti)
    * POČET UNIKÁTNYCH WIKI STRÁNOK, ktoré sa podarilo spojiť (zadanie)
    * ukážka Broadcast Hash Joinu (malá strana) oproti Sort Merge Joinu
    * cross-check FishBase iucn_code vs wiki iucn_status

Použitie:
    python join_fish_wiki.py <fish_csv> <wiki_out_dir> <joined_out_dir>
        <wiki_out_dir> = adresár s wiki_main/ a wiki_redirects/ z KROKU 2
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wiki_extract import ensure_hadoop_env  # noqa: E402

WS_RE = r"\s+"                          # normalizácia medzier regexom


def norm(col):
    """SQL express: normalizácia join kľúča – lower, trim, regex collapse."""
    from pyspark.sql import functions as F
    return F.lower(F.regexp_replace(F.trim(col), WS_RE, " "))


OUT_COLS = ["id", "scientific_name", "common_name", "family", "iucn_code",
            "join_stage", "page_id", "title", "abstract", "iucn_status",
            "link_count"]


def main() -> int:
    from pyspark.sql import SparkSession, Window
    from pyspark.sql import functions as F

    if len(sys.argv) < 4:
        print(__doc__)
        return 1
    fish_csv = Path(sys.argv[1])
    wiki_dir = Path(sys.argv[2])
    out_dir = Path(sys.argv[3])
    for p in (wiki_dir / "wiki_main", wiki_dir / "wiki_redirects"):
        if not p.is_dir():
            print(f"Chyba: chýba {p} – spusti najprv wiki_extract.py")
            return 1

    ensure_hadoop_env()
    spark = (SparkSession.builder
             .appName("VIS join FishBase x Wikipedia (Krok 3)")
             .master("local[*]")
             .config("spark.ui.showConsoleProgress", "false")
             .getOrCreate())
    spark.sparkContext.setLogLevel("WARN")
    started = time.time()

    # --- malá strana: FishBase CSV (delimiter ';', UTF-8 BOM) --------------
    fish = (spark.read
            .option("delimiter", ";")
            .option("header", "true")
            .option("encoding", "UTF-8")
            .option("mode", "PERMISSIVE")
            .option("columnNameOfCorruptRecord", "_corrupt")
            .csv(str(fish_csv)))
    fish = fish.toDF(*[c.lstrip("\ufeff") for c in fish.columns])   # BOM fix
    fish = (fish.filter(F.col("scientific_name").isNotNull()
                        & (F.length(F.trim("scientific_name")) > 0))
            .withColumn("key_sci", norm(F.col("scientific_name")))
            .withColumn("key_com", norm(F.col("common_name")))
            .select("id", "scientific_name", "common_name", "family",
                    "iucn_code", "key_sci", "key_com")
            .persist())
    print(f"FishBase riadkov s vedeckým menom: {fish.count()}")

    # --- veľká strana: wiki extrakcia z KROKU 2 -----------------------------
    main_w = (spark.read.parquet(str(wiki_dir / "wiki_main"))
              .withColumn("key_title", norm(F.col("title")))
              .select(F.col("page_id"), F.col("title"), F.col("key_title"),
                      F.col("abstract"), F.col("iucn_status"),
                      F.col("link_count")))
    red_w = (spark.read.parquet(str(wiki_dir / "wiki_redirects"))
             .withColumn("key_from", norm(F.col("from_title")))
             .withColumn("key_to", norm(F.col("to_title")))
             .select(F.col("key_from"), F.col("key_to")))

    fish_cols = ["f.id", "f.scientific_name", "f.common_name", "f.family",
                 "f.iucn_code"]
    wiki_cols = ["m.page_id", "m.title", "m.abstract", "m.iucn_status",
                 "m.link_count"]

    joined_parts = []
    already = set()                     # id rýb už pripojených (driver, malé)

    # FÁZA 1: scientific_name == titulok (najsilnejšie mdulo, fish = broadcast)
    j1 = (main_w.alias("m")
          .join(F.broadcast(fish.alias("f")),
                F.col("m.key_title") == F.col("f.key_sci"), "inner")
          .select(*fish_cols, *wiki_cols,
                  F.lit("1_scientific_name").alias("join_stage")))
    joined_parts.append(j1)
    ids = [r["id"] for r in j1.select("f.id").distinct().collect()]
    already.update(ids)
    print(f"\nFáza 1 (vedecký názov == titulok):           {len(ids)}")

    # FÁZA 2: scientific_name -> redirect -> titulok
    rest = fish.filter(~F.col("id").isin(list(already)))
    r2 = (rest.alias("f")
          .join(red_w.alias("r"), F.col("f.key_sci") == F.col("r.key_from"),
                "inner")
          .join(main_w.alias("m"), F.col("r.key_to") == F.col("m.key_title"),
                "inner")
          .select(*fish_cols, *wiki_cols,
                  F.lit("2_sci_cez_redirect").alias("join_stage")))
    joined_parts.append(r2)
    ids = [r["id"] for r in r2.select("id").distinct().collect()]
    already.update(ids)
    print(f"Fáza 2 (vedecký názov ako redirect):          {len(ids)}")

    # FÁZA 3a: common_name == titulok
    rest = fish.filter(~F.col("id").isin(list(already)))
    j3a = (main_w.alias("m")
           .join(F.broadcast(rest.alias("f")),
                 F.col("m.key_title") == F.col("f.key_com"), "inner")
           .select(*fish_cols, *wiki_cols,
                   F.lit("3a_bezne_meno").alias("join_stage")))
    joined_parts.append(j3a)

    # FÁZA 3b: common_name -> redirect -> titulok
    j3b = (rest.alias("f")
           .join(red_w.alias("r"), F.col("f.key_com") == F.col("r.key_from"),
                 "inner")
           .join(main_w.alias("m"), F.col("r.key_to") == F.col("m.key_title"),
                 "inner")
           .select(*fish_cols, *wiki_cols,
                   F.lit("3b_bezne_meno_cez_redirect").alias("join_stage")))
    joined_parts.append(j3b)
    ids3 = [r["id"] for r in j3a.select("id").distinct().collect()]
    ids3b = [r["id"] for r in j3b.select("id").distinct().collect()]
    already.update(ids3)
    already.update(ids3b)
    print(f"Fáza 3a (bežné meno == titulok):              {len(ids3)}")
    print(f"Fáza 3b (bežné meno ako redirect):            {len(ids3b)}")

    joined = None
    for part in joined_parts:
        joined = part.select(*OUT_COLS) if joined is None else \
            joined.union(part.select(*OUT_COLS))
    joined = joined.distinct().persist()

    unmatched = fish.filter(~F.col("id").isin(list(already))).distinct()

    out_dir.mkdir(parents=True, exist_ok=True)
    joined.write.mode("overwrite").parquet(str(out_dir / "fish_wiki_joined"))
    unmatched.write.mode("overwrite").parquet(
        str(out_dir / "fish_wiki_unmatched"))

    # --- metriky pre zadanie -------------------------------------------------
    print("\n=== METRIKY ===")
    print("Spojených fish záznamov (rýb): ",
          joined.select("id").distinct().count())
    n_pages = joined.select("page_id").distinct().count()
    print(f"POČET UNIKÁTNYCH WIKI STRÁNOK SPOJENÝCH S FISHBASE: {n_pages}")
    print("Rozdelenie párov podľa fázy:")
    (joined.groupBy("join_stage").count()
     .orderBy("join_stage").show(truncate=False))
    print("Úplne prvé pripojenie stránky (1 stránka = 1 fáza):")
    (joined.withColumn("rn",
                       F.row_number().over(
                           Window.partitionBy("page_id")
                           .orderBy("join_stage")))
     .filter("rn == 1")
     .groupBy("join_stage").count().orderBy("join_stage").show(truncate=False))

    print("Spojené stránky s abstractom (kŕmi qa.py z 1. odovzdania):")
    joined.agg(
        F.expr("sum(case when abstract <> '' then 1 else 0 end)")
        .alias("riadky_s_abstractom"),
        F.count("*").alias("riadky_spolu"),
    ).show(1, False)

    # --- ukážka Broadcast Hash Join vs Sort Merge Join (zadanie: demo) ------
    # (simpleString je čisto plánovacia operácia – skús aj pri výpadku vlákien)
    try:
        demo = (main_w.alias("m")
                .join(F.broadcast(fish.alias("f")),
                      F.col("m.key_title") == F.col("f.key_sci"), "inner"))
        plan_bhj = demo._jdf.queryExecution().simpleString()
        print("Plán s F.broadcast(fish):   ",
              "BroadcastHashJoin" in plan_bhj and "BroadcastHashJoin [OK]"
              or "!! BHJ nie v pláne")
        spark.conf.set("spark.sql.autoBroadcastJoinThreshold", -1)
        demo_smj = (main_w.alias("m")
                    .join(fish.alias("f"),
                          F.col("m.key_title") == F.col("f.key_sci"), "inner"))
        plan_smj = demo_smj._jdf.queryExecution().simpleString()
        print("Plán bez broadcastu:         ",
              "SortMergeJoin" in plan_smj and "SortMergeJoin [OK]"
              or "!! SMJ nie v pláne")
        spark.conf.set("spark.sql.autoBroadcastJoinThreshold",
                       10 * 1024 * 1024)
    except Exception as e:            # plánovanie nie je podstatné pre výsledok
        print("  (demo join-plánu preskočené:", e, ")")

    # --- cross-check IUCN: FishBase vs Wikipedia ----------------------------
    print("Cross-check IUCN (FishBase iucn_code vs wiki iucn_status):")
    # biely list: scraper občas chytil do iucn_code aj odpadu (citácie…)
    IUCN_CODES = ["EX", "EW", "CR", "EN", "VU", "NT", "LC", "DD", "NE"]
    both = joined.filter(F.upper("iucn_code").isin(IUCN_CODES)
                         & F.col("iucn_status").isNotNull()
                         & F.upper("iucn_status").isin(IUCN_CODES))
    total_both = both.count()
    same = both.filter(F.upper("iucn_code") == F.upper("iucn_status")).count()
    print(f"  Párov s IUCN z oboch zdrojov: {total_both}, "
          f"zhoda: {same} ({100.0 * same / max(total_both, 1):.1f} %)")
    print("  Najčastejšie nezhody (FishBase -> wiki):")
    (both.filter(F.upper("iucn_code") != F.upper("iucn_status"))
     .groupBy(F.upper("iucn_code").alias("fb"),
              F.upper("iucn_status").alias("wiki"))
     .count().orderBy("count", ascending=False).show(10, False))

    print(f"\nHotovo za {time.time() - started:.1f} s; parquet v {out_dir}/")
    spark.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
