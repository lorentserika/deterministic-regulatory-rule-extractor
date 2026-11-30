# -*- coding: utf-8 -*-
"""Loeng 3 slaidide parandus (29.09.2026):
1) Slaid 13 märkus: tautoloogiad (e),(f),(g) EI OLE reeglid -> sonastus 'vastavad reeglid'.
2) Slaid 19 tabel: HS reale puuduv tautoloogia valem (f) lisatud; Konjunktsiooni rea
   triviaalne '(p∧q)→(p∧q)' asendatud sisukama p→(q→(p∧q)) vastu.
3) Uus slaid peale slaidi 19: 'Klassikalised jareldusreeglid' koondtabel (10 reeglit),
   koopia slaidi 19 kujundusest.
Varundus: loeng3_uus_2026_backup_20260929.pptx
"""
import copy
import sys
sys.stdout.reconfigure(encoding="utf-8")
from pptx import Presentation

PATH = r"C:\Users\User\Documents\diskreetne matemaatika\loeng3_uus_2026.pptx"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"

prs = Presentation(PATH)

# ---------- 1) slaid 13 (index 12): jaluse parandus ----------
s13 = prs.slides[12]
fixed = False
for sh in s13.shapes:
    if sh.has_text_frame and "on järeldusreeglid" in sh.text_frame.text:
        for par in sh.text_frame.paragraphs:
            for r in par.runs:
                if "on järeldusreeglid" in r.text:
                    old = r.text
                    r.text = old.replace(
                        "Kujul „… → …“ olevad tautoloogiad (e), (f), (g) on järeldusreeglid: osa 2.",
                        "Implikatsiooni kujul tautoloogiatele (e), (f), (g) vastavad järeldusreeglid — vaata osa 2.")
                    assert r.text != old
                    fixed = True
assert fixed, "slaidi 13 jalust ei leitud"
print("1) slaid 13 märkus parandatud")

# ---------- 2) slaid 19 (index 18): HS ja K read ----------
s19 = prs.slides[18]
tbl = next(sh for sh in s19.shapes if sh.has_table).table
found = set()
for row in tbl.rows:
    key = row.cells[0].text
    if key.startswith("Hüpoteetiline"):
        c = row.cells[2]
        assert c.text.strip() == "(f)", repr(c.text)
        p0 = c.text_frame.paragraphs[0]
        p0.runs[0].text = "(f)  ((p → q) ∧ (q → r)) → (p → r)"
        for r in p0.runs[1:]:
            r._r.getparent().remove(r._r)
        found.add("HS")
    if key.startswith("Konjunktsioon"):
        c = row.cells[2]
        assert "(p ∧ q) → (p ∧ q)" in c.text, repr(c.text)
        p0 = c.text_frame.paragraphs[0]
        p0.runs[0].text = "p → (q → (p ∧ q))"
        for r in p0.runs[1:]:
            r._r.getparent().remove(r._r)
        found.add("K")
assert found == {"HS", "K"}, found
print("2) slaid 19: HS valem ja K tautoloogia parandatud")

# ---------- 3) uus koondslaid (slaidi 19 kujunduse koopia) ----------
new_slide = prs.slides.add_slide(s19.slide_layout)
# eemalda layout'ist tulnud kohatäited, kui neid on
for sh in list(new_slide.shapes):
    sh._element.getparent().remove(sh._element)

# kopeeri slaidi 19 kujundid (5 tk: kicker, title, subtitle, table, footnote)
for sh in s19.shapes:
    new_slide.shapes._spTree.append(copy.deepcopy(sh._element))

def shape_by_name(slide, name):
    return next(s for s in slide.shapes if s.name == name)

# pealkiri
t1 = shape_by_name(new_slide, "Text 1")
p0 = t1.text_frame.paragraphs[0]
p0.runs[0].text = "Klassikalised järeldusreeglid"
for r in p0.runs[1:]:
    r._r.getparent().remove(r._r)

# alapealkiri: seletus reegel vs tautoloogia
t2 = shape_by_name(new_slide, "Text 2")
p0 = t2.text_frame.paragraphs[0]
p0.runs[0].text = ("Reegel on tõestuses lubatud samm (eeldused ⊢ järeldus); "
                   "tautoloogia on alati tõene valem. Reegel on korrektne, sest talle vastav valem on tautoloogia.")
for r in p0.runs[1:]:
    r._r.getparent().remove(r._r)

# jalus
t3 = shape_by_name(new_slide, "Text 3")
p0 = t3.text_frame.paragraphs[0]
p0.runs[0].text = ("Asendusreegel (kui A ≡ B, võib A igal pool asendada B-ga) töötab koos nendega. "
                   "Iga reegli korrektsust saab kontrollida tõeväärtustabeliga.")
