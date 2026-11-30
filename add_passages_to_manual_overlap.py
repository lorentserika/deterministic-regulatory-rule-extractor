from pathlib import Path
from datetime import datetime
from copy import copy
import shutil
import openpyxl
from openpyxl.styles import Alignment

root = Path('out_verify')
path = root / 'source_support_llm_nli_comparison_20260924.xlsx'
wb = openpyxl.load_workbook(path)
ws = wb['Uhised_vastuolulipud']
headers = {c.value: c.column for c in ws[1]}
original = {ws.cell(r, headers['rule_id']).value: {k: ws.cell(r,c).value for k,c in headers.items()}
            for r in range(2,ws.max_row+1)}
srcwb = openpyxl.load_workbook(root / 'current_1809_nli_audit_translated_foreign_nli_final_20260924.xlsx', read_only=True, data_only=True)
srcws=srcwb.active
rows=srcws.iter_rows(values_only=True)
sh=next(rows)
sources={r[sh.index('rule_id')]: r[sh.index('source_segment')] for r in rows}
assert all(sources.get(rid) for rid in original)
backup=path.with_name(path.stem + '_before_passages_' + datetime.now().strftime('%Y%m%d_%H%M%S') + '.xlsx')
shutil.copy2(path,backup)
# Insert visible review text directly after the rule. Existing human columns stay intact.
ws.insert_cols(3,2)
for col,name in [(3,'passage'),(4,'lähtesegment')]:
    ws.cell(1,col,name)
    ws.cell(1,col)._style=copy(ws.cell(1,2)._style)
for r in range(2,ws.max_row+1):
    rid=ws.cell(r,1).value
    ws.cell(r,3,original[rid]['effective_best_passage'])
    ws.cell(r,4,sources[rid])
    for c in [2,3,4]: ws.cell(r,c).alignment=Alignment(wrap_text=True,vertical='top')
    ws.row_dimensions[r].height=140
ws.column_dimensions['B'].width=65
ws.column_dimensions['C'].width=85
ws.column_dimensions['D'].width=85
ws.freeze_panes='C2'
ws.auto_filter.ref=ws.dimensions
wb.save(path)
check=openpyxl.load_workbook(path)
cw=check[ws.title]
ch={c.value:c.column for c in cw[1]}
for r in range(2,cw.max_row+1):
    rid=cw.cell(r,1).value
    for key,value in original[rid].items():
        assert cw.cell(r,ch[key]).value==value,(rid,key)
    assert cw.cell(r,ch['passage']).value
    assert cw.cell(r,ch['lähtesegment']).value==sources[rid]
print('Updated:',path)
print('Preserved all existing cell values; added passage and source for',len(original),'rules.')
print('Backup:',backup)
