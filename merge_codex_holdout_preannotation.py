"""Merge blinded Codex preannotations into a copy of the holdout workbook."""

import argparse
import json
import shutil
from collections import Counter
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import Alignment, Font, PatternFill


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workbook", type=Path, required=True)
    parser.add_argument("--jsonl", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()

    rows = [json.loads(line) for line in args.jsonl.read_text(encoding="utf-8").splitlines() if line.strip()]
    indices = [int(row["i"]) for row in rows]
    ids = [int(row["id"]) for row in rows]
    if len(rows) != 300 or sorted(indices) != list(range(300)):
        raise ValueError("preannotation must contain indices 0..299 exactly once")
    if len(set(ids)) != 300:
        raise ValueError("preannotation rule IDs are not unique")

    annotation = pd.read_excel(args.workbook, sheet_name="annotation")
    expected = annotation["rule_id"].astype(int).tolist()
    ordered = sorted(rows, key=lambda row: int(row["i"]))
    if [int(row["id"]) for row in ordered] != expected:
        raise ValueError("preannotation rule IDs do not match workbook order")

    reference = pd.read_excel(args.workbook, sheet_name="_selection_reference")
    ref = reference.set_index("rule_id")
    for row in ordered:
        ext = str(ref.loc[int(row["id"]), "external_label"])
        row["external_label_after_unblinding"] = ext
        row["codex_binary"] = "ok" if row["rule"] == "OK" else "not_ok"
        row["agreement_with_external"] = (
            row["codex_binary"] == ext if ext in {"ok", "not_ok"} else None
        )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(args.workbook, args.output)
    workbook = load_workbook(args.output)
    if "codex_preannotation" in workbook.sheetnames:
        del workbook["codex_preannotation"]
    sheet = workbook.create_sheet("codex_preannotation")
    columns = [
        "i", "id", "normative", "rule", "agent", "condition", "action",
        "modal_type", "issues", "notes", "codex_binary",
        "external_label_after_unblinding", "agreement_with_external",
    ]
    sheet.append(columns)
    for row in ordered:
        values = dict(row)
        values["issues"] = "; ".join(row.get("issues") or [])
        sheet.append([values.get(column) for column in columns])
    fill = PatternFill("solid", fgColor="1F4E78")
    for cell in sheet[1]:
        cell.font = Font(color="FFFFFF", bold=True)
        cell.fill = fill
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for row in sheet.iter_rows():
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    for column, width in {
        "A": 8, "B": 10, "C": 14, "D": 14, "E": 15, "F": 15,
        "G": 15, "H": 15, "I": 36, "J": 65, "K": 15, "L": 24,
        "M": 20,
    }.items():
        sheet.column_dimensions[column].width = width
    workbook.save(args.output)

    labelled = [row for row in ordered if row["external_label_after_unblinding"] in {"ok", "not_ok"}]
    tp = sum(row["codex_binary"] == "not_ok" and row["external_label_after_unblinding"] == "not_ok" for row in labelled)
    fp = sum(row["codex_binary"] == "not_ok" and row["external_label_after_unblinding"] == "ok" for row in labelled)
    fn = sum(row["codex_binary"] == "ok" and row["external_label_after_unblinding"] == "not_ok" for row in labelled)
    tn = sum(row["codex_binary"] == "ok" and row["external_label_after_unblinding"] == "ok" for row in labelled)
    precision = tp / (tp + fp) if tp + fp else 0
    recall = tp / (tp + fn) if tp + fn else 0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0
    summary = {
        "rows": len(ordered),
        "codex_rule": dict(Counter(row["rule"] for row in ordered)),
        "codex_normative": dict(Counter(row["normative"] for row in ordered)),
        "external_labels": dict(Counter(row["external_label_after_unblinding"] for row in ordered)),
        "labelled_agreement": {"tp": tp, "fp": fp, "fn": fn, "tn": tn,
                               "accuracy": round((tp + tn) / len(labelled), 4),
                               "precision": round(precision, 4),
                               "recall": round(recall, 4), "f1": round(f1, 4)},
        "warning": "Challenge-set metrics are not corpus prevalence estimates and this is not a human gold standard.",
    }
    args.report.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
