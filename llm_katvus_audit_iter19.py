# -*- coding: utf-8 -*-
"""llm_katvus_audit_iter19.py — LLM-reeglite katvus iter19 allhints-jooksuga.

Identne loogika llm_katvus_audit.py-ga (sisusona-katvus >= 0.5 sama
segmendi det-reeglite vastu), kuid:
  * det-sisend: out/segments_healed_full_rules_iter19_allhints.jsonl
  * lisastatistika: kui palju katvust tuleb tavameetoditest vs
    hint_fallback / conditional_unresolved kirjetest.
  * valjundid *_iter19.jsonl/json

Kaivitamine: .venv/Scripts/python.exe -X utf8 llm_katvus_audit_iter19.py
"""
import csv

csv.field_size_limit(10 * 1024 * 1024)
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

from extract_healed_full import non_english_reason

DET_INPUT = os.path.join(
    BASE, 'out', 'segments_healed_full_rules_iter19_allhints.jsonl')
OUT_DETAIL = os.path.join(BASE, 'out', 'llm_katvus_iter19_detail.jsonl')
OUT_GAPS = os.path.join(BASE, 'out', 'llm_katvus_iter19_katmata.jsonl')
OUT_SUMMARY = os.path.join(BASE, 'out', 'llm_katvus_iter19_summary.json')

MOD = re.compile(r'\b(must|shall|should|may not|is required|are required|'
                 r'prohibited|must not|shall not|do not|never|always|'
                 r'needs? to|ha(?:ve|s) to|ought to|supposed to|'
                 r'requir(?:e|es|ed|ing)|prohibit(?:s|ed|ing)|'
                 r'directs?|authoriz(?:e|es|ed)|permits?|permits?ted|'
                 r'obligat(?:e|es|ed)|mandat(?:e|es|ed)|bans?|banned|'
                 r'forbid(?:s|den)?|permitted|'
                 r'\bmay\b|\bcan\b|\bcould\b|\bmight\b)\b', re.I)
COND = re.compile(r'^\s*(if|when|whenever|where|unless|in case|provided that|'
                  r'as long as|once|after|before|upon|in the event)\b', re.I)
COND_ANY = re.compile(r'\b(if|unless|provided that|in case|whenever)\b', re.I)
IMP_START = re.compile(r'^\s*\(?\s*(do not|don\'t|never|always|keep|store|'
                       r'use|call|contact|report|submit|notify|follow|wear|'
                       r'check|make sure|ensure|avoid|remove|wash|clean|'
                       r'place|apply|read|see|refer|consult|label|maintain|'
                       r'inspect|test|replace|dispose|recycle|return|get|'
                       r'obtain|file|send|email|write|bring|take|give|provide|'
                       r'complete|fill|sign|date|record|document)\b', re.I)
NAVUI = re.compile(r'\b(click|double click|browser|tab|window|website|'
                   r'web page|webpage|download|pdf|slide|presentation|'
                   r'learn more|read more|see also|for more information|'
                   r'contact us|sign up|subscribe|if you\'d like a response|'
                   r'if you would like a (response|reply|copy)|check out|'
                   r'last updated|e-?mail us|fact ?sheet)\b', re.I)

STOP = set(('the a an and or of to in on for with by is are was were be been '
            'being that this these those it its as at from into you your we '
            'our they their he she his her not no if when than then so but '
            'will would can could should may have has had do does did '
            'them him us i me my mine ours yours theirs who whom whose which '
            'what there here also any all each other more most some such only '
            'same very just about above after again against below between '
            'both few further how nor off once out over own s t too under '
            'until up down while during before because through where why').split())

TOK = re.compile(r"[a-zA-Z]+(?:['’-][a-zA-Z]+)?")
THR = 0.5

FALLBACK_METHODS = {'hint_fallback', 'conditional_unresolved'}


def content_tokens(text):
    return {t.lower() for t in TOK.findall(text or '')
            if len(t) > 2 and t.lower() not in STOP}


def hint_tyyp(ls):
    if MOD.search(ls):
        return 'modaal'
    if COND.search(ls) or (COND_ANY.search(ls) and ',' in ls):
        return 'tingimus'
    if IMP_START.search(ls):
        return 'imperatiiv'
    return None


