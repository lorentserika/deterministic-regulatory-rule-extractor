# -*- coding: utf-8 -*-
"""analyze_missing_hints.py — millised vihjetega laused on reegliteta jäänud?

Otsib iter17 taisjooksu TÖÖDELDUD segmentidest (active - mitte-inglise)
need, millest ei ekstraktitud ÜHTEGI reeglit, ja kontrollib, kas segmendi
lausetest leiab reegli-vihjeid (modaalverbi, normatiivsona, tingimussona).

Ristviide unresolved_cond_full.jsonl-iga: kas segmendis oli ka
tingimusvihje, mis jäi unresolved-ks.

Valjundid:
  out/missing_hint_sentences_iter17.jsonl — rida iga vihjega lause kohta
  stdout: kokkuvottev statistika

Kaivitamine: .venv/Scripts/python.exe -X utf8 analyze_missing_hints.py
"""
import json
import os
import re
from collections import Counter, defaultdict

BASE = os.path.dirname(os.path.abspath(__file__))
RULES = os.path.join(BASE, 'out', 'segments_healed_full_rules_iter17_soft.jsonl')
UNRES = os.path.join(BASE, 'out', 'unresolved_cond_full.jsonl')
HEALED = os.path.join(BASE, 'out', 'segments_healed.jsonl')
NONEN = os.path.join(BASE, 'out', 'segments_healed_full_nonenglish_iter17_soft.jsonl')
OUT = os.path.join(BASE, 'out', 'missing_hint_sentences_iter17.jsonl')

CUES = {
    'strong_modal': re.compile(
        r'\b(must|shall|must not|shall not|cannot|can not|may not)\b', re.I),
    'weak_modal': re.compile(r'\b(should|may|could|might)\b', re.I),
    'normative_verb': re.compile(
        r'\b(require[sd]?|requiring|prohibit[sd]?|prohibited|forbid(?:s|den)?|'
        r'allow(?:s|ed)?\s+to|permit(?:s|ted)?\s+to|obligat\w+|responsible\s+for|'
        r'supposed\s+to|ha(?:ve|s)\s+to|need(?:s)?\s+to|mandatory|compulsory)\b',
        re.I),
    'conditional': re.compile(
        r'\b(if|unless|whenever|in case of|in the event of|provided that|'
        r'only if|subject to)\b', re.I),
}

_SENT_SPLIT = re.compile(r'(?<=[.!?])\s+(?=[A-Z0-9(])')

_BOILER = re.compile(
    r'cannot attest|leave the EPA\.gov|advanced search|privacy protection|'
    r'external link|RSS|newsroom|sign up|click here|learn more|read more|'
    r'contact us', re.I)


def split_sentences(text):
    parts = _SENT_SPLIT.split(text.strip())
    return [p.strip() for p in parts if len(p.strip()) >= 20]


def main():
    covered = set()
    with open(RULES, encoding='utf-8') as f:
        for line in f:
            covered.add(json.loads(line)['segment_id'])

    unres_by_seg = {}
    if os.path.exists(UNRES):
        with open(UNRES, encoding='utf-8') as f:
            for line in f:
                r = json.loads(line)
                unres_by_seg[r['segment_id']] = (
                    r.get('n_rules', 0), r.get('n_unresolved', 0))

    nonen = set()
    with open(NONEN, encoding='utf-8') as f:
        for line in f:
            nonen.add(json.loads(line)['segment_id'])

    active = []
    with open(HEALED, encoding='utf-8') as f:
        for line in f:
            r = json.loads(line)
            if r.get('status') == 'active':
                active.append(r)

    processed = [h for h in active if h['segment_id'] not in nonen]
    zero_rule = [h for h in processed if h['segment_id'] not in covered]

    n_hint_segments = 0
    cue_counter = Counter()
    rows_out = []
    for h in zero_rule:
        sid = h['segment_id']
        text = h.get('text') or ''
        seg_hit = False
        for sent in split_sentences(text):
            hits = sorted(k for k, rx in CUES.items() if rx.search(sent))
            if not hits:
                continue
            seg_hit = True
            cue_counter.update(hits)
            n_rules_u, n_unres_u = unres_by_seg.get(sid, (0, 0))
            note = ''
            if sent.rstrip().endswith('?'):
                note = 'question'
            elif _BOILER.search(sent):
                note = 'site_boilerplate'
            rows_out.append({
                'segment_id': sid,
                'segment_type': h.get('segment_type'),
                'sentence': sent,
                'cues': hits,
                'note': note,
                'n_unresolved_candidates': n_unres_u,
            })
        if seg_hit:
            n_hint_segments += 1

    with open(OUT, 'w', encoding='utf-8') as f:
        for r in rows_out:
            f.write(json.dumps(r, ensure_ascii=False) + '\n')

    print(f'toodeldud segmente: {len(processed)}')
    print(f'kaetud (vahemalt 1 reegel): {len(processed) - len(zero_rule)}')
    print(f'null reegliga segmente: {len(zero_rule)}')
    print(f'neist reegli-vihjega segmente: {n_hint_segments}')
    print(f'vihjega lauseid kokku: {len(rows_out)} -> {OUT}')
    print('vihjetuupide sagedus (lause kohta, voib olla mitu):')
    for cue, n in cue_counter.most_common():
        print(f'  {cue}: {n}')
    # mitmel null-reegli segmendil oli ka unresolved-kandidaat
    both = sum(1 for h in zero_rule
               if unres_by_seg.get(h['segment_id'], (0, 0))[1] > 0)
    print(f'null reegli + unresolved-kandidaadiga segmente: {both}')


if __name__ == '__main__':
    main()
