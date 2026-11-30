from pathlib import Path
import pandas as pd

ROOT=Path('out_verify')
OUT=ROOT/'navigation_and_gold_label_conflicts_20260924.xlsx'
review=pd.read_excel(ROOT/'cascade_deterministic_review.xlsx')
nav=review[review['erika hinnang'].eq('ok, suunamine')][
    ['rule_id','llm_rule','evidence_sentence','erika hinnang','grok','sonnet','glm','judges_not_ok']].copy()
nav['proposed_rulebase_verdict']='not_ok_navigation_only'
nav['proposed_source_support_verdict']='separate_review'
nav['reason']='Address, document or website routing is not an in-scope decision rule; source may still support the wording.'
gold=pd.read_csv('gold/human_60_support_labels.csv')
conflict=gold[gold['uus'].eq('not') & gold.first_metric_label.eq('OK')][
    ['sample_order','rule_id','llm_rule','manual_validation','uus','comment_interpretation','first_metric_label']].copy()
conflict['needed_action']='Re-adjudicate scope validity; do not silently change source-support label.'
summary=pd.DataFrame([
    ('Prior navigation-positive comments',len(nav)),
    ('These marked not_ok by all three LLM judges',int(nav.judges_not_ok.eq(3).sum())),
    ('Human 60: old support OK but new uus=not',len(conflict)),
    ('Human 60: new uus=not overall',int(gold['uus'].eq('not').sum())),
    ('Human 60: new uus=ok overall',int(gold['uus'].eq('ok').sum())),
    ('Human 60: new uus blank',int(gold['uus'].isna().sum())),
],columns=['metric','value'])
policy=pd.DataFrame([
    ('Rule-base validity','For this study, simple routing to an address, document, contact form, or website is not_ok when no substantive condition-action rule is stated.'),
    ('Source support','A routing rule can accurately paraphrase a web page. Its exclusion from the rule base does not prove hallucinated_content.'),
    ('Gold-set conflict','The 60-row support gold currently uses interpretation of older comments. The user later filled uus=not on 23 rows. Do not treat first_metric_label as final overall correctness.'),
    ('Provenance','Proposed navigation override is based on latest user clarification; original workbooks and gold files remain unchanged.'),
],columns=['item','definition'])
with pd.ExcelWriter(OUT,engine='openpyxl') as w:
    summary.to_excel(w,sheet_name='Kokkuvote',index=False)
    nav.to_excel(w,sheet_name='Suunamine_11',index=False)
    conflict.to_excel(w,sheet_name='Vana_uus_vastuolu_21',index=False)
    policy.to_excel(w,sheet_name='Otsustusreegel',index=False)
    for ws in w.book:
        ws.freeze_panes='A2'
        ws.auto_filter.ref=ws.dimensions
print(summary.to_string(index=False))
print(OUT)
