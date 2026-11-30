"""Build an independent stratified sample for web-text segmentation review.

The output intentionally contains blank human fields.  It is a validation
instrument, not a tuning set and not an LLM-generated gold standard.
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sqlite3
from pathlib import Path
from typing import Any

import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

import rule_extractor


SAMPLE_VERSION = "web-segmentation-holdout-1.0"
DEFAULT_SEED = 20260917
_TEXT_COLUMNS = ("text", "content", "body", "source_text", "document")


def _json_value(value: Any) -> Any:
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError, json.JSONDecodeError):
        return value


def _choose_text_column(frame: pd.DataFrame, requested: str | None) -> str:
    if requested:
        if requested not in frame.columns:
            raise ValueError(f"text column not found: {requested}")
        return requested
    lowered = {str(column).casefold(): column for column in frame.columns}
    for name in _TEXT_COLUMNS:
        if name in lowered:
            return lowered[name]
    candidates = [
        column for column in frame.columns
        if pd.api.types.is_string_dtype(frame[column])
    ]
    if not candidates:
        raise ValueError("no text-like column found; use --text-column")
    return candidates[0]


def _read_input(path: Path, text_column: str | None) -> pd.DataFrame:
    suffix = path.suffix.casefold()
    if suffix in {".xlsx", ".xls"}:
        frame = pd.read_excel(path)
        column = _choose_text_column(frame, text_column)
        return pd.DataFrame({"source_row": frame.index, "raw_text": frame[column]})
    if suffix == ".csv":
        frame = pd.read_csv(path)
        column = _choose_text_column(frame, text_column)
        return pd.DataFrame({"source_row": frame.index, "raw_text": frame[column]})
    if suffix in {".jsonl", ".ndjson", ".json"}:
        rows = []
        with path.open(encoding="utf-8") as handle:
            if suffix == ".json":
                payload = json.load(handle)
                payload = payload if isinstance(payload, list) else [payload]
            else:
                payload = [json.loads(line) for line in handle if line.strip()]
        if not payload or not isinstance(payload[0], dict):
            raise ValueError("JSON input must contain objects with a text field")
        frame = pd.DataFrame(payload)
        column = _choose_text_column(frame, text_column)
        return pd.DataFrame({"source_row": frame.index, "raw_text": frame[column]})
    if suffix in {".sqlite", ".db"}:
        table = "rules"
        with sqlite3.connect(path) as connection:
            tables = {
                row[0] for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            if table not in tables:
                raise ValueError("SQLite input must contain a rules table")
            column = text_column or "source_sentence"
            frame = pd.read_sql_query(
                f"SELECT rowid AS source_row, [{column}] AS raw_text FROM [{table}]",
                connection,
            )
        return frame

    raw = path.read_text(encoding="utf-8")
    chunks = [chunk.strip() for chunk in re.split(r"\n\s*\n", raw) if chunk.strip()]
    if len(chunks) == 1:
        chunks = [line.strip() for line in raw.splitlines() if line.strip()]
    return pd.DataFrame({"source_row": range(len(chunks)), "raw_text": chunks})


def _stratum(result: dict, raw_text: str) -> str:
    if result.get("boundary_count", 0):
        return "run_on_repaired"
    if result.get("layout_changed"):
        return "scrape_layout_repaired"
    if len(str(raw_text)) >= 1000:
        return "long_control"
    return "unchanged_control"


def _allocate(frame: pd.DataFrame, size: int, seed: int) -> pd.DataFrame:
    if frame.empty:
        return frame.copy()
    size = min(size, len(frame))
    groups = list(frame.groupby("selection_stratum", sort=True))
    allocation = {name: 0 for name, _ in groups}
    for name, group in groups:
        if group.shape[0] and sum(allocation.values()) < size:
            allocation[name] = 1
    while sum(allocation.values()) < size:
        choices = [
            (name, len(group)) for name, group in groups
            if allocation[name] < len(group)
        ]
        if not choices:
            break
        name, _ = max(choices, key=lambda item: item[1] - allocation[item[0]])
        allocation[name] += 1
    parts = []
    for offset, (name, group) in enumerate(groups):
        if allocation[name]:
            parts.append(group.sample(
                n=allocation[name], random_state=seed + offset,
            ))
    return pd.concat(parts, ignore_index=True).sample(
        frac=1, random_state=seed + 10_000,
    ).reset_index(drop=True)


def _style_output(path: Path) -> None:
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
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
        for cell in row[-4:]:
            cell.fill = input_fill
    for column, width in {
        "A": 14, "B": 18, "C": 18, "D": 24, "E": 70, "F": 70,
        "G": 55, "H": 18, "I": 22, "J": 22, "K": 28, "L": 35,
        "M": 28, "N": 45, "O": 18, "P": 35,
    }.items():
        sheet.column_dimensions[column].width = width
    validation = DataValidation(
        type="list", formula1='"YES,NO,UNCERTAIN"', allow_blank=True,
    )
    sheet.add_data_validation(validation)
    validation.add(f"M2:M{sheet.max_row}")
    workbook.save(path)


def build_sample(
    input_path: Path, output_path: Path, size: int, seed: int,
    text_column: str | None = None,
) -> None:
    source = _read_input(input_path, text_column).fillna("")
    rows = []
    for _, item in source.iterrows():
        raw_text = str(item["raw_text"] or "")
        diagnostics = rule_extractor.segment_scraped_text(raw_text)
        rows.append({
            "source_row": item["source_row"],
            "selection_stratum": _stratum(diagnostics, raw_text),
            "raw_text": raw_text,
            "cleaned_text": diagnostics["cleaned_text"],
            "segmented_text": diagnostics["segmented_text"],
            "segments": "\n---\n".join(diagnostics["segments"]),
            "segment_count": len(diagnostics["segments"]),
            "boundary_count": diagnostics["boundary_count"],
            "boundary_offsets": json.dumps(diagnostics["boundary_offsets"]),
            "layout_changed": diagnostics["layout_changed"],
            "system_status": diagnostics["status"],
            "human_boundary_ok": "",
            "human_correct_segments": "",
            "human_notes": "",
            "annotator": "",
        })
    diagnostics_frame = pd.DataFrame(rows)
    selected = _allocate(diagnostics_frame, size, seed)
    summary = (
        selected.groupby("selection_stratum", as_index=False)
        .size().rename(columns={"size": "sample_rows"})
    )
    instructions = pd.DataFrame([
        ("Purpose", "Independent validation of web-text segmentation. Do not tune the extractor from this file before freezing the labels."),
        ("human_boundary_ok", "YES if all inserted or retained boundaries are correct, NO if a boundary splits one proposition or misses a boundary, UNCERTAIN if the source itself is incomplete."),
        ("human_correct_segments", "Write the corrected segments separated by --- only when the system segmentation is not correct."),
        ("Independent review", "The human label is the reference for this sample. An LLM may propose triage, but it must not fill the gold-standard columns."),
        ("Sample seed", str(seed)),
        ("Sample version", SAMPLE_VERSION),
    ], columns=["field", "instruction"])
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        selected.insert(0, "sample_id", [f"WS-{i:04d}" for i in range(1, len(selected) + 1)])
        selected.to_excel(writer, sheet_name="annotation", index=False)
        summary.to_excel(writer, sheet_name="summary", index=False)
        instructions.to_excel(writer, sheet_name="instructions", index=False)
    _style_output(output_path)
    print(f"Saved {output_path} ({len(selected)} rows)")
    print(summary.to_string(index=False))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--sample-size", type=int, default=300)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--text-column")
    args = parser.parse_args()
    build_sample(
        args.input, args.output, args.sample_size, args.seed, args.text_column,
    )


if __name__ == "__main__":
    main()
