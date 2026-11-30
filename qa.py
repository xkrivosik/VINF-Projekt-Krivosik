"""
QA: answers over the FishBase data (layer on top of indexer.py + fish_data.csv).

You do NOT type full sentences - you pick the question and enter only the part
that changes (species name, region, size). The records are English, so the data
you enter is English too.

Spustenie / Usage:
    python qa.py                          # MENU: choose a question, fill in data
    python qa.py diet "Northern pike"     # CLI: command + data
    python qa.py chars "Northern pike"
    python qa.py name "Esox lucius"
    python qa.py lives "Atlantic salmon" Norway
    python qa.py region Australia
    python qa.py size "80 cm"             # also: python qa.py size "80 cm" Europe
    python qa.py ask "fish reaching 80 cm"     # free question (a full sentence)
    python qa.py what fish live in Australia   # also accepted as a free question
    python scraper.py                          # menu item "4 - OTÁZKY / QA"

Question types (the varying part in brackets):
  1. diet            [species]      -> what does it eat?
  2. chars           [species]      -> main characteristics
  3. name            [species]      -> scientific name (+ author, etymology)
  4. lives           [species][region] -> does it live there?
                                       -> YES / NO / PROBABLY (estimate)
  5. region          [region][size] -> list of fish occurring there
                                       (evidence: distribution text or coordinates)
  6. size            [size][region] -> list of fish by max_length_cm
                                       (>= by default, <= / ~ via "no longer than",
                                        "up to", "around")
  7. ask             [sentence]     -> free question (keyword intent detection)

Species resolution order:
    1) scientific name in the input (Salmo salar)
    2) common English name (Northern pike)
    3) TF-IDF full-text search through the inverted index from indexer.py

Notes:
    * Answers come from fish_data.csv (13 764 rows with status = ok).
    * FishBase distribution text does not always contain the country name
      (e.g. "Slovakia" never appears) - for such regions the answer matches
      the fish bounding box and clearly labels the result as an ESTIMATE.
"""


import argparse
import csv
import re
import sys

import indexer


# =====================================================================
#  KONFIGURÁCIA
# =====================================================================

CSV_FILE = indexer.CSV_FILE
CSV_DELIMITER = indexer.CSV_DELIMITER

DEFAULT_LIST_LIMIT = 15         # koľko rýb sa ukáže v zozname
MAX_TEXT = 600                  # koľko znakov z dlhého poľa citovať
SENTENCES_DIET = 4              # koľko viet o potrave vrátiť
SENTENCES_DESC = 2              # koľko viet popisu / biológie citovať


# =====================================================================
#  SLOVNÍKY
# =====================================================================

