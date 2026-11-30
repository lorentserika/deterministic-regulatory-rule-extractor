#!/usr/bin/env python3
"""
Third-party verification of fixed rules using Claude API.
- Reads the verified Excel from GPT pipeline
- Sends only rows where fix_applied=True or reverify_semantic_ok=False to Claude
- Adds Claude's independent verification results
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
# v2 (03.07.2026): claude-sonnet-4-20250514 on AEGUNUD (deprecated/retired) ->
# claude-sonnet-4-6 (sama hind $3/$15). Vaidlusalused reeglid (Sonnet ütleb
# structure/semantic NOT OK) eskaleeritakse claude-opus-4-8-le.
MODEL = "claude-sonnet-4-6"
ESCALATION_MODEL = "claude-opus-4-8"

# v2: vaikimisi REEGLI-TASEMEL sisend (üks reegel/rida + segment_text;
# verify_fix_reverify_batches v2 väljund). Claude'ile saadetakse AINULT
# deterministliku eelfiltri läbinud reeglid (det_pass=True) ja reegel
# kontrollitakse OMA LÄHTELÕIGU vastu (mitte terve lehe) — ~5x odavam.
INPUT_XLSX = "out_verify/master_rules_long_verified.xlsx"
OUTPUT_XLSX = "out_verify/master_rules_long_claude_verified.xlsx"
OUTPUT_JSONL_DIR = "out_verify/claude_outputs"
BATCH_MAX_ROWS = 20
REUSE_OUTPUTS = True  # skip API calls if output files already exist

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
    return f"CV_{row_idx:05d}_{h}"


def call_claude(original_text: str, original_rule: str, fixed_rule: str,
                model: str = MODEL) -> dict:
    """Call Claude API to verify a fixed rule."""
    # v2 (03.07.2026): ELSE valikuliseks — varasem struktuurikriteerium
    # '(IF ... THEN ... ELSE ...)' luges leiutatud ELSE korrektseks.
    system_prompt = """You are an independent verifier of decision rules.
You will receive:
1. ORIGINAL text (source passage)
2. ORIGINAL_RULE (the initial rule extracted)
3. FIXED_RULE (a corrected version of the rule)

Your task:
1. Verify if FIXED_RULE has correct structure: IF ... THEN ..., with an OPTIONAL
   ELSE. A rule WITHOUT ELSE is structurally complete. An ELSE that is NOT
   grounded in the ORIGINAL (an invented generic fallback like "the requirement
   does not apply", "safe", "do nothing") is a STRUCTURE + SEMANTIC failure.
2. Verify if FIXED_RULE is semantically supported by ORIGINAL text:
   - every number, date, threshold and citation must appear in ORIGINAL;
   - the deontic force must match ORIGINAL exactly (must/may/should/must not);
   - the rule must be self-contained (no "this page", "listed below" etc.).
3. Compare FIXED_RULE to ORIGINAL_RULE - is it an improvement?
4. If FIXED_RULE still has issues, propose your own correction (same rules:
   ELSE only if ORIGINAL states an alternative; never invent one).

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
            model=model,
            max_tokens=2000,
            messages=[
                {"role": "user", "content": user_content}
            ],
            system=system_prompt
        )
        content = response.content[0].text
        # Try to parse JSON from response
        # Handle case where response might have markdown code blocks
        if "```json" in content:
            content = content.split("```json")[1].split("```")[0]
        elif "```" in content:
            content = content.split("```")[1].split("```")[0]
        return json.loads(content.strip())
    except json.JSONDecodeError as e:
        return {"error": f"JSON parse error: {e}", "raw_response": content}
    except Exception as e:
        return {"error": str(e)}


