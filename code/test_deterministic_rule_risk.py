"""Regression tests for deterministic rule review-risk assessment."""

import json
import sqlite3
import spacy

from deterministic_rule_risk import (
    NORMATIVE_SCOPE_VERSION,
    assess_rule_risk,
    build_semantic_signatures,
    finalize_risk,
    initialize_quality_risk_schema,
    rebuild_quality_risk_index,
    resolve_signature_flags,
)
from structured_semantics import enrich_deontic
import deterministic_rule_risk as extractor_risk


NLP = spacy.load("en_core_web_sm")


def annotation(text):
    doc = NLP(text)
    groups = []
    for sent in doc.sents:
        tokens = []
        for token in sent:
            tokens.append({
                "text": token.text,
                "lemma": token.lemma_,
                "pos": token.pos_,
                "tag": token.tag_,
                "dep": token.dep_,
                "head": token.head.i - sent.start,
                "ent_type": token.ent_type_,
            })
        groups.append({"sentence": sent.text, "tokens": tokens})
    return groups


def risk(source, rule, agent, condition, action, modal_type="obligation",
         method="deontic_modal", modal="must", condition_keyword=""):
    groups = annotation(source)
    deontic = {
        "agent": {"text": agent, "annotation": []},
        "condition": {"text": condition, "annotation": []},
        "action": {"text": action, "annotation": []},
        "else_action": {"text": "", "annotation": []},
        "modal": {"text": modal, "annotation": []},
        "modal_type": modal_type,
        "rule_type": "normative",
        "condition_keyword": condition_keyword,
    }
    enriched = enrich_deontic(deontic, groups, source)
    return assess_rule_risk(source, rule, enriched, groups, method)


def test_complete_conditional_is_low_risk():
    result = risk(
        "If an inspection reveals a violation, the operator must submit the "
        "report and notify the agency.",
        "IF an inspection reveals a violation THEN the operator must submit "
        "the report and notify the agency",
        "the operator", "an inspection reveals a violation",
        "submit the report and notify the agency",
    )
    assert result["risk_level"] == "low", result
    assert not result["manual_review_required"]
    assert result["acceptance_status"] == "accepted", result
    assert result["output_policy"]["formalization_eligible"] is True, result
    assert result["comparison"]["status"] == "pass", result["comparison"]
    assert result["comparison"]["fields"]["condition"]["status"] == "preserved"


def test_passive_need_with_unresolved_bearer_remains_reviewable():
    result = risk(
        "Domestic markets for recycled materials need to be strengthened.",
        "Domestic markets for recycled materials must be strengthened.",
        "Domestic markets for recycled materials", "",
        "be strengthened", modal_type="obligation", modal="need to",
    )
    assert "ambiguous_normative_trigger" in result["flags"], result
    assert result["manual_review_required"], result


def test_preposed_discourse_marker_is_not_required_in_action():
    result = risk(
        "For example, the 2017 inventory should use eGRID2016.",
        "The 2017 inventory should use eGRID2016.",
        "the 2017 inventory", "", "use eGRID2016",
        modal_type="recommendation", modal="should",
    )
    assert "action_truncated" not in result["flags"], result


def test_local_if_applicable_may_remain_inside_action():
    result = risk(
        "The agent must initial these statements or enter N/A if not applicable.",
        "The agent must initial these statements or enter N/A if not applicable.",
        "The agent", "",
        "initial these statements or enter N/A if not applicable",
    )
    assert "condition_missing" not in result["flags"], result
    assert not result["manual_review_required"], result


def test_supported_lexical_normative_predicates_are_direct_cues():
    encouraged = risk(
        "Users are encouraged to review the webpage.",
        "Users should review the webpage.", "Users", "", "review the webpage",
        modal_type="recommendation", modal="are encouraged to",
    )
    authorized = risk(
        "The OSC is authorized to oversee response actions.",
        "The OSC may oversee response actions.", "The OSC", "",
        "oversee response actions", modal_type="permission",
        modal="is authorized to",
    )
    for result in (encouraged, authorized):
        assert "normative_trigger_absent" not in result["flags"], result
        assert "action_predicate_missing" not in result["flags"], result


def test_embedded_condition_and_normalized_number_do_not_raise_false_alarm():
    embedded = risk(
        "Recipients must follow the terms that were applicable when the award "
        "was funded.",
        "Recipients must follow the terms that were applicable when the award "
        "was funded.",
        "Recipients", "",
        "follow the terms that were applicable when the award was funded",
    )
    numbered = risk(
        "Contracts should include clause 1552.211-79.",
        "Contracts should include clause 1552.211-79.",
        "Contracts", "", "include clause 1552.211-79",
        modal_type="recommendation", modal="should",
    )
    assert "condition_missing" not in embedded["flags"], embedded
    assert "number_missing" not in numbered["flags"], numbered


def test_missing_condition_is_high_risk():
    result = risk(
        "If mold is a problem in your home, you must clean up the mold.",
        "You must clean up the mold.", "you", "", "clean up the mold",
    )
    assert "condition_missing" in result["flags"]
    assert result["risk_level"] == "high"
    assert result["comparison"]["status"] == "fail"
    assert result["comparison"]["fields"]["condition"]["status"] == "missing"
    assert result["acceptance_status"] == "rejected", result
    assert result["output_policy"]["formalization_eligible"] is False, result


def test_changed_modality_fails_signature_comparison():
    result = risk(
        "The operator must submit the report.",
        "The operator may submit the report.", "The operator", "",
        "submit the report", modal_type="permission", modal="may",
    )
    assert result["comparison"]["fields"]["modality"]["status"] == "changed"
    assert "modal_force_risk" in result["flags"]


def test_not_required_is_resolved_as_exemption():
    result = risk(
        "The operator is not required to submit the report.",
        "The operator is not required to submit the report.",
        "The operator", "", "submit the report",
        modal_type="exemption", modal="is not required to",
    )
    field = result["comparison"]["fields"]["modality"]
    assert field["status"] == "preserved", field
    assert field["source"] == "exemption", field

    bare = risk(
        "Although cleanup is not required, monitoring must continue.",
        "Cleanup is not required.", "", "", "Cleanup is not required",
        modal_type="exemption", modal="is not required",
        method="modalless_obligation",
    )
    bare_field = bare["comparison"]["fields"]["modality"]
    assert bare_field["status"] == "preserved", bare_field
    assert "modal_force_risk" not in bare["flags"], bare


def test_copular_action_is_canonicalized_to_complement():
    result = risk(
        "The EPA has to be as productive as possible.",
        "The EPA must be as productive as possible.",
        "The EPA", "", "be as productive as possible",
        modal_type="obligation", modal="has to",
    )
    field = result["comparison"]["fields"]["action_predicate"]
    assert field["status"] == "preserved", field
    assert "productive" in field["source"], field


def test_nested_may_does_not_override_primary_should():
    result = risk(
        "You should keep children away from material that may be polluted.",
        "You should keep children away from material that may be polluted.",
        "You", "", "keep children away from material that may be polluted",
        modal_type="recommendation", modal="should",
    )
    field = result["comparison"]["fields"]["modality"]
    assert field["status"] == "preserved", field
    assert field["source"] == "recommendation", field


def test_nested_must_does_not_override_assigned_may():
    result = risk(
        "OMB may approve the request or define conditions that must be met.",
        "OMB may approve the request or define conditions that must be met.",
        "OMB", "", "approve the request or define conditions that must be met",
        modal_type="permission", modal="may",
    )
    assert result["comparison"]["fields"]["modality"]["status"] == "preserved"
    assert result["comparison"]["fields"]["agent"]["status"] == "preserved"


def test_responsible_for_outscopes_nested_may():
    result = risk(
        "OSHA is responsible for establishing standards for workers who may "
        "be exposed to asbestos.",
        "OSHA is responsible for establishing standards for workers who may "
        "be exposed to asbestos.",
        "OSHA", "", "establishing standards for workers who may be exposed to asbestos",
        modal_type="obligation", modal="is responsible for",
    )
    assert result["comparison"]["fields"]["modality"]["status"] == "preserved"
    assert result["comparison"]["fields"]["agent"]["status"] in {
        "preserved", "not_applicable"
    }


def test_relative_pronoun_agent_resolves_to_antecedent():
    result = risk(
        "Flood water can contain hazards which may affect your health.",
        "Hazards may affect your health.",
        "hazards", "", "affect your health",
        modal_type="permission", modal="may",
    )
    assert result["comparison"]["fields"]["agent"]["status"] == "preserved"


def test_nominal_requirement_source_is_not_norm_bearer():
    result = risk(
        "The agency requires a completed application.",
        "A completed application is required.",
        "", "", "A completed application is required",
        modal_type="obligation", method="modalless_obligation", modal="requires",
    )
    assert result["comparison"]["fields"]["agent"]["status"] == "not_applicable"
    assert result["comparison"]["fields"]["action_predicate"]["status"] == "preserved"


def test_nominal_requirement_source_is_rejected_as_agent():
    result = risk(
        "The agency requires a completed application.",
        "A completed application is required.",
        "The agency", "", "A completed application is required",
        modal_type="obligation", method="modalless_obligation", modal="requires",
    )
    field = result["comparison"]["fields"]["agent"]
    assert field["status"] == "changed", field
    assert "source of a nominal requirement" in field["reason"]


def test_constitutive_relation_has_compatible_signature():
    source = "A major source is defined as a facility that emits pollutants."
    groups = annotation(source)
    deontic = {
        "agent": {"text": "", "annotation": []},
        "condition": {"text": "", "annotation": []},
        "action": {"text": "", "annotation": []},
        "else_action": {"text": "", "annotation": []},
        "modal": {"text": "is defined as", "annotation": []},
        "modal_type": "constitutive",
        "rule_type": "constitutive",
        "constitutive_relation": "defined_as",
        "definiendum": {"text": "A major source", "annotation": []},
        "definiens": {
            "text": "a facility that emits pollutants", "annotation": []
        },
    }
    enriched = enrich_deontic(deontic, groups, source)
    signatures = build_semantic_signatures(
        source, enriched, groups, "constitutive_rule"
    )
    assert signatures["comparison"]["fields"]["modality"]["status"] == "preserved"
    assert signatures["comparison"]["fields"]["action_predicate"]["status"] == "preserved"


def test_missing_coordinated_action_is_high_risk():
    result = risk(
        "The operator must submit the report and notify the agency.",
        "The operator must submit the report.", "The operator", "",
        "submit the report",
    )
    assert "action_predicate_missing" in result["flags"], result


def test_source_clause_frame_is_independent_of_truncated_action_component():
    result = risk(
        "The operator must submit the report and notify the agency.",
        "The operator must submit the report.", "The operator", "",
        "submit the report",
    )
    clause = result["source_signature"]["normative_clause"]
    roots = {tuple(position) for position in clause["action_roots"]}
    assert roots == {(0, 3), (0, 7)}, clause
    assert result["comparison"]["fields"]["action_predicate"]["status"] == "missing"


def test_background_main_clause_is_outside_selected_normative_action():
    result = risk(
        "Mexico regulates shipments to the U.S., so importers must submit "
        "import notices to EPA.",
        "Importers must submit import notices to EPA.", "importers", "",
        "submit import notices to EPA",
    )
    assert "action_predicate_missing" not in result["flags"], result
    assert result["metrics"]["expected_action_predicate_count"] == 1
    assert result["comparison"]["fields"]["action_predicate"]["status"] == "preserved"


def test_normative_scope_excludes_background_clause():
    result = risk(
        "Mexico regulates shipments to the U.S., so importers must submit "
        "import notices to EPA.",
        "Importers must submit import notices to EPA.", "importers", "",
        "submit import notices to EPA",
    )
    scope = result["normative_scope"]
    assert scope["version"] == NORMATIVE_SCOPE_VERSION
    assert scope["source"]["status"] == "resolved"
    assert scope["comparison"]["status"] == "preserved"
    assert "Mexico" in scope["source"]["excluded_context_text"]
    assert "submit" in scope["source"]["protected_text"]


def test_normative_scope_marks_restrictive_agent_material_as_protected():
    result = risk(
        "Facilities that store hazardous waste must submit reports.",
        "Facilities must submit reports.", "Facilities", "",
        "submit reports",
    )
    scope = result["normative_scope"]
    assert scope["comparison"]["status"] == "changed"
    agent = scope["comparison"]["components"]["agent"]
    assert agent["status"] == "partial"
    assert "hazardous" in agent["missing_protected_text"]


def test_normative_scope_preserves_explicit_condition_and_action():
    result = risk(
        "If the facility detects a spill, the operator must report the spill.",
        "IF the facility detects a spill THEN the operator must report the spill",
        "the operator", "the facility detects a spill", "report the spill",
    )
    scope = result["normative_scope"]
    assert scope["source"]["status"] == "resolved"
    assert scope["comparison"]["status"] == "preserved"
    assert scope["comparison"]["components"]["condition"]["status"] == "aligned"


def test_normative_scope_marks_missing_postposed_action_material():
    result = risk(
        "Get a fridge thermometer to be sure of safe storage temperatures if "
        "you lose electricity.",
        "IF you lose electricity THEN to be sure of safe storage temperatures",
        "", "you lose electricity", "to be sure of safe storage temperatures",
        method="postposed_conditional", modal_type="explicit_conditional",
        modal="",
    )
    scope = result["normative_scope"]
    assert scope["source"]["status"] == "resolved"
    action = scope["comparison"]["components"]["action"]
    assert action["status"] == "partial"
    assert "thermometer" in action["missing_protected_text"]


def test_relative_background_predicate_is_not_required_in_action():
    result = risk(
        "Hazardous waste that is destined for land disposal must meet all "
        "applicable treatment standards.",
        "Hazardous waste must meet all applicable treatment standards.",
        "Hazardous waste", "", "meet all applicable treatment standards",
    )
    assert "action_predicate_missing" not in result["flags"], result
    assert "destine" not in result["metrics"].get("missing_action_predicates", [])


def test_purpose_adjunct_predicate_is_not_required_in_prohibition_action():
    result = risk(
        "To protect your privacy, please do not include your email address.",
        "You must not include your email address.", "you", "",
        "include your email address", modal_type="prohibition",
        method="operational_signal", modal="do not",
    )
    assert "action_predicate_missing" not in result["flags"], result
    assert "protect" not in result["metrics"].get("missing_action_predicates", [])


