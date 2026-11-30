# -*- coding: utf-8 -*-
"""Kolmeosaline parandus EN-versioonile (26.09.2026):
1. [121] redaktsioonijääk '0.18%: .' -> puhas lause
2. Tabel 8 päis '(human)' -> '(det+human)' + pealdisesse metoodikamärkus
   (250 kinnitatud veast 68 inimese verifitseeritud, 182 analüsaatori lipud —
   '(human)' üksi oleks ebatäpne ja retsendendi sihtmärk)
3. Limitations: ühe lausega tunnistus, et kaskaadi etappe ei ole ableeritud
   (vastab retsensendi 'unclear which component contributes' nõudmisele)"""
from docx import Document
from docx.enum.text import WD_COLOR_INDEX

PATH = r"C:\Users\User\OneDrive\Documents\teadustoo_2024_2025\Hiina konverents\LLM_Cascade_ACM_deterministlik_lisa.docx"
TURQ = WD_COLOR_INDEX.TURQUOISE

d = Document(PATH)

# 1. [121] redaktsioonijääk
p121 = next(p for p in d.paragraphs if "approximately 0.18%" in p.text)
t = p121.text
assert "0.18%: ." in t, t[:200]
t_new = t.replace(
    "approximately 0.18%: . Computed from the 37,647 rule rows",
    "approximately 0.18%, computed from the 37,647 rule rows")
p121.clear()
r = p121.add_run(t_new)
if any(rr.font.highlight_color == TURQ for rr in p121.runs):
    r.font.highlight_color = TURQ

# 2. Tabel 8 päis + pealdis
t8 = d.tables[-1]
hdr_cell = t8.rows[0].cells[3]
assert "Confirmed error" in hdr_cell.text, hdr_cell.text
p = hdr_cell.paragraphs[0]
p.clear()
r = p.add_run("Confirmed error (det+human)")
r.font.highlight_color = TURQ
r.font.bold = True

cap = next(p for p in d.paragraphs if p.text.startswith("Table 8: Intersections"))
cap.clear()
cap.add_run(
    "Table 8: Intersections of the judges' hallucinated_content flags and confirmed errors "
    "(a deterministic flag counts as analyser-confirmed, human-validated at 93% on the "
    "triple-flag set; a human reviewed all 87 triple-flagged rules and all 202 rows lacking "
    "the flag)"
).font.highlight_color = TURQ

# 3. Limitations: ablatsiooni tunnistus
p_lim = next(p for p in d.paragraphs
             if p.text.strip().startswith("The analysis primarily evaluates"))
p_lim.clear()
p_lim.add_run(
    "The analysis primarily evaluates the quality of delivered rules; the contributions of "
    "individual generation stages (Pass A, Pass B, repair) were not ablated, so improvements "
    "cannot be attributed to a single cascade component.")

d.save(PATH)
print("Salvestatud.")

# kontroll
d2 = Document(PATH)
p = next(p for p in d2.paragraphs if "approximately 0.18%" in p.text)
print("[121]:", p.text[:160])
print("T8 päis:", d2.tables[-1].rows[0].cells[3].text)
print("pealdis:", next(p for p in d2.paragraphs if p.text.startswith("Table 8:")).text[:120])
print("limit:", next(p for p in d2.paragraphs if p.text.strip().startswith("The analysis primarily")).text[:160])
