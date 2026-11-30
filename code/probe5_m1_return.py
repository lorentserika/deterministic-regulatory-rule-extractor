# -*- coding: utf-8 -*-
"""probe5_m1_return.py — M1 tapne return-punkt strong-modaal sihtmärkidel.

sys.settrace abil jälgitakse extract_deontic_from_sentence (ja abifunktsioonide)
'return' sündmusi; prinditakse, millisel real M1 tühjalt tagasi tuleb.
"""
import json
import os
import sys

os.environ['RULE_EXTRACTOR_ENABLE_SOFT'] = '1'

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import rule_extractor as rx

TARGETS = []


def tracer(frame, event, arg):
    if event == 'return' and frame.f_code.co_name in (
            'extract_deontic_from_sentence',):
        TARGETS.append((frame.f_code.co_name, frame.f_lineno))
    return tracer


def main():
    import re
    DEONTIC_STRONG = re.compile(
        r"\b(?:must|shall|should|may\s+not|must\s+not|shall\s+not|cannot|"
        r"can\s+not|is\s+required\s+to|are\s+required\s+to|required\s+to|"
        r"prohibited|forbidden)\b", re.I)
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
    print(f'{len(rows)} strong-modaal rida')
    from collections import Counter
    ret_stats = Counter()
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
            TARGETS.clear()
            sys.settrace(tracer)
            try:
                m1 = rx.extract_deontic_from_sentence(st, s, [])
            finally:
                sys.settrace(None)
            if m1:
                print(f'\n#{i} [{r["struct_class"]}] {r["segment_id"]}'
                      f' M1 HIT: {str(m1[0].get("rule_text"))[:120]}')
                continue
            # viimane return enne funktsiooni lõppu = surmav värav
            last = TARGETS[-1] if TARGETS else None
            src_line = ''
            if last:
                import linecache
                src_line = linecache.getline(
                    rx.__file__, last[1]).strip()[:80]
            print(f'\n#{i} [{r["struct_class"]}] {r["segment_id"]}'
                  f' return@{last[1] if last else "?"}: {src_line}')
            print(f'  SRC: {st[:150]}')
            if last:
                ret_stats[(last[1], src_line[:60])] += 1
    print('\n=== RETURN-PUNKTIDE STATISTIKA ===')
    for (lineno, src), n in ret_stats.most_common():
        print(f'  r{lineno:5d} x{n:3d}  {src}')


if __name__ == '__main__':
    main()
