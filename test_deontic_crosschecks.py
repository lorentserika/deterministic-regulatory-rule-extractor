import json
import sqlite3

import stanza_clauses
from deontic_crosschecks import (
    evaluate_deontic_crosschecks,
    initialize_crosscheck_schema,
    lexdemod_crosscheck,
    rebuild_crosscheck_index,
)


def deontic(agent, modal, modal_type, condition="", action="submit the report"):
    return {
        "agent": {"text": agent},
        "modal": {"text": modal},
        "modal_type": modal_type,
        "condition": {"text": condition},
        "action": {"text": action},
    }


def semantic(status="pass", **states):
    names = (
        "modality", "condition", "action_predicate", "agent", "negation",
        "numbers", "quantifiers", "entities",
    )
    fields = {
        name: {"status": states.get(name, "preserved" if name not in
                {"numbers", "quantifiers"} else "not_applicable")}
        for name in names
    }
    failures = [name for name, value in states.items()
                if value in {"missing", "changed"}]
    unresolved = [name for name, value in states.items() if value == "unresolved"]
    return {
        "flags": [],
        "comparison": {
            "status": status,
            "fields": fields,
            "failures": failures,
            "unresolved": unresolved,
        },
    }


def test_lexdemod_obligation_passes():
    result = lexdemod_crosscheck(
        "The operator must submit the report.",
        deontic("The operator", "must", "obligation"),
    )
    assert result["status"] == "pass", result
    assert result["detected_labels"] == ["obligation"]


def test_lexdemod_may_not_is_not_reduced_to_may():
    result = lexdemod_crosscheck(
        "The operator may not discharge waste.",
        deontic("The operator", "may not", "prohibition", action="discharge waste"),
    )
    assert result["status"] == "pass", result
    assert result["detected_labels"] == ["prohibition"]


def test_lexdemod_exemption_maps_to_no_obligation():
    result = lexdemod_crosscheck(
        "The operator is not required to submit the report.",
        deontic("The operator", "is not required to", "exemption"),
    )
    assert result["status"] == "pass", result
    assert result["detected_labels"] == ["no_obligation"]


def test_lexdemod_missing_agent_requires_review():
    result = lexdemod_crosscheck(
        "The report must be submitted.", deontic("", "must", "obligation"))
    assert result["status"] == "review", result
    assert "explicit_agent_missing" in result["issues"]


def test_lexdemod_epistemic_may_fails_agent_specific_check():
    evidence = semantic()
    evidence["flags"] = ["epistemic_may_risk"]
    result = lexdemod_crosscheck(
        "Flood water may have high levels of hazardous substances.",
        deontic("Flood water", "may", "permission", action="have high levels"),
        evidence,
    )
    assert result["status"] == "fail", result


def test_recommendation_is_outside_lexdemod_mapping():
    result = lexdemod_crosscheck(
        "The operator should inspect the facility.",
        deontic("The operator", "should", "recommendation", action="inspect the facility"),
    )
    assert result["status"] == "not_applicable", result


def test_imperative_normalization_is_outside_lexdemod_task():
    value = deontic("you", "always", "obligation", action="put generators outside")
    result = evaluate_deontic_crosschecks(
        "Always put generators outside.", value, semantic(),
        method="operational_signal",
    )
    assert result["lexdemod"]["status"] == "not_applicable", result
    assert result["dragoni"]["status"] == "pass", result


def test_dragoni_branch_fails_when_condition_is_missing():
    result = evaluate_deontic_crosschecks(
        "If a spill occurs, the operator must report it.",
        deontic("the operator", "must", "obligation", condition=""),
        semantic("fail", condition="missing"),
    )
    assert result["status"] == "fail", result
    assert "condition_not_preserved" in result["dragoni"]["issues"]


def test_optional_stanza_branch_aligns_sbar():
    original = stanza_clauses.conditional_conditions
    original_get_nlp = stanza_clauses.get_nlp
    stanza_clauses.conditional_conditions = lambda _: ({
            "keyword": "if", "text": "a spill occurs",
            "clause_text": "If a spill occurs", "negated": False,
        },)
    stanza_clauses.get_nlp = lambda: object()
    try:
        result = evaluate_deontic_crosschecks(
            "If a spill occurs, the operator must report it.",
            deontic("the operator", "must", "obligation", condition="a spill occurs"),
            semantic(), use_constituency=True,
        )
    finally:
        stanza_clauses.conditional_conditions = original
        stanza_clauses.get_nlp = original_get_nlp
    assert result["status"] == "pass", result
    constituency = result["dragoni"]["branches"]["constituency"]
    assert constituency["status"] == "parsed"
    assert constituency["best_condition_coverage"] == 1.0


def test_normalized_crosscheck_index():
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE rules(id INTEGER PRIMARY KEY, deontic TEXT)")
    value = evaluate_deontic_crosschecks(
        "The operator must submit the report.",
        deontic("The operator", "must", "obligation"), semantic(),
    )
    con.execute(
        "INSERT INTO rules VALUES (?, ?)",
        (1, json.dumps({"deontic_crosschecks": value})),
    )
    initialize_crosscheck_schema(con)
    counts = rebuild_crosscheck_index(con, initialize=False)
    assert counts["indexed"] == 1
    assert con.execute(
        "SELECT combined_status FROM rule_deontic_crosschecks WHERE rule_id=1"
    ).fetchone()[0] == "pass"


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items())
             if name.startswith("test_") and callable(value)]
    for test in tests:
        test()
    print(f"deontic crosscheck tests passed: {len(tests)}")
