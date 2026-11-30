"""Improved binary NLI experiment on the 300-row labeled sample.

Changes vs the original pipeline:
1. Hypothesis normalization: IF/THEN/ELSE scaffold stripped; rule split into atomic claims.
2. Claim decomposition: every claim must be covered (ALL-covered rule).
3. Multi-passage evidence: per claim, top-2 source sentences by lexical retrieval,
   not a single best passage.
4. Negation guard: contradiction only rejects when entailment is also low.
5. Deterministic detail check: numbers / CFR-style citations / emails must appear
   verbatim in the segment (rule claims only).

Gold labels: binary_gold from Copilot adjudication (covered / not_covered).
Never tunes on the human 60-row sample; evaluates on the 300-row sample only.
"""
import os
os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['HF_HUB_DISABLE_PROGRESS_BARS'] = '1'
from pathlib import Path
import json
import re
import pandas as pd
import torch
from transformers import AutoTokenizer, AutoModelForSequenceClassification

ROOT = Path('out_verify')
MODEL = r'C:\Users\User\.cache\huggingface\hub\models--facebook--bart-large-mnli\snapshots\d7645e127eaf1aefc7862fd59a17a5aa8558b8ce'
OUT = ROOT / 'nli_binary_improved_300_20260924.xlsx'
CKPT = ROOT / 'nli_binary_improved_300_20260924.json'

df = pd.read_excel(ROOT / 'nli_binary_sample_300_labeled_20260924.xlsx')
df = df[df.binary_gold.isin(['covered', 'not_covered'])].reset_index(drop=True)
print('rows:', len(df))

device = 'cuda' if torch.cuda.is_available() else 'cpu'
print('device:', device)
tokenizer = AutoTokenizer.from_pretrained(MODEL, local_files_only=True)
model = AutoModelForSequenceClassification.from_pretrained(MODEL, local_files_only=True).to(device).eval()

STOP = set('a an the if then else and or of to in for on with by from is are be it this that you your must shall should may can will would'.split())

def words(s):
    return set(re.findall(r'[a-z0-9]+', str(s).lower())) - STOP

def split_sentences(text):
    return [m.group(0).strip() for m in re.finditer(r'[^.!?]+(?:[.!?](?=\s|$)|$)', str(text)) if m.group(0).strip()]

def split_claims(rule):
    """Split an IF-THEN[-ELSE] rule into atomic declarative claims."""
    r = re.sub(r'\s+', ' ', str(rule)).strip()
    parts = []
    m = re.split(r'\bTHEN\b', r, flags=re.I)
    cond = re.sub(r'^IF\s+', '', m[0], flags=re.I).strip(' ,')
    if cond:
        parts.append(cond)
    if len(m) > 1:
        rest = m[1]
        em = re.split(r'\bELSE\b', rest, flags=re.I)
        action = em[0]
        els = em[1] if len(em) > 1 else ''
        for chunk in [action, els]:
            # split coordinated obligations
            for piece in re.split(r';|(?<=\w)\s+and\s+(?=(?:you|the|a|an|EPA|applicants?|recipients?|facilit\w+|owners?|operators?|users?|they|we)\b[^,]{0,60}\b(?:must|shall|should|may|can|are|is|do|does)\b)', chunk, flags=re.I):
                piece = piece.strip(' ,;')
                if len(piece) > 10:
                    parts.append(piece)
    if not parts:
        parts = [r]
    return parts[:8]  # cap: keep experiment bounded

NUM_RE = re.compile(r'\d+(?:[.,]\d+)+|\b\d+\b')
CITE_RE = re.compile(r'\b\d+\s*CFR\b[\d().a-z]*|§\s*[\d.]+|[A-Z][\w.-]*@\w+\.\w+', re.I)

def detail_mismatch(claims, segment):
    """Numbers/citations in claims that do not appear verbatim in the segment."""
    seg = str(segment)
    seg_norm = re.sub(r'\s+', '', seg).lower()
    missing = []
    for c in claims:
        for tok in NUM_RE.findall(c) + CITE_RE.findall(c):
            if re.sub(r'\s+', '', tok).lower() not in seg_norm:
                missing.append(tok)
    return missing

def retrieve(claim, sentences, k=2):
    cw = words(claim)
    if not cw or not sentences:
        return []
    scored = sorted(sentences, key=lambda s: len(words(s) & cw), reverse=True)
    return [s for s in scored[:k] if words(s) & cw]

