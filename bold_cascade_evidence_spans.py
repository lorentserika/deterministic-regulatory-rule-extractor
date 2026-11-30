#!/usr/bin/env python3
"""Bold automatically matched source evidence in the cascade audit workbooks.

The extraction pipeline did not persist exact character offsets. Therefore this
script uses deterministic lexical matching between ``judged_text`` and source
sentences. The result is a navigation aid for human review, not gold evidence.
"""

from __future__ import annotations

import argparse
import math
import re
from collections import Counter
from copy import copy
from functools import lru_cache
from pathlib import Path

from nltk.stem import PorterStemmer
from openpyxl import load_workbook
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont
from openpyxl.comments import Comment
from openpyxl.utils import get_column_letter
from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS


DEFAULT_INPUTS = (
    Path("out_verify/llm_cascade_grok420nr_vs_sonnet46.xlsx"),
    Path("out_verify/llm_cascade_grok420nr_vs_sonnet46_disagreements.xlsx"),
)

WORD_RE = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ]+(?:['’][A-Za-z]+)?|\d+(?:[.,]\d+)*")
BOUNDARY_RE = re.compile(
    r"(?<=[.!?;])\s+|(?<=[。！？；])|(?<=:)\s+(?=[A-Z0-9])"
)
RULE_SPLIT_RE = re.compile(r"\b(?:THEN|ELSE)\b", re.IGNORECASE)
STEMMER = PorterStemmer()
STOP = set(ENGLISH_STOP_WORDS) | {
    "if", "then", "else", "must", "shall", "should", "may", "might",
    "can", "could", "would", "will", "need", "needs", "needed", "there",
    "you", "your", "they", "their", "them", "rule", "source",
}


def normalize_token(token: str) -> str | None:
    token = token.lower().replace("’", "'")
    if token[0].isdigit():
        return token.replace(",", "")
    token = token.strip("'")
    if len(token) < 3 or token in STOP:
        return None
    return STEMMER.stem(token)


@lru_cache(maxsize=200_000)
def tokens(text: str) -> tuple[str, ...]:
    result = []
    for raw in WORD_RE.findall(text or ""):
        normalized = normalize_token(raw)
        if normalized:
            result.append(normalized)
    return tuple(result)


def sentence_spans(text: str) -> list[tuple[int, int, str]]:
    spans: list[tuple[int, int, str]] = []
    start = 0
    for boundary in BOUNDARY_RE.finditer(text):
        end = boundary.start()
        if text[start:end].strip():
            left = start + len(text[start:end]) - len(text[start:end].lstrip())
            right = end - (len(text[start:end]) - len(text[start:end].rstrip()))
            spans.append((left, right, text[left:right]))
        start = boundary.end()
    if text[start:].strip():
        left = start + len(text[start:]) - len(text[start:].lstrip())
        right = len(text) - (len(text[start:]) - len(text[start:].rstrip()))
        spans.append((left, right, text[left:right]))
    return spans


def rule_components(rule: str) -> list[str]:
    components = [part.strip() for part in RULE_SPLIT_RE.split(rule or "") if part.strip()]
    if components:
        components[0] = re.sub(r"^\s*IF\s+", "", components[0], flags=re.IGNORECASE)
    return [component for component in components if tokens(component)] or [rule]


def bigrams(items) -> set[tuple[str, str]]:
    return set(zip(items, items[1:]))


@lru_cache(maxsize=2_000)
def analyze_segment(segment: str):
    sentences = sentence_spans(segment)
    sentence_tokens = [tokens(sentence) for _, _, sentence in sentences]
    document_frequency = Counter()
    for current in sentence_tokens:
        document_frequency.update(set(current))
    return sentences, sentence_tokens, document_frequency


def best_sentence(
    component: str,
    sentences: list[tuple[int, int, str]],
    sentence_tokens,
    document_frequency: Counter,
) -> tuple[int, float, float] | None:
    component_tokens = tokens(component)
    component_set = set(component_tokens)
    if not component_set:
        return None
    component_bigrams = bigrams(component_tokens)
    sentence_count = max(1, len(sentences))
    weights = {
        term: math.log((sentence_count + 1) / (document_frequency[term] + 1)) + 1
        for term in component_set
    }
    denominator = sum(weights.values()) or 1.0
    best: tuple[int, float, float] | None = None
    for index, current_tokens in enumerate(sentence_tokens):
        current_set = set(current_tokens)
        overlap = component_set & current_set
        numeric_overlap = {term for term in overlap if term[0].isdigit()}
        if len(overlap) < 2 and not (numeric_overlap and overlap):
            continue
        coverage = sum(weights[term] for term in overlap) / denominator
        ordered_overlap = len(component_bigrams & bigrams(current_tokens))
        precision = len(overlap) / math.sqrt(max(1, len(current_set)))
        score = 6.0 * coverage + 0.35 * precision + 0.35 * ordered_overlap
        score += 1.2 * len(numeric_overlap)
        candidate = (index, score, coverage)
        if best is None or candidate[1:] > best[1:]:
            best = candidate
    return best


@lru_cache(maxsize=5_000)
def choose_evidence(segment: str, rule: str) -> tuple[tuple[tuple[int, int], ...], str]:
    sentences, sentence_tokens, document_frequency = analyze_segment(segment)
    if not sentences:
        return (), "no_match"

    selected: dict[int, float] = {}
    component_coverages = []
    for component in rule_components(rule):
        match = best_sentence(
            component, sentences, sentence_tokens, document_frequency
        )
        if match is None:
            component_coverages.append(0.0)
            continue
        index, score, coverage = match
        component_coverages.append(coverage)
        selected[index] = max(selected.get(index, 0.0), score)

    if not selected:
        fallback = best_sentence(rule, sentences, sentence_tokens, document_frequency)
        if fallback is None:
            return (), "no_match"
        index, score, coverage = fallback
        selected[index] = score
        component_coverages = [coverage]

    # Add a sentence only when it contributes material rule terms not covered by
    # the component winners. This catches list clauses such as "if shared, with
    # whom" without flooding the cell with loosely related sentences.
    full_rule_terms = set(tokens(rule))
    full_weights = {
        term: math.log((len(sentences) + 1) / (document_frequency[term] + 1)) + 1
        for term in full_rule_terms
    }
    full_denominator = sum(full_weights.values()) or 1.0
    while len(selected) < 3:
        covered = set().union(*(set(sentence_tokens[index]) for index in selected))
        uncovered = full_rule_terms - covered
        best_extra = None
        for index, current_tokens in enumerate(sentence_tokens):
            if index in selected:
                continue
            if len(sentences[index][2]) > 600:
                continue
            overlap = uncovered & set(current_tokens)
            numeric_overlap = {term for term in overlap if term[0].isdigit()}
            if len(overlap) < 2 and not numeric_overlap:
                continue
            gain = sum(full_weights[term] for term in overlap) / full_denominator
            candidate = (gain, len(numeric_overlap), len(overlap), index)
            if best_extra is None or candidate > best_extra:
                best_extra = candidate
        if best_extra is None or best_extra[0] < 0.10:
            break
        gain, numeric_count, overlap_count, index = best_extra
        selected[index] = gain + numeric_count + overlap_count / 100

    # At most three exact source sentences: condition, action, and ELSE.
    selected_indices = sorted(
        (index for index, _ in sorted(selected.items(), key=lambda item: item[1], reverse=True)[:3])
    )
    spans = tuple((sentences[index][0], sentences[index][1]) for index in selected_indices)
    mean_coverage = sum(component_coverages) / max(1, len(component_coverages))
    minimum_coverage = min(component_coverages, default=0.0)
    if mean_coverage >= 0.62 and minimum_coverage >= 0.40:
        quality = "strong_auto_match"
    elif mean_coverage >= 0.38 and minimum_coverage >= 0.18:
        quality = "medium_auto_match"
    elif max(component_coverages, default=0.0) >= 0.55:
        quality = "partial_auto_match"
    else:
        quality = "weak_auto_match"
    return spans, quality


def rich_text(text: str, spans: list[tuple[int, int]]) -> CellRichText | None:
    if not spans:
        return None
    bold = InlineFont(b=True)
    parts: list[str | TextBlock] = []
    position = 0
    for start, end in spans:
        if start > position:
            parts.append(text[position:start])
        if end > start:
            parts.append(TextBlock(bold, text[start:end]))
        position = max(position, end)
    if position < len(text):
        parts.append(text[position:])
    return CellRichText(*parts)


def output_path(input_path: Path) -> Path:
    return input_path.with_name(f"{input_path.stem}_evidence_bold.xlsx")


def process(input_path: Path, dry_run: bool = False) -> tuple[Path, Counter]:
    workbook = load_workbook(input_path, rich_text=True)
    worksheet = workbook.active
    headers = {cell.value: cell.column for cell in worksheet[1]}
    source_column = headers["segment_text"]
    rule_column = headers["judged_text"]
    evidence_column = worksheet.max_column + 1
    quality_column = evidence_column + 1
    counts: Counter = Counter()

    if not dry_run:
        evidence_header = worksheet.cell(1, evidence_column, "evidence_text_auto")
        quality_header = worksheet.cell(1, quality_column, "evidence_match_auto")
        template = worksheet.cell(1, worksheet.max_column - 2)
        for cell in (evidence_header, quality_header):
            cell.font = copy(template.font)
            cell.fill = copy(template.fill)
            cell.border = copy(template.border)
            cell.alignment = copy(template.alignment)
        worksheet.cell(1, source_column).comment = Comment(
            "Bold text is a deterministic lexical match to judged_text. "
            "It is a review aid, not a manually validated evidence span.",
            "Codex",
        )
        evidence_header.comment = Comment(
            "Automatically selected source sentence(s); verify against the full source.",
            "Codex",
        )
        worksheet.column_dimensions[get_column_letter(evidence_column)].width = 70
        worksheet.column_dimensions[get_column_letter(quality_column)].width = 23
        worksheet.column_dimensions[get_column_letter(source_column)].width = 90
        for name in ("rule", "fixed_rule", "judged_text"):
            worksheet.column_dimensions[get_column_letter(headers[name])].width = 55
        for name in ("grok420nr_issues", "sonnet46_issues"):
            worksheet.column_dimensions[get_column_letter(headers[name])].width = 32
        for name in ("grok420nr_reason", "sonnet46_reason"):
            worksheet.column_dimensions[get_column_letter(headers[name])].width = 60
        worksheet.freeze_panes = "A2"
        worksheet.auto_filter.ref = (
            f"A1:{get_column_letter(quality_column)}{worksheet.max_row}"
        )
        worksheet.sheet_view.zoomScale = 80

    for row_index in range(2, worksheet.max_row + 1):
        source_cell = worksheet.cell(row_index, source_column)
        source = str(source_cell.value or "")
        rule = str(worksheet.cell(row_index, rule_column).value or "")
        spans, quality = choose_evidence(source, rule)
        counts[quality] += 1
        if dry_run:
            continue
        formatted = rich_text(source, spans) if quality != "weak_auto_match" else None
        if formatted is not None:
            source_cell.value = formatted
            evidence = " / ".join(source[start:end].strip() for start, end in spans)
        elif spans:
            evidence = (
                "(weak lexical candidate; source not bolded — inspect full source) "
                + " / ".join(source[start:end].strip() for start, end in spans)
            )
        else:
            evidence = "(no automatic lexical match; inspect the full source)"
        worksheet.cell(row_index, evidence_column, evidence)
        worksheet.cell(row_index, quality_column, quality)

    destination = output_path(input_path)
    if not dry_run:
        workbook.save(destination)
    return destination, counts


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("inputs", nargs="*", type=Path, default=list(DEFAULT_INPUTS))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    for input_path in args.inputs:
        destination, counts = process(input_path, dry_run=args.dry_run)
        action = "would write" if args.dry_run else "wrote"
        print(f"{input_path}: {dict(counts)}; {action} {destination}")


if __name__ == "__main__":
    main()