for r in p0.runs[1:]:
    r._r.getparent().remove(r._r)

# tabel: 4 veergu -> 3 veergu; 9 rida -> 11 rida
RULES = [
    ("Modus ponens (MP)",           "p → q,  p  ⊢  q",                    "(p ∧ (p → q)) → q"),
    ("Modus tollens (MT)",          "p → q,  ¬q  ⊢  ¬p",                  "((p → q) ∧ ¬q) → ¬p"),
    ("Hüpoteetiline süllogism (HS)", "p → q,  q → r  ⊢  p → r",            "((p → q) ∧ (q → r)) → (p → r)"),
    ("Disjunktiivne süllogism (DS)", "p ∨ q,  ¬p  ⊢  q",                   "((p ∨ q) ∧ ¬p) → q"),
    ("Lihtsustamine (L)",           "p ∧ q  ⊢  p",                        "(p ∧ q) → p"),
    ("Konjunktsioon (K)",           "p,  q  ⊢  p ∧ q",                    "p → (q → (p ∧ q))"),
    ("Lisamine (Lis)",              "p  ⊢  p ∨ q",                        "p → (p ∨ q)"),
    ("Konstruktiivne dilemma (KD)", "p → q,  r → s,  p ∨ r  ⊢  q ∨ s",    "((p → q) ∧ (r → s) ∧ (p ∨ r)) → (q ∨ s)"),
    ("Destruktiivne dilemma (DD)",  "p → q,  r → s,  ¬q ∨ ¬s  ⊢  ¬p ∨ ¬r", "((p → q) ∧ (r → s) ∧ (¬q ∨ ¬s)) → (¬p ∨ ¬r)"),
    ("Resolutsioon (Res)",          "p ∨ q,  ¬p ∨ r  ⊢  q ∨ r",           "((p ∨ q) ∧ (¬p ∨ r)) → (q ∨ r)"),
]

tbl_shape = next(s for s in new_slide.shapes if s.has_table)
tbl_el = tbl_shape.table._tbl

# veerud: eemalda 4. gridCol ja 4. tc igast reast; uued laiused
grid = tbl_el.find(f"{A}tblGrid")
cols = grid.findall(f"{A}gridCol")
grid.remove(cols[3])
widths = [3352800, 3352800, 4358640]
for gc, w in zip(grid.findall(f"{A}gridCol"), widths):
    gc.set("w", str(w))

trs = tbl_el.findall(f"{A}tr")
header_tr, body_tr = trs[0], trs[1]
for tr in trs[2:]:
    tbl_el.remove(tr)
# puhasta header ja esimene keharida neljandast lahtrist
for tr in (header_tr, body_tr):
    tcs = tr.findall(f"{A}tc")
    tr.remove(tcs[3])
header_tr.set("h", "470000")
body_tr.set("h", "430000")

# lisa veel 9 keharida (kokku 10)
for _ in range(9):
    tbl_el.append(copy.deepcopy(body_tr))
body_trs = tbl_el.findall(f"{A}tr")[1:]
assert len(body_trs) == 10

def set_cell(tc, text):
    ps = tc.findall(f"{A}txBody/{A}p")
    p0 = ps[0]
    rs = p0.findall(f"{A}r")
    rs[0].find(f"{A}t").text = text
    for r in rs[1:]:
        p0.remove(r)
    for p in ps[1:]:
        p0.getparent().remove(p)

# header
hdr_tcs = header_tr.findall(f"{A}tc")
for tc, txt in zip(hdr_tcs, ("Reegel", "Eeldused ⊢ järeldus", "Vastav tautoloogia")):
    set_cell(tc, txt)

for tr, (nimi, kuju, taut) in zip(body_trs, RULES):
    tcs = tr.findall(f"{A}tc")
    set_cell(tcs[0], nimi)
    set_cell(tcs[1], kuju)
    set_cell(tcs[2], taut)

# liiguta uus slaid (praegu viimane) kohale peale slaidi 19
sldIdLst = prs.slides._sldIdLst
ids = list(sldIdLst)
new_id = ids[-1]
sldIdLst.remove(new_id)
sldIdLst.insert(19, new_id)

prs.save(PATH)
print("3) uus slaid lisatud positsioonile 20 (peale 'Põhilised järeldusreeglid')")

# ---------- verifikatsioon ----------
prs2 = Presentation(PATH)
print("slaidide arv:", len(prs2.slides))
s20 = prs2.slides[19]
for sh in s20.shapes:
    if sh.has_text_frame and sh.text_frame.text.strip():
        print(" -", sh.text_frame.text.replace("\n", " ¶ ")[:110])
    if sh.has_table:
        for row in sh.table.rows:
            print("   |", " | ".join(c.text for c in row.cells))
EOF_MARKER_NOT_USED = None
