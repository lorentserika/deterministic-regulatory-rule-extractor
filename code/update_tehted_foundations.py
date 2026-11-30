from pathlib import Path

p = Path('.deploy_tehted_hulgateoorias_20261113/index.html')
s = p.read_text(encoding='utf-8')
Path('tehted_before_foundations_20261113.html').write_text(s, encoding='utf-8')
s = s.replace('Alustame tühjast hulgast. Ehitame arvud 0–4 ning vaatame, mida tähendavad hulkade abil ühe lisamine, liitmine, korrutamine ja astendamine.', 'Millistele lähtealustele toetuvad slaidi 75 tehted? Vaatame varem õpitud aksioomide abil, miks vajalikud hulgad on olemas, ehitame arvud 0–4 ning selgitame liitmist, korrutamist ja astendamist.')
s = s.replace('Hulgad → arvud → ühe lisamine → liitmine → korrutamine → astendamine.', 'Aksioomid → vajalikud hulgad → naturaalarvud → slaidi 75 tehtemääratlused.')
s = s.replace('<a href="#arvud">Arvud</a>', '<a href="#alused">Lähtealused</a><a href="#aksioomid">Aksioomid</a><a href="#arvud">Arvud</a>')
s = s.replace('<a href="#liitmine">Liitmine</a>', '<a href="#naturaalarvud">Naturaalarvude hulk</a><a href="#liitmine">Liitmine</a>')
intro = '''
<section class="sec" id="alused"><div class="lab">Enne arvutamist • slaidid 8, 29–30 ja 73</div>
<h2>Mis on matemaatika lähtealused siin?</h2>
<p><b>Siin ehitame arvud ja tehted hulkadele.</b> Alustame mõistetest „hulk” ja „hulga element”. Kirjutis a ∈ H ütleb, et a kuulub hulka H. Slaidi 8 järgi käsitleme ka hulga elemente hulkadena. Nii saame kogu järgneva ehitada samalaadsetest objektidest.</p>
<div class="card"><h3 style="margin-top:0">Kolm erinevat rolli</h3>
<p><b>Aksioom on lähteväide.</b> Selles käsitluses võtame selle aluseks. Näiteks tühja hulga aksioom ütleb, et leidub hulk, millel pole elemente. Aksioom annab õiguse väita, et selline hulk on olemas.</p>
<p><b>Määratlus annab mõistele täpse tähenduse.</b> Näiteks slaidil 73 nimetame tühja hulga nulliks ja tähistame seda 0-ga. Tühja hulga olemasolu ja sellele nime „null” andmine on kaks eri asja.</p>
<p><b>Teoreem vajab põhjendust.</b> Näiteks slaidil 66 tõestatakse, et H ∪ {H} on olemas ja erineb H-st. Põhjenduses kasutatakse juba antud aksioome ja määratlusi.</p></div>
<p>Seega ei piisa uue hulga tähise kirjutamisest: tuleb teada, <b>mis lubab selle hulga moodustada</b>. Ja kui kaks kirjutist peavad tähistama sama hulka, tuleb põhjendada nende võrdsust.</p>
</section>

<section class="sec" id="aksioomid"><div class="lab">Aksioomide ülesanded • slaidid 29–54</div>
<h2>Mida iga lähteväide võimaldab?</h2>
<p>Järgmised aksioomid on esitluses enne slaidi 75 tehteid. Igaühel on oma ülesanne arvude ja tehete aluse loomisel.</p>
<div class="card"><h3 style="margin-top:0">1. Olemasolu ja tühi hulk — slaid 29</h3>
<p>Olemasolu aksioom ütleb, et vähemalt üks hulk on olemas. Tühja hulga aksioom annab täpsema alguspunkti: olemas on elementideta hulk ∅.</p>
<p><b>Miks vajalik?</b> Arvude ehitamist saab alustada konkreetsest hulgast. Hiljem anname sellele nime 0.</p></div>
<div class="card"><h3 style="margin-top:0">2. Ekstensionaalsus — slaidid 30–32</h3>
<p>Samade elementidega hulgad on võrdsed ning võrdseid hulki saab elementidena teineteisega asendada. Hulga määravad tema elemendid, mitte kirjaviis või loetlemise järjekord.</p>
<p><b>Miks vajalik?</b> Kui kaks hulka on tühjad, on neil samad elemendid — kummalgi pole ühtegi. Järelikult on nad võrdsed: nulli aluseks olev tühi hulk on üheselt määratud. Samuti {0, 1} = {1, 0} ja {0, 0} = {0}.</p></div>
<div class="card"><h3 style="margin-top:0">3. Üksik ja paar — slaidid 39–40</h3>
<p>Üksiku aksioom lubab olemasolevast hulgast H moodustada hulga {H}, mille ainus element on H. Paari aksioom lubab olemasolevatest hulkadest A ja B moodustada {A, B}.</p>
<p><b>Miks vajalik?</b> {H} abil saame lisada terve H ühe elemendina. Paari vajame näiteks selleks, et panna H ja {H} kokku hulka {H, {H}}. Paare vajame ka järjestatud paaride ehitamisel.</p></div>
<div class="card"><h3 style="margin-top:0">4. Ühendhulk — slaid 49</h3>
<p>Kui on olemas hulk K, on olemas ka ∪K: sinna kuuluvad K elementide elemendid. Kahe hulga puhul kirjutame ∪{A, B} asemel A ∪ B.</p>
<p><b>Miks vajalik?</b> Võtame K = {H, {H}}. Siis ∪K = H ∪ {H}: alles jäävad H senised elemendid ja lisandub H ise. See on järgmise naturaalarvu ehitamise alus.</p></div>
<div class="card"><h3 style="margin-top:0">5. Regulaarsus — slaidid 41–43 ja 66</h3>
<p>Regulaarsuse aksioomi järgi leidub igas mittetühjas hulgas element, millega sellel hulgal pole ühiseid elemente. Slaidil 41 järeldatakse sellest, et ükski hulk ei kuulu iseendasse: H ∉ H.</p>
<p><b>Miks vajalik siinses põhjenduses?</b> Kui lisame H elemendina hulka H, ei olnud see element seal juba olemas. Seepärast H ∪ {H} ≠ H. Just sellele toetub slaidi 66 tõestus, et saame uue hulga.</p></div>
<div class="card"><h3 style="margin-top:0">6. Lõpmatus — slaidid 54 ja 70</h3>
<p>Olemas on hulk L, millesse kuulub ∅ ning koos iga selle elemendiga H ka H ∪ {H}.</p>
<p><b>Miks vajalik?</b> Üksiku ja ühendi moodustamine annab järgmise arvu. Lõpmatuse aksioom tagab lisaks hulga, milles on koos 0, 1, 2 ja kõik järgmised naturaalarvud. Need on erinevad olemasoluväited.</p></div>
<div class="card"><h3 style="margin-top:0">7. Väljaeraldamine — slaidid 35–36</h3>
<p>Olemasolevast hulgast M saab eraldada need elemendid, mis rahuldavad hulgateooria valemiga antud tingimust.</p>
<p><b>Miks vajalik?</b> See lubab moodustada täpselt soovitud osahulga. Slaidil 71 seostatakse naturaalarvude hulga käsitlust lõpmatuse ja väljaeraldamise aksioomiga. Lõpmatuse aksioomiga saadud L puhul ei ole veel öeldud, et seal oleksid ainult naturaalarvud; slaidi 73 teoreem annab hulga N, kus on kõik naturaalarvud ja ainult need.</p>
<p>Tähtis on sõna <b>„olemasolevast”</b>: slaid 35 ei anna õigust kuulutada suvaliselt kirjeldatud kogumit hulgaks. See piirang aitab vältida slaidil 38 nimetatud Russelli paradoksi.</p></div>
<div class="card"><h3 style="margin-top:0">8. Astmehulk — slaid 33</h3>
<p>Iga hulga H jaoks on olemas hulk, mille elemendid on kõik H osahulgad ja ainult need. Esitluses tähistatakse seda 2<sup>H</sup>.</p>
<p><b>Miks vajalik?</b> Saame rääkida kõigi osahulkade hulgast, mitte ainult üksikuid osahulki üles kirjutada. Näiteks hulga {0, 1} astmehulk on {∅, {0}, {1}, {0, 1}}. Hiljem seostame selle elementide arvu arvu 2 astendamisega.</p></div>
<div class="callout"><b>Kõigil esitluse aksioomidel pole igas näites sama roll.</b> Slaidil 52 õpitud valiku aksioomile ei ole vaja toetuda allpool toodud konkreetsete lõplike hulkade loetlemisel ega arvutustes 2 + 2, 2 · 3 ja 2³.</div>
</section>
'''
s = s.replace('<section class="sec" id="arvud">', intro + '\n<section class="sec" id="arvud">', 1)
s = s.replace('<p><b>Ühendhulga aksioom</b> (slaid 49)', '<p><b>Paari aksioom</b> (slaid 40) lubab panna senise hulga H ja üksiku {H} hulka {H, {H}}. Sellele saame rakendada ühendhulga aksioomi.</p>\n<p><b>Ühendhulga aksioom</b> (slaid 49)', 1)
s = s.replace('<p><b>Ühend ei lisa korduvat elementi uuesti.</b>', '<p><b>Miks H ise on uus element?</b> Regulaarsuse aksioomist järeldub H ∉ H (slaid 41). Seega lisame H ∪ {H} moodustamisel tõesti elemendi, mida H-s varem polnud. Nii põhjendatakse slaidil 66, et tulemus erineb senisest hulgast.</p>\n<p><b>Ühend ei lisa korduvat elementi uuesti.</b>', 1)
natural = '''
<section class="sec" id="naturaalarvud"><div class="lab">Sild arvudest teheteni • slaidid 54, 70–75</div>
<h2>Üksikud arvud ja kõigi naturaalarvude hulk</h2>
<p>Arvude 0, 1, 2 ja 3 ehitamine näitab, kuidas saada konkreetseid hulki. Tehete üldiseks kirjeldamiseks tahame rääkida <b>mistahes naturaalarvudest X ja Y</b>.</p>
<p>Lõpmatuse aksioom annab hulga L, milles on tühi hulk ja koos iga H-ga ka H ∪ {H}. Kuna 0 = ∅ kuulub L-i, kuulub sinna 1 = 0 ∪ {0}; koos 1-ga kuulub sinna 2 = 1 ∪ {1} ning samamoodi järgmised arvud.</p>
<p>Slaidil 73 sõnastatakse teoreem: <b>olemas on hulk N, mille elementideks on kõik naturaalarvud ja ainult need</b>. See tugineb olulises osas lõpmatuse aksioomile; väljaeraldamine võimaldab olemasoleva hulga sees piirduda nõutud tingimusega elementidega. Siin kasutame seda varem antud teoreemi.</p>
<div class="card"><h3 style="margin-top:0">Mida on slaidi 75 juurde jõudes juba olemas?</h3>
<ul><li><b>Algusarv 0</b> ehk tühi hulk.</li><li><b>Arv 1</b> ehk {∅}.</li><li><b>Järgmise arvu moodustamine</b>: n + 1 tähendab n ∪ {n}.</li><li><b>Naturaalarvude hulk N</b>, millesse kuuluvad tehetes kasutatavad X ja Y.</li></ul>
<p>Nüüd annab slaid 75 igale tehtele kaks reeglit: mida teha Y = 0 korral ning kuidas leida tulemus Y + 1 korral, kui Y korral on tulemus teada.</p></div>
<div class="callout"><b>Miks see pole ringis seletamine?</b> Ühe lisamine on juba hulkade abil määratud. Selle kaudu kirjeldame üldist liitmist. Liitmise abil kirjeldame korrutamist ning korrutamise abil astendamist. Iga järgmine tehe kasutab varem saadud tehet.</div>
</section>
'''
s = s.replace('<section class="sec" id="liitmine">', natural + '\n<section class="sec" id="liitmine">', 1)
s = s.replace('<h3>Liitmist saab näha ka kahe hulga ühendamisel</h3>', '<p><b>Milline alus siin töötab?</b> X + 0 = X on liitmise algusreegel. Ülejäänud liitmissammudes kasutatakse varem põhjendatud järgmise arvu moodustamist: üksikut, paari ja ühendit. Ekstensionaalsus võimaldab saadud hulga ära tunda sama arvuna, sõltumata kirjaviisist.</p>\n<h3>Liitmist saab näha ka kahe hulga ühendamisel</h3>')
s = s.replace('<p>Iga A elemendi juurde saab valida kolm B elementi.', '''<details><summary>Miks järjestatud paar on samuti hulk? • slaidid 39–40 ja 57</summary>
<p>Slaidil 57 on määratlus ⟨a, b⟩ = {{a}, {a, b}}. Üksiku aksioom annab {a}, paari aksioom annab {a, b} ja veel kord paari aksioom annab {{a}, {a, b}}.</p>
<p>Nii on paarilise asukoht väljendatud hulkade abil. Slaidi 57 teoreem ütleb, et ⟨a, b⟩ = ⟨c, d⟩ täpselt siis, kui a = c ja b = d. Tavalise hulga {a, b} puhul järjekord ei loe.</p>
<p>Näiteks A = {0, 1} ja B = {0, 1, 2} korral saame kuus järjestatud paari ükshaaval moodustada. Üksikute, paaride ja ühendite abil saab need kuus objekti kokku panna üheks hulgaks. Slaidil 62 nimetatakse kõigi selliste paaride hulka Cartesiuse korrutiseks.</p></details>
<p>Iga A elemendi juurde saab valida kolm B elementi.''', 1)
s = s.replace('<h3>Veel üks tuttav seos: astmehulk</h3>', '<p><b>Milline alus siin töötab?</b> Nullinda astme hulk {∅} on olemas tühja hulga ja üksiku aksioomi tõttu. Paaride ja pikemate korteežide ehitamisel kasutame juba õpitud järjestatud paari ning Cartesiuse korrutist. Arvu astme leidmiseks kasutame varem määratud korrutamist.</p>\n<h3>Veel üks tuttav seos: astmehulk</h3>')
s = s.replace('5. Astendamine • slaidid 58, 63, 75 ja 76', '5. Astendamine • slaidid 58, 63 ja 75')
s = s.replace('slaididel 75–76', 'slaidil 75').replace('Slaidi 76 reegel m⁰ = 1 kehtib ka m = 0 korral.', 'Slaidi 75 reegel X⁰ = 1 kehtib siin ka X = 0 korral.')
start = s.index('<section class="sec"><div class="lab">7. Mida see näitab?')
end = s.index('</main><script>', start)
s = s[:start] + '''<section class="sec" id="miks"><div class="lab">7. Miks need lähtealused on olulised?</div>
<h2>Iga tehtemärgi taga on põhjendatud ehitus</h2>
<ol class="lesson-steps">
<li><b>Meil on objektid, millega arvutada.</b> Tühja hulga, üksiku, paari ja ühendi abil ehitame naturaalarvud. Lõpmatuse aksioom ja slaidi 73 teoreem lubavad rääkida ka kõigi naturaalarvude hulgast.</li>
<li><b>Me teame, millal tulemus on sama.</b> Ekstensionaalsus seob võrdsuse elementidega. Näiteks {0, 1, 2} ja {2, 0, 1} on üks ja sama hulk ehk siin arv 3.</li>
<li><b>Me teame, miks järgmine arv erineb eelmisest.</b> Slaidi 66 põhjenduses tagab regulaarsus, et H lisamine elemendina hulka H annab uue hulga.</li>
<li><b>Keerukam tehe toetub lihtsamale.</b> Slaidi 75 liitmine kasutab ühe lisamist, korrutamine liitmist ja astendamine korrutamist.</li>
<li><b>Arvutust saab põhjendada.</b> Näiteks 2 · 3 = (2 · 2) + 2 = ((2 · 1) + 2) + 2 = (((2 · 0) + 2) + 2) + 2 = ((0 + 2) + 2) + 2 = 6. Iga üleminek kasutab antud reeglit; liitmised tähendavad juba õpitud ühe lisamise samme.</li>
</ol>
<p>Sellise aluse väärtus on selles, et arvud, võrdsus ja tehted saavad täpse tähenduse. Saame kontrollida, millisele määratlusele või aksioomile iga põhjendus toetub. Slaidi 75 valemid kirjeldavad tehteid objektidel, mille ehitamiseks on vajalikud alused juba varem antud.</p>
</section>
<footer>Koostatud Peeter Lorentsi ja Erika Lorentsi esitluse „Hulgad” slaidi 75 selgituseks, kasutades ainult enne seda õpitud mõisteid ja tulemusi. Lähtealused: slaidid 8, 29–43, 49, 52 ja 54; järjestatud paarid ning hulkade tehted: 57–58 ja 62–66; naturaalarvud: 70–74. Tehtemääratlused: slaid 75.</footer>
''' + s[end:]
p.write_text(s, encoding='utf-8')
print('Updated:', p)
