#!/usr/bin/env python3
"""
Convert fixed_rule column from Excel to structured Prolog using OpenAI Batch API.
Based on verify_fix_reverify_batches.py approach.
"""

import json
import re
import time
import hashlib
from pathlib import Path
from typing import Dict, Any

import pandas as pd
from openai import OpenAI

# =========================
# CONFIG
# =========================
INPUT_XLSX = "out_verify/master_rules_table_claude_verified.xlsx"
RULE_COLUMN = "fixed_rule"

OUTPUT_DIR = Path("prolog_out")
OUTPUT_PL = OUTPUT_DIR / "rules_v2.pl"
OUTPUT_JSONL = OUTPUT_DIR / "grounded_rules.jsonl"
BATCH_INPUT_JSONL = OUTPUT_DIR / "batch_input.jsonl"
BATCH_OUTPUT_JSONL = OUTPUT_DIR / "batch_output.jsonl"
MODULE_NAME = "rules"

MODEL = "gpt-4o-mini"
BATCH_MAX_ROWS = 50  # rows per batch file chunk
REUSE_OUTPUTS = True  # skip if output already exists

# For testing: set to small number, None for all
MAX_ROWS = None

client = OpenAI()

# =========================
# SYSTEM PROMPT
# =========================
SYSTEM_PROMPT = """You are a logic programming expert. Convert natural language IF-THEN-ELSE rules into structured Prolog predicates.

IMPORTANT: The input may contain MULTIPLE separate IF-THEN-ELSE rules separated by semicolons or periods.
Parse ALL rules in the input.

For each rule, extract:
1. CONDITIONS (IF part): List of atomic conditions
2. ACTION (THEN part): The action/conclusion when conditions are met
3. ALTERNATIVE (ELSE part): The action when conditions are NOT met (if present)

Create SHORT, MEANINGFUL predicate names (2-4 words max, snake_case).
Identify ENTITIES/VARIABLES in the rule (Facility, Person, Chemical, etc.).

Return JSON object:
{
  "rules": [
    {
      "rule_index": 0,
      "conditions": [{"predicate": "short_name", "args": ["Entity"]}],
      "action": {"predicate": "short_name", "args": ["Entity"]},
      "alternative": {"predicate": "short_name", "args": ["Entity"]} or null,
      "domain": "environmental|safety|compliance|procedure|other"
    }
  ]
}

IMPORTANT:
- Predicate names should be SHORT (e.g., "is_area_source", "requires_permit", "notify_epa")
- Use PascalCase for variables/entities (Facility, Chemical, Person)
- Extract the ESSENCE of the condition/action, not the full text
- Parse EVERY IF-THEN-ELSE in the input, not just the first one
- If a rule is malformed, include "error": "reason" for that rule"""


# =========================
# Helpers
# =========================
def make_batch_id(row_idx: int, original_text: str) -> str:
    txt = original_text if isinstance(original_text, str) else ""
    h = hashlib.sha1(txt.encode("utf-8")).hexdigest()[:6]
    return f"PL_{row_idx:05d}_{h}"


def build_request_payload(batch_id: str, rule_text: str) -> dict:
    """Build a single request for batch API."""
    # Truncate very long texts
    text = rule_text[:8000] if len(rule_text) > 8000 else rule_text

    return {
        "custom_id": batch_id,
        "method": "POST",
        "url": "/v1/chat/completions",
        "body": {
            "model": MODEL,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": f"Parse ALL IF-THEN-ELSE rules into Prolog predicates:\n\n{text}"}
            ],
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
            "max_tokens": 4096
        }
    }


def write_batch_input(rows: list, out_path: Path):
    """Write JSONL batch input file."""
    lines = []
    for row_idx, rule_text in rows:
        batch_id = make_batch_id(row_idx, rule_text)
        payload = build_request_payload(batch_id, rule_text)
        lines.append(json.dumps(payload, ensure_ascii=False))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"[batch] Wrote {len(lines)} requests to {out_path.name}", flush=True)


def submit_batch(input_file: Path) -> dict:
    """Submit batch to OpenAI API."""
    print(f"[batch] Uploading {input_file.name}...", flush=True)
    up = client.files.create(file=open(input_file, "rb"), purpose="batch")
    print(f"[batch] File uploaded: {up.id}", flush=True)

    batch = client.batches.create(
        input_file_id=up.id,
        endpoint="/v1/chat/completions",
        completion_window="24h",
    )
    print(f"[batch] Batch created: {batch.id}", flush=True)
    return batch


