# -*- coding: utf-8 -*-
"""measure_inline_cond_movement.py — inline-tingimuste liikumise mõõtmine ON/OFF.

Loeb out/inline_cond_targets.jsonl (+ struktuuriklassid
out/inline_cond_classes.jsonl), ajab iga lause läbi process_row KAHE korra:
  OFF: RULE_EXTRACTOR_FRONTED_COND=0, RULE_EXTRACTOR_M4_ADVMOD_MARK=0
  ON : mõlemad =1 (vaikimisi)
Iga režiimi kohta võetakse rea PARIM reegel (accepted>review>rejected,
low>medium>high) ning salvestatakse acc/level. "moved" = ON-režiimis on
reegel, mille level != 'high' ja acc != 'rejected', kus OFF-režiimis
sellist polnud.

Kasutus:
  RULE_EXTRACTOR_GPU=1 .venv/Scripts/python.exe -X utf8 measure_inline_cond_movement.py [limit]
Väljund: out/cluster_movement_inline_cond.jsonl + stdout kokkuvõte.
"""
import json
import os
import sys
import time

os.environ['RULE_EXTRACTOR_ENABLE_SOFT'] = '1'
os.environ['RULE_EXTRACTOR_KEEP_DUPLICATES'] = '1'

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

TARGETS = os.path.join(BASE, 'out', 'inline_cond_targets.jsonl')
CLASSES = os.path.join(BASE, 'out', 'inline_cond_classes.jsonl')

ACC_RANK = {'accepted': 0, 'review': 1, 'rejected': 2}
LEVEL_RANK = {'low': 0, 'medium': 1, 'high': 2}


def best_rule(rows):
    best = None
    best_key = (9, 9)
    for acc, level, cand, flags in rows:
        key = (ACC_RANK.get(acc, 3), LEVEL_RANK.get(level, 3))
        if key < best_key:
            best_key = key
            best = (acc, level, cand, flags)
    return best


def main():
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 0

    import rule_extractor as rx
    from deterministic_rule_risk import assess_rule_risk, finalize_risk

    rows = []
    with open(TARGETS, encoding='utf-8') as f:
        for line in f:
            rows.append(json.loads(line))
    classes = {}
    with open(CLASSES, encoding='utf-8') as f:
        for line in f:
            r = json.loads(line)
            classes[(r['segment_id'], r['source_sentence'])] = r
    if limit:
        rows = rows[:limit]
    print(f'inline-cond sihtmärk: {len(rows)} liiget', flush=True)

    from collections import Counter
    stats = Counter()
    out_path = os.path.join(BASE, 'out', 'cluster_movement_inline_cond.jsonl')
    t0 = time.time()
    with open(out_path, 'w', encoding='utf-8') as out:
        for i, r in enumerate(rows, 1):
            sent = r['source_sentence']
            key = (r['segment_id'], sent)
            cls = classes.get(key, {}).get('struct_class', '?')
            rec = {'segment_id': r['segment_id'], 'origin': r['origin'],
                   'struct_class': cls, 'source_sentence': sent}
            for mode, env in (('off', {'RULE_EXTRACTOR_FRONTED_COND': '0',
                                       'RULE_EXTRACTOR_M4_ADVMOD_MARK': '0',
                                       'RULE_EXTRACTOR_M4_TEMPORAL': '0',
                                       'RULE_EXTRACTOR_M4_GERUND_CLIMB': '0',
                                       'RULE_EXTRACTOR_M4_EXPL_GUARD': '0',
                                       'RULE_EXTRACTOR_M4_MAIN_MD': '0',
                                       'RULE_RISK_TEMPORAL_COND_SCOPE': '0'}),
                              ('on', {'RULE_EXTRACTOR_FRONTED_COND': '1',
                                      'RULE_EXTRACTOR_M4_ADVMOD_MARK': '1',
                                      'RULE_EXTRACTOR_M4_TEMPORAL': '1',
                                      'RULE_EXTRACTOR_M4_GERUND_CLIMB': '1',
                                      'RULE_EXTRACTOR_M4_EXPL_GUARD': '1',
                                      'RULE_EXTRACTOR_M4_MAIN_MD': '1',
                                      'RULE_RISK_TEMPORAL_COND_SCOPE': '1'})):
                os.environ.update(env)
                try:
                    rules, _ = rx.process_row(sent)
                except Exception as exc:  # noqa: BLE001
                    rec[f'{mode}_status'] = f'error:{type(exc).__name__}'
                    continue
                assessed = []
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
                    assessed.append((acc, level, cand,
                                     risk.get('flags') or []))
                best = best_rule(assessed)
                rec[f'{mode}_n_rules'] = len(rules)
                if best is None:
                    rec[f'{mode}_status'] = 'no_rule'
                else:
                    acc, level, cand, flags = best
                    rec[f'{mode}_status'] = f'{acc}/{level}'
                    rec[f'{mode}_rule_text'] = cand.get('rule_text') or ''
                    rec[f'{mode}_method'] = cand.get('method') or ''
                    rec[f'{mode}_flags'] = sorted(flags)
            off_ok = (rec.get('off_status') not in (None, 'no_rule')
                      and not rec['off_status'].startswith('rejected')
                      and not rec['off_status'].endswith('/high')
                      and not rec['off_status'].startswith('error'))
            on_ok = (rec.get('on_status') not in (None, 'no_rule')
                     and not rec['on_status'].startswith('rejected')
                     and not rec['on_status'].endswith('/high')
                     and not rec['on_status'].startswith('error'))
            rec['off_ok'] = bool(off_ok)
            rec['on_ok'] = bool(on_ok)
            moved = on_ok and not off_ok
            rec['moved'] = moved
            stats[(r['origin'], cls, 'off_ok' if off_ok else 'off_bad')] += 1
            stats[(r['origin'], cls, 'on_ok' if on_ok else 'on_bad')] += 1
            if moved:
                stats[(r['origin'], cls, 'MOVED')] += 1
                stats[(r['origin'], 'MOVED')] += 1
            if off_ok and not on_ok:
                stats[(r['origin'], cls, 'REGRESSED')] += 1
                stats[(r['origin'], 'REGRESSED')] += 1
            out.write(json.dumps(rec, ensure_ascii=False) + '\n')
            if i % 200 == 0:
                el = time.time() - t0
                print(f'{i}/{len(rows)}, {el/60:.1f} min', flush=True)

    print(f'\n=== LIIKUMINE (aeg {time.time()-t0:.0f} s) ===')
    for k, n in sorted(stats.items(),
                       key=lambda x: tuple(str(p) for p in x[0])):
        print(f'  {"/".join(str(p) for p in k)}: {n}')


if __name__ == '__main__':
    main()
