"""Koik neli katvusmoodikut UHES jooksus, SAMA eelduse peal, kogu 1809 valimil.

MIKS UUESTI. Eelmine vordlus pani korvuti minu uue `faithfulness`-i (uus eeldus,
karpimata segmendid) ja Codexi varasema jooksu `min_component_nli` / `action_nli`
/ `best_bge_cosine` vaartused (tema `retrieve()` aknad, vanem skript). Nende
kappa-jarjestus voib siis tulla EELDUSE erinevusest, mitte moodiku omast. Siin
arvutatakse koik neli samast eeldusest, et vordlus oleks kontrollitud.

EELDUS. Lahtesegmendi kolm lauset, mis jagavad reegliga koige rohkem sisusonu.
Laused valitakse KOGU REEGLI jargi, mitte komponendi kaupa - komponendipohine
valik oleks ringjas.

SEGMENDID tulevad `out/segments.jsonl`-ist, mitte xlsx-ist: xlsx-i lahter on
Excelis piiratud 32 767 margiga ja 219 rida (12,1%) oli seal karbitud.

NELI MOODIKUT:
  faithfulness       aatomvaited, toetatud/kokku (RAGAS-e kuju)
  ifthen_min         miinimum ule IF- ja THEN-osa (v1 loogika)
  action_nli         ainult THEN-osa
  bge_cosine         BGE-vektorite koosinussarnasus reegel vs eeldus

Kokkulangevust võrreldakse hindajate konkreetse hallucinated_content lipuga.
Koordineeritud eituse, OR/NOR-i ja ELSE-haru korral aatomväite faithfulness
jäetakse hindamata; atomization_guard ütleb põhjuse.

Valjund: out_verify/all_measures_1809_coverage_guarded_20260925.xlsx
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
os.environ["TRANSFORMERS_VERBOSITY"] = "error"

import numpy as np
import pandas as pd
import torch
from transformers import pipeline

from experiment_atomic_claims_20260925 import aatomvaited, TAU, _IF_THEN, _ELSE
from experiment_nli_premise_granularity_20260925 import laused, sisusõnad, NLI_MODEL, CASC

OUT = Path("out_verify/all_measures_1809_coverage_guarded_v2_20260925.xlsx")
EVIDENCE_OUT = Path("out_verify/all_measures_1809_coverage_guarded_v2_20260925.jsonl")
SEGMENDID = Path("out/segments.jsonl")
BGE_MODEL = (r"C:\Users\User\.cache\huggingface\hub\models--BAAI--bge-large-en-v1.5"
             r"\snapshots\d4aa6901d3a41ba39fb536a557fa166f842b0e09")
HINDAJAD = {"grok": "grok420nr_issues", "sonnet": "sonnet46_issues", "glm": "glm53flash_issues"}


def source_supported_label(issues: object) -> bool | None:
    """Translate only the source-coverage issue, not the overall verdict."""
    if issues is None or pd.isna(issues):
        return True  # all 1,809 rows have a judge verdict; empty issues means no issue
    labels = {part.strip() for part in str(issues).split(";")}
    return "hallucinated_content" not in labels


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    import spacy
    from sentence_transformers import SentenceTransformer

    seg = {}
    with SEGMENDID.open(encoding="utf-8") as f:
        for rida in f:
            o = json.loads(rida)
            seg[o["segment_id"]] = o["text"]
    c = pd.read_excel(CASC, engine="openpyxl")
    d = c[["rule_id", "segment_id", "judged_text", *HINDAJAD.values()]].copy()
    d["segment_full"] = d.segment_id.map(seg).fillna("")
    print(f"[kõik] ridu {len(d)}; segmendi mediaan "
          f"{d.segment_full.str.len().median():.0f}, max {d.segment_full.str.len().max()}",
          flush=True)

    nlp = spacy.load("en_core_web_trf")
    print("[kõik] lagundan reeglid ...", flush=True)
    read, paarid, võtmed = [], [], []
    for n, r in enumerate(d.itertuples(), 1):
        if n % 300 == 0:
            print(f"[kõik] {n}/{len(d)}", flush=True)
        reegel = str(r.judged_text or "")
        m = _IF_THEN.match(reegel)
        tingimus = (m.group(1) if m else "").strip()
        tegevus = (m.group(2) if m else reegel).strip()
        els = _ELSE.search(tegevus)
        guard_reasons = []
        if els:
            guard_reasons.append("else_not_scored")
            tegevus = tegevus[: els.start()].strip()
        ls = laused(str(r.segment_full or ""))
        rs = sisusõnad(reegel)
        hinnatud = sorted(((len(rs & sisusõnad(x)), i, x) for i, x in enumerate(ls)), reverse=True)
        eeldus = " ".join(x for _, _, x in sorted(hinnatud[:3], key=lambda z: z[1]))

        vaited, action_guard = aatomvaited(tegevus, nlp, return_guard=True)
        if action_guard and action_guard not in guard_reasons:
            guard_reasons.append(action_guard)
        if tingimus:
            condition_claims, condition_guard = aatomvaited(tingimus, nlp, return_guard=True)
            vaited += [v for v in condition_claims if v not in vaited]
            if not condition_claims:
                guard_reasons.append("condition_not_scored")
            if condition_guard and condition_guard not in guard_reasons:
                guard_reasons.append(condition_guard)

        i = len(read)
        for v in vaited:                                  # aatomvaited
            paarid.append({"text": eeldus[:2000], "text_pair": v[:1000]}); võtmed.append(("atom", i))
        if tingimus:                                      # v1 komponendid, SAMA eeldus
            paarid.append({"text": eeldus[:2000], "text_pair": tingimus[:1000]}); võtmed.append(("cond", i))
        paarid.append({"text": eeldus[:2000], "text_pair": tegevus[:1000]}); võtmed.append(("act", i))

        read.append({"rule_id": r.rule_id, "segment_id": r.segment_id, "llm_rule": reegel,
                     "eeldus": eeldus, "vaited_list": vaited,
                     "vaiteid": len(vaited), "on_tingimus": bool(tingimus),
                     "atomization_guard": ";".join(guard_reasons),
                     **{k: getattr(r, v, None) for k, v in HINDAJAD.items()}})

    print(f"[kõik] NLI-paare {len(paarid)}", flush=True)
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
            print(f"[kõik] NLI {min(algus+256, len(paarid))}/{len(paarid)}", flush=True)
    del clf
    if torch.cuda.is_available():
        torch.cuda.empty_cache()

    atomid = {}
    for (liik, i), s in zip(võtmed, skoorid):
        if liik == "atom":
            atomid.setdefault(i, []).append(s)
        else:
            read[i][f"{liik}_nli"] = round(s, 4)
    for i, kirje in enumerate(read):
        ss = atomid.get(i, [])
        kirje["vaited_skoorid"] = [{"text": claim, "nli_input": claim[:1000],
                                    "entailment": round(score, 4)}
                                   for claim, score in zip(kirje["vaited_list"], ss)]
        kirje["faithfulness"] = (round(sum(1 for x in ss if x >= TAU) / len(ss), 4)
                                 if ss and not kirje["atomization_guard"] else None)
        incomplete_else = "else_not_scored" in kirje["atomization_guard"]
        kirje["ifthen_min"] = (None if incomplete_else else round(
            min(kirje.get("cond_nli", 1.0), kirje.get("act_nli", 0.0)), 4))
        kirje["action_nli"] = None if incomplete_else else kirje.get("act_nli")

    t = pd.DataFrame(read)

    print("[kõik] BGE ...", flush=True)
    bge = SentenceTransformer(BGE_MODEL, device="cuda" if torch.cuda.is_available() else "cpu")
    v_reegel = bge.encode(t.llm_rule.fillna("").tolist(), batch_size=32,
                          normalize_embeddings=True, show_progress_bar=False)
    v_eeldus = bge.encode(t.eeldus.fillna("").tolist(), batch_size=32,
                          normalize_embeddings=True, show_progress_bar=False)
    t["bge_cosine"] = np.round((v_reegel * v_eeldus).sum(axis=1), 4)

    def kappa(ennustus, ok):
        m = ennustus.notna() & ok.notna()
        e_, o = ennustus[m].astype(bool), ok[m].astype(bool)
        p0 = (e_ == o).mean()
        pe = e_.mean() * o.mean() + (1 - e_.mean()) * (1 - o.mean())
        return p0, ((p0 - pe) / (1 - pe) if pe < 1 else float("nan")), int(m.sum())

    rid = []
    for nimi, veerg, lävi in (("faithfulness (aatomväited)", "faithfulness", 0.8),
                              ("ifthen_min (v1 loogika)", "ifthen_min", 0.7),
                              ("action_nli (ainult THEN)", "action_nli", 0.7),
                              ("bge_cosine", "bge_cosine", 0.8)):
        for h in HINDAJAD:
            ok = t[h].map(source_supported_label)
            prediction = t[veerg].map(lambda value: None if pd.isna(value) else value >= lävi)
            p0, k, n = kappa(prediction, ok)
            rid.append({"mõõdik": nimi, "lävi": lävi, "hindaja": h, "n": n,
                        "kokkulangevus": round(p0, 4), "kappa": round(k, 4)})
    kt = pd.DataFrame(rid)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with EVIDENCE_OUT.open("w", encoding="utf-8") as evidence_file:
        for record in read:
            evidence_file.write(json.dumps({
                "rule_id": record["rule_id"],
                "segment_id": record["segment_id"],
                "llm_rule": record["llm_rule"],
                "source_premise_full": record["eeldus"],
                "source_premise_nli_input": record["eeldus"][:2000],
                "source_premise_truncated": len(record["eeldus"]) > 2000,
                "atomic_claims": record["vaited_skoorid"],
                "atomization_guard": record["atomization_guard"],
                "faithfulness": record["faithfulness"],
                "condition_nli": record.get("cond_nli"),
                "action_nli": record["action_nli"],
            }, ensure_ascii=False) + "\n")
    with pd.ExcelWriter(OUT, engine="openpyxl") as w:
        kt.to_excel(w, sheet_name="Kokkulangevus", index=False)
        t.drop(columns=["eeldus", "vaited_list", "vaited_skoorid"]).to_excel(
            w, sheet_name="Read_1809", index=False)
        for ws in w.book:
            ws.freeze_panes = "A2"

    print("\nKAPPA (sama eeldus kõigil):")
    print(kt.pivot(index=["mõõdik", "lävi"], columns="hindaja", values="kappa").to_string())
    print("\nmõõdikute omavaheline Spearman:")
    print(t[["faithfulness", "ifthen_min", "action_nli", "bge_cosine"]]
          .corr(method="spearman").round(3).to_string())
    print(f"\n[kõik] -> {OUT}")


if __name__ == "__main__":
    main()
