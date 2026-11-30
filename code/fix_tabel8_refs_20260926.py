# -*- coding: utf-8 -*-
"""Tabel 8 korda peale kasutaja kärpeid (26.09.2026):
- [127] 'vt Tabel 9' -> 'vt Tabel 8' (Tabel 9/10 on kustutatud)
- [126] 'kolmikühisosast 74%' -> 70% (det-lipu osakaal 61/87; 74% on inimese kinnitusmaar, teine suurus)
- [124] trükivead: anlüüsiga -> analüüsiga; kontrollitudja -> kontrollitud ja
- [127] trükivead: kontrollandis -> kontroll andis; 'kolme LLM hindajate' -> 'kolmiklippude'
- [125] pealdis: markus, et 3 viimast veergu on det-liputa ridade inimese otsus
- 'kinnitatud viga' tulp JAAB (ridade summad; 11 det- viga peidiksin vale arusaama 'det- = korras')"""
from docx import Document
from docx.enum.text import WD_COLOR_INDEX

PATH = r"C:\Users\User\OneDrive\Documents\teadustoo_2024_2025\Hiina konverents\LLM_Cascade_ACM_deterministlik_lisa.docx"
TURQ = WD_COLOR_INDEX.TURQUOISE

d = Document(PATH)


def rewrite(p, text):
    p.clear()
    p.add_run(text).font.highlight_color = TURQ


# [124]
p124 = next(p for p in d.paragraphs if p.text.startswith("Hindajate eriarvamuste lahendamiseks"))
rewrite(p124,
    "Hindajate eriarvamuste lahendamiseks ja hinnangute ankurdamiseks märgendati sama 1 809 "
    "reegli valim ka deterministliku seosekontrolliga, mis hindab iga reegli tingimuse ja "
    "tegevuse seost lähtesegmendiga (NLI- ja leksikaalne tõendus; promptivaba ja korratav). "
    "Tabel 8 näitab hindajate lippude ühisosi ja nende seost deterministliku analüüsiga, mis "
    "on kontrollitud ja täiendatud inimese poolt.")

# [125] pealdis
cap = next(p for p in d.paragraphs if p.text.startswith("Table 8: Hindajate"))
rewrite(cap,
    "Table 8: Hindajate hallucinated_content-lippude ühisosad ja seos deterministliku "
    "lipuga; kolm viimast veergu on det-liputa ridade inimese otsus (kokku 202)")

# [126]
p126 = next(p for p in d.paragraphs if p.text.startswith("Ühisosad paljastavad"))
rewrite(p126,
    "Ühisosad paljastavad selge mustri: mida rohkem hindajaid sama reegli lipustab, seda "
    "tõenäolisemalt lipustab seda ka deterministlik kontroll (kolmikühisosast 70%) — "
    "hindajate signaalid ei ole juhuslikud, vaid koonduvad ühisele veatuumale. Samas ei ole "
    "hindajad üksteise alamhulgad: Grok katab küll 71% Sonneti ja 79% GLM-i lippudest, kuid "
    "Groki 366 lipust on 200 ainult tema omad, sest ta tõlgendab hallutsiooni kõige laiemalt "
    "(ulatuse, modaliteedi ja mitte-normatiivsuse kaebused), Sonnet ja GLM on kitsamad.")

# [127]
p127 = next(p for p in d.paragraphs if p.text.startswith("Kokku kinnitas inimene"))
rewrite(p127,
    "Kokku kinnitas inimene koos deterministliku analüsaatori seosekontrolliga 87 "
    "kolmiklippu saanud reeglist 64 (74%), 2 jäid ebaselgeks ja 21 osutusid valehäireks. "
    "Deterministliku liputa kolmiklippude valehäired olid valdavalt kärpimisartefaktid: "
    "tõend oli täistekstis olemas, kuid jäi väljapoole hindamisisendisse mahtunud 32 000 "
    "tähemärki, nii et nii hindajad kui ka inimese esmavaade jäid tõendist ilma; täisteksti "
    "kontroll andis lõpliku verdikti. Üksiku hindaja lipp on seevastu enamasti valehäire: "
    "kinnitatud vea osakaal on Grokil 6%, GLM-il 12% ja Sonnetil 15% (hulgad kattuvad "
    "osaliselt, vt Tabel 8). Kinnitatud vead olid kas faktimoonutused (vale kuupäev, arv "
    "või ulatus muidu sõnaselges kontekstis) või väljamõeldud aktiveerimistingimused, mis "
    "muutsid tingimusteta kohustuse tingimuslikuks — mõlemad osutavad järgmiste "
    "parandustena faktide- ja tingimuseankruse kontrolli vajadusele. Inimese otsused on "
    "koos tõenditega salvestatud ja reprodutseeritavad; need ei tõesta reeglite absoluutset "
    "täpsust, vaid kalibreerivad hindajate signaali inimstandardi vastu.")

d.save(PATH)
print("Salvestatud.")

# kontroll
d2 = Document(PATH)
import re
refs = set()
for p in d2.paragraphs:
    refs.update(re.findall(r"Tabel ?\d+", p.text))
    refs.update(re.findall(r"Table \d+", p.text))
print("viited tekstis:", sorted(refs))
caps = [p.text[:80] for p in d2.paragraphs if p.text.strip().startswith("Table")]
print("pealdised:")
for c in caps: print("  ", c)