def wait_batch(batch_id: str) -> dict:
    """Wait for batch to complete."""
    while True:
        info = client.batches.retrieve(batch_id)
        status = info.status
        completed = info.request_counts.completed if info.request_counts else 0
        total = info.request_counts.total if info.request_counts else 0

        print(f"[batch] {batch_id} status={status} ({completed}/{total})", flush=True)

        if status in {"completed", "failed", "cancelled", "expired"}:
            return info
        time.sleep(10)


def download_batch_output(batch_info, out_path: Path) -> bool:
    """Download batch output file."""
    out_id = batch_info.output_file_id
    if not out_id:
        print(f"[batch] No output file ID!", flush=True)
        return False

    print(f"[batch] Downloading output {out_id}...", flush=True)
    content = client.files.content(out_id).text
    out_path.write_text(content, encoding="utf-8")
    print(f"[batch] Saved to {out_path.name}", flush=True)
    return True


def parse_batch_output(out_path: Path) -> Dict[str, Any]:
    """Parse batch output JSONL."""
    results = {}
    with out_path.open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            obj = json.loads(line)
            custom_id = obj.get("custom_id")
            try:
                msg = obj["response"]["body"]["choices"][0]["message"]["content"]
                parsed = json.loads(msg)
                results[custom_id] = parsed
            except Exception as e:
                results[custom_id] = {"error": str(e)}
    return results


def normalize_predicate(name: str) -> str:
    """Ensure predicate name is valid Prolog atom."""
    name = name.strip().lower()
    name = re.sub(r"[^a-z0-9_]", "_", name)
    name = re.sub(r"_+", "_", name)
    name = name.strip("_")
    if name and not name[0].isalpha():
        name = "p_" + name
    if len(name) > 50:
        name = name[:50]
    return name or "unknown"


def normalize_arg(arg: str) -> str:
    """Ensure argument is valid Prolog variable or atom."""
    arg = str(arg).strip()
    if arg and arg[0].isupper():
        return re.sub(r"[^A-Za-z0-9_]", "", arg)
    return f"'{arg}'" if arg else "_"


def format_predicate(pred: dict) -> str:
    """Format a predicate dict as Prolog term."""
    name = normalize_predicate(pred.get("predicate", "unknown"))
    args = pred.get("args", [])
    if not args:
        return f"{name}"
    formatted_args = ", ".join(normalize_arg(a) for a in args)
    return f"{name}({formatted_args})"


def generate_prolog_clauses(all_results: Dict[str, Any], row_mapping: Dict[str, int]) -> tuple:
    """Generate Prolog clauses from parsed results."""
    clauses = []
    exports = set()
    stats = {"total_rules": 0, "errors": 0, "skipped": 0}
    jsonl_lines = []

    for batch_id, result in sorted(all_results.items(), key=lambda x: row_mapping.get(x[0], 0)):
        row_id = row_mapping.get(batch_id, "?")

        if "error" in result:
            clauses.append(f"% ERROR in row {row_id}: {result['error']}")
            stats["errors"] += 1
            jsonl_lines.append(json.dumps({"row_id": row_id, "error": result["error"]}, ensure_ascii=False))
            continue

        rules = result.get("rules", [])
        if not rules:
            continue

        clauses.append(f"% === Row {row_id} ({len(rules)} rules) ===")
        jsonl_lines.append(json.dumps({"row_id": row_id, "rules": rules}, ensure_ascii=False))

        for rule in rules:
            rule_idx = rule.get("rule_index", 0)
            rule_id_full = f"{row_id}.{rule_idx}"

            if "error" in rule:
                clauses.append(f"% ERROR in rule {rule_id_full}: {rule['error']}")
                stats["errors"] += 1
                continue

            conditions = rule.get("conditions", [])
            action = rule.get("action")
            alternative = rule.get("alternative")
            domain = rule.get("domain", "other")

            if not action:
                clauses.append(f"% SKIP rule {rule_id_full}: no action defined")
                stats["skipped"] += 1
                continue

            stats["total_rules"] += 1
            clauses.append(f"% Rule {rule_id_full} (domain: {domain})")

            # Format head (THEN part)
            head = format_predicate(action)
            head_name = normalize_predicate(action.get("predicate", "unknown"))
            head_arity = len(action.get("args", []))
            exports.add(f"{head_name}/{head_arity}")

            # Format body (IF part)
            if conditions:
                body_parts = [format_predicate(c) for c in conditions]
                body = ", ".join(body_parts)
                clauses.append(f"{head} :- {body}.")
            else:
                clauses.append(f"{head}.")

            # Handle ELSE
            if alternative:
                else_head = format_predicate(alternative)
                else_name = normalize_predicate(alternative.get("predicate", "unknown"))
                else_arity = len(alternative.get("args", []))
                exports.add(f"{else_name}/{else_arity}")

                if conditions:
                    neg_body = ", ".join(f"\\+ {format_predicate(c)}" for c in conditions)
                    clauses.append(f"{else_head} :- {neg_body}.")
                else:
                    clauses.append(f"{else_head}.")

        clauses.append("")

    return clauses, exports, stats, jsonl_lines


