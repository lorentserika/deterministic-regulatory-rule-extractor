from pathlib import Path
import re

p=Path('.deploy_tehted_hulgateoorias_20261113/index.html')
old=p.read_text(encoding='utf-8')
Path('tehted_before_slide_simplification.html').write_text(old,encoding='utf-8')
style=re.search(r'<style>(.*?)</style>',old,re.S).group(1)
body='''
<header class="hero">
<h1>Kuidas hulkadest saavad arvud ja tehted?</h1>
<p>Alustame tühjast hulgast. Ehitame arvud 0–4 ning vaatame, mida tähendavad hulkade abil ühe lisamine, liitmine, korrutamine ja astendamine.</p>
<p>Hulgad → arvud → ühe lisamine → liitmine → korrutamine → astendamine.</p>
<nav class="row" aria-label="Sisukord"><a href="#arvud">Arvud</a><a href="#uks">Ühe lisamine</a><a href="#liitmine">Liitmine</a><a href="#korrutamine">Korrutamine</a><a href="#astendamine">Astendamine</a><a href="#null">Nulliga tehted</a></nav>
</header>

<section class="sec" id="arvud"><div class="lab">1. Arvud • slaidid 8, 29, 65 ja 73</div>
<h2>0 on tühja hulga nimi</h2>
<p>Tühjas hulgas ei ole ühtegi elementi. Selle tähis on <b>∅</b>. Slaidil 73 antakse sellele hulgale nimi <b>null</b> ja tähis <b>0</b>. Seega <b>0 = ∅</b>.</p>
<div class="card"><h3 style="margin-top:0">∅ ja {∅} ei ole sama hulk</h3>
<div class="compare"><div><div class="big">∅</div><p>Ühtegi elementi ei ole.<br><b>Elementide arv on 0.</b></p></div><div><div class="big">{∅}</div><p>On üks element: tühi hulk.<br><b>Elementide arv on 1.</b></p></div></div>
<p>Tühi karp ja karp, milles on üks tühi karp, aitavad erinevust ette kujutada. Teises karbis on üks ese, kuigi see ese on ise tühi.</p></div>
<h3>Iga järgmine arv sisaldab kõiki eelmisi arve</h3>
<p>Jätame senised elemendid alles ja lisame <b>kogu senise hulga ühe uue elemendina</b>. Näiteks hulga {∅} kõrval vajame hulka {{∅}}: selle ainus element on terve hulk {∅}.</p>
<div class="tablewrap"><table><caption>Arvud 0–4. Keskmises veerus on arvude asemel nende hulgad.</caption>
<thead><tr><th>Arvu nimi</th><th>Kuidas hulk tekib?</th><th>Lühidalt</th></tr></thead><tbody id="numberRows"></tbody></table></div>
<p><b>2 = {0, 1}</b> tähendab: arvu 2 elementideks on arvud 0 ja 1. <b>4 = {0, 1, 2, 3}</b> tähendab: arvu 4 elementideks on arvud 0, 1, 2 ja 3. Need arvumärgid on eelnevalt ehitatud hulkade lühinimed.</p>
<div class="card"><h3 style="margin-top:0">Ehita ise arvud 0–4</h3>
<div class="row"><button id="resetN">Alusta nullist</button><button id="nextN" class="primary">Lisa senine hulk elemendiks</button></div>
<div id="numberDemo" aria-live="polite"></div></div>
<div class="callout"><b>Hulk ja selle elementide arv.</b> Slaidide tähis E(A) tähendab hulga A elementide arvu. Näiteks A = {0, 1, 2}, seega E(A) = 3. Aga ka hulgas B = {2, 4, 6} on kolm elementi: E(B) = 3. Hulgad A ja B on erinevad, elementide arv on sama.</div>
</section>

<section class="sec" id="uks"><div class="lab">2. Ühe juurde liitmine • slaidid 39, 49 ja 66</div>
<h2>Kaks vana elementi ja üks uus element</h2>
<p>Meil on hulk <b>{∅, {∅}}</b>, mille nimi on 2. Tahame jätta selle kaks elementi alles ja lisada terve senise hulga ühe uue elemendina.</p>
<div class="card"><ol class="lesson-steps">
<li><b>Senises hulgas on kaks elementi.</b><div class="chips"><span>∅</span><span>{∅}</span></div></li>
<li><b>Uueks elemendiks võtame terve senise hulga.</b><div class="chips"><span class="fresh">{∅, {∅}}</span></div><p>Selle ühe elemendi paneme omaette hulka: <span class="m">{{∅, {∅}}}</span>. Välimised looksulud ütlevad, et selles hulgas on üks element.</p></li>
<li><b>Ühendame kaks hulka.</b><p>Esimesest tulevad kaks vana elementi, teisest üks uus element.</p><div class="formula">{∅, {∅}} ∪ {{∅, {∅}}} = {∅, {∅}, {∅, {∅}}}</div><p>Lühinimedega on tulemus <b>3 = {0, 1, 2}</b>.</p></li>
</ol></div>
<h3>Millised aksioomid seda lubavad?</h3>
<p><b>Üksiku aksioom</b> (slaid 39) lubab moodustada hulga, mille ainus element on senine hulk. Näites annab see hulga <span class="m">{{∅, {∅}}}</span>.</p>
<p><b>Ühendhulga aksioom</b> (slaid 49) lubab võtta ühendatavate hulkade elemendid ühte hulka. Nii jäävad vanad elemendid alles ja lisandub uus.</p>
<div class="callout">Slaidil 66 nimetatakse seda <b>ühe juurde liitmiseks</b> ja kirjutatakse H + 1 = H ∪ {H}. Siin {H} sisaldab ainult üht elementi: hulka H ennast. Naturaalarvu korral on tulemus järgmine naturaalarv.</div>
<p><b>Ühend ei lisa korduvat elementi uuesti.</b> Näiteks {∅, {∅}} ∪ {{∅}} = {∅, {∅}}. Element {∅} oli juba olemas. Uue elemendi lisamisel peab see senistest erinema.</p>
</section>

<section class="sec" id="liitmine"><div class="lab">3. Liitmine • slaidid 49 ja 75</div>
<h2>Kahe lisamine on kaks korda ühe lisamine</h2>
<p>Et leida <b>2 + 2</b>, alustame arvust 2 ja teeme kaks sammu: 2 → 3 → 4. Iga samm on just äsja nähtud hulga moodustamine.</p>
<div class="card"><label for="addCount">Mitu korda lisame arvule 2 ühe?</label><div class="row"><input id="addCount" type="range" min="0" max="2" value="0"><output id="addLabel" for="addCount">0</output></div><div id="addDemo" aria-live="polite"></div></div>
<p>Slaidi 75 kaks reeglit ütlevad sama üldiselt:</p>
<div class="card"><p><b>X + 0 = X.</b> Kui ei tee ühtegi lisamissammu, jääb alles X.</p><p><b>X + (Y + 1) = (X + Y) + 1.</b> Kõigepealt teeme Y sammu, siis veel ühe.</p></div>
<h3>Liitmist saab näha ka kahe hulga ühendamisel</h3>
<p>Võtame hulgad A = {0, 1} ja B = {2, 3, 4}. Neil ei ole ühiseid elemente.</p>
<div class="formula">{0, 1} ∪ {2, 3, 4} = {0, 1, 2, 3, 4}</div>
<p>Esimeses hulgas on 2, teises 3 ja ühendis 5 elementi. Seega <b>2 + 3 = 5</b>. Kui ühisosa on tühi, siis <b>E(A ∪ B) = E(A) + E(B)</b>.</p>
<div class="callout"><b>Kontrolli alati, kas elemente on ühiseid.</b> Näiteks {0, 1} ∪ {0, 1, 2} = {0, 1, 2}. Siin ei saa elementide arve lihtsalt liita, sest 0 ja 1 esinevad mõlemas hulgas, kuid ühendisse lähevad ainult ühe korra.</div>
</section>

<section class="sec" id="korrutamine"><div class="lab">4. Korrutamine • slaidid 57, 62 ja 75</div>
<h2>Korrutamine loendab järjestatud paare</h2>
<p>Võtame A = {0, 1} ja B = {0, 1, 2}. Moodustame kõik järjestatud paarid: esimene paariline A-st, teine B-st. Saadud hulka nimetatakse <b>Cartesiuse korrutiseks A × B</b>.</p>
<p>Iga A elemendi juurde saab valida kolm B elementi. Kokku on <b>3 + 3 = 6 paari</b>. See näitab, miks 2 · 3 = 6.</p>
<div class="card"><div class="row"><label>A elementide arv <select id="mulX"><option>0</option><option>1</option><option selected>2</option><option>3</option></select></label><label>B elementide arv <select id="mulY"><option>0</option><option>1</option><option>2</option><option selected>3</option></select></label></div><div id="mulDemo" aria-live="polite"></div></div>
<p>Hulga ja arvude korrutamist eristame nii: <b>A × B on paaride hulk</b>, aga <b>E(A) · E(B) on nende paaride arv</b>.</p>
<div class="card"><p><b>X · 0 = 0.</b> Kui teises hulgas pole ühtegi elementi, ei saa moodustada ühtegi paari.</p><p><b>X · (Y + 1) = (X · Y) + X.</b> Kui teise hulka lisandub üks uus element, saab iga esimese hulga element temaga uue paari. Lisandub X paari.</p><p>Näiteks 2 · 3 = (2 · 2) + 2 = 4 + 2 = 6.</p></div>
</section>

<section class="sec" id="astendamine"><div class="lab">5. Astendamine • slaidid 58, 63, 75 ja 76</div>
<h2>Samast hulgast paarid, siis kolmikud</h2>
<p>Olgu A = {0, 1}. Kui võtame mõlemad paarilised hulgast A, saame neli paari. Kui lisame iga paari lõppu kas 0 või 1, saame kaheksa kolmikut.</p>
<div class="card"><div class="row"><label>Hulga A elementide arv <select id="powX"><option>0</option><option>1</option><option selected>2</option><option>3</option></select></label><label>Aste <select id="powY"><option>0</option><option>1</option><option>2</option><option selected>3</option></select></label></div><div id="powDemo" aria-live="polite"></div></div>
<p>Slaidil 63 on need <b>Cartesiuse astmed</b>: A<sup>(1)</sup> = A, A<sup>(2)</sup> = A × A ja A<sup>(3)</sup> = (A × A) × A. Kolmik ⟨0, 1, 0⟩ on lühikirjutis paarile ⟨⟨0, 1⟩, 0⟩. Slaidil 58 nimetatakse selliseid kirjutisi ka <b>sidumiteks ehk korteežideks</b>.</p>
<div class="callout"><b>Järjekord loeb.</b> ⟨0, 1⟩ ja ⟨1, 0⟩ on erinevad paarid. Ka ⟨0, 0⟩ on lubatud paar. See erineb hulgast {0, 0}, mis on sama mis {0}.</div>
<p>Kui E(A) = 2, siis E(A<sup>(2)</sup>) = 2² = 4 ja E(A<sup>(3)</sup>) = 2³ = 8. <b>Hulga aste annab hulga; arvu aste ütleb, mitu elementi selles on.</b></p>
<div class="card"><p><b>X⁰ = 1.</b> See on astendamise algusreegel slaididel 75–76. Hulga jaoks on slaidil 63 vastav kokkulepe A<sup>(0)</sup> = {∅}. Selles hulgas on üks element, seega on elementide arv 1.</p><p><b>X<sup>Y + 1</sup> = X<sup>Y</sup> · X.</b> Ühe koha lisamisel tuleb iga senise võimaluse lõppu valida üks A element. Näiteks igale neljale 0–1-paarile saab lisada kas 0 või 1: 2³ = 2² · 2 = 4 · 2 = 8.</p></div>
<h3>Veel üks tuttav seos: astmehulk</h3>
<p>Slaididel 22–23 loetletakse hulga osahulki. Hulga {0, 1} kõik osahulgad on <b>∅, {0}, {1}, {0, 1}</b>. Neid on neli ehk 2².</p>
<div class="card"><label for="subsetN">Hulga H elementide arv</label><div class="row"><input id="subsetN" type="range" min="0" max="3" value="2"><output id="subsetLabel" for="subsetN">2</output></div><div id="subsetDemo" aria-live="polite"></div></div>
<p>Iga elemendi puhul on kaks võimalust: see kuulub valitud osahulka või ei kuulu. Kolme elemendi puhul on osahulki 2 · 2 · 2 = 8.</p>
<p><b>Astmehulk ja Cartesiuse aste on erinevad hulgad.</b> Astmehulga elemendid on osahulgad; teise Cartesiuse astme elemendid on järjestatud paarid. Näiteks {0, 1} korral on mõlemas neli elementi, kuid need elemendid ei ole samad.</p>
</section>

<section class="sec" id="null"><div class="lab">6. Nulliga tehted • samad näited tühja hulgaga</div>
<h2>Miks nulliga tehted nii käituvad?</h2>
<div class="tablewrap"><table><thead><tr><th>Tehe</th><th>Hulkade abil</th></tr></thead><tbody>
<tr><td>X + 0 = X<br>0 + X = X</td><td>Ühend tühja hulgaga ei muuda elemente. Näiteks {0, 1} ∪ ∅ = {0, 1}.</td></tr>
<tr><td>X · 0 = 0<br>0 · X = 0</td><td>Tühjast hulgast ei saa valida paarilist. Kui üks kahest hulgast on tühi, on ka paaride hulk tühi.</td></tr>
<tr><td>X⁰ = 1</td><td>Nullis Cartesiuse aste on kokkuleppe järgi {∅}. Selle ainus element on ∅. Seepärast on elementide arv 1.</td></tr>
<tr><td>0<sup>Y</sup> = 0, kui Y &gt; 0</td><td>Tühjast hulgast pole võtta ühtegi elementi. Esimene aste on tühi hulk; ka paaride, kolmikute ja järgmiste astmete hulgad jäävad tühjaks.</td></tr>
<tr><td>0⁰ = 1 siin kasutatava määratluse järgi</td><td>Slaidi 76 reegel m⁰ = 1 kehtib ka m = 0 korral. Tühja hulga nullis Cartesiuse aste on {∅}, milles on üks element.</td></tr>
</tbody></table></div>
<p><b>Astmehulga juures näeme samuti arvu 1:</b> tühjal hulgal on täpselt üks osahulk, nimelt ∅ ise. Seega tema astmehulk on {∅} ja osahulkade arv on 2⁰ = 1. Elementide puudumine ei tähenda osahulkade puudumist.</p>
</section>

<section class="sec"><div class="lab">7. Mida see näitab?</div><h2>Tehted on üles ehitatud hulkadele</h2>
<ol class="lesson-steps"><li><b>Arvud:</b> 0 on ∅; järgmine arv saadakse senise hulga lisamisel uueks elemendiks.</li><li><b>Liitmine:</b> kordame ühe lisamist. Ühiste elementideta hulkade puhul loendab summa ühendi elemente.</li><li><b>Korrutamine:</b> loendame Cartesiuse korrutise järjestatud paare.</li><li><b>Astendamine:</b> kasutame sama hulka korduvalt Cartesiuse korrutises ja loendame tulemuse elemente.</li></ol>
<p>Aksioomid lubavad vajalikke hulki moodustada. Arvude nimed ja tehtemärgid annavad sellele lühikese kirjaviisi. Näiteks 2 + 1 = 3 taga on konkreetne hulkade ühend, mida nägime alguses.</p>
<details><summary>Kust tuleb kõigi naturaalarvude hulk?</summary><p>Üksiku aksioomi ja ühendhulga aksioomiga saame järjest ehitada 0, 1, 2 ja järgmisi arve. Lõpmatuse aksioom (slaidid 54 ja 70) tagab hulga, milles on tühi hulk ning koos iga sinna kuuluva hulgaga ka tema järgmine hulk. Slaidil 73 sõnastatakse teoreem kõigi naturaalarvude hulga N olemasolu kohta.</p></details>
</section>
<footer>Koostatud materjali „Hulgad“ esimese 82 slaidi põhjal. Siin kasutatud põhimõisted ja tähised: slaidid 8, 22–23, 29, 39, 49, 57–58, 62–66, 70 ja 73–76.</footer>
'''
js='''
"use strict";
const $ = id => document.getElementById(id);
const full = n => n === 0 ? '∅' : '{' + Array.from({length:n},(_,i)=>full(i)).join(', ') + '}';
const short = n => n === 0 ? '∅' : '{' + Array.from({length:n},(_,i)=>i).join(', ') + '}';
const union = n => full(n) + ' ∪ {' + full(n) + '} = ' + full(n+1);
const chips = items => '<div class="chips">' + items.map(x=>'<span>'+x+'</span>').join('') + '</div>';
let current=0;
function drawNumber(){
 $('nextN').disabled=current===4;
 $('numberDemo').innerHTML=(current===0?'<p>Alustame tühjast hulgast.</p><div class="formula">0 = ∅</div>':'<p>Jätame vanad elemendid alles ja lisame terve eelmise hulga.</p><div class="formula">'+union(current-1)+'</div>')+'<p><b>'+current+' = '+short(current)+'</b>. Selles hulgas on '+current+' elementi.</p>';
}
$('numberRows').innerHTML=Array.from({length:5},(_,n)=>'<tr><td>'+n+'</td><td class="set-construction">'+(n===0?'∅':union(n-1))+'</td><td class="set-short">'+n+' = '+short(n)+'</td></tr>').join('');
$('resetN').addEventListener('click',()=>{current=0;drawNumber()});
$('nextN').addEventListener('click',()=>{current=Math.min(4,current+1);drawNumber()});
function drawAdd(){
 const n=+$('addCount').value;$('addLabel').textContent=n;
 let h='<p>Algus: <b>2 = {0, 1}</b>.</p>';
 for(let i=0;i<n;i++)h+='<p><b>Samm '+(i+1)+':</b></p><div class="formula">'+union(2+i)+'</div><p>Lühidalt: '+(3+i)+' = '+short(3+i)+'.</p>';
 $('addDemo').innerHTML=h+'<p class="answer">2 + '+n+' = '+(2+n)+'</p>'+(n===0?'<p>Ühtegi lisamissammu ei tehta.</p>':'');
}
function drawMul(){
 const x=+$('mulX').value,y=+$('mulY').value;
 let h='<p>A = '+short(x)+', B = '+short(y)+'.</p>';
 if(x*y===0)h+='<div class="formula">A × B = ∅</div><p>Ühest hulgast pole võtta paarilist. Ühtegi paari ei teki.</p>';
 else {h+='<div class="tablewrap"><table><caption>Iga lahter on üks järjestatud paar.</caption><thead><tr><th>A / B</th>'+Array.from({length:y},(_,j)=>'<th>'+j+'</th>').join('')+'</tr></thead><tbody>';
 for(let i=0;i<x;i++)h+='<tr><th>'+i+'</th>'+Array.from({length:y},(_,j)=>'<td>⟨'+i+', '+j+'⟩</td>').join('')+'</tr>';
 h+='</tbody></table></div>';}
 $('mulDemo').innerHTML=h+'<p class="answer">E(A × B) = '+x+' · '+y+' = '+x*y+'</p>';
}
function tuples(x,n){
 if(n===0)return ['∅'];
 let rows=[[]];for(let k=0;k<n;k++)rows=rows.flatMap(row=>Array.from({length:x},(_,v)=>[...row,v]));
 return rows.map(row=>n===1?String(row[0]):'⟨'+row.join(', ')+'⟩');
}
function drawPow(){
 const x=+$('powX').value,n=+$('powY').value,items=tuples(x,n);
 let h='<p>A = '+short(x)+'.</p>';
 if(n===0)h+='<div class="formula">A<sup>(0)</sup> = {∅}</div><p>See on slaidi 63 kokkulepe. Hulk sisaldab üht elementi: ∅.</p>';
 else if(!items.length)h+='<div class="formula">A<sup>('+n+')</sup> = ∅</div><p>Tühjast hulgast ei saa võtta ühtegi elementi.</p>';
 else h+='<p>'+(['','Esimese astme elemendid on A elemendid:','Teise astme elemendid on järjestatud paarid:','Kolmanda astme elemendid on kolmikud:'][n])+'</p>'+chips(items);
 $('powDemo').innerHTML=h+'<p class="answer">E(A<sup>('+n+')</sup>) = '+x+'<sup>'+n+'</sup> = '+items.length+'</p>';
}
function drawSubsets(){
 const n=+$('subsetN').value,items=[];$('subsetLabel').textContent=n;
 for(let mask=0;mask<(1<<n);mask++){const a=[];for(let i=0;i<n;i++)if(mask&(1<<i))a.push(i);items.push(a.length?'{'+a.join(', ')+'}':'∅');}
 $('subsetDemo').innerHTML='<p>H = '+short(n)+'. Kõik selle osahulgad:</p>'+chips(items)+'<p class="answer">Osahulki on 2<sup>'+n+'</sup> = '+items.length+'.</p>'+(n===0?'<p>Tühjal hulgal on üks osahulk: ∅ ise. Astmehulk on seega {∅}.</p>':'');
}
$('addCount').addEventListener('input',drawAdd);
for(const id of ['mulX','mulY'])$(id).addEventListener('change',drawMul);
for(const id of ['powX','powY'])$(id).addEventListener('change',drawPow);
$('subsetN').addEventListener('input',drawSubsets);
drawNumber();drawAdd();drawMul();drawPow();drawSubsets();
'''
extra='''.compare{display:grid;grid-template-columns:1fr 1fr;gap:16px}.compare>div{border:1px solid var(--line);border-radius:8px;padding:16px}.formula{font-family:"STIX Two Text",Georgia,serif;font-size:1.15rem;background:var(--tint);padding:14px;border-radius:6px;overflow-wrap:anywhere;margin:12px 0}.chips{display:flex;flex-wrap:wrap;gap:10px;margin:12px 0}.chips span{font-family:"STIX Two Text",Georgia,serif;border:2px solid var(--navy);border-radius:8px;padding:8px 14px;background:var(--surface)}.chips .fresh{border-color:var(--red);background:var(--mark)}.lesson-steps li{margin:14px 0}.answer{font-size:1.3rem;font-weight:700;color:var(--navy)}.set-construction{min-width:280px}.tablewrap{max-width:100%}caption{font-size:.92rem;color:var(--muted)}section{scroll-margin-top:20px}@media(max-width:480px){.compare{grid-template-columns:1fr}.sec{margin-top:42px}}
'''
head=old[:old.index('<style>')]
p.write_text(head+'<style>'+style+extra+'</style></head><body><main>'+body+'</main><script>'+js+'</script></body></html>',encoding='utf-8')
print('Rebuilt introductory material using slides 1–82.')
