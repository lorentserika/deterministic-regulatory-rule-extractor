# -*- coding: utf-8 -*-
"""measure_condunres_llm_coverage.py — conditional_unresolved (5 346)
LLM-kate. Sama loogika nagu measure_fallback_llm_coverage.py, aga
method='conditional_unresolved'.

Valjund: out/condunres_llm_coverage.jsonl + stdout kokkuvote.
"""
import csv
import json
import re
from collections import Counter, defaultdict

csv.field_size_limit(10**9)

RULES = "out/segments_healed_full_rules_iter19_allhints.jsonl"
MASTER = "out/master_rules_long.csv"
HEALED = "out/segments_healed.jsonl"
OUT = "out/condunres_llm_coverage.jsonl"

STOP = set(('the a an and or of to in on for with by is are was were be been '
            'being that this these those it its as at from into you your we '
            'our they their he she his her not no if when than then so but '
            'will would can could should must may have has had do does did'
            ).split())
TOK = re.compile(r"[a-z0-9]+")
THRESHOLD = 0.45


def content_tokens(text):
    return {t for t in TOK.findall((text or '').lower())
            if len(t) > 2 and t not in STOP}


def match_score(det_toks, llm_toks):
    if not det_toks or not llm_toks:
        return 0.0
    inter = len(det_toks & llm_toks)
    if not inter:
        return 0.0
    containment = inter / min(len(det_toks), len(llm_toks))
    jaccard = inter / (len(det_toks) + len(llm_toks) - inter)
    return max(containment * 0.7 + jaccard * 0.3, jaccard)


def main():
    segmap = {}
    with open(HEALED, encoding='utf-8') as f:
        for line in f:
            d = json.loads(line)
            heals = d.get('heals') or []
            segmap[d['segment_id']] = set(heals) if heals \
                else {d['segment_id']}

    llm_by_seg = defaultdict(list)
    with open(MASTER, encoding='utf-8') as f:
        for row in csv.DictReader(f):
            rule = (row.get('rule') or '').strip()
            if rule:
                llm_by_seg[row['segment_id']].append({
                    'rule_id': row.get('rule_id'),
                    'rule': rule,
                    'toks': content_tokens(rule),
                })

    stats = Counter()
    score_buckets = Counter()
    flags_c = Counter()
    out = open(OUT, 'w', encoding='utf-8')
    with open(RULES, encoding='utf-8') as f:
        for line in f:
            r = json.loads(line)
            if r.get('method') != 'conditional_unresolved':
                continue
            for fl in (r.get('flags') or []):
                flags_c[fl] += 1
            pids = set(segmap.get(r['segment_id'], {r['segment_id']}))
            for old in (r.get('old_segment_ids') or []):
                pids |= segmap.get(old, {old})
            cands = []
            for pid in pids:
                cands.extend(llm_by_seg.get(pid, ()))
            det_toks = content_tokens(r.get('source_sentence'))
            best, best_score = None, 0.0
            for cand in cands:
                sc = match_score(det_toks, cand['toks'])
                if sc > best_score:
                    best, best_score = cand, sc
            paired = best is not None and best_score >= THRESHOLD
            key = ('paired' if paired
                   else 'seg_has_llm_no_match' if cands else 'seg_no_llm')
            stats[key] += 1
            if best_score:
                b = min(int(best_score * 10), 9)
                score_buckets[f'{b / 10:.1f}-{b / 10 + 0.1:.1f}'] += 1
            out.write(json.dumps({
                'segment_id': r['segment_id'],
                'rule_text': r.get('rule_text') or '',
                'source_sentence': r.get('source_sentence') or '',
                'flags': r.get('flags') or [],
                'status': key,
                'llm_rule_id': best['rule_id'] if best else None,
                'llm_rule': best['rule'] if best else None,
                'match_score': round(best_score, 4),
            }, ensure_ascii=False) + '\n')
    out.close()

    total = sum(stats.values())
    print(f'=== conditional_unresolved LLM-KATE (n={total}) ===')
    for k, n in stats.most_common():
        print(f'  {k}: {n} ({100 * n / total:.1f}%)')
    print('match_score jaotus:', dict(sorted(score_buckets.items())))
    print('lipud top8:', flags_c.most_common(8))


if __name__ == '__main__':
    main()
