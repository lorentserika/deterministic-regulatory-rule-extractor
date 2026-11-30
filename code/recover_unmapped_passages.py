from pathlib import Path
import re
import pandas as pd

INPUT = Path("out_verify/current_1809_nli_audit_20260923.xlsx")
OUTPUT = Path("out_verify/current_1809_nli_audit_recovered_passages_20260924.xlsx")

def tokens(s):
    return set(re.findall(r"[a-z0-9]+", str(s or "").lower()))

def candidates(text):
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if not text:
        return []
    parts = re.split(r"(?<=[.!?])\s+|\s*/\s*|\s+\|\s+", text)
    return [p.strip() for p in parts if p.strip()]

df = pd.read_excel(INPUT)
mask = df["nli_status"].eq("unmapped")
recovered = 0
for i in df.index[mask]:
    rule = str(df.at[i, "llm_rule"] or "")
    rt = tokens(rule)
    parts = candidates(df.at[i, "source_segment"])
    if not parts:
        continue
    scored = []
    for p in parts:
        pt = tokens(p)
        overlap = len(rt & pt) / max(len(rt), 1)
        # Prefer evidence with overlap, then a manageable passage length.
        scored.append((overlap, -abs(len(p) - len(rule)), p))
    scored.sort(reverse=True)
    overlap, _, passage = scored[0]
    if overlap == 0:
        passage = parts[0][:2000]
        source = "segment_prefix_fallback"
    else:
        passage = passage[:4000]
        source = "segment_token_overlap_fallback"
    df.at[i, "best_passage"] = passage
    df.at[i, "token_overlap_rule_to_passage"] = round(overlap, 4)
    df.at[i, "passage_source"] = source
    recovered += 1

df.to_excel(OUTPUT, index=False)
print(f"Recovered passages: {recovered}/{mask.sum()}")
print(f"Saved: {OUTPUT}")
