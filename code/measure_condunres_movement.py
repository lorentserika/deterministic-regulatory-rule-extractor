# -*- coding: utf-8 -*-
"""measure_condunres_movement.py — conditional_unresolved sihtmärgi liikumine.

Loeb out/condunres_targets.jsonl (high517 + nomatch2469), ajab iga lause
process_row kahel režiimil (OFF/ON GUARDS-loendi suhtes) ja hindab PARIMA
reegli. Salvestab rea-taseme tulemused ja kokkuvõtte eraldi (a)/(b) hulkadele.

"moved" ((a)-hulk): ON-režiimis parim reegel pole high/rejected, OFF-is oli.
"structured" ((b)-hulk): ON-is on vähemalt üks reegel.
"accepted_ok": parim reegel accepted ja level in {low, medium}.

Kasutus:
  RULE_EXTRACTOR_GPU=1 .venv/Scripts/python.exe -X utf8 measure_condunres_movement.py [limit]
Väljund: out/cluster_movement_condunres.jsonl + stdout.
"""
import json
import os
import sys
import time

os.environ['RULE_EXTRACTOR_ENABLE_SOFT'] = '1'
os.environ['RULE_EXTRACTOR_KEEP_DUPLICATES'] = '1'

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

TARGETS = os.path.join(BASE, 'out', 'condunres_targets.jsonl')

# iter23 fixCU valvurid (täidetakse fix'ide lisandumisel)
GUARDS = [
    'RULE_RISK_CU_EPISTEMIC_MAY_CHAIN',
    'RULE_RISK_CU_MATRIX_STATUS',
    'RULE_RISK_CU_RMOD_PUNCT',
    'RULE_RISK_CU_RMOD_MIRROR',
    'RULE_RISK_CU_QSCOPE_MIRROR',
    'RULE_RISK_CU_SHOULD_BEARER',
]

ACC_RANK = {'accepted': 0, 'review': 1, 'rejected': 2}
LEVEL_RANK = {'low': 0, 'medium': 1, 'high': 2}


def main():
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 0

    import rule_extractor as rx
    from deterministic_rule_risk import assess_rule_risk, finalize_risk

    rows = []
    with open(TARGETS, encoding='utf-8') as f:
        for line in f:
            rows.append(json.loads(line))
    if limit:
        rows = rows[:limit]
    print(f'condunres sihtmärk: {len(rows)} liiget; valvurid: {GUARDS}',
          flush=True)

    from collections import Counter
    stats = Counter()
    out_path = os.path.join(BASE, 'out', 'cluster_movement_condunres.jsonl')
    t0 = time.time()
    with open(out_path, 'w', encoding='utf-8') as out:
        for i, r in enumerate(rows, 1):
            sent = r['source_sentence']
            rec = {'segment_id': r['segment_id'], 'origin': r['origin'],
                   'source_sentence': sent}
            for mode in ('off', 'on'):
                val = '1' if mode == 'on' else '0'
                for g in GUARDS:
                    os.environ[g] = val
                try:
                    rules, _ = rx.process_row(sent)
                except Exception as exc:  # noqa: BLE001
                    rec[f'{mode}_status'] = f'error:{type(exc).__name__}'
                    continue
                best = None
                best_key = (9, 9)
                for cand in rules:
                    risk = assess_rule_risk(
                        cand.get('source_sentence') or '',
                        cand.get('rule_text') or '',
                        rx._build_deontic(cand), cand.get('annotation'),
                        cand.get('method') or '')
                    m = risk.get('metrics') or {}
                    acc = m.get('deterministic_acceptance_status') or 'unknown'
                    level = finalize_risk(risk.get('flags') or [], m)[
                        'risk_level']
                    key = (ACC_RANK.get(acc, 3), LEVEL_RANK.get(level, 3))
                    if key < best_key:
                        best_key = key
                        best = (acc, level, cand, risk.get('flags') or [])
                rec[f'{mode}_n_rules'] = len(rules)
                if best is None:
                    rec[f'{mode}_status'] = 'no_rule'
                else:
                    acc, level, cand, flags = best
                    rec[f'{mode}_status'] = f'{acc}/{level}'
                    rec[f'{mode}_rule_text'] = cand.get('rule_text') or ''
                    rec[f'{mode}_method'] = cand.get('method') or ''
                    rec[f'{mode}_flags'] = sorted(flags)

            def ok(mode):
                s = rec.get(f'{mode}_status') or ''
                return (s and s != 'no_rule'
                        and not s.startswith('rejected')
                        and not s.endswith('/high')
                        and not s.startswith('error'))

            rec['off_ok'] = bool(ok('off'))
            rec['on_ok'] = bool(ok('on'))
            rec['moved'] = rec['on_ok'] and not rec['off_ok']
            rec['structured_on'] = rec.get('on_status') not in (
                None, 'no_rule') and not str(
                    rec.get('on_status')).startswith('error')
            stats[(r['origin'], 'off', rec.get('off_status', '?'))] += 1
            stats[(r['origin'], 'on', rec.get('on_status', '?'))] += 1
            if rec['moved']:
                stats[(r['origin'], 'MOVED')] += 1
            if rec['off_ok'] and not rec['on_ok']:
                stats[(r['origin'], 'REGRESSED')] += 1
            if rec['origin'] == 'nomatch2469' and rec['structured_on']:
                stats[('nomatch2469', 'structured_on')] += 1
                if rec['on_ok']:
                    stats[('nomatch2469', 'structured_ok_on')] += 1
            out.write(json.dumps(rec, ensure_ascii=False) + '\n')
            if i % 400 == 0:
                el = time.time() - t0
                print(f'{i}/{len(rows)}, {el/60:.1f} min', flush=True)

    print(f'\n=== LIIKUMINE (aeg {time.time()-t0:.0f} s) ===')
    for k, n in sorted(stats.items(),
                       key=lambda x: tuple(str(p) for p in x[0])):
        print(f'  {"/".join(str(p) for p in k)}: {n}')


if __name__ == '__main__':
    main()
