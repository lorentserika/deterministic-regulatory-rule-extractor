"""Assess and optionally rebuild the norm-bearer inventory for a new corpus.

The module deliberately separates the inexpensive novelty check from the
expensive BGE-based inventory run.  It does not change the rule extractor's
runtime policy; it creates a versioned assessment that can justify a new
inventory run.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from nltk.corpus import wordnet as wn

from analyze_norm_bearer_inventory import (
    DEFAULT_MAX_SENTENCE_CHARS,
    DEFAULT_SPACY_MODEL,
    load_candidate_sentences,
    parse_candidates,
)


DEFAULT_INVENTORY = Path("analysis/norm_bearer_inventory")
DEFAULT_OUTPUT = Path("analysis/corpus_adaptation")


def _nonempty(values) -> set[str]:
    return {str(value).strip() for value in values if str(value).strip() and str(value) != "nan"}


def possible_groups(rows: list[dict]) -> set[str]:
    """Return broad groups available before contextual BGE sense selection.

    This is deliberately an upper-bound estimate.  The full inventory later
    selects a contextual synset with BGE and may reduce these alternatives.
    """
    groups: set[str] = set()
    for row in rows:
        ner = str(row.get("candidate_ner", "")).strip()
        if ner:
            groups.add(f"NER_{ner}")
            continue
        lemma = str(row.get("candidate_lemma", "")).strip()
        groups.update(synset.lexname() for synset in wn.synsets(lemma, pos=wn.NOUN))
    return groups


def assess_inventory_need(
    baseline_lemmas: set[str],
    baseline_groups: set[str],
    candidate_lemmas: set[str],
    candidate_groups: set[str],
    unresolved_rows: int,
    candidate_rows: int,
    *,
    new_lemma_threshold: float,
    new_group_threshold: float,
    unresolved_threshold: float,
) -> dict:
    new_lemmas = candidate_lemmas - baseline_lemmas
    new_groups = candidate_groups - baseline_groups
    lemma_rate = len(new_lemmas) / len(candidate_lemmas) if candidate_lemmas else 0.0
    group_rate = len(new_groups) / len(candidate_groups) if candidate_groups else 0.0
    unresolved_rate = unresolved_rows / candidate_rows if candidate_rows else 0.0
    reasons = []
    if lemma_rate >= new_lemma_threshold:
        reasons.append("new_lemma_rate")
    if group_rate >= new_group_threshold:
        reasons.append("new_wordnet_group_rate")
    if unresolved_rate >= unresolved_threshold:
        reasons.append("unresolved_candidate_rate")
    return {
        "inventory_needed": bool(reasons),
        "reasons": reasons,
        "thresholds": {
            "new_lemma_rate": new_lemma_threshold,
            "new_wordnet_group_rate": new_group_threshold,
            "unresolved_candidate_rate": unresolved_threshold,
        },
        "baseline": {
            "unique_lemmas": len(baseline_lemmas),
            "wordnet_groups": sorted(baseline_groups),
        },
        "new_corpus": {
            "unique_lemmas": len(candidate_lemmas),
            "new_lemmas": sorted(new_lemmas),
            "wordnet_groups": sorted(candidate_groups),
            "new_wordnet_groups": sorted(new_groups),
            "candidate_rows": candidate_rows,
            "unresolved_rows": unresolved_rows,
        },
        "rates": {
            "new_lemma_rate": round(lemma_rate, 6),
            "new_wordnet_group_rate": round(group_rate, 6),
            "unresolved_candidate_rate": round(unresolved_rate, 6),
        },
    }


def load_baseline(inventory_dir: Path) -> tuple[set[str], set[str]]:
    occurrences = pd.read_csv(inventory_dir / "candidate_occurrences.csv")
    return (
        _nonempty(occurrences.get("candidate_lemma", [])),
        _nonempty(occurrences.get("wordnet_lexname", [])),
    )


def parse_new_corpus(input_path: Path, spacy_model: str, batch_size: int, max_sentence_chars: int):
    records, sentence_stats = load_candidate_sentences(
        input_path, max_unique_sentences=None, max_sentence_chars=max_sentence_chars
    )
    rows, unresolved, parse_stats = parse_candidates(records, spacy_model, batch_size)
    return rows, unresolved, {**sentence_stats, **parse_stats}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="New corpus in the existing segments.jsonl format")
    parser.add_argument("--inventory-dir", type=Path, default=DEFAULT_INVENTORY)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--spacy-model", default=DEFAULT_SPACY_MODEL)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--max-sentence-chars", type=int, default=DEFAULT_MAX_SENTENCE_CHARS)
    parser.add_argument("--new-lemma-threshold", type=float, default=0.10)
    parser.add_argument("--new-group-threshold", type=float, default=0.20)
    parser.add_argument("--unresolved-threshold", type=float, default=0.25)
    parser.add_argument("--run-inventory", action="store_true", help="Run the BGE inventory only when the assessment says it is needed")
    parser.add_argument("--run-precheck", action="store_true", help="Run the Grok structural/semantic precheck for a rules database")
    parser.add_argument("--precheck-db", type=Path, default=None, help="rules.sqlite to pass to the Grok precheck")
    parser.add_argument("--precheck-n", type=int, default=2461, help="total stratified Grok sample size")
    parser.add_argument("--precheck-concurrency", type=int, default=12)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if not args.input.exists():
        print(f"Input does not exist: {args.input}", file=sys.stderr)
        return 2
    if not (args.inventory_dir / "candidate_occurrences.csv").exists():
        print(f"Baseline inventory is missing: {args.inventory_dir}", file=sys.stderr)
        return 2

    print(f"[adaptation] Parsing candidate sentences from {args.input}", flush=True)
    rows, unresolved, parse_stats = parse_new_corpus(
        args.input, args.spacy_model, args.batch_size, args.max_sentence_chars
    )
    baseline_lemmas, baseline_groups = load_baseline(args.inventory_dir)
    candidate_lemmas = _nonempty(row.get("candidate_lemma") for row in rows)
    candidate_groups = possible_groups(rows)
    assessment = assess_inventory_need(
        baseline_lemmas,
        baseline_groups,
        candidate_lemmas,
        candidate_groups,
        len(unresolved),
        len(rows),
        new_lemma_threshold=args.new_lemma_threshold,
        new_group_threshold=args.new_group_threshold,
        unresolved_threshold=args.unresolved_threshold,
    )
    assessment.update({
        "created_at": datetime.now(timezone.utc).isoformat(),
        "input": str(args.input),
        "baseline_inventory": str(args.inventory_dir),
        "spacy_model": args.spacy_model,
        "parse_stats": parse_stats,
    })
    args.output_dir.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(args.output_dir / "new_corpus_candidate_occurrences.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(unresolved).to_csv(args.output_dir / "new_corpus_unresolved_candidates.csv", index=False, encoding="utf-8-sig")
    (args.output_dir / "inventory_need_assessment.json").write_text(
        json.dumps(assessment, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"[adaptation] inventory_needed={assessment['inventory_needed']} reasons={assessment['reasons']}", flush=True)

    inventory_exit = 0
    if args.run_inventory and assessment["inventory_needed"]:
        command = [
            sys.executable,
            "analyze_norm_bearer_inventory.py",
            "--input", str(args.input),
            "--output-dir", str(args.output_dir / "inventory"),
            "--spacy-model", args.spacy_model,
            "--batch-size", str(args.batch_size),
            "--max-sentence-chars", str(args.max_sentence_chars),
        ]
        print("[adaptation] Running the full BGE inventory", flush=True)
        completed = subprocess.run(command, check=False)
        assessment["inventory_run_exit_code"] = completed.returncode
        (args.output_dir / "inventory_need_assessment.json").write_text(
            json.dumps(assessment, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        inventory_exit = completed.returncode
    if args.run_inventory:
        print("[adaptation] Inventory run skipped: existing inventory covers the detected vocabulary", flush=True)

    if args.run_precheck:
        if args.precheck_db is None or not args.precheck_db.exists():
            print("[adaptation] --run-precheck requires an existing --precheck-db", file=sys.stderr)
            return 2
        precheck_dir = args.output_dir / "grok_precheck"
        command = [
            sys.executable,
            "verify_extractor_with_grok420nr.py",
            "--db-path", str(args.precheck_db),
            "--cache-path", str(precheck_dir / "grok420nr_cache.jsonl"),
            "--output-xlsx", str(precheck_dir / "grok420nr_precheck.xlsx"),
            "--n", str(args.precheck_n),
            "--concurrency", str(args.precheck_concurrency),
        ]
        print("[adaptation] Running the Grok structural/semantic precheck", flush=True)
        completed = subprocess.run(command, check=False)
        assessment["precheck"] = {
            "db": str(args.precheck_db),
            "sample_size": args.precheck_n,
            "concurrency": args.precheck_concurrency,
            "exit_code": completed.returncode,
            "output_xlsx": str(precheck_dir / "grok420nr_precheck.xlsx"),
        }
        (args.output_dir / "inventory_need_assessment.json").write_text(
            json.dumps(assessment, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return completed.returncode
    if inventory_exit:
        return inventory_exit
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
