"""Backfill structured predicate and entity metadata in an existing rules DB."""

from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from structured_semantics import (
    SEMANTIC_COMPONENTS,
    SEMANTIC_VERSION,
    enrich_deontic,
    initialize_semantic_schema,
    rebuild_semantic_index,
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def backfill(
    db_path: str | Path,
    dry_run: bool = False,
    force: bool = False,
) -> dict:
    con = sqlite3.connect(str(db_path))
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    try:
        if not dry_run:
            initialize_semantic_schema(con)
        rows = con.execute(
            "SELECT id, row_id, source_sentence, annotation, deontic FROM rules ORDER BY id"
        ).fetchall()
        stats = {
            "semantic_version": SEMANTIC_VERSION,
            "rules": len(rows),
            "updated_rules": 0,
            "unchanged_rules": 0,
            "invalid_rules": 0,
            "parsed_components": 0,
            "unresolved_components": 0,
            "empty_components": 0,
            "component_status": {
                component: {"parsed": 0, "unresolved": 0, "empty": 0}
                for component in SEMANTIC_COMPONENTS
            },
        }
        updates = []
        for row in rows:
            try:
                deontic = json.loads(row["deontic"] or "{}")
            except json.JSONDecodeError:
                stats["invalid_rules"] += 1
                continue
            if not isinstance(deontic, dict):
                stats["invalid_rules"] += 1
                continue
            if not force and deontic.get("semantic_version") == SEMANTIC_VERSION:
                enriched = deontic
                stats["unchanged_rules"] += 1
            else:
                enriched = enrich_deontic(
                    deontic,
                    row["annotation"],
                    row["source_sentence"] or "",
                    scope_key=(f"row:{row['row_id']}"
                               if row["row_id"] is not None else None),
                )
                updates.append((
                    json.dumps(enriched, ensure_ascii=False, separators=(",", ":")),
                    row["id"],
                ))
                stats["updated_rules"] += 1

            for component in SEMANTIC_COMPONENTS:
                entry = enriched.get(component)
                semantics = entry.get("semantics") if isinstance(entry, dict) else None
                status = semantics.get("status") if isinstance(semantics, dict) else "unresolved"
                key = {
                    "parsed": "parsed_components",
                    "empty": "empty_components",
                }.get(status, "unresolved_components")
                stats[key] += 1
                normalized_status = status if status in {"parsed", "empty"} else "unresolved"
                stats["component_status"][component][normalized_status] += 1

        if dry_run:
            stats["dry_run"] = True
            return stats

        con.execute("BEGIN IMMEDIATE")
        con.executemany("UPDATE rules SET deontic=? WHERE id=?", updates)
        index_stats = rebuild_semantic_index(con, initialize=False)
        stats["semantic_index"] = index_stats
        con.execute(
            "INSERT INTO semantic_schema_metadata(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            ("last_backfill_at", _utc_now()),
        )
        con.execute(
            "INSERT INTO semantic_schema_metadata(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            ("last_backfill_stats", json.dumps(stats, sort_keys=True)),
        )
        con.commit()
        stats["dry_run"] = False
        return stats
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Add structured predicates, arguments, and entity ids to rules.sqlite"
    )
    parser.add_argument("--db", type=Path, default=Path("rules.sqlite"))
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    print(json.dumps(
        backfill(args.db, dry_run=args.dry_run, force=args.force),
        ensure_ascii=False,
        indent=2,
    ))


if __name__ == "__main__":
    main()
