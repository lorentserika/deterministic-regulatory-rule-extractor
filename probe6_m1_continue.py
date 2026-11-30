# -*- coding: utf-8 -*-
"""probe6_m1_continue.py — M1 tsükli siseste continue-punktide jälgimine.

Salvestab iga extract_deontic_from_sentence kutse kohta KÕIK continue-read,
mis täideti (line-event + lähteteksti filter), et leida surmav värav.
"""
import json
import linecache
import os
import re
import sys

os.environ['RULE_EXTRACTOR_ENABLE_SOFT'] = '1'

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import rule_extractor as rx

RX_FILE = rx.__file__
CONTINUES = []


def tracer(frame, event, arg):
    if frame.f_code.co_name != 'extract_deontic_from_sentence':
        return tracer
    if event == 'line':
        src = linecache.getline(RX_FILE, frame.f_lineno).strip()
        if src.startswith('continue'):
            CONTINUES.append((frame.f_lineno, src[:70]))
    return tracer


DEONTIC_STRONG = re.compile(
    r"\b(?:must|shall|should|may\s+not|must\s+not|shall\s+not|cannot|"
    r"can\s+not|is\s+required\s+to|are\s+required\s+to|required\s+to|"
    r"prohibited|forbidden)\b", re.I)


def main():
    rows = []
    with open(os.path.join(BASE, 'out', 'inline_cond_classes.jsonl'),
              encoding='utf-8') as f:
        for line in f:
            r = json.loads(line)
            if r['origin'] == 'fallback919' and \
                    r['struct_class'] in ('modal_no_cond', 'postposed_modal',
                                          'fronted_cond_modal') and \
                    DEONTIC_STRONG.search(r['source_sentence']) and \
                    not r['source_sentence'].strip().endswith('?'):
                rows.append(r)
    from collections import Counter
    gate_stats = Counter()
    for i, r in enumerate(rows[:45], 1):
        sent = r['source_sentence']
        text = rx._strip_meta_prefixes(rx.clean_text(sent))
        doc = rx.nlp(text)
        try:
            doc = rx._fast_repair_and_coref(doc)
        except Exception:
            pass
        for s in doc.sents:
            st = s.text.strip()
            if len(st) < 15:
                continue
            if not list(rx.DEONTIC_RE.finditer(st)):
                continue
            CONTINUES.clear()
            sys.settrace(tracer)
            try:
                m1 = rx.extract_deontic_from_sentence(st, s, [])
            finally:
                sys.settrace(None)
            if m1:
                continue
            # unikaalsed continue-punktid selles lauses
            seen = []
            for ln, src in CONTINUES:
                if ln not in [x[0] for x in seen]:
                    seen.append((ln, src))
            print(f'\n#{i} [{r["struct_class"]}] {r["segment_id"]}')
            print(f'  SRC: {st[:140]}')
            for ln, src in seen:
                ctx = linecache.getline(RX_FILE, ln - 1).strip()[:70]
                print(f'  continue@{ln}: {src}   (eelmine: {ctx})')
                gate_stats[(ln, src[:50])] += 1
    print('\n=== CONTINUE-VÄRAVATE STATISTIKA ===')
    for (ln, src), n in gate_stats.most_common():
        print(f'  r{ln:5d} x{n:3d}  {src}')


if __name__ == '__main__':
    main()
