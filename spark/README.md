# 2.+3. fáza projektu VIS – Wikipedia dump → Spark distribučná REGEX extrakcia → JOIN s FishBase → Lucene index

Nadväzuje na 1. odovzdanie (koreň projektu: scraper + regex extractors + TF-IDF QA
nad FishBase). Ciele tejto fázy zo zadania:

1. data z vlastnej extrakcie spracovať aj cez **Apache Spark**
2. wiki dump (Wikipedia) spracovať **REGEXmi**
3. **odôvodnený join** vlastných dát (FishBase) s wiki údajmi
4. zistiť **počet unikátnych wiki stránok** spojených s našimi dátami
5. identifikovať **zaujímavé atribúty** wiki stránok

Ciele 3. fázy: hotový Spark kód (wiki+extrakt+join), **návrh a implementácia
indexu pomocou PyLucene**, odôvodnenie polí indexu, zapojenie indexu do
aplikácie, porovnanie dopytov starý vs. nový index, typy dopytov
(Boolean AND/OR, Range, Phrase, Fuzzy) – viz **KROK 5** na konci tohto súboru.

## Prostredie (overené)

- Python 3.14, Java 25 (Temurin), **PySpark 4.3.0**
  (Spark 4.3 beží na Java 17/21/25 a Python 3.11+ – sedí bez inštalácie ďalších vecí)
- inštalácia: `pip install pyspark`
- **Windows:** Spark vyžaduje `winutils.exe` + `hadoop.dll` (bez nich padá
  zápis Parquet na `UnsatisfiedLinkError NativeIO$Windows`):
  ```powershell
  # C:\hadoop\bin\{winutils.exe,hadoop.dll} + HADOOP_HOME=C:\hadoop + C:\hadoop\bin v PATH
  # (zdroj: github.com/cdarlint/winutils, hadoop-3.3.6)
  ```
  `wiki_extract.py::ensure_hadoop_env()` to nastaví aj sám, ak existuje `C:\hadoop`.

## Prečo fáza 0 (ingest), nie priamo Spark nad bz2

MediaWiki dump je jeden `.xml.bz2` prúd. BZ2 sa nedá splitnúť (nie je možné
začať dekódovať z ľubovoľného bajtu), takže by Spark mal na celý ~118 GB
rozbalený XML **jeden task** – žiadna distribúcia. Navyše rozbalený enwiki XML
by sa nezmestil na disk (~4,6× oproti bz2).

`wiki_ingest.py` preto streamovo (bz2 → RAM → shard, nikdy nie plný XML na
disku) rozreže dump presne po hraniciach stránok `</page>` na gzipnuté shary
surové XML. Každý shard = jeden split pre Spark, žiadna stránka nepretrháva
hranicu shardov. Rez je **deterministický** (závisí len od bajtov dumpu),
preto sa prerušený ingest dá bezpečne spustiť znova – hotové shardy sa
preskočia (kontrola veľkosťou gz), poškodené prepíšu.

## Pipeline (KROK 0 → 4)

```
enwiki-latest-pages-articles.xml.bz2  (25,8 GB; simplewiki = dev dáta)
        |  python spark/wiki_ingest.py DUMP <shards_dir> [64]        KROK 0
        v
<shards_dir>/part-00000.xml.gz …         (surové XML, rezané po </page>)
        |  python spark/wiki_extract.py <shards_dir> <out_dir>       KROK 1+2
        v   PySpark: 1 shard = 1 task, REGEX extrakcia (žiadny XML parser)
        |   -- alternatíva „varianta B“: KROK 0b wiki_tolines.py a potom
        v   wiki_extract_native.py – REGEXy bežia priamo v JVM engine
<out_dir>/wiki_pages_raw/    všetky stránky: page_id, ns, title, is_redirect,
                             redirect_target, text_len          (malé, bez wikitextu)
<out_dir>/wiki_main/         ns=0 články + abstract, iucn_status, categories,
                             link_count
<out_dir>/wiki_redirects/    ns=0 redirecty from_title→to_title
        |  python spark/join_fish_wiki.py fish_data.csv \      KROK 3
        |      <out_dir> <joined_dir>
        v   3-fázový odôvodnený join (malá strana = BROADCAST)
<joined_dir>/fish_wiki_joined/     fish↔wiki páry + join_stage
<joined_dir>/fish_wiki_unmatched/  nespojené ryby (hraničný jav, na dokumentáciu)
        |  python qa_wiki.py wiki "Northern pike"                    KROK 4
        v   most nad 1. odovzdaním: odpoveď qa.py + wiki abstract + IUCN porovnanie
```

