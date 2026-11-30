# -*- coding: utf-8 -*-
"""probe7_advmod.py — kuhu 'when/where' täpselt kinnitub imperatiiv-lausetes.

Kontrollib postposed_imper / fronted_cond_imper klassi lauseid: kas
tingimuse marker on advcl pea 'mark' laps, 'advmod' laps, või kaugemal.
"""
import json
import os
import sys

os.environ['RULE_EXTRACTOR_ENABLE_SOFT'] = '1'

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import rule_extractor as rx


def main():
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 12
    rows = []
    with open(os.path.join(BASE, 'out', 'inline_cond_classes.jsonl'),
              encoding='utf-8') as f:
        for line in f:
            r = json.loads(line)
            if r['origin'] == 'fallback919' and r['struct_class'] in (
                    'postposed_imper', 'fronted_cond_imper'):
                rows.append(r)
    import random
    rng = random.Random(11)
    rows = rng.sample(rows, min(limit, len(rows)))
    from collections import Counter
    attach = Counter()
    for i, r in enumerate(rows, 1):
        sent = r['source_sentence']
        print(f'\n#{i} [{r["struct_class"]}] {r["segment_id"]}')
        print(f'  SRC: {sent[:150]}')
        text = rx._strip_meta_prefixes(rx.clean_text(sent))
        doc = rx.nlp(text)
        try:
            doc = rx._fast_repair_and_coref(doc)
        except Exception:
            pass
        for s in doc.sents:
            for t in s:
                if t.lemma_.lower() in ('if', 'when', 'whenever', 'where',
                                        'once', 'after', 'before', 'until'):
                    print(f'    marker "{t.text}" dep={t.dep_} '
                          f'head="{t.head.text}"(dep={t.head.dep_},'
                          f'tag={t.head.tag_}) pos={t.pos_}/{t.tag_}')
                    attach[(r['struct_class'], t.lemma_.lower(), t.dep_)] += 1
    print('\n=== MARKERI KINNITUS ===')
    for k, n in sorted(attach.items()):
        print(f'  {k}: {n}')


if __name__ == '__main__':
    main()
