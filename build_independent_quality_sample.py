"""Build an independent human-review sample from an extractor SQLite run.

The sample contains the extracted source sentence/snippet and rule, not the
whole scraped EPA page.  Sampling is stratified by extraction method,
deterministic risk level, and D0-D4 acceptance status so that rare but
important decisions are not lost in a purely proportional random sample.
"""

from __future__ import annotations

import argparse
import json
import random
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd


def _load_rules(db_path: Path) -> pd.DataFrame:
    con = sqlite3.connect(str(db_path))
    try:
        quality_columns = {
            str(row[1])
            for row in con.execute("PRAGMA table_info(rule_quality_risks)")
        }
        acceptance_sql = (
            "q.acceptance_status" if "acceptance_status" in quality_columns
            else "NULL AS acceptance_status"
        )
        eligible_sql = (
            "q.formalization_eligible"
            if "formalization_eligible" in quality_columns
            else "0 AS formalization_eligible"
        )
        query = """
            SELECT
                r.id AS rule_id,
                r.row_id,
                r.rule_index,
                r.method,
                r.source_sentence,
                r.rule_text,
                r.deontic,
                q.risk_version,
                q.risk_level,
                q.risk_score,
                q.manual_review_required,
                {acceptance_sql},
                {eligible_sql},
                q.flags_json,
                q.metrics_json,
                q.original_flags_json,
                q.resolved_flags_json
            FROM rules AS r
            LEFT JOIN rule_quality_risks AS q ON q.rule_id = r.id
            ORDER BY r.id
        """.format(acceptance_sql=acceptance_sql, eligible_sql=eligible_sql)
        return pd.read_sql_query(query, con)
    finally:
        con.close()


def _json(raw: object, fallback: object) -> object:
    if not isinstance(raw, str) or not raw.strip():
        return fallback
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return fallback


def _stratified_sample(frame: pd.DataFrame, n: int, seed: int) -> pd.DataFrame:
    if frame.empty or n <= 0:
        return frame.iloc[0:0].copy()
    n = min(n, len(frame))
    rng = random.Random(seed)
    strata = frame.groupby("stratum", sort=True, dropna=False)
    selected: list[int] = []
    remainders: list[tuple[float, str]] = []
    for name, block in strata:
        target = n * len(block) / len(frame)
        take = min(len(block), int(target))
        if take:
            chosen = rng.sample(list(block.index), take)
            selected.extend(chosen)
        remainders.append((target - int(target), str(name)))

    remaining = n - len(selected)
    for _, name in sorted(remainders, reverse=True):
        if remaining <= 0:
            break
        block = frame[frame["stratum"] == name]
        available = [idx for idx in block.index if idx not in selected]
        if not available:
            continue
        selected.append(rng.choice(available))
        remaining -= 1

    if remaining:
        available = [idx for idx in frame.index if idx not in selected]
        selected.extend(rng.sample(available, min(remaining, len(available))))
    return frame.loc[selected].sort_values("rule_id").reset_index(drop=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--fraction", type=float, default=0.10)
    parser.add_argument("--seed", type=int, default=20260921)
    args = parser.parse_args()
    if not 0 < args.fraction <= 1:
        parser.error("--fraction must be in (0, 1]")

    frame = _load_rules(args.db)
    if frame.empty:
        raise RuntimeError("The database contains no rules")

    frame["risk_level"] = frame["risk_level"].fillna("review")
    frame["acceptance_status"] = frame["acceptance_status"].fillna("review")
    frame["method"] = frame["method"].fillna("unknown")
    frame["stratum"] = (
        frame["method"].astype(str) + "|"
        + frame["risk_level"].astype(str) + "|"
        + frame["acceptance_status"].astype(str)
    )
    metrics = frame["metrics_json"].map(lambda value: _json(value, {}))
    frame["deterministic_acceptance_status"] = metrics.map(
        lambda item: item.get("deterministic_acceptance_status", "review")
        if isinstance(item, dict) else "review"
    )
    frame["d0_d4_status"] = frame["deterministic_acceptance_status"]

    n = max(1, round(len(frame) * args.fraction))
    sample = _stratified_sample(frame, n, args.seed)
    sample["human_semantic_status"] = ""
    sample["human_rule_acceptance"] = ""
    sample["human_component_roles"] = ""
    sample["human_modal_type"] = ""
    sample["human_comment"] = ""

    columns = [
        "rule_id", "row_id", "rule_index", "stratum", "method",
        "source_sentence", "rule_text", "risk_version", "risk_level",
        "risk_score", "manual_review_required", "acceptance_status",
        "d0_d4_status", "formalization_eligible", "flags_json",
        "original_flags_json", "resolved_flags_json", "human_rule_acceptance",
        "human_semantic_status", "human_component_roles", "human_modal_type",
        "human_comment",
    ]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    sample[columns].to_excel(args.output, index=False, engine="openpyxl")

    metadata = {
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "database": str(args.db),
        "population": int(len(frame)),
        "sample_size": int(len(sample)),
        "fraction": args.fraction,
        "seed": args.seed,
        "source_field": "rules.source_sentence",
        "strata": {str(k): int(v) for k, v in sample["stratum"].value_counts().items()},
    }
    args.output.with_suffix(".json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        f"population={len(frame)} sampled={len(sample)} "
        f"fraction={args.fraction:.3f} output={args.output}"
    )


if __name__ == "__main__":
    main()