### REGEX atribúty extrahované z wikitextu (`wiki_main`)

- `abstract` – prvý skutočný odsek (o 6+ regex krokov o čistenie: šablóny,
  refs, obrázky, tabuľky, `[[odkazy|display]]`, HTML) → kŕmi `qa_wiki.py`
- `iucn_status` – IUCN kód (LC/NT/VU/EN/CR/EX/EW/DD/NE) z infoboxu
  (`{{IUCNStatus|LC}}`, `| IUCNStatus = LC`, moderný `| status = LC` z {{Taxobox}})
  → cross-check proti FishBase `iucn_code`
- `categories` – pole `[[Category:...]]` → taxonómia / common-name spárovanie
- `link_count` – počet wikilinkov = popularita/obsahová bohatosť stránok

### Join (KROK 3) – tri odôvodnené fázy

Malá strana = FishBase (~2 MB v pamäti, 13 764 rýb), veľká = wiki (7,2 mil.
článkov + 12 mil. redirectov). Kľúče normalizované regexom (whitespace
collapse) + lower. Každá fáza rieši iný dôvod nesúladu a pripája len
zatiaľ nepripojené ryby (`left_anti`):

| Fáza | Kľúč | Odôvodnenie |
|---|---|---|
| 1 | `scientific_name` == titulok | binomická nomenklatura je na enwiki bežný názov druhových článkov |
| 2 | sci. názov → `wiki_redirects` → článok | mnohé taxonómické názvy sú len presmerovania (synonymá) |
| 3a/3b | `common_name` == titulok / cez redirect | bežné mená majú vlastné články alebo sú redirectom; slabšie mdulo, preto až po 1+2 |

Demo distribúcie: `F.broadcast(fish)` → v pláne `BroadcastHashJoin`; po
vypnutí `autoBroadcastJoinThreshold` → `SortMergeJoin`.

## Varianta B: REGEXy priamo v JVM engine (`wiki_extract_native.py`)

`wiki_extract.py` je „varianta A“: Spark rozdeľuje prácu po shardoch, ale
každý regex beží v Python uzavretke `parse_shard`, ktorú Spark len prepraví
na worker. Do vnútra nevidí, preto ju nemôže optimalizovať (žiadny codegen,
žiadne zlučenie passov) a každá poloha = Python interpret.

Varianta B je tá istá extrakcia prepísaná do **Spark SQL výrazov** –
`regexp_extract`, `regexp_replace`, `regexp_extract_all`, `rlike`,
higher-order `filter`/`transform`. Všetok regex text teda beží v Jave
(`java.util.regex`) ako súčasť physical planu.

```
<shards_dir>/part-*.xml.gz                     (z KROKU 0, 1 stránka = N riadkov)
        |  python spark/wiki_tolines.py <shards_dir> <lines_dir>     KROK 0b
        v   1 wiki stranka = 1 RIADOK (newline vnútri stránky -> sentinel U+0001)
<lines_dir>/part-*-lines.txt.gz
        |  python spark/wiki_extract_native.py <lines_dir> <out_dir> KROK 1+2 (B)
        v   regexy ako SQL vyrazy; vystup Schema 1:1 s variantou A
<out_dir>/wiki_pages_raw/ + wiki_main/ + wiki_redirects/             (aj pre KROK 3)
```

