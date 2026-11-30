"""Regression tests for conservative semantic rule deduplication."""

from dedup_rules import deduplicate_rules


def rule(**changes):
    base = {
        "rule_type": "normative",
        "agent": "the operator",
        "action": "retain all inspection records",
        "modal": "must",
        "modal_type": "obligation",
        "categorical": True,
        "condition": None,
        "condition_keyword": None,
        "else_action": None,
        "else_condition_negated": False,
        "else_inherits_normativity": False,
        "exceptions": [],
        "priority_references": [],
        "source_sentence": "The operator must retain all inspection records.",
        "annotation": "[]",
        "method": "deontic_modal",
    }
    base.update(changes)
    return base


def test_same_action_different_agent_survives():
    result = deduplicate_rules([rule(agent="the owner"), rule(agent="the operator")])
    assert len(result) == 2


def test_same_action_must_and_may_survive():
    result = deduplicate_rules([
        rule(modal="must", modal_type="obligation"),
        rule(modal="may", modal_type="permission"),
    ])
    assert len(result) == 2


def test_same_action_different_conditions_survive():
    result = deduplicate_rules([
        rule(condition="if a release occurs", condition_keyword="if", categorical=False),
        rule(condition="when the permit expires", condition_keyword="when", categorical=False),
    ])
    assert len(result) == 2


def test_action_difference_after_character_80_survives():
    prefix = "retain every inspection record and supporting laboratory attachment " + "x" * 30
    result = deduplicate_rules([rule(action=prefix + " alpha"), rule(action=prefix + " beta")])
    assert len(result) == 2


def test_negation_exception_else_and_temporal_operator_do_not_merge():
    variants = [
        rule(),
        rule(modal="must not", modal_type="prohibition", is_negative=True),
        rule(exceptions=[{"marker": "unless", "text": "unless EPA approves"}], has_exceptions=True),
        rule(else_action="notify EPA", else_inherits_normativity=True),
        rule(condition="before closure", condition_keyword="before", categorical=False,
             condition_operator={"marker_type": "BEFORE", "relation": "temporal"}),
    ]
    assert len(deduplicate_rules(variants)) == len(variants)


def test_exact_duplicate_merges_and_preserves_both_origins():
    first = rule(method="deontic_modal")
    second = rule(method="postposed_conditional")
    result = deduplicate_rules([first, second])
    assert len(result) == 1
    assert result[0]["duplicate_count"] == 2
    assert result[0]["source_methods"] == ["deontic_modal", "postposed_conditional"]
    assert len(result[0]["provenance"]) == 2


def test_partial_m1_and_full_m4_both_survive_with_overlap_group():
    partial = rule(method="deontic_modal")
    full = rule(
        method="postposed_conditional", condition="if pressure rises",
        condition_keyword="if", categorical=False,
    )
    result = deduplicate_rules([partial, full])
    assert len(result) == 2
    assert result[0]["possible_overlap_group_id"] == result[1]["possible_overlap_group_id"]
    assert result[0]["possible_overlap_group_size"] == 2


def test_process_row_keeps_two_agents():
    import rule_extractor as extractor
    rules, _ = extractor.process_row(
        "The owner must retain all inspection records. "
        "The operator must retain all inspection records."
    )
    matching = [item for item in rules if item.get("action") == "retain all inspection records"]
    assert len(matching) == 2
    assert {item.get("agent") for item in matching} == {"The owner", "The operator"}


def test_process_row_keeps_must_and_may():
    import rule_extractor as extractor
    rules, _ = extractor.process_row(
        "The operator must submit the report. The operator may submit the report."
    )
    matching = [item for item in rules if item.get("action") == "submit the report"]
    assert len(matching) == 2
    assert {item.get("modal_type") for item in matching} == {"obligation", "permission"}


def test_process_row_keeps_two_conditions():
    import rule_extractor as extractor
    rules, _ = extractor.process_row(
        "If a release occurs, the operator must notify EPA. "
        "If a permit expires, the operator must notify EPA."
    )
    matching = [item for item in rules if item.get("action") == "notify EPA"]
    assert len(matching) == 2
    assert {item.get("condition") for item in matching} == {
        "a release occurs", "a permit expires",
    }


def test_excel_frame_serializes_provenance_lists():
    import rule_extractor as extractor
    merged = deduplicate_rules([
        rule(method="deontic_modal"), rule(method="postposed_conditional")
    ])[0]
    frame = extractor._rules_excel_frame([merged])
    assert isinstance(frame.loc[0, "source_methods"], str)
    assert isinstance(frame.loc[0, "provenance"], str)


def test_keep_duplicates_marks_recurring():
    result = deduplicate_rules([rule(), rule()], keep_duplicates=True)
    assert len(result) == 2
    group_ids = {item["duplicate_group_id"] for item in result}
    assert len(group_ids) == 1
    for item in result:
        assert item["review_comment"].startswith("korduv reegel")
        assert item["duplicate_count"] == 2
        assert item["deduplication_version"]


def test_keep_duplicates_leaves_singletons_untouched():
    result = deduplicate_rules(
        [rule(agent="the owner"), rule(agent="the operator")],
        keep_duplicates=True,
    )
    assert len(result) == 2
    for item in result:
        assert "review_comment" not in item
        assert "duplicate_group_id" not in item


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
    print(f"PASS: {len(tests)} rule deduplication tests")
