"""Run the frozen extractor on annotation workbooks without revealing text.

Case-level outputs for validation and final samples stay in protected
directories.  Standard output contains aggregate progress and counts only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from collections import Counter
from pathlib import Path
from typing import Any

from openpyxl import load_workbook


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_inputs(path: Path) -> list[tuple[str, str]]:
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        iterator = workbook["blind_annotation"].iter_rows(values_only=True)
        headers = [str(value) for value in next(iterator)]
        sample_index = headers.index("sample_id")
        text_index = headers.index("source_text")
        return [
            (str(row[sample_index]), str(row[text_index] or ""))
            for row in iterator
        ]
    finally:
        workbook.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workbook", type=Path, required=True)
    parser.add_argument("--role", choices=("development", "validation", "final_holdout"), required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--extractor", type=Path, default=Path("rule_extractor.py"))
    args = parser.parse_args()
    if not args.workbook.is_file() or not args.extractor.is_file():
        raise FileNotFoundError(args.workbook if not args.workbook.is_file() else args.extractor)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    os.environ["RULE_EXTRACTOR_SQLITE_PATH"] = str(
        args.output.parent / "_baseline_sandbox.sqlite"
    )
    import rule_extractor as extractor

    inputs = read_inputs(args.workbook)
    method_counts: Counter[str] = Counter()
    risk_counts: Counter[str] = Counter()
    crosscheck_counts: Counter[str] = Counter()
    units_with_rules = 0
    rule_total = 0
    with args.output.open("w", encoding="utf-8") as handle:
        for index, (sample_id, source_text) in enumerate(inputs, 1):
            rules, genre = extractor.process_row(source_text)
            enriched: list[dict[str, Any]] = []
            for rule in rules:
                deontic = extractor._build_deontic(rule)
                enriched.append({"rule": rule, "deontic": deontic})
                method_counts[str(rule.get("method") or "unknown")] += 1
                risk = deontic.get("quality_risk") or {}
                risk_counts[str(risk.get("risk_level") or "unknown")] += 1
                crosschecks = deontic.get("deontic_crosschecks") or {}
                crosscheck_counts[str(crosschecks.get("status") or "unknown")] += 1
            rule_total += len(enriched)
            units_with_rules += bool(enriched)
            handle.write(json.dumps({
                "sample_id": sample_id,
                "role": args.role,
                "genre": genre,
                "rules": enriched,
            }, ensure_ascii=False) + "\n")
            if index % 25 == 0 or index == len(inputs):
                print(json.dumps({
                    "role": args.role,
                    "processed": index,
                    "total": len(inputs),
                    "rules_so_far": rule_total,
                }), flush=True)

    summary = {
        "schema_version": 1,
        "role": args.role,
        "workbook_sha256": file_hash(args.workbook),
        "extractor_sha256": file_hash(args.extractor),
        "source_units": len(inputs),
        "units_with_rules": units_with_rules,
        "rules": rule_total,
        "method_counts": dict(sorted(method_counts.items())),
        "risk_counts": dict(sorted(risk_counts.items())),
        "crosscheck_counts": dict(sorted(crosscheck_counts.items())),
        "case_output": args.output.name,
        "case_output_sha256": file_hash(args.output),
        "case_text_may_be_present": True,
    }
    summary_path = args.output.with_suffix(".summary.json")
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps({
        "role": args.role,
        "source_units": len(inputs),
        "units_with_rules": units_with_rules,
        "rules": rule_total,
        "summary_sha256": file_hash(summary_path),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
