# -*- coding: utf-8 -*-
"""Klassifitseeri coordination_scope klastri juurpõhjused (kõik liikmed)."""
import json
import os
import sys
import time
from collections import Counter

os.environ['RULE_EXTRACTOR_ENABLE_SOFT'] = '1'
os.environ['RULE_EXTRACTOR_KEEP_DUPLICATES'] = '1'

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import rule_extractor as rx  # noqa: E402
from deterministic_rule_risk import assess_rule_risk, finalize_risk  # noqa: E402


def entry_key(e):
    """Koordinatsiooni-kande võti ilma scope-sildita (positsioonideta)."""
    return (
        str(e.get('operator') or ''),
        tuple(sorted(m for m in (e.get('members') or []) if m)),
        str(e.get('status') or ''),
    )


def classify(fields):
    cop = fields.get('coordination_operator') or {}
    csc = fields.get('coordination_scope') or {}
    st_op = str(cop.get('status') or '')
    st_sc = str(csc.get('status') or '')
    if st_sc not in ('changed', 'unresolved') and st_op not in (
            'changed', 'unresolved'):
        return 'ok', {}
    src = csc.get('source') or cop.get('source') or []
    rl = csc.get('rule') or cop.get('rule') or []
    src_keys = Counter(entry_key(e) for e in src)
    rl_keys = Counter(entry_key(e) for e in rl)
    has_andor = any('andor' in str(e.get('connector') or '')
                    for e in list(src) + list(rl))
    src_unres = sum(1 for e in src
                    if str(e.get('status') or '') in ('unresolved',
                                                      'lexical_fallback'))
    rl_unres = sum(1 for e in rl
                   if str(e.get('status') or '') in ('unresolved',
                                                     'lexical_fallback'))
    detail = {
        'op_status': st_op, 'sc_status': st_sc,
        'src_n': len(src), 'rl_n': len(rl),
        'src_unres': src_unres, 'rl_unres': rl_unres,
        'andor': has_andor,
    }
    if st_sc == 'unresolved' or st_op == 'unresolved':
        if src_keys == rl_keys and src_keys:
            cat = 'D_identical_unresolved'
            if has_andor:
                cat = 'D1_andor'
            elif src_unres and src_unres == rl_unres:
                cat = 'D2_list_member_unresolved'
        elif not src and not rl:
            cat = 'D0_empty_unresolved'
        else:
            cat = 'E_asymmetric_unresolved'
        return cat, detail
    # changed
    if not src and rl:
        return 'A_source_empty', detail
    if src and not rl:
        return 'B_real_drop_or_scope_loss', detail
    if src_keys == rl_keys:
        return 'F_scope_label_only', detail
    extra_rule = rl_keys - src_keys
    extra_src = src_keys - rl_keys
    if extra_rule and not extra_src:
        return 'C_rule_extra', detail
    if extra_src and not extra_rule:
        return 'B_real_drop_or_scope_loss', detail
    return 'G_mixed', detail


def main():
    rows = []
    with open(os.path.join(BASE, 'out', 'c_tier_gap_annotations.jsonl'),
              encoding='utf-8') as f:
        for line in f:
            r = json.loads(line)
            if r.get('fix_hint') == 'coordination_scope':
                rows.append(r)
    print(f'liikmeid: {len(rows)}', flush=True)
    stats = Counter()
    level_by_cat = Counter()
    out_path = os.path.join(BASE, 'out', 'coord_root_causes.jsonl')
    t0 = time.time()
    with open(out_path, 'w', encoding='utf-8') as out:
        for i, r in enumerate(rows, 1):
            sent = r['source_sentence']
            rec = {'segment_id': r['segment_id']}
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
                        ov = len(rt & tt) / max(len(rt | tt), 1)
                        if ov > bs:
                            best, bs = rule, ov
                    if bs >= 0.6:
                        cand = best
                if cand is None:
                    rec['category'] = 'rule_not_reproduced'
                else:
                    risk = assess_rule_risk(
                        cand.get('source_sentence') or '',
                        cand.get('rule_text') or '',
                        rx._build_deontic(cand), cand.get('annotation'),
                        cand.get('method') or '')
                    level = finalize_risk(
                        risk.get('flags') or [], risk.get('metrics') or {},
                    )['risk_level']
                    fields = (risk.get('comparison') or {}).get('fields') or {}
                    cat, detail = classify(fields)
                    rec['category'] = cat
                    rec['level'] = level
                    rec.update(detail)
                    level_by_cat[(cat, level)] += 1
                stats[rec['category']] += 1
            except Exception as exc:  # noqa: BLE001
                rec['category'] = f'error:{type(exc).__name__}'
                stats['error'] += 1
            out.write(json.dumps(rec, ensure_ascii=False) + '\n')
            if i % 200 == 0:
                print(f'{i}/{len(rows)} {(time.time()-t0)/60:.0f} min',
                      flush=True)
    print('\n=== KATEGOORIAD ===')
    for k, n in stats.most_common():
        print(f'  {k}: {n}')
    print('\n=== KATEGOORIA x LEVEL ===')
    for (cat, level), n in sorted(level_by_cat.items()):
        print(f'  {cat} | {level}: {n}')


if __name__ == '__main__':
    main()
