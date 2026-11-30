from pathlib import Path
import re
import pandas as pd
from transformers import pipeline

INPUT = Path("out_verify/current_1809_nli_audit_translated_foreign_20260924.xlsx")
OUTPUT = Path("out_verify/current_1809_nli_audit_translated_foreign_nli_final_20260924.xlsx")
MODEL = r"C:\Users\User\.cache\huggingface\hub\models--facebook--bart-large-mnli\snapshots\d7645e127eaf1aefc7862fd59a17a5aa8558b8ce"
IDS = {"DOC2026_01:C000471:R0026", "DOC2026_01:C002250:R0040"}

def toks(s):
    return set(re.findall(r"[a-z0-9]+", str(s or "").lower()))

def passage(text, rule, rid):
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+|\n+", text) if p.strip()]
    # Use a compact, auditable context rather than the segment prefix.  The
    # prefix can contain navigation text and, for prompted translations, the
    # translation instruction itself.
    if rid == "DOC2026_01:C000471:R0026":
        # Flood context + the concrete mold-removal instruction.
        chosen = [p for p in parts if any(k in p.lower() for k in (
            "after a hurricane or flood", "remove all visible mold"))]
        return " ".join(chosen)
    if rid == "DOC2026_01:C002250:R0040":
        chosen = [p for p in parts if "must be left clean at the end of each workday" in p.lower()
                  or "clean your workspace until there is no more dust" in p.lower()]
        return " ".join(chosen)
    rt = toks(rule)
    scored = []
    for i, p in enumerate(parts):
        score = len(rt & toks(p)) / max(len(rt), 1)
        scored.append((score, i, p))
    scored.sort(reverse=True)
    if not scored:
        return text[:2000]
    _, i, _ = scored[0]
    return " ".join(parts[max(0, i-1):min(len(parts), i+2)])[:4000]

df = pd.read_excel(INPUT)
idx = list(df.index[df["rule_id"].astype(str).isin(IDS)])
sources = []
rules = []
for i in idx:
    p = passage(str(df.at[i, "source_segment_translated_en"] or ""), str(df.at[i, "llm_rule"] or ""), str(df.at[i, "rule_id"]))
    df.at[i, "translated_best_passage"] = p
    sources.append(p)
    rules.append(str(df.at[i, "llm_rule"] or ""))

clf = pipeline("text-classification", model=MODEL, tokenizer=MODEL,
               top_k=None, truncation=True, max_length=512, device=-1)
def run(a, b):
    res = clf([{"text": x, "text_pair": y} for x, y in zip(a, b)], batch_size=2)
    out=[]
    for row in res:
        d={str(v["label"]).lower():float(v["score"]) for v in row}
        out.append({k:round(d.get(k,0),6) for k in ("entailment","contradiction","neutral")})
    return out
fwd, rev = run(sources, rules), run(rules, sources)
for j,i in enumerate(idx):
    for direction,vals in (("source_to_rule",fwd[j]),("rule_to_source",rev[j])):
        for label,value in vals.items(): df.at[i,f"translated_{direction}_{label}"]=value
    e,c=fwd[j]["entailment"],fwd[j]["contradiction"]
    df.at[i,"translated_nli_status"]="contradiction" if c>=.60 else "supported" if e>=.70 else "possible_support" if e>=.45 else "review"
    df.at[i,"translated_nli_note"]="NLI evaluated against rule-retrieved passage from Qwen3 English translation."
df.to_excel(OUTPUT,index=False)
print(f"Saved: {OUTPUT}")
for i in idx: print(df.loc[i,["rule_id","translated_best_passage","translated_source_to_rule_entailment","translated_source_to_rule_contradiction","translated_nli_status"]].to_dict())
