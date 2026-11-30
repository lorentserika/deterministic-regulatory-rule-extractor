# -*- coding: utf-8 -*-
"""Det-seosekontroll mini-ablatsiooni jaoks (26.09.2026):
jooksutab run_linkage_check_1809_20260925.py meetodit 402 rea MÕLEMAL versioonil
(orig = Pass B algne, fixed = Nemotroni lõppversioon), eeldus = kärpimatu source_full.

Erinevused põhijooksust:
- v2_stored (claim-taseme varu-skoor) on TÜHI mõlemal versioonil (paarikaupa
  õigluse huvides; põhijooksus oli see ainult delivered-poolel) — pisut rangem,
  aga versioonide vahel võrreldav
- hindaja/Erika veerud ja KINNITATUD7 värav jätetud välja
- väljund: out_verify/ablation_328_20260926/det_linkage_ablation_20260926.jsonl
  (üks rida per rule_id × version) + NLI vahemälu eraldi versiooniti

Kasutamine:
  python det_linkage_ablation_20260926.py            # täisjooks (GPU kui on)
  python det_linkage_ablation_20260926.py --smoke 4  # suitsutest N reeglil
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
os.environ["TRANSFORMERS_VERBOSITY"] = "error"

import torch
from transformers import pipeline

import run_linkage_check_1809_20260925 as L
from experiment_atomic_claims_20260925 import aatomvaited
from experiment_nli_premise_granularity_20260925 import laused, sisusõnad, NLI_MODEL

IN = Path("out_verify/ablation_328_20260926/ablation_input.jsonl")
OUT = Path("out_verify/ablation_328_20260926/det_linkage_ablation_20260926.jsonl")
CACHE = Path("out_verify/ablation_328_20260926/det_linkage_nli_cache.json")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", type=int, default=0)
    ap.add_argument("--from-cache", action="store_true")
    args = ap.parse_args()

    rows = [json.loads(l) for l in IN.open(encoding="utf-8")]
    if args.smoke:
        rows = rows[: args.smoke]
    print(f"[abl-det] reegleid: {len(rows)} (×2 versiooni)", flush=True)

    import spacy
    if spacy.prefer_gpu():
        print("[abl-det] spaCy GPU", flush=True)
    nlp = spacy.load("en_core_web_trf")

    # 1) lagundus + NLI-paarid
    read, paarid, võtmed = [], [], []
    for n, r in enumerate(rows, 1):
        if n % 100 == 0:
            print(f"[abl-det] lagundan {n}/{len(rows)}", flush=True)
        eeldus = r["source_full"]
        e_laused = laused(eeldus)
        e_docs = list(nlp.pipe(e_laused))
        e_sõnad = [sisusõnad(s) for s in e_laused]
        for version, reegel in [("orig", r["rule_original"]), ("fixed", r["rule_fixed"])]:
            m = L._IF_THEN.match(reegel)
            tingimus = (m.group(1) if m else "").strip()
            tegevus = (m.group(2) if m else reegel).strip()
            els = L._ELSE.search(tegevus)
            if els:
                tegevus = tegevus[: els.start()].strip()
            ting_väited = aatomvaited(tingimus, nlp) if tingimus else []
            teg_väited = aatomvaited(tegevus, nlp)

            rs = sisusõnad(reegel)
            jagamised = sorted(((len(rs & sisusõnad(s)), i) for i, s in enumerate(e_laused)),
                               reverse=True)
            valitud = sorted({i for j, i in jagamised if j >= 1} |
                             {i for _, i in jagamised[:2]})

            i = len(read)
            kõik = [(v, "condition") for v in ting_väited] + \
                   [(v, "action") for v in teg_väited]
            for vi, (v, _pool) in enumerate(kõik):
                for si in valitud:
                    paarid.append({"text": e_laused[si][:2000], "text_pair": v[:1000]})
                    võtmed.append((i, vi, si))
            paarid.append({"text": eeldus[:2000], "text_pair": reegel[:1000]})
            võtmed.append((i, "linkage_nli", -1))
            read.append({
                "rule_id": r["rule_id"], "version": version, "llm_rule": reegel,
                "eeldus": eeldus, "e_laused": e_laused, "e_docs": e_docs,
                "e_sõnad": e_sõnad, "tingimus": tingimus, "tegevus": tegevus,
                "ting_väited": ting_väited, "teg_väited": teg_väited,
            })

    # 2) NLI
    print(f"[abl-det] NLI-paare {len(paarid)}", flush=True)
    if args.from_cache and CACHE.exists():
        skoorid = json.load(CACHE.open(encoding="utf-8"))["skoorid"]
        assert len(skoorid) == len(paarid)
        print("[abl-det] skoorid vahemälust", flush=True)
    else:
        clf = pipeline("text-classification", model=NLI_MODEL, tokenizer=NLI_MODEL,
                       top_k=None, truncation=True, max_length=512,
                       device=0 if torch.cuda.is_available() else -1)
        skoorid = [0.0] * len(paarid)
        for algus in range(0, len(paarid), 256):
            for j, sildid in enumerate(clf(paarid[algus:algus + 256], batch_size=16)):
                lst = sildid if isinstance(sildid, list) else [sildid]
                skoorid[algus + j] = {str(x["label"]).lower(): float(x["score"])
                                      for x in lst}.get("entailment", 0.0)
            if (algus + 256) % 2560 < 256:
                print(f"[abl-det] NLI {min(algus + 256, len(paarid))}/{len(paarid)}", flush=True)
        del clf
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        json.dump({"skoorid": skoorid}, CACHE.open("w", encoding="utf-8"))
        print(f"[abl-det] skoorid -> {CACHE}", flush=True)

    # 3) klassifikatsioon (sama loogika, v2_stored = {})
    for (i, vi, si), s in zip(võtmed, skoorid):
        k = read[i]
        if vi == "linkage_nli":
            k["linkage_nli"] = round(s, 4)
        else:
            k.setdefault("_skoorid", {})[(vi, si)] = s

    tulemused = []
    for k in read:
        sk = k.pop("_skoorid", {})
        n_ting = len(k["ting_väited"])
        ting_sk = {(vi, si): s for (vi, si), s in sk.items() if vi < n_ting}
        teg_sk = {(vi - n_ting, si): s for (vi, si), s in sk.items() if vi >= n_ting}
        ting_toendid = L._vaite_toendid(k["ting_väited"], k["e_laused"], ting_sk,
                                        k["e_sõnad"], {})
        teg_toendid = L._vaite_toendid(k["teg_väited"], k["e_laused"], teg_sk,
                                       k["e_sõnad"], {})
        ti_ev = [t for t in ting_toendid if t["evidence"]]
        te_ev = [t for t in teg_toendid if t["evidence"]]
        idx = [t["loc_idx"] for t in ti_ev + te_ev if t["loc_idx"] >= 0]
        aken = " ".join(k["e_laused"][min(idx):max(idx) + 1]) if idx else ""
        marker = bool(L._MARKER.search(aken))
        jagatud = set()
        if ti_ev and te_ev:
            ta = set().union(*[L._argumendid(k["e_docs"][t["loc_idx"]]) for t in ti_ev])
            ga = set().union(*[L._argumendid(k["e_docs"][t["loc_idx"]]) for t in te_ev])
            jagatud = ta & ga
        referral = bool(L._REFERRAL_VERB.search(k["tegevus"]) and
                        any(L._ADDR_ORG.search(k["e_laused"][t["loc_idx"]]) for t in te_ev))
        lex_t = {t["lex_best_idx"] for t in ti_ev if t["lex_jagu"] >= 2}
        lex_g = {t["lex_best_idx"] for t in te_ev if t["lex_jagu"] >= 2}
        shared_lex = bool(lex_t & lex_g)
        nli_t = set().union(*[set(t["nli_sent_set"]) for t in ti_ev]) if ti_ev else set()
        nli_g = set().union(*[set(t["nli_sent_set"]) for t in te_ev]) if te_ev else set()
        shared_nli = bool(nli_t & nli_g)
        tüüp = L._seosetüüp(ting_toendid, teg_toendid, marker, jagatud, referral,
                            shared_lex, shared_nli)
        tulemused.append({
            "rule_id": k["rule_id"], "version": k["version"],
            "linkage_type": tüüp, "conditional_marker": marker,
            "shared_argument": ";".join(sorted(jagatud)),
            "shared_lexical_sentence": shared_lex,
            "shared_nli_sentence": shared_nli, "referral": referral,
            "linkage_nli": k.get("linkage_nli"),
            "n_condition_claims": n_ting, "n_action_claims": len(k["teg_väited"]),
            "claims": [{"text": v, "component": pool,
                        **(ting_toendid[vi] if pool == "condition"
                           else teg_toendid[vi - n_ting])}
                       for vi, (v, pool) in enumerate(
                           [(v, "condition") for v in k["ting_väited"]] +
                           [(v, "action") for v in k["teg_väited"]])],
        })

    with OUT.open("w", encoding="utf-8") as f:
        for t in tulemused:
            f.write(json.dumps(t, ensure_ascii=False) + "\n")
    from collections import Counter
    for v in ("orig", "fixed"):
        c = Counter(t["linkage_type"] for t in tulemused if t["version"] == v)
        print(f"[abl-det] {v}: {dict(c)}", flush=True)
    print(f"[abl-det] -> {OUT}", flush=True)


if __name__ == "__main__":
    main()
