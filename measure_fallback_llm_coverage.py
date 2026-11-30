# -*- coding: utf-8 -*-
"""measure_fallback_llm_coverage.py — kui suur osa hint_fallback (21 203)
segmentidest on LLM-i poolt kaetud (st LLM leidis sealt reegli)?

Kaks tasandit:
  seg_has_llm   — segmendis(leudes) on ULDSE LLM-reegleid
  paired        — leidis LLM-reegli, mille sisusona-match >= 0.45
                  (sama loogika nagu pair_c_tier_llm.py)

Jaotused: alamkategooria (question/truncated/imperative/declarative)
ja hint_types.

Valjund: out/fallback_llm_coverage.jsonl + stdout kokkuvote.
"""
import csv
import json
import re
from collections import Counter, defaultdict

csv.field_size_limit(10**9)

RULES = "out/segments_healed_full_rules_iter19_allhints.jsonl"
MASTER = "out/master_rules_long.csv"
HEALED = "out/segments_healed.jsonl"
OUT = "out/fallback_llm_coverage.jsonl"

STOP = set(('the a an and or of to in on for with by is are was were be been '
            'being that this these those it its as at from into you your we '
            'our they their he she his her not no if when than then so but '
            'will would can could should must may have has had do does did'
            ).split())
TOK = re.compile(r"[a-z0-9]+")
THRESHOLD = 0.45

AUX = re.compile(
    r'^(will|would|shall|should|can|could|may|might|must|do|does|did|'
    r'is|are|was|were|has|have|had|how|what|when|where|why|which|who)\b',
    re.I)
IMP = re.compile(
    r'^(search|check|contact|submit|use|see|visit|call|follow|read|review|'
    r'ensure|make|keep|do not|don.t|avoid|report|provide|complete|include|'
    r'refer|consult|note|remember|consider|verify|click|find|learn)\b', re.I)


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


def subcat(sent):
    s = (sent or '').strip()
    if s.endswith('?') or AUX.match(s):
        return 'question'
    if s.split() and not re.search(r'[.!)]$', s):
        return 'truncated'
    if IMP.match(s):
        return 'imperative'
    return 'declarative'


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
    print(f'LLM-reegleid: {sum(len(v) for v in llm_by_seg.values())}, '
          f'segmente: {len(llm_by_seg)}', flush=True)

    stats = Counter()
    by_cat = defaultdict(Counter)
    by_hint = defaultdict(Counter)
    score_buckets = Counter()
    out = open(OUT, 'w', encoding='utf-8')
    with open(RULES, encoding='utf-8') as f:
        for line in f:
            r = json.loads(line)
            if r.get('method') != 'hint_fallback':
                continue
            cat = subcat(r.get('source_sentence'))
            hints = tuple(sorted(r.get('hint_types') or []))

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

            has_llm = bool(cands)
            paired = best is not None and best_score >= THRESHOLD
            key = ('paired' if paired
                   else 'seg_has_llm_no_match' if has_llm
                   else 'seg_no_llm')
            stats[key] += 1
            by_cat[cat][key] += 1
            by_hint['+'.join(hints) or 'none'][key] += 1
            if best_score:
                b = min(int(best_score * 10), 9)
                score_buckets[f'{b / 10:.1f}-{b / 10 + 0.1:.1f}'] += 1
            out.write(json.dumps({
                'segment_id': r['segment_id'],
                'source_sentence': r.get('source_sentence') or '',
                'hint_types': list(hints), 'subcat': cat,
                'status': key,
                'llm_rule_id': best['rule_id'] if best else None,
                'llm_rule': best['rule'] if best else None,
                'match_score': round(best_score, 4),
            }, ensure_ascii=False) + '\n')
    out.close()

    total = sum(stats.values())
    print(f'\n=== hint_fallback LLM-KATE (n={total}) ===')
    for k, n in stats.most_common():
        print(f'  {k}: {n} ({100 * n / total:.1f}%)')
    print('\n=== alamkategooria kaupa ===')
    print(f'{"":14s} {"paired":>7s} {"llm,noMatch":>12s} {"no_llm":>8s}')
    for c in ('declarative', 'question', 'truncated', 'imperative'):
        d = by_cat[c]
        t = sum(d.values())
        print(f'{c:14s} {d["paired"]:7d} {d["seg_has_llm_no_match"]:12d} '
              f'{d["seg_no_llm"]:8d}  (n={t})')
    print('\n=== hint-kombinatsiooni kaupa (top) ===')
    for h, d in sorted(by_hint.items(),
                       key=lambda kv: -sum(kv[1].values()))[:8]:
        t = sum(d.values())
        print(f'{h:35s} paired={d["paired"]:6d} '
              f'nomatch={d["seg_has_llm_no_match"]:6d} '
              f'nollm={d["seg_no_llm"]:6d} (n={t})')
    print('\nmatch_score jaotus:', dict(sorted(score_buckets.items())))


if __name__ == '__main__':
    main()
