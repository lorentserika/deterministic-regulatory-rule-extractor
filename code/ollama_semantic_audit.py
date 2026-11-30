#!/usr/bin/env python3
"""Local semantic audit of extracted rules through the Ollama API."""

from __future__ import annotations

import argparse
import json
import sqlite3
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import pandas as pd

from gemma_kimi_semantic_pipeline import (
    JUDGE_SCHEMA_VERSION,
    KIMI_JUDGE_PROMPT,
    KIMI_JUDGE_SCHEMA,
    normalize_judge_result,
    validate_judge_result,
)
from verify_extractor_with_grok420nr import (
    _cell_text,
    load_rows,
    local_span_precheck,
    parse_json_reply,
)


OLLAMA_JUDGE_PROMPT = KIMI_JUDGE_PROMPT + """

Consistency requirements:
- Decide source_normative before judging RULE. Use non_normative_source only
  when source_normative=no and SOURCE expresses no norm at all. Never use it
  when SOURCE contains a genuine obligation, permission, prohibition,
  recommendation, exemption, directive, or constitutive relation.
- A bare IF/THEN relation is not automatically normative. Distinguish legal
  applicability or a directive consequence from prediction and causation.
- A statute, regulation or order that says an addressee must act remains
  normative even when the sentence describes what that instrument requires.
- If SOURCE has an activating condition that RULE or CONDITION omits, set
  verdict=not_ok, component_ok.condition=false, and include condition_missing in
  component_issues. Do not call that source non-normative.
- If an extracted component has the wrong boundary, set its component_ok value
  to false and name that component in component_issues.
- A not_ok verdict must be supported by at least one issue or one false
  component_ok value. Keep verdict, issues, reason, component_ok and
  component_issues mutually consistent.

Semantic reading requirements:
- Interpret may, may not, can, need and should from the clause meaning, not from
  the modal word alone. Physical possibility, prediction, automatic behavior,
  personal need and uncertainty are descriptive rather than deontic.
- "Forest may not return" is an uncertain prediction, not a prohibition.
  "Your request should automatically be accepted" is an expectation, not a
  recommendation. "I need to increase storage" reports a need, not a command.
- A regulation saying an addressee must act, an imperative instruction, and an
  assigned permission or responsibility are normative.
- Do not mark a rule ok merely because it repeats source words. A lost date,
  activating condition, object, recipient, coordinated action or negation is a
  semantic error. Likewise, changing "an Act requires development" into
  "development must perform an action" changes the predicate-argument roles.
- Judge normative force separately from extraction quality: a normative source
  can still produce a not_ok rule, and a non-normative source must produce
  source_normative=no regardless of textual overlap.
"""


def row_content(row):
    return (
        f"SOURCE:\n<<<{_cell_text(row.source_sentence)}>>>\n"
        f"RULE:\n<<<{_cell_text(row.rule_text)}>>>\n"
        f"AGENT: <<<{_cell_text(row.agent)}>>>\n"
        f"CONDITION: <<<{_cell_text(row.condition)}>>>\n"
        f"ACTION: <<<{_cell_text(row.action)}>>>\n"
        f"MODAL_TYPE: <<<{_cell_text(row.modal_type)}>>>"
    )


