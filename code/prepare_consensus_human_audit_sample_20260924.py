"""Probability sample of remaining triple-not-ok rules plus unresolved prior rows."""
from pathlib import Path
import pandas as pd

ROOT=Path('out_verify')
OUT=ROOT/'consensus_notok_targeted_human_sample_20260924.xlsx'
SEED=20260924
SAMPLE_N=40
review=pd.read_excel(ROOT/'cascade_deterministic_review.xlsx')
all3=review[review.judges_not_ok.eq(3)].copy()
assert len(all3)==246 and all3.rule_id.is_unique
done=all3[all3['erika hinnang'].notna()].copy()
remaining=all3[all3['erika hinnang'].isna()].copy()
assert len(done)==78 and len(remaining)==168
unresolved=done[done['erika hinnang'].eq('evidence puudub')].copy()
sample=remaining.sample(n=SAMPLE_N,random_state=SEED).copy()
assert len(unresolved)==17 and not set(unresolved.rule_id)&set(sample.rule_id)
nli=pd.read_excel(ROOT/'current_1809_nli_audit_recovered_nli_20260924.xlsx',
                  usecols=['rule_id','best_passage','source_segment','nli_status'])
assert nli.rule_id.is_unique
def enrich(df,group):
    d=df[['rule_id','llm_rule','evidence_sentence','erika hinnang','grok','sonnet','glm']].copy()
    d=d.merge(nli,on='rule_id',how='left',validate='one_to_one')
    d.insert(0,'review_group',group)
    d['source_segment_excerpt']=d.source_segment.fillna('').str.slice(0,5000)
    d['source_segment_excel_truncated']=d.source_segment.fillna('').str.len().ge(32767)
    d['rulebase_validity']=''
    d['failure_type_or_reason']=''
    d['needs_more_source_context']=''
    d=d.drop(columns='source_segment')
    return d
todo=pd.concat([enrich(unresolved,'earlier_evidence_missing_all_17'),
                enrich(sample,'random_remaining_40')],ignore_index=True)
todo.insert(0,'review_order',range(1,len(todo)+1))
assert len(todo)==57 and todo.rule_id.is_unique
summary=pd.DataFrame([
    ('Triple LLM not_ok population',246),
    ('Previously commented rows, nonrandom consecutive selection',78),
    ('Previously unresolved missing-evidence rows to finish',17),
    ('Remaining unannotated population',168),
    ('Random sample of remaining',SAMPLE_N),
    ('Random sample fraction of remaining',round(SAMPLE_N/168,4)),
    ('Manual reviews in this worklist',len(todo)),
    ('Random seed',SEED),
],columns=['metric','value'])
notes=pd.DataFrame([
    ('Primary verdict','rulebase_validity: valid / invalid / uncertain. Valid means a meaningful in-scope rule faithfully formed from the source; simple navigation or document links are invalid for this study.'),
    ('Separate error kind','failure_type_or_reason: descriptive_source / navigation_only / invented_condition / wrong_modality / unsupported_content / wrong_span / other / unclear. Multiple reasons allowed.'),
    ('Source evidence','best_passage is a retrieval aid, not the whole source. Check source_segment_excerpt if the passage is missing or suspicious. Mark needs_more_source_context=yes when neither is sufficient.'),
    ('Sampling','40 rows selected with a fixed random seed from 168 unannotated triple-not-ok rows. The 17 earlier missing-evidence rows are a complete unresolved stratum.'),
    ('Estimate','Because the earlier 78 rows were not random, treat them as a census after all 17 are resolved; estimate the remaining 168 using the random 40 with weight 168/40=4.2.'),
    ('Formula','Estimated valid count among 246 = valid among earlier 78 + 168*(valid among random 40/40). Exclude or bound uncertain answers explicitly.'),
    ('Precision','Estimate is conditional on triple-not-ok subset and this scope definition, not overall cascade precision or recall.'),
    ('Automation','Deterministic checks are review signals, not definitive labels: current validation reports high false-positive rates.'),
],columns=['item','instruction'])
with pd.ExcelWriter(OUT,engine='openpyxl') as w:
    summary.to_excel(w,sheet_name='Kokkuvote',index=False)
    todo.to_excel(w,sheet_name='Margendamiseks_57',index=False)
    todo[todo.review_group.eq('earlier_evidence_missing_all_17')].to_excel(w,sheet_name='Puuduv_toend_17',index=False)
    todo[todo.review_group.eq('random_remaining_40')].to_excel(w,sheet_name='Juhuvalim_40',index=False)
    notes.to_excel(w,sheet_name='Juhend',index=False)
    for ws in w.book:
        ws.freeze_panes='A2'
        ws.auto_filter.ref=ws.dimensions
print(summary.to_string(index=False))
print(OUT)
