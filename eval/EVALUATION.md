# Evaluácia vyhľadávania – FishBase + Wikipedia

Vygenerované: 2026-11-30 príkazom `python eval/evaluate.py`. Všetky výsledky sú v textovej podobe; strojovo čitateľné dáta sú v `eval/results/eval_results.json`.

## 1. Metodika

* **Sada dopytov:** 30 anglických dopytov (`eval/queries.py`) v troch skupinách:
  * známy druh (10×) – hľadá sa jeden konkrétny druh podľa bežného alebo vedeckého názvu
  * preklep (6×) – to isté, ale s preklepom
  * tematický (14×) – tematická otázka, relevantných je veľa druhov
* **Relevancia:** pri známom druhu je relevantný práve jeden FishBase záznam. Pri tematických dopytoch je relevantný každý druh, ktorý spĺňa kritérium nad štruktúrovanými poľami FishBase (tabuľka nižšie) – tzv. *silver standard*, ktorý nevyžaduje ručné značkovanie 13 764 druhov.
* **Systémy:**
  * **TF-IDF** – vlastný invertovaný index z 1. fázy (`indexer.py`, IDF classic, OR ranking)
  * **Lucene** – Lucene 10, BM25, DisjunctionMax s boostmi polí (`lucene_search.FishSearch.free_text`)
  * **QA app** – celá aplikácia `qa_lucene.py ask`: rozpozná zámer (druh / región / veľkosť), druh rezolvuje cez Lucene (term → fráza → fuzzy), región a veľkosť filtruje nad dátami, inak fulltext
  * **FishBase** – vyhľadávanie priamo na crawlovanej doméne fishbase.se (`eval/fishbase_search.py`): formulár *Common name* (operátor „is“, pri nule „contains“), pre vedecký názov formulár *Genus + Species*
  * **Google** – prvých 10 organických výsledkov google.com (`eval/google_results.txt`); relevancia stránky = stránka je o hľadanom druhu / odpovedá na tematickú otázku (obe časti dopytu); zber 30. 11. 2026 v Chrome (hl=en, gl=us, bez personalizácie), relevanciu posúdil ručne jeden hodnotiteľ podľa titulku a URL. Pri q20–q22 a h01–h08 je k dispozícii len 1. strana výsledkov (7–11 výsledkov), chýbajúce pozície sa rátajú ako nerelevantné
* **Metriky** (top-10, binárne): P@5, P@10, MRR, S@1 (prvý výsledok je správny), nDCG@10. Chýbajúce pozície (systém vrátil menej ako 10 výsledkov) sa rátajú ako nerelevantné.

Relevančné kritériá tematických dopytov:

| ID | Dopyt | Kritérium | Počet relevantných |
|---|---|---|---:|
| q13 | electric fish | čeľaď s elektrickým orgánom (Torpedinidae, Narcinidae, Malapteruridae, Gymnotidae, Mormyridae, …) | 218 |
| q14 | venomous fish | threat_to_humans = Venomous | 279 |
| q15 | fish causing ciguatera poisoning | threat_to_humans obsahuje 'ciguatera' | 234 |
| q16 | fish living in the Black Sea | distribution obsahuje 'Black Sea' | 139 |
| q17 | fish of the Danube river | distribution obsahuje 'Danube' | 32 |
| q18 | critically endangered sharks | iucn_code = CR a common_name obsahuje 'shark' | 20 |
| q19 | fish larger than 3 meters | max_length_cm >= 300 | 100 |
| q20 | deep sea fish | zone = bathypelagic / bathydemersal / abyssopelagic | 1437 |
| q21 | aquarium fish from the Amazon | uses_aquarium neprázdne a distribution obsahuje 'Amazon' | 185 |
| q22 | salmon and trout species | family = Salmonidae | 71 |
| h05 | fish poisonous to eat | threat_to_humans = Poisonous to eat | 58 |
| h06 | cichlids of Lake Victoria | family = Cichlidae a distribution obsahuje 'Lake Victoria' | 122 |
| h07 | game fish in the Mediterranean | uses_gamefish = yes a distribution obsahuje 'Mediterranean' | 183 |
| h08 | endangered freshwater fish | iucn_code = EN/CR a habitat obsahuje 'freshwater' | 630 |

## 2. Súhrnné výsledky

### Hlavná sada (q01–q22)

**Známy druh + preklepy (12 dopytov)** – nájde systém správny druh?

| Systém | S@1 známy | S@1 preklep | MRR známy | MRR preklep | MRR spolu |
|---|---:|---:|---:|---:|---:|
| TF-IDF | 0.25 | 0.00 | 0.48 | 0.07 | 0.34 |
| Lucene | 1.00 | 0.25 | 1.00 | 0.47 | 0.83 |
| QA app | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| FishBase | 0.88 | 0.00 | 0.94 | 0.00 | 0.62 |
| Google | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |

**Tematické dopyty (10 dopytov)** – kvalita zoznamu

| Systém | P@5 | P@10 | MRR | nDCG@10 |
|---|---:|---:|---:|---:|
| TF-IDF | 0.72 | 0.64 | 0.82 | 0.67 |
| Lucene | 0.68 | 0.58 | 0.80 | 0.62 |
| QA app | 0.86 | 0.83 | 0.90 | 0.84 |
| FishBase | 0.02 | 0.01 | 0.10 | 0.02 |
| Google | 0.92 | 0.88 | 1.00 | 0.91 |

### Kontrolná sada (h01–h08) – pridaná až po úpravách, bez ďalšieho ladenia

**Známy druh + preklepy (4 dopytov)** – nájde systém správny druh?

| Systém | S@1 známy | S@1 preklep | MRR známy | MRR preklep | MRR spolu |
|---|---:|---:|---:|---:|---:|
| TF-IDF | 0.00 | 0.50 | 0.27 | 0.50 | 0.38 |
| Lucene | 1.00 | 0.00 | 1.00 | 0.05 | 0.53 |
| QA app | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| FishBase | 1.00 | 0.00 | 1.00 | 0.00 | 0.50 |
| Google | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |

**Tematické dopyty (4 dopytov)** – kvalita zoznamu

| Systém | P@5 | P@10 | MRR | nDCG@10 |
|---|---:|---:|---:|---:|
| TF-IDF | 0.55 | 0.57 | 0.60 | 0.56 |
| Lucene | 0.45 | 0.35 | 0.66 | 0.40 |
| QA app | 0.50 | 0.45 | 0.75 | 0.50 |
| FishBase | 0.00 | 0.00 | 0.00 | 0.00 |
| Google | 0.85 | 0.65 | 1.00 | 0.72 |

### Vplyv úprav vyvolaných evaluáciou (hlavná sada, pred → po)

Prvý beh evaluácie odhalil chyby v QA aplikácii a v Lucene fulltexte (sekcia 5). Stav pred úpravami je uložený v `eval/results/eval_results_baseline.json`.

| Systém | S@1 známy+preklep | P@10 tematické | nDCG@10 tematické |
|---|---|---|---|
| TF-IDF | 0.17 → 0.17 | 0.64 → 0.64 | 0.67 → 0.67 |
| Lucene | 0.75 → 0.75 | 0.34 → 0.58 | 0.36 → 0.62 |
| QA app | 0.75 → 1.00 | 0.05 → 0.83 | 0.11 → 0.84 |

### Latencia (medián, ms)

| Systém | známy druh | preklep | tematický |
|---|---:|---:|---:|
| TF-IDF | 2.0 | 0.9 | 10.2 |
| Lucene | 3.0 | 2.1 | 2.0 |
| QA app | 5.7 | 3.8 | 10.9 |
| FishBase | 661.0 | 4428.1 | 4523.3 |

TF-IDF / Lucene / QA app bežia lokálne (medián z 5 behov), FishBase je čas HTTP požiadavky vrátane siete (pri „contains“ súčet oboch pokusov).

## 3. Výsledky po dopytoch

Pri známom druhu je uvedená pozícia správneho druhu (— = nie je v top-10), pri tematickom dopyte P@10.

