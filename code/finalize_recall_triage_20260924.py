from pathlib import Path
import pandas as pd

p=Path('out_verify/recall_candidate_triage_20260924.xlsx')
d=pd.read_excel(p,sheet_name='Kandidaadid_167')
m=pd.read_excel(p,sheet_name='Teise_segmendi_vasted')
best=m[m['rank'].eq(1)][['candidate_id','llm_rule','llm_segment_id','similarity']]
assert best.candidate_id.is_unique
review=d.merge(best,on='candidate_id',validate='one_to_one')
review['cross_segment_match_priority']=pd.cut(review.similarity,
    bins=[-1,.6,.75,1.001],labels=['low_similarity','inspect_possible_match','inspect_strong_match'],right=False)
review['same_meaning_human_verdict']=''
review['current_scope_valid_human_verdict']=''
review['reason_for_decision']=''
cols=['candidate_id','segment_id','source_sentence','deterministic_rule',
      'varasem_inimhinnang','deontilise_tähenduse_kontroll','erika_varasem_tapsustus',
      'candidate_scope_type','llm_segment_id','llm_rule','similarity',
      'cross_segment_match_priority','same_meaning_human_verdict',
      'current_scope_valid_human_verdict','reason_for_decision']
priority=review[review.similarity.ge(.6)].sort_values('similarity',ascending=False)
low=review[review.similarity.lt(.6)].sort_values(['candidate_scope_type','segment_id'])
next_norm=low[low.visible_source_has_explicit_obligation].copy()
overview=pd.DataFrame([
    ('All deterministic-only-by-segment candidate rows',167),
    ('Possible LLM match in a different segment, cosine >= .60',len(priority)),
    ('Strong possible match, cosine >= .75',int(review.similarity.ge(.75).sum())),
    ('No strong lexical match, cosine < .60',len(low)),
    ('Low-similarity rows with explicit obligation cue for next review',len(next_norm)),
    ('Prior human verdict rule exists (older broad definition)',int(review.varasem_inimhinnang.eq('reegel olemas').sum())),
    ('Current-scope confirmed misses','not yet adjudicated'),
],columns=['metric','value'])
notes=pd.DataFrame([
    ('Cross-segment first','Review the 34 closest candidate pairs before counting any as LLM omissions. A similar rule in an adjacent segment may already cover the source.'),
    ('Human fields','For each pair: same_meaning_human_verdict = yes/no/uncertain; current_scope_valid_human_verdict = yes/no/uncertain. They ask different questions.'),
    ('Similarity','Word-unigram/bigram TF-IDF cosine >= .60 identifies a review candidate only. No trained equivalence threshold or automatic removal.'),
    ('Old human labels','152 historical "reegel olemas" are under older broader inclusion criteria. They include descriptive and navigational candidates.'),
    ('Remaining low-similarity rows','Not proven misses: could be paraphrases, invalid extractor candidates, or valid candidates. They require source-scope filtering and targeted review.'),
    ('Next source shortlist','The 28 low-similarity rows with obligation wording in the source are the next compact review set. A lexical cue is not a validity verdict.'),
    ('Publication','Counts here are audit candidates, not recall. Report confirmed missed rules after scope and cross-segment matching checks.'),
],columns=['item','instruction'])
with pd.ExcelWriter(p,engine='openpyxl',mode='a',if_sheet_exists='replace') as w:
    review[cols].to_excel(w,sheet_name='Otsustustabel_167',index=False)
    priority[cols].to_excel(w,sheet_name='Vasted_kontrollida_34',index=False)
    low[cols].to_excel(w,sheet_name='Madal_sarnasus_133',index=False)
    next_norm[cols].to_excel(w,sheet_name='Normi_tunnusega_28',index=False)
    overview.to_excel(w,sheet_name='Kokkuvote',index=False)
    notes.to_excel(w,sheet_name='Juhend',index=False)
print(overview.to_string(index=False))
print(p)
