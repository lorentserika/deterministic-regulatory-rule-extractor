"""Backfill exception and priority semantics into an existing rules.sqlite.

This avoids a full spaCy/Stanza extraction run: it reuses the source sentence,
stored token annotation, and current deontic JSON, then rebuilds normalized
semantic indexes in one transaction.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path
from typing import Any

from exception_priority import (
    apply_to_deontic,
    initialize_schema as initialize_exception_priority_schema,
    rebuild_index as rebuild_exception_priority_index,
)
from structured_semantics import (
    enrich_deontic,
    initialize_semantic_schema,
    rebuild_semantic_index,
)


def backfill(db_path: str | Path, dry_run: bool = False) -> dict[str, Any]:
    con = sqlite3.connect(str(db_path))
    con.execute("PRAGMA foreign_keys=ON")
    try:
        initialize_exception_priority_schema(con)
        initialize_semantic_schema(con)
        rows = con.execute(
            "SELECT id, row_id, source_sentence, annotation, deontic, rule_text "
            "FROM rules ORDER BY id"
        ).fetchall()
        updated = invalid_json = with_exceptions = with_priorities = 0
        con.execute("BEGIN IMMEDIATE")
        for rule_id, row_id, source, annotation, raw_deontic, rule_text in rows:
            try:
                deontic = json.loads(raw_deontic or "{}")
            except json.JSONDecodeError:
                invalid_json += 1
                continue
            if not isinstance(deontic, dict):
                invalid_json += 1
                continue
            deontic, rendered_rule = apply_to_deontic(
                deontic,
                source or "",
                annotation or "[]",
                rule_text or "",
                force=True,
            )
            deontic = enrich_deontic(
                deontic,
                annotation or "[]",
                source or "",
                scope_key=f"row:{row_id}" if row_id is not None else None,
            )
            with_exceptions += int(bool(deontic.get("exceptions")))
            with_priorities += int(bool(deontic.get("priority_references")))
            con.execute(
                "UPDATE rules SET deontic=?, rule_text=? WHERE id=?",
                (json.dumps(deontic, ensure_ascii=False), rendered_rule, rule_id),
            )
            updated += 1

        semantic_counts = rebuild_semantic_index(con, initialize=False)
        exception_counts = rebuild_exception_priority_index(con, initialize=False)
        resolved_pairs = [
            {
                "source_rule_id": row[0],
                "target_rule_id": row[1],
                "relation": row[2],
                "reference_text": row[3],
                "score": row[4],
            }
            for row in con.execute(
                "SELECT source_rule_id, target_rule_id, relation, reference_text, "
                "resolution_score FROM rule_priority_references "
                "WHERE resolution_status='resolved' ORDER BY id"
            )
        ]
        if dry_run:
            con.rollback()
        else:
            con.commit()
        return {
            "source_rule_count": len(rows),
            "updated_rule_count": updated,
            "invalid_json_count": invalid_json,
            "rules_with_exceptions": with_exceptions,
            "rules_with_priority_references": with_priorities,
            "resolved_priority_pairs": resolved_pairs,
            **semantic_counts,
            **exception_counts,
        }
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default="rules.sqlite")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    print(json.dumps(backfill(args.db, dry_run=args.dry_run), indent=2))


if __name__ == "__main__":
    main()
