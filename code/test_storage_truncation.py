"""Regression tests ensuring stored semantic text is never length-truncated."""

import json
import sqlite3
import tempfile
from pathlib import Path

import rule_extractor as extractor


def _long_action():
    items = [f"attachment {index} with citation 40 CFR 264.{index}" for index in range(35)]
    return "submit the report, " + ", ".join(items) + ", and retain the signed certification"


def test_build_rule_preserves_source_and_action_beyond_old_limits():
    action = _long_action()
    source = f"The operator must {action}."
    doc = extractor.nlp(source)
    sent = next(iter(doc.sents))
    result = extractor.build_rule(
        "The operator", action, None, "obligation", "must", source,
        doc_sent=sent,
    )
    assert result is not None
    assert len(action) > 700
    assert result["action"] == action
    assert result["source_sentence"] == source
    assert result["action"].endswith("signed certification")


def test_span_helpers_preserve_complete_long_text():
    text = "retain " + " ".join(f"record{index}" for index in range(180))
    doc = extractor.nlp.make_doc(text)
    assert len(text) > 1000
    assert extractor._span_text(doc) == text
    assert extractor._selected_span_text(doc) == text


def test_heading_conditional_source_is_not_200_plus_300_cut():
    body = "Immediately store " + ", ".join(
        f"sealed container {index}" for index in range(45)
    ) + " in the protected facility."
    text = "If you lose power: " + body
    rules = extractor.extract_heading_conditionals(text)
    assert rules
    assert len(rules[0]["source_sentence"]) > 500
    assert rules[0]["source_sentence"] == text


def test_semicolon_list_citation_and_final_condition_survive_cleaning():
    action = (
        "submit the monitoring report under 40 CFR 264.15; retain the signed "
        "laboratory record, including every internal comma; notify EPA before "
        "the final permit deadline"
    )
    assert extractor._clean_action(action) == action


def test_excel_export_splits_and_reconstructs_every_long_text_field():
    tail = "IMPORTANT_FINAL_CONDITION"
    long_text = "x" * 40000 + tail
    frame = extractor._rules_excel_frame([{
        "source_sentence": long_text,
        "action": long_text,
        "annotation": json.dumps({"payload": long_text}),
    }])
    for column, expected in (
        ("source_sentence", long_text),
        ("action", long_text),
        ("annotation", json.dumps({"payload": long_text})),
    ):
        parts = int(frame.loc[0, f"{column}_parts"])
        reconstructed = str(frame.loc[0, column]) + "".join(
            str(frame.loc[0, f"{column}_part_{index}"])
            for index in range(2, parts + 1)
        )
        assert reconstructed == expected
        assert reconstructed.endswith(tail) or column == "annotation"


def test_sqlite_and_json_round_trip_preserve_long_tail():
    action = _long_action()
    source = f"The operator must {action}."
    doc = extractor.nlp(source)
    rule = extractor.build_rule(
        "The operator", action, None, "obligation", "must", source,
        doc_sent=next(iter(doc.sents)),
    )
    assert rule is not None
    rule.update({"row_id": 0, "rule_index": 0, "method": "deontic_modal"})
    deontic = extractor._build_deontic(rule)
    serialized = json.dumps(rule, ensure_ascii=False)
    assert json.loads(serialized)["action"] == action
    with tempfile.TemporaryDirectory(prefix="truncation_sqlite_") as directory:
        db_path = Path(directory) / "rules.sqlite"
        assert extractor._write_sqlite(
            [rule], db_path=str(db_path), prebuilt_deontics=[deontic]
        ) == 1
        connection = sqlite3.connect(db_path)
        try:
            stored_source, stored_rule, stored_deontic = connection.execute(
                "SELECT source_sentence, rule_text, deontic FROM rules"
            ).fetchone()
        finally:
            connection.close()
        assert stored_source == source
        assert stored_rule == rule["rule_text"]
        assert json.loads(stored_deontic)["action"]["text"] == action


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
    print(f"PASS: {len(tests)} storage truncation tests")
