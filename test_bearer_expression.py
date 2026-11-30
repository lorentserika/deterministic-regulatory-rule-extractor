"""Regressioonid: väljendamata normikandja ja by-fraasi tegija (claude-bearer-20261130).

PROMPT_CLAUDE_kandjata_normid_20261130.md §5 olukorrad 1-8. Iga test kirjeldab,
mida see kaitseb. Käivitus (katsekausta koopias, liivakasti andmebaasiga):
  RULE_EXTRACTOR_SQLITE_PATH=<liivakast> python -B -X utf8 test_bearer_expression.py
"""
import os
import sys

import spacy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from structured_semantics import enrich_deontic  # noqa: E402
from deterministic_rule_risk import assess_rule_risk  # noqa: E402

NLP = spacy.load("en_core_web_sm")


def annotation(text):
    doc = NLP(text)
    groups = []
    for sent in doc.sents:
        groups.append({"sentence": sent.text, "tokens": [{
            "text": t.text, "lemma": t.lemma_, "pos": t.pos_, "tag": t.tag_,
            "dep": t.dep_, "head": t.head.i - sent.start, "ent_type": t.ent_type_,
        } for t in sent]})
    return groups


def risk(source, rule, agent, action, modal="must", modal_type="obligation",
         method="deontic_modal", condition=""):
    groups = annotation(source)
    deontic = {
        "agent": {"text": agent, "annotation": []},
        "condition": {"text": condition, "annotation": []},
        "action": {"text": action, "annotation": []},
        "else_action": {"text": "", "annotation": []},
        "modal": {"text": modal, "annotation": []},
        "modal_type": modal_type, "rule_type": "normative", "condition_keyword": "",
    }
    return assess_rule_risk(source, rule, enrich_deontic(deontic, groups, source), groups, method)


def span(result):
    return result["comparison"]["fields"]["agent_span"]["status"]


def bex(result):
    return result["metrics"]["bearer_expression"]


INVENTED = {"system", "someone", "operator", "owner", "person", "epa"}


# 1) Väljendamata kandjaga passiivne kohustus säilib ilma väljamõeldud kandjata.
def test_1_unexpressed_passive_obligation_kept_without_invented_bearer():
    r = risk("Meetings must be announced in the Federal Register.",
             "Meetings must be announced in the Federal Register.",
             "Meetings", "be announced in the Federal Register")
    assert span(r) == "unexpressed_bearer", r["comparison"]["fields"]["agent_span"]
    b = bex(r)
    assert b["bearer_status"] == "unexpressed", b
    assert b["agent_field_role"] == "passive_patient", b
    assert b["action_performer"] is None, b
    assert not b["addressee_assignable"], b
    assert r["acceptance_status"] == "accepted", r["comparison"]["deterministic_acceptance"]
    assert not any(w in r["metrics"].get("bearer_expression", {}).get("reason", "").lower().split() for w in INVENTED)


# 2) Eitus, tingimus, tähtaeg ja loetelu säilivad sama normi juures; nende kadu ei aktsepteeru.
def test_2a_negation_deadline_kept():
    src = "Hazardous waste must not be stored on site for more than 90 days."
    r = risk(src, src, "Hazardous waste", "be stored on site for more than 90 days",
             modal="must not", modal_type="prohibition")
    assert span(r) == "unexpressed_bearer", r["comparison"]["fields"]["agent_span"]
    f = r["comparison"]["fields"]
    assert f["numbers"]["status"] in {"preserved", "not_applicable"}, f["numbers"]
    assert r["acceptance_status"] == "accepted", r["comparison"]["deterministic_acceptance"]


def test_2b_negation_drop_still_rejected():
    r = risk("Hazardous waste must not be stored on site for more than 90 days.",
             "Hazardous waste must be stored on site for more than 90 days.",
             "Hazardous waste", "be stored on site for more than 90 days")
    assert r["acceptance_status"] != "accepted", r["acceptance_status"]


