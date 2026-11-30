"""Regressioonitestid: passiivsete lausete normiadressaadi tuvastus (fixPB1).

Katab kimi-fixPB1 paranduse normative_clause_analysis._candidate_for_anchor
harus 3: passiivse normatiivpredikaadi (require-klassi) nsubjpass-subjekt on
normi adressaat (roll inherited_object), KUI kontrollitud tegevusjuur on
aktiivne. Vastunaited: passiivne xcomp ('to be submitted'), puuduv tegija,
ressursivajadus, no:ude-allika ja adressaadi segamine, eitus/modaalsus.

Ka:ivitus: .venv/Scripts/python.exe -X utf8 test_passive_bearer.py
"""

import os
import sys

import spacy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from normative_clause_analysis import analyze_normative_clause  # noqa: E402
from structured_semantics import enrich_deontic  # noqa: E402
from deterministic_rule_risk import assess_rule_risk  # noqa: E402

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


def require_clause(text, cue="require"):
    """Tagasta cue-le vastav klauslikandidaat (koos kandja ja spanidega)."""
    groups = annotation(text)
    analysis = analyze_normative_clause(groups, text, "deontic_modal")
    for candidate in analysis.get("clause_candidates") or []:
        anchor = candidate.get("anchor") or {}
        if anchor.get("cue") == cue:
            return analysis, candidate, groups
    raise AssertionError(f"cue {cue!r} ankru-klauslit ei leitud: {text!r}")


def bearer_of(candidate):
    return candidate.get("norm_bearer_candidate") or {}


def risk(source, rule, agent, action, modal="must", modal_type="obligation",
         method="deontic_modal", condition=""):
    groups = annotation(source)
    deontic = {
        "agent": {"text": agent, "annotation": []},
        "condition": {"text": condition, "annotation": []},
        "action": {"text": action, "annotation": []},
        "else_action": {"text": "", "annotation": []},
        "modal": {"text": modal, "annotation": []},
        "modal_type": modal_type,
        "rule_type": "normative",
        "condition_keyword": "",
    }
    enriched = enrich_deontic(deontic, groups, source)
    return assess_rule_risk(source, rule, enriched, groups, method)


def test_passive_required_subject_is_addressee():
    # Positiivne: 'Permitted facilities are required to submit' -- adressaat
    # on facilities; kitsendav 'Permitted' peab jaama agent-spani sisse.
    _, candidate, groups = require_clause(
        "Permitted facilities are required to submit a closure plan.")
    bearer = bearer_of(candidate)
    assert bearer.get("syntactic_role") == "inherited_object", bearer
    assert bearer.get("decision") == "accepted", bearer
    assert bearer.get("head") == "facility", bearer
    span_texts = [
        groups[p[0]]["tokens"][p[1]]["text"]
        for p in (candidate.get("expected_spans") or {}).get("agent_allowed")
        or []
    ]
    assert "Permitted" in span_texts and "facilities" in span_texts, span_texts


def test_passive_xcomp_subject_remains_patient():
    # Vastuna:ide: 'The report is required to BE SUBMITTED' -- report on
    # tegevuse patsient, mitte adressaat; adressaat on by-fraasis.
    _, candidate, _ = require_clause(
        "The report is required to be submitted by the operator.")
    bearer = bearer_of(candidate)
    assert bearer.get("syntactic_role") == "passive_agent", bearer
    assert bearer.get("head") == "operator", bearer
    assert bearer.get("decision") == "accepted", bearer


def test_passive_xcomp_without_agent_not_fabricated():
    # Vastuna:ide: tegijat pole väljendatud -- teda ei tohi 'report'i näol
    # välja mõelda ega aktsepteerida.
    analysis, candidate, _ = require_clause(
        "The report is required to be submitted.")
    bearer = bearer_of(candidate)
    assert bearer.get("decision") != "accepted", bearer
    assert bearer.get("head") != "report" or bearer.get("decision") != "accepted", bearer
    assert analysis.get("norm_bearer_status") != "accepted", analysis.get(
        "norm_bearer_status")


def test_norm_source_is_not_addressee():
    # 'The operator is required by the agency to submit' -- adressaat on
    # operator, mitte nõude allikas agency.
    _, candidate, _ = require_clause(
        "The operator is required by the agency to submit the report.")
    bearer = bearer_of(candidate)
    assert bearer.get("head") == "operator", bearer
    assert bearer.get("decision") == "accepted", bearer


def test_resource_need_is_not_addressee():
    # 'Additional time is required to complete the inspection' -- ressurss,
    # mitte kohustatud osapool; roll võib olla inherited_object, kuid
    # leksikaalne toendus peab adressaadi otsuse TAGASI LÜKKAMA.
    analysis, candidate, _ = require_clause(
        "Additional time is required to complete the inspection.")
    bearer = bearer_of(candidate)
    assert bearer.get("decision") != "accepted", bearer
    assert analysis.get("norm_bearer_status") != "accepted", analysis.get(
        "norm_bearer_status")


def test_negated_requirement_bearer_still_found():
    # Eitus ei kustuta adressaati: 'The operator is not required to submit'
    # -- kandja on endiselt operator (eituse säilimist kontrollivad D-väljad,
    # mitte adressaadi tuvastus).
    _, candidate, _ = require_clause(
        "The operator is not required to submit the report.")
    bearer = bearer_of(candidate)
    assert bearer.get("head") == "operator", bearer


