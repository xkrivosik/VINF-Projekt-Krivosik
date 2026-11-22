"""
EXTRACTOR – verzia používa IBA regexy (bez BeautifulSoup4 a lxml).

Samostatný program:
    python extractor_regex.py                       # crawl_data/ -> fish_data.csv
    python extractor_regex.py VSTUP_DIR VYSTUP_CSV  # vlastný vstup/výstup

Závislosti: iba štandardná knižnica Pythona (re, csv, pathlib, ...).

Je začlenený aj do fishbase toolu (scraper.py): po voľbe „2 - EXTRACTOR“
sa dá vybrať BeautifulSoup verzia alebo táto regexová. Pri spustení z menu
dostane hook na regexové doplnenie údajov z linked_data, rovnako ako
bs4 verzia; samostatný beh tento doplnkový krok vynechá.

Výstupné CSV má rovnaké stĺpce (FIELDS) aj formát (delimiter ';', UTF-8-BOM)
ako extractor v scraper.py, takže s ním pracuje aj indexer.py a qa.py.
Vďaka tomu funguje aj striedanie oboch extractorov nad jedným súborom
(preskakuje ID, ktoré už sú v CSV).

Resume: každý riadok sa zapisuje hneď, takže po prerušení (Ctrl+C)
sa nabudúce pokračuje od prvej nespracovanej stránky.

Parsovanie HTML bez DOM:
    * text elementu  = odstránenie komentárov, script/style a všetkých tagov
                       regexom + dekódovanie HTML entít (re + html.entities)
    * obsah sekcie   = vyvážený <div>...</div> nájdený počítaním hlbky
                       tokenov <div / </div (regexom), lebo regex nedokáže
                       spárovať vnorené zátvorky sám
    * sekcie stránky = nadpisy <h1 class="slabel..."> a prvý
                       <div class="smallSpace"> za nimi (rovnako ako bs4
                       verzia: find_next_sibling -> find_next)
"""

import csv
import html.entities
import os
import re
import sys
from collections import Counter
from pathlib import Path

# =====================================================================
#  KONFIGURÁCIA – stĺpce musia sedieť s extractora v scraper.py,
#  inoz load_done_ids nahlási SchemaMismatch (inak by sa CSV miešalo
#  s inou verziou stĺpcov).
# =====================================================================

FIELDS = [
    "id", "status",
    # názvoslovie a klasifikácia
    "scientific_name", "genus", "species", "author", "year", "common_name",
    "class_name", "order", "family", "family_id", "subfamily", "etymology",
    # prostredie
    "habitat", "zone", "migration",
    "depth_min_m", "depth_max_m", "depth_usual_min_m", "depth_usual_max_m",
    "climate_zone", "temp_min_c", "temp_max_c",
    "lat_from", "lat_to", "lon_from", "lon_to",
    "distribution",
    # veľkosť, hmotnosť, vek
    "maturity_lm_cm", "maturity_min_cm", "maturity_max_cm",
    "max_length_cm", "max_length_type", "common_length_cm", "common_length_type",
    "max_weight_kg", "max_age_years",
    # morfológia a biológia
    "dorsal_spines", "dorsal_soft_rays", "anal_spines", "anal_soft_rays", "vertebrae",
    "description", "biology", "life_cycle", "main_reference",
    # ochrana a využitie
    "iucn_status", "iucn_code", "iucn_date", "cites", "cms", "threat_to_humans",
    "human_uses", "uses_fisheries", "uses_aquaculture", "uses_gamefish", "uses_aquarium",
    "title_tags",
    # odhady z modelov
    "trophic_level", "trophic_level_se", "resilience", "generation_time_years",
    "pop_increase_r", "fishing_vulnerability", "fishing_vulnerability_score",
    "climate_vulnerability", "climate_vulnerability_score", "price_category",
    "phylogenetic_diversity", "lw_a", "lw_b",
    # výživové hodnoty (calcium/iron/zinc mg/100g, protein %, omega3 g/100g, selenium/vitamin A ug/100g)
    "nutr_protein", "nutr_calcium", "nutr_iron", "nutr_zinc",
    "nutr_omega3", "nutr_selenium", "nutr_vitamina",
]