| ID | Typ | Dopyt | TF-IDF | Lucene | QA app | FishBase | Google |
|---|---|---|---:|---:|---:|---:|---:|
| q01 | známy druh | Northern pike | 2 | 1 | 1 | 1 | 1 |
| q02 | známy druh | Atlantic salmon | 2 | 1 | 1 | 1 | 1 |
| q03 | známy druh | great white shark | 4 | 1 | 1 | 1 | 1 |
| q04 | známy druh | Esox lucius | 1 | 1 | 1 | 1 | 1 |
| q05 | známy druh | electric eel | 4 | 1 | 1 | 1 | 1 |
| q06 | známy druh | wels catfish | — | 1 | 1 | 1 | 1 |
| q07 | známy druh | neon tetra | 3 | 1 | 1 | 2 | 1 |
| q08 | známy druh | ocean sunfish | 1 | 1 | 1 | 1 | 1 |
| q09 | preklep | nothern pike | 7 | 2 | 1 | — | 1 |
| q10 | preklep | Salmo salr | 7 | 5 | 1 | — | 1 |
| q11 | preklep | atlantic samon | — | 5 | 1 | — | 1 |
| q12 | preklep | great white shrak | — | 1 | 1 | — | 1 |
| q13 | tematický | electric fish | 0.9 | 0.9 | 0.9 | 0.1 | 0.9 |
| q14 | tematický | venomous fish | 1.0 | 0.8 | 0.8 | 0.0 | 1.0 |
| q15 | tematický | fish causing ciguatera poisoning | 1.0 | 0.9 | 0.9 | 0.0 | 1.0 |
| q16 | tematický | fish living in the Black Sea | 0.6 | 0.4 | 1.0 | 0.0 | 0.9 |
| q17 | tematický | fish of the Danube river | 0.4 | 0.2 | 1.0 | 0.0 | 0.8 |
| q18 | tematický | critically endangered sharks | 0.1 | 0.8 | 0.8 | 0.0 | 0.7 |
| q19 | tematický | fish larger than 3 meters | 0.0 | 0.0 | 1.0 | 0.0 | 1.0 |
| q20 | tematický | deep sea fish | 0.6 | 0.5 | 0.5 | 0.0 | 0.9 |
| q21 | tematický | aquarium fish from the Amazon | 0.9 | 0.4 | 0.5 | 0.0 | 0.8 |
| q22 | tematický | salmon and trout species | 0.9 | 0.9 | 0.9 | 0.0 | 0.8 |
| h01 | známy druh | Atlantic cod | 5 | 1 | 1 | 1 | 1 |
| h02 | známy druh | Oncorhynchus mykiss | 3 | 1 | 1 | 1 | 1 |
| h03 | preklep | comon carp | 1 | — | 1 | — | 1 |
| h04 | preklep | red lionfsh | — | 10 | 1 | — | 1 |
| h05 | tematický | fish poisonous to eat | 0.9 | 0.8 | 0.8 | 0.0 | 0.7 |
| h06 | tematický | cichlids of Lake Victoria | 0.1 | 0.2 | 0.0 | 0.0 | 0.8 |
| h07 | tematický | game fish in the Mediterranean | 0.3 | 0.1 | 0.7 | 0.0 | 0.4 |
| h08 | tematický | endangered freshwater fish | 1.0 | 0.3 | 0.3 | 0.0 | 0.7 |

## 4. Top-5 výsledkov každého systému

Značka `[+]` = relevantný, `[-]` = nerelevantný.

### q01 – „Northern pike“ (známy druh, relevantných: 1)

```
TF-IDF   
    1. [-] Esox reichertii (Amur pike)
    2. [+] Esox lucius (Northern pike)
    3. [-] Gobiesox punctulatus (Stippled clingfish)
    4. [-] Muraenesox bagio (Common pike conger)
    5. [-] Muraenesox cinereus (Daggertooth pike conger)
Lucene   
    1. [+] Esox lucius (Northern pike)
    2. [-] Champsocephalus esox (Pike icefish)
    3. [-] Esox reichertii (Amur pike)
    4. [-] Gobiesox maeandricus (Northern clingfish)
    5. [-] Acestrorhynchus microlepis (Pike characin)
QA app    [druh]
    1. [+] Esox lucius (Northern pike)
FishBase  [Common name: is]
    1. [+] Esox lucius (Northern pike)
Google   
    1. [+] https://en.wikipedia.org/wiki/Northern_pike
    2. [+] https://www.fws.gov/story/northern-pike
    3. [+] https://www.dnr.state.mn.us/minnaqua/speciesprofile/northern_pike.html
    4. [+] https://dnr.wisconsin.gov/sites/default/files/topic/Fishing/LM_NorthernPike.pdf
    5. [+] https://www.adfg.alaska.gov/index.cfm?adfg=northernpike.printerfriendly
```

### q02 – „Atlantic salmon“ (známy druh, relevantných: 1)

```
TF-IDF   
    1. [-] Cryptotomus roseus (Bluelip parrotfish)
    2. [+] Salmo salar (Atlantic salmon)
    3. [-] Conocara salmoneum (Salmon smooth-head)
    4. [-] Salvelinus japonicus (-)
    5. [-] Grammatostomias dentatus (-)
Lucene   
    1. [+] Salmo salar (Atlantic salmon)
    2. [-] Narcetes stomias (Blackhead salmon)
    3. [-] Oncorhynchus gorbuscha (Pink salmon)
    4. [-] Oncorhynchus tshawytscha (Chinook salmon)
    5. [-] Arripis trutta (Australian salmon)
QA app    [druh]
    1. [+] Salmo salar (Atlantic salmon)
FishBase  [Common name: is]
    1. [+] Salmo salar (Atlantic salmon)
Google   
    1. [+] https://en.wikipedia.org/wiki/Atlantic_salmon
    2. [+] https://www.fisheries.noaa.gov/species/atlantic-salmon
    3. [+] https://www.fws.gov/species/atlantic-salmon-salmo-salar
    4. [+] https://www.seafoodwatch.org/recommendation/salmon/atlantic-salmon-38210
    5. [+] https://mainesalmonrivers.org/what-we-do/hatcheries/parr-project/atlantic-salmon-overview/
```

### q03 – „great white shark“ (známy druh, relevantných: 1)

```
TF-IDF   
    1. [-] Carcharhinus cautus (Nervous shark)
    2. [-] Carcharhinus leucas (Bull shark)
    3. [-] Carcharhinus albimarginatus (Silvertip shark)
    4. [+] Carcharodon carcharias (Great white shark)
    5. [-] Carcharhinus brevipinna (Spinner shark)
Lucene   
    1. [+] Carcharodon carcharias (Great white shark)
    2. [-] Etmopterus princeps (Great lanternshark)
    3. [-] Sphyrna mokarran (Great hammerhead)
    4. [-] Sphyraena barracuda (Great barracuda)
    5. [-] Hyperoplus lanceolatus (Great sandeel)
QA app    [druh]
    1. [+] Carcharodon carcharias (Great white shark)
FishBase  [Common name: is]
    1. [+] Carcharodon carcharias (Great white shark)
Google   
    1. [+] https://en.wikipedia.org/wiki/Great_white_shark
    2. [+] https://www.worldwildlife.org/species/shark/great-white-shark/
    3. [+] https://www.thetimes.com/life-style/wildlife-nature/article/great-white-sharks-america-krw5rwjw2
    4. [+] https://www.fisheries.noaa.gov/species/white-shark
    5. [+] https://www.nationalgeographic.com/animals/fish/facts/great-white-shark
```

### q04 – „Esox lucius“ (známy druh, relevantných: 1)