Prečo existuje KROK 0b (merané, nie dekorácia): Spark text reader číta
**po riadkoch**. Skúšali sme tri spôsoby, ako dostať celú stránku do jedného
riadka bez Python parsovania, a v PySparku 4.3 (našom buildi) všetky zlyhali:

| Pokus | Výsledok |
|---|---|
| `spark.read.text(...).option("wholetext", true)` | možnosť sa **ignoruje** – 919 075 riadkov zo 1 súboru (skúsené s `.gz` aj s čistým textom) |
| `.option("separator", "</page>")` | tiež sa **ignoruje** (rovnaký počet riadkov) |
| `format("binaryFile")` + `decompress(bytes,'gzip')` | `binaryFile` funguje (1 riadok = 1 súbor), ale `decompress`/`try_decompress` v 4.3 **neexistuje** (`UNRESOLVED_ROUTINE`) |

Čiže najlacnejší správny postup je upraviť vstup tak, aby jedna stránka
bola jeden riadok – a na tom je riadkový text-reader stavaný.
KROK 0b stránky **neparsuje** (žiadne regexy na atribúty), len prepíše
newline vnútri stránky na `U+0001`; Spark ho vráti lacným `translate()`.

### Výsledky varianty B (simplewiki dev dáta, 26 shardov)

| Meta | Hodnota |
|---|---|
| KROK 0b `wiki_tolines.py` | 26 shardov → 562 214 riadkov (=stránok) za **37 s** |
| KROK 1+2 varianta B | 562 214 stránok, 285 478 článkov + 115 214 redirectov; **166,5 s** proces (158,0 s vnútri skriptu) |
| Varianta A na tom istom vstupe | **72,4 s** proces; fáza `persist + count` 48,7 s proti 145,1 s (B) – B je **~2,3× pomalšia** |
| `wiki_pages_raw` | **562 214 / 562 214 riadkov 100 % totožných** s variantou A |
| `wiki_main` | **285 478 / 285 478 riadkov 100 % totožných** (abstract, iucn, categories, link_count) |
| `wiki_redirects` | 115 214 dvojíc, ako množina zhodné (0 len na jednej strane) |
| KROK 3 join nad výstupom B | 51,7 s; `fish_wiki_joined` 271 + `fish_wiki_unmatched` 13 500 riadkov, **všetky riadky identické** s variantou A |

Časy sú z jedného meracieho sedenia (cez `measure_times.ps1`, obe bežali po
sebe na rovnakom stroji), nie z rôznych behov.

Prečo je B pomalšia (a prečo sa aj tak oplatí ju ukázať): čistenie abstractu
je 16 za sebou idúcich `regexp_replace` a každý z nich je samostatný celý pass
nad reťazcom + allocácia nového reťazca navyše. Python verzia robí tie isté
passy, len medzivýsledky drží v jednom lokálnom reťazci, takže okolo toho
nevznikne 16 stĺpcov plánu. Varianta B zase nemá žiadnu Python serializáciu
funkcie, celá regex práca je viditeľná v DAG (fyzický plán, Spark UI) a na
clustri sa jej práca delí automaticky po riadkoch, nie po shardoch.

Overenie totožnosti (spustiteľné, obe vracajú 0 pri zhode):

```powershell
python spark\test_native_extract.py          # data/wiki/out vs. data/wiki/out_native
python spark\test_native_join.py             # joined_simple vs. joined_native
```

## Príkazy

