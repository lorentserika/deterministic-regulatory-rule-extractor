"""Run a deterministic self-audit on the existing verification sample."""
from collections import Counter, defaultdict
from pathlib import Path
import re

import pandas as pd

import rule_extractor as extractor


INPUT = Path("out_verify/extractor_grok420nr_precheck.xlsx")
OUTPUT = Path("out_verify/extractor_self_evaluation.xlsx")


def norm(value):
    return " ".join(str(value or "").casefold().split())


def structural_flags(rule):
    if rule.get("rule_type") == "constitutive":
        flags = []
        if not str(rule.get("definiendum") or "").strip():
            flags.append("definiendum_missing")
        if not str(rule.get("definiens") or "").strip():
            flags.append("definiens_missing")
        return flags
    action = str(rule.get("action") or "").strip()
    condition = str(rule.get("condition") or "").strip()
    source = str(rule.get("source_sentence") or "").strip()
    flags = []
    if len(action) < 5:
        flags.append("action_missing_or_short")
    if len(action) > 400:
        flags.append("action_overlong")
    if condition and norm(condition) in norm(action):
        flags.append("condition_repeated_in_action")
    if condition and rule.get("modal_type") == "explicit_conditional":
        if len(condition) < 5:
            flags.append("condition_missing")
    if condition and not str(rule.get("rule_text") or "").upper().startswith("IF "):
        flags.append("condition_not_rendered")
    if not source:
        flags.append("source_missing")
    return flags


def main():
    old = pd.read_excel(INPUT).fillna("")
    sentences = old["source_sentence"].drop_duplicates().tolist()
    rows = []
    counts = Counter()
    method_counts = Counter()
    method_flags = defaultdict(Counter)

    for index, sentence in enumerate(sentences, 1):
        rules, _genre = extractor.process_row(sentence)
        for rule in rules:
            method = rule.get("method", "")
            flags = structural_flags(rule)
            method_counts[method] += 1
            for flag in flags:
                counts[flag] += 1
                method_flags[method][flag] += 1
            rows.append({
                "source_sentence": sentence,
                "method": method,
                "rule_text": rule.get("rule_text", ""),
                "agent": rule.get("agent", ""),
                "condition": rule.get("condition", "") or "",
                "action": rule.get("action", "") or "",
                "modal_type": rule.get("modal_type", ""),
                "self_flags": "; ".join(flags),
                "self_ok": not flags,
            })
        if index % 100 == 0:
            print(f"Processed {index}/{len(sentences)} source sentences")

    result = pd.DataFrame(rows)
    summary = pd.DataFrame([
        {"metric": "input_rows", "value": len(old)},
        {"metric": "unique_source_sentences", "value": len(sentences)},
        {"metric": "new_candidates", "value": len(result)},
        {"metric": "new_structurally_ok", "value": int(result["self_ok"].sum()) if not result.empty else 0},
        {"metric": "new_structural_problem_rows", "value": int((~result["self_ok"]).sum()) if not result.empty else 0},
    ])
    method_frame = pd.DataFrame([
        {"method": method, "new_candidates": count,
         "structural_problem_rows": int((result.loc[result["method"] == method, "self_ok"] == False).sum())}
        for method, count in sorted(method_counts.items())
    ])
    flag_frame = pd.DataFrame([
        {"method": method, "flag": flag, "count": count}
        for method, flags in sorted(method_flags.items())
        for flag, count in sorted(flags.items())
    ])
    with pd.ExcelWriter(OUTPUT, engine="openpyxl") as writer:
        summary.to_excel(writer, sheet_name="summary", index=False)
        method_frame.to_excel(writer, sheet_name="by_method", index=False)
        flag_frame.to_excel(writer, sheet_name="flags", index=False)
        result.to_excel(writer, sheet_name="current_candidates", index=False)
    print(f"Saved {OUTPUT}")
    print(summary.to_string(index=False))
    print(method_frame.to_string(index=False))


if __name__ == "__main__":
    main()