def test_purpose_adjunct_is_not_an_active_require_action():
    result = risk(
        "To demonstrate continuous compliance, some standards require sources "
        "to utilize continuous emission monitors.",
        "Sources must utilize continuous emission monitors.", "sources", "",
        "utilize continuous emission monitors", method="modalless_obligation",
        modal="require",
    )
    action_field = result["comparison"]["fields"]["action_predicate"]
    assert action_field["status"] == "preserved", action_field
    assert "demonstrate" not in action_field["source"], action_field
    assert "action_predicate_missing" not in result["flags"], result


def test_active_require_normative_source_is_compared_separately():
    source = (
        "Some standards require sources to utilize continuous emission monitors."
    )
    groups = annotation(source)
    deontic = {
        "agent": {"text": "sources", "annotation": []},
        "condition": {"text": "", "annotation": []},
        "action": {
            "text": "utilize continuous emission monitors", "annotation": [],
        },
        "else_action": {"text": "", "annotation": []},
        "modal": {"text": "require", "annotation": []},
        "normative_source": {"text": "Some standards", "annotation": []},
        "modal_type": "obligation",
        "rule_type": "normative",
    }
    enriched = enrich_deontic(deontic, groups, source)
    preserved = assess_rule_risk(
        source, "Sources must utilize continuous emission monitors.",
        enriched, groups, "modalless_obligation",
    )
    assert preserved["comparison"]["fields"]["normative_source"]["status"] == "preserved", preserved
    assert "normative_source_missing" not in preserved["flags"], preserved

    enriched["normative_source"] = {"text": "", "annotation": []}
    missing = assess_rule_risk(
        source, "Sources must utilize continuous emission monitors.",
        enriched, groups, "modalless_obligation",
    )
    assert missing["comparison"]["fields"]["normative_source"]["status"] == "missing", missing
    assert "normative_source_missing" in missing["flags"], missing


def test_m0_accepts_agentive_operator_with_explainable_wordnet_evidence():
    result = risk(
        "The operator may discharge wastewater.",
        "The operator may discharge wastewater.", "The operator", "",
        "discharge wastewater", modal_type="permission", modal="may",
    )
    bearer = result["source_signature"]["norm_bearer"]
    assert bearer["status"] == "accepted", bearer
    candidate = bearer["candidates"][0]
    assert candidate["head"] == "operator"
    assert candidate["agentive_synset_count"] >= 1
    assert result["comparison"]["fields"]["norm_bearer"]["status"] == "preserved"


def test_may_action_exposes_wordnet_profile_without_deciding_permission():
    result = risk(
        "The operator may submit a report.",
        "The operator may submit a report.", "The operator", "",
        "submit a report", modal_type="permission", modal="may",
    )
    profiles = result["source_signature"]["action"]["wordnet_profiles"]
    assert [profile["lemma"] for profile in profiles] == ["submit"], profiles
    assert profiles[0]["agentive_sense_count"] > 0
    assert profiles[0]["similar_to_used"] is False


def test_m0_rejects_descriptive_result_as_permission_holder():
    result = risk(
        "The results may provide information to EPA.",
        "The results may provide information to EPA.", "The results", "",
        "provide information to EPA", modal_type="permission", modal="may",
    )
    bearer = result["source_signature"]["norm_bearer"]
    assert bearer["status"] == "rejected", bearer
    assert "norm_bearer_rejected" in result["flags"], result
    assert result["comparison"]["fields"]["norm_bearer"]["status"] == "rejected"


def test_expected_m1_component_spans_are_preserved_for_complete_rule():
    result = risk(
        "If an inspection reveals a violation, the operator must submit the "
        "report to EPA.",
        "IF an inspection reveals a violation THEN the operator must submit "
        "the report to EPA", "the operator",
        "an inspection reveals a violation", "submit the report to EPA",
    )
    fields = result["comparison"]["fields"]
    assert fields["agent_span"]["status"] == "preserved", fields["agent_span"]
    assert fields["condition_span"]["status"] == "preserved", fields["condition_span"]
    assert fields["action_span"]["status"] == "preserved", fields["action_span"]


def test_when_advmod_clause_is_an_expected_condition():
    source = (
        "When the technology would impose an undue burden, EPA shall provide "
        "an alternative."
    )
    result = risk(
        source,
        "IF the technology would impose an undue burden THEN EPA must provide "
        "an alternative",
        "EPA", "the technology would impose an undue burden",
        "provide an alternative", modal_type="obligation", modal="shall",
    )
    fields = result["comparison"]["fields"]
    assert fields["condition_span"]["status"] == "preserved", fields["condition_span"]
    assert fields["action_span"]["status"] == "preserved", fields["action_span"]


def test_top_level_condition_is_separated_from_nested_action_time_clause():
    source = (
        "Once the flood water recedes, the firm must remove wet drywall "
        "before mold begins to grow."
    )
    result = risk(
        source,
        "IF the flood water recedes THEN the firm must remove wet drywall "
        "before mold begins to grow",
        "the firm", "the flood water recedes",
        "remove wet drywall before mold begins to grow",
    )
    fields = result["comparison"]["fields"]
    assert fields["condition_span"]["status"] == "preserved", fields["condition_span"]
    assert fields["action_span"]["status"] == "preserved", fields["action_span"]


def test_source_grounded_fronted_infinitive_condition_is_reviewed_not_rejected():
    source = (
        "To qualify as hazardous waste, a material must fit a listed category."
    )
    result = risk(
        source,
        "IF To qualify as hazardous waste THEN a material must fit a listed "
        "category",
        "a material", "To qualify as hazardous waste",
        "fit a listed category",
    )
    field = result["comparison"]["fields"]["condition_span"]
    assert field["status"] == "unresolved", field
    assert result["comparison"]["fields"]["condition"]["status"] == "unresolved"
    assert result["comparison"]["deterministic_acceptance"]["status"] == "review"


def test_agent_span_allows_restrictive_prepositional_and_clausal_modifiers():
    source = (
        "Anyone with knowledge of misconduct involving the agency should "
        "contact the inspector."
    )
    result = risk(
        source, source,
        "Anyone with knowledge of misconduct involving the agency", "",
        "contact the inspector", modal_type="recommendation", modal="should",
    )
    field = result["comparison"]["fields"]["agent_span"]
    assert field["status"] == "preserved", field


def test_action_span_allows_subjects_inside_retained_restrictive_clauses():
    source = (
        "We may store information we collect to help us understand our "
        "visitors."
    )
    result = risk(
        source, source, "We", "",
        "store information we collect to help us understand our visitors",
        modal_type="permission", modal="may",
    )
    field = result["comparison"]["fields"]["action_span"]
    assert field["status"] == "preserved", field


def test_selected_nested_modal_action_is_not_blocked_by_outer_modal_scope():
    source = "You should be aware that smoke may enter your home."
    result = risk(
        source, source, "smoke", "", "enter your home",
        modal_type="permission", modal="may",
    )
    field = result["comparison"]["fields"]["action_span"]
    assert field["status"] == "preserved", field


def test_selected_coordinated_modal_action_is_not_blocked_by_first_conjunct():
    source = (
        "The temperature must be at least 130 F but should not have a "
        "forceful airflow."
    )
    result = risk(
        source, "The temperature should not have a forceful airflow.",
        "", "", "not have a forceful airflow",
        modal_type="prohibition", modal="should not",
    )
    field = result["comparison"]["fields"]["action_span"]
    assert field["status"] == "preserved", field


def test_expected_action_span_detects_missing_object_without_predicate_loss():
    result = risk(
        "The operator must submit the annual report to EPA.",
        "The operator must submit.", "The operator", "", "submit",
    )
    field = result["comparison"]["fields"]["action_span"]
    assert field["status"] == "too_narrow", field
    assert "action_truncated" in result["flags"], result


def test_expected_action_span_detects_absorbed_background_clause():
    result = risk(
        "EPA notes that the operator must submit the annual report.",
        "The operator must submit the annual report.", "the operator", "",
        "notes that the operator must submit the annual report",
    )
    field = result["comparison"]["fields"]["action_span"]
    assert field["status"] == "too_wide", field
    assert "action_wrong_span" not in result["flags"], result


def test_three_way_normativity_gate_preserves_active_permission():
    result = risk(
        "The operator may submit the annual report.",
        "The operator may submit the annual report.", "The operator", "",
        "submit the annual report", modal_type="permission", modal="may",
    )
    field = result["comparison"]["fields"]["normativity"]
    assert field["status"] == "preserved", field
    assert "non_normative_source_risk" not in result["flags"], result


def test_three_way_normativity_gate_rejects_epistemic_may():
    result = risk(
        "The results may provide information to EPA.",
        "The results may provide information to EPA.", "The results", "",
        "provide information to EPA", modal_type="permission", modal="may",
    )
    field = result["comparison"]["fields"]["normativity"]
    assert field["status"] == "rejected", field
    assert "non_normative_source_risk" in result["flags"], result


def test_m0_uses_explicit_by_agent_in_passive_clause():
    result = risk(
        "The report must be submitted by the operator.",
        "The operator must submit the report.", "the operator", "",
        "submit the report", modal_type="obligation", modal="must",
    )
    candidate = result["source_signature"]["norm_bearer"]["candidates"][0]
    assert candidate["syntactic_role"] == "passive_agent", candidate
    assert candidate["head"] == "operator", candidate
    assert result["metrics"]["passive_bearer_status"] == \
        "expressed_passive_agent", result["metrics"]


def test_m0_does_not_treat_passive_patient_as_expressed_actor():
    result = risk(
        "The report must be submitted within 30 days.",
        "The report must be submitted within 30 days.", "", "",
        "submit within 30 days", modal_type="obligation", modal="must",
    )
    bearer = result["source_signature"]["norm_bearer"]
    assert bearer["status"] == "review", bearer
    assert bearer["candidates"][0]["syntactic_role"] == "patient"
    assert result["comparison"]["fields"]["agent"]["status"] == "not_applicable"


def test_nonagentive_passive_patient_stored_as_agent_is_high_risk():
    result = risk(
        "The report must be submitted within 30 days.",
        "The report must be submitted within 30 days.", "The report", "",
        "be submitted within 30 days", modal_type="obligation", modal="must",
    )
    # claude-bearer-20261130: väljendamata kandjaga ustav passiiv ei ole
    # enam kõrge riskiga; kandja on märgitud väljendamata metrikates.
    # (passive_bearer_unexpressed lipp eemaldatakse aktsepteeritud reeglilt
    # olemasoleva fixRF5a reegli järgi.)
    assert result["acceptance_status"] == "accepted", result
    assert result["metrics"]["passive_bearer_status"] == \
        "unexpressed_bearer", result["metrics"]
    assert result["metrics"]["bearer_expression"]["bearer_status"] == \
        "unexpressed", result["metrics"]
    assert result["comparison"]["fields"]["agent_span"]["status"] == \
        "unexpressed_bearer", result["comparison"]["fields"]["agent_span"]


def test_agentive_passive_patient_is_not_automatically_rejected():
    result = risk(
        "Firms must be certified to conduct lead abatement activities.",
        "Firms must be certified to conduct lead abatement activities.",
        "Firms", "", "be certified to conduct lead abatement activities",
        modal_type="obligation", modal="must",
    )
    assert "passive_bearer_unexpressed" not in result["flags"], result
    assert result["metrics"]["passive_bearer_status"] == \
        "passive_patient_can_bear_norm", result["metrics"]
    bearer = result["source_signature"]["norm_bearer"]
    assert bearer["status"] == "accepted", bearer
    assert result["comparison"]["fields"]["agent_span"]["status"] == "preserved"


def test_nonagentive_passive_patient_stays_patient_without_invented_bearer():
    result = risk(
        "All homes should be tested for radon.",
        "All homes should be tested for radon.", "All homes", "",
        "be tested for radon", modal_type="recommendation", modal="should",
    )
    candidate = result["source_signature"]["norm_bearer"]["candidates"][0]
    assert candidate["decision"] == "not_expressed", candidate
    assert result["comparison"]["fields"]["agent_span"]["status"] == "unexpressed_bearer"
    expression = result["metrics"]["bearer_expression"]
    assert expression["agent_field_role"] == "passive_patient", expression
    assert expression["bearer_status"] == "unexpressed", expression
    assert expression["addressee_assignable"] is False, expression
    assert expression["action_performer"] is None, expression


def test_modal_have_to_uses_infinitive_as_action_core():
    result = risk(
        "You may have to replace absorbent materials such as ceiling tiles "
        "and carpet that become moldy.",
        "You must replace absorbent materials such as ceiling tiles and carpet "
        "that become moldy.",
        "You", "", "replace absorbent materials such as ceiling tiles and "
        "carpet that become moldy", modal_type="obligation", modal="may",
    )
    field = result["comparison"]["fields"]["action_span"]
    assert field["status"] != "too_narrow", field


def test_missing_negation_is_high_risk():
    result = risk(
        "The operator must not discharge waste.",
        "The operator must discharge waste.", "The operator", "",
        "discharge waste", modal_type="obligation",
    )
    assert "negation_missing" in result["flags"], result


def test_missing_number_is_high_risk():
    result = risk(
        "The operator must submit the report within 30 days.",
        "The operator must submit the report.", "The operator", "",
        "submit the report",
    )
    assert "number_missing" in result["flags"], result


def test_number_in_unrelated_semicolon_clause_is_out_of_scope():
    result = risk(
        "EPA's logo is a two-leaved flower; the full agency name may appear "
        "below the initials.",
        "The full agency name may appear below the initials.",
        "the full agency name", "", "appear below the initials",
        modal_type="permission", modal="may",
    )
    field = result["comparison"]["fields"]["numbers"]
    assert field["status"] == "not_applicable", field


def test_compact_legal_citation_number_is_preserved():
    source = (
        "A manifest does not need to accompany a shipment "
        "(Title 40 CFR section 261.4(d))."
    )
    result = risk(
        source,
        "A manifest is not required to accompany a shipment "
        "(Title 40 CFR section 261.4(d)).",
        "A manifest", "",
        "accompany a shipment (Title 40 CFR section 261.4(d))",
        modal_type="exemption", modal="does not need to",
    )
    field = result["comparison"]["fields"]["numbers"]
    assert field["status"] == "preserved", field


def test_condition_trigger_does_not_define_then_clause_modality():
    result = risk(
        "If you require immediate medical attention, call 911.",
        "IF you require immediate medical attention THEN call 911",
        "", "you require immediate medical attention", "call 911",
        modal_type="explicit_conditional", method="explicit_conditional", modal="",
    )
    field = result["comparison"]["fields"]["modality"]
    assert field["status"] == "preserved", field


