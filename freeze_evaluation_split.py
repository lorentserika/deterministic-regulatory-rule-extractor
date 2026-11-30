"""Freeze leakage-aware development, validation, and final-holdout groups.

Rows are connected by shared source document IDs, canonical URLs, and rare
long clauses.  Previously inspected examples and every row containing their
exact source clause are assigned to development.  Remaining connected groups
are split deterministically without exposing their text in the output.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import sqlite3
import unicodedata
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlsplit, urlunsplit

from openpyxl import load_workbook


SPLIT_VERSION = "precision-v2-split-1.0"
META_PREFIX_RE = re.compile(r"^(?:START_URL|BASE_DOMAIN|URL):\s*", re.I)
URL_LINE_RE = re.compile(r"(?:^|\s)(?:START_URL|URL):\s*(https?://\S+)", re.I)
TOKEN_RE = re.compile(r"[a-z0-9]+(?:'[a-z]+)?", re.I)
SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?;])\s+(?=[A-Z0-9])")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _stable_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _tokens(value: Any) -> tuple[str, ...]:
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return tuple(TOKEN_RE.findall(text))


def _canonical_url(value: str) -> str:
    value = value.strip().rstrip(".,);]}")
    parts = urlsplit(value)
    host = (parts.hostname or "").casefold()
    port = f":{parts.port}" if parts.port else ""
    path = re.sub(r"/+", "/", parts.path or "/")
    if path != "/":
        path = path.rstrip("/")
    return urlunsplit((parts.scheme.casefold(), host + port, path, parts.query, ""))


def _extract_urls(original: str) -> set[str]:
    text = original.replace("\\n", "\n")
    return {
        _canonical_url(match.group(1))
        for match in URL_LINE_RE.finditer(text)
        if match.group(1)
    }


def _extract_clauses(original: str) -> set[tuple[str, ...]]:
    text = original.replace("\\n", "\n")
    clauses: set[tuple[str, ...]] = set()
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if META_PREFIX_RE.match(line) and not line.upper().startswith("TITLE:"):
            continue
        if line.upper().startswith("TITLE:"):
            line = line[6:].strip()
        for part in SENTENCE_SPLIT_RE.split(line):
            tokens = _tokens(part)
            if 12 <= len(tokens) <= 180:
                clauses.add(tokens)
    return clauses


class DisjointSet:
    def __init__(self, size: int):
        self.parent = list(range(size))
        self.weight = [1] * size

    def find(self, value: int) -> int:
        parent = self.parent[value]
        if parent != value:
            self.parent[value] = self.find(parent)
        return self.parent[value]

    def union(self, left: int, right: int) -> bool:
        left, right = self.find(left), self.find(right)
        if left == right:
            return False
        if self.weight[left] < self.weight[right]:
            left, right = right, left
        self.parent[right] = left
        self.weight[left] += self.weight[right]
        return True


def _read_master(path: Path) -> list[dict[str, Any]]:
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        worksheet = workbook.active
        rows = worksheet.iter_rows(values_only=True)
        headers = [str(value) for value in next(rows)]
        required = {"original", "DOC_ids"}
        if not required.issubset(headers):
            raise ValueError(f"master workbook lacks {sorted(required - set(headers))}")
        output = []
        for row_id, values in enumerate(rows):
            row = dict(zip(headers, values))
            original = str(row.get("original") or "")
            output.append({
                "row_id": row_id,
                "original": original,
                "original_tokens": _tokens(original.replace("\\n", "\n")),
                "doc_ids": set(str(row.get("DOC_ids") or "").split()),
                "urls": _extract_urls(original),
                "clauses": _extract_clauses(original),
            })
        return output
    finally:
        workbook.close()


def _read_sheet(path: Path, sheet: str) -> list[dict[str, Any]]:
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        rows = workbook[sheet].iter_rows(values_only=True)
        headers = [str(value) for value in next(rows)]
        return [dict(zip(headers, values)) for values in rows]
    finally:
        workbook.close()


def _rule_rows_by_id(db_path: Path, rule_ids: list[int]) -> dict[int, int]:
    if not rule_ids:
        return {}
    uri = db_path.resolve().as_uri() + "?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    try:
        connection.execute("PRAGMA query_only = ON")
        result: dict[int, int] = {}
        for offset in range(0, len(rule_ids), 500):
            part = rule_ids[offset:offset + 500]
            marks = ",".join("?" for _ in part)
            result.update({
                int(rule_id): int(row_id)
                for rule_id, row_id in connection.execute(
                    f"SELECT id, row_id FROM rules WHERE id IN ({marks})", part
                )
            })
        return result
    finally:
        connection.close()


def _human_rows(
    db_path: Path, annotations: list[dict[str, Any]],
) -> tuple[set[int], dict[str, int]]:
    keys = {
        (_tokens(row.get("source_sentence_or_clause")), _tokens(row.get("rule_text")))
        for row in annotations
    }
    uri = db_path.resolve().as_uri() + "?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    matched: dict[tuple[tuple[str, ...], tuple[str, ...]], set[int]] = defaultdict(set)
    try:
        connection.execute("PRAGMA query_only = ON")
        for row_id, source, rule in connection.execute(
            "SELECT row_id, source_sentence, rule_text FROM rules"
        ):
            key = (_tokens(source), _tokens(rule))
            if key in keys:
                matched[key].add(int(row_id))
    finally:
        connection.close()
    return (
        set().union(*matched.values()) if matched else set(),
        {
            "annotation_rows": len(annotations),
            "matched_annotation_keys": len(matched),
            "unmatched_annotation_keys": len(keys - set(matched)),
            "ambiguous_annotation_keys": sum(len(rows) > 1 for rows in matched.values()),
        },
    )


def _connect_by_key(
    dsu: DisjointSet, rows: list[dict[str, Any]], field: str,
) -> int:
    first: dict[str, int] = {}
    unions = 0
    for row in rows:
        row_id = row["row_id"]
        for value in row[field]:
            if value in first:
                unions += dsu.union(row_id, first[value])
            else:
                first[value] = row_id
    return unions


def _connect_clauses(
    dsu: DisjointSet, rows: list[dict[str, Any]], max_rows: int,
) -> tuple[dict[str, int], list[dict[str, Any]]]:
    clause_rows: dict[tuple[str, ...], set[int]] = defaultdict(set)
    for row in rows:
        for clause in row["clauses"]:
            clause_rows[clause].add(row["row_id"])

    exact_unions = 0
    ignored_common = []
    for clause, row_ids in clause_rows.items():
        if len(row_ids) > max_rows:
            ignored_common.append({
                "fingerprint": _stable_hash(" ".join(clause)),
                "rows": len(row_ids),
                "tokens": len(clause),
            })
            continue
        ordered = sorted(row_ids)
        for row_id in ordered[1:]:
            exact_unions += dsu.union(ordered[0], row_id)

    numeric_rows: dict[tuple[str, ...], set[int]] = defaultdict(set)
    for clause, row_ids in clause_rows.items():
        numeric = tuple("<num>" if token.isdigit() else token for token in clause)
        numeric_rows[numeric].update(row_ids)
    numeric_unions = 0
    for row_ids in numeric_rows.values():
        if not 1 < len(row_ids) <= max_rows:
            continue
        ordered = sorted(row_ids)
        for row_id in ordered[1:]:
            numeric_unions += dsu.union(ordered[0], row_id)

    buckets: dict[tuple[tuple[str, ...], tuple[str, ...]], list[tuple[str, ...]]] = defaultdict(list)
    for clause, row_ids in clause_rows.items():
        if len(row_ids) <= max_rows:
            buckets[(clause[:6], clause[-6:])].append(clause)
    near_unions = 0
    near_audit = []
    for variants in buckets.values():
        variants = sorted(set(variants))
        if not 1 < len(variants) <= 12:
            continue
        for index, left in enumerate(variants):
            left_set = set(left)
            for right in variants[index + 1:]:
                length_ratio = min(len(left), len(right)) / max(len(left), len(right))
                if length_ratio < 0.9:
                    continue
                jaccard = len(left_set & set(right)) / max(1, len(left_set | set(right)))
                sequence = SequenceMatcher(None, left, right, autojunk=False).ratio()
                if jaccard < 0.9 or sequence < 0.94:
                    continue
                left_rows, right_rows = clause_rows[left], clause_rows[right]
                if len(left_rows | right_rows) > max_rows:
                    continue
                changed = False
                for left_row in left_rows:
                    for right_row in right_rows:
                        changed = dsu.union(left_row, right_row) or changed
                near_unions += int(changed)
                near_audit.append({
                    "left_fingerprint": _stable_hash(" ".join(left)),
                    "right_fingerprint": _stable_hash(" ".join(right)),
                    "left_rows": sorted(left_rows),
                    "right_rows": sorted(right_rows),
                    "jaccard": round(jaccard, 6),
                    "sequence_ratio": round(sequence, 6),
                    "merged": changed,
                })
    return ({
        "unique_clauses": len(clause_rows),
        "exact_unions": exact_unions,
        "numeric_variant_unions": numeric_unions,
        "near_duplicate_unions": near_unions,
        "ignored_common_clauses": len(ignored_common),
    }, sorted(ignored_common, key=lambda item: item["fingerprint"]) + near_audit)


def _propagate_seen_sources(
    rows: list[dict[str, Any]], sample_sources: set[tuple[str, ...]],
) -> set[int]:
    useful = {source for source in sample_sources if len(source) >= 5}
    result = set()
    for row in rows:
        padded = " " + " ".join(row["original_tokens"]) + " "
        if any(" " + " ".join(source) + " " in padded for source in useful):
            result.add(row["row_id"])
    return result


def _group_id(row_ids: Iterable[int]) -> str:
    payload = ",".join(map(str, sorted(row_ids)))
    return "G-" + _stable_hash(payload)[:16]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--master", type=Path, required=True)
    parser.add_argument("--current-db", type=Path, required=True)
    parser.add_argument("--development-xlsx", type=Path, required=True)
    parser.add_argument("--development-db", type=Path, required=True)
    parser.add_argument("--human-xlsx", type=Path, required=True)
    parser.add_argument("--human-db", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=20260922)
    parser.add_argument("--max-clause-frequency", type=int, default=10)
    args = parser.parse_args()

    inputs = [
        args.master, args.current_db, args.development_xlsx,
        args.development_db, args.human_xlsx, args.human_db,
    ]
    for path in inputs:
        if not path.is_file():
            raise FileNotFoundError(path)

    rows = _read_master(args.master)
    dsu = DisjointSet(len(rows))
    edge_counts = {
        "shared_doc_id_unions": _connect_by_key(dsu, rows, "doc_ids"),
        "shared_url_unions": _connect_by_key(dsu, rows, "urls"),
    }
    clause_counts, clause_audit = _connect_clauses(
        dsu, rows, args.max_clause_frequency,
    )
    edge_counts.update(clause_counts)

    development_annotations = _read_sheet(args.development_xlsx, "annotation")
    development_rule_ids = [int(row["rule_id"]) for row in development_annotations]
    development_map = _rule_rows_by_id(args.development_db, development_rule_ids)
    missing_development_ids = sorted(set(development_rule_ids) - set(development_map))
    if missing_development_ids:
        raise RuntimeError(
            f"development rule IDs missing from source database: {missing_development_ids[:10]}"
        )
    development_rows = set(development_map.values())

    human_annotations = _read_sheet(args.human_xlsx, "semantic_review")
    human_rows, human_mapping = _human_rows(args.human_db, human_annotations)
    sample_sources = {
        _tokens(row.get("source_sentence")) for row in development_annotations
    } | {
        _tokens(row.get("source_sentence_or_clause")) for row in human_annotations
    }
    propagated_rows = _propagate_seen_sources(rows, sample_sources)
    seen_rows = development_rows | human_rows | propagated_rows

    groups_by_root: dict[int, list[int]] = defaultdict(list)
    for row in rows:
        groups_by_root[dsu.find(row["row_id"])].append(row["row_id"])
    groups = {
        _group_id(row_ids): sorted(row_ids)
        for row_ids in groups_by_root.values()
    }
    seen_groups = {
        group_id for group_id, row_ids in groups.items()
        if set(row_ids) & seen_rows
    }
    untouched = sorted(
        (group_id for group_id in groups if group_id not in seen_groups),
        key=lambda group_id: _stable_hash(f"{args.seed}:{group_id}"),
    )
    validation_count = max(1, len(untouched) // 3) if len(untouched) >= 2 else 0
    validation_groups = set(untouched[:validation_count])
    final_groups = set(untouched[validation_count:])
    roles = {}
    for group_id in groups:
        roles[group_id] = (
            "development" if group_id in seen_groups
            else "validation" if group_id in validation_groups
            else "final_holdout"
        )

    row_to_group = {
        row_id: group_id for group_id, row_ids in groups.items() for row_id in row_ids
    }
    role_rows: dict[str, list[int]] = defaultdict(list)
    for row_id, group_id in sorted(row_to_group.items()):
        role_rows[roles[group_id]].append(row_id)

    doc_roles: dict[str, set[str]] = defaultdict(set)
    url_roles: dict[str, set[str]] = defaultdict(set)
    clause_roles: dict[tuple[str, ...], set[str]] = defaultdict(set)
    clause_row_counts: Counter[tuple[str, ...]] = Counter()
    for row in rows:
        role = roles[row_to_group[row["row_id"]]]
        for value in row["doc_ids"]:
            doc_roles[value].add(role)
        for value in row["urls"]:
            url_roles[value].add(role)
        for value in row["clauses"]:
            clause_roles[value].add(role)
            clause_row_counts[value] += 1
    rare_clause_overlap = sum(
        len(role_set) > 1
        for clause, role_set in clause_roles.items()
        if clause_row_counts[clause] <= args.max_clause_frequency
    )

    group_rows = []
    for group_id, row_ids in sorted(groups.items()):
        group_rows.append({
            "group_id": group_id,
            "role": roles[group_id],
            "row_count": len(row_ids),
            "seen_row_count": sum(row_id in seen_rows for row_id in row_ids),
            "row_ids": row_ids,
        })
    final_ready = len(final_groups) >= 60
    audit = {
        "schema_version": 1,
        "split_version": SPLIT_VERSION,
        "seed": args.seed,
        "rows": len(rows),
        "edge_counts": edge_counts,
        "mapping": {
            "development_annotation_rows": len(development_annotations),
            "development_distinct_rows": len(development_rows),
            "human": human_mapping,
            "human_distinct_rows": len(human_rows),
            "source_propagated_rows": len(propagated_rows),
            "all_seen_rows": len(seen_rows),
        },
        "split": {
            "groups_total": len(groups),
            "groups_by_role": dict(sorted(Counter(roles.values()).items())),
            "rows_by_role": {key: len(value) for key, value in sorted(role_rows.items())},
            "final_holdout_ready": final_ready,
            "required_final_groups": 60,
            "external_collection_required": not final_ready,
        },
        "leakage_checks": {
            "row_overlap": sum(
                bool(set(role_rows[left]) & set(role_rows[right]))
                for left, right in (
                    ("development", "validation"),
                    ("development", "final_holdout"),
                    ("validation", "final_holdout"),
                )
            ),
            "doc_id_cross_role": sum(len(value) > 1 for value in doc_roles.values()),
            "url_cross_role": sum(len(value) > 1 for value in url_roles.values()),
            "rare_clause_cross_role": rare_clause_overlap,
        },
        "limitations": [
            "The 300-row Codex set and 100-row human set are development data.",
            "Only previously unseen connected groups are eligible for validation/final roles.",
            "The internal final holdout has fewer than 60 independent groups; collect new external documents before final claims.",
            "Frequent long clauses are treated as probable boilerplate and audited but do not connect groups.",
            "Final-holdout text is intentionally omitted from split artifacts.",
        ],
    }
    if any(audit["leakage_checks"].values()):
        raise RuntimeError(f"split leakage detected: {audit['leakage_checks']}")

    manifest = {
        "schema_version": 1,
        "split_version": SPLIT_VERSION,
        "seed": args.seed,
        "parameters": {"max_clause_frequency": args.max_clause_frequency},
        "inputs": {
            str(path): {"bytes": path.stat().st_size, "sha256": _sha256(path)}
            for path in inputs
        },
        "groups": group_rows,
        "roles": {key: value for key, value in sorted(role_rows.items())},
        "protected_final": {
            "group_ids": sorted(final_groups),
            "row_count": len(role_rows.get("final_holdout", [])),
            "texts_included": False,
        },
    }
    split_id = _stable_hash(json.dumps(manifest, sort_keys=True, separators=(",", ":")))
    manifest["split_id"] = split_id

    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "split_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (args.output_dir / "split_audit.json").write_text(
        json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (args.output_dir / "clause_link_audit.json").write_text(
        json.dumps(clause_audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    with (args.output_dir / "row_assignments.csv").open(
        "w", newline="", encoding="utf-8"
    ) as handle:
        writer = csv.writer(handle)
        writer.writerow(["row_id", "group_id", "role", "previously_seen"])
        for row_id in range(len(rows)):
            group_id = row_to_group[row_id]
            writer.writerow([
                row_id, group_id, roles[group_id], int(row_id in seen_rows),
            ])

    print(json.dumps({
        "split_id": split_id,
        "groups_by_role": audit["split"]["groups_by_role"],
        "rows_by_role": audit["split"]["rows_by_role"],
        "leakage_checks": audit["leakage_checks"],
        "external_collection_required": not final_ready,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