EXTRACT_INPUT_DIR = "crawl_data"      # odkiaľ číta stránky (výstup crawlera)
EXTRACT_OUTPUT_FILE = "fish_data.csv"  # kam zapisuje (1 riadok = 1 druh)
CSV_DELIMITER = ";"
PROGRESS_EVERY = 250                   # ako často vypisovať priebeh


# =====================================================================
#  POMOCNÉ REGEXY (zhodné s extractora v scraper.py)
# =====================================================================

WS_RE = re.compile(r"\s+")
NUMBER_RE = re.compile(r"^-?\d+(?:\.\d+)?$")
MERISTIC_RE = re.compile(r"^\d+(?:\s*-\s*\d+)?$")

# Odkazy na literatúru: "(Ref. 12345)", "(Ref. 12345, 67890)", "(Ref. 54980; 113699)"
# a "(Ref. 11017, p. 74)" (stránka za číslom). Oddeľovač MUSÍ byť čiarka/bodkočiarka.
# Všetky kvantifikátory sú possessive (Python 3.11+) – bez nich by spätné
# prehľadávanie nepodarého lookaheadu bolo exponenciálne.
REF_ITEM = r"(?:\s*+[,;]\s*+(?:(?:Ref|pp?)\.\s*+)?\d++[a-z]?)"
REF_BEFORE_PUNCT_RE = re.compile(
    r"\s*+\(Ref\.\s*\d++[a-z]?" + REF_ITEM + r"*+\s*+\)\s++(?=[;,.)])")
REF_RE = re.compile(
    r"\s*+\(Ref\.\s*\d++[a-z]?" + REF_ITEM + r"*+\s*+\)")

# Nadpis sekcie (prefix, lowercase) -> kľúč, podľa ktorého sa sekcia vyhľadáva.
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


# =====================================================================
#  HTML -> TEXT / OBSAH ELEMENTU IBA POMOCOU REGEXOV
# =====================================================================

COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
SCRIPT_STYLE_RE = re.compile(r"<(script|style)\b.*?</\1\s*>", re.S | re.I)
TAG_RE = re.compile(r"<[^>]+>")

# HTML entity: číselná (&#382;, &#xFC;) alebo pomenovaná (&nbsp;, &amp;, ...)
ENTITY_RE = re.compile(r"&(#[Xx][0-9A-Fa-f]+|#\d+|[A-Za-z][A-Za-z0-9]*);")


def entity_repl(match):
    """Nahradí jednu HTML entitu jej znakom (nezmení neznámené pomenovanie)."""
    body = match.group(1)
    if body.startswith("#"):
        try:
            if body[1] in "Xx":
                return chr(int(body[2:], 16))
            return chr(int(body[1:]))
        except ValueError:
            return match.group(0)
    char = html.entities.html5.get(body + ";")
    return char if char is not None else match.group(0)


def html_to_text(fragment):
    """
    Text elementu bez DOM: odstráni komentáre, script/style a tagy,
    potom dekóduje entity. Ekvivalent bs4 element.get_text() –
    text susedných tagov spája BEZ medzery (medzery v texte pochádzajú
    z textových uzlov HTML, nie zo samých tagov).
    """
    if not fragment:
        return ""
    text = COMMENT_RE.sub(" ", fragment)
    text = SCRIPT_STYLE_RE.sub(" ", text)
    text = TAG_RE.sub("", text)
    return ENTITY_RE.sub(entity_repl, text)


# vyvážený <div>...</div>: tokeny <div a </div sa počítajú (regex sám
# nedokáže párovať vnorené zátvorky, preto mikro-stavový automat)
DIV_OPEN_AT_RE = re.compile(r"<div\b[^>]*>", re.I)
DIV_TOKEN_RE = re.compile(r"<(/?)div\b[^>]*>", re.I)


