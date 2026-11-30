# -*- coding: utf-8 -*-
"""reassess_c_tier.py — C-taseme 'ainult acceptance-värav' reeglite ümberhindamine.

Klastrianalüüs näitas, et 3 520 C-taseme rida (3 162 unikaalset lauset) on
high-risk AINULT deterministic_acceptance_rejected/review lipu tõttu (kõvad
semantilised lipud puuduvad). Valimi põhjal läbib ~35% isoleeritud
ümbertöötlemisel vastuvõtuvärava — osa tagasilükketest tuleneb kontekstist
(chunk'i-piirid, eelnevate lausete seis), mitte lause enda veast.

Skript:
  1) kogub klastri unikaalsed allikaslaused,
  2) töötleb iga lause eraldi process_row-ga (iter19 konfiguratsioon),
  3) otsib sama rule_text-i ja hindab assess_rule_risk-iga TÄIELIKULT
     (deontic + annotation + metrics),
  4) kirjutab out/c_tier_reassessment.jsonl + kokkuvõtte stdout'i.

Kaivitamine: .venv/Scripts/python.exe -X utf8 reassess_c_tier.py
"""
import json
import os
import sys
import time

os.environ['RULE_EXTRACTOR_ENABLE_SOFT'] = '1'
os.environ['RULE_EXTRACTOR_KEEP_DUPLICATES'] = '1'

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

INPUT = os.path.join(BASE, 'out', 'segments_healed_full_rules_iter19_allhints.jsonl')
OUTPUT = os.path.join(BASE, 'out', 'c_tier_reassessment.jsonl')

STRUCTURED = {
    'deontic_modal', 'modalless_obligation', 'operational_signal',
    'explicit_conditional', 'postposed_conditional', 'constitutive_rule',
    'soft_modal', 'heading_conditional',
}
HARD_FLAGS = {
    'coordination_scope_changed', 'coordination_scope_unresolved',
    'condition_missing', 'condition_operator_changed',
    'action_root_mismatch', 'action_predicate_missing',
    'modal_force_risk', 'ambiguous_normative_trigger',
    'normative_trigger_absent', 'agent_missing_risk',
    'restrictive_modifier_changed',
}


def main():
    from deterministic_rule_risk import finalize_risk, assess_rule_risk

    rows = []
    with open(INPUT, encoding='utf-8') as f:
        for line in f:
            rows.append(json.loads(line))

    cluster_rows = []
    for r in rows:
        if r['method'] not in STRUCTURED:
            continue
        flags = r.get('flags') or []
        if finalize_risk(flags)['risk_level'] != 'high':
            continue
        if set(flags) & HARD_FLAGS:
            continue
        cluster_rows.append(r)
    print(f'klastri ridu: {len(cluster_rows)}', flush=True)

    # unikaalsed (allikaslause, reegeltekst) paarid
    todo = {}
    for r in cluster_rows:
        key = (r['source_sentence'], r['rule_text'])
        todo.setdefault(key, r['method'])
    print(f'unikaalseid paare: {len(todo)}', flush=True)

    import rule_extractor as rx

    results = []
    t0 = time.time()
    for i, ((sent, rule_text), method) in enumerate(todo.items(), 1):
        rec = {
            'source_sentence': sent,
            'rule_text': rule_text,
            'method': method,
            'reassessed_status': None,
            'reassessed_risk_level': None,
            'reassessed_flags': [],
        }
        try:
            rules, _ = rx.process_row(sent)
            cand = None
            for rule in rules:
                if (rule.get('rule_text') or '') == rule_text:
                    cand = rule
                    break
            if cand is None:
                rec['reassessed_status'] = 'rule_not_reproduced'
            else:
                deontic = rx._build_deontic(cand)
                risk = assess_rule_risk(
                    cand.get('source_sentence') or '',
                    cand.get('rule_text') or '',
                    deontic, cand.get('annotation'),
                    cand.get('method') or '')
                m = risk.get('metrics') or {}
                rec['reassessed_status'] = m.get(
                    'deterministic_acceptance_status') or 'unknown'
                rec['reassessed_flags'] = risk.get('flags') or []
                rec['reassessed_risk_level'] = finalize_risk(
                    rec['reassessed_flags'],
                    m if isinstance(m, dict) else None,
                )['risk_level']
        except Exception as exc:  # noqa: BLE001 - diagnostika, mitte jooks
            rec['reassessed_status'] = f'error: {type(exc).__name__}'
        results.append(rec)
        if i % 200 == 0:
            el = time.time() - t0
            print(f'{i}/{len(todo)}, {el/60:.0f} min, '
                  f'ETA {el/i*(len(todo)-i)/60:.0f} min', flush=True)

    with open(OUTPUT, 'w', encoding='utf-8') as f:
        for rec in results:
            f.write(json.dumps(rec, ensure_ascii=False) + '\n')

    from collections import Counter
    combo = Counter(
        (r['reassessed_status'], r['reassessed_risk_level']) for r in results)
    print(f'\nValmis: {len(results)} -> {OUTPUT}')
    print('--- (uus staatus, uus riskitase) ---')
    for (st, lvl), n in combo.most_common():
        print(f'  {st} / {lvl}: {n}')
    flips = sum(1 for r in results
                if r['reassessed_status'] == 'accepted'
                and r['reassessed_risk_level'] == 'low')
    print(f'\nA-tasesse liikujaid (accepted + low): {flips}')


if __name__ == '__main__':
    main()
