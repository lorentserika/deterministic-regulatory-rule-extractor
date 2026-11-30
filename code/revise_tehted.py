from pathlib import Path
import re

p = Path('.deploy_tehted_hulgateoorias_20261113/index.html')
s = p.read_text(encoding='utf-8')
Path('.deploy_tehted_hulgateoorias_20261113_original.html').write_text(s, encoding='utf-8')
s = s.replace('Kuus võrdust, millest sünnib aritmeetika', 'Kuidas tühjast hulgast saab aritmeetika?')
start = s.index('  <p>Slaidil on')
end = s.index('  <div class="slide"', start)
s = s[:start] + '''  <p>Alustame hulgast, milles pole midagi. Sellest ehitame arvud 0, 1, 2, 3 ja 4. Seejärel näeme, kuidas hulkade kokkupanekust, paaridest ja valikutest sünnivad liitmine, korrutamine ja astendamine.</p>
  <p><b style="color:white">Hulgad → naturaalarvud → elementide arv → tehted.</b> See on üks tavapärane matemaatika alus: ZF-hulgateoorias saab arvud ja tehted defineerida ning nende omadused tõestada. See pole ainus võimalik alus.</p>
  <nav class="row" aria-label="Sisukord"><a href="#arvud">1. Arvude sünd</a><a href="#tehted">2. Tehted hulkadega</a><a href="#null">3. Miks null nii käitub?</a><a href="#alus">4. Aksioomid</a><a href="#reeglid">5. Arvutusreeglid</a></nav>
  <details><summary>Vaata ette: kuus reeglit, mida hakkame põhjendama</summary>
''' + s[end:]
s = s.replace('</header>', '</details>\n</header>', 1)
s = s.replace('<div class="lab">1. Arvud on hulgad</div>', '<div class="lab" id="arvud">1. Arvude sünd</div>')
s = s.replace('<h2>Mis on „0“ ja „Y + 1“ hulgateoorias?</h2>', '<h2>Kõigepealt pole ühtegi elementi</h2>')
s = s.replace('Hulgateoorias pole arve antud, need tuleb hulkadest ehitada. Levinuim viis on John von Neumanni oma:', 'Valime arvude esituseks von Neumanni konstruktsiooni. Märk ∅ tähendab tühja hulka. Looksulud {…} tähendavad hulka, mille elemendid on sulgude sees. Arvumärgid on allpool nende hulkade lühinimed:')
s = s.replace('Slaidi „+ 1“ ei ole seega tavaline liitmine, vaid <b>järglase operatsioon</b>, mida tähistatakse sageli S(Y).', 'Kõigepealt defineerime <b>järglase S(Y) = Y ∪ {Y}</b> ilma liitmistehet eeldamata. Hiljem defineeritud liitmise puhul tõestub Y + 1 = S(Y).')
pos = s.index('  <div class="card">', s.index('id="arvud"'))
s = s[:pos] + '''  <div class="callout"><b>∅ ja {∅} on erinevad.</b> Tühjas karbis pole ühtegi eset. Karbis, millesse on pandud üks tühi karp, on üks ese. Samamoodi on hulgal ∅ null elementi, kuid hulgal {∅} üks element. Loendame vahetuid elemente, mitte kõiki sisemisi sulupaare.</div>
  <div class="tablewrap"><table>
    <caption>Tühjast hulgast arvuni 4: iga rida lisab eelmise arvu ühe elemendina</caption>
    <tr><th>Arvu nimi</th><th>Kuidas hulk tekib?</th><th>Vahetud elemendid</th></tr>
    <tr><td>0</td><td>∅</td><td>puuduvad</td></tr>
    <tr><td>1</td><td>0 ∪ {0} = {∅}</td><td>0</td></tr>
    <tr><td>2</td><td>1 ∪ {1} = {∅, {∅}}</td><td>0 ja 1</td></tr>
    <tr><td>3</td><td>2 ∪ {2} = {0, 1, 2}</td><td>0, 1 ja 2</td></tr>
    <tr><td>4</td><td>3 ∪ {3} = {0, 1, 2, 3}</td><td>0, 1, 2 ja 3</td></tr>
  </table></div>
  <p>Näiteks 4 sisaldab nelja <em>erinevat</em> hulka. Arv 4 ise ei ole üks neist: tema elemendid on varasemad arvud. Iga numbrimärgi võib asendada tema hulgaga, kuni alles jäävad ainult ∅ ja looksulud.</p>
''' + s[pos:]
s = s.replace('<div class="row"><label for="vn">', '<p><b>Ehita ise:</b> alusta nullist ja lisa igal sammul terve senine hulk uue elemendina.</p><div class="row"><button id="vnZero">Alusta nullist</button><button id="vnNext">Lisa senine arv elemendiks</button></div><div id="vnStep" class="callout" aria-live="polite"></div><div class="row"><label for="vn">')
s = s.replace('id="vnL">3', 'id="vnL">0').replace('id="vn" min="0" max="5" value="3"', 'id="vn" min="0" max="4" value="0"')
pos = s.index('<!-- 2 -->')
s = s[:pos] + '''<section class="sec">
  <h2>Miks see on just ühe lisamine?</h2>
  <p>Võtame arvu 2 = {0, 1}. Hulk {2} sisaldab <b>ainult üht elementi: tervet hulka 2</b>. Ühend avab välimised hulgad, kuid ei lammuta nende elemente:</p>
  <div class="card"><div class="big">2 ∪ {2} = {0, 1} ∪ {2} = {0, 1, 2} = 3</div>
  <ol><li><b>Paariaksioom:</b> olemasolevast hulgast 2 saab moodustada üksikhulga {2}, valides paari mõlemaks liikmeks 2.</li><li><b>Paariaksioom uuesti:</b> moodustame hulga {2, {2}}.</li><li><b>Ühendiaksioom:</b> selle hulga elementide elemendid moodustavad hulga ∪{2, {2}} = 2 ∪ {2}.</li></ol>
  <p>Järglase konstruktsioon kasutab seega <b>nii paari- kui ka ühendiaksioomi</b>. Ühendiaksioom üksi ei ütle „lisa üks“. Täpselt üks element lisandub sellepärast, et {2} on üksikhulk ja 2 ∉ 2.</p></div>
  <p><b>Võrdle:</b> 2 ∪ 2 = 2, sest samad elemendid ei lähe hulgas teist korda arvesse. Ka {2} ei ole 3: hulgal {2} on vaid üks element. Järglase saamiseks on vaja just 2 ∪ {2}.</p>
</section>
<section class="sec">
  <h2>Arv ise ja hulga suurus on seotud, kuid erinevad mõisted</h2>
  <p>Arvu 2 esitab kindel hulk {0, 1}. Ka hulgas A = {õun, pirn} on kaks elementi, aga see ei ole seesama hulk. Kirjutame <b>|A| = 2</b>: A elementide arv on 2.</p>
  <div class="card"><p class="m">õun ↔ 0 &nbsp;&nbsp; ja &nbsp;&nbsp; pirn ↔ 1</p><p>Üksühene vastavus ehk bijektsioon seob iga puuvilja täpselt ühe elemendiga hulgas 2, jätmata midagi üle. Nii defineeritakse lõpliku hulga suurus: <b>|A| = n, kui A ja arvu n elementide vahel leidub bijektsioon.</b></p></div>
  <p>Tehte selgitamisel moodustame uue hulga ja leiame, millise naturaalarvuga saab selle elemendid üksüheselt vastavusse seada. Nii ei jää „loendamine“ põhjendamata algmõisteks.</p>
</section>
''' + s[pos:]
# Put concrete operations before axioms and recursion.
a=s.index('<!-- 5 -->'); b=s.index('<!-- 6 -->')
operations=s[a:b]
s=s[:a]+s[b:]
operations=operations.replace('5. Tehted kui hulgaoperatsioonid','2. Tehted kui hulkade moodustamine').replace('<section class="sec">','<section class="sec" id="tehted">',1)
operations=operations.replace('X + Y: ühend','X + Y: lõikumatu ühend')
operations=operations.replace('  <div class="card">','''  <div class="tablewrap"><table><tr><th>Tehe</th><th>Mida moodustame?</th><th>Mida loendame?</th></tr><tr><td>2 + 3</td><td>Kaks märgistatud elementi ja kolm teise märgisega elementi</td><td>5 eristatavat elementi</td></tr><tr><td>2 · 3</td><td>Iga esimese hulga element paaris iga teise hulga elemendiga</td><td>6 järjestatud paari</td></tr><tr><td>2³</td><td>Kolme koha täitmised; igal kohal üks kahest valikust</td><td>8 funktsiooni ehk täielikku valikuplaani</td></tr></table></div>
  <div class="callout"><b>Miks liitmine ei ole lihtsalt arvuhulkade ühend?</b><br>2 ∪ 3 = {0, 1} ∪ {0, 1, 2} = {0, 1, 2} = 3, kuigi 2 + 3 = 5. Liitmiseks peame mõlema hulga elemendid alles hoidma. Lisame neile päritolumärgise: (0, A), (1, A) ning (0, B), (1, B), (2, B). Nüüd on viis erinevat elementi.</div>
  <p><b>Katseta:</b> vali tehe ning muuda X-i ja Y-t. Proovi kindlasti ka nulli. Tulemuse all on näha, milliseid objekte loendatakse.</p>
  <div class="card">''',1)
