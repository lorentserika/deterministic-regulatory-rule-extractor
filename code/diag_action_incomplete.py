# -*- coding: utf-8 -*-
"""diag_action_incomplete.py — action_incomplete klastri juurpõhjuste jaotus.

Klassifikatsioon (annotatsioonipõhine, kiire):
  d_llm_context  : LLM-i tegevuse puuduvad sisu-tokenid EI ole lauses
                   (LLM laiendab kontekstist — pole det-parandatav)
  b_numbers      : lauses on numbrid, mis det-reeglis puuduvad
  c_coord_split  : puuduvad tokenid on koordinatsiooni konjundid lauses
  a_truncation   : puuduvad tokenid ON lauses (ekstraktor lõikas)
"""
import json
import re
import sys
from collections import Counter

sys.path.insert(0, '.')
from annotate_c_tier_gaps import split_llm_rule, norm, containment, NUM_RE, MODAL_RE

STOP = set("""if then you your yours he she it they them we us i a an the to of in on
at for with by from as is are was were be been being do does did have has had
must shall should may might can could will would not no and or else when call
""".split())


def toks(t):
    return [w for w in re.findall(r"[a-z0-9'-]+", (t or '').lower())]


def content(t):
    return [w for w in toks(t) if w not in STOP and len(w) > 2]


def classify(r):
    src = r['source_sentence'] or ''
    det = r['rule_text'] or ''
    llm = split_llm_rule(r.get('llm_rule') or '')
    flags = set(r.get('flags') or [])
    if not llm:
        return 'unparsed_llm', {}
    act = llm['act']
    det_toks = set(toks(det))
    src_toks = set(toks(src))
    missing_in_det = [w for w in content(act) if w not in det_toks]
    if not missing_in_det:
        # tegevus on det-is olemas; viga mujal (flag-põhine)
        return 'flag_only', {'flags': sorted(flags)}
    in_src = [w for w in missing_in_det if w in src_toks]
    not_src = [w for w in missing_in_det if w not in src_toks]
    nums_missing = [w for w in missing_in_det if re.match(r'\d', w)]
    info = {'miss': missing_in_det, 'in_src': in_src, 'not_src': not_src}
    # kui suurem osa puuduvast on lauses olemas -> tõeline kärpe (a)
    if in_src and len(in_src) >= len(not_src):
        if nums_missing and all(re.match(r'\d', w) for w in in_src):
            return 'b_numbers', info
        return 'a_truncation', info
    return 'd_llm_context', info


def main():
    rows = [json.loads(l) for l in open('out/c_tier_gap_annotations.jsonl',
                                        encoding='utf-8')]
    ai = [r for r in rows if r.get('fix_hint') == 'action_incomplete']
    cats = Counter()
    examples = {}
    for r in ai:
        cat, info = classify(r)
        cats[cat] += 1
        if len(examples.setdefault(cat, [])) < 4:
            examples[cat].append((r, info))
    print('=== jaotus ===')
    for k, n in cats.most_common():
        print(f'  {k}: {n} ({100*n/len(ai):.1f}%)')
    print()
    for cat, exs in examples.items():
        print(f'--- {cat} ---')
        for r, info in exs:
            print('SID:', r['segment_id'], '| flags:', r['flags'])
            print('  SRC :', r['source_sentence'][:200])
            print('  DET :', r['rule_text'][:200])
            print('  LLM :', (r['llm_rule'] or '')[:200])
            print('  miss_in_src:', info.get('in_src'),
                  '| miss_not_src:', info.get('not_src'))
            print()


if __name__ == '__main__':
    main()
