from pathlib import Path
import pandas as pd

INPUT = Path("out_verify/current_1809_nli_audit_20260923.xlsx")
OUTPUT = Path("out_verify/current_1809_nli_audit_manual_final_20260924.xlsx")

df = pd.read_excel(INPUT)
notes = df["H_notes"].fillna("").astype(str).str.strip()
low = notes.str.lower()

def manual_status(note, auto):
    if note == "not ok":
        return "confirmed_nli_issue"
    if note == "ok" or note.startswith("ok,"):
        return "nli_false_positive_or_context"
    if note.startswith("ei ole sobiv"):
        return "nli_inapplicable_context"
    return "not_manually_reviewed"

df["nli_manual_assessment"] = [manual_status(n, a) for n, a in zip(notes, df["nli_status"])]
df["nli_final_status"] = df["nli_manual_assessment"]
df.loc[df["nli_final_status"] == "not_manually_reviewed", "nli_final_status"] = df.loc[
    df["nli_final_status"] == "not_manually_reviewed", "nli_status"
]
df.to_excel(OUTPUT, index=False)
print(f"Saved: {OUTPUT} ({len(df):,} rows)")
print("Manual assessment:")
print(df["nli_manual_assessment"].value_counts().to_string())
print("Final status:")
print(df["nli_final_status"].value_counts().to_string())
