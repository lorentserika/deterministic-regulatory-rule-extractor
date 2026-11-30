#!/usr/bin/env python3
"""
Retry Claude verification for rows that failed (API errors).
- Reads the existing claude_verified Excel
- Processes ONLY rows where claude_status='error' or is missing
- Updates the same file with new results
"""
import json
import time
import hashlib
from pathlib import Path
from typing import Dict, Any

import pandas as pd

try:
    import openpyxl  # noqa: F401
except ImportError as err:
    raise SystemExit("Install openpyxl: python -m pip install openpyxl") from err

import anthropic

# =========================
# CONFIG
# =========================
MODEL = "claude-sonnet-4-6"  # v2 (03.07.2026): claude-sonnet-4-20250514 on aegunud

# Use the existing claude_verified file as both input and output
INPUT_XLSX = "out_verify/master_rules_table_claude_verified.xlsx"
OUTPUT_XLSX = "out_verify/master_rules_table_claude_verified.xlsx"
OUTPUT_JSONL_DIR = "out_verify/claude_outputs_retry"
BATCH_MAX_ROWS = 20

EXCEL_CELL_LIMIT = 32767

client = anthropic.Anthropic()


# =========================
# Helpers
# =========================
def normalize_cell(val):
    if not isinstance(val, str):
        return val
    txt = " ".join(val.replace("\r", " ").replace("\n", " ").split())
    if len(txt) > EXCEL_CELL_LIMIT:
        txt = txt[:EXCEL_CELL_LIMIT - 3] + "..."
    return txt


def issues_to_str(issues: list) -> str:
    """Convert issues list to string, handling both str and dict items."""
    if not issues:
        return ""
    result = []
    for item in issues:
        if isinstance(item, str):
            result.append(item)
        elif isinstance(item, dict):
            result.append(json.dumps(item, ensure_ascii=False))
        else:
            result.append(str(item))
    return "; ".join(result)


def make_batch_id(row_idx: int, original_text: str) -> str:
    txt = original_text if isinstance(original_text, str) else ""
    h = hashlib.sha1(txt.encode("utf-8")).hexdigest()[:6]
    return f"CVR_{row_idx:05d}_{h}"


def call_claude(original_text: str, original_rule: str, fixed_rule: str) -> dict:
    """Call Claude API to verify a fixed rule."""
    system_prompt = """You are an independent verifier of decision rules.
You will receive:
1. ORIGINAL text (source document)
2. ORIGINAL_RULE (the initial rule extracted)
3. FIXED_RULE (a corrected version of the rule)

Your task:
1. Verify if FIXED_RULE has correct structure (IF ... THEN ... ELSE ...)
2. Verify if FIXED_RULE is semantically supported by ORIGINAL text
3. Compare FIXED_RULE to ORIGINAL_RULE - is it an improvement?
4. If FIXED_RULE still has issues, propose your own correction

Return JSON only:
{
  "claude_structure_ok": true|false,
  "claude_semantic_ok": true|false,
  "claude_issues": ["list of issues found"],
  "is_improvement": true|false,
  "improvement_notes": "explanation of why it is or isn't an improvement",
  "claude_fixed_rule": "your corrected rule if needed, or NULL if FIXED_RULE is good",
  "confidence": "high|medium|low"
}"""

    user_content = f"""ORIGINAL:
<<<
{original_text}
>>>

ORIGINAL_RULE:
<<<
{original_rule}
>>>

FIXED_RULE:
<<<
{fixed_rule}
>>>

Return JSON only."""

    try:
        response = client.messages.create(
            model=MODEL,
            max_tokens=2000,
            messages=[
                {"role": "user", "content": user_content}
            ],
            system=system_prompt
        )
        content = response.content[0].text
        # Try to parse JSON from response
        if "```json" in content:
            content = content.split("```json")[1].split("```")[0]
        elif "```" in content:
            content = content.split("```")[1].split("```")[0]
        return json.loads(content.strip())
    except json.JSONDecodeError as e:
        return {"error": f"JSON parse error: {e}", "raw_response": content}
    except Exception as e:
        return {"error": str(e)}


