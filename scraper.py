"""
FishBase tool: CRAWLER + EXTRACTOR v jednom programe.

Spustenie:
    python scraper.py              # zobrazí menu (1 - CRAWLER, 2 - EXTRACTOR,
                                         #   3 - INDEXER, 4 - OTÁZKY)
    python scraper.py crawler      # spustí rovno crawler
    python scraper.py extractor    # spustí rovno extractor (spýta sa
                                         #   BeautifulSoup x regexový extractor)
    python scraper.py extractor_bs4    # rovno BeautifulSoup extractor
    python scraper.py extractor_regex  # rovno regexový extractor
                                             #   (iba stdlib, viď extractor_regex.py)
    python scraper.py indexer      # spustí rovno indexer (viď indexer.py)
    python scraper.py qa           # spustí rovno QA (viď qa.py)

Závislosti:
    pip install playwright beautifulsoup4 lxml
    playwright install chromium
    (lxml je voliteľný; playwright sa načíta až po zvolení crawlera a bs4 až po zvolení
     extractora – regexový extractor nepotrebuje ani bs4, ani lxml)

Resume:
    CRAWLER   - preskakuje ID, ktorých crawl_data/<id>.html už existuje
    EXTRACTOR - preskakuje ID, ktoré už sú v fish_data.csv; každý riadok sa zapisuje hneď,
                takže po prerušení (Ctrl+C, vypnutie) sa pokračuje od prvej nespracovanej stránky
"""

import asyncio
import csv
import hashlib
import os
import re
import sys
import time
from collections import Counter
from pathlib import Path
from urllib.parse import urldefrag, urlparse

try:
    from bs4 import BeautifulSoup
except ImportError:  # extractor to overí pri spustení
    BeautifulSoup = None

try:
    import lxml  # noqa: F401
    PARSER = "lxml"
except ImportError:
    PARSER = "html.parser"


# =====================================================================
#  KONFIGURÁCIA
# =====================================================================

FIELDS = [
    "id", "status",
    # n?zvoslovie a klasifik?cia
    "scientific_name", "genus", "species", "author", "year", "common_name",
    "class_name", "order", "family", "family_id", "subfamily", "etymology",
    # prostredie
    "habitat", "zone", "migration",
    "depth_min_m", "depth_max_m", "depth_usual_min_m", "depth_usual_max_m",
    "climate_zone", "temp_min_c", "temp_max_c",
    "lat_from", "lat_to", "lon_from", "lon_to",
    "distribution",
    # ve?kos?, hmotnos?, vek
    "maturity_lm_cm", "maturity_min_cm", "maturity_max_cm",
    "max_length_cm", "max_length_type", "common_length_cm", "common_length_type",
    "max_weight_kg", "max_age_years",
    # morfol?gia a biol?gia
    "dorsal_spines", "dorsal_soft_rays", "anal_spines", "anal_soft_rays", "vertebrae",
    "description", "biology", "life_cycle", "main_reference",
    # ochrana a vyu?itie
    "iucn_status", "iucn_code", "iucn_date", "cites", "cms", "threat_to_humans",
    "human_uses", "uses_fisheries", "uses_aquaculture", "uses_gamefish", "uses_aquarium",
    "title_tags",
    # odhady z modelov
    "trophic_level", "trophic_level_se", "resilience", "generation_time_years",
    "pop_increase_r", "fishing_vulnerability", "fishing_vulnerability_score",
    "climate_vulnerability", "climate_vulnerability_score", "price_category",
    "phylogenetic_diversity", "lw_a", "lw_b",
    # v??ivov? hodnoty (calcium/iron/zinc mg/100g, protein %, omega3 g/100g, selenium/vitamin A ug/100g)
    "nutr_protein", "nutr_calcium", "nutr_iron", "nutr_zinc",
    "nutr_omega3", "nutr_selenium", "nutr_vitamina",
]

# ---- CRAWLER ----

BASE_URL = "https://fishbase.se/summary/"
START_ID = 2
END_ID = 100000

CRAWL_DELAY = 10      # delay po hlavnej stránke
LINK_DELAY = 0        # delay po stránke, na ktorú ukazuje link
OUTPUT_DIR = "crawl_data"
LINKED_DIR = "linked_data"
INDEX_FILE = os.path.join(LINKED_DIR, "index.tsv")

# Metadata hlavných stránok: id, URL, veľkosť v bajtoch, HTTP stav,
# počet externých linkov, koľko linked stránok sa uložilo, čas uloženia.
# Prvé spustenie doplní záznamy aj pre už stiahnuté súbory (stav = "?",
# čas = modifikácia súboru, lebo z pôvodných behov sa stav neukladal).
META_FILE = os.path.join(OUTPUT_DIR, "meta.tsv")
META_HEADER = "fish_id\turl\tbytes\tstatus\thttp_links\tsaved_linked\tfetched_at\n"

# HTTP hlavičky (platia pre hlavné aj linked stránky).
# Hodnoty hlavičiek musia byť len ASCII (bez diakritiky).
# DO USER_AGENT DAJ SVOJ SKUTOČNÝ E-MAIL.
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/155.0.0.0 Safari/537.36 (school project; contact:xkrivosik@stuba.sk)"
EXTRA_HEADERS = {
    "Accept-Language": "en",
}

# Max. počet ULOŽENÝCH linked stránok na jednu hlavnú stránku.
MAX_LINKED_SAVED_PER_PAGE = 2

# Ak sa pri jednom ID úspešne uloží aspoň tento počet linked stránok,
# CRAWL_DELAY sa preskočí (LINK_DELAY medzi nimi už dostatočne oddelil requesty).
MIN_LINKED_TO_SKIP_DELAY = 100

# Linky na tieto domény (vrátane subdomén) sa NESŤAHUJÚ.
EXCLUDED_HOSTS = (
    "fishbase.se", "fishbase.us", "discoverlife.org",
    "researcharchive.calacademy.org", "itis.gov", "aquaticcommons.org", "google.com",
)

# Preferované domény (vrátane subdomén): ich linky sa v rámci stránky spracujú ako prvé.
# Ak je doména aj v EXCLUDED_HOSTS, vyhráva vylúčenie.
PREFERRED_HOSTS = ("fao.org", "marinespecies.org")

# True = stránky z preferovaných domén sa uložia aj bez kľúčového slova
PREFERRED_BYPASS_KEYWORDS = False

# True = wikipedia stránky o osobách (autoroch) sa nebudú ukladať
SKIP_WIKIPEDIA_PEOPLE = True

# Max. počet linkov, ktoré sa z jednej stránky vôbec pokúsime načítať (None = bez limitu).
MAX_LINKS_PER_PAGE = None

# Kľúčové slová: linked stránka sa uloží, iba ak obsahuje aspoň MIN_KEYWORD_MATCHES
# rôznych kľúčových slov (celé slovo, bez ohľadu na veľkosť písmen, s voliteľným "s"/"es").
KEYWORDS = (
    "fish", "fishery", "fisheries", "fishing", "ichthyology",
    "sea", "ocean", "marine", "freshwater", "aquatic",
    "aquaculture", "aquarium", "reef", "coral",
    "shark", "salmon", "tuna", "trout", "cod", "eel",
)
MIN_KEYWORD_MATCHES = 1

