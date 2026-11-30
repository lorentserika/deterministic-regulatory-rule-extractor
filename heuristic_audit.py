"""Run the no-API heuristic quality audit over every extracted rule."""

from __future__ import annotations

import argparse
import json
import sqlite3
from collections import Counter
from pathlib import Path

import pandas as pd

from deterministic_rule_risk import assess_rule_risk
from deontic_crosschecks import evaluate_deontic_crosschecks
from verify_extractor_with_grok420nr import _cell_text, local_span_precheck


def _entry_text(deontic: dict, key: str) -> str:
    value = deontic.get(key)
    if isinstance(value, dict):
        return _cell_text(value.get("text"))
    return _cell_text(value)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db-path", type=Path, default=Path("rules.sqlite"))
    parser.add_argument("--output-xlsx", type=Path, required=True)
    args = parser.parse_args()

    con = sqlite3.connect(str(args.db_path))
    con.row_factory = sqlite3.Row
    source_rows = con.execute(
        "SELECT id, method, source_sentence, rule_text, annotation, deontic "
        "FROM rules ORDER BY id"
    ).fetchall()
    con.close()
    output = []
    issue_counts = Counter()
    level_counts = Counter()
    for row in source_rows:
        try:
            deontic = json.loads(row["deontic"] or "{}")
        except json.JSONDecodeError:
            deontic = {}
        agent = _entry_text(deontic, "agent")
        condition = _entry_text(deontic, "condition")
        action = _entry_text(deontic, "action")
        modal_type = _cell_text(deontic.get("modal_type"))
        if deontic.get("rule_type") == "constitutive":
            modal_type = "constitutive"
        item = (
            str(row["id"]), _cell_text(row["method"]),
            _cell_text(row["source_sentence"]), _cell_text(row["rule_text"]),
            agent, condition, action, modal_type,
        )
        base_issues = local_span_precheck(item)
        risk = assess_rule_risk(
            _cell_text(row["source_sentence"]), _cell_text(row["rule_text"]),
            deontic, row["annotation"], _cell_text(row["method"]),
            base_flags=base_issues,
        )
        issues = risk["flags"]
        metrics = risk["metrics"]
        comparison = risk.get("comparison") or {}
        comparison_fields = comparison.get("fields") or {}
        crosschecks = deontic.get("deontic_crosschecks")
        if not isinstance(crosschecks, dict):
            crosschecks = evaluate_deontic_crosschecks(
                _cell_text(row["source_sentence"]), deontic,
                semantic_evidence=risk, use_constituency=False,
                method=_cell_text(row["method"]),
            )
        lexdemod = crosschecks.get("lexdemod") or {}
        dragoni = crosschecks.get("dragoni") or {}
        issue_counts.update(issues)
        level_counts[risk["risk_level"]] += 1
        output.append({
            "rule_id": str(row["id"]),
            "method": _cell_text(row["method"]),
            "source_sentence": _cell_text(row["source_sentence"]),
            "rule_text": _cell_text(row["rule_text"]),
            "agent": agent,
            "condition": condition,
            "action": action,
            "modal_type": modal_type,
            "risk_level": risk["risk_level"],
            "risk_score": risk["risk_score"],
            "manual_review_required": risk["manual_review_required"],
            "risk_flags": "; ".join(issues),
            "risk_summary": risk["summary"],
            "predicate_coverage": metrics.get("predicate_coverage"),
            "source_predicate_count": metrics.get("source_predicate_count"),
            "represented_predicate_count": metrics.get("represented_predicate_count"),
            "expected_action_predicate_count": metrics.get(
                "expected_action_predicate_count"),
            "represented_action_predicate_count": metrics.get(
                "represented_action_predicate_count"),
            "missing_action_predicates": "; ".join(
                metrics.get("missing_action_predicates", [])),
            "missing_argument_heads": "; ".join(
                metrics.get("missing_argument_heads", [])),
            "missing_numbers": "; ".join(metrics.get("missing_numbers", [])),
            "missing_quantifiers": "; ".join(
                metrics.get("missing_quantifiers", [])),
            "risk_metrics_json": json.dumps(metrics, ensure_ascii=False),
            "semantic_signature_version": risk.get("signature_version"),
            "semantic_comparison_status": comparison.get("status"),
            "semantic_comparison_failures": "; ".join(
                comparison.get("failures") or []),
            "semantic_comparison_unresolved": "; ".join(
                comparison.get("unresolved") or []),
            "modality_preservation": (
                comparison_fields.get("modality") or {}).get("status"),
            "condition_preservation": (
                comparison_fields.get("condition") or {}).get("status"),
            "action_predicate_preservation": (
                comparison_fields.get("action_predicate") or {}).get("status"),
            "agent_preservation": (
                comparison_fields.get("agent") or {}).get("status"),
            "negation_preservation": (
                comparison_fields.get("negation") or {}).get("status"),
            "number_preservation": (
                comparison_fields.get("numbers") or {}).get("status"),
            "quantifier_preservation": (
                comparison_fields.get("quantifiers") or {}).get("status"),
            "entity_preservation": (
                comparison_fields.get("entities") or {}).get("status"),
            "source_signature_json": json.dumps(
                risk.get("source_signature") or {}, ensure_ascii=False),
            "rule_signature_json": json.dumps(
                risk.get("rule_signature") or {}, ensure_ascii=False),
            "signature_comparison_json": json.dumps(
                comparison, ensure_ascii=False),
            "deontic_crosscheck_version": crosschecks.get("version"),
            "deontic_crosscheck_status": crosschecks.get("status"),
            "lexdemod_status": lexdemod.get("status"),
            "lexdemod_expected_labels": "; ".join(
                lexdemod.get("expected_labels") or []),
            "lexdemod_detected_labels": "; ".join(
                lexdemod.get("detected_labels") or []),
            "lexdemod_issues": "; ".join(lexdemod.get("issues") or []),
            "dragoni_status": dragoni.get("status"),
            "dragoni_issues": "; ".join(dragoni.get("issues") or []),
            "deontic_crosschecks_json": json.dumps(
                crosschecks, ensure_ascii=False),
        })

    args.output_xlsx.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(output).to_excel(args.output_xlsx, index=False, engine="openpyxl")
    print(f"[heuristic-audit] total={len(output)}")
    for level in ("low", "medium", "high"):
        print(f"[heuristic-audit] {level}={level_counts[level]}")
    print(f"[heuristic-audit] manual_review={level_counts['high']}")
    for issue, count in issue_counts.most_common():
        print(f"  {issue}: {count}")
    print(f"[heuristic-audit] saved={args.output_xlsx}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
