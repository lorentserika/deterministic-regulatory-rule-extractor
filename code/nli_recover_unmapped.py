from pathlib import Path
import pandas as pd
from transformers import pipeline

INPUT = Path("out_verify/current_1809_nli_audit_recovered_passages_20260924.xlsx")
OUTPUT = Path("out_verify/current_1809_nli_audit_recovered_nli_20260924.xlsx")
MODEL = r"C:\Users\User\.cache\huggingface\hub\models--facebook--bart-large-mnli\snapshots\d7645e127eaf1aefc7862fd59a17a5aa8558b8ce"

df = pd.read_excel(INPUT)
mask = df["passage_source"].astype(str).str.contains("fallback", na=False)
idx = list(df.index[mask])
clf = pipeline("text-classification", model=MODEL, tokenizer=MODEL,
               top_k=None, truncation=True, max_length=512, device=-1)

def run(a, b):
    res = clf([{"text": x, "text_pair": y} for x, y in zip(a, b)], batch_size=8)
    out = []
    for row in res:
        d = {str(v["label"]).lower(): float(v["score"]) for v in row}
        out.append({k: round(d.get(k, 0.0), 6) for k in ("entailment", "contradiction", "neutral")})
    return out

src = [str(df.at[i, "best_passage"] or "")[:2000] for i in idx]
rules = [str(df.at[i, "llm_rule"] or "")[:2000] for i in idx]
fwd = run(src, rules)
rev = run(rules, src)
for j, i in enumerate(idx):
    df.at[i, "source_to_rule_entailment"] = fwd[j]["entailment"]
    df.at[i, "source_to_rule_contradiction"] = fwd[j]["contradiction"]
    df.at[i, "source_to_rule_neutral"] = fwd[j]["neutral"]
    df.at[i, "rule_to_source_entailment"] = rev[j]["entailment"]
    df.at[i, "rule_to_source_contradiction"] = rev[j]["contradiction"]
    df.at[i, "rule_to_source_neutral"] = rev[j]["neutral"]
    c, e = fwd[j]["contradiction"], fwd[j]["entailment"]
    df.at[i, "nli_status"] = "contradiction" if c >= .60 else "supported" if e >= .70 else "possible_support" if e >= .45 else "review"
    df.at[i, "nli_note"] = "Fallback passage from source segment; verify passage scope if flagged."

df.to_excel(OUTPUT, index=False)
print(f"Updated fallback rows: {len(idx)}")
print(df.loc[idx, "nli_status"].value_counts().to_string())
print(f"Saved: {OUTPUT}")
