# -*- coding: utf-8 -*-
"""graham_eval.py — Graham, Soltani & Isiaq (2023) lepingu-deontika korpuse
valideerimine meie deterministliku ekstraktoriga.

Allikas: https://github.com/MlleGeorgette/nlp-for-contract-review
(litsents: GPL-3.0), kloonitud ext_corpora/graham_contract_review/.
Artikkel: Graham, Soltani, Isiaq, "Natural Language Processing for Contract
Review", Artificial Intelligence and Law (Springer 2023).

Andmed:
  data/gold_standard.csv — 1664 lauset, kõik deontilised normid, silt
    (multi-label): obligation (968) / permission (311) / prohibition (269)
    + kombinatsioonid. -> recall + modaali-agreement.
  data/norm_dataset.csv — 366 lauset, norm=1 (183) / norm=0 (183)
    -> FP-määr gold-mittenormidel.

Mõõdud (kõva pass, RULE_EXTRACTOR_ENABLE_SOFT=0):
  - recall: hit = len(rules) > 0 gold-normi lausel
  - FP: hit norm=0 lausel
  - modaali-agreement: hitudel, kas mõne meie reegli modal_type
    langeb kokku gold-tagihulgaga (obligation/permission/prohibition)
Kaks konfiguratsiooni: RULE_EXTRACTOR_GENRE_TRIGGERS=0 (baas) ja =1.

Väljundid: out/graham_eval.json, out/graham_eval_detail.jsonl

Kasutus:
  RULE_EXTRACTOR_GPU=1 .venv/Scripts/python.exe -X utf8 graham_eval.py
"""
import ast
import csv
import json
import os
import sys
from collections import Counter

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "ext_corpora", "graham_contract_review", "data")
sys.path.insert(0, BASE)

os.environ["RULE_EXTRACTOR_INPUT_XLSX"] = "nonexistent.xlsx"
os.environ["RULE_EXTRACTOR_ENABLE_SOFT"] = "0"

import rule_extractor as rx  # noqa: E402

OUT = os.path.join(BASE, "out", "graham_eval.json")
OUT_DETAIL = os.path.join(BASE, "out", "graham_eval_detail.jsonl")


def load_gold():
    """Tagasta [(lause, frozenset(tagid))] gold-standardist (kõik positiivsed)."""
    items = []
    with open(os.path.join(DATA, "gold_standard.csv"),
              encoding="utf-8-sig", newline="") as f:
        for r in csv.reader(f):
            if len(r) < 2 or not r[0].strip() or not r[1].strip():
                continue
            if r[0].strip().lower() == "sentence":
                continue
            try:
                tags = frozenset(ast.literal_eval(r[1].strip()))
            except (ValueError, SyntaxError):
                continue
            items.append((r[0].strip(), tags))
    return items


def load_norm_negatives():
    """norm_dataset.csv norm=0 laused (FP-mõõtmiseks)."""
    items = []
    with open(os.path.join(DATA, "norm_dataset.csv"),
              encoding="utf-8-sig", newline="") as f:
        for r in csv.reader(f):
            if len(r) < 2 or not r[0].strip():
                continue
            if r[0].strip().lower() == "text":
                continue
            if r[1].strip() == "0":
                items.append(r[0].strip())
    return items


def run_rules(text):
    try:
        rules, _ = rx.process_row(text)
        return rules or []
    except Exception:
        return []


def main():
    gold = load_gold()
    negatives = load_norm_negatives()
    print(f"gold-norme: {len(gold)}  negatiive: {len(negatives)}", flush=True)

    summary = {}
    fd = open(OUT_DETAIL, "w", encoding="utf-8")

    for mode in ("0", "1"):
        os.environ["RULE_EXTRACTOR_GENRE_TRIGGERS"] = mode
        hits = 0
        agree = 0
        modal_by_gold = {}   # gold-silt -> Counter(meie modal_type)
        methods = Counter()
        for i, (text, tags) in enumerate(gold):
            rules = run_rules(text)
            hit = len(rules) > 0
            our_types = {r.get("modal_type") or "" for r in rules}
            our_types.discard("")
            agreed = bool(our_types & tags)
            if hit:
                hits += 1
                if agreed:
                    agree += 1
                for r in rules:
                    methods[r.get("method") or "?"] += 1
                mc = modal_by_gold.setdefault(
                    "+".join(sorted(tags)), Counter())
                for t in our_types:
                    mc[t] += 1
            fd.write(json.dumps({
                "mode": mode, "kind": "gold", "tags": sorted(tags),
                "hit": hit, "modal_agree": agreed,
                "our_modal_types": sorted(our_types), "text": text},
                ensure_ascii=False) + "\n")
            if (i + 1) % 400 == 0:
                print(f"[gold mode={mode}] {i+1}/{len(gold)}", flush=True)

        neg_hits = 0
        for i, text in enumerate(negatives):
            rules = run_rules(text)
            hit = len(rules) > 0
            if hit:
                neg_hits += 1
            fd.write(json.dumps({
                "mode": mode, "kind": "norm_neg", "hit": hit,
                "n_rules": len(rules), "text": text},
                ensure_ascii=False) + "\n")
            if (i + 1) % 100 == 0:
                print(f"[neg mode={mode}] {i+1}/{len(negatives)}", flush=True)

        summary[mode] = {
            "gold_n": len(gold),
            "gold_hit": hits,
            "recall": round(hits / len(gold), 4),
            "modal_agree_on_hits": agree,
            "modal_agreement": round(agree / hits, 4) if hits else None,
            "neg_n": len(negatives),
            "neg_hit": neg_hits,
            "fp_rate": round(neg_hits / len(negatives), 4),
            "modal_by_gold": {k: dict(v) for k, v in modal_by_gold.items()},
            "methods_on_hits": dict(methods.most_common()),
        }
        print(f"[mode={mode}] recall={summary[mode]['recall']} "
              f"agree={summary[mode]['modal_agreement']} "
              f"fp={summary[mode]['fp_rate']}", flush=True)

    os.environ["RULE_EXTRACTOR_GENRE_TRIGGERS"] = "0"
    fd.close()
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print("VALMIS ->", OUT, flush=True)


if __name__ == "__main__":
    main()
