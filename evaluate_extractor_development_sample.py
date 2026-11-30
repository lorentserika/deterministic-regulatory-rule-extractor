"""Re-run the deterministic extractor on an annotated development sample.

This is a regression diagnostic, not a final accuracy estimate.  It reports
whether a previously accepted candidate is retained and whether a previously
rejected candidate is still emitted with the same structured content.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import pandas as pd

import rule_extractor


def _norm(value) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    text = str(value).lower().strip()
    text = re.sub(r"\s+", " ", text)
    return text.strip(" .,:;")


def _content_units(value) -> tuple[str, ...]:
    return tuple(
        token for token in re.findall(r"[a-z0-9]+", _norm(value))
        if token not in {"and"}
    )


def _same_rejected_candidate(row, rule) -> bool:
    old_components = (
        _norm(row.extracted_agent),
        _norm(row.extracted_condition),
        _norm(row.extracted_action),
        _norm(row.extracted_modal_type),
    )
    new_components = (
        _norm(rule.get("agent")),
        _norm(rule.get("condition")),
        _norm(rule.get("action")),
        _norm(rule.get("modal_type")),
    )
    content_equal = all(
        _content_units(old) == _content_units(new)
        for old, new in zip(old_components, new_components)
    )
    return (_content_units(row.rule_text)
            == _content_units(rule.get("rule_text")) or content_equal)


def _preserves_accepted_candidate(row, rule) -> bool:
    old_action = _content_units(row.extracted_action)
    new_action = _content_units(rule.get("action"))
    if old_action != new_action:
        # A later repair may move an explicit temporal/conditional tail out of
        # ACTION into CONDITION.  That is a lossless structural improvement,
        # not a regression, when all original content is preserved in order.
        new_condition = _content_units(rule.get("condition"))
        old_without_marker = tuple(
            token for token in old_action
            if token not in {
                "if", "when", "whenever", "unless", "provided", "that",
                "before", "after", "once", "upon", "during",
            }
        )
        if not (not _content_units(row.extracted_condition)
                and new_condition
                and old_without_marker == new_action + new_condition):
            return False
    if _norm(row.extracted_modal_type) != _norm(rule.get("modal_type")):
        return False
    old_agent = _content_units(row.extracted_agent)
    new_agent = _content_units(rule.get("agent"))
    if old_agent and not all(token in new_agent for token in old_agent):
        return False
    old_condition = _content_units(row.extracted_condition)
    new_condition = _content_units(rule.get("condition"))
    if old_condition and old_condition != new_condition:
        return False
    return True


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sample-xlsx", required=True)
    parser.add_argument("--annotations-jsonl", required=True)
    parser.add_argument("--output-xlsx", required=True)
    parser.add_argument("--summary-json", required=True)
    args = parser.parse_args()

    frame = pd.read_excel(args.sample_xlsx, sheet_name="annotation")
    labels = {
        int(item["id"]): item
        for line in Path(args.annotations_jsonl).read_text(encoding="utf-8").splitlines()
        if line.strip()
        for item in [json.loads(line)]
    }

    output = []
    for index, row in enumerate(frame.itertuples(), start=1):
        rule_id = int(row.rule_id)
        label = labels[rule_id]
        current_rules, _genre = rule_extractor.process_row(str(row.source_sentence))
        expected_ok = label["rule"] == "OK"
        if expected_ok:
            same = [
                rule for rule in current_rules
                if _preserves_accepted_candidate(row, rule)
            ]
            regression_status = "retained" if same else "changed_or_missing"
        else:
            same = [
                rule for rule in current_rules
                if _same_rejected_candidate(row, rule)
            ]
            if same:
                regression_status = "bad_candidate_still_present"
            elif current_rules:
                regression_status = "bad_candidate_changed"
            else:
                regression_status = "bad_candidate_removed"
        output.append({
            "sample_id": row.sample_id,
            "rule_id": rule_id,
            "codex_rule_label": label["rule"],
            "codex_normative_label": label["normative"],
            "regression_status": regression_status,
            "same_candidate_count": len(same),
            "current_rule_count": len(current_rules),
            "source_suppressed": not current_rules,
            "old_method": row.method,
            "old_rule_text": row.rule_text,
            "source_sentence": row.source_sentence,
            "codex_issues": "; ".join(label.get("issues") or []),
            "codex_notes": label.get("notes") or "",
            "current_rules_json": json.dumps(current_rules, ensure_ascii=False),
        })
        if index % 50 == 0 or index == len(frame):
            print(f"[development-eval] {index}/{len(frame)}")

    result = pd.DataFrame(output)
    counts = result["regression_status"].value_counts().to_dict()
    summary = {
        "sample_size": len(result),
        "sample_role": "diagnostic development set; not a representative holdout",
        "labels": result["codex_rule_label"].value_counts().to_dict(),
        "regression_status": counts,
        "correct_candidate_retention": {
            "retained": counts.get("retained", 0),
            "total": int((result["codex_rule_label"] == "OK").sum()),
        },
        "rejected_candidate_elimination": {
            "changed": counts.get("bad_candidate_changed", 0),
            "removed": counts.get("bad_candidate_removed", 0),
            "changed_or_removed": (
                counts.get("bad_candidate_changed", 0)
                + counts.get("bad_candidate_removed", 0)
            ),
            "total": int((result["codex_rule_label"] == "NOT_OK").sum()),
            "caution": (
                "A changed candidate requires fresh semantic adjudication; "
                "removal alone does not prove that the source is now handled correctly."
            ),
        },
    }

    output_path = Path(args.output_xlsx)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    result.to_excel(output_path, index=False)
    summary_path = Path(args.summary_json)
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
