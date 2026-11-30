"""Measure deterministic review-gate coverage on the development sample.

This is a diagnostic report, not a final accuracy estimate.  A review flag is
not an error label: the report separates known rejected candidates from
accepted candidates so that risk coverage and review workload remain visible.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

import pandas as pd

import rule_extractor


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--development-xlsx", required=True)
    parser.add_argument("--output-xlsx", required=True)
    parser.add_argument("--summary-json", required=True)
    args = parser.parse_args()

    frame = pd.read_excel(args.development_xlsx)
    output = []
    for row in frame.itertuples():
        try:
            current_rules = json.loads(row.current_rules_json or "[]")
        except (TypeError, json.JSONDecodeError):
            # Excel truncates cells above 32,767 characters. Re-extract only
            # those exceptional rows from the stored source sentence.
            current_rules, _ = rule_extractor.process_row(
                str(row.source_sentence)
            )
        assessments = []
        for rule in current_rules:
            evidence = rule_extractor._build_deontic(rule)
            risk = evidence.get("quality_risk") or {}
            assessments.append({
                "risk_level": risk.get("risk_level"),
                "risk_score": risk.get("risk_score"),
                "manual_review_required": bool(
                    risk.get("manual_review_required")
                ),
                "flags": risk.get("flags") or [],
                "summary": risk.get("summary") or "",
            })
        flags = sorted({
            flag for assessment in assessments
            for flag in assessment["flags"]
        })
        output.append({
            "rule_id": int(row.rule_id),
            "codex_rule_label": row.codex_rule_label,
            "regression_status": row.regression_status,
            "current_rule_count": len(current_rules),
            "manual_review_required": any(
                item["manual_review_required"] for item in assessments
            ),
            "max_risk_score": max(
                (int(item["risk_score"] or 0) for item in assessments),
                default=0,
            ),
            "risk_flags": "; ".join(flags),
            "risk_assessments_json": json.dumps(
                assessments, ensure_ascii=False
            ),
            "source_sentence": row.source_sentence,
            "codex_issues": row.codex_issues,
        })

    result = pd.DataFrame(output)
    remaining_bad = result[
        result["regression_status"].eq("bad_candidate_still_present")
    ]
    changed_bad = result[
        result["regression_status"].eq("bad_candidate_changed")
    ]
    rejected_with_output = result[
        result["regression_status"].isin(
            ["bad_candidate_still_present", "bad_candidate_changed"]
        )
    ]
    retained_ok = result[result["regression_status"].eq("retained")]
    flag_counts = Counter(
        flag.strip()
        for value in remaining_bad["risk_flags"]
        for flag in str(value).split(";")
        if flag.strip()
    )
    changed_flag_counts = Counter(
        flag.strip()
        for value in changed_bad["risk_flags"]
        for flag in str(value).split(";")
        if flag.strip()
    )
    summary = {
        "sample_role": "diagnostic development set; not a final holdout",
        "remaining_rejected_candidates": int(len(remaining_bad)),
        "remaining_rejected_sent_to_review": int(
            remaining_bad["manual_review_required"].sum()
        ),
        "changed_rejected_candidates": int(len(changed_bad)),
        "changed_rejected_sent_to_review": int(
            changed_bad["manual_review_required"].sum()
        ),
        "all_rejected_labels_with_current_output": int(
            len(rejected_with_output)
        ),
        "all_rejected_labels_with_current_output_sent_to_review": int(
            rejected_with_output["manual_review_required"].sum()
        ),
        "retained_accepted_candidates": int(len(retained_ok)),
        "retained_accepted_sent_to_review": int(
            retained_ok["manual_review_required"].sum()
        ),
        "remaining_rejected_flag_counts": dict(flag_counts.most_common()),
        "changed_rejected_flag_counts": dict(
            changed_flag_counts.most_common()
        ),
        "caution": (
            "Review coverage measures triage, not semantic correctness; "
            "flagged accepted rules may still be correct."
        ),
    }

    output_path = Path(args.output_xlsx)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    result.to_excel(output_path, index=False)
    summary_path = Path(args.summary_json)
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
