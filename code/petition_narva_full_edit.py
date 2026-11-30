from pathlib import Path
from copy import deepcopy
from docx import Document

source = Path(r'C:\Users\User\Downloads\Petitsioon_Eesti_Venemaa_piiri_sulgemise_vastu.docx')
out = Path('documentation/petitsioon_narva_20261116')
doc = Document(source)
original = list(doc.paragraphs)
edits = {
0: 'Petitsioon Narva piiripunkti avatuna säilitamise eest',
2: 'Palume säilitada vähemalt Narva piiripunktis kontrollitud piiriületuse võimalus ka teiste Eesti–Venemaa maanteepiiripunktide sulgemise korral. Julgeolekumeetmed peavad olema põhjendatud ja proportsionaalsed ning arvestama Eesti elanike põhiõigustega.',
3: 'Meie, allakirjutanud, pöördume Vabariigi Valitsuse poole seoses kõigi Eesti–Venemaa maanteepiiripunktide – Narva, Koidula ja Luhamaa – sulgemise ettevalmistamisega alates 2026. aasta detsembri algusest. [1, 2] Palume täieliku sulgemise asemel jätta avatuks vähemalt Narva piiripunkt, kus piiriületus saaks jätkuda range kontrolli all.',
4: 'Mõistame Eesti riigi kohustust kaitsta oma julgeolekut, iseseisvust ja elanikke. Mõistame hukka Venemaa agressioonisõja Ukraina vastu, Eesti-vastased sabotaažiaktid ja muu vaenuliku tegevuse. Riigil peab olema võimalus julgeolekuohtudele kiiresti ja otsustavalt reageerida.',
5: 'Riigi julgeoleku kaitsmine ja inimeste põhiõiguste austamine peavad käima käsikäes. Piirangud peavad olema tõhusad, vajalikud ja proportsionaalsed. Venemaa riigivõimu tegevuse tagajärjed ei tohiks langeda ebaproportsionaalselt Eesti elanikele ja nende perekondadele.',
6: '1. Perekonnaelu kaitse peab ulatuma üle riigipiiri',
7: 'Eestis elab palju inimesi, kelle vanemad, lapsed, abikaasad ja teised lähedased elavad Venemaal. Nende jaoks tähendab piiriületus sageli võimalust hoida perekondlikke suhteid, hoolitseda eakate vanemate eest, külastada raskelt haigeid lähedasi või olla pereliikmete kõrval nende elu kõige raskematel hetkedel.',
8: 'Eriti haavatavad on eakad ja raskelt haiged inimesed, kes ei saa ise reisida. Eestis elava lähedase külaskäik võib neile tähendada hädavajalikku abi, hoolitsust ja inimlikku tuge.',
9: 'Kõigi piiripunktide sulgemine muudaks sellised kohtumised keeruliseks, kulukaks või mõnel juhul võimatuks. Teiste riikide kaudu reisimine nõuab rohkem aega ja raha, mida kõigil peredel ei ole.',
10: 'Võimalus olla sureva vanema kõrval, hoolitseda haige pereliikme eest või hoida sidet oma lastega ei tohiks sõltuda üksnes sellest, kummal pool riigipiiri lähedased elavad.',
11: 'Perekonnaelu kaitse on nii moraalne põhimõte kui ka õiguslikult tunnustatud väärtus:',
13: 'Euroopa Liidu põhiõiguste harta artikkel 7 kaitseb era- ja perekonnaelu; harta kohaldamisala määrab artikkel 51 ning õiguste piiramise tingimused artikkel 52. [6]',
15: 'Põhiseaduse § 27 sätestab perekonna kaitse ning perekonna kohustuse hoolitseda oma abivajavate liikmete eest. [4]',
16: 'Need õigused ei ole absoluutsed ning julgeoleku kaitsmine võib õigustada nende piiramist. Piirangute vajalikkust ja proportsionaalsust hinnates tuleb aga arvestada inimeste tegeliku olukorra ja perekondlike kohustustega.',
17: 'Riik ei tohiks nõuda inimestelt abivajavate pereliikmete eest hoolitsemist, muutmata samal ajal selle kohustuse täitmist praktiliselt võimalikuks. Vähemalt Narva piiripunkti avatuna hoidmine aitaks säilitada selleks vajaliku ühenduse.',
18: '2. Täielik sulgemine peab olema viimane abinõu',
19: 'Põhiseaduse § 11 järgi peavad õiguste ja vabaduste piirangud olema demokraatlikus ühiskonnas vajalikud ega tohi moonutada nende olemust. [4]',
20: 'Riigipiiri seaduse § 17 annab valitsusele õiguse riigi julgeoleku huvides piiriületust ajutiselt piirata või peatada. See volitus ei vabasta kohustusest hinnata konkreetse piirangu proportsionaalsust. [7]',
21: 'Seetõttu tuleb hinnata nii täieliku piirisulgemise tõhusust kui ka võimalust maandada ohtu, jättes vähemalt Narva piiripunkti kontrollitud piiriületuseks avatuks.',
22: 'Ajutine sulgemine võib olla põhjendatud näiteks vahetu sõjalise ohu, ulatusliku vägivaldse piiriületuse või usaldusväärse luureinfo korral, mis osutab piiripunktide kaudu kavandatavale terrori- või sabotaažirünnakule, kui vähem piiravatest meetmetest ohu maandamiseks ei piisa.',
23: 'Iga Venemaa vaenulik tegu ei tähenda siiski automaatselt, et kõigi maanteepiiripunktide sulgemine oleks kõige tõhusam vastus.',
24: '14. novembri 2026 sabotaažikatse nõuab riigilt otsustavat reageerimist. Ühtlasi tuleb selgitada, kuidas aitab kõigi piiripunktide, sealhulgas Narva sulgemine sellist ohtu vähendada. [1, 2]',
25: 'Eesti julgeolekuasutuste suutlikkus kahtlustatavaid tuvastada ja kinni pidada näitab sihitud julgeolekumeetmete tähtsust. See ei välista täiendavaid ohte, kuid annab põhjust hinnata põhjalikult ka kontrolli tugevdamise võimalusi. [1, 2]',
26: 'Palume kaaluda Narvas tugevdatud piiri- ja tollikontrolli, individuaalseid julgeolekukontrolle, täiendavaid sissesõidupiiranguid ning piiratud mahus piiriületuse säilitamist. Vajaduse korral saab hinnata eelregistreerimise ja täiendava personali kasutamist.',
27: 'Kui nende meetmetega saab julgeolekuohtu piisavalt vähendada, tuleb neid eelistada Narva piiripunkti täielikule sulgemisele.',
28: '3. Muutunud seisukoht vajab selget põhjendust',
29: 'Veel 13. augustil 2026 selgitas siseminister Igor Taro, et Eesti–Venemaa piiri täielik sulgemine eeldab tõsisemat vajadust, mida kinnitab ohuhinnang. Sel ajal sellist hinnangut ei olnud. [3]',
30: 'Mõistame, et julgeolekuolukord võib kiiresti muutuda ja novembrikuine sabotaažikatse nõuab uut hinnangut.',
31: 'Avalikkusele tuleb siiski selgitada, millised asjaolud muudavad senised piirangud ebapiisavaks ning miks ei oleks võimalik jätta vähemalt Narva piiripunkti avatuks.',
32: 'Selleks ei ole vaja avaldada salastatud teavet. Küll aga tuleb selgitada otsuse peamisi põhjuseid, eeldatavat julgeolekukasu ja seda, miks vähem piiravatest meetmetest ei piisa.',
33: 'Samuti tuleb eristada konkreetse julgeolekuohu vähendamist ja Venemaa riigivõimule poliitilise sõnumi saatmist.',
34: 'Poliitiline sõnum agressorriigile võib olla vajalik, kuid selle mõju ei tohiks saavutada Eesti elanike perekonnaelu ja toimetuleku ebaproportsionaalse kahjustamise hinnaga.',
35: 'Otsuse mõju tuleb hinnata ka nende inimeste seisukohast, kes ei ole Venemaa riigivõimu tegudega seotud, kuid kelle igapäevaelu piirang otseselt muudab.',
36: '4. Piiriületuse vajadus on ulatuslik ja Narva ühendus oluline',
37: 'Siseministeeriumi andmetel toimus 2026. aasta esimesel poolaastal Narva, Koidula ja Luhamaa maanteepiiripunktides kokku ligikaudu 444 000 inimeste ning 35 000 sõidukite piiriületust. [3]',
38: 'Need on kolme piiripunkti koondandmed, mitte Narva statistika ega eri inimeste arv. Siiski näitavad need, et piiriületus puudutab paljude inimeste elukorraldust.',
39: 'Kõigi piiripunktide sulgemine mõjutaks perekondlike kohustuste täitmist ning transpordi- ja teenindustegevust. Vähemalt Narva kaudu ühenduse säilitamine jätaks alles ühe kontrollitud maismaatee.',
40: 'Pikkade ja kulukate ümberistumistega reiside võimalus ei ole kõigile kättesaadav. Alternatiivne marsruut peab olema inimesele kasutatav ka tema sissetulekut, tervist ja hoolduskohustusi arvestades.',
41: 'Oluline on ka Eesti elanike turvaline tagasipöördumine koju. Põhiseaduse § 35 kaitseb õigust Eestist lahkuda seaduses lubatud piirangutega ning § 36 keelab takistada Eesti kodanikul Eestisse asumist. [4] Narva kaudu ühenduse säilitamine aitaks tagada tegeliku tagasipöördumisvõimaluse. Eestis elavate teiste inimeste puhul tuleb lähtuda nende Eestisse sisenemise õigusest.',
42: '5. Narva ja Ida-Virumaa vajavad kindlustunnet',
44: '2026. aasta novembris avalikustatud Eesti Energia ettevõtete koondamisplaanid puudutavad ligikaudu 300 töökohta ning suurendavad piirkonna majanduslikku survet. Töökohtade kadumine vähendab ka kohalikku ostujõudu, teenindussektori tulusid ja omavalitsuste maksutulu ning võib soodustada elanike lahkumist. [8]',
45: 'Narva piiripunkti sulgemine võib neid raskusi süvendada, mõjutades piiriületusega seotud teenuseid, transporti, kaubandust ja teisi kohalikke ettevõtteid.',
46: 'Narva olukorda tuleb hinnata tervikuna, arvestades nii juba toimunud kui ka kavandatavate muutuste koosmõju. Ühe otsuse tagajärgi ei saa lahutada piirkonna ülejäänud arengust.',
48: 'Palume hinnata Narva piiripunkti sulgemise sotsiaalset ja majanduslikku mõju ning kavandada vajaduse korral meetmed kahju leevendamiseks.',
49: '6. Ranged kontrollimeetmed võimaldavad arvestada ka inimlike vajadustega',
50: 'Eesti on kehtestanud Venemaa kodanike sisenemisele ulatuslikud piirangud. Vabariigi Valitsuse 8. septembri 2022. aasta korraldus nr 247 koos hilisemate muudatustega näeb siiski ette erandeid muu hulgas teatud perekondlike sidemete korral. [9]',
51: 'Seega on Eesti pidanud võimalikuks arvestada ka tõsiste julgeolekuriskide korral perekondlikult põhjendatud piiriületusega.',
52: 'Sama põhimõtet palume järgida Narva piiripunkti tuleviku üle otsustamisel. Sissesõidupiirangute erandid ei taga iseenesest suletud piiripunkti läbimise võimalust; selleks on vaja ka toimivat piiriületuskorraldust.',
53: 'Kui tavapärast piiriületust peetakse vajalikuks peatada, palume säilitada Narvas vähemalt võimalus ületada piiri mõjuval humanitaarsel või perekondlikul põhjusel, niivõrd kui julgeolekuolukord seda võimaldab.',
54: 'Sellised põhjused on näiteks raskelt haige või sureva lähedase külastamine, vältimatu hooldusvajadus, alaealiste laste ja vanemate taasühinemine ning muud erakorralised perekondlikud olukorrad.',
55: 'Erandeid saab kohaldada range kontrolli all: kasutada eelregistreerimist, taustakontrolli, dokumenteeritud põhjendusi ja muid vajalikke julgeolekumeetmeid.',
56: 'Erandite taotlemise kord peab olema selge ja praktiliselt kasutatav. Kiireloomulistes olukordades tuleb otsustada viivitamata, sest hilinenud luba võib muuta abi osutamise või lähedasega kohtumise võimatuks.',
58: 'Eesti tugevus seisneb kaitsevõime kõrval õigusriigi põhimõtete järgimises, ühiskondlikus sidususes ja inimeste usalduses oma riigi vastu.',
59: 'Eri rahvusest ja erineva kodakondsusega Eesti elanikke ühendab soov elada turvalises ja demokraatlikus õigusriigis.',
62: 'Põhjendamatult ulatuslikud piirangud võivad süvendada võõrandumist ja ebakindlust ning kahjustada usaldust riigi vastu. Narva elanike murede kuulamine ja nende vajadustega arvestamine aitavad hoida ühtekuuluvust, mida Eesti vajab ka julgeoleku tagamiseks.',
66: 'Säilitada vähemalt Narva piiripunktis rangelt kontrollitud piiriületus ka juhul, kui Koidula ja Luhamaa piiripunkt suletakse. Hinnata selleks tugevdatud isiku-, julgeoleku- ja tollikontrolli ning täiendavate ressursside kasutamise võimalusi.',
67: 'Loobuda Narva piiripunkti täielikust sulgemisest, kui selle vältimatut vajadust ei kinnita konkreetne ohuhinnang või kui julgeolekut saab piisavalt tagada vähem piiravate meetmetega.',
68: 'Tagada toimiv humanitaarsete ja perekondlike erandite kord, eelkõige raskelt haigete ja eakate lähedaste külastamiseks, vältimatu hoolduse korraldamiseks ning laste ja vanemate taasühinemiseks. Kui tavapärane piiriületus peatatakse, säilitada julgeolekuolukorra võimaldatud ulatuses nende juhtumite jaoks piiriületus Narvas.',
69: 'Avalikustada julgeolekut kahjustamata Narva piiripunkti puudutavate piirangute vajalikkuse ja proportsionaalsuse põhjendused, sealhulgas hinnang vähem piiravate alternatiivide piisavusele.',
70: 'Hinnata piirisulgemise majanduslikku, sotsiaalset ja demograafilist mõju, pöörates erilist tähelepanu Narvale ja Ida-Virumaale, ning kavandada vajalikud leevendusmeetmed.',
71: 'Tagada Eesti kodanikele ning Eestis elavatele ja siia sisenemise õigust omavatele inimestele selge ja praktiliselt toimiv koju tagasipöördumise võimalus.',
72: 'Kehtestada piirangutele kindel ülevaatamise kord ja selged lõpetamise tingimused ning hoida nende kestus võimalikult lühike, lähtudes ohu püsimisest.',
73: 'Kaasata otsuste tegemisse ja nende mõju hindamisse Narva linna, teiste piirialade omavalitsuste, ettevõtjate, õigusekspertide ning puudutatud kogukondade esindajad.',
75: 'Peame Eesti julgeoleku tagamist esmatähtsaks ning toetame riigi õigust ja kohustust kaitsta inimesi Venemaa vaenuliku tegevuse eest.',
76: 'Julgeolekumeetmete tõhusust tuleb hinnata nende tegeliku mõju, mitte üksnes poliitilise sõnumi tugevuse põhjal.',
77: 'Kõigi piiripunktide sulgemine puudutab paljude inimeste perekonnaelu, liikumisvõimalusi, toimetulekut ja usaldust riigi vastu. Vähemalt Narva piiripunkti säilitamine jätaks võimaluse neid vajadusi range kontrolli all arvestada.',
78: 'Palume valitsusel kaaluda neid tagajärgi ja vähem piiravaid lahendusi ning säilitada Narvas turvaline, kontrollitud ühendus. See on meie petitsiooni keskne nõudmine.',
94: 'Perekonnaelu ja liikumisvabaduse kaitse ei anna absoluutset õigust ületada Eesti–Venemaa piiri konkreetses piiripunktis. Petitsioon taotleb vähemalt Narva piiripunkti avatuna säilitamist, lähtudes piirangute proportsionaalsusest, vähem piiravate meetmete kaalumisest ning toimivate humanitaarsete ja perekondlike erandite vajadusest.'
}
for i, text in edits.items():
    para = original[i]
    rpr = deepcopy(para.runs[0]._r.rPr) if para.runs and para.runs[0]._r.rPr is not None else None
    para.clear()
    run = para.add_run(text)
    if rpr is not None:
        run._r.insert(0, rpr)

