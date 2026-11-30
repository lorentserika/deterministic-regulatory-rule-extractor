"""Correct omitted short IF conditions and judge denominators from saved NLI.

No NLI or embedding is rerun. V2 contains exactly the existing scores plus
the new condition-not-scored guard and a corrected coverage-issue comparison.
"""
from collections import Counter
import json
from pathlib import Path

import openpyxl
import spacy

from experiment_atomic_claims_20260925 import _IF_THEN, aatomvaited
from run_all_measures_1809_20260925 import source_supported_label

ROOT = Path(__file__).resolve().parent / 'out_verify'
OLD_XLSX = ROOT / 'all_measures_1809_coverage_guarded_20260925.xlsx'
OLD_JSONL = ROOT / 'all_measures_1809_coverage_guarded_20260925.jsonl'
NEW_XLSX = ROOT / 'all_measures_1809_coverage_guarded_v2_20260925.xlsx'
NEW_JSONL = ROOT / 'all_measures_1809_coverage_guarded_v2_20260925.jsonl'


def main():
    wb = openpyxl.load_workbook(OLD_XLSX)
    rows_sheet = wb['Read_1809']
    headers = [c.value for c in rows_sheet[1]]
    col = {name: i + 1 for i, name in enumerate(headers)}
    nlp = spacy.load('en_core_web_trf')
    updated = set()
    for excel_row in range(2, rows_sheet.max_row + 1):
        rule = str(rows_sheet.cell(excel_row, col['llm_rule']).value or '')
        match = _IF_THEN.match(rule)
        if not match:
            continue
        condition = match.group(1).strip()
        if condition and not aatomvaited(condition, nlp):
            rule_id = rows_sheet.cell(excel_row, col['rule_id']).value
            updated.add(rule_id)
            guard_cell = rows_sheet.cell(excel_row, col['atomization_guard'])
            existing = [part for part in str(guard_cell.value or '').split(';') if part]
            if 'condition_not_scored' not in existing:
                guard_cell.value = ';'.join(existing + ['condition_not_scored'])
            rows_sheet.cell(excel_row, col['faithfulness']).value = None

    data = [dict(zip(headers, values)) for values in rows_sheet.iter_rows(
        min_row=2, values_only=True)]
    assert len(data) == 1809 and len({r['rule_id'] for r in data}) == 1809
    assert len(updated) > 0

    summary = wb['Kokkulangevus']
    summary_headers = [c.value for c in summary[1]]
    summary_col = {name: i + 1 for i, name in enumerate(summary_headers)}
    score_columns = {'faithfulness': 'faithfulness', 'ifthen_min': 'ifthen_min',
                     'action_nli': 'action_nli', 'bge_cosine': 'bge_cosine'}
    for excel_row in range(2, summary.max_row + 1):
        metric = str(summary.cell(excel_row, summary_col['mõõdik']).value)
        score_col = next(v for k, v in score_columns.items() if k in metric)
        judge = summary.cell(excel_row, summary_col['hindaja']).value
        threshold = float(summary.cell(excel_row, summary_col['lävi']).value)
        pairs = [(float(r[score_col]) >= threshold, source_supported_label(r[judge]))
                 for r in data if r[score_col] is not None]
        n = len(pairs)
        assert n > 0
        p0 = sum(pred == gold for pred, gold in pairs) / n
        p_pred = sum(pred for pred, _ in pairs) / n
        p_gold = sum(gold for _, gold in pairs) / n
        pe = p_pred*p_gold + (1-p_pred)*(1-p_gold)
        kappa = (p0-pe)/(1-pe) if pe < 1 else float('nan')
        summary.cell(excel_row, summary_col['n']).value = n
        summary.cell(excel_row, summary_col['kokkulangevus']).value = round(p0, 4)
        summary.cell(excel_row, summary_col['kappa']).value = round(kappa, 4)

    evidence = [json.loads(line) for line in OLD_JSONL.open(encoding='utf-8')]
    evidence_by_id = {r['rule_id']: r for r in data}
    assert len(evidence) == len(data)
    for record in evidence:
        current = evidence_by_id[record['rule_id']]
        record['atomization_guard'] = current['atomization_guard'] or ''
        record['faithfulness'] = current['faithfulness']

    wb.save(NEW_XLSX)
    with NEW_JSONL.open('w', encoding='utf-8') as out:
        for record in evidence:
            out.write(json.dumps(record, ensure_ascii=False) + '\n')
    wb.close()
    print('short_condition_guard_rows', len(updated))
    print('new_guards', Counter(r['atomization_guard'] or '' for r in data))
    print('output', NEW_XLSX, NEW_JSONL)


if __name__ == '__main__':
    main()
