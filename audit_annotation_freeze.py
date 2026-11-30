"""Audit frozen annotation samples and baseline outputs without reading text."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from openpyxl import load_workbook

from freeze_annotation_samples import requires_second_review


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def workbook_ids(path: Path) -> list[str]:
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        iterator = workbook["blind_annotation"].iter_rows(values_only=True)
        headers = [str(value) for value in next(iterator)]
        sample_index = headers.index("sample_id")
        return [str(row[sample_index]) for row in iterator]
    finally:
        workbook.close()


def jsonl_ids(path: Path) -> list[str]:
    with path.open("r", encoding="utf-8") as handle:
        return [str(json.loads(line)["sample_id"]) for line in handle if line.strip()]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--annotation-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    manifest_path = args.annotation_dir / "annotation_sample_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    paths = {
        "development": (
            args.annotation_dir / "development_annotation_sample.xlsx",
            args.annotation_dir / "baseline_development.jsonl",
        ),
        "validation": (
            args.annotation_dir / "validation_annotation_sample.xlsx",
            args.annotation_dir / "protected_validation" / "baseline_validation.jsonl",
        ),
        "final_holdout": (
            args.annotation_dir / "protected_final" / "final_annotation_sample.xlsx",
            args.annotation_dir / "protected_final" / "baseline_final.jsonl",
        ),
    }
    checks: dict[str, bool] = {}
    role_counts = {}
    all_ids: list[str] = []
    role_hashes: dict[str, set[str]] = {}
    extractor_hashes: set[str] = set()
    for role, (workbook_path, baseline_path) in paths.items():
        expected = manifest["samples"][role]
        expected_ids = expected["sample_ids"]
        workbook_values = workbook_ids(workbook_path)
        baseline_values = jsonl_ids(baseline_path)
        summary_path = baseline_path.with_suffix(".summary.json")
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        extractor_hashes.add(summary["extractor_sha256"])
        checks[f"{role}_workbook_ids"] = sorted(workbook_values) == sorted(expected_ids)
        checks[f"{role}_baseline_ids"] = sorted(baseline_values) == sorted(expected_ids)
        checks[f"{role}_workbook_hash"] = sha256(workbook_path) == expected["workbook_sha256"] == summary["workbook_sha256"]
        checks[f"{role}_baseline_hash"] = sha256(baseline_path) == summary["case_output_sha256"]
        selected_second = set(expected["second_review_ids"])
        checks[f"{role}_second_review_selection"] = selected_second == {
            sample_id for sample_id in expected_ids if requires_second_review(sample_id)
        }
        checks[f"{role}_unique_ids"] = len(expected_ids) == len(set(expected_ids))
        all_ids.extend(expected_ids)
        role_hashes[role] = set(expected["content_hashes"])
        role_counts[role] = {
            "samples": len(expected_ids),
            "groups": expected["groups"],
            "second_reviews": len(selected_second),
            "baseline_rules": summary["rules"],
        }
    checks["sample_ids_cross_role_unique"] = len(all_ids) == len(set(all_ids))
    checks["content_hashes_cross_role_unique"] = not any(
        role_hashes[left] & role_hashes[right]
        for left, right in (
            ("development", "validation"),
            ("development", "final_holdout"),
            ("validation", "final_holdout"),
        )
    )
    checks["one_extractor_version"] = len(extractor_hashes) == 1
    checks["final_size"] = role_counts["final_holdout"]["samples"] >= 300
    checks["final_group_diversity"] = role_counts["final_holdout"]["groups"] >= 60
    result = {
        "schema_version": 1,
        "split_id": manifest["split_id"],
        "manifest_sha256": sha256(manifest_path),
        "extractor_sha256": next(iter(extractor_hashes)) if len(extractor_hashes) == 1 else None,
        "role_counts": role_counts,
        "checks": checks,
        "passed": all(checks.values()),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