```
TF-IDF   
    1. [+] Esox lucius (Northern pike)
    2. [-] Esox reichertii (Amur pike)
    3. [-] Esox masquinongy (Muskellunge)
    4. [-] Rhamphochromis lucius (-)
    5. [-] Esox niger (Chain pickerel)
Lucene   
    1. [+] Esox lucius (Northern pike)
    2. [-] Rhamphochromis lucius (-)
    3. [-] Labeobarbus lucius (-)
    4. [-] Esox masquinongy (Muskellunge)
    5. [-] Champsocephalus esox (Pike icefish)
QA app    [druh]
    1. [+] Esox lucius (Northern pike)
FishBase  [Genus + Species]
    1. [+] Esox lucius (Northern pike)
Google   
    1. [+] https://en.wikipedia.org/wiki/Northern_pike
    2. [+] https://www.fws.gov/species/northern-pike-esox-lucius
    3. [+] https://www.fishbase.se/summary/esox-lucius.html
    4. [+] https://www.inaturalist.org/taxa/55387-Esox-lucius
    5. [+] https://explorer.natureserve.org/Taxon/ELEMENT_GLOBAL.2.102929/Esox_lucius
```

### q05 – „electric eel“ (známy druh, relevantných: 1)

```
TF-IDF   
    1. [-] Malapterurus electricus (Electric catfish)
    2. [-] Narcine brasiliensis (Brazilian electric ray)
    3. [-] Tetronarce californica (Pacific electric ray)
    4. [+] Electrophorus electricus (Electric eel)
    5. [-] Echelus uropterus (Finned worm eel)
Lucene   
    1. [+] Electrophorus electricus (Electric eel)
    2. [-] Malapterurus electricus (Electric catfish)
    3. [-] Tetronarce nobiliana (Electric ray)
    4. [-] Tetronarce californica (Pacific electric ray)
    5. [-] Narcine brasiliensis (Brazilian electric ray)
QA app    [druh]
    1. [+] Electrophorus electricus (Electric eel)
FishBase  [Common name: is]
    1. [+] Electrophorus electricus (Electric eel)
Google   
    1. [+] https://en.wikipedia.org/wiki/Electric_eel
    2. [+] https://nationalzoo.si.edu/animals/electric-eel
    3. [+] https://aqua.org/explore/animals/electric-eel
    4. [+] https://www.uwa.edu.au/study/-/media/faculties/science/docs/electric-eels.pdf
    5. [+] https://www.nationalgeographic.com/animals/fish/facts/electric-eel
```

### q06 – „wels catfish“ (známy druh, relevantných: 1)

```
TF-IDF   
    1. [-] Brachyplatystoma tigrinum (Tigerstriped catfish)
    2. [-] Brachyplatystoma platynema (Slobbering catfish)
    3. [-] Ictalurus lupus (Headwater catfish)
    4. [-] Pangasianodon gigas (Mekong giant catfish)
    5. [-] Brochis splendens (Emerald catfish)
Lucene   
    1. [+] Silurus glanis (Wels catfish)
    2. [-] Clarias laeviceps (Catfish)
    3. [-] Kyataphisa caelata (Engraved catfish)
    4. [-] Ictalurus lupus (Headwater catfish)
    5. [-] Aspredo aspredo (Banjo catfish)
QA app    [druh]
    1. [+] Silurus glanis (Wels catfish)
FishBase  [Common name: is]
    1. [+] Silurus glanis (Wels catfish)
Google   
    1. [+] https://en.wikipedia.org/wiki/Wels_catfish
    2. [+] https://nas.er.usgs.gov/queries/greatlakes/FactSheet.aspx
    3. [+] https://www.inaturalist.org/taxa/112581-Silurus-glanis
    4. [+] https://www.misin.msu.edu/facts/273
    5. [+] https://www.fieldandstream.com/stories/fishing/freshwater-fishing/catfishing/biggest-wels-catfish
```

### q07 – „neon tetra“ (známy druh, relevantných: 1)

```
TF-IDF   
    1. [-] Paracheirodon simulans (Green neon tetra)
    2. [-] Mimagoniates inequalis (Croaking tetra)
    3. [+] Paracheirodon innesi (Neon tetra)
    4. [-] Petitella bleheri (Firehead tetra)
    5. [-] Hyphessobrycon amandae (Ember tetra)
Lucene   
    1. [+] Paracheirodon innesi (Neon tetra)
    2. [-] Paracheirodon simulans (Green neon tetra)
    3. [-] Hyphessobrycon herbertaxelrodi (Black neon tetra)
    4. [-] Elacatinus oceanops (Neon goby)
    5. [-] Pomacentrus coelestis (Neon damselfish)
QA app    [druh]
    1. [+] Paracheirodon innesi (Neon tetra)
FishBase  [Common name: is]
    1. [-] Paracheirodon axelrodi (Cardinal tetra)
    2. [+] Paracheirodon innesi (Neon tetra)
    3. [-] Paracheirodon simulans (Green neon tetra)
Google   
    1. [+] https://en.wikipedia.org/wiki/Neon_tetra
    2. [+] https://www.petsmart.com/fish/live-fish/goldfish-betta-and-more/neon-tetra-23507.html
    3. [+] https://aquaticarts.com/products/neon-tetras
    4. [+] https://flipaquatics.com/blogs/news/neon-tetra
    5. [+] https://www.youtube.com/watch
```

### q08 – „ocean sunfish“ (známy druh, relevantných: 1)

```
TF-IDF   
    1. [+] Mola mola (Ocean sunfish)
    2. [-] Elassoma okatie (Bluebarred pygmy sunfish)
    3. [-] Enneacanthus chaetodon (Blackbanded sunfish)
    4. [-] Lepomis symmetricus (Bantam sunfish)
    5. [-] Enneacanthus obesus (Banded sunfish)
Lucene   
    1. [+] Mola mola (Ocean sunfish)
    2. [-] Acanthurus tractus (Ocean surgeonfish)
    3. [-] Canthidermis sufflamen (Ocean triggerfish)
    4. [-] Zoarces americanus (Ocean pout)
    5. [-] Caulolatilus princeps (Ocean whitefish)
QA app    [druh]
    1. [+] Mola mola (Ocean sunfish)
FishBase  [Common name: is]
    1. [+] Mola mola (Ocean sunfish)
Google   
    1. [+] https://en.wikipedia.org/wiki/Ocean_sunfish
    2. [+] https://ocean.si.edu/ocean-life/fish/mola-mola-oceans-gentle-giant
    3. [+] https://www.montereybayaquarium.org/animals-the-ocean/animals-a-to-z/ocean-sunfish
    4. [+] https://www.nationalgeographic.com/animals/fish/facts/ocean-sunfish
    5. [+] https://www.wildlifetrusts.org/wildlife-explorer/marine/fish-including-sharks-skates-and-rays/sunfish
```

### q09 – „nothern pike“ (preklep, relevantných: 1)

```
TF-IDF   
    1. [-] Esox reichertii (Amur pike)
    2. [-] Muraenesox bagio (Common pike conger)
    3. [-] Congresox talabonoides (Indian pike conger)
    4. [-] Congresox talabon (Yellow pike conger)
    5. [-] Gobiesox lucayanus (Bahama skilletfish)
Lucene   
    1. [-] Esox reichertii (Amur pike)
    2. [+] Esox lucius (Northern pike)
    3. [-] Acestrorhynchus microlepis (Pike characin)
    4. [-] Champsocephalus esox (Pike icefish)
    5. [-] Sander lucioperca (Pike-perch)
QA app    [druh]
    1. [+] Esox lucius (Northern pike)
FishBase  [Common name: contains]
    (žiadne výsledky)
Google   
    1. [+] https://en.wikipedia.org/wiki/Northern_pike
    2. [+] https://www.fws.gov/story/northern-pike
    3. [+] https://www.dnr.state.mn.us/minnaqua/speciesprofile/northern_pike.html
    4. [+] https://dnr.wisconsin.gov/sites/default/files/topic/Fishing/LM_NorthernPike.pdf
    5. [+] https://www.adfg.alaska.gov/index.cfm?adfg=northernpike.printerfriendly
```

### q10 – „Salmo salr“ (preklep, relevantných: 1)

