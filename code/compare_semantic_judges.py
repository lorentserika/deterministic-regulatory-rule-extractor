"""Compare local-Qwen judgments with deterministic semantic checks."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

import pandas as pd
import sqlite3


DEFAULT_DB = Path("out_verify/rules_pre_full_run_20260829.sqlite")
DEFAULT_QWEN = Path(
    "out_verify/qwen3_8b_full_semantic/ollama_semantic_audit.xlsx"
)
DEFAULT_JSON = Path(
    "out_verify/qwen3_8b_full_semantic/judge_comparison.json"
)
DEFAULT_MD = Path(
    "out_verify/qwen3_8b_full_semantic/judge_comparison.md"
)


def _safe_json(value: object, default: object) -> object:
    if not isinstance(value, str) or not value.strip():
        return default
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return default


def _tags(value: object) -> set[str]:
    if not isinstance(value, str) or not value.strip():
        return set()
    normalized = value.replace(";", ",").replace("|", ",")
    return {item.strip() for item in normalized.split(",") if item.strip()}


def _binary_metrics(frame: pd.DataFrame) -> dict[str, object]:
    binary = frame[
        frame["comparison_status"].isin(["pass", "fail"])
        & frame["judge_verdict"].isin(["ok", "not_ok"])
    ]
    matrix = pd.crosstab(
        binary["comparison_status"], binary["judge_verdict"]
    )

    def count(det: str, qwen: str) -> int:
        if det not in matrix.index or qwen not in matrix.columns:
            return 0
        return int(matrix.loc[det, qwen])

    both_fail = count("fail", "not_ok")
    det_fail_qwen_ok = count("fail", "ok")
    det_pass_qwen_not = count("pass", "not_ok")
    both_pass = count("pass", "ok")
    total = len(binary)
    observed = (both_fail + both_pass) / total if total else 0.0
    expected = (
        (
            (both_fail + det_fail_qwen_ok) * (both_fail + det_pass_qwen_not)
            + (det_pass_qwen_not + both_pass)
            * (det_fail_qwen_ok + both_pass)
        )
        / (total * total)
        if total
        else 0.0
    )
    kappa = (observed - expected) / (1.0 - expected) if expected < 1.0 else 0.0
    positive_agreement = (
        2 * both_fail
        / (2 * both_fail + det_fail_qwen_ok + det_pass_qwen_not)
        if both_fail or det_fail_qwen_ok or det_pass_qwen_not
        else 0.0
    )
    negative_agreement = (
        2 * both_pass
        / (2 * both_pass + det_fail_qwen_ok + det_pass_qwen_not)
        if both_pass or det_fail_qwen_ok or det_pass_qwen_not
        else 0.0
    )
    jaccard_fail = (
        both_fail / (both_fail + det_fail_qwen_ok + det_pass_qwen_not)
        if both_fail or det_fail_qwen_ok or det_pass_qwen_not
        else 0.0
    )
    return {
        "n": total,
        "both_fail": both_fail,
        "deterministic_fail_qwen_ok": det_fail_qwen_ok,
        "deterministic_pass_qwen_not_ok": det_pass_qwen_not,
        "both_pass": both_pass,
        "observed_agreement": observed,
        "expected_agreement": expected,
        "cohen_kappa": kappa,
        "positive_agreement": positive_agreement,
        "negative_agreement": negative_agreement,
        "fail_jaccard": jaccard_fail,
    }


def _group_metrics(frame: pd.DataFrame, column: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for value, group in frame.groupby(column, dropna=False):
        metrics = _binary_metrics(group)
        rows.append({column: str(value), "all": len(group), **metrics})
    return sorted(rows, key=lambda row: int(row["all"]), reverse=True)


def _paired_boolean_metrics(left: pd.Series, right: pd.Series) -> dict[str, object]:
    left = left.fillna(False).astype(bool)
    right = right.fillna(False).astype(bool)
    both = int((left & right).sum())
    left_only = int((left & ~right).sum())
    right_only = int((~left & right).sum())
    neither = int((~left & ~right).sum())
    union = both + left_only + right_only
    total = len(left)
    return {
        "both": both,
        "qwen_only": left_only,
        "deterministic_only": right_only,
        "neither": neither,
        "agreement": (both + neither) / total if total else 0.0,
        "positive_jaccard": both / union if union else 0.0,
    }


def compare(db_path: Path, qwen_path: Path) -> tuple[dict[str, object], pd.DataFrame]:
    qwen = pd.read_excel(qwen_path)
    with sqlite3.connect(db_path) as connection:
        deterministic = pd.read_sql_query(
            """
            SELECT
                r.id AS rule_id,
                r.method,
                q.comparison_status,
                q.risk_level,
                q.signature_comparison_json,
                q.flags_json
            FROM rules AS r
            JOIN rule_quality_risks AS q ON q.rule_id = r.id
            """,
            connection,
        )

    selected = qwen[
        [
            "rule_id",
            "modal_type",
            "judge_verdict",
            "judge_issues",
            "judge_confidence",
            "agent_ok",
            "condition_ok",
            "action_ok",
            "modal_type_ok",
        ]
    ]
    merged = deterministic.merge(
        selected, on="rule_id", how="left", validate="one_to_one"
    )
    if len(merged) != len(deterministic):
        raise RuntimeError("Rule count changed during judge merge")

    merged["qwen_tags"] = merged["judge_issues"].map(_tags)
    merged["det_failures"] = merged["signature_comparison_json"].map(
        lambda value: set(
            _safe_json(value, {}).get("failures", [])  # type: ignore[union-attr]
        )
    )
    merged["det_flags"] = merged["flags_json"].map(
        lambda value: set(_safe_json(value, []))
    )

    decision_matrix = pd.crosstab(
        merged["comparison_status"], merged["judge_verdict"], dropna=False
    )
    decision_matrix_dict = {
        str(index): {str(column): int(value) for column, value in row.items()}
        for index, row in decision_matrix.to_dict(orient="index").items()
    }

    qwen_issue_counts = Counter(
        tag for tags in merged["qwen_tags"] for tag in tags
    )
    det_failure_counts = Counter(
        tag for tags in merged["det_failures"] for tag in tags
    )

    parsed = merged[merged["judge_verdict"].isin(["ok", "not_ok"])].copy()
    components: dict[str, object] = {}
    component_map = {
        "agent": ("agent_ok", "agent"),
        "condition": ("condition_ok", "condition"),
        "action": ("action_ok", "action_predicate"),
        "modal_type": ("modal_type_ok", "modality"),
    }
    for component, (qwen_column, det_field) in component_map.items():
        components[component] = _paired_boolean_metrics(
            parsed[qwen_column].eq(0),
            parsed["det_failures"].map(lambda failures: det_field in failures),
        )

    criteria = {
        "non_normative": _paired_boolean_metrics(
            parsed["qwen_tags"].map(lambda tags: "non_normative_source" in tags),
            parsed["det_flags"].map(
                lambda flags: bool(
                    {"normative_trigger_absent", "non_normative_risk"} & flags
                )
            ),
        ),
        "condition_missing": _paired_boolean_metrics(
            parsed["qwen_tags"].map(lambda tags: "condition_missing" in tags),
            parsed.apply(
                lambda row: "condition" in row["det_failures"]
                or "condition_missing" in row["det_flags"],
                axis=1,
            ),
        ),
        "wrong_modal_force": _paired_boolean_metrics(
            parsed["qwen_tags"].map(lambda tags: "wrong_modal_force" in tags),
            parsed.apply(
                lambda row: "modality" in row["det_failures"]
                or "modal_force_risk" in row["det_flags"],
                axis=1,
            ),
        ),
        "duplicated_condition": _paired_boolean_metrics(
            parsed["qwen_tags"].map(lambda tags: "duplicated_condition" in tags),
            parsed["det_flags"].map(lambda flags: "duplicated_condition" in flags),
        ),
    }

    report: dict[str, object] = {
        "inputs": {
            "database": str(db_path),
            "qwen_audit": str(qwen_path),
        },
        "rules": len(merged),
        "qwen_verdicts": {
            str(key): int(value)
            for key, value in merged["judge_verdict"].value_counts(
                dropna=False
            ).items()
        },
        "deterministic_verdicts": {
            str(key): int(value)
            for key, value in merged["comparison_status"].value_counts().items()
        },
        "decision_matrix": decision_matrix_dict,
        "binary": _binary_metrics(merged),
        "by_method": _group_metrics(merged, "method"),
        "by_modal_type": _group_metrics(merged, "modal_type"),
        "qwen_issue_counts": dict(qwen_issue_counts.most_common()),
        "deterministic_failure_counts": dict(det_failure_counts.most_common()),
        "component_comparison": components,
        "criterion_comparison": criteria,
        "qwen_confidence": {
            str(key): int(value)
            for key, value in merged["judge_confidence"].value_counts(
                dropna=False
            ).items()
        },
    }
    return report, merged


def _pct(value: float) -> str:
    return f"{100 * value:.1f}%"


def render_markdown(report: dict[str, object]) -> str:
    binary = report["binary"]  # type: ignore[assignment]
    matrix = report["decision_matrix"]  # type: ignore[assignment]
    qwen_verdicts = report["qwen_verdicts"]  # type: ignore[assignment]
    det_verdicts = report["deterministic_verdicts"]  # type: ignore[assignment]
    lines = [
        "# Qweni ja deterministliku semantikakontrolli võrdlus",
        "",
        f"Võrdlus hõlmab {report['rules']} sama reeglit ja kasutab `rule_id`-põhist üksühest ühendamist.",
        "",
        "## Hindajate jaotused",
        "",
        f"- Qwen: {qwen_verdicts.get('ok', 0)} `ok`, "
        f"{qwen_verdicts.get('not_ok', 0)} `not_ok`, "
        f"{qwen_verdicts.get('parse_error', 0)} `parse_error`.",
        f"- Deterministlik kontroll: {det_verdicts.get('pass', 0)} `pass`, "
        f"{det_verdicts.get('fail', 0)} `fail`, "
        f"{det_verdicts.get('review', 0)} `review`.",
        "",
        "## Otsustusmaatriks",
        "",
        "| Deterministlik | Qwen ok | Qwen not_ok | Qwen parse_error |",
        "|---|---:|---:|---:|",
    ]
    for det in ("pass", "fail", "review"):
        row = matrix.get(det, {})  # type: ignore[union-attr]
        lines.append(
            f"| {det} | {row.get('ok', 0)} | {row.get('not_ok', 0)} | "
            f"{row.get('parse_error', 0)} |"
        )
    lines.extend(
        [
            "",
            "## Binaarne kokkulangevus",
            "",
            "Binaarsest võrdlusest jäeti välja deterministlik `review` ja Qweni `parse_error`.",
            "",
            f"- võrreldavaid otsuseid: {binary['n']}",
            f"- mõlemad vigane: {binary['both_fail']}",
            f"- mõlemad korrektne: {binary['both_pass']}",
            f"- deterministlik fail, Qwen ok: {binary['deterministic_fail_qwen_ok']}",
            f"- deterministlik pass, Qwen not_ok: {binary['deterministic_pass_qwen_not_ok']}",
            f"- üldine kokkulangevus: {_pct(binary['observed_agreement'])}",
            f"- Coheni kappa: {binary['cohen_kappa']:.3f}",
            f"- vigaste otsuste positiivne kokkulangevus: {_pct(binary['positive_agreement'])}",
            f"- korrektsete otsuste negatiivne kokkulangevus: {_pct(binary['negative_agreement'])}",
            "",
            "## Meetodid",
            "",
            "| Meetod | Reegleid | Binaarseid | Kokkulangevus | Kappa |",
            "|---|---:|---:|---:|---:|",
        ]
    )
    for row in report["by_method"]:  # type: ignore[union-attr]
        lines.append(
            f"| {row['method']} | {row['all']} | {row['n']} | "
            f"{_pct(row['observed_agreement'])} | {row['cohen_kappa']:.3f} |"
        )
    lines.extend(
        [
            "",
            "## Komponendiprobleemide võrdlus",
            "",
            "| Komponent | Mõlemad | Ainult Qwen | Ainult deterministlik | Positiivne Jaccard |",
            "|---|---:|---:|---:|---:|",
        ]
    )
    for component, row in report["component_comparison"].items():  # type: ignore[union-attr]
        lines.append(
            f"| {component} | {row['both']} | {row['qwen_only']} | "
            f"{row['deterministic_only']} | {_pct(row['positive_jaccard'])} |"
        )
    lines.extend(
        [
            "",
            "## Võrreldavate kriteeriumide kattuvus",
            "",
            "| Kriteerium | Mõlemad | Ainult Qwen | Ainult deterministlik | Positiivne Jaccard |",
            "|---|---:|---:|---:|---:|",
        ]
    )
    for criterion, row in report["criterion_comparison"].items():  # type: ignore[union-attr]
        lines.append(
            f"| {criterion} | {row['both']} | {row['qwen_only']} | "
            f"{row['deterministic_only']} | {_pct(row['positive_jaccard'])} |"
        )
    lines.extend(
        [
            "",
            "## Tõlgendus",
            "",
            "Qwen hindab lisaks struktuuri säilimisele ka seda, kas lähtelause on üldse normatiivne, ning tekstivahemike sisulist sobivust. Deterministlik võrdlus kontrollib eeskätt lähte- ja reeglistruktuuri signatuuride säilimist. Seetõttu ei tähenda lahkarvamus automaatselt kummagi hindaja viga.",
            "",
            "Coheni kappa kirjeldab hindajate kokkulangevust, mitte ekstraktori täpsust. Kumbagi hindajat ei käsitleta kuldstandardina.",
        ]
    )
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--qwen", type=Path, default=DEFAULT_QWEN)
    parser.add_argument("--output-json", type=Path, default=DEFAULT_JSON)
    parser.add_argument("--output-md", type=Path, default=DEFAULT_MD)
    args = parser.parse_args()

    report, _ = compare(args.db, args.qwen)
    args.output_json.parent.mkdir(parents=True, exist_ok=True)
    args.output_json.write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    args.output_md.write_text(render_markdown(report), encoding="utf-8")
    print(json.dumps(report["binary"], indent=2, ensure_ascii=False))
    print(f"json={args.output_json}")
    print(f"markdown={args.output_md}")


if __name__ == "__main__":
    main()
