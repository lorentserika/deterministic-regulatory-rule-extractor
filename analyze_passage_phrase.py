# -*- coding: utf-8 -*-
"""analyze_passage_phrase.py — rangem kontroll: kas LLM-i IF-tingimus
leidub FRAASI tasemel (sisusona-bigrammide katvus) passage'i
mones konkreetses segmentides, mitte ainult uksiktokenitena.

Fookus: condition_missing still-high read. Naitena ka action_incomplete.

Valjund: out/passage_phrase_analysis.jsonl + stdout kokkuvote + naited.
"""
import json
import os
import re
from collections import Counter, defaultdict

BASE = os.path.dirname(os.path.abspath(__file__))
ANNOT = os.path.join(BASE, 'out', 'c_tier_gap_annotations.jsonl')
SEGS = os.path.join(BASE, 'out', 'segments_healed.jsonl')
OUT = os.path.join(BASE, 'out', 'passage_phrase_analysis.jsonl')

STOP = set('''a an the and or of to in for on at by with from as is are was
were be been being it its this that these those he she they we you i not no
shall must may can will would should could if then than when where which who
whom whose what do does did have has had each any all such other into about
between under over after before during per within without upon'''.split())

TOK = re.compile(r"[a-z][a-z0-9\-]+")
IFRE = re.compile(r'\bIF\b(.*?)\bTHEN\b', re.I | re.S)


def toks(text):
    return [t for t in TOK.findall((text or '').lower())
            if t not in STOP and len(t) > 2]


def bigrams(ts):
    return set(zip(ts, ts[1:]))


def main():
    seg_by_id = {}
    docs = defaultdict(list)
    with open(SEGS, encoding='utf-8') as f:
        for line in f:
            s = json.loads(line)
            seg_by_id[s['segment_id']] = s
            docs[s['doc_id']].append(
                (s.get('segment_index', 0), s['segment_id'],
                 s.get('text') or ''))
    doc = sorted(docs['DOC2026_01'])

    still_high = set()
    for hint in ('condition_missing', 'action_incomplete',
                 'coordination_scope'):
        p = os.path.join(BASE, 'out', f'cluster_movement_{hint}.jsonl')
        with open(p, encoding='utf-8') as f:
            for line in f:
                r = json.loads(line)
                if (r.get('new_status') or '').endswith('/high'):
                    still_high.add((r['rule_text'], r['source_sentence']))

    stats = Counter()
    by_hint = defaultdict(Counter)
    examples = []
    out = open(OUT, 'w', encoding='utf-8')

    with open(ANNOT, encoding='utf-8') as f:
        rows = [json.loads(line) for line in f]

    for r in rows:
        if r.get('fix_hint') not in ('condition_missing',
                                     'action_incomplete',
                                     'coordination_scope'):
            continue
        if (r['rule_text'], r['source_sentence']) not in still_high:
            continue
        m = IFRE.search(r.get('llm_rule') or '')
        hint = r['fix_hint']
        if not m:
            stats['no_if_clause'] += 1
            by_hint[hint]['no_if_clause'] += 1
            continue
        cond = m.group(1)
        src_t = set(toks(r['source_sentence']))
        cond_t = toks(cond)
        cond_added = [t for t in cond_t if t not in src_t]
        cond_bg = bigrams(cond_t)
        # ainult bigrammid, kus vahemalt iks sona on "lisatud"
        cond_bg_added = {bg for bg in cond_bg
                         if bg[0] in cond_added or bg[1] in cond_added}
        if not cond_added:
            stats['cond_no_added'] += 1
            by_hint[hint]['cond_no_added'] += 1
            continue

        seg = seg_by_id.get(r['segment_id'])
        if seg is None:
            stats['segment_not_found'] += 1
            continue
        idx = next(i for i, (_, sid, _) in enumerate(doc)
                   if sid == r['segment_id'])
        src_sent = (r['source_sentence'] or '').strip()

        best_cov, best_j, best_d = 0.0, None, None
        best_bgcov = 0.0
        for j in range(max(0, idx - 20), min(len(doc), idx + 21)):
            txt = doc[j][2]
            if j == idx or (src_sent and src_sent in txt):
                continue
            tt = toks(txt)
            tset = set(tt)
            cov = (len([t for t in cond_added if t in tset])
                   / len(cond_added))
            bgcov = 0.0
            if cond_bg_added:
                tb = bigrams(tt)
                bgcov = len(cond_bg_added & tb) / len(cond_bg_added)
            score = 0.5 * cov + 0.5 * bgcov
            if score > best_cov:
                best_cov, best_j, best_d = score, j, j - idx
                best_bgcov = bgcov
                best_tokcov = cov

        cat = ('phrase_found' if best_bgcov >= 0.5 and best_tokcov >= 0.7
               else 'tokens_only' if best_tokcov >= 0.7
               else 'weak')
        stats[cat] += 1
        by_hint[hint][cat] += 1
        rec = {'segment_id': r['segment_id'], 'fix_hint': hint,
               'llm_condition': cond.strip(),
               'source_sentence': r['source_sentence'],
               'tok_cov': round(best_tokcov, 3),
               'bg_cov': round(best_bgcov, 3),
               'dist': best_d, 'category': cat}
        if best_j is not None:
            rec['best_context_segment'] = doc[best_j][2][:300]
        if cat == 'phrase_found' and len(examples) < 8:
            examples.append(rec)
        out.write(json.dumps(rec, ensure_ascii=False) + '\n')
    out.close()

    total = sum(v for k, v in stats.items()
                if k in ('phrase_found', 'tokens_only', 'weak'))
    print(f'=== IF-tingimuse fraasi-analuus (still-high, n={total}) ===')
    for k, n in stats.most_common():
        print(f'  {k}: {n} ({100 * n / max(total, 1):.1f}%)')
    print('\nfix_hint kaupa:')
    for h, c in by_hint.items():
        print(f'  {h}: {dict(c)}')
    print('\n=== NAITED (phrase_found) ===')
    for e in examples:
        print(f"\n[{e['segment_id']}] dist={e['dist']} "
              f"tok={e['tok_cov']} bg={e['bg_cov']}")
        print(f"  LLM tingimus: {e['llm_condition'][:150]}")
        print(f"  kontekst:     {e.get('best_context_segment', '')[:200]}")


if __name__ == '__main__':
    main()
