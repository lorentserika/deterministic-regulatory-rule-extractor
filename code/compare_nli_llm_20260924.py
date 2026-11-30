from pathlib import Path
import pandas as pd

NLI = Path('out_verify/current_1809_nli_audit_recovered_nli_20260924.xlsx')
NLI_FOREIGN = Path('out_verify/current_1809_nli_audit_translated_foreign_nli_final_20260924.xlsx')
LLM = Path('out_verify/cascade_deterministic_manual_review_semantic_20260923_215325.xlsx')
OUT = Path('out_verify/current_1809_nli_vs_llm_comparison_20260924.xlsx')

n = pd.read_excel(NLI)
nf = pd.read_excel(NLI_FOREIGN, usecols=['rule_id', 'translated_nli_status', 'translated_best_passage',
                                           'translated_source_to_rule_entailment',
                                           'translated_source_to_rule_contradiction'])
l = pd.read_excel(LLM, sheet_name='LLM_toorandmed')

def llm_group(row):
    v = int(row['not_ok_votes'])
    if v == 0:
        return 'all_ok'
    if v == 3:
        return 'all_not_ok'
    return 'mixed'

base = n[['rule_id', 'nli_status', 'source_to_rule_entailment',
          'source_to_rule_contradiction', 'source_to_rule_neutral',
          'passage_source', 'nli_note']].copy()
base = base.merge(l[['rule_id', 'grok420nr_verdict', 'sonnet46_verdict',
                     'glm53flash_verdict', 'not_ok_votes', 'valid_judge_votes',
                     'judge_triple', 'grok420nr_issues', 'sonnet46_issues',
                     'glm53flash_issues']], on='rule_id', how='left')
base['llm_group'] = base.apply(llm_group, axis=1)
base = base.merge(nf, on='rule_id', how='left')
mask = base['translated_nli_status'].notna()
base.loc[mask, 'nli_status'] = base.loc[mask, 'translated_nli_status']
base.loc[mask, 'source_to_rule_entailment'] = base.loc[mask, 'translated_source_to_rule_entailment']
base.loc[mask, 'source_to_rule_contradiction'] = base.loc[mask, 'translated_source_to_rule_contradiction']
base['nli_llm_agreement_simple'] = ((base['llm_group'] == 'all_ok') & (base['nli_status'] == 'supported')) | ((base['llm_group'] == 'all_not_ok') & (base['nli_status'].isin(['review', 'contradiction'])))

cross = pd.crosstab(base['llm_group'], base['nli_status']).reset_index()
summary = pd.DataFrame([
    {'metric': 'rows_compared', 'value': len(base)},
    {'metric': 'NLI_supported', 'value': int((base.nli_status == 'supported').sum())},
    {'metric': 'NLI_possible_support', 'value': int((base.nli_status == 'possible_support').sum())},
    {'metric': 'NLI_review', 'value': int((base.nli_status == 'review').sum())},
    {'metric': 'NLI_contradiction', 'value': int((base.nli_status == 'contradiction').sum())},
    {'metric': 'LLM_all_ok', 'value': int((base.llm_group == 'all_ok').sum())},
    {'metric': 'LLM_mixed', 'value': int((base.llm_group == 'mixed').sum())},
    {'metric': 'LLM_all_not_ok', 'value': int((base.llm_group == 'all_not_ok').sum())},
    {'metric': 'all_ok_and_supported', 'value': int(((base.llm_group == 'all_ok') & (base.nli_status == 'supported')).sum())},
    {'metric': 'all_not_ok_and_review_or_contradiction', 'value': int(((base.llm_group == 'all_not_ok') & (base.nli_status.isin(['review', 'contradiction']))).sum())},
])

# First publication metric: content unsupported by source = hallucinated_content.
# Deterministic proxy used here is conservative NLI failure: review or contradiction.
det_mask = base['nli_status'].isin(['review', 'contradiction'])
pair_rows = []
for model, col in [('Grok', 'grok420nr_issues'), ('Sonnet', 'sonnet46_issues'), ('GLM-5.3-Flash', 'glm53flash_issues')]:
    llm_mask = base[col].fillna('').str.contains('hallucinated_content')
    inter = llm_mask & det_mask
    union = llm_mask | det_mask
    pair_rows.append({
        'LLM': model,
        'LLM_unsupported_count': int(llm_mask.sum()),
        'LLM_rate_percent': round(llm_mask.mean() * 100, 2),
        'deterministic_NLI_review_or_contradiction_count': int(det_mask.sum()),
        'intersection_count': int(inter.sum()),
        'intersection_rate_of_all_percent': round(inter.mean() * 100, 2),
        'intersection_rate_within_LLM_percent': round(inter.sum() / llm_mask.sum() * 100, 2),
        'Jaccard_percent': round(inter.sum() / union.sum() * 100, 2),
        'definition': 'LLM hallucinated_content ∩ NLI(review or contradiction)',
    })
pairs = pd.DataFrame(pair_rows)

with pd.ExcelWriter(OUT, engine='openpyxl') as w:
    base.to_excel(w, sheet_name='row_comparison', index=False)
    cross.to_excel(w, sheet_name='crosstab', index=False)
    summary.to_excel(w, sheet_name='summary', index=False)
    pairs.to_excel(w, sheet_name='first_metric_pairs', index=False)
print(f'Saved: {OUT}')
print(cross.to_string(index=False))
