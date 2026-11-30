"""Preliminary phrase-level source-coverage review of the original nine leads."""
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parent / "out_verify"
SOURCE = ROOT / "current_1809_nli_audit_translated_foreign_nli_final_20260924.xlsx"
OUT = ROOT / "source_support_nine_phrase_review_20260924.xlsx"

# These are analyst notes, not human gold labels or automatic error counts.
NOTES = {
    "C000173:R0002": ("directly_covered", "Source explicitly says the RRP rule generally does not apply to homeowners doing RRP projects in their own homes."),
    "C001055:R0028": ("directly_covered", "Source table lists No-till=3, Reduced tillage=2 and Reservoir tillage=3; the rows must be read together."),
    "C001285:R0005": ("interpretation_needed", "The log obligation is explicit, but 'maintaining an IPM program' is inferred from 'your specific IPM plan'."),
    "C001485:R0003": ("likely_covered", "Source explicitly includes maintaining pesticide application equipment among BMPs; IF implementing BMPs is a contextual restatement."),
    "C001846:R0028": ("interpretation_needed", "Economic advantage of replacement is explicit; 'service provider may consider' is an inference, not quoted source wording."),
    "C002000:R0006": ("directly_covered_full_segment", "The selected passage ends before the list; the full segment explicitly lists Development Plan immediately after the colon."),
    "C002386:R0015": ("directly_covered", "Source names the procedure and explicitly says it applies only to EPA organizations."),
    "C002492:R0007": ("interpretation_needed", "Source explicitly gives 200 mg/kg generally and 100 mg/kg when other sources of lead are present; ELSE=200 is the likely default but is not verbatim."),
    "C002791:R0003": ("interpretation_needed", "Source defines properties of a good CWA indicator; 'select' turns those properties into an instruction, requiring a source-support judgement."),
}


def excerpt(text, term, before=140, after=480):
    value = str(text or "")
    index = value.lower().find(term.lower())
    if index < 0:
        return value[:before + after]
    return value[max(0, index-before):index+after]


def main():
    data = pd.read_excel(SOURCE)
    assert len(data) == 1809 and data.rule_id.is_unique
    terms = {"C000173:R0002": "homeowners doing", "C001055:R0028": "No-till",
             "C001285:R0005": "Pest Sighting Log (pdf)", "C001485:R0003": "BMPs include",
             "C001846:R0028": "Although flex duct", "C002000:R0006": "Design and Development Outcomes",
             "C002386:R0015": "EPA QA Field Activities Procedure, July",
             "C002492:R0007": "The residential soil screening level for lead",
             "C002791:R0003": "A good indicator for the CWA"}
    output = []
    for short_id, (status, note) in NOTES.items():
        row = data.loc[data.rule_id.str.endswith(short_id)].iloc[0]
        output.append({"rule_id": row.rule_id, "llm_rule": row.llm_rule,
                       "selected_passage": row.best_passage,
                       "full_segment_evidence_excerpt": excerpt(row.source_segment, terms[short_id]),
                       "nli_whole_rule_label": row.translated_nli_status if pd.notna(row.translated_nli_status) else row.nli_status,
                       "analyst_preliminary": status, "reason": note,
                       "human_source_support_verdict": ""})
    with pd.ExcelWriter(OUT, engine="openpyxl") as writer:
        pd.DataFrame(output).to_excel(writer, sheet_name="Algne_9", index=False)
        for sheet in writer.book:
            sheet.freeze_panes = "B2"
            sheet.auto_filter.ref = sheet.dimensions
    print(OUT)
    print(pd.Series([x["analyst_preliminary"] for x in output]).value_counts().to_string())


if __name__ == "__main__":
    main()
