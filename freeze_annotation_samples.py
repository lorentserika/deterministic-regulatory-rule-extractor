"""Create deterministic blind annotation samples from the frozen split.

The final workbook contains protected text.  This program writes it without
printing or serializing that text into ordinary audit artifacts.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from openpyxl import Workbook

from freeze_evaluation_units import read_master, stable_hash, tokens


VERSION = "precision-v2-annotation-sample-1.0"
SENTENCE_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9])")
URL_MARKER_RE = re.compile(r"\s+(?:START_URL|URL):\s*https?://\S+", re.I)
HEADING_RE = re.compile(r"(?:^|(?<=[.!?])\s+)([^:]{5,120}:)\s+", re.M)


def clean_fragment(text: str) -> str:
    return re.sub(r"\s+", " ", URL_MARKER_RE.sub(" ", text)).strip()


def make_candidates(unit: dict[str, Any], group_id: str, role: str) -> list[dict[str, Any]]:
    text = clean_fragment(unit["text"])
    sentences = []
    cursor = 0
    for part in SENTENCE_RE.split(text):
        part = part.strip()
        if not part:
            continue
        start = text.find(part, cursor)
        if start < 0:
            start = cursor
        end = start + len(part)
        cursor = end
        size = len(tokens(part))
        if 8 <= size <= 160:
            sentences.append((start, end, part))

    candidates: list[dict[str, Any]] = []
    for index, (start, end, sentence) in enumerate(sentences):
        before = text[max(0, start - 500):start].strip()
        after = text[end:end + 500].strip()
        normalized = " ".join(tokens(sentence))
        candidates.append({
            "sample_id": "S-" + stable_hash(f"{unit['unit_id']}:sentence:{index}:{normalized}")[:20],
            "document_unit_id": unit["unit_id"],
            "group_id": group_id,
            "role": role,
            "kind": "sentence",
            "text": sentence,
            "context_before": before,
            "context_after": after,
            "content_hash": stable_hash(normalized),
        })

    # Recover compact heading/list-like blocks from flattened web text.  A
    # short colon-terminated heading plus up to three following sentences is
    # kept intact rather than sampling its body sentence in isolation.
    for index, match in enumerate(HEADING_RE.finditer(text)):
        heading = match.group(1).strip()
        if not 2 <= len(tokens(heading)) <= 18:
            continue
        tail = text[match.end():]
        body_parts = [part.strip() for part in SENTENCE_RE.split(tail)[:3] if part.strip()]
        block = (heading + " " + " ".join(body_parts)).strip()
        size = len(tokens(block))
        if not 12 <= size <= 260:
            continue
        start = match.start(1)
        end = min(len(text), start + len(block))
        normalized = " ".join(tokens(block))
        candidates.append({
            "sample_id": "S-" + stable_hash(f"{unit['unit_id']}:heading_block:{index}:{normalized}")[:20],
            "document_unit_id": unit["unit_id"],
            "group_id": group_id,
            "role": role,
            "kind": "heading_list_block",
            "text": block,
            "context_before": text[max(0, start - 500):start].strip(),
            "context_after": text[end:end + 500].strip(),
            "content_hash": stable_hash(normalized),
        })
    return candidates


def select_candidates(
    candidates: list[dict[str, Any]], count: int, min_groups: int, seed: int,
) -> list[dict[str, Any]]:
    by_group: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for candidate in candidates:
        by_group[candidate["group_id"]].append(candidate)
    for group, values in by_group.items():
        values.sort(key=lambda item: stable_hash(f"{seed}:candidate:{item['sample_id']}"))
    ordered_groups = sorted(by_group, key=lambda group: stable_hash(f"{seed}:group:{group}"))
    if len(ordered_groups) < min_groups:
        raise RuntimeError(f"only {len(ordered_groups)} eligible groups; need {min_groups}")

    selected: list[dict[str, Any]] = []
    selected_ids: set[str] = set()
    # Guarantee group diversity first.
    for group in ordered_groups[:min_groups]:
        item = by_group[group][0]
        selected.append(item)
        selected_ids.add(item["sample_id"])

    # Then favor complete heading/list blocks up to one quarter of the sample.
    block_target = count // 4
    blocks = sorted(
        (item for item in candidates if item["kind"] == "heading_list_block" and item["sample_id"] not in selected_ids),
        key=lambda item: stable_hash(f"{seed}:block:{item['sample_id']}"),
    )
    for item in blocks:
        if len(selected) >= count or sum(value["kind"] == "heading_list_block" for value in selected) >= block_target:
            break
        selected.append(item)
        selected_ids.add(item["sample_id"])

    remainder = sorted(
        (item for item in candidates if item["sample_id"] not in selected_ids),
        key=lambda item: stable_hash(f"{seed}:fill:{item['sample_id']}"),
    )
    for item in remainder:
        if len(selected) >= count:
            break
        selected.append(item)
        selected_ids.add(item["sample_id"])
    if len(selected) != count:
        raise RuntimeError(f"selected {len(selected)} candidates; need {count}")
    return sorted(selected, key=lambda item: item["sample_id"])


def write_workbook(path: Path, sample: list[dict[str, Any]], protected: bool) -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "blind_annotation"
    headers = [
        "sample_id", "document_unit_id", "document_group_id", "source_kind",
        "source_text", "context_before", "context_after", "norm_exists",
        "norm_count", "rules_json", "uncertainty_reason", "reviewer_id",
        "review_round", "second_review_required", "adjudication_status",
    ]
    sheet.append(headers)
    for item in sample:
        sheet.append([
            item["sample_id"], item["document_unit_id"], item["group_id"], item["kind"],
            item["text"], item["context_before"], item["context_after"],
            "", "", "", "", "", "", requires_second_review(item["sample_id"]), "",
        ])
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    widths = {"A": 24, "B": 22, "C": 22, "D": 20, "E": 90, "F": 55, "G": 55}
    for column, width in widths.items():
        sheet.column_dimensions[column].width = width
    sheet.sheet_properties.tabColor = "C00000" if protected else "4472C4"
    meta = workbook.create_sheet("metadata")
    meta.append(["field", "value"])
    meta.append(["sample_version", VERSION])
    meta.append(["role", sample[0]["role"] if sample else ""])
    meta.append(["protected_until_stage", 7 if protected else "not protected"])
    meta.append(["source_text_present", True])
    path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(path)
    # XLSX is a ZIP container and openpyxl otherwise embeds current ZIP entry
    # timestamps.  Normalize them so the frozen workbook is byte-reproducible.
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
                    rb"\g<1>2026-09-22T00:00:00Z\g<2>",
                    payload,
                )
            target.writestr(info, payload)
    temporary.replace(path)


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def requires_second_review(sample_id: str) -> bool:
    return int(stable_hash("second-review:" + sample_id), 16) % 5 == 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--master", type=Path, required=True)
    parser.add_argument("--split-manifest", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=20260922)
    parser.add_argument("--development-count", type=int, default=150)
    parser.add_argument("--validation-count", type=int, default=150)
    parser.add_argument("--final-count", type=int, default=300)
    args = parser.parse_args()

    manifest = json.loads(args.split_manifest.read_text(encoding="utf-8"))
    units, _ = read_master(args.master)
    unit_lookup = {unit["unit_id"]: unit for unit in units}
    assignment: dict[str, tuple[str, str]] = {}
    for group in manifest["groups"]:
        for unit_id in group["unit_ids"]:
            assignment[unit_id] = (group["group_id"], group["role"])
    if set(unit_lookup) != set(assignment):
        raise RuntimeError("master source units do not match frozen split")

    candidates: list[dict[str, Any]] = []
    for unit_id, unit in unit_lookup.items():
        group_id, role = assignment[unit_id]
        candidates.extend(make_candidates(unit, group_id, role))

    # Exact candidate text may not appear in more than one role.  Ambiguous
    # content is excluded from every evaluation sample.
    hash_roles: dict[str, set[str]] = defaultdict(set)
    for item in candidates:
        hash_roles[item["content_hash"]].add(item["role"])
    candidates = [item for item in candidates if len(hash_roles[item["content_hash"]]) == 1]

    role_specs = {
        "development": (args.development_count, 60, False),
        "validation": (args.validation_count, 60, False),
        "final_holdout": (args.final_count, 60, True),
    }
    selected: dict[str, list[dict[str, Any]]] = {}
    for offset, (role, (count, min_groups, _)) in enumerate(role_specs.items()):
        role_candidates = [item for item in candidates if item["role"] == role]
        selected[role] = select_candidates(role_candidates, count, min_groups, args.seed + offset)

    paths = {
        "development": args.output_dir / "development_annotation_sample.xlsx",
        "validation": args.output_dir / "validation_annotation_sample.xlsx",
        "final_holdout": args.output_dir / "protected_final" / "final_annotation_sample.xlsx",
    }
    for role, (_, _, protected) in role_specs.items():
        write_workbook(paths[role], selected[role], protected)

    audit = {
        "schema_version": 1,
        "sample_version": VERSION,
        "seed": args.seed,
        "split_id": manifest["split_id"],
        "candidate_counts": dict(sorted(Counter(item["role"] for item in candidates).items())),
        "samples": {},
    }
    for role, sample in selected.items():
        audit["samples"][role] = {
            "rows": len(sample),
            "groups": len({item["group_id"] for item in sample}),
            "kinds": dict(sorted(Counter(item["kind"] for item in sample).items())),
            "sample_ids": [item["sample_id"] for item in sample],
            "content_hashes": [item["content_hash"] for item in sample],
            "second_review_ids": [
                item["sample_id"] for item in sample
                if requires_second_review(item["sample_id"])
            ],
            "workbook": paths[role].relative_to(args.output_dir).as_posix(),
            "workbook_sha256": file_hash(paths[role]),
            "text_in_audit": False,
        }
    selected_hash_roles: dict[str, set[str]] = defaultdict(set)
    for role, sample in selected.items():
        for item in sample:
            selected_hash_roles[item["content_hash"]].add(role)
    cross_role_hashes = sum(len(role_set) > 1 for role_set in selected_hash_roles.values())
    audit["leakage_checks"] = {"selected_content_hash_cross_role": cross_role_hashes}
    if cross_role_hashes:
        raise RuntimeError("selected annotation content crosses roles")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    audit_path = args.output_dir / "annotation_sample_manifest.json"
    audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "sample_version": VERSION,
        "split_id": manifest["split_id"],
        "samples": {
            role: {key: value for key, value in data.items() if key in {"rows", "groups", "kinds", "workbook_sha256"}}
            for role, data in audit["samples"].items()
        },
        "leakage_checks": audit["leakage_checks"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
