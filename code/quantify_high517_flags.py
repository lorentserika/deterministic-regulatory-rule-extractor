# -*- coding: utf-8 -*-
"""quantify_high517_flags.py — kõigi 517 (a)-hulga rea lippude statistika.

Ajab iga high517 rea läbi praeguse process_row + assess_rule_risk +
finalize_risk, valib parima reegli (acc, level) ja loendab:
  - acc/level jaotuse parima reegli kaupa,
  - hard-lippude täpse kombinatsiooni (parima reegli peal),
  - iga lipu esinemissageduse,
  - "solo" juhtumid: parimal reeglil on täpselt üks hard-lipp.

Väljund: out/high517_flag_stats.json + stdout kokkuvõte.
"""
import json
import os
import sys
import time
from collections import Counter

os.environ['RULE_EXTRACTOR_ENABLE_SOFT'] = '1'
os.environ['RULE_EXTRACTOR_KEEP_DUPLICATES'] = '1'

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

ACC_RANK = {'accepted': 0, 'review': 1, 'rejected': 2}
LEVEL_RANK = {'low': 0, 'medium': 1, 'high': 2}


def main():
    import rule_extractor as rx
    from deterministic_rule_risk import assess_rule_risk, finalize_risk

    rows = []
    with open(os.path.join(BASE, 'out', 'condunres_targets.jsonl'),
              encoding='utf-8') as f:
        for line in f:
            r = json.loads(line)
            if r['origin'] == 'high517':
                rows.append(r)
    print(f'high517 ridu: {len(rows)}', flush=True)

    combo_stats = Counter()
    flag_stats = Counter()
    status_stats = Counter()
    solo_stats = Counter()
    per_row = []
    t0 = time.time()
    for i, r in enumerate(rows, 1):
        sent = r['source_sentence']
        try:
            rules, _ = rx.process_row(sent)
        except Exception as exc:  # noqa: BLE001
            status_stats[f'error:{type(exc).__name__}'] += 1
            per_row.append({'segment_id': r['segment_id'],
                            'status': 'error'})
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
            level = finalize_risk(risk.get('flags') or [], m)['risk_level']
            key = (ACC_RANK.get(acc, 3), LEVEL_RANK.get(level, 3))
            if key < best_key:
                best_key = key
                best = (acc, level, cand.get('method') or '',
                        sorted(risk.get('flags') or []),
                        risk.get('comparison') or {})
        if best is None:
            status_stats['no_rule'] += 1
            per_row.append({'segment_id': r['segment_id'],
                            'status': 'no_rule'})
            continue
        acc, level, method, flags, comp = best
        status_stats[f'{acc}/{level}'] += 1
        hard = tuple(f for f in flags
                     if not f.startswith('deterministic_acceptance'))
        combo_stats[hard] += 1
        for f in hard:
            flag_stats[f] += 1
        if len(hard) == 1:
            solo_stats[hard[0]] += 1
        per_row.append({
            'segment_id': r['segment_id'],
            'status': f'{acc}/{level}',
            'method': method,
            'hard_flags': list(hard),
            'failures': comp.get('failures') or [],
            'unresolved': comp.get('unresolved') or [],
            'old_acceptance': r.get('old_acceptance'),
        })
        if i % 100 == 0:
            print(f'{i}/517, {(time.time()-t0)/60:.1f} min', flush=True)

    report = {
        'n_rows': len(rows),
        'elapsed_s': round(time.time() - t0, 1),
        'status': dict(status_stats.most_common()),
        'flag_freq': dict(flag_stats.most_common()),
        'solo_flag': dict(solo_stats.most_common()),
        'combos': [{'flags': list(k), 'n': v}
                   for k, v in combo_stats.most_common(60)],
    }
    out_path = os.path.join(BASE, 'out', 'high517_flag_stats.json')
    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump({'summary': report, 'rows': per_row}, f,
                  ensure_ascii=False, indent=1)
    print(f'\n=== STATUUSED ({time.time()-t0:.0f} s) ===')
    for k, v in status_stats.most_common():
        print(f'  {k}: {v}')
    print('--- lipu sagedus ---')
    for k, v in flag_stats.most_common(30):
        print(f'  {k}: {v}')
    print('--- SOLO (ainuke hard-lipp parimal reeglil) ---')
    for k, v in solo_stats.most_common(30):
        print(f'  {k}: {v}')
    print('--- top kombod ---')
    for k, v in combo_stats.most_common(25):
        print(f'  {v}x {list(k)}')
    print(f'\nsalvestatud: {out_path}')


if __name__ == '__main__':
    main()
