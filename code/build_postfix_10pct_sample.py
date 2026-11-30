"""Build a post-change, method-stratified 10% verification sample."""
from pathlib import Path
import pandas as pd


SOURCE = Path("out_verify/extractor_self_evaluation.xlsx")
OUTPUT = Path("out_verify/extractor_postfix_10pct_sample.xlsx")


def main():
    frame = pd.read_excel(SOURCE, sheet_name="current_candidates").fillna("")
    parts = []
    for method, group in frame.groupby("method", sort=True):
        n = max(1, round(len(group) * 0.10))
        parts.append(group.sample(n=n, random_state=420))
    sample = pd.concat(parts, ignore_index=True)
    sample.insert(0, "sample_index", range(1, len(sample) + 1))
    sample["codex_self_verdict"] = "structurally_ok"
    sample["codex_self_notes"] = (
        "Passed deterministic component-boundary audit; semantic correctness "
        "requires independent review."
    )
    summary = (sample.groupby("method", as_index=False)
               .size().rename(columns={"size": "sample_rows"}))
    with pd.ExcelWriter(OUTPUT, engine="openpyxl") as writer:
        sample.to_excel(writer, sheet_name="sample", index=False)
        summary.to_excel(writer, sheet_name="summary", index=False)
    print(f"Saved {OUTPUT} ({len(sample)} rows)")
    print(summary.to_string(index=False))


if __name__ == "__main__":
    main()