KEYWORD_PATTERN = re.compile(
    r"\b(?:" + "|".join(re.escape(k) for k in KEYWORDS) + r")(?:e?s)?\b",
    re.IGNORECASE,
)

# Kategórie wikipedia stránok o osobách: "1707 births", "Deaths", "Living people"...
PERSON_CATEGORY_PATTERN = re.compile(
    r"(\b\d{1,4}(?:\s?BC)?\s+births\b|\bdeaths\b|^living people$)",
    re.IGNORECASE,
)

SKIP_EXTENSIONS = (
    ".pdf", ".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp", ".ico",
    ".zip", ".gz", ".tar", ".rar", ".7z",
    ".mp3", ".mp4", ".avi", ".mov",
    ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".csv",
    ".css", ".js", ".xml", ".json",
)

# ---- EXTRACTOR ----

EXTRACT_INPUT_DIR = OUTPUT_DIR          # odkiaľ číta stránky (výstup crawlera)
EXTRACT_OUTPUT_FILE = "fish_data.csv"   # kam zapisuje (1 riadok = 1 druh)
CSV_DELIMITER = ";"
PROGRESS_EVERY = 250                    # ako často vypisovať priebeh


# =====================================================================
#  CRAWLER
# =====================================================================

def get_output_path(fish_id):
    return os.path.join(OUTPUT_DIR, f"{fish_id}.html")


def get_linked_path(url):
    """Názov súboru je hash URL, takže rovnaký link sa nikdy nestiahne dvakrát."""
    name = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]
    return os.path.join(LINKED_DIR, f"{name}.html")


def write_atomic(path, html):
    """Zápis cez dočasný súbor, aby po prerušení nezostal poškodený súbor."""
    tmp_path = path + ".tmp"

    with open(tmp_path, "w", encoding="utf-8") as file:
        file.write(html)

    os.replace(tmp_path, path)


# ---- metadata hlavných stránok (meta.tsv) ----

def meta_ids():
    """Už zapísané ID v meta.tsv (aby sa záznam nepridal dvakrát)."""
    done = set()

    if not os.path.exists(META_FILE):
        return done

    with open(META_FILE, "r", encoding="utf-8") as file:
        next(file, None)                     # hlavička
        for line in file:
            fish_id = line.split("\t", 1)[0]
            if fish_id.isdigit():
                done.add(int(fish_id))

    return done


def append_meta(rows):
    """Priloží riadky metadát; hlavička sa doplní pri prvom zápise."""
    rows = list(rows)
    if not rows:
        return

    header_needed = not os.path.exists(META_FILE)

    with open(META_FILE, "a", encoding="utf-8") as file:
        if header_needed:
            file.write(META_HEADER)
        for row in rows:
            file.write("\t".join(str(value) for value in row) + "\n")


def write_meta(fish_id, url, size, status, http_links, saved_linked):
    """Zapíše metadáta práve uloženej hlavnej stránky."""
    append_meta([(fish_id, url, size, status, http_links, saved_linked,
                  time.strftime("%Y-%m-%d %H:%M:%S"))])


def backfill_meta():
    """
    Doplňuje meta.tsv pre stránky stiahnuté skôr (z pôvodných behov sa stav
    neukladal): veľkosť a čas sa vezmú zo súboru, stav a linky sú "?".
    Vráti počet doplnených riadkov.
    """
    done = meta_ids()
    rows = []

    for fish_id in range(START_ID, END_ID + 1):
        path = get_output_path(fish_id)
        if fish_id in done or not os.path.exists(path):
            continue

        stat = os.stat(path)
        fetched_at = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(stat.st_mtime))
        rows.append((fish_id, f"{BASE_URL}{fish_id}", stat.st_size,
                     "?", "?", "?", fetched_at))

    append_meta(rows)
    return len(rows)


def find_keywords(text):
    """Vráti množinu (lowercase) nájdených kľúčových slov v texte."""
    return {m.group(0).lower() for m in KEYWORD_PATTERN.finditer(text)}


def host_matches(host, domains):
    """True, ak host je jedna z domén alebo jej subdoména."""
    return any(host == d or host.endswith("." + d) for d in domains)


def get_host(url):
    return (urlparse(url).hostname or "").lower()


def is_preferred(url):
    return host_matches(get_host(url), PREFERRED_HOSTS)


def is_wikipedia(url):
    return host_matches(get_host(url), ("wikipedia.org",))


def normalize_url(url):
    """
    Vráti očistenú URL (bez #fragmentu) alebo None, ak sa link
    nemá sťahovať. Sťahujú sa iba linky mimo EXCLUDED_HOSTS.
    """

    url, _ = urldefrag(url)
    parsed = urlparse(url)

    if parsed.scheme not in ("http", "https"):
        return None

    host = (parsed.hostname or "").lower()

    if not host:
        return None

    if host_matches(host, EXCLUDED_HOSTS):
        return None

    if parsed.path.lower().endswith(SKIP_EXTENSIONS):
        return None

    return url


async def extract_links(page):
    """
    Vráti zoznam unikátnych, normalizovaných externých linkov na stránke.
    Linky na preferované domény sú na začiatku zoznamu.
    """

    hrefs = await page.eval_on_selector_all(
        "a[href]",
        "elements => elements.map(e => e.href)"
    )

    links = []
    seen = set()

    for href in hrefs:
        url = normalize_url(href)

        if url and url not in seen:
            seen.add(url)
            links.append(url)

    # Preferované najprv (sort je stabilný, ostatné zostanú v pôvodnom poradí)
    links.sort(key=lambda u: 0 if is_preferred(u) else 1)

    if MAX_LINKS_PER_PAGE is not None:
        links = links[:MAX_LINKS_PER_PAGE]

    return links


async def is_wikipedia_person(page):
    """
    Zistí, či načítaná wikipedia stránka je o osobe. Kontroluje:
    1) kategórie stránky (wgCategories), napr. "1707 births", "Living people"
    2) infobox "biography" alebo dátum narodenia (span.bday)
    """

    categories = await page.evaluate(
        "() => (window.mw && mw.config && mw.config.get('wgCategories')) || []"
    )

    if any(PERSON_CATEGORY_PATTERN.search(c) for c in categories):
        return True

    return await page.evaluate(
        "() => !!document.querySelector('table.infobox.biography, span.bday')"
    )


async def download_linked_page(page, url, source_id):
    """
    Načíta stránku, na ktorú ukazuje link. Uloží ju iba ak obsahuje
    kľúčové slová (a nie je to wikipedia stránka o osobe).
    Vráti True, ak sa stránka uložila, inak False.
    """

    print(f"  -> {url}")

    try:

        response = await page.goto(
            url,
            wait_until="domcontentloaded",
            timeout=30_000
        )

        content_type = ""
        if response:
            content_type = response.headers.get("content-type", "")

        if "text/html" not in content_type:
            print(f"     skipped (content-type: {content_type or '?'})")
            return False

        await page.wait_for_timeout(1000)

        # Wikipedia stránky o osobách (autoroch) preskočiť
        if SKIP_WIKIPEDIA_PEOPLE and is_wikipedia(url):
            if await is_wikipedia_person(page):
                print("     skipped (wikipedia: page about a person)")
                return False

        # Viditeľný text stránky + titulok (bez skriptov a štýlov)
        title = await page.title()
        body_text = await page.evaluate(
            "document.body ? document.body.innerText : ''"
        )

        found = find_keywords(f"{title}\n{body_text}")

        bypass = PREFERRED_BYPASS_KEYWORDS and is_preferred(url)

        if not bypass and len(found) < MIN_KEYWORD_MATCHES:
            print("     skipped (no keywords)")
            return False

        html = await page.content()

        path = get_linked_path(url)
        write_atomic(path, html)

        # Index: súbor <-> pôvodná URL <-> z ktorého ID sa našiel <-> kľúčové slová
        with open(INDEX_FILE, "a", encoding="utf-8") as index:
            index.write(
                f"{os.path.basename(path)}\t{url}\t{source_id}\t"
                f"{','.join(sorted(found))}\n"
            )

        print(
            f"     saved ({len(html)} chars, "
            f"keywords: {', '.join(sorted(found)) or '-'})"
        )

        return True

    except Exception as e:

        print(f"     ERROR: {e}")

        return False


