"""Quick test FishSearch – všetky typy dopytov."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lucene_search import FishSearch

fs = FishSearch()


def show(label, hits, k=5):
    print(f"\n== {label}")
    for h in hits[:k]:
        print("   ", h)


show("free_text 'pike river Europe'", fs.free_text("pike river Europe"))
h, how = fs.species("Esox lucius")
show(f"species exact 'Esox lucius' [{how}]", h)
h, how = fs.species("Esox luciis")           # preklep
show(f"species fuzzy 'Esox luciis' [{how}]", h)
h, how = fs.species("nile tilapia")
show(f"species 'nile tilapia' [{how}]", h)

show("phrase distribution 'Black Sea' slop=2",
     fs.phrase("distribution", "black sea", slop=2, n=5))
show("fuzzy sci 'saimo' (-> salmo)",
     fs.fuzzy("scientific_name", "saimo", 2, n=5))
show("range max_length 100..500 cm",
     fs.numeric_range("max_length_cm", 100, 500, n=5))
show("boolean: iucn VU AND family salmonidae AND NOT has_wiki 0",
     fs.filtered(must=[("iucn_code", "VU"), ("family", "salmonidae")],
                 n=5))
show("top 5 najvacich ryb", fs.top_sorted("max_length_cm", n=5))
show("top 5 plytvak? temp_max filter 20-30C, largest",
     fs.top_sorted("max_length_cm", n=5,
                   filters={"ranges": [("temp_max_c", 20, 30)]}))
print("\nALL OK")
