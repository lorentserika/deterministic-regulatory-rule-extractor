"""Deterministic review-risk assessment for extracted regulatory rules.

The assessment uses stored source annotations, structured rule components,
and an independent local parse of rendered action negation. It exposes conditions
under which a rule should be reviewed by a human or an independent judge.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from functools import lru_cache
from typing import Any, Iterable

from nltk.corpus import wordnet as _wn

from norm_bearer_semantics import is_agentive_text
from bearer_expression import derive_bearer_expression
from normative_clause_analysis import (
    _PREPOSED_MARKER_CLASSES,
    _PREPOSED_NEGATION_LEMMAS,
    _PREPOSED_QUANTIFIER_CLASSES,
    analyze_normative_clause,
)
from wordnet_action_semantics import wordnet_action_profile
from negation_scope import compare_action_negation


RISK_VERSION = "5.8"
SIGNATURE_VERSION = "3.12"
FLAG_RESOLUTION_VERSION = "1.0"
D0_D4_VERSION = "1.4"
HIGH_RISK_SCORE = 5
MEDIUM_RISK_SCORE = 2

_PREDICATE_DEPS = {"ROOT", "advcl", "ccomp", "xcomp", "relcl", "conj", "parataxis"}
_ACTION_CHAIN_DEPS = {"conj", "ccomp", "xcomp"}
_ARGUMENT_DEPS = {"dobj", "obj", "iobj", "dative", "oprd", "attr"}
_CONDITION_MARKERS = {
    "if", "when", "whenever", "unless", "provided", "providing", "once",
    "where", "wherever", "while", "after", "before", "until",
}
_LOCAL_REDUCED_TAIL_RE = re.compile(
    r"\bif\s+(?:it\s+is\s+)?(?:not\s+)?"
    r"(?:applicable|available|needed|necessary|appropriate)\s*[.!?]?\s*$",
    re.IGNORECASE,
)
_LOCAL_EMBEDDED_CONDITION_RE = re.compile(
    r"(?:\([^)]{0,100}\b(?:if|when)\b[^)]{0,100}\)|"
    r"\b(?:that|which|who)\b[^.;]{0,100}\bwhen\b[^.;]{0,100}|"
    r"\bto\s+(?:determine|assess|check|verify|find\s+out)\s+"
    r"(?:if|whether)\b[^.;]{0,100}|"
    r"\b(?:times?|days?|periods?)\b[^.;]{0,60}\bwhen\b[^.;]{0,100}|"
    r"\bwhile\s+\w+ing\b[^.;]{0,100})",
    re.IGNORECASE,
)
_POSTPOSED_TEMPORAL_TAIL_RE = re.compile(
    r"\b(?:before|after|until)\b[^.;!?]*(?:[.;!?]|$)", re.IGNORECASE,
)
_MODAL_LEMMAS = {"must", "shall", "should", "may", "can", "need", "ought"}
_ACTION_CARRIER_LEMMAS = {"be", "do", "have", "need", "require"}
_LEXICAL_NORMATIVE_CARRIER_LEMMAS = {
    "allow", "authorize", "compel", "encourage", "exempt", "forbid",
    "mandate", "obligate", "permit", "prohibit", "require",
}
_EPISTEMIC_MAY_PREDICATES = {
    "appear", "be", "become", "contain", "depend", "exist", "have", "increase",
    "indicate", "lead", "occur", "offer", "provide", "remain", "result", "seem",
}
_QUANTIFIERS = {
    "all", "any", "each", "either", "every", "neither", "no", "none",
    "only", "both", "few", "many", "several",
}
_ANAPHORIC_HEADS = {"it", "this", "that", "these", "those", "they", "them"}
_NUMBER_ENTITIES = {"CARDINAL", "DATE", "MONEY", "ORDINAL", "PERCENT", "QUANTITY", "TIME"}
_CONTENT_POS = {"ADJ", "ADV", "NOUN", "NUM", "PROPN", "PRON", "VERB"}

_FLAG_WEIGHTS = {
    # Direct preservation or structural failures.
    "action_hallucinated": 6,
    "condition_hallucinated": 6,
    "agent_hallucinated": 6,
    "else_hallucinated": 6,
    "action_truncated": 6,
    "action_wrong_span": 4,
    "action_predicate_missing": 6,
    "action_argument_missing": 3,
    "condition_missing": 6,
    "condition_predicate_missing": 2,
    "condition_boundary_risk": 6,
    "action_root_mismatch": 6,
    "compound_modal_risk": 6,
    "negation_missing": 6,
    "number_missing": 6,
    "modal_force_risk": 6,
    "deontic_operator_changed": 6,
    "deontic_polarity_changed": 6,
    "condition_operator_changed": 6,
    "coordination_operator_changed": 6,
    "coordination_scope_changed": 6,
    "comparator_semantics_changed": 6,
    "quantifier_scope_changed": 6,
    "restrictive_modifier_changed": 6,
    "noun_scope_generalized": 6,
    "noun_scope_specialized": 6,
    "argument_role_changed": 6,
    "temporal_operator_changed": 6,
    "condition_negation_changed": 6,
    "event_aspect_changed": 6,
    "structure_invalid": 6,
    "delimiter_mismatch": 6,
    "concessive_condition_risk": 6,
    "termination_condition_risk": 6,
    "duplicate_modal_rendering": 6,
    "scope_modifier_omitted": 6,
    "condition_contains_main_predicate": 6,
    "postposed_condition_scope_risk": 6,
    "multi_sentence_action": 6,
    "descriptive_source_risk": 6,
    "non_normative_source_risk": 6,
    "norm_bearer_rejected": 6,
    "source_fragment_risk": 6,
    # D0-D4 is a binding acceptance gate.  A candidate with failed or
    # unresolved deterministic criteria must not remain low risk merely
    # because its textual flag set is small.
    "deterministic_acceptance_rejected": 6,
    "deterministic_acceptance_review": 6,
    # Strong review signals.
    "quantifier_missing": 4,
    "agent_subject_mismatch": 4,
    "agent_missing_risk": 4,
    "action_semantics_unresolved": 4,
    "condition_semantics_unresolved": 4,
    "low_predicate_coverage": 4,
    "normative_trigger_absent": 4,
    "ambiguous_normative_trigger": 5,
    "descriptive_conditional_risk": 4,
    "meta_or_navigation_risk": 4,
    "method_conflict": 4,
    "epistemic_may_risk": 5,
    "nonagentive_subject_profile_risk": 3,
    "entity_preservation_risk": 4,
    "normative_source_missing": 5,
    "norm_bearer_unresolved": 3,
    "passive_bearer_unexpressed": 5,
    "selectional_frame_unresolved": 5,
    "cross_clause_anaphora_risk": 5,
    # Complexity and ambiguity signals.
    "duplicated_condition": 3,
    "agent_wrong_span": 3,
    "multiple_modals": 2,
    "multiple_conditions": 2,
    "multi_sentence_source": 2,
    "anaphora_risk": 2,
    "annotation_missing": 2,
    "latent_condition_risk": 3,
    "condition_operator_unresolved": 3,
    "coordination_scope_unresolved": 3,
    "comparator_semantics_unresolved": 3,
    "quantifier_scope_unresolved": 3,
    "restrictive_modifier_unresolved": 3,
    "noun_scope_unresolved": 3,
    "argument_role_unresolved": 3,
    "temporal_operator_unresolved": 3,
    "condition_negation_unresolved": 3,
    "event_aspect_unresolved": 3,
    "complex_predicate_structure": 1,
    "long_sentence_risk": 1,
}

_CRITICAL_FLAGS = {
    flag for flag, weight in _FLAG_WEIGHTS.items() if weight >= 6
}

_FLAG_DESCRIPTIONS = {
    "action_predicate_missing": "source action predicate is not represented",
    "action_wrong_span": "action includes source content outside the selected normative clause",
    "action_argument_missing": "a governed action argument is not represented",
    "condition_missing": "source contains a clausal condition but condition is empty",
    "condition_predicate_missing": "condition predicate is outside the condition component",
    "condition_boundary_risk": "condition component covers too little of its source clause",
    "action_root_mismatch": "modal force is attached to a non-root source predicate",
    "compound_modal_risk": "compound modal was assigned an incompatible normative type",
    "negation_missing": "source negation is not preserved",
    "number_missing": "source number or measured value is not preserved",
    "quantifier_missing": "source quantifier is not preserved",
    "agent_subject_mismatch": "agent does not match the governed grammatical subject",
    "agent_missing_risk": "an expressed active subject was not captured as agent",
    "action_semantics_unresolved": "action predicate frame could not be resolved",
    "condition_semantics_unresolved": "condition predicate frame could not be resolved",
    "low_predicate_coverage": "few source predicates are represented in rule components",
    "multiple_modals": "source contains more than one modal anchor",
    "multiple_conditions": "source contains more than one clausal condition",
    "multi_sentence_source": "one rule is linked to multiple source sentences",
    "anaphora_risk": "rule depends on a potentially unresolved pronoun",
    "complex_predicate_structure": "source contains many predicates",
    "long_sentence_risk": "source sentence is long",
    "annotation_missing": "stored source dependency annotation is unavailable",
    "epistemic_may_risk": "may can express possibility rather than permission",
    "nonagentive_subject_profile_risk": (
        "the action verb predominantly selects an inanimate subject, so the "
        "permission reading is doubtful"
    ),
    "normative_trigger_absent": "no normative trigger was found in the source",
    "ambiguous_normative_trigger": (
        "the source contains a context-dependent normative trigger"
    ),
    "descriptive_conditional_risk": (
        "an IF-THEN form has no independent normative consequence cue"
    ),
    "latent_condition_risk": "a possible condition marker was not structurally resolved",
    "condition_operator_unresolved": (
        "the condition operator or its logical scope is unresolved"
    ),
    "entity_preservation_risk": "source predicate entities are not fully preserved",
    "normative_source_missing": (
        "the authority or instrument imposing the norm is not preserved"
    ),
    "delimiter_mismatch": "rule has an unbalanced or source-inconsistent delimiter",
    "concessive_condition_risk": (
        "a concessive even-if clause was rendered as an activating condition"
    ),
    "termination_condition_risk": (
        "a postposed until-clause was rendered as an activating condition"
    ),
    "duplicate_modal_rendering": "the rendered rule repeats a modal expression",
    "scope_modifier_omitted": (
        "a fronted applicability or temporal scope modifier is absent from the rule"
    ),
    "condition_contains_main_predicate": (
        "the condition component absorbs the source main predicate"
    ),
    "postposed_condition_scope_risk": (
        "a local postposed condition was widened to earlier coordinated actions"
    ),
    "deontic_operator_changed": "the rule changes the source deontic operator",
    "deontic_polarity_changed": (
        "the rule changes the polarity of the regulated proposition"
    ),
    "condition_operator_changed": (
        "the rule changes the logical type or direction of the source condition"
    ),
    "coordination_operator_changed": (
        "the rule changes an AND/OR coordination inside the regulated scope"
    ),
    "coordination_scope_changed": (
        "the coordinated predicate members or their semantic scope differ"
    ),
    "comparator_semantics_changed": (
        "the rule changes a numeric comparison operator, value, or unit"
    ),
    "quantifier_scope_changed": (
        "the rule changes which entity a quantifier restricts"
    ),
    "restrictive_modifier_changed": (
        "the rule omits or changes a modifier that restricts an entity"
    ),
    "noun_scope_generalized": (
        "the rule replaces a source noun with a broader WordNet concept"
    ),
    "noun_scope_specialized": (
        "the rule replaces a source noun with a narrower WordNet concept"
    ),
    "argument_role_changed": (
        "the rule changes an entity's dependency-derived argument role"
    ),
    "temporal_operator_changed": (
        "the rule changes a temporal relation, duration bound, or time unit"
    ),
    "condition_negation_changed": (
        "the rule changes negation inside the activating condition"
    ),
    "event_aspect_changed": (
        "the rule changes event phase or grammatical aspect"
    ),
    "coordination_scope_unresolved": (
        "a coordination operator could not be bound to a stable semantic scope"
    ),
    "comparator_semantics_unresolved": (
        "a numeric comparison could not be normalized deterministically"
    ),
    "quantifier_scope_unresolved": (
        "a quantifier could not be bound to a stable entity head"
    ),
    "restrictive_modifier_unresolved": (
        "an entity modifier could not be assigned a stable semantic scope"
    ),
    "noun_scope_unresolved": (
        "WordNet supports a noun-scope change but the source sense is ambiguous"
    ),
    "argument_role_unresolved": (
        "a predicate argument could not be assigned a stable role"
    ),
    "temporal_operator_unresolved": (
        "a temporal expression could not be normalized deterministically"
    ),
    "condition_negation_unresolved": (
        "negation inside the condition could not be resolved"
    ),
    "event_aspect_unresolved": (
        "event phase or grammatical aspect could not be resolved"
    ),
    "multi_sentence_action": "the action component crosses a sentence boundary",
    "descriptive_source_risk": (
        "the source describes a resource, purpose, or reported fact rather than a norm"
    ),
    "non_normative_source_risk": (
        "independent modality, predicate, and norm-bearer evidence rejects a normative reading"
    ),
    "norm_bearer_rejected": (
        "the source subject is not a plausible holder of the assigned deontic position"
    ),
    "norm_bearer_unresolved": (
        "the source norm bearer remains context-dependent or syntactically unresolved"
    ),
    "passive_bearer_unexpressed": (
        "the extracted agent is a non-agentive passive patient; the responsible norm bearer is not expressed"
    ),
    "selectional_frame_unresolved": (
        "a condition predicate has a syntactically complete but semantically unresolved argument frame"
    ),
    "cross_clause_anaphora_risk": (
        "a rule component depends on an antecedent in another source clause"
    ),
    "source_fragment_risk": (
        "the source appears clipped and cannot support a complete rule"
    ),
    "deterministic_acceptance_rejected": (
        "one or more D0-D4 deterministic acceptance criteria failed"
    ),
    "deterministic_acceptance_review": (
        "one or more D0-D4 deterministic acceptance criteria remain unresolved"
    ),
}


QUALITY_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS quality_risk_schema_metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rule_quality_risks (
    rule_id INTEGER PRIMARY KEY,
    risk_version TEXT NOT NULL,
    risk_level TEXT NOT NULL CHECK (risk_level IN ('low', 'medium', 'high')),
    risk_score INTEGER NOT NULL,
    manual_review_required INTEGER NOT NULL CHECK (manual_review_required IN (0, 1)),
    flags_json TEXT NOT NULL,
    metrics_json TEXT NOT NULL,
    signature_version TEXT,
    comparison_status TEXT,
    source_signature_json TEXT,
    rule_signature_json TEXT,
    signature_comparison_json TEXT,
    original_flags_json TEXT NOT NULL DEFAULT '[]',
    resolved_flags_json TEXT NOT NULL DEFAULT '[]',
    resolved_flag_details_json TEXT NOT NULL DEFAULT '[]',
    acceptance_status TEXT NOT NULL DEFAULT 'review',
    formalization_eligible INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (rule_id) REFERENCES rules(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_rule_quality_risks_level
    ON rule_quality_risks(risk_level, manual_review_required);
"""


def _json_value(value: Any, fallback: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value or "")
        except (json.JSONDecodeError, TypeError):
            return fallback
    return value if value is not None else fallback


def _entry(deontic: dict, key: str) -> dict:
    value = deontic.get(key)
    if isinstance(value, dict):
        return value
    return {"text": value or "", "annotation": []}


def _groups(annotation: Any) -> list[dict]:
    value = _json_value(annotation, [])
    if not isinstance(value, list):
        return []
    return [group for group in value
            if isinstance(group, dict) and isinstance(group.get("tokens"), list)]


def _unit(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value or "").casefold())


def _text_units(value: Any) -> list[str]:
    return re.findall(r"[a-z0-9]+(?:['’][a-z0-9]+)?", str(value or "").casefold())


def _alignment_units(value: Any) -> list[str]:
    """Token units compatible with parser-separated English contractions."""
    units = []
    for unit in _text_units(value):
        match = re.fullmatch(r"(.+?)['’](s|ve|re|ll|d|m|t)", unit)
        if match:
            units.extend((match.group(1), match.group(2)))
        else:
            units.append(unit)
    return units


def _is_unit_subsequence(needle: Iterable[str], haystack: Iterable[str]) -> bool:
    wanted = list(needle)
    available = iter(haystack)
    return bool(wanted) and all(any(item == candidate for candidate in available)
                                for item in wanted)


def _lexical_forms(values: Iterable[str]) -> set[str]:
    """Return conservative inflectional forms for head-word comparison."""
    forms = {str(value or "").casefold() for value in values if str(value or "")}
    for value in list(forms):
        if len(value) > 4 and value.endswith("ies"):
            forms.add(value[:-3] + "y")
        elif len(value) > 4 and value.endswith("es"):
            forms.add(value[:-2])
            forms.add(value[:-1])
        elif len(value) > 3 and value.endswith("s") and not value.endswith("ss"):
            forms.add(value[:-1])
    return forms


def _lexical_intersection(left: Iterable[str], right: Iterable[str]) -> set[str]:
    return _lexical_forms(left).intersection(_lexical_forms(right))


def _is_ordered_subsequence(needles: list[str], haystack: list[str]) -> bool:
    if not needles:
        return True
    position = 0
    for token in haystack:
        if token == needles[position]:
            position += 1
            if position == len(needles):
                return True
    return False


_LOCAL_REDUCED_CONDITION_RE = re.compile(
    r"\(?(?:if|when)\s+(?:it\s+is\s+)?(?:not\s+)?"
    r"(?:applicable|available|needed|necessary|appropriate|possible)\b\)?",
    re.IGNORECASE,
)

# Teadmis-/kontrolliverbid: nende if-komplement on KÜSIMUS ('determine if
# ...', 'check if ...'), mitte aktiveerimistingimus. Peegeldab ekstraktori
# iter7 klassi-3 varja (rule_extractor._INQUIRY_VERBS) -- ilma selleta
# loeb allika-poolne tingimusejaotus küsimus-klausli tingimuseks ja reegel
# saab alusetud condition_missing/condition_span:missing.
_INQUIRY_VERB_LEMMAS = frozenset({
    "check", "determine", "verify", "ascertain", "confirm", "see",
    "decide", "know", "ask", "wonder", "establish", "find", "tell",
    "learn", "assess", "evaluate",
})


def _is_inquiry_if_marker(tokens: list[dict], marker_index: int) -> bool:
    """Kas token on 'if'-marker teadmis-verbi küsimus-komplemendi (ccomp)
    ees -- st mitte tingimusmarker."""
    if _token_lemma(tokens[marker_index]) != "if":
        return False
    if str(tokens[marker_index].get("dep") or "") not in {"mark", "advmod"}:
        return False
    head = tokens[marker_index].get("head")
    if not (isinstance(head, int) and 0 <= head < len(tokens)):
        return False
    if str(tokens[head].get("dep") or "") != "ccomp":
        return False
    governor = tokens[head].get("head")
    if not (isinstance(governor, int) and 0 <= governor < len(tokens)):
        return False
    return _token_lemma(tokens[governor]) in _INQUIRY_VERB_LEMMAS


def _inquiry_if_clause_heads(groups: list[dict]) -> set[tuple[int, int]]:
    heads: set[tuple[int, int]] = set()
    for sentence_index, group in enumerate(groups):
        tokens = group["tokens"]
        for index, token in enumerate(tokens):
            if _is_inquiry_if_marker(tokens, index):
                heads.add((sentence_index, int(token["head"])))
    return heads


def _strip_inquiry_if_from_clause_analysis(
        clause_analysis: dict, groups: list[dict]) -> dict:
    """Eemalda teadmis-verbi if-komplemendid tingimuse-ootustest.

    Inquiry-if klausli tokenid liigutatakse tingimuse ootusest tegevuse
    lubatud span-i ('determine if X' kuulub tegevusse verbatim).
    """
    inquiry_heads = _inquiry_if_clause_heads(groups)
    if not inquiry_heads:
        return clause_analysis
    removed: set[tuple[int, int]] = set()
    for sentence_index, head_index in inquiry_heads:
        child_map = _children(groups[sentence_index]["tokens"])
        removed.update(
            (sentence_index, index)
            for index in _descendants(head_index, child_map))
        removed.add((sentence_index, head_index))

    def _keep(positions):
        return [position for position in (positions or [])
                if not (isinstance(position, list) and tuple(position) in removed)]

    def _fix_spans(spans):
        if not isinstance(spans, dict):
            return
        moved = [position for position in (spans.get("condition") or [])
                 if isinstance(position, list) and tuple(position) in removed]
        if not moved:
            return
        spans["condition"] = _keep(spans.get("condition"))
        allowed = [list(position) for position in (spans.get("action_allowed") or [])]
        known = {tuple(position) for position in allowed}
        for position in moved:
            if tuple(position) not in known:
                allowed.append(list(position))
        spans["action_allowed"] = sorted(allowed)

    clause_analysis["condition_heads"] = _keep(clause_analysis.get("condition_heads"))
    clause_analysis["condition_scope"] = _keep(clause_analysis.get("condition_scope"))
    for candidate in clause_analysis.get("clause_candidates") or []:
        candidate["condition_heads"] = _keep(candidate.get("condition_heads"))
        candidate["condition_scope"] = _keep(candidate.get("condition_scope"))
        _fix_spans(candidate.get("expected_spans"))
    _fix_spans(clause_analysis.get("expected_spans"))
    return clause_analysis


def _non_inquiry_condition_marker_present(
        groups: list[dict], source: str) -> bool:
    """Token-põhine tingimusmarkeri kontroll, mis ignoreerib inquiry-if'i."""
    for group in groups:
        tokens = group["tokens"]
        for index, token in enumerate(tokens):
            if (_token_lemma(token) in _CONDITION_MARKERS
                    and str(token.get("dep") or "") in {"mark", "advmod"}
                    and not _is_inquiry_if_marker(tokens, index)):
                return True
    return bool(re.search(
        r"in\s+(?:the\s+)?event\s+that|provided\s+that|"
        r"where\s+(?:possible|applicable|appropriate|required)",
        str(source or ""), re.IGNORECASE))


def _local_condition_is_preserved(source: str, action: str) -> bool:
    """Whether an embedded/local condition remains inside the action span."""
    action_units = _text_units(action)
    reduced = _LOCAL_REDUCED_TAIL_RE.search(str(source or ""))
    if (reduced and _is_ordered_subsequence(
            _text_units(reduced.group(0)), action_units)):
        return True
    # Reduktsioon-tingimus ('if necessary', ', if applicable,',
    # '(if available)', 'when possible') võib paikneda ka lause sees --
    # oluline on, et see säiliks tegevuses verbatim.
    for match in _LOCAL_REDUCED_CONDITION_RE.finditer(str(source or "")):
        units = _text_units(match.group(0).strip("()"))
        if len(units) >= 2 and _is_ordered_subsequence(units, action_units):
            return True
    for match in _LOCAL_EMBEDDED_CONDITION_RE.finditer(str(source or "")):
        units = _text_units(match.group(0))
        if len(units) >= 2 and _is_ordered_subsequence(units, action_units):
            return True
    for match in _POSTPOSED_TEMPORAL_TAIL_RE.finditer(str(source or "")):
        units = _text_units(match.group(0))
        if (match.start() > 0 and len(units) >= 2
                and _is_ordered_subsequence(units, action_units)):
            return True
    return False


_DIRECT_NORMATIVE_CUE_RE = re.compile(
    r"\b(?:must(?:\s+not)?|shall(?:\s+not)?|should(?:\s+not)?|ought\s+to|"
    r"(?:has|have|had)\s+to|need\s+not|"
    r"(?:do|does|did)\s+not\s+need\s+to|"
    r"(?:is|are|was|were|be|been|being)\s+(?:not\s+)?(?:required|permitted|allowed|"
    r"prohibited|forbidden|exempt|authorized|encouraged|eligible|"
    # iter20 fixMF2a: 'obligated' on juba tunnustatud lemma 'obligate'
    # (obligates?/obligating) passiivne vorm -- 'the Agency is obligated to'
    # on sama otsene normivihje. Puudumine oli verifikaatori leksikaalne auk.
    r"obligated)(?:\s+(?:from|to))?|"
    r"(?:prohibits?|forbids?|obligates?|obligating|authorizes?|encourages?)|"
    r"mandatory|never|always|immediately|be\s+sure\s+to|"
    r"constitutes|means|defined\s+as|"
    r"(?:is|are|was|were)\s+subject\s+to\s+(?:regulation|requirements?|"
    r"rules?|standards?|restrictions?))\b",
    re.IGNORECASE,
)

_AMBIGUOUS_NORMATIVE_CUE_RE = re.compile(
    r"\b(?:may(?:\s+not)?|can(?:not|'t)?|could(?:\s+not|n't)?|"
    r"needs?(?:\s+to)?|requir(?:e|es|ed|ing)|"
    r"responsib(?:le|ility)|recommend(?:s|ed|ation)?)\b",
    re.IGNORECASE,
)

_LEGAL_NORM_SOURCE_RE = re.compile(
    r"\b(?:act|agency|authority|code|court|department|directive|epa|law|"
    r"order|ordinance|permit|policy|regulation|rule|section|standard|"
    r"statute)\b",
    re.IGNORECASE,
)

_FRONTED_SCOPE_RE = re.compile(
    r"^\s*(?P<scope>"
    r"in\s+(?:the\s+)?(?:event|absence)\s+(?:that|of)\b[^,;]*|"
    r"where\s+(?:possible|applicable|appropriate|required)\b[^,;]*|"
    r"given\b[^,;]*|throughout\b[^,;]*|"
    r"(?:before|after|during|once)\b[^,;]*|"
    r"for\b[^,;]*\b(?:not\s+meeting|meeting|located|subject\s+to|using)\b[^,;]*"
    r")[,;]",
    re.IGNORECASE,
)

_DESCRIPTIVE_SOURCE_RE = re.compile(
    r"(?:\b(?:the|this|that)\s+(?:segment|section|paragraph|passage|document|"
    r"page|topic|table|list|article|chapter|text|fact\s*sheet|webinar|toolkit|"
    r"handbook|publication|guidance(?:\s+document)?|guide|brochure|report|"
    r"manual|video|training|presentation|resource)\b[^.;:]{0,50}\b"
    r"(?:describes?|mentions?|discuss(?:es)?|covers?|presents?|notes?|"
    r"explains?|shows?|provides?|reviews?|summarizes?|outlines?|highlights?|"
    r"offers?|contains?|includes?|states?\s+that)\b|"
    r"\b(?:is|are|was|were)\s+(?:intended|designed|meant|aimed)\s+to\b|"
    r"\bshould\s+(?:be\s+)?(?:noted|understood|remembered|emphasized)\b)",
    re.IGNORECASE,
)


def _normative_cue_status(
    source: str,
    method: str,
    agent: str,
    action: str,
    modal_type: str,
) -> str:
    """Classify lexical evidence without claiming semantic normativity."""
    if str(modal_type or "").casefold() == "constitutive":
        return "direct"
    if _DIRECT_NORMATIVE_CUE_RE.search(source):
        return "direct"
    ambiguous = _AMBIGUOUS_NORMATIVE_CUE_RE.search(source)
    if not ambiguous:
        return "absent"

    cue = ambiguous.group(0).casefold()
    # Active legal sources distinguish requirements from physical necessity,
    # e.g. ``the Act requires operators to report`` vs ``plants require water``.
    if cue.startswith("requir") and _LEGAL_NORM_SOURCE_RE.search(source) \
            and action:
        return "contextual"
    # These candidates have syntactically recovered components but remain
    # semantically ambiguous until the annotation checks below are applied.
    if cue.startswith("need") and agent and action \
            and str(method or "") == "deontic_modal":
        return "contextual_candidate"
    if (cue.startswith(("may", "can", "could")) and agent and action
            and str(modal_type or "").casefold() in {"permission", "prohibition"}):
        return "contextual_candidate"
    return "ambiguous"


def textual_risk_flags(
    method: str,
    source: str,
    rule: str,
    agent: str,
    condition: str,
    action: str,
    modal_type: str,
) -> list[str]:
    """Fast provenance and rendered-structure checks without an NLP model."""
    source_tokens = _text_units(source)
    flags = []
    normalized = {}
    for name, value, flag in (
        ("agent", agent, "agent_hallucinated"),
        ("condition", condition, "condition_hallucinated"),
        ("action", action, "action_hallucinated"),
    ):
        tokens = _text_units(value)
        normalized[name] = tokens
        if tokens and not _is_ordered_subsequence(tokens, source_tokens):
            # Imperatives have an implicit second-person subject.  The
            # operational_signal method renders it as ``you``; that is a
            # controlled normalization (mirrors the D1 criteria matrix),
            # not invented rule content.
            if (name == "agent" and tokens == ["you"]
                    and str(method or "") == "operational_signal"):
                continue
            flags.append(flag)
    if not normalized["action"] and str(modal_type or "").casefold() != "constitutive":
        flags.append("action_truncated")
    if (len(normalized["agent"]) > 1 and normalized["action"]
            and _is_ordered_subsequence(normalized["agent"], normalized["action"])):
        flags.append("agent_wrong_span")
    if (normalized["condition"] and normalized["action"]
            and _is_ordered_subsequence(normalized["condition"], normalized["action"])):
        flags.append("duplicated_condition")

    component_text = " ".join((str(agent or ""), str(condition or ""), str(action or "")))
    anaphor = re.search(
        r"\b(?:such(?!\s+(?:as|a|an)\b)|former|latter)\b",
        component_text,
        re.IGNORECASE,
    )
    if anaphor:
        source_anaphor = re.search(
            rf"\b{re.escape(anaphor.group(0))}\b", str(source or ""), re.IGNORECASE,
        )
        if (source_anaphor is not None
                and re.search(r"[,;:]", str(source or "")[:source_anaphor.start()])):
            flags.append("cross_clause_anaphora_risk")

    rule_lower = str(rule or "").casefold().strip()
    source_lower = str(source or "").casefold()
    action_text = str(action or "").strip()
    mtype = str(modal_type or "").casefold().strip()
    if mtype == "explicit_conditional" and not re.search(
            r"\bif\b.*\bthen\b", rule_lower, re.DOTALL):
        flags.append("structure_invalid")
    if mtype == "constitutive" and re.search(
            r"\bif\b.*\bthen\b", rule_lower, re.DOTALL):
        flags.append("structure_invalid")
    if mtype != "constitutive" and method == "postposed_conditional" and not condition:
        flags.append("condition_missing")
    if " else " in f" {rule_lower} " and not re.search(
            r"\b(?:otherwise|or\s+else|else)\b", source_lower):
        flags.append("else_hallucinated")
    if action_text and re.search(
            r"(?:\bso\s+that|\band|\bor|\bbut|\bif|\bwhen|:)[\s,;:]*$",
            action_text, re.IGNORECASE):
        flags.append("action_truncated")
    if re.search(r"[.!?]\s+[A-Z][A-Za-z]", action_text):
        flags.append("multi_sentence_action")

    source_stripped = str(source or "").strip()
    if (not re.search(r"[.!?;:)\]\"'”’]\s*$", source_stripped)
            and re.search(
                r"(?:\b(?:spec|cert)\b|\bPrevention\s+of\s+Sign)\s*$",
                source_stripped, re.IGNORECASE)):
        flags.append("source_fragment_risk")
    # A dependency subtree can omit a short coordinated acronym even though
    # the source states it as an alternative argument (``sources or GWUDI``).
    # This is a direct span-preservation failure, not semantic speculation.
    for omitted in re.findall(r"\bor\s+([A-Z][A-Z0-9-]{2,})\b", source_stripped):
        if action_text and omitted not in action_text and omitted not in rule:
            flags.append("action_truncated")
            break

    # Extraction may preserve every word while still cutting through a quoted
    # phrase or parenthetical.  Such output is structurally incomplete and is
    # never a safe semantic rendering.
    delimiter_pairs = (("(", ")"), ("[", "]"), ("{", "}"))
    delimited_components = (rule, str(condition or ""), str(action or ""))
    if any(value.count(left) != value.count(right)
           for value in delimited_components
           for left, right in delimiter_pairs):
        flags.append("delimiter_mismatch")
    source_quote_pairs = (
        (source.count('"'), rule.count('"')),
        (source.count("“") + source.count("”"),
         rule.count("“") + rule.count("”")),
    )
    if any(rule_count % 2 or (
            source_count >= 2 and rule_count == 1)
           for source_count, rule_count in source_quote_pairs):
        flags.append("delimiter_mismatch")

    if condition and re.match(
            r"\s*even\s+(?:if|when)\b", condition, re.IGNORECASE):
        flags.append("concessive_condition_risk")
    until_position = source_lower.find("until ")
    condition_position = source_lower.find(str(condition).casefold().strip()) \
        if condition else -1
    action_position = source_lower.find(action_text.casefold().strip()) \
        if action_text else -1
    if (condition and until_position >= 0
            and action_position >= 0 and action_position < until_position
            and condition_position >= until_position):
        flags.append("termination_condition_risk")
    elif condition and re.match(r"\s*until\b", condition, re.IGNORECASE):
        if action_position >= 0 and condition_position > action_position:
            flags.append("termination_condition_risk")

    if re.search(
            r"\b(must|shall|should|may|can)\s+\1\b",
            rule_lower, re.IGNORECASE):
        flags.append("duplicate_modal_rendering")

    scope_match = _FRONTED_SCOPE_RE.search(str(source or ""))
    if scope_match and not condition:
        scope_tokens = _text_units(scope_match.group("scope"))
        if scope_tokens and not _is_ordered_subsequence(
                scope_tokens, _text_units(rule)):
            flags.append("scope_modifier_omitted")

    imperative = bool(re.match(
        r"\s*(?:never|always|immediately|(?:please\s+)?do\s+not|don't|"
        r"be\s+sure\s+to)\b",
        source_lower,
    ))
    cue_status = _normative_cue_status(
        source, method, agent, action, modal_type,
    )
    if cue_status == "absent" and not imperative and mtype != "constitutive":
        flags.append("normative_trigger_absent")
    elif cue_status in {"ambiguous", "contextual_candidate"}:
        flags.append("ambiguous_normative_trigger")
    if (mtype == "explicit_conditional"
            and "normative_trigger_absent" in flags):
        flags.append("descriptive_conditional_risk")
    if _DESCRIPTIVE_SOURCE_RE.search(source_lower):
        flags.append("descriptive_source_risk")
    elif re.search(
            r"\bthere\s+(?:is|are)\s+[^.]{0,80}\b(?:if|when)\b",
            source_lower):
        flags.append("meta_or_navigation_risk")
    if mtype == "prohibition" and re.search(r"\bmay\s+not\b", source_lower):
        if not re.search(r"\b(?:may\s+not|must\s+not|prohibited|forbidden)\b",
                         rule_lower):
            flags.append("modal_force_risk")
    if mtype == "permission" and re.search(
            r"\bmust\s+not\b|\bshall\s+not\b", source_lower):
        flags.append("modal_force_risk")
    return sorted(set(flags))


def _token_lemma(token: dict) -> str:
    return _unit(token.get("lemma") or token.get("text"))


def _component_units(deontic: dict, key: str) -> list[str]:
    entry = _entry(deontic, key)
    annotation = entry.get("annotation")
    if isinstance(annotation, list) and annotation:
        units = [_token_lemma(token) for token in annotation if isinstance(token, dict)]
        if any(units):
            return list(dict.fromkeys(
                [value for value in units if value] + _text_units(entry.get("text"))
            ))
    return _text_units(entry.get("text"))


def _locate_component_positions(
    groups: list[dict], text: str,
    prefer: Iterable[tuple[int, int]] | None = None,
) -> dict[str, Any]:
    """Map one extracted component back to source token positions.

    Kui sama tekst esineb lahtes mitmel positsioonil ('If you X, you must
    Y' -- agendi 'you' leidub nii tingimuses kui peaklauslis), vali
    ``prefer``-hulgaga enim kattuv aken. Ilma ``prefer``-ta (voi ilma
    kattuvuseta) on kaitumine endine: esimene vaste. Valvur: kasutatakse
    ainult RULE_RISK_SPAN_RELOCATE=1 kontekstis.
    """
    target = _alignment_units(text)
    if not target:
        return {"status": "empty", "positions": []}
    preferred = _scope_positions(prefer) if prefer else set()
    exact_matches = []
    subsequence_matches = []
    for sentence_index, group in enumerate(groups):
        flattened = []
        for token_index, token in enumerate(group["tokens"]):
            units = _alignment_units(token.get("text") or "")
            if not units and token.get("lemma"):
                units = _alignment_units(token.get("lemma"))
            flattened.extend((token_index, unit) for unit in units)
        source_units = [unit for _, unit in flattened]
        width = len(target)
        for start in range(0, len(source_units) - width + 1):
            if source_units[start:start + width] == target:
                positions = sorted({
                    (sentence_index, flattened[offset][0])
                    for offset in range(start, start + width)
                })
                if not preferred:
                    return {"status": "exact", "positions": positions}
                exact_matches.append(positions)

        max_extra = max(3, min(10, len(target) // 3 + 2))
        for start, unit in enumerate(source_units):
            if unit != target[0]:
                continue
            cursor = start
            matched = [start]
            for wanted in target[1:]:
                cursor += 1
                while cursor < len(source_units) and source_units[cursor] != wanted:
                    cursor += 1
                if cursor >= len(source_units):
                    break
                matched.append(cursor)
            if (len(matched) == len(target)
                    and matched[-1] - matched[0] + 1 <= len(target) + max_extra):
                positions = sorted({
                    (sentence_index, flattened[offset][0]) for offset in matched
                })
                if not preferred:
                    return {"status": "bounded_subsequence", "positions": positions}
                subsequence_matches.append(positions)
    if not preferred:
        return {"status": "unresolved", "positions": []}
    if exact_matches:
        best = max(
            exact_matches,
            key=lambda positions: len(preferred.intersection(positions)),
        )
        return {"status": "exact", "positions": best}
    if subsequence_matches:
        best = max(
            subsequence_matches,
            key=lambda positions: len(preferred.intersection(positions)),
        )
        return {"status": "bounded_subsequence", "positions": best}
    return {"status": "unresolved", "positions": []}


def _semantic_argument_positions(
    groups: list[dict], deontic: dict, components: Iterable[str],
) -> set[tuple[int, int]]:
    """Recover retained source spans inside syntactically normalized components."""
    positions: set[tuple[int, int]] = set()
    for component in components:
        entry = _entry(deontic, component)
        component_units = _alignment_units(entry.get("text") or "")
        semantics = entry.get("semantics") or {}
        for predicate in semantics.get("predicates") or []:
            for argument in predicate.get("arguments") or []:
                sentence_index = argument.get("sentence_index")
                start = argument.get("token_start")
                end = argument.get("token_end")
                if (not isinstance(sentence_index, int)
                        or not isinstance(start, int) or not isinstance(end, int)
                        or not (0 <= sentence_index < len(groups))):
                    continue
                tokens = groups[sentence_index]["tokens"]
                if not (0 <= start < end <= len(tokens)):
                    continue
                source_units = []
                for token in tokens[start:end]:
                    source_units.extend(_alignment_units(token.get("text") or ""))
                if not _is_unit_subsequence(source_units, component_units):
                    continue
                positions.update((sentence_index, index)
                                 for index in range(start, end))
    return positions


def _ordered_component_source_positions(
    groups: list[dict], component_text: str,
) -> set[tuple[int, int]]:
    """Align retained source tokens across deterministic insertions/deletions."""
    source_units: list[str] = []
    source_positions: list[tuple[int, int]] = []
    for sentence_index, group in enumerate(groups):
        for token_index, token in enumerate(group["tokens"]):
            for unit in _alignment_units(token.get("text") or ""):
                source_units.append(unit)
                source_positions.append((sentence_index, token_index))
    target_units = _alignment_units(component_text)
    if not source_units or not target_units:
        return set()
    matcher = SequenceMatcher(None, source_units, target_units, autojunk=False)
    matched = set()
    for block in matcher.get_matching_blocks():
        if block.size <= 0:
            continue
        matched.update(source_positions[index]
                       for index in range(block.a, block.a + block.size))
    return matched


def _augment_frames_from_source_alignment(
    rule_frames: Iterable[dict], source_frames: Iterable[dict],
    aligned_positions: set[tuple[int, int]],
) -> list[dict]:
    """Add source roles proven to survive in the normalized action component."""
    result = list(rule_frames)
    by_key = {
        (frame.get("sentence_index"), frame.get("token_index"), frame.get("lemma")): frame
        for frame in result
    }
    for source_frame in source_frames:
        frame_position = (
            source_frame.get("sentence_index"), source_frame.get("token_index")
        )
        if frame_position not in aligned_positions:
            continue
        retained_arguments = [
            dict(argument) for argument in source_frame.get("arguments") or []
            if (argument.get("sentence_index"), argument.get("token_index"))
            in aligned_positions
        ]
        key = (*frame_position, source_frame.get("lemma"))
        existing = by_key.get(key)
        if existing is None:
            existing = dict(source_frame)
            existing["arguments"] = retained_arguments
            existing["evidence"] = "source_token_alignment"
            result.append(existing)
            by_key[key] = existing
            continue
        known = {
            (argument.get("role"), argument.get("head"))
            for argument in existing.get("arguments") or []
        }
        for argument in retained_arguments:
            if (argument.get("role"), argument.get("head")) not in known:
                existing.setdefault("arguments", []).append(argument)
    return result


def _semantic_positions(
    groups: list[dict], positions: Iterable[tuple[int, int]],
) -> set[tuple[int, int]]:
    # Kogu positsioonipohine joondusmasin tootab tahetumate uhikutega
    # (_text_units/_unit eemaldavad mittetahtnumbrilise). Puhas sumbol-
    # token ('-' numbri vahel, '§') ei saa seega KUNAGI leitud olla --
    # tema lisamine kaitstud skoopi tekitab parandamatu 'missing'-vea.
    # Valvur RULE_RISK_SCOPE_ALNUM=0 taastab eelmise kaitumise.
    alnum_only = os.environ.get("RULE_RISK_SCOPE_ALNUM", "1") != "0"
    result = set()
    for sentence_index, index in positions:
        if not (0 <= sentence_index < len(groups)
                and 0 <= index < len(groups[sentence_index]["tokens"])):
            continue
        token = groups[sentence_index]["tokens"][index]
        if alnum_only and not re.search(
                r"[a-z0-9]", str(token.get("text") or "").casefold()):
            continue
        if (str(token.get("pos") or "") in _CONTENT_POS
                or str(token.get("dep") or "") == "neg"):
            result.add((sentence_index, index))
    return result


def _position_text(
    groups: list[dict], positions: Iterable[tuple[int, int]],
) -> list[str]:
    return [
        str(groups[sentence_index]["tokens"][index].get("text") or "")
        for sentence_index, index in sorted(set(positions))
        if 0 <= sentence_index < len(groups)
        and 0 <= index < len(groups[sentence_index]["tokens"])
    ]


def _coordination_signature(
    groups: list[dict], positions: Iterable[tuple[int, int]], scope: str,
) -> list[dict[str, Any]]:
    selected = set(positions)
    entries = []
    for sentence_index, index in sorted(selected):
        if not (0 <= sentence_index < len(groups)):
            continue
        tokens = groups[sentence_index]["tokens"]
        if not (0 <= index < len(tokens)):
            continue
        token = tokens[index]
        if str(token.get("dep") or "") != "conj":
            continue
        if not _token_lemma(token):
            # Parseri artefakt: kirjavahemargi/sidekriipsu-taoline token
            # (nt "attainment/non-attainment" -> "-" dep=conj) ei ole
            # koordinatsiooni liige ega saa olla vorreldav.
            continue
        head = token.get("head")
        if not isinstance(head, int) or (sentence_index, head) not in selected:
            continue
        child_map = _children(tokens)
        cc_indices = [
            child for child in child_map.get(index, [])
            if str(tokens[child].get("dep") or "") == "cc"
        ]
        if not cc_indices:
            cc_indices = [
                child for child in child_map.get(head, [])
                if str(tokens[child].get("dep") or "") == "cc"
                and min(head, index) <= child <= max(head, index)
            ]
        cc = _token_lemma(tokens[cc_indices[0]]) if cc_indices else ""
        has_neither = any(
            _token_lemma(tokens[position]) == "neither"
            for position in range(min(head, index), max(head, index) + 1)
        )
        if cc == "and":
            operator = "AND"
        elif cc == "or":
            # In regulatory English, "either ... or" is not XOR unless
            # exclusivity is stated separately.
            operator = "OR"
        elif cc == "nor" or has_neither:
            operator = "NOR"
        elif cc == "andor":
            # spaCy tokeniseerib "and/or" ühe CCONJ-tokenina; _token_lemma
            # normaliseerib selle kujule "andor". Konnektor IS parser-
            # established -- operaatori sõnastikust puuduv väärtus ei tohi
            # koordinatsiooni UNKNOWN-iks muuta.
            operator = "AND_OR"
        else:
            operator = "UNKNOWN"
        entries.append({
            "scope": scope,
            "operator": operator,
            "members": [_token_lemma(tokens[head]), _token_lemma(token)],
            "positions": [[sentence_index, head], [sentence_index, index]],
            "connector": cc,
            "status": "parsed" if cc_indices else "unresolved",
        })
    return entries


def _without_dangling_coordination_connectors(
    groups: list[dict], positions: Iterable[tuple[int, int]],
) -> set[tuple[int, int]]:
    """Remove a CC whose corresponding conjunct is outside selected scope."""
    selected = set(positions)
    result = set(selected)
    for sentence_index, index in sorted(selected):
        if not (0 <= sentence_index < len(groups)):
            continue
        tokens = groups[sentence_index]["tokens"]
        if not (0 <= index < len(tokens)):
            continue
        token = tokens[index]
        if str(token.get("dep") or "") != "cc":
            continue
        head = token.get("head")
        if not isinstance(head, int):
            continue
        if str(tokens[head].get("dep") or "") == "conj":
            conjunct = head
        else:
            following = [
                candidate for candidate, item in enumerate(tokens)
                if candidate > index
                and str(item.get("dep") or "") == "conj"
                and item.get("head") == head
            ]
            conjunct = min(following, default=None)
        if conjunct is not None and (sentence_index, conjunct) not in selected:
            result.discard((sentence_index, index))
    return result


def _coordination_fallback(text: str, scope: str) -> list[dict[str, Any]]:
    entries = []
    normalized = str(text or "").casefold()
    occupied: list[tuple[int, int]] = []
    # "and/or" on üks konnektor, mitte kaks eraldi koordinatsiooni; ilma
    # eraldi käsituseta annaks leksikaalne skann nii AND- kui OR-kande.
    for match in re.finditer(r"\band\s*/\s*or\b", normalized):
        occupied.append((match.start(), match.end()))
        entries.append({
            "scope": scope,
            "operator": "AND_OR",
            "members": [],
            "positions": [],
            "connector": "and/or",
            "status": "lexical_fallback",
        })
    for match in re.finditer(r"\b(and|or|nor)\b", normalized):
        if any(start <= match.start() < end for start, end in occupied):
            continue
        connector = match.group(1)
        if connector == "or" and re.match(
                r"\s*(?:less|more|fewer|greater|higher|lower|earlier|later)\b",
                normalized[match.end():]):
            # "12 months or less" — võrdlusidiom, mitte koordinatsioon;
            # komparaatorid käsitleb comparators-väli.
            continue
        operator = {"and": "AND", "or": "OR", "nor": "NOR"}[connector]
        if connector == "or" and re.search(
                r"\bneither\b[^.;]{0,120}\bnor\b", normalized):
            operator = "NOR"
        entries.append({
            "scope": scope,
            "operator": operator,
            "members": [],
            "positions": [],
            "connector": connector,
            "status": "lexical_fallback",
        })
    return entries


def _augment_coordination_evidence(
    entries: Iterable[dict], text: str, scope: str,
) -> list[dict[str, Any]]:
    """Add lexical evidence only for operator types absent from the parse."""
    result = list(entries)
    known = {str(entry.get("operator") or "UNKNOWN") for entry in result}
    for entry in _coordination_fallback(text, scope):
        if entry["operator"] not in known:
            result.append(entry)
            known.add(entry["operator"])
    return result


_NUMBER_PATTERN = r"\d+(?:,\d{3})*(?:\.\d+)?"
_UNIT_PATTERN = r"(?:%|[A-Za-z][A-Za-z0-9%/_-]*)"
_COMPARATOR_END = r"(?=\s|[.,;:)\]}]|$)"
_COMPARATOR_PATTERNS = (
    ("BETWEEN", re.compile(
        rf"\bbetween\s+(?P<value>{_NUMBER_PATTERN})\s+and\s+"
        rf"(?P<upper>{_NUMBER_PATTERN})(?:\s*(?P<unit>{_UNIT_PATTERN}))?"
        rf"{_COMPARATOR_END}",
        re.IGNORECASE,
    )),
    ("LE", re.compile(
        rf"\b(?:no\s+more\s+than|not\s+more\s+than|at\s+most|"
        rf"does\s+not\s+exceed|must\s+not\s+exceed)\s+"
        rf"(?P<value>{_NUMBER_PATTERN})(?:\s*(?P<unit>{_UNIT_PATTERN}))?"
        rf"{_COMPARATOR_END}",
        re.IGNORECASE,
    )),
    ("GE", re.compile(
        rf"\b(?:at\s+least|no\s+less\s+than|not\s+less\s+than)\s+"
        rf"(?P<value>{_NUMBER_PATTERN})(?:\s*(?P<unit>{_UNIT_PATTERN}))?"
        rf"{_COMPARATOR_END}",
        re.IGNORECASE,
    )),
    ("GT", re.compile(
        rf"\b(?:more\s+than|greater\s+than|exceeds?)\s+"
        rf"(?P<value>{_NUMBER_PATTERN})(?:\s*(?P<unit>{_UNIT_PATTERN}))?"
        rf"{_COMPARATOR_END}",
        re.IGNORECASE,
    )),
    ("LT", re.compile(
        rf"\b(?:less\s+than|fewer\s+than|below)\s+"
        rf"(?P<value>{_NUMBER_PATTERN})(?:\s*(?P<unit>{_UNIT_PATTERN}))?"
        rf"{_COMPARATOR_END}",
        re.IGNORECASE,
    )),
    ("EQ", re.compile(
        rf"\b(?:exactly|equal\s+to)\s+"
        rf"(?P<value>{_NUMBER_PATTERN})(?:\s*(?P<unit>{_UNIT_PATTERN}))?"
        rf"{_COMPARATOR_END}",
        re.IGNORECASE,
    )),
)


def _normalize_number(value: Any) -> str:
    return str(value or "").replace(",", "").strip()


def _comparator_signature(text: str, scope: str) -> list[dict[str, str]]:
    entries = []
    occupied: list[tuple[int, int]] = []
    for operator, pattern in _COMPARATOR_PATTERNS:
        for match in pattern.finditer(str(text or "")):
            if any(start < match.end() and match.start() < end
                   for start, end in occupied):
                continue
            occupied.append((match.start(), match.end()))
            entries.append({
                "scope": scope,
                "operator": operator,
                "value": _normalize_number(match.groupdict().get("value")),
                "upper": _normalize_number(match.groupdict().get("upper")),
                "unit": str(match.groupdict().get("unit") or "").casefold(),
                "expression": match.group(0),
            })
    return sorted(entries, key=lambda item: (
        item["scope"], item["operator"], item["value"], item["upper"], item["unit"]
    ))


_TIME_UNIT_PATTERN = (
    r"seconds?|minutes?|hours?|days?|weeks?|months?|years?|"
    r"business\s+days?|calendar\s+days?"
)
_TEMPORAL_DURATION_PATTERNS = (
    ("DURATION_GE", re.compile(
        rf"\bfor\s+(?:at\s+least|no\s+less\s+than)\s+"
        rf"(?P<value>{_NUMBER_PATTERN})\s*(?P<unit>{_TIME_UNIT_PATTERN})\b",
        re.IGNORECASE,
    )),
    ("DURATION_LE", re.compile(
        rf"\bfor\s+(?:at\s+most|no\s+more\s+than)\s+"
        rf"(?P<value>{_NUMBER_PATTERN})\s*(?P<unit>{_TIME_UNIT_PATTERN})\b",
        re.IGNORECASE,
    )),
    ("DURATION_GT", re.compile(
        rf"\bfor\s+more\s+than\s+(?P<value>{_NUMBER_PATTERN})\s*"
        rf"(?P<unit>{_TIME_UNIT_PATTERN})\b", re.IGNORECASE,
    )),
    ("DURATION_LT", re.compile(
        rf"\bfor\s+less\s+than\s+(?P<value>{_NUMBER_PATTERN})\s*"
        rf"(?P<unit>{_TIME_UNIT_PATTERN})\b", re.IGNORECASE,
    )),
    ("DURATION_EQ", re.compile(
        rf"\bfor\s+(?:exactly\s+)?(?P<value>{_NUMBER_PATTERN})\s*"
        rf"(?P<unit>{_TIME_UNIT_PATTERN})\b", re.IGNORECASE,
    )),
    ("WITHIN", re.compile(
        rf"\bwithin\s+(?P<value>{_NUMBER_PATTERN})\s*"
        rf"(?P<unit>{_TIME_UNIT_PATTERN})\b", re.IGNORECASE,
    )),
    ("NO_LATER_THAN", re.compile(
        rf"\bno\s+later\s+than\s+(?P<value>{_NUMBER_PATTERN})\s*"
        rf"(?P<unit>{_TIME_UNIT_PATTERN})\b", re.IGNORECASE,
    )),
    ("NO_EARLIER_THAN", re.compile(
        rf"\bno\s+earlier\s+than\s+(?P<value>{_NUMBER_PATTERN})\s*"
        rf"(?P<unit>{_TIME_UNIT_PATTERN})\b", re.IGNORECASE,
    )),
)
_TEMPORAL_RELATION_RE = re.compile(
    r"\b(?P<PRIOR_TO>prior\s+to)|\b(?P<NO_LATER_THAN>no\s+later\s+than)|"
    r"\b(?P<NO_EARLIER_THAN>no\s+earlier\s+than)|"
    r"\b(?P<BEFORE>before)|\b(?P<AFTER>after)|\b(?P<UNTIL>until)|"
    r"\b(?P<WITHIN>within)|\b(?P<DURING>during)|\b(?P<SINCE>since)\b",
    re.IGNORECASE,
)


def _normalize_time_unit(value: Any) -> str:
    unit = " ".join(str(value or "").casefold().split())
    if unit.endswith("s"):
        unit = unit[:-1]
    return unit


def _temporal_signature(text: str, scope: str) -> list[dict[str, str]]:
    """Normalize explicit temporal relations without resolving calendar time."""
    value = str(text or "")
    entries = []
    occupied: list[tuple[int, int]] = []
    for operator, pattern in _TEMPORAL_DURATION_PATTERNS:
        for match in pattern.finditer(value):
            occupied.append((match.start(), match.end()))
            entries.append({
                "scope": scope,
                "operator": operator,
                "value": _normalize_number(match.groupdict().get("value")),
                "unit": _normalize_time_unit(match.groupdict().get("unit")),
                "expression": match.group(0),
                "status": "parsed",
            })
    aliases = {"PRIOR_TO": "BEFORE"}
    for match in _TEMPORAL_RELATION_RE.finditer(value):
        if any(start <= match.start() < end for start, end in occupied):
            continue
        named = next(
            (name for name, matched in match.groupdict().items() if matched),
            "UNKNOWN",
        )
        entries.append({
            "scope": scope,
            "operator": aliases.get(named, named),
            "value": "",
            "unit": "",
            "expression": match.group(0),
            "status": "parsed" if named != "UNKNOWN" else "unresolved",
        })
    return sorted(entries, key=lambda item: (
        item["scope"], item["operator"], item["value"], item["unit"]
    ))


def _temporal_keys(
    entries: Iterable[dict],
) -> list[tuple[str, str, str, str]]:
    return sorted((
        str(entry.get("scope") or ""),
        str(entry.get("operator") or ""),
        str(entry.get("value") or ""),
        str(entry.get("unit") or ""),
    ) for entry in entries)


def _coordination_keys(entries: Iterable[dict]) -> list[str]:
    """Koordinatsiooni identiteet: AINULT operaator, ilma komponendi ja korduseta.

    Kaks põhjust. Esiteks sama, mis piirava täiendi juures: sama koordinatsioon
    võib allika parsimisel jääda tingimuse ulatusse ja reeglis sattuda
    tegevusse, ilma et AND/OR-suhe muutuks.

    Teiseks ei identifitseeri võti ühtegi konkreetset koordinatsiooni - liikmed
    ei ole selles - mistõttu korduste lugemine oli mõttetu: kaks eri AND-i
    tegevuses annavad mõlemad sama võtme ja allika üks AND andis "changed"
    ainult sellepärast, et reegli poolel oli neid kaks.

    Väli tuvastab seetõttu ainult operaatoriliigi muutuse või kadumise. Liikmete
    tasandi võrdlust ei ole implementeeritud ja seda ei tohi sellest väljast
    välja lugeda.
    """
    entries = list(entries)
    # An unresolved parser entry has no stable operator.  A lexical fallback
    # still exposes an explicit connector in the candidate text; comparison
    # decides separately whether that evidence is sufficient for the side on
    # which it occurs.
    if any(str(entry.get("status") or "") == "unresolved"
           for entry in entries):
        return ["UNKNOWN"]
    return sorted({str(entry.get("operator") or "UNKNOWN") for entry in entries})


def _coordination_scope_keys(
    entries: Iterable[dict],
) -> list[tuple[str, str, tuple[str, ...]]]:
    """Return coordination identity including scope and coordinated members.

    ``_coordination_keys`` intentionally remains operator-only for legacy
    summaries.  This stricter key is used by D3: changing ``inspect and
    record`` to ``inspect and report`` is a semantic change even when the
    connector itself stays ``AND``.
    """
    result = []
    for entry in entries:
        status = str(entry.get("status") or "")
        members = tuple(sorted(
            _predicate_key(member)
            for member in entry.get("members") or []
            if _predicate_key(member)
        ))
        if status in {"unresolved", "lexical_fallback"} or not members:
            result.append(("UNKNOWN", "UNKNOWN", ()))
            continue
        result.append((
            str(entry.get("scope") or ""),
            str(entry.get("operator") or "UNKNOWN"),
            members,
        ))
    return sorted(result)


def _dedupe_coordination_entries(entries: Iterable[dict]) -> list[dict]:
    """Eemalda sama koordinatsiooni duplikaadid, mis tekivad kattuvatest
    skoopidest (nt sama subjekti-koordinatsioon leitakse nii agent- kui
    action-skoobis, kui asukohad on unionitud). Samade positsioonidega
    kanne on s6na-s6nalt sama koordinatsiooni-eksemplar. Positsioonideta
    (leksikaalsed fallback-)kanded j2etakse alles, sest neid ei saa
    positsiooni põhjal samastada.
    """
    result = []
    seen = set()
    for entry in entries:
        positions = tuple(
            tuple(position) for position in entry.get("positions") or []
        )
        if positions:
            key = (
                str(entry.get("status") or ""),
                str(entry.get("operator") or ""),
                tuple(sorted(
                    member for member in entry.get("members") or [] if member
                )),
                positions,
            )
            if key in seen:
                continue
            seen.add(key)
        result.append(entry)
    return result


def _coordination_identity_keys(
    entries: Iterable[dict],
) -> list[tuple[str, str, tuple[str, ...]]]:
    """Muudatuse-tuvastuse identiteet: staatus + operaator + liikmed.

    Komponendi skoobisilt ("agent"/"condition"/"action") ja sünteetilised
    fallback-skobid ("canonical"/"components") jäävad välja: küsimus on,
    kas ekstraktsioon koordinatsiooni MUUTIS, mitte kus komponendipiir asub
    (komponentide rolle võrdlevad eraldi väljad). Kui allika ja reegli
    parseri-tõendid on nende võtmete põhjal identsed, ei saa ekstraktsioon
    olla koordinatsiooni muutnud, isegi kui parser üksiku kande konnektori
    lahendamata jättis.
    """
    result = []
    for entry in entries:
        members = tuple(sorted(
            _predicate_key(member)
            for member in entry.get("members") or []
            if _predicate_key(member)
        ))
        result.append((
            str(entry.get("status") or ""),
            str(entry.get("operator") or "UNKNOWN"),
            members,
        ))
    return sorted(result)


_BOUND_QUANTIFIERS = {
    "all", "any", "both", "each", "either", "every", "neither", "no",
}


def _quantifier_bindings(
    groups: list[dict], positions: Iterable[tuple[int, int]], scope: str,
) -> list[dict[str, Any]]:
    selected = set(positions)
    bindings = []
    for sentence_index, index in sorted(selected):
        if not (0 <= sentence_index < len(groups)):
            continue
        tokens = groups[sentence_index]["tokens"]
        if not (0 <= index < len(tokens)):
            continue
        token = tokens[index]
        quantifier = _token_lemma(token)
        if quantifier not in _BOUND_QUANTIFIERS:
            continue
        head = token.get("head")
        seen = {index}
        while (isinstance(head, int) and 0 <= head < len(tokens)
               and head not in seen and (sentence_index, head) in selected):
            seen.add(head)
            head_token = tokens[head]
            if str(head_token.get("pos") or "") in {"NOUN", "PROPN", "PRON"}:
                break
            next_head = head_token.get("head")
            if next_head == head:
                break
            head = next_head
        entity_head = ""
        if (isinstance(head, int) and 0 <= head < len(tokens)
                and (sentence_index, head) in selected
                and str(tokens[head].get("pos") or "") in {"NOUN", "PROPN", "PRON"}):
            entity_head = _token_lemma(tokens[head])
        bindings.append({
            "scope": scope,
            "quantifier": quantifier,
            "entity_head": entity_head,
            "status": "bound" if entity_head else "unresolved",
            "position": [sentence_index, index],
            **({"entity_position": [sentence_index, head]} if entity_head else {}),
        })
    return bindings


def _quantifier_binding_keys(
    entries: Iterable[dict],
) -> list[tuple[str, str, str]]:
    return sorted((
        str(entry.get("scope") or ""),
        str(entry.get("quantifier") or ""),
        str(entry.get("entity_head") or ""),
    ) for entry in entries)


_RESTRICTIVE_MODIFIER_DEPS = {
    "amod", "compound", "poss", "acl", "relcl", "nmod", "prep",
}
_RESTRICTIVE_RELATIONS = {
    "amod": "adjectival",
    "compound": "compound",
    "poss": "possessive",
    "acl": "clausal",
    "relcl": "relative_clause",
    # spaCy's English dependency models use ``prep`` for a prepositional
    # nominal modifier (``operator at the facility``), while UD-style
    # annotations commonly expose the same relation as ``nmod``.  These are
    # protected only when the modifier token is directly attached to a noun.
    "nmod": "nominal_prepositional",
    "prep": "nominal_prepositional",
}


def _modifier_subtree(
    tokens: list[dict], root: int, child_map: dict[int, list[int]],
) -> set[int]:
    """Return the semantic part of one noun modifier without crossing clauses."""
    selected = {root}
    pending = [root]
    while pending:
        parent = pending.pop()
        for child in child_map.get(parent, []):
            dep = str(tokens[child].get("dep") or "")
            if dep == "punct" or child in selected:
                continue
            # A clause coordinated with a relative/participial modifier is part
            # of that same restriction.  Other clause boundaries are not.
            if (str(tokens[child].get("pos") or "") in {"VERB", "AUX"}
                    and dep in _PREDICATE_DEPS
                    and dep != "conj"):
                continue
            selected.add(child)
            pending.append(child)
    return selected


def _expand_restrictor_scope(
    groups: list[dict], positions: Iterable[tuple[int, int]],
) -> set[tuple[int, int]]:
    """Expand source scope over modifiers governed by an in-scope noun head."""
    expanded = set(positions)
    for sentence_index, index in list(expanded):
        if not (0 <= sentence_index < len(groups)):
            continue
        tokens = groups[sentence_index]["tokens"]
        if not (0 <= index < len(tokens)):
            continue
        child_map = _children(tokens)
        for child in child_map.get(index, []):
            if str(tokens[child].get("dep") or "") not in _RESTRICTIVE_MODIFIER_DEPS:
                continue
            # ``prep`` is also used for a preposed adjunct attached to a
            # predicate (``As per the EPA rules, ...``).  It is a nominal
            # restrictor only when its governing token is itself nominal;
            # otherwise expanding it would pull a background citation into
            # the action scope.
            if (str(tokens[child].get("dep") or "") in {"prep", "nmod"}
                    and str(tokens[index].get("pos") or "") not in {
                        "NOUN", "PROPN", "PRON"
                    }):
                continue
            expanded.update(
                (sentence_index, member)
                for member in _modifier_subtree(tokens, child, child_map)
            )
    return expanded


def _restrictive_modifier_signature(
    groups: list[dict], positions: Iterable[tuple[int, int]], scope: str,
) -> list[dict[str, Any]]:
    selected = set(positions)
    entries = []
    for sentence_index, index in sorted(selected):
        if not (0 <= sentence_index < len(groups)):
            continue
        tokens = groups[sentence_index]["tokens"]
        if not (0 <= index < len(tokens)):
            continue
        token = tokens[index]
        dep = str(token.get("dep") or "")
        if dep not in _RESTRICTIVE_MODIFIER_DEPS:
            continue
        head = token.get("head")
        if (not isinstance(head, int) or not (0 <= head < len(tokens))
                or (sentence_index, head) not in selected
                or str(tokens[head].get("pos") or "") not in {
                    "NOUN", "PROPN", "PRON"
                }):
            continue
        child_map = _children(tokens)
        expected = _modifier_subtree(tokens, index, child_map)
        represented = expected.intersection({
            member for sent, member in selected if sent == sentence_index
        })
        content = [
            member for member in sorted(represented)
            if (str(tokens[member].get("pos") or "") in _CONTENT_POS
                or str(tokens[member].get("dep") or "") == "neg")
        ]
        value = " ".join(
            _token_lemma(tokens[member]) for member in content
            if _token_lemma(tokens[member])
        )
        if (os.environ.get("RULE_RISK_CU_RMOD_PUNCT", "1") == "1"
                and not value):
            # iter23 fixCU3a: sisus6nadeta taienditoken (sidekriips
            # 'macro-economic' vahel, '>25' v6i '§77022' sumbol) ei kanna
            # piirava t2iendi semantikat -- tema 'value' on tuhi ja kirje
            # l2heks alati unresolved-olekusse, blokeerides terve
            # restrictive_modifiers v2lja, ilma et kadunud sisu oleks
            # v6imalik tuvastada. Valvur RULE_RISK_CU_RMOD_PUNCT=0.
            continue
        entries.append({
            "scope": scope,
            "entity_head": _token_lemma(tokens[head]),
            "relation": _RESTRICTIVE_RELATIONS[dep],
            "value": value,
            "status": (
                "bound" if value and represented == expected else "unresolved"
            ),
            "modifier_position": [sentence_index, index],
            "entity_position": [sentence_index, head],
            "positions": [[sentence_index, member] for member in sorted(represented)],
        })
    return entries


def _restrictive_modifier_keys(
    entries: Iterable[dict],
) -> list[tuple[str, str, str]]:
    """Piirava täiendi identiteet ILMA komponendi nimeta.

    Väli vastab küsimusele "kas piirav täiend kadus või muutus", mitte "kas ta
    jäi samasse komponenti". Sama nimisõnafraas, mis allika parsimisel jääb
    tegevuse ulatusse, saab reeglis õigustatult agendiks; komponentide
    ümberjaotus ongi ekstraktsiooni sisu. Kui `scope` on võtmes, annab iga
    selline ümberkorraldus tulemuse "changed", kuigi täiendi sisu on identne.

    `entity_head` jääb võtmesse, nii et vale entiteedi külge seotud täiend
    annab endiselt lipu. Komponendi nimi on tõendis alles, sest
    `_comparison_field` saab tervikkirjed.
    """
    return sorted((
        str(entry.get("entity_head") or ""),
        str(entry.get("relation") or ""),
        str(entry.get("value") or ""),
    ) for entry in entries)


def _missing_restrictive_modifier_keys(
    source_entries: Iterable[dict], rule_entries: Iterable[dict],
) -> list[tuple[str, str, str]]:
    """Return source restrictor occurrences not represented by components.

    Preservation is directional: extraction may retain material outside the
    canonical source scope, but every protected source restrictor must remain.
    Counter subtraction preserves occurrence identity well enough to detect a
    dropped modifier when an identical modifier also occurs elsewhere.
    """
    source = Counter(_restrictive_modifier_keys(
        _deduplicate_modifier_occurrences(source_entries)
    ))
    rule = Counter(_restrictive_modifier_keys(
        _deduplicate_modifier_occurrences(rule_entries)
    ))
    return sorted((source - rule).elements())


def _deduplicate_modifier_occurrences(entries: Iterable[dict]) -> list[dict]:
    """Collapse one source token repeated through overlapping component scopes."""
    unique: dict[tuple[Any, ...], dict] = {}
    unpositioned = 0
    for entry in entries:
        position = entry.get("modifier_position")
        if isinstance(position, list) and len(position) == 2:
            identity = (position[0], position[1])
        else:
            identity = ("unpositioned", unpositioned)
            unpositioned += 1
        unique.setdefault(identity, entry)
    return list(unique.values())


def _noun_scope_signature(
    groups: list[dict], positions: Iterable[tuple[int, int]], scope: str,
) -> list[dict[str, Any]]:
    """Collect role-bound common nouns represented in one semantic scope."""
    argument_deps = {
        "nsubj", "nsubjpass", "obj", "dobj", "iobj", "dative", "pobj",
        "attr", "oprd",
    }
    entries = []
    for sentence_index, index in sorted(set(positions)):
        if not (0 <= sentence_index < len(groups)):
            continue
        tokens = groups[sentence_index]["tokens"]
        if not (0 <= index < len(tokens)):
            continue
        token = tokens[index]
        dep = str(token.get("dep") or "")
        if str(token.get("pos") or "") != "NOUN" or dep not in argument_deps:
            continue
        lemma = _token_lemma(token)
        if not lemma:
            continue
        if dep in {"nsubj", "nsubjpass"}:
            binding = "subject"
        elif dep in {"obj", "dobj", "iobj", "dative"}:
            binding = "object"
        elif dep == "pobj":
            head = token.get("head")
            head_lemma = (
                _token_lemma(tokens[head])
                if isinstance(head, int) and 0 <= head < len(tokens) else ""
            )
            binding = f"prep:{head_lemma}"
        else:
            binding = "complement"
        entries.append({
            "scope": scope,
            "lemma": lemma,
            "binding": binding,
            "position": [sentence_index, index],
        })
    return entries


@lru_cache(maxsize=4096)
def _noun_hypernym_evidence(specific: str, general: str) -> dict[str, Any]:
    """Return deterministic WordNet evidence for specific -> general.

    A relation is ``certain`` only when every noun sense of the specific lemma
    reaches at least one noun sense of the general lemma through a hypernym
    path. Partial sense agreement is retained as review evidence rather than a
    semantic-failure decision.
    """
    specific = _unit(specific)
    general = _unit(general)
    if not specific or not general or specific == general:
        return {"status": "none", "specific": specific, "general": general}
    try:
        specific_synsets = tuple(_wn.synsets(specific, pos=_wn.NOUN))
        general_synsets = set(_wn.synsets(general, pos=_wn.NOUN))
    except LookupError:
        return {
            "status": "unavailable", "specific": specific,
            "general": general, "paths": [],
        }
    if not specific_synsets or not general_synsets:
        return {"status": "none", "specific": specific, "general": general}

    paths = []
    supported_senses = set()
    for synset in specific_synsets:
        for ancestor in synset.closure(lambda item: item.hypernyms()):
            if ancestor not in general_synsets:
                continue
            distance = synset.shortest_path_distance(ancestor)
            if distance is None or distance > 2:
                continue
            paths.append({
                "specific_synset": synset.name(),
                "general_synset": ancestor.name(),
                "distance": distance,
            })
            supported_senses.add(synset.name())
    if not paths:
        return {"status": "none", "specific": specific, "general": general}
    return {
        "status": (
            "certain" if len(supported_senses) == len(specific_synsets)
            else "sense_ambiguous"
        ),
        "specific": specific,
        "general": general,
        "supported_senses": len(supported_senses),
        "total_specific_senses": len(specific_synsets),
        "paths": sorted(
            paths,
            key=lambda item: (
                item["distance"] if item["distance"] is not None else 999,
                item["specific_synset"], item["general_synset"],
            ),
        ),
    }


def _compare_noun_scope(
    source_entries: Iterable[dict], rule_entries: Iterable[dict],
) -> dict[str, Any]:
    """Detect directional noun generalization or specialization by scope."""
    source = list(source_entries)
    rule = list(rule_entries)
    source_keys = {
        (str(item.get("scope") or ""), str(item.get("lemma") or ""))
        for item in source
    }
    rule_keys = {
        (str(item.get("scope") or ""), str(item.get("lemma") or ""))
        for item in rule
    }
    # Repeated mentions do not create separate semantic types. Also do not
    # infer lexical narrowing merely because extraction legitimately moves a
    # retained noun from source action scope into a dedicated component.
    rule_lemmas = {lemma for _, lemma in rule_keys}
    missing = sorted(
        (scope, lemma) for scope, lemma in source_keys
        if lemma not in rule_lemmas
    )
    if not missing:
        return {"status": "preserved", "changes": [], "ambiguous": []}

    rule_by_scope: dict[str, set[tuple[str, str]]] = defaultdict(set)
    for item in rule:
        scope = str(item.get("scope") or "")
        lemma = str(item.get("lemma") or "")
        binding = str(item.get("binding") or "")
        rule_by_scope[scope].add((lemma, binding))

    changes = []
    ambiguous = []
    for scope, source_lemma in missing:
        source_bindings = {
            str(item.get("binding") or "") for item in source
            if str(item.get("scope") or "") == scope
            and str(item.get("lemma") or "") == source_lemma
        }
        candidates = []
        for rule_lemma, rule_binding in sorted(rule_by_scope.get(scope, set())):
            if source_bindings and rule_binding not in source_bindings:
                continue
            broader = _noun_hypernym_evidence(source_lemma, rule_lemma)
            narrower = _noun_hypernym_evidence(rule_lemma, source_lemma)
            if broader.get("status") not in {"none", "unavailable"}:
                candidates.append({
                    "scope": scope,
                    "direction": "generalized",
                    "source_lemma": source_lemma,
                    "rule_lemma": rule_lemma,
                    "binding": rule_binding,
                    "evidence": broader,
                })
            if narrower.get("status") not in {"none", "unavailable"}:
                candidates.append({
                    "scope": scope,
                    "direction": "specialized",
                    "source_lemma": source_lemma,
                    "rule_lemma": rule_lemma,
                    "binding": rule_binding,
                    "evidence": narrower,
                })
        certain = [
            item for item in candidates
            if item["evidence"].get("status") == "certain"
        ]
        if len(certain) == 1:
            changes.append(certain[0])
        elif candidates:
            ambiguous.extend(candidates)

    if changes:
        return {"status": "changed", "changes": changes, "ambiguous": ambiguous}
    if ambiguous:
        return {"status": "unresolved", "changes": [], "ambiguous": ambiguous}
    return {"status": "not_applicable", "changes": [], "ambiguous": []}


def _comparator_keys(entries: Iterable[dict]) -> list[tuple[str, str, str, str, str]]:
    return sorted((
        str(entry.get("scope") or ""),
        str(entry.get("operator") or ""),
        str(entry.get("value") or ""),
        str(entry.get("upper") or ""),
        str(entry.get("unit") or ""),
    ) for entry in entries)


def _component_frames(deontic: dict, key: str) -> tuple[str, list[dict]]:
    semantics = _entry(deontic, key).get("semantics")
    if not isinstance(semantics, dict):
        return "unresolved", []
    frames = semantics.get("predicates")
    return str(semantics.get("status") or "unresolved"), (
        [frame for frame in frames if isinstance(frame, dict)]
        if isinstance(frames, list) else []
    )


def _children(tokens: list[dict]) -> dict[int, list[int]]:
    result: dict[int, list[int]] = defaultdict(list)
    for index, token in enumerate(tokens):
        head = token.get("head")
        if isinstance(head, int) and 0 <= head < len(tokens) and head != index:
            result[head].append(index)
    return result


def _dependency_depth(tokens: list[dict], index: int) -> int:
    depth = 0
    seen = set()
    while 0 <= index < len(tokens) and index not in seen:
        seen.add(index)
        head = tokens[index].get("head")
        if not isinstance(head, int) or head == index or not (0 <= head < len(tokens)):
            break
        depth += 1
        index = head
    return depth


def _descendants(root: int, child_map: dict[int, list[int]]) -> set[int]:
    selected = {root}
    pending = [root]
    while pending:
        parent = pending.pop()
        for child in child_map.get(parent, []):
            if child not in selected:
                selected.add(child)
                pending.append(child)
    return selected


def _bounded_action_descendants(
    root: int,
    tokens: list[dict],
    child_map: dict[int, list[int]],
    action_predicates: set[int],
) -> set[int]:
    """Return one action clause without unrelated clausal dependants.

    Parsers sometimes attach an earlier semicolon-separated clause as ``ccomp``
    below the later modal predicate.  Descending through that branch makes
    unrelated numbers and entities look omitted from an otherwise faithful
    rule.  Coordinated and selected carrier complements remain in scope.
    """
    selected = {root}
    pending = [root]
    while pending:
        parent = pending.pop()
        for child in child_map.get(parent, []):
            if child in selected:
                continue
            dep = str(tokens[child].get("dep") or "")
            pos = str(tokens[child].get("pos") or "")
            if (pos in {"VERB", "AUX"} and dep in _PREDICATE_DEPS
                    and child not in action_predicates):
                continue
            selected.add(child)
            pending.append(child)
    return selected


def _frame_positions(deontic: dict, components: Iterable[str]) -> set[tuple[int, int]]:
    result = set()
    for component in components:
        _, frames = _component_frames(deontic, component)
        for frame in frames:
            sentence_index = frame.get("sentence_index")
            token_index = frame.get("token_index")
            if isinstance(sentence_index, int) and isinstance(token_index, int):
                result.add((sentence_index, token_index))
    return result


def _source_modality(
    source: str,
    method: str,
    rule_type: str,
) -> dict:
    """Infer normative force directly from source wording and sentence mood."""
    text = " ".join(str(source or "").casefold().replace("’", "'").split())
    if rule_type == "constitutive":
        return {"value": "constitutive", "status": "explicit", "anchors": []}

    patterns = (
        ("exemption", r"\b(?:need\s+not|(?:does|do|did|would|will)\s+not\s+(?:need|have)\s+to|"
                      r"(?:is|are|was|were)\s+not\s+required(?:\s+to)?|"
                      r"(?:is|are|was|were)\s+exempt(?:ed)?\s+from)\b"),
        ("prohibition", r"\b(?:must\s+not|shall\s+not|may\s+not|cannot|can't|"
                       r"(?:is|are|was|were)\s+(?:prohibited|forbidden)\s+from|"
                       r"prohibits?|forbids?)\b"),
        ("obligation", r"\b(?:must(?!\s+not\b)|shall(?!\s+not\b)|(?<!not\s)has\s+to|(?<!not\s)have\s+to|(?<!not\s)had\s+to|"
                       r"(?<!not\s)need(?:s|ed)?\s+to|"
                       r"(?:is|are|was|were)\s+responsible\s+for|"
                       r"(?:is|are|was|were)\s+required\s+to|requires?|"
                       # iter20 fixMF2a: 'is obligated to' on lemma 'obligate'
                       # passiiv -- sama kohustus-vihje perekond.
                       r"(?:is|are|was|were)\s+obligated\s+to|"
                       r"(?<!not\s)required|obligates?|obligating)\b"),
        ("recommendation", r"\b(?:should|(?:is|are|was|were)\s+encouraged\s+to)\b"),
        ("permission", r"\b(?:may(?!\s+not\b)|"
                       r"(?:is|are|was|were)\s+(?:permitted|allowed|authorized|eligible)\s+to)\b"),
    )
    if os.environ.get("RULE_RISK_RECOMMEND_MODALITY", "1") == "1":
        # iter20 fixMF2b: aktiivne 'X recommend(s) (that) Y ...' ja passiivne
        # 'is/are recommended to' on soovituse otsene leksikaalne markker --
        # extractor loeb need modalless_obligation-meetodiga juba determinist-
        # likult 'should'-reegliks. Paljadeks osaladverbidena ('recommended
        # practices') ei loeta: noutav on tegusonavorm voi be-passiiv + to.
        # Valvur RULE_RISK_RECOMMEND_MODALITY=0.
        patterns = patterns + ((
            "recommendation",
            r"\b(?:recommends?|(?:is|are|was|were)\s+recommended\s+to)\b",
        ),)
    matches = []
    for value, pattern in patterns:
        found = re.search(pattern, text)
        if found:
            matches.append((value, found.group(0)))
    distinct = list(dict.fromkeys(value for value, _ in matches))
    if len(distinct) == 1:
        return {
            "value": distinct[0],
            "status": "explicit",
            "anchors": [anchor for _, anchor in matches],
        }
    if len(distinct) > 1:
        return {
            "value": "ambiguous",
            "status": "ambiguous",
            "anchors": [anchor for _, anchor in matches],
            "candidates": distinct,
        }

    if method == "operational_signal":
        value = "prohibition" if re.search(
            r"\b(?:never|(?:please\s+)?do\s+not|don't)\b", text
        ) else "obligation"
        return {"value": value, "status": "implicit", "anchors": []}
    if method in {"explicit_conditional", "postposed_conditional",
                  "heading_conditional"}:
        return {
            "value": "explicit_conditional",
            "status": "structural",
            "anchors": [],
        }
    return {"value": "unknown", "status": "unresolved", "anchors": []}


def _source_modality_from_structure(
    groups: list[dict],
    action_positions: set[tuple[int, int]],
    source: str,
    method: str,
    rule_type: str,
    action_text: str = "",
) -> dict:
    if rule_type == "constitutive":
        return _source_modality(source, method, rule_type)
    candidates = []
    anchors = []
    for sentence_index, index in sorted(action_positions):
        tokens = groups[sentence_index]["tokens"]
        child_map = _children(tokens)
        negated = any(
            str(tokens[child].get("dep") or "") == "neg"
            for child in child_map.get(index, [])
        )
        for child in child_map.get(index, []):
            token = tokens[child]
            if str(token.get("pos") or "") != "AUX":
                continue
            lemma = _token_lemma(token)
            if lemma not in {"must", "shall", "should", "may"}:
                continue
            anchors.append(str(token.get("text") or lemma))
            if lemma in {"must", "shall", "may"} and negated:
                candidates.append("prohibition")
            elif lemma in {"must", "shall"}:
                candidates.append("obligation")
            elif lemma == "should":
                candidates.append("recommendation")
            elif lemma == "may":
                candidates.append("permission")
    distinct = list(dict.fromkeys(candidates))
    if len(distinct) == 1:
        return {"value": distinct[0], "status": "explicit", "anchors": anchors}
    if len(distinct) > 1:
        return {
            "value": "ambiguous", "status": "ambiguous", "anchors": anchors,
            "candidates": distinct,
        }
    if method in {"explicit_conditional", "postposed_conditional",
                  "heading_conditional"}:
        action_modality = _source_modality(action_text, "", rule_type)
        if action_modality.get("value") not in {"unknown", "ambiguous"}:
            return action_modality
        return {
            "value": "explicit_conditional",
            "status": "structural",
            "anchors": [],
        }
    return _source_modality(source, method, rule_type)


def _has_imperative_action_root(
    clause_analysis: dict, groups: list[dict],
) -> bool:
    """Kas valitud klausli tegevuse juur on imperatiiv (subjektita VB-juur).

    'Call 911 if you are in immediate danger.' — järeldus on imperatiiv,
    mis on ise normatiivne signaal (vt ekstraktori imperative-harudel
    normative_trigger_absent eemaldust). 'If you heat ice, it melts.'
    järeldus on kolmanda isiku indikatiiv — ei loeta.
    """
    for position in clause_analysis.get("action_roots") or []:
        if not (isinstance(position, (list, tuple)) and len(position) == 2):
            continue
        sentence_index, index = position
        if not (0 <= sentence_index < len(groups)
                and 0 <= index < len(groups[sentence_index]["tokens"])):
            continue
        tokens = groups[sentence_index]["tokens"]
        token = tokens[index]
        if str(token.get("pos") or "") != "VERB" \
                or str(token.get("tag") or "") != "VB":
            continue
        child_map = _children(tokens)
        has_subject = any(
            str(tokens[child].get("dep") or "") in {"nsubj", "nsubjpass"}
            for child in child_map.get(index, [])
        )
        if not has_subject:
            return True
    return False


def _source_normativity_decision(
    source: str,
    method: str,
    rule_type: str,
    source_modality: dict,
    clause_analysis: dict,
    groups: list[dict],
    action_positions: set[tuple[int, int]],
) -> dict[str, Any]:
    """Combine independent clause evidence into a three-way decision."""
    if rule_type == "constitutive":
        return {
            "decision": "normative",
            "confidence": "high",
            "evidence": ["constitutive_relation"],
        }
    if (method in {"explicit_conditional", "postposed_conditional",
                   "heading_conditional"}
            and str(source_modality.get("value") or "unknown")
            == "explicit_conditional"):
        cue_status = _normative_cue_status(
            source, method, "", "", "explicit_conditional",
        )
        bearer_status = str(
            clause_analysis.get("norm_bearer_status") or "unresolved"
        )
        if cue_status == "absent":
            # iter19 fixAI2: imperatiivne jareldus ('Call 911 if ...') on
            # ise normatiivne signaal -- sama loogika nagu ekstraktori
            # imperatiivi-harudel. Valvur RULE_RISK_IMPERATIVE_NORM=0.
            if (os.environ.get("RULE_RISK_IMPERATIVE_NORM", "1") == "1"
                    and _has_imperative_action_root(clause_analysis, groups)):
                return {
                    "decision": "normative",
                    "confidence": "medium",
                    "evidence": ["imperative_consequent"],
                }
            evidence = ["untyped_conditional_without_deontic_cue"]
            if bearer_status == "rejected":
                return {
                    "decision": "non_normative",
                    "confidence": "high",
                    "evidence": evidence + ["m0_rejected_norm_bearer"],
                }
            return {
                "decision": "review",
                "confidence": "medium",
                "evidence": evidence + ["normative_force_unresolved"],
            }
    if method != "deontic_modal":
        return {
            "decision": "normative",
            "confidence": "medium",
            "evidence": ["method_specific_normative_or_instructional_pattern"],
        }
    evidence = []
    source_lower = str(source or "").casefold()
    if _DESCRIPTIVE_SOURCE_RE.search(source_lower):
        return {
            "decision": "non_normative",
            "confidence": "high",
            "evidence": ["descriptive_source_pattern"],
        }

    modality = str(source_modality.get("value") or "unknown")
    bearer_status = str(
        clause_analysis.get("norm_bearer_status") or "unresolved"
    )

    epistemic_predicates = []
    for sentence_index, index in action_positions:
        if not (0 <= sentence_index < len(groups)
                and 0 <= index < len(groups[sentence_index]["tokens"])):
            continue
        tokens = groups[sentence_index]["tokens"]
        if _predicate_has_epistemic_may_reading(tokens, index, _children(tokens)):
            epistemic_predicates.append(_token_lemma(tokens[index]))
    if epistemic_predicates:
        evidence.append(
            "stative_or_epistemic_predicate:" + ",".join(sorted(set(epistemic_predicates)))
        )
    if bearer_status == "rejected":
        evidence.append("m0_rejected_norm_bearer")
    elif bearer_status == "accepted":
        evidence.append("m0_accepted_norm_bearer")

    has_may_can = bool(re.search(r"\b(?:may|can(?:not|'t)?)\b", source_lower))
    if has_may_can and (
            bearer_status == "rejected" or epistemic_predicates):
        return {
            "decision": "non_normative",
            "confidence": "high" if bearer_status == "rejected" else "medium",
            "evidence": evidence,
        }
    if has_may_can and bearer_status != "accepted":
        return {
            "decision": "review",
            "confidence": "medium",
            "evidence": evidence + ["ambiguous_may_can"],
        }
    if modality in {"unknown", "ambiguous"}:
        return {
            "decision": "review",
            "confidence": "medium",
            "evidence": evidence + [f"modality_{modality}"],
        }
    if modality == "recommendation" and epistemic_predicates:
        # iter23 fixCU5: deskriptiivne should-lugemine ('the mixture should
        # boil' = oodatav k2itumine) eeldab, et subjekt EI SAA olla normi
        # adressaat. Kui klauslil on aktsepteeritud normikandja ('users are
        # encouraged to provide...', 'you should become familiar...'), on
        # should adressaadile suunatud soovitus ja predikaadi staatilisus
        # ei muuda seda. Valvur RULE_RISK_CU_SHOULD_BEARER=0.
        if (os.environ.get("RULE_RISK_CU_SHOULD_BEARER", "1") == "1"
                and bearer_status == "accepted"):
            return {
                "decision": "normative",
                "confidence": "medium",
                "evidence": evidence + ["recommendation_with_accepted_bearer"],
            }
        return {
            "decision": "review",
            "confidence": "medium",
            "evidence": evidence + ["descriptive_should_possible"],
        }
    return {
        "decision": "normative",
        "confidence": "high" if modality not in {"unknown", "ambiguous"} else "medium",
        "evidence": evidence + [f"modality_{modality}"],
    }


# WordNeti lausemallid subjekti elususe järgi. Need on WordNeti enda
# sensepõhised selektsioonipiirangud, mitte meie koostatud loend.
_ANIMATE_SUBJECT_FRAMES = frozenset({
    2, 7, 8, 9, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22,
    24, 25, 26, 27, 28, 29, 30, 31, 32, 33,
})
_INANIMATE_SUBJECT_FRAMES = frozenset({1, 3, 4, 5, 6, 10, 11, 12, 34, 35})


@lru_cache(maxsize=4096)
def _subject_animacy_share(lemma: str) -> float | None:
    """SemCor-kaalutud osakaal verbi sensedest, mis lubavad elusat subjekti.

    Erinevalt ekstraktori väravast (`rule_extractor._verb_admits_agentive_subject`,
    kategooriline „kas üldse lubab") on see ASTMELINE hinnang. Astmeline tõend
    on ekstraktsiooni jaoks liiga mürane — mõõdetult kustutaks see ka päris
    load („You may contact", „Callers may leave a message") — kuid
    ülevaatusse suunava lipu jaoks sobib, sest vale lipp maksab inimese aega,
    mitte kadunud normi.

    Tagastab None, kui verbi WordNetis ei ole või ühelgi sensel pole malle.
    """
    animate = inanimate = 0.0
    for synset in _wn.synsets(lemma, pos="v"):
        lem = next((l for l in synset.lemmas()
                    if l.name().lower() == lemma), None)
        if lem is None:
            continue
        try:
            frames = set(lem.frame_ids())
        except Exception:
            continue
        if not frames:
            continue
        weight = lem.count() + 1          # SemCor + Laplace'i silumine
        if frames & _ANIMATE_SUBJECT_FRAMES:
            animate += weight
        if frames & _INANIMATE_SUBJECT_FRAMES:
            inanimate += weight
    total = animate + inanimate
    if not total:
        return None
    return animate / total


def _aux_chain_modal_lemmas(
    tokens: list[dict], index: int, child_map: dict[int, list[int]],
) -> set[str]:
    """Kogu predikaadi aux/auxpass-ahela modaal-lemmad ('may be sent',
    'may have to be thrown' -- 'may' voib olla 'have' laps)."""
    lemmas: set[str] = set()
    frontier = [index]
    seen = {index}
    for _ in range(3):
        nxt = []
        for node in frontier:
            for child in child_map.get(node, []):
                if child in seen:
                    continue
                if str(tokens[child].get("dep") or "") not in {"aux", "auxpass"}:
                    continue
                seen.add(child)
                lemmas.add(_token_lemma(tokens[child]))
                nxt.append(child)
        frontier = nxt
    return lemmas


def _predicate_has_epistemic_may_reading(
    tokens: list[dict], index: int, child_map: dict[int, list[int]],
) -> bool:
    """Recognize syntax where ``may`` expresses possibility, not permission."""
    token = tokens[index]
    lemma = _token_lemma(token)
    children = child_map.get(index, [])
    deps = {str(tokens[child].get("dep") or "") for child in children}
    child_lemmas = {_token_lemma(tokens[child]) for child in children}
    # iter23 fixCU1: passiivne/perfektne VBN on episteemilise vomalikkuse
    # vihje AINULT siis, kui predikaati modaalne ahel sisaldab 'may/might'.
    # 'should/must be VBN' on soovitus/kohustus kaudsele teostajale, mitte
    # episteemiline lugemine -- ilma piiranguta maeriti 'the waste should
    # be sent' ja 'a permit must be obtained' staatilisteks. Valvur
    # RULE_RISK_CU_EPISTEMIC_MAY_CHAIN=0.
    gate_on_may = os.environ.get(
        "RULE_RISK_CU_EPISTEMIC_MAY_CHAIN", "1") == "1"
    may_in_chain = bool(
        _aux_chain_modal_lemmas(tokens, index, child_map)
        & {"may", "might"}
    )
    if (str(token.get("tag") or "") == "VBN"
            and "have" in child_lemmas and "aux" in deps):
        if not gate_on_may or may_in_chain:
            return True
    if lemma == "have" and deps.intersection({"dobj", "obj", "dative"}):
        return True
    if str(token.get("tag") or "") == "VBN" and "auxpass" in deps:
        if not gate_on_may or may_in_chain:
            return True
    if lemma in {"want", "wish", "prefer", "hope", "desire"}:
        return True
    if lemma == "find" and any(
            str(tokens[child].get("dep") or "") in {"acomp", "oprd", "ccomp"}
            and _token_lemma(tokens[child]) in {
                "useful", "helpful", "valuable", "beneficial", "effective",
            }
            for child in children):
        return True
    has_predicative = bool(deps.intersection({"acomp", "attr", "oprd"}))
    has_object = bool(deps.intersection({"dobj", "obj", "dative", "nsubjpass", "ccomp"}))
    if has_predicative and not has_object:
        return True
    return lemma in _EPISTEMIC_MAY_PREDICATES


def _unresolved_condition_argument_frames(
    groups: list[dict], condition_heads: set[tuple[int, int]],
) -> list[dict[str, Any]]:
    """Find narrow condition frames that merit semantic review.

    A finite ``allow/permit/authorize`` condition normally selects either an
    action complement or a semantically licensed nominal object.  Two
    non-agentive noun phrases independently possessed by the same personal
    pronoun are a useful, explainable signal of a scraped-clause join such as
    ``if your job allows your grocery store``.  The signal requests review; it
    does not assert that the sentence is necessarily invalid.
    """
    evidence = []
    for sentence_index, index in sorted(condition_heads):
        if not (0 <= sentence_index < len(groups)):
            continue
        tokens = groups[sentence_index].get("tokens") or []
        if not (0 <= index < len(tokens)):
            continue
        if _token_lemma(tokens[index]) not in {"allow", "authorize", "permit"}:
            continue
        child_map = _children(tokens)
        children = child_map.get(index, [])
        if any(
            str(tokens[child].get("dep") or "") in {"xcomp", "ccomp"}
            for child in children
        ):
            continue
        subjects = [
            child for child in children
            if str(tokens[child].get("dep") or "") in {"nsubj", "nsubjpass"}
        ]
        objects = [
            child for child in children
            if str(tokens[child].get("dep") or "") in {"dobj", "obj", "iobj"}
        ]
        for subject in subjects:
            subject_possessors = {
                _token_lemma(tokens[child])
                for child in child_map.get(subject, [])
                if str(tokens[child].get("dep") or "") == "poss"
            }
            for obj in objects:
                object_possessors = {
                    _token_lemma(tokens[child])
                    for child in child_map.get(obj, [])
                    if str(tokens[child].get("dep") or "") == "poss"
                }
                shared = subject_possessors.intersection(object_possessors)
                if not shared.intersection({"my", "our", "your", "their", "his", "her"}):
                    continue
                subject_head = _token_lemma(tokens[subject])
                object_head = _token_lemma(tokens[obj])
                if (is_agentive_text(subject_head, allow_context=False)
                        or is_agentive_text(object_head, allow_context=False)):
                    continue
                evidence.append({
                    "sentence_index": sentence_index,
                    "predicate_index": index,
                    "predicate": _token_lemma(tokens[index]),
                    "subject": subject_head,
                    "object": object_head,
                    "shared_possessor": sorted(shared),
                })
    return evidence


def _predicate_lemma(tokens: list[dict], index: int,
                     child_map: dict[int, list[int]]) -> str:
    lemma = _token_lemma(tokens[index])
    particles = [
        _token_lemma(tokens[child])
        for child in child_map.get(index, [])
        if str(tokens[child].get("dep") or "") == "prt"
    ]
    particles = [particle for particle in particles if particle]
    return _predicate_key("_".join([lemma, *particles]) if particles else lemma)


def _predicate_key(value: Any) -> str:
    return "_".join(_text_units(str(value or "").replace("_", " ")))


def _carrier_complements(
    tokens: list[dict], index: int, child_map: dict[int, list[int]],
) -> list[int]:
    result = []
    for child in child_map.get(index, []):
        dep = str(tokens[child].get("dep") or "")
        if (dep in {"xcomp", "ccomp"}
                and str(tokens[child].get("pos") or "") in {"VERB", "AUX"}):
            result.append(child)
        if dep not in {"acomp", "attr", "oprd"}:
            continue
        for grandchild in child_map.get(child, []):
            if (str(tokens[grandchild].get("dep") or "") == "xcomp"
                    and str(tokens[grandchild].get("pos") or "") in {"VERB", "AUX"}):
                result.append(grandchild)
            if str(tokens[grandchild].get("dep") or "") != "prep":
                continue
            for nested in child_map.get(grandchild, []):
                if (str(tokens[nested].get("dep") or "") in {"pcomp", "pobj"}
                        and str(tokens[nested].get("pos") or "") == "VERB"):
                    result.append(nested)
    return list(dict.fromkeys(result))


def _constitutive_relation_from_source(source: str) -> str:
    text = " ".join(str(source or "").casefold().split())
    for relation, pattern in (
        ("defined_as", r"\b(?:is|are|was|were)\s+defined\s+as\b"),
        ("classified_as", r"\b(?:is|are|was|were)\s+classified\s+as\b"),
        ("constitutes", r"\bconstitut(?:e|es|ed|ing)\b"),
        ("means", r"\bmean(?:s|t|ing)?\b"),
    ):
        if re.search(pattern, text):
            return relation
    return "unknown"


def _mention_lemmas(tokens: list[dict], head: int,
                    child_map: dict[int, list[int]]) -> list[str]:
    selected = {head}
    pending = [head]
    allowed = {
        "amod", "appos", "compound", "conj", "det", "flat", "fixed",
        "nummod", "poss", "quantmod",
    }
    while pending:
        parent = pending.pop()
        for child in child_map.get(parent, []):
            if child in selected or str(tokens[child].get("dep") or "") not in allowed:
                continue
            if str(tokens[child].get("pos") or "") in {"VERB", "AUX"}:
                continue
            selected.add(child)
            pending.append(child)
    values = [_token_lemma(tokens[index]) for index in sorted(selected)]
    return [value for value in values if value]


def _norm_source_mention_lemmas(
    tokens: list[dict], head: int, child_map: dict[int, list[int]],
) -> list[str]:
    """Keep a complete source NP but stop before its relative clause."""
    selected = {head}
    pending = [head]
    allowed = {
        "amod", "appos", "compound", "det", "flat", "fixed", "nmod",
        "nummod", "pobj", "poss", "prep", "quantmod",
    }
    while pending:
        parent = pending.pop()
        for child in child_map.get(parent, []):
            if child in selected or str(tokens[child].get("dep") or "") not in allowed:
                continue
            if str(tokens[child].get("pos") or "") in {"VERB", "AUX"}:
                continue
            selected.add(child)
            pending.append(child)
    values = [_token_lemma(tokens[index]) for index in sorted(selected)]
    return [value for value in values if value]


def _relative_antecedent(
    tokens: list[dict],
    predicate_index: int,
    relative_index: int,
) -> int | None:
    """Resolve an explicit relative pronoun to a local nominal antecedent."""
    predicate = tokens[predicate_index]
    predicate_dep = str(predicate.get("dep") or "")
    predicate_head = predicate.get("head")
    if (predicate_dep in {"relcl", "acl"}
            and isinstance(predicate_head, int)
            and 0 <= predicate_head < len(tokens)
            and str(tokens[predicate_head].get("pos") or "")
            in {"NOUN", "PROPN", "PRON"}):
        return predicate_head

    # Parsers occasionally label a relative clause as ``advcl``. In that
    # case, accept only the nearest preceding nominal argument attached to
    # the same governing predicate; do not search across clause boundaries.
    if predicate_dep != "advcl" or not isinstance(predicate_head, int):
        return None
    argument_deps = {
        "nsubj", "nsubjpass", "dobj", "obj", "iobj", "attr", "oprd",
    }
    candidates = [
        index for index in range(relative_index - 1, -1, -1)
        if tokens[index].get("head") == predicate_head
        and str(tokens[index].get("dep") or "") in argument_deps
        and str(tokens[index].get("pos") or "") in {"NOUN", "PROPN", "PRON"}
        and _token_lemma(tokens[index]) not in {"that", "which", "who", "whom"}
    ]
    return candidates[0] if candidates else None


def _source_frame(
    groups: list[dict],
    sentence_index: int,
    token_index: int,
) -> dict:
    tokens = groups[sentence_index]["tokens"]
    child_map = _children(tokens)
    anchor = token_index
    relevant_roots = {token_index}
    if _token_lemma(tokens[token_index]) == "be":
        complement = next((
            child for child in child_map.get(token_index, [])
            if str(tokens[child].get("dep") or "") in {"acomp", "attr", "oprd"}
        ), None)
        if complement is not None and not _carrier_complements(
                tokens, token_index, child_map):
            anchor = complement
            relevant_roots.add(complement)
    arguments = []
    for root in relevant_roots:
        root_lemma = _token_lemma(tokens[root])
        root_children = child_map.get(root, [])
        nominal_requirement = (
            root_lemma in {"require", "mandate", "obligate", "compel"}
            and any(str(tokens[child].get("dep") or "") in {"dobj", "obj"}
                    for child in root_children)
            and not any(str(tokens[child].get("dep") or "") in {"xcomp", "ccomp"}
                        for child in root_children)
        )
        for child in child_map.get(root, []):
            # When a copular complement is promoted to the canonical
            # predicate (``be part`` -> ``part``), that same token is not also
            # an argument of itself.
            if child == anchor and root != anchor:
                continue
            dep = str(tokens[child].get("dep") or "")
            candidates: list[tuple[int, str]] = []
            if dep in {"nsubj", "nsubjpass", "dobj", "obj", "iobj", "dative", "attr", "oprd"}:
                role = {
                    "nsubj": "subject", "nsubjpass": "patient", "dobj": "object",
                    "obj": "object", "iobj": "indirect_object", "dative": "recipient",
                    "attr": "attribute", "oprd": "object_complement",
                }[dep]
                candidates.append((child, role))
            elif dep in {"prep", "agent"}:
                prep = _token_lemma(tokens[child]) or "prep"
                candidates.extend(
                    (grandchild, f"prep_{prep}")
                    for grandchild in child_map.get(child, [])
                    if str(tokens[grandchild].get("dep") or "") in {"pobj", "pcomp"}
                )
            for head, role in candidates:
                if nominal_requirement and role == "subject":
                    role = "norm_source"
                if _token_lemma(tokens[head]) in {"that", "which", "who", "whom"}:
                    antecedent = _relative_antecedent(tokens, root, head)
                    if antecedent is not None:
                        head = antecedent
                lemmas = _mention_lemmas(tokens, head, child_map)
                arguments.append({
                    "role": role,
                    "head": _token_lemma(tokens[head]),
                    "canonical": " ".join(lemmas),
                    "pos": str(tokens[head].get("pos") or ""),
                    "sentence_index": sentence_index,
                    "token_index": head,
                })
    negated = any(
        str(tokens[child].get("dep") or "") == "neg"
        or _token_lemma(tokens[child]) in {"never", "no"}
        for root in relevant_roots for child in child_map.get(root, [])
    )
    return {
        "lemma": _predicate_lemma(tokens, anchor, child_map),
        "sentence_index": sentence_index,
        "token_index": anchor,
        "negated": negated,
        "arguments": arguments,
    }


def _recover_argument_head(
    groups: list[dict], frame: dict, argument: dict,
) -> tuple[str, int | None]:
    """Recover the dependency head from legacy semantic argument spans."""
    sentence_index = argument.get("sentence_index")
    start = argument.get("token_start")
    end = argument.get("token_end")
    stored_head = argument.get("head_token_index")
    if not isinstance(sentence_index, int) or not (0 <= sentence_index < len(groups)):
        return str(argument.get("head_lemma") or ""), None
    tokens = groups[sentence_index]["tokens"]
    if isinstance(stored_head, int) and 0 <= stored_head < len(tokens):
        return _token_lemma(tokens[stored_head]), stored_head
    if not isinstance(start, int) or not isinstance(end, int):
        return str(argument.get("head_lemma") or ""), None

    start = max(0, start)
    end = min(len(tokens), end)
    dependency = str(argument.get("dependency") or "")
    predicate_index = frame.get("token_index")
    candidates = [
        index for index in range(start, end)
        if str(tokens[index].get("dep") or "") == dependency
    ]
    if isinstance(predicate_index, int):
        direct = [
            index for index in candidates
            if tokens[index].get("head") == predicate_index
        ]
        if direct:
            candidates = direct
        elif dependency in {"pobj", "pcomp"}:
            attached = []
            for index in candidates:
                prep_index = tokens[index].get("head")
                if (isinstance(prep_index, int) and 0 <= prep_index < len(tokens)
                        and tokens[prep_index].get("head") == predicate_index):
                    attached.append(index)
            if attached:
                candidates = attached
    if candidates:
        head_index = candidates[0]
        return _token_lemma(tokens[head_index]), head_index
    # Legacy rows may store an imprecise dependency label (for example pobj
    # for a parser pcomp). The mention's syntactic root is still recoverable
    # when its head lies outside the recorded span.
    span_roots = [
        index for index in range(start, end)
        if str(tokens[index].get("pos") or "") in _CONTENT_POS
        and (
            not isinstance(tokens[index].get("head"), int)
            or tokens[index].get("head") == index
            or not (start <= int(tokens[index]["head"]) < end)
        )
    ]
    if span_roots:
        head_index = min(span_roots, key=lambda index: (
            0 if str(tokens[index].get("pos") or "")
            in {"NOUN", "PROPN", "PRON"} else 1,
            _dependency_depth(tokens, index),
            index,
        ))
        return _token_lemma(tokens[head_index]), head_index
    return str(argument.get("head_lemma") or ""), None


def _rule_frames(
    deontic: dict, components: Iterable[str], groups: list[dict] | None = None,
) -> list[dict]:
    result = []
    groups = groups or []
    for component in components:
        if component == "constitutive":
            semantics = deontic.get("constitutive_semantics") or {}
            frames = semantics.get("predicates") or []
        else:
            _, frames = _component_frames(deontic, component)
        for frame in frames:
            arguments = []
            for argument in frame.get("arguments") or []:
                if not isinstance(argument, dict):
                    continue
                head, head_token_index = _recover_argument_head(
                    groups, frame, argument,
                )
                if not head:
                    canonical_units = _text_units(
                        argument.get("canonical_text") or argument.get("text")
                    )
                    head = canonical_units[-1] if canonical_units else ""
                arguments.append({
                    "role": str(argument.get("role") or "unknown"),
                    "head": head,
                    "canonical": " ".join(_text_units(
                        argument.get("canonical_text") or argument.get("text")
                    )),
                    "entity_id": argument.get("entity_id"),
                    "sentence_index": argument.get("sentence_index"),
                    "token_index": head_token_index,
                    "pos": (
                        str(groups[argument.get("sentence_index")]["tokens"][
                            head_token_index
                        ].get("pos") or "")
                        if isinstance(argument.get("sentence_index"), int)
                        and isinstance(head_token_index, int)
                        and 0 <= argument["sentence_index"] < len(groups)
                        and 0 <= head_token_index < len(
                            groups[argument["sentence_index"]]["tokens"]
                        ) else ""
                    ),
                    "token_start": argument.get("token_start"),
                    "token_end": argument.get("token_end"),
                })
            result.append({
                "lemma": _predicate_key(frame.get("lemma")),
                "sentence_index": frame.get("sentence_index"),
                "token_index": frame.get("token_index"),
                "negated": bool(frame.get("negated")),
                "arguments": arguments,
            })
    return result


def _compact_frame(frame: dict) -> dict:
    return {
        "lemma": frame.get("lemma") or "",
        "position": [frame.get("sentence_index"), frame.get("token_index")],
        "negated": bool(frame.get("negated")),
        "arguments": [
            {
                "role": argument.get("role") or "unknown",
                "head": argument.get("head") or "",
                "canonical": argument.get("canonical") or "",
                **({"position": [argument.get("sentence_index"),
                                  argument.get("token_index")]}
                   if argument.get("token_index") is not None else {}),
                **({"span": [argument.get("sentence_index"),
                              argument.get("token_start"),
                              argument.get("token_end")]}
                   if argument.get("token_start") is not None
                   and argument.get("token_end") is not None else {}),
                **({"entity_id": argument.get("entity_id")}
                   if argument.get("entity_id") else {}),
            }
            for argument in frame.get("arguments") or []
        ],
    }


_ARGUMENT_ROLE_NORMALIZATION = {
    "object": "theme",
    "patient": "theme",
    "attribute": "complement",
    "object_complement": "complement",
    "indirect_object": "recipient",
    "recipient": "recipient",
    "prep_to": "goal",
    "prep_from": "source",
}


def _argument_role_bindings(
    frames: Iterable[dict], arguments: Iterable[dict],
) -> list[dict[str, str]]:
    """Normalize traceable dependency roles without claiming full SRL."""
    allowed_arguments = {id(argument): argument for argument in arguments}
    entries = []
    for frame in frames:
        predicate = str(frame.get("lemma") or "")
        for argument in frame.get("arguments") or []:
            if id(argument) not in allowed_arguments:
                continue
            if str(argument.get("pos") or "") in {"VERB", "AUX"}:
                continue
            raw_role = str(argument.get("role") or "unknown")
            if raw_role in {"subject", "norm_bearer", "norm_source", "prep_by"}:
                continue
            role = _ARGUMENT_ROLE_NORMALIZATION.get(raw_role, raw_role)
            head = _unit(argument.get("head"))
            entries.append({
                "predicate": predicate,
                "role": role,
                "raw_role": raw_role,
                "entity_head": head,
                "status": "bound" if predicate and head and role != "unknown"
                else "unresolved",
            })
    return entries


def _argument_role_keys(
    entries: Iterable[dict],
) -> list[tuple[str, str, str]]:
    return sorted((
        str(entry.get("predicate") or ""),
        str(entry.get("role") or ""),
        str(entry.get("entity_head") or ""),
    ) for entry in entries)


def _missing_argument_role_keys(
    source_entries: Iterable[dict], rule_entries: Iterable[dict],
    rule_agent_units: Iterable[str] = (),
) -> list[tuple[str, str, str]]:
    """Return source role bindings not represented in the extracted rule.

    A passive patient may be promoted to the extracted ``agent`` component
    when the renderer normalizes passive wording to an active-looking rule.
    That is a representation change, not an argument loss, provided the same
    entity is still present.  Other source roles must still match explicitly.
    """
    source = Counter(_argument_role_keys(source_entries))
    rule = Counter(_argument_role_keys(rule_entries))
    agent_units = {
        _unit(value) for value in rule_agent_units if _unit(value)
    }
    missing = []
    for key, count in source.items():
        predicate, role, entity_head = key
        absorbed_by_agent = (
            role == "theme" and _lexical_intersection(
                {entity_head}, agent_units,
            )
        )
        if absorbed_by_agent:
            continue
        retained = rule.get(key, 0)
        missing.extend([key] * max(0, count - retained))
    return sorted(missing)


_EVENT_PHASE_LEMMAS = {
    "begin": "initiation",
    "start": "initiation",
    "commence": "initiation",
    "continue": "continuation",
    "keep": "continuation",
    "remain": "state_continuation",
    "stay": "state_continuation",
    "complete": "completion",
    "finish": "completion",
    "cease": "cessation",
    "stop": "cessation",
    "discontinue": "cessation",
    "terminate": "cessation",
}


def _event_aspect_signature(
    groups: list[dict], frames: Iterable[dict],
) -> list[dict[str, Any]]:
    entries = []
    for frame in frames:
        sentence_index = frame.get("sentence_index")
        token_index = frame.get("token_index")
        if (not isinstance(sentence_index, int)
                or not isinstance(token_index, int)
                or not (0 <= sentence_index < len(groups))):
            continue
        tokens = groups[sentence_index]["tokens"]
        if not (0 <= token_index < len(tokens)):
            continue
        child_map = _children(tokens)
        token = tokens[token_index]
        lemma = _token_lemma(token)
        phase = _EVENT_PHASE_LEMMAS.get(lemma, "process")
        viewpoint = "simple"
        auxiliaries = [
            tokens[child] for child in child_map.get(token_index, [])
            if str(tokens[child].get("dep") or "") in {"aux", "auxpass"}
        ]
        auxiliary_lemmas = {_token_lemma(auxiliary) for auxiliary in auxiliaries}
        if "have" in auxiliary_lemmas:
            viewpoint = "perfect"
        elif ("be" in auxiliary_lemmas
              and str(token.get("tag") or "") == "VBG"):
            viewpoint = "progressive"
        if phase == "process" and viewpoint == "simple":
            continue
        complement = next((
            child for child in child_map.get(token_index, [])
            if str(tokens[child].get("dep") or "") in {"xcomp", "ccomp", "acomp"}
        ), None)
        event_predicate = (
            _token_lemma(tokens[complement]) if complement is not None else lemma
        )
        entries.append({
            "predicate": event_predicate,
            "phase_predicate": lemma,
            "phase": phase,
            "viewpoint": viewpoint,
            "status": "parsed" if event_predicate else "unresolved",
            "position": [sentence_index, token_index],
        })
    return entries


def _rendered_action_payload(rule_text: str) -> str:
    return _rendered_rule_payloads(rule_text)["action"]


def _rendered_rule_payloads(rule_text: str) -> dict[str, str]:
    """Split the human-readable rule without reparsing source components."""
    value = str(rule_text or "").strip()
    conditional = re.match(
        r"^\s*IF\s+(?P<condition>.*?)\s+THEN\s+"
        r"(?P<action>.*?)(?:\s+ELSE\s+(?P<else_action>.*))?$",
        value, re.DOTALL,
    )
    if not conditional:
        conditional = re.match(
            r"^\s*if\s+(?P<condition>.*?)\s+then\s+"
            r"(?P<action>.*)$",
            value, re.IGNORECASE | re.DOTALL,
        )
    if conditional:
        return {
            "condition": str(conditional.group("condition") or "").strip(),
            "action": str(conditional.group("action") or "").strip(),
            "else_action": str(conditional.group("else_action") or "").strip(),
            "full": value,
        }
    return {"condition": "", "action": value, "else_action": "", "full": value}


def _component_to_rendered_comparison(
    deontic: dict, rule_text: str, rule_type: str,
) -> dict[str, Any]:
    """Check C -> R separately from source-to-component extraction."""
    payloads = _rendered_rule_payloads(rule_text)
    component_names = (
        ("definiendum", "definiens")
        if rule_type == "constitutive"
        else ("agent", "condition", "action", "else_action")
    )
    # iter21 fixRF1: mittetemplateeritud (deklaratiivne) reegel ei jaota
    # teksti IF/THEN pesadesse -- siis on KOGU rule_text iga komponendi
    # renderduskoht. Tingimusvoib olla inline lause sees ('A buyer may ask
    # for a new test if your state requires ...'): sisu on esindatud, kuigi
    # struktuurpesu pole. Ilma korrektsioonita failib verbatim reegel
    # alati 'condition missing from rendered position'. Valvur
    # RULE_RISK_RENDER_FULLTEXT=0.
    templated = bool(re.match(r"^\s*IF\s+.*?\s+THEN\s+", str(rule_text or ""),
                              re.DOTALL | re.IGNORECASE))
    fulltext_render = os.environ.get("RULE_RISK_RENDER_FULLTEXT", "1") == "1"
    results = {}
    failures = []
    for name in component_names:
        text = str(_entry(deontic, name).get("text") or "").strip()
        if not text:
            results[name] = {
                "status": "not_applicable", "component": "", "rendered": "",
            }
            continue
        if name in {"condition", "action", "else_action"}:
            rendered = payloads[name]
            if fulltext_render and not templated:
                rendered = payloads["full"]
        else:
            rendered = payloads["full"]
        component_units = _alignment_units(text)
        rendered_units = _alignment_units(rendered)
        preserved = _is_ordered_subsequence(component_units, rendered_units)
        results[name] = {
            "status": "preserved" if preserved else "missing",
            "component": text,
            "rendered": rendered,
        }
        if not preserved:
            failures.append(name)
    return {
        "status": "fail" if failures else "pass",
        "components": results,
        "failures": failures,
    }


def _surface_event_features(text: str) -> tuple[set[str], set[str]]:
    normalized = " ".join(str(text or "").casefold().split())
    phases = {
        phase for lemma, phase in _EVENT_PHASE_LEMMAS.items()
        if re.search(rf"\b{re.escape(lemma)}(?:s|d|ed|ing)?\b", normalized)
    }
    viewpoints = set()
    if re.search(
            r"\b(?:have|has|had)\s+(?:been\s+)?[a-z]+(?:ed|en)\b",
            normalized):
        viewpoints.add("perfect")
    if re.search(
            r"\b(?:be|is|are|was|were|been|being)\s+[a-z]+ing\b",
            normalized):
        viewpoints.add("progressive")
    return phases, viewpoints


def _event_aspect_keys(
    entries: Iterable[dict],
) -> list[tuple[str, str, str]]:
    return sorted((
        str(entry.get("predicate") or ""),
        str(entry.get("phase") or ""),
        str(entry.get("viewpoint") or ""),
    ) for entry in entries)


def _comparison_field(status: str, source: Any, rule: Any,
                      reason: str = "") -> dict:
    return {"status": status, "source": source, "rule": rule, "reason": reason}


def _rule_completeness_evidence(rule_text: str) -> list[dict[str, str]]:
    """Flag narrow, observable signs of missing content, without inventing it.

    A copied source fragment is still incomplete. This check concerns the
    rendered candidate, not arbitrary neighbouring source sentences. Explicit
    inline lists and named external references are left to the grounding checks.
    Absence of these patterns is not proof of semantic completeness.
    """
    text = str(rule_text or "")
    evidence = []
    dangling = re.compile(
        r"\b(?:(?:determine|determines|determining|check|verify|assess)\s+whether"
        r"|(?:be\s+)?aware\s+that|(?:note|notes|noting)\s+that)"
        r"\s*(?=[.;!?]|$)", re.IGNORECASE,
    )
    for match in dangling.finditer(text):
        evidence.append({"kind": "missing_clause_continuation",
                         "text": match.group().strip()})
    list_reference = re.compile(
        r"\bthe\s+following\s+(?:[\w-]+\s+){0,3}?"
        r"(?:requirements|elements|measures|conditions|items|steps|criteria|procedures)\b",
        re.IGNORECASE,
    )
    for match in list_reference.finditer(text):
        tail = text[match.end():]
        # Only a continuation attached to this reference counts; an unrelated
        # colon or numbered reference in another sentence must not discharge it.
        clause = re.split(r"[.!?](?:\s|$)", tail, maxsplit=1)[0]
        inline = re.search(
            r"(?::|\bnamely\b)\s*"
            r"(?:(?:[-–—•]|\((?:[ivxlcdm]+|\d+|[a-z])\)|\d+[.)])\s*)*"
            r"(?=\w)", clause, re.IGNORECASE,
        )
        linked = re.search(
            r"\b(?:in|under|of|from|see)\s+(?:the\s+)?"
            r"(?:section|table|appendix|annex|paragraph|schedule)\s+"
            r"(?:\d[\w.()-]*|[A-Z](?=\W|$))", clause, re.IGNORECASE,
        )
        if not inline and not linked:
            evidence.append({"kind": "unresolved_list_reference",
                             "text": match.group()})
    return evidence


_SURFACE_IDENTITY_FIELDS = {
    "coordination_operator", "comparators", "temporal_relations",
    "event_aspect", "negation", "numbers", "quantifiers", "quantifier_scope",
    "restrictive_modifiers", "noun_scope",
}


def _apply_surface_identity_invariant(
    source_sentence: str,
    rule_text: str,
    fields: dict[str, dict],
    failures: list[str],
    unresolved: list[str],
) -> bool:
    """Prevent parser asymmetry from changing identical rendered semantics.

    The invariant is deliberately limited to surface-preservation fields. It
    does not override component roles, condition assignment, normativity or
    deontic metadata merely because the human-readable strings are identical.
    """
    source_surface = " ".join(str(source_sentence or "").casefold().split())
    rule_surface = " ".join(str(rule_text or "").casefold().split())
    identical = bool(source_surface and source_surface == rule_surface)
    fields["surface_identity"] = _comparison_field(
        "preserved" if identical else "not_applicable",
        source_surface, rule_surface,
        "source and rendered rule have identical normalized surface text"
        if identical else "source and rendered rule differ",
    )
    if not identical:
        return False

    for name in _SURFACE_IDENTITY_FIELDS:
        detail = fields.get(name)
        if not isinstance(detail, dict):
            continue
        old_status = str(detail.get("status") or "unresolved")
        if old_status not in _CRITERION_FAILURE_STATES \
                and old_status not in _CRITERION_REVIEW_STATES:
            continue
        detail["parser_status_before_surface_identity"] = old_status
        detail["parser_reason_before_surface_identity"] = detail.get("reason", "")
        detail["status"] = "preserved"
        detail["reason"] = (
            "surface identity proves textual preservation; parser-side scope "
            "differences are retained as diagnostic evidence"
        )
        failures[:] = [item for item in failures if item != name]
        unresolved[:] = [item for item in unresolved if item != name]
    return True


def _align_independent_clause(
    analysis: dict, deontic: dict, groups: list[dict],
) -> dict:
    """Align one independently discovered source clause with this rule.

    Candidate discovery does not inspect extractor components. Alignment is a
    later comparison operation and may use the rule's modal, action and agent
    units to choose among multiple source clauses.
    """
    candidates = [
        candidate for candidate in analysis.get("clause_candidates", [])
        if isinstance(candidate, dict)
    ]
    if len(candidates) <= 1:
        return analysis
    modal_units = set(_component_units(deontic, "modal"))
    action_units = set(_component_units(deontic, "action"))
    action_units.update(_component_units(deontic, "else_action"))
    agent_units = set(_component_units(deontic, "agent"))
    aligned_action_positions = _ordered_component_source_positions(
        groups,
        " ".join(filter(None, (
            str(_entry(deontic, "action").get("text") or ""),
            str(_entry(deontic, "else_action").get("text") or ""),
        ))),
    )

    def score(candidate: dict) -> tuple[int, int]:
        anchor = candidate.get("anchor") or {}
        cue = str(anchor.get("cue") or "")
        value = 0
        if cue and _lexical_intersection({cue}, modal_units):
            value += 8
        elif modal_units and str(anchor.get("kind")) == "modal":
            value -= 3
        root_lemmas = set()
        for position in candidate.get("action_roots") or []:
            if not isinstance(position, list) or len(position) != 2:
                continue
            sentence_index, token_index = position
            if (isinstance(sentence_index, int) and isinstance(token_index, int)
                    and 0 <= sentence_index < len(groups)
                    and 0 <= token_index < len(groups[sentence_index]["tokens"])):
                root_lemmas.add(_token_lemma(
                    groups[sentence_index]["tokens"][token_index]
                ))
        value += 4 * len(_lexical_intersection(root_lemmas, action_units))
        value += 12 * sum(
            1 for position in candidate.get("action_roots") or []
            if isinstance(position, list) and len(position) == 2
            and tuple(position) in aligned_action_positions
        )
        bearer = candidate.get("norm_bearer_candidate") or {}
        if _lexical_intersection({str(bearer.get("head") or "")}, agent_units):
            value += 3
        depth = int(anchor.get("depth") or 0)
        return value, -depth

    selected = max(candidates, key=score)
    result = dict(analysis)
    result["selected_clause"] = selected
    result["anchors"] = [selected.get("anchor") or {}]
    result["action_roots"] = list(selected.get("action_roots") or [])
    result["condition_heads"] = list(selected.get("condition_heads") or [])
    result["condition_scope"] = list(selected.get("condition_scope") or [])
    result["expected_spans"] = dict(selected.get("expected_spans") or {})
    result["clause_scope"] = list(selected.get("clause_scope") or [])
    # kimi-fixSR1: valitud klausli cue-eelne ulatusematerjal peab olema
    # ka ulekopeeritud -- muidu jaab see uhe-klausli ja mitme klausli
    # teedel erinevalt kattesaadavaks.
    result["preposed_scope"] = list(selected.get("preposed_scope") or [])
    bearer = selected.get("norm_bearer_candidate")
    result["norm_bearer_candidates"] = [bearer] if isinstance(bearer, dict) else []
    if isinstance(bearer, dict):
        decision = str(bearer.get("decision") or "review")
        result["norm_bearer_status"] = (
            "review" if decision == "not_expressed" else decision
        )
    elif str((selected.get("anchor") or {}).get("kind")) == "imperative":
        result["norm_bearer_status"] = "implicit"
    else:
        result["norm_bearer_status"] = "unresolved"
    result["status"] = "parsed" if result["action_roots"] else "unresolved"
    return result


def _is_unexpressed_passive_patient(
    groups: list[dict], clause_analysis: dict, actual_content: set,
    deontic: dict | None = None,
) -> bool:
    """claude-bearer-20261130: kas reegli agent on täpselt väljendamata
    kandjaga passiivi patsient (vt _compare_expected_component_spans)."""
    candidates = [
        candidate for candidate in clause_analysis.get("norm_bearer_candidates") or []
        if isinstance(candidate, dict)
    ]
    if len(candidates) != 1:
        return False
    candidate = candidates[0]
    if (str(candidate.get("syntactic_role") or "") != "patient"
            or str(candidate.get("decision") or "") != "not_expressed"):
        return False
    sentence_index = candidate.get("sentence_index")
    token_index = candidate.get("token_index")
    if not (isinstance(sentence_index, int) and isinstance(token_index, int)
            and 0 <= sentence_index < len(groups)):
        return False
    tokens = groups[sentence_index]["tokens"]
    if not 0 <= token_index < len(tokens):
        return False
    if str(tokens[token_index].get("dep") or "") != "nsubjpass":
        return False
    predicate = tokens[token_index].get("head")
    if not isinstance(predicate, int) or not 0 <= predicate < len(tokens):
        return False
    # Tegelik passiiv (auxpass) ja ükski by-fraas (agent) sama predikaadi küljes.
    dependents = {
        str(token.get("dep") or "")
        for token in tokens if token.get("head") == predicate
    }
    if "auxpass" not in dependents or "agent" in dependents:
        return False
    # Kaudkõne / viidatud säte ('X states that the material must be ...'):
    # normatiivsus ja kandja sõltuvad raamlausest -- jääb review'ks.
    predicate_head = tokens[predicate].get("head")
    if (str(tokens[predicate].get("dep") or "") == "ccomp"
            and isinstance(predicate_head, int)
            and 0 <= predicate_head < len(tokens)
            and str(tokens[predicate_head].get("lemma") or "").casefold() in {
                "state", "say", "require", "mean", "provide", "specify",
                "indicate", "note", "explain", "clarify",
            }):
        return False
    # Kooloniga loend modaali järel ('USTs must: Be registered ... Meet ...'):
    # mitu kohustust võib olla kokku liimitud -- jääb review'ks.
    for index, token in enumerate(tokens):
        if (token.get("head") == predicate and str(token.get("dep") or "") == "aux"
                and index + 1 < len(tokens)
                and str(tokens[index + 1].get("text") or "") == ":"):
            return False
    # Eitusega passiiv: väljendamata kandja olekut ei anta, kui reegel ei
    # kanna eitust edasi (keeld/erand või eitus tegevuses/modaalis). Muidu
    # varjaks uus olek eituse kadu, mida ülejäänud väljad praegu ei püüa.
    if "neg" in dependents:
        modal_type = str((deontic or {}).get("modal_type") or "").casefold()
        carried = " ".join(
            str(_entry(deontic or {}, name).get("text") or "")
            for name in ("modal", "action")
        ).casefold()
        if modal_type not in {"prohibition", "exemption"} and not re.search(
                r"\b(?:not|never|no)\b|n't", carried):
            return False
    patient_positions = {
        tuple(position) for position in candidate.get("span_positions") or []
        if isinstance(position, list) and len(position) == 2
    }
    patient_content = _semantic_positions(groups, patient_positions)
    return bool(patient_content) and set(actual_content) == patient_content


def _compare_expected_component_spans(
    groups: list[dict], clause_analysis: dict, deontic: dict, method: str,
) -> dict[str, Any]:
    # iter19 fixAI1: tingimuslikud ja operational_signal meetodid omavad
    # samasuguseid expected_spans-andmeid (analyze_normative_clause on
    # meetoditeadlik); ilma võrdluseta jäid nende agent/condition/action_span
    # väljad D2-s alati "unresolved" olekusse. Valvur RULE_RISK_COND_SPAN=0.
    span_methods = {"deontic_modal"}
    if os.environ.get("RULE_RISK_COND_SPAN", "1") == "1":
        span_methods |= {
            "explicit_conditional", "postposed_conditional",
            "heading_conditional", "operational_signal",
        }
    if method not in span_methods:
        return {"status": "not_applicable", "components": {}}
    expected = clause_analysis.get("expected_spans") or {}
    if not expected:
        return {"status": "unresolved", "components": {}}

    specifications = {
        "agent": ("agent_core", "agent_allowed", 1.0),
        "condition": ("condition", "condition", 0.75),
        "action": ("action_core", "action_allowed", 0.80),
    }
    components = {}
    statuses = []
    for name, (core_key, allowed_key, threshold) in specifications.items():
        core_positions = {
            tuple(position) for position in expected.get(core_key, [])
            if isinstance(position, list) and len(position) == 2
        }
        allowed_positions = {
            tuple(position) for position in expected.get(allowed_key, [])
            if isinstance(position, list) and len(position) == 2
        }
        core_content = _semantic_positions(groups, core_positions)
        allowed_content = _semantic_positions(groups, allowed_positions)
        if name == "action" and method != "deontic_modal":
            # Tingimuslike/imperatiivmeetodite puhul käsitletakse põhiverbi
            # (imperatiivne juur, nt "Call") expected-span ehituses vihje-
            # positsioonina; _build_normative_scope lisab selle tagasi.
            # Sama korrigeering siin, muidu läheb span alati "too_wide".
            action_roots = _semantic_positions(
                groups, _scope_positions(clause_analysis.get("action_roots"))
            )
            core_content |= action_roots
            allowed_content |= action_roots
        # In the rendered representation, ``must not`` and ``need not`` are
        # normalized into the deontic type (prohibition/exemption).  The
        # negation therefore need not be duplicated inside ACTION.  Keep the
        # ordinary negation checks intact when the type was not resolved.
        if name == "action" and str(
                deontic.get("modal_type") or ""
        ).casefold() in {"prohibition", "exemption"}:
            core_content = {
                position for position in core_content
                if _token_lemma(groups[position[0]]["tokens"][position[1]])
                not in {"not", "never", "no"}
            }
        entry = _entry(deontic, name)
        # iter20 fixAO1: sama komponenditekst voib lahtes korduda ('If you
        # X, you must Y') -- eelista oodatud core/allowed-skoopi kattuvat
        # esinemiskohta. Valvur RULE_RISK_SPAN_RELOCATE=0.
        locate_prefer = None
        if os.environ.get("RULE_RISK_SPAN_RELOCATE", "1") == "1":
            locate_prefer = set(core_positions) | set(allowed_positions)
        located = _locate_component_positions(
            groups, str(entry.get("text") or ""), prefer=locate_prefer,
        )
        actual_positions = {
            tuple(position) for position in located.get("positions", [])
        }
        actual_content = _semantic_positions(groups, actual_positions)
        covered = core_content.intersection(actual_content)
        coverage = len(covered) / len(core_content) if core_content else 1.0
        outside = actual_content.difference(allowed_content)
        if (name == "action" and outside
                and os.environ.get("RULE_RISK_SCOPE_NEG", "1") == "1"):
            # Eitustoken ('do not attribute') ei kuulu klausli allowed-
            # skoopi, kuid tema olemasolu kontrollivad eraldi eitusvaljad
            # (negation/condition_negation) -- sama korrigeering nagu
            # _build_normative_scope pending-diagnoosides.
            outside = {
                position
                for position in outside
                if str(groups[position[0]]["tokens"][position[1]].get("dep")
                       or "") != "neg"
            }

        if not core_content and not actual_content:
            status = "not_applicable"
            reason = "source clause has no explicit component"
        elif located["status"] == "unresolved":
            status = "unresolved"
            reason = "component text could not be aligned to source tokens"
        elif core_content and not actual_content:
            status = "missing"
            reason = "expected source component is empty in extraction"
        elif coverage < threshold:
            status = "too_narrow"
            reason = f"required content coverage={coverage:.3f}"
        elif not core_content and actual_content and name != "agent":
            status = "unresolved"
            reason = (
                "source-grounded component has no independently resolved "
                "parser span"
            )
        elif outside:
            bearer_status = str(
                clause_analysis.get("norm_bearer_status") or "unresolved"
            )
            if name == "agent" and not core_content and bearer_status in {
                    "review", "unresolved", "implicit",
            }:
                status = "unresolved"
                reason = (
                    "agent component cannot be compared because the source "
                    "clause has no independently resolved norm bearer"
                )
            else:
                status = "too_wide"
                reason = "component includes content outside the selected source clause"
        elif not core_content and actual_content:
            # A passive patient (``All homes should be tested``) or a clause
            # whose bearer could not be resolved is not the same as a proven
            # hallucinated agent.  The independent clause analysis records
            # this distinction as review/unresolved.  Keep the component in
            # review unless it positively rejected the selected bearer.
            bearer_status = str(
                clause_analysis.get("norm_bearer_status") or "unresolved"
            )
            if name == "agent" and bearer_status in {
                    "review", "unresolved", "implicit",
            }:
                status = "unresolved"
                reason = (
                    "source clause has no independently resolved norm bearer"
                )
            else:
                status = "too_wide"
                reason = "source clause has no explicit norm bearer"
        else:
            status = "preserved"
            reason = f"required content coverage={coverage:.3f}"
        # claude-bearer-20261130: väljendamata normikandja. Kitsas: ainult
        # 'unresolved' agent, kui valitud klausli AINUS kandjakandidaat on
        # mitte-agentiivne passiivne patsient (decision=not_expressed), by-
        # fraasi tegijat pole ja reegli agent-tekst langeb TÄPSELT kokku selle
        # patsiendi spaniga. Siis on esitus ustav (kandja puudub lähtes), mitte
        # lahendamata võrdlus. Kõik muud olekud ja D0-D4 kontrollid jäävad.
        # Valvur RULE_RISK_UNEXPRESSED_BEARER=0 taastab vana käitumise.
        # Uue oleku ohutus eeldab, et cue-eelse ulatuse kontroll on sees: ilma
        # selleta püüdis ulatuse kadu ('In many states') ainult see review.
        if (name == "agent" and status == "unresolved"
                and os.environ.get("RULE_RISK_UNEXPRESSED_BEARER", "1") == "1"
                and os.environ.get("RULE_CLAUSE_PREPOSED_SCOPE", "1") == "1"
                and located.get("status") != "unresolved"
                and _is_unexpressed_passive_patient(
                    groups, clause_analysis, actual_content, deontic)):
            status = "unexpressed_bearer"
            reason = (
                "agent component is the non-agentive passive patient; the "
                "norm bearer is not expressed in the source clause"
            )
        if name == "agent":
            enforcement = "failure" if status == "missing" else "evidence"
        elif name == "condition":
            enforcement = (
                "failure"
                if status in {"missing", "too_narrow", "too_wide"}
                else "evidence"
            )
        else:
            enforcement = (
                "failure"
                if status in {"missing", "too_narrow"}
                else "evidence"
            )
        statuses.append((status, enforcement))
        components[name] = {
            "status": status,
            "enforcement": enforcement,
            "reason": reason,
            "alignment": located["status"],
            "coverage": round(coverage, 3),
            "expected_core": _position_text(groups, core_content),
            "expected_allowed": _position_text(groups, allowed_content),
            "actual": _position_text(groups, actual_content),
            "outside": _position_text(groups, outside),
            "missing": _position_text(
                groups, core_content.difference(actual_content)
            ),
        }
    if any(enforcement == "failure" for _, enforcement in statuses):
        overall = "fail"
    else:
        overall = "pass"
    return {"status": overall, "components": components}


NORMATIVE_SCOPE_VERSION = "1.4"
_NORMATIVE_SCOPE_COMPONENTS = {
    "agent": ("agent_core", "agent_allowed"),
    "condition": ("condition", "condition"),
    "action": ("action_core", "action_allowed"),
}

# iter22 fixVB1: sisusailituse valjad, mida verbatim-reeglil (rule_text ==
# source_sentence) tohib ule kirjutada -- jou-/normatiivsusvaljad
# (normativity, modality, deontic_operator, deontic_polarity, norm_bearer)
# ei kuulu siia. Samuti EI kuulu siia agent/agent_span/argument_roles:
# testid test_nonagentive_passive_patient_stored_as_agent_is_high_risk,
# test_ambiguous_nonagentive_passive_patient_is_not_promoted,
# test_passive_by_phrase_identifies_the_expressed_actor ja
# test_passive_patient_is_checked_as_action_theme seavad projekti
# tahtelise kontrakti, et verbatim-reegli KANDJA/AGENDI-rolli eksimus
# (patsient salvestatud agendina, by-fraasi tegija ignoreeritud) on
# tegelik komponent-viga, mitte artefakt -- komponendid toidavad
# allavoolu IF/THEN formaliseerimist vale kandjaga.
_VERBATIM_CONTENT_FIELDS = (
    "condition", "condition_span", "condition_operator", "condition_negation",
    "action", "action_span", "action_predicate", "normative_scope",
    "normative_source", "restrictive_modifiers", "entities", "quantifiers",
    "quantifier_scope", "coordination_scope", "coordination_operator",
    "comparators", "temporal_relations", "numbers", "negation",
    "event_aspect", "noun_scope",
)


def _scope_positions(value: Any) -> set[tuple[int, int]]:
    """Convert serialized sentence/token positions into a stable set."""
    return {
        (int(position[0]), int(position[1]))
        for position in value or ()
        if isinstance(position, (list, tuple)) and len(position) == 2
        and isinstance(position[0], int) and isinstance(position[1], int)
    }


# kimi-fixSR2 (valvur RULE_SCOPE_RELATION=0 ennistab fixSR1 sona-katvuse
# kaitumise): piirangu sailimist ei toenda sisusonade leidumine iksi --
# vorreldakse ka seose markerit (sees/valjas, enne/parast, erand),
# kvantorit (some/all, many/all) ja eitust.  Kandjateks on komponentide
# tekstid JA reegliteksti aknad, kus fraasi sisusonad esinevad.
_NEGATIVE_MARKER_CLASSES = {"exclusion"}
_TEMPORAL_REVERSAL = frozenset({"temporal_after", "temporal_before"})

# kimi-fixSR3 (valvur RULE_SCOPE_EQUIVALENCE=0 ennistab fixSR2 klassi-
# samavaarsuse kaitumise): klassi UHINE NIMI ei toeenda tahenduse
# sailimist.  Samavaarne on vaid (a) sama lemma voi (b) kureeritud,
# kasutuskontekstis ekvivalentne parafraasipaar.
# kimi-fixSR4 (kvantorid): UHT uldist arvulist tugevusjarjestust EI
# kasutata semantilise toeendina -- klassitabel ei toeenda kvantorite
# uldist implikatsioonisuhet ('most' on osakaalu, 'many' kontekstist
# soltuva hulgalisuse kvantor; nende suhe ei ole konstruktsioonidest
# soltumata toeendatav).  Fail-otsused lahenevad kahte liiki:
#   (i)  selgelt tuvastatud rikkumine: eituse muutus (olemas),
#        kvantori taielik kadu piiravas fraasis ja universaalse
#        kvantori lisandumine/eemaldumine -- need on konservatiivne
#        VALIDEERIMISPOLIITIKA, mille alus on esituse tasandil
#        nahtav piirangu kadu (vt funktsiooni docstring), mitte
#        toestatud looduskeele implikatsiooniteoreem;
#   (ii) koik muud leksikaalsed kvantorivahetused (many/most/some/
#        several/few/...), mille semantilist suhet esitusest kindlaks
#        teha ei saa -- review konkreetse pohjusega.
# Klassitabeleid tugevuse jarjestusega enam ei ole (fixSR3
# _QUANTIFIER_STRENGTH eemaldatud; 'few'/'no' vastuolu lahenenud --
# uhtki kvantorit ei jarjestata arvuliselt).
# Kureeritud parafraasipaarid -- ekvivalentsed VAID cue-eelse
# ulatusfraasi kasutuses (pohjendus:
# documentation/springer_extractor_20261114/KIMI_kvantorite_samavaarsus_VASTUS.md):
#   before~prior      -- 'prior to D' on 'before D' registriline variant
#                        (range ajaline eelmine, sama tahendus);
#   after~following   -- 'following X' on ajalises kasutuses 'after X'.
# before/until/by EI ole asendatavad (mis tahes ajal enne D /
# pidevalt kuni D / tahtaeg D): erinev lemma ajaklassis on
# toeendatud tahendusmuutus, fail.
_MARKER_PARAPHRASE_PAIRS = {
    frozenset({"before", "prior"}),
    frozenset({"after", "following"}),
}
# Erandimarkerid on eranditarindis samatahenduslikud hulgavahe
# operaatorid ('Except for X' = 'Barring X' = 'Save for X' =
# 'Apart from X' = 'Aside from X').  'without' (olemasolu puudumine)
# ja 'outside' (ruumiline valjaspool) EI kuulu hulka.
_EXCLUSION_PARAPHRASES = frozenset(
    {"except", "excluding", "save", "barring", "apart", "aside"})
# Ruumilise/jurisdiktsioonilise sisalduse markerid; 'throughout' ja
# 'across' on distributiivsed (tugemad) ja EI kuulu hulka.
_INCLUSION_PARAPHRASES = frozenset({"in", "within", "inside"})
# fixSR2-emulatsiooni alias: 'most' kuulus siis klassi plural_quantity.
_SR2_QUANTIFIER_CLASS_ALIAS = {"majority": "plural_quantity"}


def _scope_marker_paraphrase(
        marker: str, marker_class: str,
        carrier_marker: str, carrier_class: str) -> bool:
    """Kureeritud parafraasipaari kontroll (molemad lemmad teada)."""
    if frozenset({marker, carrier_marker}) in _MARKER_PARAPHRASE_PAIRS:
        return True
    if marker_class == carrier_class == "exclusion":
        return {marker, carrier_marker} <= _EXCLUSION_PARAPHRASES
    if marker_class == carrier_class == "inclusion":
        return {marker, carrier_marker} <= _INCLUSION_PARAPHRASES
    return False


def _scope_carrier_windows(
        tokens: list[str], content_units: set[str]) -> list[tuple[int, int]]:
    """Leia teksti tokenite hulgast aknad (lo, hi), mis katavad koik
    content_units.  Tagastab (konteksti_algus, sisuspan_lopp)."""
    windows = []
    count = len(tokens)
    for index, token in enumerate(tokens):
        if token not in content_units:
            continue
        covered = {token}
        hi = index
        while (len(covered) < len(content_units) and hi + 1 < count
                and hi + 1 <= index + len(content_units) + 2):
            hi += 1
            if tokens[hi] in content_units:
                covered.add(tokens[hi])
        if covered == content_units:
            windows.append((max(0, index - 3), hi))
    return windows


def _scope_carrier_relation(
        tokens: list[str], lo: int, hi: int,
        content_units: set[str]) -> dict[str, Any]:
    """Kandja akna seose signatuur (markerid, kvantor, eitus)."""
    context = [
        token for token in tokens[lo:hi + 1] if token not in content_units
    ]
    return {
        "markers": [
            token for token in context if token in _PREPOSED_MARKER_CLASSES
        ],
        "quantifier": next(
            (token for token in context
             if token in _PREPOSED_QUANTIFIER_CLASSES), ""),
        "negated": any(
            token in _PREPOSED_NEGATION_LEMMAS for token in context),
    }


def _scope_relation_verdict(
        signature: dict, carriers: list[dict]) -> dict[str, Any]:
    """Vordle lahtefraasi signatuuri koikide kandjatega.

    Tagastab statusi: preserved (moni uhilduv kandja), changed (toeendatud
    seose poordumine, eituse kadu voi poliitika-pohine kvantorivea fail),
    relation_absent (sisu olemas, kuid seos kadunud), review (muu
    ebaselge muutus).

    kimi-fixSR3 (valvur RULE_SCOPE_EQUIVALENCE=0 ennistab fixSR2
    klassi-samavaarsuse): klassikuuluvus iksi ei ole samavaarsuse
    toend.  Ajalise klassi sisene markerivahetus (before/until/by) on
    toendatud ajaline muutus (fail); samatahenduslikud on vaid
    kureeritud parafraasipaarid.
    kimi-fixSR4: kvantoritel arvulist tugevusjarjestust EI kasutata.
    Fail jaab vaid (i) kvantori taielikule kaole piiravas fraasis ja
    (ii) universaalse kvantori lisandumisele/eemaldumisele --
    konservatiivne valideerimispoliitika esituse tasandil nahtava
    piirangu kao pohjal, mitte toestatud looduskeele implikatsioon.
    Koik muud leksikaalsed kvantorivahetused on review.
    """
    strict = os.environ.get("RULE_SCOPE_EQUIVALENCE", "1") == "1"
    marker = str(signature.get("marker") or "")
    marker_class = str(signature.get("marker_class") or "")
    quantifier = str(signature.get("quantifier") or "")
    negated = bool(signature.get("negated"))
    carrier_notes = []
    for carrier in carriers:
        fail_reasons = []
        review_reasons = []
        pass_notes = []
        # Seos: dominantne marker on esimene marker aknas.
        carrier_markers = carrier.get("markers") or []
        carrier_marker = str(carrier_markers[0]) if carrier_markers else ""
        carrier_class = _PREPOSED_MARKER_CLASSES.get(carrier_marker, "")
        if marker:
            if not carrier_markers:
                review_reasons.append("relation_marker_absent")
            elif carrier_marker == marker:
                pass
            elif strict and _scope_marker_paraphrase(
                    marker, marker_class, carrier_marker, carrier_class):
                pass_notes.append(
                    f"relation_marker_paraphrase:{marker}->"
                    f"{carrier_marker}")
            elif not strict and carrier_class == marker_class \
                    and carrier_class:
                # fixSR2 kaitumine: klassi uhinemine loeti samavaarsuseks.
                pass
            elif not marker_class or not carrier_class:
                review_reasons.append(
                    f"relation_marker_changed:{marker}->{carrier_marker}")
            elif (marker_class in _NEGATIVE_MARKER_CLASSES) != (
                    carrier_class in _NEGATIVE_MARKER_CLASSES):
                fail_reasons.append(
                    f"polarity_inverted:{marker}->{carrier_marker}")
            elif marker_class != carrier_class and {
                    marker_class, carrier_class} <= _TEMPORAL_REVERSAL:
                fail_reasons.append(
                    f"temporal_reversed:{marker}->{carrier_marker}")
            elif strict and marker_class == carrier_class \
                    and marker_class in _TEMPORAL_REVERSAL:
                # Sama ajaklassi erinev lemma (before/until/by,
                # after/since) on toeendatud ajaline tahendusmuutus,
                # mitte parafraas -- seosekontroll reageerib ISE,
                # toetumata D3 temporal_relations failile.
                fail_reasons.append(
                    f"temporal_marker_changed:{marker}->{carrier_marker}")
            elif marker_class != carrier_class:
                review_reasons.append(
                    f"relation_class_changed:{marker}->{carrier_marker}")
            else:
                review_reasons.append(
                    f"relation_marker_changed:{marker}->{carrier_marker}")
        # Kvantor.
        carrier_quantifier = str(carrier.get("quantifier") or "")
        if quantifier:
            quant_class = _PREPOSED_QUANTIFIER_CLASSES.get(quantifier, "")
            carrier_qclass = _PREPOSED_QUANTIFIER_CLASSES.get(
                carrier_quantifier, "")
            if not strict:
                # fixSR2-emulatsioon: 'most' kuulus klassi
                # plural_quantity -- valvuri all klassitabeli fixSR3
                # tapustus (majority) ennistatakse samuti.
                quant_class = _SR2_QUANTIFIER_CLASS_ALIAS.get(
                    quant_class, quant_class)
                carrier_qclass = _SR2_QUANTIFIER_CLASS_ALIAS.get(
                    carrier_qclass, carrier_qclass)
            if not carrier_quantifier:
                # Kvantori TAIELIK KADU piiravas cue-eelses fraasis
                # ('in some cases' -> 'in cases'): paljas mitmus/
                # uldvorm eemaldab lahtes seatud hulgalisuse piiri --
                # esituse tasandil nahtav piirangu kadu.  See on
                # konservatiivne valideerimispoliitika (loe: reegel
                # vaibib piirangu ara), mitte vaide, et iga kvantori
                # kadu oleks samatuupiline loogiline uldistumine.
                fail_reasons.append(
                    f"quantifier_generalized:{quantifier}-><none>")
            elif carrier_quantifier == quantifier:
                pass
            elif not strict and quant_class and quant_class == carrier_qclass:
                # fixSR2 kaitumine: klassi uhinemine loeti samavaarsuseks.
                pass
            elif strict:
                # kimi-fixSR4: arvulist tugevusjarjestust EI kasutata
                # (klassitabel ei toeenda uldist implikatsiooni).
                # Ainus leksikaalne kvantorivahetus, mis jaab failiks,
                # on universaalse kvantori lisandumine voi eemaldumine:
                # molemal juhul kaob esituse tasandil nahtavalt lahtes
                # seatud levikupiirang (mitte-universaalne -> universaalne
                # kustutab hulgalisuse piiri; universaalse asendamine
                # osalisega kustutab taielikkuse vaite).  See on
                # konservatiivne VALIDEERIMISPOLIITIKA, mille piiratud
                # eeldus on: cue-eelne ulatusfraas on piirav ja kvantori
                # klass (universal vs mitte) on esitusest loetav --
                # kood kontrollib tapselt seda klassijaotust, mitte
                # lausetasandi implikatsiooni.  Koik muud vahetused
                # (many/most, many/some, some/several, few/* jne) on
                # leksikaalsed muutused teadmata semantilise suhtega --
                # review, MITTE vaikne pass ega pohendamata fail.
                quant_universal = quant_class == "universal"
                carrier_universal = carrier_qclass == "universal"
                if carrier_universal and not quant_universal:
                    fail_reasons.append(
                        f"quantifier_generalized:{quantifier}->"
                        f"{carrier_quantifier}")
                elif quant_universal and not carrier_universal:
                    fail_reasons.append(
                        f"quantifier_weakened:{quantifier}->"
                        f"{carrier_quantifier}")
                else:
                    review_reasons.append(
                        f"quantifier_changed:{quantifier}->"
                        f"{carrier_quantifier}")
            elif carrier_qclass == "universal":
                fail_reasons.append(
                    f"quantifier_generalized:{quantifier}->"
                    f"{carrier_quantifier}")
            else:
                review_reasons.append(
                    f"quantifier_changed:{quantifier}->"
                    f"{carrier_quantifier}")
        elif carrier_quantifier and _PREPOSED_QUANTIFIER_CLASSES.get(
                carrier_quantifier) == "universal":
            review_reasons.append(
                f"quantifier_added:<none>->{carrier_quantifier}")
        # Eitus.
        if bool(carrier.get("negated")) != negated:
            fail_reasons.append("negation_changed")
        if not fail_reasons and not review_reasons:
            return {"status": "preserved", "notes": pass_notes}
        carrier_notes.append((fail_reasons, review_reasons))
    all_notes = [
        note for fail_reasons, review_reasons in carrier_notes
        for note in fail_reasons + review_reasons
    ]
    if any(fail_reasons for fail_reasons, _ in carrier_notes):
        return {"status": "changed", "notes": all_notes}
    if all_notes and all(
            note == "relation_marker_absent" for note in all_notes):
        return {"status": "relation_absent", "notes": all_notes}
    return {"status": "review", "notes": all_notes}


def _scope_component_text(
    deontic: dict, component: str,
) -> str:
    return str(_entry(deontic, component).get("text") or "").strip()


def _scope_modifier_positions(
    groups: list[dict], positions: set[tuple[int, int]], scope: str,
) -> set[tuple[int, int]]:
    """Return source positions belonging to detected restrictive modifiers.

    The resolver uses the already existing dependency-based modifier
    detector.  It does not infer a new semantic relation; it only exposes
    those positions as protected material in the scope record.
    """
    if not positions:
        return set()
    expanded = _expand_restrictor_scope(groups, positions)
    result = set()
    for entry in _restrictive_modifier_signature(groups, expanded, scope):
        if str(entry.get("status") or "") != "bound":
            continue
        result.update(_scope_positions(entry.get("positions")))
    return result


def _build_normative_scope(
    groups: list[dict], clause_analysis: dict, deontic: dict,
    source_sentence: str, rule_text: str,
    canonical_action_positions: Iterable[tuple[int, int]] = (),
    canonical_agent_positions: Iterable[tuple[int, int]] = (),
) -> dict[str, Any]:
    """Resolve one normative source unit and map extracted components to it.

    ``analyze_normative_clause`` supplies the independent source-side clause
    candidate.  This function adds the second half of the contract: mapping
    the extracted component spans back to that candidate and distinguishing
    required source material, allowed clause material and excluded background.
    A partial or unresolved result is diagnostic evidence only; it is not
    silently converted into a risk failure here.
    """
    expected = clause_analysis.get("expected_spans") or {}
    selected = clause_analysis.get("selected_clause") or {}
    canonical_action_positions = _scope_positions(canonical_action_positions)
    canonical_agent_positions = _scope_positions(canonical_agent_positions)
    clause_scope = _scope_positions(clause_analysis.get("clause_scope"))
    if not clause_scope:
        clause_scope = _scope_positions(selected.get("clause_scope"))

    # Dependency parsers may attach a postposed temporal phrase such as
    # ``until the permit expires`` to the action as a clause.  If the
    # extractor kept that phrase in ACTION and left CONDITION empty, it is
    # action scope, not an omitted activating condition.  Repartition the
    # expected positions for this comparison only; temporal relation checks
    # continue to use the original source-side analysis.
    expected = dict(expected)
    condition_text = _scope_component_text(deontic, "condition")
    action_text = _scope_component_text(deontic, "action")
    has_temporal_tail = (
        not condition_text
        and bool(action_text)
        and bool(re.search(
            r"\b(?:before|after|until|during|since|within|following|prior\s+to)\b",
            action_text,
            re.IGNORECASE,
        ))
        and bool(_scope_positions(expected.get("condition")))
    )
    # iter21 fixRF6a: deklaratiivne reegel voib hoida TAIELIKU tingimus-
    # klausli ('A buyer may ask for a new test if your state requires ...')
    # ACTION komponendi sees -- sama repartitsioon nagu ajalise sabaga, kuid
    # tingimuse sisusonade katvuse turvakontrolliga action-tekstis (>=0.65).
    # Valvur RULE_RISK_INLINE_CONDITION=0.
    inline_condition_tail = (
        os.environ.get("RULE_RISK_INLINE_CONDITION", "1") == "1"
        and not has_temporal_tail
        and not condition_text
        and bool(action_text)
        and bool(re.search(
            r"\b(?:if|when|whenever|where|unless|once|as\s+long\s+as)\b",
            action_text, re.IGNORECASE,
        ))
        and bool(_scope_positions(expected.get("condition")))
    )
    if inline_condition_tail:
        inline_content = _semantic_positions(
            groups, _scope_positions(expected.get("condition")))
        action_units = set(_component_units(deontic, "action"))
        covered_inline = sum(
            1 for sentence_index, token_index in inline_content
            if _token_lemma(groups[sentence_index]["tokens"][token_index])
            in action_units
            or _unit(groups[sentence_index]["tokens"][token_index].get("text"))
            in action_units
        )
        inline_coverage = (
            covered_inline / len(inline_content) if inline_content else 0.0
        )
        inline_condition_tail = (
            bool(inline_content) and inline_coverage >= 0.65
        )
    if has_temporal_tail or inline_condition_tail:
        temporal_condition_positions = _scope_positions(expected.get("condition"))
        expected["condition"] = []
        expected["action_core"] = list(
            _scope_positions(expected.get("action_core"))
            | temporal_condition_positions
        )
        expected["action_allowed"] = list(
            _scope_positions(expected.get("action_allowed"))
            | temporal_condition_positions
        )

    expected_components = {}
    actual_components = {}
    component_diagnostics = {}
    pending_diagnostics = {}
    required_positions = set()
    allowed_positions = set()
    # Scope-artifact fix: protected scope is content-word based (function
    # words from modifier expansion and negation tokens are checked by
    # their own dedicated fields), and protected material located in ANY
    # extracted component counts as retained (an agent lifted out of an
    # infinitival action span by a "requires EPA to X" -> "EPA must X"
    # transform is relocated, not lost).  RULE_RISK_SCOPE_FIX=0 restores
    # the previous per-component raw-position behavior.
    scope_artifact_fix = os.environ.get("RULE_RISK_SCOPE_FIX", "1") != "0"

    for component, (core_key, allowed_key) in _NORMATIVE_SCOPE_COMPONENTS.items():
        core = _scope_positions(expected.get(core_key))
        allowed = _scope_positions(expected.get(allowed_key))
        if component == "condition":
            # Condition positions are already content positions in the
            # independent clause analysis.  The marker itself is not a
            # required component token because it is rendered separately.
            core = _semantic_positions(groups, core)
            allowed = set(core)
        else:
            core = _semantic_positions(groups, core)
            allowed = _semantic_positions(groups, allowed)
            if component == "action":
                # Structural methods use the main predicate itself as their
                # anchor.  The generic expected-span builder also treats the
                # anchor as a cue position, which is correct for a modal but
                # would otherwise remove an imperative root such as ``Call``
                # from the protected action scope.
                action_roots = _semantic_positions(
                    groups, _scope_positions(clause_analysis.get("action_roots"))
                )
                core.update(action_roots)
                allowed.update(action_roots)
                # The independent clause resolver may expose only the modal
                # predicate and its surface adjuncts.  Add the already
                # dependency-derived argument scope as well, while keeping an
                # explicit agent in the separate agent component.
                action_arguments = _semantic_positions(
                    groups,
                    canonical_action_positions - canonical_agent_positions,
                )
                core.update(action_arguments)
                allowed.update(action_arguments)
            if (component == "agent"
                    and os.environ.get(
                        "RULE_RISK_SCOPE_AGENT_CANON", "1") == "1"):
                # kimi-fixSC2: passiivse 'X is required to Y' konstruktsiooni
                # kandja on suntaktiline subjekt, mida soltumatu klausli-
                # analüüsi oodatud span ei pruugi katta (nt juhtum 3818
                # 'Permitted facilities are required to submit' -- agent-
                # allowed on tühi ja kandja ei kuulu ka action-skoopi).
                # Sõltuvustuletud kandjaskoop on allika-poolne tõend samal
                # printsiibil nagu action_arguments laiendus ülal; lisatakse
                # ainult allowed-hulka (kaitstud core/protected ei muutu,
                # seega puuduva kandjamaterjali kontroll ei leevene).
                allowed.update(_semantic_positions(
                    groups, canonical_agent_positions))
        modifiers = _scope_modifier_positions(groups, allowed, component)
        protected = set(core) | modifiers
        if scope_artifact_fix:
            protected = {
                position
                for position in _semantic_positions(groups, protected)
                if str(groups[position[0]]["tokens"][position[1]].get("dep")
                       or "") != "neg"
            }
        required_positions.update(protected)
        allowed_positions.update(allowed)
        expected_components[component] = {
            "core_positions": [list(position) for position in sorted(core)],
            "allowed_positions": [list(position) for position in sorted(allowed)],
            "protected_positions": [list(position) for position in sorted(protected)],
            "core_text": _position_text(groups, core),
            "allowed_text": _position_text(groups, allowed),
        }

        text = _scope_component_text(deontic, component)
        # iter20 fixAO1: korduva teksti puhul eelista allowed-skoopi kattuvat
        # esinemiskohta. Valvur RULE_RISK_SPAN_RELOCATE=0.
        located = _locate_component_positions(
            groups, text,
            prefer=allowed
            if os.environ.get("RULE_RISK_SPAN_RELOCATE", "1") == "1"
            else None,
        )
        actual = _semantic_positions(
            groups, _scope_positions(located.get("positions"))
        )
        actual_components[component] = {
            "alignment": str(located.get("status") or "empty"),
            "positions": [list(position) for position in sorted(actual)],
            "text": _position_text(groups, actual),
        }
        if scope_artifact_fix:
            pending_diagnostics[component] = {
                "core": core,
                "protected": protected,
                "text": text,
                "located_status": str(located.get("status") or ""),
                "actual": actual,
                "allowed": allowed,
            }
            continue
        missing = protected.difference(actual)
        outside = actual.difference(allowed)
        if not core and not text:
            status = "not_applicable"
        elif not expected:
            status = "unresolved"
        elif located.get("status") == "unresolved":
            status = "unresolved"
        elif missing or outside:
            status = "partial"
        else:
            status = "aligned"
        component_diagnostics[component] = {
            "status": status,
            "missing_protected_positions": [
                list(position) for position in sorted(missing)
            ],
            "outside_allowed_positions": [
                list(position) for position in sorted(outside)
            ],
            "missing_protected_text": _position_text(groups, missing),
            "outside_allowed_text": _position_text(groups, outside),
        }

    # ELSE is a separate extracted branch, but it belongs to the same source
    # normative unit.  Add its mapped source positions to the action record.
    else_text = _scope_component_text(deontic, "else_action")
    else_located = _locate_component_positions(
        groups, else_text,
        prefer=allowed_positions
        if os.environ.get("RULE_RISK_SPAN_RELOCATE", "1") == "1"
        else None,
    )
    else_positions = _semantic_positions(
        groups, _scope_positions(else_located.get("positions"))
    )
    actual_components["else_action"] = {
        "alignment": str(else_located.get("status") or "empty"),
        "positions": [list(position) for position in sorted(else_positions)],
        "text": _position_text(groups, else_positions),
    }
    if else_positions:
        actual_components["action"]["positions"] = [
            list(position) for position in sorted(
                _scope_positions(actual_components["action"]["positions"])
                | else_positions
            )
        ]
    # kimi-fixSR1 (valvur RULE_CLAUSE_PREPOSED_SCOPE=0 ennistab): cue-st
    # eespool oleva ulatusematerjali ('In California', 'After 1 January
    # 2025', 'Except in emergencies') kadumise kontroll.  Soltumatu
    # klauslianaluus paljastab need fraasid valjas 'preposed_scope';
    # action-spanidest on need teadlikult valjas (ei kuulu reguleeritud
    # toimingu teksti), seega tavaline komponent-missing signaal ei saa
    # neid kunagi tabada.  Katvus loeb, kui fraasi sisusonad esinevad
    # MONE komponendi vastenduses voi renderdatud reeglitekstis (verbatim-
    # leping, vrdl _VERBATIM_CONTENT_FIELDS).  Kaitstud kategooria
    # kadumine on toeendatud ulatusmuutus; review-kategooria kadumine
    # nouab ulevaatust.  See toend ei soltu komponentide joondumisest
    # (alignment_independent).
    # kimi-fixSR2 (valvur RULE_SCOPE_RELATION=0 ennistab fixSR1 kaitumise):
    # sisusonade leidumine iksi EI toeenda sailimist -- kandja peal
    # vorreldakse ka seose markerit (sees/valjas, enne/parast, erand),
    # kvantorit (some/all, many/all) ja eitust.
    preposed_entries = [
        entry for entry in (
            selected.get("preposed_scope")
            or clause_analysis.get("preposed_scope") or [])
        if isinstance(entry, dict)
    ]
    preposed_missing_protected: set[tuple[int, int]] = set()
    preposed_missing_review: set[tuple[int, int]] = set()
    preposed_relation_failures: list[dict] = []
    preposed_relation_reviews: list[dict] = []
    if (preposed_entries
            and os.environ.get("RULE_CLAUSE_PREPOSED_SCOPE", "1") == "1"):
        relation_check = os.environ.get("RULE_SCOPE_RELATION", "1") == "1"
        all_mapped_scope = set()
        for item in actual_components.values():
            all_mapped_scope.update(_scope_positions(item.get("positions")))
        rule_text_units = set(_text_units(rule_text))
        rule_tokens = _text_units(rule_text)
        component_texts = {
            name: _scope_component_text(deontic, name)
            for name in ("agent", "condition", "action", "else_action")
        }
        for preposed_entry in preposed_entries:
            protection = str(preposed_entry.get("protection") or "")
            if protection not in {"protected", "review"}:
                continue
            positions = _semantic_positions(
                groups, _scope_positions(preposed_entry.get("positions")))
            if not positions:
                continue
            if protection == "protected":
                required_positions.update(positions)
            if relation_check:
                # Ankruhulka EI kuulu kvantori/eituse tokenid (need on
                # tihti sisusona-POS, nt ADJ 'many') -- vastasel juhul
                # laheneks kandja aken kvantori muutmisel puudu ja
                # uldistamine naeks valja nagu fraasi kadu.
                # kimi-fixSR3: samast pohjusest EI kuulu ankruhulka ka
                # seose MARKERI tokenid (nt ADJ 'prior', VERB
                # 'following') -- markerit vorreldakse seoseverdiktis,
                # mitte verbatim-katvusega; vastasel juhul looks
                # kureeritud parafraas ('Prior to D' -> 'Before D')
                # vale 'fraas kadunud' faili.
                exclude_marker = (
                    os.environ.get("RULE_SCOPE_EQUIVALENCE", "1") == "1")
                content_units = set()
                for sentence_index, index in positions:
                    token = groups[sentence_index]["tokens"][index]
                    lemma = str(
                        token.get("lemma") or token.get("text") or ""
                    ).casefold().strip()
                    if (lemma in _PREPOSED_QUANTIFIER_CLASSES
                            or lemma in _PREPOSED_NEGATION_LEMMAS
                            or (exclude_marker
                                and lemma in _PREPOSED_MARKER_CLASSES)):
                        continue
                    unit = _unit(token.get("text"))
                    if unit:
                        content_units.add(unit)
                carriers = []
                if content_units:
                    for carrier_text in component_texts.values():
                        carrier_tokens = _text_units(carrier_text)
                        for lo, hi in _scope_carrier_windows(
                                carrier_tokens, content_units):
                            carriers.append(_scope_carrier_relation(
                                carrier_tokens, lo, hi, content_units))
                    for lo, hi in _scope_carrier_windows(
                            rule_tokens, content_units):
                        carriers.append(_scope_carrier_relation(
                            rule_tokens, lo, hi, content_units))
                if carriers:
                    verdict = _scope_relation_verdict(
                        preposed_entry.get("relation") or {}, carriers)
                    if verdict["status"] == "preserved":
                        continue
                    detail = {
                        "text": str(preposed_entry.get("text") or ""),
                        "category": str(
                            preposed_entry.get("category") or ""),
                        "protection": protection,
                        "status": str(verdict["status"]),
                        "notes": list(verdict.get("notes") or []),
                    }
                    if verdict["status"] == "changed":
                        # Toeendatud seose poordumine voi kvantori
                        # uldistamine -- fail soltumatu kategooriast.
                        preposed_relation_failures.append(detail)
                    elif verdict["status"] == "relation_absent":
                        # Sisu on olemas, kuid seos kadunud (nt kohanimi
                        # teises rollis): kaitstud piirangul toeendatud
                        # ulatusmuutus, review-tasemel ulevaatus.
                        if protection == "protected":
                            preposed_relation_failures.append(detail)
                        else:
                            preposed_relation_reviews.append(detail)
                    else:
                        preposed_relation_reviews.append(detail)
                    continue
            missing = {
                position
                for position in positions
                if position not in all_mapped_scope
                and _unit(groups[position[0]]["tokens"][position[1]].get(
                    "text")) not in rule_text_units
            }
            if not missing:
                continue
            if protection == "protected":
                preposed_missing_protected.update(missing)
            else:
                preposed_missing_review.update(missing)
    if scope_artifact_fix:
        all_mapped = set()
        for item in actual_components.values():
            all_mapped.update(_scope_positions(item.get("positions")))
        # RULE_RISK_SCOPE_NEG=0 taastab eelmise kaitumise: eitustokenid on
        # kaitstud skoobist teadlikult valjas (kontrollivad eraldi eitus-
        # valjad), seega ei tohi neid ka 'outside'-ena karistada.
        scope_neg_fix = os.environ.get("RULE_RISK_SCOPE_NEG", "1") == "1"
        # RULE_RISK_SCOPE_ADDRESSEE=0 taastab eelmise kaitumise: imperatiivi
        # voi 'recommend that you X' normaliseerimine 'you must/should X'-ks
        # viib agendi 'you' rolli, mille lahteklausli positsioon ei ole
        # agent-allowed (tingimuse 'you' voi allutatud klausli subjekt).
        # Teise isiku adressaat on molemas samaviidne -- see on teisenduse
        # rolli-tostmine, mitte skoobimuutus.
        scope_addressee_fix = (
            os.environ.get("RULE_RISK_SCOPE_ADDRESSEE", "1") == "1"
        )
        addressee_forms = {"you", "your", "yours", "yourself", "yourselves"}
        source_has_addressee = any(
            str(token.get("text") or "").casefold() in addressee_forms
            for group in groups
            for token in group.get("tokens") or []
        )
        imperative_root = _has_imperative_action_root(clause_analysis, groups)
        # kimi-fixSC1 (valvur RULE_RISK_SCOPE_OUTSIDE_UNION=0 ennistab
        # komponendipohise outside-kontrolli): iter18 rakendas umberpaigutuse
        # printsiibi ainult 'missing'-poolele (kaitstud materjal loetakse
        # sailinuks, kui see on UksKOK millises ekstraheeritud komponendis),
        # kuid 'outside'-pool jaab komponendipohiseks. Kandja, mis on lahte-
        # poolsel klauslianalüusil ACTION-skoobi sees ('EPA requires
        # individuals ... to be certified' / 'facilities are required to
        # submit'), kuid mille ekstraktor tostis AGENT-komponenti, annab siis
        # valepositiivse outside-rikkumise (agent-allowed on tuhike). Kui
        # komponendi materjal asub KOIGI komponentide allowed-positsioonide
        # unioonis, on tegu komponentidevahelise paigutusega, mitte skoobist
        # valjapaigutusega; unioonist VALJAS olev materjal (teisest lausest
        # voi valistatud taustast) margatakse endiselt outside-ks.
        outside_union_fix = (
            os.environ.get("RULE_RISK_SCOPE_OUTSIDE_UNION", "1") == "1")
        all_allowed = set()
        if outside_union_fix:
            for saved_item in pending_diagnostics.values():
                all_allowed.update(saved_item["allowed"])
        for component, saved in pending_diagnostics.items():
            core = saved["core"]
            text = saved["text"]
            missing = saved["protected"].difference(all_mapped)
            if outside_union_fix:
                outside = saved["actual"].difference(all_allowed)
            else:
                outside = saved["actual"].difference(saved["allowed"])
            if scope_neg_fix and outside:
                outside = {
                    position
                    for position in outside
                    if str(groups[position[0]]["tokens"][position[1]].get("dep")
                           or "") != "neg"
                }
            if (scope_addressee_fix and component == "agent"
                    and (missing or outside)
                    and (imperative_root or source_has_addressee)):
                affected_forms = {
                    str(groups[sentence_index]["tokens"][index].get("text")
                        or "").casefold()
                    for sentence_index, index in missing | outside
                }
                if affected_forms and affected_forms <= addressee_forms:
                    missing = set()
                    outside = set()
            # RULE_RISK_SCOPE_RELOCATE=0 taastab eelmise kaitumise: sama
            # sonavormi korduvesinemine ('... if EPA disapproves a plan, EPA
            # is required ...') joondatakse moni kord valele esinemiskohale.
            # Kui valjas- ja puuduvate positsioonide sonavormid langevad
            # kokku, on komponendi SISU sailitatud -- tegu on esinemiskoha
            # kahesusega, mitte skoobimuutusega.
            if missing and outside and os.environ.get(
                    "RULE_RISK_SCOPE_RELOCATE", "1") == "1":
                missing_forms = sorted(
                    str(groups[sentence_index]["tokens"][index].get("text")
                        or "").casefold()
                    for sentence_index, index in missing
                )
                outside_forms = sorted(
                    str(groups[sentence_index]["tokens"][index].get("text")
                        or "").casefold()
                    for sentence_index, index in outside
                )
                if missing_forms == outside_forms:
                    missing = set()
                    outside = set()
            if not core and not text:
                status = "not_applicable"
            elif not expected:
                status = "unresolved"
            elif saved["located_status"] == "unresolved":
                status = "unresolved"
            elif missing or outside:
                status = "partial"
            else:
                status = "aligned"
            component_diagnostics[component] = {
                "status": status,
                "missing_protected_positions": [
                    list(position) for position in sorted(missing)
                ],
                "outside_allowed_positions": [
                    list(position) for position in sorted(outside)
                ],
                "missing_protected_text": _position_text(groups, missing),
                "outside_allowed_text": _position_text(groups, outside),
            }

    # kimi-fixSR1: cue-eelse ulatusematerjali puudumine esitatakse
    # pseudokomponendina, et see oleks nahtav comparison.components all
    # ja et scope_status arvutus (allpool) selle arvestaks.
    # kimi-fixSR2: sama pseudokomponent kannab ka seose/kvantori/eituse
    # rikkumisi (relation_changes).
    scope_restriction_fail = bool(
        preposed_missing_protected or preposed_relation_failures)
    scope_restriction_review = bool(
        preposed_missing_review or preposed_relation_reviews)
    if scope_restriction_fail or scope_restriction_review:
        missing_preposed = (
            preposed_missing_protected or preposed_missing_review)
        component_diagnostics["scope_restriction"] = {
            "status": "partial" if scope_restriction_fail else "review",
            "missing_protected_positions": [
                list(position) for position in sorted(missing_preposed)
            ],
            "outside_allowed_positions": [],
            "missing_protected_text": _position_text(
                groups, missing_preposed),
            "outside_allowed_text": "",
            "relation_changes": (
                preposed_relation_failures + preposed_relation_reviews),
        }

    source_scope = clause_scope | allowed_positions
    all_content = _semantic_positions(
        groups,
        {
            (sentence_index, index)
            for sentence_index, group in enumerate(groups)
            for index in range(len(group.get("tokens") or []))
        },
    )
    excluded_context = all_content.difference(source_scope)
    background_context = excluded_context.difference(required_positions)

    has_parser_scope = bool(expected and clause_scope)
    statuses = set(
        str(detail.get("status") or "")
        for detail in component_diagnostics.values()
    )
    if not has_parser_scope or str(clause_analysis.get("status") or "") == "unresolved":
        scope_status = "unresolved"
    elif "partial" in statuses:
        scope_status = "partial"
    elif "unresolved" in statuses:
        scope_status = "unresolved"
    elif "review" in statuses:
        # kimi-fixSR1: review-kategooria cue-eelse materjali kadumine
        scope_status = "review"
    else:
        scope_status = "aligned"

    anchor = selected.get("anchor") or {}
    anchor_position = None
    if (isinstance(anchor.get("sentence_index"), int)
            and isinstance(anchor.get("token_index"), int)):
        anchor_position = [anchor["sentence_index"], anchor["token_index"]]
    source_record = {
        "version": NORMATIVE_SCOPE_VERSION,
        "status": "resolved" if has_parser_scope else "unresolved",
        "anchor": {
            "kind": str(anchor.get("kind") or ""),
            "cue": str(anchor.get("cue") or ""),
            "position": anchor_position,
            "action_roots": clause_analysis.get("action_roots") or [],
            "condition_heads": clause_analysis.get("condition_heads") or [],
        },
        "source_positions": [list(position) for position in sorted(source_scope)],
        "source_text": _position_text(groups, source_scope),
        "protected_positions": [list(position) for position in sorted(required_positions)],
        "protected_text": _position_text(groups, required_positions),
        "allowed_context_positions": [
            list(position) for position in sorted(allowed_positions.difference(required_positions))
        ],
        "excluded_context_positions": [
            list(position) for position in sorted(excluded_context)
        ],
        "excluded_context_text": _position_text(groups, excluded_context),
        "background_context_positions": [
            list(position) for position in sorted(background_context)
        ],
        "preposed_scope": preposed_entries,
        "components": expected_components,
    }
    mapped_positions = set()
    for item in actual_components.values():
        mapped_positions.update(_scope_positions(item.get("positions")))
    extracted_record = {
        "version": NORMATIVE_SCOPE_VERSION,
        "status": scope_status,
        "rule_text": " ".join(str(rule_text or "").split()),
        "mapped_source_positions": [
            list(position) for position in sorted(
                mapped_positions
            )
        ],
        "components": actual_components,
    }
    comparison_status = {
        "aligned": "preserved",
        "partial": "changed",
        "review": "review",
        "unresolved": "unresolved",
    }.get(scope_status, "unresolved")
    comparison = {
        "status": comparison_status,
        "reason": {
            "preserved": "all protected component material maps inside the normative source unit",
            "changed": "one or more protected source positions are missing or outside the selected unit",
            "review": "cue-preposed scope material of unclear status is missing from the rule",
            "unresolved": "the source clause or a component could not be aligned deterministically",
        }[comparison_status],
        "components": component_diagnostics,
    }
    if preposed_missing_protected or preposed_relation_failures:
        # kimi-fixSR1/fixSR2: kaitstud cue-eelse ulatusematerjali kadumine
        # voi seose poordumine on toeendatud komponent-joondumisest
        # soltumatult -- komponentide ebaselgus ei tohi seda review-le
        # alandada (vrdl _deterministic_acceptance erand normative_scope
        # jaoks).
        comparison["alignment_independent"] = True
    return {
        "version": NORMATIVE_SCOPE_VERSION,
        "source": source_record,
        "extracted": extracted_record,
        "comparison": comparison,
    }


_CONDITION_OPERATOR_RE = re.compile(
  r"(?P<IFF>\bif\s+and\s+only\s+if\b)|"
  r"(?P<ONLY_IF>\bonly\s+if\b)|"
  r"(?P<EXCEPT_WHEN>\bexcept\s+when\b)|"
  r"(?P<PROVIDED_THAT>\bprovid(?:ed|ing)\s+that\b)|"
  r"(?P<IN_EVENT_THAT>\bin\s+(?:the\s+)?event\s+that\b)|"
  r"(?P<AS_LONG_AS>\bas\s+long\s+as\b)|"
  r"(?P<SO_LONG_AS>\bso\s+long\s+as\b)|"
  r"(?P<IN_CASE>\bin\s+case\b)|"
  r"(?P<UNLESS>\bunless\b)|"
  r"(?P<PRIOR_TO>\bprior\s+to\b)|"
  r"(?P<BEFORE>\bbefore\b)|"
  r"(?P<AFTER>\bafter\b)|"
  r"(?P<UNTIL>\buntil\b)|"
  r"(?P<ONCE>\bonce\b)|"
  r"(?P<WHENEVER>\bwhenever\b)|"
  r"(?P<WHEN>\bwhen\b)|"
  r"(?P<WHERE>\bwhere\b)|"
    r"(?P<IF>\bif\b)",
    re.IGNORECASE,
)


def _condition_operator_shape(marker_type: str) -> dict[str, str]:
    marker = str(marker_type or "").upper()
    if marker in {"ONLY_IF", "IFF"}:
        return {
            "relation": "prerequisite" if marker == "ONLY_IF" else "biconditional",
            "direction": "action_to_condition" if marker == "ONLY_IF" else "bidirectional",
            "antecedent_polarity": "positive",
            "temporal_relation": "none",
        }
    if marker in {"UNLESS", "EXCEPT_WHEN", "IF_NOT"}:
        return {
            "relation": "exception",
            "direction": "condition_to_action",
            "antecedent_polarity": "negative",
            "temporal_relation": "none",
        }
    if marker in {"PRIOR_TO", "BEFORE", "AFTER", "UNTIL", "ONCE"}:
        return {
            "relation": "temporal",
            "direction": "condition_to_action",
            "antecedent_polarity": "positive",
            "temporal_relation": marker,
        }
    if marker in {"IF", "WHEN", "WHENEVER", "WHERE", "PROVIDED_THAT",
                  "IN_EVENT_THAT", "AS_LONG_AS", "SO_LONG_AS", "IN_CASE"}:
        return {
            "relation": "activation",
            "direction": "condition_to_action",
            "antecedent_polarity": "positive",
            "temporal_relation": "none",
        }
    return {
        "relation": "unknown",
        "direction": "unknown",
        "antecedent_polarity": "unknown",
        "temporal_relation": "unknown",
    }


def _condition_marker_from_keyword(keyword: Any) -> str:
    normalized = " ".join(str(keyword or "").casefold().split())
    aliases = {
        "if": "IF",
        "only if": "ONLY_IF",
        "if and only if": "IFF",
        "when": "WHEN",
        "whenever": "WHENEVER",
        "where": "WHERE",
        "unless": "UNLESS",
        "except when": "EXCEPT_WHEN",
        "as long as": "AS_LONG_AS",
        "so long as": "SO_LONG_AS",
        "in case": "IN_CASE",
        "provided": "PROVIDED_THAT",
        "provided that": "PROVIDED_THAT",
        "providing": "PROVIDED_THAT",
        "providing that": "PROVIDED_THAT",
        "in event that": "IN_EVENT_THAT",
        "in the event that": "IN_EVENT_THAT",
        "prior to": "PRIOR_TO",
        "before": "BEFORE",
        "after": "AFTER",
        "until": "UNTIL",
        "once": "ONCE",
    }
    return aliases.get(normalized, "")


def _condition_operator_from_source(
    source: str, condition_text: str, present: bool,
) -> dict[str, Any]:
    if not present:
        return {"status": "not_applicable", "marker_type": "NONE",
                **_condition_operator_shape("")}
    text = str(source or "")
    candidates = []
    for match in _CONDITION_OPERATOR_RE.finditer(text):
        marker = next(
            (name for name, value in match.groupdict().items() if value), ""
        )
        candidates.append((match.start(), match.end(), marker, match.group(0)))
    if not candidates:
        return {"status": "unresolved", "marker_type": "UNKNOWN",
                "evidence": [], **_condition_operator_shape("")}

    condition_start = text.casefold().find(str(condition_text or "").casefold())
    selected = None
    if condition_start >= 0:
        preceding = [
            candidate for candidate in candidates
            if candidate[0] <= condition_start and condition_start - candidate[1] <= 4
        ]
        if preceding:
            selected = max(preceding, key=lambda item: item[1])
    if selected is None and len(candidates) == 1:
        selected = candidates[0]
    if selected is None:
        return {
            "status": "unresolved",
            "marker_type": "AMBIGUOUS",
            "evidence": [candidate[3] for candidate in candidates],
            **_condition_operator_shape(""),
        }
    marker = selected[2]
    return {
        "status": "parsed",
        "marker_type": marker,
        "evidence": [selected[3]],
        **_condition_operator_shape(marker),
    }


def _condition_operator_from_rule(
    rule_text: str, deontic: dict, present: bool,
) -> dict[str, Any]:
    if not present:
        return {"status": "not_applicable", "marker_type": "NONE",
                **_condition_operator_shape("")}
    text = " ".join(str(rule_text or "").casefold().split())
    rendered_marker = ""
    if re.match(r"^if\s+not\s*\(", text):
        rendered_marker = "IF_NOT"
    elif re.match(r"^if\b", text):
        rendered_marker = "IF"
        rendered_payload = re.match(
            r"^if\s+(?P<payload>.*?)\s+then\b", text,
            re.IGNORECASE | re.DOTALL,
        )
        if rendered_payload:
            marker_match = _CONDITION_OPERATOR_RE.match(
                rendered_payload.group("payload").strip(),
            )
            if marker_match:
                rendered_marker = next(
                    (name for name, value in marker_match.groupdict().items()
                     if value),
                    "IF",
                )
    metadata_marker = _condition_marker_from_keyword(deontic.get("condition_keyword"))
    marker = metadata_marker or rendered_marker
    if not marker:
        return {"status": "unresolved", "marker_type": "UNKNOWN",
                "evidence": [], **_condition_operator_shape("")}

    metadata_shape = _condition_operator_shape(marker)
    rendered_shape = _condition_operator_shape(rendered_marker)
    canonical_surface_normalization = (
        rendered_marker == "IF"
        and metadata_marker in {
            "ONLY_IF", "WHEN", "WHENEVER", "WHERE", "PROVIDED_THAT",
            "IN_EVENT_THAT", "AS_LONG_AS", "SO_LONG_AS", "IN_CASE",
        }
    ) or (
        rendered_marker == "IF_NOT"
        and metadata_marker in {"UNLESS", "EXCEPT_WHEN"}
    )
    rendering_conflict = bool(
        rendered_marker
        and metadata_marker
        and rendered_marker != metadata_marker
        and not canonical_surface_normalization
    )
    return {
        "status": "conflict" if rendering_conflict else "parsed",
        "marker_type": marker,
        "rendered_marker_type": rendered_marker or "UNKNOWN",
        "evidence": [value for value in (
            str(deontic.get("condition_keyword") or ""), rendered_marker
        ) if value],
        **(rendered_shape if rendering_conflict else metadata_shape),
    }


def _rendered_condition_payload(
    rule_text: str, operator: dict[str, Any], fallback: str,
) -> str:
    match = re.match(
        r"^\s*if\s+(?P<condition>.*?)\s+then\b",
        str(rule_text or ""), re.IGNORECASE | re.DOTALL,
    )
    if not match:
        return str(fallback or "")
    payload = match.group("condition").strip()
    if str(operator.get("rendered_marker_type") or "") == "IF_NOT":
        payload = re.sub(r"^not\s*\(\s*", "", payload, flags=re.IGNORECASE)
        payload = re.sub(r"\s*\)\s*$", "", payload)
    return payload


def _condition_negation_signature(
    frames: Iterable[dict], text: str, present: bool,
) -> dict[str, Any]:
    if not present:
        return {"status": "not_applicable", "negated": False, "anchors": []}
    frame_anchors = sorted({
        str(frame.get("lemma") or "")
        for frame in frames if bool(frame.get("negated"))
    })
    lexical_anchors = re.findall(
        r"\b(?:not|never|no|without)\b", str(text or ""), re.IGNORECASE,
    )
    anchors = frame_anchors + [anchor.casefold() for anchor in lexical_anchors]
    return {
        "status": "parsed" if str(text or "").strip() else "unresolved",
        "negated": bool(anchors),
        "anchors": list(dict.fromkeys(anchors)),
    }


def _deontic_normal_form(modality: dict, scope_predicates: Iterable[str]) -> dict:
    value = str((modality or {}).get("value") or "unknown").casefold()
    mapping = {
        "obligation": ("obligation", "positive"),
        "prohibition": ("obligation", "negative"),
        "permission": ("permission", "positive"),
        "recommendation": ("recommendation", "positive"),
        # Exemption cancels an obligation; it is not a negative action duty.
        "exemption": ("exemption", "not_applicable"),
        "constitutive": ("constitutive", "not_applicable"),
        "explicit_conditional": ("unspecified", "unresolved"),
    }
    operator, polarity = mapping.get(value, ("unknown", "unresolved"))
    return {
        "status": str((modality or {}).get("status") or "unresolved"),
        "operator": operator,
        "proposition_polarity": polarity,
        "source_category": value,
        "anchors": list((modality or {}).get("anchors") or []),
        "scope_predicates": sorted({str(item) for item in scope_predicates if item}),
    }


def build_semantic_signatures(
    source_sentence: str,
    deontic: dict | str,
    annotation: Any,
    method: str = "",
    rule_text: str = "",
) -> dict:
    """Build independent source/rule signatures and compare their structure."""
    value = _json_value(deontic, {})
    deontic = value if isinstance(value, dict) else {}
    groups = _groups(annotation)
    rule_type = str(deontic.get("rule_type") or "normative").casefold()
    modal_type = str(deontic.get("modal_type") or "").casefold()
    if rule_type == "constitutive":
        modal_type = "constitutive"

    if not groups:
        empty = {
            "signature_version": SIGNATURE_VERSION,
            "status": "unresolved",
            "rule_kind": rule_type,
        }
        empty_scope = {
            "version": NORMATIVE_SCOPE_VERSION,
            "status": "unresolved",
            "reason": "source annotation is unavailable",
            "source": {"status": "unresolved", "positions": []},
            "extracted": {"status": "unresolved", "mapped_source_positions": []},
            "comparison": {
                "status": "unresolved",
                "reason": "source annotation is unavailable",
                "components": {},
            },
        }
        return {
            "signature_version": SIGNATURE_VERSION,
            "source_signature": empty,
            "rule_signature": empty,
            "normative_scope": empty_scope,
            "comparison": {
                "status": "review",
                "fields": {},
                "failures": [],
                "unresolved": ["annotation"],
            },
        }

    clause_analysis = analyze_normative_clause(
        groups, str(source_sentence or ""), str(method or ""), rule_type,
    )
    clause_analysis = _align_independent_clause(clause_analysis, deontic, groups)
    clause_analysis = _strip_inquiry_if_from_clause_analysis(
        clause_analysis, groups)
    component_span_comparison = _compare_expected_component_spans(
        groups, clause_analysis, deontic, str(method or ""),
    )
    source_predicates: dict[tuple[int, int], str] = {}
    condition_heads = {
        tuple(position) for position in clause_analysis.get("condition_heads", [])
        if isinstance(position, list) and len(position) == 2
    }
    condition_scope = {
        tuple(position) for position in clause_analysis.get("condition_scope", [])
        if isinstance(position, list) and len(position) == 2
    }
    located_source = _locate_component_positions(groups, str(source_sentence or ""))
    source_text_scope = {
        tuple(position) for position in located_source.get("positions") or []
        if isinstance(position, (list, tuple)) and len(position) == 2
    }
    independent_action_roots = {
        tuple(position) for position in clause_analysis.get("action_roots", [])
        if isinstance(position, list) and len(position) == 2
    }
    root_positions: set[tuple[int, int]] = set()
    modal_heads: set[tuple[int, int]] = set()
    modal_head_lemmas: dict[tuple[int, int], set[str]] = defaultdict(set)
    action_scope: set[tuple[int, int]] = set()
    action_predicate_positions: set[tuple[int, int]] = set()
    source_numbers = set()
    source_number_positions: dict[tuple[int, int], str] = {}
    source_quantifiers = set()
    lexical_condition_marker = bool(re.search(
        r"\b(?:if|when|whenever|unless|provided\s+that|until|"
        r"in\s+(?:the\s+)?event\s+that|where\s+(?:possible|applicable|"
        r"appropriate|required))\b",
        str(source_sentence or ""), re.IGNORECASE,
    ))
    if lexical_condition_marker and not condition_heads \
            and _inquiry_if_clause_heads(groups):
        # Ainus 'if'-vihje võib olla teadmis-verbi küsimus-komplement
        # ('determine if ...') -- see pole tingimusmarker.
        lexical_condition_marker = _non_inquiry_condition_marker_present(
            groups, str(source_sentence or ""))
    for sentence_index, group in enumerate(groups):
        tokens = group["tokens"]
        child_map = _children(tokens)
        for index, token in enumerate(tokens):
            lemma = _token_lemma(token)
            pos = str(token.get("pos") or "")
            dep = str(token.get("dep") or "")
            if pos in {"VERB", "AUX"} and dep in _PREDICATE_DEPS:
                source_predicates[(sentence_index, index)] = lemma
            if dep == "ROOT" and pos in {"VERB", "AUX"}:
                root_positions.add((sentence_index, index))
            if lemma in {"must", "shall", "should", "may"} and pos == "AUX" \
                    and isinstance(token.get("head"), int):
                head = int(token["head"])
                if 0 <= head < len(tokens):
                    modal_heads.add((sentence_index, head))
                    modal_head_lemmas[(sentence_index, head)].add(lemma)

        sentence_modal_heads = {
            position for position in modal_heads
            if position[0] == sentence_index and position not in condition_scope
        }
        modal_depths = {
            position: _dependency_depth(tokens, position[1])
            for position in sentence_modal_heads
        }
        min_modal_depth = min(modal_depths.values(), default=None)
        outermost_modal_heads = {
            position for position, depth in modal_depths.items()
            if depth == min_modal_depth
        }
        independent_in_sentence = {
            position for position in independent_action_roots
            if position[0] == sentence_index and position not in condition_scope
        }
        selected_heads = independent_in_sentence or outermost_modal_heads
        if (str(method) == "heading_conditional" and lexical_condition_marker
                and not condition_heads):
            selected_heads = set()
        seeds = {
            index for sent, index in (selected_heads or root_positions)
            if sent == sentence_index
        }
        pending = list(seeds)
        action_indices = set(seeds)
        while pending:
            parent = pending.pop()
            parent_lemma = _token_lemma(tokens[parent])
            for child in child_map.get(parent, []):
                dep = str(tokens[child].get("dep") or "")
                has_own_modal = any(
                    str(tokens[grandchild].get("dep") or "") == "aux"
                    and _token_lemma(tokens[grandchild]) in _MODAL_LEMMAS
                    for grandchild in child_map.get(child, [])
                )
                if dep == "conj" and child not in seeds and has_own_modal:
                    continue
                follows_action = (
                    dep == "conj"
                    or (dep in {"xcomp", "ccomp"}
                        and parent_lemma in _ACTION_CARRIER_LEMMAS)
                )
                if (follows_action
                        and str(tokens[child].get("pos") or "") in {"VERB", "AUX"}
                        and child not in action_indices):
                    action_indices.add(child)
                    pending.append(child)
            if parent_lemma in _ACTION_CARRIER_LEMMAS:
                for complement in _carrier_complements(tokens, parent, child_map):
                    if complement not in action_indices:
                        action_indices.add(complement)
                        pending.append(complement)
        for index in action_indices:
            if (sentence_index, index) in condition_scope:
                continue
            action_scope.add((sentence_index, index))
            action_scope.update(
                (sentence_index, child)
                for child in _bounded_action_descendants(
                    index, tokens, child_map, action_indices)
                if (sentence_index, child) not in condition_scope
            )

        for index in action_indices:
            position = (sentence_index, index)
            if str(tokens[index].get("pos") or "") in {"VERB", "AUX"}:
                source_predicates.setdefault(position, _token_lemma(tokens[index]))
            if position in source_predicates and position not in condition_scope:
                action_predicate_positions.add(position)

    condition_predicate_positions = set(source_predicates).intersection(condition_scope)
    filtered_action_positions = set()
    for sentence_index, index in action_predicate_positions:
        tokens = groups[sentence_index]["tokens"]
        child_map = _children(tokens)
        lemma = _token_lemma(tokens[index])
        complements = _carrier_complements(tokens, index, child_map)
        if lemma in _ACTION_CARRIER_LEMMAS and complements:
            continue
        if lemma == "note" and str(source_sentence).lstrip().casefold().startswith("note:"):
            continue
        filtered_action_positions.add((sentence_index, index))
    action_predicate_positions = filtered_action_positions

    source_condition_frames = [
        _source_frame(groups, sentence_index, index)
        for sentence_index, index in sorted(condition_predicate_positions)
    ]
    source_action_frames = [
        _source_frame(groups, sentence_index, index)
        for sentence_index, index in sorted(action_predicate_positions)
    ]
    source_event_aspects = _event_aspect_signature(groups, source_action_frames)
    if rule_type == "constitutive":
        relation = _constitutive_relation_from_source(source_sentence)
        source_action_frames = ([{
            "lemma": relation,
            "sentence_index": None,
            "token_index": None,
            "negated": False,
            "arguments": [],
        }] if relation != "unknown" else [])
        source_condition_frames = []
        source_event_aspects = []
        condition_heads.clear()
        condition_scope.clear()
    semantic_action_scope = set()
    for sentence_index, index in action_predicate_positions:
        tokens = groups[sentence_index]["tokens"]
        child_map = _children(tokens)
        selected_in_sentence = {
            position for sent, position in action_predicate_positions
            if sent == sentence_index
        }
        semantic_action_scope.update(
            (sentence_index, child)
            for child in _bounded_action_descendants(
                index, tokens, child_map, selected_in_sentence)
            if (sentence_index, child) not in condition_scope
        )
    relevant_positions = condition_scope | semantic_action_scope
    for sentence_index, index in relevant_positions:
        token = groups[sentence_index]["tokens"][index]
        lemma = _token_lemma(token)
        if str(token.get("pos") or "") == "NUM" and lemma:
            source_numbers.add(lemma)
            source_number_positions[(sentence_index, index)] = lemma
        if lemma in _QUANTIFIERS:
            source_quantifiers.add(lemma)

    primary_action_frames = [
        frame for frame in source_action_frames
        if (frame.get("sentence_index"), frame.get("token_index"))
        in independent_action_roots
    ]
    if not primary_action_frames and source_action_frames:
        primary_action_frames = [source_action_frames[0]]
    bearer_candidates = [
        candidate for candidate in clause_analysis.get("norm_bearer_candidates", [])
        if isinstance(candidate, dict)
    ]
    source_agent_head_set = {
        str(candidate.get("head") or "")
        for candidate in bearer_candidates
        if candidate.get("syntactic_role") != "patient" and candidate.get("head")
    }
    # Keep a syntax-only fallback only when the independent clause analyser
    # could not identify a candidate at all. Passive patients are deliberately
    # excluded: they are regulated objects, not expressed actors.
    if not bearer_candidates:
        for frame in primary_action_frames:
            explicit_passive_agents = {
                argument["head"] for argument in frame["arguments"]
                if argument["role"] == "prep_by" and argument.get("head")
            }
            if explicit_passive_agents:
                source_agent_head_set.update(explicit_passive_agents)
            else:
                source_agent_head_set.update(
                    argument["head"] for argument in frame["arguments"]
                    if argument["role"] == "subject" and argument.get("head")
                )
    source_agent_heads = sorted(source_agent_head_set)
    source_agent_scope = {
        tuple(position)
        for candidate in bearer_candidates
        if candidate.get("syntactic_role") != "patient"
        for position in candidate.get("span_positions") or []
        if isinstance(position, list) and len(position) == 2
    }
    protected_agent_scope = {
        tuple(position)
        for candidate in bearer_candidates
        if candidate.get("decision") == "accepted"
        and candidate.get("syntactic_role") != "patient"
        for position in candidate.get("span_positions") or []
        if isinstance(position, list) and len(position) == 2
    }
    semantic_operator_action_scope = semantic_action_scope.difference(
        source_agent_scope
    )
    expected_action_scope = {
        tuple(position)
        for position in (
            clause_analysis.get("expected_spans") or {}
        ).get("action_allowed", [])
        if isinstance(position, list) and len(position) == 2
    }
    protected_action_scope = (
        expected_action_scope or semantic_operator_action_scope
    ).difference(source_agent_scope)
    for frame in source_action_frames:
        sentence_index = frame.get("sentence_index")
        if not isinstance(sentence_index, int) or not (0 <= sentence_index < len(groups)):
            continue
        tokens = groups[sentence_index]["tokens"]
        child_map = _children(tokens)
        predicate_index = frame.get("token_index")
        for argument in frame.get("arguments") or []:
            token_index = argument.get("token_index")
            if (argument.get("role") == "norm_source"
                    or not isinstance(token_index, int)
                    or not (0 <= token_index < len(tokens))):
                continue
            if (isinstance(predicate_index, int) and token_index < predicate_index
                    and argument.get("role") != "patient"):
                continue
            protected_action_scope.update(
                (sentence_index, index)
                for index in _descendants(token_index, child_map)
                if (sentence_index, index) not in condition_scope
            )
    if source_text_scope:
        protected_action_scope.intersection_update(source_text_scope)
    # iter19 coordination_scope verifikaatori-parandus: allika-poolne
    # koordinatsiooni-tuvastus oli seni puhtalt süntaktiliste skoopide
    # põhjal, reegli-poolne aga komponendi-teksti allikaasukohtade põhjal
    # (_locate_component_positions). Kui komponendi tekst esineb allikas
    # sona-sõnalt, on selles tekstis olev koordinatsioon tõendatult allika
    # päritolu -- lisa asukohad allika signatuuri, et detektsioon oleks
    # sümmeetriline. Konjunkti-langed jäävad nähtavaks, sest süntaktiline
    # skoop säilib: langenud konjunkt on allika skoobis, aga puudub
    # komponendi tekstist ja reegli signatuurist.
    coordination_agent_scope = set(protected_agent_scope)
    coordination_condition_scope = set(condition_scope)
    coordination_action_scope = set(protected_action_scope)
    coordination_agent_scope.update(map(
        tuple, _locate_component_positions(
            groups, str(_entry(deontic, "agent").get("text") or ""),
        ).get("positions") or []))
    coordination_condition_scope.update(map(
        tuple, _locate_component_positions(
            groups, str(_entry(deontic, "condition").get("text") or ""),
        ).get("positions") or []))
    for coordination_component in ("action", "else_action"):
        coordination_action_scope.update(map(
            tuple, _locate_component_positions(
                groups,
                str(_entry(deontic, coordination_component).get("text") or ""),
            ).get("positions") or []))
    # "unless"-erindite tingimustekstid kuuluvad samuti tingimuskihti.
    for exception in deontic.get("exceptions") or []:
        if not isinstance(exception, dict):
            continue
        exception_condition = exception.get("condition") or {}
        if not isinstance(exception_condition, dict):
            continue
        coordination_condition_scope.update(map(
            tuple, _locate_component_positions(
                groups, str(exception_condition.get("text") or ""),
            ).get("positions") or []))
    source_coordination_scope = (
        coordination_agent_scope
        | coordination_condition_scope
        | coordination_action_scope
    )
    source_coordination_scope = _without_dangling_coordination_connectors(
        groups, source_coordination_scope,
    )
    source_coordinations = (
        _coordination_signature(groups, coordination_agent_scope, "agent")
        + _coordination_signature(
            groups, coordination_condition_scope, "condition")
        + _coordination_signature(groups, coordination_action_scope, "action")
    )
    source_coordinations = _dedupe_coordination_entries(
        _augment_coordination_evidence(
            source_coordinations,
            " ".join(_position_text(groups, source_coordination_scope)),
            "canonical",
        )
    )
    source_comparators = (
        _comparator_signature(
            " ".join(_position_text(groups, condition_scope)), "condition"
        )
        + _comparator_signature(
            " ".join(_position_text(groups, semantic_operator_action_scope)),
            "action",
        )
    )
    source_temporal_relations = (
        _temporal_signature(
            " ".join(_position_text(groups, condition_scope)), "condition"
        )
        + _temporal_signature(
            " ".join(_position_text(groups, semantic_operator_action_scope)),
            "action",
        )
    )
    temporal_condition_markers = {
        (sentence_index, index)
        for sentence_index, index in condition_scope
        if _token_lemma(groups[sentence_index]["tokens"][index])
        in {"before", "after", "until", "during", "since"}
    }
    postposed_temporal_operators = {
        _token_lemma(groups[marker_sentence]["tokens"][marker_index]).upper()
        for marker_sentence, marker_index in temporal_condition_markers
        if any(
            marker_sentence == action_sentence and marker_index > action_index
            for action_sentence, action_index in action_predicate_positions
        )
    }
    for relation in source_temporal_relations:
        if (relation.get("scope") == "condition"
                and relation.get("operator") in postposed_temporal_operators):
            relation["scope"] = "action"
    source_quantifier_bindings = (
        _quantifier_bindings(groups, source_agent_scope, "agent")
        + _quantifier_bindings(groups, condition_scope, "condition")
        + _quantifier_bindings(
            groups, semantic_operator_action_scope, "action"
        )
    )
    source_restrictive_modifiers = _deduplicate_modifier_occurrences(
        _restrictive_modifier_signature(
            groups, _expand_restrictor_scope(groups, protected_agent_scope), "agent"
        )
        + _restrictive_modifier_signature(
            groups, _expand_restrictor_scope(groups, condition_scope), "condition"
        )
        + _restrictive_modifier_signature(
            groups,
            _expand_restrictor_scope(groups, protected_action_scope),
            "action",
        )
    )
    source_noun_scope = (
        _noun_scope_signature(groups, source_agent_scope, "agent")
        + _noun_scope_signature(groups, condition_scope, "condition")
        + _noun_scope_signature(
            groups, semantic_operator_action_scope, "action"
        )
    )
    source_quantifiers.update(
        entry["quantifier"] for entry in source_quantifier_bindings
    )
    source_norm_source_units = set()
    source_norm_source_heads = set()
    selected_clause = clause_analysis.get("selected_clause")
    selected_clauses = (
        [selected_clause] if isinstance(selected_clause, dict)
        else list(clause_analysis.get("clause_candidates") or [])
    )
    for candidate in selected_clauses:
        anchor = candidate.get("anchor") or {}
        bearer = candidate.get("norm_bearer_candidate") or {}
        if (anchor.get("kind") != "lexical_normative"
                or bearer.get("syntactic_role") != "inherited_object"):
            continue
        sentence_index = anchor.get("sentence_index")
        anchor_index = anchor.get("token_index")
        if not isinstance(sentence_index, int) or not isinstance(anchor_index, int):
            continue
        tokens = groups[sentence_index]["tokens"]
        child_map = _children(tokens)
        for subject in child_map.get(anchor_index, []):
            if str(tokens[subject].get("dep") or "") != "nsubj":
                continue
            bearer_index = bearer.get("token_index")
            if isinstance(bearer_index, int) and subject == bearer_index:
                continue
            resolved_subject = subject
            if _token_lemma(tokens[subject]) in {"that", "which", "who", "whom"}:
                antecedent = _relative_antecedent(
                    tokens, anchor_index, subject,
                )
                if antecedent is not None:
                    resolved_subject = antecedent
            source_norm_source_heads.add(
                _token_lemma(tokens[resolved_subject])
            )
            source_norm_source_units.update(
                _norm_source_mention_lemmas(
                    tokens, resolved_subject, child_map,
                )
            )

    source_norm_sources = sorted(source_norm_source_heads | {
        argument["head"]
        for frame in primary_action_frames
        for argument in frame["arguments"]
        if argument["role"] == "norm_source" and argument.get("head")
    })
    aligned_source_agent_positions = _ordered_component_source_positions(
        groups, str(_entry(deontic, "agent").get("text") or ""),
    )
    source_argument_refs = []
    for frame in source_action_frames:
        frame_sentence_index = frame.get("sentence_index")
        predicate_index = frame.get("token_index")
        for argument in frame["arguments"]:
            role = str(argument.get("role") or "")
            argument_index = argument.get("token_index")
            if role in {"subject", "norm_source", "prep_under", "prep_by"} \
                    or not argument.get("head"):
                continue
            # With active normative predicates (``the rule prohibits
            # facilities from ...``), their object is the addressee selected
            # as the rule agent.  It is not an entity argument of the
            # regulated action and must not be required a second time under
            # the carrier predicate.
            if (isinstance(frame_sentence_index, int)
                    and isinstance(argument_index, int)
                    and (
                        (frame_sentence_index, argument_index)
                        in protected_agent_scope
                        or (
                            str(frame.get("lemma") or "")
                            in _LEXICAL_NORMATIVE_CARRIER_LEMMAS
                            and (frame_sentence_index, argument_index)
                            in aligned_source_agent_positions
                        )
                    )):
                continue
            # A prepositional phrase before the governed action commonly marks
            # legal basis or discourse context (``under the 1990 Act``, ``in
            # addition``).  It is not an action argument that the rendered
            # action must repeat.  Postposed complements remain mandatory.
            if (role.startswith("prep_")
                    and isinstance(argument_index, int)
                    and isinstance(predicate_index, int)
                    and argument_index < predicate_index):
                continue
            source_argument_refs.append(argument)
    source_argument_heads = sorted({
        argument["head"]
        for argument in source_argument_refs
    })
    source_argument_roles = _argument_role_bindings(
        source_action_frames, source_argument_refs
    )

    # Numbers in preposed legal/discourse adjuncts belong to provenance rather
    # than to the regulated proposition.  Keep numbers in conditions and from
    # the governed action onward; fronted temporal conditions are handled by
    # the condition component and its explicit marker.
    first_action_by_sentence: dict[int, int] = {}
    for sentence_index, index in action_predicate_positions:
        first_action_by_sentence[sentence_index] = min(
            index, first_action_by_sentence.get(sentence_index, index)
        )
    source_numbers = {
        value
        for position, value in source_number_positions.items()
        if (position in condition_scope
            or position[1] >= first_action_by_sentence.get(position[0], position[1]))
    }
    markers = sorted({
        _token_lemma(groups[sentence_index]["tokens"][index])
        for sentence_index, group in enumerate(groups)
        for index, token in enumerate(group["tokens"])
        if _token_lemma(token) in _CONDITION_MARKERS
        and str(token.get("dep") or "") == "mark"
    })

    if lexical_condition_marker and not condition_heads \
            and str(method) == "heading_conditional":
        source_modality = {
            "value": "explicit_conditional",
            "status": "structural",
            "anchors": [],
        }
    else:
        source_modality = _source_modality_from_structure(
            groups, action_predicate_positions, str(source_sentence or ""),
            str(method), rule_type, _entry(deontic, "action").get("text") or "",
        )
    modal_anchor_text = str(_entry(deontic, "modal").get("text") or "")
    anchor_modality = _source_modality(modal_anchor_text, "", rule_type)
    normalized_source = " ".join(str(source_sentence or "").casefold().split())
    normalized_anchor = " ".join(modal_anchor_text.casefold().split())
    compound_modal_scope = bool(re.search(
        r"\b(?:may|might|can|could)\s+(?:have|need)\s+to\b",
        normalized_source,
    ))
    anchor_grounded = bool(
        normalized_anchor
        and re.search(
            rf"(?<!\w){re.escape(normalized_anchor)}(?!\w)", normalized_source)
    )
    if (anchor_grounded
            and not compound_modal_scope
            and source_modality.get("value") not in {"prohibition", "exemption"}
            and anchor_modality.get("value") not in {"unknown", "ambiguous"}):
        source_modality = anchor_modality
    source_normativity = _source_normativity_decision(
        str(source_sentence or ""), str(method or ""), rule_type,
        source_modality, clause_analysis, groups, action_predicate_positions,
    )
    local_reduced_condition_preserved = _local_condition_is_preserved(
        str(source_sentence or ""),
        str(_entry(deontic, "action").get("text") or ""),
    )
    condition_scope_markers = {
        _token_lemma(groups[sentence_index]["tokens"][index])
        for sentence_index, index in condition_scope
        if _token_lemma(groups[sentence_index]["tokens"][index])
        in {"before", "after", "until", "during", "since"}
    }
    local_temporal_modifier = (
        local_reduced_condition_preserved
        and bool(condition_scope_markers)
        and condition_scope_markers.issubset(
            {"before", "after", "until", "during", "since"}
        )
    )
    source_condition_present = (
        (bool(condition_heads) and not local_temporal_modifier)
        or (lexical_condition_marker and not local_reduced_condition_preserved)
    )
    source_condition_operator = _condition_operator_from_source(
        str(source_sentence or ""),
        str(_entry(deontic, "condition").get("text") or ""),
        source_condition_present,
    )
    source_condition_negation = _condition_negation_signature(
        source_condition_frames,
        " ".join(_position_text(groups, condition_scope)),
        source_condition_present,
    )
    source_deontic_normal_form = _deontic_normal_form(
        source_modality,
        (frame.get("lemma") for frame in source_action_frames),
    )
    action_wordnet_profiles = []
    if re.search(r"\b(?:may|can(?:not|'t)?)\b", normalized_anchor):
        action_wordnet_profiles = [
            wordnet_action_profile(lemma)
            for lemma in sorted({
                str(frame.get("lemma") or "")
                for frame in source_action_frames
                if str(frame.get("lemma") or "")
            })
        ]
    source_signature = {
        "signature_version": SIGNATURE_VERSION,
        "status": "parsed",
        "rule_kind": rule_type,
        "normative_clause": clause_analysis,
        "expected_component_spans": dict(
            clause_analysis.get("expected_spans") or {}
        ),
        "norm_bearer": {
            "status": clause_analysis.get("norm_bearer_status", "unresolved"),
            "candidates": bearer_candidates,
        },
        "canonical_scope": {
            "agent_positions": [list(position) for position in sorted(
                source_agent_scope
            )],
            "protected_agent_positions": [list(position) for position in sorted(
                protected_agent_scope
            )],
            "condition_positions": [list(position) for position in sorted(
                condition_scope
            )],
            "action_positions": [list(position) for position in sorted(
                semantic_operator_action_scope
            )],
            "protected_action_positions": [list(position) for position in sorted(
                protected_action_scope
            )],
            "action_predicate_positions": [
                list(position) for position in sorted(action_predicate_positions)
            ],
        },
        "modality": source_modality,
        "deontic_normal_form": source_deontic_normal_form,
        "normativity": source_normativity,
        "agent_heads": source_agent_heads,
        "norm_source_heads": source_norm_sources,
        "norm_source_units": sorted(source_norm_source_units),
        "condition": {
            "present": source_condition_present,
            "status": (
                "parsed" if condition_heads else
                "unresolved" if (lexical_condition_marker
                                 and not local_reduced_condition_preserved)
                else "local_action_modifier"
                if local_reduced_condition_preserved else "absent"
            ),
            "markers": markers,
            "operator": source_condition_operator,
            "negation": source_condition_negation,
            "predicates": [_compact_frame(frame) for frame in source_condition_frames],
        },
        "action": {
            "predicates": [_compact_frame(frame) for frame in source_action_frames],
            "wordnet_profiles": action_wordnet_profiles,
        },
        "event_aspects": source_event_aspects,
        "argument_heads": source_argument_heads,
        "argument_roles": source_argument_roles,
        "coordinations": source_coordinations,
        "comparators": source_comparators,
        "temporal_relations": source_temporal_relations,
        "numbers": sorted(source_numbers),
        "quantifiers": sorted(source_quantifiers),
        "quantifier_bindings": source_quantifier_bindings,
        "restrictive_modifiers": source_restrictive_modifiers,
        "noun_scope": source_noun_scope,
    }

    rule_condition_frames = _rule_frames(deontic, ("condition",), groups)
    rule_action_frames = _rule_frames(
        deontic,
        ("constitutive",) if rule_type == "constitutive"
        else ("action", "else_action"),
        groups,
    )
    aligned_rule_action_positions = _ordered_component_source_positions(
        groups, " ".join(
            str(_entry(deontic, component).get("text") or "")
            for component in ("action", "else_action")
        ),
    )
    rule_action_frames = _augment_frames_from_source_alignment(
        rule_action_frames, source_action_frames, aligned_rule_action_positions,
    )
    rule_event_aspects = _event_aspect_signature(groups, rule_action_frames)
    if os.environ.get("RULE_RISK_ASPECT_SCOPE", "1") == "1":
        # iter21 fixRF4: aspektivordlus peab katma MOLEMAL poolel samu
        # lahte-tegevuspredikaate. Ekstraktori komponent-semantika voib
        # kaasata tegevuse ADJUNKTI predikaate ('... or where you are
        # sleeping' -- 'sleeping' on action_scope'is, kuid lahteanaluus
        # ei loe seda tegevuspredikaadiks), mida lahte-poolne signatuur
        # teadlikult ei jälgi. Sellise rule-poolse kirje olemasolu ei ole
        # aspekti MUUTUS. Kirjed valjaspool action_scope'i voi paigutamata
        # positsiooniga jaavad alles (konservatiivne). Valvur
        # RULE_RISK_ASPECT_SCOPE=0.
        expected_action_allowed = _scope_positions(
            (clause_analysis.get("expected_spans") or {}).get("action_allowed")
        )
        compared_action_scope = action_scope | expected_action_allowed
        rule_event_aspects = [
            entry for entry in rule_event_aspects
            if not (
                isinstance(entry.get("position"), list)
                and len(entry["position"]) == 2
                and tuple(entry["position"]) in compared_action_scope
                and tuple(entry["position"]) not in action_predicate_positions
            )
        ]
    rendered_action = _rendered_action_payload(str(rule_text or ""))
    rendered_phases, rendered_viewpoints = _surface_event_features(rendered_action)
    for aspect in rule_event_aspects:
        if aspect.get("phase") != "process":
            aspect["phase"] = (
                str(aspect["phase"])
                if aspect["phase"] in rendered_phases else "process"
            )
        if aspect.get("viewpoint") in {"perfect", "progressive"}:
            aspect["viewpoint"] = (
                str(aspect["viewpoint"])
                if aspect["viewpoint"] in rendered_viewpoints else "simple"
            )
        elif len(rendered_viewpoints) == 1:
            aspect["viewpoint"] = next(iter(rendered_viewpoints))
    agent_entry = _entry(deontic, "agent")
    rule_agent_units = sorted(set(_component_units(deontic, "agent")))
    rule_norm_source_units = sorted(set(
        _component_units(deontic, "normative_source")
    ))
    rule_argument_refs = [
        argument
        for frame in rule_action_frames
        for argument in frame.get("arguments") or []
        if argument.get("role") not in {"subject", "norm_bearer"}
    ]
    rule_argument_heads = sorted({
        unit
        for argument in rule_argument_refs
        for unit in _text_units(argument.get("canonical") or argument.get("head"))
    })
    rule_argument_roles = _argument_role_bindings(
        rule_action_frames, rule_argument_refs
    )
    component_units = set()
    for component in ("agent", "condition", "action", "else_action"):
        component_units.update(_component_units(deontic, component))
    condition_text = str(_entry(deontic, "condition").get("text") or "").strip()
    assigned_modality = {
        "value": modal_type or "unknown",
        "status": "assigned" if modal_type else "unresolved",
        "anchors": [str(_entry(deontic, "modal").get("text") or "")],
    }
    observed_rule_modality = _source_modality(
        str(rule_text or ""), str(method or ""), rule_type,
    )
    if (not rule_text
            or observed_rule_modality.get("value") in {"unknown", "ambiguous"}):
        observed_rule_modality = assigned_modality
    rule_deontic_normal_form = _deontic_normal_form(
        observed_rule_modality,
        (frame.get("lemma") for frame in rule_action_frames),
    )
    rule_condition_operator = _condition_operator_from_rule(
        str(rule_text or ""), deontic, bool(condition_text),
    )
    rendered_condition_payload = _rendered_condition_payload(
        str(rule_text or ""), rule_condition_operator, condition_text,
    )
    rendered_condition_matches_component = (
        _text_units(rendered_condition_payload) == _text_units(condition_text)
    )
    rule_condition_negation = _condition_negation_signature(
        rule_condition_frames if rendered_condition_matches_component else [],
        rendered_condition_payload, bool(condition_text),
    )
    rule_condition_positions = set(map(tuple, _locate_component_positions(
        groups, condition_text,
    ).get("positions") or []))
    # iter19 coordination_scope fix: "unless"-erind renderdatakse kujul
    # "IF NOT (<exception.condition>)" ning deontic["condition"] jaab tühjaks.
    # Erindi tingimuse tekst on samuti reegli tingimuskihti kuuluv
    # koordinatsiooni-tõend -- ilma selleta jaab reegli pool sümmeetriast
    # välja (nt H000555 OR(directs, received)).
    for exception in deontic.get("exceptions") or []:
        if not isinstance(exception, dict):
            continue
        exception_condition = exception.get("condition") or {}
        if not isinstance(exception_condition, dict):
            continue
        rule_condition_positions.update(map(
            tuple, _locate_component_positions(
                groups, str(exception_condition.get("text") or ""),
            ).get("positions") or []))
    rule_agent_positions = set(map(tuple, _locate_component_positions(
        groups, str(agent_entry.get("text") or ""),
    ).get("positions") or []))
    rule_action_positions = set()
    for component in ("action", "else_action"):
        located = _locate_component_positions(
            groups, str(_entry(deontic, component).get("text") or ""),
        )
        rule_action_positions.update(map(tuple, located.get("positions") or []))
    rule_action_positions.update(_semantic_argument_positions(
        groups, deontic, ("action", "else_action")
    ))
    rule_action_positions.update(aligned_rule_action_positions)
    rule_coordinations = (
        _coordination_signature(groups, rule_agent_positions, "agent")
        + _coordination_signature(groups, rule_condition_positions, "condition")
        + _coordination_signature(groups, rule_action_positions, "action")
    )
    rule_coordination_text = " ".join(
        str(_entry(deontic, component).get("text") or "")
        for component in ("agent", "condition", "action", "else_action")
    )
    rule_coordinations = _dedupe_coordination_entries(
        _augment_coordination_evidence(
            rule_coordinations, rule_coordination_text, "components",
        )
    )
    rule_comparators = (
        _comparator_signature(condition_text, "condition")
        + _comparator_signature(" ".join(
            str(_entry(deontic, component).get("text") or "")
            for component in ("action", "else_action")
        ), "action")
    )
    condition_keyword = str(deontic.get("condition_keyword") or "").strip()
    temporal_condition_text = condition_text
    if (condition_keyword
            and not re.match(
                rf"^\s*{re.escape(condition_keyword)}\b",
                temporal_condition_text, re.IGNORECASE,
            )):
        temporal_condition_text = f"{condition_keyword} {temporal_condition_text}"
    rule_temporal_relations = (
        _temporal_signature(temporal_condition_text, "condition")
        + _temporal_signature(" ".join(
            str(_entry(deontic, component).get("text") or "")
            for component in ("action", "else_action")
        ), "action")
    )
    rule_quantifier_bindings = (
        _quantifier_bindings(groups, rule_agent_positions, "agent")
        + _quantifier_bindings(groups, rule_condition_positions, "condition")
        + _quantifier_bindings(groups, rule_action_positions, "action")
    )
    rule_restrictive_modifiers = _deduplicate_modifier_occurrences(
        _restrictive_modifier_signature(groups, rule_agent_positions, "agent")
        + _restrictive_modifier_signature(
            groups, rule_condition_positions, "condition"
        )
        + _restrictive_modifier_signature(groups, rule_action_positions, "action")
    )
    rule_noun_scope = (
        _noun_scope_signature(groups, rule_agent_positions, "agent")
        + _noun_scope_signature(groups, rule_condition_positions, "condition")
        + _noun_scope_signature(groups, rule_action_positions, "action")
    )
    rendered_comparison = _component_to_rendered_comparison(
        deontic, str(rule_text or ""), rule_type,
    )
    rendered_signature = {
        "signature_version": SIGNATURE_VERSION,
        "status": "parsed" if rule_text else "unresolved",
        "rule_kind": rule_type,
        "text": str(rule_text or ""),
        "payloads": _rendered_rule_payloads(str(rule_text or "")),
    }
    rule_signature = {
        "signature_version": SIGNATURE_VERSION,
        "status": "parsed",
        "rule_kind": rule_type,
        "component_span_alignment": component_span_comparison,
        "canonical_scope": {
            "agent_positions": [list(position) for position in sorted(
                rule_agent_positions
            )],
            "condition_positions": [list(position) for position in sorted(
                rule_condition_positions
            )],
            "action_positions": [list(position) for position in sorted(
                rule_action_positions
            )],
            "action_predicate_positions": [
                [frame.get("sentence_index"), frame.get("token_index")]
                for frame in rule_action_frames
                if frame.get("sentence_index") is not None
                and frame.get("token_index") is not None
            ],
        },
        "modality": {
            "value": modal_type or "unknown",
            "status": "assigned" if modal_type else "unresolved",
            "anchor": str(_entry(deontic, "modal").get("text") or ""),
        },
        "deontic_normal_form": rule_deontic_normal_form,
        "agent_heads": rule_agent_units,
        "agent_entity_id": agent_entry.get("entity_id"),
        "norm_source_units": rule_norm_source_units,
        "condition": {
            "present": bool(condition_text),
            "operator": rule_condition_operator,
            "negation": rule_condition_negation,
            "predicates": [_compact_frame(frame) for frame in rule_condition_frames],
        },
        "action": {
            "predicates": [_compact_frame(frame) for frame in rule_action_frames],
        },
        "event_aspects": rule_event_aspects,
        "argument_heads": rule_argument_heads,
        "argument_roles": rule_argument_roles,
        "coordinations": rule_coordinations,
        "comparators": rule_comparators,
        "temporal_relations": rule_temporal_relations,
        "numbers": sorted(
            number for number in source_numbers
            if (number in component_units
                or _unit(number) in _unit(" ".join(
                    str(_entry(deontic, component).get("text") or "")
                    for component in ("condition", "action", "else_action")
                )))
        ),
        "quantifiers": sorted(source_quantifiers.intersection(component_units)),
        "quantifier_bindings": rule_quantifier_bindings,
        "restrictive_modifiers": rule_restrictive_modifiers,
        "noun_scope": rule_noun_scope,
    }

    normative_scope = _build_normative_scope(
        groups, clause_analysis, deontic,
        str(source_sentence or ""), str(rule_text or ""),
        canonical_action_positions=protected_action_scope,
        canonical_agent_positions=protected_agent_scope,
    )
    # Keep the resolver visible on both sides of the signature.  The source
    # record is independent parser evidence; the extracted record contains
    # only component-to-source alignment and therefore cannot silently become
    # a correctness verdict.
    source_signature["normative_scope"] = normative_scope["source"]
    rule_signature["normative_scope"] = normative_scope["extracted"]

    fields = {}
    unresolved = []
    failures = []
    scope_comparison = normative_scope["comparison"]
    fields["normative_scope"] = _comparison_field(
        str(scope_comparison.get("status") or "unresolved"),
        normative_scope["source"],
        normative_scope["extracted"],
        str(scope_comparison.get("reason") or ""),
    )
    if scope_comparison.get("alignment_independent"):
        # kimi-fixSR1: kaitstud cue-eelse ulatusematerjali kadumine ei
        # soltu komponentide joondumisest; margend takistab
        # _deterministic_acceptance erandit, mis muidu alandaks selle
        # review-ks, kui moni komponent on unresolved.
        fields["normative_scope"]["alignment_independent"] = True
    # kimi-fixSR3: seose/kvantori verdikti konkreetsed pohjused
    # (nt temporal_marker_changed:before->until, quantifier_weakened)
    # nahtavaks valjas -- muidu jaab otsuse alus auditi jaoks peidetuks.
    scope_relation_changes = (
        (scope_comparison.get("components") or {}).get(
            "scope_restriction") or {}).get("relation_changes")
    if scope_relation_changes:
        fields["normative_scope"]["relation_changes"] = (
            scope_relation_changes)
    fields["component_rendering"] = _comparison_field(
        "preserved" if rendered_comparison["status"] == "pass" else "changed",
        {
            name: str(_entry(deontic, name).get("text") or "")
            for name in rendered_comparison["components"]
        },
        rendered_comparison["components"],
        "all selected components are represented in rule_text"
        if rendered_comparison["status"] == "pass"
        else "selected component is missing from its rendered rule position",
    )
    if rendered_comparison["status"] == "fail":
        fields["component_rendering"]["missing_components"] = list(
            rendered_comparison["failures"]
        )
        failures.append("component_rendering")

    for component_name, detail in (
            component_span_comparison.get("components") or {}).items():
        field_name = f"{component_name}_span"
        span_status = str(detail.get("status") or "unresolved")
        fields[field_name] = _comparison_field(
            span_status,
            {
                "core": detail.get("expected_core") or [],
                "allowed": detail.get("expected_allowed") or [],
            },
            detail.get("actual") or [],
            str(detail.get("reason") or ""),
        )
        enforcement = str(detail.get("enforcement") or "evidence")
        if enforcement == "failure":
            failures.append(field_name)

    normativity_decision = str(
        source_normativity.get("decision") or "review"
    )
    if normativity_decision == "normative":
        fields["normativity"] = _comparison_field(
            "preserved", normativity_decision, "normative",
            "; ".join(source_normativity.get("evidence") or []),
        )
    elif normativity_decision == "non_normative":
        fields["normativity"] = _comparison_field(
            "rejected", normativity_decision, "normative",
            "; ".join(source_normativity.get("evidence") or []),
        )
        failures.append("normativity")
    else:
        fields["normativity"] = _comparison_field(
            "unresolved", normativity_decision, "normative",
            "; ".join(source_normativity.get("evidence") or []),
        )
        unresolved.append("normativity")

    source_modality_value = source_modality["value"]
    rule_modality_value = rule_signature["modality"]["value"]
    # iter20 fixMF1: imperatiivne jareldus ('ALWAYS CALL 911 if ...') on
    # adressaadile suunatud kohustus -- 'must'-renderdus SAILITAB modaalse
    # jou, ei muuda seda. Sama tunnustus on juba normativity-otsuses
    # (imperative_consequent, RULE_RISK_IMPERATIVE_NORM). Source-vaartus
    # jaab 'explicit_conditional', nii et D4 metoodikamaatriks ei aktiveeru.
    # Valvur RULE_RISK_IMPERATIVE_MODALITY=0.
    imperative_obligation = (
        os.environ.get("RULE_RISK_IMPERATIVE_MODALITY", "1") == "1"
        and source_modality_value == "explicit_conditional"
        and rule_modality_value == "obligation"
        and _has_imperative_action_root(clause_analysis, groups)
    )
    if source_modality_value in {"unknown", "ambiguous"}:
        fields["modality"] = _comparison_field(
            "unresolved", source_modality_value, rule_modality_value,
            "source modality is not uniquely resolved",
        )
        unresolved.append("modality")
    elif source_modality_value == rule_modality_value:
        fields["modality"] = _comparison_field(
            "preserved", source_modality_value, rule_modality_value)
    elif imperative_obligation:
        fields["modality"] = _comparison_field(
            "preserved", source_modality_value, rule_modality_value,
            "imperative consequent carries obligation force",
        )
    elif (os.environ.get("RULE_RISK_RECOMMEND_MODALITY", "1") == "1"
            and source_modality_value == "recommendation"
            and rule_modality_value == "obligation"
            and str(rule_signature["modality"].get("anchor") or "")
            .casefold() == "should"):
        # iter20 fixMF2b: modalless_obligation meetod paneb recommend-
        # mustritele umbttuubi 'obligation', kuid renderdab 'should' --
        # deontic_normal_form (soovitus/positiivne) on juba preserved.
        # 'recommend' -> 'should' SAILITAB modaalse jou; umbttup on
        # ekstraktori liigituse detail, mitte jou muutus.
        fields["modality"] = _comparison_field(
            "preserved", source_modality_value, rule_modality_value,
            "recommend cue rendered as 'should' (recommendation force)",
        )
    else:
        fields["modality"] = _comparison_field(
            "changed", source_modality_value, rule_modality_value,
            "normative type differs from the source signal",
        )
        failures.append("modality")

    source_normal = source_signature["deontic_normal_form"]
    rule_normal = rule_signature["deontic_normal_form"]
    source_operator = source_normal["operator"]
    rule_operator = rule_normal["operator"]
    if imperative_obligation and source_operator == "unspecified" \
            and rule_operator == "obligation":
        # iter20 fixMF1: imperatiivi direktiivjoud on kohustus-operaator
        # ('CALL 911' ~ 'you must call 911'); allikas ei ole lahendamata,
        # vaid morfosuntaktiliselt imperatiivne.
        fields["deontic_operator"] = _comparison_field(
            "preserved", source_operator, rule_operator,
            "imperative consequent carries obligation force",
        )
    elif source_operator in {"unknown", "unspecified"}:
        status_value = (
            "not_applicable"
            if source_operator == rule_operator == "unspecified" else "unresolved"
        )
        fields["deontic_operator"] = _comparison_field(
            status_value, source_operator, rule_operator,
            "the source does not express a uniquely resolved deontic operator",
        )
        if status_value == "unresolved":
            unresolved.append("deontic_operator")
    elif source_operator == rule_operator:
        fields["deontic_operator"] = _comparison_field(
            "preserved", source_operator, rule_operator)
    else:
        fields["deontic_operator"] = _comparison_field(
            "changed", source_operator, rule_operator,
            "deontic force differs after normalization",
        )
        failures.append("deontic_operator")

    source_polarity = source_normal["proposition_polarity"]
    rule_polarity = rule_normal["proposition_polarity"]
    if source_polarity == rule_polarity == "not_applicable":
        fields["deontic_polarity"] = _comparison_field(
            "not_applicable", source_polarity, rule_polarity)
    elif (os.environ.get("RULE_RISK_COND_POLARITY", "1") == "1"
            and source_operator == rule_operator == "unspecified"
            and source_polarity == rule_polarity == "unresolved"):
        # iter19 fixAI3: tüüpimata tingimus molemal pool -- operaatorita
        # propositsiooni polaarsust pole midagi vorrelda (pole muutunud,
        # pole ka lahendamata). Valvur RULE_RISK_COND_POLARITY=0.
        fields["deontic_polarity"] = _comparison_field(
            "not_applicable", source_polarity, rule_polarity)
    elif (imperative_obligation and source_polarity == "unresolved"
            and rule_polarity == "positive"):
        # iter20 fixMF1: imperatiiv on positipolarne direktiiv ('CALL 911',
        # mitte 'do not call'); polaarsus on sailitatud.
        fields["deontic_polarity"] = _comparison_field(
            "preserved", source_polarity, rule_polarity,
            "imperative consequent is a positive directive",
        )
    elif source_polarity == "unresolved":
        fields["deontic_polarity"] = _comparison_field(
            "unresolved", source_polarity, rule_polarity,
            "source proposition polarity is unresolved",
        )
        unresolved.append("deontic_polarity")
    elif source_polarity == rule_polarity:
        fields["deontic_polarity"] = _comparison_field(
            "preserved", source_polarity, rule_polarity)
    else:
        fields["deontic_polarity"] = _comparison_field(
            "changed", source_polarity, rule_polarity,
            "regulated proposition polarity differs from source",
        )
        failures.append("deontic_polarity")

    source_has_condition = source_signature["condition"]["present"]
    rule_has_condition = rule_signature["condition"]["present"]
    source_condition_operator = source_signature["condition"]["operator"]
    rule_condition_operator = rule_signature["condition"]["operator"]
    condition_span_status = str((
        component_span_comparison.get("components", {}).get("condition") or {}
    ).get("status") or "")
    source_grounded_condition_unresolved = (
        not source_has_condition and rule_has_condition
        and condition_span_status == "unresolved"
    )
    if not source_has_condition and not rule_has_condition:
        fields["condition_operator"] = _comparison_field(
            "not_applicable", "NONE", "NONE")
    elif source_grounded_condition_unresolved:
        fields["condition_operator"] = _comparison_field(
            "unresolved", source_condition_operator, rule_condition_operator,
            "source-grounded condition has no independently resolved operator",
        )
        unresolved.append("condition_operator")
    elif source_condition_operator.get("status") == "unresolved" \
            or rule_condition_operator.get("status") == "unresolved":
        fields["condition_operator"] = _comparison_field(
            "unresolved", source_condition_operator, rule_condition_operator,
            "condition operator could not be uniquely resolved",
        )
        unresolved.append("condition_operator")
    else:
        operator_keys = (
            "relation", "direction", "antecedent_polarity", "temporal_relation",
        )
        source_shape = tuple(source_condition_operator.get(key) for key in operator_keys)
        rule_shape = tuple(rule_condition_operator.get(key) for key in operator_keys)
        if (rule_condition_operator.get("status") != "conflict"
                and source_shape == rule_shape):
            fields["condition_operator"] = _comparison_field(
                "preserved", source_condition_operator, rule_condition_operator,
                "surface marker may be normalized while logical direction is preserved",
            )
        else:
            fields["condition_operator"] = _comparison_field(
                "changed", source_condition_operator, rule_condition_operator,
                "condition relation, direction, or polarity differs",
            )
            failures.append("condition_operator")

    source_condition_negation = source_signature["condition"]["negation"]
    rule_condition_negation = rule_signature["condition"]["negation"]
    if not source_has_condition and not rule_has_condition:
        fields["condition_negation"] = _comparison_field(
            "not_applicable", False, False)
    elif (source_condition_negation.get("status") == "unresolved"
          or rule_condition_negation.get("status") == "unresolved"):
        fields["condition_negation"] = _comparison_field(
            "unresolved", source_condition_negation, rule_condition_negation,
            "condition-internal negation could not be resolved",
        )
        unresolved.append("condition_negation")
    elif (source_condition_negation.get("negated")
          == rule_condition_negation.get("negated")):
        fields["condition_negation"] = _comparison_field(
            "preserved", source_condition_negation, rule_condition_negation)
    else:
        fields["condition_negation"] = _comparison_field(
            "changed", source_condition_negation, rule_condition_negation,
            "condition-internal negation differs from source",
        )
        failures.append("condition_negation")

    if not source_has_condition and not rule_has_condition:
        fields["condition"] = _comparison_field(
            "not_applicable", False, False)
    elif source_has_condition and not rule_has_condition:
        fields["condition"] = _comparison_field(
            "missing", True, False, "source condition is absent from the rule")
        failures.append("condition")
    elif source_grounded_condition_unresolved:
        fields["condition"] = _comparison_field(
            "unresolved", False, True,
            "component is source-grounded but its clause role is unresolved",
        )
        unresolved.append("condition")
    elif not source_has_condition and rule_has_condition:
        fields["condition"] = _comparison_field(
            "changed", False, True, "rule introduces a condition")
        failures.append("condition")
    elif source_signature["condition"].get("status") == "unresolved":
        fields["condition"] = _comparison_field(
            "unresolved", True, True,
            "condition marker is lexical but its dependency scope is unresolved",
        )
        unresolved.append("condition")
    else:
        condition_scope_tokens = [
            groups[sentence_index]["tokens"][index]
            for sentence_index, index in condition_scope
            if str(groups[sentence_index]["tokens"][index].get("pos") or "") in _CONTENT_POS
        ]
        condition_scope_lemmas = {
            _token_lemma(token) for token in condition_scope_tokens
        }
        condition_scope_lemmas.discard("")
        rule_condition_units = set(_component_units(deontic, "condition"))
        covered_condition_tokens = sum(
            1 for token in condition_scope_tokens
            if (_token_lemma(token) in rule_condition_units
                or _unit(token.get("text")) in rule_condition_units)
        )
        coverage = (covered_condition_tokens / len(condition_scope_tokens)
                    if condition_scope_tokens else 1.0)
        source_condition_lemmas = {frame["lemma"] for frame in source_condition_frames}
        rule_condition_lemmas = {frame["lemma"] for frame in rule_condition_frames}
        predicate_text_match = all(
            _token_lemma(groups[sentence_index]["tokens"][index])
            in rule_condition_units
            or _unit(groups[sentence_index]["tokens"][index].get("text"))
            in rule_condition_units
            for sentence_index, index in condition_predicate_positions
        )
        predicate_match = (
            not source_condition_lemmas
            or source_condition_lemmas.issubset(rule_condition_lemmas)
            or source_condition_lemmas.issubset(rule_condition_units)
            or predicate_text_match
        )
        if coverage >= 0.65 and predicate_match:
            fields["condition"] = _comparison_field(
                "preserved", sorted(condition_scope_lemmas),
                sorted(rule_condition_units), f"content coverage={coverage:.3f}")
        else:
            fields["condition"] = _comparison_field(
                "changed", sorted(condition_scope_lemmas),
                sorted(rule_condition_units), f"content coverage={coverage:.3f}")
            failures.append("condition")

    source_coordination_keys = _coordination_keys(source_coordinations)
    rule_coordination_keys = _coordination_keys(rule_coordinations)
    source_coordination_scope_unresolved = any(
        str(entry.get("status") or "") in {"unresolved", "lexical_fallback"}
        for entry in source_coordinations
    )
    rule_coordination_scope_unresolved = any(
        str(entry.get("status") or "") in {"unresolved", "lexical_fallback"}
        for entry in rule_coordinations
    )
    # iter19 coordination_scope verifikaatori-parandus: kui allika ja reegli
    # koordinatsiooni-tõendid on IDENTITY-võtmete põhjal identsed (staatus,
    # operaator, liikmed), ei saa ekstraktsioon olla koordinatsiooni muutnud.
    # Seni jäid sellised juhtumid "unresolved"/"changed" staatusse, sest
    # parser ei lahendanud loetelu vaheliikmete konnektorit (X, Y, or Z) voi
    # komponendi skoobisilt erines -- see on parseri piirang, mitte
    # ekstraktsiooni muutus. Päris muutused (konjunkti langus, operaatori
    # vahetus) muudavad liikmete/operaatori multihulka ja jaavad maarama.
    coordination_evidence_identical = bool(
        source_coordinations or rule_coordinations
    ) and (
        _coordination_identity_keys(source_coordinations)
        == _coordination_identity_keys(rule_coordinations)
    )
    if not source_coordination_keys and not rule_coordination_keys:
        fields["coordination_operator"] = _comparison_field(
            "not_applicable", [], [])
    elif coordination_evidence_identical:
        fields["coordination_operator"] = _comparison_field(
            "preserved", source_coordinations, rule_coordinations,
            "identical parser evidence on both sides; extraction did not "
            "alter the coordination operator",
        )
    elif ("UNKNOWN" in set(source_coordination_keys)
          or "UNKNOWN" in set(rule_coordination_keys)
          or source_coordination_scope_unresolved):
        fields["coordination_operator"] = _comparison_field(
            "unresolved", source_coordinations, rule_coordinations,
            "coordination connector or its semantic scope is not parser-established",
        )
        unresolved.append("coordination_operator")
    elif source_coordination_keys != rule_coordination_keys:
        fields["coordination_operator"] = _comparison_field(
            "changed", source_coordinations, rule_coordinations,
            "coordination operator or semantic scope differs",
        )
        failures.append("coordination_operator")
    elif rule_coordination_scope_unresolved:
        fields["coordination_operator"] = _comparison_field(
            "unresolved", source_coordinations, rule_coordinations,
            "rule coordination connector lacks parser-established members",
        )
        unresolved.append("coordination_operator")
    else:
        fields["coordination_operator"] = _comparison_field(
            "preserved", source_coordinations, rule_coordinations)

    source_coordination_scope_keys = _coordination_scope_keys(
        source_coordinations
    )
    rule_coordination_scope_keys = _coordination_scope_keys(
        rule_coordinations
    )
    if not source_coordination_scope_keys and not rule_coordination_scope_keys:
        fields["coordination_scope"] = _comparison_field(
            "not_applicable", [], []
        )
    elif coordination_evidence_identical:
        fields["coordination_scope"] = _comparison_field(
            "preserved", source_coordinations, rule_coordinations,
            "identical parser evidence on both sides; extraction did not "
            "alter coordinated members",
        )
    elif (
        any(key[0] == "UNKNOWN" for key in source_coordination_scope_keys)
        or any(key[0] == "UNKNOWN" for key in rule_coordination_scope_keys)
    ):
        fields["coordination_scope"] = _comparison_field(
            "unresolved", source_coordinations, rule_coordinations,
            "coordination members or their parser-established scope are unavailable",
        )
        unresolved.append("coordination_scope")
    elif source_coordination_scope_keys != rule_coordination_scope_keys:
        fields["coordination_scope"] = _comparison_field(
            "changed", source_coordinations, rule_coordinations,
            "coordinated members or their semantic component scope differs",
        )
        failures.append("coordination_scope")
    else:
        fields["coordination_scope"] = _comparison_field(
            "preserved", source_coordinations, rule_coordinations,
        )

    source_comparator_keys = _comparator_keys(source_comparators)
    rule_comparator_keys = _comparator_keys(rule_comparators)
    if not source_comparator_keys and not rule_comparator_keys:
        fields["comparators"] = _comparison_field("not_applicable", [], [])
    elif source_comparator_keys == rule_comparator_keys:
        fields["comparators"] = _comparison_field(
            "preserved", source_comparators, rule_comparators)
    elif source_comparator_keys and not rule_comparator_keys:
        fields["comparators"] = _comparison_field(
            "missing", source_comparators, [],
            "source numeric comparison is absent from the rule",
        )
        failures.append("comparators")
    else:
        fields["comparators"] = _comparison_field(
            "changed", source_comparators, rule_comparators,
            "comparison operator, boundary value, or unit differs",
        )
        failures.append("comparators")

    source_temporal_keys = _temporal_keys(source_temporal_relations)
    rule_temporal_keys = _temporal_keys(rule_temporal_relations)
    source_temporal_unresolved = any(
        entry.get("status") == "unresolved"
        for entry in source_temporal_relations
    )
    if not source_temporal_keys and not rule_temporal_keys:
        fields["temporal_relations"] = _comparison_field(
            "not_applicable", [], [])
    elif source_temporal_unresolved:
        fields["temporal_relations"] = _comparison_field(
            "unresolved", source_temporal_relations, rule_temporal_relations,
            "one or more source temporal expressions are unresolved",
        )
        unresolved.append("temporal_relations")
    elif source_temporal_keys == rule_temporal_keys:
        fields["temporal_relations"] = _comparison_field(
            "preserved", source_temporal_relations, rule_temporal_relations)
    else:
        fields["temporal_relations"] = _comparison_field(
            "changed", source_temporal_relations, rule_temporal_relations,
            "temporal operator, semantic scope, duration value, or unit differs",
        )
        failures.append("temporal_relations")

    source_aspect_keys = _event_aspect_keys(source_event_aspects)
    rule_aspect_keys = _event_aspect_keys(rule_event_aspects)
    source_aspect_unresolved = any(
        entry.get("status") == "unresolved" for entry in source_event_aspects
    )
    if rule_type == "constitutive" or (
            not source_aspect_keys and not rule_aspect_keys):
        fields["event_aspect"] = _comparison_field(
            "not_applicable", source_event_aspects, rule_event_aspects)
    elif source_aspect_unresolved:
        fields["event_aspect"] = _comparison_field(
            "unresolved", source_event_aspects, rule_event_aspects,
            "source event phase or viewpoint is unresolved",
        )
        unresolved.append("event_aspect")
    elif source_aspect_keys == rule_aspect_keys:
        fields["event_aspect"] = _comparison_field(
            "preserved", source_event_aspects, rule_event_aspects)
    else:
        fields["event_aspect"] = _comparison_field(
            "changed", source_event_aspects, rule_event_aspects,
            "event predicate, phase, or grammatical viewpoint differs",
        )
        failures.append("event_aspect")

    source_action_lemmas = {frame["lemma"] for frame in source_action_frames}
    rule_action_lemmas = {frame["lemma"] for frame in rule_action_frames}
    rule_action_units = set(_component_units(deontic, "action"))
    rule_action_units.update(_component_units(deontic, "else_action"))
    represented_source_actions = {
        lemma for lemma in source_action_lemmas
        if (_lexical_intersection({lemma}, rule_action_lemmas)
            or _lexical_intersection({lemma}, rule_action_units))
    }
    uncertain_partition = (
        source_signature["condition"].get("status") == "unresolved"
    )
    if uncertain_partition:
        fields["action_predicate"] = _comparison_field(
            "unresolved", sorted(source_action_lemmas), sorted(rule_action_lemmas),
            "condition/action boundary is unresolved",
        )
        unresolved.append("action_predicate")
    elif not source_action_lemmas:
        fields["action_predicate"] = _comparison_field(
            "unresolved", [], sorted(rule_action_lemmas),
            "source action predicate is unresolved",
        )
        unresolved.append("action_predicate")
    elif not rule_action_lemmas:
        fields["action_predicate"] = _comparison_field(
            "missing", sorted(source_action_lemmas), [],
            "rule action predicate is missing",
        )
        failures.append("action_predicate")
    elif source_action_lemmas.issubset(represented_source_actions):
        fields["action_predicate"] = _comparison_field(
            "preserved", sorted(source_action_lemmas), sorted(rule_action_lemmas))
    elif represented_source_actions:
        fields["action_predicate"] = _comparison_field(
            "missing", sorted(source_action_lemmas), sorted(rule_action_lemmas),
            "one or more source action predicates are missing",
        )
        failures.append("action_predicate")
    else:
        fields["action_predicate"] = _comparison_field(
            "changed", sorted(source_action_lemmas), sorted(rule_action_lemmas),
            "rule action predicate differs from source",
        )
        failures.append("action_predicate")

    if uncertain_partition:
        fields["agent"] = _comparison_field(
            "unresolved", source_agent_heads, rule_agent_units,
            "action subject is unresolved until the condition boundary is known",
        )
        unresolved.append("agent")
    elif not source_agent_heads and source_norm_sources \
            and set(source_norm_sources).intersection(rule_agent_units):
        fields["agent"] = _comparison_field(
            "changed", source_norm_sources, rule_agent_units,
            "the source of a nominal requirement was assigned as norm bearer",
        )
        failures.append("agent")
    elif not source_agent_heads:
        fields["agent"] = _comparison_field(
            "not_applicable", [], rule_agent_units,
            "source has no explicit action subject",
        )
    elif not rule_agent_units:
        fields["agent"] = _comparison_field(
            "missing", source_agent_heads, [], "explicit source agent is missing")
        failures.append("agent")
    elif _lexical_intersection(source_agent_heads, rule_agent_units):
        fields["agent"] = _comparison_field(
            "preserved", source_agent_heads, rule_agent_units)
    else:
        fields["agent"] = _comparison_field(
            "changed", source_agent_heads, rule_agent_units,
            "rule agent differs from grammatical source subject",
        )
        failures.append("agent")

    expected_norm_source = set(source_norm_source_units or source_norm_sources)
    missing_norm_source = sorted(
        unit for unit in expected_norm_source
        if not _lexical_intersection({unit}, set(rule_norm_source_units))
    )
    if not expected_norm_source:
        fields["normative_source"] = _comparison_field(
            "not_applicable", [], rule_norm_source_units,
        )
    elif not missing_norm_source:
        fields["normative_source"] = _comparison_field(
            "preserved", sorted(expected_norm_source), rule_norm_source_units,
        )
    else:
        fields["normative_source"] = _comparison_field(
            "missing", sorted(expected_norm_source), rule_norm_source_units,
            "the source authority or instrument is not fully represented",
        )
        failures.append("normative_source")

    bearer_status = str(clause_analysis.get("norm_bearer_status") or "unresolved")
    modal_anchor = str(_entry(deontic, "modal").get("text") or "").casefold()
    m0_decision_required = (
        str(method or "") == "deontic_modal"
        and bool(re.search(r"\b(?:may|can(?:not|'t)?)\b", modal_anchor))
    )
    if (not m0_decision_required or rule_type == "constitutive"
            or bearer_status == "implicit"):
        fields["norm_bearer"] = _comparison_field(
            "not_applicable", bearer_status, rule_agent_units,
            "M0 is retained as evidence but is decisive only for ambiguous may/can clauses",
        )
    elif bearer_status == "accepted":
        fields["norm_bearer"] = _comparison_field(
            "preserved", bearer_status, rule_agent_units,
            "M0 lexical and syntactic evidence supports the source bearer",
        )
    elif bearer_status == "rejected":
        fields["norm_bearer"] = _comparison_field(
            "rejected", bearer_status, rule_agent_units,
            "M0 rejects the source subject as holder of a deontic position",
        )
        failures.append("norm_bearer")
    else:
        fields["norm_bearer"] = _comparison_field(
            "unresolved", bearer_status, rule_agent_units,
            "M0 evidence is context-dependent or the actor is not expressed",
        )
        unresolved.append("norm_bearer")

    source_negation = {
        frame["lemma"]: bool(frame["negated"]) for frame in source_action_frames
    }
    rule_negation = {
        frame["lemma"]: bool(frame["negated"]) for frame in rule_action_frames
    }
    source_negated = any(source_negation.values())
    rule_negated = any(rule_negation.values())
    if source_modality_value in {"prohibition", "exemption"} \
            and source_modality_value == rule_modality_value:
        fields["negation"] = _comparison_field(
            "preserved", source_negated, rule_negated,
            "source negation is represented by normative type",
        )
    elif any(
        negated and not rule_negation.get(lemma, False)
        for lemma, negated in source_negation.items()
    ):
        fields["negation"] = _comparison_field(
            "missing", source_negation, rule_negation,
            "source action negation is missing from the same predicate",
        )
        failures.append("negation")
    elif any(
        negated and lemma in source_negation and not source_negation[lemma]
        for lemma, negated in rule_negation.items()
    ):
        fields["negation"] = _comparison_field(
            "changed", source_negation, rule_negation,
            "rule introduces negation on a source action predicate",
        )
        failures.append("negation")
    else:
        fields["negation"] = _comparison_field(
            "preserved", source_negation, rule_negation,
            "negation is preserved for corresponding action predicates",
        )

    # The legacy component frames inherit source negation during alignment.
    # Neither those frames nor modal_type prove what the output actually says.
    rendered_negation = compare_action_negation(
        groups, source_action_frames, _rendered_action_payload(str(rule_text or "")),
        rule_type,
    )
    fields["rendered_action_negation"] = rendered_negation
    if rendered_negation["status"] in {"changed", "unresolved"}:
        fields["negation"] = dict(rendered_negation)
        if "negation" in failures:
            failures.remove("negation")
        if rendered_negation["status"] == "changed":
            failures.append("negation")
            failures.append("rendered_action_negation")
        else:
            unresolved.extend(("negation", "rendered_action_negation"))

    for name in ("numbers", "quantifiers"):
        source_values = set(source_signature[name])
        rule_values = set(rule_signature[name])
        if not source_values:
            fields[name] = _comparison_field("not_applicable", [], [])
        elif source_values.issubset(rule_values):
            fields[name] = _comparison_field(
                "preserved", sorted(source_values), sorted(rule_values))
        else:
            fields[name] = _comparison_field(
                "missing", sorted(source_values), sorted(rule_values),
                f"source {name} are not fully preserved",
            )
            failures.append(name)

    source_binding_keys = _quantifier_binding_keys(source_quantifier_bindings)
    rule_binding_keys = _quantifier_binding_keys(rule_quantifier_bindings)
    source_binding_unresolved = any(
        entry.get("status") == "unresolved"
        for entry in source_quantifier_bindings
    )
    if (source_binding_unresolved
            and os.environ.get("RULE_RISK_CU_QSCOPE_MIRROR", "1") == "1"):
        # iter23 fixCU4: sidumata kvantor (nt 'all of the subjects' voi
        # 'either expends', kus parser ei leia stabiilset nimisonapead) on
        # parsimise artefakt, mitte ekstraktsiooni viga, kui REEGLI teksti
        # parsimisel tekib IDENTNE sidumata kirje (sama ulatus, kvantor,
        # pea) ja sidutud votmed uhtivad -- reegel sisaldab sama kvantorit
        # samal kujul. Valvur RULE_RISK_CU_QSCOPE_MIRROR=0.
        def _split_bindings(entries):
            bound = [entry for entry in entries
                     if entry.get("status") != "unresolved"]
            unbound = [entry for entry in entries
                       if entry.get("status") == "unresolved"]
            return (_quantifier_binding_keys(bound),
                    Counter(map(tuple, _quantifier_binding_keys(unbound))))
        src_bound, src_unbound = _split_bindings(source_quantifier_bindings)
        rul_bound, rul_unbound = _split_bindings(rule_quantifier_bindings)
        if (src_unbound and src_unbound == rul_unbound
                and src_bound == rul_bound):
            source_binding_unresolved = False
            source_binding_keys = src_bound
            rule_binding_keys = rul_bound
    if not source_binding_keys and not rule_binding_keys:
        fields["quantifier_scope"] = _comparison_field(
            "not_applicable", [], [])
    elif source_binding_unresolved:
        fields["quantifier_scope"] = _comparison_field(
            "unresolved", source_quantifier_bindings, rule_quantifier_bindings,
            "one or more source quantifiers have no stable entity head",
        )
        unresolved.append("quantifier_scope")
    elif source_binding_keys == rule_binding_keys:
        fields["quantifier_scope"] = _comparison_field(
            "preserved", source_quantifier_bindings, rule_quantifier_bindings)
    else:
        # kimi-fixQS1 (valvur RULE_RISK_QSCOPE_RELOCATE=0 ennistab range
        # skoobitundliku votme): kui SAMA kvantor on seotud SAMA entiteedi-
        # peaga SAMADEL lahtepositsioonidel ja erineb ainult 'scope'-silt
        # (nt 'each container' on allika-poolsel klauslianalüüsil action-,
        # reegli-poolsel deontic-esitusel agent-komponendi all), on tegu
        # komponent-piiri paigutuse erinevusega, mitte kvantori seose
        # muutusega -- kooskõlas iter18 skoop-paranduse printsiibiga
        # (ümberpaigutatud komponent loetakse säilinuks). Kui positsioon-
        # tõend puudub või erineb, jääb otsuseks 'changed'.
        relocate_ok = False
        if os.environ.get("RULE_RISK_QSCOPE_RELOCATE", "1") == "1":
            def _identity_keys(entries):
                keys = []
                for entry in entries:
                    position = entry.get("position")
                    entity_position = entry.get("entity_position")
                    if position is None or entity_position is None:
                        return None
                    keys.append((
                        str(entry.get("quantifier") or "").casefold(),
                        str(entry.get("entity_head") or "").casefold(),
                        tuple(position), tuple(entity_position),
                    ))
                return sorted(keys)
            source_identity = _identity_keys(source_quantifier_bindings)
            rule_identity = _identity_keys(rule_quantifier_bindings)
            relocate_ok = (
                source_identity is not None
                and source_identity == rule_identity
            )
        if relocate_ok:
            fields["quantifier_scope"] = _comparison_field(
                "preserved", source_quantifier_bindings,
                rule_quantifier_bindings,
                "same quantifier bound to the same entity at the same "
                "source positions; only the component scope label differs "
                "(relocation across component boundary, not re-binding)")
        else:
            fields["quantifier_scope"] = _comparison_field(
                "changed", source_quantifier_bindings, rule_quantifier_bindings,
                "quantifier-to-entity binding differs",
            )
            failures.append("quantifier_scope")

    source_restrictor_keys = _restrictive_modifier_keys(
        source_restrictive_modifiers
    )
    rule_restrictor_keys = _restrictive_modifier_keys(rule_restrictive_modifiers)
    missing_restrictor_keys = _missing_restrictive_modifier_keys(
        source_restrictive_modifiers, rule_restrictive_modifiers,
    )
    if os.environ.get("RULE_RISK_RMOD_HEADLESS", "1") == "1":
        # iter20 fixRM1: peatuta peamise nimisona (entity_head='') on lahte-
        # poolel sidumata -- niisugune kirje ei saa olla 'vale entiteedi kulge
        # seotud' ega 'kadunud' toend, kui tiendi vaartus on reegli tekstis
        # verbatim alles. Ainult votmete arvutust korrigeeritakse; tervik-
        # kirjed jaavad evidence'isse nahtavale. Valvur RULE_RISK_RMOD_HEADLESS=0.
        rule_text_units = set(_text_units(rule_text))
        rule_text_forms = _lexical_forms(rule_text_units)
        verified_source_modifiers = [
            entry for entry in source_restrictive_modifiers
            if (str(entry.get("entity_head") or "")
                or not _lexical_forms(_text_units(entry.get("value") or ""))
                .issubset(rule_text_forms))
        ]
        if len(verified_source_modifiers) != len(source_restrictive_modifiers):
            source_restrictor_keys = _restrictive_modifier_keys(
                verified_source_modifiers
            )
            missing_restrictor_keys = _missing_restrictive_modifier_keys(
                verified_source_modifiers, rule_restrictive_modifiers,
            )
    source_restrictor_unresolved = any(
        entry.get("status") == "unresolved"
        for entry in source_restrictive_modifiers
    )
    if (source_restrictor_unresolved
            and os.environ.get("RULE_RISK_CU_RMOD_MIRROR", "1") == "1"):
        # iter23 fixCU3b: unresolved-kirje (taiendi alampuu ei mahutu valitud
        # ulatusse taielikult) on parsimise artefakt, mitte kadunud taiend,
        # kui REEGLI teksti parsimisel tekib IDENTNE unresolved-kirje (sama
        # entiteedi pea, relatsioon, vaartus) -- reegel sisaldab sama
        # konstruktsiooni verbatim. Valvur RULE_RISK_CU_RMOD_MIRROR=0.
        src_unresolved_keys = Counter(map(
            tuple, _restrictive_modifier_keys(
                [entry for entry in source_restrictive_modifiers
                 if entry.get("status") == "unresolved"])))
        rul_unresolved_keys = Counter(map(
            tuple, _restrictive_modifier_keys(
                [entry for entry in rule_restrictive_modifiers
                 if entry.get("status") == "unresolved"])))
        if src_unresolved_keys and not (src_unresolved_keys
                                        - rul_unresolved_keys):
            source_restrictor_unresolved = False
    if not source_restrictor_keys and not rule_restrictor_keys:
        fields["restrictive_modifiers"] = _comparison_field(
            "not_applicable", [], [])
    elif source_restrictor_unresolved:
        fields["restrictive_modifiers"] = _comparison_field(
            "unresolved", source_restrictive_modifiers,
            rule_restrictive_modifiers,
            "one or more source modifiers have no complete, stable noun scope",
        )
        unresolved.append("restrictive_modifiers")
    elif not missing_restrictor_keys:
        fields["restrictive_modifiers"] = _comparison_field(
            "preserved", source_restrictive_modifiers,
            rule_restrictive_modifiers,
        )
    else:
        fields["restrictive_modifiers"] = _comparison_field(
            "changed", source_restrictive_modifiers,
            rule_restrictive_modifiers,
            "one or more protected source modifier occurrences are missing: "
            + "; ".join("/".join(key) for key in missing_restrictor_keys[:5]),
        )
        failures.append("restrictive_modifiers")

    noun_scope_comparison = _compare_noun_scope(
        source_noun_scope, rule_noun_scope,
    )
    noun_scope_status = str(noun_scope_comparison.get("status") or "unresolved")
    if noun_scope_status == "preserved":
        fields["noun_scope"] = _comparison_field(
            "preserved", source_noun_scope, rule_noun_scope,
            "all source noun concepts are retained in the same semantic scope",
        )
    elif noun_scope_status == "changed":
        fields["noun_scope"] = _comparison_field(
            "changed", source_noun_scope, rule_noun_scope,
            "WordNet confirms directional noun generalization or specialization",
        )
        fields["noun_scope"]["relations"] = noun_scope_comparison
        failures.append("noun_scope")
    elif noun_scope_status == "unresolved":
        fields["noun_scope"] = _comparison_field(
            "unresolved", source_noun_scope, rule_noun_scope,
            "a possible noun-scope change depends on WordNet sense selection",
        )
        fields["noun_scope"]["relations"] = noun_scope_comparison
        unresolved.append("noun_scope")
    else:
        fields["noun_scope"] = _comparison_field(
            "not_applicable", source_noun_scope, rule_noun_scope,
            "no directional WordNet relation was found for omitted nouns",
        )

    source_role_keys = _argument_role_keys(source_argument_roles)
    rule_role_keys = _argument_role_keys(rule_argument_roles)
    # This is a preservation invariant, not a closed-world frame comparison.
    # Additional source-grounded roles retained by the component are harmless;
    # missing or changed source bindings remain failures.
    missing_role_keys = _missing_argument_role_keys(
        source_argument_roles, rule_argument_roles, rule_agent_units,
    )
    source_role_unresolved = any(
        entry.get("status") == "unresolved" for entry in source_argument_roles
    )
    if rule_type == "constitutive":
        fields["argument_roles"] = _comparison_field(
            "not_applicable", [], rule_argument_roles)
    elif not source_role_keys:
        fields["argument_roles"] = _comparison_field(
            "not_applicable", [], rule_argument_roles)
    elif source_role_unresolved:
        fields["argument_roles"] = _comparison_field(
            "unresolved", source_argument_roles, rule_argument_roles,
            "one or more source arguments have no stable dependency role",
        )
        unresolved.append("argument_roles")
    elif not missing_role_keys:
        fields["argument_roles"] = _comparison_field(
            "preserved", source_argument_roles, rule_argument_roles)
    else:
        fields["argument_roles"] = _comparison_field(
            "changed", source_argument_roles, rule_argument_roles,
            "one or more source predicate-role-entity bindings are missing: "
            + "; ".join("/".join(key) for key in missing_role_keys[:5]),
        )
        failures.append("argument_roles")

    source_entities = set(source_argument_heads)
    rule_entities = set(rule_argument_heads) | set(rule_agent_units)
    unmatched_entities = []
    for source_argument in source_argument_refs:
        source_sentence_index = source_argument.get("sentence_index")
        source_token_index = source_argument.get("token_index")
        source_head = source_argument.get("head") or ""
        matched = False
        for rule_argument in rule_argument_refs:
            same_sentence = (
                rule_argument.get("sentence_index") == source_sentence_index
            )
            start = rule_argument.get("token_start")
            end = rule_argument.get("token_end")
            if (same_sentence and isinstance(source_token_index, int)
                    and isinstance(start, int) and isinstance(end, int)
                    and start <= source_token_index < end):
                matched = True
                break
            rule_units = set(_text_units(
                rule_argument.get("canonical") or rule_argument.get("head")
            ))
            if source_head and _lexical_intersection({source_head}, rule_units):
                matched = True
                break
        if (not matched and source_head
                and _lexical_intersection({source_head}, rule_agent_units)):
            matched = True
        if not matched:
            unmatched_entities.append(source_head)
    if rule_type == "constitutive":
        fields["entities"] = _comparison_field(
            "not_applicable", [], sorted(rule_entities),
            "constitutive argument provenance is checked as source spans",
        )
    elif not source_entities:
        fields["entities"] = _comparison_field("not_applicable", [], [])
    elif not unmatched_entities:
        fields["entities"] = _comparison_field(
            "preserved", sorted(source_entities), sorted(rule_entities))
    elif not rule_entities:
        fields["entities"] = _comparison_field(
            "missing", sorted(source_entities), [],
            "source predicate arguments are missing",
        )
        failures.append("entities")
    else:
        fields["entities"] = _comparison_field(
            "changed", sorted(source_entities), sorted(rule_entities),
            "predicate arguments differ: " + ", ".join(sorted(set(unmatched_entities))),
        )
        failures.append("entities")

    _apply_surface_identity_invariant(
        source_sentence, rule_text, fields, failures, unresolved,
    )
    completeness_evidence = _rule_completeness_evidence(rule_text)
    fields["rule_completeness"] = _comparison_field(
        "unresolved" if completeness_evidence else "not_applicable",
        source_sentence, rule_text,
        "candidate has a dangling clause or an unlinked forward list reference"
        if completeness_evidence else "no targeted incompleteness pattern found",
    )
    fields["rule_completeness"]["evidence"] = completeness_evidence
    if completeness_evidence:
        unresolved.append("rule_completeness")
    source_component_fields = {
        name: detail for name, detail in fields.items()
        if name != "component_rendering"
    }
    source_component_failures = sorted({
        name for name in failures if name != "component_rendering"
    })
    source_component_unresolved = sorted(set(unresolved))
    source_component_status = (
        "fail" if source_component_failures else
        "review" if source_component_unresolved else "pass"
    )
    status = "fail" if failures else ("review" if unresolved else "pass")
    if (os.environ.get("RULE_RISK_CU_MATRIX_STATUS", "1") == "1"
            and not failures and unresolved):
        # iter23 fixCU2: meetodi D0-D4 maatriks (_METHOD_CRITERIA_MATRIX) on
        # juba defineerinud, millised v6rdlusv2ljad on selle meetodi jaoks
        # kohaldatavad. Maatriksist v2ljas olev unresolved-v2li (nt D4 v2ljad
        # deontic_operator/deontic_polarity explicit_conditional-meetodil,
        # mille D4=()) ei tohi comparison-statust review'sse t6usta --
        # vastasel juhul j22b maatriksi j2rgi puhas reegel pelgalt maatriksi-
        # v2lise diagnostika t6ttu high-risk'i. Fail'id j22vad alati.
        # Valvur RULE_RISK_CU_MATRIX_STATUS=0.
        method_key = str(method or "").casefold()
        matrix = _METHOD_CRITERIA_MATRIX.get(method_key)
        if matrix is not None:
            applicable = {
                field
                for tier in matrix.values()
                for field in tier
            }
            if method_key in {"postposed_conditional", "heading_conditional"}:
                modality_field = fields.get("modality") or {}
                source_modality_value = str(
                    modality_field.get("source") or "").casefold()
                if source_modality_value in {
                        "obligation", "permission", "prohibition",
                        "recommendation", "exemption"}:
                    applicable.update(_D4_DEFAULT_FIELDS)
            effective = [name for name in unresolved if name in applicable]
            status = "review" if effective else "pass"
    return {
        "signature_version": SIGNATURE_VERSION,
        "source_signature": source_signature,
        "component_signature": rule_signature,
        "rule_signature": rule_signature,
        "normative_scope": normative_scope,
        "rendered_signature": rendered_signature,
        "layer_comparisons": {
            "source_to_components": {
                "status": source_component_status,
                "fields": source_component_fields,
                "failures": source_component_failures,
                "unresolved": source_component_unresolved,
            },
            "components_to_rendered": rendered_comparison,
        },
        "comparison": {
            "status": status,
            "fields": fields,
            "failures": sorted(set(failures)),
            "unresolved": sorted(set(unresolved)),
        },
    }


def _acceptance_gate_flags(
    flags: Iterable[str], metrics: dict | None,
) -> set[str]:
    """Make the D0-D4 decision visible to the risk layer.

    D0-D4 is deliberately stricter than a weighted warning score: both a
    failed criterion and an unresolved criterion require the candidate to be
    kept out of the low-risk pool.  The synthetic flags preserve that reason
    in the existing audit trail and keep direct ``finalize_risk`` callers
    subject to the same policy.
    """
    normalized = {
        str(flag) for flag in flags if str(flag).strip()
    }
    status = str(
        (metrics or {}).get("deterministic_acceptance_status") or ""
    ).casefold()
    if status in {"rejected", "fail"}:
        normalized.add("deterministic_acceptance_rejected")
    elif status == "review":
        normalized.add("deterministic_acceptance_review")
    return normalized


def _output_policy(metrics: dict[str, Any], risk_level: str) -> dict[str, Any]:
    """Expose the deterministic acceptance decision as an output contract."""
    status = str(
        metrics.get("deterministic_acceptance_status") or "review"
    ).casefold()
    if status not in {"accepted", "review", "rejected"}:
        status = "review"
    return {
        "status": status,
        "accepted_for_output": status == "accepted",
        # Medium-risk candidates may be rendered for inspection, but are not
        # admitted to formal reasoning until the deterministic gate and the
        # risk layer both support that decision.
        "formalization_eligible": status == "accepted" and risk_level == "low",
        "reason": {
            "accepted": "all applicable D0-D4 criteria passed",
            "review": "one or more D0-D4 criteria remain unresolved",
            "rejected": "one or more D0-D4 criteria failed",
        }[status],
    }


def finalize_risk(flags: Iterable[str], metrics: dict | None = None) -> dict:
    """Create a stable score and review decision from deterministic flags."""
    metric_values = metrics or {}
    normalized = sorted(_acceptance_gate_flags(flags, metric_values))
    score = sum(_FLAG_WEIGHTS.get(flag, 2) for flag in normalized)
    semantic_status = str(
        metric_values.get("semantic_comparison_status") or ""
    ).casefold()
    acceptance_status = str(
        metric_values.get("deterministic_acceptance_status") or ""
    ).casefold()
    if (
        semantic_status in {"fail", "review"}
        or acceptance_status in {"rejected", "fail", "review"}
        or score >= HIGH_RISK_SCORE
    ):
        level = "high"
    elif score >= MEDIUM_RISK_SCORE:
        level = "medium"
    else:
        level = "low"
    descriptions = [_FLAG_DESCRIPTIONS.get(flag, flag.replace("_", " "))
                    for flag in normalized]
    output_policy = _output_policy(metric_values, level)
    return {
        "risk_version": RISK_VERSION,
        "risk_level": level,
        "risk_score": score,
        "manual_review_required": level == "high",
        "flags": normalized,
        "summary": "; ".join(descriptions),
        "metrics": metric_values,
        "acceptance_status": output_policy["status"],
        "output_policy": output_policy,
    }


_CRITERION_FAILURE_STATES = {
    "changed", "conflict", "missing", "rejected", "too_narrow", "too_wide",
}
_CRITERION_REVIEW_STATES = {"review", "unresolved"}

_D0_DEFAULT_FIELDS = ("normativity", "rule_completeness")
_D1_DEFAULT_FLAGS = (
    "action_hallucinated", "condition_hallucinated", "agent_hallucinated",
    "else_hallucinated",
)
_D2_DEFAULT_FIELDS = (
    "agent", "condition", "action_predicate", "argument_roles",
    "component_rendering",
)
_D2_MODAL_FIELDS = _D2_DEFAULT_FIELDS + ("normative_scope",)
_D2_CONDITIONAL_FIELDS = (
    "agent", "condition", "condition_span", "action_predicate",
    "action_span", "argument_roles", "component_rendering",
    "normative_scope",
)
_D3_DEFAULT_FIELDS = (
    "condition_operator", "negation", "numbers", "quantifier_scope",
    "restrictive_modifiers", "noun_scope", "coordination_operator",
    "coordination_scope", "comparators", "temporal_relations", "condition_negation",
    "event_aspect", "entities",
)
_D4_DEFAULT_FIELDS = (
    "modality", "deontic_operator", "deontic_polarity",
    "rendered_action_negation",
)
_METHOD_CRITERIA_MATRIX = {
    "enumerated_rule": {
        "D0": _D0_DEFAULT_FIELDS,
        "D1": _D1_DEFAULT_FLAGS,
        "D2": _D2_MODAL_FIELDS + (
            "agent_span", "condition_span", "action_span",
        ),
        "D3": _D3_DEFAULT_FIELDS,
        "D4": _D4_DEFAULT_FIELDS,
    },
    "deontic_modal": {
        "D0": _D0_DEFAULT_FIELDS,
        "D1": _D1_DEFAULT_FLAGS,
        "D2": _D2_MODAL_FIELDS + (
            "agent_span", "condition_span", "action_span",
        ),
        "D3": _D3_DEFAULT_FIELDS,
        "D4": _D4_DEFAULT_FIELDS,
    },
    "modalless_obligation": {
        "D0": _D0_DEFAULT_FIELDS,
        "D1": _D1_DEFAULT_FLAGS,
        "D2": _D2_MODAL_FIELDS + ("normative_source",),
        "D3": _D3_DEFAULT_FIELDS,
        "D4": _D4_DEFAULT_FIELDS,
    },
    "explicit_conditional": {
        "D0": _D0_DEFAULT_FIELDS,
        "D1": _D1_DEFAULT_FLAGS,
        "D2": _D2_CONDITIONAL_FIELDS,
        "D3": _D3_DEFAULT_FIELDS,
        "D4": (),
    },
    "postposed_conditional": {
        "D0": _D0_DEFAULT_FIELDS,
        "D1": _D1_DEFAULT_FLAGS,
        "D2": _D2_CONDITIONAL_FIELDS,
        "D3": _D3_DEFAULT_FIELDS,
        "D4": (),
    },
    "heading_conditional": {
        "D0": _D0_DEFAULT_FIELDS,
        "D1": _D1_DEFAULT_FLAGS,
        "D2": _D2_CONDITIONAL_FIELDS,
        "D3": _D3_DEFAULT_FIELDS,
        "D4": (),
    },
    "operational_signal": {
        "D0": _D0_DEFAULT_FIELDS,
        # Imperatives have an implicit second-person subject. Rendering it as
        # ``you`` is a controlled normalization, not invented rule content.
        "D1": tuple(
            flag for flag in _D1_DEFAULT_FLAGS if flag != "agent_hallucinated"
        ),
        "D2": _D2_DEFAULT_FIELDS + ("action_span",),
        "D3": _D3_DEFAULT_FIELDS,
        "D4": _D4_DEFAULT_FIELDS,
    },
    "constitutive_rule": {
        "D0": _D0_DEFAULT_FIELDS,
        "D1": _D1_DEFAULT_FLAGS,
        "D2": ("action_predicate", "component_rendering"),
        "D3": (
            "numbers", "quantifier_scope", "restrictive_modifiers",
            "noun_scope", "coordination_operator", "comparators",
            "temporal_relations", "entities",
        ),
        "D4": (),
    },
}


def _deterministic_acceptance(
    comparison: dict, flags: Iterable[str], method: str = "",
) -> dict[str, Any]:
    """Summarize the operational D0-D4 rule-acceptance definition."""
    fields = comparison.get("fields") or {}
    normalized_flags = set(map(str, flags))

    def field_criterion(names: Iterable[str]) -> tuple[str, list[str]]:
        names = tuple(names)
        if not names:
            return "not_applicable", []
        evidence = []
        has_review = False
        component_alignment_uncertain = any(
            str((fields.get(name) or {}).get("status") or "unresolved")
            in _CRITERION_REVIEW_STATES
            for name in names
            if name != "normative_scope"
        )
        for name in names:
            state = str((fields.get(name) or {}).get("status") or "unresolved")
            # Normative scope is derived from the component-to-source mapping.
            # If that mapping is itself unresolved, a scope difference is
            # evidence for manual review, not a confirmed extraction failure.
            # kimi-fixSR1: alignment_independent-margendiga rikkumine
            # (kaitstud cue-eelse ulatusematerjali kadumine) ei soltu
            # komponentide joondumisest ja jaab fail-ks.
            if (name == "normative_scope" and state in _CRITERION_FAILURE_STATES
                    and component_alignment_uncertain
                    and not (fields.get(name) or {}).get(
                        "alignment_independent")):
                has_review = True
                evidence.append("normative_scope:review_due_to_component_alignment")
                continue
            if state in _CRITERION_FAILURE_STATES:
                evidence.append(f"{name}:{state}")
            elif state in _CRITERION_REVIEW_STATES:
                has_review = True
                evidence.append(f"{name}:{state}")
        if any(item.rsplit(":", 1)[-1] in _CRITERION_FAILURE_STATES
               for item in evidence):
            return "fail", evidence
        if has_review:
            return "review", evidence
        return "pass", evidence

    method_key = str(method or "").casefold()
    applicable = _METHOD_CRITERIA_MATRIX.get(method_key, {
        "D0": _D0_DEFAULT_FIELDS,
        "D1": _D1_DEFAULT_FLAGS,
        "D2": _D2_DEFAULT_FIELDS,
        "D3": _D3_DEFAULT_FIELDS,
        "D4": _D4_DEFAULT_FIELDS,
    })
    applicable = {key: tuple(value) for key, value in applicable.items()}

    # M4/M5a can normalize an imperative into a deontic rule.  Their ordinary
    # conditional form has no deontic force, but a stored obligation,
    # prohibition, permission or recommendation must still pass D4.  Inspect
    # the source modality rather than the method name alone so that a plain
    # IF/THEN rule remains D4=not_applicable.
    if method_key in {"postposed_conditional", "heading_conditional"}:
        modality_field = fields.get("modality") or {}
        source_modality = str(modality_field.get("source") or "").casefold()
        if source_modality in {
            "obligation", "permission", "prohibition", "recommendation",
            "exemption",
        }:
            applicable["D4"] = _D4_DEFAULT_FIELDS
    d0 = field_criterion(applicable["D0"])
    grounding_flags = sorted(
        normalized_flags.intersection(applicable["D1"])
    )
    d1 = ("fail", grounding_flags) if grounding_flags else ("pass", [])
    d2 = field_criterion(applicable["D2"])
    d3 = field_criterion(applicable["D3"])
    d4 = field_criterion(applicable["D4"])
    criteria = {
        "D0_rule_existence": {
            "status": d0[0], "evidence": d0[1],
            "applicable_fields": list(applicable["D0"]),
        },
        "D1_source_grounding": {
            "status": d1[0], "evidence": d1[1],
            "prohibited_flags": list(applicable["D1"]),
        },
        "D2_component_roles": {
            "status": d2[0], "evidence": d2[1],
            "applicable_fields": list(applicable["D2"]),
        },
        "D3_scope_preservation": {
            "status": d3[0], "evidence": d3[1],
            "applicable_fields": list(applicable["D3"]),
        },
        "D4_deontic_accuracy": {
            "status": d4[0], "evidence": d4[1],
            "applicable_fields": list(applicable["D4"]),
        },
    }
    states = {item["status"] for item in criteria.values()}
    decision = "rejected" if "fail" in states else (
        "review" if "review" in states else "accepted"
    )
    return {
        "version": D0_D4_VERSION,
        "status": decision,
        "method": method_key,
        "criteria": criteria,
        "meaning": (
            "accepted means all implemented D0-D4 deterministic checks passed; "
            "it is not a human or legal correctness judgment"
        ),
    }


_SIGNATURE_RESOLVABLE_FLAGS = {
    # A textual warning is cleared only when the corresponding structured
    # comparison proves that the source property was preserved.
    "agent_subject_mismatch": ("agent",),
    "agent_wrong_span": ("agent_span",),
    "action_predicate_missing": ("action_predicate",),
    "action_truncated": ("action_span",),
    "action_wrong_span": ("action_span",),
    "argument_role_changed": ("argument_roles",),
    "condition_boundary_risk": ("condition", "condition_span"),
    "condition_negation_changed": ("condition_negation",),
    "condition_negation_unresolved": ("condition_negation",),
    "condition_operator_changed": ("condition_operator",),
    "condition_operator_unresolved": ("condition_operator",),
    "coordination_operator_changed": ("coordination_operator",),
    "coordination_scope_changed": ("coordination_scope",),
    "coordination_scope_unresolved": ("coordination_scope",),
    "comparator_semantics_changed": ("comparators",),
    "comparator_semantics_unresolved": ("comparators",),
    "deontic_operator_changed": ("deontic_operator",),
    "deontic_polarity_changed": ("deontic_polarity",),
    "entity_preservation_risk": ("entities",),
    "event_aspect_changed": ("event_aspect",),
    "event_aspect_unresolved": ("event_aspect",),
    "modal_force_risk": ("modality",),
    "noun_scope_generalized": ("noun_scope",),
    "noun_scope_specialized": ("noun_scope",),
    "normative_source_missing": ("normative_source",),
    "number_missing": ("numbers",),
    "quantifier_missing": ("quantifiers",),
    "quantifier_scope_changed": ("quantifier_scope",),
    "restrictive_modifier_changed": ("restrictive_modifiers",),
    "restrictive_modifier_unresolved": ("restrictive_modifiers",),
    "temporal_operator_changed": ("temporal_relations",),
    "temporal_operator_unresolved": ("temporal_relations",),
}

_SIGNATURE_PRESERVED_STATES = {"preserved", "not_applicable"}


def resolve_signature_flags(
    flags: Iterable[str], comparison: dict | None,
) -> tuple[list[str], list[dict[str, Any]]]:
    """Remove only flags disproved by the structured comparison.

    This is a resolution pass, not a second semantic classifier.  It does not
    infer that a source or a rule is correct; it only removes a redundant
    warning when every mapped signature field explicitly says that the
    property is preserved or not applicable.  Unresolved and semantic-only
    warnings intentionally have no entry in the mapping above.
    """
    original = sorted({str(flag) for flag in flags if str(flag).strip()})
    remaining = set(original)
    fields = (comparison or {}).get("fields") or {}
    resolved: list[dict[str, Any]] = []
    for flag in original:
        field_names = _SIGNATURE_RESOLVABLE_FLAGS.get(flag)
        if not field_names:
            continue
        evidence = []
        for field_name in field_names:
            field = fields.get(field_name) or {}
            evidence.append({
                "field": field_name,
                "status": str(field.get("status") or "unresolved"),
            })
        if all(item["status"] in _SIGNATURE_PRESERVED_STATES
               for item in evidence):
            remaining.discard(flag)
            resolved.append({
                "flag": flag,
                "status": "resolved",
                "evidence": evidence,
                "reason": "all mapped signature fields are preserved",
            })
    return sorted(remaining), resolved


def _finalize_with_flag_resolution(
    flags: Iterable[str], metrics: dict[str, Any], signatures: dict,
) -> dict:
    """Finalize risk after the conservative signature-resolution pass."""
    original_flags = sorted(_acceptance_gate_flags(flags, metrics))
    comparison = signatures.get("comparison") or {}
    resolved_flags, resolved_details = resolve_signature_flags(
        original_flags, comparison,
    )
    resolution = {
        "version": FLAG_RESOLUTION_VERSION,
        "original_flags": original_flags,
        "resolved_flags": resolved_flags,
        "resolved": resolved_details,
        "remaining": resolved_flags,
    }
    metrics["flag_resolution"] = resolution
    result = finalize_risk(resolved_flags, metrics)
    result.update({
        "original_flags": original_flags,
        "resolved_flags": resolved_flags,
        "resolved_flag_details": resolved_details,
    })
    result.update(signatures)
    return result


def _is_fronted_verbatim_scope(source_sentence: str, condition_text: str,
                               deontic: dict, source_tokens=()) -> bool:
    """iter17: verbatim lause-eelne skoop-tingimus (fixU/scope PP voi
    gerund-advcl, nt 'In case of fire, ...' / 'Before entering the tunnel,
    ...'). Tingimus on allika lause ALGUSES, verbatim, ja tema annotatsioon
    on adpositsiooni-/alistusjuhi-fraas ILMA finiitverbita. Sellisel
    tingimusel pole formaalset IF/UNLESS-operaatorit ega klausli-semantikat,
    mida lahendada -- unresolved-lipud pole kohaldatavad.
    """
    cond = " ".join(str(condition_text or "").split()).strip(" ,;.")
    if len(cond) < 3:
        return False
    src = " ".join(str(source_sentence or "").split())
    if not src.casefold().startswith(cond.casefold()):
        return False
    nxt = src[len(cond):len(cond) + 1]
    if nxt and nxt not in " ,;":
        return False
    entry = deontic.get("condition") or {}
    tokens = list(entry.get("annotation") or [])
    if not tokens and source_tokens:
        # deontic-annotatsiooni span-match voib eba6nnestuda (sulud,
        # jutum2rgid); tingimus on eelnevalt verifitseeritud verbatim
        # prefiks, seega selle tokenid on allika ALGUSE tokenid.
        need = len(cond.replace(" ", ""))
        acc = 0
        for tok in source_tokens:
            if acc >= need:
                break
            tokens.append(tok)
            acc += len(str(tok.get("text") or "").replace(" ", ""))
        if acc < need:
            return False
    if not tokens:
        return False
    if str(tokens[0].get("pos") or "") not in {"ADP", "SCONJ"}:
        return False
    if str(tokens[0].get("lemma") or "").casefold() in {
            "if", "when", "whenever", "where", "unless", "although",
            "though", "because", "since", "while", "whilst", "until",
            "once", "provided", "providing", "except", "whether"}:
        return False
    for tok in tokens:
        if (str(tok.get("pos") or "") in {"VERB", "AUX"}
                and str(tok.get("tag") or "") in {"MD", "VBZ", "VBP", "VBD"}):
            return False
    return True


def assess_rule_risk(
    source_sentence: str,
    rule_text: str,
    deontic: dict | str,
    annotation: Any,
    method: str = "",
    base_flags: Iterable[str] = (),
) -> dict:
    """Assess whether an extracted rule needs independent review."""
    value = _json_value(deontic, {})
    deontic = value if isinstance(value, dict) else {}
    groups = _groups(annotation)
    signatures = build_semantic_signatures(
        source_sentence, deontic, annotation, method, rule_text=rule_text,
    )
    flags = set(map(str, base_flags))
    metrics: dict[str, Any] = {"method": str(method or "")}
    if not groups:
        flags.add("annotation_missing")
        metrics["deterministic_acceptance_status"] = "review"
        signatures["comparison"]["deterministic_acceptance"] = {
            "status": "review",
            "criteria": {},
            "meaning": "source annotation is unavailable",
        }
        return _finalize_with_flag_resolution(flags, metrics, signatures)

    modal_type = str(deontic.get("modal_type") or "").casefold()
    rule_type = str(deontic.get("rule_type") or "normative").casefold()
    entries = {
        key: _entry(deontic, key)
        for key in ("agent", "condition", "action", "else_action", "modal")
    }
    cue_status = _normative_cue_status(
        source_sentence, str(method or ""),
        str(entries["agent"].get("text") or ""),
        str(entries["action"].get("text") or ""), modal_type,
    )
    metrics["normative_cue_status"] = cue_status
    flags.update(textual_risk_flags(
        str(method or ""), source_sentence, rule_text,
        str(entries["agent"].get("text") or ""),
        str(entries["condition"].get("text") or ""),
        str(entries["action"].get("text") or ""),
        modal_type,
    ))
    action_source = _entry(deontic, "action_source")
    if ("action_hallucinated" in flags and str(method) == "heading_conditional"
            and _is_ordered_subsequence(
                _text_units(entries["action"].get("text")),
                _text_units(action_source.get("text")),
            )):
        flags.discard("action_hallucinated")
    units = {key: _component_units(deontic, key) for key in entries}
    all_component_units = [unit for key in units for unit in units[key]]
    all_component_set = set(all_component_units)
    rule_units = set(_text_units(rule_text))

    source_signature = signatures.get("source_signature") or {}
    clause_signature = source_signature.get("normative_clause") or {}
    bearer_candidates = (
        (source_signature.get("norm_bearer") or {}).get("candidates") or []
    )
    agent_text = str(entries["agent"].get("text") or "").strip()
    bearer_roles = {
        str(candidate.get("syntactic_role") or "")
        for candidate in bearer_candidates
        if isinstance(candidate, dict)
    }
    passive_agent_candidates = [
        candidate for candidate in bearer_candidates
        if isinstance(candidate, dict)
        and str(candidate.get("syntactic_role") or "") == "passive_agent"
    ]
    passive_patient_candidates = [
        candidate for candidate in bearer_candidates
        if isinstance(candidate, dict)
        and str(candidate.get("syntactic_role") or "") == "patient"
    ]
    if passive_agent_candidates:
        metrics["passive_bearer_status"] = "expressed_passive_agent"
    elif any(
        str(candidate.get("decision") or "") == "not_expressed"
        for candidate in passive_patient_candidates
    ):
        metrics["passive_bearer_status"] = "unexpressed_bearer"
    elif any(
        str(candidate.get("decision") or "") == "accepted"
        for candidate in passive_patient_candidates
    ):
        metrics["passive_bearer_status"] = "passive_patient_can_bear_norm"
    elif "patient" in bearer_roles:
        metrics["passive_bearer_status"] = "passive_bearer_unresolved"
    else:
        metrics["passive_bearer_status"] = "not_passive"
    if agent_text and any(
            str(candidate.get("syntactic_role") or "") == "patient"
            and str(candidate.get("decision") or "") == "not_expressed"
            and int(candidate.get("agentive_synset_count") or 0) == 0
            for candidate in bearer_candidates
            if isinstance(candidate, dict)):
        flags.add("passive_bearer_unexpressed")
    selected_action_roots = {
        tuple(position) for position in clause_signature.get("action_roots", [])
        if isinstance(position, list) and len(position) == 2
    }
    selected_condition_heads = {
        tuple(position) for position in clause_signature.get("condition_heads", [])
        if isinstance(position, list) and len(position) == 2
    }
    selected_condition_scope = {
        tuple(position) for position in clause_signature.get("condition_scope", [])
        if isinstance(position, list) and len(position) == 2
    }

    source_predicates: dict[tuple[int, int], str] = {}
    source_content_count = 0
    source_number_units = set()
    source_quantifiers = set()
    condition_heads: set[tuple[int, int]] = set(selected_condition_heads)
    modal_heads: set[tuple[int, int]] = set()
    root_positions: set[tuple[int, int]] = set()
    action_scope_positions: set[tuple[int, int]] = set()
    condition_scope_positions: set[tuple[int, int]] = set(selected_condition_scope)
    subject_positions: list[tuple[int, int]] = []
    missing_argument_heads: list[str] = []
    source_modal_count = 0
    source_token_count = 0
    imperative_structure = False

    unresolved_frames = _unresolved_condition_argument_frames(
        groups, condition_heads,
    )
    if unresolved_frames:
        flags.add("selectional_frame_unresolved")
        metrics["unresolved_condition_argument_frames"] = unresolved_frames

    for sentence_index, group in enumerate(groups):
        tokens = group["tokens"]
        child_map = _children(tokens)
        source_token_count += len(tokens)
        for index, token in enumerate(tokens):
            lemma = _token_lemma(token)
            pos = str(token.get("pos") or "")
            dep = str(token.get("dep") or "")
            if pos in _CONTENT_POS:
                source_content_count += 1
            if pos == "VERB" and dep in _PREDICATE_DEPS:
                source_predicates[(sentence_index, index)] = lemma
            elif pos == "AUX" and dep in _PREDICATE_DEPS:
                source_predicates[(sentence_index, index)] = lemma
            if dep == "ROOT" and pos in {"VERB", "AUX"}:
                root_positions.add((sentence_index, index))
                if (pos == "VERB" and str(token.get("tag") or "") == "VB"
                        and not any(str(tokens[child].get("dep")) in {"nsubj", "nsubjpass"}
                                    for child in child_map.get(index, []))):
                    imperative_structure = True
            if (not selected_condition_scope and lemma in _CONDITION_MARKERS and dep == "mark"
                    and isinstance(token.get("head"), int)
                    and not _is_inquiry_if_marker(tokens, index)):
                head = int(token["head"])
                if 0 <= head < len(tokens) and str(tokens[head].get("pos")) in {"VERB", "AUX"}:
                    condition_heads.add((sentence_index, head))
                    condition_scope_positions.update(
                        (sentence_index, child) for child in _descendants(head, child_map)
                    )
            if lemma in _MODAL_LEMMAS and pos == "AUX":
                source_modal_count += 1
                head = token.get("head")
                if isinstance(head, int) and 0 <= head < len(tokens):
                    modal_heads.add((sentence_index, head))

        independent_seeds = {
            index for sent, index in selected_action_roots
            if sent == sentence_index
        }
        seeds = independent_seeds or {
            index for sent, index in (root_positions | modal_heads)
            if sent == sentence_index
        }
        action_indices = set(seeds)
        if not independent_seeds:
            pending = list(seeds)
            while pending:
                parent = pending.pop()
                for child in child_map.get(parent, []):
                    child_token = tokens[child]
                    if (str(child_token.get("dep")) in _ACTION_CHAIN_DEPS
                            and str(child_token.get("pos")) in {"VERB", "AUX"}
                            and child not in action_indices):
                        action_indices.add(child)
                        pending.append(child)
        for index in action_indices:
            position = (sentence_index, index)
            if position not in condition_scope_positions:
                action_scope_positions.add(position)
                for scoped in _descendants(index, child_map):
                    if (sentence_index, scoped) not in condition_scope_positions:
                        action_scope_positions.add((sentence_index, scoped))

            for child in child_map.get(index, []):
                child_token = tokens[child]
                dep = str(child_token.get("dep") or "")
                if dep == "nsubj" and index in seeds:
                    subject_positions.append((sentence_index, child))

        relevant_positions = action_scope_positions | condition_scope_positions
        first_action_by_sentence: dict[int, int] = {}
        for sent, action_index in action_scope_positions.intersection(
                set(source_predicates)):
            first_action_by_sentence[sent] = min(
                action_index, first_action_by_sentence.get(sent, action_index)
            )
        for sent, index in relevant_positions:
            if sent != sentence_index or not (0 <= index < len(tokens)):
                continue
            token = tokens[index]
            lemma = _token_lemma(token)
            if str(token.get("pos")) == "NUM":
                if (lemma and (
                        (sent, index) in condition_scope_positions
                        or index >= first_action_by_sentence.get(sent, index))):
                    source_number_units.add(lemma)
            if lemma in _QUANTIFIERS:
                source_quantifiers.add(lemma)

    # Resolve only strong syntactic uses of ambiguous ``need``. A root-level
    # need governed by the extracted addressee is directive evidence, whereas
    # relative uses such as ``information providers need to reduce...`` remain
    # reviewable. May/can/responsible are intentionally not cleared here.
    contextual_evidence = []
    agentive_need_subject = False
    if "ambiguous_normative_trigger" in flags \
            and modal_type in {"obligation", "exemption"}:
        agent_units = set(units["agent"])
        for group in groups:
            tokens = group["tokens"]
            child_map = _children(tokens)
            for index, token in enumerate(tokens):
                if _token_lemma(token) != "need" \
                        or str(token.get("dep") or "") not in {"ROOT", "conj"}:
                    continue
                subjects = {
                    _token_lemma(tokens[child])
                    for child in child_map.get(index, [])
                    if str(tokens[child].get("dep") or "")
                    in {"nsubj", "nsubjpass"}
                }
                subjects.discard("")
                if subjects and subjects.intersection(agent_units):
                    contextual_evidence.append("root_agentive_need")
                    agentive_need_subject = any(
                        is_agentive_text(subject, allow_context=False)
                        for subject in subjects
                    )
        bearer_decision = str(
            clause_signature.get("norm_bearer_status") or "unresolved"
        ).casefold()
        if (contextual_evidence
                and (bearer_decision == "accepted"
                     or agentive_need_subject)):
            flags.discard("ambiguous_normative_trigger")
            cue_status = "contextual"
            metrics["normative_cue_status"] = cue_status
        elif contextual_evidence:
            contextual_evidence = [
                evidence + ":bearer_unresolved"
                for evidence in contextual_evidence
            ]
    metrics["normative_context_evidence"] = contextual_evidence

    if ("ambiguous_normative_trigger" in flags
            and str(method or "") == "modalless_obligation"
            and clause_signature.get("norm_bearer_status") == "accepted"
            and source_signature.get("norm_source_units")):
        flags.discard("ambiguous_normative_trigger")
        metrics["normative_cue_status"] = "contextual"
        metrics["normative_context_evidence"] = sorted(set(
            metrics.get("normative_context_evidence", [])
            + ["active_normative_source_and_agentive_target"]
        ))

    condition_positions = _frame_positions(deontic, ("condition",))
    action_positions = _frame_positions(deontic, ("action", "else_action"))
    represented_positions = condition_positions | action_positions
    for sentence_index, index in selected_action_roots:
        if (0 <= sentence_index < len(groups)
                and 0 <= index < len(groups[sentence_index]["tokens"])):
            source_predicates.setdefault(
                (sentence_index, index),
                _token_lemma(groups[sentence_index]["tokens"][index]),
            )
    relevant_predicate_positions = (
        set(selected_action_roots)
        | set(source_predicates).intersection(condition_scope_positions)
    )
    if not relevant_predicate_positions:
        relevant_predicate_positions = set(source_predicates).intersection(
            action_scope_positions | condition_scope_positions
        )
    represented_source_predicates = relevant_predicate_positions.intersection(
        represented_positions
    )

    if condition_positions.intersection(root_positions):
        flags.add("condition_contains_main_predicate")
    if str(method or "") == "postposed_conditional" and condition_heads:
        for sentence_index, condition_index in condition_heads:
            tokens = groups[sentence_index]["tokens"]
            governing_index = tokens[condition_index].get("head")
            if not isinstance(governing_index, int):
                continue
            sentence_actions = {
                index for sent, index in action_positions
                if sent == sentence_index
            }
            if (governing_index in sentence_actions
                    and any(index < governing_index for index in sentence_actions)):
                flags.add("postposed_condition_scope_risk")
                break

    condition_content_positions = {
        position for position in condition_scope_positions
        if (str(groups[position[0]]["tokens"][position[1]].get("pos")) in _CONTENT_POS
            or str(groups[position[0]]["tokens"][position[1]].get("dep")) == "neg")
    }
    condition_content_lemmas = {
        _token_lemma(groups[sent]["tokens"][index])
        for sent, index in condition_content_positions
    }
    condition_content_lemmas.discard("")
    covered_condition_lemmas = condition_content_lemmas.intersection(
        set(units["condition"])
    )
    condition_content_coverage = (
        len(covered_condition_lemmas) / len(condition_content_lemmas)
        if condition_content_lemmas else 1.0
    )

    all_source_predicate_count = len(source_predicates)
    source_predicate_count = len(relevant_predicate_positions)
    represented_count = len(represented_source_predicates)
    predicate_coverage = (represented_count / source_predicate_count
                          if source_predicate_count else 1.0)
    component_content_count = sum(
        1 for key in ("agent", "condition", "action", "else_action")
        for token in entries[key].get("annotation", [])
        if isinstance(token, dict) and str(token.get("pos")) in _CONTENT_POS
    )
    metrics.update({
        "source_sentence_count": len(groups),
        "source_token_count": source_token_count,
        "source_content_token_count": source_content_count,
        "component_content_token_count": component_content_count,
        "source_predicate_count": source_predicate_count,
        "all_source_predicate_count": all_source_predicate_count,
        "represented_predicate_count": represented_count,
        "predicate_coverage": round(predicate_coverage, 3),
        "source_modal_count": source_modal_count,
        "condition_clause_count": len(condition_heads),
        "condition_content_coverage": round(condition_content_coverage, 3),
        "expected_action_predicate_count": len(
            selected_action_roots or action_scope_positions.intersection(source_predicates)
        ),
        "represented_action_predicate_count": len(action_positions),
        "missing_argument_heads": sorted(set(missing_argument_heads)),
        "source_numbers": sorted(source_number_units),
        "source_quantifiers": sorted(source_quantifiers),
    })

    condition_text = str(entries["condition"].get("text") or "").strip()
    action_text = str(entries["action"].get("text") or "").strip()
    if rule_type != "constitutive":
        if imperative_structure:
            flags.discard("normative_trigger_absent")
            flags.discard("ambiguous_normative_trigger")
            flags.discard("descriptive_conditional_risk")
            metrics["normative_cue_status"] = "imperative"
        if condition_heads and not condition_text:
            flags.add("condition_missing")
        condition_status, condition_frames = _component_frames(deontic, "condition")
        unrepresented_condition_heads = set()
        for sentence_index, index in condition_heads:
            if (sentence_index, index) in condition_positions:
                continue
            token = groups[sentence_index]["tokens"][index]
            lemma = _token_lemma(token)
            copular_frame = any(
                bool(frame.get("copular"))
                and frame.get("sentence_index") == sentence_index
                for frame in condition_frames
            )
            if lemma not in set(units["condition"]) and not copular_frame:
                unrepresented_condition_heads.add((sentence_index, index))
        if condition_text and unrepresented_condition_heads:
            flags.add("condition_predicate_missing")
        if (condition_text and condition_heads and len(condition_content_lemmas) >= 3
                and condition_content_coverage < 0.65):
            flags.add("condition_boundary_risk")
        local_tail_preserved = bool(
            _LOCAL_REDUCED_TAIL_RE.search(str(source_sentence))
            and _LOCAL_REDUCED_TAIL_RE.search(action_text)
        )
        latent_cue = bool(re.search(
            r"\b(?:if|when|unless|until|provided\s+that)\b",
            str(source_sentence), re.IGNORECASE))
        if (latent_cue and not condition_heads
                and _inquiry_if_clause_heads(groups)
                and not _non_inquiry_condition_marker_present(
                    groups, str(source_sentence))):
            # Ainus tingimusvihje on teadmis-verbi if-komplement
            # ('determine if ...') -- pole laatentne tingimus.
            latent_cue = False
        if (not condition_text and not condition_heads
                and not local_tail_preserved
                and latent_cue):
            flags.add("latent_condition_risk")

        action_lemmas = set(units["action"] + units["else_action"])
        expected_action_predicates = (
            (selected_action_roots or action_scope_positions.intersection(source_predicates))
            - condition_positions
        )
        filtered_expected = set()
        for sentence_index, index in expected_action_predicates:
            token = groups[sentence_index]["tokens"][index]
            lemma = _token_lemma(token)
            child_map = _children(groups[sentence_index]["tokens"])
            has_action_complement = any(
                str(groups[sentence_index]["tokens"][child].get("dep"))
                in {"xcomp", "ccomp"}
                for child in child_map.get(index, [])
            )
            if lemma in _ACTION_CARRIER_LEMMAS and has_action_complement:
                continue
            if lemma == "note" and str(source_sentence).lstrip().casefold().startswith("note:"):
                continue
            filtered_expected.add((sentence_index, index))
        expected_action_predicates = filtered_expected
        metrics["expected_action_predicate_count"] = len(expected_action_predicates)
        missing_action_predicates = {
            position for position in expected_action_predicates
            if position not in action_positions
            and source_predicates[position] not in action_lemmas
        }
        if action_text and missing_action_predicates:
            flags.add("action_predicate_missing")
            metrics["missing_action_predicates"] = sorted(
                source_predicates[position] for position in missing_action_predicates
            )

        represented_expected = {
            position for position in expected_action_predicates
            if position in action_positions
            or source_predicates[position] in action_lemmas
        }
        missing_argument_heads = []
        for sentence_index, index in represented_expected:
            tokens = groups[sentence_index]["tokens"]
            child_map = _children(tokens)
            for child in child_map.get(index, []):
                child_token = tokens[child]
                dep = str(child_token.get("dep") or "")
                candidates = []
                if dep in _ARGUMENT_DEPS:
                    candidates.append(child)
                elif dep == "prep":
                    candidates.extend(
                        pobj for pobj in child_map.get(child, [])
                        if str(tokens[pobj].get("dep")) in {"pobj", "pcomp"}
                        and pobj >= index
                    )
                for candidate in candidates:
                    lemma = _token_lemma(tokens[candidate])
                    if lemma and not _lexical_intersection(
                            {lemma}, action_lemmas):
                        missing_argument_heads.append(lemma)
        metrics["missing_argument_heads"] = sorted(set(missing_argument_heads))
        if missing_argument_heads:
            flags.add("action_argument_missing")

        action_status, action_frames = _component_frames(deontic, "action")
        if action_text and (action_status != "parsed" or not action_frames):
            flags.add("action_semantics_unresolved")
        if condition_text and condition_status != "parsed":
            flags.add("condition_semantics_unresolved")

        primary_positions = (
            set(selected_action_roots) or set(modal_heads or root_positions)
        ) - condition_positions
        normalized_primary_positions = set()
        for sentence_index, index in primary_positions:
            tokens = groups[sentence_index]["tokens"]
            child_map = _children(tokens)
            lemma = _token_lemma(tokens[index])
            complements = [
                child for child in child_map.get(index, [])
                if str(tokens[child].get("dep")) in {"xcomp", "ccomp"}
                and str(tokens[child].get("pos")) in {"VERB", "AUX"}
            ]
            if lemma in _ACTION_CARRIER_LEMMAS and complements:
                normalized_primary_positions.add((sentence_index, complements[0]))
            else:
                normalized_primary_positions.add((sentence_index, index))
        first_action_position = None
        if action_frames:
            first = action_frames[0]
            if isinstance(first.get("sentence_index"), int) \
                    and isinstance(first.get("token_index"), int):
                first_action_position = (
                    int(first["sentence_index"]), int(first["token_index"])
                )
        if (first_action_position and normalized_primary_positions
                and first_action_position not in normalized_primary_positions
                and normalized_primary_positions.intersection(action_positions)):
            flags.add("action_root_mismatch")

        source_lower = str(source_sentence).casefold()
        if re.search(
                r"\b(?:may|might|can|could)\s+(?:have|need)\s+to\b",
                source_lower,
        ):
            flags.add("compound_modal_risk")
        if modal_type == "permission" and re.search(r"\bmay\b", source_lower):
            epistemic = False
            for sentence_index, index in normalized_primary_positions:
                tokens = groups[sentence_index]["tokens"]
                if _predicate_has_epistemic_may_reading(
                        tokens, index, _children(tokens)):
                    epistemic = True
                    break
            if epistemic:
                flags.add("epistemic_may_risk")
            # Astmeline tõend: kui agent ei ole TINGIMUSTETA normikandja JA
            # tegevuse verb eelistab WordNetis elutut subjekti, on loa-lugemine
            # kahtlane. Ainult lipp, mitte kõrvaldamine — vt
            # _subject_animacy_share.
            #
            # `norm_bearer_status` siin ei sobi: see rakendab M0 poliitikat
            # kontekstiklasse lubavas režiimis ja annab „accepted" ka
            # sõnadele nagu „Professional practices" või „Asbestos products",
            # s.t täpsetele juhtudele, mida see lipp peab tabama.
            # `allow_context=False` üksi on omakorda liiga range — see on puhas
            # `noun.person` test ja annab False ka sõnadele „the operator" ja
            # „EPA" —, seetõttu vabastab NER-i asutuse-/isikumärgend samuti.
            agent_entities = {
                str(token.get("ent_type") or "")
                for token in (entries["agent"].get("annotation") or [])
                if isinstance(token, dict)
            }
            if not (is_agentive_text(agent_text, allow_context=False)
                    or agent_entities & {"ORG", "PERSON", "NORP", "GPE"}):
                for sentence_index, index in normalized_primary_positions:
                    tokens = groups[sentence_index]["tokens"]
                    share = _subject_animacy_share(_token_lemma(tokens[index]))
                    if share is not None and share < 0.5:
                        flags.add("nonagentive_subject_profile_risk")
                        break

        if source_predicate_count >= 2 and predicate_coverage < 0.50:
            flags.add("low_predicate_coverage")

        for sentence_index, index in expected_action_predicates:
            tokens = groups[sentence_index]["tokens"]
            child_map = _children(tokens)
            source_negated = any(
                str(tokens[child].get("dep")) == "neg"
                for child in child_map.get(index, [])
            ) or any(_token_lemma(tokens[child]) == "never"
                     for child in child_map.get(index, []))
            if source_negated and modal_type != "prohibition" \
                    and not ({"not", "never", "no"} & rule_units):
                flags.add("negation_missing")

        if subject_positions and not imperative_structure \
                and str(method) != "operational_signal":
            agent_units = set(units["agent"])
            subject_lemmas = {
                _token_lemma(groups[sent]["tokens"][index])
                for sent, index in subject_positions
            }
            subject_lemmas.discard("")
            if not agent_units:
                flags.add("agent_missing_risk")
            elif subject_lemmas and not _lexical_intersection(
                    subject_lemmas, agent_units):
                flags.add("agent_subject_mismatch")

    missing_numbers = source_number_units.difference(all_component_set)
    if missing_numbers:
        flags.add("number_missing")
        metrics["missing_numbers"] = sorted(missing_numbers)
    missing_quantifiers = source_quantifiers.difference(all_component_set)
    if missing_quantifiers:
        flags.add("quantifier_missing")
        metrics["missing_quantifiers"] = sorted(missing_quantifiers)

    if set(units["agent"]).intersection(_ANAPHORIC_HEADS):
        flags.add("anaphora_risk")
    if source_modal_count > 1:
        flags.add("multiple_modals")
    if len(condition_heads) > 1:
        flags.add("multiple_conditions")
    if len(groups) > 1:
        flags.add("multi_sentence_source")
    if all_source_predicate_count > 4:
        flags.add("complex_predicate_structure")
    if source_token_count > 60:
        flags.add("long_sentence_risk")

    comparison = signatures.get("comparison") or {}
    comparison_fields = comparison.get("fields") or {}
    status = lambda name: (comparison_fields.get(name) or {}).get("status")
    embedded_condition_preserved = (
        not condition_text
        and _local_condition_is_preserved(source_sentence, action_text)
    )
    if embedded_condition_preserved:
        condition_field = comparison_fields.get("condition") or {}
        condition_field.update({
            "status": "not_applicable",
            "rule": False,
            "reason": "condition is a preserved local action modifier",
        })
        comparison_fields["condition"] = condition_field
        condition_span_field = comparison_fields.get("condition_span") or {}
        condition_span_field.update({
            "status": "not_applicable",
            "rule": [],
            "reason": "condition is a preserved local action modifier",
        })
        comparison_fields["condition_span"] = condition_span_field
        condition_operator_field = comparison_fields.get(
            "condition_operator") or {}
        condition_operator_field.update({
            "status": "not_applicable",
            "rule": "NONE",
            "reason": "temporal tail is retained inside the action span",
        })
        comparison_fields["condition_operator"] = condition_operator_field
        action_span_field = comparison_fields.get("action_span") or {}
        if action_span_field.get("status") == "too_wide":
            action_span_field.update({
                "status": "preserved",
                "reason": "local condition is retained inside the action span",
            })
            comparison_fields["action_span"] = action_span_field
        comparison["failures"] = [
            failure for failure in comparison.get("failures") or []
            if failure not in {"condition", "condition_span", "action_span"}
        ]
        comparison["unresolved"] = [
            item for item in comparison.get("unresolved") or []
            if item not in {"condition", "condition_operator"}
        ]
        if not comparison.get("failures"):
            comparison["status"] = (
                "review" if comparison.get("unresolved") else "pass"
            )
        flags.discard("condition_missing")
        flags.discard("condition_boundary_risk")
        flags.discard("latent_condition_risk")
        flags.discard("condition_operator_unresolved")
    # iter21 fixRF6bc: deklaratiivne (mittetemplateeritud) reegel voib hoida
    # allika TAIELIKU tingimuskliausli verbatim ACTION'i sees ('A buyer may
    # ask for a new test if your state requires disclosure ...'). Tingimus
    # pole kadunud -- struktuurne CONDITION-pesa on lihtsalt tühi. Kui
    # tingimuse sisusonade kate rule_text uhikutes on >= 0.65 JA tingimuse
    # predikaadid on kaetud, on condition/condition_span/condition_operator/
    # condition_negation preserved; action_span 'too_wide' on preserved, kui
    # valjapoole jaavad positsioonid on tingimuse skoobis. Sama printsiip
    # nagu embedded_condition_preserved, aga TAIELIKU kliausliga.
    # Valvur RULE_RISK_INLINE_CONDITION=0.
    inline_condition_preserved = False
    if (os.environ.get("RULE_RISK_INLINE_CONDITION", "1") == "1"
            and not embedded_condition_preserved
            and not condition_text
            and condition_content_positions
            and not re.match(r"^\s*IF\s+.*?\s+THEN\s+", str(rule_text or ""),
                             re.DOTALL | re.IGNORECASE)
            and re.search(
                r"\b(?:if|when|whenever|where|unless|once|as\s+long\s+as)\b",
                str(rule_text or ""), re.IGNORECASE)):
        inline_covered = sum(
            1 for sent, index in condition_content_positions
            if _token_lemma(groups[sent]["tokens"][index]) in rule_units
            or _unit(groups[sent]["tokens"][index].get("text")) in rule_units
        )
        inline_coverage = inline_covered / len(condition_content_positions)
        inline_predicates_ok = all(
            _token_lemma(groups[sent]["tokens"][index]) in rule_units
            or _unit(groups[sent]["tokens"][index].get("text")) in rule_units
            for sent, index in condition_heads
        )
        inline_condition_preserved = (
            inline_coverage >= 0.65 and inline_predicates_ok
        )
    if inline_condition_preserved:
        fixed_names = set()
        condition_field = comparison_fields.get("condition") or {}
        if str(condition_field.get("status") or "") in {
                "missing", "changed", "unresolved"}:
            condition_field.update({
                "status": "preserved",
                "rule": True,
                "reason": "condition rendered inline in declarative rule",
            })
            comparison_fields["condition"] = condition_field
            fixed_names.add("condition")
        condition_span_field = comparison_fields.get("condition_span") or {}
        if str(condition_span_field.get("status") or "") in {
                "missing", "changed", "too_narrow", "too_wide",
                "unresolved"}:
            condition_span_field.update({
                "status": "preserved",
                "reason": "condition rendered inline in declarative rule",
            })
            comparison_fields["condition_span"] = condition_span_field
            fixed_names.add("condition_span")
        condition_operator_field = comparison_fields.get(
            "condition_operator") or {}
        if str(condition_operator_field.get("status") or "") in {
                "changed", "unresolved"}:
            condition_operator_field.update({
                "status": "preserved",
                "rule": condition_operator_field.get("source"),
                "reason": "inline condition keeps the source operator",
            })
            comparison_fields["condition_operator"] = condition_operator_field
            fixed_names.add("condition_operator")
        condition_negation_field = comparison_fields.get(
            "condition_negation") or {}
        if str(condition_negation_field.get("status") or "") in {
                "changed", "unresolved"}:
            condition_negation_field.update({
                "status": "preserved",
                "rule": condition_negation_field.get("source"),
                "reason": "inline condition keeps the source negation",
            })
            comparison_fields["condition_negation"] = condition_negation_field
            fixed_names.add("condition_negation")
        action_span_field = comparison_fields.get("action_span") or {}
        if str(action_span_field.get("status") or "") == "too_wide":
            span_source = action_span_field.get("source") or {}
            allowed_texts = {
                _unit(text)
                for key in ("core", "allowed")
                for text in (span_source.get(key) or [])
            }
            actual_texts = {
                _unit(text) for text in (action_span_field.get("rule") or [])
            }
            condition_texts = set()
            for sent, index in condition_content_positions:
                token = groups[sent]["tokens"][index]
                condition_texts.add(_unit(token.get("text")))
                condition_texts.add(_unit(_token_lemma(token)))
            condition_texts.discard("")
            outside_texts = {
                text for text in actual_texts - allowed_texts if text
            }
            if outside_texts and outside_texts.issubset(condition_texts):
                action_span_field.update({
                    "status": "preserved",
                    "reason": "inline condition retained inside action span",
                })
                comparison_fields["action_span"] = action_span_field
                fixed_names.add("action_span")
        comparison["failures"] = [
            failure for failure in comparison.get("failures") or []
            if failure not in fixed_names
        ]
        comparison["unresolved"] = [
            item for item in comparison.get("unresolved") or []
            if item not in fixed_names
        ]
        if not comparison.get("failures"):
            comparison["status"] = (
                "review" if comparison.get("unresolved") else "pass"
            )
        flags.discard("condition_missing")
        flags.discard("condition_boundary_risk")
        flags.discard("latent_condition_risk")
        flags.discard("condition_operator_unresolved")
        flags.discard("condition_semantics_unresolved")
    # iter23 fixIC6: M4/fixIC2 ajalise tingimuse IF-renderdus ('IF before
    # you burn wood THEN ...') liigutab BEFORE/AFTER/UNTIL/ONCE-operaatori
    # allika ACTION-skoobist reegli CONDITION-skoope. Scope-tundlik
    # temporal_relations-vordlus margib siis 'changed', kuigi operaator ja
    # avaldis on verbatim sailinud (tingimus ISENDAST on ajaline klausel;
    # scope'i liikumine on repartitsiooni-artefakt, vt fixRF6a printsiip).
    # Kui scope'ita votmed (operator, value, unit) klapivad JA reegli
    # condition_keyword on ajaline marker, on temporal_relations preserved.
    # Valvur RULE_RISK_TEMPORAL_COND_SCOPE=0.
    # kimi-fixIC6a (valvur RULE_RISK_TEMPORAL_COND_STRICT=0 ennistab laia
    # kuju): ulekirjutus kehtib ainult JARJEKORRA-operaatoritele
    # (before/after/once). 'until' margib kohustuse KESTUSE loppu
    # ('keep records until closed' = kohustus kestab kuni sulgemiseni),
    # mitte aktiveerimiseelduse; 'IF until X THEN keep records' poordab
    # loogilist rolli ja peab jaama tuvastatavaks. Lisaks noutakse, et
    # reegli tingimustekst esineks lahtelauses verbatim -- muidu liiguks
    # labi moonutatud umberstruktuur ('IF before 30 days before you close'
    # lausetest 'notify 30 days before you close'; vt juhtum 10760).
    if (os.environ.get("RULE_RISK_TEMPORAL_COND_SCOPE", "1") == "1"
            and status("temporal_relations") in {"missing", "changed"}):
        cond_kw = str((deontic or {}).get("condition_keyword") or "").lower()
        if cond_kw in {"after", "before", "until", "once"}:
            strict = os.environ.get(
                "RULE_RISK_TEMPORAL_COND_STRICT", "1") == "1"
            if strict:
                cond_entry_text = " ".join(str(
                    _entry(deontic, "condition").get("text") or ""
                ).split()).strip(" ,;.").casefold()
                source_normalized = " ".join(
                    str(source_sentence or "").split()).casefold()
                verbatim_condition = bool(cond_entry_text) and (
                    cond_entry_text in source_normalized)
                cond_kw = "" if cond_kw == "until" else cond_kw
                if not verbatim_condition:
                    cond_kw = ""
        if cond_kw in {"after", "before", "until", "once"}:
            temporal_field = comparison_fields.get("temporal_relations") or {}
            src_keys = {
                (str(e.get("operator") or ""), str(e.get("value") or ""),
                 str(e.get("unit") or ""))
                for e in (temporal_field.get("source") or [])
            }
            rule_keys = {
                (str(e.get("operator") or ""), str(e.get("value") or ""),
                 str(e.get("unit") or ""))
                for e in (temporal_field.get("rule") or [])
            }
            src_keys.discard(("", "", ""))
            rule_keys.discard(("", "", ""))
            if src_keys and src_keys == rule_keys:
                temporal_field.update({
                    "status": "preserved",
                    "reason": ("temporal operator moved verbatim into the "
                               "IF-scope of a temporal condition rule"),
                })
                comparison_fields["temporal_relations"] = temporal_field
                comparison["failures"] = [
                    failure for failure in comparison.get("failures") or []
                    if failure != "temporal_relations"
                ]
                comparison["unresolved"] = [
                    item for item in comparison.get("unresolved") or []
                    if item != "temporal_relations"
                ]
                if not comparison.get("failures"):
                    comparison["status"] = (
                        "review" if comparison.get("unresolved") else "pass")
    # iter22 fixVB1: verbatim-reegel (rule_text == source_sentence trim-
    # järgselt) SAILITAB kogu allikasisu definitsiooni järgi -- ukski
    # 'missing'/'changed'/'too_narrow'/'too_wide'/'unresolved' span- ega
    # sisusailituse evidence ei saa olla tegelik sisukadu, vaid on komponent-
    # piiride arvestuserinevus ekstraktori ja soltumatu klauslianalüüsi
    # vahel (nt passiivse 'Reports must be sent by your water supplier'
    # AGENT='Reports' vs kandja 'supplier'; frontitud diskursuse-PP 'At that
    # time' CONDITION-pesas, mida klauslianalüüs tingimusena ei jälgi;
    # kausatiiv 'have an auditor perform' koos kandjaverbiga ACTION'is).
    # Jou- ja normatiivsusvaljad (normativity, modality, deontic_operator,
    # deontic_polarity, norm_bearer) JAATAKSE puutumata -- need on
    # allikapoolsed otsused (episteemiline may, mitte-normatiivne allikas
    # jaab rejected'iks/review'ks). Valvur RULE_RISK_VERBATIM_CONTENT=0.
    verbatim_rule = (
        bool(str(rule_text or "").strip())
        and str(rule_text or "").strip() == str(source_sentence or "").strip()
    )
    if (verbatim_rule
            and os.environ.get("RULE_RISK_VERBATIM_CONTENT", "1") == "1"):
        vb_fixed = set()
        for field_name in _VERBATIM_CONTENT_FIELDS:
            field = comparison_fields.get(field_name)
            if field is None:
                # Span-vordlus ei andnud komponentkirjet uldse (nt lahte-
                # analuus lahendamata) -- valja puudumine loetakse D-
                # kriteeriumis 'unresolved'iks; verbatim-reeglil on sisu
                # siiski taielikult olemas.
                comparison_fields[field_name] = {
                    "status": "preserved",
                    "reason": ("verbatim rule retains all source content; "
                               "component span comparison not applicable"),
                }
                vb_fixed.add(field_name)
                continue
            if str(field.get("status") or "") in {
                    "missing", "changed", "too_narrow", "too_wide",
                    "unresolved"}:
                field.update({
                    "status": "preserved",
                    "reason": ("verbatim rule retains all source content; "
                               "component-boundary difference only"),
                })
                comparison_fields[field_name] = field
                vb_fixed.add(field_name)
        if vb_fixed:
            comparison["failures"] = [
                failure for failure in comparison.get("failures") or []
                if failure not in vb_fixed
            ]
            comparison["unresolved"] = [
                item for item in comparison.get("unresolved") or []
                if item not in vb_fixed
            ]
            if not comparison.get("failures"):
                comparison["status"] = (
                    "review" if comparison.get("unresolved") else "pass"
                )
        # 'action_root_mismatch' (kaal 6) on samuti komponent-tasandi
        # arvestus ('modal force is attached to a non-root source
        # predicate', nt kausatiiv 'have an auditor perform') -- verbatim-
        # reegli tekst sailitab modali ja tegevuse struktuuri tousiselt.
        flags.discard("action_root_mismatch")
    # iter17 (kasutaja luba): verbatim lause-eelne skoop-tingimus (fixU-
    # scope PP/gerund-advcl) on tahtlikult OPERAATORITA renderdatud -- see
    # pole lahendamata operaator ega lahendamata klausli-semantika.
    # Kitsas: AINULT kui unresolved-lipp tekkiks JA tingimus on
    # struktuurilt verbatim lause-eelne PP/advcl. Valvur RULE_RISK_SCOPE_OP=0.
    if (os.environ.get("RULE_RISK_SCOPE_OP", "1") == "1"
            and condition_text
            and (status("condition_operator") == "unresolved"
                 or "condition_semantics_unresolved" in flags)
            and _is_fronted_verbatim_scope(
                source_sentence, condition_text, deontic,
                source_tokens=(groups[0].get("tokens") or [])
                if groups else ())):
        condition_operator_field = comparison_fields.get(
            "condition_operator") or {}
        condition_operator_field.update({
            "status": "not_applicable",
            "rule": "NONE",
            "reason": ("verbatim fronted scope PP/advcl from source; "
                       "no logical operator to resolve"),
        })
        comparison_fields["condition_operator"] = condition_operator_field
        comparison["unresolved"] = [
            item for item in comparison.get("unresolved") or []
            if item != "condition_operator"
        ]
        if not comparison.get("failures"):
            comparison["status"] = (
                "review" if comparison.get("unresolved") else "pass"
            )
        flags.discard("condition_operator_unresolved")
        flags.discard("condition_semantics_unresolved")
    if status("modality") == "changed":
        flags.add("modal_force_risk")
    if status("deontic_operator") == "changed":
        flags.add("deontic_operator_changed")
    if status("deontic_polarity") == "changed":
        flags.add("deontic_polarity_changed")
    if status("condition_operator") == "changed":
        flags.add("condition_operator_changed")
    elif status("condition_operator") == "unresolved":
        flags.add("condition_operator_unresolved")
    if status("condition_negation") == "changed":
        flags.add("condition_negation_changed")
    elif status("condition_negation") == "unresolved":
        flags.add("condition_negation_unresolved")
    if status("coordination_operator") == "changed":
        flags.add("coordination_operator_changed")
    elif status("coordination_operator") == "unresolved":
        flags.add("coordination_scope_unresolved")
    if status("coordination_scope") == "changed":
        flags.add("coordination_scope_changed")
    elif status("coordination_scope") == "unresolved":
        flags.add("coordination_scope_unresolved")
    if status("comparators") in {"missing", "changed"}:
        flags.add("comparator_semantics_changed")
    elif status("comparators") == "unresolved":
        flags.add("comparator_semantics_unresolved")
    if status("temporal_relations") in {"missing", "changed"}:
        flags.add("temporal_operator_changed")
    elif status("temporal_relations") == "unresolved":
        flags.add("temporal_operator_unresolved")
    if status("event_aspect") == "changed":
        flags.add("event_aspect_changed")
    elif status("event_aspect") == "unresolved":
        flags.add("event_aspect_unresolved")
    if status("condition") == "missing":
        flags.add("condition_missing")
    elif status("condition") == "changed":
        flags.add("condition_boundary_risk")
    elif (status("condition") == "preserved"
          and status("condition_span") == "preserved"):
        flags.discard("condition_boundary_risk")
    if status("action_predicate") in {"missing", "changed"}:
        flags.add("action_predicate_missing")
    if status("agent") == "missing":
        flags.add("agent_missing_risk")
    elif status("agent") == "changed":
        flags.add("agent_subject_mismatch")
    if status("agent_span") == "missing":
        flags.add("agent_wrong_span")
    if status("normative_source") in {"missing", "changed"}:
        flags.add("normative_source_missing")
    if status("condition_span") in {"missing", "too_narrow", "too_wide"}:
        flags.add("condition_boundary_risk")
    if status("action_span") in {"missing", "too_narrow"}:
        flags.add("action_truncated")
    if status("norm_bearer") == "rejected":
        flags.add("norm_bearer_rejected")
    elif status("norm_bearer") == "unresolved":
        flags.add("norm_bearer_unresolved")
    if status("normativity") == "rejected":
        flags.add("non_normative_source_risk")
    # iter19 fixAI4: 'may'-loa tekstiline kahesus on juba D0 struktuuri-
    # kontrollis positiivselt lahendatud (normativity preserved, modality
    # preserved, normikandja accepted, episteemilist lugemist ei leitud) --
    # pelk tekstipõhine kahesuse lipp on siis topeltkaristus. Kitsas: AINULT
    # permission-tüüp. Valvur RULE_RISK_CLEAR_RESOLVED_MAY=0.
    if (os.environ.get("RULE_RISK_CLEAR_RESOLVED_MAY", "1") == "1"
            and "ambiguous_normative_trigger" in flags
            and modal_type == "permission"
            and status("normativity") == "preserved"
            and status("modality") == "preserved"
            and "epistemic_may_risk" not in flags
            and str(clause_signature.get("norm_bearer_status") or "")
            == "accepted"):
        flags.discard("ambiguous_normative_trigger")
        metrics["normative_cue_status"] = "contextual"
    # iter20 fixMF2b: 'recommend'-vihje tekstiline kahesus on lahendatud,
    # kui _source_modality (RULE_RISK_RECOMMEND_MODALITY) sidus lahte
    # soovituse ja reegli 'should' modaliteedi preserved-olekusse ning
    # normikandja on aktsepteeritud -- sama topeltkaristuse eemaldus nagu
    # fixAI4 may-loa puhul. Valvur RULE_RISK_CLEAR_RESOLVED_RECOMMEND=0.
    if (os.environ.get("RULE_RISK_CLEAR_RESOLVED_RECOMMEND", "1") == "1"
            and "ambiguous_normative_trigger" in flags
            and re.search(r"\brecommend", str(source_sentence).casefold())
            and status("normativity") == "preserved"
            and status("modality") == "preserved"
            and str(clause_signature.get("norm_bearer_status") or "")
            == "accepted"):
        flags.discard("ambiguous_normative_trigger")
        metrics["normative_cue_status"] = "contextual"
    # iter21 fixRF2: sama printsiip uldiselt -- kahesuse tekstilipp on
    # topeltkaristus, kui struktuursed D0/D4-kontrollid on normatiivsuse ja
    # modaalsuse positiivselt lahendanud ning normikandja on aktsepteeritud
    # (nt 'States may not request reimbursement' -- prohibition on modality-
    # valjas preserved). Episteemiline may-lugemine jaab keelima.
    # Valvur RULE_RISK_CLEAR_RESOLVED_AMBIG=0.
    if (os.environ.get("RULE_RISK_CLEAR_RESOLVED_AMBIG", "1") == "1"
            and "ambiguous_normative_trigger" in flags
            and status("normativity") == "preserved"
            and status("modality") == "preserved"
            and "epistemic_may_risk" not in flags
            and str(clause_signature.get("norm_bearer_status") or "")
            == "accepted"):
        flags.discard("ambiguous_normative_trigger")
        metrics["normative_cue_status"] = "contextual"
    # iter21 fixRF5b: 'may not'/'shall not'/'must not' on prohibition'i
    # korral OTSENE keelu-vihje, mitte kahese loa marker -- passiivsetel
    # ja agentless-keeludel normikandja ei pruugi olla 'accepted' (see on
    # eraldi review-kriteerium), kuid kahesuse tekstilipp on ikka
    # topeltkaristus, kui normatiivsus ja modaalsus on preserved. Kitsas:
    # AINULT modal_type == 'prohibition'. Episteemiline may-lugemine jaab
    # keelima. Valvur RULE_RISK_CLEAR_PROHIBITION_MAY=0.
    if (os.environ.get("RULE_RISK_CLEAR_PROHIBITION_MAY", "1") == "1"
            and "ambiguous_normative_trigger" in flags
            and modal_type == "prohibition"
            and re.search(r"\b(?:may|shall|must)\s+not\b",
                          str(source_sentence), re.IGNORECASE)
            and status("normativity") == "preserved"
            and status("modality") == "preserved"
            and "epistemic_may_risk" not in flags):
        flags.discard("ambiguous_normative_trigger")
        metrics["normative_cue_status"] = "contextual"
    if status("negation") in {"missing", "changed"}:
        flags.add("negation_missing")
    if status("numbers") == "missing":
        flags.add("number_missing")
    elif status("numbers") in {"preserved", "not_applicable"}:
        flags.discard("number_missing")
    if status("quantifiers") == "missing":
        flags.add("quantifier_missing")
    elif status("quantifiers") in {"preserved", "not_applicable"}:
        flags.discard("quantifier_missing")
    if status("quantifier_scope") == "changed":
        flags.add("quantifier_scope_changed")
    elif status("quantifier_scope") == "unresolved":
        flags.add("quantifier_scope_unresolved")
    if status("restrictive_modifiers") in {"missing", "changed"}:
        flags.add("restrictive_modifier_changed")
    elif status("restrictive_modifiers") == "unresolved":
        flags.add("restrictive_modifier_unresolved")
    if status("noun_scope") == "changed":
        noun_relations = (
            (comparison.get("fields") or {}).get("noun_scope") or {}
        ).get("relations") or {}
        directions = {
            str(item.get("direction") or "")
            for item in noun_relations.get("changes") or []
        }
        if "generalized" in directions:
            flags.add("noun_scope_generalized")
        if "specialized" in directions:
            flags.add("noun_scope_specialized")
    elif status("noun_scope") == "unresolved":
        flags.add("noun_scope_unresolved")
    if status("argument_roles") in {"missing", "changed"}:
        flags.add("argument_role_changed")
    elif status("argument_roles") == "unresolved":
        flags.add("argument_role_unresolved")
    if status("entities") in {"missing", "changed"}:
        flags.add("entity_preservation_risk")

    # A condition embedded under a coordinated action, relative modifier or
    # infinitival/purpose complement is local to that action phrase.  If its
    # lexical content is retained inside ACTION, an empty top-level CONDITION
    # is deliberate and must not be reported as a missing global antecedent.
    if (not embedded_condition_preserved and not condition_text
            and condition_heads and condition_content_lemmas):
        local_condition = True
        for sentence_index, condition_index in condition_heads:
            tokens = groups[sentence_index]["tokens"]
            current = condition_index
            seen = set()
            embedded = False
            while current not in seen and 0 <= current < len(tokens):
                seen.add(current)
                dep = str(tokens[current].get("dep") or "")
                if dep in {"conj", "relcl", "acl", "xcomp", "ccomp"}:
                    embedded = True
                    break
                parent = tokens[current].get("head")
                if not isinstance(parent, int) or parent == current:
                    break
                current = parent
            if not embedded:
                local_condition = False
                break
        retained_action_units = set(units["action"] + units["else_action"])
        if (local_condition
                and condition_content_lemmas.issubset(retained_action_units)):
            flags.discard("condition_missing")
            flags.discard("condition_boundary_risk")

    if embedded_condition_preserved:
        # Component-span comparison runs after the initial textual check and
        # can reintroduce this flag; the local-modifier decision is final.
        flags.discard("condition_missing")
        flags.discard("condition_boundary_risk")
        flags.discard("latent_condition_risk")

    if rule_type == "constitutive" or imperative_structure:
        flags.discard("agent_missing_risk")
        flags.discard("agent_subject_mismatch")
        flags.discard("agent_wrong_span")

    comparison["deterministic_acceptance"] = _deterministic_acceptance(
        comparison, flags, method,
    )
    metrics["deterministic_acceptance_status"] = (
        comparison["deterministic_acceptance"]["status"]
    )
    # iter21 fixRF5a: 'passive_bearer_unexpressed' on heuristiline vara-
    # hoiatus, mitte toenditud viga. Kui D0-D4 gate on reegli juba
    # aktsepteerinud JA semantiline vordlus on pass, on struktuurne
    # kontroll autoriteetne -- pelgalt lipu kaal (5) ei tohi reeglit
    # high-risk'i hoida. Acceptance arvutatakse ENNE eemaldust, nii et
    # gate'i otsus ise ei muutu. Valvur RULE_RISK_CLEAR_ACCEPTED_BEARER=0.
    if (os.environ.get("RULE_RISK_CLEAR_ACCEPTED_BEARER", "1") == "1"
            and "passive_bearer_unexpressed" in flags
            and metrics["deterministic_acceptance_status"] == "accepted"
            and comparison.get("status") == "pass"):
        flags.discard("passive_bearer_unexpressed")
    # iter22 fixVB2: 'ambiguous_normative_trigger' on tekstiline varahoiatus
    # (kahene normivihje nagu 'need to'/'responsible'). Kui D0-D4 gate on
    # reegli juba AKTEPTSEERINUD, on normatiivsus (D0) ja modaalsus (D4)
    # struktuursete kontrollidega positiivselt lahendatud -- pelk tekstilipp
    # on topeltkaristus (fixRF2/fixRF5b uldistus accepted-gate'ile; need
    # eeldavad bearer='accepted', mis modalless/soft meetoditel puudub).
    # Episteemiline may-lugemine jaab keelima. Acceptance arvutatakse ENNE
    # eemaldust. Valvur RULE_RISK_CLEAR_ACCEPTED_AMBIG=0.
    if (os.environ.get("RULE_RISK_CLEAR_ACCEPTED_AMBIG", "1") == "1"
            and "ambiguous_normative_trigger" in flags
            and metrics["deterministic_acceptance_status"] == "accepted"
            and "epistemic_may_risk" not in flags):
        flags.discard("ambiguous_normative_trigger")
        metrics["normative_cue_status"] = "contextual"
    metrics["semantic_comparison_status"] = comparison.get("status")
    metrics["semantic_comparison_failures"] = comparison.get("failures") or []
    metrics["semantic_comparison_unresolved"] = comparison.get("unresolved") or []
    source_signature = signatures.get("source_signature") or {}
    metrics["normative_clause_status"] = (
        (source_signature.get("normative_clause") or {}).get("status")
    )
    metrics["norm_bearer_status"] = (
        (source_signature.get("norm_bearer") or {}).get("status")
    )
    # claude-bearer-20261130: kandja väljendatus ja by-fraasi tegija eraldi
    # (ei muuda agent-välja ega vastuvõttu). Valvur RULE_RISK_BEARER_EXPRESSION=0.
    if os.environ.get("RULE_RISK_BEARER_EXPRESSION", "1") == "1":
        metrics["bearer_expression"] = derive_bearer_expression(
            groups, bearer_candidates, agent_text, clause_signature,
            imperative=bool(imperative_structure),
        )
    return _finalize_with_flag_resolution(flags, metrics, signatures)


def initialize_quality_risk_schema(con: sqlite3.Connection) -> None:
    con.executescript(QUALITY_SCHEMA_SQL)
    existing = {
        str(row[1]) for row in con.execute("PRAGMA table_info(rule_quality_risks)")
    }
    additions = {
        "signature_version": "TEXT",
        "comparison_status": "TEXT",
        "source_signature_json": "TEXT",
        "rule_signature_json": "TEXT",
        "signature_comparison_json": "TEXT",
        "original_flags_json": "TEXT NOT NULL DEFAULT '[]'",
        "resolved_flags_json": "TEXT NOT NULL DEFAULT '[]'",
        "resolved_flag_details_json": "TEXT NOT NULL DEFAULT '[]'",
        "acceptance_status": "TEXT NOT NULL DEFAULT 'review'",
        "formalization_eligible": "INTEGER NOT NULL DEFAULT 0",
    }
    for column, sql_type in additions.items():
        if column not in existing:
            con.execute(
                f"ALTER TABLE rule_quality_risks ADD COLUMN {column} {sql_type}"
            )
    con.execute(
        "INSERT INTO quality_risk_schema_metadata(key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        ("risk_version", RISK_VERSION),
    )
    con.execute(
        "INSERT INTO quality_risk_schema_metadata(key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        ("signature_version", SIGNATURE_VERSION),
    )


def rebuild_quality_risk_index(
    con: sqlite3.Connection,
    initialize: bool = True,
) -> dict[str, int]:
    """Rebuild the normalized review-risk index from rule metadata."""
    if initialize:
        initialize_quality_risk_schema(con)
    con.execute("DELETE FROM rule_quality_risks")
    counts = {"low": 0, "medium": 0, "high": 0, "indexed": 0}
    for rule_id, raw in con.execute("SELECT id, deontic FROM rules ORDER BY id"):
        value = _json_value(raw, {})
        risk = value.get("quality_risk") if isinstance(value, dict) else None
        if not isinstance(risk, dict):
            continue
        level = str(risk.get("risk_level") or "medium")
        if level not in {"low", "medium", "high"}:
            level = "medium"
        con.execute(
            "INSERT INTO rule_quality_risks(rule_id, risk_version, risk_level, "
            "risk_score, manual_review_required, flags_json, metrics_json, "
                "signature_version, comparison_status, source_signature_json, "
                "rule_signature_json, signature_comparison_json, "
                "original_flags_json, resolved_flags_json, "
                "resolved_flag_details_json, acceptance_status, "
                "formalization_eligible) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                rule_id, str(risk.get("risk_version") or RISK_VERSION), level,
                int(risk.get("risk_score") or 0),
                int(bool(risk.get("manual_review_required"))),
                json.dumps(risk.get("flags") or [], ensure_ascii=False),
                json.dumps(risk.get("metrics") or {}, ensure_ascii=False),
                str(risk.get("signature_version") or SIGNATURE_VERSION),
                str((risk.get("comparison") or {}).get("status") or "review"),
                json.dumps(risk.get("source_signature") or {}, ensure_ascii=False),
                json.dumps(risk.get("rule_signature") or {}, ensure_ascii=False),
                json.dumps(risk.get("comparison") or {}, ensure_ascii=False),
                json.dumps(
                    risk.get("original_flags")
                    if "original_flags" in risk else risk.get("flags") or [],
                    ensure_ascii=False,
                ),
                json.dumps(
                    risk.get("resolved_flags")
                    if "resolved_flags" in risk else risk.get("flags") or [],
                    ensure_ascii=False,
                ),
                json.dumps(
                    risk.get("resolved_flag_details") or [],
                    ensure_ascii=False,
                ),
                str(
                    risk.get("acceptance_status")
                    or (risk.get("output_policy") or {}).get("status")
                    or (risk.get("metrics") or {}).get(
                        "deterministic_acceptance_status"
                    )
                    or "review"
                ),
                int(bool(
                    (risk.get("output_policy") or {}).get(
                        "formalization_eligible", False
                    )
                )),
            ),
        )
        counts[level] += 1
        counts["indexed"] += 1
    return counts
