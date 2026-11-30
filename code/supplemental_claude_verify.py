#!/usr/bin/env python3
"""
supplemental_claude_verify.py

Saadab need 45 patchitud rida (fix_notes sisaldab 'RETRO-PATCH') Claude'ile
verifitseerimiseks samasuguse prompti ja kontrolliga nagu verify_with_claude.py.

Originaalpipeline'is jäid need read Claude filtrist välja (fix_applied=False
ja reverify_semantic_ok pole False). Patchimine ainult lisas fixed_rule
veergu rules teksti — Claude pole neid kontrollinud.

Lisab `claude_*` veergu need 45 rida master_rules_table_claude_verified.xlsx
faili. Idempotentne — kui mõni rida on juba Claude'iga töödeldud, jätab vahele.
"""

import hashlib
import json
import os
import shutil
import sys
import time
from pathlib import Path

import pandas as pd
import anthropic

MODEL = "claude-sonnet-4-6"  # v2 (03.07.2026): claude-sonnet-4-20250514 on aegunud
TARGET_XLSX = "out_verify/master_rules_table_claude_verified.xlsx"
OUTPUT_JSONL_DIR = Path("out_verify/claude_outputs_supplement")

PATCH_TAG = "RETRO-PATCH"
EXCEL_CELL_LIMIT = 32767

client = anthropic.Anthropic()


def normalize_cell(val):
    if not isinstance(val, str):
        return val
    txt = " ".join(val.replace("\r", " ").replace("\n", " ").split())
    if len(txt) > EXCEL_CELL_LIMIT:
        txt = txt[:EXCEL_CELL_LIMIT - 3] + "..."
    return txt


def issues_to_str(issues):
    if not issues:
        return ""
    out = []
    for it in issues:
        if isinstance(it, str):
            out.append(it)
        elif isinstance(it, dict):
            out.append(json.dumps(it, ensure_ascii=False))
        else:
            out.append(str(it))
    return "; ".join(out)


def make_batch_id(row_idx: int, original_text: str) -> str:
    txt = original_text if isinstance(original_text, str) else ""
    h = hashlib.sha1(txt.encode("utf-8")).hexdigest()[:6]
    return f"CV_{row_idx:05d}_{h}"


def call_claude(original_text: str, original_rule: str, fixed_rule: str) -> dict:
    """Sama prompt nagu verify_with_claude.py-s."""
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
            messages=[{"role": "user", "content": user_content}],
            system=system_prompt,
        )
        content = response.content[0].text
        if "```json" in content:
            content = content.split("```json")[1].split("```")[0]
        elif "```" in content:
            content = content.split("```")[1].split("```")[0]
        return json.loads(content.strip())
    except json.JSONDecodeError as e:
        return {"error": f"JSON parse error: {e}", "raw_response": content}
    except Exception as e:
        return {"error": str(e)}


def main():
    OUTPUT_JSONL_DIR.mkdir(parents=True, exist_ok=True)

    print(f"Loen {TARGET_XLSX}...")
    df = pd.read_excel(TARGET_XLSX)
    print(f"  Ridu: {len(df)}, tulpasid: {len(df.columns)}")

    # Tuvasta patchitud read
    patched = df[df["fix_notes"].astype(str).str.contains(PATCH_TAG, na=False)].copy()
    print(f"  Patchitud read kokku: {len(patched)}")

    # Idempotentsus: jäta vahele need, kus claude_status juba olemas
    needs_processing = patched[patched["claude_status"].isna() |
                                (patched["claude_status"] == "")]
    print(f"  Vajavad Claude verifitseerimist: {len(needs_processing)}")

    if needs_processing.empty:
        print("Midagi pole teha")
        return

    # Varundus
    ts = time.strftime("%Y%m%d_%H%M%S")
    backup = TARGET_XLSX.replace(".xlsx", f"_prebackup_claude_{ts}.xlsx")
    shutil.copy2(TARGET_XLSX, backup)
    print(f"  Varundatud: {backup}")
    print()

    output_lines = []
    t0 = time.time()
    for n, (idx, row) in enumerate(needs_processing.iterrows(), 1):
        original_text = str(row.get("original", "")).strip()
        original_rule = str(row.get("rules", "")).strip()
        fixed_rule = str(row.get("fixed_rule", "")).strip()
        if not fixed_rule or fixed_rule == "NULL":
            fixed_rule = original_rule

        batch_id = make_batch_id(int(idx), original_text)
        elapsed = time.time() - t0
        print(f"[{n}/{len(needs_processing)}] row_id={idx} batch={batch_id} "
              f"({elapsed:.0f}s)")

        result = call_claude(original_text, original_rule, fixed_rule)

        output_lines.append(json.dumps({
            "batch_id": batch_id, "row_id": int(idx), "result": result,
        }, ensure_ascii=False))

        if "error" in result:
            df.at[idx, "claude_status"] = "error"
            df.at[idx, "claude_error"] = result["error"]
            df.at[idx, "claude_batch_id"] = batch_id
            time.sleep(0.5)
            continue

        df.at[idx, "claude_batch_id"] = batch_id
        df.at[idx, "claude_status"] = "done"
        df.at[idx, "claude_error"] = ""
        df.at[idx, "claude_structure_ok"] = str(bool(result.get("claude_structure_ok", False)))
        df.at[idx, "claude_semantic_ok"] = str(bool(result.get("claude_semantic_ok", False)))
        df.at[idx, "claude_issues"] = issues_to_str(result.get("claude_issues", []))
        df.at[idx, "claude_is_improvement"] = str(bool(result.get("is_improvement", False)))
        df.at[idx, "claude_improvement_notes"] = result.get("improvement_notes", "")
        cfr = result.get("claude_fixed_rule", "")
        if cfr and cfr != "NULL":
            df.at[idx, "claude_fixed_rule"] = cfr
        df.at[idx, "claude_confidence"] = result.get("confidence", "")

        time.sleep(0.3)

    # Salvesta jsonl
    out_jsonl = OUTPUT_JSONL_DIR / f"claude_supplement_{ts}.jsonl"
    out_jsonl.write_text("\n".join(output_lines), encoding="utf-8")
    print(f"\nJSONL salvestatud: {out_jsonl}")

    # Salvesta Excel
    for col in df.columns:
        if df[col].dtype == object:
            df[col] = df[col].map(normalize_cell)
    df.to_excel(TARGET_XLSX, index=False, engine="openpyxl")
    print(f"Excel salvestatud: {TARGET_XLSX}")

    # Statistika
    print()
    print("=" * 60)
    print("KOKKUVÕTE")
    print("=" * 60)
    proc = df[df["fix_notes"].astype(str).str.contains(PATCH_TAG, na=False)]
    print(f"Patchitud read: {len(proc)}")
    done = (proc["claude_status"] == "done").sum()
    err = (proc["claude_status"] == "error").sum()
    print(f"  Claude OK:      {done}")
    print(f"  Claude error:   {err}")
    n_struct_ok = (proc["claude_structure_ok"].astype(str).str.lower() == "true").sum()
    n_sem_ok = (proc["claude_semantic_ok"].astype(str).str.lower() == "true").sum()
    n_impr = (proc["claude_is_improvement"].astype(str).str.lower() == "true").sum()
    n_new = proc["claude_fixed_rule"].notna().sum()
    print(f"  structure_ok:   {n_struct_ok}")
    print(f"  semantic_ok:    {n_sem_ok}")
    print(f"  is_improvement: {n_impr}")
    print(f"  Claude pakkus oma parandust: {n_new}")


if __name__ == "__main__":
    main()