```
TF-IDF   
    1. [-] Salmo macrostigma (-)
    2. [-] Salmo platycephalus (Flathead trout)
    3. [-] Salmo letnica (Ohrid trout)
    4. [-] Salmo obtusirostris (Adriatic trout)
    5. [-] Salmo ischchan (Sevan trout)
Lucene   
    1. [-] Salmo macrostigma (-)
    2. [-] Salmo trutta (Sea trout)
    3. [-] Salmo ischchan (Sevan trout)
    4. [-] Salmo obtusirostris (Adriatic trout)
    5. [+] Salmo salar (Atlantic salmon)
QA app    [druh]
    1. [+] Salmo salar (Atlantic salmon)
FishBase  [Genus + Species]
    (žiadne výsledky)
Google   
    1. [+] https://en.wikipedia.org/wiki/Atlantic_salmon
    2. [+] https://www.fws.gov/species/atlantic-salmon-salmo-salar
    3. [+] https://www.fishbase.se/summary/Salmo_salar.html
    4. [+] https://animaldiversity.org/accounts/Salmo_salar/
    5. [-] https://cfsanappsexternal.fda.gov/scripts/fdcc/index.cfm
```

### q11 – „atlantic samon“ (preklep, relevantných: 1)

```
TF-IDF   
    1. [-] Grammatostomias dentatus (-)
    2. [-] Leptostomias bilobatus (-)
    3. [-] Aldrovandia rostrata (-)
    4. [-] Scopelosaurus argenteus (Waryfish)
    5. [-] Conocara macropterum (Longfin smooth-head)
Lucene   
    1. [-] Dibranchus atlanticus (Atlantic batfish)
    2. [-] Myxine glutinosa (Atlantic hagfish)
    3. [-] Istiophorus albicans (Atlantic sailfish)
    4. [-] Scomber scombrus (Atlantic mackerel)
    5. [+] Salmo salar (Atlantic salmon)
QA app    [druh]
    1. [+] Salmo salar (Atlantic salmon)
FishBase  [Common name: contains]
    (žiadne výsledky)
Google   
    1. [+] https://en.wikipedia.org/wiki/Atlantic_salmon
    2. [+] https://www.fisheries.noaa.gov/species/atlantic-salmon
    3. [+] https://www.fws.gov/species/atlantic-salmon-salmo-salar
    4. [+] https://mainesalmonrivers.org/what-we-do/hatcheries/parr-project/atlantic-salmon-overview/
    5. [+] https://videos.fisheries.noaa.gov/detail/videos/fish/video/5450090341001/species-in-the-spotlight:-atlantic-salmon
```

### q12 – „great white shrak“ (preklep, relevantných: 1)

```
TF-IDF   
    1. [-] Epinephelus ongus (White-streaked grouper)
    2. [-] Coregonus zenithicus (Shortjaw cisco)
    3. [-] Acanthurus leucosternon (Powderblue surgeonfish)
    4. [-] Acanthurus leucocheilus (Palelipped surgeonfish)
    5. [-] Cryptocentrus fasciatus (Y-bar shrimp goby)
Lucene   
    1. [+] Carcharodon carcharias (Great white shark)
    2. [-] Sphyrna mokarran (Great hammerhead)
    3. [-] Sphyraena barracuda (Great barracuda)
    4. [-] Hyperoplus lanceolatus (Great sandeel)
    5. [-] Channa marulius (Great snakehead)
QA app    [druh]
    1. [+] Carcharodon carcharias (Great white shark)
FishBase  [Common name: contains]
    (žiadne výsledky)
Google   
    1. [+] https://en.wikipedia.org/wiki/Great_white_shark
    2. [+] https://www.worldwildlife.org/species/shark/great-white-shark/
    3. [+] https://www.thetimes.com/life-style/wildlife-nature/article/great-white-sharks-america-krw5rwjw2
    4. [+] https://www.fisheries.noaa.gov/species/white-shark
    5. [+] https://www.nationalgeographic.com/animals/fish/facts/great-white-shark
```

### q13 – „electric fish“ (tematický, relevantných: 218)

```
TF-IDF   
    1. [+] Malapterurus electricus (Electric catfish)
    2. [+] Narcine brasiliensis (Brazilian electric ray)
    3. [+] Tetronarce californica (Pacific electric ray)
    4. [+] Electrophorus electricus (Electric eel)
    5. [+] Gymnorhamphichthys hypostomus (Morse Knifefish)
Lucene   
    1. [+] Electrophorus electricus (Electric eel)
    2. [+] Malapterurus electricus (Electric catfish)
    3. [+] Tetronarce nobiliana (Electric ray)
    4. [+] Tetronarce californica (Pacific electric ray)
    5. [+] Narcine brasiliensis (Brazilian electric ray)
QA app    [fulltext]
    1. [+] Electrophorus electricus (Electric eel)
    2. [+] Malapterurus electricus (Electric catfish)
    3. [+] Tetronarce nobiliana (Electric ray)
    4. [+] Tetronarce californica (Pacific electric ray)
    5. [+] Narcine brasiliensis (Brazilian electric ray)
FishBase  [Common name: is]
    1. [+] Malapterurus electricus (Electric catfish)
Google   
    1. [+] https://en.wikipedia.org/wiki/Electric_fish
    2. [-] https://electricfish.co/
    3. [+] https://www.neaq.org/mormyrids-unique-fish-use-electricity-to-communicate/
    4. [+] https://www.britannica.com/animal/Electrophorus-electricus
    5. [+] https://a-z-animals.com/animals/fish/types-of-electric-fish-discover-10-shocking-fish/
```

### q14 – „venomous fish“ (tematický, relevantných: 279)

```
TF-IDF   
    1. [+] Thalassophryne maculosa (Cano toadfish)
    2. [+] Siganus luridus (Dusky spinefoot)
    3. [+] Siganus labyrinthodes (Labyrinth spinefoot)
    4. [+] Oligoplites palometa (Maracaibo leatherjacket)
    5. [+] Bagre panamensis (Chilhuil sea catfish)
Lucene   
    1. [+] Scorpaenopsis diabolus (False stonefish)
    2. [+] Scorpaenopsis venosa (Raggy scorpionfish)
    3. [+] Scorpaena plumieri (Spotted scorpionfish)
    4. [+] Scorpaenodes minor (Minor scorpionfish)
    5. [+] Trachinus draco (Greater weever)
QA app    [fulltext]
    1. [+] Scorpaenopsis diabolus (False stonefish)
    2. [+] Scorpaenopsis venosa (Raggy scorpionfish)
    3. [+] Scorpaena plumieri (Spotted scorpionfish)
    4. [+] Scorpaenodes minor (Minor scorpionfish)
    5. [+] Trachinus draco (Greater weever)
FishBase  [Common name: contains]
    (žiadne výsledky)
Google   
    1. [+] https://en.wikipedia.org/wiki/Venomous_fish
    2. [+] https://www.britannica.com/list/10-of-the-worlds-most-dangerous-fish
    3. [+] https://www.facebook.com/barjacksfishing/posts/10-fish-that-can-actually-poison-you-or-deliver-a-venomous-sting-%EF%B8%8Fsome-are-dange/1111928668360414/
    4. [+] https://www.visitsealife.com/sydney/whats-inside/animals/venomous-fish-species/
    5. [+] https://roundglasssustain.com/photo-stories/venomous-sea-creatures
```

### q15 – „fish causing ciguatera poisoning“ (tematický, relevantných: 234)