def div_inner(html, start):
    """
    Obsah vnútri vyváženého <div>, ktorý začína na pozícii `start`
    (vrátane jeho otváracieho tagu). None ak tag nie je uzavretý.
    """
    opener = DIV_OPEN_AT_RE.match(html, start)
    if opener is None:
        return None

    depth = 1
    for token in DIV_TOKEN_RE.finditer(html, opener.end()):
        if token.group(1):
            depth -= 1
            if depth == 0:
                return html[opener.end():token.start()]
        else:
            depth += 1
    return None


def tag_block_inner(html, tag, attr_regex, search_from=0):
    """
    Obsah vnútri prvého <tag ...>, ktorého otvárací tag zodpovedá
    `attr_regex` (napr. id="ss-main"). Pre <div> rieši vnorenie
    počítaním tokenov, pre iné tagy stačí nedotieravý regex do
    zatváracieho tagu (v týchto stránkach sa vnárajú len cez div).
    """
    opener = re.search(
        r"<" + tag + r"\b[^>]*" + attr_regex + r"[^>]*>",
        html, re.I)
    if opener is None or opener.start() < search_from:
        return None

    if tag == "div":
        return div_inner(html, opener.start())

    closer = re.compile(r"</" + tag + r"\s*>", re.I).search(html, opener.end())
    if closer is None:
        return None
    return html[opener.end():closer.start()]


def has_tag_with_attr(html, tag, attr_regex):
    """Existuje na stránke <tag> s atribútom podľa regexu?"""
    return re.search(
        r"<" + tag + r"\b[^>]*" + attr_regex, html, re.I) is not None


# =====================================================================
#  ZÁKLADNÉ POMOCNÍCKE FUNKCIE (logika zhodná so scraper.py)
# =====================================================================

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


# =====================================================================
#  SEKCIE STRÁNKY (ekvivalent get_sections / section_text zo scraper.py)
# =====================================================================

# <h1 class="slabel ...">...</h1>  (trieda musí obsahovať token "slabel")
H1_SLABEL_RE = re.compile(
    r'<h1\b[^>]*\bclass="[^"]*\bslabel\b[^"]*"[^>]*>(.*?)</h1\s*>',
    re.S | re.I)

# otvárací tag divu, ktorého class obsahuje token "smallSpace"
SMALLSPACE_OPEN_RE = re.compile(
    r'<div\b[^>]*\bclass="[^"]*\bsmallSpace\b[^"]*"', re.I)


def get_sections(main_html):
    """
    Vráti {kľúč: html_obsahu} – ku každému nadpisu h1.slabel obsah
    prvého div.smallSpace za ním (rovnaké správanie ako bs4
    find_next_sibling -> find_next; sekcia "Biology" je vnútri
    formulára, preto sa hľadá v celem zvyšku dokumentu, nie len
    v nasledujúcom súrodencovi).
    """
    sections = {}

    for heading in H1_SLABEL_RE.finditer(main_html):
        key = section_key(html_to_text(heading.group(1)))
        if key is None or key in sections:
            continue

        opener = SMALLSPACE_OPEN_RE.search(main_html, heading.end())
        if opener is None:
            continue
        content = div_inner(main_html, opener.start())
        if content is not None:
            sections[key] = content

    return sections


def section_html_text(sections, key):
    """Vyčistený text sekcie (bez odkazov Ref.) alebo None."""
    fragment = sections.get(key)
    if fragment is None:
        return None
    return strip_refs(clean(html_to_text(fragment))).strip(" ;") or None


# =====================================================================
#  JEDNOTLIVÉ SEKCIE (parse_names, parse_classification, ...)
# =====================================================================

