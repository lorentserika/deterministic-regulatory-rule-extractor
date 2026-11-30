# -*- coding: utf-8 -*-
"""classify_inline_targets.py — kõigi 956 sihtmärk-lause struktuuri-klassifikatsioon.

Iga lause parsitakse üks kord ja liigitatakse fix-klassidesse struktuursete
tunnuste põhjal (sõltuvuspuu). Väljund: out/inline_cond_classes.jsonl +
stdout kokkuvõte klasside kaupa (eraldi fallback919 / ctier71).

Klassid (fallback919 vaatenurgast):
  fragment_no_main     ROOT ise on tingimus-klausli sees (pealause puudub)
  fronted_cond_modal   fronted tingimus + pealause modaalverbiga (M1/soft lähilase)
  fronted_cond_imper   fronted tingimus + imperatiivne pealause (M2 laiendus)
  fronted_cond_decl    fronted tingimus + modaalita deklaratiiv (vaieldav)
  postposed_imper      tagant tingimus + imperatiiv (M4 lähilase)
  postposed_modal      tagant tingimus + modaal (M1 lähilase)
  postposed_decl       tagant tingimus + modaalita (vaieldav)
  inverted_cond        'Should you X, then Y' (advcl + MD aux, mark puudub)
  because_reason       because-advcl (põhjus, LLM üleulatus)
  concessive_whether   whether...or järeleandev klausel
  modal_no_cond        modaaliga lause ilma tingimuseta (M1 puhas viga)
  plain_decl           midagi pole (LLM üleulatus)
"""
import json
import os
import sys

os.environ['RULE_EXTRACTOR_ENABLE_SOFT'] = '1'

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import rule_extractor as rx

COND_MARKS = {"if", "when", "whenever", "where", "once", "unless",
              "after", "before", "until", "while", "since"}
ADVMOD_COND = {"when", "where", "whenever"}


def _mark_or_advmod(tok):
    """Tingimuse marker advcl-l: mark või ekslikult advmod-na kinnitunud."""
    for c in tok.children:
        if c.dep_ == "mark" and c.lemma_.lower() in COND_MARKS:
            return c.lemma_.lower(), "mark"
    for c in tok.children:
        if c.dep_ in ("advmod",) and c.lemma_.lower() in ADVMOD_COND:
            return c.lemma_.lower(), "advmod"
    return None, None


def classify(doc):
    sents = list(doc.sents)
    if len(sents) != 1:
        return "multi_sentence", {}
    sent = sents[0]
    root = next((t for t in sent if t.dep_ == "ROOT"), None)
    if root is None:
        return "no_root", {}
    # kas ROOT ise on tingimus sees (fragment, pealauset pole)?
    root_marks = [c.lemma_.lower() for c in root.children if c.dep_ == "mark"]
    if any(m in {"if", "when", "whenever", "unless", "where"}
           for m in root_marks):
        return "fragment_no_main", {"root": root.text}
    advcls = [t for t in sent if t.dep_ == "advcl"]
    info = {"root": root.text, "root_tag": root.tag_}
    has_md = any(t.tag_ == "MD" and t.head not in advcls
                 and not any(t.head in a.subtree for a in advcls)
                 for t in sent)
    info["md_main"] = has_md
    imper = bool(rx._m4_is_imperative_predicate(root))
    info["imperative"] = imper
    # inverted conditional: advcl millel on MD aux ja EI OLE mark'ija
    for a in advcls:
        m, kind = _mark_or_advmod(a)
        if m is None and any(c.tag_ == "MD" and c.dep_ == "aux"
                             for c in a.children):
            subj = [c for c in a.children
                    if c.dep_ in ("nsubj", "nsubjpass")]
            if subj and subj[0].i > next(
                    (c.i for c in a.children if c.tag_ == "MD"), 10**9):
                return "inverted_cond", info
    for a in advcls:
        m, kind = _mark_or_advmod(a)
        if m in ("because", "since") or (
                m is None and any(c.lemma_.lower() == "because"
                                  for c in a.children)):
            return "because_reason", info
        if m is None and any(c.lemma_.lower() == "whether"
                             for c in a.children):
            return "concessive_whether", info
    cond_advcls = []
    for a in advcls:
        m, kind = _mark_or_advmod(a)
        if m:
            cond_advcls.append((a, m, kind))
    info["conds"] = [
        {"marker": m, "via": k, "preposed": a.i <= a.head.i}
        for a, m, k in cond_advcls]
    if cond_advcls:
        a, m, k = cond_advcls[0]
        info["first_marker"] = m
        info["first_via"] = k
        preposed = a.i <= a.head.i
        if preposed:
            if imper:
                return "fronted_cond_imper", info
            if has_md:
                return "fronted_cond_modal", info
            return "fronted_cond_decl", info
        else:
            if imper:
                return "postposed_imper", info
            if has_md:
                return "postposed_modal", info
            return "postposed_decl", info
    if has_md:
        return "modal_no_cond", info
    if imper:
        return "imper_no_cond", info
    return "plain_decl", info


def main():
    rows = []
    with open(os.path.join(BASE, 'out', 'inline_cond_targets.jsonl'),
              encoding='utf-8') as f:
        for line in f:
            rows.append(json.loads(line))
    from collections import Counter
    stats = Counter()
    out_path = os.path.join(BASE, 'out', 'inline_cond_classes.jsonl')
    import time
    t0 = time.time()
    with open(out_path, 'w', encoding='utf-8') as out:
        for i, r in enumerate(rows, 1):
            sent = r['source_sentence']
            text = rx._strip_meta_prefixes(rx.clean_text(sent))
            try:
                doc = rx.nlp(text)
                try:
                    doc = rx._fast_repair_and_coref(doc)
                except Exception:
                    pass
                cls, info = classify(doc)
            except Exception as exc:  # noqa: BLE001
                cls, info = f"error:{type(exc).__name__}", {}
            rec = {"segment_id": r["segment_id"], "origin": r["origin"],
                   "source_sentence": sent, "struct_class": cls,
                   "info": info}
            out.write(json.dumps(rec, ensure_ascii=False) + "\n")
            stats[(r["origin"], cls)] += 1
            if i % 200 == 0:
                print(f'{i}/{len(rows)} {(time.time()-t0):.0f}s', flush=True)
    print(f'\n=== KLASSID ({time.time()-t0:.0f} s) ===')
    for (origin, cls), n in sorted(stats.items(), key=lambda x: -x[1]):
        print(f'  {origin:12s} {cls:22s} {n}')


if __name__ == '__main__':
    main()