# ---- 1) REGIONS: aliases in the query + what to look for in distribution ----
#
# names  : English aliases in the query (prefix matching allows inflection:
#          "australia" also matches "Australia's", "australias")
# stems  : word stems searched in the "distribution" field (word prefix)
# bbox   : (lat_min, lat_max, lon_min, lon_max) - used when the text has no hit
REGIONS = [
    {"key": "slovensko", "label": "Slovakia",
     "names": ("slovakia", "slovak", "slovak republic"),
     "stems": ("slovakia", "slovak"),
     "bbox": (47.7, 49.6, 17.1, 22.6)},
    {"key": "cesko", "label": "Czechia",
     "names": ("czech", "czechia", "czech republic"),
     "stems": ("czech",),
     "bbox": (48.5, 51.1, 12, 18.9)},
    {"key": "madarsko", "label": "Hungary",
     "names": ("hungary", "hungarian"),
     "stems": ("hungary", "hungarian"),
     "bbox": (45.7, 48.6, 16.1, 22.9)},
    {"key": "rakusko", "label": "Austria",
     "names": ("austria", "austrian"),
     "stems": ("austria", "austrian"),
     "bbox": (46.4, 49, 9.5, 17.2)},
    {"key": "polsko", "label": "Poland",
     "names": ("poland", "polish"),
     "stems": ("poland", "polish"),
     "bbox": (49, 54.9, 14.1, 24.1)},
    {"key": "nemecko", "label": "Germany",
     "names": ("germany", "german"),
     "stems": ("germany", "german"),
     "bbox": (47.3, 55.1, 5.9, 15)},
    {"key": "francuzsko", "label": "France",
     "names": ("france", "french"),
     "stems": ("france", "french"),
     "bbox": (42.3, 51.1, -5.1, 8.2)},
    {"key": "spanielsko", "label": "Spain",
     "names": ("spain", "spanish", "iberian"),
     "stems": ("spain", "spanish", "iberian"),
     "bbox": (36, 43.8, -9.3, 3.3)},
    {"key": "taliansko", "label": "Italy",
     "names": ("italy", "italian"),
     "stems": ("italy", "italian"),
     "bbox": (36.6, 47.1, 6.6, 18.5)},
    {"key": "norsko", "label": "Norway",
     "names": ("norway", "norwegian"),
     "stems": ("norway", "norwegian"),
     "bbox": (58, 71.2, 4.6, 31.1)},
    {"key": "svedsko", "label": "Sweden",
     "names": ("sweden", "swedish"),
     "stems": ("sweden", "swedish"),
     "bbox": (55.3, 69.1, 11, 24.2)},
    {"key": "rusko", "label": "Russia",
     "names": ("russia", "russian"),
     "stems": ("russia", "russian"),
     "bbox": (41.1, 81.9, 19.3, 180)},
    {"key": "ukrajina", "label": "Ukraine",
     "names": ("ukraine", "ukrainian"),
     "stems": ("ukraine", "ukrainian"),
     "bbox": (44.4, 52.4, 22.1, 40.2)},
    {"key": "chorvatsko", "label": "Croatia",
     "names": ("croatia", "croatian"),
     "stems": ("croatia", "croatian"),
     "bbox": (42.4, 46.6, 13.4, 19.4)},
    {"key": "slovinsko", "label": "Slovenia",
     "names": ("slovenia", "slovenian"),
     "stems": ("slovenia", "slovenian"),
     "bbox": (45.4, 46.9, 13.4, 16.6)},
    {"key": "grecko", "label": "Greece",
     "names": ("greece", "greek"),
     "stems": ("greece", "greek"),
     "bbox": (34.8, 41.8, 19.4, 29.6)},
    {"key": "rumunsko", "label": "Romania",
     "names": ("romania", "romanian"),
     "stems": ("romania", "romanian"),
     "bbox": (43.6, 48.3, 20.3, 29.7)},
    {"key": "portugalsko", "label": "Portugal",
     "names": ("portugal", "portuguese"),
     "stems": ("portugal", "portuguese"),
     "bbox": (36.9, 42.2, -9.5, -6.2)},
    {"key": "evropa", "label": "Europe",
     "names": ("europe", "european", "eurasia"),
     "stems": ("europe", "european", "eurasia", "palearctic"),
     "bbox": (35, 72, -25, 45)},
    {"key": "afrika", "label": "Africa",
     "names": ("africa", "african"),
     "stems": ("africa", "african"),
     "bbox": (-35, 37, -18, 51)},
    {"key": "juzna_afrika", "label": "South Africa",
     "names": ("south africa", "south african"),
     "stems": ("south africa", "south african"),
     "bbox": (-34.9, -22.1, 16.5, 32.9)},
    {"key": "azia", "label": "Asia",
     "names": ("asia", "asian", "asiatic"),
     "stems": ("asia", "asian"),
     "bbox": (-10, 78, 25, 180)},
    {"key": "australia", "label": "Australia",
     "names": ("australia", "australian"),
     "stems": ("australia", "australian"),
     "bbox": (-44, -10, 112, 154)},
    {"key": "novy_zeland", "label": "New Zealand",
     "names": ("new zealand", "zealand"),
     "stems": ("new zealand",),
     "bbox": (-47, -34, 166, 179)},
    {"key": "amerika", "label": "America",
     "names": ("america", "american", "americas"),
     "stems": ("america", "american"),
     "bbox": (-56, 75, -170, -34)},
    {"key": "usa", "label": "USA",
     "names": ("usa", "united states", "united states of america"),
     "stems": ("usa", "united states"),
     "bbox": (24, 50, -125, -66)},
    {"key": "severna_amerika", "label": "North America",
     "names": ("north america", "north american"),
     "stems": ("north america", "north american"),
     "bbox": (25, 75, -170, -52)},
    {"key": "juzna_amerika", "label": "South America",
     "names": ("south america", "south american"),
     "stems": ("south america", "south american"),
     "bbox": (-56, 13, -82, -34)},
    {"key": "kanada", "label": "Canada",
     "names": ("canada", "canadian"),
     "stems": ("canada", "canadian"),
     "bbox": (41.8, 83.2, -141, -52.6)},
    {"key": "mexiko", "label": "Mexico",
     "names": ("mexico", "mexican"),
     "stems": ("mexico", "mexican"),
     "bbox": (14.5, 32.7, -118.4, -86.7)},
    {"key": "brazilia", "label": "Brazil",
     "names": ("brazil", "brazilian"),
     "stems": ("brazil",),
     "bbox": (-33.8, 5.3, -74, -34.8)},
    {"key": "argentina", "label": "Argentina",
     "names": ("argentina", "argentinian"),
     "stems": ("argentina",),
     "bbox": (-55.1, -21.8, -73.6, -53.6)},
    {"key": "cina", "label": "China",
     "names": ("china", "chinese"),
     "stems": ("china", "chinese"),
     "bbox": (18.2, 53.6, 73.5, 134.8)},
    {"key": "india", "label": "India",
     "names": ("india", "indian"),
     "stems": ("india", "indian"),
     "bbox": (6.7, 35.5, 68.1, 97.4)},
    {"key": "japonsko", "label": "Japan",
     "names": ("japan", "japanese"),
     "stems": ("japan", "japanese"),
     "bbox": (24, 45.6, 122.9, 145.9)},
    {"key": "indonezia", "label": "Indonesia",
     "names": ("indonesia", "indonesian"),
     "stems": ("indonesia", "indonesian"),
     "bbox": (-11, 6, 95, 141)},
    {"key": "filipiny", "label": "Philippines",
     "names": ("philippines", "philippine"),
     "stems": ("philippines",),
     "bbox": (4.6, 21.2, 116.9, 126.6)},
    {"key": "thajsko", "label": "Thailand",
     "names": ("thailand", "thai"),
     "stems": ("thailand", "thai"),
     "bbox": (5.6, 20.5, 97.3, 105.7)},
    {"key": "vietnam", "label": "Vietnam",
     "names": ("vietnam", "vietnamese"),
     "stems": ("vietnam", "vietnamese"),
     "bbox": (8.4, 23.4, 102.1, 109.5)},
    {"key": "korea", "label": "Korea",
     "names": ("korea", "korean"),
     "stems": ("korea", "korean"),
     "bbox": (33.1, 38.6, 124.6, 131.9)},
    {"key": "egypt", "label": "Egypt",
     "names": ("egypt", "egyptian"),
     "stems": ("egypt", "egyptian"),
     "bbox": (22, 31.7, 24.7, 36.9)},
    {"key": "madagaskar", "label": "Madagascar",
     "names": ("madagascar",),
     "stems": ("madagascar",),
     "bbox": (-25.6, -11.9, 43.2, 50.5)},
    # ---- moria, rieky a jazerá (doplnené po evaluácii, KROK 6) ----
    # Pri vodných plochách sa hľadá len text v distribution (bbox by zachytil
    # aj ryby z okolitej pevniny / iných povodí).
    {"key": "cierne_more", "label": "Black Sea",
     "names": ("black sea",), "stems": ("black sea",), "bbox": None},
    {"key": "kaspicke_more", "label": "Caspian Sea",
     "names": ("caspian sea", "caspian"), "stems": ("caspian",), "bbox": None},
    {"key": "baltske_more", "label": "Baltic Sea",
     "names": ("baltic sea", "baltic"), "stems": ("baltic",), "bbox": None},
    {"key": "severne_more", "label": "North Sea",
     "names": ("north sea",), "stems": ("north sea",), "bbox": None},
    {"key": "stredozemne_more", "label": "Mediterranean Sea",
     "names": ("mediterranean sea", "mediterranean"),
     "stems": ("mediterranean",), "bbox": None},
    {"key": "cervene_more", "label": "Red Sea",
     "names": ("red sea",), "stems": ("red sea",), "bbox": None},
    {"key": "dunaj", "label": "Danube",
     "names": ("danube",), "stems": ("danub",), "bbox": None},
    {"key": "amazonka", "label": "Amazon",
     "names": ("amazon", "amazonia", "amazon river", "amazon basin"),
     "stems": ("amazon",), "bbox": None},
    {"key": "nil", "label": "Nile",
     "names": ("nile",), "stems": ("nile",), "bbox": None},
    {"key": "mekong", "label": "Mekong",
     "names": ("mekong",), "stems": ("mekong",), "bbox": None},
    {"key": "viktoria", "label": "Lake Victoria",
     "names": ("lake victoria",), "stems": ("lake victoria",), "bbox": None},
    {"key": "tanganika", "label": "Lake Tanganyika",
     "names": ("lake tanganyika", "tanganyika"), "stems": ("tanganyika",),
     "bbox": None},
    {"key": "malawi_jazero", "label": "Lake Malawi",
     "names": ("lake malawi", "lake nyasa"), "stems": ("lake malawi", "nyasa"),
     "bbox": None},
]


# ---- 3) INTENT KEYWORDS (normalized, matched as substrings) ----

