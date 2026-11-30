"""Freeze leakage-aware splits over document fragments, not workbook batches.

The master workbook's ``original`` cells are crawl batches.  A row may contain
several ``TITLE:`` documents, while Excel-sized documents may continue across
later rows.  Treating a row as a document therefore creates one giant
connected component through the sliding ``DOC_ids`` windows.  This script
extracts stable source units first and only then builds document groups.

No source text is written to the split artifacts.  In particular, final
holdout material is represented only by stable IDs, hashes, and counts.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sqlite3
import unicodedata
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlsplit, urlunsplit

from openpyxl import load_workbook


SPLIT_VERSION = "precision-v2-source-units-1.0"
TOKEN_RE = re.compile(r"[a-z0-9]+(?:'[a-z]+)?", re.I)
URL_RE = re.compile(r"(?:^|\s)(?:START_URL|URL):\s*(https?://\S+)", re.I)
SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?;])\s+(?=[A-Z0-9])")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def stable_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def tokens(value: Any) -> tuple[str, ...]:
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return tuple(TOKEN_RE.findall(text))


def canonical_url(value: str) -> str:
    value = value.strip().rstrip(".,);]}")
    parts = urlsplit(value)
    host = (parts.hostname or "").casefold()
    port = f":{parts.port}" if parts.port else ""
    path = re.sub(r"/+", "/", parts.path or "/")
    if path != "/":
        path = path.rstrip("/")
    return urlunsplit((parts.scheme.casefold(), host + port, path, parts.query, ""))


def extract_urls(text: str) -> set[str]:
    return {canonical_url(match.group(1)) for match in URL_RE.finditer(text)}


def clauses(text: str) -> set[tuple[str, ...]]:
    result: set[tuple[str, ...]] = set()
    for part in SENTENCE_SPLIT_RE.split(text):
        value = tokens(part)
        if 18 <= len(value) <= 180:
            result.add(value)
    return result


class DisjointSet:
    def __init__(self, size: int):
        self.parent = list(range(size))
        self.weight = [1] * size

    def find(self, value: int) -> int:
        if self.parent[value] != value:
            self.parent[value] = self.find(self.parent[value])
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


def read_master(path: Path) -> tuple[list[dict[str, Any]], int]:
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        iterator = workbook.active.iter_rows(values_only=True)
        headers = [str(value) for value in next(iterator)]
        original_index = headers.index("original")
        units: list[dict[str, Any]] = []
        row_count = 0
        for row_id, values in enumerate(iterator):
            row_count += 1
            text = str(values[original_index] or "").replace("\\n", "\n")
            lines = [line.strip() for line in text.splitlines() if line.strip()]
            title_lines = [line[6:].strip() for line in lines if line.upper().startswith("TITLE:")]
            fragments = title_lines or [
                line for line in lines
                if not re.match(r"^(?:START_URL|BASE_DOMAIN|URL):\s*", line, re.I)
            ]
            if not fragments:
                continue
            for fragment_index, fragment in enumerate(fragments):
                value_tokens = tokens(fragment)
                if not value_tokens:
                    continue
                unit_index = len(units)
                units.append({
                    "index": unit_index,
                    "unit_id": f"U-{stable_hash(f'{row_id}:{fragment_index}:' + ' '.join(value_tokens))[:16]}",
                    "row_id": row_id,
                    "fragment_index": fragment_index,
                    "kind": "title_document" if title_lines else "continuation",
                    "text": fragment,
                    "tokens": value_tokens,
                    "urls": extract_urls(fragment),
                    "clauses": clauses(fragment),
                    "content_hash": stable_hash(" ".join(value_tokens)),
                })
        return units, row_count
    finally:
        workbook.close()


def read_sheet(path: Path, sheet: str) -> list[dict[str, Any]]:
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        iterator = workbook[sheet].iter_rows(values_only=True)
        headers = [str(value) for value in next(iterator)]
        return [dict(zip(headers, values)) for values in iterator]
    finally:
        workbook.close()


def rule_rows(db_path: Path, rule_ids: Iterable[int]) -> set[int]:
    identifiers = sorted(set(rule_ids))
    uri = db_path.resolve().as_uri() + "?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    try:
        connection.execute("PRAGMA query_only = ON")
        result: set[int] = set()
        for offset in range(0, len(identifiers), 500):
            part = identifiers[offset:offset + 500]
            marks = ",".join("?" for _ in part)
            result.update(int(row[0]) for row in connection.execute(
                f"SELECT row_id FROM rules WHERE id IN ({marks})", part
            ))
        return result
    finally:
        connection.close()


def human_rows(db_path: Path, annotations: list[dict[str, Any]]) -> set[int]:
    wanted = {
        (tokens(row.get("source_sentence_or_clause")), tokens(row.get("rule_text")))
        for row in annotations
    }
    uri = db_path.resolve().as_uri() + "?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    try:
        connection.execute("PRAGMA query_only = ON")
        return {
            int(row_id) for row_id, source, rule in connection.execute(
                "SELECT row_id, source_sentence, rule_text FROM rules"
            ) if (tokens(source), tokens(rule)) in wanted
        }
    finally:
        connection.close()


def connect_key(dsu: DisjointSet, units: list[dict[str, Any]], field: str) -> int:
    first: dict[str, int] = {}
    changed = 0
    for unit in units:
        values = unit[field] if field != "content_hash" else (unit[field],)
        for value in values:
            if value in first:
                changed += dsu.union(unit["index"], first[value])
            else:
                first[value] = unit["index"]
    return changed


def contains(haystack: tuple[str, ...], needle: tuple[str, ...]) -> bool:
    if not needle or len(needle) > len(haystack):
        return False
    first = needle[0]
    width = len(needle)
    return any(
        haystack[index:index + width] == needle
        for index, value in enumerate(haystack[:len(haystack) - width + 1])
        if value == first
    )


def connect_continuations(dsu: DisjointSet, units: list[dict[str, Any]]) -> int:
    """Connect adjacent Excel continuations using distinctive 32-token runs."""
    continuations = [unit for unit in units if unit["kind"] == "continuation"]
    by_row = {unit["row_id"]: unit for unit in continuations}
    changed = 0
    for unit in continuations:
        for other_row in range(max(0, unit["row_id"] - 2), unit["row_id"]):
            other = by_row.get(other_row)
            if not other:
                continue
            left, right = other["tokens"], unit["tokens"]
            probes = [right[:32], left[-32:]]
            if any(len(probe) == 32 and (contains(left, probe) or contains(right, probe)) for probe in probes):
                changed += dsu.union(unit["index"], other["index"])
    return changed


def connect_rare_clauses(
    dsu: DisjointSet, units: list[dict[str, Any]], max_frequency: int,
) -> tuple[dict[str, int], set[int]]:
    owners: dict[tuple[str, ...], set[int]] = defaultdict(set)
    for unit in units:
        for clause in unit["clauses"]:
            owners[clause].add(unit["index"])
    exact_changed = 0
    eligible = 0
    ignored = 0
    common_units: set[int] = set()
    for unit_ids in owners.values():
        if len(unit_ids) < 2:
            continue
        if len(unit_ids) > max_frequency:
            ignored += 1
            common_units.update(unit_ids)
            continue
        eligible += 1
        ordered = sorted(unit_ids)
        for unit_id in ordered[1:]:
            exact_changed += dsu.union(ordered[0], unit_id)

    numeric_owners: dict[tuple[str, ...], set[int]] = defaultdict(set)
    for clause, unit_ids in owners.items():
        normalized = tuple("<num>" if token.isdigit() else token for token in clause)
        numeric_owners[normalized].update(unit_ids)
    numeric_changed = 0
    numeric_groups = 0
    for unit_ids in numeric_owners.values():
        if not 1 < len(unit_ids) <= max_frequency:
            continue
        numeric_groups += 1
        ordered = sorted(unit_ids)
        for unit_id in ordered[1:]:
            numeric_changed += dsu.union(ordered[0], unit_id)

    # Candidate bucketing keeps this quadratic only within small families of
    # clauses that already share distinctive beginnings and endings.
    buckets: dict[tuple[tuple[str, ...], tuple[str, ...]], list[tuple[str, ...]]] = defaultdict(list)
    for clause, unit_ids in owners.items():
        if len(unit_ids) <= max_frequency:
            buckets[(clause[:6], clause[-6:])].append(clause)
    near_pairs = 0
    near_changed = 0
    for variants in buckets.values():
        variants = sorted(set(variants))
        if not 1 < len(variants) <= 12:
            continue
        for offset, left in enumerate(variants):
            for right in variants[offset + 1:]:
                if min(len(left), len(right)) / max(len(left), len(right)) < 0.9:
                    continue
                left_set, right_set = set(left), set(right)
                jaccard = len(left_set & right_set) / max(1, len(left_set | right_set))
                if jaccard < 0.9:
                    continue
                if SequenceMatcher(None, left, right, autojunk=False).ratio() < 0.94:
                    continue
                combined = owners[left] | owners[right]
                if len(combined) > max_frequency:
                    continue
                near_pairs += 1
                ordered = sorted(combined)
                for unit_id in ordered[1:]:
                    near_changed += dsu.union(ordered[0], unit_id)
    return ({
        "rare_clause_unions": exact_changed,
        "rare_repeated_clauses": eligible,
        "numeric_variant_unions": numeric_changed,
        "numeric_repeated_clauses": numeric_groups,
        "near_duplicate_clause_pairs": near_pairs,
        "near_duplicate_unions": near_changed,
        "ignored_common_clauses": ignored,
    }, common_units)


def group_id(unit_ids: Iterable[str]) -> str:
    return "G-" + stable_hash(",".join(sorted(unit_ids)))[:16]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--master", type=Path, required=True)
    parser.add_argument("--development-xlsx", type=Path, required=True)
    parser.add_argument("--development-db", type=Path, required=True)
    parser.add_argument("--human-xlsx", type=Path, required=True)
    parser.add_argument("--human-db", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=20260922)
    parser.add_argument("--max-clause-frequency", type=int, default=4)
    args = parser.parse_args()

    inputs = [args.master, args.development_xlsx, args.development_db, args.human_xlsx, args.human_db]
    for path in inputs:
        if not path.is_file():
            raise FileNotFoundError(path)

    units, row_count = read_master(args.master)
    dsu = DisjointSet(len(units))
    edges = {
        "canonical_url_unions": connect_key(dsu, units, "urls"),
        "exact_content_unions": connect_key(dsu, units, "content_hash"),
        "continuation_overlap_unions": connect_continuations(dsu, units),
    }
    clause_edges, common_clause_units = connect_rare_clauses(
        dsu, units, args.max_clause_frequency,
    )
    edges.update(clause_edges)

    development = read_sheet(args.development_xlsx, "annotation")
    human = read_sheet(args.human_xlsx, "semantic_review")
    sources = {
        tokens(row.get("source_sentence")) for row in development
    } | {
        tokens(row.get("source_sentence_or_clause")) for row in human
    }
    sources = {source for source in sources if len(source) >= 5}
    source_units: set[int] = set()
    matched_sources: set[tuple[str, ...]] = set()
    for unit in units:
        for source in sources:
            if contains(unit["tokens"], source):
                source_units.add(unit["index"])
                matched_sources.add(source)

    known_rows = rule_rows(
        args.development_db, (int(row["rule_id"]) for row in development)
    ) | human_rows(args.human_db, human)
    row_units: dict[int, set[int]] = defaultdict(set)
    for unit in units:
        row_units[unit["row_id"]].add(unit["index"])
    unmatched_sources = sources - matched_sources
    fallback_units = set().union(*(row_units[row] for row in known_rows)) if known_rows else set()
    # A frequent shared clause is usually navigation/footer boilerplate.  It
    # must not glue the entire crawl together, but neither may it leak across
    # evaluation roles.  Conservatively exclude every owner from holdouts.
    seen_units = source_units | fallback_units | common_clause_units

    members: dict[int, list[int]] = defaultdict(list)
    for unit in units:
        members[dsu.find(unit["index"])].append(unit["index"])
    groups = {
        group_id(units[index]["unit_id"] for index in indices): sorted(indices)
        for indices in members.values()
    }
    seen_groups = {
        identifier for identifier, indices in groups.items()
        if set(indices) & seen_units
    }
    untouched = sorted(
        (identifier for identifier in groups if identifier not in seen_groups),
        key=lambda identifier: stable_hash(f"{args.seed}:{identifier}"),
    )
    final_count = max(1, len(untouched) // 3) if untouched else 0
    final_groups = set(untouched[:final_count])
    validation_groups = set(untouched[final_count:])
    roles = {
        identifier: (
            "development" if identifier in seen_groups
            else "final_holdout" if identifier in final_groups
            else "validation"
        ) for identifier in groups
    }
    index_group = {index: identifier for identifier, indices in groups.items() for index in indices}

    url_roles: dict[str, set[str]] = defaultdict(set)
    clause_roles: dict[tuple[str, ...], set[str]] = defaultdict(set)
    clause_frequency: Counter[tuple[str, ...]] = Counter()
    for unit in units:
        role = roles[index_group[unit["index"]]]
        for url in unit["urls"]:
            url_roles[url].add(role)
        for clause in unit["clauses"]:
            clause_roles[clause].add(role)
            clause_frequency[clause] += 1
    leakage = {
        "unit_overlap": 0,
        "url_cross_role": sum(len(value) > 1 for value in url_roles.values()),
        "rare_clause_cross_role": sum(
            len(role_set) > 1 for clause, role_set in clause_roles.items()
            if clause_frequency[clause] <= args.max_clause_frequency
        ),
        "common_clause_cross_role": sum(
            len(role_set) > 1 for clause, role_set in clause_roles.items()
            if clause_frequency[clause] > args.max_clause_frequency
        ),
    }
    if any(leakage.values()):
        raise RuntimeError(f"split leakage detected: {leakage}")

    role_groups = Counter(roles.values())
    role_units = Counter(roles[index_group[unit["index"]]] for unit in units)
    final_ready = role_groups["final_holdout"] >= 60
    group_records = []
    for identifier, indices in sorted(groups.items()):
        group_records.append({
            "group_id": identifier,
            "role": roles[identifier],
            "unit_count": len(indices),
            "unit_ids": sorted(units[index]["unit_id"] for index in indices),
            "row_ids": sorted({units[index]["row_id"] for index in indices}),
            "seen_unit_count": sum(index in seen_units for index in indices),
        })
    manifest = {
        "schema_version": 1,
        "split_version": SPLIT_VERSION,
        "seed": args.seed,
        "parameters": {"max_clause_frequency": args.max_clause_frequency},
        "inputs": {
            str(path): {"bytes": path.stat().st_size, "sha256": sha256_file(path)}
            for path in inputs
        },
        "groups": group_records,
        "protected_final": {
            "group_ids": sorted(final_groups),
            "unit_count": role_units["final_holdout"],
            "texts_included": False,
        },
    }
    split_id = stable_hash(json.dumps(manifest, sort_keys=True, separators=(",", ":")))
    manifest["split_id"] = split_id
    audit = {
        "schema_version": 1,
        "split_version": SPLIT_VERSION,
        "split_id": split_id,
        "master_rows": row_count,
        "source_units": len(units),
        "unit_kinds": dict(sorted(Counter(unit["kind"] for unit in units).items())),
        "edge_counts": edges,
        "prior_evidence": {
            "annotation_rows": len(development) + len(human),
            "distinct_source_clauses": len(sources),
            "matched_source_clauses": len(matched_sources),
            "unmatched_source_clauses": len(unmatched_sources),
            "directly_matched_units": len(source_units),
            "provenance_rows": len(known_rows),
            "fallback_units_from_provenance_rows": len(fallback_units),
            "units_excluded_for_frequent_shared_clauses": len(common_clause_units),
            "all_seen_units": len(seen_units),
        },
        "split": {
            "groups_total": len(groups),
            "groups_by_role": dict(sorted(role_groups.items())),
            "units_by_role": dict(sorted(role_units.items())),
            "required_final_groups": 60,
            "final_holdout_ready": final_ready,
            "external_collection_required": not final_ready,
        },
        "leakage_checks": leakage,
        "limitations": [
            "Workbook rows are crawl batches and are not treated as document identities.",
            "TITLE lines and metadata-free continuation rows are stable source units.",
            "Ambiguous prior provenance is conservatively assigned to development.",
            "Units containing frequent repeated clauses are excluded from both holdouts instead of allowing boilerplate to connect the crawl.",
            "Final-holdout text is intentionally absent from all generated artifacts.",
            "Near-duplicate detection is limited to exact clauses, URLs, exact content, and adjacent continuation overlap.",
        ],
    }

    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "split_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (args.output_dir / "split_audit.json").write_text(
        json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    with (args.output_dir / "unit_assignments.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["unit_id", "group_id", "role", "row_id", "fragment_index", "kind", "content_sha256", "previously_seen"])
        for unit in units:
            identifier = index_group[unit["index"]]
            writer.writerow([
                unit["unit_id"], identifier, roles[identifier], unit["row_id"],
                unit["fragment_index"], unit["kind"], unit["content_hash"],
                int(unit["index"] in seen_units),
            ])
    print(json.dumps({
        "split_id": split_id,
        "source_units": len(units),
        "groups_by_role": dict(sorted(role_groups.items())),
        "units_by_role": dict(sorted(role_units.items())),
        "prior_evidence": audit["prior_evidence"],
        "leakage_checks": leakage,
        "external_collection_required": not final_ready,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