```powershell
# 0) rozrezanie dumpu na shary (ingest, resume-safe)
python spark\wiki_ingest.py data\wiki\dumps\enwiki-latest-pages-articles.xml.bz2 data\wiki\enwiki_shards 64

# 1+2) distribučná REGEX extrakcia (PySpark UI na http://localhost:4040)
python spark\wiki_extract.py data\wiki\enwiki_shards data\wiki\enwiki_out

# 0b) príprava "1 stránka = 1 riadok" pre extrakciu REGEXMI priamo v JVM
python spark\wiki_tolines.py data\wiki\enwiki_shards data\wiki\enwiki_shards_lines

# 1+2 varianta B) to isté, len regexy bežia v Spark SQL (JVM), nie v Pythone
python spark\wiki_extract_native.py data\wiki\enwiki_shards_lines data\wiki\enwiki_out_native

# 3) join FishBase x wiki (3 fázy + BHJ demo + IUCN cross-check)
python spark\join_fish_wiki.py fish_data.csv data\wiki\enwiki_out data\wiki\enwiki_joined

# 4) most nad QA 1. odovzdania
python qa_wiki.py wiki "Northern pike"
python qa_wiki.py diet "Northern pike"      # deleguje na pôvodnú qa.py

# testy
python spark\test_extract.py                # regex extrakcia (bez Sparku)
python spark\test_resume.py                 # determinizmus + resume ingestu
python spark\test_native_extract.py         # varianta A vs. B (regexy v JVM)
python spark\test_native_join.py            # join nad vystupom varianty B
python spark\measure_times.ps1              # A/B/casove porovnanie (prepina out dirs)
```

## Výsledky (enwiki, bežalo na lokálnom `local[*]`)

| Meta | Hodnota |
|---|---|
| Vstup | `enwiki-latest-pages-articles.xml.bz2`, 25 800 511 704 B (overené voči Content-Length) |
| KROK 0 ingest | 25 932 219 stránok → 1 767 shardov, ~1 h (resume prevzal 1 666 shardov) |
| KROK 1+2 extract | 47,5 min; ns=0: 7 249 099 článkov + 12 065 403 redirectov |
| „Zaujímavé" atribúty | abstract 96,4 %, kategórie 94,0 %, IUCN 78 732 článkov (LC 42 292, VU 9 536, EN 8 012, DD 7 787, NT 5 205, CR 4 575, EX 1 131, NE 111, EW 83) |
| KROK 3 join | 169 s; 10 091/13 764 rýb (73,3 %) – fázy 1: 4 922, 2: 4 966, 3a: 101, 3b: 129 |
| **Unikátne wiki stránky spojené s FishBase** | **9 957** |
| IUCN cross-check | 7 682 porovnateľných dvojíc, **zhoda 98,8 %** |
| Parquet výstupy | `enwiki_out` 4,85 GB + `enwiki_joined` (malé); shary 41,6 GB po overení zmazané |

## KNOWN LIMITS / poznámky

- ingest zahodí len koncový tag `</mediawiki>` (žiadny obsah stránky) –
  overené testom: zlepenie shardov = prefix originálneho XML, každý shard
  končí `</page>` a počty `<page>`/`</page>` v shardi sedia.
- `compresslevel=1` pri shardoch = rýchlosť I/O; shardy sú medziprodukt
  (po overení extractu zmazané – dá sa znova vygenerovať z bz2).
- `wiki_extract.py`/`join_fish_wiki.py` používajú `local[*]` – na ilustráciu
  distribúcie (Spark UI, stage/tasky); na clustri sa mení len `--master`.
- `--keep-wikitext` uloží do `wiki_main` aj celý wikitext – len na simplewiki
  vývoj; pri enwiki by to bolo ~100 GB navyše.
- **Past, na ktorej prvý enwiki extract zomrel:** `parse_shard` pôvodne vracal
  wikitext v KAŽDEJ row a `df.persist()` (Dataset default = MEMORY_AND_DISK)
  sa snažil cacheovať ~118 GB. Riešenie: bez `--keep-wikitext` sa wikitext do
  DF nedostane vôbec (`keep_text` parameter) a cache je explicitne
  `StorageLevel.DISK_ONLY`.
- **Join: ambiguous self-join** – opätovné použitie tej istej DF v viacerych
  joinoch v jednom pláne Spark odmietne; riešenie = aliasy (`as("f"/"r"/"m")`)
  a deduplikácia už-pripojených id na driveri (malá množina).