def process_chunk(chunk_df: pd.DataFrame, chunk_idx: int, output_dir: Path) -> Dict[str, Any]:
    """Process a chunk of rows, using cached results if available."""
    output_file = output_dir / f"claude_output_part{chunk_idx:03d}.jsonl"

    # Check if output already exists
    if REUSE_OUTPUTS and output_file.exists():
        print(f"[claude] Reusing existing output: {output_file.name}")
        results = {}
        with output_file.open("r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    obj = json.loads(line)
                    results[obj["batch_id"]] = obj["result"]
        return results

    # Process rows and call Claude API
    results = {}
    output_lines = []

    for idx, row in chunk_df.iterrows():
        batch_id = row.get("claude_batch_id", make_batch_id(idx, str(row.get("original", ""))))

        original_text = str(row.get("original", "")).strip()
        original_rule = str(row.get("rules", "")).strip()
        fixed_rule = str(row.get("fixed_rule", "")).strip()

        # If no fixed rule, use original rule
        if not fixed_rule or fixed_rule == "NULL":
            fixed_rule = original_rule

        print(f"[claude] Processing {batch_id}...")
        result = call_claude(original_text, original_rule, fixed_rule)
        results[batch_id] = result

        output_lines.append(json.dumps({
            "batch_id": batch_id,
            "result": result
        }, ensure_ascii=False))

        # Small delay to avoid rate limits
        time.sleep(0.5)

    # Save results to file
    output_dir.mkdir(parents=True, exist_ok=True)
    output_file.write_text("\n".join(output_lines), encoding="utf-8")
    print(f"[claude] Saved chunk output to {output_file.name}")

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
    print(f"[claude] Loaded {len(df)} rows from {in_path}")

    # v2: reegli-tasemel formaat (rule + segment_text) — loo alias-veerud, et
    # ülejäänud skript töötaks muutmata; Claude'ile lähevad AINULT
    # deterministliku eelfiltri läbinud reeglid (det_pass=True).
    rule_level = "rule" in df.columns and "segment_text" in df.columns
    if rule_level:
        df["original"] = df["segment_text"]
        df["rules"] = df["rule"]

        def needs_verification(row):
            if "det_pass" in df.columns:
                return bool(row.get("det_pass"))
            return True
    else:
        # Legacy: fix_applied = True VÕI reverify_semantic_ok = False
        def needs_verification(row):
            fix_applied = str(row.get("fix_applied", "")).lower() == "true"
            reverify_semantic_ok = str(row.get("reverify_semantic_ok", "")).lower() == "true"
            return fix_applied or not reverify_semantic_ok

    mask = df.apply(needs_verification, axis=1)
    pending_df = df[mask].copy()

    print(f"[claude] {len(pending_df)} rows need Claude verification")

    if pending_df.empty:
        print("[claude] No rows to verify, copying input to output")
        df.to_excel(out_path, index=False, engine="openpyxl")
        return

    # Add Claude batch IDs
    if "claude_batch_id" not in pending_df.columns:
        pending_df["claude_batch_id"] = [
            make_batch_id(i, str(txt))
            for i, txt in enumerate(pending_df["original"])
        ]

    # Add new columns for Claude results
    claude_columns = [
        "claude_batch_id",
        "claude_status",
        "claude_error",
        "claude_structure_ok",
        "claude_semantic_ok",
        "claude_issues",
        "claude_is_improvement",
        "claude_improvement_notes",
        "claude_fixed_rule",
        "claude_confidence",
        # v2: Opus-eskalatsiooni tulemused (vaidlusalused reeglid)
        "opus_escalated",
        "opus_structure_ok",
        "opus_semantic_ok",
        "opus_issues",
        "opus_fixed_rule",
        "opus_confidence",
    ]
    for col in claude_columns:
        if col not in df.columns:
            df[col] = ""
        df[col] = df[col].astype("object")

    # Check if all chunk outputs already exist
    total_chunks = (len(pending_df) + BATCH_MAX_ROWS - 1) // BATCH_MAX_ROWS
    existing_outputs = []
    missing_outputs = []
    for chunk_idx in range(total_chunks):
        chunk_output = output_dir / f"claude_output_part{chunk_idx:03d}.jsonl"
        if chunk_output.exists():
            existing_outputs.append(chunk_output)
        else:
            missing_outputs.append(chunk_output)

    if existing_outputs and not missing_outputs:
        print(f"[claude] All {len(existing_outputs)} chunk outputs already exist")
        print("[claude] Skipping API calls, using existing outputs...")
    elif existing_outputs:
        print(f"[claude] Found {len(existing_outputs)} existing outputs, {len(missing_outputs)} missing")

    # Process in chunks
    pending_indices = pending_df.index.tolist()
    for chunk_idx, start in enumerate(range(0, len(pending_df), BATCH_MAX_ROWS)):
        chunk = pending_df.iloc[start:start + BATCH_MAX_ROWS]
        if chunk.empty:
            continue

        print(f"[claude] Processing chunk {chunk_idx + 1}/{total_chunks} (rows {start}-{start + len(chunk) - 1})")

        results = process_chunk(chunk, chunk_idx, output_dir)

        # Update main DataFrame with results
        for idx, row in chunk.iterrows():
            batch_id = row.get("claude_batch_id", make_batch_id(idx, str(row.get("original", ""))))
            res = results.get(batch_id, {})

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

    # =========================
    # v2: OPUS-ESKALATSIOON — vaidlusalused reeglid (Sonnet: structure VÕI
    # semantic NOT OK) saavad sõltumatu teise hinnangu tugevamalt mudelilt.
    # Tulemus opus_* veergudes; Sonneti hinnang jääb kõrvale võrdluseks.
    # =========================
    disputed_mask = (
        (df["claude_status"].astype(str) == "done")
        & ((df["claude_structure_ok"].astype(str) == "False")
           | (df["claude_semantic_ok"].astype(str) == "False"))
    )
    disputed = df[disputed_mask]
    print(f"\n[opus] Vaidlusaluseid reegleid eskalatsiooniks: {len(disputed)}")

    if len(disputed):
        output_dir.mkdir(parents=True, exist_ok=True)
        opus_cache = output_dir / "opus_escalation.jsonl"
        cached = {}
        if REUSE_OUTPUTS and opus_cache.exists():
            with opus_cache.open("r", encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        obj = json.loads(line)
                        cached[obj["batch_id"]] = obj["result"]
            print(f"[opus] Cache: {len(cached)} olemasolevat tulemust")

        for idx, row in disputed.iterrows():
            batch_id = str(row.get("claude_batch_id") or f"OP_{idx:06d}")
            if batch_id in cached:
                res = cached[batch_id]
            else:
                original_text = str(row.get("original", "")).strip()
                original_rule = str(row.get("rules", "")).strip()
                fixed_rule = str(row.get("fixed_rule", "")).strip()
                if not fixed_rule or fixed_rule == "NULL":
                    fixed_rule = original_rule
                print(f"[opus] Eskaleerin {batch_id}...")
                res = call_claude(original_text, original_rule, fixed_rule,
                                  model=ESCALATION_MODEL)
                with opus_cache.open("a", encoding="utf-8") as f:
                    f.write(json.dumps({"batch_id": batch_id, "result": res},
                                       ensure_ascii=False) + "\n")
                time.sleep(0.5)

            df.at[idx, "opus_escalated"] = "True"
            if not res or "error" in res:
                df.at[idx, "opus_issues"] = str(res.get("error", "missing result"))
                continue
            df.at[idx, "opus_structure_ok"] = str(bool(res.get("claude_structure_ok", False)))
            df.at[idx, "opus_semantic_ok"] = str(bool(res.get("claude_semantic_ok", False)))
            df.at[idx, "opus_issues"] = issues_to_str(res.get("claude_issues", []))
            df.at[idx, "opus_fixed_rule"] = str(res.get("claude_fixed_rule", "NULL"))
            df.at[idx, "opus_confidence"] = str(res.get("confidence", ""))

    # v2: reegli-tasemel režiimis eemalda alias-veerud (dubleerivad rule/segment_text)
    if rule_level:
        df = df.drop(columns=["original", "rules"], errors="ignore")

    # Normalize cells and write Excel
    for col in df.columns:
        if df[col].dtype == object:
            df[col] = df[col].map(normalize_cell)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_excel(out_path, index=False, engine="openpyxl")
    print(f"[claude] Done -> {out_path.resolve()}")

    # Print summary
    verified_count = (df["claude_status"] == "done").sum()
    error_count = (df["claude_status"] == "error").sum()
    improvement_count = (df["claude_is_improvement"].astype(str).str.lower() == "true").sum()

    escalated_count = (df["opus_escalated"].astype(str) == "True").sum()
    print(f"\n[claude] Summary:")
    print(f"  - Verified (Sonnet {MODEL}): {verified_count}")
    print(f"  - Errors: {error_count}")
    print(f"  - Marked as improvement: {improvement_count}")
    print(f"  - Escalated to {ESCALATION_MODEL}: {escalated_count}")


if __name__ == "__main__":
    main()
