# -*- coding: utf-8 -*-
"""Kollane märgistus retsensendi-paranduskohtadele (26.09.2026):
- recall-sektsioon (pealkiri + 2 lõiku) — uus, terve kollane
- hallucination-sektsioon (pealkiri + 3 lõiku + Tabel 8 pealdis) — türkiis -> kollane
- Tabel 8 KÕIK lahtrid — kollane (uus tabel; kasutaja kujundust ei puudutata)
- [12], [99], Limitations: ainult LISATUD lauseosad kollaseks (run-operatsioon)
Varundus: ..._backup_20260926_yellow.docx"""
from docx import Document
from docx.enum.text import WD_COLOR_INDEX

PATH = r"C:\Users\User\OneDrive\Documents\teadustoo_2024_2025\Hiina konverents\LLM_Cascade_ACM_deterministlik_lisa.docx"
YEL = WD_COLOR_INDEX.YELLOW

d = Document(PATH)


def yellow_whole(p):
    for r in p.runs:
        if r.text:
            r.font.highlight_color = YEL


def yellow_suffix(p, plain_prefix):
    """Jäta plain_prefix tavaliseks, ülejäänud tekst kollaseks."""
    t = p.text
    assert t.startswith(plain_prefix), (plain_prefix[:60], t[:120])
    p.clear()
    p.add_run(plain_prefix)
    p.add_run(t[len(plain_prefix):]).font.highlight_color = YEL


anchors_yellow_whole = [
    "Assessing Cascade Recall with the Deterministic Extractor",
    "A deterministic extractor is being developed",
    "Every extractor candidate with no counterpart",
    "Hallucination Analysis: Deterministic Analyser with Human Review",
    "To resolve judge disagreements",
    "The intersections show a clear pattern",
    "Table 8: Intersections",
    "Human and deterministic checks jointly confirmed",
]
found = set()
for p in d.paragraphs:
    for a in anchors_yellow_whole:
        if p.text.strip().startswith(a):
            yellow_whole(p)
            found.add(a)
missing = set(anchors_yellow_whole) - found
assert not missing, missing

# [12]: ainult uus osa kollane
p12 = next(p for p in d.paragraphs if "an earlier single-judge run" in p.text)
yellow_suffix(p12,
    p12.text.split("; in the present task")[0])

# [99]: ainult lisatud osa
p99 = next(p for p in d.paragraphs
           if p.text.strip().startswith("Table 7 presents characteristic"))
yellow_suffix(p99,
    p99.text.split("; human adjudication")[0])

# Limitations: originaallause tavaline, lisand kollane
p_lim = next(p for p in d.paragraphs
             if p.text.strip().startswith("The analysis primarily evaluates"))
yellow_suffix(p_lim,
    "The analysis primarily evaluates the quality of delivered rules")

# Tabel 8: kõik lahtrid kollaseks (stiili/kujundust ei puudutata)
t8 = d.tables[-1]
n_cells = 0
for row in t8.rows:
    for cell in row.cells:
        for p in cell.paragraphs:
            for r in p.runs:
                if r.text:
                    r.font.highlight_color = YEL
                    n_cells += 1

d.save(PATH)
print(f"Salvestatud. Kollaseks: {len(found)} lõiku + T8 {n_cells} runi.")

# kontroll: türkiist ei tohi enam olla; kollase peale
d2 = Document(PATH)
TURQ = WD_COLOR_INDEX.TURQUOISE
turq_left = [p.text[:60] for p in d2.paragraphs
             if any(r.font.highlight_color == TURQ for r in p.runs if r.text)]
print("türkiisi järel:", len(turq_left), turq_left[:3])
yel = sum(1 for p in d2.paragraphs
          if any(r.font.highlight_color == YEL for r in p.runs if r.text))
print("kollaseid lõiku:", yel)
