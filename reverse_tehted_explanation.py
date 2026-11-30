from pathlib import Path

p = Path('.deploy_tehted_hulgateoorias_20261113/index.html')
old = p.read_text(encoding='utf-8')
Path('tehted_before_reverse_explanation_20261113.html').write_text(old, encoding='utf-8')
head = old[:old.index('<header class="hero">')]
tail = old[old.index('</main><script>'):]
body = '''<header class="hero">
<h1>Kuidas matemaatika toetub hulgateooriale?</h1>
<p>Võtame tuttava arvutuse 2³ = 8 ja liigume selle alusteni tagasi. Mida tähendab aste? Millele toetub korrutamine? Mis on liitmise taga? Ja mis on arvud ise?</p>
<p><b>Astendamine → korrutamine → liitmine → järgmine arv → hulgad → õpitud aksioomid.</b></p>
<nav class="row" aria-label="Sisukord"><a href="#slaid75">Slaid 75</a><a href="#astendamine">Aste</a><a href="#korrutamine">Korrutis</a><a href="#liitmine">Summa</a><a href="#uks">Ühe lisamine</a><a href="#arvud">Arvud ise</a><a href="#alus">Miks see on võimalik?</a><a href="#naturaalarvud">Kõik naturaalarvud</a></nav>
</header>

<section class="sec" id="slaid75"><div class="lab">Lähtekoht • slaid 75</div>
<h2>Me oskame arvutada. Millel see oskus põhineb?</h2>
<p>Slaidil 75 on kolm tuttavat tehet. Vaadates nende määratlusi <b>alt üles</b>, näeme, et iga tehe toetub eelmisele.</p>
<div class="tablewrap"><table><caption>Slaidi 75 valemid ja nende taga olev eeldus. X ja Y on naturaalarvud.</caption><thead><tr><th>Tehe</th><th>Määratlus</th><th>Mida see juba eeldab?</th></tr></thead><tbody>
<tr><td>Astendamine</td><td>X⁰ = 1<br>X<sup>Y + 1</sup> = X<sup>Y</sup> · X</td><td>Arvu 1 ja korrutamist.</td></tr>
<tr><td>Korrutamine</td><td>X · 0 = 0<br>X · (Y + 1) = (X · Y) + X</td><td>Arvu 0 ja liitmist.</td></tr>
<tr><td>Liitmine</td><td>X + 0 = X<br>X + (Y + 1) = (X + Y) + 1</td><td>Arvu 0 ja ühe lisamist.</td></tr>
</tbody></table></div>
<p>Seega jõuame kolme tehte juurest küsimuseni: <b>mis on arv ja mida tähendab sellele ühe lisamine?</b> Seda olid varasemad slaidid juba hulkade abil selgitanud. Järgnevalt avame selle seose ühe konkreetse arvutuse kaudu.</p>
</section>

<section class="sec" id="astendamine"><div class="lab">1. Astme taga on korrutamine • slaidid 63 ja 75</div>
<h2>Millele toetub 2³ = 8?</h2>
<div class="formula">2³ = 2² · 2 = (2¹ · 2) · 2 = ((2⁰ · 2) · 2) · 2 = ((1 · 2) · 2) · 2 = 8</div>
<p>Iga samm kasutab slaidi 75 astendamise määratlust. <b>Astme arvutamiseks peame juba oskama korrutada ja teadma, mis on 1.</b></p>
<h3>Milline hulk on selle arvu 8 taga?</h3>
<p>Võtame A = {0, 1}. Slaidi 63 järgi moodustame A × A ning seejärel (A × A) × A. Tekivad kaheksa kolmikut: igas kolmest kohast võib olla 0 või 1. Nende kolmikute hulk on A kolmas Cartesiuse aste ning selle elementide arv on 2³.</p>
<div class="card"><div class="row"><label>Hulga A elementide arv <select id="powX"><option>0</option><option>1</option><option selected>2</option><option>3</option></select></label><label>Aste <select id="powY"><option>0</option><option>1</option><option>2</option><option selected>3</option></select></label></div><div id="powDemo" aria-live="polite"></div></div>
<p>Kolmik ⟨0, 1, 0⟩ on siin lühikirjutis paarile ⟨⟨0, 1⟩, 0⟩ (slaid 58). <b>Arvu aste loendab elemente hulgas, mille saame Cartesiuse korrutistega.</b> Edasi tuleb selgitada, millele korrutamine ise toetub.</p>
<details><summary>Miks nullis aste on 1?</summary><p>Slaidi 75 algusreegel on X⁰ = 1. Selle hulgateoreetiline vaste slaidil 63 on A<sup>(0)</sup> = {∅}. Selles hulgas on üks element, nimelt ∅. Seega E(A<sup>(0)</sup>) = 1 ka siis, kui A on tühi. Selles käsitluses on ka 0⁰ = 1.</p><p>Slaidil 63 võetakse A<sup>(1)</sup> = A ja edasi moodustatakse astmed Cartesiuse korrutisega. Nullis aste on eraldi kokkulepe.</p></details>
</section>

<section class="sec" id="korrutamine"><div class="lab">2. Korrutise taga on liitmine • slaidid 57, 62 ja 75</div>
<h2>Millele toetub 4 · 2 = 8?</h2>
<p>Eelmise arvutuse viimane korrutamine oli 4 · 2. Avame selle slaidi 75 reegliga:</p>
<div class="formula">4 · 2 = (4 · 1) + 4 = ((4 · 0) + 4) + 4 = (0 + 4) + 4 = 8</div>
<p><b>Korrutamine toetub liitmisele ja nullile.</b> Hulkade keeles loendame järjestatud paare: kui esimeses hulgas on neli ja teises kaks elementi, annab kumbki teise hulga element neli paari.</p>
<div class="card"><div class="row"><label>A elementide arv <select id="mulX"><option>0</option><option>1</option><option selected>2</option><option>3</option></select></label><label>B elementide arv <select id="mulY"><option>0</option><option>1</option><option>2</option><option selected>3</option></select></label></div><div id="mulDemo" aria-live="polite"></div></div>
<p>Näites 2 · 3 annab iga uus B element kaks uut paari. See ongi slaidi 75 reegli X · (Y + 1) = (X · Y) + X hulgateoreetiline sisu.</p>
<h3>Kas paarid toovad sisse uut liiki objektid?</h3>
<p>Slaidi 57 järgi on järjestatud paar ise hulk:</p>
<div class="formula">⟨a, b⟩ = {{a}, {a, b}}</div>
<p>Kui küsime, miks see objekt on olemas, jõuame tuttavate aksioomideni: <b>üksik</b> annab {a}, <b>paar</b> annab {a, b} ning veel kord <b>paar</b> annab {{a}, {a, b}}. Nii väljendatakse isegi paariliste järjekorda hulkade abil. Slaidi 57 teoreemi järgi on kaks järjestatud paari võrdsed täpselt siis, kui vastavad paarilised on võrdsed.</p>
<div class="callout">A × B on <b>paaride hulk</b>; E(A) · E(B) on <b>selle hulga elementide arv</b>. Arvude korrutamist ja hulkade Cartesiuse korrutist seob võrdus E(A × B) = E(A) · E(B).</div>
</section>

<section class="sec" id="liitmine"><div class="lab">3. Summa taga on ühe lisamine • slaid 75</div>
<h2>Millele toetub 4 + 4 = 8?</h2>
<p>Korrutise avamisel jõudsime summani. Slaidi 75 liitmisreegel viib selle ühe lisamise sammudeni:</p>
<div class="formula">4 + 4 = (4 + 3) + 1 = ((4 + 2) + 1) + 1<br>= (((4 + 1) + 1) + 1) + 1 = 8</div>
<p>Alustame arvust 4 ja liigume neli korda järgmise arvuni: <b>4 → 5 → 6 → 7 → 8</b>. Sama seost saab väiksemate hulkadega näha allpool.</p>
<div class="card"><label for="addCount">Ava 2 + 2: mitu ühe lisamise sammu teeme?</label><div class="row"><input id="addCount" type="range" min="0" max="2" value="0"><output id="addLabel" for="addCount">0</output></div><div id="addDemo" aria-live="polite"></div></div>
<p><b>Liitmine toetub järgmise arvu moodustamisele.</b> X + 0 = X tähendab, et ühtegi sammu ei tehta. X + (Y + 1) = (X + Y) + 1 tähendab, et Y sammu järel tehakse veel üks.</p>
<details><summary>Kuidas on liitmine seotud hulkade ühendiga?</summary><p>Kui A = {0, 1} ja B = {2, 3, 4}, siis A ∪ B = {0, 1, 2, 3, 4}. Ühiseid elemente pole, seega E(A ∪ B) = 2 + 3 = 5.</p><p>See seos nõuab ühiste elementide puudumist. Näiteks {0, 1} ∪ {0, 1, 2} = {0, 1, 2}; ühend ei anna siin arvu 5. Arvude liitmist ei saa lihtsalt asendada nende arvuhulkade ühendamisega.</p></details>
</section>

<section class="sec" id="uks"><div class="lab">4. Ühe lisamise taga on hulgatehe • slaid 66</div>
<h2>Mida tähendab tegelikult „järgmine arv”?</h2>
<p>Siin jõuame arvutamisest otseselt hulkadeni. Slaidi 66 järgi tähendab ühe lisamine hulga n ∪ {n} moodustamist.</p>
<div class="formula">n + 1 = n ∪ {n}</div>
<p>Võtame näiteks tuttava võrduse <b>2 + 1 = 3</b>. Asendame kõigepealt arvu 2 tema hulgaga {0, 1}:</p>
<div class="formula">2 + 1 = 2 ∪ {2} = {0, 1} ∪ {2} = {0, 1, 2} = 3</div>
<p>Tegevus „lisa üks” tähendab: <b>jäta senised elemendid alles ja lisa kogu senine hulk ühe uue elemendina</b>. Siin lisatakse hulka {0, 1} uue elemendina hulk 2 ehk {0, 1}.</p>
<p>Kui asendame ka 0 ja 1 nende hulkadega, saame sama arvutuse ilma arvumärkideta:</p>
<div class="formula">{∅, {∅}} ∪ {{∅, {∅}}} = {∅, {∅}, {∅, {∅}}}</div>
<div class="callout"><b>See on konkreetne seos matemaatika ja hulgateooria vahel:</b> arvutus 2 + 1 = 3 väljendab siin kindlate hulkade moodustamist ja võrdsust. Arvumärgid annavad neile hulkadele lühikesed nimed.</div>
</section>

<section class="sec" id="arvud"><div class="lab">5. Arvumärkide taga on hulgad • slaid 73</div>
<h2>Mis on arvud, millega me arvutasime?</h2>
<p>Ka arvud ise on selles käsitluses hulgad. Kui avame arvu 3, leiame {0, 1, 2}; kui avame selles olevad arvud omakorda, jõuame tühja hulgani.</p>
<div class="formula">3 = {0, 1, 2}, &nbsp; 2 = {0, 1}, &nbsp; 1 = {0}, &nbsp; 0 = ∅</div>
<p>Seepärast ei pea arve hulkade kõrvale eraldi objektidena sisse tooma. Slaidil 73 antakse juba olemasolevatele hulkadele arvude nimed.</p>
<div class="tablewrap"><table><caption>Ava arvumärgid: millist hulka iga arv tähistab?</caption><thead><tr><th>Arv</th><th>Hulgateoreetiline ehitus</th><th>Lühikirjutis</th></tr></thead><tbody id="numberRows"></tbody></table></div>
<div class="card"><h3 style="margin-top:0">Kontrolli seost arvude 0–4 peal</h3><div class="row"><button id="resetN">Alusta nullist</button><button id="nextN" class="primary">Lisa senine hulk elemendiks</button></div><div id="numberDemo" aria-live="polite"></div></div>
<p><b>∅ ja {∅} on erinevad:</b> esimeses pole elemente, teises on üks element. Seega 0 ja 1 erinevad hulkadena. Arv 3 = {0, 1, 2} on omakorda hulk, millel on kolm elementi.</p>
<p>Hulga elementide arv E(A) ei tähenda, et A oleks tingimata seesama arvuhulk: näiteks E({2, 4, 6}) = 3, kuigi {2, 4, 6} ≠ {0, 1, 2}.</p>
</section>

<section class="sec" id="alus"><div class="lab">6. Selle ehituse taga on õpitud aksioomid • slaidid 29–30, 39–41 ja 49</div>
<h2>Mis õigustab just arvutust 2 + 1 = 3?</h2>
<p>Oleme jõudnud tehetest hulkadeni. Nüüd saab iga vajaliku sammu juures näidata, <b>millisele varem õpitud aksioomile see toetub</b>.</p>
<div class="tablewrap"><table><caption>Sama arvutuse põhjendus, alustades vajalikust tulemusest.</caption><thead><tr><th>Mida arvutus vajab?</th><th>Millele see toetub?</th></tr></thead><tbody>
<tr><td>Tulemus {0, 1, 2} peab olema just arv 3.</td><td>Slaidi 73 arvumääratlus ja ekstensionaalsus: samade elementidega hulgad on võrdsed.</td></tr>
<tr><td>Ühend 2 ∪ {2} peab olema olemas.</td><td>Ühendhulga aksioom rakendatuna hulgale {2, {2}}.</td></tr>
<tr><td>Hulk {2, {2}} peab olema olemas.</td><td>Paari aksioom: paneme 2 ja {2} ühe hulga elementideks.</td></tr>
<tr><td>Hulk {2} peab olema olemas.</td><td>Üksiku aksioom: paneme kogu hulga 2 üheks elemendiks.</td></tr>
<tr><td>Lisatav element 2 peab olema uus.</td><td>Regulaarsusest järeldub 2 ∉ 2. Seetõttu 2 ∪ {2} ≠ 2, nagu põhjendatakse slaidil 66.</td></tr>
<tr><td>Arv 2 peab olema olemas.</td><td>See on varem saadud kujul 1 ∪ {1}; arv 1 on {∅}. Sama ehitus viib tühja hulgani, mille olemasolu annab slaidi 29 aksioom.</td></tr>
</tbody></table></div>
<p><b>Aksioomid õigustavad ehituseks vajalike hulkade olemasolu ja omadusi; arvude ning tehete määratlused annavad ehitusele aritmeetilise tähenduse.</b> Nii seostub arvutus 2 + 1 = 3 hulgateooriaga.</p>
</section>

<section class="sec" id="naturaalarvud"><div class="lab">7. Üldiste valemite taga on naturaalarvude hulk • slaidid 54 ja 70–73</div>
<h2>Millele toetub „mistahes naturaalarvu korral”?</h2>
<p>Slaidil 75 pole ainult arvutus 2³. Seal on X ja Y: tehteid kirjeldatakse naturaalarvude jaoks üldiselt. Selle taga on slaidi 73 teoreem, et <b>kõigi naturaalarvude hulk N on olemas</b>.</p>
<p>Tagasi alusteni liikudes küsime, mis võimaldab neid kõiki ühes hulgas käsitleda. <b>Lõpmatuse aksioom</b> annab hulga L, milles on ∅ ja koos iga H-ga ka H ∪ {H}. Seega on selles 0, 1, 2 ja kõik järgmised naturaalarvud.</p>
<p>Üksikute arvude ehitamine ja neid kõiki sisaldava hulga olemasolu on erinevad väited. L-i kohta ei ole veel öeldud, et seal oleksid ainult naturaalarvud. <b>Väljaeraldamine</b> võimaldab olemasolevas hulgas piirduda tingimusele vastavate elementidega; slaid 71 seob naturaalarvude hulga käsitluse lõpmatuse ja väljaeraldamise aksioomiga. Siin kasutame slaidil 73 antud tulemust N olemasolu kohta.</p>
<div class="callout">Konkreetses arvutuses kasutame konkreetseid arvuhulki. Üldistes valemites X + Y, X · Y ja X<sup>Y</sup> kasutame seda, et naturaalarve saab käsitleda ühise hulga N elementidena.</div>
</section>

<section class="sec" id="osahulgad"><div class="lab">Veel üks seos • slaidid 22–23 ja 33</div>
<h2>Millele toetub väide „kolmeelemendilisel hulgal on 2³ osahulka”?</h2>
<p>Arv 2³ loendab siin osahulki. Iga elemendi puhul on kaks võimalust: võtta see osahulka või jätta välja. Kolme elemendi puhul saame 2 · 2 · 2 = 8 võimalust.</p>
<div class="card"><label for="subsetN">Hulga H elementide arv</label><div class="row"><input id="subsetN" type="range" min="0" max="3" value="2"><output id="subsetLabel" for="subsetN">2</output></div><div id="subsetDemo" aria-live="polite"></div></div>
<p>Kui küsime, mis lubab rääkida <b>kõigi nende osahulkade hulgast</b>, jõuame astmehulga aksioomini. See on selle konkreetse seose hulgateoreetiline alus. Astmehulga elemendid on osahulgad; Cartesiuse astme elemendid on korteežid. Sama elementide arv ei tee neist samu hulki.</p>
</section>

<section class="sec" id="miks"><div class="lab">Tagasi lähtekohani</div>
<h2>Mida 2³ = 8 meile nüüd ütleb?</h2>
<div class="formula">2³ → korrutamised → liitmised → ühe lisamise sammud → n ∪ {n}</div>
<p>Arvud 0, 1, 2, … on kindlate hulkade nimed. Ühe lisamine on hulgast järgmise hulga moodustamine. Sellele toetub liitmine, liitmisele korrutamine ja korrutamisele astendamine. Vajalikud hulgad ja nende omadused toetuvad juba õpitud aksioomidele.</p>
<p><b>Seepärast saab hulgateooria olla siin käsitletud matemaatika alus:</b> arvud ja tehted saavad tähenduse hulkade kaudu ning nende kohta käivaid põhjendusi saab viia tagasi hulkade omadusteni. Slaidi 75 aritmeetika on selle seose konkreetne näide.</p>
</section>
<footer>Peeter Lorentsi ja Erika Lorentsi esitluse „Hulgad” slaidi 75 selgitus. Kasutatud on ainult enne seda õpitud mõisteid, aksioome ja tulemusi; viited on vastavate selgituste juures.</footer>
'''
p.write_text(head + body + tail, encoding='utf-8')
print('Rewritten from arithmetic back to sets and axioms:', p)
