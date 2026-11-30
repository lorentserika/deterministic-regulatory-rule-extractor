# -*- coding: utf-8 -*-
"""nateu_eval.py — Nature-of-EU-Rules (Moodley jt 2025) regulatiivse lause
korpuse valideerimine meie deterministliku ekstraktoriga.

Allikas: https://github.com/nature-of-eu-rules/regulatory-statement-classification
(litsents: Apache-2.0), kloonitud ext_corpora/nateu_rules/.
Projekt: The Nature of EU Rules (Institutional Grammar Tool põhine
regulatiivse vs konstitutiivse lause klassifikatsioon EL õigusaktides).

Andmed: ground_truth_classifications.json — dict lause -> silt,
  1341 lauset: regulatory (718, positiivne) / constitutive (623, negatiivne
  meie normi-ekstraktsiooni vaatenurgast).

Mõõdud (kõva pass, RULE_EXTRACTOR_ENABLE_SOFT=0):
  - recall: hit = len(rules) > 0 regulatory-lausel
  - recall_deontic: hit, kus leidub mitte-konstitutiivne reegel
    (meie constitutive_rule-meetod on eraldi — IG 'constitutive' silt
    vastab osalt meie constitutive'ile, seega FP arvutatakse kahel viisil)
  - FP: hit constitutive-lausel (kokku ja ainult-deontiline)
Kaks konfiguratsiooni: RULE_EXTRACTOR_GENRE_TRIGGERS=0 (baas) ja =1.

Väljundid: out/nateu_eval.json, out/nateu_eval_detail.jsonl

Kasutus:
  RULE_EXTRACTOR_GPU=1 .venv/Scripts/python.exe -X utf8 nateu_eval.py
"""
import json
import os
import sys
from collections import Counter

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "ext_corpora", "nateu_rules",
                    "ground_truth_classifications.json")
sys.path.insert(0, BASE)

os.environ["RULE_EXTRACTOR_INPUT_XLSX"] = "nonexistent.xlsx"
os.environ["RULE_EXTRACTOR_ENABLE_SOFT"] = "0"

import rule_extractor as rx  # noqa: E402

OUT = os.path.join(BASE, "out", "nateu_eval.json")
OUT_DETAIL = os.path.join(BASE, "out", "nateu_eval_detail.jsonl")

CONSTITUTIVE_METHODS = {"constitutive", "constitutive_rule"}


def run_rules(text):
    try:
        rules, _ = rx.process_row(text)
        return rules or []
    except Exception:
        return []


def main():
    with open(DATA, encoding="utf-8") as f:
        gold = json.load(f)
    items = [(s, l) for s, l in gold.items() if s.strip()]
    pos = [(s, l) for s, l in items if l == "regulatory"]
    neg = [(s, l) for s, l in items if l != "regulatory"]
    print(f"regulatory: {len(pos)}  constitutive: {len(neg)}", flush=True)

    summary = {}
    fd = open(OUT_DETAIL, "w", encoding="utf-8")

    for mode in ("0", "1"):
        os.environ["RULE_EXTRACTOR_GENRE_TRIGGERS"] = mode
        st = {"pos_hit": 0, "pos_hit_deontic": 0,
              "neg_hit": 0, "neg_hit_deontic": 0,
              "neg_hit_only_constitutive": 0}
        methods = Counter()
        for i, (sent, label) in enumerate(items):
            rules = run_rules(sent)
            hit = len(rules) > 0
            deontic = any((r.get("method") or "") not in CONSTITUTIVE_METHODS
                          for r in rules)
            if label == "regulatory":
                st["pos_hit"] += hit
                st["pos_hit_deontic"] += deontic
                for r in rules:
                    methods[r.get("method") or "?"] += 1
            else:
                st["neg_hit"] += hit
                st["neg_hit_deontic"] += deontic
                st["neg_hit_only_constitutive"] += (hit and not deontic)
            fd.write(json.dumps({
                "mode": mode, "label": label, "hit": hit,
                "hit_deontic": deontic, "n_rules": len(rules),
                "text": sent}, ensure_ascii=False) + "\n")
            if (i + 1) % 300 == 0:
                print(f"[mode={mode}] {i+1}/{len(items)}", flush=True)

        summary[mode] = {
            "pos_n": len(pos), "neg_n": len(neg),
            "pos_hit": st["pos_hit"],
            "recall": round(st["pos_hit"] / len(pos), 4),
            "pos_hit_deontic": st["pos_hit_deontic"],
            "recall_deontic": round(st["pos_hit_deontic"] / len(pos), 4),
            "neg_hit": st["neg_hit"],
            "fp_rate": round(st["neg_hit"] / len(neg), 4),
            "neg_hit_deontic": st["neg_hit_deontic"],
            "fp_rate_deontic": round(st["neg_hit_deontic"] / len(neg), 4),
            "neg_hit_only_constitutive": st["neg_hit_only_constitutive"],
            "methods_on_pos_hits": dict(methods.most_common()),
        }
        print(f"[mode={mode}] recall={summary[mode]['recall']} "
              f"(deontic {summary[mode]['recall_deontic']}) "
              f"fp={summary[mode]['fp_rate']} "
              f"(deontic {summary[mode]['fp_rate_deontic']})", flush=True)

    os.environ["RULE_EXTRACTOR_GENRE_TRIGGERS"] = "0"
    fd.close()
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print("VALMIS ->", OUT, flush=True)


if __name__ == "__main__":
    main()
