# -*- coding: utf-8 -*-
"""check_a_tier_guard_flip.py — A-taseme stabiilsus valvuri OFF/ON vahel.

Võtab N juhuvalimina A-taseme (iter19 low-risk) rida, käivitab iga rea
extract'ioni korra ja hindab riski KAHEL korral: valvur ON vs OFF.
PASS = ühelgi real ei muutu (acceptance, risk_level) ega lippude hulk.

Kasutus:
  .venv/Scripts/python.exe -X utf8 check_a_tier_guard_flip.py [N] [GUARD ...]
"""
import json
import os
import random
import sys

os.environ['RULE_EXTRACTOR_ENABLE_SOFT'] = '1'
os.environ['RULE_EXTRACTOR_KEEP_DUPLICATES'] = '1'

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

ITER19 = os.path.join(BASE, 'out', 'segments_healed_full_rules_iter19_allhints.jsonl')


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 200
    guards = sys.argv[2:] or ['RULE_RISK_VERBATIM_CONTENT']

    import rule_extractor as rx
    from deterministic_rule_risk import assess_rule_risk, finalize_risk

    rows = []
    with open(ITER19, encoding='utf-8') as f:
        for line in f:
            r = json.loads(line)
            if not (r.get('rule_text') or '').strip():
                continue
            if finalize_risk(r.get('flags') or [], {})['risk_level'] == 'low':
                rows.append(r)
    random.seed(42)
    sample = random.sample(rows, min(n, len(rows)))
    print(f'A-taseme valim: {len(sample)} rida; valvurid: {guards}', flush=True)

    diffs = 0
    for i, r in enumerate(sample, 1):
        sent = r['source_sentence']
        try:
            rules, _ = rx.process_row(sent)
            cand = None
            for rule in rules:
                if (rule.get('rule_text') or '') == r['rule_text']:
                    cand = rule
                    break
            if cand is None:
                continue
            deontic = rx._build_deontic(cand)
            results = {}
            for mode in ('1', '0'):
                for g in guards:
                    os.environ[g] = mode
                risk = assess_rule_risk(
                    cand.get('source_sentence') or '',
                    cand.get('rule_text') or '',
                    deontic, cand.get('annotation'),
                    cand.get('method') or '')
                m = risk.get('metrics') or {}
                acc = m.get('deterministic_acceptance_status') or 'unknown'
                level = finalize_risk(risk.get('flags') or [], m)['risk_level']
                results[mode] = (acc, level, sorted(risk.get('flags') or []))
            if results['1'] != results['0']:
                diffs += 1
                print(f'MUUTUS: {sent[:90]}')
                print(f"  ON : {results['1']}")
                print(f"  OFF: {results['0']}")
        except Exception as exc:  # noqa: BLE001
            print(f'error: {type(exc).__name__}: {sent[:60]}')
        if i % 50 == 0:
            print(f'{i}/{len(sample)}', flush=True)
    for g in guards:
        os.environ.pop(g, None)
    print(f'\n=== A-TASE OFF/ON: {diffs}/{len(sample)} muutunud ===')


if __name__ == '__main__':
    main()
