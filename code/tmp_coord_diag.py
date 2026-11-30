# -*- coding: utf-8 -*-
"""Diagnoos: coordination_scope klastri näidised läbi process_row + risk."""
import json
import os
import sys

os.environ['RULE_EXTRACTOR_ENABLE_SOFT'] = '1'
os.environ['RULE_EXTRACTOR_KEEP_DUPLICATES'] = '1'

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import rule_extractor as rx  # noqa: E402
from deterministic_rule_risk import assess_rule_risk, finalize_risk  # noqa: E402

rows = []
with open(os.path.join(BASE, 'out', 'c_tier_gap_annotations.jsonl'),
          encoding='utf-8') as f:
    for line in f:
        r = json.loads(line)
        if r.get('fix_hint') == 'coordination_scope':
            rows.append(r)

import random
random.seed(7)
changed = [r for r in rows if 'coordination_scope_changed' in (r.get('flags') or [])]
unresolved = [r for r in rows
              if 'coordination_scope_unresolved' in (r.get('flags') or [])
              and 'coordination_scope_changed' not in (r.get('flags') or [])]
sample = random.sample(changed, 12) + random.sample(unresolved, 12)

for r in sample:
    sent = r['source_sentence']
    try:
        rules, _ = rx.process_row(sent)
    except Exception as exc:  # noqa: BLE001
        print(f"=== {r['segment_id']} ERROR {exc}")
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
    kind = ('CHANGED' if 'coordination_scope_changed' in (r.get('flags') or [])
            else 'UNRESOLVED')
    print(f"\n=== {r['segment_id']} [{kind}]")
    print("SENT:", sent[:250])
    print("RULE(iter19):", (r['rule_text'] or '')[:250])
    if cand is None:
        print("  -> reeglit ei taastekitatud")
        continue
    risk = assess_rule_risk(
        cand.get('source_sentence') or '', cand.get('rule_text') or '',
        rx._build_deontic(cand), cand.get('annotation'),
        cand.get('method') or '')
    level = finalize_risk(risk.get('flags') or [], risk.get('metrics') or {})[
        'risk_level']
    print("RULE(now):", (cand.get('rule_text') or '')[:250])
    print("level:", level, "| flags:",
          [f for f in risk.get('flags') or [] if 'coord' in f])
    cmp_fields = (risk.get('comparison') or {}).get('fields') or {}
    for name in ('coordination_operator', 'coordination_scope'):
        fld = cmp_fields.get(name) or {}
        print(f"  {name}: status={fld.get('status')} reason={fld.get('reason')}")
        src = fld.get('source')
        rl = fld.get('rule')
        print(f"    source={json.dumps(src, ensure_ascii=False)[:500]}")
        print(f"    rule  ={json.dumps(rl, ensure_ascii=False)[:500]}")
