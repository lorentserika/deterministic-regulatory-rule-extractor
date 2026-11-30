# -*- coding: utf-8 -*-
"""probe4_m1_gates.py — M1 väravate jälgimine modal-klassi sihtmärkidel.

Iga fronted_cond_modal / postposed_modal / modal_no_cond klassi lause kohta:
  - DEONTIC_RE match'id
  - milline varajane värav lükkab tagasi (kui M1 tulemus tühi)
  - lause struktuur (advcl marker, via mark/advmod)
"""
import json
import os
import re
import sys

os.environ['RULE_EXTRACTOR_ENABLE_SOFT'] = '1'

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import rule_extractor as rx

WANT = {"fronted_cond_modal", "postposed_modal", "modal_no_cond"}


def main():
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 25
    rows = []
    with open(os.path.join(BASE, 'out', 'inline_cond_classes.jsonl'),
              encoding='utf-8') as f:
        for line in f:
            r = json.loads(line)
            if r['origin'] == 'fallback919' and r['struct_class'] in WANT:
                rows.append(r)
    import random
    rng = random.Random(7)
    rows = rng.sample(rows, min(limit, len(rows)))

    for i, r in enumerate(rows, 1):
        sent = r['source_sentence']
        info = r['info']
        print(f'\n=== #{i} [{r["struct_class"]}] {r["segment_id"]} ===')
        print(f'SRC: {sent[:170]}')
        print(f'  info: {info}')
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
            m1 = rx.extract_deontic_from_sentence(st, s, [])
            if m1:
                for x in m1:
                    print(f'  M1 HIT: {str(x.get("rule_text"))[:140]}')
                continue
            # M1 tühi -- milline värav?
            matches = list(rx.DEONTIC_RE.finditer(st))
            if not matches:
                print('  M1 värav: DEONTIC_RE ei leia modaali')
                continue
            print(f'  modaalid: {[m.group(1) for m in matches]}')
            if not rx._looks_like_sentence(s):
                print('  M1 värav: _looks_like_sentence=False')
                continue
            for name, rex in (('DESCRIPTIVE_MAY', rx.DESCRIPTIVE_MAY_ACTION_RE),
                              ('CONSTITUTIVE_MUST', rx.CONSTITUTIVE_CRITERION_MUST_RE),
                              ('PURPOSE', rx.PURPOSE_RE),
                              ('NEED_TO_KNOW', rx.NEED_TO_KNOW_TITLE_RE),
                              ('FIRST_PERSON', rx.FIRST_PERSON_LIMITED_NEED_RE),
                              ('EVALUATIVE_MAY', rx.EVALUATIVE_MAY_FIND_RE),
                              ('EXPECTED_OUTCOME', rx.EXPECTED_AUTOMATIC_OUTCOME_RE),
                              ('MAY_OUTCOME', rx.MAY_OUTCOME_FRAME_RE),
                              ('REPORTED_NORM', rx.REPORTED_NORM_RE),
                              ('REPORTATIVE_SHOULD', rx.REPORTATIVE_SHOULD_RE)):
                if rex.search(st):
                    print(f'  M1 värav: {name}')
            if rx._is_meta_textual(st):
                print('  M1 värav: _is_meta_textual')
            sent_base = s[0].idx if len(s) else s.start_char
            for match in matches:
                modal_text = match.group(1).lower()
                abs_start = sent_base + match.start()
                mtok = rx._find_modal_token(s, abs_start)
                gates = []
                if mtok is None:
                    gates.append('modal_token_puudub')
                else:
                    if 'need' in modal_text and mtok.pos_ not in {'VERB', 'AUX'}:
                        gates.append('need_nominaalne')
                    if rx._modal_is_inside_condition(mtok, s):
                        gates.append('modaal_tingimuses')
                    if rx._modal_is_reported_clause(mtok):
                        gates.append('raporteeritud_klausel')
                    if rx._modal_has_hypothetical_aux(mtok):
                        gates.append('hüpotetiline_aux')
                    if rx._need_has_descriptive_future(modal_text, mtok, s):
                        gates.append('need_kirjeldav_tulevik')
                    if rx._must_perfect_is_non_deontic(modal_text, mtok, s, st):
                        gates.append('must_perfect_mitte_deontiline')
                print(f'    [{modal_text}] tok={mtok.text if mtok is not None else None}'
                      f' gates={gates or "LÄBIS VARAJASED"}')


if __name__ == '__main__':
    main()
