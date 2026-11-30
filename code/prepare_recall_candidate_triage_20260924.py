"""Triage the already-reviewed deterministic-only candidates without relabeling them."""
from pathlib import Path
import re
import pandas as pd

ROOT=Path('algorithm_review/cases/bridge_ids_20260923/evidence')
IN=ROOT/'segment_rule_comparison.xlsx'
OUT=Path('out_verify/recall_candidate_triage_20260924.xlsx')
d=pd.read_excel(IN,sheet_name='manual_review_167')
assert len(d)==167 and d.LLM_rule.isna().all()
d=d.rename(columns={'Unnamed: 12':'erika_varasem_tapsustus','human_verdict':'varasem_inimhinnang'})
d.insert(0,'candidate_id',[f'DET_MISS_{i:03d}' for i in range(1,len(d)+1)])
def norm(x): return re.sub(r'\s+',' ',str(x or '').strip().casefold())
d['source_key']=d.source_sentence.map(norm)
d['rule_key']=d.deterministic_rule.map(norm)
d['same_segment_source_key']=d.segment_id.astype(str)+'|'+d.source_key
d['same_segment_source_occurrences']=d.groupby('same_segment_source_key').candidate_id.transform('size')
d['same_segment_rule_occurrences']=d.groupby([d.segment_id,'rule_key']).candidate_id.transform('size')
d['visible_source_has_explicit_obligation']=d.source_sentence.fillna('').str.contains(r'\b(?:must|shall|required to|requires? [a-z ]{0,30} to|have to|has to|prohibited|may not|cannot|can only)\b',case=False,regex=True)
d['visible_source_has_conditional']=d.source_sentence.fillna('').str.contains(r'\b(?:if|when|whenever|unless|provided that)\b',case=False,regex=True)
d['visible_source_has_modal']=d.source_sentence.fillna('').str.contains(r'\b(?:may|should|can|must|shall)\b',case=False,regex=True)
d['rule_has_must']=d.deterministic_rule.fillna('').str.contains(r'\b(?:must|shall|required to)\b',case=False,regex=True)
d['source_is_short_fragment']=d.source_sentence.fillna('').str.len().lt(55)
d['source_has_foreign_script']=d.source_sentence.fillna('').str.contains(r'[^\x00-\x7F]')
d['candidate_scope_type']='review_descriptive_or_modal_ambiguous'
d.loc[d.visible_source_has_explicit_obligation,'candidate_scope_type']='explicit_norm_cue_review'
d.loc[d.visible_source_has_conditional & d.visible_source_has_explicit_obligation,'candidate_scope_type']='conditional_norm_cue_review'
d.loc[d.rule_has_must & ~d.visible_source_has_explicit_obligation,'candidate_scope_type']='must_added_to_source_review'
d.loc[d.source_is_short_fragment,'candidate_scope_type']='short_fragment_review'
d.loc[d.same_segment_source_occurrences.gt(1),'candidate_scope_type']='duplicate_source_review'
d['new_scope_human_verdict']=''
d['new_scope_reason']=''
d['llm_same_segment_rule_count']=0
d['comparison_limit']='LLM has no output in this segment; no semantic match across other segments checked.'

source_groups=d.groupby('same_segment_source_key',sort=False)
summary=[]
for key,g in source_groups:
    summary.append({'segment_id':g.segment_id.iloc[0],
                    'source_sentence':g.source_sentence.iloc[0],
                    'candidate_count':len(g),
                    'candidate_ids':', '.join(g.candidate_id),
                    'rule_texts':'\n'.join(f'{i+1}. {x}' for i,x in enumerate(g.deterministic_rule)),
                    'historical_verdicts':', '.join(sorted(g.varasem_inimhinnang.dropna().unique())),
                    'scope_flags':', '.join(sorted(g.candidate_scope_type.unique())),
                    'new_scope_human_verdict':'',
                    'new_scope_reason':''})
segments=d.groupby('segment_id').agg(
    candidate_rows=('candidate_id','size'),
    unique_source_sentences=('source_key','nunique'),
    earlier_rule_present=('varasem_inimhinnang',lambda x:sum(x=='reegel olemas')),
    earlier_no_rule=('varasem_inimhinnang',lambda x:sum(x=='ei ole reegel')),
    earlier_uncertain=('varasem_inimhinnang',lambda x:sum(x=='ebakindel'))
).reset_index()
overview=pd.DataFrame([
    ('Candidate rows',len(d)),
    ('Segments with no LLM rule in this segment',d.segment_id.nunique()),
    ('Earlier human: rule exists',(d.varasem_inimhinnang=='reegel olemas').sum()),
    ('Earlier human: not a rule',(d.varasem_inimhinnang=='ei ole reegel').sum()),
    ('Earlier human: uncertain',(d.varasem_inimhinnang=='ebakindel').sum()),
    ('Distinct source sentences within segment',d.same_segment_source_key.nunique()),
    ('Rows in repeated source sentences',int(d.same_segment_source_occurrences.gt(1).sum())),
    ('Verified current-scope missed rules',0),
],columns=['metric','value'])
notes=pd.DataFrame([
    ('Purpose','Candidate queue for recall audit using existing deterministic extraction. Does not rerun frozen LLM cascade.'),
    ('Historical 152','Earlier "reegel olemas" judged a wider notion of rule; includes predictions, navigation, organizational descriptions and other non-normative sentences. It is not 152 confirmed current-scope misses.'),
    ('Unit','Candidate row retains original identity. Same-segment source groups help deduplicate multiple generated rules from one source sentence.'),
    ('No LLM match','Original segment comparison has blank LLM_rule on all 167 candidate rows. Cross-segment semantic matching is still untested.'),
    ('Scope flags','Lexical source cues are deterministic REVIEW PRIORITIES only; they are not proof of a valid or invalid rule.'),
    ('Current-scope verdict','Fill only uncertain or high-risk groups after inspecting source and candidate rule. Possible values: valid_miss, invalid_candidate, ambiguous, duplicate_of_other.'),
    ('Rate','Candidate totals do not estimate full recall. A lower bound on confirmed misses can be reported only after current-scope adjudication and deduplication.'),
],columns=['item','explanation'])
with pd.ExcelWriter(OUT,engine='openpyxl') as w:
    overview.to_excel(w,sheet_name='Kokkuvote',index=False)
    pd.DataFrame(summary).to_excel(w,sheet_name='Lahtelaused',index=False)
    d.to_excel(w,sheet_name='Kandidaadid_167',index=False)
    segments.to_excel(w,sheet_name='Segmendid',index=False)
    notes.to_excel(w,sheet_name='Juhend',index=False)
    for ws in w.book:
        ws.freeze_panes='A2'
        ws.auto_filter.ref=ws.dimensions
print(overview.to_string(index=False))
print(d.candidate_scope_type.value_counts().to_dict())
print(OUT)