def test_2c_condition_kept_and_condition_drop_not_accepted():
    src = "If the permit expires, the records must be kept for three years."
    ok = risk(src, "IF the permit expires THEN the records must be kept for three years.",
              "the records", "be kept for three years", condition="the permit expires",
              method="deontic_modal")
    bad = risk(src, "The records must be kept for three years.",
               "The records", "be kept for three years")
    assert bex(ok)["bearer_status"] == "unexpressed", bex(ok)
    assert bad["acceptance_status"] != "accepted", bad["acceptance_status"]


def test_2d_list_drop_not_accepted():
    r = risk("Logs, manifests and invoices must be kept for three years.",
             "Logs must be kept for three years.",
             "Logs", "be kept for three years")
    assert r["acceptance_status"] != "accepted", r["acceptance_status"]
    assert span(r) != "unexpressed_bearer", r["comparison"]["fields"]["agent_span"]


# 3) By-fraasi tegija säilib tegevusrollina (mitte kandjana).
def test_3_by_phrase_performer_kept_as_action_role():
    r = risk("Reports must be submitted by the operator.",
             "Reports must be submitted by the operator.",
             "Reports", "be submitted by the operator")
    b = bex(r)
    p = b["action_performer"]
    assert p and "operator" in p["text"], b
    assert p["predicate"]["lemma"] == "submit", p
    assert p["method"] == "spacy_dep_agent" and p["span_positions"], p
    assert p["promoted_to_bearer"] is False, p
    assert span(r) != "unexpressed_bearer", r["comparison"]["fields"]["agent_span"]


# 4) Sponsoriga esindamine ei muutu sponsori kohustuseks.
def test_4_sponsor_not_promoted():
    r = risk("Each applicant must be represented by a sponsor.",
             "Each applicant must be represented by a sponsor.",
             "Each applicant", "be represented by a sponsor")
    b = bex(r)
    assert b["action_performer"] and "sponsor" in b["action_performer"]["text"], b
    assert b["action_performer"]["promoted_to_bearer"] is False, b
    assert b["agent_field_role"] != "action_performer", b
    assert "sponsor" not in str(r["comparison"]["fields"].get("agent", {}).get("rule", "")).lower()


# 5) Vahendit või tähtaega väljendav by-fraas ei muutu kandjaks.
def test_5a_instrument_by_phrase_not_bearer():
    r = risk("These wastes must be treated by vitrification.",
             "These wastes must be treated by vitrification.",
             "These wastes", "be treated by vitrification")
    b = bex(r)
    assert b["bearer_status"] != "expressed", b
    if b["action_performer"]:
        assert b["action_performer"]["promoted_to_bearer"] is False, b


def test_5b_deadline_by_phrase_not_performer():
    r = risk("Reports must be submitted by Friday.",
             "Reports must be submitted by Friday.",
             "Reports", "be submitted by Friday")
    b = bex(r)
    assert b["bearer_status"] != "expressed", b
    assert not (b["action_performer"] and "friday" in b["action_performer"]["text"].lower()
                and b["action_performer"]["performer_type"] == "agentive"), b


# 6) Aktiivlauses väljendatud korrektne kandja ei kao.
def test_6_active_bearer_preserved():
    src = "The operator must submit the annual report to EPA."
    r = risk(src, src, "The operator", "submit the annual report to EPA")
    assert span(r) == "preserved", r["comparison"]["fields"]["agent_span"]
    assert bex(r)["bearer_status"] == "expressed", bex(r)
    assert bex(r)["agent_field_role"] == "bearer", bex(r)


# 7) Analüüsimata või segase kandjaga juhtum ei saa lihtsalt staatust 'unexpressed'.
def test_7a_animate_passive_subject_not_unexpressed():
    r = risk("Applicants must be notified of the decision.",
             "Applicants must be notified of the decision.",
             "Applicants", "be notified of the decision")
    assert span(r) != "unexpressed_bearer", r["comparison"]["fields"]["agent_span"]
    assert bex(r)["bearer_status"] != "unexpressed", bex(r)


