# -*- coding: utf-8 -*-
"""diagnose_condunres.py — conditional_unresolved high517 juurpõhjused.

Ajab N juhvalimit (a)-hulgast läbi praeguse process_row + assess_rule_risk +
finalize_risk ja prindib rule_text, method, acc/level, lipud, D-kriteeriumite
evidence ning väravate statistika.
"""
import json
import os
import sys
import time

os.environ['RULE_EXTRACTOR_ENABLE_SOFT'] = '1'
os.environ['RULE_EXTRACTOR_KEEP_DUPLICATES'] = '1'

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

ACC_RANK = {'accepted': 0, 'review': 1, 'rejected': 2}
LEVEL_RANK = {'low': 0, 'medium': 1, 'high': 2}


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 28

    import rule_extractor as rx
    from deterministic_rule_risk import assess_rule_risk, finalize_risk

    rows = []
    with open(os.path.join(BASE, 'out', 'condunres_targets.jsonl'),
              encoding='utf-8') as f:
        for line in f:
            r = json.loads(line)
            if r['origin'] == 'high517':
                rows.append(r)
    import random
    rng = random.Random(42)
    rows = rng.sample(rows, min(n, len(rows)))

    from collections import Counter
    flag_stats = Counter()
    status_stats = Counter()
    t0 = time.time()
    for i, r in enumerate(rows, 1):
        sent = r['source_sentence']
        print(f'\n=== a#{i} {r["segment_id"]} (old: {r["old_method"]}/'
              f'{r["old_acceptance"]}) ===')
        print(f'SRC: {sent[:200]}')
        print(f'OLD: {str(r["old_rule_text"])[:180]}')
        print(f'LLM: {str(r.get("llm_rule"))[:180]}')
        try:
            rules, _ = rx.process_row(sent)
        except Exception as exc:  # noqa: BLE001
            print(f'process_row ERROR: {exc}')
            continue
        if not rules:
            print('  REEGLIT POLE')
            status_stats['no_rule'] += 1
            continue
        for j, cand in enumerate(rules, 1):
            risk = assess_rule_risk(
                cand.get('source_sentence') or '',
                cand.get('rule_text') or '',
                rx._build_deontic(cand), cand.get('annotation'),
                cand.get('method') or '')
            m = risk.get('metrics') or {}
            acc = m.get('deterministic_acceptance_status') or 'unknown'
            level = finalize_risk(risk.get('flags') or [], m)['risk_level']
            flags = sorted(risk.get('flags') or [])
            print(f'  rule#{j} [{acc}/{level}] method={cand.get("method")}')
            print(f'    RT: {str(cand.get("rule_text"))[:200]}')
            print(f'    flags: {flags}')
            status_stats[f'{acc}/{level}'] += 1
            hard = [f for f in flags if not f.startswith(
                'deterministic_acceptance')]
            for f in hard:
                flag_stats[f] += 1
            comp = risk.get('comparison') or {}
            fail = comp.get('failures') or []
            unres = comp.get('unresolved') or []
            if fail:
                print(f'    failures: {fail}')
            if unres:
                print(f'    unresolved: {unres}')
            acc_detail = comp.get('deterministic_acceptance') or {}
            for key, val in (acc_detail.get('criteria') or {}).items():
                if val.get('status') not in (None, 'pass'):
                    print(f'    {key}={val["status"]}: '
                          f'{str(val.get("evidence"))[:180]}')
    print(f'\n=== KOKKUVÕTE ({time.time()-t0:.0f} s) ===')
    for k, v in status_stats.most_common():
        print(f'  {k}: {v}')
    print('--- lipud ---')
    for k, v in flag_stats.most_common(25):
        print(f'  {k}: {v}')


if __name__ == '__main__':
    main()