async def crawler_main():

    from playwright.async_api import async_playwright

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    os.makedirs(LINKED_DIR, exist_ok=True)

    added = backfill_meta()
    if added:
        print(f"meta.tsv: doplnených {added} záznamov pre už stiahnuté stránky.")

    print(f"Starting crawler, IDs {START_ID} - {END_ID}")
    print(f"Saving pages to: {OUTPUT_DIR}/")
    print(f"Saving external linked pages to: {LINKED_DIR}/")
    print("(zastavíš to cez Ctrl+C, nabudúce sa pokračuje od prvého nestiahnutého ID)")

    # Linky spracované počas tohto behu (na disku sa kontrolujú súbory)
    seen_links = set()

    async with async_playwright() as p:

        browser = await p.chromium.launch(
            headless=True,
            slow_mo=300
        )

        context = await browser.new_context(
            user_agent=USER_AGENT,
            extra_http_headers=EXTRA_HEADERS,
        )

        page = await context.new_page()

        for fish_id in range(START_ID, END_ID + 1):

            # Resume: skip already downloaded pages
            if os.path.exists(get_output_path(fish_id)):
                continue

            url = f"{BASE_URL}{fish_id}"

            print(f"\nOpening: {url}")

            try:

                response = await page.goto(
                    url,
                    wait_until="domcontentloaded",
                    timeout=30_000
                )

                await page.wait_for_timeout(1000)

                html = await page.content()
                links = await extract_links(page)

                status = response.status if response else "?"
                preferred_count = sum(1 for l in links if is_preferred(l))

                print(
                    f"{fish_id}: {len(html)} chars, HTTP {status}, "
                    f"{len(links)} external links "
                    f"({preferred_count} preferred)"
                )

            except Exception as e:

                print(f"ERROR for ID {fish_id}: {e}")

                # Nič sa neuloží, ID sa skúsi znova pri ďalšom spustení
                if fish_id < END_ID:
                    await asyncio.sleep(CRAWL_DELAY)

                continue

            # Počet úspešne uložených linked stránok pri tomto ID
            downloaded_count = 0

            # Načítanie externých stránok, na ktoré ukazujú linky
            for link in links:

                if downloaded_count >= MAX_LINKED_SAVED_PER_PAGE:
                    print(
                        f"  Limit {MAX_LINKED_SAVED_PER_PAGE} linked pages "
                        f"reached, skipping remaining links."
                    )
                    break

                if link in seen_links:
                    continue

                seen_links.add(link)

                if os.path.exists(get_linked_path(link)):
                    continue

                if await download_linked_page(page, link, fish_id):
                    downloaded_count += 1

                await asyncio.sleep(LINK_DELAY)

            # Hlavná stránka sa uloží až na konci, aby sa pri prerušení
            # počas sťahovania linkov spracovala znova celá
            write_atomic(get_output_path(fish_id), html)

            # Metadata: veľkosť súboru, HTTP stav, počet linkov, čas
            write_meta(fish_id, url, os.path.getsize(get_output_path(fish_id)),
                       status, len(links), downloaded_count)

            # Crawl delay (preskočí sa, ak sa uložilo dosť linked stránok)
            if fish_id < END_ID:

                if downloaded_count >= MIN_LINKED_TO_SKIP_DELAY:

                    print(
                        f"Downloaded {downloaded_count} linked pages, "
                        f"skipping crawl delay."
                    )

                else:

                    print(f"Waiting {CRAWL_DELAY} seconds...")

                    await asyncio.sleep(CRAWL_DELAY)

        await context.close()
        await browser.close()

    print("\nCrawler finished.")


def run_crawler():
    try:
        import playwright  # noqa: F401
    except ImportError:
        print("Chýba playwright. Nainštaluj ho:\n"
              "    pip install playwright\n"
              "    playwright install chromium")
        return

    try:
        asyncio.run(crawler_main())
    except KeyboardInterrupt:
        print("\n\nCrawler zastavený (Ctrl+C). Nabudúce pokračuje od prvého nestiahnutého ID.")


def file_sort_key(path):
    return (0, int(path.stem)) if path.stem.isdigit() else (1, path.stem)


# =====================================================================
#  EXTRACTOR – PARSOVANIE HTML (REPORT.md, kapitola 9)
#
#  parse_page(html, id) je vstupný bod pre jednu stránku; sekcie
#  zabezpečuje get_sections() (nadpis h1.slabel -> nasledujúci
#  div.smallSpace) a jednotlivé entity parse_names(),
#  parse_classification(), parse_environment(), parse_size(),
#  parse_description(), parse_status_and_uses(), parse_estimates().
# =====================================================================

WS_RE = re.compile(r"\s+")
NUMBER_RE = re.compile(r"^-?\d+(?:\.\d+)?$")
MERISTIC_RE = re.compile(r"^\d+(?:\s*-\s*\d+)?$")

# Odkazy na literatúru: "(Ref. 12345)", "(Ref. 12345, 67890)", "(Ref. 54980; 113699)"
# a "(Ref. 11017, p. 74)" (stránka za číslom). Oddeľovač MUSÍ byť čiarka/ bodkočiarka,
# inak by sa z textu zožrali aj bežné zátvorky s číslami.
# Ak odkaz priamo predchádza interpunkcii, zoberú sa aj medzery za ním
# ("slovo (Ref. 1) ;" -> "slovo;"), inak medzera za ním zostane
# ("slovo (Ref. 1) a ďalej" -> "slovo a ďalej").
# Plural "(Refs. 1, 2, 3)" sa NEODSTRAŇUJE – v texte ostáva ako doklad.
# Všetky kvantifikátory sú possessive (Python 3.11+): bez nich spôsobuje
# nepodarý lookahead za ")" spätné prehľadávanie všetkých rozdelení
# čísel (exponenciálny čas – desiatky sekúnd na jednu stránku).
REF_ITEM = r"(?:\s*+[,;]\s*+(?:(?:Ref|pp?)\.\s*+)?\d++[a-z]?)"
REF_BEFORE_PUNCT_RE = re.compile(
    r"\s*+\(Ref\.\s*\d++[a-z]?" + REF_ITEM + r"*+\s*+\)\s++(?=[;,.)])")
REF_RE = re.compile(
    r"\s*+\(Ref\.\s*\d++[a-z]?" + REF_ITEM + r"*+\s*+\)")

