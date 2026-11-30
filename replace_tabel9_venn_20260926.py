# -*- coding: utf-8 -*-
"""Asendab Tabeli 9 (2×2 + κ) ja selle järellõigu uuega:
hindajate hc-lippude uhisosad x deterministlik lipp (Venn) + mustri lóik.
Arvud: kaskaad-Excel Sheet1 hc-lipud x linkage_check_1809_20260925.jsonl det-lipp.
7-piirkonna tabelist on Tabeli 10 N-d tuletatavad (105+23+16+26=170 jne)."""
from docx import Document
from docx.enum.text import WD_COLOR_INDEX
from docx.oxml import OxmlElement
from docx.text.paragraph import Paragraph

PATH = r"C:\Users\User\OneDrive\Documents\teadustoo_2024_2025\Hiina konverents\LLM_Cascade_ACM_deterministlik_lisa.docx"
TURQ = WD_COLOR_INDEX.TURQUOISE


def insert_table_after(anchor_para, rows, doc, style_name="Table Grid"):
    tbl = doc.add_table(rows=len(rows), cols=len(rows[0]))
    tbl.style = style_name
    for i, row in enumerate(rows):
        for j, val in enumerate(row):
            cell = tbl.cell(i, j)
            cell.text = str(val)
            if i == 0:
                for pr in cell.paragraphs:
                    for r in pr.runs:
                        r.font.bold = True
    anchor_para._p.addnext(tbl._tbl)
    return tbl


d = Document(PATH)

# --- ankrud ---
t9 = d.tables[-2]
hdr = [c.text.strip() for c in t9.rows[0].cells]
assert hdr[0] == "Hindaja" and "hc kokku" in hdr[1], hdr
cap9 = next(p for p in d.paragraphs if p.text.startswith("Table 9:"))
p_mid = next(p for p in d.paragraphs if p.text.startswith("Madal κ"))
p126 = next(p for p in d.paragraphs if "Tabel 9 võrdleb" in p.text)

# --- vana tabeli eemaldus ---
t9._tbl.getparent().remove(t9._tbl)

# --- uus pealdis ---
cap9.clear()
cap9.add_run(
    "Table 9: Hindajate hallucinated_content-lippude ühisosad ja nende seos deterministliku lipuga (N = 1 809)"
).font.highlight_color = TURQ

# --- uus tabel (7 piirkonda; det-liputa veergudest tuletuvad Tabeli 10 hulgad) ---
t9new = insert_table_after(cap9, [
    ["Hulk", "N", "det. lipp olemas", "det. lipp puudub"],
    ["kõik kolm hindajat", "87", "61 (70%)", "26"],
    ["Grok + Sonnet", "48", "25 (52%)", "23"],
    ["Grok + GLM", "31", "15 (48%)", "16"],
    ["Sonnet + GLM", "8", "6 (75%)", "2"],
    ["ainult Grok", "200", "95 (48%)", "105"],
    ["ainult Sonnet", "47", "30 (64%)", "17"],
    ["ainult GLM", "24", "11 (46%)", "13"],
], d)

# --- p126 lauseviite täpsustus uue tabeli sisule ---
p126.clear()
p126.add_run(
    "Hindajate eriarvamuste lahendamiseks ja hinnangute ankurdamiseks märgendati sama 1 809 "
    "reegli valim ka deterministliku seosekontrolliga, mis hindab iga reegli tingimuse ja "
    "tegevuse seost lähtesegmendiga (NLI- ja leksikaalne tõendus; promptivaba ja korratav). "
    "Seosekontroll lipustas 731 reegli (40,4%) — rohkem kui ükski kolmest hindajast. Tabel 9 "
    "näitab hindajate lippude ühisosi ja nende seost deterministliku lipuga."
).font.highlight_color = TURQ

# --- järellõik: muster ---
p_mid.clear()
p_mid.add_run(
    "Ühisosad paljastavad selge mustri: mida rohkem hindajaid sama reegli lipustab, seda "
    "tõenäolisemalt lipustab seda ka deterministlik kontroll (kolmikühisosast 70%) — "
    "hindajate signaalid ei ole juhuslikud, vaid koonduvad ühisele veatuumale. Samas ei ole "
    "hindajad üksteise alamhulgad: Grok katab küll 71% Sonneti ja 79% GLM-i lippudest, kuid "
    "tema 366 lipust on 200 ainult temale, sest ta tõlgendab hallutsiooni kõige laiemalt "
    "(ulatuse, modaliteedi ja mitte-normatiivsuse kaebdused), Sonnet ja GLM on kitsamad. "
    "Kõik 202 juhtumit, kus vähemalt üks hindaja lipustas, aga deterministlik kontroll "
    "mitte, vaatas inimene läbi (Tabel 10)."
).font.highlight_color = TURQ

d.save(PATH)
print("Salvestatud:", PATH)

# --- kontroll ---
d2 = Document(PATH)
print("tabeleid:", len(d2.tables))
t = d2.tables[-2]
for i, row in enumerate(t.rows):
    print(i, [c.text.strip()[:28] for c in row.cells])
caps = [p.text[:60] for p in d2.paragraphs if p.text.startswith(("Table 9:", "Table 10:"))]
print("pealdised:", caps)
pm = next(p for p in d2.paragraphs if p.text.startswith("Ühisosad paljastavad"))
print("mustri lõik:", len(pm.text), "märki |", pm.text[:100])
pend = next(p for p in d2.paragraphs if p.text.startswith("Kolme hindaja üksmeelne"))
assert "vt Tabel 9" in pend.text
print("Tabel 10 viide Tabelile 9 säilis.")
