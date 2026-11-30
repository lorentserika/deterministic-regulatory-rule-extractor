from copy import deepcopy
from pathlib import Path
from docx import Document
from docx.enum.text import WD_COLOR_INDEX

TARGET = Path(r'C:\Users\User\OneDrive\Documents\teadustoo_2024_2025\Hiina konverents\LLM_Cascade_ACM_deterministlik_lisa.docx')
HEADING = 'Deterministlik ekstraktor kaskaadi katvuse hindamisel'
TEXTS = [
    'Reeglite eraldamise tõhustamiseks arendatakse paralleelselt deterministlikku ekstraktorit, mis täiendab kaskaadi hindamist lähtetekstist tuletatud kontrollitavate leidudega. Kuigi meetod on veel arendusfaasis, võimaldab see uurida ka selliseid reeglikandidaate, mis LLM-kaskaadi väljundisse ei jõudnud. Seega laiendab see hindamist väljastatud reeglite kvaliteedilt võimalike väljajätete tuvastamisele.',
    'Ekstraktori väärtus seisneb eelkõige otsuse jälgitavuses: reeglikandidaadi tuvastamise saab siduda konkreetse lähtelause ning leksikaalsete ja süntaktiliste tunnustega. Sisseehitatud analüsaator kontrollib normikandja, tegevuse ja tingimuse eristamist ning deontilise jõu, eituse, arvude ja kvantorite säilimist. Samuti hindab see koordineeritud tegevuste, erandite, prioriteediviidete ja ELSE-haru vastavust lähtetekstile. Need kontrollid annavad korratava aluse kandidaatide hindamiseks ja vigade lokaliseerimiseks. Otsuse korratavus ei taga siiski reegli sisulist õigsust; ebapiisava või vastuolulise tõendiga juhud vajavad täiendavat läbivaatust.',
    'LLM-andmestiku ja deterministliku ekstraktori väljundi esialgses võrdluses tuvastati 167 võimalikku reeglikandidaati, millele LLM-kaskaadi väljundis vastet ei leitud. Seda tulemust käsitletakse võimalike väljajätete loendina, mille kinnitamiseks tuleb kontrollida lähteüksuste vastendust, eemaldada kordused ning hinnata iga kandidaadi reeglilist sisu. Võrdlus osutab deterministliku ekstraktori potentsiaalile suunata käsitsi kontrolli kaskaadi võimalikele katvuslünkadele; kogu korpuse reeglite leidmise täielikkust see esialgne tulemus veel ei mõõda.',
]

doc = Document(TARGET)
old_prefixes = ('8.6. Deterministlik ekstraktor', 'Et muuta reeglite ekstraktsiooni',
                'Kui deterministlik ekstraktor väidab', 'Kogu LLM-andmestiku ja reeglistiku')
removed = [p for p in doc.paragraphs if p.text.startswith(old_prefixes)]
assert len(removed) == 4, 'Expected exactly the previous four inserted paragraphs'
for p in removed:
    p._p.getparent().remove(p._p)
heading_template = next(p for p in doc.paragraphs if p.text == 'How accurate must a decision-support rule base be?')
first_template = next(p for p in doc.paragraphs if p.text.startswith('Reliability is not a single percentage.'))
body_template = next(p for p in doc.paragraphs if p.text.startswith('The current results support using'))
boundary = next(p for p in doc.paragraphs if p.text == 'Limitations and Threats to Validity')
for template, text in [(heading_template, HEADING), (first_template, TEXTS[0]),
                       (body_template, TEXTS[1]), (body_template, TEXTS[2])]:
    p = boundary.insert_paragraph_before()
    if template._p.pPr is not None:
        p._p.insert(0, deepcopy(template._p.pPr))
    run = p.add_run(text)
    if template.runs and template.runs[0]._r.rPr is not None:
        run._r.insert(0, deepcopy(template.runs[0]._r.rPr))
    run.font.highlight_color = WD_COLOR_INDEX.YELLOW
doc.save(TARGET)
check = Document(TARGET)
index = next(i for i,p in enumerate(check.paragraphs) if p.text == HEADING)
assert check.paragraphs[index-1].text.startswith('Autonomous decision support:')
assert check.paragraphs[index+4].text == 'Limitations and Threats to Validity'
assert [p.style.name for p in check.paragraphs[index:index+4]] == ['Head2','PostHeadPara','Para','Para']
assert all(r.font.highlight_color == WD_COLOR_INDEX.YELLOW for p in check.paragraphs[index:index+4] for r in p.runs)
print('Verified placement, inherited fonts/styles and yellow highlighting; words:', len(' '.join(TEXTS).split()))
