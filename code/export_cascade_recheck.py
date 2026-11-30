"""Add completed recheck results to a COPY of the human-review workbook."""
from collections import Counter
from copy import copy
from datetime import datetime
import hashlib
import json
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'out_verify/cascade_unassessed_recheck'
BASE = ROOT / 'out_verify/cascade_deterministic_manual_review_20260923_205148.xlsx'


def main():
    provenance = json.loads((DATA / 'provenance.json').read_text(encoding='utf8'))
    fingerprint = hashlib.sha256(json.dumps(provenance, sort_keys=True).encode()).hexdigest()
    for name, digest in provenance.items():
        assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == digest, f'Input changed: {name}'
    items = {}
    for line in (DATA / 'results.jsonl').read_text(encoding='utf8').splitlines():
        item = json.loads(line)
        if item['adapter_sha256'] == fingerprint:
            items[item['rule_id']] = item
    assert len(items) == 451, f'Incomplete run: {len(items)}/451'
    base_hash = hashlib.sha256(BASE.read_bytes()).hexdigest()
    book = load_workbook(BASE)
    original = {ws.title: list(ws.values) for ws in book}
    sheet = book['Ülevaatus_1809']
    old_columns = sheet.max_column
    ids = {sheet.cell(r, 1).value: r for r in range(2, sheet.max_row+1)}
    assert set(items) <= set(ids)
    columns = ['korduskontroll_seis', 'korduskontroll_piirang', 'korduskontroll_ulatus',
               'korduskontroll_toorstaatus', 'korduskontroll_lipud',
               'korduskontroll_agent', 'korduskontroll_tingimus', 'korduskontroll_tegevus',
               'korduskontroll_modaalsus']
    for d in range(5):
        columns.extend([f'korduskontroll_D{d}', f'korduskontroll_D{d}_tõendid'])
    columns += ['korduskontroll_viga']
    detail = book.create_sheet('Korduskontroll_451')
    detail.append(['rule_id', 'vana_staatus'] + columns)
    for i, name in enumerate(columns, old_columns+1):
        sheet.cell(1, i, name)
    for rid, item in items.items():
        risk = item.get('risk') or {}
        acceptance = (risk.get('comparison') or {}).get('deterministic_acceptance') or {}
        partial = item['run_status'] == 'partial'
        label = {'partial': 'OSALINE: struktuurne analüüs tehtud; D2/D4 käsitsi',
                 'assessed': 'ANALÜÜSITUD: toorlipud vajavad kinnitamist',
                 'error': 'TEHNILINE VIGA: käsitsi kontroll'}[item['run_status']]
        limitations = 'Parafraaside D1–D3 valelippude risk säilib. Kogu segment ei tõenda automaatselt komponentide õiget seost. '
        if partial:
            limitations += ('THEN-osa säilitati tegevusena tervikuna; agenti ega modaalsust ei oletatud. '
                            'D2 ja D4 toorstaatused ei ole usaldusväärne lõppotsus: kontrolli neid käsitsi. '
                            'Struktuurne lahutus ei tõesta, et lause on normatiivne.')
        else:
            limitations += 'Modaali sisaldav reegel anti analüsaatorile sama adapteriga nagu algjooksus; leidude paikapidavus vajab inimhinnangut.'
        components = item.get('components') or {}
        values = [label, limitations, 'LLM-auditi kogu lähtesegment', acceptance.get('status'),
                  '; '.join(sorted(risk.get('flags') or []))]
        values += [(components.get(k) or {}).get('text') for k in ('agent', 'condition', 'action', 'modal')]
        criteria = acceptance.get('criteria') or {}
        by_dim = {k.split('_')[0]: v for k,v in criteria.items()}
        for d in range(5):
            criterion = by_dim.get(f'D{d}', {})
            values += [criterion.get('status'), '; '.join(map(str, criterion.get('evidence') or []))]
        values += [item.get('traceback')]
        detail.append([rid, item['old_status']] + values)
        detail.cell(detail.max_row, 1).hyperlink = f"#'Ülevaatus_1809'!A{ids[rid]}"
        detail.cell(detail.max_row, 1).style = 'Hyperlink'
        for i, value in enumerate(values, old_columns+1):
            c = sheet.cell(ids[rid], i, value)
            if isinstance(value, str):
                assert len(value) <= 32767
                c.data_type = 's'
            c.alignment = Alignment(wrap_text=True, vertical='top')
        sheet.cell(ids[rid], old_columns+1).fill = PatternFill('solid', fgColor='FFF2CC' if partial else 'DDEBF7')
    for ws in (sheet, detail):
        ws.auto_filter.ref = ws.dimensions
        ws.freeze_panes = 'E2' if ws is sheet else 'C2'
        for c in ws[1]:
            c.font = Font(bold=True, color='FFFFFF')
            c.fill = PatternFill('solid', fgColor='305496')
        for col in range(old_columns+1 if ws is sheet else 1, ws.max_column+1):
            ws.column_dimensions[get_column_letter(col)].width = 32
    guide = book['Juhend']
    book.move_sheet(detail, offset=1-book.index(detail))
    guide.append(['Korduskontroll', '451 varem hindamata rea uus analüüs on lisatud parempoolsetesse korduskontroll_* veergudesse ja eraldi lehele Korduskontroll_451. Algsed staatused/ülevaatusrühmad on ajaloolised ja säilitatud muutmata.'])
    guide.append(['Osaline hinnang', 'Osaline tähendab, et struktuursed komponendid edastati analüsaatorile ilma direktiivsuse väravata; puuduv agent või modaalsus ei ole oletuslikult täidetud. D2/D4 ja normatiivne tähendus vajavad käsitsi kontrolli.'])
    counts = Counter(item['run_status'] for item in items.values())
    guide.append(['Korduskontrolli loend', json.dumps(dict(counts), ensure_ascii=False)])
    guide.append(['Tehniline parandus', 'IF/THEN/ELSE regexi grupp else_action on nüüd olemas ka väikeste/segatud tähtedega märksõnade korral. Parandus on ainult kordusjooksu mälus, külmutatud lähtekood puutumata.'])
    out = BASE.with_name('cascade_deterministic_manual_review_rechecked_' + datetime.now().strftime('%Y%m%d_%H%M%S') + '.xlsx')
    assert hashlib.sha256(BASE.read_bytes()).hexdigest() == base_hash, 'Human review changed during export'
    book.save(out)
    check = load_workbook(out, read_only=True, data_only=True)
    for title, values in original.items():
        actual = list(check[title].values)
        if title == 'Ülevaatus_1809':
            assert [r[:old_columns] for r in actual] == values
        elif title == 'Juhend':
            assert actual[:len(values)] == values
        else:
            assert actual == values
    assert check['Korduskontroll_451'].max_row == 452
    assert hashlib.sha256(BASE.read_bytes()).hexdigest() == base_hash
    print(out)
    print(dict(counts))
    print('Verified: all original values and human-review cells unchanged.')


if __name__ == '__main__':
    main()
