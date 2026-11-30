"""Calibrate deterministic semantic checks against independent judge audits.

The script deliberately excludes ``local_ok`` rows because they were produced
by the deterministic pre-filter itself.  Repeated judgments are deduplicated by
the complete extracted-rule fingerprint, and conflicting external judgments
remain an explicit ``disagreement`` class instead of becoming training labels.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path
from typing import Iterable

import pandas as pd


DEFAULT_DB = Path("rules.sqlite")
DEFAULT_OUTPUT = Path("out_verify/deterministic_semantic_calibration")

_SPACE_RE = re.compile(r"\s+")


def _text(value: object) -> str:
    if value is None or pd.isna(value):
        return ""
    return _SPACE_RE.sub(" ", str(value)).strip()


def _normalized(value: object) -> str:
    return _text(value).casefold()


def _tags(value: object) -> set[str]:
    text = _text(value)
    if not text:
        return set()
    return {
        item.strip()
        for item in re.split(r"[,;|]", text)
        if item.strip()
    }


def _json(value: object, default: object) -> object:
    if not isinstance(value, str) or not value.strip():
        return default
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return default


def _fingerprint(row: dict | pd.Series) -> tuple[str, ...]:
    return tuple(
        _normalized(row.get(name, ""))
        for name in (
            "method", "source_sentence", "rule_text", "agent", "condition",
            "action", "modal_type",
        )
    )


def _first(row: pd.Series, names: Iterable[str]) -> object:
    for name in names:
        if name in row.index and _text(row[name]):
            return row[name]
    return ""


def _load_audit(path: Path) -> list[dict]:
    frame = pd.read_excel(path, engine="openpyxl")
    records = []
    for _, row in frame.iterrows():
        verification_source = _normalized(row.get("verification_source", ""))
        if verification_source in {"local_ok", "local_span_precheck"}:
            continue
        verdict = _normalized(_first(
            row, ("judge_verdict", "xai_verdict", "grok420nr_verdict"),
        ))
        if verdict not in {"ok", "not_ok"}:
            continue
        component_verdict = _normalized(_first(
            row,
            (
                "xai_component_verdict", "grok420nr_component_verdict",
                "judge_component_verdict",
            ),
        ))
        if not component_verdict and all(
            name in row.index
            for name in ("agent_ok", "condition_ok", "action_ok", "modal_type_ok")
        ):
            values = [row[name] for name in (
                "agent_ok", "condition_ok", "action_ok", "modal_type_ok",
            )]
            component_verdict = (
                "ok" if all(bool(value) for value in values) else "not_ok"
            )
        overall = "ok" if verdict == "ok" and component_verdict != "not_ok" else "not_ok"
        judge = "qwen" if "qwen" in str(path).casefold() else "grok"
        item = {
            "method": _text(row.get("method", "")),
            "source_sentence": _text(row.get("source_sentence", "")),
            "rule_text": _text(row.get("rule_text", "")),
            "agent": _text(row.get("agent", "")),
            "condition": _text(row.get("condition", "")),
            "action": _text(row.get("action", "")),
            "modal_type": _text(row.get("modal_type", "")),
            "judge": judge,
            "rule_verdict": verdict,
            "component_verdict": component_verdict or "unknown",
            "overall_verdict": overall,
            "issues": sorted(_tags(_first(
                row, ("judge_issues", "xai_issues", "grok420nr_issues"),
            ))),
            "component_issues": sorted(_tags(_first(
                row,
                (
                    "xai_component_issues", "grok420nr_component_issues",
                    "judge_component_issues",
                ),
            ))),
            "reason": _text(_first(
                row, ("judge_reason", "xai_reason", "grok420nr_reason"),
            )),
            "audit_file": str(path),
        }
        item["fingerprint"] = _fingerprint(item)
        records.append(item)
    return records


def _audit_paths() -> list[Path]:
    paths = [Path("out_verify/qwen3_8b_full_semantic/ollama_semantic_audit.xlsx")]
    paths.extend(sorted(Path("out_verify/recursive_audit").glob(
        "round_*/grok420nr_precheck.xlsx"
    )))
    paths.extend(sorted(Path("out_verify/recursive_audit").glob(
        "round_*/all_local_ok_xai.xlsx"
    )))
    paths.append(Path("out_verify/extractor_grok420nr_precheck.xlsx"))
    return [path for path in paths if path.exists()]


def _load_rules(db_path: Path) -> pd.DataFrame:
    with sqlite3.connect(db_path) as connection:
        rows = connection.execute(
            "SELECT r.id, r.method, r.source_sentence, r.rule_text, r.deontic, "
            "q.risk_level, q.risk_score, q.flags_json, q.comparison_status, "
            "q.signature_comparison_json "
            "FROM rules r JOIN rule_quality_risks q ON q.rule_id=r.id "
            "ORDER BY r.id"
        ).fetchall()
    output = []
    for row in rows:
        deontic = _json(row[4], {})
        if not isinstance(deontic, dict):
            deontic = {}

        def component(name: str) -> str:
            value = deontic.get(name)
            if isinstance(value, dict):
                return _text(value.get("text", ""))
            return _text(value)

        comparison = _json(row[9], {})
        if not isinstance(comparison, dict):
            comparison = {}
        item = {
            "rule_id": int(row[0]),
            "method": _text(row[1]),
            "source_sentence": _text(row[2]),
            "rule_text": _text(row[3]),
            "agent": component("agent"),
            "condition": component("condition"),
            "action": component("action"),
            "modal_type": _text(deontic.get("modal_type", "")),
            "risk_level": _text(row[5]),
            "risk_score": int(row[6]),
            "det_flags": set(_json(row[7], [])),
            "comparison_status": _text(row[8]),
            "det_failures": set(comparison.get("failures") or []),
        }
        if str(deontic.get("rule_type") or "").casefold() == "constitutive":
            item["modal_type"] = "constitutive"
        item["fingerprint"] = _fingerprint(item)
        output.append(item)
    return pd.DataFrame(output)


def _metric(predicted: pd.Series, actual_bad: pd.Series) -> dict[str, object]:
    predicted = predicted.fillna(False).astype(bool)
    actual_bad = actual_bad.fillna(False).astype(bool)
    tp = int((predicted & actual_bad).sum())
    fp = int((predicted & ~actual_bad).sum())
    fn = int((~predicted & actual_bad).sum())
    tn = int((~predicted & ~actual_bad).sum())
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        "precision": round(precision, 4), "recall": round(recall, 4),
        "f1": round(f1, 4),
    }


def _decision_metrics(frame: pd.DataFrame) -> dict[str, dict[str, object]]:
    actual_bad = frame["external_label"].eq("not_ok")
    return {
        "comparison_fail": _metric(
            frame["comparison_status"].eq("fail"), actual_bad,
        ),
        "comparison_not_pass": _metric(
            ~frame["comparison_status"].eq("pass"), actual_bad,
        ),
        "risk_high": _metric(frame["risk_level"].eq("high"), actual_bad),
        "risk_not_low": _metric(~frame["risk_level"].eq("low"), actual_bad),
    }


def calibrate(db_path: Path, output_dir: Path) -> dict:
    audit_rows = [item for path in _audit_paths() for item in _load_audit(path)]
    by_fingerprint: dict[tuple[str, ...], list[dict]] = defaultdict(list)
    seen = set()
    for item in audit_rows:
        identity = (item["fingerprint"], item["judge"], item["overall_verdict"])
        if identity in seen:
            continue
        seen.add(identity)
        by_fingerprint[item["fingerprint"]].append(item)

    rules = _load_rules(db_path)
    detail_rows = []
    for _, rule in rules.iterrows():
        judgments = by_fingerprint.get(rule["fingerprint"], [])
        family_verdicts = defaultdict(set)
        for judgment in judgments:
            family_verdicts[judgment["judge"]].add(judgment["overall_verdict"])
        stable = {
            family: next(iter(verdicts))
            for family, verdicts in family_verdicts.items()
            if len(verdicts) == 1
        }
        votes = set(stable.values())
        label = (
            next(iter(votes)) if len(votes) == 1
            else ("disagreement" if votes else "unmatched")
        )
        issues = sorted({issue for item in judgments for issue in item["issues"]})
        component_issues = sorted({
            issue for item in judgments for issue in item["component_issues"]
        })
        detail_rows.append({
            "rule_id": rule["rule_id"],
            "method": rule["method"],
            "source_sentence": rule["source_sentence"],
            "rule_text": rule["rule_text"],
            "external_label": label,
            "judge_families": "; ".join(sorted(stable)),
            "judge_issues": "; ".join(issues),
            "judge_component_issues": "; ".join(component_issues),
            "comparison_status": rule["comparison_status"],
            "risk_level": rule["risk_level"],
            "risk_score": rule["risk_score"],
            "det_flags": "; ".join(sorted(rule["det_flags"])),
            "det_failures": "; ".join(sorted(rule["det_failures"])),
        })
    details = pd.DataFrame(detail_rows)
    labelled = details[details["external_label"].isin(["ok", "not_ok"])].copy()
    actual_bad = labelled["external_label"].eq("not_ok")

    metrics = _decision_metrics(labelled)
    metrics_by_judge_group = {
        str(group): {
            "n": len(frame),
            "labels": {
                str(key): int(value)
                for key, value in frame["external_label"].value_counts().items()
            },
            "metrics": _decision_metrics(frame),
        }
        for group, frame in labelled.groupby("judge_families")
    }
    flags = Counter(
        flag
        for value in labelled["det_flags"]
        for flag in _tags(value)
    )
    flag_metrics = []
    for flag, support in flags.most_common():
        result = _metric(labelled["det_flags"].map(
            lambda value, name=flag: name in _tags(value)
        ), actual_bad)
        flag_metrics.append({"flag": flag, "support": support, **result})

    output_dir.mkdir(parents=True, exist_ok=True)
    details.to_excel(output_dir / "matched_rules.xlsx", index=False, engine="openpyxl")
    pd.DataFrame(flag_metrics).to_excel(
        output_dir / "flag_metrics.xlsx", index=False, engine="openpyxl",
    )
    report = {
        "database": str(db_path),
        "audit_files": len(_audit_paths()),
        "raw_external_rows": len(audit_rows),
        "rules": len(details),
        "labels": {
            str(key): int(value)
            for key, value in details["external_label"].value_counts().items()
        },
        "metrics": metrics,
        "metrics_by_judge_group": metrics_by_judge_group,
        "top_flag_metrics": flag_metrics,
    }
    (output_dir / "calibration.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8",
    )
    lines = [
        "# Deterministic semantic-check calibration",
        "",
        f"Matched stable labels: {len(labelled)}",
        f"Unmatched rules: {int((details['external_label'] == 'unmatched').sum())}",
        f"Judge disagreements: {int((details['external_label'] == 'disagreement').sum())}",
        "",
        "## Decision metrics",
        "",
        "| Decision | Precision | Recall | F1 | TP | FP | FN | TN |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name, item in metrics.items():
        lines.append(
            f"| `{name}` | {item['precision']:.3f} | {item['recall']:.3f} | "
            f"{item['f1']:.3f} | {item['tp']} | {item['fp']} | "
            f"{item['fn']} | {item['tn']} |"
        )
    lines.extend(["", "## Metrics by independent judge evidence", ""])
    for group, group_data in metrics_by_judge_group.items():
        lines.extend([
            f"### {group} (n={group_data['n']})", "",
            "| Decision | Precision | Recall | F1 |",
            "|---|---:|---:|---:|",
        ])
        for name, item in group_data["metrics"].items():
            lines.append(
                f"| `{name}` | {item['precision']:.3f} | "
                f"{item['recall']:.3f} | {item['f1']:.3f} |"
            )
        lines.append("")
    lines.extend([
        "", "## Flag metrics", "",
        "| Flag | Support | Precision | Recall | F1 |",
        "|---|---:|---:|---:|---:|",
    ])
    for item in flag_metrics:
        lines.append(
            f"| `{item['flag']}` | {item['support']} | "
            f"{item['precision']:.3f} | {item['recall']:.3f} | {item['f1']:.3f} |"
        )
    (output_dir / "calibration.md").write_text("\n".join(lines), encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    report = calibrate(args.db, args.output_dir)
    print(json.dumps({
        "labels": report["labels"],
        "metrics": report["metrics"],
        "output_dir": str(args.output_dir),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