```
TF-IDF   
    1. [+] Symphorus nematophorus (Chinamanfish)
    2. [+] Sphyraena forsteri (Bigeye barracuda)
    3. [+] Sphyraena jello (Pickhandle barracuda)
    4. [+] Lutjanus fulvus (Blacktail snapper)
    5. [+] Lutjanus gibbus (Humpback red snapper)
Lucene   
    1. [+] Pseudobalistes flavimarginatus (Yellowmargin triggerfish)
    2. [+] Ophichthus ophis (Spotted snake eel)
    3. [+] Hemiramphus brasiliensis (Ballyhoo halfbeak)
    4. [+] Lutjanus cyanopterus (Cubera snapper)
    5. [+] Lutjanus gibbus (Humpback red snapper)
QA app    [fulltext]
    1. [+] Pseudobalistes flavimarginatus (Yellowmargin triggerfish)
    2. [+] Ophichthus ophis (Spotted snake eel)
    3. [+] Hemiramphus brasiliensis (Ballyhoo halfbeak)
    4. [+] Lutjanus cyanopterus (Cubera snapper)
    5. [+] Lutjanus gibbus (Humpback red snapper)
FishBase  [Common name: contains]
    (žiadne výsledky)
Google   
    1. [+] https://my.clevelandclinic.org/health/diseases/ciguatera
    2. [+] https://pmc.ncbi.nlm.nih.gov/articles/PMC2579736/
    3. [+] https://www.cdph.ca.gov/Programs/CID/DCDC/CDPH%20Document%20Library/CiguateraFishPoisoningFactSheet.pdf
    4. [+] https://en.wikipedia.org/wiki/Ciguatera_fish_poisoning
    5. [+] https://coastalscience.noaa.gov/project/ciguatera-fish-poisoning-identifying-toxic-species/
```

### q16 – „fish living in the Black Sea“ (tematický, relevantných: 139)

```
TF-IDF   
    1. [+] Alosa maeotica (Black sea shad)
    2. [+] Alosa caspia (Caspian shad)
    3. [+] Trachurus trachurus (Atlantic horse mackerel)
    4. [+] Planiliza haematocheilus (So-iuy mullet)
    5. [-] Chlorophthalmus agassizi (Shortnose greeneye)
Lucene   
    1. [+] Alosa maeotica (Black sea shad)
    2. [+] Clupeonella cultriventris (Black and Caspian Sea sprat)
    3. [+] Scorpaena porcus (Black scorpionfish)
    4. [-] Centropristis striata (Black seabass)
    5. [+] Petromyzon marinus (Sea lamprey)
QA app    [región (Black Sea)]
    1. [+] Acipenser sturio (Sturgeon)
    2. [+] Thunnus thynnus (Atlantic bluefin tuna)
    3. [+] Xiphias gladius (Swordfish)
    4. [+] Gymnura altavela (Spiny butterfly ray)
    5. [+] Conger conger (European conger)
FishBase  [Common name: contains]
    (žiadne výsledky)
Google   
    1. [+] https://www.fishi-pedia.com/fishes/native_regions/mer-noire
    2. [+] https://en.wikipedia.org/wiki/List_of_fishes_of_the_Black_Sea
    3. [+] https://www.fishbase.se/identification/RegionSpeciesList.php
    4. [+] https://mrbaba.bg/en/blog-vidove-riba-cherno-more
    5. [-] https://www.reddit.com/r/Fishing/comments/1gbi6j9/the_black_sea_the_most_boring_place_for_fishing/
```

### q17 – „fish of the Danube river“ (tematický, relevantných: 32)

```
TF-IDF   
    1. [+] Romanogobio uranoscopus (Danubian longbarbel gudgeon)
    2. [+] Gymnocephalus baloni (Danube ruffe)
    3. [+] Hucho hucho (Huchen)
    4. [+] Zingel streber (Danube streber)
    5. [-] Crenicara punctulata (Checkerboard cichlid)
Lucene   
    1. [+] Gymnocephalus baloni (Danube ruffe)
    2. [+] Zingel streber (Danube streber)
    3. [-] Alburnus chalcoides (Danube bleak)
    4. [-] Acipenser gueldenstaedtii (Danube sturgeon)
    5. [-] Engraulicypris brevianalis (River sardine)
QA app    [región (Danube)]
    1. [+] Acipenser sturio (Sturgeon)
    2. [+] Acipenser nudiventris (Fringebarbel sturgeon)
    3. [+] Hucho hucho (Huchen)
    4. [+] Salmo trutta (Sea trout)
    5. [+] Cyprinus carpio (Common carp)
FishBase  [Common name: contains]
    (žiadne výsledky)
Google   
    1. [+] https://www.fishbase.se/identification/RegionSpeciesList.php
    2. [+] https://www.fishi-pedia.com/fishes/basins/danube
    3. [+] https://blueplanetaquarium.com/blog/which-fish-live-in-the-danube-river/
    4. [+] https://www.fishbase.se/identification/RegionSpeciesList.php#2
    5. [+] https://www.facebook.com/fb-answers/fish-species-in-danube-river/
```

### q18 – „critically endangered sharks“ (tematický, relevantných: 20)

```
TF-IDF   
    1. [-] Mustelus antarcticus (Gummy shark)
    2. [-] Mustelus whitneyi (Humpback smooth-hound)
    3. [-] Mustelus mento (Speckled smooth-hound)
    4. [+] Squatina aculeata (Sawback angelshark)
    5. [-] Mustelus fasciatus (Striped smooth-hound)
Lucene   
    1. [+] Carcharhinus porosus (Smalltail shark)
    2. [+] Galeorhinus galeus (Tope shark)
    3. [+] Eusphyra blochii (Winghead shark)
    4. [+] Isogomphodon oxyrhynchus (Daggernose shark)
    5. [+] Carcharhinus borneensis (Borneo shark)
QA app    [fulltext]
    1. [+] Carcharhinus porosus (Smalltail shark)
    2. [+] Galeorhinus galeus (Tope shark)
    3. [+] Eusphyra blochii (Winghead shark)
    4. [+] Isogomphodon oxyrhynchus (Daggernose shark)
    5. [+] Carcharhinus borneensis (Borneo shark)
FishBase  [Common name: contains]
    (žiadne výsledky)
Google   
    1. [+] https://saveourseas.com/worldofsharks/which-sharks-are-the-most-endangered
    2. [+] https://sharkangels.org/the-top-10-most-critically-endangered-sharks-and-rays/
    3. [+] https://en.wikipedia.org/wiki/List_of_threatened_sharks
    4. [+] https://sharkguardian.org/how-many-sharks-are-threatened-endangered
    5. [-] https://www.iucnssg.org/resources/policy-planning/iucnredlist/
```

### q19 – „fish larger than 3 meters“ (tematický, relevantných: 100)

```
TF-IDF   
    1. [-] Paraliparis thalassobathyalis (-)
    2. [-] Poromitra capito (-)
    3. [-] Liparis atlanticus (Atlantic seasnail)
    4. [-] Lophodolos indicus (-)
    5. [-] Eumesogrammus praecisus (Fourline snakeblenny)
Lucene   
    1. [-] Pomadasys stridens (Striped piggy)
    2. [-] Epinephelus hexagonatus (Starspotted grouper)
    3. [-] Percina evides (Gilt darter)
    4. [-] Paraliparis thalassobathyalis (-)
    5. [-] Stomias longibarbatus (Longbarb scaly dragonfish)
QA app    [veľkosť >= 300 cm]
    1. [+] Mobula birostris (Oceanic manta ray)
    2. [+] Acipenser huso (Beluga)
    3. [+] Regalecus glesne (King of herrings)
    4. [+] Pristis pectinata (Smalltooth sawfish)
    5. [+] Galeocerdo cuvier (Tiger shark)
FishBase  [Common name: contains]
    (žiadne výsledky)
Google   
    1. [+] https://en.wikipedia.org/wiki/Arapaima
    2. [+] https://tnature.substack.com/p/insanely-large-fishes
    3. [+] https://www.discoverwildlife.com/animal-facts/fish/largest-river-fish
    4. [+] https://en.wikipedia.org/wiki/List_of_largest_fish
    5. [+] https://ocean.si.edu/ocean-life/fish/mola-mola-oceans-gentle-giant
```

### q20 – „deep sea fish“ (tematický, relevantných: 1437)

