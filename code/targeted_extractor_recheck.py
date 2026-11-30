"""Re-extract representative semantic failures with the current extractor."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import rule_extractor


def _norm(value: str) -> str:
    return " ".join(str(value or "").casefold().split()).rstrip(".")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--analysis-json", type=Path,
        default=Path("out_verify/semantic_failure_analysis.json"),
    )
    parser.add_argument(
        "--output", type=Path,
        default=Path("out_verify/targeted_extractor_recheck.json"),
    )
    args = parser.parse_args()

    analysis = json.loads(args.analysis_json.read_text(encoding="utf-8"))
    examples = []
    seen_sources = set()
    for group in analysis.get("top_failure_combinations") or []:
        for example in group.get("examples") or []:
            source = str(example.get("source") or "")
            if not source or source in seen_sources:
                continue
            seen_sources.add(source)
            examples.append(example)

    exact = changed = removed = 0
    rows = []
    for index, example in enumerate(examples, 1):
        source = str(example["source"])
        old_rule = str(example.get("rule") or "")
        current, genre = rule_extractor.process_row(source)
        compact = [{
            key: rule.get(key)
            for key in (
                "method", "rule_text", "agent", "condition", "action",
                "modal", "modal_type",
            )
        } for rule in current]
        exact_match = any(
            _norm(rule.get("rule_text")) == _norm(old_rule) for rule in current
        )
        if exact_match:
            outcome = "old_rule_persists"
            exact += 1
        elif current:
            outcome = "changed_output"
            changed += 1
        else:
            outcome = "removed_output"
            removed += 1
        rows.append({
            "rule_id": example.get("rule_id"),
            "source": source,
            "old_rule": old_rule,
            "outcome": outcome,
            "genre": genre,
            "current_rules": compact,
        })
        print(f"[targeted-recheck] {index}/{len(examples)} {outcome}", flush=True)

    report = {
        "sample_sources": len(examples),
        "old_rule_persists": exact,
        "changed_output": changed,
        "removed_output": removed,
        "rows": rows,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8",
    )
    print(json.dumps({key: value for key, value in report.items() if key != "rows"},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