def test_plain_imperative_is_not_non_normative():
    result = risk(
        "Report complaints, tips, and violations involving lead-based paint.",
        "You must report complaints, tips, and violations involving lead-based paint.",
        "", "", "Report complaints, tips, and violations involving lead-based paint",
        method="operational_signal", modal="",
    )
    assert "normative_trigger_absent" not in result["flags"], result
    assert "ambiguous_normative_trigger" not in result["flags"], result


def test_have_to_and_exemption_are_direct_normative_cues():
    obligation = risk(
        "Vehicle manufacturers have to meet emission standards.",
        "Vehicle manufacturers must meet emission standards.",
        "Vehicle manufacturers", "", "meet emission standards",
        modal="have to",
    )
    exemption = risk(
        "Handlers do not need to count airbag waste.",
        "Handlers are not required to count airbag waste.",
        "Handlers", "", "count airbag waste",
        modal_type="exemption", modal="do not need to",
    )
    for result in (obligation, exemption):
        assert "normative_trigger_absent" not in result["flags"], result
        assert "ambiguous_normative_trigger" not in result["flags"], result


def test_physical_require_remains_context_dependent():
    result = risk(
        "Established plants require little water beyond normal rainfall.",
        "Little water beyond normal rainfall is required.",
        "", "", "require little water beyond normal rainfall",
        method="modalless_obligation", modal="require",
    )
    assert "ambiguous_normative_trigger" in result["flags"], result
    assert "normative_trigger_absent" not in result["flags"], result


def test_legal_requiring_is_contextual_normative_evidence():
    result = risk(
        "The agency is requiring recordkeeping.",
        "Recordkeeping is required.",
        "", "", "require recordkeeping",
        method="modalless_obligation", modal="requiring",
    )
    assert "normative_trigger_absent" not in result["flags"], result
    assert "ambiguous_normative_trigger" not in result["flags"], result
    assert result["metrics"]["normative_cue_status"] == "contextual", result


def test_root_need_is_resolved_but_relative_need_remains_ambiguous():
    root_need = risk(
        "You need to submit the report.",
        "You must submit the report.", "You", "", "submit the report",
        modal="need to",
    )
    relative_need = risk(
        "The guide gives providers information they need to reduce exposure.",
        "Providers must reduce exposure.", "providers", "", "reduce exposure",
        modal="need to",
    )
    assert "ambiguous_normative_trigger" not in root_need["flags"], root_need
    assert root_need["metrics"]["normative_cue_status"] == "contextual"
    assert "ambiguous_normative_trigger" in relative_need["flags"], relative_need


def test_bare_if_then_is_a_descriptive_conditional_risk():
    result = risk(
        "If temperature rises, emissions increase.",
        "IF temperature rises THEN emissions increase",
        "emissions", "temperature rises", "emissions increase",
        modal_type="explicit_conditional", method="explicit_conditional", modal="",
    )
    assert "normative_trigger_absent" in result["flags"], result
    assert "descriptive_conditional_risk" in result["flags"], result


def test_untyped_conditional_is_rejected_only_with_rejected_bearer_evidence():
    decision = extractor_risk._source_normativity_decision(
        "If the temperature rises, emissions increase.",
        "explicit_conditional", "normative",
        {"value": "explicit_conditional"},
        {"norm_bearer_status": "rejected"},
        [], set(),
    )
    assert decision["decision"] == "non_normative", decision
    assert decision["confidence"] == "high", decision
    assert "m0_rejected_norm_bearer" in decision["evidence"], decision

    unresolved = extractor_risk._source_normativity_decision(
        "If the operator reports the spill, the record is updated.",
        "explicit_conditional", "normative",
        {"value": "explicit_conditional"},
        {"norm_bearer_status": "unresolved"},
        [], set(),
    )
    assert unresolved["decision"] == "review", unresolved
    assert unresolved["confidence"] == "medium", unresolved

    postposed = extractor_risk._source_normativity_decision(
        "Work from home if your job allows it.",
        "postposed_conditional", "normative",
        {"value": "explicit_conditional"},
        {"norm_bearer_status": "unresolved"},
        [], set(),
    )
    assert postposed["decision"] == "review", postposed


def test_single_token_action_does_not_crash():
    result = risk(
        "Submit", "You must submit", "you", "", "submit",
        modal_type="obligation", method="operational_signal", modal="must",
    )
    assert result["source_signature"]["action"]["predicates"], result


def test_narrow_condition_boundary_is_high_risk():
    result = risk(
        "If you suspect fraud, waste, abuse, or misconduct involving EPA, "
        "please report abuse to EPA.",
        "IF you suspect fraud THEN you must report abuse to EPA",
        "you", "you suspect fraud", "report abuse to EPA",
        method="explicit_conditional", modal="",
    )
    assert "condition_boundary_risk" in result["flags"], result


def test_non_root_action_is_high_risk():
    result = risk(
        "To protect your privacy, please do not include a phone number.",
        "You must not protect your privacy please include a phone number.",
        "you", "", "protect your privacy please include a phone number",
        modal_type="prohibition", method="operational_signal", modal="do not",
    )
    assert "action_root_mismatch" in result["flags"], result


def test_may_have_to_is_not_plain_permission():
    result = risk(
        "You may have to replace absorbent materials.",
        "You may replace absorbent materials.", "You", "",
        "replace absorbent materials", modal_type="permission", modal="may",
    )
    assert "compound_modal_risk" in result["flags"], result


def test_may_have_to_is_not_collapsed_to_plain_obligation():
    result = risk(
        "You may have to replace absorbent materials.",
        "You must replace absorbent materials.", "You", "",
        "replace absorbent materials", modal_type="obligation", modal="have to",
    )
    assert "compound_modal_risk" in result["flags"], result
    assert result["comparison"]["fields"]["modality"]["status"] == "unresolved"


def test_purpose_prefaced_negative_imperative_is_prohibition():
    result = risk(
        "To protect your privacy, please do not include a phone number.",
        "You must not include a phone number.", "you", "",
        "include a phone number", modal_type="prohibition",
        method="operational_signal", modal="do not",
    )
    assert "modal_force_risk" not in result["flags"], result
    assert result["comparison"]["fields"]["modality"]["status"] == "preserved"


def test_plural_agent_head_matches_singular_source_lemma():
    result = risk(
        "Air agencies should contact their regional office.",
        "Air agencies should contact their regional office.", "Air agencies", "",
        "contact their regional office", modal_type="recommendation", modal="should",
    )
    assert result["comparison"]["fields"]["agent"]["status"] == "preserved"
    assert "agent_subject_mismatch" not in result["flags"], result


def test_preposed_legal_context_is_not_action_content():
    result = risk(
        "In addition, under the 1990 CAA amendments, major stationary sources "
        "must obtain operating permits.",
        "Major stationary sources must obtain operating permits.",
        "major stationary sources", "", "obtain operating permits",
    )
    assert result["comparison"]["fields"]["numbers"]["status"] == "not_applicable"
    assert result["comparison"]["fields"]["entities"]["status"] == "preserved"
    assert "number_missing" not in result["flags"], result


def test_surface_predicate_can_preserve_parser_copular_analysis():
    result = risk(
        "Your plan should: Be multi-faceted and use integrated pest management "
        "techniques.",
        "Your plan should be multi-faceted and use integrated pest management "
        "techniques.",
        "Your plan", "", "be multi-faceted and use integrated pest management "
        "techniques", modal_type="recommendation", modal="should",
    )
    assert result["comparison"]["fields"]["action_predicate"]["status"] == "preserved"


def test_cut_quote_or_parenthesis_is_a_hard_failure():
    quoted = risk(
        "A \u201cCertified Renovator\u201d must be assigned to each job.",
        "A \u201cCertified Renovator must be assigned to each job.",
        "A \u201cCertified Renovator", "", "be assigned to each job",
    )
    assert "delimiter_mismatch" in quoted["flags"], quoted
    parenthetical = risk(
        "If the system is contaminated (for example, by mold), consult the guide.",
        "IF the system is contaminated (for example THEN by mold), consult the guide",
        "", "the system is contaminated (for example", "by mold), consult the guide",
        modal_type="explicit_conditional", method="explicit_conditional", modal="",
    )
    assert "delimiter_mismatch" in parenthetical["flags"], parenthetical


def test_even_if_is_not_an_activating_condition():
    result = risk(
        "Bathing should be safe even if the water contains lead.",
        "IF even if the water contains lead THEN Bathing should be safe.",
        "Bathing", "even if the water contains lead", "be safe",
        modal_type="recommendation", modal="should",
    )
    assert "concessive_condition_risk" in result["flags"], result


def test_postposed_until_is_a_termination_not_activation_condition():
    result = risk(
        "You should clean the area until no dust remains.",
        "IF until no dust remains THEN you should clean the area.",
        "You", "no dust remains", "clean the area",
        modal_type="recommendation", modal="should",
    )
    assert "termination_condition_risk" in result["flags"], result


def test_duplicate_rendered_modal_is_a_hard_failure():
    result = risk(
        "The rule requires that operators must monitor emissions.",
        "Operators must must monitor emissions.", "operators", "",
        "must monitor emissions", modal_type="obligation", modal="requires",
        method="modalless_obligation",
    )
    assert "duplicate_modal_rendering" in result["flags"], result


def test_passive_by_phrase_identifies_the_expressed_actor():
    result = risk(
        "Leaking pipes should be fixed by a qualified plumber.",
        "Leaking pipes should be fixed by a qualified plumber.",
        "Leaking pipes", "", "be fixed by a qualified plumber",
        modal_type="recommendation", modal="should",
    )
    assert result["comparison"]["fields"]["agent"]["status"] == "changed"
    assert "agent_subject_mismatch" in result["flags"], result


def test_temporal_by_phrase_is_not_a_passive_actor():
    result = risk(
        "Authorized programs were required submit a plan by December 21, 2016.",
        "Authorized programs were required to submit a plan by December 21, 2016.",
        "Authorized programs", "", "submit a plan by December 21, 2016",
        modal_type="obligation", modal="were required to",
        method="modalless_obligation",
    )
    assert result["comparison"]["fields"]["agent"]["status"] == "preserved", result
    assert "agent_subject_mismatch" not in result["flags"], result


def test_possessive_allow_frame_is_sent_to_semantic_review():
    result = risk(
        "Work from home periodically if your job allows your grocery store.",
        "IF your job allows your grocery store THEN Work from home periodically",
        "", "your job allows your grocery store", "Work from home periodically",
        modal_type="explicit_conditional", method="postposed_conditional", modal="",
    )
    assert "selectional_frame_unresolved" in result["flags"], result
    assert result["manual_review_required"], result


def test_cross_clause_such_reference_is_sent_to_review():
    result = risk(
        "Although remediation is not required, any such remediation must be "
        "performed safely.",
        "Any such remediation must be performed safely.",
        "any such remediation", "", "be performed safely",
    )
    assert "cross_clause_anaphora_risk" in result["flags"], result
    assert result["manual_review_required"], result

    example = risk(
        "The rule requires criteria such as persistence and bioaccumulation.",
        "Criteria such as persistence and bioaccumulation are required.",
        "", "", "Criteria such as persistence and bioaccumulation are required",
        method="modalless_obligation", modal="require",
    )
    assert "cross_clause_anaphora_risk" not in example["flags"], example


def test_fronted_applicability_scope_must_be_preserved():
    result = risk(
        "In the event that a request is denied, the decision must include the "
        "specific reason.",
        "The decision must include the specific reason.",
        "the decision", "", "include the specific reason",
    )
    assert "scope_modifier_omitted" in result["flags"], result
    assert result["comparison"]["fields"]["condition"]["status"] == "missing"

    where_result = risk(
        "Where possible, temporary measures should be implemented.",
        "Temporary measures should be implemented.",
        "temporary measures", "", "be implemented",
        modal_type="recommendation", modal="should",
    )
    assert "scope_modifier_omitted" in where_result["flags"], where_result


def test_local_postposed_condition_is_not_widened_to_prior_actions():
    result = risk(
        "Check your child's health and seek treatment if needed.",
        "IF needed THEN Check your child's health and seek treatment.",
        "", "needed", "Check your child's health and seek treatment",
        modal_type="explicit_conditional", method="postposed_conditional", modal="",
    )
    assert "postposed_condition_scope_risk" in result["flags"], result


def test_condition_cannot_absorb_the_main_instruction():
    result = risk(
        "If you are pregnant try to stay cool, stretch your legs.",
        "IF you are pregnant try to stay cool THEN stretch your legs.",
        "you", "you are pregnant try to stay cool", "stretch your legs",
        modal_type="explicit_conditional", method="explicit_conditional", modal="",
    )
    assert "condition_contains_main_predicate" in result["flags"], result


def test_action_cannot_cross_into_a_second_sentence():
    result = risk(
        "States must develop a plan. Laws and Regulations provide background.",
        "States must develop a plan. Laws and Regulations provide background.",
        "States", "", "develop a plan. Laws and Regulations provide background",
    )
    assert "multi_sentence_action" in result["flags"], result


def test_descriptive_resource_and_purpose_are_not_norms():
    resource = risk(
        "This guide provides steps that operators should consider.",
        "Operators should consider the steps.", "operators", "",
        "consider the steps", modal_type="recommendation", modal="should",
    )
    assert "descriptive_source_risk" in resource["flags"], resource
    purpose = risk(
        "The report is intended to help communities plan.",
        "Communities must plan.", "communities", "", "plan",
        modal_type="obligation", modal="is intended to",
    )
    assert "descriptive_source_risk" in purpose["flags"], purpose


def test_epistemic_may_syntax_is_reviewed_but_active_permission_is_not():
    passive = risk(
        "The method may be approved after review.",
        "The method may be approved after review.", "The method", "",
        "be approved after review", modal_type="permission", modal="may",
    )
    assert "epistemic_may_risk" in passive["flags"], passive
    active = risk(
        "The operator may submit the report.",
        "The operator may submit the report.", "The operator", "",
        "submit the report", modal_type="permission", modal="may",
    )
    assert "epistemic_may_risk" not in active["flags"], active


