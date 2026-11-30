"""Create a review workbook for extracted exceptions and priority references."""

from __future__ import annotations

import argparse
import sqlite3
from copy import copy
from pathlib import Path

import pandas as pd


def _read(con: sqlite3.Connection, sql: str) -> pd.DataFrame:
    return pd.read_sql_query(sql, con)


def generate(db_path: str | Path, output_path: str | Path) -> dict[str, int]:
    con = sqlite3.connect(str(db_path))
    try:
        exceptions = _read(con, """
            SELECT e.source_rule_id AS rule_id, r.row_id, r.rule_index,
                   r.method, e.exception_index, e.marker,
                   e.exception_kind AS kind, e.effect, e.formalizable,
                   e.applies_to, e.condition_text, e.source_location,
                   e.source_start, e.source_end, r.rule_text,
                   r.source_sentence
            FROM rule_exceptions e
            JOIN rules r ON r.id=e.source_rule_id
            ORDER BY e.source_rule_id, e.exception_index
        """)
        priorities = _read(con, """
            SELECT p.source_rule_id AS rule_id, r.row_id, r.rule_index,
                   r.method, p.priority_index, p.relation, p.cue,
                   p.reference_text, p.stronger_text, p.weaker_text,
                   p.target_rule_id, p.resolution_status,
                   p.resolution_method, p.resolution_score,
                   r.rule_text, r.source_sentence
            FROM rule_priority_references p
            JOIN rules r ON r.id=p.source_rule_id
            ORDER BY p.source_rule_id, p.priority_index
        """)
        exception_summary = _read(con, """
            SELECT exception_kind AS category, marker,
                   CASE formalizable WHEN 1 THEN 'formalizable'
                        ELSE 'review_only' END AS status,
                   count(*) AS count
            FROM rule_exceptions
            GROUP BY exception_kind, marker, formalizable
            ORDER BY count DESC, exception_kind, marker
        """)
        priority_summary = _read(con, """
            SELECT relation AS category, cue, resolution_status AS status,
                   count(*) AS count
            FROM rule_priority_references
            GROUP BY relation, cue, resolution_status
            ORDER BY count DESC, relation, cue
        """)
    finally:
        con.close()

    overview = pd.DataFrame([
        {"metric": "exceptions", "value": len(exceptions)},
        {"metric": "formalizable_exceptions",
         "value": int(exceptions.get("formalizable", pd.Series(dtype=int)).sum())},
        {"metric": "review_only_exceptions",
         "value": int((exceptions.get("formalizable", pd.Series(dtype=int)) == 0).sum())},
        {"metric": "priority_references", "value": len(priorities)},
        {"metric": "resolved_priorities",
         "value": int((priorities.get("resolution_status", pd.Series(dtype=str))
                       == "resolved").sum())},
    ])
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(target, engine="openpyxl") as writer:
        overview.to_excel(writer, sheet_name="Overview", index=False)
        exception_summary.to_excel(writer, sheet_name="Exception summary", index=False)
        priority_summary.to_excel(writer, sheet_name="Priority summary", index=False)
        exceptions.to_excel(writer, sheet_name="Exceptions", index=False)
        priorities.to_excel(writer, sheet_name="Priorities", index=False)
        for worksheet in writer.book.worksheets:
            worksheet.freeze_panes = "A2"
            worksheet.auto_filter.ref = worksheet.dimensions
            worksheet.sheet_view.showGridLines = False
            for column in worksheet.columns:
                letter = column[0].column_letter
                max_length = max(
                    len(str(cell.value or "")) for cell in column[: min(len(column), 200)]
                )
                worksheet.column_dimensions[letter].width = min(max(max_length + 2, 10), 70)
            for row in worksheet.iter_rows(min_row=2):
                for cell in row:
                    alignment = copy(cell.alignment)
                    alignment.vertical = "top"
                    alignment.wrap_text = True
                    cell.alignment = alignment
    return {
        "exception_count": len(exceptions),
        "priority_reference_count": len(priorities),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default="rules.sqlite")
    parser.add_argument(
        "--output", default="analysis/exception_priority_audit.xlsx"
    )
    args = parser.parse_args()
    print(generate(args.db, args.output))


if __name__ == "__main__":
    main()
