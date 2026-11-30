"""Backfill deterministic review-risk metadata in an existing rules DB."""

from __future__ import annotations

import argparse
import json
import sqlite3
from collections import Counter
from pathlib import Path

from deterministic_rule_risk import (
    RISK_VERSION,
    assess_rule_risk,
    initialize_quality_risk_schema,
    rebuild_quality_risk_index,
)
from deontic_crosschecks import (
    CROSSCHECK_VERSION,
    evaluate_deontic_crosschecks,
    initialize_crosscheck_schema,
    rebuild_crosscheck_index,
)


def backfill(
    db_path: str | Path,
    dry_run: bool = False,
    force: bool = False,
    constituency: bool = False,
) -> dict:
    con = sqlite3.connect(str(db_path))
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    try:
        rows = con.execute(
            "SELECT id, method, source_sentence, rule_text, annotation, deontic "
            "FROM rules ORDER BY id"
        ).fetchall()
        updates = []
        levels = Counter()
        flags = Counter()
        comparisons = Counter()
        acceptance_statuses = Counter()
        comparison_failures = Counter()
        crosscheck_statuses = Counter()
        lexdemod_statuses = Counter()
        dragoni_statuses = Counter()
        invalid = unchanged = 0
        for row in rows:
            try:
                deontic = json.loads(row["deontic"] or "{}")
            except json.JSONDecodeError:
                invalid += 1
                continue
            if not isinstance(deontic, dict):
                invalid += 1
                continue
            current = deontic.get("quality_risk")
            changed = False
            if (not force and isinstance(current, dict)
                    and current.get("risk_version") == RISK_VERSION):
                risk = current
            else:
                risk = assess_rule_risk(
                    row["source_sentence"] or "", row["rule_text"] or "",
                    deontic, row["annotation"], row["method"] or "",
                )
                deontic["quality_risk"] = risk
                changed = True

            crosschecks = deontic.get("deontic_crosschecks")
            if (force or not isinstance(crosschecks, dict)
                    or crosschecks.get("version") != CROSSCHECK_VERSION):
                crosschecks = evaluate_deontic_crosschecks(
                    row["source_sentence"] or "", deontic,
                    semantic_evidence=risk,
                    use_constituency=constituency,
                    method=row["method"] or "",
                )
                deontic["deontic_crosschecks"] = crosschecks
                changed = True

            if changed:
                updates.append((
                    json.dumps(deontic, ensure_ascii=False, separators=(",", ":")),
                    row["id"],
                ))
            else:
                unchanged += 1
            levels[str(risk.get("risk_level") or "medium")] += 1
            flags.update(map(str, risk.get("flags") or []))
            comparison = risk.get("comparison") or {}
            comparisons[str(comparison.get("status") or "review")] += 1
            acceptance = comparison.get("deterministic_acceptance") or {}
            acceptance_statuses[str(acceptance.get("status") or "review")] += 1
            comparison_failures.update(map(
                str, comparison.get("failures") or []
            ))
            crosscheck_statuses[str(crosschecks.get("status") or "review")] += 1
            lexdemod_statuses[str(
                (crosschecks.get("lexdemod") or {}).get("status")
                or "not_applicable"
            )] += 1
            dragoni_statuses[str(
                (crosschecks.get("dragoni") or {}).get("status")
                or "not_applicable"
            )] += 1

        stats = {
            "risk_version": RISK_VERSION,
            "rules": len(rows),
            "updated_rules": len(updates),
            "unchanged_rules": unchanged,
            "invalid_rules": invalid,
            "risk_levels": dict(levels),
            "manual_review_required": levels["high"],
            "semantic_comparisons": dict(comparisons),
            "deterministic_acceptance": dict(acceptance_statuses),
            "semantic_comparison_failures": dict(
                comparison_failures.most_common()
            ),
            "deontic_crosschecks": dict(crosscheck_statuses),
            "lexdemod_crosschecks": dict(lexdemod_statuses),
            "dragoni_crosschecks": dict(dragoni_statuses),
            "constituency_enabled": constituency,
            "top_flags": dict(flags.most_common(30)),
            "dry_run": dry_run,
        }
        if dry_run:
            return stats

        con.execute("BEGIN IMMEDIATE")
        initialize_quality_risk_schema(con)
        initialize_crosscheck_schema(con)
        con.executemany("UPDATE rules SET deontic=? WHERE id=?", updates)
        stats["quality_index"] = rebuild_quality_risk_index(con, initialize=False)
        stats["crosscheck_index"] = rebuild_crosscheck_index(con, initialize=False)
        con.execute(
            "INSERT INTO quality_risk_schema_metadata(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            ("last_backfill_stats", json.dumps(stats, sort_keys=True)),
        )
        con.commit()
        return stats
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("rules.sqlite"))
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument(
        "--constituency", action="store_true",
        help="Run the optional Stanza SBAR branch for condition-bearing rules.",
    )
    args = parser.parse_args()
    print(json.dumps(
        backfill(
            args.db, dry_run=args.dry_run, force=args.force,
            constituency=args.constituency,
        ),
        ensure_ascii=False, indent=2,
    ))


if __name__ == "__main__":
    main()
