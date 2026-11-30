"""Current extractor on the three external corpora in the manuscript."""
import csv
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import time
from collections import Counter, defaultdict

CODE_ROOT=Path(__file__).resolve().parents[1]
ROOT=Path(os.environ["PUBLICATION_DATA_ROOT"])
OUT=Path(os.environ["PUBLICATION_RUN_DIR"])/"external"
OUT.mkdir(parents=True,exist_ok=True)
sys.path.insert(0,str(CODE_ROOT))
from verify_frozen import verify
verify()
os.environ.update(RULE_EXTRACTOR_INPUT_XLSX='nonexistent.xlsx',RULE_EXTRACTOR_ENABLE_SOFT='0',
 RULE_EXTRACTOR_GENRE_TRIGGERS='1',RULE_EXTRACTOR_GPU='1',RULE_EXTRACTOR_KEEP_DUPLICATES='0',
 RULE_EXTRACTOR_EMIT_UNRESOLVED_COND='0',RULE_EXTRACTOR_EMIT_HINT_FALLBACK='0')

def main():
    data=ROOT/'analysis/judge_improvement_20261007/_detektor_data'
    items=[]
    with (data/'euro5k/DATASET/EU-Reporting-Obligations-5K.csv').open(encoding='utf-8-sig') as f:
        for i,r in enumerate(csv.DictReader(f)):
            if r['sentence'].strip():items.append({'id':f'euro_{i}','corpus':'euro5k','text':r['sentence'],
              'label':int(r['has_reporting_obligation'].strip().upper()=='YES'),'class':r.get('source','')})
    votes=defaultdict(list)
    norm=lambda t:' '.join(t.lower().split())
    with (data/'minkova_original_df.csv').open(encoding='utf-8') as f:
        for r in csv.DictReader(f):votes[norm(r['text'])].append(r['label'])
    with (data/'exttest_minkova.jsonl').open(encoding='utf-8') as f:
        for i,line in enumerate(f):
            r=json.loads(line);v=votes[norm(r['text'])];c,n=Counter(v).most_common(1)[0]
            items.append({'id':f'minkova_{i}','corpus':'minkova','text':r['text'],'label':r['label'],
                          'class':c if n>len(v)/2 else 'TIE'})
    spec=importlib.util.spec_from_file_location('graham_loader',CODE_ROOT/'out/graham_acceptance_eval.py')
    g=importlib.util.module_from_spec(spec);spec.loader.exec_module(g)
    g.DATA=str(ROOT/'ext_corpora/graham_contract_review/data')
    for rid,kind,text,tags in g.load_records():
        items.append({'id':rid,'corpus':'graham','text':text,'label':int(kind=='gold'),'tags':tags})
    code={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in CODE_ROOT.glob('*.py')}
    manifest={'kind':'fresh external extraction and validation','code_sha256':code,
              'configuration':{k:v for k,v in os.environ.items() if k.startswith('RULE_EXTRACTOR_')},
              'n':len(items),'counts':dict(Counter(x['corpus'] for x in items)),'status':'running'}
    mp=OUT/'manifest.json'
    if mp.exists():assert json.loads(mp.read_text())['code_sha256']==code
    mp.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    records=OUT/'records.jsonl'
    done=set()
    if records.exists():
        for line in records.read_text(encoding='utf-8').splitlines():done.add(json.loads(line)['id'])
    import rule_extractor as rx
    start=time.time();processed=0
    with records.open('a',encoding='utf-8') as out:
        for x in items:
            if x['id'] in done:continue
            rules,genre=rx.process_row(x['text'])
            result={**x,'genre':genre,'rules':[]}
            for rule in rules:
                d=rx._build_deontic(rule)
                result['rules'].append({'rule_text':rule['rule_text'],'source_sentence':rule['source_sentence'],
                  'method':rule['method'],'annotation':rule['annotation'],'deontic':d})
            out.write(json.dumps(result,ensure_ascii=False)+'\n');out.flush();processed+=1
            if processed%25==0:
                progress={'done':len(done)+processed,'total':len(items),'seconds':round(time.time()-start),'current':x['corpus']}
                (OUT/'progress.json').write_text(json.dumps(progress),encoding='utf-8')
                print(progress,flush=True)
    assert len(done)+processed==len(items)
    for p in CODE_ROOT.glob('*.py'):assert hashlib.sha256(p.read_bytes()).hexdigest()==code[p.name]
    manifest['status']='complete';mp.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    print('EXTERNAL COMPLETE',flush=True)

if __name__=='__main__':main()
