# -*- coding: utf-8 -*-
"""diag_review_high.py — review/high ja accepted/high liikmete kriteeriumid."""
import json
import os
import sys

os.environ['RULE_EXTRACTOR_ENABLE_SOFT'] = '1'
os.environ['RULE_EXTRACTOR_KEEP_DUPLICATES'] = '1'
sys.path.insert(0, '.')

import rule_extractor as rx
from deterministic_rule_risk import assess_rule_risk, finalize_risk

mov = [json.loads(l) for l in open('out/cluster_movement_action_incomplete.jsonl',
                                   encoding='utf-8')]
targets = [m for m in mov if m['new_status'] in ('review/high', 'accepted/high')]
# segu: 120 review + koik accepted/high
targets = [t for t in targets if t['new_status'] == 'accepted/high'] \
    + [t for t in targets if t['new_status'] == 'review/high'][::3]

out = open('out/diag_review_high.jsonl', 'w', encoding='utf-8')
n = 0
for m in targets:
    sent = m['source_sentence']
    try:
        rules, _ = rx.process_row(sent)
    except Exception:
        continue
    cand = None
    for rule in rules:
        if (rule.get('rule_text') or '') == m['rule_text']:
            cand = rule
            break
    if cand is None and rules:
        rt = set((m['rule_text'] or '').lower().split())
        best, bs = None, 0.0
        for rule in rules:
            tt = set((rule.get('rule_text') or '').lower().split())
            ov = len(rt & tt) / max(len(rt | tt), 1)
            if ov > bs:
                best, bs = rule, ov
        if bs >= 0.6:
            cand = best
    if cand is None:
        continue
    risk = assess_rule_risk(cand.get('source_sentence') or '',
                            cand.get('rule_text') or '',
                            rx._build_deontic(cand), cand.get('annotation'),
                            cand.get('method') or '')
    crit = (risk.get('comparison') or {}).get(
        'deterministic_acceptance', {}).get('criteria') or {}
    out.write(json.dumps({
        'status': m['new_status'], 'flags': risk.get('flags'),
        'det': cand.get('rule_text'), 'source': sent,
        'criteria': {k: {'status': v.get('status'),
                         'evidence': v.get('evidence')}
                     for k, v in crit.items() if isinstance(v, dict)},
    }, ensure_ascii=False) + '\n')
    n += 1
    if n % 40 == 0:
        print(n, flush=True)
out.close()
print('kirjas:', n)
