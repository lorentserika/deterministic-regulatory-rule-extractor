#!/usr/bin/env python3
"""
Faster passA merger: reads batch_input once, parses compact rows, and writes CSV without pandas.
Usage:
  python merge_passA_outputs_fast.py --passA-output out/passA_output.jsonl --passB-output out/passB_output.jsonl --out-csv out/passA_fast.csv
"""
import argparse
import json
import csv
import re
from pathlib import Path
from typing import Dict, Tuple, Optional, List

# ============================================================
# REGEX: compact single-line row parser
# ============================================================
TEXT_PATTERN = re.compile(r"TEXT=<<<(.*?)>>>", re.DOTALL)
SEGMENT_ID_RE = re.compile(r"DOC\d{4}_\d{2}:P\d{6}")


def parse_row(line: str) -> Optional[Tuple[str, str, str]]:
    """
    Parse a row that may be plain or markdown-piped.
    Returns (segment, original, rule) or None.
    """
    raw = line.strip().strip("|")
    parts = [p.strip() for p in raw.split("|") if p.strip()]
    if len(parts) < 3:
        return None

    # segment id
    seg = next((p for p in parts if SEGMENT_ID_RE.fullmatch(p)), None)
    if not seg:
        return None

    # rule: first part starting with IF
    rule = next((p for p in parts if p.startswith("IF")), None)
    if not rule:
        return None

    # original text: prefer part immediately before rule; otherwise the longest non-seg/non-rule part
    orig = ""
    for i, p in enumerate(parts):
        if p == rule and i > 0:
            candidate = parts[i - 1]
            if candidate != seg:
                orig = candidate
            break
    if not orig:
        candidates = [p for p in parts if p not in (seg, rule)]
        if candidates:
            orig = max(candidates, key=len)
    return (seg, orig, rule) if orig else None


def extract_output_text(obj: dict) -> Tuple[str, str]:
    """Extract concatenated output_text and batch id."""
    try:
        resp = obj["response"]["body"]["output"][1]["content"][0]["text"]
        batch_id = obj["id"]
        return resp.strip(), batch_id.strip()
    except (KeyError, IndexError):
        return "", ""


def extract_text_from_content(content: str, sep: str = "\n") -> str:
    texts = TEXT_PATTERN.findall(content)
    return sep.join(t.strip() for t in texts)


def load_custom_texts(path: Path) -> Dict[str, str]:
    """Load custom_id -> TEXT content from batch_input_passA.jsonl once."""
    out: Dict[str, str] = {}
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            item = json.loads(line)
            cid = item.get("custom_id")
            if not cid:
                continue
            content_blocks = item.get("body", {}).get("input", [])
            content_str = extract_text_from_content(str(content_blocks))
            out[cid.strip()] = content_str
    return out


def write_csv(rows: List[Tuple[str, str, str, str]], out_path: Path) -> None:
    """Write rows to CSV with headers."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["batch_id", "original", "DOC_ids", "rules"])
        writer.writerows(rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--passA-output", required=True, help="passA_output.jsonl")
    ap.add_argument("--passB-output", required=True, help="passB_output.jsonl")
    ap.add_argument("--out-csv", required=True, help="Output CSV file")
    args = ap.parse_args()

    passa_path = Path(args.passA_output)
    if not passa_path.exists():
        raise FileNotFoundError(passa_path)

    # Preload custom_id -> text
    custom_texts = load_custom_texts(Path("out/batch_input_passA.jsonl"))

    # PASS A: batch_id -> (full_text, segs, rules)
    results: Dict[str, Tuple[str, List[str], List[str]]] = {}

    with passa_path.open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            obj = json.loads(line)
            custom_id = obj.get("custom_id", "").strip()
            text_full = custom_texts.get(custom_id, "")

            text, batch_id = extract_output_text(obj)
            if not text or not batch_id:
                continue

            segs: List[str] = []
            rules: List[str] = []
            for row in text.splitlines():
                parsed = parse_row(row)
                if parsed:
                    seg, _, rule = parsed
                    segs.append(seg)
                    rules.append(rule)

            if segs or rules:
                results[batch_id] = (text_full, segs, rules)

    # Flatten to CSV rows
    csv_rows = [
        (
            batch_id,
            text_full,
            "\n".join(segs),
            "\n".join(rules),
        )
        for batch_id, (text_full, segs, rules) in results.items()
    ]
    write_csv(csv_rows, Path(args.out_csv))

    print(f"✔ Wrote {len(csv_rows)} rows to {args.out_csv}")


if __name__ == "__main__":
    main()