def parse_names(html, row):
    """Meno, autorstvo, bežný názov, titulok stránky (div#ss-sciname)."""
    container = tag_block_inner(html, "div", r'\bid="ss-sciname"')
    h1 = None
    if container:
        m = re.search(r"<h1\b[^>]*>(.*?)</h1\s*>", container, re.S | re.I)
        h1 = m.group(1) if m else None
    full = clean(html_to_text(h1)) if h1 else ""

    spans = re.findall(
        r'<span\b[^>]*\bclass="[^"]*\bsciname\b[^"]*"[^>]*>(.*?)</span\s*>',
        h1 or "", re.S | re.I)
    if len(spans) >= 2:
        genus, species = clean(html_to_text(spans[0])), clean(html_to_text(spans[1]))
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

    # bežný názov: <span class="sheader2">Indian threadfish</span>
    common = re.search(
        r'<span\b[^>]*\bclass="[^"]*\bsheader2\b[^"]*"[^>]*>(.*?)</span\s*>',
        container or "", re.S | re.I)
    row["common_name"] = (clean(html_to_text(common.group(1)))
                          if common else None)

    # <title>Genus species, bežný názov : fisheries, aquarium</title>
    # -> "fisheries, aquarium" (ak titulok nemá ':', tags sú None)
    title = re.search(r"<title\b[^>]*>(.*?)</title\s*>", html, re.S | re.I)
    title_text = clean(html_to_text(title.group(1))) if title else ""
    row["title_tags"] = (title_text.rsplit(":", 1)[-1].strip()
                         if ":" in title_text else None) or None


def parse_classification(sections, row):
    """Trieda/poradie/čeľaď/podčeľaď + etymológia."""
    fragment = sections.get("classification")
    if fragment is None:
        return

    text = strip_refs(clean(html_to_text(fragment)))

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
    link = re.search(
        r'(<a\b[^>]*\bhref="([^"]*FamilySummary[^"]*)"[^>]*>)(.*?)</a\s*>',
        fragment, re.S | re.I)
    if link:
        # v atribúte môžu byť entity (&amp;) – pre [?&]ID= je to jedno
        row["family"] = clean(html_to_text(link.group(3))) or row["family"]
        row["family_id"] = find(r"[?&]ID=(\d+)", link.group(2))

    # "Etymology: Salmo: Latin, salmo = salmon (Ref. 45335); salar: ..."
    if "Etymology" in text:
        etymology = text.split("Etymology", 1)[1]
        etymology = etymology.split("More on author:", 1)[0]
        row["etymology"] = clean(etymology).lstrip(":").strip() or None


def parse_environment(sections, row):
    """Habitat, zóna, migrácia, hĺbka, klíma, súradnice."""
    text = section_html_text(sections, "environment")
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


def parse_size(sections, row):
    """Pohlavná zrelosť, maximálne rozmery, váha, vek."""
    text = section_html_text(sections, "size")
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


def parse_description(sections, row):
    """Text popisu + meristické znaky."""
    text = section_html_text(sections, "description")
    if not text:
        return

    row["description"] = text
    row["dorsal_spines"] = meristic(text, r"Dorsal\s+spines\s*(?:\(total\))?\s*:")
    row["dorsal_soft_rays"] = meristic(
        text, r"Dorsal\s+soft\s+rays\s*(?:\(total\))?\s*:")
    row["anal_spines"] = meristic(text, r"Anal\s+spines\s*(?:\(total\))?\s*:")
    row["anal_soft_rays"] = meristic(text, r"Anal\s+soft\s+rays\s*(?:\(total\))?\s*:")
    row["vertebrae"] = meristic(text, r"Vertebrae\s*(?:\(total\))?\s*:")


def parse_status_and_uses(sections, row):
    """IUCN/CITES/CMS, nebezpečenstvo, využitie."""
    # IUCN: "Near Threatened (NT) ; Date assessed: 16 February 2009"
    iucn = section_html_text(sections, "iucn")
    if iucn:
        row["iucn_status"] = clean(iucn.split("(", 1)[0]) or None
        row["iucn_code"] = find(r"\(([A-Z]{2})\)", iucn)
        row["iucn_date"] = find(r"Date assessed:\s*(.+)$", iucn)

    row["cites"] = section_html_text(sections, "cites")
    row["cms"] = section_html_text(sections, "cms")
    row["threat_to_humans"] = section_html_text(sections, "threat")

    # "Fisheries: highly commercial; aquaculture: commercial; gamefish: yes"
    uses = section_html_text(sections, "human_uses")
    if not uses:
        return

    row["human_uses"] = uses
    for word, field in (("fisheries", "uses_fisheries"),
                        ("aquaculture", "uses_aquaculture"),
                        ("gamefish", "uses_gamefish"),
                        ("aquarium", "uses_aquarium")):
        value = find(rf"(?:^|;)\s*{word}\s*:\s*([^;]+)", uses, re.I)
        row[field] = clean(value) or None


