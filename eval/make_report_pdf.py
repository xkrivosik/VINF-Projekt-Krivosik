"""
KROK 6 – PDF report fázy Evaluácia (konzultácia 5).

Číta výsledky z eval/results/eval_results.json (+ baseline) a vytvorí
eval/Evaluacia_report.pdf. Všetky výsledky sú v textovej podobe (tabuľky),
bez obrázkov.

Spustenie (z koreňa projektu, po `python eval/evaluate.py`):
    python eval/make_report_pdf.py
"""
import csv
import io
import json
import statistics
import sys
from datetime import date
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (KeepTogether, PageBreak, Paragraph,
                                SimpleDocTemplate, Spacer, Table, TableStyle)

ROOT = Path(__file__).resolve().parent.parent
EVAL = ROOT / "eval"
RES = EVAL / "results"
OUT = EVAL / "Evaluacia_report.pdf"
sys.path.insert(0, str(EVAL))
from queries import QUERIES, KIND_LABEL  # noqa: E402

SYSTEMS = ["TF-IDF", "Lucene", "QA app", "FishBase", "Google"]

# ---------------------------------------------------------------- fonty ----
FONT_DIR = Path("C:/Windows/Fonts")
FONTS = {"Body": "calibri.ttf", "Body-Bold": "calibrib.ttf",
         "Body-Italic": "calibrii.ttf", "Mono": "consola.ttf",
         "Mono-Bold": "consolab.ttf"}
for name, fn in FONTS.items():
    p = FONT_DIR / fn
    if not p.exists():
        p = FONT_DIR / {"Mono": "cour.ttf"}.get(name, "arial.ttf")
    pdfmetrics.registerFont(TTFont(name, str(p)))
pdfmetrics.registerFontFamily("Body", normal="Body", bold="Body-Bold",
                              italic="Body-Italic", boldItalic="Body-Bold")
pdfmetrics.registerFontFamily("Mono", normal="Mono", bold="Mono-Bold",
                              italic="Mono", boldItalic="Mono-Bold")

INK = colors.HexColor("#1f2933")
MUTED = colors.HexColor("#5f6b7a")
ACCENT = colors.HexColor("#1d5c8c")
RULE = colors.HexColor("#c9d2dc")
HEAD_BG = colors.HexColor("#e8eef4")
BEST_BG = colors.HexColor("#e3f1e6")

S = {
    "title": ParagraphStyle("title", fontName="Body-Bold", fontSize=22,
                            leading=27, textColor=INK, spaceAfter=4),
    "sub": ParagraphStyle("sub", fontName="Body", fontSize=12, leading=16,
                          textColor=MUTED, spaceAfter=14),
    "h1": ParagraphStyle("h1", fontName="Body-Bold", fontSize=15, leading=19,
                         textColor=ACCENT, spaceBefore=12, spaceAfter=6),
    "h2": ParagraphStyle("h2", fontName="Body-Bold", fontSize=11.5,
                         leading=15, textColor=INK, spaceBefore=8,
                         spaceAfter=4),
    "p": ParagraphStyle("p", fontName="Body", fontSize=10, leading=13.5,
                        textColor=INK, spaceAfter=5),
    "li": ParagraphStyle("li", fontName="Body", fontSize=10, leading=13.5,
                         textColor=INK, leftIndent=12, bulletIndent=2,
                         spaceAfter=3),
    "small": ParagraphStyle("small", fontName="Body", fontSize=8.5,
                            leading=11, textColor=MUTED, spaceAfter=4),
    "cell": ParagraphStyle("cell", fontName="Body", fontSize=8.8,
                           leading=11, textColor=INK),
    "cellb": ParagraphStyle("cellb", fontName="Body-Bold", fontSize=8.8,
                            leading=11, textColor=INK),
    "cellr": ParagraphStyle("cellr", fontName="Body", fontSize=8.8,
                            leading=11, textColor=INK, alignment=2),
    "cellbr": ParagraphStyle("cellbr", fontName="Body-Bold", fontSize=8.8,
                             leading=11, textColor=INK, alignment=2),
    "mono": ParagraphStyle("mono", fontName="Mono", fontSize=7.6,
                           leading=9.6, textColor=INK),
}


def P(text, style="p"):
    return Paragraph(text, S[style])


def bullets(items):
    return [Paragraph(t, S["li"], bulletText="•") for t in items]


