"""Regressioonitestid: väljendamata adressaadiga passiivlaused (fixIB-analüüs).

PROMPT_KIMI_valjendamata_adressaat.md §3 nõutud juhtumid. Eristab nelja
olukorda projekti D0-D4 lepingu järgi:
  1) lähtekstis väljendamata adressaat (ettei ole tõendatud viga);
  2) väljendatud adressaadi kaotus (viga);
  3) patsiendi paigutamine agent-väljale (review, kui roll ebaselge; viga,
     kui by-fraasi tegija ignoreeriti);
  4) tegelik tähendusmuutus (eitus, modaalsus, kitsendus) -- viga.

Lisaks fixPB1 (kimi-fixPB1) üldistuse kontroll allow/permit konstruktsiooniga.

Käivitus: .venv/Scripts/python.exe -X utf8 test_implicit_bearer.py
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


def clause_bearer(text, cue=None):
    groups = annotation(text)
    analysis = analyze_normative_clause(groups, text, "deontic_modal")
    candidates = analysis.get("clause_candidates") or []
    if cue is not None:
        candidates = [c for c in candidates
                      if (c.get("anchor") or {}).get("cue") == cue]
    return analysis, candidates


def test_unexpressed_addressee_passive_is_review_not_fail():
    # 1) 'A septic system must be inspected' -- adressaati ei väljendata,
    # patsient säilib; see EI tohi olla tõendatud viga (rejected).
    # fixSR1 (PROMPT_KIMI_kehtivusulatuse_piirangud.md §4): test kasutab
    # MOLEMAL pool sama lihtlauset -- vana variant kaotas 'In many
    # states'-piirangu ja segas adressaadi eristamise ulatuse kaotusega
    # (ulatusel on nüüd eraldi testid test_scope_restrictions.py-s).
    # claude-bearer-20261130: väljendamata kandja üksi ei põhjusta enam
    # review'd -- agent_span = unexpressed_bearer, norm on ustavalt esitatud,
    # kandja on märgitud väljendamata (passive_bearer_status, bearer_expression).
    result = risk(
        "A septic system must be inspected with the transfer of real "
        "estate.",
        "A septic system must be inspected with the transfer of real "
        "estate.",
        "a septic system", "be inspected with the transfer of real estate",
    )
    assert result["acceptance_status"] == "accepted", result
    assert result["metrics"]["passive_bearer_status"] == \
        "unexpressed_bearer", result["metrics"]
    assert result["metrics"]["bearer_expression"]["bearer_status"] == \
        "unexpressed", result["metrics"]["bearer_expression"]
    assert result["comparison"]["fields"]["agent_span"]["status"] == \
        "unexpressed_bearer", result["comparison"]["fields"]["agent_span"]
    d2_evidence = result["comparison"]["deterministic_acceptance"][
        "criteria"]["D2_component_roles"]["evidence"]
    assert not any(item.startswith("normative_scope")
                   for item in d2_evidence), d2_evidence


def test_fabricated_owner_is_not_accepted():
    # 2) 'The owner must inspect...' -- 'owner' on lisatud ilma allikatoeta;
    # ei aktsepteerita.
    result = risk(
        "In many states, a septic system must be inspected with the "
        "transfer of real estate.",
        "The owner must inspect the septic system with the transfer of "
        "real estate.",
        "The owner", "inspect the septic system with the transfer of "
        "real estate",
    )
    assert result["acceptance_status"] != "accepted", result


def test_by_phrase_operator_is_addressee():
    # 3) '...must be inspected by the operator' -- operator on adressaat
    # (passive_agent), system jääb patsiendiks.  Kandja-tuvastus on
    # lepingu kohane ja SAILIB.
    # fixSR1 §5 dokumenteeritud piirang: loppstaatus on rejected (D2
    # argument_roles:changed), sest andmemudel ei suuda by-fraasi passiivi
    # kadudeta esitada -- patsient ('the septic system') jääb KOIGIST
    # komponentidest valja (agent='the operator', action sisaldab
    # by-fraasi).  Alternatiiv (patsient agent-väljal) rikuks projekti
    # teadlikku kontrakti (agent_subject_mismatch).  Kontrolli EI ole
    # lodvendatud; rejected on siin oodatud ja oige loppotsus.
    result = risk(
        "The septic system must be inspected by the operator.",
        "The septic system must be inspected by the operator.",
        "the operator", "be inspected by the operator",
    )
    bearer = result["source_signature"]["norm_bearer"]
    assert bearer["status"] == "accepted", bearer
    candidate = bearer["candidates"][0]
    assert candidate["syntactic_role"] == "passive_agent", candidate
    assert "operator" in candidate["text"], candidate
    assert result["metrics"]["passive_bearer_status"] == \
        "expressed_passive_agent", result["metrics"]
    assert result["acceptance_status"] == "rejected", result


def test_dropping_expressed_by_phrase_is_not_accepted():
    # 4) Väljendatud adressaadi ('by the operator') kaotus väljundis EI ole
    # võrdne algselt puuduva adressaadiga -- ei aktsepteerita.
    result = risk(
        "The septic system must be inspected by the operator.",
        "The septic system must be inspected.",
        "The septic system", "be inspected",
    )
    assert result["acceptance_status"] != "accepted", result


def test_patient_stored_as_agent_review_despite_identical_text():
    # 3') Lähte ja reegel on tekstiliselt samad, kuid agent-väljal on
    # patsient. claude-bearer-20261130: struktuur on nüüd sõltumatult
    # tõendatud (ainus kandjakandidaat on mitte-agentiivne passiivne
    # patsient ja agent-span langeb sellega täpselt kokku), seega olek
    # unexpressed_bearer; agent_field_role ütleb, et väljal on patsient.
    result = risk(
        "A septic system must be inspected.",
        "A septic system must be inspected.",
        "a septic system", "be inspected",
    )
    assert result["acceptance_status"] == "accepted", result
    field = result["comparison"]["fields"]["agent_span"]
    assert field["status"] == "unexpressed_bearer", field
    assert result["metrics"]["bearer_expression"]["agent_field_role"] == \
        "passive_patient", result["metrics"]["bearer_expression"]


def test_restriction_drop_not_accepted():
    # 4) Piirava täiendi ('with the transfer of real estate') kaotus ei
    # aktsepteeru.
    result = risk(
        "In many states, a septic system must be inspected with the "
        "transfer of real estate.",
        "A septic system must be inspected.",
        "a septic system", "be inspected",
    )
    assert result["acceptance_status"] != "accepted", result


def test_negation_drop_passive_not_accepted():
    # 4) 'must not be discharged' -> 'must be discharged': eituse kadu ei
    # aktsepteeru.
    result = risk(
        "Contaminated water must not be discharged into the sewer.",
        "Contaminated water must be discharged into the sewer.",
        "Contaminated water", "be discharged into the sewer",
    )
    assert result["acceptance_status"] != "accepted", result


def test_modal_strength_passive_not_accepted():
    # 4) 'may be inspected' -> 'must be inspected': modaalse jõu muutus ei
    # aktsepteeru.
    result = risk(
        "The septic system may be inspected at any time.",
        "The septic system must be inspected at any time.",
        "The septic system", "be inspected at any time",
    )
    assert result["acceptance_status"] != "accepted", result


def test_other_clause_subject_not_borrowed():
    # Mitme klausliga lause: teise klausli subjekti ('the inspector') ei
    # laenata puuduvaks adressaadiks.
    _, candidates = clause_bearer(
        "The inspector arrived early; the septic system must be inspected.")
    assert candidates, "klauslikandidaate ei leitud"
    for candidate in candidates:
        bearer = candidate.get("norm_bearer_candidate") or {}
        assert "inspector" not in str(bearer.get("text") or ""), bearer


def test_fixpb1_allow_construction_bearer_accepted():
    # fixPB1 üldistus: passiivne 'are allowed to' -- adressaat on
    # nsubjpass-subjekt (roll inherited_object), mitte patsient.
    _, candidates = clause_bearer(
        "Small businesses are allowed to deduct the expenses.", cue="allow")
    assert candidates, "allow-ankrut ei leitud"
    bearer = candidates[0].get("norm_bearer_candidate") or {}
    assert bearer.get("syntactic_role") == "inherited_object", bearer
    assert bearer.get("decision") == "accepted", bearer
    assert "business" in str(bearer.get("text") or ""), bearer


def test_fixpb1_permit_construction_bearer_accepted():
    # fixPB1 üldistus: passiivne 'are permitted to' -- sama mehhanism.
    _, candidates = clause_bearer(
        "Facilities are permitted to operate under the general permit.",
        cue="permit")
    assert candidates, "permit-ankrut ei leitud"
    bearer = candidates[0].get("norm_bearer_candidate") or {}
    assert bearer.get("syntactic_role") == "inherited_object", bearer
    assert bearer.get("decision") == "accepted", bearer
    assert "facilit" in str(bearer.get("text") or "").lower(), bearer


def test_fixpb1_allow_passive_xcomp_stays_patient():
    # Vastunäide: 'are allowed to BE CHARGED' -- subjekt on tegevuse
    # patsient, mitte adressaat; roll jääb patient-iks.
    _, candidates = clause_bearer(
        "The fees are allowed to be charged by the operator.", cue="allow")
    assert candidates, "allow-ankrut ei leitud"
    bearer = candidates[0].get("norm_bearer_candidate") or {}
    assert bearer.get("syntactic_role") != "inherited_object", bearer


def test_fixpb1_e2e_permitted_facilities_accepted():
    # fixPB1 üldistus täisahelas: 'are permitted to operate' -> 'may
    # operate' säilitab adressaadi.
    result = risk(
        "Facilities are permitted to operate under the general permit.",
        "Facilities may operate under the general permit.",
        "Facilities", "operate under the general permit",
        modal="may", modal_type="permission",
    )
    assert result["acceptance_status"] == "accepted", result


TESTS = [
    test_unexpressed_addressee_passive_is_review_not_fail,
    test_fabricated_owner_is_not_accepted,
    test_by_phrase_operator_is_addressee,
    test_dropping_expressed_by_phrase_is_not_accepted,
    test_patient_stored_as_agent_review_despite_identical_text,
    test_restriction_drop_not_accepted,
    test_negation_drop_passive_not_accepted,
    test_modal_strength_passive_not_accepted,
    test_other_clause_subject_not_borrowed,
    test_fixpb1_allow_construction_bearer_accepted,
    test_fixpb1_permit_construction_bearer_accepted,
    test_fixpb1_allow_passive_xcomp_stays_patient,
    test_fixpb1_e2e_permitted_facilities_accepted,
]


def main():
    failures = 0
    for test in TESTS:
        try:
            test()
        except AssertionError as exc:
            failures += 1
            print(f"[FAIL] {test.__name__}: {str(exc)[:400]}")
        else:
            print(f"[OK] {test.__name__}")
    if failures:
        raise SystemExit(f"{failures} test(i) ebaonnestus")


if __name__ == "__main__":
    main()
