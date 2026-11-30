# -*- coding: utf-8 -*-
"""Parandab De Jure viite autorite jarjekorra KASK-i failides (08.10.2026).

Viga: viidatud kui "Deepkamal Gill, Keerat Guliani, ...".
arXiv 2604.02276 jargi on esimene autor Keerat Guliani, teine Deepkamal Gill.

Numeratsioon EI muutu: viitenimekiri on tahestikuline ja Fuchs [3] < Guliani < Held [5],
seega jaab De Jure endiselt [4]-ks ja tekstisiseseid viitenumbreid ei pea muutma.
Skript kontrollib selle ule ja keeldub, kui jarjekord siiski nihkuks.

Formaatimine: muudetakse ainult neid run'e, mis sisaldavad autorite nimesid; run'ide
arv, esiletoste varv (kollane) ja ulejaanud run'id jaavad puutumata.

Varundus: ..._enne_guliani_paranduse_20261008.docx
"""
import shutil
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
from docx import Document

BASE = Path(r"C:\Users\User\OneDrive\Documents\teadustoo_2024_2025\Hiina konverents")
FILES = ["LLM_Cascade_ACM_revision_white.docx", "LLM_Cascade_ACM_revision_yellow.docx"]

WRONG = "Deepkamal Gill, Keerat Guliani,"
RIGHT = "Keerat Guliani, Deepkamal Gill,"


def fix_paragraph(p):
    """Asendab autorijarjekorra, puudutades ainult vajalikke run'e."""
    joined = "".join(r.text for r in p.runs)
    assert WRONG in joined, "oodatud vigast jarjekorda ei leitud"

    # leia run'id, mis katavad WRONG-i ulatuse
    start = joined.index(WRONG)
    end = start + len(WRONG)
    pos = 0
    touched = []
    for r in p.runs:
        r_start, r_end = pos, pos + len(r.text)
        if r_start < end and r_end > start:
            touched.append((r, r_start, r_end))
        pos = r_end

    if len(touched) == 1:
        r, _, _ = touched[0]
        r.text = r.text.replace(WRONG, RIGHT, 1)
    else:
        # koonda asendatav osa esimesse puudutatud run'i, tuhjenda ulejaanud osad
        first, f_start, _ = touched[0]
        prefix = first.text[: start - f_start]
        last, l_start, _ = touched[-1]
        suffix = last.text[end - l_start :]
        first.text = prefix + RIGHT
        for r, _, _ in touched[1:-1]:
            r.text = ""
        if last is not first:
            last.text = suffix
    return len(touched)


for name in FILES:
    path = BASE / name
    backup = path.with_name(path.stem + "_enne_guliani_paranduse_20261008.docx")
    shutil.copy2(path, backup)

    d = Document(str(path))
    refs = [p for p in d.paragraphs if p.style.name == "Bib_entry"]
    idx = next(i for i, p in enumerate(refs) if WRONG in p.text)

    # Kontroll: tahestikuline koht peab jaama samaks, st naabrid on Fuchs ja Held.
    # Fuchs < Guliani < Held, seega De Jure jaab samasse positsiooni ja tekstisiseseid
    # viitenumbreid ei pea muutma. ACM-i viitestiilis ei ole perekonnanimi masinloetavalt
    # eraldatav, seetoettu kontrollitakse naabreid otse.
    prev_t = refs[idx - 1].text.strip()
    next_t = refs[idx + 1].text.strip()
    assert prev_t.startswith("Norbert E. Fuchs"), f"eelmine viide ootamatu: {prev_t[:60]}"
    assert next_t.startswith("Lena Held"), f"jargmine viide ootamatu: {next_t[:60]}"

    n = fix_paragraph(refs[idx])
    d.save(str(path))

    check = Document(str(path))
    new = [p for p in check.paragraphs if p.style.name == "Bib_entry"][idx].text.strip()
    print(f"{name}")
    print(f"  varundus: {backup.name}")
    print(f"  muudetud run'e: {n}; viide jaab [{idx + 1}]")
    print(f"  tulemus: {new[:95]}")
