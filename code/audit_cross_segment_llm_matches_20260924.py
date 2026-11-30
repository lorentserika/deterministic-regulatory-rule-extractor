"""Find cross-segment LLM duplicates for deterministic-only candidates; lexical triage only."""
from pathlib import Path
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer

OUT=Path('out_verify/recall_candidate_triage_20260924.xlsx')
LLM=Path('out_verify/master_rules_long_verified.xlsx')
det=pd.read_excel(OUT,sheet_name='Kandidaadid_167')
llm=pd.read_excel(LLM,usecols=['rule_id','segment_id','rule'])
llm=llm.dropna(subset=['rule']).copy()
texts=pd.concat([det.deterministic_rule.fillna('').astype(str),llm.rule.astype(str)],ignore_index=True)
vec=TfidfVectorizer(ngram_range=(1,2),min_df=2,sublinear_tf=True,lowercase=True,stop_words='english')
x=vec.fit_transform(texts)
q=x[:len(det)]; pool=x[len(det):]
matches=[]
for i,r in det.iterrows():
    scores=(q[i] @ pool.T).toarray().ravel()
    top=scores.argsort()[-3:][::-1]
    for rank,j in enumerate(top,1):
        v=llm.iloc[int(j)]
        matches.append({'candidate_id':r.candidate_id,'det_segment_id':r.segment_id,
                        'deterministic_rule':r.deterministic_rule,'source_sentence':r.source_sentence,
                        'rank':rank,'similarity':round(float(scores[j]),5),
                        'llm_rule_id':v.rule_id,'llm_segment_id':v.segment_id,'llm_rule':v.rule,
                        'possible_duplicate_for_review':bool(scores[j]>=.75),
                        'note':'Lexical similarity only: similar wording does not establish semantic equivalence.'})
out=pd.DataFrame(matches)
best=out[out['rank'].eq(1)][['candidate_id','similarity','llm_segment_id','llm_rule_id','possible_duplicate_for_review']]
best=best.rename(columns={'similarity':'best_cross_segment_similarity',
                          'llm_segment_id':'nearest_llm_segment_id',
                          'llm_rule_id':'nearest_llm_rule_id'})
det=det.merge(best,on='candidate_id',validate='one_to_one')
with pd.ExcelWriter(OUT,engine='openpyxl',mode='a',if_sheet_exists='replace') as w:
    det.to_excel(w,sheet_name='Kandidaadid_167',index=False)
    out.to_excel(w,sheet_name='Teise_segmendi_vasted',index=False)
    out[out.possible_duplicate_for_review].to_excel(w,sheet_name='Voimalikud_dubleeringud',index=False)
print('Potential lexical duplicates >=.75:',best.possible_duplicate_for_review.sum())
print('Max similarity:',best.best_cross_segment_similarity.max())
print(OUT)
