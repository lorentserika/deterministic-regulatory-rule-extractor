# -*- coding: utf-8 -*-
"""Lisab Horner jt (2025) viite ET ajakirjamustandi DDL-peatukki (07.10.2026).

Taust: Horner, Mateis, Governatori & Ciabattoni formaliseerivad oigustekste
Defeasible Deontic Logic'usse LLM-ide abil -- see on ptk 6 (DDL-eksport) koige
lahem related work ja mustandis seda ei viidatud. Governatori on kaasautor ka
siinse ekspordi sihtkuju allikal (Governatori, 2024).

Muudatused:
  1) uus positsioneeriv l6ik ptk 6.1 l6ppu (parast 'Punkt 2.4 sonastas...' l6iku)
  2) uus viide References-nimekirja Honnibali ja Kuhni vahele (tahestikuline)

Varundus: ..._enne_horner_viite_20261007.docx
"""
# 08.10.2026: sihtfail muudetud. ET ajakirjamustand (deterministlik_rule_extractor_ajakiri_mustand.docx) on KULMUTATUD ja peab jaama
# muutmata; kogu uhendatud publikatsiooni too kaib failis documentation/ai_and_law_v1.docx.
import shutil
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
from docx import Document

PATH = Path(
    r"C:\Users\User\OneDrive\Documents\teadustoo_2024_2025\text_transformation"
    r"\documentation\ai_and_law_v1.docx"
)
BACKUP = PATH.with_name(
    "ai_and_law_v1_enne_horner_viite_20261007.docx"
)

NEW_PARA = (
    "Sama sihtformalismi poole on hiljuti liigutud ka generatiivse lähenemisega. "
    "Horner jt (2025) teisendavad õigustekste Defeasible Deontic Logic'usse suurte "
    "keelemudelite abil: dokument jaotatakse väiksemateks üksusteks, neist eraldatakse "
    "normireeglid ja tulemuse loogilist kooskõla kontrollitakse, kusjuures kaheetapiline "
    "toru sisaldab eraldi täpsustussammu. Austraalia telekommunikatsioonieeskirjade peal "
    "saadi juhendatud mudelitega formalisatsioonid, mis olid võrreldavad õigusekspertide "
    "koostatutega. Samasse töörühma kuulub ka siinse ekspordi sihtkuju ehk DDL-i "
    "ASP-realisatsiooni autor (Governatori, 2024). Erinevus käesolevast lahendusest ei ole "
    "seega sihtformalismis, vaid selles, kuidas formaalne reegel tekib. Horner jt "
    "lähenemises moodustab formalisatsiooni keelemudel, mille väljundit kontrollitakse "
    "tagantjärele; siinses ahelas ei osale reegli sisu moodustamisel generatiivset mudelit "
    "ning iga formaalne aatom on deterministliku identifikaatori kaudu seotud konkreetse "
    "lähtelause tekstivahemikuga. Vastavalt erinevad ka esitatavad tulemused: Horner jt "
    "raporteerivad formalisatsiooni kvaliteedi võrdluse ekspertide koostatud "
    "formalisatsioonidega piiritletud domeenikorpusel, käesolev töö aga ekspordi katvuse ja "
    "korratavuse heterogeensel veebikorpusel, jättes sisulise täpsuse võrdluse sõltumatu "
    "eksperdihinnanguga edaspidiseks (ptk 7.2)."
)

NEW_REF = (
    "Horner, E., Mateis, C., Governatori, G., & Ciabattoni, A. (2025). Toward robust legal "
    "text formalization into Defeasible Deontic Logic using LLMs. arXiv:2506.08899. "
    "https://doi.org/10.48550/arXiv.2506.08899"
)

# Idempotentsuse vaerav: skript on juba rakendatud faili ai_and_law_v1.docx.
# Ilma selle kontrollita tekitaks teine jooks duplikaadi.
_probe = Document(str(PATH))
assert not any('Horner' in p.text for p in _probe.paragraphs), "Horneri l6ik on juba olemas"
del _probe

shutil.copy2(PATH, BACKUP)
print(f"Varundus: {BACKUP.name}")

d = Document(str(PATH))
P = d.paragraphs

# --- 1) positsioneeriv l6ik ptk 6.1-sse ---
anchor = next(
    p for p in P if p.text.strip().startswith("Reeglitüüp määrab, millisesse DDL-predikaati")
)
prev = P[P.index(anchor) - 1]
assert prev.text.strip().startswith("Punkt 2.4 sõnastas eesmärgi"), prev.text[:80]

new_p = anchor.insert_paragraph_before(style=prev.style)
new_p.add_run(NEW_PARA)
print("1) Horneri l6ik lisatud ptk 6.1 l6ppu (enne 'Reeglitüüp määrab...')")

# --- 2) viide tahestikulisse kohta: Honnibal < Horner < Kuhn ---
P = d.paragraphs
kuhn = next(p for p in P if p.text.strip().startswith("Kuhn, T. (2014)"))
honnibal = P[P.index(kuhn) - 1]
assert honnibal.text.strip().startswith("Honnibal, M."), honnibal.text[:60]

ref_p = kuhn.insert_paragraph_before(style=honnibal.style)
ref_p.add_run(NEW_REF)
print("2) Viide lisatud Honnibali ja Kuhni vahele, stiil:", honnibal.style.name)

d.save(str(PATH))
print(f"Salvestatud: {PATH.name}")