KW_NAME = ("scientific name", "scientific", "latin name", "latin",
           "binomial", "species name", "taxonomy", "name", "names")
KW_DIET = (" eat", " eats", "eating", "eaten", "food", "diet", "feed",
           "feeds", "feeding", "prey", "consume", "graze", "forage",
           "omnivor", "carnivor", "herbivor", "piscivor")
KW_CHAR = ("characteristic", "features", "describe", "description", "about",
           "information", "traits", "facts", "main", "look like")
KW_OCC = ("occur", "occurrence", "found in", "live in", "lives in", "inhabit",
          "distributed", "distribution", "where", "native", "indigenous",
          "present in", "range of", "swim")
KW_SIZE = ("size", "length", "longer", "bigger", "big", "large", "grow",
           "reaches", "reach", "reaching", "at least", "over", "than")

# words that are NOT part of a fish name (dropped before resolving the species)
NOISE = frozenset("""
the a an is are was were be been being do does did doing what which how why when
where who whom whose this that these those there here of to for with and or but
if then than as at by from into over under about after before between during
fish fishes species kind sort type kinds show find list many much more most
all any some each other such only just also very tell give
size length sizes lengths long longer short shorter big bigger large larger
largest small smallest reach reaches reaching grow grows grown than over
eat eats eating eaten feed feeds feeding fed food diet diets prey consume grazes
graze forage forages
scientific science name names nomenclature taxonomy binomial
characteristic characteristics feature features describe description describing
detail details info information facts fact main primary key traits trait
biology biological
occur occurs occurred occurring distribution distributed distribute range ranges
live lives lived living native indigenous present found inhabits inhabit
habitat habitats
i me my you your it its they them their we our can could would should may might
which what where when how many much
""".split()) | indexer.STOPWORDS   # + štandardné anglické stop-slová z indexer.py
                                  # (in, on, no, not, ... – aby sa fráza
                                  #  "atlantic salmon in" nerozbila na tokeny)

# potravné slová (pre výber viet z poľa "biology"), hľadajú sa ako celé slová
DIET_WORDS = (
    "feed", "feeds", "feeding", "fed", "diet", "prey", "eats", "eat",
    "consume", "consumes", "graze", "grazes", "grazing", "plankton", "algae",
    "algal", "insect", "insects", "crustacean", "crustaceans", "zooplankton",
    "phytoplankton", "detritus", "mollusc", "molluscs", "shrimp", "prawn",
    "worms", "larvae", "vegetation", "leaves", "seeds", "benthic",
    "herbivorous", "carnivorous", "omnivorous", "piscivorous", "macrophyte",
    "diatom", "sponges", "corals", "forage", "forages", "browse", "browses",
    "periphyton", "zooplankter", "invertebrate", "mussels", "snails", "fry",
)

# vety s týmito slovami NIE sú odpoveďou na "čím sa živí"
DIET_SKIP = (
    "disease", "diseases", "marketed", "commercial", "fisher", "sold",
    "refrigerated", "frozen", "smoked", "canned", "price", "aquaculture",
)

NUM_RE = re.compile(r"\d+(?:[.,]\d+)?")
# jednotky aj vypísané slovom ("3 meters", "50 centimetres", "10 ft")
SIZE_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(millimet(?:er|re)s?|centimet(?:er|re)s?|"
                     r"decimet(?:er|re)s?|met(?:er|re)s?|feet|foot|ft|mm|cm|dm|m)\b",
                     re.I)
UNIT_CM = {"mm": 0.1, "cm": 1.0, "dm": 10.0, "m": 100.0, "ft": 30.48}


def unit_factor(unit):
    """'meters' -> 100, 'centimetre' -> 1, 'feet' -> 30.48, 'mm' -> 0.1."""
    u = unit.lower()
    if u in UNIT_CM:
        return UNIT_CM[u]
    if u in ("feet", "foot"):
        return UNIT_CM["ft"]
    return UNIT_CM[{"milli": "mm", "centi": "cm", "decim": "dm"}.get(u[:5], "m")]
BARE_NUM_RE = re.compile(r"(\d+(?:[.,]\d+)?)")
SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z(])")
WORD_RE = re.compile(r"[a-z0-9]+")
BBOX_FIELDS = ("lat_from", "lat_to", "lon_from", "lon_to")


# =====================================================================
#  POMOCNÉ FUNKCIE
# =====================================================================

def norm(text):
    """Normalizácia: bez diakritiky, malé písmená, stlačené medzery."""
    return indexer.strip_diacritics(text or "").lower()


def num(value):
    """'12.5' -> 12.5, '7' -> 7, '?' / None / '' -> None."""
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def sentences(text):
    """Rozdelí text na vety (jednoduché, ale pre naše polia postačujúce)."""
    text = re.sub(r"\s+", " ", text or "").strip()
    if not text:
        return []
    parts = SENT_SPLIT_RE.split(text)
    return [p.strip() for p in parts if p.strip()]


def clip(text, limit=MAX_TEXT):
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0] + " ..."


def fmt_bbox(bbox):
    """
    (lat0, lat1, lon0, lon1) -> "lat 37°N..72°N, lon 77°W..61°E" alebo None.

    Znamienko sa nahradí smerom (N/S, E/W), lebo konzola cp1250 nemá ≥ a
    záporné stupne v texte čitateľnejšie ako "-77".
    """
    if not bbox:
        return None

    def _one(value, pos, neg):
        return f"{abs(value):g}°{pos if value >= 0 else neg}"

    la0, la1, lo0, lo1 = bbox
    lat = f"{_one(min(la0, la1), 'N', 'S')}..{_one(max(la0, la1), 'N', 'S')}"
    lon = f"{_one(min(lo0, lo1), 'E', 'W')}..{_one(max(lo0, lo1), 'E', 'W')}"
    return f"lat {lat}, lon {lon}"


def species_bbox(row):
    """(lat_min, lat_max, lon_min, lon_max) alebo None."""
    try:
        lat0, lat1 = float(row["lat_from"]), float(row["lat_to"])
        lon0, lon1 = float(row["lon_from"]), float(row["lon_to"])
    except (TypeError, ValueError, KeyError):
        return None
    return min(lat0, lat1), max(lat0, lat1), min(lon0, lon1), max(lon0, lon1)


def bbox_intersects(a, b):
    """True, ak sa ohraničenia prekrývajú (aspoň v bode)."""
    return a[0] <= b[1] and b[0] <= a[1] and a[2] <= b[3] and b[2] <= a[3]


def human_length(cm):
    if cm is None:
        return "?"
    return f"{cm:g} cm"


_ROWS = None
_BY_ID = None
_BY_SCIENTIFIC = None
_BY_COMMON = None
_REGION_PATTERNS = None


