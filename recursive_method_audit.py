"""Run a versioned 10% LLM audit of the extractor and summarize repairs.

Each round is independent.  The script evaluates the current rules.sqlite,
writes the Grok row-level comments and a method-level repair report, then
stops.  Code changes are deliberately manual and must be followed by a new
round with a new seed.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sqlite3
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from verify_extractor_with_grok420nr import load_rows, stratified_sample


DEFAULT_DB = Path("rules.sqlite")
DEFAULT_ROOT = Path("out_verify/recursive_audit")
DEFAULT_SEED = 20260824


def rule_count(db_path: Path) -> int:
    with sqlite3.connect(db_path) as connection:
        return int(connection.execute("SELECT COUNT(*) FROM rules").fetchone()[0])


def split_issues(series: pd.Series) -> Counter:
    counts: Counter = Counter()
    for value in series.fillna(""):
        for issue in str(value).split("; "):
            if issue.strip():
                counts[issue.strip()] += 1
    return counts


def write_report(frame: pd.DataFrame, report_path: Path, manifest: dict) -> dict:
    rule_not_ok = frame[frame["grok420nr_verdict"] == "not_ok"]
    component_not_ok = frame[
        frame["grok420nr_component_verdict"] == "not_ok"
    ]
    parse_errors = frame[frame["grok420nr_verdict"] == "parse_error"]
    method_summary = []
    for method, group in frame.groupby("method", dropna=False):
        method_summary.append({
            "method": str(method),
            "rows": int(len(group)),
            "rule_not_ok": int((group["grok420nr_verdict"] == "not_ok").sum()),
            "component_not_ok": int((group["grok420nr_component_verdict"] == "not_ok").sum()),
            "parse_error": int((group["grok420nr_verdict"] == "parse_error").sum()),
        })

    summary = {
        "rows": int(len(frame)),
        "rule_not_ok": int(len(rule_not_ok)),
        "component_not_ok": int(len(component_not_ok)),
        "parse_error": int(len(parse_errors)),
        "rule_issue_counts": dict(split_issues(frame["grok420nr_issues"]).most_common()),
        "component_issue_counts": dict(split_issues(frame["grok420nr_component_issues"]).most_common()),
        "method_summary": method_summary,
        "repairs_needed": bool(len(rule_not_ok) or len(component_not_ok) or len(parse_errors)),
    }

    lines = [
        f"# Recursive extractor audit: round {manifest['round']}",
        "",
        f"- Database: `{manifest['db_path']}`",
        f"- Database rules: {manifest['database_rules']:,}",
        f"- Stratified sample: {manifest['sample_size']:,} ({manifest['fraction']:.1%})",
        f"- Seed: `{manifest['seed']}`",
        f"- Grok model: `grok/grok-4.20-0309-non-reasoning`",
        "",
        "## Decision",
        "",
        "**Repairs are needed.**" if summary["repairs_needed"] else "**No repairs were requested by the precheck.**",
        "",
        "The LLM result is an automated precheck, not a gold standard. A repair is accepted only after a deterministic regression test and a new audit round.",
        "",
        "## Method summary",
        "",
        "| Method | Rows | Rule not OK | Component not OK | Parse errors |",
        "|---|---:|---:|---:|---:|",
    ]
    for row in method_summary:
        lines.append(
            f"| {row['method']} | {row['rows']} | {row['rule_not_ok']} | "
            f"{row['component_not_ok']} | {row['parse_error']} |"
        )
    lines.extend(["", "## LLM issue counts", ""])
    for issue, count in summary["rule_issue_counts"].items():
        lines.append(f"- Rule: `{issue}` — {count}")
    for issue, count in summary["component_issue_counts"].items():
        lines.append(f"- Component: `{issue}` — {count}")

    lines.extend(["", "## Cases for repair review", ""])
    review = frame[
        (~frame["grok420nr_verdict"].isin(["ok", "local_ok"]))
        | (~frame["grok420nr_component_verdict"].isin(["ok", "local_ok"]))
    ]
    for _, row in review.iterrows():
        lines.extend([
            f"### {row['rule_id']} ({row['method']})",
            f"- Source: {row['source_sentence']}",
            f"- Rule: {row['rule_text']}",
            f"- Agent: {row['agent']} | Condition: {row['condition']} | Action: {row['action']} | Type: {row['modal_type']}",
            f"- Rule verdict: {row['grok420nr_verdict']} — {row['grok420nr_issues']} — {row['grok420nr_reason']}",
            f"- Component verdict: {row['grok420nr_component_verdict']} — {row['grok420nr_component_issues']} — {row['grok420nr_component_reason']}",
            "",
        ])
    report_path.write_text("\n".join(lines), encoding="utf-8")
    return summary


def normalize_verifier_columns(frame: pd.DataFrame, verifier: str) -> pd.DataFrame:
    """Map verifier-specific result columns to the report's stable schema."""
    if verifier == "xai":
        return frame.rename(columns={
            "xai_verdict": "grok420nr_verdict",
            "xai_issues": "grok420nr_issues",
            "xai_reason": "grok420nr_reason",
            "xai_component_verdict": "grok420nr_component_verdict",
            "xai_component_issues": "grok420nr_component_issues",
            "xai_component_reason": "grok420nr_component_reason",
        })
    return frame


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db-path", type=Path, default=DEFAULT_DB)
    parser.add_argument("--output-root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--round", type=int, required=True, help="audit round number")
    parser.add_argument("--fraction", type=float, default=0.10)
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--concurrency", type=int, default=12)
    parser.add_argument("--verifier", choices=("cloudflare", "xai"),
                        default="cloudflare")
    parser.add_argument("--run", action="store_true", help="call the Grok API; without this, only print the planned sample")
    return parser.parse_args()


