"""Negation loss and scope mutations; no source label proves output polarity."""
from test_deterministic_rule_risk import risk


def check(source, rendered, action, modal="must", kind="obligation", agent="The operator", condition=""):
    return risk(source, rendered, agent, condition, action, modal_type=kind,
                modal=modal, condition_keyword="if" if condition else "")


def scoped(result):
    return result["comparison"]["fields"]["rendered_action_negation"]


def test_active_negation_loss_rejected_with_either_assigned_type():
    for kind in ("obligation", "prohibition"):
        result = check("The operator must not store waste.",
                       "The operator must store waste.", "store waste", kind=kind)
        assert scoped(result)["status"] == "changed", result
        assert result["acceptance_status"] == "rejected", result
        assert result["comparison"]["deterministic_acceptance"]["criteria"]["D4_deontic_accuracy"]["status"] == "fail"


def test_original_hazardous_waste_probe_rejected():
    result = check("The operator must not store hazardous waste on site.",
                   "The operator must store hazardous waste on site.",
                   "store hazardous waste on site")
    assert result["acceptance_status"] == "rejected", result
    assert scoped(result)["status"] == "changed", result


def test_unavailable_rendered_parser_requires_review():
    from unittest.mock import patch
    with patch("negation_scope._rendered_groups", side_effect=RuntimeError("unavailable")):
        result = check("The operator must not store waste.",
                       "The operator must not store waste.", "store waste", "must not", "prohibition")
    assert scoped(result)["status"] == "unresolved", result
    assert result["acceptance_status"] == "review", result


def test_passive_negation_loss_rejected():
    result = check("Waste must not be stored on site.", "Waste must be stored on site.",
                   "be stored on site", agent="Waste")
    assert scoped(result)["status"] == "changed", result
    assert result["acceptance_status"] == "rejected", result


def test_negative_modal_and_action_renderings_preserved():
    for modal, action in (("must not", "store waste"), ("must", "not store waste")):
        result = check("The operator must not store waste.",
                       "The operator must not store waste.", action, modal, "prohibition")
        assert scoped(result)["status"] == "preserved", result
        assert result["acceptance_status"] == "accepted", result


def test_source_annotations_do_not_prove_rendering_preservation():
    result = check("The operator must not store waste.", "The operator must store waste.",
                   "not store waste", "must not", "prohibition")
    assert scoped(result)["status"] == "changed", result
    assert result["acceptance_status"] == "rejected", result


def test_passive_negative_rendering_preserved():
    result = check("Waste must not be stored on site.", "Waste must not be stored on site.",
                   "be stored on site", "must not", "prohibition", agent="Waste")
    assert scoped(result)["status"] == "preserved", result
    assert result["acceptance_status"] != "rejected", result


def test_exemptions_are_not_prohibitions():
    for source in ("The operator does not have to store waste.", "The operator need not store waste."):
        result = check(source, "The operator must not store waste.", "store waste", "must not", "prohibition")
        assert scoped(result)["status"] in {"changed", "unresolved"}, result
        assert result["acceptance_status"] != "accepted", result


def test_exemption_rendering_keeps_operator_scope():
    for source in ("The operator does not have to store waste.", "The operator need not store waste."):
        result = check(source, "The operator need not store waste.", "store waste", "need not", "exemption")
        assert scoped(result)["status"] in {"preserved", "unresolved"}, result
        assert result["acceptance_status"] != "rejected", result


def test_condition_negation_does_not_cover_action_loss():
    condition = "the alarm does not work"
    result = check("If the alarm does not work, the operator must not store waste.",
                   "IF the alarm does not work THEN the operator must store waste", "store waste",
                   condition=condition)
    assert scoped(result)["status"] == "changed", result
    assert result["acceptance_status"] == "rejected", result


def test_relative_clause_negation_does_not_cover_action_loss():
    result = check("The operator who does not hold a permit must not store waste.",
                   "The operator who does not hold a permit must store waste.", "store waste",
                   agent="The operator who does not hold a permit")
    assert scoped(result)["status"] == "changed", result
    assert result["acceptance_status"] == "rejected", result


def test_second_coordinated_negation_does_not_cover_first_loss():
    result = check("The operator must not store waste and must not discharge water.",
                   "The operator must store waste and must not discharge water.",
                   "store waste and must not discharge water", kind="prohibition")
    assert scoped(result)["status"] == "changed", result
    assert result["acceptance_status"] == "rejected", result


def test_affirmative_rule_still_accepted():
    result = check("The operator must store waste.", "The operator must store waste.", "store waste")
    assert result["acceptance_status"] == "accepted", result


def test_ambiguously_repeated_predicate_requires_review():
    result = check("The operator must not store waste and must store records.",
                   "The operator must store waste and must not store records.",
                   "store waste and must not store records", kind="prohibition")
    assert scoped(result)["status"] == "unresolved", result
    assert result["acceptance_status"] != "accepted", result
