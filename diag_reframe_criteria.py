# -*- coding: utf-8 -*-
"""diag_reframe_criteria.py — millised D-kriteeriumid rejektivad
agendi-umberraamise (LLM-tingimus = lause enda sisu) still-high reeglid?
"""
import json
import os
import re
import sys
from collections import Counter

os.environ['RULE_EXTRACTOR_ENABLE_SOFT'] = '1'
os.environ['RULE_EXTRACTOR_KEEP_DUPLICATES'] = '1'
BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

STOP = set('''a an the and or of to in for on at by with from as is are was
were be been being it its this that these those he she they we you i not no
shall must may can will would should could if then than when where which who
whom whose what do does did have has had each any all such other into about
between under over after before during per within without upon'''.split())
TOK = re.compile(r"[a-z][a-z0-9\-]+")


def toks(t):
    return [x for x in TOK.findall((t or '').lower())
            if x not in STOP and len(x) > 2]


IFRE = re.compile(r'\bIF\b(.*?)\bTHEN\b', re.I | re.S)


def main():
    import rule_extractor as rx
    from deterministic_rule_risk import assess_rule_risk

    reframe = set()
    for line in open(os.path.join(BASE, 'out',
                                  'c_tier_gap_annotations.jsonl'),
                     encoding='utf-8'):
        r = json.loads(line)
        if r.get('fix_hint') not in ('condition_missing',
                                     'action_incomplete',
                                     'coordination_scope'):
            continue
        m = IFRE.search(r.get('llm_rule') or '')
        if not m:
            continue
        ct = toks(m.group(1))
        if not ct:
            continue
        st = set(toks(r['source_sentence']))
        if sum(1 for t in ct if t in st) / len(ct) >= 0.7:
            reframe.add((r['rule_text'], r['source_sentence']))

    rows = []
    for hint in ('condition_missing', 'action_incomplete',
                 'coordination_scope'):
        p = os.path.join(BASE, 'out', f'cluster_movement_{hint}.jsonl')
        for line in open(p, encoding='utf-8'):
            r = json.loads(line)
            k = (r['rule_text'], r['source_sentence'])
            if (r.get('new_status') or '').endswith('/high') \
                    and k in reframe:
                rows.append(r)
    print(f'reframe still-high: {len(rows)}', flush=True)

    crit = Counter()
    samples = {}
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 300
    for r in rows[:limit]:
        sent = r['source_sentence']
        try:
            rules, _ = rx.process_row(sent)
            cand = None
            for rule in rules:
                if (rule.get('rule_text') or '') == r['rule_text']:
                    cand = rule
                    break
            if cand is None:
                rt = set(toks(r['rule_text']))
                best, bs = None, 0.0
                for rule in rules:
                    tt = set(toks(rule.get('rule_text')))
                    ov = len(rt & tt) / max(len(rt | tt), 1)
                    if ov > bs:
                        best, bs = rule, ov
                if bs >= 0.6:
                    cand = best
            if cand is None:
                crit['rule_not_reproduced'] += 1
                continue
            risk = assess_rule_risk(
                cand.get('source_sentence') or '',
                cand.get('rule_text') or '',
                rx._build_deontic(cand), cand.get('annotation'),
                cand.get('method') or '')
            cr = (risk.get('metrics', {}).get('criteria')
                  or risk.get('comparison', {})
                  .get('deterministic_acceptance', {})
                  .get('criteria') or {})
            for name, c in cr.items():
                st_ = c.get('status') if isinstance(c, dict) else c
                crit[f'{name}:{st_}'] += 1
                if st_ == 'fail' and name not in samples:
                    ev = c.get('evidence') if isinstance(c, dict) else ''
                    samples[name] = {
                        'sentence': sent[:200],
                        'rule': (cand.get('rule_text') or '')[:200],
                        'evidence': str(ev)[:300]}
        except Exception as exc:  # noqa: BLE001
            crit[f'error:{type(exc).__name__}'] += 1

    print('\n=== kriteeriumite staatused (300 rea peal) ===')
    for k, n in crit.most_common(40):
        print(f'  {k}: {n}')
    print('\n=== naited (iga fail-kriteerium) ===')
    for name, s in samples.items():
        print(f"\n[{name}]")
        print('  sent:', s['sentence'])
        print('  rule:', s['rule'])
        print('  evi :', s['evidence'])


if __name__ == '__main__':
    main()
