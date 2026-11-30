from pathlib import Path

p = Path('.deploy_tehted_hulgateoorias_20261113/index.html')
s = p.read_text(encoding='utf-8')
start = s.index('<h2>Miks see on just ühe lisamine?</h2>')
end = s.index('</section>', start)
s = s[:start] + '''<h2>Kuidas kahest elemendist saab kolm?</h2>
  <p>Meil on juba olemas hulk <span class="m">{∅, {∅}}</span>, mille lühinimi on <b>2</b>. Selle sees on kaks elementi: tühi hulk <span class="m">∅</span> ja üht tühja hulka sisaldav hulk <span class="m">{∅}</span>.</p>
  <p>Kolme elemendiga hulga saamiseks jätame mõlemad alles ja lisame <b>ühe uue elemendi: kogu senise hulga {∅, {∅}}</b>. See sobib uueks elemendiks, sest ta erineb mõlemast senisest elemendist.</p>
  <div class="card">
    <h3 style="margin-top:0">Vaata, mis läheb tulemusse</h3>
    <div class="tablewrap"><table>
      <tr><th>Kust elemendid tulevad?</th><th>Millised elemendid võtame?</th><th>Mitu elementi?</th></tr>
      <tr><td>Senisest hulgast <span class="m">{∅, {∅}}</span></td><td><span class="m">∅</span> ja <span class="m">{∅}</span></td><td>kaks</td></tr>
      <tr><td>Lisatavast üksikhulgast <span class="m">{{∅, {∅}}}</span></td><td><span class="m">{∅, {∅}}</span> tervikuna</td><td>üks</td></tr>
    </table></div>
    <p><b>Ühend võtab mõlema hulga vahetud elemendid ja paneb need ühte hulka.</b> Elemendiks olevaid hulki ei võeta omakorda osadeks.</p>
    <div class="big">{∅, {∅}} ∪ {{∅, {∅}}} = {∅, {∅}, {∅, {∅}}}</div>
    <p>Tulemuse kolm elementi on eraldi välja tooduna:</p>
    <div class="fns"><span>∅ &nbsp; ehk 0</span><span>{∅} &nbsp; ehk 1</span><span>{∅, {∅}} &nbsp; ehk 2</span></div>
    <p>Seega on tulemuse lühikuju <b class="m">3 = {0, 1, 2}</b>. Senise hulga lühikuju oli <b class="m">2 = {0, 1}</b>.</p>
  </div>
  <div class="callout"><b>Milleks on paremal veel üks paar looksulge?</b><p>Hulk <span class="m">{∅, {∅}}</span> sisaldab kaht elementi. Aga hulk <span class="m">{{∅, {∅}}}</span> sisaldab ainult üht: kogu eelmist hulka. Need välimised looksulud võimaldavad lisada senise hulga <em>ühe tervikliku elemendina</em>.</p></div>
  <h3>Millised aksioomid need sammud lubavad?</h3>
  <p>Aksioomid tagavad, et kirjeldatud uued hulgad on olemas. Nende ülesanded on erinevad:</p>
  <ol>
    <li><b>Paariaksioom lubab olemasolevaid hulki võtta uue hulga elementideks.</b> Üldiselt annab see hulga {a, b}. Kui valime mõlemal korral sama hulga, saame {a, a} = {a}: korduvat elementi loendatakse hulgas ainult üks kord. Nii saame senise hulga <span class="m">{∅, {∅}}</span> ümber lisada looksulud ja moodustada üksikhulga <span class="m">{{∅, {∅}}}</span>.</li>
    <li><b>Ühendiaksioom lubab koguda hulkade vahetud elemendid ühte hulka.</b> Ülal võtsime esimesest hulgast kaks elementi ja teisest ühe uue elemendi. Seepärast on tulemuses kolm elementi.</li>
  </ol>
  <details><summary>Miks mainitakse formaalses tuletuses paariaksioomi kaks korda?</summary>
    <p>Ühendiaksioom on sõnastatud ühe hulkade hulga kohta. Seepärast tuleb kaks ühendatavat hulka esmalt panna ühte kogumisse. See on tehniline vahesamm, mis ei muuda ülal näidatud ühendit.</p>
    <p>Tähistame loetavuse huvides <span class="m">A = {∅, {∅}}</span> ja <span class="m">B = {{∅, {∅}}}</span>.</p>
    <ol><li>Esimene paariaksioomi kasutus andis üksikhulga B = {A}.</li><li>Teine paariaksioomi kasutus annab kogumi C = {A, B}. Selle kaks elementi on ühendatavad hulgad.</li><li>Ühendiaksioom annab hulga ∪C: sinna kuulub iga objekt, mis on A või B element. Ülal kirjutasime selle tehte kahe hulga vahele märgiga ∪.</li></ol>
    <p>Paariaksioom <b>koondab hulgad elementideks</b>; ühendiaksioom <b>kogub nende hulkade elemendid kokku</b>. Kummalgi on oma roll.</p>
  </details>
  <p><b>Miks kasvab suurus täpselt ühe võrra?</b> Vanad elemendid jäävad alles ning lisame ainult ühe uue elemendi. Näites ei ole lisatav <span class="m">{∅, {∅}}</span> võrdne ei elemendiga ∅ ega elemendiga {∅}. Üldiselt sisaldab von Neumanni arv kõiki varasemaid arve; ta ise nende hulgas veel ei ole.</p>
  <p>Just seda sammu nimetame <b>järglase võtmiseks</b>. Esmalt ehitame järglase hulkade abil. Hiljem defineeritud liitmise puhul on selle sammu arvuline tähendus „liida üks“.</p>

''' + s[end:]
p.write_text(s,encoding='utf-8')
print('Successor explanation replaced.')
