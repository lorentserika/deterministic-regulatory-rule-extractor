# -*- coding: utf-8 -*-
"""probe3_parse.py — sõltuvuspuu dump fallback919 näidislauseile.

Prindib iga lause kohta: root, advcl/mark relatsioonid, modaalid (MD),
imperatiivi-tunnused. Eesmärk: leida täpne struktuur, mille peale
inline-tingimuse fix ehitada.
"""
import json
import os
import sys

os.environ['RULE_EXTRACTOR_ENABLE_SOFT'] = '1'

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import rule_extractor as rx


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 15
    import random
    rows = []
    with open(os.path.join(BASE, 'out', 'inline_cond_targets.jsonl'),
              encoding='utf-8') as f:
        for line in f:
            r = json.loads(line)
            if r['origin'] == 'fallback919':
                rows.append(r)
    rng = random.Random(42)
    rows = rng.sample(rows, min(n, len(rows)))

    for i, r in enumerate(rows, 1):
        sent = r['source_sentence']
        print(f'\n=== fb #{i} {r["segment_id"]} ===')
        print(f'SRC: {sent[:180]}')
        text = rx._strip_meta_prefixes(rx.clean_text(sent))
        doc = rx.nlp(text)
        try:
            doc = rx._fast_repair_and_coref(doc)
        except Exception:
            pass
        for s in doc.sents:
            root = next((t for t in s if t.dep_ == 'ROOT'), None)
            print(f'  ROOT: {root.text if root else "?"}'
                  f' [{root.tag_ if root else ""}]')
            for t in s:
                if t.dep_ in ('advcl', 'mark', 'aux', 'auxpass') or \
                        t.tag_ == 'MD' or \
                        (t.dep_ == 'ROOT'):
                    marks = [c.text for c in t.children if c.dep_ == 'mark']
                    print(f'    {t.i:3d} {t.text:20s} dep={t.dep_:10s}'
                          f' tag={t.tag_:5s} head={t.head.text:15s}'
                          f'{" marks=" + str(marks) if marks else ""}')
            # imperatiiv?
            if root is not None:
                imp = rx._m4_is_imperative_predicate(root)
                print(f'  _m4_is_imperative_predicate(ROOT)={imp}')


if __name__ == '__main__':
    main()