operations += '''<section class="sec"><h2>Kuidas valikutest saab astendamine?</h2>
<p>Olgu X = {0, 1} kaks valikut ja Y = {0, 1, 2} kolm kohta. Funktsioon Y → X valib <b>igale kohale täpselt ühe väärtuse</b>. Näiteks 010 tähendab funktsiooni {(0, 0), (1, 1), (2, 0)}.</p>
<div class="card"><div class="fns"><span>000</span><span>001</span><span>010</span><span>011</span><span>100</span><span>101</span><span>110</span><span>111</span></div><p>Kõik kaheksa võimalust on hulga elemendid. Seetõttu 2³ = 8. Uue koha lisamisel saab iga senist jada jätkata kas 0 või 1-ga: võimaluste arv kahekordistub.</p></div>
<p><b>Seos astmehulgaga:</b> igale 0–1-jadale vastab Y alamhulk: võtame need kohad, mille väärtus on 1. Näiteks 010 ↔ {1}, 000 ↔ ∅ ja 111 ↔ Y. Seega |𝒫(Y)| = 2<sup>|Y|</sup>. Üldiselt X<sup>Y</sup> loendab funktsioone; just kahe valiku korral saab neid tõlgendada alamhulkadena.</p>
<details><summary>Ka paarid ja funktsioonid koosnevad ainult hulkadest</summary><p>Järjestatud paar defineeritakse (a, b) = {{a}, {a, b}}. Sellest kodeeringust saab mõlemad liikmed ja nende järjekorra taastada. Otsekorrutis A × B on kõigi selliste paaride hulk. Funktsioon on A × B alamhulk, milles igal sisendil on täpselt üks väljund.</p><p>Astmehulga aksioom annab kõik alamhulgad; eraldusaksioom lubab valida neist funktsiooni tingimust rahuldavad. Seega ei too me funktsiooni lisamisel sisse uut liiki algobjekte.</p></details></section>
<section class="sec" id="null"><div class="lab">3. Nulliga tehted</div><h2>Tühi hulk selgitab nulli käitumist</h2>
<div class="tablewrap"><table><tr><th>Võrdus</th><th>Mis toimub hulkadega?</th></tr>
<tr><td>X + 0 = X<br>0 + X = X</td><td>Tühjast hulgast ei lisandu ühtegi elementi. Lõikumatus ühendis jääb alles X-elemendiline koopia.</td></tr>
<tr><td>X · 0 = 0<br>0 · X = 0</td><td>Paari jaoks on vaja mõlemat liiget. Kui üks hulk on tühi, ei saa moodustada ühtki paari: X × ∅ = ∅ = ∅ × X.</td></tr>
<tr><td>X⁰ = 1</td><td>Null kohta tuleb täita. On täpselt üks valmis valikuplaan: ei valita midagi. Funktsiooni graaf on ∅, kõigi selliste funktsioonide hulk on {∅}, mille suurus on 1.</td></tr>
<tr><td>0<sup>Y</sup> = 0, kui Y &gt; 0</td><td>Vähemalt üks koht tuleb täita, kuid valikuid pole. Ühtegi sobivat funktsiooni ei leidu.</td></tr>
<tr><td>0⁰ = 1 selles käsitluses</td><td>∅ → ∅ jaoks on olemas täpselt üks funktsioon: tühi funktsioon. Funktsioonide hulk on {∅}, mitte ∅. Piirväärtuste teoorias on 0⁰-kujuline piirväärtus seevastu määramatu vorm.</td></tr>
</table></div><div class="callout"><b>Kõige tähtsam eristus:</b> null funktsiooni annab tühja hulga ∅. Üks tühi funktsioon annab hulga {∅}. Seetõttu on 0¹ = 0, kuid 0⁰ = 1.</div></section>
'''
s=s.replace('<!-- 2 -->',operations+'\n<!-- 2 -->',1)
s=s.replace('2. Aksioomid','4. Millest konstruktsioon sõltub').replace('<h2>Millised aksioomid seda lubavad?</h2>','<h2 id="alus">Millised aksioomid seda lubavad?</h2>')
s=s.replace('Naturaalarvude jaoks on vaja järgmisi.', 'Järgnevad aksioomid selgitavad arvude ja tehete ehitamist.')
s=s.replace('  <h3>Peano aksioomid tulevad välja teoreemidena</h3>','  <div class="callout"><b>Üks arv ja kõik naturaalarvud on eri sammud.</b> Paari- ja ühendiaksioomiga saame ehitada 1, siis 2, siis 3 ja iga järgmise konkreetse arvu. See ei anna veel üht hulka, mis sisaldaks neid kõiki. Lõpmatuse aksioom tagab induktiivse hulga olemasolu; eraldamise abil saame selle seest väikseima induktiivse hulga ℕ.</div><details><summary>Edasi: miks Peano aksioomid siin kehtivad?</summary><h3>Peano aksioomid tulevad välja teoreemidena</h3>')
s=s.replace('<!-- 3 -->','<!-- 3 -->',1)
ix=s.index('<!-- 3 -->'); before=s[:ix]; before=before.rsplit('</section>',1); s=before[0]+'</details></section>'+before[1]+s[ix:]
s=s.replace('3. Rekursiooniteoreem','5. Hulkadest arvutusreegliteni').replace('<h2>Miks kahest reast piisab tehte defineerimiseks?</h2>','<h2 id="reeglid">Miks kahest reast piisab tehte defineerimiseks?</h2>')
s=s.replace('Tõestus toetub induktsioonile: algus annab väärtuse nullis, samm annab väärtuse igas järgmises punktis, ja kuna ℕ on väikseim induktiivne hulk, saab väärtuse <i>iga</i> naturaalarv.', 'Olemasolu tõestamisel moodustatakse omavahel kooskõlalised lõplikud arvutusjadad ning koondatakse need üheks funktsiooniks. Induktsioon näitab, et kaks samu reegleid täitvat funktsiooni on võrdsed igal naturaalarvul. Nii on põhjendatud nii olemasolu kui ka ühesus.')
s=s.replace('4. Arvutaja','6. Proovi arvutusreegleid').replace('6. Kokkuvõte','7. Tervikpilt')
s=s.replace('See on ℕ × ℕ alamhulk', 'Näidatud on funktsiooni esimesed paarid. Kogu funktsioon on ℕ × ℕ alamhulk')
s=s.replace('<footer>Õppematerjal slaidi „Lihtsaimad operatsioonid naturaalarvudega: liitmine, korrutamine, astendamine“ juurde.</footer>', '''<section class="sec"><h2>Kas ka ülejäänud matemaatikat saab nii ehitada?</h2><p>Jah. Täisarvud saab konstrueerida naturaalarvupaaride ekvivalentsiklassidena: paar (a, b) esitab vahet a − b. Ratsionaalarvud ehitatakse täisarvupaaridest, kus nimetaja ei ole null. Reaalarvud saab ehitada näiteks ratsionaalarvude Dedekindi lõigetena. Funktsioonidest ja hulkadest saab edasi defineerida ruume ning muid matemaatilisi struktuure.</p><p><b>Alus tähendab siin täpset ülesehitust:</b> objektid defineeritakse hulkadena; aksioomid tagavad vajalike hulkade olemasolu; väited tõestatakse loogiliste järeldustega. Tavalises arvutamises ei pea kõiki neid hulki iga kord välja kirjutama.</p></section>
<footer>Lisalugemine: <a href="https://www.math.cmu.edu/~cnewstea/teaching/old/teaching/15-151-N17/infdesc.pdf">Clive Newstead: An Infinite Descent into Pure Mathematics, lisa B.2</a>; <a href="https://ptolemy.berkeley.edu/books/MoCs/ConcurrentMoC_Digital_0_02.pdf">Lee ja Seshia: hulgad, funktsioonid ja arvude konstruktsioon</a>. Siin käsitleme lõplike hulkade suurusi ja naturaalarvude tehteid.</footer>''')
s=s.replace('/* ---------- 1: von Neumann ---------- */', '''$("vnZero").addEventListener("click", function(){ $("vn").value = 0; drawVN(); });
$("vnNext").addEventListener("click", function(){ $("vn").value = Math.min(4, +$("vn").value + 1); drawVN(); });
/* ---------- 1: von Neumann ---------- */''')
s=s.replace('  $("vnL").textContent = n;', '''  $("vnNext").disabled = n === 4;
  $("vnStep").textContent = n === 0 ? "0 = ∅. Meil on olemas tühi hulk; selles pole elemente." : "Vana hulk: " + setStr(n-1) + ". Uus element: " + (n-1) + " ehk terve vana hulk. Tulemus: " + setStr(n) + ". Vahetuid elemente on " + n + ".";
  $("vnL").textContent = n;''')
