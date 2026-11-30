# -*- coding: utf-8 -*-
"""Täiendab konverentsiartiklit retsensendi kahe nõudmise osas:
1) inimstandard/baseline (sinine osa) — det. seosekontroll vs hindajad + inimese otsustused,
2) recall (kollane osa) — 69 kinnitatud möödalasku auditi kulg.
Kõik arvud verifitseeritud: cascade_deterministic_review.xlsx, recall_verdict_join_20260924.xlsx,
linkage_check_1809_20260925, sonnet68_minu_labivaatus_20260925."""
import sys
from docx import Document
from docx.enum.text import WD_COLOR_INDEX
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
from docx.text.paragraph import Paragraph

PATH = r"C:\Users\User\OneDrive\Documents\teadustoo_2024_2025\Hiina konverents\LLM_Cascade_ACM_deterministlik_lisa.docx"
YELLOW = WD_COLOR_INDEX.YELLOW
TURQ = WD_COLOR_INDEX.TURQUOISE


def insert_paragraph_after(paragraph, text="", style=None, highlight=None):
    new_p = OxmlElement("w:p")
    paragraph._p.addnext(new_p)
    para = Paragraph(new_p, paragraph._parent)
    if style:
        para.style = style
    if text:
        r = para.add_run(text)
        if highlight:
            r.font.highlight_color = highlight
    return para


def insert_table_after(anchor, rows, doc, style_name="Table Grid"):
    """rows: list of lists; esimene rida on päis (bold). anchor: paragraph või table XML."""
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
    element = anchor._p if hasattr(anchor, "_p") else anchor._tbl
    element.addnext(tbl._tbl)
    return tbl


d = Document(PATH)
paras = d.paragraphs

# --- kontrolli ankurd ---
assert "0,18%" in paras[122].text, paras[122].text[:80]
assert "Selliseid on ainult 85" in paras[126].text, paras[126].text[:80]

# ============ KOLLANE OSA: recall-täiendus (pärast [122]) ============
cap8 = insert_paragraph_after(
    paras[122],
    "Table 8: Deterministliku haru abil tuvastatud möödalaskmiste auditi kulg (inimese lõppotsus)",
    style="TableCaption", highlight=YELLOW)
t8 = insert_table_after(cap8, [
    ["Auditi samm", "Ridu"],
    ["Deterministlikud kandidaadid ilma sama segmendi LLM-reeglita (136 segmentist)", "167"],
    ["– väljaspool Pass A ekstraktilepingu skoopi", "62"],
    ["– sama mõte kaetud teises või naabersegmendis", "35"],
    ["– ebakindel", "1"],
    ["Kinnitatud möödalaskmine", "69"],
    ["– neist lähtelauses sõnaselge kohustusetunnus (must/shall/required)", "24"],
], d)
p_rec = insert_paragraph_after(cap8, "", style="Para")
# liiguta p_rec tabeli järele
t8._tbl.addnext(p_rec._p)
p_rec.add_run(
    "Audit käis kahes etapis: automaatne tekstivaste (TF-IDF, lävi 0,60) kõigi 41 864 "
    "külmutatud reegli vastu ja seejärel inimese otsus iga vasteid leidmata kandidaadi kohta; "
    "kõik otsused on koos põhjendustega salvestatud ja reprodutseeritavad. Skoobiväliste "
    "kandidaatide osakaal näitab, et deterministlik haru on ekstraktilepingust teadlikult laiem, "
    "ja 35 naabersegmendi vastet kinnitab, et kattuvad tekstijupid hoiavad ära reegli kadumise "
    "jupipiiri tõttu. Esitatud kadu on alampiir: see mõõdab möödalasku vaid nende normide osas, "
    "mille deterministlik haru suutis 14 035 kandidaadina esile tuua; lauseid, mida kumbki haru "
    "ei reeglistanud, see hinnang ei kata.").font.highlight_color = YELLOW

