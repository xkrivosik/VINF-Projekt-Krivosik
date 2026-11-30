"""
KROK 6 – EVALUÁCIA: testovacia sada dopytov a relevančné kritériá.

Každý dopyt má:
  qid       – identifikátor (q01 …)
  text      – presne to, čo by používateľ napísal do vyhľadávania
  kind      – "known"  = hľadá sa jeden konkrétny druh (known-item)
              "typo"   = known-item s preklepom
              "topic"  = tematický dopyt, relevantných je veľa druhov
  target    – (known/typo) FishBase ID hľadaného druhu
  rel       – (topic) funkcia nad riadkom fish_data.csv -> True/False
  rel_desc  – textový popis relevančného kritéria (do reportu)

Relevancia pri tematických dopytoch je odvodená zo ŠTRUKTÚROVANÝCH polí
FishBase (čeľaď, IUCN kód, threat_to_humans, zone, max_length_cm, …), nie
z textu, ktorý indexujú fulltextové indexy – tzv. "silver standard". Pri
výsledkoch z Google a z FishBase, ktoré nie sú stránkami druhov, sa
relevancia určuje ručne (pozri google_results.txt).
"""

ELECTRIC_FAMILIES = {
    # silne elektrické
    "Torpedinidae", "Narcinidae", "Narkidae", "Hypnidae", "Malapteruridae",
    # slabo elektrické (elektrolokácia) – juhoamerické nožovky a africké mormyridy
    "Gymnotidae", "Apteronotidae", "Sternopygidae", "Rhamphichthyidae",
    "Hypopomidae", "Mormyridae", "Gymnarchidae",
}
DEEP_ZONES = {"bathypelagic", "bathydemersal", "abyssopelagic", "abyssal",
              "hadal"}


def _f(row, key):
    try:
        return float(row.get(key) or "")
    except ValueError:
        return None


def _zone(row):
    return (row.get("zone") or "").split(";")[0].strip()


QUERIES = [
    # ------------------------------------------------ known-item ----------
    dict(qid="q01", kind="known", text="Northern pike", target="258"),
    dict(qid="q02", kind="known", text="Atlantic salmon", target="236"),
    dict(qid="q03", kind="known", text="great white shark", target="751"),
    dict(qid="q04", kind="known", text="Esox lucius", target="258"),
    dict(qid="q05", kind="known", text="electric eel", target="4535"),
    dict(qid="q06", kind="known", text="wels catfish", target="289"),
    dict(qid="q07", kind="known", text="neon tetra", target="10691"),
    dict(qid="q08", kind="known", text="ocean sunfish", target="1732"),
    # ------------------------------------------------ preklepy ------------
    dict(qid="q09", kind="typo", text="nothern pike", target="258"),
    dict(qid="q10", kind="typo", text="Salmo salr", target="236"),
    dict(qid="q11", kind="typo", text="atlantic samon", target="236"),
    dict(qid="q12", kind="typo", text="great white shrak", target="751"),
    # ------------------------------------------------ tematické ------------
    dict(qid="q13", kind="topic", text="electric fish",
         rel=lambda r: r["family"] in ELECTRIC_FAMILIES,
         rel_desc="čeľaď s elektrickým orgánom (Torpedinidae, Narcinidae, "
                  "Malapteruridae, Gymnotidae, Mormyridae, …)"),
    dict(qid="q14", kind="topic", text="venomous fish",
         rel=lambda r: r["threat_to_humans"] == "Venomous",
         rel_desc="threat_to_humans = Venomous"),
    dict(qid="q15", kind="topic", text="fish causing ciguatera poisoning",
         rel=lambda r: "ciguatera" in r["threat_to_humans"].lower(),
         rel_desc="threat_to_humans obsahuje 'ciguatera'"),
    dict(qid="q16", kind="topic", text="fish living in the Black Sea",
         rel=lambda r: "black sea" in r["distribution"].lower(),
         rel_desc="distribution obsahuje 'Black Sea'"),
    dict(qid="q17", kind="topic", text="fish of the Danube river",
         rel=lambda r: "danube" in r["distribution"].lower(),
         rel_desc="distribution obsahuje 'Danube'"),
    dict(qid="q18", kind="topic", text="critically endangered sharks",
         rel=lambda r: r["iucn_code"] == "CR"
                       and "shark" in r["common_name"].lower(),
         rel_desc="iucn_code = CR a common_name obsahuje 'shark'"),
    dict(qid="q19", kind="topic", text="fish larger than 3 meters",
         rel=lambda r: (_f(r, "max_length_cm") or 0) >= 300,
         rel_desc="max_length_cm >= 300"),
    dict(qid="q20", kind="topic", text="deep sea fish",
         rel=lambda r: _zone(r) in DEEP_ZONES,
         rel_desc="zone = bathypelagic / bathydemersal / abyssopelagic"),
    dict(qid="q21", kind="topic", text="aquarium fish from the Amazon",
         rel=lambda r: bool(r["uses_aquarium"])
                       and "amazon" in r["distribution"].lower(),
         rel_desc="uses_aquarium neprázdne a distribution obsahuje 'Amazon'"),
    dict(qid="q22", kind="topic", text="salmon and trout species",
         rel=lambda r: r["family"] == "Salmonidae",
         rel_desc="family = Salmonidae"),

    # ------------------------------------------------ KONTROLNÁ SADA -------
    # Pridaná AŽ PO úpravách systému podľa q01–q22 a vyhodnotená bez ďalšieho
    # ladenia – overuje, že zlepšenia nie sú len preučenie na testovacej sade.
    dict(qid="h01", kind="known", heldout=True, text="Atlantic cod", target="69"),
    dict(qid="h02", kind="known", heldout=True, text="Oncorhynchus mykiss",
         target="239"),
    dict(qid="h03", kind="typo", heldout=True, text="comon carp", target="1450"),
    dict(qid="h04", kind="typo", heldout=True, text="red lionfsh", target="5195"),
    dict(qid="h05", kind="topic", heldout=True, text="fish poisonous to eat",
         rel=lambda r: r["threat_to_humans"] == "Poisonous to eat",
         rel_desc="threat_to_humans = Poisonous to eat"),
    dict(qid="h06", kind="topic", heldout=True, text="cichlids of Lake Victoria",
         rel=lambda r: r["family"] == "Cichlidae"
                       and "lake victoria" in r["distribution"].lower(),
         rel_desc="family = Cichlidae a distribution obsahuje 'Lake Victoria'"),
    dict(qid="h07", kind="topic", heldout=True,
         text="game fish in the Mediterranean",
         rel=lambda r: r["uses_gamefish"] == "yes"
                       and "mediterranean" in r["distribution"].lower(),
         rel_desc="uses_gamefish = yes a distribution obsahuje 'Mediterranean'"),
    dict(qid="h08", kind="topic", heldout=True,
         text="endangered freshwater fish",
         rel=lambda r: r["iucn_code"] in ("EN", "CR")
                       and "freshwater" in r["habitat"],
         rel_desc="iucn_code = EN/CR a habitat obsahuje 'freshwater'"),
]

KIND_LABEL = {"known": "známy druh", "typo": "preklep", "topic": "tematický"}


def relevant_ids(query, rows):
    """Množina relevantných FishBase ID pre dopyt (rows = iba status 'ok')."""
    if query["kind"] in ("known", "typo"):
        return {query["target"]}
    return {r["id"] for r in rows if query["rel"](r)}