s=s.replace('  {n:"Asendus",', '''  {n:"Astmehulk", f:"𝒫(A) = {B : B ⊆ A}", t:"Iga hulga A kõik alamhulgad moodustavad hulga. Funktsioonide hulga saamiseks valime otsekorrutise alamhulkade seast need, mis annavad igale sisendile täpselt ühe väljundi. Kahe valiku korral vastavad funktsioonid üksüheselt sisendhulga alamhulkadele."},
  {n:"Asendus",''')
s=s.replace('var op = $("cOp").value, x = +$("cX").value || 2, y = +$("cY").value || 3;', 'var op = $("cOp").value, x = $("cX").value === "" ? 2 : +$("cX").value, y = $("cY").value === "" ? 3 : +$("cY").value;')
s=s.replace('  li.scrollIntoView({block:"nearest"});','  if (cState.n > 0) li.scrollIntoView({block:"nearest"});')
s=s.replace('if (X && Y) h +=', 'if (X || Y) h +=')
s=s.replace("' + i + \"</span>\";", "' + '(' + i + ', 0)' + \"</span>\";",1)
s=s.replace("' + j + \"</span>\";", "' + '(' + j + ', 1)' + \"</span>\";",1)
s=s.replace('Tulemus saadi ainult slaidi võrduste ja järglase abil.', 'Tulemus saadi rekursioonireeglite järgi; lühivaates on alamtehted kokku võetud.')
s=s.replace('Arvutaja kasutab <b>ainult</b> slaidi võrdusi ja järglast S(n) = n + 1.', 'Arvutaja avab rekursioonireeglid sammhaaval. Märgi „kõik vahesammud“, et avada ka alamtehted kuni järglase võtmiseni.')
s=s.replace('</style>', '''.hero a{color:white;text-underline-offset:4px}.hero nav{gap:12px 20px;font-size:.9rem}a{color:var(--navy)}summary{cursor:pointer;font-weight:600;padding:10px 0}details{margin:20px 0}caption{text-align:left;font-weight:600;padding:10px} .dt{width:auto;min-width:56px;padding:4px 8px;height:auto}section[id],h2[id],.lab[id]{scroll-margin-top:20px} .hero .slide{font-size:1.15rem} @media(max-width:560px){.card{padding:16px 12px}.big{font-size:1.05rem}main{padding-left:14px;padding-right:14px}.hero{margin-left:-14px;margin-right:-14px}}
</style>''')
p.write_text(s,encoding='utf-8')
print('Updated',p,len(s))