```
TF-IDF   
    1. [+] Facciolella saurencheloides (-)
    2. [-] Alosa maeotica (Black sea shad)
    3. [-] Alosa caspia (Caspian shad)
    4. [-] Dysomma fuscoventralis (-)
    5. [+] Physiculus marisrubri (-)
Lucene   
    1. [-] Glossanodon semifasciatus (Deep-sea smelt)
    2. [+] Bathysaurus ferox (Deep-sea lizardfish)
    3. [+] Microstomus bathybius (Deep-sea sole)
    4. [-] Glossanodon struhsakeri (Struhsaker's deep-sea smelt)
    5. [+] Ceratias holboelli (Kroyer's deep-sea angler fish)
QA app    [fulltext]
    1. [-] Glossanodon semifasciatus (Deep-sea smelt)
    2. [+] Bathysaurus ferox (Deep-sea lizardfish)
    3. [+] Microstomus bathybius (Deep-sea sole)
    4. [-] Glossanodon struhsakeri (Struhsaker's deep-sea smelt)
    5. [+] Ceratias holboelli (Kroyer's deep-sea angler fish)
FishBase  [Common name: contains]
    (žiadne výsledky)
Google   
    1. [+] https://en.wikipedia.org/wiki/Deep-sea_fish
    2. [+] https://www.montereybayaquarium.org/visit/exhibits/into-the-deep/deep-sea-animals-a-to-z
    3. [+] https://news.mongabay.com/short-article/a-tiny-deep-sea-fish-eaten-42-years-ago-has-now-been-named-a-new-species/
    4. [+] https://www.nhm.ac.uk/discover/the-fishes-of-the-deep-sea.html
    5. [+] https://www.sciencedaily.com/releases/2026/11/261117033917.htm
```

### q21 – „aquarium fish from the Amazon“ (tematický, relevantných: 185)

```
TF-IDF   
    1. [+] Hypselecara temporalis (Emerald cichlid)
    2. [+] Satanoperca jurupari (Demon eartheater)
    3. [+] Apistogramma pertensis (Amazon dwarf cichlid)
    4. [+] Laetacara curviceps (Flag acara)
    5. [+] Carnegiella strigata (Marbled hatchetfish)
Lucene   
    1. [+] Monocirrhus polyacanthus (Amazon leaffish)
    2. [-] Poecilia formosa (Amazon molly)
    3. [-] Pellona castelnaeana (Amazon pellona)
    4. [-] Pachyurus schomburgkii (Amazon croaker)
    5. [-] Ilisha amazonica (Amazon ilisha)
QA app    [región (Amazon)]
    1. [+] Arapaima gigas (Arapaima)
    2. [-] Brachyplatystoma filamentosum (Kumakuma)
    3. [-] Lutjanus cyanopterus (Cubera snapper)
    4. [-] Rhynchoconger flavus (Yellow conger)
    5. [-] Brachyplatystoma vaillantii (Laulao catfish)
FishBase  [Common name: contains]
    (žiadne výsledky)
Google   
    1. [+] https://www.fishi-pedia.com/fishes/basins/amazone
    2. [+] https://amazoniafish.com/
    3. [+] https://www.reddit.com/r/Aquariums/comments/hfa0s3/amazon_biotope_aquarium_what_fish/
    4. [+] https://laselvajunglelodge.com/fish-of-the-amazon-a-simple-guide/
    5. [-] https://www.amazon.com/live-freshwater-fish-aquarium/s
```

### q22 – „salmon and trout species“ (tematický, relevantných: 71)

```
TF-IDF   
    1. [+] Salmo trutta (Sea trout)
    2. [+] Salmo platycephalus (Flathead trout)
    3. [+] Salvelinus namaycush (Lake trout)
    4. [+] Salvelinus agassizii (Silver trout)
    5. [+] Salmo obtusirostris (Adriatic trout)
Lucene   
    1. [-] Arripis trutta (Australian salmon)
    2. [+] Oncorhynchus formosanus (Formosan landlocked salmon)
    3. [+] Oncorhynchus apache (Apache trout)
    4. [+] Oncorhynchus masou (Masu salmon)
    5. [+] Salmo obtusirostris (Adriatic trout)
QA app    [fulltext]
    1. [-] Arripis trutta (Australian salmon)
    2. [+] Oncorhynchus formosanus (Formosan landlocked salmon)
    3. [+] Oncorhynchus apache (Apache trout)
    4. [+] Oncorhynchus masou (Masu salmon)
    5. [+] Salmo obtusirostris (Adriatic trout)
FishBase  [Common name: contains]
    (žiadne výsledky)
Google   
    1. [+] https://extension.purdue.edu/extmedia/fnr/fnr-579-w.pdf
    2. [+] https://ocean.si.edu/ocean-life/fish/complicated-tale-salmon-and-trout
    3. [+] https://www.michigan.gov/dnr/-/media/Project/Websites/dnr/Documents/Education/Misc/ID-GL-Trout-Salmon.pdf
    4. [+] https://nativetroutflyfishing.com/troutandsalmon.htm
    5. [+] https://kingcounty.gov/en/dept/dnrp/nature-recreation/environment-ecology-conservation/wildlife/fish-and-shellfish/sal…
```

### h01 – „Atlantic cod“ (známy druh, relevantných: 1)

```
TF-IDF   
    1. [-] Maccullochella peelii (Murray cod)
    2. [-] Maccullochella ikei (Clarence river cod)
    3. [-] Gadomus longifilis (Treadfin grenadier)
    4. [-] Conger oceanicus (American conger)
    5. [+] Gadus morhua (Atlantic cod)
Lucene   
    1. [+] Gadus morhua (Atlantic cod)
    2. [-] Microgadus tomcod (Atlantic tomcod)
    3. [-] Guttigadus kongi (Austral cod)
    4. [-] Gadiculus thori (Silvery cod)
    5. [-] Trisopterus minutus (Poor cod)
QA app    [druh]
    1. [+] Gadus morhua (Atlantic cod)
FishBase  [Common name: is]
    1. [+] Gadus morhua (Atlantic cod)
Google   
    1. [+] https://en.wikipedia.org/wiki/Atlantic_cod
    2. [+] https://www.fisheries.noaa.gov/species/atlantic-cod
    3. [+] https://www.inaturalist.org/taxa/63740-Gadus-morhua
    4. [+] https://www.seafoodwatch.org/recommendation/cod/atlantic-cod-23738
    5. [+] https://www.sciencedirect.com/topics/agricultural-and-biological-sciences/atlantic-cod-fish
```

### h02 – „Oncorhynchus mykiss“ (známy druh, relevantných: 1)

```
TF-IDF   
    1. [-] Oncorhynchus apache (Apache trout)
    2. [-] Oncorhynchus aguabonita (Golden trout)
    3. [+] Oncorhynchus mykiss (Rainbow trout)
    4. [-] Oncorhynchus rhodurus (Japanese Amago)
    5. [-] Oncorhynchus chrysogaster (Mexican golden trout)
Lucene   
    1. [+] Oncorhynchus mykiss (Rainbow trout)
    2. [-] Oncorhynchus apache (Apache trout)
    3. [-] Oncorhynchus gorbuscha (Pink salmon)
    4. [-] Oncorhynchus aguabonita (Golden trout)
    5. [-] Oncorhynchus iwame (Iwame trout)
QA app    [druh]
    1. [+] Oncorhynchus mykiss (Rainbow trout)
FishBase  [Genus + Species]
    1. [+] Oncorhynchus mykiss (Rainbow trout)
    2. [-] Oncorhynchus aguabonita (Golden trout)
Google   
    1. [+] https://en.wikipedia.org/wiki/Rainbow_trout
    2. [+] https://www.fws.gov/species/rainbow-trout-oncorhynchus-mykiss
    3. [+] https://www.fishbase.se/summary/oncorhynchus-mykiss.html
    4. [+] https://www.wildtrout.org/content/rainbow-trout
    5. [+] https://nas.er.usgs.gov/queries/FactSheet.aspx
```

### h03 – „comon carp“ (preklep, relevantných: 1)