# =========================
# MAIN
# =========================
def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    # Load data
    print(f"[prolog-batch] Loading {INPUT_XLSX}...", flush=True)
    df = pd.read_excel(INPUT_XLSX, engine="openpyxl")

    # Get valid rows
    rows = []
    for idx, row in df.iterrows():
        rule_text = str(row.get(RULE_COLUMN, "")).strip()
        if rule_text and rule_text.lower() not in ("nan", "null", ""):
            rows.append((idx, rule_text))

    if MAX_ROWS:
        rows = rows[:MAX_ROWS]
        print(f"[prolog-batch] TEST MODE: {MAX_ROWS} rows", flush=True)

    total_ifs = sum(len(re.findall(r'\bIF\b', r[1], re.IGNORECASE)) for r in rows)
    print(f"[prolog-batch] {len(rows)} rows with ~{total_ifs} rules", flush=True)

    # Create batch_id -> row_idx mapping
    row_mapping = {make_batch_id(idx, text): idx for idx, text in rows}

    # Process in chunks
    all_results = {}
    total_chunks = (len(rows) + BATCH_MAX_ROWS - 1) // BATCH_MAX_ROWS

    for chunk_idx in range(total_chunks):
        start = chunk_idx * BATCH_MAX_ROWS
        end = min(start + BATCH_MAX_ROWS, len(rows))
        chunk = rows[start:end]

        chunk_input = OUTPUT_DIR / f"batch_input_{chunk_idx:03d}.jsonl"
        chunk_output = OUTPUT_DIR / f"batch_output_{chunk_idx:03d}.jsonl"

        print(f"\n[prolog-batch] Chunk {chunk_idx+1}/{total_chunks} (rows {start}-{end-1})", flush=True)

        if REUSE_OUTPUTS and chunk_output.exists():
            print(f"[batch] Reusing existing {chunk_output.name}", flush=True)
            results = parse_batch_output(chunk_output)
        else:
            write_batch_input(chunk, chunk_input)
            batch = submit_batch(chunk_input)
            info = wait_batch(batch.id)

            if info.status != "completed":
                print(f"[batch] FAILED: {info.status}", flush=True)
                for row_idx, _ in chunk:
                    bid = make_batch_id(row_idx, rows[row_idx][1] if row_idx < len(rows) else "")
                    all_results[bid] = {"error": f"batch {info.status}"}
                continue

            if not download_batch_output(info, chunk_output):
                continue

            results = parse_batch_output(chunk_output)

        all_results.update(results)

    # Generate Prolog
    print(f"\n[prolog-batch] Generating Prolog from {len(all_results)} results...", flush=True)
    clauses, exports, stats, jsonl_lines = generate_prolog_clauses(all_results, row_mapping)

    # Save grounded_rules.jsonl
    OUTPUT_JSONL.write_text("\n".join(jsonl_lines), encoding="utf-8")
    print(f"[prolog-batch] Saved {OUTPUT_JSONL}", flush=True)

    # Write Prolog file
    with OUTPUT_PL.open("w", encoding="utf-8") as f:
        f.write(f"% Auto-generated Prolog rules from {INPUT_XLSX}\n")
        f.write(f"% Generated using {MODEL} (Batch API)\n")
        f.write(f"% Source rows: {len(rows)}\n")
        f.write(f"% Total rules extracted: {stats['total_rules']}\n")
        f.write(f"% Errors: {stats['errors']}, Skipped: {stats['skipped']}\n\n")

        f.write(f":- module({MODULE_NAME}, [\n")
        f.write(",\n".join(f"    {e}" for e in sorted(exports)))
        f.write("\n]).\n\n")

        for clause in clauses:
            f.write(clause + "\n")

    print(f"[prolog-batch] Saved {OUTPUT_PL}", flush=True)

    print(f"\n[prolog-batch] SUMMARY:", flush=True)
    print(f"  - Source rows: {len(rows)}", flush=True)
    print(f"  - Estimated IF statements: {total_ifs}", flush=True)
    print(f"  - Rules extracted: {stats['total_rules']}", flush=True)
    print(f"  - Errors: {stats['errors']}", flush=True)
    print(f"  - Skipped: {stats['skipped']}", flush=True)
    print(f"  - Unique predicates: {len(exports)}", flush=True)


if __name__ == "__main__":
    main()
