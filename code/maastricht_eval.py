# -*- coding: utf-8 -*-
"""maastricht_eval.py — Chakravarthy/van Dijck/Wilbik (Maastricht, DataverseNL
doi:10.34894/D9AKUS, CC-BY-4.0) deontiliste modaliteetide korpuse
valideerimine meie deterministliku ekstraktoriga.

Andmed: ext_corpora/maastricht_deontic/df_a1.csv — 210 lauset EL
õigusaktidest, sildid: Obligation 88 / Permission 83 / Prohibition 17 /
Right 13 / Power 9. Kõik read on positiivsed (deontilised) — negatiivseid
näiteid pole, seega mõõdame ainult recall'i ja modaali-agreement'it.
Märkus: tekstid on lower-case ja sisaldavad OCR-laadseid liitumisi
(nt "proportionatea"), mis halvendab ekstraktori tööd — see on
korpuse omadus, mitte meie viga; tulemust tõlgendada alumise piirana.

Right/Power siltidel pole meie modal_type-s vastet — neil mõõdetakse
ainult kattuvust (kas üldse reegel), mitte agreement'it.

Kaks konfiguratsiooni: RULE_EXTRACTOR_GENRE_TRIGGERS=0 (baas) ja =1.

Väljundid: out/maastricht_eval.json, out/maastricht_eval_detail.jsonl

Kasutus:
  RULE_EXTRACTOR_GPU=1 .venv/Scripts/python.exe -X utf8 maastricht_eval.py
"""
import csv
import json
import os
import sys
from collections import Counter

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "ext_corpora", "maastricht_deontic", "df_a1.csv")
sys.path.insert(0, BASE)

os.environ["RULE_EXTRACTOR_INPUT_XLSX"] = "nonexistent.xlsx"
os.environ["RULE_EXTRACTOR_ENABLE_SOFT"] = "0"

import rule_extractor as rx  # noqa: E402

OUT = os.path.join(BASE, "out", "maastricht_eval.json")
OUT_DETAIL = os.path.join(BASE, "out", "maastricht_eval_detail.jsonl")

LABEL2MODAL = {"Obligation": "obligation", "Permission": "permission",
               "Prohibition": "prohibition"}


def run_rules(text):
    try:
        rules, _ = rx.process_row(text)
        return rules or []
    except Exception:
        return []


def main():
    with open(DATA, encoding="utf-8") as f:
        items = [r for r in csv.DictReader(f) if r["text"].strip()]
    print(f"ridu: {len(items)}  sildid: "
          f"{dict(Counter(r['label'] for r in items))}", flush=True)

    summary = {}
    fd = open(OUT_DETAIL, "w", encoding="utf-8")

    for mode in ("0", "1"):
        os.environ["RULE_EXTRACTOR_GENRE_TRIGGERS"] = mode
        per_label = {}
        methods = Counter()
        for i, row in enumerate(items):
            label = row["label"]
            rules = run_rules(row["text"])
            hit = len(rules) > 0
            ours = {r.get("modal_type") or "" for r in rules} - {""}
            st = per_label.setdefault(
                label, {"n": 0, "hit": 0, "agree": 0, "modals": Counter()})
            st["n"] += 1
            st["hit"] += hit
            for m in ours:
                st["modals"][m] += 1
            target = LABEL2MODAL.get(label)
            if target and target in ours:
                st["agree"] += 1
            for r in rules:
                methods[r.get("method") or "?"] += 1
            fd.write(json.dumps({
                "mode": mode, "label": label, "hit": hit,
                "our_modals": sorted(ours), "n_rules": len(rules),
                "text": row["text"]}, ensure_ascii=False) + "\n")
            if (i + 1) % 50 == 0:
                print(f"[mode={mode}] {i+1}/{len(items)}", flush=True)

        n_all = len(items)
        hit_all = sum(s["hit"] for s in per_label.values())
        tgt = {l: s for l, s in per_label.items() if l in LABEL2MODAL}
        n_tgt = sum(s["n"] for s in tgt.values())
        agree_all = sum(s["agree"] for s in tgt.values())
        hit_tgt = sum(s["hit"] for s in tgt.values())
        summary[mode] = {
            "n": n_all,
            "recall_all": round(hit_all / n_all, 4),
            "per_label": {
                l: {"n": s["n"], "hit": s["hit"],
                    "recall": round(s["hit"] / s["n"], 4),
                    "agree": s["agree"],
                    "agreement_on_hits": round(s["agree"] / s["hit"], 4)
                    if s["hit"] else None,
                    "our_modals": dict(s["modals"].most_common())}
                for l, s in sorted(per_label.items())},
            "agreement_obl_perm_proh_on_hits":
                round(agree_all / hit_tgt, 4) if hit_tgt else None,
            "n_obl_perm_proh": n_tgt,
            "methods": dict(methods.most_common()),
        }
        print(f"[mode={mode}] recall={summary[mode]['recall_all']} "
              f"agreement(hits, obl/perm/proh)="
              f"{summary[mode]['agreement_obl_perm_proh_on_hits']}",
              flush=True)

    os.environ["RULE_EXTRACTOR_GENRE_TRIGGERS"] = "0"
    fd.close()
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print("VALMIS ->", OUT, flush=True)


if __name__ == "__main__":
    main()
