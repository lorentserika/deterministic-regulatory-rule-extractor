"""Descriptive overlap of LLM flags and source-support evidence, not accuracy."""
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parent / "out_verify"
INPUT = ROOT / "source_support_flagged_fulltext_nli_20260924.xlsx"
OUTPUT = ROOT / "source_support_llm_fulltext_comparison_20260924.xlsx"
MODELS = [("Grok", "grok420nr_hallucinated_content"),
          ("Sonnet", "sonnet46_hallucinated_content"),
          ("GLM-5.3-Flash", "glm53flash_hallucinated_content")]


def main():
    data = pd.read_excel(INPUT, sheet_name="Flagged_445")
    assert len(data) == 445 and data.rule_id.is_unique
    data["any_support_candidate"] = (data.original_nli_status.eq("supported")
                                     | data.retrieval_nli_evidence.eq("support_candidate"))
    data["new_support_only"] = data.new_support_candidate_after_old_doubt.fillna(False)
    data["still_unresolved_by_nli"] = ~data.any_support_candidate
    data["formerly_excel_truncated"] = data.source_excel_truncated.fillna(False)
    counts = []
    for model, column in MODELS:
        subset = data.loc[data[column].fillna(False).astype(bool)]
        counts.append({"LLM": model, "flagged_content_unsupported": len(subset),
                       "old_nli_supported": int(subset.original_nli_status.eq("supported").sum()),
                       "new_retrieval_support_after_doubt": int(subset.new_support_only.sum()),
                       "any_nli_support_candidate": int(subset.any_support_candidate.sum()),
                       "no_high_nli_support_yet": int(subset.still_unresolved_by_nli.sum()),
                       "formerly_excel_truncated_full_recovered": int(subset.formerly_excel_truncated.sum())})
    summary = pd.DataFrame(counts)
    assert (summary.any_nli_support_candidate + summary.no_high_nli_support_yet == summary.flagged_content_unsupported).all()
    notes = pd.DataFrame([
        ("Population", "The union of 445 rules flagged hallucinated_content by at least one of three LLM judges, from the frozen 1809 sample."),
        ("Old NLI", "Original best passage; support candidate means entailment >=.70, not human-confirmed source coverage."),
        ("New retrieval", "Top 2 non-overlapping windows from the canonical full source segment, rescored with the same local BART NLI model."),
        ("No support yet", "Absence of a high NLI support score is not evidence of hallucination. Retrieval or model inference can still miss evidence."),
        ("Overlap counts", "The three model counts overlap; do not add their rows."),
        ("Required next step", "Human metric-specific calibration is needed before an accuracy or hallucination percentage can be reported."),
    ], columns=["item", "meaning"])
    with pd.ExcelWriter(OUTPUT, engine="openpyxl") as writer:
        summary.to_excel(writer, sheet_name="LLM_ristloendus", index=False)
        data.to_excel(writer, sheet_name="Reeglid_445", index=False)
        data.loc[data.new_support_only].to_excel(writer, sheet_name="Uus_toend", index=False)
        data.loc[data.still_unresolved_by_nli].to_excel(writer, sheet_name="Lahendamata", index=False)
        notes.to_excel(writer, sheet_name="Selgitused", index=False)
        for sheet in writer.book:
            sheet.freeze_panes = "D2"
            sheet.auto_filter.ref = sheet.dimensions
    print(OUTPUT)
    print(summary.to_string(index=False))
    print("union support evidence", int(data.any_support_candidate.sum()),
          "union unresolved", int(data.still_unresolved_by_nli.sum()),
          "new support after doubt", int(data.new_support_only.sum()))


if __name__ == "__main__":
    main()
