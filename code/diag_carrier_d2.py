# -*- coding: utf-8 -*-
"""diag_carrier_d2.py — carrier-puudujate (prohibit/be/ban) D2-D4 evidence."""
import json
import os
import re
import sys

os.environ['RULE_EXTRACTOR_ENABLE_SOFT'] = '1'
os.environ['RULE_EXTRACTOR_KEEP_DUPLICATES'] = '1'
sys.path.insert(0, '.')

import rule_extractor as rx
from deterministic_rule_risk import assess_rule_risk

CARRIER = {'prohibit', 'be', 'ban', 'forbid', 'bar', 'outlaw'}

ann = [json.loads(l) for l in open('out/c_tier_gap_annotations.jsonl',
                                   encoding='utf-8')]
prev = [json.loads(l) for l in open('out/diag_action_flags.jsonl',
                                    encoding='utf-8')]
targets = {}
ann_by_key = {(r['rule_text'], r['source_sentence']): r for r in ann}
for p in prev:
    mp = set(p.get('missing_action_predicates') or [])
    if mp and mp <= CARRIER:
        targets[(p['det'], p['source'])] = p

out = open('out/diag_carrier_d2.jsonl', 'w', encoding='utf-8')
n = 0
for (det, src), p in targets.items():
    rules, _ = rx.process_row(src)
    cand = None
    for rule in rules:
        if (rule.get('rule_text') or '') == det:
            cand = rule
            break
    if cand is None and rules:
        rt = set(det.lower().split())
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
    rec = {'segment_id': p['segment_id'], 'det': det, 'source': src,
           'flags': risk.get('flags'),
           'missing_action_predicates': p.get('missing_action_predicates'),
           'criteria': {k: {'status': v.get('status'),
                            'evidence': v.get('evidence')}
                        for k, v in crit.items() if isinstance(v, dict)}}
    out.write(json.dumps(rec, ensure_ascii=False) + '\n')
    n += 1
out.close()
print('kirjas:', n)
