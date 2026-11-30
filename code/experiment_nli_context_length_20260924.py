"""Paired context-length diagnostic; never tune retrieval on human/NLI verdicts."""
import os
os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['HF_HUB_DISABLE_PROGRESS_BARS'] = '1'
from pathlib import Path
import json
import math
import re
from collections import Counter
import pandas as pd
import torch
from transformers import AutoTokenizer, AutoModelForSequenceClassification

ROOT = Path('out_verify')
MODEL = r'C:\Users\User\.cache\huggingface\hub\models--facebook--bart-large-mnli\snapshots\d7645e127eaf1aefc7862fd59a17a5aa8558b8ce'
OUT = ROOT / 'nli_context_length_experiment_60_20260924.xlsx'
CHECKPOINT = ROOT / 'nli_context_length_experiment_60_20260924.json'
sample = pd.read_excel(ROOT / 'current_1809_nli_validation_sample_20260924.xlsx', sheet_name='Valim_60')
assert len(sample) == 60 and sample.rule_id.is_unique
tokenizer = AutoTokenizer.from_pretrained(MODEL, local_files_only=True)
stop = set('a an the if then else and or of to in for on with by from is are be it this that you your must shall should may can will would'.split())
def words(s):
    return set(re.findall(r'[a-z0-9]+', s.lower())) - stop
def tokens(s):
    return tokenizer(s, add_special_tokens=False, verbose=False)['input_ids']
def status(e, c):
    return 'contradiction' if c >= .60 else 'supported' if e >= .70 else 'possible_support' if e >= .45 else 'review'

records = []
for _, row in sample.iterrows():
    source, rule, old = str(row.source_segment), str(row.llm_rule), str(row.best_passage)
    # Keep real source offsets; split exceptionally long sentences into marked
    # fragments. Such fragments may not preserve sentence-level conditions.
    units = []
    for m in re.finditer(r'[^.!?]+(?:[.!?](?=\s|$)|$)', source):
        a, b = m.span()
        text = source[a:b]
        enc = tokenizer(text, add_special_tokens=False, return_offsets_mapping=True, verbose=False)
        offsets = enc['offset_mapping']
        if not offsets:
            continue
        for k in range(0, len(offsets), 90):
            chunk = offsets[k:k+90]
            lo, hi = a + chunk[0][0], a + chunk[-1][1]
            units.append((lo, hi, source[lo:hi], len(offsets) > 90))
    assert units
    counts = Counter(w for u in units for w in words(u[2]))
    rw = words(rule)
    scores = [sum(math.log(1 + len(units) / counts[w]) for w in words(u[2]) & rw) for u in units]
    anchor = max(range(len(units)), key=lambda i: scores[i])
    anchor_text = units[anchor][2]
    variants = [('original_replayed', old[:2000], False, None, None)]
    for name, budget in [('short_100', 100), ('medium_220', 220), ('wide_400', 400)]:
        budget = min(budget, 512 - len(tokens(rule)) - 4)
        assert budget >= len(tokens(anchor_text)), 'Rule too long for intact anchor'
        left = right = anchor
        # Contiguous adjacent source units, alternating sides; no NLI score used.
        while True:
            candidates = []
            if left > 0: candidates.append((left - 1, right))
            if right + 1 < len(units): candidates.append((left, right + 1))
            candidates.sort(key=lambda lr: abs((anchor-lr[0]) - (lr[1]-anchor)))
            chosen = next((lr for lr in candidates if len(tokens(source[units[lr[0]][0]:units[lr[1]][1]])) <= budget), None)
            if chosen is None: break
            left, right = chosen
        a, b = units[left][0], units[right][1]
        variants.append((name, source[a:b], any(u[3] for u in units[left:right+1]), a, b))
    for variant, passage, fragment, a, b in variants:
        pair = tokenizer(passage, rule, truncation=False, verbose=False)['input_ids']
        n_rule, n_passage = len(tokens(rule)), len(tokens(passage))
        label = 'ambiguous' if row.sample_order in [19,35,36] else 'NOT_OK_general' if row.sample_order in [7,8,14,15] else 'OK'
        records.append(dict(sample_order=int(row.sample_order), rule_id=row.rule_id,
            variant=variant, llm_rule=rule, passage=passage, manual_validation=row.manual_validation,
            interpreted_human_label=label, original_nli_status=row.nli_status,
            original_entailment=float(row.source_to_rule_entailment),
            original_contradiction=float(row.source_to_rule_contradiction),
            rule_tokens=n_rule, passage_tokens=n_passage, pair_tokens=len(pair),
            passage_rule_ratio=n_passage / n_rule, token_truncation=len(pair)>512,
            original_passage_chars=len(old), original_char_cut=len(old)>2000,
            original_full_pair_tokens=len(tokenizer(old, rule, verbose=False)['input_ids']),
            anchor_text=anchor_text, anchor_present_in_original_prefix=anchor_text.strip() in old[:2000],
            includes_sentence_fragment=fragment, source_start=a, source_end=b))

