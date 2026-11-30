# VIS – vyhľadávanie a QA nad rybami (FishBase + Wikipedia)

Semestrálny projekt z predmetu VIS. Systém odpovedá na otázky o rybách
(„what does the Atlantic salmon eat“, „fish larger than 150 cm“, …) nad dátami
z **FishBase**, obohatenými o **Wikipédiu**.

| Časť | Čo robí | Kód |
|---|---|---|
| Crawler + extraktor | stiahne stránky FishBase (Playwright) a REGEXmi z nich vytiahne 13 764 druhov do `fish_data.csv` | `scraper.py`, `extractor_regex.py` |
| Vlastný index + QA | invertovaný index (TF) s 3 metódami IDF, QA aplikácia | `indexer.py`, `qa.py` |
| Spark | spracovanie celého anglického Wikipedia dumpu (25,8 GB), REGEX extrakcia, join s FishBase (9 957 wiki stránok) | `spark/` |
| Lucene | index s 34 poľami (BM25), Boolean / Range / Phrase / Fuzzy dopyty, zapojený do QA | `lucene/`, `qa_lucene.py` |
| Evaluácia | 30 testovacích dopytov, P@k / MRR / nDCG, porovnanie s FishBase a Google | `eval/`, [eval/EVALUATION.md](eval/EVALUATION.md) |

## Rýchly štart

```powershell
pip install -r requirements.txt
powershell -File lucene\dl_jars.ps1         # Lucene 10.6.0 JAR-y do lib/
python indexer.py build                     # starý TF-IDF index   (~5 s)
python lucene\lucene_index.py build         # nový Lucene index    (~11 s)
python qa_lucene.py ask "what does the Atlantic salmon eat"
```

Crawlovať ani spúšťať Spark netreba – v repozitári je hotový `fish_data.csv`
aj výsledok Spark joinu (`data/wiki/enwiki_joined/`). Detaily Spark pipeline:
[spark/README.md](spark/README.md).

Príkazy sú pre Windows PowerShell a spúšťajú sa z koreňa projektu.
Na Linuxe/macOS stačí zameniť `\` za `/`.

## 1. Inštalácia

1. **Python 3.11+** a **Java 17+** (`java -version`). Ak Lucene nenájde Javu,
   nastav `JAVA_HOME` na priečinok JDK.
2. Python balíky:
   ```powershell
   pip install -r requirements.txt
   playwright install chromium        # len ak budeš crawlovať
   ```
3. Lucene JAR-y do `lib/`:
   ```powershell
   powershell -File lucene\dl_jars.ps1
   ```
   Bez PowerShellu:
   ```bash
   mkdir -p lib && for a in lucene-core lucene-analysis-common lucene-queryparser; do
     curl -L -o lib/$a-10.6.0.jar https://repo1.maven.org/maven2/org/apache/lucene/$a/10.6.0/$a-10.6.0.jar; done
   ```
4. Windows konzola: ak sú v QA výpisoch rozbité znaky, nastav
   `$env:PYTHONIOENCODING = "utf-8"`.

## 2. Postavenie indexov

```powershell
python indexer.py build                 # vlastný TF-IDF index -> index_data/csv.pkl
python lucene\lucene_index.py build     # Lucene index        -> data/lucene/fish_idx/
python lucene\lucene_index.py info      # veľkosť indexu a počty dokumentov v poliach
```

Lucene build číta `fish_data.csv` a wiki dáta z `data/wiki/enwiki_joined/`.
Iné vstupy: `--csv <súbor>`, `--wiki <priečinok>`, `--index <cieľ>`.
Ak wiki priečinok chýba, index sa postaví bez wiki polí.

## 3. Pôvodná QA aplikácia a vlastný index

```powershell
python qa.py                                   # interaktívne menu
python qa.py diet "Northern pike"              # čím sa živí
python qa.py chars "Atlantic salmon"           # hlavné charakteristiky
python qa.py name "Esox lucius"                # vedecký názov, etymológia
python qa.py lives "Atlantic salmon" Norway    # žije v danej krajine?
python qa.py region Australia                  # ryby z regiónu
python qa.py size "80 cm"                      # ryby podľa veľkosti
python qa.py ask "what fish live in the Black Sea"   # voľná otázka

