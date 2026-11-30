# -*- coding: utf-8 -*-
"""Täiendab Tabelit 10 (inimese otsustus hc-lippude kohta) Groki ja GLM-i ainulippude ridadega
ning uuendab järellõiku kõigi kolme hindaja protsentidega.
Arvud: tabel10_hindajate_verdiktid_20260926.json (sonnet68 + grok_glm134 läbivaatused)."""
from docx import Document
from docx.enum.text import WD_COLOR_INDEX

PATH = r"C:\Users\User\OneDrive\Documents\teadustoo_2024_2025\Hiina konverents\LLM_Cascade_ACM_deterministlik_lisa.docx"
TURQ = WD_COLOR_INDEX.TURQUOISE

d = Document(PATH)

# --- ankrud ---
t10 = d.tables[-1]
assert len(t10.rows) == 3 and len(t10.columns) == 5, (len(t10.rows), len(t10.columns))
assert t10.rows[1].cells[0].text.strip() == "kõik kolm hindajat"
p_end = next(p for p in d.paragraphs if p.text.startswith("Kolme hindaja üksmeelne hallucination-verdikt"))

# --- Tabel 10: kaks uut rida ---
for vals in (["ainult Grok", "170", "7 (4%)", "9", "154"],
              ["ainult GLM", "57", "3 (5%)", "15", "39"]):
    row = t10.add_row()
    for j, v in enumerate(vals):
        row.cells[j].text = v

# --- järellõik ümber kirjutatud (pikkus ~sama, +2 rida) ---
p_end.clear()
p_end.add_run(
    "Kolme hindaja üksmeelne hallucination-verdikt on seega kõrge täpsusega veesignaal: "
    "87 reeglist kinnitas inimene 81 (93%) ja vaid 1 osutus semantiliselt korrektseks. Üksiku "
    "hindaja lipp on seevastu enamasti valehäire: kinnitatud vea osakaal on Grokil 4%, GLM-il "
    "5% ja Sonnetil 9% (hulgad kattuvad osaliselt, vt Tabel 9). Peamised valehäirete põhjused "
    "olid kärbitud hindamisisend, mille tõttu tõend jäi hindajale nägemata, ning tingimuse "
    "või deontilise jõu kaebdused, mis ei ole sisu-hallutsinatsioon; GLM-i ainulippudest oli "
    "ebaselge 26%, peamiselt väljamõeldud aktiveerimistingimuste tõttu navigatsioonitekstide "
    "ümber. Kõik kinnitatud hallutsioonid olid faktimoonutused (vale kuupäev, arv või ulatus "
    "muidu sõnaselges kontekstis), mis osutab järgmise parandusena faktide-kontrolli "
    "vajadusele. Inimese otsused on koos tõenditega salvestatud ja reprodutseeritavad; need ei "
    "tõesta reeglite absoluutset täpsust, vaid kalibreerivad hindajate signaali inimstandardi "
    "vastu."
).font.highlight_color = TURQ

d.save(PATH)
print("Salvestatud:", PATH)

# kontroll
d2 = Document(PATH)
t = d2.tables[-1]
for i, row in enumerate(t.rows):
    print(i, [c.text.strip()[:40] for c in row.cells])
p = next(p for p in d2.paragraphs if p.text.startswith("Kolme hindaja üksmeelne"))
print("lõik:", len(p.text), "märki |", p.text[:120])
