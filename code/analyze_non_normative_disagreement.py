"""Explain Qwen/deterministic disagreement about non-normative sources."""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
from collections import Counter
from pathlib import Path

import pandas as pd


DEFAULT_DB = Path("out_verify/rules_pre_full_run_20260829.sqlite")
DEFAULT_QWEN = Path(
    "out_verify/qwen3_8b_full_semantic/ollama_semantic_audit.xlsx"
)
DEFAULT_JSON = Path(
    "out_verify/qwen3_8b_full_semantic/non_normative_disagreement.json"
)
DEFAULT_XLSX = Path(
    "out_verify/qwen3_8b_full_semantic/non_normative_disagreement_samples.xlsx"
)

TRIGGERS = {
    "must": r"\bmust\b",
    "shall": r"\bshall\b",
    "should": r"\bshould\b",
    "may_not": r"\bmay\s+not\b",
    "may": r"\bmay\b",
    "required": r"\b(?:is\s+required|are\s+required|required)\b",
    "prohibited": r"\bprohibited\b",
    "forbidden": r"\bforbidden\b",
    "never": r"\bnever\b",
    "always": r"\balways\b",
    "immediately": r"\bimmediately\b",
    "require": r"\brequires?\b",
    "prohibit": r"\bprohibits?\b",
    "constitutes": r"\bconstitutes\b",
    "means": r"\bmeans\b",
    "defined_as": r"\bdefined\s+as\b",
}

MISSING_TRIGGER_CANDIDATES = {
    "can": r"\bcan(?:not|'t)?\b",
    "could": r"\bcould(?:\s+not|n't)?\b",
    "need": r"\bneeds?|need\s+not\b",
    "ought": r"\bought\s+to\b",
    "permitted": r"\bpermitted\b",
    "allowed": r"\ballowed\b",
    "exempt": r"\bexempt(?:ed|ion)?\b",
    "responsible": r"\bresponsib(?:le|ility)\b",
    "recommend": r"\brecommend(?:ed|s|ation)?\b",
    "ensure": r"\b(?:ensure|ensures)\b",
    "necessary": r"\bnecessary\b",
    "mandatory": r"\bmandatory\b",
}


def _json_list(value: object) -> set[str]:
    if not isinstance(value, str) or not value.strip():
        return set()
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return set()
    return {str(item) for item in parsed} if isinstance(parsed, list) else set()


def _issue_tags(value: object) -> set[str]:
    if not isinstance(value, str):
        return set()
    return {
        item.strip()
        for item in re.split(r"[,;|]", value)
        if item.strip()
    }


def _matching_patterns(text: object, patterns: dict[str, str]) -> list[str]:
    value = str(text or "").casefold()
    return [name for name, pattern in patterns.items() if re.search(pattern, value)]


def _distribution(frame: pd.DataFrame, column: str) -> dict[str, int]:
    return {
        str(key): int(value)
        for key, value in frame[column].fillna("EMPTY").value_counts().items()
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--qwen", type=Path, default=DEFAULT_QWEN)
    parser.add_argument("--output-json", type=Path, default=DEFAULT_JSON)
    parser.add_argument("--output-xlsx", type=Path, default=DEFAULT_XLSX)
    parser.add_argument("--sample-size", type=int, default=100)
    args = parser.parse_args()

    qwen = pd.read_excel(args.qwen)
    with sqlite3.connect(args.db) as connection:
        deterministic = pd.read_sql_query(
            """
            SELECT
                r.id AS rule_id,
                r.source_sentence,
                r.rule_text,
                r.method,
                q.flags_json
            FROM rules AS r
            JOIN rule_quality_risks AS q ON q.rule_id = r.id
            """,
            connection,
        )
    qwen_columns = [
        "rule_id",
        "agent",
        "condition",
        "action",
        "modal_type",
        "judge_verdict",
        "judge_issues",
        "judge_reason",
        "judge_confidence",
    ]
    frame = deterministic.merge(
        qwen[qwen_columns], on="rule_id", how="left", validate="one_to_one"
    )
    frame["qwen_tags"] = frame["judge_issues"].map(_issue_tags)
    frame["det_flags"] = frame["flags_json"].map(_json_list)
    frame["qwen_non_normative"] = frame["qwen_tags"].map(
        lambda tags: "non_normative_source" in tags
    )
    frame["det_non_normative"] = frame["det_flags"].map(
        lambda flags: bool(
            {"normative_trigger_absent", "non_normative_risk"} & flags
        )
    )
    frame["group"] = "neither"
    frame.loc[
        frame["qwen_non_normative"] & frame["det_non_normative"], "group"
    ] = "both"
    frame.loc[
        frame["qwen_non_normative"] & ~frame["det_non_normative"], "group"
    ] = "qwen_only"
    frame.loc[
        ~frame["qwen_non_normative"] & frame["det_non_normative"], "group"
    ] = "deterministic_only"
    frame["lexical_triggers"] = frame["source_sentence"].map(
        lambda text: ",".join(_matching_patterns(text, TRIGGERS))
    )
    frame["missing_trigger_candidates"] = frame["source_sentence"].map(
        lambda text: ",".join(_matching_patterns(text, MISSING_TRIGGER_CANDIDATES))
    )

    groups: dict[str, object] = {}
    for name in ("both", "qwen_only", "deterministic_only", "neither"):
        group = frame[frame["group"].eq(name)]
        lexical = Counter(
            trigger
            for values in group["lexical_triggers"]
            for trigger in values.split(",")
            if trigger
        )
        missing = Counter(
            trigger
            for values in group["missing_trigger_candidates"]
            for trigger in values.split(",")
            if trigger
        )
        groups[name] = {
            "rows": len(group),
            "methods": _distribution(group, "method"),
            "modal_types": _distribution(group, "modal_type"),
            "lexical_triggers": dict(lexical.most_common()),
            "missing_trigger_candidates": dict(missing.most_common()),
        }

    report = {
        "rules": len(frame),
        "groups": groups,
        "definitions": {
            "qwen": "contextual judgment that the source expresses no norm",
            "deterministic": (
                "lexical review flag raised when a fixed trigger regex and "
                "imperative/constitutive exceptions do not identify a norm"
            ),
        },
    }
    args.output_json.parent.mkdir(parents=True, exist_ok=True)
    args.output_json.write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    sample_columns = [
        "group",
        "rule_id",
        "method",
        "modal_type",
        "lexical_triggers",
        "missing_trigger_candidates",
        "source_sentence",
        "rule_text",
        "agent",
        "condition",
        "action",
        "judge_reason",
    ]
    with pd.ExcelWriter(args.output_xlsx, engine="openpyxl") as writer:
        for name in ("both", "qwen_only", "deterministic_only"):
            group = frame[frame["group"].eq(name)]
            sample = group.sample(
                n=min(args.sample_size, len(group)), random_state=20260829
            )
            sample[sample_columns].to_excel(writer, sheet_name=name, index=False)

    print(json.dumps(groups, indent=2, ensure_ascii=False))
    print(f"json={args.output_json}")
    print(f"xlsx={args.output_xlsx}")


if __name__ == "__main__":
    main()