def test_deontic_normal_form_preserves_obligation_and_positive_polarity():
    result = risk(
        "The operator must submit the report.",
        "The operator must submit the report.",
        "the operator", "", "submit the report",
    )
    assert result["signature_version"] == "3.12", result
    source = result["source_signature"]["deontic_normal_form"]
    rule = result["rule_signature"]["deontic_normal_form"]
    assert source["operator"] == rule["operator"] == "obligation", result
    assert source["proposition_polarity"] == "positive", result
    assert result["comparison"]["fields"]["deontic_operator"]["status"] == "preserved"


def test_deontic_normal_form_detects_rendered_prohibition_polarity_loss():
    result = risk(
        "The operator must not discharge wastewater.",
        "The operator must discharge wastewater.",
        "the operator", "", "discharge wastewater",
        modal_type="prohibition", modal="must not",
    )
    assert result["comparison"]["fields"]["deontic_polarity"]["status"] == "changed"
    assert "deontic_polarity_changed" in result["flags"], result
    assert result["manual_review_required"], result


def test_unless_and_if_not_have_the_same_condition_logic():
    result = risk(
        "The operator must submit the report unless the agency grants an exemption.",
        "IF NOT (the agency grants an exemption) THEN the operator must submit the report",
        "the operator", "the agency grants an exemption", "submit the report",
    )
    field = result["comparison"]["fields"]["condition_operator"]
    assert field["status"] == "preserved", field
    assert field["source"]["marker_type"] == "UNLESS", field
    assert field["rule"]["rendered_marker_type"] == "IF_NOT", field
    assert "condition_operator_changed" not in result["flags"], result


def test_only_if_cannot_be_reversed_into_an_ordinary_if_rule():
    result = risk(
        "The operator may submit the report only if the agency approves it.",
        "IF the agency approves it THEN the operator may submit the report",
        "the operator", "the agency approves it", "submit the report",
        modal_type="permission", modal="may",
    )
    field = result["comparison"]["fields"]["condition_operator"]
    assert field["status"] == "changed", field
    assert field["source"]["direction"] == "action_to_condition", field
    assert field["rule"]["direction"] == "condition_to_action", field
    assert "condition_operator_changed" in result["flags"], result
    assert result["manual_review_required"], result


def test_condition_internal_negation_is_preserved():
    result = risk(
        "If the facility does not comply, the operator must notify the agency.",
        "IF the facility does not comply THEN the operator must notify the agency.",
        "the operator", "the facility does not comply", "notify the agency",
        condition_keyword="if",
    )
    field = result["comparison"]["fields"]["condition_negation"]
    assert field["status"] == "preserved", field
    assert field["source"]["negated"], field
    assert field["rule"]["negated"], field


def test_rendered_condition_cannot_drop_internal_negation():
    result = risk(
        "If the facility does not comply, the operator must notify the agency.",
        "IF the facility complies THEN the operator must notify the agency.",
        "the operator", "the facility does not comply", "notify the agency",
        condition_keyword="if",
    )
    field = result["comparison"]["fields"]["condition_negation"]
    assert field["status"] == "changed", field
    assert "condition_negation_changed" in result["flags"], result
    assert result["manual_review_required"], result


def test_unless_outer_negation_is_not_condition_internal_negation():
    result = risk(
        "The operator must submit the report unless the agency grants an exemption.",
        "IF NOT (the agency grants an exemption) THEN the operator must submit the report",
        "the operator", "the agency grants an exemption", "submit the report",
        condition_keyword="unless",
    )
    field = result["comparison"]["fields"]["condition_negation"]
    assert field["status"] == "preserved", field
    assert not field["source"]["negated"], field
    assert not field["rule"]["negated"], field


def test_provided_that_preserves_activation_direction():
    result = risk(
        "Provided that the inspection passes, the operator may start work.",
        "IF the inspection passes THEN the operator may start work.",
        "the operator", "the inspection passes", "start work",
        modal_type="permission", modal="may", condition_keyword="provided that",
    )
    field = result["comparison"]["fields"]["condition_operator"]
    assert field["status"] == "preserved", field
    assert field["source"]["marker_type"] == "PROVIDED_THAT", field


def test_except_when_preserves_exception_direction():
    result = risk(
        "The operator must submit the report except when the agency grants an exemption.",
        "IF NOT (the agency grants an exemption) THEN the operator must submit the report",
        "the operator", "the agency grants an exemption", "submit the report",
        condition_keyword="except when",
    )
    field = result["comparison"]["fields"]["condition_operator"]
    assert field["status"] == "preserved", field
    assert field["source"]["marker_type"] == "EXCEPT_WHEN", field


def test_only_if_canonical_reordering_preserves_prerequisite_relation():
    result = risk(
        "The operator must submit the report only if the inspection reveals a violation.",
        "IF the inspection reveals a violation THEN the operator must submit the report.",
        "the operator", "the inspection reveals a violation", "submit the report",
        condition_keyword="only if",
    )
    field = result["comparison"]["fields"]["condition_operator"]
    assert field["status"] == "preserved", field
    assert field["source"]["marker_type"] == "ONLY_IF", field
    assert field["rule"]["marker_type"] == "ONLY_IF", field


def test_temporal_operator_is_not_collapsed_into_if():
    result = risk(
        "The operator must submit the report before the inspection is complete.",
        "IF after the inspection is complete THEN the operator must submit the report.",
        "the operator", "the inspection is complete", "submit the report",
        condition_keyword="before",
    )
    field = result["comparison"]["fields"]["condition_operator"]
    assert field["status"] == "changed", field
    assert field["source"]["temporal_relation"] == "BEFORE", field
    assert "condition_operator_changed" in result["flags"], result


def test_lexical_coordination_without_parser_scope_is_unresolved():
    entries = extractor_risk._augment_coordination_evidence([], "inspect and record", "action")
    assert entries and entries[0]["status"] == "lexical_fallback", entries
    assert extractor_risk._coordination_keys(entries) == ["AND"]


def test_condition_and_coordination_is_preserved_without_boundary_warning():
    condition = "the facility detects a spill and the alarm sounds"
    result = risk(
        "If the facility detects a spill and the alarm sounds, the operator must notify the agency.",
        f"IF {condition} THEN the operator must notify the agency.",
        "the operator", condition, "notify the agency", condition_keyword="if",
    )
    field = result["comparison"]["fields"]["coordination_operator"]
    assert field["status"] == "preserved", field
    assert field["source"][0]["scope"] == "condition", field
    assert field["source"][0]["operator"] == "AND", field
    assert "condition_boundary_risk" not in result["flags"], result


def test_condition_and_cannot_be_changed_to_or():
    result = risk(
        "If the facility detects a spill and the alarm sounds, the operator must notify the agency.",
        "IF the facility detects a spill or the alarm sounds THEN the operator must notify the agency.",
        "the operator", "the facility detects a spill or the alarm sounds",
        "notify the agency", condition_keyword="if",
    )
    field = result["comparison"]["fields"]["coordination_operator"]
    assert field["status"] == "changed", field
    assert field["source"][0]["operator"] == "AND", field
    assert field["rule"][0]["operator"] == "OR", field
    assert "coordination_operator_changed" in result["flags"], result


def test_action_coordination_operator_is_preserved_with_its_scope():
    result = risk(
        "The operator must inspect and record each valve.",
        "The operator must inspect and record each valve.",
        "the operator", "", "inspect and record each valve",
    )
    field = result["comparison"]["fields"]["coordination_operator"]
    assert field["status"] == "preserved", field
    assert field["source"][0]["operator"] == "AND", field
    assert field["source"][0]["scope"] == "action", field


def test_and_cannot_be_changed_to_or_with_predicates_preserved():
    result = risk(
        "The operator must inspect and record each valve.",
        "The operator must inspect or record each valve.",
        "the operator", "", "inspect or record each valve",
    )
    field = result["comparison"]["fields"]["coordination_operator"]
    assert field["status"] == "changed", field
    assert "coordination_operator_changed" in result["flags"], result
    assert result["manual_review_required"], result


def test_numeric_comparator_signature_is_preserved():
    result = risk(
        "The operator must maintain pressure at least 10 bar.",
        "The operator must maintain pressure at least 10 bar.",
        "the operator", "", "maintain pressure at least 10 bar",
    )
    field = result["comparison"]["fields"]["comparators"]
    assert field["status"] == "preserved", field
    assert field["source"][0]["operator"] == "GE", field
    assert field["source"][0]["value"] == "10", field
    assert field["source"][0]["unit"] == "bar", field


def test_at_least_cannot_be_changed_to_no_more_than():
    result = risk(
        "The operator must maintain pressure at least 10 bar.",
        "The operator must maintain pressure no more than 10 bar.",
        "the operator", "", "maintain pressure no more than 10 bar",
    )
    field = result["comparison"]["fields"]["comparators"]
    assert field["status"] == "changed", field
    assert field["source"][0]["operator"] == "GE", field
    assert field["rule"][0]["operator"] == "LE", field
    assert "comparator_semantics_changed" in result["flags"], result
    assert result["manual_review_required"], result


def test_action_temporal_relation_is_preserved():
    result = risk(
        "The operator must submit the report before the deadline.",
        "The operator must submit the report before the deadline.",
        "The operator", "", "submit the report before the deadline",
    )
    field = result["comparison"]["fields"]["temporal_relations"]
    assert field["status"] == "preserved", field
    assert field["source"][0]["operator"] == "BEFORE", field
    assert field["source"][0]["scope"] == "action", field


def test_before_cannot_be_changed_to_after():
    result = risk(
        "The operator must submit the report before the deadline.",
        "The operator must submit the report after the deadline.",
        "The operator", "", "submit the report after the deadline",
    )
    field = result["comparison"]["fields"]["temporal_relations"]
    assert field["status"] == "changed", field
    assert field["source"][0]["operator"] == "BEFORE", field
    assert field["rule"][0]["operator"] == "AFTER", field
    assert "temporal_operator_changed" in result["flags"], result


def test_within_duration_is_preserved():
    result = risk(
        "The operator must submit the report within 30 days.",
        "The operator must submit the report within 30 days.",
        "The operator", "", "submit the report within 30 days",
    )
    field = result["comparison"]["fields"]["temporal_relations"]
    assert field["status"] == "preserved", field
    assert field["source"][0]["operator"] == "WITHIN", field
    assert field["source"][0]["value"] == "30", field
    assert field["source"][0]["unit"] == "day", field


def test_within_cannot_be_changed_to_after_duration():
    result = risk(
        "The operator must submit the report within 30 days.",
        "The operator must submit the report after 30 days.",
        "The operator", "", "submit the report after 30 days",
    )
    field = result["comparison"]["fields"]["temporal_relations"]
    assert field["status"] == "changed", field
    assert "temporal_operator_changed" in result["flags"], result


def test_duration_comparator_is_part_of_temporal_signature():
    result = risk(
        "The operator must retain records for at least 30 days.",
        "The operator must retain records for at most 30 days.",
        "The operator", "", "retain records for at most 30 days",
    )
    field = result["comparison"]["fields"]["temporal_relations"]
    assert field["status"] == "changed", field
    assert field["source"][0]["operator"] == "DURATION_GE", field
    assert field["rule"][0]["operator"] == "DURATION_LE", field
    assert "temporal_operator_changed" in result["flags"], result


def test_no_later_than_is_not_plain_within():
    result = risk(
        "The operator must submit the report no later than 30 days.",
        "The operator must submit the report within 30 days.",
        "The operator", "", "submit the report within 30 days",
    )
    field = result["comparison"]["fields"]["temporal_relations"]
    assert field["status"] == "changed", field
    assert field["source"][0]["operator"] == "NO_LATER_THAN", field
    assert field["rule"][0]["operator"] == "WITHIN", field


def test_during_relation_is_preserved():
    result = risk(
        "The operator must retain records during the investigation.",
        "The operator must retain records during the investigation.",
        "The operator", "", "retain records during the investigation",
    )
    field = result["comparison"]["fields"]["temporal_relations"]
    assert field["status"] == "preserved", field
    assert field["source"][0]["operator"] == "DURING", field


def test_initial_temporal_clause_keeps_condition_scope():
    result = risk(
        "Before the inspection begins, the operator must submit the report.",
        "IF Before the inspection begins THEN the operator must submit the report.",
        "the operator", "Before the inspection begins", "submit the report",
    )
    field = result["comparison"]["fields"]["temporal_relations"]
    assert field["status"] == "preserved", field
    assert field["source"][0]["scope"] == "condition", field


def test_postposed_until_keeps_action_temporal_scope():
    result = risk(
        "The operator must retain records until the permit expires.",
        "The operator must retain records until the permit expires.",
        "The operator", "", "retain records until the permit expires",
    )
    field = result["comparison"]["fields"]["temporal_relations"]
    assert field["status"] == "preserved", field
    assert field["source"][0]["operator"] == "UNTIL", field
    assert field["source"][0]["scope"] == "action", field
    assert "temporal_operator_changed" not in result["flags"], result
    assert "condition_missing" not in result["flags"], result
    assert "condition_boundary_risk" not in result["flags"], result
    assert result["comparison"]["status"] == "pass", result


def test_quantifiers_are_bound_to_agent_and_action_entities():
    result = risk(
        "Each facility must inspect every valve.",
        "Each facility must inspect every valve.",
        "Each facility", "", "inspect every valve",
    )
    field = result["comparison"]["fields"]["quantifier_scope"]
    assert field["status"] == "preserved", field
    keys = {
        (item["scope"], item["quantifier"], item["entity_head"])
        for item in field["source"]
    }
    assert keys == {
        ("agent", "each", "facility"),
        ("action", "every", "valve"),
    }, field


def test_quantifier_entity_bindings_cannot_be_swapped():
    result = risk(
        "Each facility must inspect every valve.",
        "Every facility must inspect each valve.",
        "Every facility", "", "inspect each valve",
    )
    field = result["comparison"]["fields"]["quantifier_scope"]
    assert field["status"] == "changed", field
    assert "quantifier_scope_changed" in result["flags"], result
    assert result["manual_review_required"], result


def test_adjectival_agent_restrictor_is_preserved():
    result = risk(
        "The licensed operator must submit the report.",
        "The licensed operator must submit the report.",
        "The licensed operator", "", "submit the report",
    )
    field = result["comparison"]["fields"]["restrictive_modifiers"]
    assert field["status"] == "preserved", field
    assert any(
        item["scope"] == "agent"
        and item["entity_head"] == "operator"
        and item["value"] == "licensed"
        for item in field["source"]
    ), field