def load_rows():
    """Načíta fish_data.csv (so status = ok) + predpočíta indexy."""
    global _ROWS, _BY_ID, _BY_SCIENTIFIC, _BY_COMMON

    if _ROWS is not None:
        return _ROWS

    with open(CSV_FILE, encoding="utf-8-sig", newline="") as f:
        rows = [r for r in csv.DictReader(f, delimiter=CSV_DELIMITER)
                if r.get("status") == "ok"]

    for row in rows:
        row["_dist_norm"] = norm(row.get("distribution"))
        row["_bbox"] = species_bbox(row)

    _ROWS = rows
    _BY_ID = {r["id"]: r for r in rows}

    _BY_SCIENTIFIC, _BY_COMMON = {}, {}
    for row in rows:
        sci = norm(row.get("scientific_name"))
        common = norm(row.get("common_name"))
        if sci:
            _BY_SCIENTIFIC.setdefault(sci, row)
        if common:
            _BY_COMMON.setdefault(common, row)

    return rows


# =====================================================================
#  PARSOVANIE DOPYTU
# =====================================================================

def _region_patterns():
    r"""
    [(region, translated regex)] – aliases are stemmed, so the same pattern
    matches the English inflection:

        "slovakia"      -> slovak\w*          (Slovakia, Slovak, ...)
        "australia"     -> australi\w*        (Australia, Australia's, ...)
        "north america" -> north\w*\s+amerik\w*   (North America, north american)

    Long stems may match a word prefix, short ones need an exact word,
    so e.g. "usa" cannot match the English word "use/using".
    """
    global _REGION_PATTERNS

    if _REGION_PATTERNS is None:
        out = []
        for region in REGIONS:
            for alias in region["names"]:
                parts = []
                for word in alias.split():
                    # orech jednej koncovej samohlásky: "slovensko" -> "slovensk",
                    # "australia" -> "australi" (NIE "austr" -> nechytí "austria")
                    stem = word[:-1] if word[-1] in "aeiouy" else word
                    if len(stem) >= 4:                  # prefix slova
                        parts.append(re.escape(stem) + r"\w*")
                    else:                               # krátky -> presná zhoda
                        parts.append(re.escape(word) + r"(?![a-z])")
                body = r"\s+".join(parts)
                out.append((region, re.compile(r"(?<![a-z])" + body)))
        _REGION_PATTERNS = out

    return _REGION_PATTERNS


def detect_region(query_norm):
    """Vráti (región, text bez názvu regiónu) alebo (None, text)."""
    best = None     # (dlzka_zhody, región, start, koniec)

    for region, pattern in _region_patterns():
        m = pattern.search(query_norm)
        if not m:
            continue
        end = m.end()                       # zhodu rozšír do konca slova
        while end < len(query_norm) and query_norm[end] in "abcdefghijklmnopqrstuvwxyz":
            end += 1
        span = end - m.start()
        if best is None or span > best[0]:
            best = (span, region, m.start(), end)

    if best is None:
        return None, query_norm

    _, region, start, end = best
    cleaned = query_norm[:start] + " " + query_norm[end:]
    return region, re.sub(r"\s+", " ", cleaned).strip()


def detect_size(query_norm):
    """
    Vráti (hodnota_v_cm, režim, odstránený text) alebo (None, None, text).

    Mode: '>=' reaching/at least (default), '<=' up to/at most,
          '~' around, '==' exactly.
    """
    mode = ">="
    for word, candidate in (("no longer than", "<="), ("up to", "<="),
                            ("at most", "<="), ("no more than", "<="),
                            ("maximum", "<="), ("under", "<="),
                            ("less than", "<="), ("shorter than", "<="),
                            ("around", "~"), ("approximately", "~"),
                            ("approx", "~"), ("roughly", "~"),
                            ("exactly", "==")):
        if word in query_norm:
            mode = candidate
            break

    m = SIZE_RE.search(query_norm)
    if m:
        value = float(m.group(1).replace(",", "."))
        unit = m.group(2).lower()
        cleaned = query_norm[:m.start()] + " " + query_norm[m.end():]
    else:
        if not any(w in query_norm for w in KW_SIZE):
            return None, None, query_norm
        b = BARE_NUM_RE.search(query_norm)
        if not b:
            return None, None, query_norm
        value = float(b.group(1).replace(",", "."))
        unit = "cm"                      # no unit next to "size" -> assume cm
        cleaned = query_norm[:b.start()] + " " + query_norm[b.end():]

    factor = unit_factor(unit)
    return value * factor, mode, re.sub(r"\s+", " ", cleaned).strip()


def has_keyword(query_norm, words):
    return any(w in query_norm for w in words)


def species_tokens(text):
    """Slová, ktoré môžu byť názvom ryby (odstránený šum a slovná zásoba)."""
    return [w for w in WORD_RE.findall(text) if w not in NOISE and len(w) > 1]


def resolve_species(text, rows):
    """
    Returns (row, how_resolved) or (None, None).
    Order: scientific name -> common name -> TF-IDF full-text search.
    """
    q = norm(text)
    tokens = species_tokens(q)
    if not tokens:
        return None, None

    # 1) scientific name in the query (genus + species, or genus alone)
    phrase = " ".join(tokens)
    if phrase in _BY_SCIENTIFIC:
        return _BY_SCIENTIFIC[phrase], "scientific name in query"
    for size in (3, 2):
        if len(tokens) >= size:
            cand = " ".join(tokens[:size])
            if cand in _BY_SCIENTIFIC:
                return _BY_SCIENTIFIC[cand], "scientific name in query"

    # 2) common (English) name, exact match over one or more words
    if phrase in _BY_COMMON:
        return _BY_COMMON[phrase], "common name"
    for common, row in _BY_COMMON.items():
        if len(tokens) >= 2 and common and common == " ".join(tokens):
            return row, "common name"

    # 3) full-text search through the inverted index (TF-IDF)
    results, used, missing = tfidf_search(phrase, top=5)
    required = 1 if len(tokens) < 2 else 2   # at least 2 terms when we have them
    for score, row, matched, ref in results:
        if row is not None and len(matched) >= required:
            return row, "TF-IDF match in text"

    return None, None


def tfidf_search(text, top=5):
    """Vyhľadanie cez invertovaný index (indexer.py, IDF = classic).

    Vracia ([(score, riadok, zhody, ref)], použité_termy, chýbajúce_termy).
    Riadok je None, ak dokument nechádza zodpovedať v fish_data.csv.
    """
    load_rows()
    index = indexer.load_index(indexer.index_path())
    results, used, missing, _ = indexer.search(index, text,
                                               method="classic", top=top)
    out = []
    for score, doc_id, matched in results:
        ref = index["docs"][doc_id]["ref"]
        row = _BY_ID.get(ref.split(":", 1)[-1])
        out.append((score, row, matched, ref))
    return out, used, missing


# =====================================================================
#  SPRACOVANIE ODPOVEDÍ
# =====================================================================

