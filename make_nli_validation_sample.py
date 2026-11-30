from pathlib import Path
import pandas as pd

INPUT = Path("out_verify/current_1809_nli_audit_manual_final_20260924.xlsx")
OUTPUT = Path("out_verify/current_1809_nli_validation_sample_20260924.xlsx")
SEED = 20260924

df = pd.read_excel(INPUT)
groups = ["supported", "review", "possible_support"]
parts = []
for g in groups:
    pool = df[df["nli_status"] == g]
    sample = pool.sample(n=20, random_state=SEED + groups.index(g))
    sample = sample.copy()
    sample["validation_group"] = g
    sample["manual_validation"] = ""
    parts.append(sample)

sample = pd.concat(parts, ignore_index=True)
sample.insert(0, "sample_order", range(1, len(sample) + 1))
sample = sample.sort_values(["validation_group", "rule_id"]).reset_index(drop=True)
sample["sample_order"] = range(1, len(sample) + 1)

marked = df.copy()
marked["validation_group"] = ""
marked["manual_validation"] = ""
for rid, group in zip(sample["rule_id"], sample["validation_group"]):
    marked.loc[marked["rule_id"] == rid, "validation_group"] = group

with pd.ExcelWriter(OUTPUT, engine="openpyxl") as writer:
    sample.to_excel(writer, sheet_name="Valim_60", index=False)
    marked.to_excel(writer, sheet_name="Kõik_1809", index=False)

print(f"Saved: {OUTPUT}")
print(sample["validation_group"].value_counts().to_string())
