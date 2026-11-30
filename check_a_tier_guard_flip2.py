# -*- coding: utf-8 -*-
"""check_a_tier_guard_flip2.py — A-taseme stabiilsus, EKSTRAKTORI + verifikaatori
valvurite OFF/ON.

Erinevus check_a_tier_guard_flip.py-st: process_row käivitatakse samuti OFF/ON
režiimis (mitte üks kord), sest iter23 fixIC-valvurid on ekstraktori-poolsed.
Muutus = reeglistiku muutus VÕI A-taseme kandidaadi (acc, level, flags) muutus
VÕI kandidaadi kadumine/ilmumine.

Kasutus:
  RULE_EXTRACTOR_GPU=1 .venv/Scripts/python.exe -X utf8 check_a_tier_guard_flip2.py [N]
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

GUARDS = [
    'RULE_EXTRACTOR_FRONTED_COND',
    'RULE_EXTRACTOR_M4_ADVMOD_MARK',
    'RULE_EXTRACTOR_M4_TEMPORAL',
    'RULE_EXTRACTOR_M4_GERUND_CLIMB',
    'RULE_EXTRACTOR_M4_EXPL_GUARD',
    'RULE_EXTRACTOR_M4_MAIN_MD',
    'RULE_RISK_TEMPORAL_COND_SCOPE',
    'RULE_RISK_CU_EPISTEMIC_MAY_CHAIN',
    'RULE_RISK_CU_MATRIX_STATUS',
    'RULE_RISK_CU_RMOD_PUNCT',
    'RULE_RISK_CU_RMOD_MIRROR',
    'RULE_RISK_CU_QSCOPE_MIRROR',
    'RULE_RISK_CU_SHOULD_BEARER',
    'RULE_EXTRACTOR_GENRE_TRIGGERS',
]


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 200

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
    print(f'A-taseme valim: {len(sample)} rida; valvurid: {len(GUARDS)}',
          flush=True)

    diffs = 0
    diffs_candidate = 0
    diffs_ruleset = 0
    for i, r in enumerate(sample, 1):
        sent = r['source_sentence']
        try:
            modes = {}
            for mode in ('0', '1'):
                for g in GUARDS:
                    os.environ[g] = mode
                rules, _ = rx.process_row(sent)
                cand = None
                for rule in rules:
                    if (rule.get('rule_text') or '') == r['rule_text']:
                        cand = rule
                        break
                rule_set = sorted(x.get('rule_text') or '' for x in rules)
                if cand is None:
                    modes[mode] = ('NOT_REPRODUCED', rule_set)
                    continue
                risk = assess_rule_risk(
                    cand.get('source_sentence') or '',
                    cand.get('rule_text') or '',
                    rx._build_deontic(cand), cand.get('annotation'),
                    cand.get('method') or '')
                m = risk.get('metrics') or {}
                acc = m.get('deterministic_acceptance_status') or 'unknown'
                level = finalize_risk(risk.get('flags') or [], m)[
                    'risk_level']
                modes[mode] = ((acc, level, sorted(risk.get('flags') or [])),
                               rule_set)
            if modes['0'][0] != modes['1'][0]:
                diffs += 1
                diffs_candidate += 1
                print(f'MUUTUS(kandidaat): {sent[:90]}')
                print(f"  ON : {modes['1'][0]}")
                print(f"  OFF: {modes['0'][0]}")
            elif modes['0'][1] != modes['1'][1]:
                diffs += 1
                diffs_ruleset += 1
                print(f'MUUTUS(reeglistik): {sent[:90]}')
                print(f"  ON n={len(modes['1'][1])} OFF n={len(modes['0'][1])}")
        except Exception as exc:  # noqa: BLE001
            print(f'error: {type(exc).__name__}: {sent[:60]}')
        if i % 50 == 0:
            print(f'{i}/{len(sample)}', flush=True)
    for g in GUARDS:
        os.environ.pop(g, None)
    print(f'\n=== A-TASE OFF/ON (ekstraktor+verifikaator): '
          f'{diffs}/{len(sample)} muutunud '
          f'(kandidaat: {diffs_candidate}, reeglistik: {diffs_ruleset}) ===')


if __name__ == '__main__':
    main()