# Nadpis sekcie (prefix, lowercase) -> kľúč, podľa ktorého sa sekcia
# vyhľadáva v slovníku z get_sections().
SECTION_ALIASES = (
    ("classification", "classification"),
    ("environment", "environment"),
    ("distribution", "distribution"),
    ("length at first maturity", "size"),
    ("size", "size"),
    ("short description", "description"),
    ("biology", "biology"),
    ("life cycle", "life_cycle"),
    ("main reference", "main_reference"),
    ("iucn red list status", "iucn"),
    ("cites", "cites"),
    ("cms", "cms"),
    ("threat to humans", "threat"),
    ("human uses", "human_uses"),
    ("estimates based on models", "estimates"),
)

# Sekcia Environment: voda / migrácia / klíma
WATER_WORDS = ("marine", "freshwater", "brackish")
MIGRATION_RE = re.compile(r"^\w+dromous$")
COORD_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*°\s*([NS])\s*-\s*(\d+(?:\.\d+)?)\s*°\s*([NS])", re.I)
LON_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*°\s*([EW])\s*-\s*(\d+(?:\.\d+)?)\s*°\s*([EW])", re.I)
TEMP_RE = re.compile(r"(-?[\d.?]+)\s*°\s*C\s*-\s*(-?[\d.?]*)\s*(?:°\s*C)?", re.I)

# Sekcia "Estimates based on models": názov riadku -> čo sa z neho číta
NUTRIENT_FIELDS = (
    ("calcium", "nutr_calcium"),
    ("iron", "nutr_iron"),
    ("protein", "nutr_protein"),
    ("omega3", "nutr_omega3"),
    ("selenium", "nutr_selenium"),
    ("vitamina", "nutr_vitamina"),
    ("zinc", "nutr_zinc"),
)


def clean(text):
    """Zjednotí biele znaky (vrátane &nbsp;) a oreže okraje reťazca."""
    return WS_RE.sub(" ", text or "").strip()


def find(pattern, text, flags=0):
    """Prvá zachytená skupina regexu, alebo None."""
    match = re.search(pattern, text or "", flags)
    return match.group(1).strip() if match else None


def num(value):
    """
    Číslo ako reťazec: '0.5000' -> '0.5', '1758' -> '1758',
    '?'/''/None -> None (polia ostanú prázdne).
    """
    if value is None:
        return None
    text = str(value).strip()
    if not NUMBER_RE.match(text):
        return None
    if "." not in text:
        return text
    try:
        return str(float(text))
    except ValueError:
        return None


def strip_refs(text):
    """Odstráni odkazy (Ref. 12345) z textu (plural Refs. ostáva)."""
    if not text:
        return text
    return REF_RE.sub("", REF_BEFORE_PUNCT_RE.sub("", text))


def section_key(heading):
    """Kľúč sekcie podľa nadpisu h1.slabel, None ak sekciu nepotrebujeme."""
    text = clean(heading).lower()
    for prefix, key in SECTION_ALIASES:
        if text.startswith(prefix):
            return key
    return None


def get_sections(main):
    """
    Vráti {kľúč: element} – ku každému nadpisu h1.slabel jeho obsah
    (nasledujúci div.smallSpace; kvôli štruktúre formulára sa hľadá
    aj o úroveň ďalej, napr. sekcia "Biology").
    """
    sections = {}

    for heading in main.find_all("h1", class_="slabel"):
        key = section_key(heading.get_text())
        if key is None or key in sections:
            continue

        content = heading.find_next_sibling()
        if not (content is not None and content.name == "div"
                and "smallSpace" in (content.get("class") or [])):
            content = heading.find_next("div", class_="smallSpace")

        if content is not None:
            sections[key] = content

    return sections


def section_text(sections, key):
    """Vyčistený text sekcie (bez odkazov Ref.) alebo None."""
    element = sections.get(key)
    if element is None:
        return None
    return strip_refs(clean(element.get_text())).strip(" ;") or None


def first_word(text):
    """Prvé slovo bloku (napr. 'Teleostei (teleosts)' -> 'Teleostei')."""
    parts = (text or "").split()
    return clean(parts[0]) if parts else None


def coord(value, letter):
    """'32' + 'N' -> '32', '5' + 'S' -> '-5' (južný/západný bod je záporný)."""
    number = num(value)
    if number is None:
        return None
    if letter.upper() in ("S", "W") and float(number) > 0:
        return "-" + number
    return number


def meristic(text, pattern):
    """Číselný znak typu '3 - 4' -> '3-4' (None, ak tam nie je číslo)."""
    match = re.search(pattern + r"\s*([\d\s-]+)", text or "")
    if not match:
        return None
    value = match.group(1).strip()
    if not MERISTIC_RE.match(value):
        return None
    return WS_RE.sub("", value) or None


# ---------------------------------------------------------------------
#  parse_names – meno, autorstvo, bežný názov, titulok stránky
# ---------------------------------------------------------------------

def parse_names(soup, row):
    container = soup.find(id="ss-sciname")
    h1 = container.find("h1") if container else None
    full = clean(h1.get_text()) if h1 else ""

    spans = h1.select("span.sciname") if h1 else []
    if len(spans) >= 2:
        genus, species = clean(spans[0].get_text()), clean(spans[1].get_text())
    else:
        parts = full.split()
        genus = parts[0] if parts else None
        species = parts[1] if len(parts) > 1 else None

    row["genus"], row["species"] = genus, species
    row["scientific_name"] = f"{genus} {species}" if genus and species else full or None

    # "(Linnaeus, 1758)" alebo "Jenyns, 1842"
    authorship = full[len(row["scientific_name"] or ""):].strip()
    row["year"] = num(find(r"(\d{4})\s*\)?\s*$", authorship))
    row["author"] = re.sub(r",?\s*\d{4}\s*\)?\s*$", "", authorship).strip(" (),") or None

    common = container.select_one("span.sheader2") if container else None
    row["common_name"] = clean(common.get_text()) if common else None

    # <title>Genus species, bežný názov : fisheries, aquarium</title>
    # -> "fisheries, aquarium" (ak titulok nemá ':', tags sú None)
    title = soup.find("title")
    title_text = clean(title.get_text()) if title else ""
    row["title_tags"] = (title_text.rsplit(":", 1)[-1].strip()
                         if ":" in title_text else None) or None


# ---------------------------------------------------------------------
#  parse_classification – trieda/poradie/čeľaď/podčeľaď + etymológia
# ---------------------------------------------------------------------

def parse_classification(sections, row):
    element = sections.get("classification")
    if element is None:
        return

    text = strip_refs(clean(element.get_text()))

    # "Teleostei (teleosts) > Salmoniformes (Salmons) > Salmonidae (...) > Salmoninae"
    head = text.split("Etymology", 1)[0]
    if "More on author" in head:
        head = head.split("More on author", 1)[0]
    parts = [p.strip() for p in head.split(">")]

    if len(parts) > 0:
        row["class_name"] = first_word(parts[0])
    if len(parts) > 1:
        row["order"] = first_word(parts[1])
    if len(parts) > 2:
        row["family"] = first_word(parts[2])
    if len(parts) > 3:
        row["subfamily"] = first_word(parts[3])

    # čeľaď je v odkaze (a v ňom je aj jej ID vo FishBase)
    link = element.find("a", href=re.compile(r"FamilySummary"))
    if link is not None:
        row["family"] = clean(link.get_text()) or row["family"]
        row["family_id"] = find(r"[?&]ID=(\d+)", link.get("href") or "")

    # "Etymology: Salmo: Latin, salmo = salmon (Ref. 45335); salar: ..."
    if "Etymology" in text:
        etymology = text.split("Etymology", 1)[1]
        etymology = etymology.split("More on author:", 1)[0]
        row["etymology"] = clean(etymology).lstrip(":").strip() or None


