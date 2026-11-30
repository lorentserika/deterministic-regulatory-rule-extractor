#!/usr/bin/env python3
"""
Batch-based verify -> fix -> reverify pipeline.
- Builds JSONL (one request per row) for /v1/chat/completions
- Submits as OpenAI Batch, waits for completion, downloads output
- Merges results back into XLSX
"""
import json
import re
import time
import hashlib
from pathlib import Path
from typing import Dict, Any, List

import pandas as pd

# Require openpyxl for Excel IO
try:
    import openpyxl  # noqa: F401
except ImportError as err:
    raise SystemExit("Install openpyxl: python -m pip install openpyxl") from err

from openai import OpenAI

# =========================
# CONFIG
# =========================
MODEL = "gpt-5-mini"

# v2 (03.07.2026): vaikimisi REEGLI-TASEMEL sisend (üks reegel/rida +
# segment_text; vt merge_passB_outputs v2 + validate_llm_rules). Reegel
# verifitseeritakse OMA LÄHTELÕIGU vastu (mitte terve lehe) — odavam ja täpsem.
# Legacy lehe-tasemel formaat (veerud rules/original) tuvastatakse automaatselt.
INPUT_XLSX = "out/master_rules_long_validated.xlsx"
OUTPUT_XLSX = "out_verify/master_rules_long_verified.xlsx"
INPUT_JSONL = "out_verify/verify_batch_input.jsonl"
OUTPUT_JSONL = "out_verify/verify_batch_output.jsonl"
BATCH_MAX_ROWS = 500  # v2: reegli-tasemel read on väikesed (reegel+lõik, mitte terve leht); 500 x ~700 tokenit jääb mini enqueued-limiiti. 20 oli lehe-tasemel formaadi jaoks.
REUSE_OUTPUTS = True  # skip submit/download if chunk output already exists

client = OpenAI()

# Regex to sanity-check structure (quick precheck).
# v2: ELSE on VALIKULINE — struktuur = IF ... THEN ... [ELSE ...].
IF_THEN_RE = re.compile(
    r"^\s*IF\s+.+\s+THEN\s+.+",
    re.IGNORECASE | re.DOTALL
)

EXCEL_CELL_LIMIT = 32767


# =========================
# Helpers
# =========================
def has_valid_structure(rule: str) -> bool:
    return bool(IF_THEN_RE.match(rule.strip())) if isinstance(rule, str) else False


def make_batch_id(row_idx: int, original_text: str) -> str:
    txt = original_text if isinstance(original_text, str) else ""
    h = hashlib.sha1(txt.encode("utf-8")).hexdigest()[:6]
    return f"BR_{row_idx:05d}_{h}"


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


def build_request_payload(batch_id: str, original_text: str, rule: str) -> dict:
    """
    Compose a single chat.completions request body for batch mode.
    Model does verify+fix+reverify in one call; returns JSON.
    """
    return {
        "custom_id": batch_id,
        "method": "POST",
        "url": "/v1/chat/completions",
        "body": {
            "model": MODEL,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        # v2 (03.07.2026): ELSE valikuliseks — varasem leping
                        # ('fixed_rule must be in IF...THEN...ELSE format')
                        # SUNDIS leiutama ELSE-harusid (suurim veaklass).
                        "You verify and, if needed, fix a decision rule.\n"
                        "Step 1: structure_ok (IF ... THEN ..., with OPTIONAL ELSE?)\n"
                        "Step 2: semantic_ok (fully supported by ORIGINAL?) issues[]\n"
                        "Step 3: If not ok, propose fixed_rule strictly supported by ORIGINAL.\n"
                        "Step 4: Reverify fixed_rule: reverify_structure_ok, reverify_semantic_ok, reverify_issues[].\n"
                        "Always return JSON with keys: structure_ok, semantic_ok, issues, "
                        "fixed_rule, fix_notes, reverify_structure_ok, reverify_semantic_ok, reverify_issues.\n"
                        "fixed_rule must be in IF ... THEN ... format; include ELSE ONLY if the "
                        "ORIGINAL explicitly states an alternative/exception. REMOVE any invented "
                        "generic ELSE (e.g. 'the requirement does not apply', 'safe', 'do nothing'); "
                        "NEVER add a new ELSE. A rule without ELSE is complete and structurally OK.\n"
                        "Preserve the deontic force of the ORIGINAL exactly (must/may/should/must not); "
                        "keep all numbers and citations verbatim."
                    ),
                },
                {
                    "role": "user",
                    "content": f"""
ORIGINAL:
<<<
{original_text}
>>>

RULE:
<<<
{rule}
>>>

Return JSON:
{{
  "structure_ok": true|false,
  "semantic_ok": true|false,
  "issues": ["..."],
  "fixed_rule": "...",
  "fix_notes": "...",
  "reverify_structure_ok": true|false,
  "reverify_semantic_ok": true|false,
  "reverify_issues": ["..."]
}}
""",
                },
            ],
        },
    }