TR_RE = re.compile(r"<tr\b[^>]*>(.*?)</tr\s*>", re.S | re.I)
CELL_RE = re.compile(r"<t([dh])\b[^>]*>(.*?)</t\1\s*>", re.S | re.I)


def parse_estimates(html, row):
    """Tabuľka 'Estimates based on models' (table#estimates_model)."""
    table = tag_block_inner(html, "table", r'\bid="estimates_model"')
    if table is None:
        return

    for tr in TR_RE.findall(table):
        cells = CELL_RE.findall(tr)  # [(d|H, obsah), ...] – bez vnorených buniek
        if len(cells) < 2:
            continue

        label = strip_refs(clean(html_to_text(cells[0][1]))).lower()
        value = clean(html_to_text(cells[1][1]))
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


# =====================================================================
#  parse_page – vstupný bod extrakcie jednej stránky
# =====================================================================

def parse_page(html, fish_id):
    """Vráti dict so všetkými stĺpcami z FIELDS pre jednu stránku."""
    row = {f: None for f in FIELDS}
    row["id"] = fish_id

    # script/style sem nechceme ani v textoch (rovnako ako bs4 decompose)
    html = SCRIPT_STYLE_RE.sub(" ", COMMENT_RE.sub(" ", html))

    if not (has_tag_with_attr(html, "div", r'\bid="ss-sciname"')
            and has_tag_with_attr(html, "div", r'\bid="ss-main"')):
        page_text = html_to_text(html)
        row["status"] = "not_public" if "not in the public version" in page_text \
            else "no_data"
        return row

    main_html = tag_block_inner(html, "div", r'\bid="ss-main"')
    sections = get_sections(main_html)

    parse_names(html, row)
    parse_classification(sections, row)
    parse_environment(sections, row)
    row["distribution"] = section_html_text(sections, "distribution")
    parse_size(sections, row)
    parse_description(sections, row)
    row["biology"] = section_html_text(sections, "biology")
    row["life_cycle"] = section_html_text(sections, "life_cycle")
    row["main_reference"] = section_html_text(sections, "main_reference")
    parse_status_and_uses(sections, row)
    parse_estimates(html, row)

    row["status"] = "ok"
    return row


# =====================================================================
#  CSV + RESUME (rovnaké správanie ako run_extractor v scraper.py)
# =====================================================================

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


def file_sort_key(path):
    return (0, int(path.stem)) if path.stem.isdigit() else (1, path.stem)


def run_extractor(in_dir=EXTRACT_INPUT_DIR, out_path=EXTRACT_OUTPUT_FILE,
                  enrich_fn=None):
    """
    enrich_fn: voliteľná funkcia enrich_fn(out_path) s rovnakým rozhraním
    ako scraper.enrich_from_linked_data – doplní chýbajúce polia z
    linked_data (tento krok je regexový aj v scraper.py, takže funguje
    aj bez BeautifulSoup; samostatný beh tohto súboru ho bez hooku preskočí).
    """
    in_dir = Path(in_dir)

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

    if enrich_fn is not None:
        try:
            enriched = enrich_fn(out_path)
        except Exception as exc:
            enriched = 0
            print(f"linked_data merge: zlyhal: {exc}")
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


if __name__ == "__main__":
    args = sys.argv[1:]
    if len(args) > 2:
        print("Použitie: python extractor_regex.py [vstup_dir] [vystup_csv]")
        sys.exit(1)
    run_extractor(
        args[0] if len(args) >= 1 else EXTRACT_INPUT_DIR,
        args[1] if len(args) >= 2 else EXTRACT_OUTPUT_FILE,
    )