def match_region(rows, region):
    """
    Ryby v regióne. Vracia [(riadok, druh_zhody, dokaz)]:
        "text"     – koreň názvu je v poli distribution (spoľahlivé)
        "súradnice"– bounding box ryby sa prekrýva s regiónom (odhad)
    """
    stems = region.get("stems") or ()
    bbox = region.get("bbox")
    out = []

    for row in rows:
        hit = None
        for stem in stems:
            if re.search(r"(?<![a-z])" + re.escape(stem), row["_dist_norm"]):
                hit = stem
                break

        if hit:
            out.append((row, "text", hit))
        elif bbox and row["_bbox"] and bbox_intersects(row["_bbox"], bbox):
            out.append((row, "súradnice", None))

    # textové zhody sú istejšie, pri zhode cez súradnice uprednostníme
    # tenší areál (úzky box okolo regiónu je pravdepodobnejší než celosvetový druh)
    def sort_key(item):
        row, kind, _ = item
        text_hit = 0 if kind == "text" else 1
        bbox = row["_bbox"]
        area = 0.0 if kind == "text" else (
            (bbox[1] - bbox[0]) * (bbox[3] - bbox[2]) if bbox else 1e9)
        return (text_hit, area, -(num(row.get("max_length_cm")) or 0))

    out.sort(key=sort_key)
    return out


def match_size(rows, value_cm, mode):
    """Ryby podľa max dĺžky (max_length_cm)."""
    out = []
    for row in rows:
        length = num(row.get("max_length_cm"))
        if length is None:
            continue
        if mode == "<=":
            ok = length <= value_cm
        elif mode == "~":
            ok = abs(length - value_cm) <= 0.1 * value_cm
        elif mode == "==":
            ok = abs(length - value_cm) < 0.5
        else:
            ok = length >= value_cm
        if ok:
            out.append((row, length))

    out.sort(key=lambda item: -item[1] if mode != "<=" else item[1])
    return out


def diet_sentences(row):
    """Vety z poľa "biology", ktoré hovoria o potrave (celé slová).

    Skóre = súčet váh unikátnych zhôd (silné slovo = 2: feed/diet/prey/...,
    slabé = 1: insect/plankton/...). Najprv sa hľadajú vety so skóre >= 3,
    potom >= 2 a nakoniec >= 1. Vety o chorobách/obchode sa preskočia.
    """
    text = row.get("biology") or ""
    strong = ("feed", "feeds", "feeding", "diet", "prey", "preyed", "eat",
              "eats", "consume", "consumes", "graze", "grazes", "forage")
    scored = []

    for i, sent in enumerate(sentences(text)):
        low = sent.lower()
        if any(re.search(r"\b" + re.escape(w), low) for w in DIET_SKIP):
            continue

        weights = {}                       # pozícia -> najvyššia váha
        for word in DIET_WORDS:
            weight = 2 if word in strong else 1
            for m in re.finditer(r"\b" + re.escape(word), low):
                weights[m.start()] = max(weights.get(m.start(), 0), weight)

        score = sum(weights.values())
        if score:
            scored.append((score, i, sent))

    def pick(min_score):
        chosen = [t for t in scored if t[0] >= min_score]
        chosen.sort(key=lambda t: (-t[0], t[1]))
        return [s for _, _, s in sorted(chosen[:SENTENCES_DIET],
                                        key=lambda t: t[1])]

    best = pick(3) or pick(2) or pick(1)
    if not best:                                  # záloha: prvé vety o živote
        return [s for s in sentences(text)[:SENTENCES_DESC]], False
    return best, True


def answer_list_region(region, rows, limit, size_filter=None):
    matches = match_region(rows, region)
    if size_filter:
        allowed = {id(r) for r, _ in match_size(rows, *size_filter)}
        matches = [m for m in matches if id(m[0]) in allowed]

    print(f"INTENT: distribution – region: {region['label']}")
    print(f"Found: {len(matches)} fish "
          f"(of {len(rows)} rows in {CSV_FILE})"
          + ("  [ + size filter ]" if size_filter else ""))
    text_hits = sum(1 for _, kind, _ in matches if kind == "text")
    if text_hits == 0:
        print(f"Note: the distribution text never mentions '{region['label']}' – "
              f"matching used the fish coordinates (ESTIMATE).")
    print()

    for i, (row, kind, proof) in enumerate(matches[:limit], 1):
        length = human_length(num(row.get("max_length_cm")))
        marker = "text" if kind == "text" else "coordinates (estimate)"
        print(f"  {i:>3}. {row['scientific_name']} ({row['common_name'] or '-'}) "
              f"– max {length} [{marker}]")
        if kind == "text":
            snippet = context_snippet(row.get("distribution"), proof)
            if snippet:
                print(f"        {snippet}")
    if len(matches) > limit:
        print(f"\n  ... and {len(matches) - limit} more fish "
              f"(full list: --limit {len(matches)})")


