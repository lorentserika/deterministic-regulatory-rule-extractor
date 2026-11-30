# -*- coding: utf-8 -*-
"""Tabel 8: 'kinnitatud viga' veerg -> det+inimese kombineeritud verdikt (26.09.2026).
det-lipp = analüsaatori kinnitus (inimese valimkontroll kolmikühisosas 57/61=93%);
det-liputa read = inimese hinnatud (kokku 202); kolmikühisosa koik 87 rida inimese ule vaadatud.
Veerg 'sh det. lipp olemas' jaab mustri [126] jaoks alles; read summeeruvad N-ks."""
from docx import Document
from docx.enum.text import WD_COLOR_INDEX

PATH = r"C:\Users\User\OneDrive\Documents\teadustoo_2024_2025\Hiina konverents\LLM_Cascade_ACM_deterministlik_lisa.docx"
TURQ = WD_COLOR_INDEX.TURQUOISE

ROWS = [
    ["Hulk", "N", "sh det. lipp olemas", "kinnitatud viga (det+inimene)", "ebaselge", "valehäire"],
    ["kõik kolm hindajat", "87", "61 (70%)", "64 (74%)", "2", "21"],
    ["Grok + Sonnet", "48", "25 (52%)", "28 (58%)", "0", "20"],
    ["Grok + GLM", "31", "15 (48%)", "15 (48%)", "5", "11"],
    ["Sonnet + GLM", "8", "6 (75%)", "6 (75%)", "1", "1"],
    ["ainult Grok", "200", "95 (48%)", "96 (48%)", "1", "103"],
    ["ainult Sonnet", "47", "30 (64%)", "30 (64%)", "0", "17"],
    ["ainult GLM", "24", "11 (46%)", "11 (46%)", "6", "7"],
]

CAPTION = ("Table 8: Hindajate hallucinated_content-lippude ühisosad ja kinnitatud vead "
           "deterministliku analüsaatori ja inimese kombineeritud otsusel (det-lipu täpsus "
           "inimese kontrollil 93%; kõik 202 det-liputa rida inimese hinnatud)")


def set_cell(cell, text, bold=False):
    p = cell.paragraphs[0]
    p.clear()
    r = p.add_run(text)
    r.font.highlight_color = TURQ
    r.font.bold = bold


d = Document(PATH)
t = d.tables[-1]
hdr = [c.text.strip() for c in t.rows[0].cells]
assert hdr[0] == "Hulk" and "kinnitatud viga" in hdr[3], hdr

for i, row in enumerate(ROWS):
    for j, val in enumerate(row):
        set_cell(t.rows[i].cells[j], val, bold=(i == 0))

cap = next(p for p in d.paragraphs if p.text.startswith("Table 8: Hindajate"))
cap.clear()
cap.add_run(CAPTION).font.highlight_color = TURQ

d.save(PATH)
print("Salvestatud.")

d2 = Document(PATH)
for r in d2.tables[-1].rows:
    print(" | ".join(c.text.strip() for c in r.cells))