- FishBase `iucn_code` obsahuje aj šum zo scrapera (citácie namiesto kódu) –
  cross-check filtruje bielym listom IUCN kódov.
- Dlhé behy spúšťať detached (`Start-Process`), nie cez wrapper s `> log 2>&1`:
  PowerShell pri chyba-záznamoch z stderr dokáže wrapper ukončiť skôr ako beh
  (a `python.exe` z WindowsApps je len alias-stub, skutočný Python je dieťa).
- Exit code 1 pri `pyspark` na Windows = neškodný taskkill noise pri shutdowne
  JVM; rozhoduje obsah stdout.
- Windows konzola cp1250: tlačiť len ASCII/cp1250-safe znaky (žiadne ✓).
- **Varianta B (regexy v JVM) – miera prekvapení z Java regexu.** Všetky
  body nižšie sme dostali z porovnávacieho testu, nie z dokumentácie;
  bez `test_native_extract.py` by sme o väčšine z nich nevedeli, lebo
  Spark pri nich **nevaruje** a výsledok vyzerá ako funkčný:
  - `html.unescape` dekóduje entity aj **bez končiacej bodkočiarky**
    (`&gt` → `>`) a číselné aj s nulou (`&#039;`). Doslovný `replace` reťazec
    ich nevidel → 2 553 redirect titulkov a 3 `text_len` inak.
    `&amp;` sa musí schovať na strážny znak ako **prvý** a vrátiť ako
    **posledný**, inak `&amp;#39;` skóduje na `'` namiesto `&#39;`.
  - Java `\s` = iba `[ \t\n\x0B\f\r]`, Python `\s` je Unicode-vedomý.
    V wikitexte je bežne U+00A0 a U+202F (narrow no-break space) → 30
    abstractov sa lúštilo inak. Riešenie: explicitná trieda bielych znakov.
  - `\x{202F}` v znakovej triede Spark **ticho nezhoduje** (a range
    `[\x{0009}-\x{000D}]` hádže `INVALID_PARAMETER_VALUE.PATTERN`).
    Používame `\uXXXX` escapy – tie fungujú.
  - Python `str.strip()` ostrihá všetky biele znaky, Spark `trim()` len
    medzery → kategórie založené `\n` (1 riadok).
  - Orez abstractu: Python po nájdení poslednej medzery urobí ešte
    `rstrip(" ,;:")` pred elipsou → 183 abstractov o 1 znak dlhších.
- **PySpark API nie je konzistentné**, čo sa prejaví ako `Column is not
  iterable` alebo ako záhadné `UNRESOLVED_COLUMN`:
  `translate()`/`split()` chcú čistý `str`, zatiaľ čo `replace()`,
  `regexp_replace()` a `Column.rlike()` berú `str` ako **názov stĺpca**
  (potrebujú `F.lit`, resp. `F.call_function("rlike", col, F.lit(vzor))`).
- Spark pri výpočte adresára **preskakuje súbory začínajúce na `_` alebo `.`**
  (považuje ich za metadata). Využívame to (manifest je `_manifest.json`),
  ale tá istá vlastnosť spôsobila čítanie 0 riadkov pri testovacom súbore
  `_plain_probe.xml`.
- `binaryFile` stĺpec sa volá `content` (binárny), nie `value` ako pri text
  source; `StructType` iteruje `StructField` a typ je `.dataType` (nie `.type`).
- Stiahnutý dump skontroluj veľkosťou oproti `Content-Length` hlavičke
  (pri paralelných curl na jeden súbor vznikne tichá korupcia bz2 prúdu).

---

# KROK 5 (3. fáza) – Lucene index nad FishBase + wiki dátami

## Provenance „PyLucene“