# ---------------------------------------------------------------------
#  parse_environment – habitat, zóna, migrácia, hĺbka, klíma, súradnice
# ---------------------------------------------------------------------

def parse_environment(sections, row):
    text = section_text(sections, "environment")
    if not text:
        return

    # 1) habitat / zone / migration – text pred "depth range"
    if "depth range" in text:
        head = text.split("depth range", 1)[0]
    else:
        head = re.split(r"\.\s+", text)[0]

    habitat, zone, migration = [], [], []
    for part in (p.strip() for p in head.split(";")):
        if not part:
            continue
        low = part.lower()
        if low in WATER_WORDS:
            habitat.append(low)
        elif MIGRATION_RE.match(low):
            migration.append(low)
        else:
            zone.append(low)

    if habitat:
        row["habitat"] = "; ".join(habitat)
    if zone:
        row["zone"] = "; ".join(zone)
    if migration:
        row["migration"] = "; ".join(migration)

    # 2) hĺbka ("depth range 0 - 210 m, usually 10 - 23 m")
    depth = re.search(r"depth range\s+([\d.?]+)\s*-\s*([\d.?]+)\s*m", text)
    if depth:
        row["depth_min_m"] = num(depth.group(1))
        row["depth_max_m"] = num(depth.group(2))

    usual = re.search(r"usually\s+([\d.?]+)\s*-\s*([\d.?]+)\s*m", text)
    if usual:
        row["depth_usual_min_m"] = num(usual.group(1))
        row["depth_usual_max_m"] = num(usual.group(2))

    # 3) klíma (1. časť druhej vety: "Tropical; 24°C - 30°C; 12°N - ...")
    sentences = re.split(r"\.\s+", text)
    if len(sentences) > 1:
        row["climate_zone"] = clean(sentences[1].split(";")[0]).lower() or None

    # 4) teplota
    temp = TEMP_RE.search(text)
    if temp:
        row["temp_min_c"] = num(temp.group(1))
        row["temp_max_c"] = num(temp.group(2))

    # 5) súradnice ("72°N - 37°N, 77°W - 61°E")
    lat = COORD_RE.search(text)
    if lat:
        row["lat_from"] = coord(lat.group(1), lat.group(2))
        row["lat_to"] = coord(lat.group(3), lat.group(4))

    lon = LON_RE.search(text)
    if lon:
        row["lon_from"] = coord(lon.group(1), lon.group(2))
        row["lon_to"] = coord(lon.group(3), lon.group(4))


# ---------------------------------------------------------------------
#  parse_size – pohlavná zrelosť, maximálne rozmery, váha, vek
# ---------------------------------------------------------------------

def parse_size(sections, row):
    text = section_text(sections, "size")
    if not text:
        return

    row["maturity_lm_cm"] = num(
        find(r"Maturity:\s*L\s*m?\s*([\d.]+)", text))

    maturity = re.search(
        r"Maturity:.*?range\s+([\d.?]+)\s*-\s*([\d.?]+)\s*cm", text)
    if maturity:
        row["maturity_min_cm"] = num(maturity.group(1))
        row["maturity_max_cm"] = num(maturity.group(2))

    length = re.search(
        r"Max\.?\s*length\s*:\s*([\d.?]+)\s*cm\s*([A-Z]{2})?", text)
    if length:
        row["max_length_cm"] = num(length.group(1))
        row["max_length_type"] = length.group(2) or None

    common = re.search(
        r"common\s+length\s*:\s*([\d.?]+)\s*cm\s*([A-Z]{2})?", text)
    if common:
        row["common_length_cm"] = num(common.group(1))
        row["common_length_type"] = common.group(2) or None

    # váha: "max. published weight: 46.8 kg" (g -> kg, t -> kg)
    weight = re.search(
        r"max\.\s*published\s+weight:\s*([\d.?]+)\s*(kg|mg|g|t)\b", text, re.I)
    if weight:
        value = num(weight.group(1))
        if value is not None:
            unit = weight.group(2).lower()
            # round(...) – inak vznikne 0.060899999999999996 namiesto 0.0609
            row["max_weight_kg"] = num(
                str(round(float(value) / {"kg": 1, "g": 1000, "mg": 1_000_000,
                                          "t": 0.001}[unit], 10)))

    age = re.search(r"max\.\s*reported\s+age:\s*([\d.?]+)\s*years?", text, re.I)
    if age:
        row["max_age_years"] = num(age.group(1))


# ---------------------------------------------------------------------
#  parse_description – text popisu + meristické znaky
# ---------------------------------------------------------------------

def parse_description(sections, row):
    text = section_text(sections, "description")
    if not text:
        return

    row["description"] = text
    row["dorsal_spines"] = meristic(text, r"Dorsal\s+spines\s*(?:\(total\))?\s*:")
    row["dorsal_soft_rays"] = meristic(
        text, r"Dorsal\s+soft\s+rays\s*(?:\(total\))?\s*:")
    row["anal_spines"] = meristic(text, r"Anal\s+spines\s*(?:\(total\))?\s*:")
    row["anal_soft_rays"] = meristic(text, r"Anal\s+soft\s+rays\s*(?:\(total\))?\s*:")
    row["vertebrae"] = meristic(text, r"Vertebrae\s*(?:\(total\))?\s*:")


# ---------------------------------------------------------------------
#  parse_status_and_uses – IUCN/CITES/CMS, nebezpečenstvo, využitie
# ---------------------------------------------------------------------

def parse_status_and_uses(sections, row):
    # IUCN: "Near Threatened (NT) ; Date assessed: 16 February 2009"
    iucn = section_text(sections, "iucn")
    if iucn:
        row["iucn_status"] = clean(iucn.split("(", 1)[0]) or None
        row["iucn_code"] = find(r"\(([A-Z]{2})\)", iucn)
        row["iucn_date"] = find(r"Date assessed:\s*(.+)$", iucn)

    row["cites"] = section_text(sections, "cites")
    row["cms"] = section_text(sections, "cms")
    row["threat_to_humans"] = section_text(sections, "threat")

    # "Fisheries: highly commercial; aquaculture: commercial; gamefish: yes"
    uses = section_text(sections, "human_uses")
    if not uses:
        return

    row["human_uses"] = uses
    for word, field in (("fisheries", "uses_fisheries"),
                        ("aquaculture", "uses_aquaculture"),
                        ("gamefish", "uses_gamefish"),
                        ("aquarium", "uses_aquarium")):
        value = find(rf"(?:^|;)\s*{word}\s*:\s*([^;]+)", uses, re.I)
        row[field] = clean(value) or None


# ---------------------------------------------------------------------
#  parse_estimates – tabuľka "Estimates based on models"
# ---------------------------------------------------------------------