def context_snippet(text, stem, width=160):
    if not text or not stem:
        return ""
    low = norm(text)
    i = low.find(stem)
    if i < 0:
        return ""
    start = max(0, i - width // 2)
    snippet = text[start:start + width]
    return ("..." if start else "") + re.sub(r"\s+", " ", snippet).strip() + " ..."


def answer_list_size(value_cm, mode, rows, limit, region=None):
    matches = match_size(rows, value_cm, mode)
    if region:
        allowed = {id(r) for r, _, _ in match_region(rows, region)}
        matches = [m for m in matches if id(m[0]) in allowed]

    symbols = {">=": ">=", "<=": "<=", "~": "~", "==": "="}   # ASCII (cp1250 konzola)
    print(f"INTENT: size – max length {symbols[mode]} {value_cm:g} cm"
          + (f"  + region: {region['label']}" if region else ""))
    print(f"Found: {len(matches)} fish (of {len(rows)} rows)")
    print()

    for i, (row, length) in enumerate(matches[:limit], 1):
        where = row.get("distribution") or ""
        print(f"  {i:>3}. {row['scientific_name']} ({row['common_name'] or '-'}) "
              f"– max {length:g} cm")
        if region is None and where:
            print(f"        {clip(where, 120)}")
    if len(matches) > limit:
        print(f"\n  ... and {len(matches) - limit} more fish "
              f"(full list: --limit {len(matches)})")


def source_link(row):
    """Odkaz na zdrojovú stránku druhu (požiadavka: uvádzať linky na relevantné stránky)."""
    return f"{indexer.FISHBASE_URL}{row.get('id') or ''}"


def answer_diet(row):
    found, ok = diet_sentences(row)
    print("INTENT: diet (what it eats)")
    print(f"SPECIES: {row['scientific_name']} ({row['common_name'] or '-'})")
    print("ANSWER:")
    if ok:
        for sent in found:
            print(f"  • {sent}")
        print(f"\n(field 'biology' – FishBase {source_link(row)})")
    else:
        print("  No explicit mention of food in the data. Closest description:")
        for sent in found:
            print(f"  • {sent}")


def answer_characteristics(row):
    print("INTENT: main characteristics")
    print(f"SPECIES: {row['scientific_name']} "
          f"({row['common_name'] or '-'})")
    print("ANSWER:")

    def line(label, value):
        if value:
            print(f"  {label:<18}: {value}")

    author = " ".join(x for x in (row.get("author") or "", row.get("year") or "") if x)
    line("scientific name", f"{row['scientific_name']} ({author})" if author
         else row["scientific_name"])
    line("common name", row.get("common_name"))

    taxonomy = " > ".join(x for x in (row.get("class_name"), row.get("order"),
                                      row.get("family"), row.get("genus")) if x)
    line("taxonomy", taxonomy)
    line("etymology", clip(row.get("etymology"), 200))

    env = "; ".join(x for x in (row.get("habitat"), row.get("zone"),
                                row.get("migration")) if x)
    line("habitat", env)

    depth = []
    if row.get("depth_min_m") and row.get("depth_max_m"):
        depth.append(f"depth {row['depth_min_m']}-{row['depth_max_m']} m")
    if row.get("temp_min_c") and row.get("temp_max_c"):
        depth.append(f"temp {row['temp_min_c']}-{row['temp_max_c']} °C")
    if row.get("climate_zone"):
        depth.append(f"climate: {row['climate_zone']}")
    line("depth/temp", "; ".join(depth))

    size = []
    if row.get("max_length_cm"):
        size.append(f"max length {row['max_length_cm']} cm"
                    + (f" ({row['max_length_type']})" if row.get("max_length_type") else ""))
    if row.get("max_weight_kg"):
        size.append(f"max weight {row['max_weight_kg']} kg")
    if row.get("maturity_lm_cm"):
        size.append(f"maturity at {row['maturity_lm_cm']} cm")
    if row.get("max_age_years"):
        size.append(f"max age {row['max_age_years']} yr")
    line("size/biology", "; ".join(size))

    line("coordinates", fmt_bbox(species_bbox(row)))
    line("distribution", clip(row.get("distribution"), 320))
    line("description", clip(" ".join(sentences(row.get("description"))[:SENTENCES_DESC]), 320))
    line("biology", clip(" ".join(sentences(row.get("biology"))[:SENTENCES_DESC]), 320))

    iucn = " ".join(x for x in (row.get("iucn_status"), f"({row['iucn_code']})"
                                if row.get("iucn_code") else "") if x)
    line("IUCN", iucn)
    line("trophic level", row.get("trophic_level"))
    line("human uses", clip(row.get("human_uses"), 200))

    print(f"\n(fields 'biology'/'description' – FishBase {source_link(row)})")


def answer_scientific_name(row, query):
    print("INTENT: scientific name")
    print("ANSWER:")
    author = " ".join(x for x in (row.get("author") or "", row.get("year") or "") if x)
    print(f"  Scientific name: {row['scientific_name']}"
          + (f"  ({author})" if author else ""))
    print(f"  Common name   : {row.get('common_name') or '-'}")
    print(f"  Genus / family: {row.get('genus') or '-'} / {row.get('family') or '-'}")
    print(f"  Input         : {query}")
    if row.get("etymology"):
        print(f"  Etymology     : {clip(row['etymology'], 240)}")
    print(f"\n(source: FishBase {source_link(row)})")


def answer_occurrence(row, region):
    print("INTENT: distribution of a single species")
    print(f"SPECIES: {row['scientific_name']} ({row['common_name'] or '-'})")

    if region is None:
        print("ANSWER: (no region given – showing the distribution)")
        print(f"  {clip(row.get('distribution'), 500) or '-'}")
        return

    dist = row.get("distribution") or ""
    stems = region.get("stems") or ()
    hit = next((s for s in stems if re.search(r"(?<![a-z])" + re.escape(s),
                                              row["_dist_norm"])), None)
    bbox = region.get("bbox")
    coords_ok = bool(bbox and row["_bbox"] and bbox_intersects(row["_bbox"], bbox))

    print(f"REGION: {region['label']}")
    if hit:
        print("ANSWER: YES – the region is mentioned directly in the "
              "distribution text.")
        print(f"  {context_snippet(dist, hit, 300) or clip(dist, 300)}")
    elif coords_ok:
        print(f"ANSWER: PROBABLY (estimate) – the text does not mention "
              f"'{region['label']}', but the species range overlaps it.")
        print(f"  distribution: {clip(dist, 300) or '-'}")
        print(f"  species box: {fmt_bbox(row['_bbox'])}")
    else:
        print(f"ANSWER: NO (according to FishBase) – the range does not overlap "
              f"'{region['label']}'.")
        print(f"  distribution: {clip(dist, 300) or '-'}")

    print(f"(source: FishBase {source_link(row)})")


def answer_search(query, top):
    print("INTENT: full-text search (no species named in the question)")
    try:
        results, used, missing = tfidf_search(query, top=top)
    except (SystemExit, FileNotFoundError, OSError) as e:
        print(f"Index not available: {e}")
        print("Build it with: python indexer.py build")
        return
    if not results:
        print("No results. Try for example: "
              "\"what does the Atlantic salmon eat\" or \"fish longer than 80 cm\".")
        return

    print(f"Most relevant documents (IDF = classic, top {len(results)}):\n")
    for rank, (score, row, matched, ref) in enumerate(results, 1):
        name = (f"{row['scientific_name']} ({row['common_name']})"
                if row else indexer.fmt_ref(ref))
        print(f"  {rank:>2}. {score:>7.3f}  {len(matched)}/{len(used)}  {name}")


# =====================================================================
#  HLAVNÁ LOGIKA
# =====================================================================

def common_name_in(query_norm):
    """Najdlhší viacslovný bežný názov, ktorý je v dopyte ako celé slová."""
    best = None
    padded = f" {' '.join(WORD_RE.findall(query_norm))} "
    for common in _BY_COMMON:
        if " " in common and f" {common} " in padded:
            if best is None or len(common) > len(best):
                best = common
    return best


def parse_query(q):
    """Rozbor normalizovaného dopytu -> (región, veľkosť_cm, režim, tokeny druhu).

    Región, ktorý je súčasťou bežného názvu ("Danube salmon", "Black sea
    shad"), sa ignoruje – inak by sa názov druhu rozpadol."""
    load_rows()
    region, q_rest = detect_region(q)
    if region is not None:
        common = common_name_in(q)
        if common and detect_region(common)[0] is region:
            region, q_rest = None, q
    size_cm, size_mode, q_rest = detect_size(q_rest)
    # názov ryby: slová, ktoré nezávisia od zámeru
    return region, size_cm, size_mode, species_tokens(q_rest)


def answer(query, limit=DEFAULT_LIST_LIMIT, top=5, show_query=True):
    """Analyzuje dopyt, vyberie zámer a vytlačí spracovanú odpoveď."""
    rows = load_rows()
    original = query
    q = norm(query)

    if show_query:
        print("=" * 74)
        print(f"QUESTION: {original.strip()}")

    region, size_cm, size_mode, tokens = parse_query(q)
    species, how = (None, None)
    if tokens:
        species, how = resolve_species(" ".join(tokens), rows)

    has_size_kw = size_cm is not None
    has_region = region is not None

    if species:
        if has_keyword(q, KW_NAME):
            kind = "name"
        elif has_keyword(q, KW_DIET):
            kind = "diet"
        elif has_keyword(q, KW_CHAR):
            kind = "chars"
        elif has_keyword(q, KW_OCC) or has_region:
            kind = "occurrence"
        elif has_size_kw:
            kind = "size_species"
        else:
            kind = "chars"
    elif has_region or has_size_kw:
        kind = "list"
    else:
        kind = "search"

    if show_query:
        labels = {"name": "scientific name", "diet": "diet",
                  "chars": "characteristics", "occurrence": "distribution",
                  "size_species": "size of a species", "list": "list of fish",
                  "search": "full-text search"}
        extra = []
        if region:
            extra.append(f"region: {region['label']}")
        if size_cm is not None:
            extra.append(f"size: {size_mode} {size_cm:g} cm")
        if species:
            extra.append(f"species: {species['scientific_name']} ({how})")
        print(f"INTENT: {labels[kind]}" + ("  |  " + ", ".join(extra) if extra else ""))
        print("-" * 74)

    if kind == "list":
        answer_list_region_or_size(region, size_cm, size_mode, rows, limit)

    elif kind == "diet":
        answer_diet(species)

    elif kind == "chars":
        answer_characteristics(species)

    elif kind == "name":
        answer_scientific_name(species, original.strip())

    elif kind == "occurrence":
        answer_occurrence(species, region)

    elif kind == "size_species":
        length = num(species.get("max_length_cm"))
        symbols = {">=": ">=", "<=": "<=", "~": "~", "==": "="}   # ASCII (cp1250 konzola)
        print("INTENT: size of a single species")
        print(f"SPECIES: {species['scientific_name']} "
              f"({species['common_name'] or '-'})")
        print("ANSWER:")
        if length is None:
            print("  No maximum length recorded for this species.")
        else:
            print(f"  Max length: {length:g} cm   (query: {symbols[size_mode]} "
                  f"{size_cm:g} cm)")
            ok = {"<=": length <= size_cm, "==": abs(length - size_cm) < 0.5,
                  "~": abs(length - size_cm) <= 0.1 * size_cm}.get(
                      size_mode, length >= size_cm)
            print(f"  Result: {'YES' if ok else 'NO'} – the species "
                  f"{'reaches' if ok else 'does not reach'} the requested size.")
        if species.get("distribution"):
            print(f"  Distribution: {clip(species['distribution'], 300)}")

    else:   # search
        if not tokens:
            print("Question not recognized. Try for example:")
            print("  - what fish live in Australia")
            print("  - fish reaching 60 cm")
            print("  - what does the Atlantic salmon eat")
            print("  - main characteristics of the Northern pike")
            print("  - scientific name of the Atlantic salmon")
            return
        answer_search(original, top)

    print()


def answer_list_region_or_size(region, size_cm, size_mode, rows, limit):
    if region and size_cm is not None:
        answer_list_region(region, rows, limit, size_filter=(size_cm, size_mode))
    elif region:
        answer_list_region(region, rows, limit)
    else:
        answer_list_size(size_cm, size_mode, rows, limit)


# =====================================================================
#  PARAMETRICKÉ OTÁZKY – zadáva sa IBA to, čo sa v otázke mení
# =====================================================================
#
# Zoznam otázok pre menu aj CLI: (voľba, príkaz, čo sa pýta).
# Používateľ už nepíše celé vety – vyberie typ otázky a doplní len
# názov ryby / oblasť / veľkosť.

QUESTIONS = (
    ("1", "diet",   "what does it eat?            -> species"),
    ("2", "chars",  "main characteristics         -> species"),
    ("3", "name",   "scientific name              -> species"),
    ("4", "lives",  "does it live in a region?    -> species, region"),
    ("5", "region", "fish living in a region      -> region (+ size)"),
    ("6", "size",   "fish by size                 -> size (+ region)"),
    ("7", "ask",    "free question (a sentence)   -> text"),
)

COMMANDS = tuple(key for _, key, _ in QUESTIONS)


def ask_field(prompt, cancel_on_empty=True):
    """
    Načíta jeden údaj.

    Enter = zrušiť (späť do menu) alebo preskočiť, ak cancel_on_empty=False.
    Vráti None pri zrušení, inak orezaný text.
    """
    try:
        value = input(prompt).strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return None

    if not value:
        return None if cancel_on_empty else ""
    if value.lower() in ("q", "quit", "exit", "back"):
        return None
    return value


def parse_size(text):
    """(cm, režim) z textu typu '80 cm', 'no longer than 60 cm' alebo '80'. None ak nič."""
    value, mode, _ = detect_size(norm(text))
    if value is None:
        bare = re.fullmatch(r"\d+(?:[.,]\d+)?", (text or "").strip())  # len číslo -> cm
        if bare:
            value, mode = float(bare.group(0).replace(",", ".")), ">="
    return (value, mode) if value is not None else None


def ask_species(rows):
    """Číta názov ryby, kým sa nerozpozná. Vráti (riadok, text) alebo (None, None)."""
    while True:
        text = ask_field("Species (e.g. Northern pike, Enter = back): ")
        if text is None:
            return None, None
        row, _how = resolve_species(text, rows)
        if row is not None:
            return row, text
        print("  Species not recognized – try 'Northern pike' or 'Esox lucius'.")


def ask_region():
    """Číta oblasť, kým sa nerozpozná. Vráti región alebo None."""
    while True:
        text = ask_field("Region (e.g. Australia, Europe, USA, Enter = back): ")
        if text is None:
            return None
        region, _rest = detect_region(norm(text))
        if region is not None:
            return region
        print("  Region not recognized. Known regions:")
        labels = [r["label"] for r in REGIONS]
        for i in range(0, len(labels), 6):
            print("    " + ", ".join(labels[i:i + 6]))


def ask_size():
    """Číta veľkosť, kým sa nerozpozná. Vráti (cm, režim) alebo None."""
    while True:
        text = ask_field("Size (e.g. 80 cm / no longer than 60 cm, Enter = back): ")
        if text is None:
            return None
        parsed = parse_size(text)
        if parsed:
            return parsed
        print("  No size found – try '80 cm'.")


def ask_optional_size(prompt):
    """Voliteľný filter veľkosti – Enter = bez filtra. Vráti (cm, režim) alebo None."""
    text = ask_field(prompt, cancel_on_empty=False)
    if not text:
        return None
    parsed = parse_size(text)
    if parsed is None:
        print("  No size found – filter ignored.")
    return parsed


def ask_optional_region(prompt):
    """Voliteľná oblasť – Enter = bez filtra. Vráti región alebo None."""
    text = ask_field(prompt, cancel_on_empty=False)
    if not text:
        return None
    region, _ = detect_region(norm(text))
    if region is None:
        print("  Region not recognized – filter ignored.")
        return None
    return region


# ---- priebeh jednotlivých otázok (volajú ich aj CLI aj menu) ----

def q_diet(rows, limit, top):
    row, _text = ask_species(rows)
    if row:
        answer_diet(row)


def q_chars(rows, limit, top):
    row, _text = ask_species(rows)
    if row:
        answer_characteristics(row)


def q_name(rows, limit, top):
    row, text = ask_species(rows)
    if row:
        answer_scientific_name(row, text)


def q_lives(rows, limit, top):
    row, _text = ask_species(rows)
    if row is None:
        return
    region = ask_region()
    if region is None:
        return
    answer_occurrence(row, region)


def q_region(rows, limit, top):
    region = ask_region()
    if region is None:
        return
    size_filter = ask_optional_size("Size filter (e.g. 80 cm, Enter = no filter): ")
    answer_list_region(region, rows, limit, size_filter=size_filter)


def q_size(rows, limit, top):
    size = ask_size()
    if size is None:
        return
    region = ask_optional_region("Region filter (e.g. Europe, Enter = no filter): ")
    answer_list_size(size[0], size[1], rows, limit, region=region)


def q_ask(rows, limit, top):
    text = ask_field("Question (a full sentence, Enter = back): ")
    if text:
        answer(text, limit=limit, top=top)


Q_ACTIONS = {"diet": q_diet, "chars": q_chars, "name": q_name,
             "lives": q_lives, "region": q_region, "size": q_size, "ask": q_ask}


# =====================================================================
#  MENU + CLI
# =====================================================================

def show_questions():
    print()
    print("=" * 74)
    print("  QA over FishBase – enter only the part that CHANGES in the question")
    print("=" * 74)
    for choice, key, hint in QUESTIONS:
        print(f"  {choice}  {key:<8} {hint}")
    print("  0  quit")
    print("=" * 74)


def ask_loop(limit=DEFAULT_LIST_LIMIT, top=5):
    """
    Interaktívne menu: najprv sa vyberie typ otázky, potom sa doplní
    už len meniaci sa údaj (názov ryby, oblasť, veľkosť).
    """
    rows = load_rows()

    while True:
        show_questions()
        try:
            choice = input("Choose (0-7): ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return

        if choice in ("0", "q", "quit", "exit", "back"):
            return

        key = next((k for c, k, _ in QUESTIONS if choice in (c, k)), None)
        if key is None:
            print("Invalid choice.")
            continue

        try:
            Q_ACTIONS[key](rows, limit, top)
        except SystemExit as e:
            print(e)
        except KeyboardInterrupt:
            print("\n(interrupted)")


def run_cli_command(key, text, limit, top):
    """
    Spustí parametrickú otázku z príkazového riadka.

    Vráti False, ak sa údaje nepodarilo rozpoznať – volajúci potom vstup
    použije ako voľnú otázku (slovená).
    """
    rows = load_rows()
    text = (text or "").strip()

    if key == "ask":
        if not text:
            print('Usage: python qa.py ask "what fish live in Australia"')
            return True
        answer(text, limit=limit, top=top)
        return True

    if not text:
        example = {"diet": '"Northern pike"', "chars": '"Northern pike"',
                   "name": '"Northern pike"', "lives": '"Atlantic salmon" Norway',
                   "region": "Australia", "size": '"80 cm"'}.get(key, "...")
        print(f"Usage: python qa.py {key} {example}")
        return True

    if key in ("diet", "chars", "name"):
        row, _ = resolve_species(text, rows)
        if row is None:
            print(f"Species not recognized: {text!r} "
                  f"(try 'Northern pike' or 'Esox lucius')")
            return False
        if key == "diet":
            answer_diet(row)
        elif key == "chars":
            answer_characteristics(row)
        else:
            answer_scientific_name(row, text)
        return True

    if key == "lives":
        region, rest = detect_region(norm(text))
        row, _ = resolve_species(rest, rows)
        if row is None:
            print(f"Species not recognized: {text!r}")
            return False
        if region is None:
            print('No region found – e.g. python qa.py lives "Atlantic salmon" Norway')
            return True
        answer_occurrence(row, region)
        return True

    if key == "region":
        region, rest = detect_region(norm(text))
        if region is None:
            print(f"Region not recognized: {text!r} – e.g. python qa.py region Australia")
            return False
        answer_list_region(region, rows, limit, size_filter=parse_size(rest))
        return True

    if key == "size":
        region, rest = detect_region(norm(text))
        parsed = parse_size(rest)
        if parsed is None:
            print(f"No size found: {text!r} – e.g. python qa.py size \"80 cm\"")
            return False
        answer_list_size(parsed[0], parsed[1], rows, limit, region=region)
        return True

    return False

def build_parser():
    parser = argparse.ArgumentParser(
        prog="qa.py",
        description="Answers over FishBase. Without arguments it opens a menu "
                    "where you enter only what changes (species, region, size). "
                    "CLI: qa.py diet \"Northern pike\" | name \"Esox lucius\" | "
                    "lives \"Atlantic salmon\" Norway | region Australia | "
                    "size \"80 cm\" | ask \"<free question>\"",
    )
    parser.add_argument("query", nargs="*",
                        help="command + data (diet/chars/name/lives/region/size/ask) "
                             "or a free question in English")
    parser.add_argument("--limit", type=int, default=DEFAULT_LIST_LIMIT,
                        help=f"how many fish to list (default: {DEFAULT_LIST_LIMIT})")
    parser.add_argument("--top", type=int, default=5,
                        help="TF-IDF results for an unrecognised question")
    return parser


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    args = build_parser().parse_args(argv)

    if not args.query:
        ask_loop(limit=args.limit, top=args.top)     # menu: zadávajú sa len parametre
        return

    words = list(args.query)
    first = words[0].lower()

    # 1) príkaz + údaje: python qa.py diet "Northern pike"
    if first in COMMANDS:
        if run_cli_command(first, " ".join(words[1:]), args.limit, args.top):
            return
        # údaje sa nerozpoznali -> skús to ako voľnú otázku nižšie

    # 2) celá otázka: python qa.py what fish live in Australia
    answer(" ".join(words), limit=args.limit, top=args.top)


if __name__ == "__main__":
    main()