def call_ollama(base_url, model, row, timeout, num_ctx):
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": OLLAMA_JUDGE_PROMPT},
            {"role": "user", "content": row_content(row)},
        ],
        "stream": False,
        "think": False,
        "format": KIMI_JUDGE_SCHEMA,
        "keep_alive": "30m",
        "options": {"temperature": 0, "num_ctx": num_ctx},
    }
    request = Request(
        base_url.rstrip("/") + "/api/chat",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    started = time.monotonic()
    with urlopen(request, timeout=timeout) as response:
        body = json.loads(response.read().decode("utf-8"))
    raw = str(body.get("message", {}).get("content", ""))
    result = parse_json_reply(raw)
    result["_parse_ok"] = True
    result["_elapsed_seconds"] = round(time.monotonic() - started, 3)
    result["_prompt_tokens"] = int(body.get("prompt_eval_count", 0) or 0)
    result["_completion_tokens"] = int(body.get("eval_count", 0) or 0)
    eval_duration = int(body.get("eval_duration", 0) or 0)
    tokens_per_second = (
        result["_completion_tokens"] / (eval_duration / 1_000_000_000)
        if eval_duration else 0.0
    )
    result["_tokens_per_second"] = round(tokens_per_second, 3)
    return result


def load_cache(path):
    cached = {}
    if not path.exists():
        return cached
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        result = item.get("result", {})
        if (result.get("_parse_ok")
                and result.get("_judge_schema_version") == JUDGE_SCHEMA_VERSION):
            try:
                normalized = normalize_result(result)
                validate_result(normalized)
            except ValueError:
                continue
            cached[str(item["rule_id"])] = normalized
    return cached


def normalize_result(result):
    """Normalize fields and materialize schema-implied issue tags."""
    normalized = normalize_judge_result(result)
    if normalized.get("source_normative") == "no":
        issues = list(normalized.get("issues") or [])
        if "non_normative_source" not in issues:
            issues.append("non_normative_source")
        normalized["issues"] = issues
        normalized["verdict"] = "not_ok"
    return normalized


def validate_result(result):
    return validate_judge_result(result)


def load_quality_risks(db_path):
    con = sqlite3.connect(str(db_path))
    try:
        exists = con.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' "
            "AND name='rule_quality_risks'"
        ).fetchone()
        if not exists:
            return {}
        columns = {
            str(row[1]) for row in con.execute(
                "PRAGMA table_info(rule_quality_risks)"
            )
        }
        comparison_select = (
            "comparison_status" if "comparison_status" in columns
            else "NULL AS comparison_status"
        )
        return {
            str(rule_id): {
                "risk_level": level,
                "risk_score": score,
                "manual_review_required": bool(review),
                "flags": json.loads(flags_json or "[]"),
                "comparison_status": comparison_status,
            }
            for rule_id, level, score, review, flags_json, comparison_status in con.execute(
                "SELECT rule_id, risk_level, risk_score, "
                f"manual_review_required, flags_json, {comparison_select} "
                "FROM rule_quality_risks"
            )
        }
    finally:
        con.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db-path", type=Path, default=Path("rules.sqlite"))
    parser.add_argument("--output-dir", type=Path,
                        default=Path("out_verify/ollama_qwen_semantic"))
    parser.add_argument("--model", default="qwen3:8b")
    parser.add_argument("--base-url", default="http://127.0.0.1:11434")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--num-ctx", type=int, default=8192)
    parser.add_argument("--concurrency", type=int, default=1)
    parser.add_argument(
        "--rule-ids-xlsx", type=Path,
        help="Optional workbook whose annotation sheet contains rule_id values.",
    )
    args = parser.parse_args()
    if args.concurrency < 1:
        parser.error("--concurrency must be at least 1")

    rows = list(load_rows(args.db_path).itertuples())
    if args.rule_ids_xlsx:
        selection = pd.read_excel(
            args.rule_ids_xlsx, sheet_name="annotation", usecols=["rule_id"],
        )
        selected_ids = [str(int(value)) for value in selection["rule_id"]]
        by_id = {str(row.id): row for row in rows}
        missing = [rule_id for rule_id in selected_ids if rule_id not in by_id]
        if missing:
            parser.error(
                f"{len(missing)} selected rule IDs are absent from --db-path"
            )
        rows = [by_id[rule_id] for rule_id in selected_ids]
    quality_risks = load_quality_risks(args.db_path)
    if args.offset:
        rows = rows[args.offset:]
    if args.limit:
        rows = rows[:args.limit]
    args.output_dir.mkdir(parents=True, exist_ok=True)
    cache_path = args.output_dir / "ollama_judge_cache.jsonl"
    cached = load_cache(cache_path)
    rejected = {}
    todo = [row for row in rows if str(row.id) not in cached]
    print(f"[ollama-audit] model={args.model} rows={len(rows)} "
          f"cached={len(cached)} todo={len(todo)} "
          f"concurrency={args.concurrency} num_ctx={args.num_ctx}", flush=True)

    run_started = time.monotonic()
    with cache_path.open("a", encoding="utf-8") as handle:
        with ThreadPoolExecutor(max_workers=args.concurrency) as executor:
            futures = {
                executor.submit(
                    call_ollama, args.base_url, args.model, row,
                    args.timeout, args.num_ctx): row
                for row in todo
            }
            for index, future in enumerate(as_completed(futures), 1):
                row = futures[future]
                try:
                    raw_result = future.result()
                except (HTTPError, URLError, TimeoutError, ValueError,
                        json.JSONDecodeError, OSError) as exc:
                    result = {"_parse_ok": False, "_error": str(exc)[:500]}
                    rejected[str(row.id)] = result
                    print(f"[ollama-audit] rule={row.id} error={str(exc)[:240]}",
                          flush=True)
                else:
                    try:
                        result = normalize_result(raw_result)
                        validate_result(result)
                        result["_judge_schema_version"] = JUDGE_SCHEMA_VERSION
                    except ValueError as exc:
                        result = {
                            "_parse_ok": False,
                            "_validation_error": True,
                            "_error": str(exc)[:500],
                        }
                        rejected[str(row.id)] = result
                        print(f"[ollama-audit] rule={row.id} validation_error="
                              f"{str(exc)[:240]}", flush=True)
                if result.get("_parse_ok"):
                    cached[str(row.id)] = result
                elif str(row.id) not in rejected:
                    result = {
                        "_parse_ok": False,
                        "_error": str(result.get("_error") or "unknown error")[:500],
                    }
                    rejected[str(row.id)] = result
                handle.write(json.dumps(
                    {"rule_id": str(row.id), "result": result},
                    ensure_ascii=False) + "\n")
                handle.flush()
                print(f"[ollama-audit] {index}/{len(todo)} rule={row.id} "
                      f"verdict={result.get('verdict', 'error')} "
                      f"seconds={result.get('_elapsed_seconds', 0)} "
                      f"tok_s={result.get('_tokens_per_second', 0)}", flush=True)

    output = []
    for row in rows:
        result = cached.get(str(row.id), rejected.get(str(row.id), {}))
        component_ok = result.get("component_ok", {})
        quality = quality_risks.get(str(row.id), {})
        output.append({
            "rule_id": str(row.id),
            "method": _cell_text(row.method),
            "source_sentence": _cell_text(row.source_sentence),
            "rule_text": _cell_text(row.rule_text),
            "agent": _cell_text(row.agent),
            "condition": _cell_text(row.condition),
            "action": _cell_text(row.action),
            "modal_type": _cell_text(row.modal_type),
            "deterministic_risk_level": quality.get("risk_level"),
            "deterministic_risk_score": quality.get("risk_score"),
            "manual_review_required": quality.get("manual_review_required"),
            "deterministic_risk_flags": "; ".join(
                map(str, quality.get("flags", []))),
            "semantic_comparison_status": quality.get("comparison_status"),
            "heuristic_issues": "; ".join(local_span_precheck((
                str(row.id), _cell_text(row.method), _cell_text(row.source_sentence),
                _cell_text(row.rule_text), _cell_text(row.agent),
                _cell_text(row.condition), _cell_text(row.action),
                _cell_text(row.modal_type)))),
            "judge_model": args.model,
            "judge_schema_version": result.get("_judge_schema_version", ""),
            "source_normative": result.get("source_normative", "parse_error"),
            "normativity_reason": _cell_text(result.get("normativity_reason")),
            "judge_verdict": result.get(
                "verdict",
                "validation_error" if result.get("_validation_error")
                else "parse_error",
            ),
            "judge_validation_error": result.get("_error", ""),
            "judge_issues": "; ".join(map(str, result.get("issues", []))),
            "judge_reason": _cell_text(result.get("reason")),
            "judge_confidence": _cell_text(result.get("confidence")),
            "agent_ok": component_ok.get("agent"),
            "condition_ok": component_ok.get("condition"),
            "action_ok": component_ok.get("action"),
            "modal_type_ok": component_ok.get("modal_type"),
            "elapsed_seconds": result.get("_elapsed_seconds"),
            "tokens_per_second": result.get("_tokens_per_second"),
        })
    out = args.output_dir / "ollama_semantic_audit.xlsx"
    pd.DataFrame(output).to_excel(out, index=False, engine="openpyxl")
    ok = sum(item.get("verdict") == "ok" for item in cached.values())
    not_ok = sum(item.get("verdict") == "not_ok" for item in cached.values())
    normative = Counter(
        str(item.get("source_normative") or "parse_error")
        for item in cached.values()
    )
    wall_seconds = round(time.monotonic() - run_started, 3)
    print(f"[ollama-audit] parsed={len(cached)} ok={ok} not_ok={not_ok} "
          f"validation_errors={sum(bool(item.get('_validation_error')) for item in rejected.values())} "
          f"source_normative={dict(normative)} wall_seconds={wall_seconds} "
          f"saved={out}", flush=True)


if __name__ == "__main__":
    main()
