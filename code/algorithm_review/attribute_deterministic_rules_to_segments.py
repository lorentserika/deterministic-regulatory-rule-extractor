"""Attribute deterministic SQLite rules to DOC segments using source_sentence."""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

import pandas as pd


def norm(value: object) -> str:
    return " ".join(str(value or "").split()).lower()


def anchor(value: object, n: int = 10) -> str:
    return " ".join(re.findall(r"[a-z0-9][a-z0-9'/-]*", norm(value))[:n])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sqlite", type=Path, default=Path("out_verify/extractor_chunked_full_20260918/rules.sqlite"))
    ap.add_argument("--segments", type=Path, default=Path("out_v1/segments.jsonl"))
    ap.add_argument("--pages", type=Path, default=Path("out_verify_v1/master_rules_table_claude_verified.xlsx"))
    ap.add_argument("--cascade", type=Path, default=Path("out_verify/master_rules_long_verified.xlsx"))
    ap.add_argument("--out", type=Path, default=Path("algorithm_review/cases/bridge_ids_20260923/evidence/deterministic_rule_segment_attribution.json"))
    args = ap.parse_args()

    segment_text = {}
    with args.segments.open(encoding="utf-8") as f:
        for line in f:
            obj = json.loads(line)
            if obj.get("segment_id"):
                segment_text[str(obj["segment_id"])] = str(obj.get("text", ""))

    pages = pd.read_excel(args.pages, engine="openpyxl", usecols=["DOC_ids"])
    row_segments = defaultdict(list)
    for row_id, value in enumerate(pages["DOC_ids"].fillna("")):
        row_segments[int(row_id)] = list(dict.fromkeys(re.findall(r"DOC[0-9]{4}_[0-9]{2}:P[0-9]{6}", str(value))))

    con = sqlite3.connect(args.sqlite)
    det_rows = con.execute("SELECT id, row_id, rule_index, method, source_sentence, rule_text FROM rules ORDER BY id").fetchall()
    con.close()
    llm = pd.read_excel(args.cascade, engine="openpyxl", usecols=["segment_id"])
    llm_counts = Counter(llm["segment_id"].dropna().astype(str))

    segment_det_counts = Counter()
    segment_det_evidence = defaultdict(Counter)
    rule_records = []
    attribution_counts = Counter()
    for rule_id, row_id, rule_index, method, source_sentence, rule_text in det_rows:
        candidates = [(sid, segment_text.get(sid, "")) for sid in row_segments.get(int(row_id), [])]
        source_norm = norm(source_sentence)
        direct = [sid for sid, text in candidates if source_norm and source_norm in norm(text)]
        if len(direct) == 1:
            status, matched = "direct", direct
        elif len(direct) > 1:
            status, matched = "ambiguous", direct
        else:
            a = anchor(source_sentence)
            inferred = [sid for sid, text in candidates if a and a in norm(text)]
            if len(inferred) == 1:
                status, matched = "unique_inferred", inferred
            elif len(inferred) > 1:
                status, matched = "ambiguous", inferred
            else:
                status, matched = "unassigned", []
        attribution_counts[status] += 1
        for sid in matched:
            segment_det_counts[sid] += 1
            segment_det_evidence[sid][status] += 1
        rule_records.append({
            "deterministic_rule_id": int(rule_id),
            "legacy_row_id": int(row_id),
            "rule_index": int(rule_index),
            "method": method,
            "source_sentence": source_sentence,
            "rule_text": rule_text,
            "candidate_segment_ids": matched,
            "attribution_status": status,
        })

    segment_categories = Counter()
    segment_records = []
    all_segments = sorted({sid for sids in row_segments.values() for sid in sids} | set(llm_counts))
    for sid in all_segments:
        det_count = int(segment_det_counts.get(sid, 0))
        llm_count = int(llm_counts.get(sid, 0))
        evidence = dict(segment_det_evidence.get(sid, {}))
        if det_count and llm_count:
            category = "both"
        elif det_count:
            category = "deterministic_only_attributed"
        elif llm_count:
            category = "llm_only"
        else:
            category = "neither"
        segment_categories[category] += 1
        segment_records.append({
            "segment_id": sid,
            "deterministic_attributed_rule_count": det_count,
            "llm_rule_count": llm_count,
            "deterministic_evidence": evidence,
            "comparison_category": category,
        })

    summary = {
        "deterministic_rule_count": len(det_rows),
        "rule_attribution_counts": dict(attribution_counts),
        "segment_categories": dict(segment_categories),
        "note": "deterministic_only_attributed requires a direct or unique inferred source_sentence-to-segment match; ambiguous/unassigned rules are excluded from that category.",
        "rule_records": rule_records,
        "segment_records": segment_records,
    }
    args.out.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k not in {"rule_records", "segment_records"}}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
