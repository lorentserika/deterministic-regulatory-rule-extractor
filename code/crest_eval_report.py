# -*- coding: utf-8 -*-
"""crest_eval_report.py — loeb out/crest_eval.jsonl ja arvutab metrikad.

Väljund: out/crest_eval_summary.json + stdout-kokkuvõte.
"""
import json
import os
import sys
from collections import Counter, defaultdict

BASE = os.path.dirname(os.path.abspath(__file__))
ROWS = os.environ.get(
    'CREST_EVAL_ROWS', os.path.join(BASE, 'out', 'crest_eval.jsonl'))
OUT = os.environ.get(
    'CREST_EVAL_SUMMARY', os.path.join(BASE, 'out', 'crest_eval_summary.json'))

# EPA iter19 meetodi-jaotus (võrdlus)
EPA_METHODS = {
    'deontic_modal': 7472,
    'modalless_obligation': 2155,
    'operational_signal': 1058,
    'explicit_conditional': 579,
    'postposed_conditional': 257,
    'constitutive': 136,
    'soft_modal': 120,
    'heading_conditional': 34,
}


def main():
    rows = [json.loads(l) for l in open(ROWS, encoding='utf-8')]
    print(f'lauseid: {len(rows)}')

    # --- paragrahvi-tase ---
    paras = defaultdict(lambda: {'structured': False, 'rules': [],
                                 'norm': None, 'label': None, 'class': None,
                                 'texts': []})
    for r in rows:
        key = (r['guideline_id'], r['para_index'])
        p = paras[key]
        p['norm'] = r['norm']
        p['label'] = r['label']
        p['class'] = r['para_class']
        p['texts'].append(r['sentence'])
        if r.get('structured'):
            p['structured'] = True
        for rr in r.get('rules') or []:
            if rr.get('structured'):
                p['rules'].append(rr)
        if r.get('best'):
            p['rules'].append(r['best'])

    def dedup_best(rules):
        seen = set()
        best = None
        best_key = (9, 9)
        for rr in rules:
            acc = rr.get('acceptance') or ''
            lvl = rr.get('risk_level') or ''
            key = ({'accepted': 0, 'review': 1, 'rejected': 2}.get(acc, 3),
                   {'low': 0, 'medium': 1, 'high': 2}.get(lvl, 3))
            rt = rr.get('rule_text')
            if key < best_key or (key == best_key and rt not in seen):
                if key < best_key:
                    best = rr
                    best_key = key
            seen.add(rt)
        return best

    # --- 3a: lokaliseerimine ---
    recall_by_norm = {}
    for norm in ('strong', 'moderate', 'weak', 'consensus'):
        sel = [p for p in paras.values()
               if p['class'] == 'annotated' and p['norm'] == norm]
        found = sum(1 for p in sel if p['structured'])
        recall_by_norm[norm] = {
            'n': len(sel), 'found': found,
            'recall': round(found / len(sel), 4) if sel else None,
        }
    annotated = [p for p in paras.values() if p['class'] == 'annotated']
    unannotated = [p for p in paras.values() if p['class'] == 'unannotated']
    negative = [p for p in paras.values() if p['class'] == 'negative']
    localization = {
        'annotated_total': len(annotated),
        'annotated_found': sum(1 for p in annotated if p['structured']),
        'recall_total': round(
            sum(1 for p in annotated if p['structured']) / len(annotated), 4),
        'by_norm': recall_by_norm,
        'unannotated_total': len(unannotated),
        'unannotated_with_rule': sum(
            1 for p in unannotated if p['structured']),
        'unannotated_rate': round(
            sum(1 for p in unannotated if p['structured'])
            / len(unannotated), 4),
        'negative_total': len(negative),
        'negative_with_rule': sum(1 for p in negative if p['structured']),
        'negative_rate': round(
            sum(1 for p in negative if p['structured']) / max(1, len(negative)),
            4),
    }

    # --- 3b: jõu-validatsioon (gold norm × meie strength) ---
    agreement = Counter()
    strength_detail = defaultdict(Counter)
    for p in paras.values():
        if p['class'] != 'annotated' or not p['structured']:
            continue
        best = dedup_best(p['rules'])
        if best is None:
            continue
        strength = best.get('strength') or 'other'
        agreement[(p['norm'], strength)] += 1
        strength_detail[p['norm']][
            f"{best.get('method')}/{best.get('modal_type')}"] += 1
    agreement_matrix = {
        norm: {s: agreement[(norm, s)]
               for s in ('obligation', 'soft', 'other')}
        for norm in ('strong', 'moderate', 'weak', 'consensus')
    }

    # --- 3c: meetodi-jaotus vs EPA ---
    method_counts = Counter()
    for r in rows:
        for rr in ([r['best']] if r.get('best') else []):
            method_counts[rr['method']] += 1
    crest_total = sum(method_counts.values()) or 1
    epa_total = sum(EPA_METHODS.values())
    method_compare = {}
    for m in sorted(set(method_counts) | set(EPA_METHODS)):
        method_compare[m] = {
            'crest_n': method_counts.get(m, 0),
            'crest_pct': round(100 * method_counts.get(m, 0) / crest_total, 1),
            'epa_n': EPA_METHODS.get(m, 0),
            'epa_pct': round(100 * EPA_METHODS.get(m, 0) / epa_total, 1),
        }

    # --- näidised ---
    # --- näidised ---
    # vahelejäänud paragrahvide "miks" — kas midagi struktureerimata ikka tekkis
    para_fallback = defaultdict(list)
    for r in rows:
        if r.get('structured'):
            continue
        info = []
        if r.get('best_unstructured_method'):
            info.append(r['best_unstructured_method'])
        if r.get('n_rules') == 0 and not r.get('skipped_short'):
            info.append('no_rules')
        if r.get('skipped_short'):
            info.append('short')
        if info:
            para_fallback[(r['guideline_id'], r['para_index'])].extend(info)

    def para_text(p):
        return ' '.join(p['texts'])[:400]

    def sample(preds, n):
        out = []
        for (gid, _pi), p in paras.items():
            if not preds(p):
                continue
            best = dedup_best(p['rules'])
            out.append({
                'guideline_id': gid,
                'label': p['label'], 'norm': p['norm'],
                'fallback_signals': sorted(set(
                    para_fallback.get((gid, _pi), []))),
                'text': para_text(p),
                'rule': (best or {}).get('rule_text'),
                'method': (best or {}).get('method'),
                'modal_type': (best or {}).get('modal_type'),
                'acceptance': (best or {}).get('acceptance'),
                'risk_level': (best or {}).get('risk_level'),
                'flags': (best or {}).get('flags'),
            })
            if len(out) >= n:
                break
        return out

    examples = {
        'found_strong': sample(
            lambda p: p['class'] == 'annotated' and p['norm'] == 'strong'
            and p['structured'], 5),
        'found_weak': sample(
            lambda p: p['class'] == 'annotated' and p['norm'] == 'weak'
            and p['structured'], 5),
        'missed_strong': sample(
            lambda p: p['class'] == 'annotated' and p['norm'] == 'strong'
            and not p['structured'], 8),
        'unannotated_with_rule': sample(
            lambda p: p['class'] == 'unannotated' and p['structured'], 8),
        'negative_with_rule': sample(
            lambda p: p['class'] == 'negative' and p['structured'], 5),
    }

    # lause-taseme statistika
    sent_stats = {
        'sentences': len(rows),
        'skipped_short': sum(1 for r in rows if r.get('skipped_short')),
        'errors': sum(1 for r in rows if r.get('error')),
        'structured_sentences': sum(1 for r in rows if r.get('structured')),
    }

    summary = {
        'localization': localization,
        'agreement_matrix': agreement_matrix,
        'strength_detail': {k: dict(v) for k, v in strength_detail.items()},
        'method_compare': method_compare,
        'sent_stats': sent_stats,
        'examples': examples,
    }
    with open(OUT, 'w', encoding='utf-8') as f:
        json.dump(summary, f, ensure_ascii=False, indent=1)

    print('\n=== LOKALISEERIMINE (paragrahvi-tase) ===')
    print(f"annotated: {localization['annotated_found']}/"
          f"{localization['annotated_total']} = "
          f"{localization['recall_total']}")
    for norm, d in recall_by_norm.items():
        print(f"  {norm}: {d['found']}/{d['n']} = {d['recall']}")
    print(f"unannotated reegliga: {localization['unannotated_with_rule']}/"
          f"{localization['unannotated_total']} = "
          f"{localization['unannotated_rate']}")
    print(f"negative reegliga: {localization['negative_with_rule']}/"
          f"{localization['negative_total']} = {localization['negative_rate']}")
    print('\n=== AGREEMENT (gold norm × meie strength) ===')
    for norm, row in agreement_matrix.items():
        print(f'  {norm}: {row}')
    print('\n=== MEETODID: CREST vs EPA ===')
    for m, d in method_compare.items():
        print(f"  {m}: CREST {d['crest_n']} ({d['crest_pct']}%) vs "
              f"EPA {d['epa_n']} ({d['epa_pct']}%)")
    print(f'\nsalvestatud: {OUT}')


if __name__ == '__main__':
    main()
