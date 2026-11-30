# -*- coding: utf-8 -*-
"""probe2_unresolved.py — M2/M4/M5a gate-põhjused fallback919 lausetel.

Kasutab RULE_EXTRACTOR_EMIT_UNRESOLVED_COND=1 rejected-kollekTorit, et saada
_record_unresolved_conditional põhjus-koodid (modalne_pealause_M1,
verb_puudub, imperatiiv_puudub, mitte_normatiivne_juur, lyhike_pool,
veebivormi_prompt, mitte_normatiivne_tegevus, modaal_tegevuses,
komponent_valideerimata, mura, ...).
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
        print(f'SRC: {sent[:180]}')
        text = rx._strip_meta_prefixes(rx.clean_text(sent))
        doc = rx.nlp(text)
        try:
            doc = rx._fast_repair_and_coref(doc)
        except Exception:
            pass
        rejected = []
        r2 = rx.extract_explicit_conditionals(text, doc, rejected)
        r4 = rx.extract_postposed_conditionals(text, doc, rejected)
        r5a = rx.extract_heading_conditionals(text, doc)
        for name, rr in (('M2', r2), ('M4', r4), ('M5a', r5a)):
            for x in rr:
                print(f'  {name} HIT: {str(x.get("rule_text"))[:140]}')
        for x in rejected:
            reason = x.get('review_comment') or x.get('reason') or '?'
            print(f'  REJECT[{x.get("method","?")}]: {reason}')
            print(f'      cond={str(x.get("condition"))[:80]}'
                  f' act={str(x.get("action"))[:80]}')
        # M1/M3/M8/M5/soft eraldi
        prev = []
        for s in doc.sents:
            st = s.text.strip()
            if len(st) < 15:
                continue
            for name, rr in (
                    ('M1', rx.extract_deontic_from_sentence(st, s, prev)),
                    ('M3', rx.extract_modalless_from_sentence(st, s)),
                    ('M8', rx.extract_nominal_deontic_from_sentence(st, s)),
                    ('M5', rx.extract_operational_from_sentence(st, s,
                                                              genre='web')),
                    ('soft', rx.extract_soft_modal_from_sentence(st, s, [])),
            ):
                for x in rr:
                    print(f'  {name} HIT: {str(x.get("rule_text"))[:140]}')
            prev.append(s)
            if len(prev) > 3:
                prev.pop(0)


if __name__ == '__main__':
    main()
