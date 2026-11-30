from pathlib import Path
from docx import Document
from docx.shared import Cm, Pt, RGBColor

src=Path('Vastus_tudengile_Cantor_ja_andmestruktuurid.docx')
dest=src.with_name(src.stem+'_toimetatud.docx')
d=Document()
s=d.sections[0]
s.page_width,s.page_height=Cm(21),Cm(29.7)
s.top_margin=s.bottom_margin=Cm(2)
s.left_margin=s.right_margin=Cm(2.2)
normal=d.styles['Normal']
normal.font.name='Calibri'
normal.font.size=Pt(11)
normal.paragraph_format.space_after=Pt(8)
normal.paragraph_format.line_spacing=1.08
for name,size in [('Title',18),('Heading 1',12)]:
    d.styles[name].font.name='Calibri'
    d.styles[name].font.size=Pt(size)
    d.styles[name].font.color.rgb=RGBColor(35,55,75)

d.add_heading('Lõpmatud hulgad, andmestruktuurid ja Cantori teoreem',0)
d.add_paragraph('Sinu küsimuses on mitu omavahel seotud mõtet. Matemaatilisi hulki saab tõesti kasutada andmete ja nendevaheliste seoste kirjeldamiseks ning programmis saavad andmestruktuurid üksteisele viidata. Kuid lõpmatu hulga kirjeldamine ja lõpmatu hulga andmete mällu salvestamine on erinevad asjad. Cantori teoreem aitab mõista veel üht küsimust: kas kõiki lõpmatuid hulki saab programmiga kirjeldada?')
d.add_heading('Kuidas saab lõplik programm kirjeldada lõpmatut hulka?',1)
d.add_paragraph('Võtame naturaalarvude hulga ℕ = {0, 1, 2, 3, …}. Sellel pole viimast elementi. Ometi saame kirjutada väga lühikese juhise: alusta nullist ja liida iga järgmise arvu saamiseks üks.')
d.add_paragraph('Programm võib selle juhise järgi arve ükshaaval väljastada. Ükskõik kui kaugele ta jõuab, saab matemaatiliselt alati moodustada järgmise arvu. Päris arvuti tööaeg ja mälu on aga piiratud ning ühegi lõpliku aja jooksul ei jõua ta kõiki naturaalarve läbi käia ega neid kõiki salvestada.')
d.add_paragraph('Seega saab programmis olla lõpmatu hulga lõplik kirjeldus. See ei tähenda, et arvuti mälus oleks korraga lõpmata palju arve. Samuti ei tähenda lõpmata palju elemente tingimata lõpmata pikka kirjeldust: naturaalarvude saamise reegel mahtus ühte lausesse.')
d.add_heading('Kas andmestruktuure saab olla lõpmata palju ja kas need saavad suhelda?',1)
d.add_paragraph('Ühes päris arvutis saab korraga olla ainult lõplik hulk salvestatud andmeid. Kui aga vaatleme matemaatiliselt kõiki võimalikke lõplikke andmekirjeldusi ega sea nende pikkusele ülempiiri, on võimalusi lõpmata palju: iga pikkuse järel saab võtta veel pikema kirjelduse.')
d.add_paragraph('Andmestruktuuride „suhtlemist” saab mõista näiteks nii, et üks struktuur sisaldab viidet teisele ning programm kasutab seda viidet teise struktuuri andmete lugemiseks või muutmiseks. Matemaatikas saab selliseid seoseid kirjeldada relatsioonide ja funktsioonidega. Cantori teoreem ei tõesta selle suhtluse olemasolu ega toimimist.')
d.add_heading('Mida Cantori teoreem siis näitab?',1)
d.add_paragraph('Cantori teoreem ütleb, et iga hulga kõigi osahulkade hulk on suurema võimsusega kui algne hulk. Võimsus väljendab siin hulga suurust. Näiteks hulgal {a, b} on kaks elementi, kuid neli osahulka: ∅, {a}, {b} ja {a, b}. Cantori teoreemi üllatav sisu on see, et osahulkade hulk on suurem ka siis, kui algne hulk on lõpmatu.')
d.add_paragraph('Siit tekib oluline seos programmeerimisega. Kõik lõpliku tekstiga programmid saame mõttes panna nimekirja: kõigepealt lühemad, siis pikemad ning sama pikkusega tekstid kindlas järjestuses. Nii on igal programmil nimekirjas oma järjekorranumber. Seetõttu on võimalikke programme loenduvasti lõpmata palju, nagu naturaalarvegi.')
d.add_paragraph('Naturaalarvude osahulki on Cantori teoreemi järgi aga rohkem: neid ei saa kõiki sellisesse nimekirja panna. Järelikult ei saa iga naturaalarvude osahulga jaoks leiduda oma programmi, mis iga arvu kohta õigesti vastaks, kas see arv kuulub sellesse osahulka. Programmi tekst üksi ei suuda kõiki neid hulki kirjeldada.')
d.add_paragraph('Sinu mõtet saab seega sõnastada nii: programmeerimises saame lõplike kirjelduste abil käsitleda mõningaid lõpmatuid hulki ning luua andmestruktuuride vahel seoseid. Cantori teoreem näitab aga piiri — kõiki matemaatiliselt võimalikke hulki ei saa programmidega kirjeldada. Lõpmatuid hulki on rohkem kui lõplikke programme.')
d.core_properties.title='Vastus tudengile: lõpmatud hulgad ja andmestruktuurid'
d.save(dest)
print(dest.resolve())
print('Paragraphs:',len(d.paragraphs))
