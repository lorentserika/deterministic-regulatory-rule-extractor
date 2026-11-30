"""Summarize deterministic semantic-comparison failures in a rules database."""

from __future__ import annotations

import argparse
import json
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path


def analyze(db_path: Path, samples_per_group: int, top_groups: int) -> dict:
    con = sqlite3.connect(str(db_path))
    con.row_factory = sqlite3.Row
    try:
        rows = con.execute(
            "SELECT r.id, r.method, r.source_sentence, r.rule_text, "
            "q.signature_comparison_json "
            "FROM rules r JOIN rule_quality_risks q ON q.rule_id=r.id "
            "WHERE q.comparison_status='fail' ORDER BY r.id"
        ).fetchall()
    finally:
        con.close()

    methods = Counter()
    fields = Counter()
    combinations = Counter()
    by_method_field: dict[str, Counter] = defaultdict(Counter)
    examples: dict[tuple[str, ...], list[dict]] = defaultdict(list)
    invalid = 0

    for row in rows:
        try:
            comparison = json.loads(row["signature_comparison_json"] or "{}")
        except json.JSONDecodeError:
            invalid += 1
            continue
        failures = tuple(sorted(map(str, comparison.get("failures") or [])))
        if not failures:
            invalid += 1
            continue
        method = str(row["method"] or "unknown")
        methods[method] += 1
        fields.update(failures)
        combinations[failures] += 1
        by_method_field[method].update(failures)
        if len(examples[failures]) < samples_per_group:
            examples[failures].append({
                "rule_id": row["id"],
                "method": method,
                "source": row["source_sentence"],
                "rule": row["rule_text"],
                "field_details": {
                    field: (comparison.get("fields") or {}).get(field, {})
                    for field in failures
                },
            })

    common = combinations.most_common(top_groups)
    return {
        "database": str(db_path),
        "failed_rules": len(rows),
        "invalid_comparisons": invalid,
        "failures_by_method": dict(methods.most_common()),
        "failure_fields": dict(fields.most_common()),
        "failure_fields_by_method": {
            method: dict(counts.most_common())
            for method, counts in sorted(by_method_field.items())
        },
        "top_failure_combinations": [
            {
                "fields": list(combo),
                "count": count,
                "examples": examples[combo],
            }
            for combo, count in common
        ],
    }


def render_markdown(report: dict) -> str:
    lines = [
        "# Deterministic semantic failure analysis",
        "",
        f"Failed rules: {report['failed_rules']}",
        "",
        "## Failure fields",
        "",
    ]
    lines.extend(
        f"- `{field}`: {count}"
        for field, count in report["failure_fields"].items()
    )
    lines.extend(["", "## Failure methods", ""])
    lines.extend(
        f"- `{method}`: {count}"
        for method, count in report["failures_by_method"].items()
    )
    lines.extend(["", "## Frequent combinations", ""])
    for group in report["top_failure_combinations"]:
        label = ", ".join(group["fields"])
        lines.extend([f"### {label} ({group['count']})", ""])
        for example in group["examples"]:
            lines.extend([
                f"- Rule {example['rule_id']} (`{example['method']}`)",
                f"  Source: {example['source']}",
                f"  Rule: {example['rule']}",
            ])
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("rules.sqlite"))
    parser.add_argument(
        "--output-json", type=Path,
        default=Path("out_verify/semantic_failure_analysis.json"),
    )
    parser.add_argument(
        "--output-md", type=Path,
        default=Path("out_verify/semantic_failure_analysis.md"),
    )
    parser.add_argument("--samples-per-group", type=int, default=3)
    parser.add_argument("--top-groups", type=int, default=20)
    args = parser.parse_args()

    report = analyze(args.db, args.samples_per_group, args.top_groups)
    args.output_json.parent.mkdir(parents=True, exist_ok=True)
    args.output_md.parent.mkdir(parents=True, exist_ok=True)
    args.output_json.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8",
    )
    args.output_md.write_text(render_markdown(report), encoding="utf-8")
    print(json.dumps({
        "failed_rules": report["failed_rules"],
        "failure_fields": report["failure_fields"],
        "output_json": str(args.output_json),
        "output_md": str(args.output_md),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