def parse_estimates(soup, row):
    table = soup.find("table", id="estimates_model")
    if table is None:
        return

    for tr in table.find_all("tr"):
        cells = tr.find_all(["td", "th"])
        if len(cells) < 2:
            continue

        label = strip_refs(clean(cells[0].get_text())).lower()
        value = clean(cells[1].get_text())
        if not label or not value:
            continue

        if label.startswith("phylogenetic diversity"):
            row["phylogenetic_diversity"] = num(find(r"=\s*([\d.]+)", value))

        elif label.startswith("bayesian length-weight"):
            row["lw_a"] = num(find(r"\ba\s*=\s*([\d.]+)", value))
            row["lw_b"] = num(find(r"\bb\s*=\s*([\d.]+)", value))

        elif label.startswith("trophic level"):
            trophic = re.search(r"([\d.]+)\s*±\s*([\d.]+)\s*se", value)
            if trophic:
                row["trophic_level"] = num(trophic.group(1))
                row["trophic_level_se"] = num(trophic.group(2))
            else:
                row["trophic_level"] = num(find(r"([\d.]+)", value))

        elif label.startswith("generation time"):
            row["generation_time_years"] = num(find(r"([\d.]+)", value))

        elif label.startswith("resilience"):
            row["resilience"] = clean(value.split(",", 1)[0]) or None

        elif "population increase" in label:
            row["pop_increase_r"] = num(find(r"\br\s*=\s*([\d.]+)", value))

        elif label.startswith("fishing vulnerability"):
            row["fishing_vulnerability"] = \
                clean(value.split("vulnerability", 1)[0]) or None
            row["fishing_vulnerability_score"] = \
                find(r"\((\d+)\s*of\s*100\)", value)

        elif label.startswith("climate vulnerability"):
            row["climate_vulnerability"] = \
                clean(value.split("vulnerability", 1)[0]) or None
            row["climate_vulnerability_score"] = \
                find(r"\((\d+)\s*of\s*100\)", value)

        elif label.startswith("price category"):
            row["price_category"] = clean(value).strip(" .") or None

        elif label.startswith("nutrients"):
            for name, field in NUTRIENT_FIELDS:
                number = find(rf"\b{name}\s*=\s*([\d.]+)", value.lower())
                if number:
                    row[field] = num(number)


# ---------------------------------------------------------------------
#  parse_page – vstupný bod extrakcie jednej stránky
# ---------------------------------------------------------------------

def parse_page(html, fish_id):
    """Vráti dict so všetkými stĺpcami z FIELDS pre jednu stránku."""
    row = {f: None for f in FIELDS}
    row["id"] = fish_id

    soup = BeautifulSoup(html, PARSER)
    for tag in soup(["script", "style"]):
        tag.decompose()

    if soup.find(id="ss-sciname") is None or soup.find(id="ss-main") is None:
        page_text = soup.get_text(" ")
        row["status"] = "not_public" if "not in the public version" in page_text \
            else "no_data"
        return row

    main = soup.find(id="ss-main")
    sections = get_sections(main)

    parse_names(soup, row)
    parse_classification(sections, row)
    parse_environment(sections, row)
    row["distribution"] = section_text(sections, "distribution")
    parse_size(sections, row)
    parse_description(sections, row)
    row["biology"] = section_text(sections, "biology")
    row["life_cycle"] = section_text(sections, "life_cycle")
    row["main_reference"] = section_text(sections, "main_reference")
    parse_status_and_uses(sections, row)
    parse_estimates(soup, row)

    row["status"] = "ok"
    return row


class SchemaMismatch(Exception):
    """Hlavička existujúceho CSV sa nezhoduje so stĺpcami FIELDS."""


def repair_partial_line(path):
    """Odstráni prípadný neúplný posledný riadok po prerušení zápisu."""
    with open(path, "rb+") as f:
        f.seek(0, os.SEEK_END)
        size = f.tell()
        if size == 0:
            return

        f.seek(-1, os.SEEK_END)
        if f.read(1) == b"\n":
            return

        pos, last_newline = size, -1
        while pos > 0 and last_newline < 0:
            start = max(0, pos - 8192)
            f.seek(start)
            chunk = f.read(pos - start)
            i = chunk.rfind(b"\n")
            if i >= 0:
                last_newline = start + i
            pos = start

        f.truncate(last_newline + 1 if last_newline >= 0 else 0)


def load_done_ids(path):
    """
    Vráti množinu ID (ako reťazce) už zapísaných v CSV.
    Vyhodí SchemaMismatch, ak sa hlavička nezhoduje s FIELDS.
    """
    repair_partial_line(path)

    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f, delimiter=CSV_DELIMITER)
        header = next(reader, None)

        if header is None:
            return set()
        if header != FIELDS:
            raise SchemaMismatch()

        return {row[0] for row in reader if row}


def load_existing_rows(path):
    """Načíta existujúce riadky z fish_data.csv podľa ID."""
    rows = {}
    if not os.path.exists(path):
        return rows

    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, delimiter=CSV_DELIMITER)
        for row in reader:
            fish_id = (row.get("id") or "").strip()
            if fish_id:
                rows[fish_id] = row
    return rows


def merge_row_missing(base, extra):
    """
    Doplní do base len chýbajúce hodnoty z extra.
    Vráti zoznam dvojíc (pole, hodnota), ktoré sa doplnili (prázdny = zmena).
    """
    filled = []
    for field in FIELDS:
        if field in ("id", "status"):
            continue
        if base.get(field) in (None, "") and extra.get(field) not in (None, "", "?"):
            base[field] = extra[field]
            filled.append((field, extra[field]))
    return filled


# ---------------------------------------------------------------------
#  Parsovanie preferovaných externých zdrojov (WoRMS / FAO)
#  parse_page() rozumie iba HTML FishBase – preto majú externé stránky
#  vlastné (rýchle, regexové) parsery, ktoré z nich vytiahnu aspoň to,
#  čo vedia spoľahlivo dať: triedenie a anglické názvy.
# ---------------------------------------------------------------------

# WoRMS taxdetails, blok Classification:
#   <li><a href="...">Teleostei</a>&nbsp;(Class)</li>
WORMS_RANK_RE = re.compile(
    r">([^<>()]+)</a>&nbsp;\((Class|Order|Family|Subfamily)\)</li>")

# WoRMS Vernaculars – anglický názov je v <meta itemprop="vernacularName">:
#   <span ...>English</span></td><td ...><meta itemprop="vernacularName" content="comet">
WORMS_ENGLISH_RE = re.compile(
    r'English</span></td><td[^>]*>\s*<meta\s+itemprop="vernacularName"\s+'
    r'content="([^"]+)"')

# FAO Names (aqspecies / culturedspecies): "En - Nile tilapia, Fr - ..."
FAO_ENGLISH_RE = re.compile(r"En\s*-\s*([^<;,&]{2,60})")

# WoRMS rank -> stĺpec v fish_data.csv (v tomto poradí sa dopĺňa)
WORMS_RANK_FIELDS = (("class", "class_name"), ("order", "order"),
                     ("family", "family"), ("subfamily", "subfamily"))


