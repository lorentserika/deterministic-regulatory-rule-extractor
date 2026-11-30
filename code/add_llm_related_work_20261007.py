# -*- coding: utf-8 -*-
"""Lisab ET ajakirjamustandisse uue alajaotuse 2.5 + 3 viidet (07.10.2026).

Viited parast arXiv/ACL Anthology kontrolli:
  * De Jure -- KASK-i viites on AUTORITE JARJEKORD VALE. arXiv 2604.02276 jargi on
    esimene autor Keerat Guliani, mitte Deepkamal Gill -> tahestikuline kirje laheb
    Guliani alla. Sama viga on failis LLM_Cascade_ACM_revision_white.docx ja skriptis
    add_abstention_related_20260928.py.
  * Held & Habernal -- leheküljed 292-303 oiged, aga KASK-is puudub anthology ID / DOI:
    2025.nllp-1.20, DOI 10.18653/v1/2025.nllp-1.20.
  * Ozeki jt -- KASK-i kirje oige (276-294, 2025.blackboxnlp-1.17).

Muudatused:
  1) uus Heading 2 '2.5. Generatiivne ekstraheerimine ja selle mooedetud piirid'
     + 2 l6iku, enne peatukki '3. Reeglite ekstraheerimise pohimote'
  2) sissejuhatuse l6ppu (l6ik 'Selline ulesehitus ei ole uksnes tehniline valik')
     viide uuele alajaotusele -- see vaide oli seni viiteta
  3) 3 viidet tahestikulistesse kohtadesse: Guliani ja Held enne Honnibali, Ozeki enne Palmerit

Varundus: ..._enne_llm_related_20261007.docx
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
    "ai_and_law_v1_enne_llm_related_20261007.docx"
)

HEAD = "2.5. Generatiivne ekstraheerimine ja selle mõõdetud piirid"

PARA1 = (
    "Suuri keelemudeleid rakendatakse regulatiivteksti reegliteks teisendamisel ka otse. "
    "De Jure (Guliani jt, 2026) normaliseerib lähtedokumendi struktureeritud kujule, jagab "
    "selle keelemudeli abil reegliüksusteks, hindab tulemust 19 kriteeriumi alusel ja parandab "
    "madala skooriga ekstraktsioone iteratiivselt; katsed hõlmasid finants-, tervishoiu- ja "
    "tehisintellekti halduse domeeni. Arhitektuuriliselt on see lähenemine käesolevale tööle "
    "lähedane selle poolest, et mõlemad eristavad reegli moodustamist ja selle järelkontrolli. "
    "Erinevus on otsustuskohas: De Jure's hindab ja parandab reeglit keelemudel ise, siin peab "
    "iga vastuvõtuotsus taanduma deterministlikule süntaktilisele, leksikaalsele või "
    "tekstivahemikupõhisele kontrollile."
)

PARA2 = (
    "Kontrollitud hindamised näitavad, miks see vahe loeb. Peeneteralise õigusargumendi "
    "ekstraheerimisel jäävad tänapäeva keelemudelid alla domeenil eeltreenitud enkooderitele "
    "(Held & Habernal, 2025). Normatiivse arutluse võrdlusuuring leiab, et mudelid järgivad "
    "küll kehtivaid järeldusmustreid, kuid koos märkimisväärsete ebakõladega ja inimesele "
    "omaste kallakutega (Ozeki jt, 2025). Mõlemad tulemused puudutavad täpselt neid otsuseid, "
    "millest sõltub normi jõud ja ulatus — seega tähendust, mitte vormistust. Seetõttu ei "
    "käsitleta keelemudelit siin reegli moodustajana, vaid arendusfaasi abivahendina, mille "
    "ettepanek võetakse kasutusele alles siis, kui selle põhjus on väljendatav deterministliku "
    "kontrollina (vt ptk 4.2 ja 6.5)."
)

INTRO_ADD = " Kontrollitud hindamised toetavad seda ettevaatust (ptk 2.5)."

REF_GULIANI = (
    "Guliani, K., Gill, D., Landsman, D., Eshraghi, N., Kumar, K., & Gondara, L. (2026). "
    "De Jure: Iterative LLM self-refinement for structured extraction of regulatory rules. "
    "arXiv:2604.02276. https://doi.org/10.48550/arXiv.2604.02276"
)
REF_HELD = (
    "Held, L., & Habernal, I. (2025). Contemporary LLMs struggle with extracting formal legal "
    "arguments. In Proceedings of the Natural Legal Language Processing Workshop 2025 "
    "(pp. 292–303). Association for Computational Linguistics. "
    "https://doi.org/10.18653/v1/2025.nllp-1.20"
)
REF_OZEKI = (
    "Ozeki, K., Ando, R., Morishita, T., Abe, H., Mineshima, K., & Okada, M. (2025). Normative "
    "reasoning in large language models: A comparative benchmark from logical and modal "
    "perspectives. In Proceedings of the 8th BlackboxNLP Workshop (pp. 276–294). Association "
    "for Computational Linguistics. https://doi.org/10.18653/v1/2025.blackboxnlp-1.17"
)

# Idempotentsuse vaerav: skript on juba rakendatud faili ai_and_law_v1.docx.
# Ilma selle kontrollita tekitaks teine jooks duplikaadi.
_probe = Document(str(PATH))
assert not any('2.5. Generatiivne' in p.text for p in _probe.paragraphs), "alajaotus 2.5 on juba olemas"
del _probe

shutil.copy2(PATH, BACKUP)
print(f"Varundus: {BACKUP.name}")

d = Document(str(PATH))

# --- 1) uus alajaotus 2.5 enne peatukki 3 ---
P = d.paragraphs
h3 = next(p for p in P if p.text.strip().startswith("3. Reeglite ekstraheerimise põhimõte"))
assert h3.style.name.startswith("Heading"), h3.style.name
# Ptk 2.4 l6peb l6iguga 'Lahenduse representatsiooniline panus...' + 2 valemil6iku (oMath).
# Uus 2.5 laheb nende JARELE, vahetult enne peatuki 3 pealkirja, et valem jaaks 2.4 juurde.
i3 = P.index(h3)
tail = [p.text.strip()[:45] for p in P[i3 - 3 : i3]]
assert any(t.startswith("Lahenduse representatsiooniline panus") for t in tail), tail
assert all(not p.text.strip() for p in P[i3 - 2 : i3]), "oodati kahte valemil6iku enne ptk 3"

h = h3.insert_paragraph_before(style="Heading 2")
h.add_run(HEAD)
p1 = h3.insert_paragraph_before(style="First Paragraph")
p1.add_run(PARA1)
p2 = h3.insert_paragraph_before(style="Body Text")
p2.add_run(PARA2)
print("1) Alajaotus 2.5 + 2 l6iku lisatud enne peatukki 3")

# --- 2) sissejuhatuse viiteta vaitele osutus ---
P = d.paragraphs
intro = next(p for p in P if p.text.strip().startswith("Selline ülesehitus ei ole üksnes tehniline valik"))
assert intro.text.strip().endswith("jälgitav kuni algtekstini."), intro.text[-60:]
intro.add_run(INTRO_ADD)
print("2) Sissejuhatuse l6iku lisatud osutus ptk 2.5-le")

# --- 3) viited tahestikulistesse kohtadesse ---
P = d.paragraphs
honnibal = next(p for p in P if p.text.strip().startswith("Honnibal, M."))
style_ref = honnibal.style
for ref in (REF_GULIANI, REF_HELD):          # Governatori < Guliani < Held < Honnibal
    honnibal.insert_paragraph_before(style=style_ref).add_run(ref)

palmer = next(p for p in d.paragraphs if p.text.strip().startswith("Palmer, F. R."))
palmer.insert_paragraph_before(style=style_ref).add_run(REF_OZEKI)   # OASIS < Ozeki < Palmer
print("3) 3 viidet lisatud, stiil:", style_ref.name)

d.save(str(PATH))
print(f"Salvestatud: {PATH.name}")
