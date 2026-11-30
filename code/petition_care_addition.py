from pathlib import Path
from copy import deepcopy
from docx import Document

src = Path('documentation/petitsioon_narva_20261116/Petitsioon_Narva_piiripunkt_pohjalik_toimetatud.docx')
d = Document(src)
before = [p.text for p in d.paragraphs]
changes = {
'Põhiseaduse § 27 sätestab perekonna kaitse ning perekonna kohustuse hoolitseda oma abivajavate liikmete eest. [4]': 'Põhiseaduse § 27 lõige 5 sätestab: „Perekond on kohustatud hoolitsema oma abivajavate liikmete eest.“ See hõlmab ka abi vajavate vanemate ja haigete pereliikmete eest hoolitsemist. [4]',
'Riik ei tohiks nõuda inimestelt abivajavate pereliikmete eest hoolitsemist, muutmata samal ajal selle kohustuse täitmist praktiliselt võimalikuks. Vähemalt Narva piiripunkti avatuna hoidmine aitaks säilitada selleks vajaliku ühenduse.': 'Eesti põhiseadus paneb perekonnale kohustuse oma abivajavate liikmete eest hoolitseda. Riik ei tohiks samal ajal muuta selle kohustuse täitmist praktiliselt võimatuks. Kui eakas vanem või haige pereliige elab Venemaal, võib tema abistamine nõuda isiklikku kohalolekut: hoolduse korraldamist, arsti juurde saatmist või igapäevast abi. Raha saatmisest ja telefonikõnest ei pruugi piisata. Seetõttu tuleb piiripunktide sulgemisel arvestada ka sellega, kuidas saavad Eestis elavad inimesed täita oma perekondlikku hoolitsuskohustust. Vähemalt Narva piiripunkti avatuna säilitamine aitaks jätta selleks tegeliku võimaluse.'
}
changed=[]
for i,p in enumerate(d.paragraphs):
    if p.text in changes:
        value=changes[p.text]
        fmt=deepcopy(p.runs[0]._r.rPr) if p.runs and p.runs[0]._r.rPr is not None else None
        p.clear()
        r=p.add_run(value)
        if fmt is not None: r._r.insert(0,fmt)
        changed.append(i)
assert len(changed)==2, changed
assert len(before)==len(d.paragraphs)
assert all(a==b.text for i,(a,b) in enumerate(zip(before,d.paragraphs)) if i not in changed)
dst=src.with_name('Petitsioon_Narva_piiripunkt_hoolitsuskohustusega.docx')
d.save(dst)
print(dst.resolve())
print('Exactly two paragraphs updated; all other current text preserved.')