def main():
    t0 = time.time()

    det_by_seg = defaultdict(list)
    n_det = 0
    with open(DET_INPUT, encoding='utf-8') as f:
        for line in f:
            r = json.loads(line)
            n_det += 1
            payload = content_tokens(
                (r.get('rule_text') or '') + ' '
                + (r.get('source_sentence') or ''))
            method = r.get('method') or ''
            for seg in [r['segment_id']] + list(r.get('old_segment_ids') or []):
                det_by_seg[seg].append((payload, method))
    print(f'det-reegleid: {n_det}, seotud segmente: {len(det_by_seg)}',
          flush=True)

    llm = []
    with open(os.path.join(BASE, 'out', 'master_rules_long.csv'),
              encoding='utf-8') as f:
        for row in csv.DictReader(f):
            rule = (row.get('rule') or '').strip()
            if rule:
                llm.append({'rule_id': row.get('rule_id'),
                            'segment_id': row.get('segment_id'),
                            'segment_text': row.get('segment_text') or '',
                            'rule': rule})
    print(f'LLM-reegleid: {len(llm)}', flush=True)

    stats = Counter()
    detail = open(OUT_DETAIL, 'w', encoding='utf-8')
    gaps = open(OUT_GAPS, 'w', encoding='utf-8')

    for i, r in enumerate(llm, 1):
        ltoks = content_tokens(r['rule'])
        best = 0.0
        best_method = ''
        if ltoks:
            for dtoks, method in det_by_seg.get(r['segment_id'], ()):
                ov = len(ltoks & dtoks) / len(ltoks)
                if ov > best:
                    best, best_method = ov, method
        covered = best >= THR
        if covered:
            if best_method in FALLBACK_METHODS:
                stats['kaetud_fallback'] += 1
            else:
                stats['kaetud_tavameetod'] += 1
            rec = {'rule_id': r['rule_id'], 'segment_id': r['segment_id'],
                   'status': 'kaetud', 'katvus': round(best, 3),
                   'via_method': best_method}
            detail.write(json.dumps(rec, ensure_ascii=False) + '\n')
        else:
            best_hint, best_ov = None, -1.0
            weak_hint, weak_ov = None, -1.0
            for l in re.split(r'(?<=[.!?])\s+', r['segment_text']):
                ls = l.strip()
                if len(ls.split()) < 5 or len(ls) > 600:
                    continue
                ov = (len(ltoks & content_tokens(ls)) / len(ltoks)
                      if ltoks else 0.0)
                tyyp = hint_tyyp(ls)
                if tyyp is not None and not (
                        tyyp != 'modaal' and NAVUI.search(ls)):
                    if ov > best_ov:
                        best_hint, best_ov = {'lause': ls, 'tyyp': tyyp}, ov
                elif ov > weak_ov:
                    weak_hint, weak_ov = {'lause': ls, 'tyyp': 'nork'}, ov
            if best_hint:
                stats['katmata_hint_leidis'] += 1
                mark = 'det_extraction_failed'
            elif weak_hint:
                stats['katmata_hint_nork'] += 1
                best_hint, best_ov = weak_hint, weak_ov
                mark = 'det_extraction_failed+hint_nork'
            else:
                stats['katmata_hint_passage'] += 1
                best_hint = {'lause': r['segment_text'][:400],
                             'tyyp': 'passage'}
                mark = 'det_extraction_failed+hint_passage'
            stats['katmata'] += 1
            ne = bool(non_english_reason(r['segment_text']))
            if ne:
                stats['katmata_mitte_inglise'] += 1
            rec = {'rule_id': r['rule_id'], 'segment_id': r['segment_id'],
                   'status': mark, 'katvus': round(best, 3),
                   'passage_non_english': ne,
                   'llm_rule': r['rule'],
                   'hint': best_hint,
                   'hint_katvus': round(best_ov, 3),
                   'passage': r['segment_text'][:2000]}
            detail.write(json.dumps(rec, ensure_ascii=False) + '\n')
            gaps.write(json.dumps(rec, ensure_ascii=False) + '\n')
        if i % 5000 == 0:
            print(f'  {i}/{len(llm)} | {dict(stats)} | '
                  f'{(time.time()-t0)/60:.0f} min', flush=True)

    detail.close()
    gaps.close()
    kaetud = stats['kaetud_tavameetod'] + stats['kaetud_fallback']
    summary = {
        'llm_reegleid': len(llm),
        'det_reegleid': n_det,
        'stats': dict(stats),
        'kaetud_kokku': kaetud,
        'kaetud_pct': round(100 * kaetud / max(len(llm), 1), 2),
        'kaetud_tavameetod_pct': round(
            100 * stats['kaetud_tavameetod'] / max(len(llm), 1), 2),
        'kaetud_fallback_pct': round(
            100 * stats['kaetud_fallback'] / max(len(llm), 1), 2),
        'kestus_min': round((time.time() - t0) / 60, 1),
    }
    with open(OUT_SUMMARY, 'w', encoding='utf-8') as f:
        json.dump(summary, f, ensure_ascii=False, indent=1)
    print('\n=== SUMMA ===')
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
