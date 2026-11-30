"""Frozen extractor run on the public held-out paragraphs, without gold input."""
import csv
import hashlib
import json
import os
from pathlib import Path
import sys
import time
from collections import Counter

CODE_ROOT=Path(__file__).resolve().parents[1]
ROOT=Path(os.environ["PUBLICATION_DATA_ROOT"])
B=ROOT/"ext_corpora/singhal_breaux"
OUT=Path(os.environ["PUBLICATION_RUN_DIR"])/"singhal"
OUT.mkdir(parents=True,exist_ok=True)
sys.path.insert(0,str(CODE_ROOT))
from verify_frozen import verify
verify()
os.environ.update(RULE_EXTRACTOR_INPUT_XLSX='nonexistent.xlsx',RULE_EXTRACTOR_ENABLE_SOFT='0',
 RULE_EXTRACTOR_GENRE_TRIGGERS='1',RULE_EXTRACTOR_GPU='1',RULE_EXTRACTOR_KEEP_DUPLICATES='0',
 RULE_EXTRACTOR_EMIT_UNRESOLVED_COND='0',RULE_EXTRACTOR_EMIT_HINT_FALLBACK='0')

def main():
    download=json.loads((B/'download_manifest.json').read_text())
    items=[]
    for law in ('OR','MS','VA','VT','UT','WI','COPPA'):
        path=B/'snapshot/test files'/f'{law}.csv'
        assert hashlib.sha256(path.read_bytes()).hexdigest()==download['files'][f'test files/{law}.csv']['sha256']
        with path.open(encoding='utf-8-sig',newline='') as f:
            for i,row in enumerate(csv.DictReader(f),1):
                items.append({'id':f'{law}_{i:03d}','law':law,'row':i,'text':row['text']})
    assert len(items)==242
    code={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in CODE_ROOT.glob('*.py')}
    manifest={'source_commit':download['commit'],'code_sha256':code,'input_sha256':download['files'],
      'n':len(items),'counts':dict(Counter(x['law'] for x in items)),
      'configuration':{k:v for k,v in os.environ.items() if k.startswith('RULE_EXTRACTOR_')},
      'gold_passed_to_extractor':False,'input_unit':'Original CSV paragraph, preserving line breaks',
      'status':'running'}
    mp=OUT/'manifest.json'
    if mp.exists():
        previous=json.loads(mp.read_text())
        assert previous['code_sha256']==code and previous['source_commit']==download['commit']
    mp.write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    dest=OUT/'records.jsonl'
    done=set()
    if dest.exists():
        with dest.open(encoding='utf-8') as f:
            for line in f:done.add(json.loads(line)['id'])
    import rule_extractor as rx
    start=time.time()
    with dest.open('a',encoding='utf-8') as out:
        for x in items:
            if x['id'] in done:continue
            rules,genre=rx.process_row(x['text'])
            result={**x,'genre':genre,'rules':[]}
            for r in rules:
                deontic=rx._build_deontic(r)
                result['rules'].append({'rule_text':r['rule_text'],'source_sentence':r['source_sentence'],
                    'method':r['method'],'annotation':r['annotation'],'deontic':deontic})
            out.write(json.dumps(result,ensure_ascii=False)+'\n');out.flush();done.add(x['id'])
            progress={'done':len(done),'total':len(items),'law':x['law'],'seconds':round(time.time()-start)}
            (OUT/'progress.json').write_text(json.dumps(progress),encoding='utf-8')
            if len(done)%10==0:print(progress,flush=True)
    assert len(done)==242
    assert code=={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in CODE_ROOT.glob('*.py')}
    manifest['status']='complete';mp.write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    summaries={}
    with dest.open(encoding='utf-8') as f:
        for line in f:
            x=json.loads(line)
            for group in (x['law'],'ALL'):
                s=summaries.setdefault(group,{'paragraphs':0,'paragraphs_with_rules':0,'paragraphs_with_accepted':0,'rules':0,'statuses':Counter(),'methods':Counter()})
                s['paragraphs']+=1;s['paragraphs_with_rules']+=bool(x['rules']);s['rules']+=len(x['rules'])
                statuses=[r['deontic']['quality_risk']['acceptance_status'] for r in x['rules']]
                s['paragraphs_with_accepted']+='accepted' in statuses
                s['statuses'].update(statuses);s['methods'].update(r['method'] for r in x['rules'])
    summary={'counts':summaries,'interpretation':'Extraction and validation counts only; not semantic precision or recall against gold. Gold alignment not yet implemented.'}
    (OUT/'summary.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
    print(json.dumps(summary,indent=2),flush=True)

if __name__=='__main__':main()