def write_batch_input(df: pd.DataFrame, out_path: Path,
                      src_col: str = "original", rule_col: str = "rules"):
    lines = []
    for _, row in df.iterrows():
        batch_id = row["batch_id"]
        payload = build_request_payload(
            batch_id,
            str(row[src_col]).strip(),
            str(row[rule_col]).strip(),
        )
        lines.append(json.dumps(payload, ensure_ascii=False))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines), encoding="utf-8")


def submit_batch(input_file: Path) -> dict:
    up = client.files.create(file=open(input_file, "rb"), purpose="batch")
    batch = client.batches.create(
        input_file_id=up.id,
        endpoint="/v1/chat/completions",
        completion_window="24h",
    )
    return batch


def wait_batch(batch_id: str) -> dict:
    while True:
        info = client.batches.retrieve(batch_id)
        status = info.status
        if status in {"completed", "failed", "cancelled", "expired"}:
            return info
        print(f"[batch] {batch_id} status={status}, waiting 5s...")
        time.sleep(5)


def download_batch_output(batch_info: dict, out_path: Path):
    out_id = batch_info.output_file_id
    if not out_id:
        return False
    content = client.files.content(out_id).text
    out_path.write_text(content, encoding="utf-8")
    return True


def parse_batch_output(out_path: Path) -> Dict[str, Any]:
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


