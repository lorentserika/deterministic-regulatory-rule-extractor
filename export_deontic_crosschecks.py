"""Export normalized LexDeMod/Dragoni cross-check evidence to Excel."""

from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

import pandas as pd


def _joined(values) -> str:
    return "; ".join(map(str, values or []))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("rules.sqlite"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    con = sqlite3.connect(str(args.db))
    con.row_factory = sqlite3.Row
    rows = con.execute(
        "SELECT r.id, r.method, r.source_sentence, r.rule_text, "
        "c.crosscheck_version, c.combined_status, c.crosschecks_json "
        "FROM rules r JOIN rule_deontic_crosschecks c ON c.rule_id=r.id "
        "ORDER BY r.id"
    ).fetchall()
    con.close()

    output = []
    for row in rows:
        value = json.loads(row["crosschecks_json"] or "{}")
        lex = value.get("lexdemod") or {}
        dragoni = value.get("dragoni") or {}
        branches = dragoni.get("branches") or {}
        triggers = lex.get("detected_triggers") or []
        output.append({
            "rule_id": row["id"],
            "method": row["method"],
            "source_sentence": row["source_sentence"],
            "rule_text": row["rule_text"],
            "crosscheck_version": row["crosscheck_version"],
            "combined_status": row["combined_status"],
            "lexdemod_status": lex.get("status"),
            "lexdemod_expected_labels": _joined(lex.get("expected_labels")),
            "lexdemod_detected_labels": _joined(lex.get("detected_labels")),
            "lexdemod_triggers": _joined(
                f"{item.get('text')} [{item.get('start')}:{item.get('end')}]"
                for item in triggers
            ),
            "lexdemod_agent": lex.get("agent"),
            "lexdemod_agent_explicit": lex.get("agent_explicit"),
            "lexdemod_agent_grounded": lex.get("agent_grounded"),
            "lexdemod_issues": _joined(lex.get("issues")),
            "lexdemod_reason": lex.get("reason"),
            "dragoni_status": dragoni.get("status"),
            "dragoni_ontology_status": (
                branches.get("ontology") or {}).get("status"),
            "dragoni_syntax_fields": json.dumps(
                (branches.get("syntax") or {}).get("fields") or {},
                ensure_ascii=False,
            ),
            "dragoni_logical_fields": json.dumps(
                (branches.get("logical") or {}).get("fields") or {},
                ensure_ascii=False,
            ),
            "stanza_constituency_status": (
                branches.get("constituency") or {}).get("status"),
            "dragoni_issues": _joined(dragoni.get("issues")),
            "dragoni_reason": dragoni.get("reason"),
            "automatic_rewrite_allowed": value.get("automatic_rewrite_allowed"),
        })

    args.output.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(output).to_excel(args.output, index=False, engine="openpyxl")
    print(f"[crosscheck-export] rows={len(output)} saved={args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

