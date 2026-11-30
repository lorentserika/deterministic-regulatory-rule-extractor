"""Discover and append explicit constitutive rules to an existing rule snapshot.

The source workbook is scanned with a cheap lexical prefilter. Only bounded
contexts around explicit definitional or counts-as anchors are parsed with the
extractor's spaCy pipeline. Existing normative rules are left unchanged.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import spacy

import rule_extractor as extractor
from structured_semantics import (
    initialize_semantic_schema,
    rebuild_semantic_index,
)


DEFAULT_INPUT = Path("out_verify_v1/master_rules_table_claude_verified.xlsx")
DEFAULT_DB = Path("rules.sqlite")
METHOD = "constitutive_rule"

_SENTENCE_NLP = spacy.blank("en")
_SENTENCE_NLP.add_pipe("sentencizer")
_SENTENCE_NLP.max_length = 10_000_000


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _normalized(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().casefold()


def _is_prefilter_match(name: str, match: re.Match, text: str) -> bool:
    if name != "means":
        return True
    prefix = text[max(0, match.start() - 50):match.start()].casefold()
    suffix = text[match.end():match.end() + 20].casefold()
    matched = _normalized(match.group(0))
    if re.search(r"\b(?:not|never|doesn't|doesnt)\s*$", prefix):
        return False
    if matched == "shall mean":
        return True
    # These are overwhelmingly nominal uses ("by means of", "a means to").
    if re.match(r"\s+(?:of|for|to)\b", suffix):
        return False
    if re.search(
        r"\b(?:a|the|any|other|alternative|appropriate|available|chemical|"
        r"electronic|effective|physical|possible|primary|various)\s+$",
        prefix,
    ):
        return False
    return True


def _has_constitutive_anchor(text: str) -> bool:
    return any(
        _is_prefilter_match(name, match, text)
        for name, _, pattern in extractor._CONSTITUTIVE_PATTERNS
        for match in pattern.finditer(text)
    )


def _candidate_contexts(text: object) -> list[str]:
    """Return sentence-bounded, deduplicated constitutive candidates."""
    cleaned = extractor.clean_text(text)
    if not cleaned or not _has_constitutive_anchor(cleaned):
        return []
    contexts = []
    seen = set()
    for sent in _SENTENCE_NLP(cleaned).sents:
        sentence = sent.text.strip()
        if not _has_constitutive_anchor(sentence):
            continue
        candidates = [sentence]
        if len(sentence) > 1400:
            candidates = []
            for name, _, pattern in extractor._CONSTITUTIVE_PATTERNS:
                for match in pattern.finditer(sentence):
                    if not _is_prefilter_match(name, match, sentence):
                        continue
                    start = max(0, match.start() - 500)
                    end = min(len(sentence), match.end() + 700)
                    candidates.append(sentence[start:end].strip())
        for context in candidates:
            key = _normalized(context)
            if key and key not in seen:
                seen.add(key)
                contexts.append(context)
    return contexts


def _existing_keys(con: sqlite3.Connection) -> set[tuple]:
    keys = set()
    for row in con.execute(
        "SELECT row_id, source_sentence, deontic FROM rules "
        "WHERE method=? ORDER BY id",
        (METHOD,),
    ):
        try:
            deontic = json.loads(row[2] or "{}")
        except (TypeError, json.JSONDecodeError):
            continue
        keys.add((
            int(row[0]),
            _normalized(row[1]),
            _normalized(deontic.get("constitutive_relation")),
            _normalized((deontic.get("definiendum") or {}).get("text")),
            _normalized((deontic.get("definiens") or {}).get("text")),
        ))
    return keys


def _rule_key(row_id: int, rule: dict) -> tuple:
    return (
        row_id,
        _normalized(rule.get("source_sentence")),
        _normalized(rule.get("constitutive_relation")),
        _normalized(rule.get("definiendum")),
        _normalized(rule.get("definiens")),
    )


def discover(input_path: str | Path, con: sqlite3.Connection) -> tuple[list[dict], dict]:
    frame = pd.read_excel(input_path, usecols=["original"])
    existing = _existing_keys(con)
    discovered = set(existing)
    rules = []
    relation_counts = Counter()
    candidate_rows = 0
    candidate_contexts = 0
    parser_errors = 0

    max_indices = {
        int(row_id): int(max_index if max_index is not None else -1)
        for row_id, max_index in con.execute(
            "SELECT row_id, MAX(rule_index) FROM rules GROUP BY row_id"
        )
    }

    candidates = []
    for row_id, original in frame["original"].items():
        contexts = _candidate_contexts(original)
        if not contexts:
            continue
        candidate_rows += 1
        candidate_contexts += len(contexts)
        candidates.extend((int(row_id), context) for context in contexts)

    try:
        parsed = extractor.nlp.pipe(
            (context for _, context in candidates),
            batch_size=4,
        )
        for (row_id, context), doc in zip(candidates, parsed):
            row_rules = extractor.extract_constitutive_rules(context, doc)
            for rule in row_rules:
                key = _rule_key(row_id, rule)
                if key in discovered:
                    continue
                discovered.add(key)
                max_indices[row_id] = max_indices.get(row_id, -1) + 1
                rule["row_id"] = row_id
                rule["rule_index"] = max_indices[row_id]
                rule["method"] = METHOD
                rules.append(rule)
                relation_counts[rule["constitutive_relation"]] += 1
    except Exception:
        # A malformed candidate must not make a partial discovery look valid.
        parser_errors += 1
        raise

    stats = {
        "source_rows": len(frame),
        "candidate_rows": candidate_rows,
        "candidate_contexts": candidate_contexts,
        "parser_errors": parser_errors,
        "existing_constitutive_rules": len(existing),
        "new_constitutive_rules": len(rules),
        "relations": dict(sorted(relation_counts.items())),
        "examples": [
            {
                "row_id": rule["row_id"],
                "relation": rule["constitutive_relation"],
                "definiendum": rule["definiendum"],
                "definiens": rule["definiens"],
                "source_sentence": rule["source_sentence"],
            }
            for rule in rules[:30]
        ],
    }
    return rules, stats


def write_audit(rules: list[dict], output_path: str | Path) -> None:
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    columns = (
        "row_id",
        "rule_index",
        "constitutive_relation",
        "constitutive_direction",
        "definiendum",
        "definiens",
        "rule_text",
        "source_sentence",
    )
    pd.DataFrame(
        [{column: rule.get(column) for column in columns} for rule in rules],
        columns=columns,
    ).to_excel(path, index=False)


def backfill(
    input_path: str | Path = DEFAULT_INPUT,
    db_path: str | Path = DEFAULT_DB,
    dry_run: bool = False,
    audit_path: str | Path | None = None,
) -> dict:
    con = sqlite3.connect(str(db_path))
    con.execute("PRAGMA foreign_keys = ON")
    try:
        rules, stats = discover(input_path, con)
        stats["dry_run"] = dry_run
        if audit_path is not None:
            write_audit(rules, audit_path)
            stats["audit_path"] = str(audit_path)
        if dry_run or not rules:
            return stats

        rows = []
        for rule in rules:
            deontic = extractor._build_deontic(rule)
            rows.append((
                rule["row_id"],
                rule["rule_index"],
                rule["source_sentence"],
                rule["annotation"],
                json.dumps(deontic, ensure_ascii=False, separators=(",", ":")),
                rule["method"],
                rule["rule_text"],
            ))

        con.execute("BEGIN IMMEDIATE")
        initialize_semantic_schema(con)
        con.executemany(
            "INSERT INTO rules (row_id, rule_index, source_sentence, annotation, "
            "deontic, method, rule_text) VALUES (?, ?, ?, ?, ?, ?, ?)",
            rows,
        )
        stats["semantic_index"] = rebuild_semantic_index(con, initialize=False)
        con.execute(
            "INSERT INTO semantic_schema_metadata(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            ("last_constitutive_backfill_at", _utc_now()),
        )
        con.execute(
            "INSERT INTO semantic_schema_metadata(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            ("last_constitutive_backfill_stats", json.dumps(stats, sort_keys=True)),
        )
        con.commit()
        return stats
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Append explicit constitutive rules to rules.sqlite"
    )
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--audit", type=Path)
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    print(json.dumps(
        backfill(
            args.input,
            args.db,
            dry_run=args.dry_run,
            audit_path=args.audit,
        ),
        ensure_ascii=False,
        indent=2,
    ))


if __name__ == "__main__":
    main()