def test_adjectival_agent_restrictor_cannot_be_dropped():
    result = risk(
        "The licensed operator must submit the report.",
        "The operator must submit the report.",
        "The operator", "", "submit the report",
    )
    field = result["comparison"]["fields"]["restrictive_modifiers"]
    assert field["status"] == "changed", field
    assert "restrictive_modifier_changed" in result["flags"], result
    assert result["manual_review_required"], result


def test_adjectival_action_argument_restrictor_cannot_be_dropped():
    result = risk(
        "The operator must dispose of hazardous waste.",
        "The operator must dispose of waste.",
        "The operator", "", "dispose of waste",
    )
    field = result["comparison"]["fields"]["restrictive_modifiers"]
    assert field["status"] == "changed", field
    assert "restrictive_modifier_changed" in result["flags"], result


def test_possessive_and_adjectival_restrictors_are_preserved():
    result = risk(
        "The operator's authorized representative must submit the report.",
        "The operator's authorized representative must submit the report.",
        "The operator's authorized representative", "", "submit the report",
    )
    field = result["comparison"]["fields"]["restrictive_modifiers"]
    assert field["status"] == "preserved", field
    relations = {item["relation"] for item in field["source"]}
    assert {"possessive", "adjectival"}.issubset(relations), field


def test_compound_entity_restrictor_cannot_be_shortened():
    result = risk(
        "The wastewater treatment facility must inspect every valve.",
        "The treatment facility must inspect every valve.",
        "The treatment facility", "", "inspect every valve",
    )
    field = result["comparison"]["fields"]["restrictive_modifiers"]
    assert field["status"] == "changed", field
    assert "restrictive_modifier_changed" in result["flags"], result


def test_relative_clause_restrictor_cannot_be_dropped():
    result = risk(
        "The facility that handles hazardous waste must maintain records.",
        "The facility must maintain records.",
        "The facility", "", "maintain records",
    )
    field = result["comparison"]["fields"]["restrictive_modifiers"]
    assert field["status"] == "changed", field
    assert any(
        item["relation"] == "relative_clause" for item in field["source"]
    ), field
    assert "restrictive_modifier_changed" in result["flags"], result


def test_nominal_prepositional_restrictor_cannot_be_dropped():
    """Protect noun-attached PPs without treating verb complements as PPs."""
    result = risk(
        "The operator at the facility must submit the report.",
        "The operator must submit the report.",
        "The operator", "", "submit the report",
    )
    field = result["comparison"]["fields"]["restrictive_modifiers"]
    assert field["status"] == "changed", field
    assert any(
        item["relation"] == "nominal_prepositional"
        and item["entity_head"] == "operator"
        for item in field["source"]
    ), field
    assert "restrictive_modifier_changed" in result["flags"], result


def test_wordnet_noun_scope_detects_certain_generalization():
    compare = extractor_risk._compare_noun_scope
    result = compare(
        [{"scope": "action", "lemma": "pesticide"}],
        [{"scope": "action", "lemma": "chemical"}],
    )
    assert result["status"] == "changed", result
    change = result["changes"][0]
    assert change["direction"] == "generalized", result
    assert change["evidence"]["status"] == "certain", result
    assert change["evidence"]["paths"][0]["specific_synset"] == \
        "pesticide.n.01", result


def test_wordnet_noun_scope_detects_certain_specialization():
    result = extractor_risk._compare_noun_scope(
        [{"scope": "action", "lemma": "chemical"}],
        [{"scope": "action", "lemma": "pesticide"}],
    )
    assert result["status"] == "changed", result
    assert result["changes"][0]["direction"] == "specialized", result


def test_wordnet_noun_scope_sends_sense_ambiguity_to_review():
    result = extractor_risk._compare_noun_scope(
        [{"scope": "action", "lemma": "car"}],
        [{"scope": "action", "lemma": "vehicle"}],
    )
    assert result["status"] == "unresolved", result
    assert result["ambiguous"][0]["evidence"]["status"] == \
        "sense_ambiguous", result


def test_wordnet_noun_scope_ignores_repeated_retained_lemma():
    result = extractor_risk._compare_noun_scope(
        [
            {"scope": "action", "lemma": "animal", "binding": "object"},
            {"scope": "action", "lemma": "animal", "binding": "object"},
            {"scope": "action", "lemma": "human", "binding": "object"},
        ],
        [
            {"scope": "action", "lemma": "animal", "binding": "object"},
            {"scope": "action", "lemma": "human", "binding": "object"},
        ],
    )
    assert result["status"] == "preserved", result


def test_wordnet_noun_scope_requires_matching_argument_binding():
    result = extractor_risk._compare_noun_scope(
        [{"scope": "action", "lemma": "state", "binding": "subject"}],
        [{"scope": "action", "lemma": "level", "binding": "prep:with"}],
    )
    assert result["status"] == "not_applicable", result


def test_d0_d4_acceptance_is_explicit_for_complete_rule():
    result = risk(
        "If a spill occurs, the operator must report the spill.",
        "IF a spill occurs THEN the operator must report the spill",
        "the operator", "a spill occurs", "report the spill",
    )
    acceptance = result["comparison"]["deterministic_acceptance"]
    assert acceptance["status"] == "accepted", acceptance
    assert {
        item["status"] for item in acceptance["criteria"].values()
    } == {"pass"}, acceptance


def _comparison_with_preserved_fields():
    field_names = {
        "normativity", "rule_completeness", "agent", "agent_span", "condition", "condition_span",
        "action_predicate", "action_span", "argument_roles",
        "component_rendering", "normative_scope", "normative_source",
        "condition_operator", "negation", "numbers", "quantifier_scope",
        "restrictive_modifiers", "noun_scope", "coordination_operator",
        "coordination_scope",
        "comparators", "temporal_relations", "condition_negation",
        "event_aspect", "entities", "modality", "deontic_operator",
        "deontic_polarity", "rendered_action_negation",
    }
    return {
        "fields": {
            name: {"status": "preserved"} for name in field_names
        },
    }


def test_conditional_method_matrix_does_not_require_deontic_d4():
    comparison = _comparison_with_preserved_fields()
    comparison["fields"]["modality"] = {"status": "unresolved"}
    comparison["fields"]["deontic_operator"] = {"status": "unresolved"}
    comparison["fields"]["deontic_polarity"] = {"status": "unresolved"}
    acceptance = extractor_risk._deterministic_acceptance(
        comparison, [], "explicit_conditional",
    )
    assert acceptance["status"] == "accepted", acceptance
    assert acceptance["criteria"]["D4_deontic_accuracy"]["status"] == \
        "not_applicable", acceptance
    assert acceptance["criteria"]["D4_deontic_accuracy"][
        "applicable_fields"
    ] == [], acceptance


def test_modalless_method_matrix_does_not_require_m1_span_checks():
    comparison = _comparison_with_preserved_fields()
    comparison["fields"]["agent_span"] = {"status": "unresolved"}
    comparison["fields"]["condition_span"] = {"status": "unresolved"}
    comparison["fields"]["action_span"] = {"status": "unresolved"}
    acceptance = extractor_risk._deterministic_acceptance(
        comparison, [], "modalless_obligation",
    )
    assert acceptance["status"] == "accepted", acceptance
    d2 = acceptance["criteria"]["D2_component_roles"]
    assert d2["status"] == "pass", acceptance
    assert "normative_source" in d2["applicable_fields"], acceptance
    assert "agent_span" not in d2["applicable_fields"], acceptance


def test_operational_method_allows_only_implicit_agent_grounding():
    comparison = _comparison_with_preserved_fields()
    implicit_agent = extractor_risk._deterministic_acceptance(
        comparison, ["agent_hallucinated"], "operational_signal",
    )
    assert implicit_agent["status"] == "accepted", implicit_agent
    d1 = implicit_agent["criteria"]["D1_source_grounding"]
    assert d1["status"] == "pass", implicit_agent
    assert "agent_hallucinated" not in d1["prohibited_flags"], implicit_agent

    invented_action = extractor_risk._deterministic_acceptance(
        comparison, ["agent_hallucinated", "action_hallucinated"],
        "operational_signal",
    )
    assert invented_action["status"] == "rejected", invented_action
    assert invented_action["criteria"]["D1_source_grounding"]["evidence"] == [
        "action_hallucinated"
    ], invented_action


def test_constitutive_method_matrix_excludes_agent_and_deontic_force():
    comparison = _comparison_with_preserved_fields()
    comparison["fields"]["agent"] = {"status": "unresolved"}
    comparison["fields"]["argument_roles"] = {"status": "unresolved"}
    comparison["fields"]["modality"] = {"status": "unresolved"}
    comparison["fields"]["deontic_operator"] = {"status": "unresolved"}
    comparison["fields"]["deontic_polarity"] = {"status": "unresolved"}
    acceptance = extractor_risk._deterministic_acceptance(
        comparison, [], "constitutive_rule",
    )
    assert acceptance["status"] == "accepted", acceptance
    assert acceptance["criteria"]["D2_component_roles"][
        "applicable_fields"
    ] == ["action_predicate", "component_rendering"], acceptance
    assert acceptance["criteria"]["D4_deontic_accuracy"]["status"] == \
        "not_applicable", acceptance


def test_conditional_methods_enforce_component_spans_when_missing():
    comparison = _comparison_with_preserved_fields()
    comparison["fields"]["condition_span"] = {"status": "missing"}
    comparison["fields"]["action_span"] = {"status": "missing"}
    acceptance = extractor_risk._deterministic_acceptance(
        comparison, [], "explicit_conditional",
    )
    assert acceptance["status"] == "rejected", acceptance
    assert acceptance["criteria"]["D2_component_roles"]["status"] == \
        "fail", acceptance
    assert "condition_span:missing" in acceptance["criteria"][
        "D2_component_roles"]["evidence"], acceptance


def test_condition_operator_is_d3_hard_failure_but_not_constitutive():
    comparison = _comparison_with_preserved_fields()
    comparison["fields"]["condition_operator"] = {"status": "changed"}
    conditional = extractor_risk._deterministic_acceptance(
        comparison, [], "explicit_conditional",
    )
    constitutive = extractor_risk._deterministic_acceptance(
        comparison, [], "constitutive_rule",
    )
    assert conditional["status"] == "rejected", conditional
    assert conditional["criteria"]["D3_scope_preservation"]["status"] == \
        "fail", conditional
    assert constitutive["status"] == "accepted", constitutive
    assert "condition_operator" not in constitutive["criteria"][
        "D3_scope_preservation"]["applicable_fields"], constitutive


def test_postposed_deontic_normalization_activates_d4():
    comparison = _comparison_with_preserved_fields()
    comparison["fields"]["modality"]["source"] = "obligation"
    acceptance = extractor_risk._deterministic_acceptance(
        comparison, [], "postposed_conditional",
    )
    assert acceptance["status"] == "accepted", acceptance
    assert acceptance["criteria"]["D4_deontic_accuracy"]["status"] == \
        "pass", acceptance
    assert acceptance["criteria"]["D4_deontic_accuracy"][
        "applicable_fields"] == list(extractor_risk._D4_DEFAULT_FIELDS), acceptance


def test_operational_method_enforces_action_span_but_allows_implicit_agent():
    comparison = _comparison_with_preserved_fields()
    comparison["fields"]["action_span"] = {"status": "missing"}
    acceptance = extractor_risk._deterministic_acceptance(
        comparison, [], "operational_signal",
    )
    assert acceptance["status"] == "rejected", acceptance
    assert acceptance["criteria"]["D2_component_roles"]["status"] == \
        "fail", acceptance
    assert "agent_span" not in acceptance["criteria"][
        "D2_component_roles"]["applicable_fields"], acceptance


def test_surface_identity_only_overrides_surface_preservation_fields():
    fields = {
        "coordination_operator": {
            "status": "changed", "reason": "parser scopes differ",
        },
        "restrictive_modifiers": {
            "status": "missing", "reason": "parser omitted a modifier",
        },
        "quantifier_scope": {
            "status": "changed", "reason": "parser scopes differ",
        },
        "argument_roles": {
            "status": "changed", "reason": "agent and theme differ",
        },
        "modality": {
            "status": "changed", "reason": "modal force differs",
        },
    }
    failures = [
        "coordination_operator", "restrictive_modifiers", "quantifier_scope",
        "argument_roles", "modality",
    ]
    unresolved = []
    applied = extractor_risk._apply_surface_identity_invariant(
        "The operator must inspect and record each valve.",
        "  the operator must inspect and record each valve.  ",
        fields, failures, unresolved,
    )
    assert applied
    assert fields["coordination_operator"]["status"] == "preserved", fields
    assert fields["restrictive_modifiers"]["status"] == "preserved", fields
    assert fields["quantifier_scope"]["status"] == "preserved", fields
    assert fields["argument_roles"]["status"] == "changed", fields
    assert fields["modality"]["status"] == "changed", fields
    assert failures == ["argument_roles", "modality"], failures


def test_surface_identity_invariant_requires_the_same_rendered_text():
    fields = {"coordination_operator": {"status": "changed"}}
    failures = ["coordination_operator"]
    applied = extractor_risk._apply_surface_identity_invariant(
        "The operator must inspect and record each valve.",
        "The operator must inspect or record each valve.",
        fields, failures, [],
    )
    assert not applied
    assert fields["coordination_operator"]["status"] == "changed", fields
    assert failures == ["coordination_operator"], failures


def test_dependency_argument_roles_are_preserved():
    result = risk(
        "The operator must send the report to the agency.",
        "The operator must send the report to the agency.",
        "The operator", "", "send the report to the agency",
    )
    field = result["comparison"]["fields"]["argument_roles"]
    assert field["status"] == "preserved", field
    keys = {
        (item["predicate"], item["role"], item["entity_head"])
        for item in field["source"]
    }
    assert keys == {
        ("send", "theme", "report"),
        ("send", "goal", "agency"),
    }, field


def test_argument_role_uses_dependency_head_not_last_noun_in_mention():
    source = (
        "Exemption requests should always reference the Specification Item "
        "in question."
    )
    result = risk(
        source, source, "Exemption requests", "",
        "always reference the Specification Item in question",
        modal_type="recommendation", modal="should",
    )
    field = result["comparison"]["fields"]["argument_roles"]
    assert field["status"] == "preserved", field
    assert field["rule"][0]["entity_head"] == "item", field