Oficiálny **Apache PyLucene** je JCC-viazaný na konkrétne verzie CPython –
pre Python 3.14 neexistuje build (ani PyPI, ani oficiálne release; project je
v podstate v readonly stave). Preto indexujeme **tou ISTOU Apache Lucenou**
(rovnaké Java API aj formát indexu, ktorý PyLucene len viaže) priamo
z Pythonu cez **JPype 1.7.1** (má wheel aj pre cp314). Výstupom je klasický
Lucene index (`data/lucene/fish_idx/`, SegmentInfos + .cfs/.dii/…), čitateľný
hocakým Lucene klientom. Overené: `lucene/smoke_lucene.py`.

Závislosti: `pip install jpype1` + JAR-y v `lib/`
(lucene-core/analysis-common/queryparser **10.6.0** z Maven Central –
stiahne `lucene/dl_jars.ps1`).

## Súbory

| Súbor | Účel |
|---|---|
| `lucene/lucene_core.py` | bootstrap JVM (nájde jvm.dll, classpath), **schéma indexu s odôvodnením každého pola**, build z CSV + wiki join Parquet |
| `lucene/lucene_index.py` | CLI: `build` / `info` |
| `lucene/lucene_search.py` | trieda `FishSearch` – konštruktory dopytov (Boolean/Range/Phrase/Fuzzy/Term/sort) |
| `lucene/compare_indexes.py` | **porovnanie starý TF-IDF vs. Lucene** na rovnakých dopytoch + latencie |
| `lucene/test_lucene_search.py`, `lucene/smoke_lucene.py` | testy |
| `qa_lucene.py` (koreň) | **zapojenie do aplikácie** – most nad `qa.py` |

## Schéma indexu (13 764 docs, 8.5 MB) – zdôvodnenie polí

- **analyzované textové** (BM25): `scientific_name`↑12, `common_name`↑8,
  `abstract`(wiki, store), `distribution`↑2, `title_tags`↑2, `biology`,
  `description`, `etymology` – plnotextové kanály; boosty odrážajú, že
  v QA otázky mieri najprv na názov druhu (presne to 1. fáza riešila
  ručnými pravidlami v `resolve_species`).
- **keyword** (TermQuery/filtre): `id` (back-ref na CSV), `sci_exact`
  (istá rezolúcia druhu), `genus`/`species`/`class_name`/`order`/`family`
  (taxonomické MUST), `habitat`/`climate_zone`/`zone`/`migration`
  (environmentálne filtre), `iucn_code` + `wiki_iucn` (cross-check pole),
  `uses_*` (4 použitia), `has_wiki`/`wiki_title` (most na 2. fázu).
- **numeric** (DoublePoint BKD + DocValues): `max_length_cm`,
  `depth_min_m`/`depth_max_m`, `temp_min_c`/`temp_max_c`, `trophic_level`
  → RangeQuery a sort; TF-IDF index 1. fázy číselná polia neindexoval
  (qa.py na to mal lineárny prechod CSV v `match_size`).

Texty sa **neukladajú** do indexu (store=NO) – zobrazujú sa z `fish_data.csv`
cez `id`; jediná výnimka je `abstract` (mimo CSV, z join Parquetu).

## Typy dopytov (zo zadania) a kde sú použité

| Typ | Lucene API | Kde |
|---|---|---|
| Boolean AND / OR / NOT | `BooleanQuery` MUST/SHOULD/MUST_NOT | `filtered()`, `species()` (ranked vetva), `free_text()` (tokeny OR) |
| Range | `DoublePoint.newRangeQuery` | `numeric_range()`, CLI `range`, `top` s filtrami |
| Phrase | `PhraseQuery` + slop | `phrase()` – napr. `distribution:"black sea"`, frázy názvov v `species()` |
| Fuzzy | `FuzzyQuery` (Levenshtein ≤2) | `fuzzy()`, `species()` – korekcia predpisu (`Esox luciis` → `Esox lucius`) |
| Term (presný kľúč) | `TermQuery` | `sci_exact` – istá rezolúcia bez skórovania |
| field-boosted dismax | `DisjunctionMaxQuery` + `BoostQuery` | `free_text()` – hlavný QA kanál (BM25) |
| sort | `SortField` (DocValues, reverse) | `top_sorted()` – „N najväčších rýb“ |

