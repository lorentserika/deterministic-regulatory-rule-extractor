"""Aatomvaidete faithfulness kogu 1809 valimil + kokkulangevus iga LLM-hindajaga.

MIDA SEE MOODAB. `faithfulness = toetatud vaited / koik vaited` (RAGAS-e kuju,
RAGAS-t ennast ei kasutata; lagundab soltuvuspuu, kontrollib promptivaba NLI).
Seejarel vorreldakse tulemust iga hindaja verdiktiga eraldi.

MIDA SEE EI MOODA. Kokkulangevus hindaja konkreetse hallucinated_content
lipuga ei ole täpsus inimese etaloni vastu. Varasemad 29% ja 193/195
väited ei ole kinnitatud inimstandardiga allikakatvuse täpsused.

SEGMENDID LOETAKSE `out/segments.jsonl`-ist. Exceli lahter on 32 767 märgiga
piiratud 219 real; algsed LLM-hindajad said kärbitud segment_text-i. Täisallika
ja hindaja sisendi erinevus tuleb tulemuse tõlgendamisel eraldi arvestada.

Valjund: out_verify/atomic_claims_1809_coverage_guarded_20260925.xlsx
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
os.environ["TRANSFORMERS_VERBOSITY"] = "error"

import pandas as pd
import torch
from transformers import pipeline

from experiment_atomic_claims_20260925 import aatomvaited, TAU, _IF_THEN, _ELSE
from experiment_nli_premise_granularity_20260925 import laused, sisusõnad, NLI_MODEL, CASC

OUT = Path("out_verify/atomic_claims_1809_coverage_guarded_20260925.xlsx")
SEGMENDID = Path("out/segments.jsonl")
HINDAJAD = {"grok": "grok420nr_issues", "sonnet": "sonnet46_issues", "glm": "glm53flash_issues"}


def source_supported_label(issues):
    if issues is None or pd.isna(issues):
        return True  # all input rows have a judge verdict
    return "hallucinated_content" not in {part.strip() for part in str(issues).split(";")}


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    import spacy

    print("[1809] laen segmendid ...", flush=True)
    seg = {}
    with SEGMENDID.open(encoding="utf-8") as f:
        for rida in f:
            o = json.loads(rida)
            seg[o["segment_id"]] = o["text"]
    print(f"[1809] segmente: {len(seg)}", flush=True)

    c = pd.read_excel(CASC, engine="openpyxl")
    veerud = ["rule_id", "segment_id", "judged_text", *HINDAJAD.values()]
    d = c[[v for v in veerud if v in c.columns]].copy()
    d["segment_full"] = d.segment_id.map(seg).fillna("")
    puudu = int((d.segment_full.str.len() == 0).sum())
    xlsx_len = c.segment_text.fillna("").astype(str).str.len()
    print(f"[1809] ridu {len(d)}; segmenti ei leidnud {puudu}; "
          f"xlsx-is kärbitud oli {int((xlsx_len==32767).sum())}, "
          f"nüüd mediaan {d.segment_full.str.len().median():.0f}, "
          f"max {d.segment_full.str.len().max()}", flush=True)

    nlp = spacy.load("en_core_web_trf")
    clf = pipeline("text-classification", model=NLI_MODEL, tokenizer=NLI_MODEL,
                   top_k=None, truncation=True, max_length=512,
                   device=0 if torch.cuda.is_available() else -1)

    # 1) lagunda koik reeglid ja kogu NLI-paarid kokku, siis uks pakk-kutse
    paarid, võtmed, info = [], [], []
    for n, r in enumerate(d.itertuples(), 1):
        if n % 300 == 0:
            print(f"[1809] parsin {n}/{len(d)} ...", flush=True)
        reegel = str(r.judged_text or "")
        m = _IF_THEN.match(reegel)
        tingimus = (m.group(1) if m else "").strip()
        tegevus = (m.group(2) if m else reegel).strip()
        els = _ELSE.search(tegevus)
        guard_reasons = []
        if els:
            guard_reasons.append("else_not_scored")
            tegevus = tegevus[: els.start()].strip()
        s = str(r.segment_full or "")
        ls = laused(s)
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
        for v in vaited:
            paarid.append({"text": eeldus[:2000], "text_pair": v[:1000]})
            võtmed.append(n - 1)
        info.append({"rule_id": r.rule_id, "segment_id": r.segment_id,
                     "llm_rule": reegel, "vaiteid": len(vaited), "vaited_list": vaited,
                     "atomization_guard": ";".join(guard_reasons),
                     "eeldus_pikkus": len(eeldus), "segmendi_pikkus": len(s),
                     **{k: getattr(r, v, None) for k, v in HINDAJAD.items()}})

    print(f"[1809] NLI-paare: {len(paarid)}", flush=True)
    skoorid = [0.0] * len(paarid)
    for algus in range(0, len(paarid), 256):
        tükk = clf(paarid[algus:algus + 256], batch_size=16)
        for i, sildid in enumerate(tükk):
            lst = sildid if isinstance(sildid, list) else [sildid]
            skoorid[algus + i] = {str(x["label"]).lower(): float(x["score"])
                                  for x in lst}.get("entailment", 0.0)
        if (algus + 256) % 2048 < 256:
            print(f"[1809] NLI {min(algus+256, len(paarid))}/{len(paarid)}", flush=True)

    reakaupa = {}
    for k, s in zip(võtmed, skoorid):
        reakaupa.setdefault(k, []).append(s)

    for i, kirje in enumerate(info):
        ss = reakaupa.get(i, [])
        kirje["toetatud"] = sum(1 for x in ss if x >= TAU)
        guarded = bool(kirje["atomization_guard"])
        kirje["faithfulness"] = round(kirje["toetatud"] / len(ss), 4) if ss and not guarded else None
        kirje["vaidete_min"] = round(min(ss), 4) if ss and not guarded else None
        kirje["vaited"] = " | ".join(f"{v} [{x:.2f}]"
                                     for v, x in zip(kirje.pop("vaited_list"), ss))
    t = pd.DataFrame(info)

    # 2) kokkulangevus iga hindajaga
    read = []
    for nimi in HINDAJAD:
        ok = t[nimi].map(source_supported_label).astype("boolean")
        hinnatav = t.faithfulness.notna() & ok.notna()
        for lävi in (0.6, 0.8, 1.0):
            ennustus = t.faithfulness >= lävi
            m = hinnatav
            kokku = (ennustus[m] == ok[m]).mean()
            p_e = (ennustus[m].mean() * ok[m].mean()
                   + (1 - ennustus[m].mean()) * (1 - ok[m].mean()))
            kappa = (kokku - p_e) / (1 - p_e) if p_e < 1 else float("nan")
            read.append({
                "hindaja": nimi, "lävi": lävi,
                "hindaja ok %": round(ok[m].mean(), 4),
                "faithfulness>=lävi %": round(ennustus[m].mean(), 4),
                "kokkulangevus": round(kokku, 4),
                "Coheni kappa": round(kappa, 4),
                "mõlemad jah": int((ennustus & ok & m).sum()),
                "mõlemad ei": int((~ennustus & ~ok & m).sum()),
                "ainult moodik": int((ennustus & ~ok & m).sum()),
                "ainult hindaja": int((~ennustus & ok & m).sum())})
    k = pd.DataFrame(read)

    # 3) keskmine faithfulness hindaja verdikti kaupa
    kirjeldav = []
    for nimi in HINDAJAD:
        ok = t[nimi].map(source_supported_label).astype("boolean")
        kirjeldav.append({"hindaja": nimi,
                          "faithfulness kui ok": round(t.loc[ok, "faithfulness"].mean(), 4),
                          "faithfulness kui not_ok": round(t.loc[~ok, "faithfulness"].mean(), 4),
                          "n ok": int(ok.sum()), "n not_ok": int((~ok).sum())})
    kd = pd.DataFrame(kirjeldav)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(OUT, engine="openpyxl") as w:
        k.to_excel(w, sheet_name="Kokkulangevus", index=False)
        kd.to_excel(w, sheet_name="Keskmised", index=False)
        t.drop(columns=["vaited"]).to_excel(w, sheet_name="Read_1809", index=False)
        t[["rule_id", "faithfulness", "vaited"]].to_excel(w, sheet_name="Vaited", index=False)
        for ws in w.book:
            ws.freeze_panes = "A2"
    print("\n" + kd.to_string(index=False))
    print("\n" + k.to_string(index=False))
    print(f"\nvaiteid reegli kohta: mediaan {t.vaiteid.median():.1f}, max {t.vaiteid.max()}")
    print(f"[1809] -> {OUT}")


if __name__ == "__main__":
    main()