def parse_worms_page(html):
    """WoRMS (marinespecies.org) -> triedenie + anglický ľudový názov."""
    extra = {}

    ranks = {rank.lower(): clean(name)
             for name, rank in WORMS_RANK_RE.findall(html)}
    for rank, field in WORMS_RANK_FIELDS:
        if ranks.get(rank):
            extra[field] = ranks[rank]

    match = WORMS_ENGLISH_RE.search(html)
    if match:
        extra["common_name"] = clean(match.group(1))
    return extra


def parse_fao_page(html):
    """FAO (fao.org) -> anglický FAO názov („En - Nile tilapia“)."""
    match = FAO_ENGLISH_RE.search(html)
    return {"common_name": clean(match.group(1))} if match else {}


def linked_page_kind(url):
    """
    Aký parser sa použije na danú preferovanú URL: "worms", "fao"
    alebo None (stránka nemá z čoho dopĺňať – napr. FAO publikácie).
    """
    host = get_host(url)
    if host.endswith("marinespecies.org"):
        return "worms"
    if host.endswith("fao.org") and ("aqspecies" in url or "culturedspecies" in url):
        return "fao"
    return None


def parse_linked_page(html, url):
    """
    Vytiahne dopĺňateľné polia z jednej preferovanej externéj stránky.
    Ostatné preferované stránky (napr. FAO publikácie – „No data available“)
    nemajú z čoho dopĺňať, pre ne sa vráti prázdny slovník.
    """
    kind = linked_page_kind(url)
    if kind == "worms":
        return parse_worms_page(html)
    if kind == "fao":
        return parse_fao_page(html)
    return {}


def enrich_from_linked_data(csv_path=EXTRACT_OUTPUT_FILE, linked_dir=LINKED_DIR):
    """
    Doplňujúci krok po extrakcii z crawl_data:
    - prejde linked_data/index.tsv,
    - berie iba preferované domény (fao.org, marinespecies.org),
    - každú stránku parsuje príslušným parserom (pozri parse_linked_page),
    - nepridáva nové riadky a neprepisuje existujúce hodnoty – dopĺňa iba
      prázdne polia riadkov so status = "ok".
    Počas behu vypisuje priebeh (každých PROGRESS_EVERY preferovaných záznamov)
    a pri každom doplnení aj to, ktoré ID a polia sa doplnili.
    """
    csv_path = Path(csv_path)
    linked_dir = Path(linked_dir)
    index_path = linked_dir / "index.tsv"

    if not csv_path.exists() or not index_path.exists():
        print("linked_data merge: chýba fish_data.csv alebo linked_data/index.tsv")
        return 0

    rows = load_existing_rows(csv_path)
    if not rows:
        print("linked_data merge: fish_data.csv je prázdny, nemám čo dopĺňať")
        return 0

    changed = 0
    total = 0
    preferred = 0
    missing_id = 0
    missing_file = 0
    skipped_nonpreferred = 0
    skipped_not_ok = 0
    skipped_unusable = 0
    parse_errors = 0
    filled_fields = Counter()

    print("linked_data merge: začínam dopĺňanie z preferovaných domén (fao.org, marinespecies.org)")
    with open(index_path, "r", encoding="utf-8") as f:
        for line in f:
            total += 1
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 3:
                continue

            file_name, url, source_id = parts[:3]

            if source_id not in rows:
                missing_id += 1
                continue
            if not is_preferred(url):
                skipped_nonpreferred += 1
                continue
            preferred += 1

            if preferred % PROGRESS_EVERY == 0:
                print(f"linked_data merge: [{preferred} preferovaných] "
                      f"posledné ID: {source_id}")

            row = rows[source_id]
            if row.get("status") != "ok":
                skipped_not_ok += 1
                continue

            # Samotná URL napovie, čo sa zo stránky dá: FAO publikácie
            # ("No data available") sa ani nečítajú z disku.
            if linked_page_kind(url) is None:
                skipped_unusable += 1
                continue

            html_path = linked_dir / file_name
            if not html_path.exists():
                missing_file += 1
                continue

            try:
                html = html_path.read_text(encoding="utf-8", errors="replace")
                extra = parse_linked_page(html, url)
            except Exception as exc:
                parse_errors += 1
                print(f"linked_data merge: ID {source_id} ({file_name}) "
                      f"- chyba parsovania: {exc}")
                continue

            if not extra:
                skipped_unusable += 1
                continue

            filled = merge_row_missing(row, extra)
            if not filled:
                continue

            changed += 1
            for field, _value in filled:
                filled_fields[field] += 1
            print(f"linked_data merge: doplnené ID {source_id} "
                  f"({row.get('scientific_name') or '?'}) <- {get_host(url)}: "
                  + ", ".join(f"{field}={value}" for field, value in filled))

    summary = (
        f"index.tsv={total}, preferované={preferred}, "
        f"mimo preferovaných={skipped_nonpreferred}, "
        f"chýbajúce ID={missing_id}, chýbajúci súbor={missing_file}, "
        f"mimo status=ok={skipped_not_ok}, "
        f"bez dopĺňateľných údajov={skipped_unusable}, "
        f"chyby parsovania={parse_errors}, doplnené riadky={changed}"
    )
    if filled_fields:
        summary += " | doplnené polia: " + ", ".join(
            f"{field}={n}" for field, n in filled_fields.most_common())

    if not changed:
        print(f"linked_data merge: hotovo bez zmien | {summary}")
        return 0

    tmp = csv_path.with_suffix(".tmp.csv")
    with open(tmp, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS, delimiter=CSV_DELIMITER)
        writer.writeheader()
        for row in rows.values():
            writer.writerow(row)
    os.replace(tmp, csv_path)
    print(f"linked_data merge: hotovo | {summary}")
    return changed