# Add the user's additional argument without an unverified nationwide ranking.
para = original[8].insert_paragraph_before('Narva avatuna säilitamise kasuks räägivad ka linna elanike perekondlikud sidemed Venemaal. Narvas elavate inimeste jaoks, kelle lähedased on teisel pool piiri, on kohalik piiripunkt vahetu ühendus oma perega. Selle sulgemisel kaoks võimalus kohtuda lähedastega kodulinna kaudu ning asemele tuleks pikk ja kulukas ringtee. Seetõttu tuleb just Narva puhul eraldi kaaluda sulgemise mõju perekonnaelule.')
para.style = original[7].style
para._p.get_or_add_pPr()
if original[7]._p.pPr is not None:
    para._p.replace(para._p.pPr, deepcopy(original[7]._p.pPr))

doc.core_properties.title = edits[0]
dest = out / 'Petitsioon_Narva_piiripunkt_pohjalik_toimetatud.docx'
doc.save(dest)
print(str(dest.resolve()))
print('Original paragraphs:', len(original), 'Edited paragraphs:', len(doc.paragraphs))
print('Original words:', sum(len(p.text.split()) for p in Document(source).paragraphs))
print('Edited words:', sum(len(p.text.split()) for p in doc.paragraphs))
assert all(doc.paragraphs[i+1].text == original[i].text for i in range(84,93))
from zipfile import ZipFile
with ZipFile(source) as a, ZipFile(dest) as b:
    assert a.read('word/_rels/document.xml.rels') == b.read('word/_rels/document.xml.rels')
print('All nine source entries and hyperlink relationships preserved.')
