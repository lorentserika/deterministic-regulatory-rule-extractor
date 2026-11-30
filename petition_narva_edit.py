from pathlib import Path
from docx import Document
from docx.shared import Cm, Pt, RGBColor
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.opc.constants import RELATIONSHIP_TYPE as RT

out = Path('documentation/petitsioon_narva_20261116')
out.mkdir(parents=True, exist_ok=True)
d = Document()
s = d.sections[0]
s.page_height, s.page_width = Cm(29.7), Cm(21)
s.top_margin = s.bottom_margin = Cm(2)
s.left_margin = s.right_margin = Cm(2.2)
normal = d.styles['Normal']
normal.font.name = 'Calibri'
normal.font.size = Pt(11)
normal.paragraph_format.space_after = Pt(6)
normal.paragraph_format.line_spacing = 1.08
for name in ['Title', 'Heading 1']:
    d.styles[name].font.name = 'Calibri'
    d.styles[name].font.color.rgb = RGBColor(0, 0, 0)
d.styles['Title'].font.size = Pt(21)
d.styles['Heading 1'].font.size = Pt(13)
d.styles['Heading 1'].paragraph_format.space_before = Pt(11)
d.styles['Heading 1'].paragraph_format.space_after = Pt(5)

def p(text, bold=False):
    para = d.add_paragraph()
    para.add_run(text).bold = bold
    return para

d.add_heading('Säilitame Narva piiripunktis kontrollitud piiriületuse', 0)
p('Petitsioon Eesti Vabariigi Valitsusele', True)
p('Palume hoida Narva piiripunkt avatuna range kontrolli all ning loobuda selle täielikust sulgemisest, kui julgeolekut saab tagada inimeste õigusi vähem piiravate meetmetega.', True)
p('Siseministeerium teatas 15. novembril 2026 kavatsusest teha valitsusele ettepanek sulgeda detsembri algusest kõik Eesti–Venemaa maanteepiiripunktid. [1] Meie pöördumine keskendub Narvale: palume enne otsustamist eraldi hinnata, kas Narva piiripunktis on võimalik säilitada turvaline ja piiratud piiriületus.')
p('Mõistame hukka Venemaa agressioonisõja Ukraina vastu ja Eesti-vastase vaenuliku tegevuse. Eesti riigil on kohustus kaitsta oma inimesi ning reageerida julgeolekuohtudele otsustavalt. Just seetõttu peab iga piirangu puhul olema selge, kuidas see ohtu vähendab ja miks leebematest abinõudest ei piisa.')

d.add_heading('Narva piiripunkti taga on inimeste igapäevaelu', 1)
p('Narva kaudu piiri ületava inimese jaoks võib teisel pool piiri olla eakas vanem, hooldust vajav lähedane, abikaasa või laps. Selline sõit võib tähendada arsti juurde saatmist, hädavajaliku hoolduse korraldamist või viimast võimalust lähedasega hüvasti jätta. Neid vajadusi ei saa alati edasi lükata ega videokõnega lahendada.')
p('Narva piiripunkti sulgemisel ei pruugi teise piiripunkti või kolmanda riigi kaudu reisimine olla tegelik lahendus. Pikem teekond, lisakulud ja tervisest tulenevad takistused võivad muuta kohtumise võimatuks. Võimalust paberil ei saa pidada piisavaks, kui inimene ei suuda seda kasutada.')
p('Põhiseaduse §-d 26 ja 27 kaitsevad perekonnaelu ning § 11 nõuab, et õiguste piirangud oleksid vajalikud. [2] Need sätted ei anna tingimusteta õigust ületada piiri just Narvas, kuid kohustavad piirangu vajalikkust ja selle mõju kaaluma. Palume otsustamisel arvestada ka sellega, mida sulgemine tähendab inimesele, kelle lähedane vajab abi praegu.')

d.add_heading('Narva sulgemise vajadust tuleb põhjendada eraldi', 1)
p('Venemaa vaenulik tegevus on tõsine oht. Narva piiripunkti täieliku sulgemise otsus vajab siiski selgitust, milliseid riske see vähendab ning miks ei piisa tugevdatud piiri- ja tollikontrollist, individuaalsest riskihindamisest või piiratud piiriületusest.')
p('Palume hinnata võimalust säilitada Narvas eelregistreerimise, põhjaliku kontrolli ja vajaduse korral tõendatud reisi eesmärgi alusel toimiv piiriületus. Selline korraldus eeldab piisavat personali ja ressursse. Selle teostatavust tuleb sisuliselt hinnata enne, kui ainuvõimalikuks lahenduseks peetakse täielikku sulgemist.')
p('Me ei nõua salastatud ohuteabe avaldamist. Küll aga peab avalikkusele olema arusaadav otsuse põhjus, kaalutud alternatiivid ning see, millistel tingimustel saab piiripunkti taas avada. Mida ulatuslikum ja pikaajalisem on piirang, seda kaalukamat põhjendust see vajab.')

