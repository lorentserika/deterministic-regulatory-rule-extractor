# -*- coding: utf-8 -*-
"""assess_fallback_pairs.py — conditional_unresolved LLM-paaride trust-kontroll +
juurpõhjuse esmane klasterdamine.

Iga paired rea kohta (out/condunres_llm_coverage.jsonl, status=paired):
  1) LLM-reegel: kas process_row(llm_rule) annab struktureeritud reegli?
  2) LLM-reegli grounding LAHTELAUSE vastu: assess_rule_risk(source, llm)
     D1_source_grounding + D4_deontic_accuracy -> trustable?
  3) PRAGEGUE kood (koik fix'id): kas process_row(source_sentence) annab
     nuud struktureeritud reegli (method mitte hint_fallback /
     conditional_unresolved)? Kui jah -> 'already_fixed_by_current_code'.

Valjund: out/condunres_pairs_trusted.jsonl + stdout kokkuvote.
GPU: RULE_EXTRACTOR_GPU=1 aktiveerib spaCy GPU (kui cupy toimib).

Kaivitamine:
  RULE_EXTRACTOR_GPU=1 .venv/Scripts/python.exe -X utf8 assess_fallback_pairs.py [limit]
"""
import json
import os
import sys
import time

os.environ.setdefault('RULE_EXTRACTOR_ENABLE_SOFT', '1')
os.environ.setdefault('RULE_EXTRACTOR_KEEP_DUPLICATES', '1')

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

INPUT = os.path.join(BASE, 'out', 'condunres_llm_coverage.jsonl')
OUTPUT = os.path.join(BASE, 'out', 'condunres_pairs_trusted.jsonl')

FALLBACK_METHODS = ('hint_fallback', 'conditional_unresolved')


def main():
    import rule_extractor as rx
    from deterministic_rule_risk import assess_rule_risk, finalize_risk

    rows = []
    with open(INPUT, encoding='utf-8') as f:
        for line in f:
            r = json.loads(line)
            if r['status'] == 'paired':
                rows.append(r)
    if len(sys.argv) > 1:
        rows = rows[:int(sys.argv[1])]
    print(f'paare: {len(rows)}', flush=True)

    from collections import Counter
    stats = Counter()
    by_subcat = {}
    t0 = time.time()
    out = open(OUTPUT, 'w', encoding='utf-8')
    for i, r in enumerate(rows, 1):
        src = r['source_sentence']
        llm_text = r['llm_rule']
        rec = dict(r)

        # 1+2) LLM-reegel parse'itav + grounded lahtelause vastu
        try:
            lrules, _ = rx.process_row(llm_text)
        except Exception:  # noqa: BLE001
            lrules = []
        lstruct = [x for x in lrules
                   if x.get('method') not in FALLBACK_METHODS]
        if not lstruct:
            rec['trust_status'] = 'llm_not_trustable'
            rec['llm_acceptance'] = 'not_parseable'
            stats['llm_not_parseable'] += 1
        else:
            cand = lstruct[0]
            try:
                risk = assess_rule_risk(
                    src, cand.get('rule_text') or '',
                    rx._build_deontic(cand), cand.get('annotation'),
                    cand.get('method') or '')
                m = risk.get('metrics') or {}
                acc = m.get('deterministic_acceptance_status') or 'unknown'
                da = (risk.get('comparison') or {}).get(
                    'deterministic_acceptance') or {}
                crit = {name: (c.get('status') or 'unknown')
                        for name, c in (da.get('criteria') or {}).items()}
            except Exception:  # noqa: BLE001
                acc, crit = 'error', {}
            rec['llm_acceptance_vs_source'] = acc
            rec['llm_criteria_vs_source'] = crit
            if (crit.get('D1_source_grounding') == 'pass'
                    and crit.get('D4_deontic_accuracy') == 'pass'):
                rec['trust_status'] = 'trustable'
                stats['trustable'] += 1
            else:
                rec['trust_status'] = 'llm_not_trustable'
                for name, st in crit.items():
                    if st not in ('pass', 'not_applicable'):
                        stats[f'llm_fail::{name}:{st}'] += 1

        # 3) kas PRAEGUNE kood struktureerib lahtelause juba ise?
        try:
            srules, _ = rx.process_row(src)
        except Exception:  # noqa: BLE001
            srules = []
        sstruct = [x for x in srules
                   if x.get('method') not in FALLBACK_METHODS]
        if sstruct:
            best = sstruct[0]
            try:
                risk = assess_rule_risk(
                    src, best.get('rule_text') or '',
                    rx._build_deontic(best), best.get('annotation'),
                    best.get('method') or '')
                m = risk.get('metrics') or {}
                acc = m.get('deterministic_acceptance_status') or 'unknown'
                level = finalize_risk(risk.get('flags') or [], m)[
                    'risk_level']
            except Exception:  # noqa: BLE001
                acc, level = 'error', 'high'
            rec['now_structured'] = True
            rec['now_method'] = best.get('method')
            rec['now_rule_text'] = best.get('rule_text') or ''
            rec['now_acceptance'] = acc
            rec['now_risk_level'] = level
            stats['now_structured'] += 1
            if level != 'high' and acc != 'rejected':
                stats['now_accepted_lowmed'] += 1
        else:
            rec['now_structured'] = False
            rec['now_methods'] = [x.get('method') for x in srules]
            stats['still_fallback'] += 1

        sc = r.get('subcat') or '?'
        d = by_subcat.setdefault(sc, Counter())
        d[rec.get('trust_status', '?')] += 1
        d['now_structured' if rec.get('now_structured')
           else 'still_fallback'] += 1

        out.write(json.dumps(rec, ensure_ascii=False) + '\n')
        if i % 250 == 0:
            el = time.time() - t0
            print(f'{i}/{len(rows)}, {el / 60:.0f} min', flush=True)
    out.close()

    print('\n=== SUMMA ===')
    for k, n in stats.most_common(25):
        print(f'  {k}: {n}')
    print('\n=== subcat kaupa ===')
    for c, d in by_subcat.items():
        print(f'  {c}: {dict(d)}')


if __name__ == '__main__':
    main()
