"""Build a frozen, blinded semantic holdout sample for manual annotation."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sqlite3
from collections import Counter
from pathlib import Path
from typing import Any

import pandas as pd
from openpyxl import load_workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation


SAMPLE_VERSION = "semantic-holdout-1.0"
DEFAULT_SEED = 20260831


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _json_dict(value: Any) -> dict:
    if isinstance(value, dict):
        return value
    try:
        result = json.loads(value or "{}")
    except (TypeError, ValueError, json.JSONDecodeError):
        return {}
    return result if isinstance(result, dict) else {}


def _component_text(deontic: dict, name: str) -> str:
    value = deontic.get(name)
    if isinstance(value, dict):
        return str(value.get("text") or "")
    return str(value or "")


def _proportional_sample(
    frame: pd.DataFrame, size: int, seed: int,
) -> pd.DataFrame:
    if len(frame) < size:
        raise ValueError(f"stratum has {len(frame)} rows, requested {size}")
    counts = frame.groupby("method", dropna=False).size().sort_index()
    exact = counts * size / len(frame)
    allocation = {method: int(value) for method, value in exact.items()}
    if size >= len(counts):
        for method, count in counts.items():
            if count and allocation[method] == 0:
                allocation[method] = 1
    while sum(allocation.values()) > size:
        choices = [
            method for method, value in allocation.items() if value > 1
        ]
        method = min(choices, key=lambda item: exact[item] - allocation[item])
        allocation[method] -= 1
    while sum(allocation.values()) < size:
        choices = [
            method for method, count in counts.items()
            if allocation[method] < count
        ]
        method = max(choices, key=lambda item: exact[item] - allocation[item])
        allocation[method] += 1

    parts = []
    for offset, (method, group) in enumerate(frame.groupby("method", dropna=False)):
        take = allocation.get(method, 0)
        if take:
            parts.append(group.sample(n=take, random_state=seed + offset))
    result = pd.concat(parts, ignore_index=True)
    return result.sample(frac=1, random_state=seed + 10_000).reset_index(drop=True)


def _load_rule_details(db_path: Path, rule_ids: list[int]) -> dict[int, dict]:
    placeholders = ",".join("?" for _ in rule_ids)
    query = (
        "SELECT id, source_sentence, method, rule_text, deontic "
        f"FROM rules WHERE id IN ({placeholders})"
    )
    with sqlite3.connect(db_path) as con:
        rows = con.execute(query, rule_ids).fetchall()
    details = {}
    for rule_id, source, method, rule_text, raw in rows:
        deontic = _json_dict(raw)
        details[int(rule_id)] = {
            "source_sentence": str(source or ""),
            "method": str(method or ""),
            "rule_text": str(rule_text or ""),
            "agent": _component_text(deontic, "agent"),
            "condition": _component_text(deontic, "condition"),
            "action": _component_text(deontic, "action"),
            "else_action": _component_text(deontic, "else_action"),
            "modal_type": str(deontic.get("modal_type") or ""),
            "categorical": deontic.get("categorical"),
        }
    return details


def _fingerprint(row: dict) -> str:
    payload = "\x1f".join(
        str(row.get(name) or "")
        for name in ("source_sentence", "rule_text", "method", "agent",
                     "condition", "action", "modal_type")
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _style_workbook(path: Path) -> None:
    workbook = load_workbook(path)
    sheet = workbook["annotation"]
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    header_fill = PatternFill("solid", fgColor="1F4E78")
    input_fill = PatternFill("solid", fgColor="FFF2CC")
    for cell in sheet[1]:
        cell.font = Font(color="FFFFFF", bold=True)
        cell.fill = header_fill
        cell.alignment = Alignment(wrap_text=True, vertical="top")
    widths = {
        "A": 13, "B": 10, "C": 24, "D": 65, "E": 65,
        "F": 28, "G": 42, "H": 52, "I": 42, "J": 20,
        "K": 12, "L": 18, "M": 22, "N": 22, "O": 22,
        "P": 22, "Q": 22, "R": 35, "S": 45, "T": 18,
    }
    for column, width in widths.items():
        sheet.column_dimensions[column].width = width
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
        for cell in row[11:20]:
            cell.fill = input_fill

    validations = {
        "L": '"YES,NO,UNCERTAIN"',
        "M": '"OK,NOT_OK,UNCERTAIN"',
        "N": '"OK,TOO_NARROW,TOO_WIDE,MISSING,NA,UNCERTAIN"',
        "O": '"OK,TOO_NARROW,TOO_WIDE,MISSING,NA,UNCERTAIN"',
        "P": '"OK,TOO_NARROW,TOO_WIDE,MISSING,NA,UNCERTAIN"',
        "Q": '"OK,NOT_OK,UNCERTAIN"',
    }
    for column, formula in validations.items():
        validation = DataValidation(type="list", formula1=formula, allow_blank=True)
        sheet.add_data_validation(validation)
        validation.add(f"{column}2:{column}{sheet.max_row}")
    red_fill = PatternFill("solid", fgColor="F4CCCC")
    sheet.conditional_formatting.add(
        f"M2:M{sheet.max_row}",
        FormulaRule(formula=["M2=\"NOT_OK\""], fill=red_fill),
    )

    instructions = workbook["instructions"]
    instructions.column_dimensions["A"].width = 28
    instructions.column_dimensions["B"].width = 110
    for cell in instructions[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = header_fill
    for row in instructions.iter_rows():
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    workbook["_selection_reference"].sheet_state = "hidden"
    workbook.save(path)


def build_sample(
    db_path: Path, matched_path: Path, output_dir: Path, seed: int,
) -> tuple[Path, Path]:
    matched = pd.read_excel(matched_path)
    matched["rule_id"] = matched["rule_id"].astype(int)
    all_details = _load_rule_details(db_path, matched["rule_id"].tolist())
    matched = matched[matched["rule_id"].isin(all_details)].copy()
    matched["_sampling_fingerprint"] = matched["rule_id"].map(
        lambda rule_id: _fingerprint(all_details[int(rule_id)])
    )
    matched = (
        matched.sort_values("rule_id")
        .drop_duplicates("_sampling_fingerprint", keep="first")
        .reset_index(drop=True)
    )
    strata = [
        ("false_negative_candidate", 150,
         (matched["external_label"] == "not_ok") &
         (matched["risk_level"] != "high")),
        ("false_positive_candidate", 100,
         (matched["external_label"] == "ok") &
         (matched["risk_level"] == "high")),
        ("judge_disagreement", 50,
         matched["external_label"] == "disagreement"),
    ]
    selected_parts = []
    for offset, (name, size, mask) in enumerate(strata):
        part = _proportional_sample(
            matched.loc[mask].copy(), size, seed + offset * 1000,
        )
        part["selection_stratum"] = name
        selected_parts.append(part)
    selected = pd.concat(selected_parts, ignore_index=True)
    selected = selected.sample(frac=1, random_state=seed + 50_000).reset_index(drop=True)
    details = {
        int(rule_id): all_details[int(rule_id)]
        for rule_id in selected["rule_id"]
    }
    if len(details) != len(selected):
        raise RuntimeError("not all selected rule IDs exist in the database")

    annotation_rows = []
    reference_rows = []
    for index, row in selected.iterrows():
        detail = details[int(row.rule_id)]
        sample_id = f"SH1-{index + 1:03d}"
        annotation_rows.append({
            "sample_id": sample_id,
            "rule_id": int(row.rule_id),
            "method": detail["method"],
            "source_sentence": detail["source_sentence"],
            "rule_text": detail["rule_text"],
            "extracted_agent": detail["agent"],
            "extracted_condition": detail["condition"],
            "extracted_action": detail["action"],
            "extracted_else_action": detail["else_action"],
            "extracted_modal_type": detail["modal_type"],
            "categorical": detail["categorical"],
            "human_normative": "",
            "human_rule_semantics": "",
            "human_agent_span": "",
            "human_condition_span": "",
            "human_action_span": "",
            "human_modal_type": "",
            "issue_tags": "",
            "notes": "",
            "annotator": "",
        })
        reference_rows.append({
            "sample_id": sample_id,
            "rule_id": int(row.rule_id),
            "selection_stratum": row.selection_stratum,
            "external_label": row.external_label,
            "risk_level": row.risk_level,
            "comparison_status": row.comparison_status,
            "det_flags": row.det_flags,
            "judge_families": row.judge_families,
            "judge_issues": row.judge_issues,
            "judge_component_issues": row.judge_component_issues,
            "rule_fingerprint_sha256": _fingerprint(detail),
        })

    instructions = pd.DataFrame([
        ("Purpose", "Frozen independent holdout. Do not use these annotations to tune rules before the final evaluation."),
        ("human_normative", "YES if the source expresses a norm or instruction; NO if it is descriptive or navigational; otherwise UNCERTAIN."),
        ("human_rule_semantics", "OK only when the rendered rule preserves the source's condition, regulated action, participants, polarity and deontic force."),
        ("span fields", "Judge the extracted component against the source: OK, TOO_NARROW, TOO_WIDE, MISSING, NA or UNCERTAIN."),
        ("human_modal_type", "OK when extracted_modal_type matches the source; otherwise NOT_OK or UNCERTAIN."),
        ("issue_tags", "Use short comma-separated tags, for example non_normative, condition_missing, action_truncated, agent_wrong, modal_wrong."),
        ("Blinding", "Prior model labels and deterministic selection evidence are stored in a hidden reference sheet. Do not unhide it before annotation is complete."),
    ], columns=["Field", "Instruction"])

    output_dir.mkdir(parents=True, exist_ok=True)
    workbook_path = output_dir / "semantic_holdout_300.xlsx"
    with pd.ExcelWriter(workbook_path, engine="openpyxl") as writer:
        pd.DataFrame(annotation_rows).to_excel(
            writer, sheet_name="annotation", index=False,
        )
        instructions.to_excel(writer, sheet_name="instructions", index=False)
        pd.DataFrame(reference_rows).to_excel(
            writer, sheet_name="_selection_reference", index=False,
        )
    _style_workbook(workbook_path)

    manifest = {
        "sample_version": SAMPLE_VERSION,
        "seed": seed,
        "rows": len(annotation_rows),
        "selection_counts": dict(Counter(selected["selection_stratum"])),
        "method_counts": dict(Counter(row["method"] for row in annotation_rows)),
        "source_database": str(db_path),
        "source_database_sha256": _sha256(db_path),
        "matched_labels": str(matched_path),
        "matched_labels_sha256": _sha256(matched_path),
        "workbook": str(workbook_path),
        "workbook_sha256": _sha256(workbook_path),
    }
    manifest_path = output_dir / "semantic_holdout_manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=True, indent=2), encoding="utf-8",
    )
    return workbook_path, manifest_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--matched", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    args = parser.parse_args()
    workbook, manifest = build_sample(
        args.db, args.matched, args.output_dir, args.seed,
    )
    print(json.dumps({"workbook": str(workbook), "manifest": str(manifest)}))


if __name__ == "__main__":
    main()
