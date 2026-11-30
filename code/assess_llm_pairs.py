# -*- coding: utf-8 -*-
"""assess_llm_pairs.py — toru samm 2: LLM-paarilise trust-kontroll.

Kokkulepe: LLM-reegel on 'trustable', kui MEIE deterministlik valideerija
selle vastu võtab — st LLM-reegli tekstist saab struktureeritud reegli
(process_row, mitte hint_fallback) ja assess_rule_risk annab talle
acceptance-statusse, mis ei ole 'rejected'.

Sisend:  out/c_tier_llm_pairs.jsonl
Valjund: out/c_tier_llm_pairs_trusted.jsonl (+ stdout kokkuvote)

Kaivitamine: .venv/Scripts/python.exe -X utf8 assess_llm_pairs.py
"""
import json
import os
import sys
import time

os.environ['RULE_EXTRACTOR_ENABLE_SOFT'] = '1'
os.environ['RULE_EXTRACTOR_KEEP_DUPLICATES'] = '1'

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

INPUT = os.path.join(BASE, 'out', 'c_tier_llm_pairs.jsonl')
OUTPUT = os.path.join(BASE, 'out', 'c_tier_llm_pairs_trusted.jsonl')


def main():
    import rule_extractor as rx
    from deterministic_rule_risk import assess_rule_risk, finalize_risk

    rows = []
    with open(INPUT, encoding='utf-8') as f:
        for line in f:
            rows.append(json.loads(line))
    paired = [r for r in rows if r['status'] == 'paired']
    print(f'paare kokku: {len(rows)}, paired: {len(paired)}', flush=True)

    from collections import Counter
    stats = Counter()
    t0 = time.time()
    with open(OUTPUT, 'w', encoding='utf-8') as out:
        for i, r in enumerate(rows, 1):
            if r['status'] != 'paired':
                r['trust_status'] = 'llm_pair_missing'
                stats['llm_pair_missing'] += 1
                out.write(json.dumps(r, ensure_ascii=False) + '\n')
                continue
            llm_text = r['llm_rule']
            try:
                rules, _ = rx.process_row(llm_text)
            except Exception:  # noqa: BLE001
                rules = []
            structured = [x for x in rules
                          if x.get('method') not in ('hint_fallback',
                                                     'conditional_unresolved')]
            if not structured:
                r['trust_status'] = 'llm_not_trustable'
                r['llm_acceptance'] = 'not_parseable'
                stats['llm_not_trustable'] += 1
            else:
                cand = structured[0]
                try:
                    deontic = rx._build_deontic(cand)
                    risk = assess_rule_risk(
                        llm_text, cand.get('rule_text') or '',
                        deontic, cand.get('annotation'),
                        cand.get('method') or '')
                    m = risk.get('metrics') or {}
                    acc = m.get('deterministic_acceptance_status') or 'unknown'
                    level = finalize_risk(risk.get('flags') or [], m)[
                        'risk_level']
                    comp = risk.get('comparison') or {}
                    da = comp.get('deterministic_acceptance') or {}
                    crit = {name: (c.get('status') or 'unknown')
                            for name, c in (da.get('criteria') or {}).items()}
                except Exception:  # noqa: BLE001
                    acc, level, crit = 'error', 'high', {}
                r['llm_acceptance'] = acc
                r['llm_risk_level'] = level
                r['llm_criteria'] = crit
                # Trust = LLM-reegel ei ole hallutsinatsioon (D1 grounding)
                # ja on deontiliselt korrektne (D4). D2/D3 (spani- ja
                # skoobi-detailid) on MEIE ekstraktsiooni täpsus, mitte
                # LLM-reegli usaldusväärsus — need jäävad diff-andmestikuks.
                if (crit.get('D1_source_grounding') == 'pass'
                        and crit.get('D4_deontic_accuracy') == 'pass'):
                    r['trust_status'] = 'trustable'
                    stats['trustable'] += 1
                else:
                    r['trust_status'] = 'llm_not_trustable'
                    stats[f'llm_not_trustable::{acc}'] += 1
            out.write(json.dumps(r, ensure_ascii=False) + '\n')
            if i % 500 == 0:
                el = time.time() - t0
                print(f'{i}/{len(rows)}, {el/60:.0f} min, {dict(stats)}',
                      flush=True)

    print('\n=== SUMMA ===')
    for k, n in stats.most_common():
        print(f'  {k}: {n}')
    parandatav = stats['trustable']
    print(f'parandatavate baas (trustable paired): {parandatav}')
    # D-kriteeriumite fail-jaotus mitte-trustable'itel
    fails = Counter()
    with open(OUTPUT, encoding='utf-8') as f:
        for line in f:
            r = json.loads(line)
            if r.get('trust_status') == 'llm_not_trustable':
                for name, st in (r.get('llm_criteria') or {}).items():
                    if st not in ('pass', 'not_applicable'):
                        fails[f'{name}:{st}'] += 1
    if fails:
        print('--- mitte-trustable LLM-reeglite D-failid ---')
        for k, n in fails.most_common(10):
            print(f'  {k}: {n}')


if __name__ == '__main__':
    main()