device = 'cuda' if torch.cuda.is_available() else 'cpu'
torch.set_num_threads(min(8, os.cpu_count() or 4))
print(f'Device={device}; {len(records)} pairs', flush=True)
model = AutoModelForSequenceClassification.from_pretrained(MODEL, local_files_only=True).to(device).eval()
labels = {int(k): v.lower() for k,v in model.config.id2label.items()}
assert set(labels.values()) == {'entailment','neutral','contradiction'}
for i in range(0, len(records), 4):
    batch = records[i:i+4]
    encoded = tokenizer([r['passage'] for r in batch], [r['llm_rule'] for r in batch],
                        truncation=True, max_length=512, padding=True, return_tensors='pt').to(device)
    with torch.inference_mode(): probs = model(**encoded).logits.softmax(-1).cpu().tolist()
    for rec, pp in zip(batch, probs):
        rec.update({labels[k]:p for k,p in enumerate(pp)})
        rec['nli_status'] = status(rec['entailment'], rec['contradiction'])
        rec['delta_vs_stored_entailment'] = rec['entailment']-rec['original_entailment']
    CHECKPOINT.write_text(json.dumps(records[:i+len(batch)], ensure_ascii=False, indent=2), encoding='utf-8')
    if i % 20 == 0: print(f'{i+len(batch)}/{len(records)} scored', flush=True)

d = pd.DataFrame(records)
summaries = []
for variant, g in d.groupby('variant', sort=False):
    ok = g[g.interpreted_human_label.eq('OK')]
    bad = g[g.interpreted_human_label.eq('NOT_OK_general')]
    summaries.append(dict(variant=variant, rows=len(g), mean_passage_tokens=g.passage_tokens.mean(),
        token_truncated=int(g.token_truncation.sum()),
        human_OK=len(ok), human_OK_NLI_supported=int(ok.nli_status.eq('supported').sum()),
        human_general_NOT_OK=len(bad), general_NOT_OK_NLI_supported=int(bad.nli_status.eq('supported').sum()),
        mean_entailment=g.entailment.mean(),
        spearman_length_entailment=g.passage_tokens.corr(g.entailment, method='spearman'),
        spearman_ratio_entailment=g.passage_rule_ratio.corr(g.entailment, method='spearman'),
        **{s:int(g.nli_status.eq(s).sum()) for s in ['supported','possible_support','review','contradiction']}))
summary = pd.DataFrame(summaries)
wide = d.pivot(index='rule_id', columns='variant', values='entailment').reset_index()
wide = sample[['sample_order','rule_id','manual_validation','nli_status','source_to_rule_entailment']].merge(wide, on='rule_id',validate='one_to_one')
wide['wide_minus_short'] = wide.wide_400 - wide.short_100
wide['medium_minus_short'] = wide.medium_220 - wide.short_100
notes = pd.DataFrame([
    ('Scope','60 manually annotated rows; 20 per original NLI stratum. Exploratory diagnostic, not an independent validation set.'),
    ('Original','Replay best_passage[:2000], rule uncut (all sample rules shorter than 2000 characters), pair truncation 512 tokens, matching historical implementation.'),
    ('Retrieval','One anchor per source selected by rule-word overlap weighted by within-document inverse frequency; no human labels or NLI outcomes used.'),
    ('Windows','Contiguous original-source units around the same anchor; budgets 100/220/400 passage tokens; exceptionally long sentences split at 90 tokens and flagged.'),
    ('Confounding','Original versus retrieved compares retrieval AND length. Short/medium/wide keep anchor fixed but additional content still changes; not a pure causal length effect.'),
    ('Labels','53 OK, 4 general NOT_OK, 3 ambiguous interpretations. Four negative comments not yet confirmed as unsupported-content errors.'),
    ('No score normalization','No division or multiplication by length; no maximum-over-windows acceptance rule; no thresholds fitted.'),
    ('Binary decision','Low entailment alone cannot certify unsupported content. This experiment does not change production verdicts.'),
    ('Device',device),
],columns=['item','description'])
with pd.ExcelWriter(OUT, engine='openpyxl') as writer:
    summary.to_excel(writer,sheet_name='Kokkuvote',index=False)
    wide.to_excel(writer,sheet_name='Vordlus_60',index=False)
    d.to_excel(writer,sheet_name='Katsed_240',index=False)
    notes.to_excel(writer,sheet_name='Meetod',index=False)
    for ws in writer.book:
        ws.freeze_panes='A2'
        ws.auto_filter.ref=ws.dimensions
print(summary.to_string(index=False),flush=True)
print('Replay max absolute difference:',d[d.variant.eq('original_replayed')].delta_vs_stored_entailment.abs().max(),flush=True)
print(OUT,flush=True)