def table(rows, widths, num_cols=(), best=None, header=True):
    num_cols = set(num_cols)
    """rows = list of lists of str; best = set of (r, c) to highlight."""
    data = []
    for r, row in enumerate(rows):
        st = "cellb" if (header and r == 0) else "cell"
        data.append([Paragraph(str(c), S[st + ("r" if i in num_cols else "")])
                     for i, c in enumerate(row)])
    t = Table(data, colWidths=widths, repeatRows=1 if header else 0)
    style = [
        ("LINEBELOW", (0, 0), (-1, 0), 0.8, ACCENT),
        ("LINEBELOW", (0, 1), (-1, -1), 0.3, RULE),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]
    if header:
        style.append(("BACKGROUND", (0, 0), (-1, 0), HEAD_BG))
    for c in num_cols:
        style.append(("ALIGN", (c, 0), (c, -1), "RIGHT"))
    for (r, c) in best or ():
        style.append(("BACKGROUND", (c, r), (c, r), BEST_BG))
    t.setStyle(TableStyle(style))
    return t


def fmt(v):
    return "—" if v is None else f"{v:.2f}"


# ---------------------------------------------------------------- dáta -----
R = json.loads((RES / "eval_results.json").read_text(encoding="utf-8"))
BASE_P = RES / "eval_results_baseline.json"
BASE = json.loads(BASE_P.read_text(encoding="utf-8")) if BASE_P.exists() else {}
TEXT = (ROOT / "fish_data.csv").read_bytes().decode("utf-8-sig")
ROWS = {r["id"]: r for r in csv.DictReader(io.StringIO(TEXT), delimiter=";")}
QBY = {q["qid"]: q for q in QUERIES}


def agg(kinds, system, metric, heldout=False, src=None):
    src = src or R
    v = [e["systems"][system]["metrics"][metric] for e in src.values()
         if e["kind"] in kinds and system in e["systems"]
         and e.get("heldout", False) == heldout]
    return sum(v) / len(v) if v else None


def best_cells(rows, cols):
    """Zvýrazní maximum v každom číselnom stĺpci (rows bez hlavičky)."""
    out = set()
    for c in cols:
        vals = []
        for r, row in enumerate(rows, 1):
            try:
                vals.append((float(row[c]), r))
            except ValueError:
                pass
        if vals:
            m = max(v for v, _ in vals)
            out |= {(r, c) for v, r in vals if v == m}
    return out


def name(fid):
    r = ROWS.get(fid)
    return f"{r['scientific_name']} ({r['common_name'] or '-'})" if r else fid