def test_legacy_argument_span_recovers_dependency_head():
    source = (
        "Facilities may request a site-specific approval from EPA to store "
        "PCB waste."
    )
    groups = annotation(source)
    deontic = {
        "agent": {"text": "Facilities", "annotation": []},
        "condition": {"text": "", "annotation": []},
        "action": {
            "text": "request a site-specific approval from EPA to store PCB waste",
            "annotation": [],
        },
        "else_action": {"text": "", "annotation": []},
        "modal": {"text": "may", "annotation": []},
        "modal_type": "permission",
        "rule_type": "normative",
        "condition_keyword": "",
    }
    enriched = enrich_deontic(deontic, groups, source)
    for frame in enriched["action"]["semantics"]["predicates"]:
        for argument in frame.get("arguments") or []:
            argument.pop("head_token_index", None)
            argument.pop("head_lemma", None)
    result = assess_rule_risk(
        source, source, enriched, groups, "deontic_modal",
    )
    field = result["comparison"]["fields"]["argument_roles"]
    assert field["status"] == "preserved", field
    request_arguments = [
        item for item in field["rule"] if item["predicate"] == "request"
    ]
    assert request_arguments[0]["entity_head"] == "approval", field


def test_promoted_copular_predicate_is_not_its_own_argument():
    result = risk(
        "Good pollution control must be part of the design.",
        "Good pollution control must be part of the design.",
        "Good pollution control", "", "be part of the design",
    )
    field = result["comparison"]["fields"]["argument_roles"]
    assert field["status"] == "preserved", field
    assert {
        (item["predicate"], item["role"], item["entity_head"])
        for item in field["source"]
    } == {("part", "prep_of", "design")}, field


def test_component_to_rendered_layer_allows_source_background_removal():
    result = risk(
        "EPA announced enforcement actions that require contractors to protect "
        "residents.",
        "Contractors must protect residents.",
        "contractors", "", "protect residents",
        method="modalless_obligation", modal="require",
    )
    layers = result["layer_comparisons"]
    assert layers["components_to_rendered"]["status"] == "pass", layers
    assert result["comparison"]["fields"]["component_rendering"][
        "status"
    ] == "preserved", result


def test_component_to_rendered_layer_detects_omitted_condition():
    result = risk(
        "If a spill occurs, the operator must report it.",
        "The operator must report it.",
        "the operator", "a spill occurs", "report it",
        condition_keyword="if",
    )
    rendered = result["layer_comparisons"]["components_to_rendered"]
    assert rendered["status"] == "fail", rendered
    assert rendered["failures"] == ["condition"], rendered
    source_to_components = result["layer_comparisons"]["source_to_components"]
    assert source_to_components["status"] == "pass", source_to_components
    assert "component_rendering" not in source_to_components["fields"]
    assert result["comparison"]["fields"]["component_rendering"][
        "status"
    ] == "changed", result


def test_rendered_payload_does_not_treat_lexical_else_as_else_branch():
    payloads = extractor_risk._rendered_rule_payloads(
        "IF treatment begins THEN have someone else contact the center"
    )
    assert payloads["else_action"] == "", payloads
    assert payloads["action"] == "have someone else contact the center", payloads


def test_rendered_payload_uses_canonical_then_after_internal_then():
    payloads = extractor_risk._rendered_rule_payloads(
        "IF a homeowner renovates then hires a firm THEN the firm must report"
    )
    assert payloads["condition"] == "a homeowner renovates then hires a firm", payloads
    assert payloads["action"] == "the firm must report", payloads


def test_missing_role_bound_argument_is_high_risk():
    result = risk(
        "The operator must send the report to the agency.",
        "The operator must send the report.",
        "The operator", "", "send the report",
    )
    field = result["comparison"]["fields"]["argument_roles"]
    assert field["status"] == "changed", field
    assert "argument_role_changed" in result["flags"], result
    assert result["manual_review_required"], result


def test_perfect_completion_aspect_is_preserved():
    result = risk(
        "The operator must have completed training.",
        "The operator must have completed training.",
        "The operator", "", "have completed training",
    )
    field = result["comparison"]["fields"]["event_aspect"]
    assert field["status"] == "preserved", field
    assert field["source"][0]["phase"] == "completion", field
    assert field["source"][0]["viewpoint"] == "perfect", field


def test_perfect_completion_cannot_be_reduced_to_simple_completion():
    result = risk(
        "The operator must have completed training.",
        "The operator must complete training.",
        "The operator", "", "have completed training",
    )
    field = result["comparison"]["fields"]["event_aspect"]
    assert field["status"] == "changed", field
    assert field["source"][0]["viewpoint"] == "perfect", field
    assert field["rule"][0]["viewpoint"] == "simple", field
    assert "event_aspect_changed" in result["flags"], result


def test_continuation_phase_cannot_be_dropped_by_renderer():
    result = risk(
        "The operator must continue monitoring emissions.",
        "The operator must monitor emissions.",
        "The operator", "", "continue monitoring emissions",
    )
    field = result["comparison"]["fields"]["event_aspect"]
    assert field["status"] == "changed", field
    assert field["source"][0]["phase"] == "continuation", field
    assert field["rule"][0]["phase"] == "process", field
    assert "event_aspect_changed" in result["flags"], result


def test_state_continuation_and_cessation_are_distinct():
    remain = risk(
        "The valve must remain closed.",
        "The valve must remain closed.",
        "The valve", "", "remain closed",
    )
    cease = risk(
        "The operator must cease discharging wastewater.",
        "The operator must cease discharging wastewater.",
        "The operator", "", "cease discharging wastewater",
    )
    remain_field = remain["comparison"]["fields"]["event_aspect"]
    cease_field = cease["comparison"]["fields"]["event_aspect"]
    assert remain_field["status"] == "preserved", remain_field
    assert cease_field["status"] == "preserved", cease_field
    assert remain_field["source"][0]["phase"] == "state_continuation"
    assert cease_field["source"][0]["phase"] == "cessation"


def test_quality_risk_database_index():
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE rules (id INTEGER PRIMARY KEY, deontic TEXT)")
    payload = {
        "quality_risk": {
            "risk_version": "2.0",
            "risk_level": "high",
            "risk_score": 6,
            "manual_review_required": True,
            "flags": ["condition_missing"],
            "metrics": {"predicate_coverage": 0.5},
            "signature_version": "1.0",
            "source_signature": {"status": "parsed"},
            "rule_signature": {"status": "parsed"},
            "comparison": {
                "status": "fail",
                "fields": {},
                "failures": ["condition"],
                "unresolved": [],
            },
        }
    }
    con.execute("INSERT INTO rules(id, deontic) VALUES (?, ?)",
                (1, json.dumps(payload)))
    initialize_quality_risk_schema(con)
    stats = rebuild_quality_risk_index(con, initialize=False)
    stored = con.execute(
        "SELECT risk_level, manual_review_required, comparison_status "
        "FROM rule_quality_risks "
        "WHERE rule_id=1"
    ).fetchone()
    assert stats["indexed"] == 1
    assert stored == ("high", 1, "fail")


def test_existing_quality_table_is_migrated():
    con = sqlite3.connect(":memory:")
    con.execute("""
        CREATE TABLE rule_quality_risks (
            rule_id INTEGER PRIMARY KEY,
            risk_version TEXT NOT NULL,
            risk_level TEXT NOT NULL,
            risk_score INTEGER NOT NULL,
            manual_review_required INTEGER NOT NULL,
            flags_json TEXT NOT NULL,
            metrics_json TEXT NOT NULL
        )
    """)
    initialize_quality_risk_schema(con)
    columns = {
        row[1] for row in con.execute("PRAGMA table_info(rule_quality_risks)")
    }
    assert "source_signature_json" in columns
    assert "rule_signature_json" in columns
    assert "signature_comparison_json" in columns
    assert "comparison_status" in columns
    assert "original_flags_json" in columns
    assert "resolved_flags_json" in columns
    assert "resolved_flag_details_json" in columns
    assert "acceptance_status" in columns
    assert "formalization_eligible" in columns


def test_signature_resolution_clears_only_proven_redundant_flags():
    flags = {
        "restrictive_modifier_changed",
        "action_truncated",
        "epistemic_may_risk",
        "norm_bearer_unresolved",
    }
    comparison = {
        "fields": {
            "restrictive_modifiers": {"status": "preserved"},
            "action_span": {"status": "preserved"},
        }
    }
    remaining, resolved = resolve_signature_flags(flags, comparison)
    assert remaining == ["epistemic_may_risk", "norm_bearer_unresolved"]
    assert {item["flag"] for item in resolved} == {
        "action_truncated", "restrictive_modifier_changed",
    }


def test_signature_resolution_keeps_flag_when_evidence_is_unresolved():
    remaining, resolved = resolve_signature_flags(
        ["restrictive_modifier_changed", "coordination_scope_unresolved"],
        {"fields": {
            "restrictive_modifiers": {"status": "unresolved"},
            "coordination_operator": {"status": "changed"},
        }},
    )
    assert remaining == [
        "coordination_scope_unresolved", "restrictive_modifier_changed",
    ]
    assert resolved == []


def test_d0_d4_review_cannot_remain_low_risk():
    result = finalize_risk([], {
        "semantic_comparison_status": "pass",
        "deterministic_acceptance_status": "review",
    })
    assert result["risk_level"] == "high", result
    assert result["manual_review_required"] is True, result
    assert "deterministic_acceptance_review" in result["flags"], result


def test_passive_patient_is_checked_as_action_theme():
    result = risk(
        "The report must be submitted within 30 days.",
        "The report must be submitted within 30 days.",
        "", "", "be submitted within 30 days",
    )
    field = result["comparison"]["fields"]["argument_roles"]
    assert field["status"] == "changed", field
    assert "argument_role_changed" in result["flags"], result
    assert result["risk_level"] == "high", result


def test_d0_d4_rejected_cannot_remain_low_risk():
    result = finalize_risk([], {
        "semantic_comparison_status": "pass",
        "deterministic_acceptance_status": "rejected",
    })
    assert result["risk_level"] == "high", result
    assert result["manual_review_required"] is True, result
    assert "deterministic_acceptance_rejected" in result["flags"], result


def test_restrictive_modifier_keys_ignore_component():
    """Piirava täiendi identiteet ei tohi sõltuda komponendi nimest.

    Sama nimisõnafraas võib allika parsimisel jääda tegevuse ulatusse ja
    reeglis saada agendiks; see on ekstraktsiooni sisu, mitte täiendi muutus.
    """
    keys = extractor_risk._restrictive_modifier_keys
    source = [{"scope": "action", "entity_head": "fraud", "relation": "clausal",
               "value": "involve us environmental protection agency"}]
    moved = [{"scope": "agent", "entity_head": "fraud", "relation": "clausal",
              "value": "involve us environmental protection agency"}]
    assert keys(source) == keys(moved), (keys(source), keys(moved))

    # Positiivsed kontrollid: entiteedi või sisu muutus peab endiselt eristuma.
    other_entity = [{"scope": "action", "entity_head": "permit",
                     "relation": "clausal",
                     "value": "involve us environmental protection agency"}]
    assert keys(source) != keys(other_entity)
    other_value = [{"scope": "action", "entity_head": "fraud",
                    "relation": "clausal", "value": "involve a state agency"}]
    assert keys(source) != keys(other_value)
    assert keys(source) != keys([])


def test_rule_only_restrictor_does_not_imply_source_scope_loss():
    missing = extractor_risk._missing_restrictive_modifier_keys
    source = [{"scope": "agent", "entity_head": "offeror",
               "relation": "adjectival", "value": "potential"}]
    rule = source + [{"scope": "action", "entity_head": "procurement",
                      "relation": "adjectival", "value": "future"}]
    assert missing(source, rule) == [], missing(source, rule)


def test_repeated_restrictor_cannot_hide_one_dropped_occurrence():
    missing = extractor_risk._missing_restrictive_modifier_keys
    item = {"scope": "action", "entity_head": "waste",
            "relation": "adjectival", "value": "hazardous"}
    assert missing([item, item], [item]) == [
        ("waste", "adjectival", "hazardous")
    ]


def test_overlapping_scopes_do_not_duplicate_same_restrictor_position():
    missing = extractor_risk._missing_restrictive_modifier_keys
    source = [
        {"scope": "agent", "entity_head": "manufacturer",
         "relation": "adjectival", "value": "foreign",
         "modifier_position": [0, 25]},
        {"scope": "action", "entity_head": "manufacturer",
         "relation": "adjectival", "value": "foreign",
         "modifier_position": [0, 25]},
    ]
    rule = [source[0]]
    assert missing(source, rule) == [], missing(source, rule)


def test_prefixed_heading_restrictor_is_outside_normative_scope():
    result = risk(
        "Permitting and Regulations for Anaerobic Digesters "
        "Anaerobic digesters must meet federal requirements.",
        "Anaerobic digesters must meet federal requirements.",
        "Anaerobic digesters", "", "meet federal requirements",
    )
    field = result["comparison"]["fields"]["restrictive_modifiers"]
    assert field["status"] == "preserved", field


def test_preposed_legal_basis_restrictor_is_not_part_of_action():
    result = risk(
        "As per the EPA rules, the recipient shall transport the property.",
        "The recipient must transport the property.",
        "the recipient", "", "transport the property",
    )
    field = result["comparison"]["fields"]["restrictive_modifiers"]
    assert field["status"] in {"preserved", "not_applicable"}, field


def test_contraction_alignment_recovers_agent_modifier_scope():
    result = risk(
        "An old container that you've recycled may become material.",
        "An old container that you've recycled may become material.",
        "An old container that you've recycled", "", "become material",
        modal_type="permission", modal="may",
    )
    field = result["comparison"]["fields"]["restrictive_modifiers"]
    assert field["status"] == "preserved", field


def test_normalized_nominal_requirement_keeps_argument_restrictors():
    result = risk(
        "EPA policy requires consideration of possible exposure levels.",
        "Consideration of possible exposure levels is required.",
        "", "", "Consideration of possible exposure levels is required",
        method="modalless_obligation", modal="requires",
    )
    field = result["comparison"]["fields"]["restrictive_modifiers"]
    assert field["status"] == "preserved", field


def test_normalized_nominal_requirement_cannot_drop_argument_restrictor():
    result = risk(
        "EPA policy requires consideration of possible exposure levels.",
        "Consideration of exposure levels is required.",
        "", "", "Consideration of exposure levels is required",
        method="modalless_obligation", modal="requires",
    )
    field = result["comparison"]["fields"]["restrictive_modifiers"]
    assert field["status"] == "changed", field