def test_modality_bearer_found_but_may_not_strengthened():
    # 'The operator may be required to submit' -- adressaat on operator, aga
    # 'may' ei tohi muutuda 'must'-ks; taisahelas EI tohi aktsepteerida.
    _, candidate, _ = require_clause(
        "The operator may be required to submit the report.")
    bearer = bearer_of(candidate)
    assert bearer.get("head") == "operator", bearer
    result = risk(
        "The operator may be required to submit the report.",
        "The operator must submit the report.",
        "The operator", "submit the report",
    )
    assert result["acceptance_status"] != "accepted", result


def test_negation_drop_not_accepted():
    # Semantiline viga taisahelas: eituse kaotamine ei tohi aktsepteerida.
    result = risk(
        "The operator is not required to submit the report.",
        "The operator must submit the report.",
        "The operator", "submit the report",
    )
    assert result["acceptance_status"] != "accepted", result


def test_multi_clause_bearer_from_own_clause():
    # Mitme klausliga lause: adressaat tuleb oma klauslist, mitte lahimast
    # nimisonast ega korvalklausli subjektist ('the plan').
    _, candidate, _ = require_clause(
        "The approved plan becomes enforceable; permitted facilities are "
        "required to submit it.")
    bearer = bearer_of(candidate)
    assert bearer.get("head") == "facility", bearer
    assert bearer.get("decision") == "accepted", bearer


def test_subaction_actor_not_merged_with_addressee():
    # 'The operator is required to have the laboratory test the sample' --
    # adressaat on operator, mitte alamtegevuse tegija laboratory.
    _, candidate, _ = require_clause(
        "The operator is required to have the laboratory test the sample.")
    bearer = bearer_of(candidate)
    assert bearer.get("head") == "operator", bearer


def test_e2e_passive_addressee_accepted():
    # Taisahel (parser -> klauslianaluus -> riskikontroll): 3818-muster.
    result = risk(
        "Permitted facilities are required to submit a closure plan.",
        "Permitted facilities must submit a closure plan.",
        "Permitted facilities", "submit a closure plan",
    )
    assert result["acceptance_status"] == "accepted", result


def test_e2e_dropped_restrictive_modifier_not_accepted():
    # Vastuna:ide taisahelas: kitsendava 'Permitted' kaotus ei tohi
    # aktsepteerida (kitsendused jaavad jorelle).
    result = risk(
        "Permitted facilities are required to submit a closure plan.",
        "Facilities must submit a closure plan.",
        "Facilities", "submit a closure plan",
    )
    assert result["acceptance_status"] != "accepted", result


def test_guard_restores_legacy_patient_role():
    # Valvur puudutab ainult haru 3 (ankur EI ole ROOT, nt semikooloniga
    # mitme klausliga lauses 'required' kinnitub ccomp-na); lihtlause
    # ROOT-juhu lahendab olemasolev haru 2.
    os.environ["RULE_CLAUSE_PASSIVE_BEARER"] = "0"
    try:
        _, candidate, _ = require_clause(
            "Permitted facilities are required to submit a closure plan; "
            "the approved plan then becomes enforceable.")
        bearer = bearer_of(candidate)
        assert bearer.get("syntactic_role") == "patient", bearer
        assert bearer.get("decision") == "not_expressed", bearer
    finally:
        os.environ.pop("RULE_CLAUSE_PASSIVE_BEARER", None)


def test_ccomp_attached_passive_subject_is_addressee():
    # Sama lause valvuriga (vaikimisi): ccomp-kinnitusega 'required' puhul
    # tuleb adressaat ikkagi leida (see on ID 3818 tegelik parse).
    _, candidate, _ = require_clause(
        "Permitted facilities are required to submit a closure plan; "
        "the approved plan then becomes enforceable.")
    bearer = bearer_of(candidate)
    assert bearer.get("syntactic_role") == "inherited_object", bearer
    assert bearer.get("decision") == "accepted", bearer
    assert bearer.get("head") == "facility", bearer


TESTS = [
    test_passive_required_subject_is_addressee,
    test_passive_xcomp_subject_remains_patient,
    test_passive_xcomp_without_agent_not_fabricated,
    test_norm_source_is_not_addressee,
    test_resource_need_is_not_addressee,
    test_negated_requirement_bearer_still_found,
    test_modality_bearer_found_but_may_not_strengthened,
    test_negation_drop_not_accepted,
    test_multi_clause_bearer_from_own_clause,
    test_subaction_actor_not_merged_with_addressee,
    test_e2e_passive_addressee_accepted,
    test_e2e_dropped_restrictive_modifier_not_accepted,
    test_guard_restores_legacy_patient_role,
    test_ccomp_attached_passive_subject_is_addressee,
]


def main():
    failures = 0
    for test in TESTS:
        try:
            test()
        except AssertionError as exc:
            failures += 1
            print(f"[FAIL] {test.__name__}: {exc}")
        else:
            print(f"[OK] {test.__name__}")
    if failures:
        raise SystemExit(f"{failures} test(i) ebaonnestus")


if __name__ == "__main__":
    main()