# ============ SININE OSA: inimstandard + baseline ============
# [126] ümber kirjutatud (parandatud ka trükivead); hoia türkiis-märgistust
p126 = paras[126]
p126.clear()
p126.add_run(
    "Hindajate eriarvamuste lahendamiseks ja hinnangute ankurdamiseks märgendati sama 1 809 "
    "reegli valim ka deterministliku seosekontrolliga, mis hindab iga reegli tingimuse ja "
    "tegevuse seost lähtesegmendiga (NLI- ja leksikaalne tõendus; promptivaba ja korratav). "
    "Seosekontroll lipustas 731 reegli (40,4%) — rohkem kui ükski kolmest hindajast. Tabel 9 "
    "võrdleb deterministliku lipu ja hindajate hallucinated_content-lippude kattuvust."
).font.highlight_color = TURQ

cap9 = insert_paragraph_after(
    p126,
    "Table 9: Deterministliku seosekontrolli lipp vs hindajate hallucinated_content-lipp (N = 1 809)",
    style="TableCaption", highlight=TURQ)
t9 = insert_table_after(cap9, [
    ["Hindaja", "hc kokku", "ühisosa", "ainult det.", "ainult hindaja", "Coheni κ"],
    ["Grok", "366", "196", "535", "170", "0,12"],
    ["Sonnet", "190", "122", "609", "68", "0,12"],
    ["GLM", "150", "93", "638", "57", "0,09"],
    ["kõik kolm korraga", "87", "61", "670", "26", "0,07"],
], d)

p_mid = insert_paragraph_after(cap9, "", style="Para")
t9._tbl.addnext(p_mid._p)
p_mid.add_run(
    "Madal κ näitab, et deterministlik kontroll ja LLM-hindajad tabavad erinevaid veaklasse: "
    "seosekontroll käivitub ka raam-tingimustel ja leksikaalselt nõrkadel, kuid semantiliselt "
    "lubatavatel sidumistel, hindajate lipp rangemal semantilisel hinnangul. Kõik lahtilöövad "
    "juhtumid vaadati seetõttu inimese poolt läbi kärpimatu lähteteksti alusel — hindajate "
    "sisendites oli tekst Exceli lahtripiirangu tõttu kärbitud 32 767 märgini (219 rida ehk "
    "12,1%), mis osutus üheks valehäirete põhjuseks."
).font.highlight_color = TURQ

cap10 = insert_paragraph_after(
    p_mid,
    "Table 10: Inimese otsustus hindajate hallucinated_content-lippude kohta (kärpimatu lähteteksti alusel)",
    style="TableCaption", highlight=TURQ)
t10 = insert_table_after(cap10, [
    ["Hulk", "N", "kinnitatud viga", "ebaselge", "valehäire"],
    ["kõik kolm hindajat", "87", "81 (93%)", "5", "1"],
    ["ainult Sonnet", "68", "6 (9%)", "4", "58"],
], d)

p_end = insert_paragraph_after(cap10, "", style="Para")
t10._tbl.addnext(p_end._p)
p_end.add_run(
    "Kolme hindaja üksmeelne hallucination-verdikt on seega kõrge täpsusega veesignaal: "
    "87 reeglist kinnitas inimene 81 (93%) ja vaid 1 osutus semantiliselt korrektseks. Üksiku "
    "hindaja lipp on seevastu enamasti valehäire — peamised põhjused olid kärbitud "
    "hindamisisend, mille tõttu tõend jäi hindajale nägemata, ning tingimuse või deontilise "
    "jõu kaebdused, mis ei ole sisu-hallutsinatsioon. Kõik kuus Sonneti-ainulippude päris "
    "hallutsiooni olid faktimoonutused (vale kuupäev, arv või ulatus muidu sõnaselges "
    "kontekstis), mis osutab järgmise parandusena faktide-kontrolli vajadusele. Inimese "
    "otsused on koos tõenditega salvestatud ja reprodutseeritavad; need ei tõesta reeglite "
    "absoluutset täpsust, vaid kalibreerivad hindajate signaali inimstandardi vastu."
).font.highlight_color = TURQ

# ============ Limitations-pealkiri tagasi omaette lõiku ============
lim = insert_paragraph_after(p_end, "Limitations and Threats to Validity", style="Head1")

d.save(PATH)
print("Salvestatud:", PATH)

# kontroll
d2 = Document(PATH)
for i, p in enumerate(d2.paragraphs[118:145], 118):
    if p.text.strip():
        print(f"[{i}] ({p.style.name}) {p.text[:110]}")
print("tabeleid:", len(d2.tables))
