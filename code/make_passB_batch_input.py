#!/usr/bin/env python3
import argparse
import json
from pathlib import Path
from typing import Dict, List

def extract_output_text_from_batch_line(line_obj: dict) -> str:
    """
    Batch output JSONL line -> concatenate output_text parts.
    Supports:
      A) response.output...
      B) response.body.output... (Batch wrapper)
    """
    out = []
    response = line_obj.get("response", {})
    body = response.get("body", response)

    for item in body.get("output", []):
        for c in item.get("content", []):
            if c.get("type") == "output_text":
                out.append(c.get("text", ""))
    return "\n".join(out).strip()

def is_markdown_table(text: str) -> bool:
    return ("|" in text) and ("\n|---" in text or "\n| ---" in text)

def main():
    ap = argparse.ArgumentParser()

    ap.add_argument("--passA-output", default=str(Path("out") / "passA_output.jsonl"))
    ap.add_argument("--out", default=str(Path("out") / "batch_input_passB.jsonl"))
    ap.add_argument("--model", default="gpt-5-mini")
    ap.add_argument("--doc-id", default="DOC2026_01")
    ap.add_argument("--max-chunks", type=int, default=0, help="0 = all")

    args = ap.parse_args()
    passA_path = Path(args.passA_output)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if not passA_path.exists():
        raise FileNotFoundError(f"Pass A output not found: {passA_path.resolve()}")

    tables: Dict[str, str] = {}
    lines_total = 0
    with_outputtext = 0

    with open(passA_path, "r", encoding="utf-8") as f:
        for line in f:
            lines_total += 1
            obj = json.loads(line)
            custom_id = obj.get("custom_id", "")
            table_text = extract_output_text_from_batch_line(obj)
            if table_text:
                with_outputtext += 1
                tables[custom_id] = table_text

    print(f"[make_passB_batch_input] passA_output     = {passA_path.resolve()}")
    print(f"[make_passB_batch_input] out             = {out_path.resolve()}")
    print(f"[make_passB_batch_input] model           = {args.model}")
    print(f"[make_passB_batch_input] doc_id          = {args.doc_id}")
    print(f"[make_passB_batch_input] lines_total     = {lines_total}")
    print(f"[make_passB_batch_input] with_outputtext = {with_outputtext}")

    if not tables:
        raise RuntimeError("No tables found in Pass A output (no output_text).")

    # v2 (03.07.2026): ELSE valikuliseks — varasem leping KÄSKIS leiutada
    # 'conservative ELSE fallback', mis oli suurim veaklass (72% ELSE-dest,
    # ~22% geneerilised täited nagu 'the requirement does not apply').
    system_msg = (
        "You are a rule-normalization and verification engine. "
        "Rules use the form IF ... THEN ... with an OPTIONAL ELSE. "
        "ELSE is legitimate ONLY when grounded in the source content; "
        "inventing a fallback is an error, not a repair. "
        "Preserve deontic force exactly (must/may/should/must not). "
        "No chain-of-thought. Output ONLY a Markdown table."
    )

    requests_out: List[dict] = []
    count = 0

    for custom_id, table_text in sorted(tables.items()):
        chunk_id = custom_id.replace("_A", "")

        if args.max_chunks and count >= args.max_chunks:
            break

        table_ok = is_markdown_table(table_text)

        user_msg = f"""TASK: Normalize and verify extracted rules for decision support.

OUTPUT CONTRACT (MUST FOLLOW):
- Output MUST be a Markdown table with exactly 2 columns:
  1) Source Text Segment
  2) Extracted Rule(s)
- The table must contain exactly one row per source segment from the input table (excluding QC rows).
- Keep Column 1 EXACTLY as-is (do not invent or reorder segment IDs/hashes/excerpts).
- For Column 2:
  - If no rule is extractable, output exactly NULL (uppercase).
  - Otherwise, every rule must use the form: IF ... THEN ... [ELSE ...]
  - ELSE is OPTIONAL: keep an ELSE only if it reflects an alternative/exception that
    the rule's own source content states. REMOVE any ELSE that is an invented generic
    fallback (e.g. "the requirement does not apply", "safe", "do nothing", "proceed",
    "consult other resources"). NEVER add a new ELSE. A rule without ELSE is complete.
  - Preserve the deontic force of each rule exactly (must / may / should / must not);
    do not change, add, or drop modality. Keep all numbers and citations unchanged.
  - If the input has imperatives like "ALWAYS/NEVER/MUST/DO NOT" without explicit IF,
    convert them into IF/THEN by making the implied condition explicit.
  - Separate multiple rules in the same cell with <br>.
  - Preserve any trailing (ALSO: <SEGMENT_ID>) markers on rules exactly as-is.
  - Remove duplicates within a cell.
- QC ROWS:
  - Keep exactly one QC row at the end:
    Column 1: [QC_CHUNK] {chunk_id}
    Column 2: rows_expected=<N>; rows_found=<N>; null_rows=<k>; rule_rows=<m>; else_rows=<x>; duplicates_removed=<d>
- Do not output any text outside the table.

INPUT TABLE FROM PASS A ({chunk_id}):
<<<
{table_text}
>>>

NOTE: input_table_looks_like_markdown_table={1 if table_ok else 0}
"""

        req = {
            "custom_id": f"{chunk_id}_B",
            "method": "POST",
            "url": "/v1/responses",
            "body": {
                "model": args.model,
                #"temperature": 0,
                "input": [
                    {"role": "system", "content": system_msg},
                    {"role": "user", "content": user_msg}
                ],
            }
        }
        requests_out.append(req)
        count += 1

    with open(out_path, "w", encoding="utf-8") as f:
        for r in requests_out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    print(f"[make_passB_batch_input] Wrote {len(requests_out)} Pass B requests to: {out_path.resolve()}")

if __name__ == "__main__":
    main()