# ---------------------------------------------------------------- obsah ----
def story():
    s = []
    W = 174 * mm
    s.append(P("Evaluácia vyhľadávania", "title"))
    s.append(P("VIS – vyhľadávanie a QA nad rybami (FishBase + Wikipedia) · "
               "Konzultácia 5 · Andrej Krivošík · "
               f"{date.today().strftime('%d. %m. %Y')}", "sub"))

    # ------------------------------------------------ 1. zhrnutie
    s.append(P("1. Zhrnutie", "h1"))
    ki_qa = agg(("known", "typo"), "QA app", "S@1")
    s += bullets([
        f"Na 30 dopytoch (22 hlavných + 8 kontrolných) sme porovnali päť "
        f"systémov: vlastný TF-IDF index, Lucene fulltext, celú QA aplikáciu, "
        f"vyhľadávanie priamo na doméne <b>fishbase.se</b> a <b>Google</b>.",
        f"<b>Známy druh a preklepy:</b> QA aplikácia aj Google nájdu správny "
        f"druh vždy na 1. mieste (S@1 = {fmt(ki_qa)}). FishBase pri preklepe "
        f"nenájde nič (S@1 preklep = "
        f"{fmt(agg(('typo',), 'FishBase', 'S@1'))}).",
        f"<b>Tematické otázky:</b> Google má najvyššiu presnosť "
        f"(P@10 = {fmt(agg(('topic',), 'Google', 'P@10'))}), ale vracia "
        f"články a zoznamy. QA aplikácia (P@10 = "
        f"{fmt(agg(('topic',), 'QA app', 'P@10'))}) vracia priamo konkrétne "
        f"druhy s údajmi. FishBase z vyhľadávacieho poľa takmer nič "
        f"(P@10 = {fmt(agg(('topic',), 'FishBase', 'P@10'))}).",
        "Prvý beh evaluácie odhalil chyby v QA aplikácii (napr. „3 meters“ "
        "chápané ako 3 cm, tematická otázka rezolvovaná na jeden náhodný "
        "druh). Po opravách stúpla P@10 QA aplikácie pri tematických dopytoch "
        f"z {fmt(agg(('topic',), 'QA app', 'P@10', src=BASE))} na "
        f"{fmt(agg(('topic',), 'QA app', 'P@10'))}.",
        f"Kontrolná sada (bez ladenia) ukazuje, že pri tematických otázkach "
        f"zlepšenie neplatí úplne (QA app P@10 = "
        f"{fmt(agg(('topic',), 'QA app', 'P@10', True))}) – obmedzenia sú "
        f"popísané v časti 5.",
    ])

    # ------------------------------------------------ 2. metodika
    s.append(P("2. Metodika", "h1"))
    s.append(P("2.1 Testovacie dopyty", "h2"))
    s.append(P(
        "Dopyty sú v angličtine (jazyk dát) a delia sa na tri typy: "
        "<b>známy druh</b> (hľadá sa jeden konkrétny druh podľa bežného alebo "
        "vedeckého názvu), <b>preklep</b> (to isté s preklepom) a "
        "<b>tematický</b> (relevantných je veľa druhov). Kontrolná sada "
        "h01–h08 bola pridaná až po úpravách systému a vyhodnotená bez "
        "ďalšieho ladenia, aby sa overilo, či zlepšenia nie sú len "
        "prispôsobenie testovacej sade."))
    rows = [["ID", "Typ", "Dopyt", "Relevantné (kritérium)", "|R|"]]
    for q in QUERIES:
        e = R[q["qid"]]
        crit = (name(q["target"]) if q["kind"] != "topic" else q["rel_desc"])
        rows.append([q["qid"], KIND_LABEL[q["kind"]], q["text"], crit,
                     str(e["n_relevant"])])
    s.append(table(rows, [11 * mm, 18 * mm, 46 * mm, 87 * mm, 12 * mm],
                   num_cols=(4,)))
    s.append(Spacer(1, 4))
    s.append(P(
        "Relevancia tematických dopytov je odvodená zo štruktúrovaných polí "
        "FishBase (tzv. <i>silver standard</i>), aby nebolo potrebné ručne "
        "značkovať 13 764 druhov.", "small"))

    s.append(P("2.2 Porovnávané systémy", "h2"))
    s += bullets([
        "<b>TF-IDF</b> – vlastný invertovaný index z 1. fázy (IDF classic, "
        "OR ranking); dokument = celý riadok CSV.",
        "<b>Lucene</b> – Lucene 10, BM25, DisjunctionMax cez textové polia s "
        "boostmi (vedecký názov 12×, bežný názov 8×, wiki abstrakt 3×, …).",
        "<b>QA app</b> – celá aplikácia <font name='Mono'>qa_lucene.py ask</font>: "
        "rozpozná zámer (druh / región / veľkosť), druh rezolvuje cez Lucene "
        "(presný kľúč → fráza → fuzzy), región a veľkosť filtruje nad "
        "dátami, inak použije fulltext.",
        "<b>FishBase</b> – vyhľadávacie pole na fishbase.se. Pre vedecký "
        "názov sa použije formulár Genus + Species, inak Common name s "
        "operátorom „is“ a pri nulovom výsledku „contains“. Výsledky sú "
        "stiahnuté skriptom <font name='Mono'>eval/fishbase_search.py</font>.",
        "<b>Google</b> – prvých 10 organických výsledkov google.com "
        "(hl=en, gl=us, bez personalizácie), zozbierané 30. 11. 2026 v Chrome. "
        "Relevanciu stránok posúdil ručne jeden hodnotiteľ podľa titulku a "
        "URL. Stránka je relevantná, ak je o hľadanom druhu, resp. odpovedá "
        "na obe časti tematickej otázky.",
    ])
    s.append(P("2.3 Metriky", "h2"))
    s.append(P(
        "Hodnotí sa top-10 s binárnou relevanciou. <b>S@1</b> – je prvý "
        "výsledok relevantný; <b>MRR</b> – priemer 1/pozícia prvého "
        "relevantného; <b>P@5, P@10</b> – podiel relevantných v prvých 5 / 10; "
        "<b>nDCG@10</b> – normalizovaný DCG, ideálny zoznam má min(|R|, 10) "
        "relevantných. Chýbajúce pozície (systém vrátil menej ako 10 "
        "výsledkov) sa rátajú ako nerelevantné."))

    # ------------------------------------------------ 3. výsledky
    s.append(PageBreak())
    s.append(P("3. Súhrnné výsledky", "h1"))
    present = [x for x in SYSTEMS
               if any(x in e["systems"] for e in R.values())]
    for heldout, title in ((False, "3.1 Hlavná sada (q01–q22)"),
                           (True, "3.2 Kontrolná sada (h01–h08)")):
        s.append(P(title, "h2"))
        rows = [["Systém", "S@1 známy", "S@1 preklep", "MRR zn.+prekl.",
                 "P@5 tém.", "P@10 tém.", "MRR tém.", "nDCG@10 tém."]]
        for x in present:
            rows.append([x] + [fmt(agg(k, x, m, heldout)) for k, m in (
                (("known",), "S@1"), (("typo",), "S@1"),
                (("known", "typo"), "RR"), (("topic",), "P@5"),
                (("topic",), "P@10"), (("topic",), "RR"),
                (("topic",), "nDCG@10"))])
        s.append(table(rows, [24 * mm] + [21.4 * mm] * 7,
                       num_cols=range(1, 8),
                       best=best_cells(rows[1:], range(1, 8))))
        s.append(Spacer(1, 3))
    s.append(P("Zelené pozadie = najlepšia hodnota v stĺpci. „tém.“ = "
               "tematické dopyty.", "small"))

    s.append(P("3.3 Latencia (medián, ms)", "h2"))
    rows = [["Systém", "známy druh", "preklep", "tematický"]]
    for x in ("TF-IDF", "Lucene", "QA app", "FishBase"):
        cells = []
        for k in ("known", "typo", "topic"):
            v = [e["systems"][x]["ms"] for e in R.values()
                 if e["kind"] == k and x in e["systems"]
                 and e["systems"][x]["ms"] is not None]
            cells.append(f"{statistics.median(v):.1f}" if v else "—")
        rows.append([x] + cells)
    s.append(table(rows, [30 * mm, 30 * mm, 30 * mm, 30 * mm],
                   num_cols=(1, 2, 3)))
    s.append(P("Naše systémy bežia lokálne (medián z 5 behov). FishBase je "
               "čas HTTP požiadavky vrátane siete; pri „contains“ je to súčet "
               "oboch pokusov. Latenciu Google sme nemerali.", "small"))

    s.append(P("3.4 Vplyv úprav vyvolaných evaluáciou (hlavná sada)", "h2"))
    rows = [["Systém", "S@1 známy+preklep", "P@10 tematické",
             "nDCG@10 tematické"]]
    for x in ("TF-IDF", "Lucene", "QA app"):
        rows.append([x] + [
            f"{fmt(agg(k, x, m, src=BASE))} → {fmt(agg(k, x, m))}"
            for k, m in ((("known", "typo"), "S@1"), (("topic",), "P@10"),
                         (("topic",), "nDCG@10"))])
    s.append(table(rows, [30 * mm, 45 * mm, 45 * mm, 45 * mm]))

    # ------------------------------------------------ 4. po dopytoch
    s.append(P("4. Výsledky po dopytoch", "h1"))
    s.append(P("Pri známom druhu a preklepe je uvedená pozícia správneho "
               "druhu v top-10 (— = nenájdený), pri tematickom dopyte P@10."))
    rows = [["ID", "Dopyt"] + present]
    for qid, e in R.items():
        cells = []
        for x in present:
            se = e["systems"].get(x)
            if se is None:
                cells.append("n/a")
            elif e["kind"] == "topic":
                cells.append(f"{se['metrics']['P@10']:.1f}")
            else:
                pos = next((i + 1 for i, r in enumerate(se["rels"]) if r), None)
                cells.append(str(pos) if pos else "—")
        rows.append([qid, e["text"]] + cells)
    s.append(table(rows, [11 * mm, 58 * mm] + [21 * mm] * len(present),
                   num_cols=range(2, 2 + len(present))))

    # ------------------------------------------------ 5. zistenia
    s.append(PageBreak())
    s.append(P("5. Porovnanie a zistenia", "h1"))
    s.append(P("5.1 Náš systém vs. Google", "h2"))
    s += bullets([
        "<b>Známy druh:</b> obe strany sú bezchybné. Google preklep "
        "(„nothern pike“, „Salmo salr“, „red lionfsh“) potichu opraví a vráti "
        "tie isté stránky ako pre správny názov. QA app preklep opraví cez "
        "FuzzyQuery a tolerantné porovnanie názvu (Damerau-Levenshtein).",
        "<b>Tematické otázky:</b> Google má vyššiu P@10, lebo hodnotíme celé "
        "stránky. Prehľadový článok („10 most dangerous fish“, „List of "
        "fishes of the Black Sea“) je relevantný, ale zoznam druhov si z "
        "neho musí poskladať používateľ. QA app vracia priamo druhy "
        "s údajmi z FishBase (dĺžka, rozšírenie, status).",
        "<b>Homonymá:</b> Google na nich zlyháva, náš systém nie (kolekcia "
        "obsahuje iba ryby): „electric fish“ → nabíjačky ElectricFish, "
        "„electric eel“ → výrobca nástrojov na čistenie odpadov, „Amazon“ → "
        "e-shop amazon.com, „deep sea fish“ → sprievodca rybolovom.",
        "<b>Číselná podmienka</b> („fish larger than 3 meters“): Google "
        "vracia články o najväčších rybách, QA app presný zoznam druhov "
        "s max_length_cm ≥ 300 (P@10 = 1.0).",
    ])
    s.append(P("5.2 Náš systém vs. doména FishBase", "h2"))
    topics = [e for e in R.values() if e["kind"] == "topic"
              and "FishBase" in e["systems"]]
    zero = sum(not e["systems"]["FishBase"]["ids"] for e in topics)
    s += bullets([
        f"Vyhľadávacie pole FishBase hľadá iba podľa názvu. Pri {zero} z "
        f"{len(topics)} tematických dopytov nevrátilo nič. Jediný zásah, "
        f"„electric fish“, je druh, ktorého bežný názov je doslova "
        f"„electric fish“.",
        "Pri presnom bežnom názve je FishBase presné. Pri „neon tetra“ však "
        "vráti prvý Cardinal tetra, lebo rovnaký bežný názov majú v databáze "
        "viaceré druhy. Preklepy nerieši ani operátor „contains“.",
        "Tematické zoznamy (druhy v Čiernom mori, v Dunaji) FishBase má, ale "
        "len v samostatných nástrojoch (krajina, ekosystém). Google na ne "
        "odkazuje priamo (RegionSpeciesList, FishEcoList), z vyhľadávacieho "
        "poľa FishBase sa k nim používateľ nedostane.",
        "Odozva FishBase je rádovo sekundy (pri „contains“ okolo 4–9 s), "
        "náš index odpovedá v jednotkách milisekúnd.",
    ])
    s.append(P("5.3 Vlastné systémy navzájom", "h2"))
    s += bullets([
        "TF-IDF bez váh polí pri známom druhu prehráva: pri „Northern pike“ "
        "je prvá Esox reichertii (Amur pike), lebo krátke dokumenty, ktoré "
        "názov len spomínajú, majú vyššie skóre.",
        "TF-IDF je pri tematických otázkach prekvapivo silný. Jeho dokument je "
        "celý riadok CSV vrátane polí threat_to_humans, iucn_status a "
        "human_uses, teda tých istých polí, z ktorých je odvodená relevancia.",
        "Lucene po pridaní poľa <font name='Mono'>traits</font> a vynechaní "
        "slova „fish“ vo fulltexte zlepšil P@10 tematických dopytov z "
        f"{fmt(agg(('topic',), 'Lucene', 'P@10', src=BASE))} na "
        f"{fmt(agg(('topic',), 'Lucene', 'P@10'))}.",
    ])
    s.append(P("5.4 Obmedzenia (kontrolná sada)", "h2"))
    s += bullets([
        "h06 „cichlids of Lake Victoria“: množné číslo skupiny sa rezolvuje "
        "na druh s bežným názvom „Cichlid“ a odpoveďou je jediný druh.",
        "h07 „game fish in the Mediterranean“: po rozpoznaní regiónu sa "
        "slová „game fish“ ignorujú a zoznam sa radí podľa veľkosti. "
        "P@10 = 0.7 (najvyššia zo všetkých systémov) je preto skôr náhoda: "
        "veľké stredomorské ryby bývajú športové.",
        "h08 „endangered freshwater fish“: boost bežného názvu (8×) "
        "uprednostní druhy s „freshwater“ v názve pred druhmi so statusom "
        "Endangered.",
        "Riešenie: spojiť región, veľkosť a zvyšné slová dopytu do jedného "
        "Lucene BooleanQuery namiesto výberu jednej vetvy.",
    ])
    s.append(P("5.5 Férovosť porovnania", "h2"))
    s += bullets([
        "Relevancia tematických dopytov vychádza zo štruktúrovaných polí "
        "FishBase. QA app (región, veľkosť) a TF-IDF (celý riadok) ich "
        "využívajú priamo, preto sú zvýhodnené.",
        "Google hodnotíme po stránkach, nie po druhoch. Jeho P@10 vyjadruje "
        "užitočnosť stránky, nie zhodu na úrovni druhu.",
        "Pri Google dopytoch q20–q22 a h01–h08 je k dispozícii iba 1. strana "
        "výsledkov (7–11 výsledkov). Google po q19 zablokoval načítanie 2. "
        "strany a zobrazil CAPTCHA. Chýbajúce pozície sa rátajú ako "
        "nerelevantné, čo Google mierne znevýhodňuje.",
        "Relevanciu stránok Google posúdil jeden hodnotiteľ. Zhoda medzi "
        "hodnotiteľmi sa nemerala.",
    ])

    # ------------------------------------------------ 6. ukážky top-5
    s.append(PageBreak())
    s.append(P("6. Ukážky výsledkov (top-5)", "h1"))
    s.append(P("[+] relevantný, [-] nerelevantný. Úplné výpisy všetkých 30 "
               "dopytov sú v <font name='Mono'>eval/EVALUATION.md</font>."))
    for qid in ("q01", "q09", "q13", "q16", "q19", "h06"):
        e = R[qid]
        lines = []
        for x in present:
            se = e["systems"].get(x)
            if not se:
                continue
            note = f" [{se['note']}]" if se.get("note") else ""
            lines.append(f"<b>{x}</b>{note}")
            if not se["ids"]:
                lines.append("&nbsp;&nbsp;&nbsp;(žiadne výsledky)")
            for i, fid in enumerate(se["ids"][:5]):
                mark = "+" if se["rels"][i] else "-"
                label = (se["urls"][i] if x == "Google" else name(fid))
                label = label.replace("https://", "").replace("www.", "")
                if len(label) > 95:
                    label = label[:92] + "…"
                label = (label.replace("&", "&amp;").replace("<", "&lt;"))
                lines.append(f"&nbsp;&nbsp;&nbsp;{i + 1}. [{mark}] {label}")
        block = [P(f"{qid} – „{e['text']}“ ({KIND_LABEL[e['kind']]}, "
                   f"relevantných: {e['n_relevant']})", "h2"),
                 Paragraph("<br/>".join(lines), S["mono"]),
                 Spacer(1, 4)]
        s.append(KeepTogether(block))

    # ------------------------------------------------ 7. reprodukcia
    s.append(P("7. Reprodukcia", "h1"))
    s.append(Paragraph(
        "python indexer.py build<br/>"
        "python lucene\\lucene_index.py build<br/>"
        "python eval\\fishbase_search.py &nbsp;&nbsp;# voliteľne, výsledky sú v "
        "eval/results/<br/>"
        "python eval\\evaluate.py &nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;# "
        "metriky + eval/EVALUATION.md<br/>"
        "python eval\\make_report_pdf.py &nbsp;# tento PDF report",
        S["mono"]))
    s.append(Spacer(1, 6))
    s.append(P("Súbory: <font name='Mono'>eval/queries.py</font> (dopyty a "
               "kritériá), <font name='Mono'>eval/google_results.txt</font> "
               "(výsledky Google s posúdením), "
               "<font name='Mono'>eval/results/*.json</font> (strojové "
               "výsledky, baseline pred úpravami).", "small"))
    return s


def on_page(canvas, doc):
    canvas.saveState()
    canvas.setFont("Body", 8)
    canvas.setFillColor(MUTED)
    canvas.drawString(18 * mm, 10 * mm, "VIS – Evaluácia vyhľadávania")
    canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"{doc.page}")
    canvas.restoreState()


if __name__ == "__main__":
    doc = SimpleDocTemplate(str(OUT), pagesize=A4, leftMargin=18 * mm,
                            rightMargin=18 * mm, topMargin=16 * mm,
                            bottomMargin=18 * mm,
                            title="Evaluácia vyhľadávania – VIS",
                            author="Andrej Krivošík")
    doc.build(story(), onFirstPage=on_page, onLaterPages=on_page)
    print(f"PDF: {OUT}")