python indexer.py compare salmon farming       # ten istý dopyt cez 3 IDF metódy
python indexer.py stats --idf smooth           # štatistiky indexu
```

## 4. Lucene vyhľadávanie (`qa_lucene.py`)

Všetky príkazy z `qa.py` (`diet`, `chars`, `name`, `lives`, `region`, `size`,
`ask`) fungujú aj tu, ale vyhľadávajú cez Lucene. Navyše:

| Príkaz | Typ dopytu | Príklad |
|---|---|---|
| `search <text>` | fulltext (BM25, boosty polí) | `python qa_lucene.py search "pike river Europe"` |
| `species <názov>` | Term → Phrase → Fuzzy | `python qa_lucene.py species "Esox luciis"` |
| `range <pole> <od> <do>` | Range | `python qa_lucene.py range max_length_cm 150 400` |
| `fuzzy <pole> <slovo>` | Fuzzy | `python qa_lucene.py fuzzy scientific_name saimo` |
| `bool <pole=hodnota> …` | Boolean AND | `python qa_lucene.py bool iucn_code=CR uses_gamefish=yes has_wiki=1` |
| `top <pole> [--filter pole=hodnota]` | Sort | `python qa_lucene.py top max_length_cm --filter family=Salmonidae` |

Polia, ktoré sa dajú použiť:

- **text** (`search`, `fuzzy`): `scientific_name`, `common_name`, `abstract`,
  `distribution`, `biology`, `description`, `etymology`, `title_tags`
- **keyword** (`bool`, `--filter`): `genus`, `species`, `class_name`, `order`,
  `family`, `habitat`, `climate_zone`, `zone`, `migration`, `iucn_code`, `wiki_iucn`,
  `uses_fisheries`, `uses_aquaculture`, `uses_gamefish`, `uses_aquarium`, `has_wiki`.
  Na veľkosti písmen nezáleží (`family=Salmonidae` = `family=salmonidae`).
- **numerické** (`range`, `top`): `max_length_cm`, `depth_min_m`, `depth_max_m`,
  `temp_min_c`, `temp_max_c`, `trophic_level`

Wiki rozšírenie odpovede: `python qa_wiki.py wiki "Northern pike"`.

### Použitie z Pythonu

```python
import sys; sys.path.insert(0, "lucene")
from lucene_search import FishSearch

fs = FishSearch()                                   # naštartuje JVM, otvorí index
fs.free_text("electric fish", n=5)
fs.species("Esox luciis")                           # -> ([Hit...], "ranked")
fs.filtered(must=[("family", "salmonidae")],
            ranges=[("max_length_cm", 100, 300)])   # AND + Range
fs.phrase("distribution", "black sea", slop=0)
fs.fuzzy("common_name", "salmn", max_edits=2)
fs.top_sorted("trophic_level", n=10)
```

## 5. Porovnanie starého a nového indexu

```powershell
python lucene\compare_indexes.py
```

Spustí rovnaké dopyty nad oboma indexmi a vypíše zhodu top-10 výsledkov
a časy (medián z 15 behov). Výsledok uloží do `data/lucene/compare_results.json`.
Vyžaduje oba indexy z kroku 2.

## 5a. Evaluácia (porovnanie s FishBase a Google)

```powershell
python eval/evaluate.py               # metriky + report eval/EVALUATION.md
python eval/fishbase_search.py        # (voliteľne) znova stiahne výsledky z fishbase.se
```

* `eval/queries.py` – 22 testovacích dopytov (známy druh, preklep, tematický)
  + 8 kontrolných (held-out) dopytov a relevančné kritériá
* `eval/fishbase_search.py` – vyhľadávanie priamo na doméne FishBase
  (formuláre Common name / Genus + Species), výsledky v `eval/results/fishbase_results.json`
* `eval/google_results.txt` – top-10 z google.com (Google nedovoľuje
  skriptované dopyty, zapisuje sa z prehliadača; formát je opísaný v súbore)
* `eval/EVALUATION.md` – výsledný textový report (metodika, súhrnné tabuľky,
  výsledky po dopytoch, top-5 každého systému, zistenia)

Porovnávané systémy: vlastný TF-IDF, Lucene fulltext, celá QA aplikácia,
FishBase, Google. Vyžaduje oba indexy z kroku 2.

## 6. Celá pipeline od nuly

Tieto kroky treba len vtedy, ak chceš dáta vytvoriť znova.

### 6.1 Crawler a extraktor (FishBase)

```powershell
python scraper.py                   # menu
python scraper.py crawler           # stiahne stránky do crawl_data/ a linked_data/
python scraper.py extractor_regex   # REGEX extrakcia -> fish_data.csv
```

Crawler aj extraktor sa dajú prerušiť a znova spustiť – pokračujú tam, kde
skončili. Nastavenia sú na začiatku `scraper.py`: rozsah ID (`START_ID`,
`END_ID`), pauza medzi stránkami (`CRAWL_DELAY = 10` s), `USER_AGENT`.
Celý crawl trvá rádovo dni (pauza 10 s na stránku).

### 6.2 Spark (Wikipedia)

Na Windows potrebuje Spark `C:\hadoop\bin\winutils.exe` a `hadoop.dll`
(hadoop-3.3.6 z github.com/cdarlint/winutils) – detaily v
[spark/README.md](spark/README.md).

Na vyskúšanie stačí malá **Simple English Wikipedia** (~350 MB, minúty):

```powershell
mkdir data\wiki\dumps
curl.exe -L -o data\wiki\dumps\simplewiki-latest-pages-articles.xml.bz2 `
  https://dumps.wikimedia.org/simplewiki/latest/simplewiki-latest-pages-articles.xml.bz2

python spark\wiki_ingest.py data\wiki\dumps\simplewiki-latest-pages-articles.xml.bz2 data\wiki\shards
python spark\wiki_extract.py data\wiki\shards data\wiki\out
python spark\join_fish_wiki.py fish_data.csv data\wiki\out data\wiki\joined_simple
python lucene\lucene_index.py build --wiki data\wiki\joined_simple\fish_wiki_joined
```

