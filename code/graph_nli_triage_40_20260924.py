"""Claim-level NLI follow-up for NetworkX graph pilot; no human labels changed."""
import json
import os
from pathlib import Path
import re

import pandas as pd
import torch

os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
from transformers import pipeline

from pilot_graph_source_support_20260924 import split_rule
from retrieve_flagged_source_passages_20260924 import retrieve

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out_verify/source_support_graph_nli_triage_40_20260924.xlsx"
SAMPLE = ROOT / "out_verify/source_support_human_sample_40_20260924.xlsx"
GRAPH = ROOT / "out_verify/source_support_graph_pilot_40_20260924.xlsx"
MODEL = r"C:\Users\User\.cache\huggingface\hub\models--facebook--bart-large-mnli\snapshots\d7645e127eaf1aefc7862fd59a17a5aa8558b8ce"


def main():
    sample=pd.read_excel(SAMPLE,sheet_name="Hinda_40")
    graph=pd.read_excel(GRAPH,sheet_name="Graafid_40")
    needed=set(sample.segmendi_id)
    segments={}
    with (ROOT/"out_v1/segments.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            record=json.loads(line)
            if record["segment_id"] in needed:
                segments[record["segment_id"]]=record["text"]
    assert len(segments)==len(needed)
    pairs, keys, windows_by_key=[],[],{}
    for _,row in sample.iterrows():
        parts=split_rule(row.LLM_reegel)
        original=[str(row[f"allika_loik_{i}"]) for i in (1,2,3) if pd.notna(row[f"allika_loik_{i}"])]
        for part,claim in parts.items():
            if not claim:
                continue
            candidates=original+[p for p,_ in retrieve(claim,segments[row.segmendi_id],count=2)]
            candidates=list(dict.fromkeys(candidates))
            windows_by_key[(row.valimi_nr,part)]=candidates
            for window in candidates:
                pairs.append({"text":window[:1600],"text_pair":claim[:1000]})
                keys.append((row.valimi_nr,part,window))
    clf=pipeline("text-classification",model=MODEL,tokenizer=MODEL,top_k=None,
                 truncation=True,max_length=512,device=0 if torch.cuda.is_available() else -1)
    scores=clf(pairs,batch_size=2)
    best={}
    for key,predictions in zip(keys,scores):
        label_scores={str(x["label"]).lower():float(x["score"]) for x in predictions}
        unit=(key[0],key[1])
        candidate=(label_scores.get("entailment",0),label_scores.get("contradiction",0),key[2])
        if unit not in best or candidate[0]>best[unit][0]:
            best[unit]=candidate
    rows=[]
    for _,r in graph.iterrows():
        item=r.to_dict()
        parts=split_rule(r.LLM_reegel)
        for part,claim in parts.items():
            candidate=best.get((r.valimi_nr,part))
            item[part+"_claim"]=claim
            item[part+"_nli_entailment"]=round(candidate[0],6) if candidate else None
            item[part+"_nli_contradiction"]=round(candidate[1],6) if candidate else None
            item[part+"_best_source_window"]=candidate[2] if candidate else ""
        critical=bool(str(r.kriitilised_arvud_puuduvad_loikudes).strip() not in {"","nan"}) or str(r.eituse_kontroll)=="critical_token_review"
        component_scores=[best[(r.valimi_nr,p)][0] for p,c in parts.items() if c and (r.valimi_nr,p) in best]
        graph_anchor=(r.condition_graafi_staatus=="all_events_matched" or r.action_graafi_staatus=="all_events_matched")
        item["hybrid_support_candidate"]=(bool(r.graafi_tervik_kandidaat) or
            (not critical and graph_anchor and len(component_scores)==sum(bool(x) for x in parts.values())
             and min(component_scores)>=.80))
        item["hybrid_min_component_entailment"]=round(min(component_scores),6) if component_scores else None
        item["hybrid_interpretation"]="Review aid only; no human verdict is changed."
        rows.append(item)
    out=pd.DataFrame(rows)
    labels=out.kasutaja_otsus_ainult_valideerimiseks.fillna("märgendamata")
    validation=pd.crosstab(labels,out.hybrid_support_candidate).reset_index()
    with pd.ExcelWriter(OUT,engine="openpyxl") as writer:
        out.to_excel(writer,sheet_name="Koik_40",index=False)
        out.loc[labels.eq("märgendamata")].to_excel(writer,sheet_name="Veel_hindamata_22",index=False)
        validation.to_excel(writer,sheet_name="Valideerimine_18",index=False)
        pd.DataFrame([
            ("Purpose","Graph role matches plus NLI on separately retrieved IF, THEN, ELSE source windows. No automatic source-support verdict."),
            ("Candidate","Exact component graph match OR at least one exact graph anchor plus all claim-level NLI entailments >=.80, with numeric/negation guards."),
            ("Limit","NLI may overstate support; the IF->THEN dependency is not proven by separate claim scores."),
            ("Gold","Human decisions in original sample remain untouched. Only use candidate rows as review priority, not as human-labelled cases."),
        ],columns=["item","meaning"]).to_excel(writer,sheet_name="Selgitused",index=False)
        for sheet in writer.book:
            sheet.freeze_panes="D2"
            sheet.auto_filter.ref=sheet.dimensions
    print(OUT)
    print("pairs",len(pairs),"device","cuda" if torch.cuda.is_available() else "cpu")
    print(validation.to_string(index=False))
    print("unlabelled candidates",int((labels.eq("märgendamata")&out.hybrid_support_candidate).sum()))


if __name__=="__main__":
    main()
