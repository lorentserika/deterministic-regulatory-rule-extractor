# -*- coding: utf-8 -*-
"""probe_fallback_silence.py — miks fallback919 laused on ekstraktor-vaiksed.

Ajab iga fallback919 näidislause iga process_row meetodiga ERALDI ja prindib,
milline meetod midagi annab. Nii saab täpselt teada, milline värav (gate)
reegli blokeerib.
"""
import json
import os
import sys

os.environ['RULE_EXTRACTOR_ENABLE_SOFT'] = '1'
os.environ['RULE_EXTRACTOR_KEEP_DUPLICATES'] = '1'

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
        print(f'SRC: {sent[:200]}')
        text = rx.clean_text(sent)
        text = rx._strip_meta_prefixes(text)
        try:
            doc = rx.nlp(text)
            try:
                doc = rx._fast_repair_and_coref(doc)
            except Exception as e:
                print(f'  repair/coref ERR: {e}')
        except Exception as e:
            print(f'  nlp ERR: {e}')
            continue
        print(f'  sents: {len(list(doc.sents))}, genre: {rx.classify_genre(doc)}')
        prev = []
        for s in doc.sents:
            st = s.text.strip()
            if len(st) < 15:
                continue
            r1 = rx.extract_deontic_from_sentence(st, s, prev)
            r3 = rx.extract_modalless_from_sentence(st, s)
            r8 = rx.extract_nominal_deontic_from_sentence(st, s)
            r5 = rx.extract_operational_from_sentence(st, s, genre='web')
            rs = rx.extract_soft_modal_from_sentence(st, s, [])
            prev.append(s)
            if len(prev) > 3:
                prev.pop(0)
            for name, rr in (('M1_deontic', r1), ('M3_modalless', r3),
                             ('M8_nominal', r8), ('M5_operational', r5),
                             ('soft_modal', rs)):
                if rr:
                    for x in rr:
                        print(f'  {name}: {str(x.get("rule_text"))[:150]}')
        r2 = rx.extract_explicit_conditionals(text, doc)
        r4 = rx.extract_postposed_conditionals(text, doc)
        r5a = rx.extract_heading_conditionals(text, doc)
        rc = rx.extract_constitutive_rules(text, doc)
        for name, rr in (('M2_explicit_if', r2), ('M4_postposed', r4),
                         ('M5a_heading', r5a), ('constitutive', rc)):
            if rr:
                for x in rr:
                    print(f'  {name}: {str(x.get("rule_text"))[:150]}')


if __name__ == '__main__':
    main()
