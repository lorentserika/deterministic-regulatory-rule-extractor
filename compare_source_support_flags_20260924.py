"""Compare exact hallucinated_content tags with NLI; do not equate review with error."""
from pathlib import Path
import pandas as pd

ROOT = Path('out_verify')
OUT = ROOT / 'source_support_llm_nli_comparison_20260924.xlsx'
n = pd.read_excel(ROOT / 'current_1809_nli_audit_translated_foreign_nli_final_20260924.xlsx')
l = pd.read_excel(ROOT / 'cascade_deterministic_manual_review_semantic_20260923_215325.xlsx', sheet_name='LLM_toorandmed')
h = pd.read_excel(ROOT / 'cascade_deterministic_review.xlsx')
s = pd.read_excel(ROOT / 'current_1809_nli_validation_sample_20260924.xlsx', sheet_name='Valim_60')
for df in [n,l,h,s]:
    assert df.rule_id.is_unique
assert len(n)==1809 and set(n.rule_id)==set(l.rule_id)==set(h.rule_id)
for col in ['nli_status','best_passage','source_to_rule_entailment','source_to_rule_contradiction','source_to_rule_neutral']:
    n['effective_'+col] = n['translated_'+col].combine_first(n[col])
base = n[['rule_id','llm_rule'] + [c for c in n if c.startswith('effective_')]].merge(
    l[['rule_id','judged_text','stratum'] + [c for c in l if c.endswith(('_issues','_reason','_verdict'))]],
    on='rule_id',validate='one_to_one')
assert base.llm_rule.str.strip().eq(base.judged_text.str.strip()).all(), 'Different rule versions'
base = base.merge(h[['rule_id','erika hinnang','D1','D1_tõendid']],on='rule_id',validate='one_to_one')
base = base.merge(s[['rule_id','manual_validation','uus']].rename(columns={'uus':'sample_latest_comment'}),on='rule_id',how='left',validate='one_to_one')
base['human_metric_specific_verdict'] = 'not_adjudicated'
# General human not_ok and suitability comments do not identify unsupported-content errors.
statuses = ['supported','possible_support','review','contradiction']
summaries, crosses = [], []
for name,prefix in [('Grok','grok420nr'),('Sonnet','sonnet46'),('GLM-5.3-Flash','glm53flash')]:
    tag = prefix+'_hallucinated_content'
    base[tag] = base[prefix+'_issues'].fillna('').map(lambda x: 'hallucinated_content' in {t.strip() for t in x.split(';')})
    flag = base[tag]
    row = {'LLM':name,'N':len(base),'LLM_flagged':int(flag.sum()),'LLM_flagged_pct':100*flag.mean()}
    for status in statuses:
        mask=base.effective_nli_status.eq(status)
        row[status]=int((flag & mask).sum())
        for flag_value in [True,False]:
            crosses.append({'LLM':name,'hallucinated_content':flag_value,'NLI_status':status,
                            'count':int((flag.eq(flag_value)&mask).sum())})
    row['joint_contradiction_pct_of_LLM_flags']=100*row['contradiction']/row['LLM_flagged']
    assert sum(row[k] for k in statuses)==row['LLM_flagged']
    summaries.append(row)
summary=pd.DataFrame(summaries)
flags=[c for c in base if c.endswith('_hallucinated_content')]
base['LLM_unsupported_votes']=base[flags].sum(axis=1)
notes=pd.DataFrame([
    ('Scope','1809 identical rule IDs and identical judged rule texts; descriptive unweighted sample counts.'),
    ('LLM metric','Exact issue tag hallucinated_content, not overall not_ok. Multiple issue tags per rule are allowed.'),
    ('NLI data','Historical NLI results with the two corrected foreign-language results overlaid. Context-length experiment does not replace historical results.'),
    ('supported','Source-to-rule entailment >= .70 and contradiction < .60; automatic support, not human-certified correctness.'),
    ('possible_support','Entailment >= .45 and < .70 with contradiction < .60; uncertainty.'),
    ('review','Entailment < .45 and contradiction < .60; uncertainty, NOT an unsupported-content error verdict.'),
    ('contradiction','Contradiction >= .60; model-detected contradiction candidate, not confirmed human error.'),
    ('Human labels','Latest comments copied verbatim; general not_ok, unsuitable-rule and missing-evidence comments are not mapped to hallucinated_content.'),
    ('Deterministic D1','Raw D1 and evidence copied for inspection only. No validated mapping from raw D1 to confirmed first-metric error.'),
    ('Interpretation','Intersection with contradiction is only overlapping flags. It is not confirmed error count, precision or recall. Absence of a tag does not prove support.'),
    ('Prior comparison','Supersedes the earlier review+contradiction proxy for error overlap; review must not be treated as an error.'),
],columns=['item','description'])
with pd.ExcelWriter(OUT,engine='openpyxl') as w:
    summary.to_excel(w,sheet_name='LLM_lipp_vs_NLI',index=False)
    pd.DataFrame(crosses).to_excel(w,sheet_name='Koik_ristloendused',index=False)
    base.to_excel(w,sheet_name='Reeglid_1809',index=False)
    for name,prefix in [('Grok','grok420nr'),('Sonnet','sonnet46'),('GLM','glm53flash')]:
        base.loc[base[prefix+'_hallucinated_content']].to_excel(w,sheet_name=name+'_leiud',index=False)
    base.loc[base[flags].any(axis=1)&base.effective_nli_status.eq('contradiction')].to_excel(w,sheet_name='Uhised_vastuolulipud',index=False)
    notes.to_excel(w,sheet_name='Selgitused',index=False)
    for ws in w.book:
        ws.freeze_panes='A2'
        ws.auto_filter.ref=ws.dimensions
print(summary.to_string(index=False))
print('NLI totals',base.effective_nli_status.value_counts().to_dict())
print('Unique overlapping contradiction candidates',len(base.loc[base[flags].any(axis=1)&base.effective_nli_status.eq('contradiction')]))
print(OUT)
