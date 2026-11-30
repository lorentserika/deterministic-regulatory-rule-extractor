"""Freeze a weighted, stratified sample of baseline accepted candidates."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sqlite3
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from openpyxl import Workbook


VERSION = "precision-v2-accepted-sample-1.0"


def stable_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def requires_second_review(candidate_id: int) -> bool:
    return int(stable_hash(f"precision-second-review:{candidate_id}"), 16) % 5 == 0


def transformation_class(deontic: dict[str, Any]) -> str:
    if deontic.get("rule_type") == "constitutive":
        return "constitutive:" + str(deontic.get("constitutive_relation") or "other")
    if deontic.get("has_exceptions"):
        return "exception"
    operator = deontic.get("condition_operator") or {}
    if not deontic.get("categorical", True):
        return "conditional:" + str(operator.get("marker_type") or "other").casefold()
    return "categorical:" + str(deontic.get("modal_type") or "other").casefold()


def allocate(stratum_sizes: dict[str, int], total: int, minimum: int) -> dict[str, int]:
    if total > sum(stratum_sizes.values()):
        raise ValueError("sample is larger than population")
    allocation = {key: min(size, minimum) for key, size in stratum_sizes.items()}
    remaining = total - sum(allocation.values())
    if remaining < 0:
        # Too many tiny strata for the requested floor: one each, then fill.
        allocation = {key: 1 for key in stratum_sizes}
        remaining = total - len(allocation)
    capacities = {key: stratum_sizes[key] - allocation[key] for key in stratum_sizes}
    while remaining:
        capacity_total = sum(capacities.values())
        if capacity_total <= 0:
            raise RuntimeError("cannot complete allocation")
        ideals = {
            key: remaining * capacity / capacity_total
            for key, capacity in capacities.items() if capacity
        }
        additions = {
            key: min(capacities[key], int(math.floor(value)))
            for key, value in ideals.items()
        }
        assigned = sum(additions.values())
        for key, value in sorted(
            ideals.items(), key=lambda item: (-(item[1] - math.floor(item[1])), item[0])
        ):
            if assigned >= remaining:
                break
            if additions[key] < capacities[key]:
                additions[key] += 1
                assigned += 1
        for key, value in additions.items():
            allocation[key] += value
            capacities[key] -= value
        remaining -= assigned
    return allocation


def normalize_xlsx(path: Path) -> None:
    temporary = path.with_suffix(path.suffix + ".deterministic.tmp")
    with zipfile.ZipFile(path, "r") as source, zipfile.ZipFile(
        temporary, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9
    ) as target:
        for name in sorted(source.namelist()):
            info = zipfile.ZipInfo(name, date_time=(2026, 9, 22, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = source.getinfo(name).external_attr
            payload = source.read(name)
            if name == "docProps/core.xml":
                payload = re.sub(
                    rb"(<dcterms:(?:created|modified)[^>]*>).*?(</dcterms:(?:created|modified)>)",
                    rb"\g<1>2026-09-22T00:00:00Z\g<2>", payload,
                )
            target.writestr(info, payload)
    temporary.replace(path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--count", type=int, default=400)
    parser.add_argument("--minimum-per-stratum", type=int, default=10)
    parser.add_argument("--seed", type=int, default=20260922)
    args = parser.parse_args()
    uri = args.database.resolve().as_uri() + "?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    strata: dict[str, list[dict[str, Any]]] = defaultdict(list)
    try:
        connection.execute("PRAGMA query_only = ON")
        for identifier, row_id, method, source, rule, raw in connection.execute(
            "SELECT id, row_id, method, source_sentence, rule_text, deontic FROM rules"
        ):
            deontic = json.loads(raw)
            risk = deontic.get("quality_risk") or {}
            if risk.get("acceptance_status") != "accepted":
                continue
            transform = transformation_class(deontic)
            stratum = f"{method}|{transform}"
            strata[stratum].append({
                "candidate_id": int(identifier),
                "row_id": int(row_id),
                "method": str(method),
                "transformation_class": transform,
                "source_sentence": str(source or ""),
                "rule_text": str(rule or ""),
            })
    finally:
        connection.close()
    sizes = {key: len(value) for key, value in strata.items()}
    allocation = allocate(sizes, args.count, args.minimum_per_stratum)
    sample = []
    for stratum, population in sorted(strata.items()):
        ordered = sorted(
            population,
            key=lambda item: stable_hash(f"{args.seed}:{stratum}:{item['candidate_id']}"),
        )
        selected = ordered[:allocation[stratum]]
        probability = allocation[stratum] / len(population)
        for item in selected:
            item.update({
                "stratum": stratum,
                "population_n": len(population),
                "sample_n": allocation[stratum],
                "inclusion_probability": probability,
                "sampling_weight": 1.0 / probability,
            })
            sample.append(item)
    sample.sort(key=lambda item: item["candidate_id"])

    args.output_dir.mkdir(parents=True, exist_ok=True)
    workbook_path = args.output_dir / "baseline_accepted_precision_sample.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "blind_precision_review"
    headers = [
        "candidate_id", "row_id", "stratum", "population_n", "sample_n",
        "inclusion_probability", "sampling_weight", "method",
        "transformation_class", "source_sentence", "rule_text", "correct",
        "error_categories", "uncertainty_reason", "reviewer_id", "review_round",
        "second_review_required", "adjudication_status",
    ]
    sheet.append(headers)
    for item in sample:
        sheet.append([
            item["candidate_id"], item["row_id"], item["stratum"],
            item["population_n"], item["sample_n"], item["inclusion_probability"],
            item["sampling_weight"], item["method"], item["transformation_class"],
            item["source_sentence"], item["rule_text"], "", "", "", "", "",
            requires_second_review(item["candidate_id"]), "",
        ])
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for column, width in {"A": 14, "C": 40, "J": 90, "K": 90}.items():
        sheet.column_dimensions[column].width = width
    meta = workbook.create_sheet("metadata")
    meta.append(["field", "value"])
    meta.append(["sample_version", VERSION])
    meta.append(["database_sha256", file_hash(args.database)])
    meta.append(["protected_until_stage", 7])
    workbook.save(workbook_path)
    normalize_xlsx(workbook_path)

    audit = {
        "schema_version": 1,
        "sample_version": VERSION,
        "seed": args.seed,
        "database_sha256": file_hash(args.database),
        "population": sum(sizes.values()),
        "sample": len(sample),
        "strata": {
            key: {
                "population_n": sizes[key],
                "sample_n": allocation[key],
                "inclusion_probability": allocation[key] / sizes[key],
                "sampling_weight": sizes[key] / allocation[key],
            } for key in sorted(sizes)
        },
        "candidate_ids": [item["candidate_id"] for item in sample],
        "second_review_candidate_ids": [
            item["candidate_id"] for item in sample
            if requires_second_review(item["candidate_id"])
        ],
        "workbook": workbook_path.name,
        "workbook_sha256": file_hash(workbook_path),
        "text_in_audit": False,
    }
    audit_path = args.output_dir / "accepted_precision_sample_manifest.json"
    audit_path.write_text(json.dumps(audit, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "population": audit["population"],
        "sample": audit["sample"],
        "strata": len(audit["strata"]),
        "method_sample_counts": dict(sorted(Counter(item["method"] for item in sample).items())),
        "workbook_sha256": audit["workbook_sha256"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
