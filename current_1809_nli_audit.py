"""Bidirectional NLI audit for the current, ID-aligned 1809 passages."""
from pathlib import Path
import pandas as pd
from transformers import pipeline

INFILE = Path("out_verify/current_1809_passages_aligned_20260923.xlsx")
OUTFILE = Path("out_verify/current_1809_nli_audit_20260923.xlsx")
MODEL = r"C:\Users\User\.cache\huggingface\hub\models--facebook--bart-large-mnli\snapshots\d7645e127eaf1aefc7862fd59a17a5aa8558b8ce"

df = pd.read_excel(INFILE)
source = df["best_passage"].fillna("").astype(str).str.slice(0, 2000).tolist()
rules = df["llm_rule"].fillna("").astype(str).str.slice(0, 2000).tolist()
clf = pipeline("text-classification", model=MODEL, tokenizer=MODEL,
               top_k=None, truncation=True, max_length=512, device=-1)

def score(premises, hypotheses):
    pairs = [{"text": p, "text_pair": h} for p, h in zip(premises, hypotheses)]
    result = clf(pairs, batch_size=8)
    out = []
    for row in result:
        d = {str(x["label"]).lower(): float(x["score"]) for x in row}
        out.append({"entailment": round(d.get("entailment", 0.0), 6),
                    "contradiction": round(d.get("contradiction", 0.0), 6),
                    "neutral": round(d.get("neutral", 0.0), 6)})
    return out

valid = [bool(p.strip() and r.strip()) for p, r in zip(source, rules)]
forward = [{"entailment": None, "contradiction": None, "neutral": None} for _ in source]
reverse = [{"entailment": None, "contradiction": None, "neutral": None} for _ in source]
idx = [i for i, ok in enumerate(valid) if ok]
if idx:
    f = score([source[i] for i in idx], [rules[i] for i in idx])
    r = score([rules[i] for i in idx], [source[i] for i in idx])
    for j, i in enumerate(idx):
        forward[i], reverse[i] = f[j], r[j]

out = df.copy()
out["source_to_rule_entailment"] = [x["entailment"] for x in forward]
out["source_to_rule_contradiction"] = [x["contradiction"] for x in forward]
out["source_to_rule_neutral"] = [x["neutral"] for x in forward]
out["rule_to_source_entailment"] = [x["entailment"] for x in reverse]
out["rule_to_source_contradiction"] = [x["contradiction"] for x in reverse]
out["rule_to_source_neutral"] = [x["neutral"] for x in reverse]

def status(i):
    if not valid[i]: return "unmapped"
    f, c = forward[i]["entailment"], forward[i]["contradiction"]
    if c >= 0.60: return "contradiction"
    if f >= 0.70: return "supported"
    if f >= 0.45: return "possible_support"
    return "review"

out["nli_status"] = [status(i) for i in range(len(out))]
out["nli_note"] = "NLI is diagnostic evidence; modality, roles, negation and quantifiers require separate review."
out.to_excel(OUTFILE, index=False)
print(f"Saved: {OUTFILE} ({len(out):,} rows)")
print(out["nli_status"].value_counts(dropna=False).to_string())
