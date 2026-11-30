# -*- coding: utf-8 -*-
"""genre_triggers_reeval.py — žanri-triggerite (RULE_EXTRACTOR_GENRE_TRIGGERS)
mõju 4 välisel märgendatud korpusel: recall OFF vs ON, FP-delta none-klassidel.

Korpusud ja loaderid taaskasutavad
analysis/judge_improvement_20261007/_ext_recall.py moodulit
(minkova, euro5k, lexdemod, codeaccord). Hit-definitsioon: len(rules) > 0,
kõva pass (RULE_EXTRACTOR_ENABLE_SOFT=0) — sama mis avaldatud numbritel
(EURO-5K 93,3% / CODE-ACCORD 85,1% / minkova 79,5% / LexDeMod 68,9%).

Mõõdud korpuse kohta:
  - recall_off / recall_on (pos-hit / pos)
  - fp_off / fp_on none-klassidel (kus neid on: minkova, lexdemod)
  - newly_hit: pos-juhud, mis ON-režiimis katvet said (ja kui palju neist
    kanti genre_frame-reegli poolt)

Väljundid: out/genre_triggers_reeval.json, out/genre_triggers_reeval_detail.jsonl

Kasutus:
  RULE_EXTRACTOR_GPU=1 .venv/Scripts/python.exe -X utf8 genre_triggers_reeval.py
"""
import json
import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
EXT_DIR = os.path.join(BASE, "analysis", "judge_improvement_20261007")
sys.path.insert(0, BASE)
sys.path.insert(0, EXT_DIR)

os.environ["RULE_EXTRACTOR_INPUT_XLSX"] = "nonexistent.xlsx"
os.environ["RULE_EXTRACTOR_ENABLE_SOFT"] = "0"

import _ext_recall as ext  # noqa: E402  (loaderid + andmetee konstandid)
import rule_extractor as rx  # noqa: E402

OUT = os.path.join(BASE, "out", "genre_triggers_reeval.json")
OUT_DETAIL = os.path.join(BASE, "out", "genre_triggers_reeval_detail.jsonl")


def run_rules(text):
    try:
        rules, _ = rx.process_row(text)
        return rules or []
    except Exception:
        return []


def main():
    summary = {}
    fd = open(OUT_DETAIL, "w", encoding="utf-8")

    for corpus, loader in ext.LOADERS.items():
        items = list(loader())
        n_pos = sum(1 for _, l in items if l == 1)
        n_neg = len(items) - n_pos
        print(f"[{corpus}] n={len(items)} pos={n_pos} neg={n_neg}",
              flush=True)

        passes = {}
        for mode in ("0", "1"):
            os.environ["RULE_EXTRACTOR_GENRE_TRIGGERS"] = mode
            hits = []
            for i, (t, l) in enumerate(items):
                rules = run_rules(t)
                hit = len(rules) > 0
                gf = any(r.get("method") == "genre_frame" for r in rules)
                hits.append((hit, gf))
                fd.write(json.dumps({
                    "corpus": corpus, "mode": mode, "label": l,
                    "hit": hit, "genre_frame": gf, "text": t},
                    ensure_ascii=False) + "\n")
                if (i + 1) % 500 == 0:
                    print(f"[{corpus}] mode={mode} {i+1}/{len(items)}",
                          flush=True)
            passes[mode] = hits
        os.environ["RULE_EXTRACTOR_GENRE_TRIGGERS"] = "0"

        off, on = passes["0"], passes["1"]
        pos_hit_off = sum(h for (h, _), (_, l) in zip(off, items) if l == 1)
        pos_hit_on = sum(h for (h, _), (_, l) in zip(on, items) if l == 1)
        neg_hit_off = sum(h for (h, _), (_, l) in zip(off, items) if l == 0)
        neg_hit_on = sum(h for (h, _), (_, l) in zip(on, items) if l == 0)
        newly = sum(1 for (h0, _), (h1, _), (_, l)
                    in zip(off, on, items)
                    if l == 1 and not h0 and h1)
        newly_gf = sum(1 for (h0, _), (h1, g1), (_, l)
                       in zip(off, on, items)
                       if l == 1 and not h0 and h1 and g1)
        lost = sum(1 for (h0, _), (h1, _), (_, l)
                   in zip(off, on, items)
                   if l == 1 and h0 and not h1)
        new_fp = sum(1 for (h0, _), (h1, _), (_, l)
                     in zip(off, on, items)
                     if l == 0 and not h0 and h1)

        summary[corpus] = {
            "n": len(items), "pos": n_pos, "neg": n_neg,
            "pos_hit_off": pos_hit_off,
            "recall_off": round(pos_hit_off / n_pos, 4) if n_pos else None,
            "pos_hit_on": pos_hit_on,
            "recall_on": round(pos_hit_on / n_pos, 4) if n_pos else None,
            "newly_hit": newly,
            "newly_hit_genre_frame": newly_gf,
            "lost_hit": lost,
            "neg_hit_off": neg_hit_off,
            "neg_hit_on": neg_hit_on,
            "fp_off": round(neg_hit_off / n_neg, 4) if n_neg else None,
            "fp_on": round(neg_hit_on / n_neg, 4) if n_neg else None,
            "new_fp": new_fp,
        }
        print(f"[{corpus}] recall {summary[corpus]['recall_off']} -> "
              f"{summary[corpus]['recall_on']} (newly={newly}, "
              f"gf={newly_gf}, lost={lost}) fp {summary[corpus]['fp_off']} "
              f"-> {summary[corpus]['fp_on']} (new_fp={new_fp})",
              flush=True)

    fd.close()
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print("VALMIS ->", OUT, flush=True)


if __name__ == "__main__":
    main()