def test_coordination_inside_passive_patient_is_preserved():
    source = (
        "Information on contamination and the status of the site must be "
        "submitted."
    )
    result = risk(
        source, source,
        "Information on contamination and the status of the site", "",
        "be submitted",
    )
    field = result["comparison"]["fields"]["coordination_operator"]
    assert field["status"] == "preserved", field


def test_coordination_inside_agent_list_is_preserved():
    source = "Businesses or organizations must submit reports and records."
    result = risk(
        source, source, "Businesses or organizations", "",
        "submit reports and records",
    )
    field = result["comparison"]["fields"]["coordination_operator"]
    assert field["status"] == "preserved", field
    assert extractor_risk._coordination_keys(field["source"]) == ["AND", "OR"]


def test_verbal_complement_is_not_an_entity_argument_role():
    result = risk(
        "The sheets must not be construed as constituting a judgment.",
        "The sheets must not be construed as constituting a judgment.",
        "The sheets", "", "not be construed as constituting a judgment",
        modal_type="prohibition", modal="must not",
    )
    field = result["comparison"]["fields"]["argument_roles"]
    assert all(item["entity_head"] != "constitute" for item in field["source"])
    assert field["status"] in {"preserved", "not_applicable"}, field


def test_rule_only_retained_argument_does_not_imply_source_role_loss():
    missing = extractor_risk._missing_argument_role_keys
    source = [{"predicate": "take", "role": "theme",
               "entity_head": "training"}]
    rule = source + [{"predicate": "take", "role": "theme",
                      "entity_head": "course"}]
    assert missing(source, rule) == [], missing(source, rule)


def test_changed_argument_role_remains_missing_from_directional_comparison():
    missing = extractor_risk._missing_argument_role_keys
    source = [{"predicate": "send", "role": "theme",
               "entity_head": "report"}]
    rule = [{"predicate": "send", "role": "recipient",
             "entity_head": "report"}]
    assert missing(source, rule) == [("send", "theme", "report")]


def test_normalized_m3_action_recovers_retained_source_argument_role():
    source_frame = {
        "lemma": "operate", "sentence_index": 0, "token_index": 16,
        "arguments": [{
            "role": "object", "head": "system", "pos": "NOUN",
            "sentence_index": 0, "token_index": 22,
        }],
    }
    frames = extractor_risk._augment_frames_from_source_alignment(
        [], [source_frame], {(0, 16), (0, 22)},
    )
    roles = extractor_risk._argument_role_bindings(
        frames, frames[0]["arguments"],
    )
    assert extractor_risk._argument_role_keys(roles) == [
        ("operate", "theme", "system")
    ], roles


def test_require_can_be_a_regulated_action_predicate():
    """The lemma alone cannot identify a lexical normative carrier."""
    frame = {
        "lemma": "require",
        "arguments": [{
            "role": "object", "head": "permit", "pos": "NOUN",
        }],
    }
    roles = extractor_risk._argument_role_bindings(
        [frame], frame["arguments"],
    )
    assert extractor_risk._argument_role_keys(roles) == [
        ("require", "theme", "permit")
    ], roles


def test_normative_carrier_object_is_not_an_action_theme():
    result = risk(
        "The regulation prohibits facilities from disposing of waste.",
        "Facilities must not dispose of waste.",
        "facilities", "", "dispose of waste",
        modal_type="prohibition", method="modalless_obligation",
        modal="prohibits",
    )
    field = result["comparison"]["fields"]["argument_roles"]
    assert field["status"] in {"preserved", "not_applicable"}, field


def test_each_explicit_modal_conjunct_has_its_own_source_scope():
    source = "Operators must inspect tanks and must submit reports."
    inspect = risk(
        source, "Operators must inspect tanks.",
        "Operators", "", "inspect tanks",
    )
    submit = risk(
        source, "Operators must submit reports.",
        "Operators", "", "submit reports",
    )
    for result in (inspect, submit):
        fields = result["comparison"]["fields"]
        assert fields["action_predicate"]["status"] == "preserved", fields
        assert fields["argument_roles"]["status"] == "preserved", fields
        assert fields["coordination_operator"]["status"] in {
            "preserved", "not_applicable",
        }, fields


def test_repeated_predicate_modal_conjuncts_align_by_position():
    source = (
        "A product must contain approved ingredients and must not contain "
        "fragrance materials."
    )
    result = risk(
        source, "A product must not contain fragrance materials.",
        "A product", "", "contain fragrance materials",
        modal_type="prohibition", modal="must not",
    )
    fields = result["comparison"]["fields"]
    assert fields["action_predicate"]["status"] == "preserved", fields
    assert fields["argument_roles"]["status"] == "preserved", fields
    assert fields["entities"]["status"] == "preserved", fields


def test_unmarked_action_conjunct_inherits_the_same_modal_scope():
    result = risk(
        "Operators must inspect tanks and submit reports.",
        "Operators must inspect tanks and submit reports.",
        "Operators", "", "inspect tanks and submit reports",
    )
    fields = result["comparison"]["fields"]
    assert fields["action_predicate"]["status"] == "preserved", fields
    assert fields["argument_roles"]["status"] == "preserved", fields


def test_coordination_keys_ignore_component_and_repetition():
    """Koordinatsiooni võti ei identifitseeri üksikut koordinatsiooni.

    Liikmed ei ole võtmes, seega kaks eri AND-i annavad sama võtme ja
    korduste lugemine oli mõttetu. Komponendi nimi ei tohi samuti lugeda.
    """
    keys = extractor_risk._coordination_keys
    source = [{"scope": "condition", "operator": "AND", "members": ["a", "b"]}]
    moved = [{"scope": "action", "operator": "AND", "members": ["a", "b"]}]
    assert keys(source) == keys(moved)

    repeated = [{"scope": "action", "operator": "AND", "members": ["a", "b"]},
                {"scope": "action", "operator": "AND", "members": ["c", "d"]}]
    assert keys(moved) == keys(repeated), (keys(moved), keys(repeated))

    # Positiivsed kontrollid: operaatoriliigi muutus ja kadumine eristuvad.
    assert keys(source) != keys([{"scope": "action", "operator": "OR"}])
    assert keys(source) != keys([])


def test_coordination_scope_keys_include_members_and_component_scope():
    keys = extractor_risk._coordination_scope_keys
    source = [{
        "scope": "action", "operator": "AND",
        "members": ["inspect", "record"], "status": "parsed",
    }]
    same = [{
        "scope": "action", "operator": "AND",
        "members": ["record", "inspect"], "status": "parsed",
    }]
    changed_member = [{
        "scope": "action", "operator": "AND",
        "members": ["inspect", "report"], "status": "parsed",
    }]
    moved_scope = [{
        "scope": "condition", "operator": "AND",
        "members": ["inspect", "record"], "status": "parsed",
    }]
    assert keys(source) == keys(same)
    assert keys(source) != keys(changed_member)
    assert keys(source) != keys(moved_scope)


def _argument_role_status(result):
    return (((result.get("comparison") or {}).get("fields") or {})
            .get("argument_roles", {}).get("status"))


def test_argument_roles_ignore_rule_only_predicates():
    """Rolliväli võrdleb jagatud predikaate, mitte signatuuride ulatust.

    Allika pool kasvatab tegevuse predikaatide hulka ainult `conj` kaudu ja
    `xcomp`/`ccomp` kaudu kandeverbi alt; reegli pool võtab raamid
    tegevuskomponendi tekstist. Nii sai iga reegel, mis õigustatult säilitab
    eesmärgiklausli, tulemuse "changed", kuigi ükski roll ei muutunud.
    """
    # Viga-vallandav: reegel säilitab eesmärgiklausli `to protect residents`,
    # mida allika signatuuri ulatus ei kata. Ükski roll ei ole muutunud.
    purpose = risk(
        "The Act requires operators to take additional steps to protect residents.",
        "Operators must take additional steps to protect residents.",
        "operators", "", "take additional steps to protect residents",
        modal_type="obligation", modal="must",
    )
    assert _argument_role_status(purpose) == "preserved", purpose
    assert "argument_role_changed" not in purpose["flags"], purpose

    # Positiivne kontroll 1: jagatud predikaadi roll seob teise entiteedi.
    swapped = risk(
        "Operators must submit the annual report.",
        "Operators must submit the annual notice.",
        "operators", "", "submit the annual notice",
        modal_type="obligation", modal="must",
    )
    assert _argument_role_status(swapped) == "changed", swapped

    # Positiivne kontroll 2: allika predikaat puudub reeglist -> päris kadu,
    # mida kitsendus ei tohi peita.
    dropped = risk(
        "Operators must submit the report and retain the records.",
        "Operators must submit the report.",
        "operators", "", "submit the report",
        modal_type="obligation", modal="must",
    )
    assert _argument_role_status(dropped) == "changed", dropped

    # Muutumatu reegel jääb endiselt preserved.
    intact = risk(
        "Operators must submit the annual report.",
        "Operators must submit the annual report.",
        "operators", "", "submit the annual report",
        modal_type="obligation", modal="must",
    )
    assert _argument_role_status(intact) == "preserved", intact


def test_subject_animacy_share_is_graded_not_binary():
    """WordNeti lausemallide osakaal, ilma parserita."""
    from deterministic_rule_risk import _subject_animacy_share
    assert _subject_animacy_share("slope") == 0.0
    assert _subject_animacy_share("submit") == 1.0
    for inanimate in ("vary", "deteriorate", "expand"):
        share = _subject_animacy_share(inanimate)
        assert share is not None and share < 0.5, (inanimate, share)
    for agentive in ("submit", "collect"):
        share = _subject_animacy_share(agentive)
        assert share is not None and share >= 0.5, (agentive, share)
    assert _subject_animacy_share("zzzznotaverb") is None


def test_nonagentive_subject_profile_flags_doubtful_permission():
    """`may` + mitteisikuline kandja + elutut subjekti eelistav verb.

    Astmeline tõend, mis on ekstraktsiooniks liiga mürane (kustutaks ka päris
    load), aga ülevaatusse suunamiseks sobiv.
    """
    for source, agent, action in (
            ("Asbestos products may also deteriorate over time.",
             "Asbestos products", "deteriorate over time"),
            ("An absence of expected patterns may indicate a problem with "
             "the sensor.",
             "An absence of expected patterns",
             "indicate a problem with the sensor"),
    ):
        result = risk(source, source, agent, "", action,
                      modal_type="permission", modal="may")
        assert "nonagentive_subject_profile_risk" in result["flags"], result

    # Lähedane positiivne kontroll 1: noun.person kandja päästab reegli,
    # kuigi verbi profiil on alla läve (leave = 0.475).
    person_source = "Callers may leave a message during non-operating hours."
    person = risk(person_source, person_source, "Callers", "",
                  "leave a message during non-operating hours",
                  modal_type="permission", modal="may")
    assert "nonagentive_subject_profile_risk" not in person["flags"], person

    # Lähedane positiivne kontroll 2: agentiivne verb päästab reegli, kuigi
    # kandja ei ole noun.person.
    verb_source = "The operator may submit the annual report."
    verb = risk(verb_source, verb_source, "The operator", "",
                "submit the annual report",
                modal_type="permission", modal="may")
    assert "nonagentive_subject_profile_risk" not in verb["flags"], verb

    # Kohustus ei ole selle lipu pärusmaa.
    obligation = risk("Asbestos products must be removed before demolition.",
                      "Asbestos products must be removed before demolition.",
                      "Asbestos products", "", "be removed before demolition",
                      modal_type="obligation", modal="must")
    assert "nonagentive_subject_profile_risk" not in obligation["flags"], obligation


def test_nonagentive_subject_profile_respects_named_organization():
    """NER-i asutusemärgend vabastab, kuigi 'EPA' ei ole WordNeti noun.person.

    Testi abifunktsioon `risk` annab agendile tühja annotatsiooni, mistõttu
    NER-haru tuleb siin eraldi tootmiskujulise annotatsiooniga läbi mängida.
    """
    source = "EPA may expand the state universal waste program."
    groups = annotation(source)
    deontic = {
        "agent": {"text": "EPA", "annotation": [{
            "text": "EPA", "lemma": "EPA", "pos": "PROPN", "tag": "NNP",
            "dep": "nsubj", "head": 1, "ent_type": "ORG",
        }]},
        "condition": {"text": "", "annotation": []},
        "action": {"text": "expand the state universal waste program",
                   "annotation": []},
        "else_action": {"text": "", "annotation": []},
        "modal": {"text": "may", "annotation": []},
        "modal_type": "permission",
        "rule_type": "normative",
        "condition_keyword": "",
    }
    enriched = enrich_deontic(deontic, groups, source)
    result = assess_rule_risk(source, source, enriched, groups, "deontic_modal")
    assert "nonagentive_subject_profile_risk" not in result["flags"], result


def test_quantifier_relocation_across_component_labels_is_preserved():
    # kimi-fixQS1: 'each' on seotud sama 'container'-peaga samadel
    # lahtepositsioonidel; allika-poolne klauslianalüüs paneb seose action-,
    # reegli-poolne deontic-esitus agent-komponendi alla. Skoobisildi
    # erinevus on komponent-piiri paigutus, mitte kvantori seose muutus
    # (vt juhtum 10460).
    result = risk(
        "Each container must be labeled with the phrase 'Used CRT'.",
        "Each container must be labeled with the phrase 'Used CRT'.",
        "Each container", "",
        "be labeled with the phrase 'Used CRT'",
    )
    field = result["comparison"]["fields"]["quantifier_scope"]
    assert field["status"] in {"preserved", "not_applicable"}, field


def test_quantifier_rebinding_remains_changed():
    # Vastunäide fixQS1-le: kvantor ise vahetub ('each' -> 'all'), seos
    # PEAB olema changed ega tohi skoobisildi-tolerantsusest labi liikuda.
    result = risk(
        "Each container must be labeled with the phrase 'Used CRT'.",
        "All containers must be labeled with the phrase 'Used CRT'.",
        "All containers", "",
        "be labeled with the phrase 'Used CRT'",
    )
    field = result["comparison"]["fields"]["quantifier_scope"]
    assert field["status"] != "preserved", field


def test_until_duration_moved_into_if_condition_remains_changed():
    # kimi-fixIC6a: 'until' margib kohustuse KESTUSE loppu ('keep records
    # until closed'), mitte aktiveerimiseelduse; 'IF until X THEN keep
    # records' poordab loogilise rolli ja peab jaama tuvastatavaks
    # (vt juhtum 3973).
    result = risk(
        "You must keep records for each repair until the UST system is "
        "permanently closed.",
        "IF until the UST system is permanently closed THEN You must keep "
        "records for each repair.",
        "You", "the UST system is permanently closed",
        "keep records for each repair",
        condition_keyword="until",
    )
    field = result["comparison"]["fields"]["temporal_relations"]
    assert field["status"] == "changed", field
    assert result["acceptance_status"] == "rejected", result[
        "acceptance_status"]


