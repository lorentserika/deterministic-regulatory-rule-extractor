# -*- coding: utf-8 -*-
"""pair_c_tier_llm.py — toru samm 1: C-taseme reeglitele LLM-paarilised.

Sisend:
  out/segments_healed_full_rules_iter19_allhints.jsonl — iter19 valjund
  out/master_rules_long.csv                            — LLM-kaskaadi reeglid
  out/segments_healed.jsonl                            — healed-ID -> P-id seos

Valjund:
  out/c_tier_llm_pairs.jsonl — iga C-taseme reegel + parim LLM-paariline
    (voi status='llm_pair_missing').

Match: sisusona-tokenite katvus det-reegli ja LLM-reegli vahel
(containment molemas suunas + jaccard); laivi 0.45.
"""
import csv
import json
import re
from collections import Counter, defaultdict

csv.field_size_limit(10**9)

RULES = "out/segments_healed_full_rules_iter19_allhints.jsonl"
MASTER = "out/master_rules_long.csv"
HEALED = "out/segments_healed.jsonl"
OUT = "out/c_tier_llm_pairs.jsonl"

STRUCTURED = {
    'deontic_modal', 'modalless_obligation', 'operational_signal',
    'explicit_conditional', 'postposed_conditional', 'constitutive_rule',
    'soft_modal', 'heading_conditional',
}

STOP = set(('the a an and or of to in on for with by is are was were be been '
            'being that this these those it its as at from into you your we '
            'our they their he she his her not no if when than then so but '
            'will would can could should must may have has had do does did').split())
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
    from deterministic_rule_risk import finalize_risk

    # healed H-id -> algparagrahvid
    segmap = {}
    with open(HEALED, encoding='utf-8') as f:
        for line in f:
            d = json.loads(line)
            heals = d.get('heals') or []
            segmap[d['segment_id']] = set(heals) if heals else {d['segment_id']}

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

    c_rows = []
    with open(RULES, encoding='utf-8') as f:
        for line in f:
            r = json.loads(line)
            if r['method'] not in STRUCTURED:
                continue
            if finalize_risk(r.get('flags') or [])['risk_level'] != 'high':
                continue
            c_rows.append(r)
    print(f'C-taseme reegleid: {len(c_rows)}', flush=True)

    stats = Counter()
    out = open(OUT, 'w', encoding='utf-8')
    for r in c_rows:
        pids = set()
        pids |= segmap.get(r['segment_id'], {r['segment_id']})
        for old in (r.get('old_segment_ids') or []):
            pids |= segmap.get(old, {old})
        det_toks = content_tokens(
            (r.get('rule_text') or '') + ' ' + (r.get('source_sentence') or ''))
        best, best_score = None, 0.0
        for pid in pids:
            for cand in llm_by_seg.get(pid, ()):
                sc = match_score(det_toks, cand['toks'])
                if sc > best_score:
                    best, best_score = cand, sc
        rec = {
            'segment_id': r['segment_id'],
            'rule_text': r.get('rule_text') or '',
            'source_sentence': r.get('source_sentence') or '',
            'method': r['method'],
            'flags': r.get('flags') or [],
        }
        if best is not None and best_score >= THRESHOLD:
            rec.update({
                'status': 'paired',
                'llm_rule_id': best['rule_id'],
                'llm_rule': best['rule'],
                'match_score': round(best_score, 4),
            })
            stats['paired'] += 1
        else:
            rec.update({
                'status': 'llm_pair_missing',
                'llm_rule_id': best['rule_id'] if best else None,
                'llm_rule': best['rule'] if best else None,
                'match_score': round(best_score, 4),
            })
            stats['llm_pair_missing'] += 1
        out.write(json.dumps(rec, ensure_ascii=False) + '\n')
    out.close()
    print(f"paired: {stats['paired']}, llm_pair_missing: "
          f"{stats['llm_pair_missing']} -> {OUT}")


if __name__ == '__main__':
    main()
