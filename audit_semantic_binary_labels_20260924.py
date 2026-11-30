from pathlib import Path
import pandas as pd

ROOT = Path('out_verify')
SAMPLE = ROOT / 'current_1809_nli_validation_sample_20260924.xlsx'
FULL = ROOT / 'current_1809_nli_audit_translated_foreign_nli_final_20260924.xlsx'
OUT = ROOT / 'semantic_binary_label_audit_20260924.xlsx'

s = pd.read_excel(SAMPLE, sheet_name='Valim_60')
f = pd.read_excel(FULL)
assert len(s) == 60 and s.rule_id.is_unique
assert len(f) == 1809 and f.rule_id.is_unique
assert set(s.rule_id) <= set(f.rule_id)
# These are interpretations of comments, not new human labels.
unclear = {19, 35, 36}
negative = {7, 8, 14, 15}
s['comment_interpretation'] = s.sample_order.map(
    lambda i: 'unclear' if i in unclear else 'NOT_OK_general' if i in negative else 'OK')
s['first_metric_label'] = s.comment_interpretation.map(
    {'OK': 'OK', 'NOT_OK_general': 'needs_error_reason', 'unclear': 'needs_clarification'})
s['interpretation_note'] = s.comment_interpretation.map({
    'OK': 'Comment accepts rule; usefulness reservations alone do not imply unsupported content.',
    'NOT_OK_general': 'Explicit negative human verdict; first-metric attribution still needs a specific unsupported claim.',
    'unclear': 'Comment concerns usefulness, synthesis or relevance; does not establish unsupported content unambiguously.'})
for direction in ['source_to_rule', 'rule_to_source']:
    for score in ['entailment', 'contradiction', 'neutral']:
        col = f'{direction}_{score}'
        f['effective_' + col] = f['translated_' + col].combine_first(f[col])
f['effective_nli_status'] = f.translated_nli_status.combine_first(f.nli_status)
f['effective_passage'] = f.translated_best_passage.combine_first(f.best_passage)
f = f.merge(s[['rule_id', 'manual_validation', 'comment_interpretation', 'first_metric_label']],
            on='rule_id', how='left', validate='one_to_one')
f['proposed_first_metric_verdict'] = 'pending'
f['verdict_basis'] = 'NLI uncertainty or contradiction candidate; insufficient to certify unsupported content.'
auto = f.effective_nli_status.eq('supported')
f.loc[auto, 'proposed_first_metric_verdict'] = 'OK'
f.loc[auto, 'verdict_basis'] = 'Provisional automatic support: entailment >= .70, contradiction < .60.'
human = f.first_metric_label.eq('OK')
f.loc[human, 'proposed_first_metric_verdict'] = 'OK'
f.loc[human, 'verdict_basis'] = 'Human sample comment accepts rule.'
needs = f.first_metric_label.isin(['needs_error_reason', 'needs_clarification'])
f.loc[needs, 'proposed_first_metric_verdict'] = 'pending'
f.loc[needs, 'verdict_basis'] = 'Human comment requires first-metric attribution; see sample interpretation.'
summary = pd.crosstab(s.nli_status, s.comment_interpretation).reset_index()
policy = pd.DataFrame([
    ('Target', 'Content unsupported by the source only; judge against the original segment and contextual scope.'),
    ('OK', 'All material claims in the rule have source support; paraphrase and compatible synthesis are allowed.'),
    ('NOT_OK', 'At least one material claim lacks support or contradicts the source; record the claim and relevant source evidence.'),
    ('Other features', 'Usefulness, normativity, document noise and modal-force errors must be tracked separately; may co-occur.'),
    ('Automatic OK candidate', 'Source-to-rule entailment >= .70 and contradiction < .60; provisional, 20/20 reviewed supported rows accepted.'),
    ('Automatic NOT_OK', 'No validated threshold established by this sample. Review is not an error label; contradiction has no sampled human validation.'),
    ('Human comments', '53 interpreted OK, 4 explicit general negatives, 3 ambiguous. General negatives are not automatically hallucinated_content.'),
    ('Validation limitation', '20 examples per NLI group; no contradiction group. Results are sample diagnostics, not population error rates.'),
    ('Method naming', 'BART NLI is a learned semantic model within a hybrid pipeline, not a purely deterministic linguistic analyzer.'),
    ('Next binary decision', 'Resolve negative/ambiguous comments by first-metric reason; for remaining candidates inspect full context and record unsupported component before NOT_OK.'),
], columns=['item', 'definition'])
cols = ['sample_order', 'rule_id', 'llm_rule', 'best_passage', 'nli_status',
        'source_to_rule_entailment', 'source_to_rule_contradiction', 'manual_validation',
        'comment_interpretation', 'first_metric_label', 'interpretation_note']
with pd.ExcelWriter(OUT, engine='openpyxl') as w:
    policy.to_excel(w, sheet_name='Otsustusreegel', index=False)
    summary.to_excel(w, sheet_name='Valimi_kokkuvote', index=False)
    s[cols].to_excel(w, sheet_name='Margendused_60', index=False)
    s.loc[s.sample_order.isin(unclear | negative), cols].to_excel(w, sheet_name='Tapsustada_7', index=False)
    f.to_excel(w, sheet_name='Hinnang_1809', index=False)
    for ws in w.book:
        ws.freeze_panes = 'A2'
        ws.auto_filter.ref = ws.dimensions
print(summary.to_string(index=False))
print(f.proposed_first_metric_verdict.value_counts().to_dict())
print(OUT)
