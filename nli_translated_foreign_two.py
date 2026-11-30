from pathlib import Path
import pandas as pd
from transformers import pipeline

INPUT = Path("out_verify/current_1809_nli_audit_translated_foreign_20260924.xlsx")
OUTPUT = Path("out_verify/current_1809_nli_audit_translated_foreign_nli_20260924.xlsx")
MODEL = r"C:\Users\User\.cache\huggingface\hub\models--facebook--bart-large-mnli\snapshots\d7645e127eaf1aefc7862fd59a17a5aa8558b8ce"
IDS = {"DOC2026_01:C000471:R0026", "DOC2026_01:C002250:R0040"}

df = pd.read_excel(INPUT)
idx = list(df.index[df["rule_id"].astype(str).isin(IDS)])
clf = pipeline("text-classification", model=MODEL, tokenizer=MODEL,
               top_k=None, truncation=True, max_length=512, device=-1)

def run(a, b):
    result = clf([{"text": x[:2000], "text_pair": y[:2000]} for x, y in zip(a, b)], batch_size=2)
    out = []
    for row in result:
        d = {str(v["label"]).lower(): float(v["score"]) for v in row}
        out.append({k: round(d.get(k, 0.0), 6) for k in ("entailment", "contradiction", "neutral")})
    return out

sources = [str(df.at[i, "source_segment_translated_en"] or "") for i in idx]
rules = [str(df.at[i, "llm_rule"] or "") for i in idx]
fwd, rev = run(sources, rules), run(rules, sources)
for j, i in enumerate(idx):
    for direction, vals in (("source_to_rule", fwd[j]), ("rule_to_source", rev[j])):
        for label, value in vals.items():
            df.at[i, f"translated_{direction}_{label}"] = value
    e, c = fwd[j]["entailment"], fwd[j]["contradiction"]
    df.at[i, "translated_nli_status"] = "contradiction" if c >= .60 else "supported" if e >= .70 else "possible_support" if e >= .45 else "review"
    df.at[i, "translated_nli_note"] = "NLI evaluated against Qwen3 English translation of the full source segment."

df.to_excel(OUTPUT, index=False)
print(f"Saved: {OUTPUT}")
for i in idx:
    print(df.loc[i, ["rule_id", "translated_source_to_rule_entailment", "translated_source_to_rule_contradiction", "translated_nli_status"]].to_dict())