def test_7b_partial_patient_span_not_unexpressed():
    r = risk("The average household septic system should be inspected every three years.",
             "Septic system should be inspected every three years.",
             "Septic system", "be inspected every three years", modal="should",
             modal_type="recommendation")
    assert span(r) != "unexpressed_bearer", r["comparison"]["fields"]["agent_span"]


# 8) Muu sisuline viga ei saa kandja staatuse muutmise tõttu 'accepted'.
def test_8a_restriction_drop_not_accepted():
    r = risk("In many states, a septic system must be inspected with the transfer of real estate.",
             "A septic system must be inspected.", "a septic system", "be inspected")
    assert r["acceptance_status"] != "accepted", r["acceptance_status"]


def test_8b_modal_change_not_accepted():
    r = risk("The septic system may be inspected at any time.",
             "The septic system must be inspected at any time.",
             "The septic system", "be inspected at any time")
    assert r["acceptance_status"] != "accepted", r["acceptance_status"]


def test_8c_guard_off_restores_review():
    os.environ["RULE_RISK_UNEXPRESSED_BEARER"] = "0"
    try:
        r = risk("Meetings must be announced in the Federal Register.",
                 "Meetings must be announced in the Federal Register.",
                 "Meetings", "be announced in the Federal Register")
        assert span(r) == "unresolved", r["comparison"]["fields"]["agent_span"]
        assert r["acceptance_status"] == "review", r["acceptance_status"]
    finally:
        os.environ.pop("RULE_RISK_UNEXPRESSED_BEARER", None)


def test_8e_reported_clause_not_unexpressed():
    # Kaudkõne: 'the provision states that the material must be recycled' --
    # norm ja kandja sõltuvad raamlausest; ei saa unexpressed_bearer olekut.
    src = "The provision states that the material must be recycled within one year."
    r = risk(src, "The material must be recycled within one year.", "The material",
             "be recycled within one year")
    assert span(r) != "unexpressed_bearer", r["comparison"]["fields"]["agent_span"]
    assert r["acceptance_status"] != "accepted", r["acceptance_status"]


def test_8f_colon_list_not_unexpressed():
    # Kooloniga loend: mitu kohustust võib olla ühte reeglisse liimitud.
    src = "All tanks must: be registered with the authority, meet leak detection requirements."
    r = risk(src, "All tanks must be registered with the authority, meet leak detection requirements.",
             "All tanks", "be registered with the authority, meet leak detection requirements")
    assert span(r) != "unexpressed_bearer", r["comparison"]["fields"]["agent_span"]


def test_8d_scope_check_off_keeps_review():
    # Uue oleku ohutus eeldab ulatuse kontrolli: kui RULE_CLAUSE_PREPOSED_SCOPE=0,
    # jääb 'In many states' kadu vana review'ga (ei muutu accepted'iks).
    os.environ["RULE_CLAUSE_PREPOSED_SCOPE"] = "0"
    try:
        r = risk("In many states, a septic system must be inspected with the transfer of real estate.",
                 "A septic system must be inspected with the transfer of real estate.",
                 "a septic system", "be inspected with the transfer of real estate")
    finally:
        os.environ.pop("RULE_CLAUSE_PREPOSED_SCOPE", None)
    assert r["acceptance_status"] == "review", r["acceptance_status"]
    assert span(r) == "unresolved", r["comparison"]["fields"]["agent_span"]


TESTS = [v for k, v in sorted(globals().items()) if k.startswith("test_")]


def main():
    failures = 0
    for test in TESTS:
        try:
            test()
        except AssertionError as exc:
            failures += 1
            print(f"[FAIL] {test.__name__}: {str(exc)[:500]}")
        except Exception as exc:  # noqa: BLE001
            failures += 1
            print(f"[ERROR] {test.__name__}: {type(exc).__name__}: {str(exc)[:500]}")
        else:
            print(f"[OK] {test.__name__}")
    if failures:
        raise SystemExit(f"{failures} test(i) ebaonnestus")


if __name__ == "__main__":
    main()
