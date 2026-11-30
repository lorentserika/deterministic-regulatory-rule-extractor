"""Merge provisional expert adjudication with development regression results."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

import pandas as pd


def _current_rule_summary(value: object) -> tuple[str, str]:
    try:
        rules = json.loads(str(value or "[]"))
    except json.JSONDecodeError:
        return "", ""
    texts = []
    sources = []
    for rule in rules if isinstance(rules, list) else []:
        if not isinstance(rule, dict):
            continue
        if rule.get("rule_text"):
            texts.append(str(rule["rule_text"]))
        if rule.get("normative_source"):
            sources.append(str(rule["normative_source"]))
    return " || ".join(texts), " || ".join(dict.fromkeys(sources))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--development-xlsx", required=True)
    parser.add_argument("--risk-xlsx", required=True)
    parser.add_argument("--decisions-json", required=True)
    parser.add_argument("--output-xlsx", required=True)
    parser.add_argument("--summary-json", required=True)
    parser.add_argument(
        "--scope",
        choices=("still_present", "unreviewed_rejected", "changed_accepted"),
        default="still_present",
    )
    args = parser.parse_args()

    development = pd.read_excel(args.development_xlsx)
    risk = pd.read_excel(args.risk_xlsx)
    decisions = json.loads(Path(args.decisions_json).read_text(encoding="utf-8"))
    decision_frame = pd.DataFrame(decisions)
    if decision_frame["rule_id"].duplicated().any():
        raise ValueError("decisions-json contains duplicate rule_id values")

    risk_columns = [
        "rule_id", "manual_review_required", "max_risk_score", "risk_flags",
    ]
    candidates = development.merge(risk[risk_columns], on="rule_id", how="left")
    if args.scope == "still_present":
        remaining = candidates[
            candidates["regression_status"].eq("bad_candidate_still_present")
        ].copy()
    elif args.scope == "unreviewed_rejected":
        remaining = candidates[
            candidates["codex_rule_label"].eq("NOT_OK")
            & candidates["current_rule_count"].gt(0)
            & ~candidates["manual_review_required"].fillna(False)
        ].copy()
    else:
        remaining = candidates[
            candidates["codex_rule_label"].eq("OK")
            & candidates["regression_status"].eq("changed_or_missing")
        ].copy()
    expected = set(remaining["rule_id"].astype(int))
    provided = set(decision_frame["rule_id"].astype(int))
    if expected != provided:
        raise ValueError(
            f"adjudication IDs do not match remaining candidates: "
            f"missing={sorted(expected - provided)}, extra={sorted(provided - expected)}"
        )

    summaries = remaining["current_rules_json"].map(_current_rule_summary)
    remaining["current_rule_texts"] = summaries.map(lambda item: item[0])
    remaining["current_normative_sources"] = summaries.map(lambda item: item[1])
    merged = remaining.merge(decision_frame, on="rule_id", how="left")
    columns = [
        "rule_id", "adjudication", "adjudication_basis",
        "manual_review_required", "max_risk_score", "risk_flags",
        "source_sentence", "old_rule_text", "current_rule_texts",
        "current_normative_sources", "codex_issues", "codex_notes",
    ]
    merged = merged[columns].sort_values(["adjudication", "rule_id"])

    output = Path(args.output_xlsx)
    output.parent.mkdir(parents=True, exist_ok=True)
    merged.to_excel(output, index=False)
    summary = {
        "report_role": (
            "provisional expert adjudication of development-set candidates; "
            "not an independent final evaluation"
        ),
        "candidate_count": int(len(merged)),
        "scope": args.scope,
        "adjudication_counts": dict(Counter(merged["adjudication"])),
        "automatically_sent_to_review": int(
            merged["manual_review_required"].fillna(False).sum()
        ),
        "development_xlsx": str(args.development_xlsx),
        "risk_xlsx": str(args.risk_xlsx),
    }
    summary_path = Path(args.summary_json)
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
