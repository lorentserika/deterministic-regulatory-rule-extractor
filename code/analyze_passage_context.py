# -*- coding: utf-8 -*-
"""analyze_passage_context.py — kas LLM-i lisatud komponendid (tingimus /
tegevuse laiend / koordinatsioon) leiduvad samas dokumendi-lõigus?

Loogika:
1. Võta trustable märgendused (c_tier_gap_annotations.jsonl) kolmest
   suurest klastrist, mis jäid still-high (cluster_movement_*.jsonl).
2. LLM-reegli "lisatud tokenid" = sisusõnad, mis on llm_rule-is, aga
   mida source_sentence-is pole.
3. Leia segmendi lõik (doc_id + segment_index naabrused
   segments_healed.jsonl-ist) ja mõõda, kui suur osa lisatud tokenitest
   esineb lõigu TEISTES segmentides (ja kus: eelnev / järgnev / kaugemal).

Väljund: out/passage_context_analysis.jsonl + stdout kokkuvõte.
"""
import json
import os
import re
from collections import Counter, defaultdict

BASE = os.path.dirname(os.path.abspath(__file__))
ANNOT = os.path.join(BASE, 'out', 'c_tier_gap_annotations.jsonl')
SEGS = os.path.join(BASE, 'out', 'segments_healed.jsonl')
OUT = os.path.join(BASE, 'out', 'passage_context_analysis.jsonl')

CLUSTERS = ['coordination_scope', 'condition_missing', 'action_incomplete']

STOP = set('''a an the and or of to in for on at by with from as is are was
were be been being it its this that these those he she they we you i not no
shall must may can will would should could if then than when where which who
whom whose what do does did have has had each any all such other into about
between under over after before during per within without upon'''.split())

TOK = re.compile(r"[a-z][a-z0-9\-]+")


def toks(text):
    return [t for t in TOK.findall((text or '').lower())
            if t not in STOP and len(t) > 2]


def main():
    # 1) segmendid: doc_id -> [ (index, segment_id, text) ]
    seg_by_id = {}
    docs = defaultdict(list)
    with open(SEGS, encoding='utf-8') as f:
        for line in f:
            s = json.loads(line)
            seg_by_id[s['segment_id']] = s
            docs[s['doc_id']].append(
                (s.get('segment_index', 0), s['segment_id'],
                 s.get('text') or ''))
    for d in docs.values():
        d.sort()
    print(f'dokumente: {len(docs)}, segmente: {seg_by_id.__len__()}',
          flush=True)

    # 2) still-high liikmed liikumisfailidest (voti: rule_text+source)
    still_high = {}
    for hint in CLUSTERS:
        p = os.path.join(BASE, 'out', f'cluster_movement_{hint}.jsonl')
        with open(p, encoding='utf-8') as f:
            for line in f:
                r = json.loads(line)
                if (r.get('new_status') or '').endswith('/high'):
                    still_high[(r['rule_text'], r['source_sentence'])] = True

    # 3) annotatsioonid
    rows = []
    with open(ANNOT, encoding='utf-8') as f:
        for line in f:
            r = json.loads(line)
            if r.get('fix_hint') in CLUSTERS:
                rows.append(r)

    stats = Counter()
    by_hint = defaultdict(Counter)
    out = open(OUT, 'w', encoding='utf-8')

    for r in rows:
        key = (r['rule_text'], r['source_sentence'])
        moved = key not in still_high
        src_t = set(toks(r['source_sentence']))
        llm_t = toks(r.get('llm_rule') or '')
        added = [t for t in llm_t if t not in src_t]
        # unikaalsed, jarjestatult
        seen = set()
        added = [t for t in added if not (t in seen or seen.add(t))]
        rec = {'segment_id': r['segment_id'], 'fix_hint': r['fix_hint'],
               'moved_out': moved, 'added_tokens': added,
               'llm_rule': r.get('llm_rule'),
               'source_sentence': r['source_sentence']}
        hint = r['fix_hint']
        if not added:
            stats['no_added_tokens'] += 1
            by_hint[hint]['no_added_tokens'] += 1
            out.write(json.dumps(rec, ensure_ascii=False) + '\n')
            continue

        seg = seg_by_id.get(r['segment_id'])
        if seg is None:
            stats['segment_not_found'] += 1
            by_hint[hint]['segment_not_found'] += 1
            out.write(json.dumps(rec, ensure_ascii=False) + '\n')
            continue

        doc = docs[seg['doc_id']]
        idx = next(i for i, (_, sid, _) in enumerate(doc)
                   if sid == r['segment_id'])
        src_sent = (r['source_sentence'] or '').strip()

        # konteksti-tokenid asukoha kaupa; vahele segmendid, mis
        # sisaldavad lahtelauset (see on reegli oma tekst).
        # Kogu korpus on uks "dokument" (31k segmenti) — piiranguks
        # liikuv aken: passage = ±5, laiendatud = ±20 segmenti.
        locs = {'prev1': set(), 'prev2_5': set(), 'next1': set(),
                'next2_5': set(), 'near6_20': set()}
        lo = max(0, idx - 20)
        hi = min(len(doc), idx + 21)
        for j in range(lo, hi):
            txt = doc[j][2]
            if j == idx or (src_sent and src_sent in txt):
                continue
            d = j - idx
            t = set(toks(txt))
            if d == -1:
                locs['prev1'] |= t
            elif -5 <= d <= -2:
                locs['prev2_5'] |= t
            elif d == 1:
                locs['next1'] |= t
            elif 2 <= d <= 5:
                locs['next2_5'] |= t
            else:
                locs['near6_20'] |= t

        all_ctx = set().union(*locs.values())
        found = [t for t in added if t in all_ctx]
        cov = len(found) / len(added)
        rec['coverage'] = round(cov, 3)
        rec['found_tokens'] = found
        # kus leiti (esmane asukoht; passage ±5 enne laiendatut ±20)
        where = Counter()
        for t in found:
            for loc in ('prev1', 'next1', 'prev2_5', 'next2_5',
                        'near6_20'):
                if t in locs[loc]:
                    where[loc] += 1
                    break
        rec['found_where'] = dict(where)

        if cov >= 0.8:
            cat = 'found_in_passage'
        elif cov >= 0.4:
            cat = 'partial'
        else:
            cat = 'not_found'
        # lisaks range passage-only (±5) kate
        passage5 = locs['prev1'] | locs['prev2_5'] | locs['next1'] | \
            locs['next2_5']
        rec['coverage_pm5'] = round(
            len([t for t in added if t in passage5]) / len(added), 3)
        rec['category'] = cat
        stats[cat] += 1
        by_hint[hint][cat] += 1
        stats['moved' if moved else 'still_high'] += 1
        by_hint[hint]['moved' if moved else 'still_high'] += 1
        # still-high omad eraldi
        if not moved:
            stats[f'sh_{cat}'] += 1
            by_hint[hint][f'sh_{cat}'] += 1
        out.write(json.dumps(rec, ensure_ascii=False) + '\n')
    out.close()

    total = sum(by_hint[h][c] for h in by_hint
                for c in ('found_in_passage', 'partial', 'not_found'))
    print(f'\n=== KOKKU (moodetavad read: {total}) ===')
    for k, n in stats.most_common():
        print(f'  {k}: {n}')
    print('\n=== fix_hint kaupa (sh_ = still-high alamhulk) ===')
    for h in CLUSTERS:
        print(f'  {h}: {dict(by_hint[h])}')


if __name__ == '__main__':
    main()