def run_extractor_bs4():
    if BeautifulSoup is None:
        print("Chýba beautifulsoup4. Nainštaluj ho:\n"
              "    pip install beautifulsoup4 lxml")
        return

    in_dir = Path(EXTRACT_INPUT_DIR)
    out_path = EXTRACT_OUTPUT_FILE

    files = sorted(in_dir.glob("*.html"), key=file_sort_key) if in_dir.is_dir() else []
    if not files:
        print(f"V priečinku {in_dir}/ nie sú žiadne .html súbory. Najprv spusti CRAWLER.")
        return

    done = set()
    fresh = True

    if os.path.exists(out_path) and os.path.getsize(out_path) > 0:
        try:
            done = load_done_ids(out_path)
            fresh = not done and os.path.getsize(out_path) == 0
            print(f"Nájdený {out_path}: {len(done)} už spracovaných stránok.")
            answer = input("[Enter] pokračovať, [r] začať odznova, [q] späť: ").strip().lower()
        except SchemaMismatch:
            print(f"Hlavička v {out_path} sa nezhoduje s aktuálnymi stĺpcami extractora "
                  f"(zmenila sa jeho verzia?).")
            answer = input("[r] začať odznova (súbor sa prepíše), [q] späť: ").strip().lower()
            if answer != "r":
                answer = "q"

        if answer == "q":
            return
        if answer == "r":
            confirm = input(f"Súbor {out_path} sa prepíše. Pokračovať? [y/N]: ").strip().lower()
            if confirm != "y":
                return
            done, fresh = set(), True

    todo = [p for p in files if p.stem not in done]
    if not todo:
        print("Žiadne nové stránky v crawl_data na spracovanie.")
    else:
        print(f"Na spracovanie: {len(todo)} stránok "
              f"(preskočených {len(files) - len(todo)}).")
    print("(zastavíš to cez Ctrl+C, nabudúce sa pokračuje od prvej nespracovanej stránky)\n")

    statuses = Counter()
    filled = Counter()
    errors = []
    processed = 0

    mode = "w" if fresh else "a"
    try:
        if todo:
            with open(out_path, mode, encoding="utf-8-sig" if fresh else "utf-8", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=FIELDS, delimiter=CSV_DELIMITER)
                if fresh:
                    writer.writeheader()
                    f.flush()

                for i, path in enumerate(todo, 1):
                    fish_id = int(path.stem) if path.stem.isdigit() else path.stem

                    try:
                        html = path.read_text(encoding="utf-8", errors="replace")
                        row = parse_page(html, fish_id)
                    except Exception as e:
                        errors.append((path.name, e))
                        print(f"ERROR {path.name}: {e}")
                        continue

                    writer.writerow(row)
                    f.flush()

                    processed += 1
                    statuses[row["status"]] += 1
                    if row["status"] == "ok":
                        for field in FIELDS[2:]:
                            if row[field] not in (None, ""):
                                filled[field] += 1

                    if i % PROGRESS_EVERY == 0 or i == len(todo):
                        print(f"[{i}/{len(todo)}] posledné ID: {fish_id}")

    except KeyboardInterrupt:
        print("\n\nExtractor zastavený (Ctrl+C). Nabudúce pokračuje od prvej nespracovanej stránky.")

    enriched = enrich_from_linked_data(out_path, LINKED_DIR)
    if enriched:
        print(f"Doplnené údaje z linked_data do {enriched} existujúcich riadkov.")
    else:
        print("Linked_data: nič nové na doplnenie z preferovaných domén.")

    print(f"\nZapísaných riadkov v tomto behu: {processed}  ->  {out_path}")
    for status, count in statuses.most_common():
        print(f"  {status}: {count}")
    if errors:
        print(f"  chyby (nezapísané, skúsia sa znova): {len(errors)}, "
              f"napr. {', '.join(name for name, _ in errors[:5])}")

    ok_count = statuses.get("ok", 0)
    if ok_count >= 20:
        empty_cols = [f for f in FIELDS[2:] if filled[f] == 0]
        if empty_cols:
            print(f"\nStĺpce prázdne vo VŠETKÝCH {ok_count} stránkach tohto behu "
                  f"(môže ísť o pokazený regex):")
            print("  " + ", ".join(empty_cols))

    if statuses.get("no_data"):
        print("\nTip: 'no_data' znamená, že stránka nemá očakávanú štruktúru "
              "(napr. crawler uložil chybovú stránku 403/429). Také .html zmaž "
              "z crawl_data/ a spusti CRAWLER znova.")


def run_extractor_regex():
    """Regexová verzia extractora (extractor_regex.py, bez bs4/lxml)."""
    try:
        import extractor_regex
    except ImportError:
        print("Chýba extractor_regex.py – mal by byť vedľa tohto súboru.")
        return

    # doplnenie z linked_data je regexové aj tu (parse_worms/fao_page),
    # takže ho môžeme použiť aj bez BeautifulSoup
    extractor_regex.run_extractor(
        EXTRACT_INPUT_DIR, EXTRACT_OUTPUT_FILE,
        enrich_fn=enrich_from_linked_data)


def run_extractor():
    """Voľba extractora: BeautifulSoup4+lxml (DOM) x čisté regexy."""
    print("Ktorý EXTRACTOR?")
    print("  1 - BeautifulSoup4 + lxml (parsovanie cez DOM)")
    print("  2 - regexový extractor (iba štandardná knižnica, rýchlejší)")
    try:
        choice = input("Vyber (1/2) [Enter = 1]: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return

    if choice in ("2", "regex", "regexovy", "r"):
        run_extractor_regex()
    else:
        run_extractor_bs4()


# =====================================================================
#  MENU
# =====================================================================

def fmt(n):
    return f"{n:,}".replace(",", " ")


def count_html(path):
    try:
        return sum(1 for e in os.scandir(path) if e.name.endswith(".html"))
    except FileNotFoundError:
        return 0


def count_csv_rows(path):
    try:
        with open(path, "rb") as f:
            return max(0, sum(1 for _ in f) - 1)   # bez hlavičky
    except FileNotFoundError:
        return 0


# ---- INDEXER (samostatný modul indexer.py) ----

def run_indexer():
    """Prepne na indexer.py (invertovaný index + TF-IDF ranking s voľbou IDF metódy)."""
    try:
        import indexer
    except ImportError:
        print("Chýba indexer.py – mal by byť vedľa tohto súboru.")
        return
    indexer.cli_menu()


# ---- QA (samostatný modul qa.py) ----

def run_qa():
    """Prepne na qa.py – odpovede nad dátami (otázky sa kladú po ANGLICKY)."""
    try:
        import qa
    except ImportError:
        print("Chýba qa.py – mal by byť vedľa tohto súboru.")
        return
    qa.ask_loop()


def show_menu():
    print()
    print("=" * 46)
    print("                FISHBASE TOOL")
    print("=" * 46)
    print(f"  {OUTPUT_DIR + '/':<14} {fmt(count_html(OUTPUT_DIR)):>8} stránok")
    print(f"  {LINKED_DIR + '/':<14} {fmt(count_html(LINKED_DIR)):>8} stránok")
    print(f"  {EXTRACT_OUTPUT_FILE:<14} {fmt(count_csv_rows(EXTRACT_OUTPUT_FILE)):>8} riadkov")
    print("-" * 46)
    print("  1 - CRAWLER")
    print("  2 - EXTRACTOR")
    print("  3 - INDEXER (inverzný index + TF-IDF rank)")
    print("  4 - OTÁZKY / QA (vyber typ otázky, doplníš len údaj)")
    print("  0 - Koniec")
    print("=" * 46)


ACTIONS = {
    "1": run_crawler, "crawler": run_crawler,
    "2": run_extractor, "extractor": run_extractor,
    "extractor_bs4": run_extractor_bs4, "bs4": run_extractor_bs4,
    "extractor_regex": run_extractor_regex, "regex": run_extractor_regex,
    "3": run_indexer, "indexer": run_indexer,
    "4": run_qa, "qa": run_qa, "ask": run_qa, "otazky": run_qa, "faq": run_qa,
}


def main():
    # Rýchle spustenie bez menu: python scraper.py crawler|extractor
    if len(sys.argv) > 1:
        action = ACTIONS.get(sys.argv[1].lower())
        if action is None:
            print("Použitie: python scraper.py "
                  "[crawler|extractor|extractor_bs4|extractor_regex|indexer|qa]")
            return
        action()
        return

    while True:
        show_menu()

        try:
            choice = input("Vyber (0-4): ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return

        if choice in ("0", "q", "quit", "exit"):
            return

        action = ACTIONS.get(choice)
        if action is None:
            print("Neplatná voľba.")
            continue

        print()
        try:
            action()
        except KeyboardInterrupt:
            print("\nPrerušené.")

        try:
            input("\nEnter = späť do menu ")
        except (EOFError, KeyboardInterrupt):
            print()
            return


if __name__ == "__main__":
    main()