```
TF-IDF   
    1. [+] Cyprinus carpio (Common carp)
    2. [-] Cyprinella lepida (Plateau shiner)
    3. [-] Carassius cuvieri (Japanese white crucian carp)
    4. [-] Cyprinus micristius (-)
    5. [-] Cyprinodon bovinus (Leon Springs pupfish)
Lucene   
    1. [-] Carassius carassius (Crucian carp)
    2. [-] Carassius gibelio (Prussian carp)
    3. [-] Cirrhinus cirrhosus (Mrigal carp)
    4. [-] Chanodichthys erythropterus (Predatory carp)
    5. [-] Labeo kontius (Pigmouth carp)
QA app    [druh]
    1. [+] Cyprinus carpio (Common carp)
FishBase  [Common name: contains]
    (žiadne výsledky)
Google   
    1. [+] https://en.wikipedia.org/wiki/Common_carp
    2. [+] https://nas.er.usgs.gov/queries/factsheet.aspx
    3. [+] https://www.dnr.state.mn.us/invasives/aquaticanimals/commoncarp/index.html
    4. [+] https://extension.umn.edu/natural-resources/forestry-and-wildlife/invasive-species/common-carp
    5. [+] https://www.inaturalist.org/taxa/53911-Cyprinus-carpio
```

### h04 – „red lionfsh“ (preklep, relevantných: 1)

```
TF-IDF   
    1. [-] Oxycheilinus orientalis (Oriental maori wrasse)
    2. [-] Sargocentron tiereoides (Pink squirrelfish)
    3. [-] Parupeneus chrysonemus (Yellow-threaded goatfish)
    4. [-] Lethrinus mahsena (Sky emperor)
    5. [-] Ostorhinchus flagelliferus (Coachwhip cardinal)
Lucene   
    1. [-] Brosmophycis marginata (Red brotula)
    2. [-] Sciaenops ocellatus (Red drum)
    3. [-] Epinephelus morio (Red grouper)
    4. [-] Pagrus major (Red seabream)
    5. [-] Pygocentrus nattereri (Red piranha)
QA app    [druh]
    1. [+] Pterois volitans (Red lionfish)
FishBase  [Common name: contains]
    (žiadne výsledky)
Google   
    1. [+] https://en.wikipedia.org/wiki/Red_lionfish
    2. [+] https://www.floridamuseum.ufl.edu/discover-fish/species-profiles/red-lionfish/
    3. [+] https://www.nationalgeographic.com/animals/fish/facts/red-lionfish
    4. [+] https://fishdatabase.com/red-lionfish
    5. [+] https://www.seattleaquarium.org/animal/red-lionfish/
```

### h05 – „fish poisonous to eat“ (tematický, relevantných: 58)

```
TF-IDF   
    1. [+] Atractosteus tropicus (Tropical gar)
    2. [+] Branchiostegus sawakinensis (Freckled tilefish)
    3. [+] Tetragonurus atlanticus (Bigeye squaretail)
    4. [+] Petrus rupestris (Red steenbras)
    5. [+] Tetraodon mbu (Fresh water puffer fish)
Lucene   
    1. [+] Lagocephalus sceleratus (Silver-cheeked toadfish)
    2. [+] Omegophora armilla (Ringed toadfish)
    3. [+] Tetragonurus atlanticus (Bigeye squaretail)
    4. [-] Aseraggodes xenicus (Dwarf sole)
    5. [+] Takifugu pardalis (-)
QA app    [fulltext]
    1. [+] Lagocephalus sceleratus (Silver-cheeked toadfish)
    2. [+] Omegophora armilla (Ringed toadfish)
    3. [+] Tetragonurus atlanticus (Bigeye squaretail)
    4. [-] Aseraggodes xenicus (Dwarf sole)
    5. [+] Takifugu pardalis (-)
FishBase  [Common name: contains]
    (žiadne výsledky)
Google   
    1. [+] https://en.wikipedia.org/wiki/Poisonous_fish
    2. [-] https://draxe.com/nutrition/fish-you-should-never-eat/
    3. [+] https://www.facebook.com/barjacksfishing/photos/
    4. [+] https://www.reddit.com/r/Fishing/comments/17x5p25/what_fish_cannot_be_eaten/
    5. [+] https://www.hopkinsmedicine.org/health/conditions-and-diseases/fish-poisoning
```

### h06 – „cichlids of Lake Victoria“ (tematický, relevantných: 122)

```
TF-IDF   
    1. [-] Brachyalestes jacksonii (Victoria robber)
    2. [-] Marcusenius victoriae (Victoria stonebasher)
    3. [-] Xenoclarias eupogon (Lake Victoria deepwater catfish)
    4. [-] Synodontis victoriae (Lake Victoria squeaker)
    5. [-] Labeo victorianus (Ningu)
Lucene   
    1. [-] Synodontis victoriae (Lake Victoria squeaker)
    2. [+] Oreochromis variabilis (Victoria tilapia)
    3. [-] Xenoclarias eupogon (Lake Victoria deepwater catfish)
    4. [-] Brachyalestes jacksonii (Victoria robber)
    5. [+] Haplochromis nubilus (Blue Victoria mouthbrooder)
QA app    [druh]
    1. [-] Paragobiocichla irvinei (Cichlid)
FishBase  [Common name: contains]
    (žiadne výsledky)
Google   
    1. [+] https://ronscichlids.com/collections/lake-victoria
    2. [+] https://www.fishkeeper.co.uk/stories/lake-victoria-cichlids
    3. [+] https://imperialtropicals.com/collections/lake-victoria
    4. [+] https://www.popularmechanics.com/science/animals/a45487047/rapid-evolution-cichlid-lake-victoria/
    5. [+] https://www.borstein.info/profiles/victoria/index.html
```

### h07 – „game fish in the Mediterranean“ (tematický, relevantných: 183)

```
TF-IDF   
    1. [-] Haplochromis pitmani (-)
    2. [-] Tetrapturus belone (Mediterranean spearfish)
    3. [-] Pomatoschistus tortonesei (Tortonese's goby)
    4. [+] Seriola carpenteri (Guinean amberjack)
    5. [-] Nerophis maculatus (-)
Lucene   
    1. [-] Tetrapturus belone (Mediterranean spearfish)
    2. [-] Muraena helena (Mediterranean moray)
    3. [-] Arnoglossus laterna (Mediterranean scaldfish)
    4. [-] Hoplostethus mediterraneus (Mediterranean slimehead)
    5. [-] Cheilopogon heterurus (Mediterranean flyingfish)
QA app    [región (Mediterranean Sea)]
    1. [+] Regalecus glesne (King of herrings)
    2. [-] Pristis pristis (Common sawfish)
    3. [+] Sphyrna mokarran (Great hammerhead)
    4. [-] Acipenser sturio (Sturgeon)
    5. [+] Thunnus thynnus (Atlantic bluefin tuna)
FishBase  [Common name: contains]
    (žiadne výsledky)
Google   
    1. [+] https://www.marlinmag.com/travel/mediterraneans-big-game-fishery/
    2. [-] https://www.fishi-pedia.com/fishes/native_regions/mer-mediterranee
    3. [-] https://en.wikipedia.org/wiki/List_of_marine_game_fish
    4. [+] https://www.facebook.com/groups/1335205966563246/posts/3552582801492207/
    5. [+] https://fishing.news/news/39228/big-fish-in-search-of-mediterranean-trophy-fish
```

### h08 – „endangered freshwater fish“ (tematický, relevantných: 630)

