"""Prepare an XLSX workbook for staged ChatGPT semantic review."""

from pathlib import Path

import pandas as pd


IN_PATH = Path("out_verify/full_heuristic_audit.xlsx")
OUT_DIR = Path("out_verify/chatgpt_semantic_review")
FULL_PATH = OUT_DIR / "semantic_review_all.xlsx"
BATCH_SIZE = 100


def main() -> int:
    if not IN_PATH.exists():
        raise SystemExit(f"Input file does not exist: {IN_PATH}")
    source = pd.read_excel(IN_PATH)
    review = source.copy()
    review.insert(0, "review_batch", [i // BATCH_SIZE + 1 for i in range(len(review))])
    review["semantic_verdict"] = ""
    review["semantic_issues"] = ""
    review["semantic_reason"] = ""
    review["corrected_rule_text"] = ""
    review["corrected_agent"] = ""
    review["corrected_condition"] = ""
    review["corrected_action"] = ""
    review["corrected_modal_type"] = ""

    instructions = pd.DataFrame({"ChatGPT semantic review instructions": [
        "Review each rule independently against source_sentence.",
        "semantic_verdict: ok or not_ok.",
        "Use semantic_issues tags: non_normative_source, wrong_modal_force, condition_action_swap, wrong_span_boundary, fragment_incomplete, duplicated_condition, meta_document_noise, hallucinated_content, other.",
        "If not_ok, write one short reason and fill corrected_* fields only when a deterministic correction is clear.",
        "Do not invent text. Corrected components must be copied from source_sentence, apart from grammatical normalization.",
        "Check rule existence, rule_text, agent, condition, action and modal_type separately.",
        "heuristic_verdict and heuristic_issues are automatic prechecks, not semantic labels.",
        "Return results in the same row order and preserve rule_id.",
    ]})
    summary = pd.DataFrame({
        "field": ["input_file", "rows", "batch_size", "batches", "purpose"],
        "value": [str(IN_PATH), len(review), BATCH_SIZE,
                  (len(review) + BATCH_SIZE - 1) // BATCH_SIZE,
                  "Independent semantic review of deterministic rule extraction"],
    })

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(FULL_PATH, engine="openpyxl") as writer:
        instructions.to_excel(writer, sheet_name="instructions", index=False)
        summary.to_excel(writer, sheet_name="summary", index=False)
        review.to_excel(writer, sheet_name="rules", index=False)

    batch_paths = []
    for batch_no, batch in review.groupby("review_batch", sort=True):
        path = OUT_DIR / f"semantic_review_batch_{int(batch_no):03d}.xlsx"
        with pd.ExcelWriter(path, engine="openpyxl") as writer:
            instructions.to_excel(writer, sheet_name="instructions", index=False)
            batch.to_excel(writer, sheet_name="rules", index=False)
        batch_paths.append(path)

    print(f"[chatgpt-review] full={FULL_PATH}")
    print(f"[chatgpt-review] rows={len(review)} batches={len(batch_paths)}")
    print(f"[chatgpt-review] first_batch={batch_paths[0]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
