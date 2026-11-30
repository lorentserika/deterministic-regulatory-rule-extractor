# -*- coding: utf-8 -*-
"""diag_deep_action.py — 25 action_incomplete näidet läbi process_row +
assess_rule_risk; väljastab D-kriteeriumid, evidence, action_span detailid."""
import json
import os
import sys

os.environ['RULE_EXTRACTOR_ENABLE_SOFT'] = '1'
os.environ['RULE_EXTRACTOR_KEEP_DUPLICATES'] = '1'
sys.path.insert(0, '.')

import rule_extractor as rx
from deterministic_rule_risk import assess_rule_risk, finalize_risk

rows = [json.loads(l) for l in open('out/c_tier_gap_annotations.jsonl',
                                    encoding='utf-8')]
ai = [r for r in rows if r.get('fix_hint') == 'action_incomplete']
# võta segu eri meetoditest
sample = ai[::50][:25]

for r in sample:
    sent = r['source_sentence']
    rules, _ = rx.process_row(sent)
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
    print('=' * 90)
    print('SID:', r['segment_id'], '|', r['method'])
    print('SRC:', sent[:200])
    print('DET:', r['rule_text'][:200])
    print('LLM:', (r['llm_rule'] or '')[:200])
    if cand is None:
        print('  !! rule_not_reproduced; rules:', len(rules))
        continue
    risk = assess_rule_risk(cand.get('source_sentence') or '',
                            cand.get('rule_text') or '',
                            rx._build_deontic(cand), cand.get('annotation'),
                            cand.get('method') or '')
    m = risk.get('metrics') or {}
    acc = m.get('deterministic_acceptance_status')
    level = finalize_risk(risk.get('flags') or [], m)['risk_level']
    print('  ACC/LEVEL:', acc, '/', level)
    print('  FLAGS:', risk.get('flags'))
    crit = (risk.get('comparison') or {}).get(
        'deterministic_acceptance', {}).get('criteria') or {}
    for k, v in crit.items():
        if isinstance(v, dict):
            st = v.get('status')
            if st not in ('pass', None):
                ev = str(v.get('evidence'))[:150]
                print(f'    {k}: {st} | {ev}')
    fields = ((risk.get('comparison') or {}).get('fields') or {})
    aspan = fields.get('action_span') or {}
    if aspan:
        print('    action_span:', json.dumps(aspan, ensure_ascii=False)[:250])
