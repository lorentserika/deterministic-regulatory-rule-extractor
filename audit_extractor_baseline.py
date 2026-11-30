"""Create a reproducible, read-only audit of an extractor SQLite baseline."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from openpyxl import load_workbook


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _identity_norm(value: Any) -> str:
    """Normalize layout and case without erasing semantic punctuation."""
    return re.sub(r"\s+", " ", str(value or "")).strip().casefold()


def _match_norm(value: Any) -> str:
    """Looser legacy annotation match; never use this as a unique rule ID."""
    return _identity_norm(value).strip(" .,:;")


def _json(value: Any) -> dict[str, Any]:
    if not isinstance(value, str) or not value.strip():
        return {}
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _read_annotation(path: Path, sheet: str) -> list[dict[str, Any]]:
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        worksheet = workbook[sheet]
        rows = worksheet.iter_rows(values_only=True)
        headers = [str(value) for value in next(rows)]
        return [dict(zip(headers, row)) for row in rows]
    finally:
        workbook.close()


def _annotation_match_summary(
    annotation_rows: list[dict[str, Any]],
    label_column: str,
    source_column: str,
    rule_column: str,
    candidates: dict[tuple[str, str], list[dict[str, Any]]],
) -> dict[str, Any]:
    labels = Counter()
    outcomes = Counter()
    status_sets = Counter()
    for row in annotation_rows:
        label = str(row.get(label_column) or "missing").strip()
        labels[label] += 1
        key = (_match_norm(row.get(source_column)), _match_norm(row.get(rule_column)))
        matches = candidates.get(key, [])
        if not matches:
            outcomes[(label, "not_exact_match")] += 1
            continue
        statuses = tuple(sorted({str(item["acceptance_status"]) for item in matches}))
        status_sets[statuses] += 1
        outcomes[(label, "exact_match")] += 1
        if len(matches) > 1:
            outcomes[(label, "ambiguous_multiple_db_rows")] += 1
        if len(statuses) > 1:
            outcomes[(label, "ambiguous_status")] += 1
        if "accepted" in statuses:
            outcomes[(label, "has_accepted")] += 1
        elif "review" in statuses:
            outcomes[(label, "has_review_no_accepted")] += 1
        else:
            outcomes[(label, "rejected_only")] += 1
        if any(bool(item["formalization_eligible"]) for item in matches):
            outcomes[(label, "has_formalization_eligible")] += 1
    return {
        "rows": len(annotation_rows),
        "labels": dict(sorted(labels.items())),
        "outcomes": [
            {"label": label, "outcome": outcome, "count": count}
            for (label, outcome), count in sorted(outcomes.items())
        ],
        "matched_status_sets": [
            {"statuses": list(statuses), "annotation_rows": count}
            for statuses, count in sorted(status_sets.items())
        ],
        "warning": (
            "Text-only matching is diagnostic. Multiple database rows or "
            "status values require document/candidate-level adjudication."
        ),
    }


def _counter_rows(counter: Counter, names: tuple[str, ...]) -> list[dict[str, Any]]:
    return [
        {**dict(zip(names, key if isinstance(key, tuple) else (key,))), "count": count}
        for key, count in sorted(counter.items(), key=lambda item: str(item[0]))
    ]


def _markdown(report: dict[str, Any]) -> str:
    counts = report["counts"]
    lines = [
        "# Etapi 0A baasaudit",
        "",
        f"Loodud UTC: {report['created_utc']}",
        "",
        "## Põhiarvud",
        "",
        "| Mõõdik | Väärtus |",
        "|---|---:|",
    ]
    for label, key in (
        ("Reeglikandidaadid", "rules"),
        ("Accepted", "accepted"),
        ("Review", "review"),
        ("Rejected", "rejected"),
        ("Formaliseeritavad kirjed", "formalization_eligible_rows"),
        ("Erinevad lähte/reegli paarid", "unique_source_rule_pairs"),
        ("Erinevad accepted paarid", "unique_accepted_source_rule_pairs"),
        ("Erinevad formaliseeritavad paarid", "unique_eligible_source_rule_pairs"),
        ("Täpselt 500 märgi allikad", "source_length_500"),
        ("Otsuse lahknevused", "stored_computed_status_mismatches"),
        ("Formaliseeritav + ristkontroll fail", "eligible_crosscheck_fail"),
    ):
        lines.append(f"| {label} | {counts[key]} |")
    lines.extend([
        "",
        "## Piirang",
        "",
        "See audit kirjeldab olemasolevat väljundit. Tekstipaaride arv ei ole "
        "inimhinnatud korrektsete reeglite arv ning tekstipõhine märgenduste "
        "seostamine ei lahenda mitme sama tekstiga kandidaadi identiteeti.",
        "",
    ])
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--run-manifest", type=Path, required=True)
    parser.add_argument("--human-xlsx", type=Path, required=True)
    parser.add_argument("--development-xlsx", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()

    paths = [
        args.db, args.input, args.run_manifest,
        args.human_xlsx, args.development_xlsx,
    ]
    for path in paths:
        if not path.is_file():
            raise FileNotFoundError(path)

    uri = args.db.resolve().as_uri() + "?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA query_only = ON")
        rows = [dict(row) for row in connection.execute("""
            SELECT r.id, r.row_id, r.rule_index, r.method,
                   r.source_sentence, r.rule_text, r.deontic,
                   q.risk_level, q.acceptance_status,
                   q.formalization_eligible, q.metrics_json,
                   q.signature_comparison_json,
                   x.combined_status AS crosscheck_status
            FROM rules AS r
            LEFT JOIN rule_quality_risks AS q ON q.rule_id = r.id
            LEFT JOIN rule_deontic_crosschecks AS x ON x.rule_id = r.id
            ORDER BY r.id
        """)]
        quick_check = connection.execute("PRAGMA quick_check").fetchone()[0]
        query_only = connection.execute("PRAGMA query_only").fetchone()[0]
    finally:
        connection.close()

    by_pair: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    by_match_pair: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    status_counts = Counter()
    risk_counts = Counter()
    method_status = Counter()
    criterion_status = Counter()
    source_length_status = Counter()
    action_length_bands = Counter()
    status_mismatches = []
    eligible_crosscheck_fail = []
    for row in rows:
        pair = (
            _identity_norm(row["source_sentence"]),
            _identity_norm(row["rule_text"]),
        )
        by_pair[pair].append(row)
        match_pair = (
            _match_norm(row["source_sentence"]),
            _match_norm(row["rule_text"]),
        )
        by_match_pair[match_pair].append(row)
        status = str(row["acceptance_status"] or "missing")
        method = str(row["method"] or "missing")
        status_counts[status] += 1
        risk_counts[str(row["risk_level"] or "missing")] += 1
        method_status[(method, status)] += 1
        if len(str(row["source_sentence"] or "")) == 500:
            source_length_status[status] += 1

        deontic = _json(row["deontic"])
        action = deontic.get("action") or {}
        action_text = action.get("text") if isinstance(action, dict) else action
        length = len(str(action_text or ""))
        if 390 <= length <= 400:
            action_length_bands["390_400"] += 1
        if length == 400:
            action_length_bands["exactly_400"] += 1
        if length > 400:
            action_length_bands["over_400"] += 1

        metrics = _json(row["metrics_json"])
        computed = str(metrics.get("deterministic_acceptance_status") or "missing")
        if computed != status:
            status_mismatches.append({
                "rule_id": row["id"], "stored": status, "computed": computed,
            })
        comparison = _json(row["signature_comparison_json"])
        deterministic = comparison.get("deterministic_acceptance") or {}
        for name, item in (deterministic.get("criteria") or {}).items():
            criterion_status[(method, name, str((item or {}).get("status") or "missing"))] += 1
        if row["formalization_eligible"] and row["crosscheck_status"] == "fail":
            eligible_crosscheck_fail.append({
                "rule_id": row["id"], "method": method,
                "source_sentence": row["source_sentence"],
                "rule_text": row["rule_text"],
            })

    accepted_pairs = {
        pair for pair, candidates in by_pair.items()
        if any(item["acceptance_status"] == "accepted" for item in candidates)
    }
    eligible_pairs = {
        pair for pair, candidates in by_pair.items()
        if any(bool(item["formalization_eligible"]) for item in candidates)
    }
    conflicting_pairs = [
        {
            "source": pair[0], "rule": pair[1],
            "statuses": sorted({str(item["acceptance_status"]) for item in candidates}),
            "rule_ids": [item["id"] for item in candidates],
            "row_ids": sorted({item["row_id"] for item in candidates}),
        }
        for pair, candidates in by_pair.items()
        if len({str(item["acceptance_status"]) for item in candidates}) > 1
    ]

    human = _read_annotation(args.human_xlsx, "semantic_review")
    development = _read_annotation(args.development_xlsx, "Sheet1")
    report = {
        "schema_version": 1,
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "read_only": {"sqlite_uri_mode": "ro", "pragma_query_only": query_only},
        "integrity": {"sqlite_quick_check": quick_check},
        "files": {
            str(path): {"bytes": path.stat().st_size, "sha256": _sha256(path)}
            for path in paths
        },
        "counts": {
            "rules": len(rows),
            "accepted": status_counts["accepted"],
            "review": status_counts["review"],
            "rejected": status_counts["rejected"],
            "formalization_eligible_rows": sum(bool(row["formalization_eligible"]) for row in rows),
            "unique_source_rule_pairs": len(by_pair),
            "unique_accepted_source_rule_pairs": len(accepted_pairs),
            "unique_eligible_source_rule_pairs": len(eligible_pairs),
            "conflicting_status_pairs": len(conflicting_pairs),
            "source_length_500": sum(source_length_status.values()),
            "stored_computed_status_mismatches": len(status_mismatches),
            "eligible_crosscheck_fail": len(eligible_crosscheck_fail),
        },
        "normalization": {
            "identity": "Unicode-preserving casefold + whitespace collapse; punctuation retained",
            "annotation_match": "identity normalization + outer space/dot/comma/colon/semicolon trim",
        },
        "acceptance_status": dict(sorted(status_counts.items())),
        "risk_level": dict(sorted(risk_counts.items())),
        "method_acceptance": _counter_rows(method_status, ("method", "status")),
        "method_criteria": _counter_rows(
            criterion_status, ("method", "criterion", "status")
        ),
        "source_length_500_by_status": dict(sorted(source_length_status.items())),
        "action_length_bands": dict(sorted(action_length_bands.items())),
        "stored_computed_status_mismatches": status_mismatches,
        "eligible_crosscheck_failures": eligible_crosscheck_fail,
        "conflicting_status_pairs": conflicting_pairs,
        "annotations": {
            "human_100": _annotation_match_summary(
                human, "human_semantics_correct", "source_sentence_or_clause",
                "rule_text", by_match_pair,
            ),
            "codex_development_300": _annotation_match_summary(
                development, "codex_rule_label", "source_sentence",
                "old_rule_text", by_match_pair,
            ),
        },
    }

    args.output_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.output_dir / "baseline_metrics.json"
    md_path = args.output_dir / "baseline_metrics.md"
    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    md_path.write_text(_markdown(report), encoding="utf-8")
    print(json.dumps(report["counts"], ensure_ascii=False, indent=2))
    print(f"output={args.output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