## Zapojenie do aplikácie (`qa_lucene.py`)

Most **mení v `qa.py` funkcie za Lucene ekvivalenty** (rovnaké rozhranie):
`tfidf_search` → BM25 `free_text`, `resolve_species` → 3-úrovňová
rezolúcia (exact term → phrase+common phrase → fuzzy), `answer_search`
→ BM25 so wiki abstraktmi. Pôvodné `qa.py` zostáva nedotknuté
(regresia: `qa.py name "Esox lucius"` → exit 0). Príkazy 1. fázy
(`diet/chars/name/lives/region/size/ask`) fungujú bez zmeny správania,
pridaná hodnota je v typoch dopytov, ktoré TF-IDF nevedel:

```
python qa_lucene.py search "pike river Europe"
python qa_lucene.py species "Esox luciis"            # preklep -> Esox lucius
python qa_lucene.py range max_length_cm 100 500
python qa_lucene.py fuzzy scientific_name saimo
python qa_lucene.py bool iucn_code=VU family=salmonidae
python qa_lucene.py top max_length_cm --filter family=Salmonidae
python qa_lucene.py ask "what does the Atlantic salmon eat"
```

## Porovnanie starý vs. nový index (`lucene/compare_indexes.py`)

Rovnaké dopyty, top-10, latencia = medián z 15 behov:

| dopyt | Jaccard top-10 | TF-IDF ms | Lucene ms | pozn. |
|---|---|---|---|---|
| „salmon farming“ | 0.11 | 0.2 | 5.1 | top-1 zhodný (Salmo salar), Lucene potláča náhodné DM zhody |
| „Northern pike“ | 0.11 | 2.1 | 5.5 | Lucene dáva Esox lucius 1. (boost názvu), starý 2. |
| „electric fish communicate“ | 0.25 | 13.0 | 3.3 | Lucene 4x rýchlejšie |
| AND genus+species | 0.20 | 6.7 | 0.5 | Lucene MUST filter = 1 presný dok. |
| Phrase „black sea“ | – | N/A | 2.1 | starý index nevie postupnosť slov |
| Fuzzy „Esox luciis“ | – | N/A | 4.8 | starý index nevie korigovať preklep |
| Range 150–400 cm | – | N/A | 1.8 | starý index neindexuje čísla |
| Term „Esox lucius“ | – | 0.1 | 0.3 | presný kľúč `sci_exact` |

Záver: pri plnotexte sa poradie mení výrazne (malé prieniky) – BM25
saturácia TF + boosty presúvajú do čela titulové zhody; reálna pridaná
hodnota nie je rýchlosť (obe strany sú v ms), ale **typy dopytov, ktoré
starý invertovaný index nedokáže formulovať** (fuzzy, phrase, range,
boolean filtry nad keywordmi) – a tie presne zodpovedajú dotazom,
ktoré 1. fáza riešila ručnými regulárnymi pravidlami mimo index.

## KNOWN LIMITS (KROK 5)

- JPype `convertStrings=False` – vrátené `.get()` hodnoty sú `java.lang.String`;
  na vstupe sa Python str konvertuje sám, na výstupe treba `str()` (chytané
  v `_mk_hit`).
- `" ".join(<string>)` vs `" ".join(<zoznam>)` – ak omylom spáruješ reťazec,
  join ho rozbije na znaky separované medzerami; dôvod, prečo `matched`
  v `lucene_search` krátko vracalo 0/3.
- `TotalHits` je v Lucene 10 record: hodnota sa číta `totalHits.value()`,
  field-access nie je.
- `IndexWriter` v Lucene 10 nemá `maxDoc()`; počet dokumentov držím
  v Pythoni + `DirectoryReader.maxDoc()` pri `info`.
- Pri sort móde (SortField) sa BM25 skóre nepočíta – body majú score `nan`;
  `top_sorted` preto zobrazuje hodnoty poľa, nie skóre.
