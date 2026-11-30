"""Export aligned passages for the current 1809 audit IDs."""
from pathlib import Path
import re
import pandas as pd

INFILE = Path("out_verify/cascade_deterministic_manual_review_semantic_20260923_215325.xlsx")
OUTFILE = Path("out_verify/current_1809_passages_aligned_20260923.xlsx")

def words(s):
    return set(re.findall(r"[a-z0-9]+", str(s or "").lower()))

df = pd.read_excel(INFILE, sheet_name="Ülevaatus_1809")
rule = df["llm_rule"].fillna("").astype(str)
source_sentence = df.iloc[:, 5].fillna("").astype(str)
segment = df.iloc[:, 6].fillna("").astype(str)
overlap = []
for r, s in zip(rule, source_sentence):
    a, b = words(r), words(s)
    overlap.append(round(len(a & b) / len(a), 4) if a else None)

out = pd.DataFrame({
    "rule_id": df["rule_id"],
    "segment_id": df["segment_id"],
    "llm_rule": df["llm_rule"],
    "best_passage": source_sentence,
    "source_segment": segment,
    "token_overlap_rule_to_passage": overlap,
    "passage_source": "current_deterministic_evidence_sentence",
})
out.to_excel(OUTFILE, index=False)
print(f"Saved {OUTFILE} ({len(out):,} rows)")
print(f"Non-empty passages: {(source_sentence.str.strip() != '').sum():,}")
