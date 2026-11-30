# -*- coding: utf-8 -*-
"""measure_a_tier_stability.py — kontrolli, et A-tase (2 122 low-risk
reeglit iter19-s) pole fix-tsüklite käigus kahanenud.

Iga A-taseme rea kohta: käivita source_sentence läbi PRAEGUSE
process_row + assess_rule_risk, leia vastav reegel (täpne rule_text
või token-katvus >= 0.6) ja loenda, kas ta jääb low + accepted/review.

Kasutus:
  .venv/Scripts/python.exe -X utf8 measure_a_tier_stability.py
Väljund: out/a_tier_stability.jsonl + stdout kokkuvõte.
"""
import json
import os
import sys
import time

os.environ['RULE_EXTRACTOR_ENABLE_SOFT'] = '1'
os.environ['RULE_EXTRACTOR_KEEP_DUPLICATES'] = '1'

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

ITER19 = os.path.join(BASE, 'out', 'segments_healed_full_rules_iter19_allhints.jsonl')


def main():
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
    print(f'A-tase: {len(rows)} rida', flush=True)
    assert len(rows) == 2122, f'ootasin 2122, sain {len(rows)}'

    from collections import Counter
    stats = Counter()
    out_path = os.path.join(BASE, 'out', 'a_tier_stability.jsonl')
    t0 = time.time()
    with open(out_path, 'w', encoding='utf-8') as out:
        for i, r in enumerate(rows, 1):
            sent = r['source_sentence']
            rec = {'rule_text': r['rule_text'], 'source_sentence': sent,
                   'old_flags': r.get('flags') or []}
            try:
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
                        ov = (len(rt & tt) / max(len(rt | tt), 1))
                        if ov > bs:
                            best, bs = rule, ov
                    if bs >= 0.6:
                        cand = best
                if cand is None:
                    rec['new_status'] = 'rule_not_reproduced'
                    stats['rule_not_reproduced'] += 1
                    stats['lost'] += 1
                else:
                    risk = assess_rule_risk(
                        cand.get('source_sentence') or '',
                        cand.get('rule_text') or '',
                        rx._build_deontic(cand), cand.get('annotation'),
                        cand.get('method') or '')
                    m = risk.get('metrics') or {}
                    acc = m.get('deterministic_acceptance_status') or 'unknown'
                    level = finalize_risk(risk.get('flags') or [], m)[
                        'risk_level']
                    rec['new_status'] = f'{acc}/{level}'
                    rec['new_flags'] = risk.get('flags') or []
                    rec['new_rule_text'] = cand.get('rule_text') or ''
                    stats[rec['new_status']] += 1
                    kept = level == 'low' and acc in ('accepted', 'review')
                    stats['kept' if kept else 'lost'] += 1
            except Exception as exc:  # noqa: BLE001
                rec['new_status'] = f'error:{type(exc).__name__}'
                stats['error'] += 1
                stats['lost'] += 1
            out.write(json.dumps(rec, ensure_ascii=False) + '\n')
            if i % 200 == 0:
                el = time.time() - t0
                print(f'{i}/{len(rows)}, {el/60:.0f} min', flush=True)

    total = max(len(rows), 1)
    print('\n=== A-TASEME STABIILSUS ===')
    for k, n in stats.most_common():
        print(f'  {k}: {n}')
    print(f'kept: {stats["kept"]} ({100 * stats["kept"] / total:.1f}%)')
    print(f'lost: {stats["lost"]}')


if __name__ == '__main__':
    main()
