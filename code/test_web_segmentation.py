"""Regression tests for generic web-scrape layout and run-on segmentation."""

import spacy

import rule_extractor as extractor


NLP = spacy.load("en_core_web_sm")


def test_bullet_items_become_independent_units():
    text = (
        "\u2022 The operator must submit the report.\n"
        "\u2022 The agency must retain the record."
    )
    cleaned = extractor.clean_text(text)
    assert cleaned == (
        "The operator must submit the report. "
        "The agency must retain the record."
    ), cleaned


def test_standalone_title_line_is_separated_from_following_sentence():
    result = extractor.segment_scraped_text(
        "Reporting Requirements\nThe operator must submit the report.",
        NLP(extractor.clean_text(
            "Reporting Requirements\nThe operator must submit the report."
        )),
    )
    assert result["segments"] == [
        "Reporting Requirements.",
        "The operator must submit the report.",
    ], result


def test_wrapped_prose_is_not_split_at_a_line_break():
    text = "The operator must submit the report\nwithin 30 days."
    result = extractor.segment_scraped_text(
        text, NLP(extractor.clean_text(text)),
    )
    assert result["boundary_count"] == 0, result
    assert result["segments"] == [
        "The operator must submit the report within 30 days."
    ], result


def test_unmarked_modal_run_on_is_split_at_new_clause_subject():
    text = (
        "The operator must submit the report "
        "The agency must retain the record"
    )
    result = extractor.segment_scraped_text(
        text, NLP(extractor.clean_text(text)),
    )
    assert result["boundary_count"] == 1, result
    assert result["segments"] == [
        "The operator must submit the report.",
        "The agency must retain the record",
    ], result


def test_relative_clause_with_modal_is_not_split():
    text = "The report that the agency must retain is confidential."
    result = extractor.segment_scraped_text(
        text, NLP(extractor.clean_text(text)),
    )
    assert result["boundary_count"] == 0, result
    assert result["segments"] == [text], result


def test_segmentation_diagnostics_are_explicit_and_reproducible():
    text = "The operator must submit the report The agency must retain records"
    result = extractor.segment_scraped_text(
        text, NLP(extractor.clean_text(text)),
    )
    assert result["status"] == "repaired", result
    assert result["changed"] is True, result
    assert result["boundary_offsets"] == [36], result
    assert result["boundary_count"] == len(result["boundary_offsets"]), result

