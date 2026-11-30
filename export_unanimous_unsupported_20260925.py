"""Export exact three-judge source-coverage disagreements without changing input."""
from collections import Counter
from pathlib import Path
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'out_verify'
SOURCE = OUT / 'cascade_deterministic_review.xlsx'
JUDGES = OUT / 'llm_cascade_grok420nr_vs_sonnet46_vs_glm53flash_evidence_bold.xlsx'
TARGET = OUT / 'cascade_deterministic_review_three_unsupported_87_20260925.xlsx'
PREFIXES = ('grok420nr', 'sonnet46', 'glm53flash')

def issues(value):
    return {s.strip() for s in str(value or '').split(';') if s.strip()}

def main():
    judges_book = openpyxl.load_workbook(JUDGES, read_only=True, data_only=True)
    judge_iter = judges_book.active.values
    judge_headers = next(judge_iter)
    judge_rows = {r[0]: dict(zip(judge_headers, r)) for r in judge_iter}
    source_book = openpyxl.load_workbook(SOURCE, data_only=True)
    source_sheet = source_book.active
    headers = [c.value for c in source_sheet[1]]

    book = openpyxl.Workbook()
    summary = book.active
    summary.title = 'Loe_esimesena'
    sheet = book.create_sheet('Kolme_hindaja_uhisosa_87')
    sheet.append(['algfaili_Exceli_rida', *headers,
                  'Grok_hallucinated_content', 'Sonnet_hallucinated_content',
                  'GLM_hallucinated_content', 'hinnangu_lai_rühm'])
    counts = Counter()
    visible_in_original = 0
    for excel_row, record in enumerate(source_sheet.iter_rows(min_row=2, values_only=True), 2):
        row = dict(zip(headers, record))
        judge = judge_rows[row['rule_id']]
        flags = ["hallucinated_content" in issues(judge[f'{name}_issues']) for name in PREFIXES]
        if not all(flags):
            continue
        label = str(row.get('erika hinnang') or '').strip()
        if label == 'kaetud':
            group = 'kaetud_täpselt'
        elif label.lower().startswith(('kaetud', 'ok', 'pole vale')):
            group = 'muu_positiivne_voi_mööndusega'
        else:
            group = 'muu'
        counts[group] += 1
        visible_in_original += not source_sheet.row_dimensions[excel_row].hidden
        sheet.append([excel_row, *record, *flags, group])

    assert sheet.max_row - 1 == 87
    assert visible_in_original == 87
    summary_rows = [
        ('Valik', 'Kõigil kolmel hindajal sisaldab issues väli täpset hallucinated_content koodi.'),
        ('Reegleid', 87),
        ('Sõna-sõnalt kaetud', counts['kaetud_täpselt']),
        ('Muud positiivsed või mööndustega positiivsed', counts['muu_positiivne_voi_mööndusega']),
        ('Positiivsed kokku laias tähenduses', counts['kaetud_täpselt'] + counts['muu_positiivne_voi_mööndusega']),
        ('Ebaselge', sum(1 for row in sheet.iter_rows(min_row=2, values_only=True) if str(row[12]).strip().lower() == 'ebaselge')),
        ('Ülejäänud märgendid', counts['muu']),
        ('Algne 161 rea filter', 'Sonnet ja GLM semantic_ok = FALSE; Groki issues sisaldab hallucinated_content. See on laiem kui kolme konkreetse lipu ühisosa.'),
        ('Algandmed', 'Algset Excelit ega kasutaja märgendeid ei muudeta.'),
        ('Sisuline läbivaatus', 'Seitsme juhtumi otsus on nüüd algfailis: 1 kaetud, 5 ebaselge, 1 not ok. Vaata lahtreid L74, L132, L147, L181, L193, L917 ja L919.'),
    ]
    for r in summary_rows: summary.append(r)
    for ws in book:
        ws.freeze_panes = 'B2' if ws == sheet else 'A2'
        ws.auto_filter.ref = ws.dimensions
        for c in ws[1]:
            c.font = Font(bold=True, color='FFFFFF')
            c.fill = PatternFill('solid', fgColor='24476B')
    summary.column_dimensions['A'].width = 44
    summary.column_dimensions['B'].width = 115
    sheet.column_dimensions['A'].width = 22
    for col in range(2, sheet.max_column + 1):
        sheet.column_dimensions[openpyxl.utils.get_column_letter(col)].width = 25
    for name in ('evidence_sentence', 'llm_rule', 'erika hinnang', 'grok', 'sonnet', 'glm', 'allikas_ülevaatuseks'):
        try:
            col = 2 + headers.index(name)
        except ValueError:
            continue
        sheet.column_dimensions[openpyxl.utils.get_column_letter(col)].width = 60 if name != 'erika hinnang' else 40
    for row in sheet.iter_rows(min_row=2):
        sheet.row_dimensions[row[0].row].height = 62
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical='top')
        row[-1].fill = PatternFill('solid', fgColor={
            'kaetud_täpselt': 'D9EAD3',
            'muu_positiivne_voi_mööndusega': 'E2F0D9',
            'muu': 'FFFFFF'}[row[-1].value])
    book.save(TARGET)
    source_book.close(); judges_book.close()
    print(TARGET)
    print(dict(counts))

if __name__ == '__main__':
    main()