def test_before_condition_verbatim_if_restructure_is_preserved():
    # iter23 fixIC6 peab jatkuma: eelnev-jarjekorra tingimus ('before')
    # tohib liikuda allika action-skoobist reegli IF-skoopi, kui tingimus-
    # tekst on verbatim sailinud (vt juhtum 7542).
    result = risk(
        "You must submit a final printed label before we will stamp the "
        "labeling as acceptable.",
        "IF before we will stamp the labeling as acceptable THEN you must "
        "submit a final printed label.",
        "you", "we will stamp the labeling as acceptable",
        "submit a final printed label",
        condition_keyword="before",
    )
    field = result["comparison"]["fields"]["temporal_relations"]
    assert field["status"] in {"preserved", "not_applicable"}, field


def test_before_condition_mangled_text_remains_changed():
    # Vastunäide fixIC6a-le: kui reegli tingimustekst EI esine lahtelauses
    # verbatim ('30 days before you close' -> '30 days before you
    # PERMANENTLY close'), ei tohi ajaline ulekirjutus seda peita
    # (vt juhtumi 10760 pealmine kiht).
    result = risk(
        "You must notify the agency 30 days before you close the tank.",
        "IF before 30 days before you permanently close the tank THEN you "
        "must notify the agency.",
        "you", "30 days before you permanently close the tank",
        "notify the agency",
        condition_keyword="before",
    )
    field = result["comparison"]["fields"]["temporal_relations"]
    assert field["status"] == "changed", field


def _relocation_clause_analysis():
    return {
        "expected_spans": {
            "agent_core": [], "agent_allowed": [],
            "condition": [],
            "action_core": [(0, 2), (0, 4), (0, 5)],
            "action_allowed": [(0, 2), (0, 3), (0, 4), (0, 5)],
        },
        "selected_clause": {"clause_scope": [(0, i) for i in range(7)]},
        "clause_scope": [(0, i) for i in range(7)],
        "action_roots": [(0, 4)],
    }


def _relocation_deontic(agent_text):
    return {
        "agent": {"text": agent_text, "annotation": []},
        "condition": {"text": "", "annotation": []},
        "action": {"text": "submit plans", "annotation": []},
        "else_action": {"text": "", "annotation": []},
        "modal": {"text": "must", "annotation": []},
    }


def test_requires_bearer_relocation_scope_is_preserved():
    # Unit-tase kimi-fixSC1-le: 'EPA requires firms to submit plans' --
    # kandja 'firms' on soltumatu klauslianalüüsi ACTION-skoobis (agent-
    # span tühi); ekstraktor tõstis ta AGENT-komponenti. Kuna positsioon
    # on koigi komponentide allowed-unioonis, on tegu paigutusega, mitte
    # skoobist valjapaigutusega (vt juhtum 9409).
    groups = annotation(
        "EPA requires firms to submit plans. Contractors follow them.")
    scope = extractor_risk._build_normative_scope(
        groups, _relocation_clause_analysis(), _relocation_deontic("firms"),
        "EPA requires firms to submit plans.", "Firms must submit plans.")
    components = scope["comparison"]["components"]
    assert components["agent"]["status"] == "aligned", components
    assert components["action"]["status"] == "aligned", components


def test_agent_material_from_outside_normative_unit_remains_changed():
    # Vastunäide fixSC1-le: agent 'Contractors' tuleb TEISEST lausest ega
    # kuulu uhegi komponendi allowed-uniooni -- outside-rikkumine peab
    # jaama (unioon-tolerants ei tohi päris skoobiviga peita).
    groups = annotation(
        "EPA requires firms to submit plans. Contractors follow them.")
    scope = extractor_risk._build_normative_scope(
        groups, _relocation_clause_analysis(),
        _relocation_deontic("Contractors"),
        "EPA requires firms to submit plans.",
        "Contractors must submit plans.")
    components = scope["comparison"]["components"]
    assert components["agent"]["status"] == "partial", components
    assert components["agent"]["outside_allowed_text"], components


if __name__ == "__main__":
    tests = [
        test_rule_only_restrictor_does_not_imply_source_scope_loss,
        test_repeated_restrictor_cannot_hide_one_dropped_occurrence,
        test_overlapping_scopes_do_not_duplicate_same_restrictor_position,
        test_prefixed_heading_restrictor_is_outside_normative_scope,
        test_preposed_legal_basis_restrictor_is_not_part_of_action,
        test_contraction_alignment_recovers_agent_modifier_scope,
        test_normalized_nominal_requirement_keeps_argument_restrictors,
        test_normalized_nominal_requirement_cannot_drop_argument_restrictor,
        test_coordination_inside_passive_patient_is_preserved,
        test_coordination_inside_agent_list_is_preserved,
        test_verbal_complement_is_not_an_entity_argument_role,
        test_rule_only_retained_argument_does_not_imply_source_role_loss,
        test_changed_argument_role_remains_missing_from_directional_comparison,
        test_normalized_m3_action_recovers_retained_source_argument_role,
        test_restrictive_modifier_keys_ignore_component,
        test_coordination_keys_ignore_component_and_repetition,
        test_coordination_scope_keys_include_members_and_component_scope,
        test_argument_roles_ignore_rule_only_predicates,
        test_subject_animacy_share_is_graded_not_binary,
        test_nonagentive_subject_profile_flags_doubtful_permission,
        test_nonagentive_subject_profile_respects_named_organization,
        test_complete_conditional_is_low_risk,
        test_passive_need_with_unresolved_bearer_remains_reviewable,
        test_preposed_discourse_marker_is_not_required_in_action,
        test_local_if_applicable_may_remain_inside_action,
        test_supported_lexical_normative_predicates_are_direct_cues,
        test_embedded_condition_and_normalized_number_do_not_raise_false_alarm,
        test_missing_condition_is_high_risk,
        test_changed_modality_fails_signature_comparison,
        test_not_required_is_resolved_as_exemption,
        test_copular_action_is_canonicalized_to_complement,
        test_nested_may_does_not_override_primary_should,
        test_nested_must_does_not_override_assigned_may,
        test_responsible_for_outscopes_nested_may,
        test_relative_pronoun_agent_resolves_to_antecedent,
        test_nominal_requirement_source_is_not_norm_bearer,
        test_nominal_requirement_source_is_rejected_as_agent,
        test_constitutive_relation_has_compatible_signature,
        test_missing_coordinated_action_is_high_risk,
        test_source_clause_frame_is_independent_of_truncated_action_component,
        test_background_main_clause_is_outside_selected_normative_action,
        test_relative_background_predicate_is_not_required_in_action,
        test_purpose_adjunct_predicate_is_not_required_in_prohibition_action,
        test_purpose_adjunct_is_not_an_active_require_action,
        test_active_require_normative_source_is_compared_separately,
        test_m0_accepts_agentive_operator_with_explainable_wordnet_evidence,
        test_m0_rejects_descriptive_result_as_permission_holder,
        test_expected_m1_component_spans_are_preserved_for_complete_rule,
        test_expected_action_span_detects_missing_object_without_predicate_loss,
        test_expected_action_span_detects_absorbed_background_clause,
        test_three_way_normativity_gate_preserves_active_permission,
        test_three_way_normativity_gate_rejects_epistemic_may,
        test_m0_uses_explicit_by_agent_in_passive_clause,
        test_m0_does_not_treat_passive_patient_as_expressed_actor,
        test_nonagentive_passive_patient_stored_as_agent_is_high_risk,
        test_agentive_passive_patient_is_not_automatically_rejected,
        test_missing_negation_is_high_risk,
        test_missing_number_is_high_risk,
        test_number_in_unrelated_semicolon_clause_is_out_of_scope,
        test_compact_legal_citation_number_is_preserved,
        test_condition_trigger_does_not_define_then_clause_modality,
        test_plain_imperative_is_not_non_normative,
        test_have_to_and_exemption_are_direct_normative_cues,
        test_physical_require_remains_context_dependent,
        test_legal_requiring_is_contextual_normative_evidence,
        test_root_need_is_resolved_but_relative_need_remains_ambiguous,
        test_bare_if_then_is_a_descriptive_conditional_risk,
        test_single_token_action_does_not_crash,
        test_narrow_condition_boundary_is_high_risk,
        test_non_root_action_is_high_risk,
        test_may_have_to_is_not_plain_permission,
        test_may_have_to_is_not_collapsed_to_plain_obligation,
        test_purpose_prefaced_negative_imperative_is_prohibition,
        test_plural_agent_head_matches_singular_source_lemma,
        test_preposed_legal_context_is_not_action_content,
        test_surface_predicate_can_preserve_parser_copular_analysis,
        test_cut_quote_or_parenthesis_is_a_hard_failure,
        test_even_if_is_not_an_activating_condition,
        test_postposed_until_is_a_termination_not_activation_condition,
        test_duplicate_rendered_modal_is_a_hard_failure,
        test_passive_by_phrase_identifies_the_expressed_actor,
        test_temporal_by_phrase_is_not_a_passive_actor,
        test_possessive_allow_frame_is_sent_to_semantic_review,
        test_cross_clause_such_reference_is_sent_to_review,
        test_fronted_applicability_scope_must_be_preserved,
        test_local_postposed_condition_is_not_widened_to_prior_actions,
        test_condition_cannot_absorb_the_main_instruction,
        test_action_cannot_cross_into_a_second_sentence,
        test_descriptive_resource_and_purpose_are_not_norms,
        test_epistemic_may_syntax_is_reviewed_but_active_permission_is_not,
        test_deontic_normal_form_preserves_obligation_and_positive_polarity,
        test_deontic_normal_form_detects_rendered_prohibition_polarity_loss,
        test_unless_and_if_not_have_the_same_condition_logic,
        test_only_if_cannot_be_reversed_into_an_ordinary_if_rule,
        test_condition_internal_negation_is_preserved,
        test_rendered_condition_cannot_drop_internal_negation,
        test_unless_outer_negation_is_not_condition_internal_negation,
        test_provided_that_preserves_activation_direction,
        test_except_when_preserves_exception_direction,
        test_condition_and_coordination_is_preserved_without_boundary_warning,
        test_condition_and_cannot_be_changed_to_or,
        test_action_coordination_operator_is_preserved_with_its_scope,
        test_and_cannot_be_changed_to_or_with_predicates_preserved,
        test_numeric_comparator_signature_is_preserved,
        test_at_least_cannot_be_changed_to_no_more_than,
        test_action_temporal_relation_is_preserved,
        test_before_cannot_be_changed_to_after,
        test_within_duration_is_preserved,
        test_within_cannot_be_changed_to_after_duration,
        test_duration_comparator_is_part_of_temporal_signature,
        test_no_later_than_is_not_plain_within,
        test_during_relation_is_preserved,
        test_initial_temporal_clause_keeps_condition_scope,
        test_postposed_until_keeps_action_temporal_scope,
        test_quantifiers_are_bound_to_agent_and_action_entities,
        test_quantifier_entity_bindings_cannot_be_swapped,
        test_adjectival_agent_restrictor_is_preserved,
        test_adjectival_agent_restrictor_cannot_be_dropped,
        test_adjectival_action_argument_restrictor_cannot_be_dropped,
        test_possessive_and_adjectival_restrictors_are_preserved,
        test_compound_entity_restrictor_cannot_be_shortened,
        test_relative_clause_restrictor_cannot_be_dropped,
        test_wordnet_noun_scope_detects_certain_generalization,
        test_wordnet_noun_scope_detects_certain_specialization,
        test_wordnet_noun_scope_sends_sense_ambiguity_to_review,
        test_wordnet_noun_scope_ignores_repeated_retained_lemma,
        test_wordnet_noun_scope_requires_matching_argument_binding,
        test_d0_d4_acceptance_is_explicit_for_complete_rule,
        test_conditional_method_matrix_does_not_require_deontic_d4,
        test_modalless_method_matrix_does_not_require_m1_span_checks,
        test_operational_method_allows_only_implicit_agent_grounding,
        test_constitutive_method_matrix_excludes_agent_and_deontic_force,
        test_conditional_methods_enforce_component_spans_when_missing,
        test_condition_operator_is_d3_hard_failure_but_not_constitutive,
        test_postposed_deontic_normalization_activates_d4,
        test_operational_method_enforces_action_span_but_allows_implicit_agent,
        test_surface_identity_only_overrides_surface_preservation_fields,
        test_surface_identity_invariant_requires_the_same_rendered_text,
        test_dependency_argument_roles_are_preserved,
        test_argument_role_uses_dependency_head_not_last_noun_in_mention,
        test_legacy_argument_span_recovers_dependency_head,
        test_promoted_copular_predicate_is_not_its_own_argument,
        test_component_to_rendered_layer_allows_source_background_removal,
        test_component_to_rendered_layer_detects_omitted_condition,
        test_rendered_payload_does_not_treat_lexical_else_as_else_branch,
        test_rendered_payload_uses_canonical_then_after_internal_then,
        test_missing_role_bound_argument_is_high_risk,
        test_passive_patient_is_checked_as_action_theme,
        test_perfect_completion_aspect_is_preserved,
        test_perfect_completion_cannot_be_reduced_to_simple_completion,
        test_continuation_phase_cannot_be_dropped_by_renderer,
        test_state_continuation_and_cessation_are_distinct,
        test_quality_risk_database_index,
        test_existing_quality_table_is_migrated,
        test_signature_resolution_clears_only_proven_redundant_flags,
        test_signature_resolution_keeps_flag_when_evidence_is_unresolved,
        test_d0_d4_review_cannot_remain_low_risk,
        test_d0_d4_rejected_cannot_remain_low_risk,
        test_quantifier_relocation_across_component_labels_is_preserved,
        test_quantifier_rebinding_remains_changed,
        test_until_duration_moved_into_if_condition_remains_changed,
        test_before_condition_verbatim_if_restructure_is_preserved,
        test_before_condition_mangled_text_remains_changed,
        test_requires_bearer_relocation_scope_is_preserved,
        test_agent_material_from_outside_normative_unit_remains_changed,
    ]
    for test in tests:
        test()
        print(f"[OK] {test.__name__}")
