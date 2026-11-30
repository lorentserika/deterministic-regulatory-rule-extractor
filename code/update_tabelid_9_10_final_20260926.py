# -*- coding: utf-8 -*-
"""Parandused peale ühisülevaadet 2026-09-26 (87 triple-hc rida, lõplikud inimverdiktid):
- Tabel 9: det-liputa veerg jagatud kolmeks inimese otsuse veeruks (kinnitatud viga / ebaselge / valehäire) + kokku rida
- Tabel 10: 87-rida 64(74%)/2/21; Sonnet 10(15%)/2/56; Grok 11(6%)/7/152; GLM 7(12%)/13/37
- mustri lõik [130]: det-liputa 202 juhtumi kokkuvõte (11/14/177)
- p_end [132]: 93%-lugu det+ põhjal (57/61), kärpimisartefaktide märkus, uued protsendid
Lõplikud verdiktid: out_verify/cascade_deterministic_review.xlsx veerud lõplik_verdikt/lõplik_märkus."""
from docx import Document
from docx.enum.text import WD_COLOR_INDEX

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


def set_cell(cell, text, hl=TURQ):
    p = cell.paragraphs[0]
    p.clear()
    p.add_run(str(text)).font.highlight_color = hl


d = Document(PATH)

# --- ankrud ---
t9 = d.tables[-2]
hdr9 = [c.text.strip() for c in t9.rows[0].cells]
assert hdr9[0] == "Hulk" and hdr9[-1] == "det. lipp puudub", hdr9
cap9 = next(p for p in d.paragraphs if p.text.startswith("Table 9:"))
p_mid = next(p for p in d.paragraphs if p.text.startswith("Ühisosad paljastavad"))
p_end = next(p for p in d.paragraphs if p.text.startswith("Kolme hindaja üksmeelne"))

# --- T9: vana tabel ära, uus 6-veeruline ---
t9._tbl.getparent().remove(t9._tbl)
cap9.clear()
cap9.add_run(
    "Table 9: Hindajate hallucinated_content-lippude ühisosad ja nende seos deterministliku "
    "lipuga; kõik 202 det-liputa juhtumit on inimese poolt hinnatud (N = 1 809)"
).font.highlight_color = TURQ

insert_table_after(cap9, [
    ["Hulk", "N", "det. lipp olemas", "det. lipp puudub: kinnitatud viga", "ebaselge", "valehäire"],
    ["kõik kolm hindajat", "87", "61 (70%)", "7", "1", "18"],
    ["Grok + Sonnet", "48", "25 (52%)", "3", "0", "20"],
    ["Grok + GLM", "31", "15 (48%)", "0", "5", "11"],
    ["Sonnet + GLM", "8", "6 (75%)", "0", "1", "1"],
    ["ainult Grok", "200", "95 (48%)", "1", "1", "103"],
    ["ainult Sonnet", "47", "30 (64%)", "0", "0", "17"],
    ["ainult GLM", "24", "11 (46%)", "0", "6", "7"],
    ["kokku", "445", "243", "11", "14", "177"],
], d)

# --- mustri lõik: det-liputa kokkuvõte ---
p_mid.clear()
p_mid.add_run(
    "Ühisosad paljastavad selge mustri: mida rohkem hindajaid sama reegli lipustab, seda "
    "tõenäolisemalt lipustab seda ka deterministlik kontroll (kolmikühisosast 70%) — "
    "hindajate signaalid ei ole juhuslikud, vaid koonduvad ühisele veatuumale. Samas ei ole "
    "hindajad üksteise alamhulgad: Grok katab küll 71% Sonneti ja 79% GLM-i lippudest, kuid "
    "tema 366 lipust on 200 ainult temale, sest ta tõlgendab hallutsiooni kõige laiemalt "
    "(ulatuse, modaliteedi ja mitte-normatiivsuse kaebdused), Sonnet ja GLM on kitsamad. "
    "Kõik 202 juhtumit, kus vähemalt üks hindaja lipustas, aga deterministlik kontroll "
    "mitte, vaatas inimene läbi (Tabel 10): kinnitatud viga oli vaid 11 (5%), ebaselge jäi 14 "
    "ja 177 olid valehäired."
).font.highlight_color = TURQ