d.add_heading('Otsuse mõju Narvale tuleb arvesse võtta', 1)
p('Piiripunkti sulgemise mõju ei piirdu piiri ületajatega. See võib puudutada ka Narva ettevõtteid, teenuseid ja töökohti ning suurendada ebakindlust piirkonnas. Enne otsustamist tuleb hinnata mõju kohalikule elule ja kavandada abinõud võimaliku kahju leevendamiseks. Selleks tuleb kaasata Narva linn, kohalikud ettevõtjad ja elanikud.')
p('Perekondlik side Venemaal elava inimesega ei tähenda toetust Venemaa riigi tegevusele. Eesti elanike usaldust tugevdab see, kui nende muresid kuulatakse ja otsuseid põhjendatakse. Turvalisuse hoidmine hõlmab ka sidet riigi ja nende inimeste vahel, kelle elu piirang kõige vahetumalt puudutab.')

d.add_heading('Palume Vabariigi Valitsusel', 1)
demands = [
('Säilitada Narvas kontrollitud piiriületus.', ' Hoida Narva piiripunkt avatuna, kui julgeolekut on võimalik tagada tugevdatud kontrolli ja sihitud piirangutega. Täielikku sulgemist kasutada üksnes siis, kui vähem piiravad meetmed ei ole piisavad.'),
('Põhjendada Narva puudutavat otsust.', ' Esitada avalikkusele julgeolekut kahjustamata selgitus sulgemise vajaduse, kaalutud alternatiivide ja eeldatava mõju kohta.'),
('Luua selge kord kiireloomulisteks eranditeks.', ' Näha julgeolekuolukorra võimaldatud ulatuses ette piiriületus lähedase raske haiguse või surma, vältimatu hooldusvajaduse, alaealise lapse ja vanema kohtumise ning muude kaalukate perekondlike või humanitaarsete asjaolude korral. Avaldada taotlemise tingimused ja kontakt ning tagada kiireloomuliste juhtumite viivitamatu läbivaatamine.'),
('Tagada tegelik võimalus koju naasta.', ' Korraldada Eesti kodanike tagasipöördumine kooskõlas põhiseaduse §-ga 36 ning anda Eestis elavatele ja siia sisenemise õigust omavatele inimestele selged, praktiliselt kasutatavad juhised. [2]'),
('Piirata sulgemise kestust ja vaadata vajadus regulaarselt üle.', ' Kui Narva piiripunkti sulgemine osutub vältimatuks, määrata otsuse ülevaatamise tähtaeg ja taasavamise tingimused. Piirang peab kestma üksnes seni, kuni selleks on vajadus.'),
('Arvestada Narva elanike ja ettevõtetega.', ' Kaasata Narva linn ja kohalikud osapooled, hinnata sulgemise sotsiaalset ja majanduslikku mõju ning kavandada vajalikud leevendusmeetmed.'),
]
for i, (lead, body) in enumerate(demands, 1):
    para = d.add_paragraph()
    para.add_run(f'{i}. {lead}').bold = True
    para.add_run(body)
    para.paragraph_format.keep_together = True

p('Palume otsust, mis kaitseb Eesti julgeolekut ja arvestab Narva piiripunktist sõltuvate inimeste tegelikke vajadusi. Kui turvaline, kontrollitud piiriületus on võimalik, tuleb see võimalus säilitada.')
p('Turvaline piir ei pea tähendama täielikult suletud piiri.', True)
p('Petitsioonile allakirjutanud Eesti elanikud ja toetajad')
d.add_heading('Allikad', 1)
sources = [
('[1] Siseministeerium, 15.11.2026. „Siseminister Igor Taro: hakkame ette valmistama piiri sulgemist Venemaaga detsembri algusest“.', 'https://www.siseministeerium.ee/uudised/siseminister-igor-taro-hakkame-ette-valmistama-piiri-sulgemist-venemaaga-detsembri-algusest'),
('[2] Eesti Vabariigi põhiseadus, §-d 11, 26, 27 ja 36. Riigi Teataja.', 'https://www.riigiteataja.ee/akt/111042025003')]
for label, url in sources:
    para = d.add_paragraph()
    rel = para.part.relate_to(url, RT.HYPERLINK, is_external=True)
    link = OxmlElement('w:hyperlink'); link.set(qn('r:id'), rel)
    run = OxmlElement('w:r'); props = OxmlElement('w:rPr')
    size = OxmlElement('w:sz'); size.set(qn('w:val'), '18'); props.append(size)
    color = OxmlElement('w:color'); color.set(qn('w:val'), '245782'); props.append(color)
    run.append(props); txt = OxmlElement('w:t'); txt.text = label; run.append(txt); link.append(run); para._p.append(link)
    para.paragraph_format.keep_together = True
footer = s.footer.paragraphs[0]
footer.alignment = 2
field = OxmlElement('w:fldSimple'); field.set(qn('w:instr'), 'PAGE'); footer._p.append(field)
d.core_properties.title = 'Säilitame Narva piiripunktis kontrollitud piiriületuse'
d.core_properties.subject = 'Petitsioon Eesti Vabariigi Valitsusele'
dest = out / 'Petitsioon_Narva_piiripunkt_toimetatud.docx'
d.save(dest)
print(dest.resolve())
print('Words:', sum(len(p.text.split()) for p in d.paragraphs))
