# -*- coding: utf-8 -*-
"""measure_verbatim_movement.py — verbatim still-high klastri mõõtmine + diagnostika.

Loeb out/verbatim_still_high.jsonl (kõik read on high-risk, rule_text ==
source_sentence trim-järgselt), ajab iga source_sentence läbi PRAEGUSE
process_row + assess_rule_risk + finalize_risk ja salvestab liikumise koos
D0-D4 kriteeriumite evidence'iga (juurpõhjuste analüüsiks).

Kasutus:
  .venv/Scripts/python.exe -X utf8 measure_verbatim_movement.py [limit]
Väljund: out/cluster_movement_verbatim.jsonl + stdout kokkuvõte.
"""
import json
import os
import sys
import time

os.environ['RULE_EXTRACTOR_ENABLE_SOFT'] = '1'
os.environ['RULE_EXTRACTOR_KEEP_DUPLICATES'] = '1'

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

ANNOT = os.path.join(BASE, 'out', 'verbatim_still_high.jsonl')


def main():
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 0

    import rule_extractor as rx
    from deterministic_rule_risk import assess_rule_risk, finalize_risk

    rows = []
    with open(ANNOT, encoding='utf-8') as f:
        for line in f:
            rows.append(json.loads(line))
    if limit:
        rows = rows[:limit]
    print(f'verbatim still-high: {len(rows)} liiget', flush=True)

    from collections import Counter
    stats = Counter()
    out_path = os.path.join(BASE, 'out', 'cluster_movement_verbatim.jsonl')
    t0 = time.time()
    with open(out_path, 'w', encoding='utf-8') as out:
        for i, r in enumerate(rows, 1):
            sent = r['source_sentence']
            rec = {'rule_text': r['rule_text'], 'source_sentence': sent,
                   'old_flags': r.get('old_flags') or r.get('new_flags') or []}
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
                    rec['method'] = cand.get('method') or ''
                    # --- diagnostika: D-kriteeriumid ja valjavoted ---
                    comp = risk.get('comparison') or {}
                    acc_detail = comp.get('deterministic_acceptance') or {}
                    rec['comparison_status'] = comp.get('status')
                    rec['failures'] = comp.get('failures') or []
                    rec['unresolved'] = comp.get('unresolved') or []
                    rec['d_criteria'] = {
                        key: {'status': val.get('status'),
                              'evidence': val.get('evidence')}
                        for key, val in (acc_detail.get('criteria') or {}).items()
                    }
                    fields = comp.get('fields') or {}
                    rec['field_status'] = {
                        name: str((fields.get(name) or {}).get('status') or '')
                        for name in (
                            'normativity', 'modality', 'norm_bearer', 'agent',
                            'agent_span', 'condition', 'condition_span',
                            'condition_operator', 'action', 'action_span',
                            'action_predicate', 'normative_scope',
                            'restrictive_modifiers', 'argument_roles',
                            'entities', 'quantifier_scope', 'coordination_scope',
                            'temporal_relations', 'event_aspect', 'negation',
                            'deontic_operator', 'deontic_polarity',
                        )
                    }
                    stats[rec['new_status']] += 1
                    moved = level != 'high' and acc != 'rejected'
                    stats['moved_out' if moved else 'still_high'] += 1
            except Exception as exc:  # noqa: BLE001
                rec['new_status'] = f'error:{type(exc).__name__}'
                stats['error'] += 1
            out.write(json.dumps(rec, ensure_ascii=False) + '\n')
            if i % 200 == 0:
                el = time.time() - t0
                print(f'{i}/{len(rows)}, {el/60:.0f} min', flush=True)

    total = max(len(rows), 1)
    print(f'\n=== verbatim LIIKUMINE ===')
    for k, n in stats.most_common():
        print(f'  {k}: {n}')
    print(f'moved_out: {stats["moved_out"]} '
          f'({100 * stats["moved_out"] / total:.1f}%)')


if __name__ == '__main__':
    main()