# --- T10: uued arvud kõigil neljal real ---
t10 = d.tables[-1]
hdr10 = [c.text.strip() for c in t10.rows[0].cells]
assert hdr10[0] == "Hulk" and "kinnitatud viga" in hdr10[2], hdr10
t10_new = {
    "kõik kolm hindajat": ("87", "64 (74%)", "2", "21"),
    "ainult Sonnet": ("68", "10 (15%)", "2", "56"),
    "ainult Grok": ("170", "11 (6%)", "7", "152"),
    "ainult GLM": ("57", "7 (12%)", "13", "37"),
}
for row in t10.rows[1:]:
    key = row.cells[0].text.strip()
    vals = t10_new[key]
    for j, v in enumerate(vals):
        set_cell(row.cells[j + 1], v)

# --- p_end: uus narratiiv ---
p_end.clear()
p_end.add_run(
    "Kolme hindaja üksmeelne hallucination-verdikt on kõrge täpsusega veesignaal eelkõige "
    "koos deterministliku lipuga: kui ka seosekontroll lipustas reegli (61 rida), kinnitas "
    "inimene vea 57 juhul (93%); ilma det-liputa (26 rida) sai kinnitust vaid 7 (27%). Kokku "
    "kinnitas inimene 87 kolmiklippu saanud reeglist 64 (74%), 2 jäid ebaselgeks ja 21 "
    "osutusid valehäireks. Det-liputa kolmiklippude valehäired olid valdavalt "
    "kärpimisartefaktid: tõend oli täistekstis olemas, kuid jäi väljapoole hindamisisendisse "
    "mahtunud 32 000 tähemärki, nii et nii hindajad kui ka inimese esmavaade jäid tõendist "
    "ilma; täisteksti kontroll tühistas 15 lipu põhjenduse. Üksiku hindaja lipp on seevastu "
    "enamasti valehäire: kinnitatud vea osakaal on Grokil 6%, GLM-il 12% ja Sonnetil 15% "
    "(hulgad kattuvad osaliselt, vt Tabel 9). Peamised valehäirete põhjused olid kärbitud "
    "hindamisisend, mille tõttu tõend jäi hindajale nägemata, ning tingimuse või deontilise "
    "jõu kaebdused, mis ei ole sisu-hallutsinatsioon; GLM-i hinnatud lippudest oli ebaselge "
    "23%, peamiselt väljamõeldud aktiveerimistingimuste tõttu navigatsioonitekstide ümber. "
    "Kinnitatud vead olid kas faktimoonutused (vale kuupäev, arv või ulatus muidu sõnaselges "
    "kontekstis) või väljamõeldud aktiveerimistingimused, mis muutsid tingimusteta kohustuse "
    "tingimuslikuks — mõlemad osutavad järgmiste parandustena faktide- ja tingimuseankruse "
    "kontrolli vajadusele. Inimese otsused on koos tõenditega salvestatud ja "
    "reprodutseeritavad; need ei tõesta reeglite absoluutset täpsust, vaid kalibreerivad "
    "hindajate signaali inimstandardi vastu."
).font.highlight_color = TURQ

d.save(PATH)
print("Salvestatud:", PATH)

# --- kontroll ---
d2 = Document(PATH)
print("tabeleid:", len(d2.tables))
for name, t in [("T9", d2.tables[-2]), ("T10", d2.tables[-1])]:
    print(f"--- {name} ---")
    for row in t.rows:
        print(" | ".join(c.text.strip()[:38] for c in row.cells))
caps = [p.text[:90] for p in d2.paragraphs if p.text.startswith(("Table 9:", "Table 10:"))]
print("pealdised:", caps)