```
TF-IDF   
    1. [+] Parabotia curtus (Kissing loach)
    2. [+] Gobio hettitorum (Anatolian gudgeon)
    3. [+] Hypseleotris notata (Drysdale gudgeon)
    4. [+] Pseudoscaphirhynchus fedtschenkoi (Syr Darya sturgeon)
    5. [+] Galaxias postvectis (Shortjaw kokopu)
Lucene   
    1. [+] Sardinella tawilis (Freshwater sardinella)
    2. [+] Fontitrygon ukpam (Thorny freshwater stingray)
    3. [+] Fontitrygon garouaensis (Smooth freshwater stingray)
    4. [-] Gymnothorax polyuranodon (Freshwater moray)
    5. [-] Neopomacentrus taeniurus (Freshwater demoiselle)
QA app    [fulltext]
    1. [+] Sardinella tawilis (Freshwater sardinella)
    2. [+] Fontitrygon ukpam (Thorny freshwater stingray)
    3. [+] Fontitrygon garouaensis (Smooth freshwater stingray)
    4. [-] Gymnothorax polyuranodon (Freshwater moray)
    5. [-] Neopomacentrus taeniurus (Freshwater demoiselle)
FishBase  [Common name: contains]
    (žiadne výsledky)
Google   
    1. [+] https://ecos.fws.gov/ecp/report/species-listings-by-tax-group
    2. [+] https://www.earthsendangered.com/continent.asp
    3. [+] https://en.wikipedia.org/wiki/List_of_critically_endangered_fishes
    4. [+] https://fishing.info/species/endangered-freshwater-fish/
    5. [+] https://fishdatabase.com/threatened-fish
```

## 5. Zistenia

* **Známy druh (S@1: TF-IDF 0.25, Lucene 1.00, QA app 1.00, FishBase 0.88, Google 1.00).** Lucene a QA app nájdu druh vždy na 1. mieste vďaka boostu polí s názvom (vedecký 12×, bežný 8×) a presnému kľúču `sci_exact`. TF-IDF nemá váhy polí, takže vyhrávajú krátke dokumenty, ktoré názov len spomínajú – pri „Northern pike“ (q01) je prvá *Esox reichertii (Amur pike)*. FishBase je pri presnom bežnom názve presné; pri „neon tetra“ (q07) dá prvý *Cardinal tetra*, lebo názov „neon tetra“ má v databáze viac druhov (v rôznych jazykoch/krajinách).
* **Preklepy (S@1: TF-IDF 0.00, Lucene 0.25, QA app 1.00, FishBase 0.00, Google 1.00).** FishBase pri preklepe nevráti nič ani s operátorom „contains“. TF-IDF neznámy token zahodí. Lucene fulltext preklep neopravuje (fuzzy je len v rezolúcii druhu). QA app používa FuzzyQuery nad vedeckým aj bežným názvom a výsledok overí tolerantným porovnaním názvu (Damerau-Levenshtein ≤ 1–2), preto uspeje vo všetkých prípadoch vrátane kontrolnej sady (h03 „comon carp“, h04 „red lionfsh“).
* **Doména FishBase.** Vyhľadávacie pole hľadá iba podľa názvu: pri 13 z 14 tematických dopytov nevrátilo nič (jediný zásah, q13 „electric fish“, je druh s bežným názvom „electric fish“). Na tematické otázky FishBase ponúka samostatné formuláre (krajina, ekosystém, pokročilé vyhľadávanie), nie fulltext. Odozva je pomalá – medián 4.5 s pri dvoch pokusoch („is“ + „contains“), náš index odpovedá v jednotkách ms.
* **Tematické dopyty – hlavná sada (P@10: TF-IDF 0.64, Lucene 0.58, QA app 0.83, FishBase 0.01, Google 0.88).** QA app je najlepšia tam, kde rozpozná región alebo veľkosť (q16 Black Sea, q17 Danube, q19 > 3 m: P@10 = 1.0) a filtruje priamo nad poľami `distribution` / `max_length_cm`. Číselnú podmienku (q19) nevie vyriešiť žiadny fulltext. TF-IDF je prekvapivo silný, lebo jeho dokument je **celý riadok CSV** vrátane polí `threat_to_humans` (Venomous, ciguatera), `iucn_status` či `human_uses` – teda tých istých polí, z ktorých je odvodená relevancia (q14, q15, q21: P@10 0.9–1.0).
* **Tematické dopyty – kontrolná sada (P@10: TF-IDF 0.57, Lucene 0.35, QA app 0.45, FishBase 0.00, Google 0.65).** Na dopytoch, na ktorých sa neladilo, je QA app slabšia ako TF-IDF. Príčiny: (1) h06 „cichlids of Lake Victoria“ – množné číslo skupiny „cichlids“ sa rezolvuje na druh s bežným názvom „Cichlid“; (2) ak sa rozpozná región, zvyšok dopytu („game fish“, h07) sa ignoruje a zoznam sa radí podľa veľkosti – P@10 0.7 je tam skôr náhoda (veľké stredomorské ryby bývajú športové); (3) h08 „endangered freshwater fish“ – boost bežného názvu (8×) uprednostní druhy s „freshwater“ v názve pred druhmi so statusom Endangered. Sú to známe obmedzenia pravidlovej analýzy dopytu; ich oprava by vyžadovala kombináciu regiónu a fulltextu v jednom Lucene BooleanQuery.
* **Úpravy vyvolané evaluáciou.** Prvý beh (baseline) ukázal, že QA app pri tematickom dopyte takmer vždy „našla“ jediný náhodný druh („venomous fish“ → *Scorpaenopsis diabolus*, „fish living in the Black Sea“ → *Black sea shad*), „3 meters“ chápala ako 3 cm a „nothern pike“ rezolvovala na *Pomacentrus pikei*. Opravy: prísnejšie overenie názvu druhu (`qa_lucene.name_matches`), fuzzy aj nad bežným názvom, jednotky slovom (meters, feet, …), moria / rieky / jazerá ako regióny, nové Lucene pole `traits` (threat_to_humans, IUCN, použitie, habitat, zóna), vynechanie slov „fish/species“ a zjednotenie množného čísla vo fulltexte.
* **Férovosť porovnania.** Relevancia tematických dopytov pochádza zo štruktúrovaných polí FishBase – QA app (región/veľkosť) a TF-IDF (celý riadok) ich využívajú priamo, takže sú zvýhodnené oproti čistému fulltextu nad opisnými textami. Google hodnotíme po stránkach (aj prehľadové články), jeho P@10 teda vyjadruje užitočnosť stránky, nie zhodu na úrovni druhu.
* **Google (S@1 známy+preklep: TF-IDF 0.17, Lucene 0.75, QA app 1.00, FishBase 0.58, Google 1.00; P@10 tematické: TF-IDF 0.64, Lucene 0.58, QA app 0.83, FishBase 0.01, Google 0.88).** Pri známom druhu aj s preklepom je Google bezchybný – preklep („nothern pike“, „Salmo salr“, „red lionfsh“) potichu opraví a vráti tie isté stránky ako pre správny názov. Pri tematických dopytoch je P@10 najvyššia, ale ide o iný typ výsledku: prehľadové články a zoznamy (Wikipedia „List of fishes of the Black Sea“, „10 most dangerous fish“), nie konkrétne druhy s údajmi. Pri regiónoch Google odkazuje priamo na zoznamy FishBase (RegionSpeciesList, FishEcoList) – FishBase tieto dáta má, len ich jeho vyhľadávacie pole nesprístupní. Google zlyháva na homonymách: „electric fish“ → nabíjačky ElectricFish (q13), „electric eel“ → výrobca nástrojov (q05), „Amazon“ → e-shop amazon.com (q21), „deep sea fish“ → sprievodca rybolovom (q20). Náš systém tieto chyby nerobí, lebo kolekcia obsahuje iba ryby. Na číselnú podmienku (q19 „> 3 m“) Google vracia články o najväčších rybách, QA app presný zoznam druhov ≥ 300 cm.
* **Celkové porovnanie.** Pre otázku „ktoré druhy spĺňajú X“ je náš systém (QA app) jediný, ktorý vráti priamo zoznam druhov s overiteľnými údajmi FishBase; Google vráti stránky, z ktorých si zoznam musí poskladať používateľ, a doména FishBase pri voľnom dopyte nevráti nič. Pri známom druhu sú QA app a Google rovnocenné (S@1 = 1.00), FishBase zlyháva na preklepoch.