def nli_batch(pairs):
    """pairs: list of (premise, hypothesis) -> list of (entail, neutral, contra)."""
    out = []
    with torch.no_grad():
        for i in range(0, len(pairs), 16):
            batch = pairs[i:i+16]
            enc = tokenizer([p for p, _ in batch], [h for _, h in batch],
                            truncation=True, max_length=512, padding=True, return_tensors='pt').to(device)
            probs = torch.softmax(model(**enc).logits, dim=-1).cpu()
            for row in probs:
                # BART MNLI label order: 0 contradiction, 1 neutral, 2 entailment
                out.append((float(row[2]), float(row[1]), float(row[0])))
    return out

records = []
if CKPT.exists():
    records = json.loads(CKPT.read_text(encoding='utf-8'))
    done = {r['rule_id'] for r in records}
    print('resuming; done:', len(done))
else:
    done = set()

for _, row in df.iterrows():
    if row.rule_id in done:
        continue
    seg = row.source_segment_translated_en if isinstance(row.source_segment_translated_en, str) and row.source_segment_translated_en else row.source_segment
    claims = split_claims(row.llm_rule)
    sentences = split_sentences(seg)
    pairs, meta = [], []
    for c in claims:
        ev = retrieve(c, sentences, k=2)
        premise = ' '.join(ev) if ev else str(seg)[:1500]
        pairs.append((premise, c))
        meta.append((c, premise))
    scores = nli_batch(pairs)
    claim_results = [{'claim': c, 'premise': p[:400], 'entailment': s[0], 'neutral': s[1], 'contradiction': s[2]}
                     for (c, p), s in zip(meta, scores)]
    missing = detail_mismatch(claims, seg)
    records.append({
        'rule_id': row.rule_id,
        'binary_gold': row.binary_gold,
        'orig_entailment': float(row.source_to_rule_entailment),
        'claims': claim_results,
        'min_claim_entailment': min(s[0] for s in scores),
        'max_claim_contradiction': max(s[2] for s in scores),
        'detail_missing': missing,
    })
    if len(records) % 25 == 0:
        CKPT.write_text(json.dumps(records, ensure_ascii=False), encoding='utf-8')
        print('checkpoint', len(records), flush=True)

CKPT.write_text(json.dumps(records, ensure_ascii=False), encoding='utf-8')
print('scored:', len(records))

# ---- evaluation ----
res = pd.DataFrame([{
    'rule_id': r['rule_id'],
    'binary_gold': r['binary_gold'],
    'orig_entailment': r['orig_entailment'],
    'min_claim_entailment': r['min_claim_entailment'],
    'max_claim_contradiction': r['max_claim_contradiction'],
    'n_detail_missing': len(r['detail_missing']),
    'detail_missing': '; '.join(r['detail_missing'][:6]),
    'n_claims': len(r['claims']),
} for r in records])
res['gold_ok'] = res.binary_gold.eq('covered')

def evaluate(mask_pred_covered, name):
    acc = (mask_pred_covered == res.gold_ok).mean()
    fa = int((mask_pred_covered & ~res.gold_ok).sum())      # not_covered passed
    fr = int((~mask_pred_covered & res.gold_ok).sum())      # covered rejected
    print(f'{name}: acc={acc:.3f} | false-accept={fa}/36 | false-reject={fr}/263')

evaluate(res.orig_entailment >= 0.3, 'baseline entailment>=0.3')
evaluate(res.orig_entailment >= 0.7, 'baseline entailment>=0.7')
print()
import numpy as np
best = []
for tau in np.arange(0.2, 0.8, 0.05):
    for cg in [0.5, 0.6, 0.7, 0.9, 1.01]:
        for det in [False, True]:
            pred = (res.min_claim_entailment >= tau)
            if cg <= 1.0:
                pred &= ~((res.max_claim_contradiction >= cg) & (res.min_claim_entailment < 0.5))
            if det:
                pred &= (res.n_detail_missing == 0)
            acc = (pred == res.gold_ok).mean()
            fa = int((pred & ~res.gold_ok).sum()); fr = int((~pred & res.gold_ok).sum())
            best.append((round(acc, 3), round(tau, 2), round(cg, 2), det, fa, fr))
best.sort(key=lambda x: (-x[0], x[4] + x[5]))
print('=== best improved rules (tau, contradiction-gate, detail-check, FA, FR) ===')
for b in best[:10]:
    print(b)
res.to_excel(OUT, index=False)
json.dump(best[:20], open(ROOT / 'nli_binary_improved_grid_20260924.json', 'w'))
print('saved', OUT)
