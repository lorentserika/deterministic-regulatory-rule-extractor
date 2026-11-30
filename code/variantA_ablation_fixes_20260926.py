# -*- coding: utf-8 -*-
"""Variant A: kolm väikest täpsustust (26.09.2026) — vastus retsensendi ablatsiooni-nõudele
ilma üleväiteta (iga etapp parandab eelmist on 5 lõiguga vastuolus).
1. [130] Limitations: lause, milline etapitõend ON olemas (käitumislik, mitte põhjuslik)
2. [12] sissejuhatus: täpsustus — inimese kohtulahendus SELLES ülesandes (lipustatud juhtumid),
   täisjooksud endiselt kalibreerimata
3. [99] Tabel 7: viide, et hindajate lippude kohtulahendus on Tabelis 8
Stiil: lõigud on tavalised (mitte türkiis), muudatused samuti märgistamata."""
from docx import Document

PATH = r"C:\Users\User\OneDrive\Documents\teadustoo_2024_2025\Hiina konverents\LLM_Cascade_ACM_deterministlik_lisa.docx"

d = Document(PATH)

# 1. Limitations: etapitõend
p_lim = next(p for p in d.paragraphs
             if p.text.strip().startswith("The analysis primarily evaluates"))
assert "were not ablated" in p_lim.text
p_lim.clear()
p_lim.add_run(
    "The analysis primarily evaluates the quality of delivered rules; the contributions of "
    "individual generation stages (Pass A, Pass B, repair) were not ablated, so improvements "
    "cannot be attributed to a single cascade component. Per-stage evidence is behavioral "
    "rather than causal: the pre-filter rejected 3,972 candidates with explicit hard reasons, "
    "and the deterministic gates close specific machine-checkable error classes.")

# 2. [12]: inimese kohtulahendus selles ülesandes
p12 = next(p for p in d.paragraphs
           if "only an earlier single-judge run" in p.text)
old = ("of these, only an earlier single-judge run on a different task has been compared "
       "with human annotation")
assert old in p12.text, p12.text[-300:]
t_new = p12.text.replace(
    old,
    "of these, an earlier single-judge run on a different task was compared with human "
    "annotation; in the present task, a human adjudicated the judges' consensus flags and "
    "all flags lacking deterministic support (Table 8), while full judge runs remain "
    "uncalibrated")
p12.clear()
p12.add_run(t_new)

# 3. [99]: viide Tabelile 8
p99 = next(p for p in d.paragraphs
           if p.text.strip().startswith("Table 7 presents characteristic residual errors"))
assert "not independently adjudicated" in p99.text
t99 = p99.text.replace(
    "they were not independently adjudicated by a human annotator.",
    "they were not independently adjudicated by a human annotator; human adjudication of "
    "the auditors' flags is reported separately (Table 8).")
p99.clear()
p99.add_run(t99)

d.save(PATH)
print("Salvestatud.")

# kontroll
d2 = Document(PATH)
for start in ["The analysis primarily evaluates", "The contribution is both empirical",
              "Table 7 presents characteristic"]:
    p = next(p for p in d2.paragraphs if p.text.strip().startswith(start))
    print("---", p.text[:250], "...")