Celý anglický dump (`enwiki-latest-pages-articles.xml.bz2`, 25,8 GB) ide rovnako,
len trvá ~1 h ingest a ~50 min extrakcia a potrebuje ~50 GB voľného miesta.
Výsledok patrí do `data\wiki\enwiki_joined` (odtiaľ ho Lucene berie automaticky).
Počas behu je Spark UI na http://localhost:4040.

## 7. Úpravy projektu

| Chcem… | Kde / ako |
|---|---|
| zmeniť váhy polí pri fulltexte | `TEXT_BOOSTS` v `lucene/lucene_search.py` (netreba prebudovať index) |
| pridať pole do Lucene indexu | pridaj ho do `TEXT_FIELDS` / `KEYWORD_FIELDS` / `NUMERIC_FIELDS` a do `build()` v `lucene/lucene_core.py`, potom `python lucene\lucene_index.py build` |
| nový typ dopytu | nová metóda v `FishSearch` (`lucene/lucene_search.py`) a príkaz v `main()` v `qa_lucene.py` |
| inú IDF metódu vo vlastnom indexe | `IDF_METHODS` v `indexer.py` |
| nový extrahovaný atribút z FishBase | funkcia v `extractor_regex.py`, stĺpec do `FIELDS` v `scraper.py`, znova extraktor |
| nový atribút z Wikipédie | REGEX v `spark/wiki_extract.py` (a `wiki_extract_native.py`), potom extrakcia + join |

## 8. Testy

```powershell
python lucene\smoke_lucene.py         # Lucene API v pamäti      -> SMOKE OK
python lucene\test_lucene_search.py   # dopyty nad reálnym indexom -> ALL OK
python spark\test_extract.py          # wiki REGEXy               -> UNIT OK
python spark\test_resume.py           # ingest: determinizmus + pokračovanie
python spark\test_native_extract.py   # Spark varianta A vs. B (potrebuje data\wiki\out a out_native)
python spark\test_native_join.py      # join nad oboma variantmi (potrebuje joined_simple a joined_native)
```

## 9. Časté problémy

| Problém | Riešenie |
|---|---|
| `Index ... neexistuje` | najprv `python indexer.py build`, resp. `python lucene\lucene_index.py build` |
| Lucene: JVM sa nenašla | nastav `JAVA_HOME`, over `java -version` (17+) |
| `ClassNotFoundException org.apache.lucene...` | chýbajú JAR-y v `lib/` – krok 1.3 |
| Spark na Windows: `UnsatisfiedLinkError NativeIO$Windows` | chýba `winutils.exe` / `hadoop.dll` v `C:\hadoop\bin` |
| program skončí s exit code 1, ale výstup je v poriadku | známy šum pri vypínaní JVM na Windows, rozhoduje výpis |
| rozbité znaky v konzole | `$env:PYTHONIOENCODING = "utf-8"` |

## 10. Štruktúra projektu

```
VIS/
├─ scraper.py            crawler + extraktor (menu: crawler / extractor / indexer / qa)
├─ extractor_regex.py    REGEX extraktory entít z HTML FishBase
├─ indexer.py            vlastný invertovaný index + IDF metódy (classic / smooth / linear)
├─ qa.py                 QA aplikácia nad vlastným indexom
├─ qa_wiki.py            QA + wiki abstrakt a IUCN status z joinu
├─ qa_lucene.py          QA nad Lucene indexom + nové typy dopytov
├─ fish_data.csv         extrahované dáta (1 riadok = 1 druh, oddeľovač ';')
├─ spark/                Wikipedia dump: ingest -> REGEX extrakcia -> join
├─ lucene/               Lucene: schéma a build, vyhľadávanie, porovnanie indexov, testy
├─ eval/                 evaluácia: dopyty, FishBase/Google výsledky, report EVALUATION.md
├─ lib/                  Lucene JAR-y (nie sú v gite, stiahne lucene/dl_jars.ps1)
└─ data/
   ├─ wiki/enwiki_joined/   výsledok joinu FishBase × Wikipedia (Parquet)
   └─ lucene/               Lucene index (generuje sa) + compare_results.json
```

Generované a veľké dáta (`crawl_data/`, `linked_data/`, `index_data/`,
`data/lucene/fish_idx/`, Wikipedia dumpy a medzivýstupy Sparku) nie sú v gite,
dajú sa znova vytvoriť podľa sekcie [Celá pipeline od nuly](#6-celá-pipeline-od-nuly).
