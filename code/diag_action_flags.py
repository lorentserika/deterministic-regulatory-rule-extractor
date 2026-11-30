# -*- coding: utf-8 -*-
"""diag_action_flags.py — klastri liikmed, millel praegu action-lipud:
kogu evidence (missing predicates, action_span, criteria) faili."""
import json
import os
import sys

os.environ['RULE_EXTRACTOR_ENABLE_SOFT'] = '1'
os.environ['RULE_EXTRACTOR_KEEP_DUPLICATES'] = '1'
sys.path.insert(0, '.')

import rule_extractor as rx
from deterministic_rule_risk import assess_rule_risk, finalize_risk

ACTION = {'action_truncated', 'action_predicate_missing', 'action_root_mismatch',
          'action_argument_missing', 'action_hallucinated',
          'action_semantics_unresolved'}

rows = [json.loads(l) for l in open('out/c_tier_gap_annotations.jsonl',
                                    encoding='utf-8')]
ai = [r for r in rows if r.get('fix_hint') == 'action_incomplete']

out = open('out/diag_action_flags.jsonl', 'w', encoding='utf-8')
n = 0
for r in ai:
    sent = r['source_sentence']
    try:
        rules, _ = rx.process_row(sent)
    except Exception:
        continue
    cand = None
    for rule in rules:
        if (rule.get('rule_text') or '') == r['rule_text']:
            cand = rule
            break
    if cand is None and rules:
        rt = set((r['rule_text'] or '').lower().split())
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
    flags = risk.get('flags') or []
    if not (set(flags) & ACTION):
        continue
    m = risk.get('metrics') or {}
    fields = (risk.get('comparison') or {}).get('fields') or {}
    rec = {
        'segment_id': r['segment_id'], 'method': cand.get('method'),
        'source': sent, 'det': cand.get('rule_text'), 'llm': r.get('llm_rule'),
        'flags': flags,
        'acc': m.get('deterministic_acceptance_status'),
        'missing_action_predicates': m.get('missing_action_predicates'),
        'missing_argument_heads': m.get('missing_argument_heads'),
        'action_span': fields.get('action_span'),
        'action_predicate': fields.get('action_predicate'),
        'action_text': (rx._build_deontic(cand).get('action') or {}).get('text'),
    }
    out.write(json.dumps(rec, ensure_ascii=False) + '\n')
    n += 1
    if n % 100 == 0:
        print(n, flush=True)
out.close()
print('kirjas:', n)