# =========================
# MAIN
# =========================
def main():
    in_path = Path(INPUT_XLSX)
    out_path = Path(OUTPUT_XLSX)
    input_jsonl = Path(INPUT_JSONL)
    output_jsonl = Path(OUTPUT_JSONL)

    df = pd.read_excel(in_path, engine="openpyxl")

    # v2: formaadi tuvastus — reegli-tase (rule + segment_text, 1 reegel/rida)
    # vs legacy lehe-tase (rules + original). Reegli-tasemel verifitseeritakse
    # reegel OMA LÄHTELÕIGU vastu ja det_pass=False read jäetakse vahele
    # (deterministlik eelfilter juba lükkas tagasi — LLM-kulu pole vaja).
    if "rule" in df.columns and "segment_text" in df.columns:
        rule_col, src_col = "rule", "segment_text"
        # NB: master_rules_long'i PÄRITOLU-veerg 'batch_id' (PassA batch'i rea
        # id, sama paljudel ridadel) EI sobi custom_id-ks — batch kukuks
        # duplicate_custom_id veaga. Nimeta ümber ja loo unikaalne rule_id-st.
        if "batch_id" in df.columns and "src_batch_id" not in df.columns:
            df = df.rename(columns={"batch_id": "src_batch_id"})
        df["batch_id"] = ["BR_" + str(r).replace(":", "_") for r in df["rule_id"]]
        if "det_pass" in df.columns:
            det_fail = ~df["det_pass"].astype(bool)
        else:
            det_fail = pd.Series(False, index=df.index)
        print(f"[batch] rule-level mode: {len(df)} rules, "
              f"det_fail skipped: {int(det_fail.sum())}")
    elif "rules" in df.columns and "original" in df.columns:
        rule_col, src_col = "rules", "original"
        det_fail = pd.Series(False, index=df.index)
        print(f"[batch] legacy page-level mode: {len(df)} rows")
    else:
        raise ValueError("Expected columns rule+segment_text (v2) or rules+original (legacy)")

    if "batch_id" not in df.columns:
        if "rule_id" in df.columns:
            df["batch_id"] = ["BR_" + str(r).replace(":", "_")
                              for r in df["rule_id"]]
        else:
            df["batch_id"] = [
                make_batch_id(i + 1, txt)
                for i, txt in enumerate(df[src_col])
            ]

    new_columns = [
        "batch_status",
        "api_error",
        "verify_structure_ok",
        "verify_semantic_ok",
        "verify_issues",
        "fixed_rule",
        "fix_applied",
        "fix_notes",
        "reverify_structure_ok",
        "reverify_semantic_ok",
        "reverify_issues",
        "structure_improved",
        "semantic_improved",
        "fix_quality_score",
    ]
    for col in new_columns:
        if col not in df.columns:
            df[col] = ""
        # ensure flexible dtype (object) to avoid pandas string dtype bool errors
        df[col] = df[col].astype("object")

    # v2: det_pass=False read jäetakse LLM-ist välja (märgitakse skipituks)
    for idx in df.index[det_fail]:
        df.at[idx, "batch_status"] = "det_fail_skipped"
    pending_df = df[~det_fail]
    # pending_df = df[df["batch_status"] != "done"]
    # if pending_df.empty:
    #     print("[batch] nothing to do; all rows done")
    #     return

    # Check if all chunk outputs already exist before processing
    total_chunks = (len(pending_df) + BATCH_MAX_ROWS - 1) // BATCH_MAX_ROWS
    existing_outputs = []
    missing_outputs = []
    for chunk_idx in range(total_chunks):
        chunk_output = Path(f"{OUTPUT_JSONL}.part{chunk_idx:03d}")
        if chunk_output.exists():
            existing_outputs.append(chunk_output)
        else:
            missing_outputs.append(chunk_output)

    if existing_outputs and not missing_outputs:
        print(f"[batch] All {len(existing_outputs)} chunk outputs already exist in out_verify/")
        print("[batch] Skipping API calls, using existing outputs...")
    elif existing_outputs:
        print(f"[batch] Found {len(existing_outputs)} existing outputs, {len(missing_outputs)} missing")

    # Process in chunks to avoid enqueued token limits
    for start in range(0, len(pending_df), BATCH_MAX_ROWS):
        chunk = pending_df.iloc[start:start + BATCH_MAX_ROWS]
        if chunk.empty:
            continue

        chunk_input = Path(f"{INPUT_JSONL}.part{start//BATCH_MAX_ROWS:03d}")
        chunk_output = Path(f"{OUTPUT_JSONL}.part{start//BATCH_MAX_ROWS:03d}")

        if REUSE_OUTPUTS and chunk_output.exists():
            print(f"[batch] reuse existing output {chunk_output.name}")
            results = parse_batch_output(chunk_output)
        else:
            write_batch_input(chunk, chunk_input, src_col=src_col, rule_col=rule_col)
            batch = submit_batch(chunk_input)
            print(f"[batch] submitted {batch.id} rows {start}-{start+len(chunk)-1}")
            info = wait_batch(batch.id)
            if info.status != "completed":
                for idx in chunk.index:
                    df.at[idx, "batch_status"] = "error"
                    df.at[idx, "api_error"] = f"batch status {info.status}"
                continue

            ok = download_batch_output(info, chunk_output)
            if not ok:
                for idx in chunk.index:
                    df.at[idx, "batch_status"] = "error"
                    df.at[idx, "api_error"] = "batch completed without output_file_id"
                continue
            results = parse_batch_output(chunk_output)

        for idx, row in chunk.iterrows():
            bid = row["batch_id"]
            res = results.get(bid, {})
            if not res or "error" in res:
                df.at[idx, "batch_status"] = "error"
                df.at[idx, "api_error"] = res.get("error", "missing result")
                continue

            verify_structure_ok = res.get("structure_ok", False)
            verify_semantic_ok = res.get("semantic_ok", False)
            df.at[idx, "verify_structure_ok"] = str(bool(verify_structure_ok))
            df.at[idx, "verify_semantic_ok"] = str(bool(verify_semantic_ok))
            df.at[idx, "verify_issues"] = issues_to_str(res.get("issues", []))

            fixed_rule = res.get("fixed_rule", "NULL")
            fix_notes = res.get("fix_notes", "")
            fix_applied = fixed_rule not in ("", "NULL")

            # Kui mudel ei pakkunud parandust, kanna originaalreegel edasi.
            # Muidu jääks `fixed_rule` veerg tühjaks ja allavoolu pipeline
            # (semantic_refix, prolog jne) kaotaks need reeglid ära.
            if not fix_applied:
                original_rules = row.get(rule_col, "")
                if pd.notna(original_rules) and str(original_rules).strip():
                    fixed_rule = str(original_rules).strip()

            df.at[idx, "fixed_rule"] = fixed_rule
            df.at[idx, "fix_applied"] = str(bool(fix_applied))
            df.at[idx, "fix_notes"] = fix_notes

            reverify_structure_ok = res.get("reverify_structure_ok", False)
            reverify_semantic_ok = res.get("reverify_semantic_ok", False)
            df.at[idx, "reverify_structure_ok"] = str(bool(reverify_structure_ok))
            df.at[idx, "reverify_semantic_ok"] = str(bool(reverify_semantic_ok))
            df.at[idx, "reverify_issues"] = issues_to_str(res.get("reverify_issues", []))

            structure_improved = (
                not verify_structure_ok
                and reverify_structure_ok
            )
            semantic_improved = (
                not verify_semantic_ok
                and reverify_semantic_ok
            )
            fix_quality_score = 0
            if semantic_improved:
                fix_quality_score += 2
            if structure_improved:
                fix_quality_score += 1
            if verify_semantic_ok and not reverify_semantic_ok:
                fix_quality_score -= 2
            if verify_structure_ok and not reverify_structure_ok:
                fix_quality_score -= 1

            df.at[idx, "structure_improved"] = str(structure_improved)
            df.at[idx, "semantic_improved"] = str(semantic_improved)
            df.at[idx, "fix_quality_score"] = str(fix_quality_score)
            df.at[idx, "batch_status"] = "done"
            df.at[idx, "api_error"] = ""

    # Write Excel
    for col in df.columns:
        if df[col].dtype == object:
            df[col] = df[col].map(normalize_cell)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_excel(out_path, index=False, engine="openpyxl")
    print(f"[batch] done -> {out_path.resolve()}")


if __name__ == "__main__":
    main()
