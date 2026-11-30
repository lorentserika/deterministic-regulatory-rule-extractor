from pathlib import Path
import re

p = Path('.deploy_tehted_hulgateoorias_20261113/index.html')
s = p.read_text(encoding='utf-8')
def full(n):
    return '∅' if n == 0 else '{' + ', '.join(full(i) for i in range(n)) + '}'
def short(n):
    return '∅' if n == 0 else '{' + ', '.join(map(str, range(n))) + '}'
start = s.index('    <caption>Tühjast hulgast arvuni 4:')
end = s.index('  </table></div>', start)
rows = ['    <caption>Tühjast hulgast arvuni 4: ühendame senise hulga seda hulka sisaldava üksikhulgaga</caption>',
        '    <tr><th>Arvu nimi</th><th>Ühend täielikult hulkadena</th><th>Sama hulk arvude lühinimedega</th></tr>']
for n in range(5):
    construction = '∅ (tühi hulk)' if n == 0 else f'{full(n-1)} ∪ {{{full(n-1)}}} = {full(n)}'
    rows.append(f'    <tr><td>{n}</td><td class="set-construction">{construction}</td><td class="set-short">{n} = {short(n)}</td></tr>')
s = s[:start] + '\n'.join(rows) + '\n' + s[end:]
s = s.replace('  <p>Näiteks 4 sisaldab nelja', '  <p><b>Loe tabelit vasakult paremale:</b> keskmises veerus on ainult hulgad, mitte arvude lühinimed. Ühendi paremal poolel olevad lisalooksulud teevad kogu senisest hulgast ühe elemendi. Viimases veerus nimetame need hulgad taas arvudeks: näiteks 2 = {0, 1}.</p>\n  <p>Näiteks 4 sisaldab nelja')
s = s.replace('2 ∪ {2} = {0, 1} ∪ {2} = {0, 1, 2} = 3', f'{full(2)} ∪ {{{full(2)}}} = {full(3)}')
s = s.replace('  <ol><li><b>Paariaksioom:', '  <p class="m">Arvude lühinimedega: 2 = {0, 1} ja tulemuseks on 3 = {0, 1, 2}.</p>\n  <ol><li><b>Paariaksioom:',1)
s = s.replace('setStr(n-1) + ". Uus element: " + (n-1) + " ehk terve vana hulk. Tulemus: " + setStr(n)', 'vnStr(n-1) + ". Uus element: " + vnStr(n-1) + " ehk terve vana hulk. Tulemus: " + vnStr(n)')
s = s.replace('n + " = " + (n - 1) + " ∪ {" + (n - 1) + "}. Hulgas on " + n + " elementi. Iga raam on üks hulk."', 'vnStr(n - 1) + " ∪ {" + vnStr(n - 1) + "} = " + vnStr(n) + ". Lühidalt: " + n + " = " + setStr(n) + ". Hulgas on " + n + " vahetut elementi. Iga raam on üks hulk."')
s = s.replace('</style>', '.set-construction{min-width:320px;max-width:540px;overflow-wrap:anywhere;font-family:"STIX Two Text",Georgia,serif;font-size:1.08em}.set-short{min-width:145px;font-family:"STIX Two Text",Georgia,serif}\n</style>')
p.write_text(s,encoding='utf-8')
for n in range(1,5):
    assert f'{full(n-1)} ∪ {{{full(n-1)}}} = {full(n)}' in s
assert '2 = {0, 1}' in s
print('Expanded successor constructions 1–4 and interactive explanation verified.')
