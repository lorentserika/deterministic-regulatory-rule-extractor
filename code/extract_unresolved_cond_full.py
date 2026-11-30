# -*- coding: utf-8 -*-
"""extract_unresolved_cond_full.py — conditional_unresolved TÄISJOOKS.

Jooksutab rule_extractor.process_row kõigil aktiivsetel segmentidel, mille
tekstis esineb tingimusmarker (if/when/unless/whenever/once), valvuriga
RULE_EXTRACTOR_EMIT_UNRESOLVED_COND=1. Eesmärk: mõõta, kui palju
tingimus_teisend-augu klassist `conditional_unresolved` kinni paneb.

Väljund (üks rida segmendi kohta, ka siis kui kandidaate pole — resume
ja katvuse mõõtmise jaoks):
  out/unresolved_cond_full.jsonl
  out/unresolved_cond_full.log

Resume: loeb väljundfaili ridade arvu ja jätkab sealt (järjekord on
deterministlik).

Käivitamine: .venv/Scripts/python.exe -X utf8 extract_unresolved_cond_full.py
"""
import json
import os
import re
import sys
import time

os.environ['RULE_EXTRACTOR_EMIT_UNRESOLVED_COND'] = '1'

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

OUT = os.path.join(BASE, 'out', 'unresolved_cond_full.jsonl')
LOG = os.path.join(BASE, 'out', 'unresolved_cond_full.log')

COND = re.compile(r'\b(?:if|when|unless|whenever|once)\b', re.IGNORECASE)
MAXLEN = 49000


def log(msg):
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(msg + '\n')
    print(msg, flush=True)


def main():
    # sama segteksti-loogika mis extract_healed_full_iter17.py
    old_raw = {}
    with open(os.path.join(BASE, 'out', 'segments.jsonl'),
              encoding='utf-8') as f:
        for line in f:
            r = json.loads(line)
            old_raw[r['segment_id']] = r['text']
    ovr = {}
    ov_path = os.path.join(BASE, 'analysis', 'judge_improvement_20261007',
                           'source_overrides.jsonl')
    if os.path.exists(ov_path):
        with open(ov_path, encoding='utf-8') as f:
            for line in f:
                r = json.loads(line)
                ovr[r['segment_id']] = r['text']
    joiner = {}
    jm = os.path.join(BASE, 'out', 'segments_healing_map.jsonl')
    if os.path.exists(jm):
        with open(jm, encoding='utf-8') as f:
            for line in f:
                m = json.loads(line)
                joiner[m['new_id']] = m['joiner']

    active = []
    with open(os.path.join(BASE, 'out', 'segments_healed.jsonl'),
              encoding='utf-8') as f:
        for line in f:
            r = json.loads(line)
            if r.get('status') == 'active':
                active.append(r)

    segtext = {}
    for h in active:
        sid = h['segment_id']
        comps = h.get('heals')
        if comps and any(c in ovr for c in comps):
            A, B = comps[0], comps[-1]
            j = joiner.get(sid, ' ')
            segtext[sid] = ((ovr.get(A) or old_raw.get(A, '')).strip() + j
                            + (ovr.get(B) or old_raw.get(B, '')).strip())
        else:
            segtext[sid] = h.get('text') or ''

    keep = [h for h in active
            if len(segtext[h['segment_id']]) <= MAXLEN
            and COND.search(segtext[h['segment_id']])]
    limit = int(os.environ.get('UNRESOLVED_LIMIT', '0'))
    if limit:
        keep = keep[:limit]
    log(f'tingimusmarkeriga segmente: {len(keep)}')

    done_n = 0
    if os.path.exists(OUT):
        with open(OUT, encoding='utf-8') as f:
            done_n = sum(1 for _ in f)
    if done_n:
        log(f'RESUME: jäetan vahele esimesed {done_n} segmenti')
        keep = keep[done_n:]

    import rule_extractor as rx

    t0 = time.time()
    n_unres = 0
    n_rules = 0
    with open(OUT, 'a', encoding='utf-8') as out:
        for i, h in enumerate(keep):
            sid = h['segment_id']
            try:
                rules, genre = rx.process_row(segtext[sid])
            except Exception as e:
                log(f'{i}/{len(keep)} {sid} VIGA: {e}')
                out.write(json.dumps({'segment_id': sid, 'error': str(e)},
                                     ensure_ascii=False) + '\n')
                continue
            unres = [r for r in rules
                     if r.get('method') == 'conditional_unresolved']
            n_rules += len(rules) - len(unres)
            n_unres += len(unres)
            out.write(json.dumps({
                'segment_id': sid,
                'n_rules': len(rules) - len(unres),
                'n_unresolved': len(unres),
                'unresolved': [{
                    'rule_text': r.get('rule_text') or '',
                    'source_sentence': r.get('source_sentence') or '',
                    'condition': r.get('condition') or '',
                    'action': r.get('action') or '',
                    'condition_keyword': r.get('condition_keyword') or '',
                    'unresolved_gate': r.get('unresolved_gate') or '',
                    'unresolved_origin': r.get('unresolved_origin') or '',
                    'review_comment': r.get('review_comment') or '',
                } for r in unres],
            }, ensure_ascii=False) + '\n')
            if (i + 1) % 100 == 0:
                el = time.time() - t0
                eta = el / (i + 1) * (len(keep) - i - 1) / 3600
                log(f'{i+1}/{len(keep)} seg, {n_unres} unresolved, '
                    f'{n_rules} tavareeglit, {el/60:.0f} min, ETA {eta:.1f} h')
    log(f'VALMIS: {len(keep)} seg, {n_unres} unresolved, '
        f'{n_rules} tavareeglit, {(time.time()-t0)/60:.0f} min')


if __name__ == '__main__':
    main()
