"""Regression tests for semantic-judge normativity separation."""

from gemma_kimi_semantic_pipeline import (
    KIMI_JUDGE_PROMPT,
    normalize_judge_result,
    validate_judge_result,
)


def judgment(source_normative="yes", verdict="ok", issues=None,
             normativity_reason="The source expresses an obligation."):
    return {
        "source_normative": source_normative,
        "normativity_reason": normativity_reason,
        "verdict": verdict,
        "issues": list(issues or []),
        "reason": "The rule preserves the source.",
        "component_ok": {
            "agent": True,
            "condition": True,
            "action": True,
            "modal_type": True,
        },
        "component_issues": [],
        "confidence": "high",
    }


def validate(value):
    return validate_judge_result(normalize_judge_result(value))


def expect_value_error(fragment, value):
    try:
        validate(value)
    except ValueError as exc:
        assert fragment in str(exc), exc
        return
    raise AssertionError(f"Expected ValueError containing {fragment!r}")


def test_normative_source_and_rule_verdict_are_separate():
    result = judgment(
        source_normative="yes",
        verdict="not_ok",
        issues=["wrong_span_boundary"],
    )
    assert validate(result)["source_normative"] == "yes"


def test_non_normative_source_requires_matching_issue():
    result = judgment(
        source_normative="no",
        verdict="not_ok",
        issues=[],
        normativity_reason="The source is descriptive, not normative.",
    )
    expect_value_error("requires non_normative_source", result)


def test_non_normative_issue_is_forbidden_for_normative_source():
    result = judgment(
        source_normative="yes",
        verdict="not_ok",
        issues=["non_normative_source"],
    )
    expect_value_error("conflicts", result)


def test_reason_cannot_affirm_norm_while_label_denies_it():
    result = judgment(
        source_normative="no",
        verdict="not_ok",
        issues=["non_normative_source"],
        normativity_reason="The source contains a conditional norm.",
    )
    expect_value_error("affirms a norm", result)


def test_uncertain_normativity_cannot_produce_ok_verdict():
    result = judgment(
        source_normative="uncertain",
        verdict="ok",
        issues=[],
        normativity_reason="The source may report a legal requirement.",
    )
    expect_value_error("requires not_ok", result)


def test_prompt_does_not_treat_bare_if_then_as_normative():
    assert "IF/THEN form alone is\nnot normative" in KIMI_JUDGE_PROMPT
    assert "statute, regulation or order" in KIMI_JUDGE_PROMPT


if __name__ == "__main__":
    tests = [
        test_normative_source_and_rule_verdict_are_separate,
        test_non_normative_source_requires_matching_issue,
        test_non_normative_issue_is_forbidden_for_normative_source,
        test_reason_cannot_affirm_norm_while_label_denies_it,
        test_uncertain_normativity_cannot_produce_ok_verdict,
        test_prompt_does_not_treat_bare_if_then_as_normative,
    ]
    for test in tests:
        test()
        print(f"[OK] {test.__name__}")
