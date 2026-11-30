"""Regression tests for hint-fallback and long-segment chunking."""

import os
import re

import rule_extractor as extractor


def _env_on(name):
    os.environ[name] = "1"


def _env_off(name):
    os.environ.pop(name, None)


def _fallbacks(rules):
    return [r for r in rules if r.get("method") == "hint_fallback"]


def test_fallback_emits_for_uncovered_hint_sentence():
    _env_on("RULE_EXTRACTOR_EMIT_HINT_FALLBACK")
    try:
        rules, _ = extractor.process_row(
            "Who must submit a premanufacture notice to EPA before "
            "importing chemical substances?"
        )
    finally:
        _env_off("RULE_EXTRACTOR_EMIT_HINT_FALLBACK")
    fallback = _fallbacks(rules)
    assert len(fallback) == 1
    assert fallback[0]["rule_class"] == "R_hint_fallback"
    assert "strong_modal" in fallback[0]["hint_types"]
    assert fallback[0]["review_comment"].startswith("reegli-vihje")
    assert "küsimus" in fallback[0]["review_comment"]


def test_fallback_skips_sentence_covered_by_rule():
    _env_on("RULE_EXTRACTOR_EMIT_HINT_FALLBACK")
    try:
        rules, _ = extractor.process_row(
            "The operator must retain all inspection records."
        )
    finally:
        _env_off("RULE_EXTRACTOR_EMIT_HINT_FALLBACK")
    assert rules
    assert not _fallbacks(rules)


def test_fallback_off_by_default():
    _env_off("RULE_EXTRACTOR_EMIT_HINT_FALLBACK")
    rules, _ = extractor.process_row(
        "Who must submit a premanufacture notice to EPA before "
        "importing chemical substances?"
    )
    assert not _fallbacks(rules)


def test_fallback_only_for_uncovered_sentence_in_mixed_segment():
    _env_on("RULE_EXTRACTOR_EMIT_HINT_FALLBACK")
    try:
        rules, _ = extractor.process_row(
            "The operator must notify EPA within 24 hours. "
            "Who is responsible for the cleanup of the contaminated site?"
        )
    finally:
        _env_off("RULE_EXTRACTOR_EMIT_HINT_FALLBACK")
    fallback = _fallbacks(rules)
    assert len(fallback) == 1
    assert "responsible" in fallback[0]["source_sentence"]


def test_chunk_long_recovers_rules():
    old_limit = extractor.nlp.max_length
    extractor.nlp.max_length = 400
    try:
        text = ("The operator must retain all inspection records "
                "for three years. " * 30)
        rules, _ = extractor.process_row(text)
    finally:
        extractor.nlp.max_length = old_limit
    assert rules


def test_chunk_long_unsplittable_returns_without_recursion():
    old_limit = extractor.nlp.max_length
    extractor.nlp.max_length = 100
    try:
        rules, _ = extractor.process_row("x" * 500)
    finally:
        extractor.nlp.max_length = old_limit
    assert rules == []


def test_split_long_text_respects_limit():
    text = " ".join(f"Lause number {i} on piisavalt pikk." for i in range(50))
    chunks = extractor._split_long_text(text, limit=200)
    assert len(chunks) > 1
    assert all(len(c) <= 200 for c in chunks)
    joined = re.sub(r"\s+", " ", " ".join(chunks))
    assert joined == re.sub(r"\s+", " ", text)


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items())
             if name.startswith("test_")]
    for test in tests:
        test()
    print(f"PASS: {len(tests)} hint fallback / chunking tests")