def process_rows(rows_df: pd.DataFrame, output_dir: Path) -> Dict[int, Any]:
    """Process rows and call Claude API."""
    results = {}
    output_lines = []

    output_file = output_dir / "claude_retry_output.jsonl"

    for idx, row in rows_df.iterrows():
        batch_id = make_batch_id(idx, str(row.get("original", "")))

        original_text = str(row.get("original", "")).strip()
        original_rule = str(row.get("rules", "")).strip()
        fixed_rule = str(row.get("fixed_rule", "")).strip()

        # If no fixed rule, use original rule
        if not fixed_rule or fixed_rule == "NULL" or fixed_rule == "nan":
            fixed_rule = original_rule

        print(f"[claude-retry] Processing row {idx} ({batch_id})...")
        result = call_claude(original_text, original_rule, fixed_rule)
        results[idx] = result

        output_lines.append(json.dumps({
            "row_index": idx,
            "batch_id": batch_id,
            "result": result
        }, ensure_ascii=False))

        # Small delay to avoid rate limits
        time.sleep(0.5)

    # Save results to file
    output_dir.mkdir(parents=True, exist_ok=True)
    output_file.write_text("\n".join(output_lines), encoding="utf-8")
    print(f"[claude-retry] Saved output to {output_file.name}")

    return results


# =========================
# MAIN
# =========================
def main():
    in_path = Path(INPUT_XLSX)
    out_path = Path(OUTPUT_XLSX)
    output_dir = Path(OUTPUT_JSONL_DIR)

    if not in_path.exists():
        raise FileNotFoundError(f"Input file not found: {in_path}")

    df = pd.read_excel(in_path, engine="openpyxl")
    print(f"[claude-retry] Loaded {len(df)} rows from {in_path}")

    # Filter rows that need retry:
    # - claude_status = 'error'
    # - OR claude_status is NaN/empty
    # - AND fixed_rule exists (not NaN)
    def needs_retry(row):
        status = str(row.get("claude_status", "")).strip().lower()
        fixed_rule = str(row.get("fixed_rule", "")).strip()

        # Check if status indicates error or missing
        status_bad = status == "error" or status == "" or status == "nan"

        # Check if fixed_rule exists
        has_fixed_rule = fixed_rule and fixed_rule != "nan" and fixed_rule != ""

        return status_bad and has_fixed_rule

    mask = df.apply(needs_retry, axis=1)
    pending_df = df[mask].copy()

    print(f"[claude-retry] {len(pending_df)} rows need retry")

    if pending_df.empty:
        print("[claude-retry] No rows to retry!")
        return

    # Show breakdown
    error_count = (df['claude_status'] == 'error').sum()
    nan_count = df['claude_status'].isna().sum()
    print(f"[claude-retry] Breakdown: {error_count} errors, {nan_count} missing")

    # Process all pending rows
    print(f"[claude-retry] Starting API calls for {len(pending_df)} rows...")
    results = process_rows(pending_df, output_dir)

    # Update main DataFrame with results
    for idx, res in results.items():
        batch_id = make_batch_id(idx, str(df.at[idx, "original"]))
        df.at[idx, "claude_batch_id"] = batch_id

        if not res or "error" in res:
            df.at[idx, "claude_status"] = "error"
            df.at[idx, "claude_error"] = res.get("error", "missing result")
            continue

        df.at[idx, "claude_structure_ok"] = str(bool(res.get("claude_structure_ok", False)))
        df.at[idx, "claude_semantic_ok"] = str(bool(res.get("claude_semantic_ok", False)))
        df.at[idx, "claude_issues"] = issues_to_str(res.get("claude_issues", []))
        df.at[idx, "claude_is_improvement"] = str(bool(res.get("is_improvement", False)))
        df.at[idx, "claude_improvement_notes"] = str(res.get("improvement_notes", ""))
        df.at[idx, "claude_fixed_rule"] = str(res.get("claude_fixed_rule", "NULL"))
        df.at[idx, "claude_confidence"] = str(res.get("confidence", ""))
        df.at[idx, "claude_status"] = "done"
        df.at[idx, "claude_error"] = ""

    # Normalize cells and write Excel
    for col in df.columns:
        if df[col].dtype == object:
            df[col] = df[col].map(normalize_cell)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_excel(out_path, index=False, engine="openpyxl")
    print(f"[claude-retry] Done -> {out_path.resolve()}")

    # Print summary
    verified_count = (df["claude_status"] == "done").sum()
    error_count = (df["claude_status"] == "error").sum()

    print(f"\n[claude-retry] Summary:")
    print(f"  - Total verified (done): {verified_count}")
    print(f"  - Still errors: {error_count}")
    print(f"  - Retried this run: {len(results)}")


if __name__ == "__main__":
    main()