def prepare_extractor_sample(db_path: Path, sample_size: int,
                             seed: int, round_dir: Path) -> Path:
    """Build input from sampled source sentences, not whole web-page blobs."""
    old_rules = load_rows(db_path)
    sampled_rules = stratified_sample(old_rules, sample_size, seed)
    source = sampled_rules[["id", "source_sentence"]].copy()
    source = source.rename(columns={"source_sentence": "original"})
    source["original"] = source["original"].fillna("").astype(str)
    source = source[source["original"].str.len() >= 15]
    source = source.drop_duplicates(subset=["original"], keep="first")
    source["fixed_rule"] = ""
    sample = source[["original", "fixed_rule"]].reset_index(drop=True)
    sample_path = round_dir / "extractor_input_sample.xlsx"
    sample.to_excel(sample_path, index=False, engine="openpyxl")
    (round_dir / "sample_source_row_ids.json").write_text(
        json.dumps({
            "sampled_rule_rows": int(len(sampled_rules)),
            "source_rows": int(len(sample)),
            "unique_source_sentences": int(source["original"].nunique()),
        }, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return sample_path


def main() -> int:
    args = parse_args()
    if not args.db_path.exists():
        print(f"Database does not exist: {args.db_path}", file=sys.stderr)
        return 2
    if not 0 < args.fraction <= 1:
        print("--fraction must be in (0, 1]", file=sys.stderr)
        return 2
    if args.round < 1:
        print("--round must be positive", file=sys.stderr)
        return 2

    total = rule_count(args.db_path)
    sample_size = min(total, max(1, math.ceil(total * args.fraction)))
    seed = args.seed if args.seed is not None else DEFAULT_SEED + args.round - 1
    round_dir = args.output_root / f"round_{args.round:02d}"
    round_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "round": args.round,
        "db_path": str(args.db_path),
        "database_rules": total,
        "fraction": args.fraction,
        "sample_size": sample_size,
        "seed": seed,
        "concurrency": args.concurrency,
        "status": "planned" if not args.run else "running",
    }
    (round_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"[recursive-audit] round={args.round} rules={total} sample={sample_size} seed={seed}")
    if not args.run:
        print("[recursive-audit] Dry run only. Add --run to call Grok.")
        return 0

    try:
        sample_input = prepare_extractor_sample(
            args.db_path, sample_size, seed, round_dir
        )
    except Exception as exc:
        print(f"[recursive-audit] Could not prepare extractor sample: {exc}", file=sys.stderr)
        return 2

    extracted_db = round_dir / "extracted_rules.sqlite"
    extractor_output = round_dir / "extractor_output"
    extractor_env = os.environ.copy()
    extractor_env.update({
        "RULE_EXTRACTOR_INPUT_XLSX": str(sample_input),
        "RULE_EXTRACTOR_OUTPUT_DIR": str(extractor_output),
        "RULE_EXTRACTOR_SQLITE_PATH": str(extracted_db),
    })
    print(f"[recursive-audit] Extracting sampled source rows to {extracted_db}")
    extracted = subprocess.run(
        [sys.executable, "rule_extractor.py"], env=extractor_env, check=False
    )
    if extracted.returncode != 0 or not extracted_db.exists():
        print("[recursive-audit] Sample extraction failed", file=sys.stderr)
        return extracted.returncode or 2

    command = [
        sys.executable,
        "verify_extractor_with_grok420nr.py",
        "--db-path", str(extracted_db),
        "--cache-path", str(round_dir / "grok420nr_cache.jsonl"),
        "--output-xlsx", str(round_dir / "grok420nr_precheck.xlsx"),
        "--n", str(sample_size),
        "--seed", str(seed),
        "--concurrency", str(args.concurrency),
    ]
    if args.verifier == "xai":
        command[1] = "verify_extractor_with_xai_direct.py"
    completed = subprocess.run(command, check=False)
    if completed.returncode != 0:
        manifest["status"] = "precheck_failed"
        manifest["precheck_exit_code"] = completed.returncode
        (round_dir / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return completed.returncode

    output = round_dir / "grok420nr_precheck.xlsx"
    frame = normalize_verifier_columns(pd.read_excel(output), args.verifier)
    summary = write_report(frame, round_dir / "repair_report.md", manifest)
    manifest.update({"status": "complete", "summary": summary})
    (round_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"[recursive-audit] repairs_needed={summary['repairs_needed']}")
    print(f"[recursive-audit] report={round_dir / 'repair_report.md'}")
    return 1 if summary["repairs_needed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
