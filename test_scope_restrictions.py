"""Regressioonitestid: normi kehtivusulatust piiravad cue-eelsed fraasid (fixSR1).

PROMPT_KIMI_kehtivusulatuse_piirangud.md §4 nõutud juhtumid.  Lähteprobleem:
ID 12972 -- 'In many states' kadus nii reeglitekstist kui struktuuriväljadest
ja ulatuse kontroll (D2 normative_scope) ei reageerinud, sest
``_expected_action_positions`` jätab cue-eelse materjali action-spanidest
välja ja ``_build_normative_scope`` liigitas selle ``excluded_context``-iks.

fixSR1 (valvur RULE_CLAUSE_PREPOSED_SCOPE=0 ennistab):
  * normative_clause_analysis._preposed_scope paljastab cue-eelsed fraasid
    klassifikatsiooniga protected / review / excluded;
  * deterministic_rule_risk._build_normative_scope nõuab kaitstud fraasi
    esinemist komponentide vastenduses voi reeglitekstis (verbatim-leping);
    kaitstud kadumine -> normative_scope:changed koos
    alignment_independent-margendiga (ei alane review-ks komponentide
    ebaselguse tottu); review-taseme kadumine -> normative_scope:review;
  * diskursus-/oigusliku aluse/anafoorsed fraasid on endiselt valistatud.

Käivitus: .venv/Scripts/python.exe -X utf8 test_scope_restrictions.py
"""

import os
import sys

import spacy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from structured_semantics import enrich_deontic  # noqa: E402
from deterministic_rule_risk import assess_rule_risk  # noqa: E402

NLP = spacy.load("en_core_web_sm")

SOURCE_12972 = ("In many states, a septic system must be inspected with the "
                "transfer of real estate.")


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


def d2(result):
    return result["comparison"]["deterministic_acceptance"]["criteria"][
        "D2_component_roles"]


def scope_field(result):
    return result["comparison"]["fields"]["normative_scope"]


def relation_notes(result):
    """Ulatuse valja seoseverdiktide konkreetsed pohjused (fixSR3)."""
    return [
        note
        for change in scope_field(result).get("relation_changes") or []
        for note in change.get("notes") or []
    ]


def test_12972_scope_drop_registers_scope_review():
    # ID 12972: 'In many states' on kvantifitseeritud leviku kirjeldus
    # (ei nimeta konkreetseid osariike) -- ebaselge seos, seega review.
    # Uus: kadumine PEAB kajastuma ulatuse kontrollis (varem: D3 pass ja
    # normative_scope vaikis).
    result = risk(
        SOURCE_12972,
        "A septic system must be inspected with the transfer of real "
        "estate.",
        "a septic system", "be inspected with the transfer of real estate",
    )
    assert result["acceptance_status"] == "review", result
    assert "normative_scope:review" in d2(result)["evidence"], d2(result)
    # claude-bearer-20261130: adressaat on eraldi tunnistatav kui
    # väljendamata kandja (mitte enam review); ulatuse review jääb.
    assert result["comparison"]["fields"]["agent_span"]["status"] == \
        "unexpressed_bearer", result["comparison"]["fields"]["agent_span"]
    assert "passive_bearer_unexpressed" in result["flags"], result["flags"]


def test_12972_scope_preserved_no_scope_review():
    # ID 12972 variant, kus piirang on reeglis ALLES: ulatuse kontroll
    # ei tohi reageerida. claude-bearer-20261130: väljendamata adressaat
    # ei põhjusta enam review'd (agent_span = unexpressed_bearer).
    result = risk(
        SOURCE_12972, SOURCE_12972,
        "a septic system", "be inspected with the transfer of real estate",
    )
    assert result["acceptance_status"] == "accepted", result
    assert not any(item.startswith("normative_scope")
                   for item in d2(result)["evidence"]), d2(result)
    assert result["comparison"]["fields"]["agent_span"]["status"] == \
        "unexpressed_bearer", result["comparison"]["fields"]["agent_span"]


def test_quantified_spread_change_many_to_all_is_rejected():
    # fixSR2 täpsustus (varem review): 'in many states' -> 'in all states'
    # on toeendatud kvantori ULDISTAMINE (plural_quantity -> universal),
    # mitte pelgalt ebaselge muutus -- fail.  Passiivse adressaadi review
    # (agent_span:unresolved) ei tohi seda peita: alignment_independent-
    # margendiga ulatusrikkumine kaalub review ule.
    result = risk(
        SOURCE_12972,
        "In all states, a septic system must be inspected with the "
        "transfer of real estate.",
        "a septic system", "be inspected with the transfer of real estate",
    )
    assert result["acceptance_status"] == "rejected", result
    assert "normative_scope:changed" in d2(result)["evidence"], d2(result)
    assert scope_field(result).get("alignment_independent") is True, \
        scope_field(result)


def test_jurisdiction_drop_with_unexpressed_addressee_is_rejected():
    # Prompti §4 tuumjuhtum: adressaadi review KOOS toeendatud ulatuse
    # failiga -- loppotsus peab olema rejected.  'In California' on
    # nimetatud jurisdiktsioon (GPE-ent), seega kaitstud kategooria;
    # alignment_independent-margend ei lase komponentide ebaselgusel
    # (agent_span:unresolved) rikkumist review-le alandada.
    result = risk(
        "In California, a septic system must be inspected with the "
        "transfer of real estate.",
        "A septic system must be inspected with the transfer of real "
        "estate.",
        "a septic system", "be inspected with the transfer of real estate",
    )
    assert result["acceptance_status"] == "rejected", result
    assert "normative_scope:changed" in d2(result)["evidence"], d2(result)
    # claude-bearer-20261130: adressaat = unexpressed_bearer (varem
    # agent_span:unresolved); ulatuse fail jääb ja otsustab.
    assert result["comparison"]["fields"]["agent_span"]["status"] == \
        "unexpressed_bearer", result["comparison"]["fields"]["agent_span"]
    assert scope_field(result).get("alignment_independent") is True, \
        scope_field(result)


def test_jurisdiction_preserved_in_rule_text_not_scope_failure():
    # Jurisdiktsioon on reeglitekstis alles (verbatim-leping: renderdatud
    # esinemine loeb sailitamiseks) -- ulatuse viga ei tohi tekkida.
    source = ("In California, a septic system must be inspected with the "
              "transfer of real estate.")
    result = risk(
        source, source,
        "a septic system", "be inspected with the transfer of real estate",
    )
    assert scope_field(result)["status"] == "preserved", scope_field(result)
    assert not any(item.startswith("normative_scope")
                   for item in d2(result)["evidence"]), d2(result)


def test_application_domain_drop_is_rejected():
    # Rakendusala piirang objektide alamhulgale: 'For facilities handling
    # hazardous waste' -- toeendatud ulatuspiirang, kadumine on viga.
    result = risk(
        "For facilities handling hazardous waste, the owner must submit a "
        "manifest.",
        "The owner must submit a manifest.",
        "the owner", "submit a manifest",
    )
    assert result["acceptance_status"] == "rejected", result
    assert "normative_scope:changed" in d2(result)["evidence"], d2(result)


def test_exception_drop_is_rejected():
    # Erand: 'Except in emergencies' -- kaitstud kategooria.
    result = risk(
        "Except in emergencies, the valve must remain closed.",
        "The valve must remain closed.",
        "the valve", "remain closed",
    )
    assert result["acceptance_status"] == "rejected", result
    assert "normative_scope:changed" in d2(result)["evidence"], d2(result)


def test_temporal_applicability_drop_is_rejected():
    # Ajaline kohaldumine: 'After 1 January 2025' (DATE-ent) -- kaitstud.
    result = risk(
        "After 1 January 2025, domestic exporters must submit export "
        "manifests.",
        "Domestic exporters must submit export manifests.",
        "domestic exporters", "submit export manifests",
    )
    assert result["acceptance_status"] == "rejected", result
    assert "normative_scope:changed" in d2(result)["evidence"], d2(result)


def test_restriction_preserved_at_other_rule_position():
    # Sama piirang reegli LOPUS: ulatuse kontroll ei tohi umberpaigutust
    # karistada (sisu on sailitatud).  Loppstaatus 'rejected' tuleb
    # OLEMASolevast D3 temporal_relations kontrollist (struktuurivaljad
    # ajalist fraasi ei kanna) -- see on projekti teadlik leping, mida
    # kaesolev parandus ei muuda.
    result = risk(
        "After 1 January 2025, domestic exporters must submit export "
        "manifests.",
        "Domestic exporters must submit export manifests after 1 January "
        "2025.",
        "domestic exporters", "submit export manifests",
    )
    assert scope_field(result)["status"] == "preserved", scope_field(result)
    assert not any(item.startswith("normative_scope")
                   for item in d2(result)["evidence"]), d2(result)


def test_scope_in_structure_but_missing_in_rendered_text():
    # Susteemi leping: kui piirang on sailitatud struktuuriväljas (siin
    # condition), loeb ulatuse kontroll selle sailitatuks (scope_restriction
    # pseudokomponenti EI teki); aga renderdatud tekstist puudumise
    # peab kinni component_rendering -- molemat esitust kontrollitakse
    # eraldi.
    result = risk(
        "In California, domestic exporters must submit export manifests.",
        "Domestic exporters must submit export manifests.",
        "domestic exporters", "submit export manifests",
        condition="in California",
    )
    assert result["acceptance_status"] == "rejected", result
    assert "component_rendering:changed" in d2(result)["evidence"], \
        d2(result)
    components = (
        result["source_signature"]["normative_scope"] or {})
    assert "scope_restriction" not in str(
        components.get("components") or {}), components


def test_multi_clause_restriction_not_transferred():
    # Mitme klausliga lause: 'in California' kuulub teise klauslisse
    # ('notify'), valitud klauslile ('report') seda EI omistata --
    # ulatuse kontroll ei tohi esimese klausli reeglit karistada.
    result = risk(
        "Operators must report spills, and in California they must also "
        "notify the county.",
        "Operators must report spills.",
        "Operators", "report spills",
    )
    assert result["acceptance_status"] == "accepted", result
    assert scope_field(result)["status"] == "preserved", scope_field(result)


def test_discourse_frame_not_required():
    # Vastunaide: sissejuhatava diskursusemarkeri ('For example') jalga
    # jaatmine EI ole ulatuse viga -- mehaanilist kopeerimist ei nouta.
    result = risk(
        "For example, the operator must keep records.",
        "The operator must keep records.",
        "the operator", "keep records",
    )
    assert result["acceptance_status"] == "accepted", result
    assert scope_field(result)["status"] == "preserved", scope_field(result)


def test_purpose_phrase_drop_is_review_not_fail():
    # Eesmargafraas ('To become recognized as ...') ei piira kehtivus-
    # ulatust, kuid selle kadumine on tuvastatud sisukadu -- review-tase,
    # mitte automaatne fail ega vaikne pass.
    result = risk(
        "To become recognized as an EPA TSCA Title VI AB, you must apply "
        "to EPA using the EPA Central Data Exchange (CDX).",
        "You must apply to EPA using the EPA Central Data Exchange (CDX).",
        "you", "apply to EPA using the EPA Central Data Exchange (CDX)",
    )
    assert result["acceptance_status"] == "review", result
    assert "normative_scope:review" in d2(result)["evidence"], d2(result)


def test_guard_restores_previous_behavior():
    # Valvur RULE_CLAUSE_PREPOSED_SCOPE=0 ennistab eelmise kaitumise:
    # cue-eelset materjali ei paljastata ja ulatuse kontroll vaikib.
    os.environ["RULE_CLAUSE_PREPOSED_SCOPE"] = "0"
    try:
        result = risk(
            SOURCE_12972,
            "A septic system must be inspected with the transfer of real "
            "estate.",
            "a septic system",
            "be inspected with the transfer of real estate",
        )
    finally:
        os.environ.pop("RULE_CLAUSE_PREPOSED_SCOPE", None)
    assert result["acceptance_status"] == "review", result
    assert not any(item.startswith("normative_scope")
                   for item in d2(result)["evidence"]), d2(result)
    assert "agent_span:unresolved" in d2(result)["evidence"], d2(result)


# ---------------------------------------------------------------------------
# fixSR2: seose, kvantori ja eituse sailimine (PROMPT_KIMI_piirangute_
# semantika.md).  Codexi neli vastunaidet + positiivsed kontrollpaarid.
# ---------------------------------------------------------------------------

def test_exception_inverted_to_condition_is_rejected():
    # Codexi vastunaide 1: erand ('Except in emergencies') muudetud
    # tingimuseks ('In emergencies') -- polaarsuse poordumine.
    result = risk(
        "Except in emergencies, the operator must keep records.",
        "In emergencies, the operator must keep records.",
        "the operator", "keep records",
    )
    assert result["acceptance_status"] == "rejected", result
    assert "normative_scope:changed" in d2(result)["evidence"], d2(result)


def test_exception_preserved_is_accepted():
    # Positiivne kontroll: erand sailib sonastuselt samana.
    result = risk(
        "Except in emergencies, the operator must keep records.",
        "Except in emergencies, the operator must keep records.",
        "the operator", "keep records",
    )
    assert result["acceptance_status"] == "accepted", result
    assert scope_field(result)["status"] == "preserved", scope_field(result)


def test_jurisdiction_in_to_outside_is_rejected():
    # Codexi vastunaide 2: 'In California' -> 'Outside California' --
    # kohanimi sailib, kuid seos poordub; sisusona katvus ei toenda
    # sailimist.
    result = risk(
        "In California, the operator must keep records.",
        "Outside California, the operator must keep records.",
        "the operator", "keep records",
    )
    assert result["acceptance_status"] == "rejected", result
    assert "normative_scope:changed" in d2(result)["evidence"], d2(result)
    assert scope_field(result).get("alignment_independent") is True, \
        scope_field(result)


def test_jurisdiction_preserved_active_is_accepted():
    # Positiivne kontroll: jurisdiktsioon sailib muutmata kujul.
    result = risk(
        "In California, the operator must keep records.",
        "In California, the operator must keep records.",
        "the operator", "keep records",
    )
    assert result["acceptance_status"] == "accepted", result
    assert scope_field(result)["status"] == "preserved", scope_field(result)


def test_under_these_conditions_drop_is_rejected():
    # Codexi vastunaide 3: 'Under these conditions' on kohaldumis-
    # tingimus (anafoorne), MITTE oiguslik alus -- kadumine on
    # toeendatav ulatuse uldistamine, fail.
    result = risk(
        "Under these conditions, the operator must keep records.",
        "The operator must keep records.",
        "the operator", "keep records",
    )
    assert result["acceptance_status"] == "rejected", result
    assert "normative_scope:changed" in d2(result)["evidence"], d2(result)


def test_under_these_conditions_preserved_is_accepted():
    # Positiivne kontroll: kohaldumistingimus sailib.
    result = risk(
        "Under these conditions, the operator must keep records.",
        "Under these conditions, the operator must keep records.",
        "the operator", "keep records",
    )
    assert result["acceptance_status"] == "accepted", result
    assert scope_field(result)["status"] == "preserved", scope_field(result)


def test_legal_basis_reference_drop_is_not_scope_failure():
    # Eristus: 'Under the Act' on oigusliku aluse viide (nimetatud
    # oigusinstrument), mitte kohaldumistingimus -- valistatud, nagu
    # varem.
    result = risk(
        "Under the Act, the operator must keep records.",
        "The operator must keep records.",
        "the operator", "keep records",
    )
    assert result["acceptance_status"] == "accepted", result
    assert not any(item.startswith("normative_scope")
                   for item in d2(result)["evidence"]), d2(result)


def test_quantifier_some_to_all_is_rejected():
    # Codexi vastunaide 4: 'In some cases' -> 'In all cases' --
    # sisusona 'cases' sailib, kuid kvantori uldistamine on fail.
    result = risk(
        "In some cases, the operator must keep records.",
        "In all cases, the operator must keep records.",
        "the operator", "keep records",
    )
    assert result["acceptance_status"] == "rejected", result
    assert "normative_scope:changed" in d2(result)["evidence"], d2(result)
    assert scope_field(result).get("alignment_independent") is True, \
        scope_field(result)


def test_quantifier_preserved_is_accepted():
    # Positiivne kontroll: kvantor sailib muutmata.
    result = risk(
        "In some cases, the operator must keep records.",
        "In some cases, the operator must keep records.",
        "the operator", "keep records",
    )
    assert result["acceptance_status"] == "accepted", result
    assert scope_field(result)["status"] == "preserved", scope_field(result)


def test_quantifier_drop_is_rejected():
    # Kvantori kadu ('in some cases' -> 'in cases') on samuti
    # uldistamine.
    result = risk(
        "In some cases, the operator must keep records.",
        "In cases, the operator must keep records.",
        "the operator", "keep records",
    )
    assert result["acceptance_status"] == "rejected", result
    assert "normative_scope:changed" in d2(result)["evidence"], d2(result)


def test_quantifier_many_to_all_active_addressee_is_rejected():
    # Prompti taustakontroll: SELGE adressaadiga AKTIIVNE naitesis ei
    # ole adressaadi review'd, mis varemaski varjatas -- noutav on just
    # kvantori/ulatuse muutuse tuvastus.
    result = risk(
        "In many states, operators must report spills.",
        "In all states, operators must report spills.",
        "operators", "report spills",
    )
    assert result["acceptance_status"] == "rejected", result
    assert "normative_scope:changed" in d2(result)["evidence"], d2(result)
    assert not any(item.startswith("agent_span")
                   for item in d2(result)["evidence"]), d2(result)


def test_quantifier_many_to_some_is_review():
    # fixSR4 (korrastab fixSR3 karmistuse): 'many' -> 'some' on
    # leksikaalne kvantorivahetus, mille semantilist suhet olemasolev
    # esitus (klassitabel + aknasignatuur) ei suuda rangelt kindlaks
    # teha -- klassitabel ei toeenda uldist implikatsiooni.  Review
    # konkreetse pohjusega, MITTE vaikne pass ega pohendamata fail.
    # (fail jaab universaalse kvantori lisandumisele/eemaldumisele ja
    # kvantori taielikule kaole -- konservatiivne valideerimispoliitika.)
    result = risk(
        "In many states, operators must report spills.",
        "In some states, operators must report spills.",
        "operators", "report spills",
    )
    assert result["acceptance_status"] == "review", result
    assert "normative_scope:review" in d2(result)["evidence"], d2(result)
    assert any(note.startswith("quantifier_changed:many->some")
               for note in relation_notes(result)), relation_notes(result)


def test_temporal_before_to_after_is_rejected():
    # Ajalise suuna umberpoormine: 'Before 1 July 2025' -> 'After ...'.
    result = risk(
        "Before 1 July 2025, the operator must submit the plan.",
        "After 1 July 2025, the operator must submit the plan.",
        "the operator", "submit the plan",
    )
    assert result["acceptance_status"] == "rejected", result
    assert "normative_scope:changed" in d2(result)["evidence"], d2(result)


def test_temporal_before_preserved_is_accepted():
    # Positiivne kontroll: ajaline piirang sailib muutmata.
    result = risk(
        "Before 1 July 2025, the operator must submit the plan.",
        "Before 1 July 2025, the operator must submit the plan.",
        "the operator", "submit the plan",
    )
    assert result["acceptance_status"] == "accepted", result
    assert scope_field(result)["status"] == "preserved", scope_field(result)


def test_restriction_reordered_to_rule_end_is_accepted():
    # Tahendust sailitav umberjarjestus: piirang reegli LOPUS uhilduva
    # seosega -- ei karistata.
    result = risk(
        "In California, the operator must keep records.",
        "The operator must keep records in California.",
        "the operator", "keep records",
    )
    assert result["acceptance_status"] == "accepted", result
    assert scope_field(result)["status"] == "preserved", scope_field(result)


def test_placename_in_other_role_is_rejected():
    # Sama kohanimi TEISES rollis ('The California operator') ei toenda
    # algse piirangu sailimist -- seos kadunud, fail.
    result = risk(
        "In California, the operator must keep records.",
        "The California operator must keep records.",
        "the operator", "keep records",
    )
    assert result["acceptance_status"] == "rejected", result
    assert "normative_scope:changed" in d2(result)["evidence"], d2(result)


def test_multi_clause_restriction_reattached_is_rejected():
    # Mitme klausli ulekanne: 'in Texas' kuulub lahtes teise klauslisse;
    # reegel kinnitab selle esimese klausli kulge ja esimese klausli
    # 'In California' kaob -- molemad on rikkumised.
    result = risk(
        "In California, operators must report spills; in Texas, they "
        "must notify the county.",
        "Operators must report spills in Texas.",
        "operators", "report spills in Texas",
    )
    assert result["acceptance_status"] == "rejected", result
    assert "normative_scope:changed" in d2(result)["evidence"], d2(result)


def test_structure_preserved_rendering_changes_relation_is_rejected():
    # Piirang sailib struktuuris (condition='in California'), kuid
    # renderdatud tekst muudab seose ('Outside California') -- vastuolu
    # ei tohi labi minna: component_rendering langeb.
    result = risk(
        "In California, the operator must keep records.",
        "Outside California, the operator must keep records.",
        "the operator", "keep records",
        condition="in California",
    )
    assert result["acceptance_status"] == "rejected", result
    assert "component_rendering:changed" in d2(result)["evidence"], \
        d2(result)


# ---------------------------------------------------------------------------
# fixSR3: kvantori/markeri KLASS ei tõenda samavaarsust
# (PROMPT_KIMI_kvantorite_samavaarsus.md).  Codexi vastunaide:
# 'In many states' -> 'In most states' sai accepted/preserved pelgalt
# klassikuuluvuse (plural_quantity) toel.  Samavaarne on vaid sama lemma
# voi kureeritud parafraasipaar; toeendatud kvantitatiivne/ajaline muutus
# on fail molemas suunas; muu erinevus on review.
# ---------------------------------------------------------------------------

def test_quantifier_many_to_most_is_review():
    # Codexi vastunaide (fixSR3) -- fixSR4 korrastus: 'paljudes
    # osariikides' vs 'enamikus osariikides'.  'most' on osakaalu- ja
    # 'many' kontekstist soltuv hulgalisuse kvantor; klassitabel ei
    # toeenda nende uldist implikatsioonisuhet ega konkreetse lause
    # tahendusmuutuse suunda.  EI SAA accepted/preserved (klassi
    # uhinemine ei ole toend), kuid ka fail oleks pohendamata --
    # review konkreetse pohjusega.  Selge adressaadiga aktiivne naide:
    # adressaadi review ei tohi kvantorimuutuse tuvastust varjata.
    result = risk(
        "In many states, operators must report spills.",
        "In most states, operators must report spills.",
        "operators", "report spills",
    )
    assert result["acceptance_status"] == "review", result
    assert "normative_scope:review" in d2(result)["evidence"], d2(result)
    assert any(note.startswith("quantifier_changed:many->most")
               for note in relation_notes(result)), relation_notes(result)
    assert not any(item.startswith("agent_span")
                   for item in d2(result)["evidence"]), d2(result)


def test_quantifier_most_to_many_is_review():
    # Vastupidine suund: teadmata implikatsioonisuhe ei toeenda
    # automaatselt rikkumist -- samuti review, mitte fail.
    result = risk(
        "In most states, operators must report spills.",
        "In many states, operators must report spills.",
        "operators", "report spills",
    )
    assert result["acceptance_status"] == "review", result
    assert "normative_scope:review" in d2(result)["evidence"], d2(result)
    assert any(note.startswith("quantifier_changed:most->many")
               for note in relation_notes(result)), relation_notes(result)


def test_quantifier_some_to_several_is_review():
    # Sama tugevustaseme (eksistentsiaalne) erinev lemma: 'some' vs
    # 'several' -- kumbki ei jareldu teisest rangelt; samavaarsust kinnitada
    # ei saa -- review, MITTE vaikne accepted ega automaatne fail.
    result = risk(
        "In some cases, operators must report spills.",
        "In several cases, operators must report spills.",
        "operators", "report spills",
    )
    assert result["acceptance_status"] == "review", result
    assert "normative_scope:review" in d2(result)["evidence"], d2(result)
    assert any(note.startswith("quantifier_changed:some->several")
               for note in relation_notes(result)), relation_notes(result)


def test_quantifier_many_to_numerous_is_review():
    # Sama taseme (plural_quantity) erinev lemma: 'many' vs 'numerous' --
    # lahedased, kuid rangelt toeendatavalt mitte samavaarsed -- review.
    result = risk(
        "In many states, operators must report spills.",
        "In numerous states, operators must report spills.",
        "operators", "report spills",
    )
    assert result["acceptance_status"] == "review", result
    assert "normative_scope:review" in d2(result)["evidence"], d2(result)


def test_quantifier_all_to_every_scope_review_existing_d3_fails():
    # Universaalses klassis: 'all' (kollektiivne) vs 'every'
    # (distributiivne) -- konstruktsioonist soltuv erinevus, mida
    # olemasolev esitus ei lahenda: ULATUSE kontroll EI anna toeendamatut
    # preserved-otsust (siin review, sest 'every state' on ainsuses ja
    # verbatim-katvus katkeb -- uhiktestis on puhas all->every
    # kvantorivahetus samuti review).  Loppotsuse rejected annab
    # OLEMASolev D3 quantifier_scope kontroll ('all states' vs 'every
    # state' muudab kvantori siduvust) -- see kaitse ei ole fixSR3
    # tulemus ja seda ei leevendata.
    result = risk(
        "In all states, operators must report spills.",
        "In every state, operators must report spills.",
        "operators", "report spills",
    )
    assert result["acceptance_status"] == "rejected", result
    assert scope_field(result)["status"] == "review", scope_field(result)
    assert "normative_scope:review" in d2(result)["evidence"], d2(result)
    d3 = result["comparison"]["deterministic_acceptance"]["criteria"][
        "D3_scope_preservation"]
    assert "quantifier_scope:changed" in d3["evidence"], d3


def test_quantifier_many_preserved_is_accepted():
    # Sama kvantori sailimine: 'many' -> 'many'.
    result = risk(
        "In many states, operators must report spills.",
        "In many states, operators must report spills.",
        "operators", "report spills",
    )
    assert result["acceptance_status"] == "accepted", result
    assert scope_field(result)["status"] == "preserved", scope_field(result)


def test_quantifier_most_preserved_is_accepted():
    # Sama kvantori sailimine: 'most' -> 'most'.
    result = risk(
        "In most states, operators must report spills.",
        "In most states, operators must report spills.",
        "operators", "report spills",
    )
    assert result["acceptance_status"] == "accepted", result
    assert scope_field(result)["status"] == "preserved", scope_field(result)


def test_temporal_before_to_until_scope_reacts():
    # Codexi kontrollnaide: 'Before 1 Jan' -> 'Until 1 Jan' on toeendatud
    # ajaline tahendusmuutus (mis tahes ajal enne D vs pidevalt kuni D).
    # UUS seosekontroll reageerib ISE (temporal_marker_changed) ega toetu
    # ainult D3 temporal_relations failile.
    result = risk(
        "Before 1 January 2025, the operator must keep records.",
        "Until 1 January 2025, the operator must keep records.",
        "the operator", "keep records",
    )
    assert result["acceptance_status"] == "rejected", result
    assert "normative_scope:changed" in d2(result)["evidence"], d2(result)
    assert any(note.startswith("temporal_marker_changed:before->until")
               for note in relation_notes(result)), relation_notes(result)


def test_temporal_before_to_by_is_rejected():
    # 'Before D' (mis tahes ajal enne D) vs 'by D' (tahtaeg, D kaasa
    # arvatud) -- toeendatud ajaline tahendusmuutus, seosekontrolli fail.
    result = risk(
        "Before 1 January 2025, the operator must keep records.",
        "By 1 January 2025, the operator must keep records.",
        "the operator", "keep records",
    )
    assert result["acceptance_status"] == "rejected", result
    assert "normative_scope:changed" in d2(result)["evidence"], d2(result)
    assert any(note.startswith("temporal_marker_changed:before->by")
               for note in relation_notes(result)), relation_notes(result)


def test_temporal_until_preserved_scope_is_quiet():
    # Muutumatu ajaline marker 'until' -> 'until': ulatuse kontroll EI
    # tohi reageerida.  Loppstaatust maarab fixSR3-st soltumatu masinari
    # ('until' cue-st tingimusena: latent_condition_risk /
    # agent:unresolved) -- testi objekt on vaid ulatuse kriteerium.
    result = risk(
        "Until 1 July 2025, the operator must submit the plan.",
        "Until 1 July 2025, the operator must submit the plan.",
        "the operator", "submit the plan",
    )
    assert scope_field(result)["status"] == "preserved", scope_field(result)
    assert not any(item.startswith("normative_scope")
                   for item in d2(result)["evidence"]), d2(result)


def test_paraphrase_prior_to_before_scope_preserved():
    # Pohjendatud parafraas: 'Prior to D' on 'before D' registriline
    # variant (kureeritud paar, vaid cue-eelses ajafraasis).  Enne fixSR3
    # andis see VALE ulatusvea (ADJ 'prior' laikas ankruhulka ja
    # verbatim-katvus ebaonnestus); nud on ulatus preserved.  Loppotsuse
    # maarab eraldi D3 struktuurne leping (komponendid ei kanna ajalist
    # fraasi), mida fixSR3 ei muuda.
    result = risk(
        "Prior to 1 January 2025, the operator must keep records.",
        "Before 1 January 2025, the operator must keep records.",
        "the operator", "keep records",
    )
    assert scope_field(result)["status"] == "preserved", scope_field(result)
    assert not any(item.startswith("normative_scope")
                   for item in d2(result)["evidence"]), d2(result)


def test_paraphrase_except_excluding_is_accepted():
    # Pohjendatud parafraas: erandimarkerid 'except'/'excluding' on
    # eranditarindis samatahenduslikud hulgavahe-operaatorid.
    result = risk(
        "Except in emergencies, the operator must keep records.",
        "Excluding emergencies, the operator must keep records.",
        "the operator", "keep records",
    )
    assert result["acceptance_status"] == "accepted", result
    assert scope_field(result)["status"] == "preserved", scope_field(result)


def test_paraphrase_in_within_is_accepted():
    # Pohjendatud parafraas: ruumiline/jurisdiktsiooniline sisaldumine
    # 'in' ~ 'within' (kureeritud hulk; 'throughout'/'across' EI kuulu).
    result = risk(
        "In California, the operator must keep records.",
        "Within California, the operator must keep records.",
        "the operator", "keep records",
    )
    assert result["acceptance_status"] == "accepted", result
    assert scope_field(result)["status"] == "preserved", scope_field(result)


def test_marker_in_to_throughout_is_review():
    # Sama klass (inclusion), kuid EI kureeritud parafraas: 'throughout'
    # on distributiivne (koikjal piirkonnas), tugevam kui 'in' --
    # samavaarsust ei saa kinnitada -- review, mitte vaikne pass.
    result = risk(
        "In California, the operator must keep records.",
        "Throughout California, the operator must keep records.",
        "the operator", "keep records",
    )
    assert result["acceptance_status"] == "review", result
    assert "normative_scope:review" in d2(result)["evidence"], d2(result)
    assert any(note.startswith("relation_marker_changed:in->throughout")
               for note in relation_notes(result)), relation_notes(result)


def test_rendering_changes_quantifier_is_rejected():
    # Piirang sailib STRUKTUURIS (condition='in many states'), kuid
    # renderdatud tekst muudab kvantorit ('In most states') -- vastuolu
    # peab kinni component_rendering (molemat esitust kontrollitakse).
    result = risk(
        "In many states, the operator must keep records.",
        "In most states, the operator must keep records.",
        "the operator", "keep records",
        condition="in many states",
    )
    assert result["acceptance_status"] == "rejected", result
    assert "component_rendering:changed" in d2(result)["evidence"], \
        d2(result)


def test_scope_verdict_unit_paraphrase_pairs():
    # Uhiktest seoseverdiktile: kureeritud paarid on preserved,
    # klassi-sisene mitte-kureeritud erinevus EI OLE preserved.
    from deterministic_rule_risk import _scope_relation_verdict

    def verdict(marker, marker_class, quantifier, carrier_marker,
                carrier_quantifier):
        signature = {
            "marker": marker, "marker_class": marker_class,
            "quantifier": quantifier, "negated": False,
        }
        carriers = [{
            "markers": [carrier_marker] if carrier_marker else [],
            "quantifier": carrier_quantifier, "negated": False,
        }]
        return _scope_relation_verdict(signature, carriers)["status"]

    assert verdict("before", "temporal_before", "", "prior", "") \
        == "preserved"
    assert verdict("after", "temporal_after", "", "following", "") \
        == "preserved"
    assert verdict("except", "exclusion", "", "excluding", "") \
        == "preserved"
    assert verdict("in", "inclusion", "", "within", "") == "preserved"
    assert verdict("before", "temporal_before", "", "until", "") \
        == "changed"
    assert verdict("before", "temporal_before", "", "by", "") == "changed"
    assert verdict("after", "temporal_after", "", "since", "") == "changed"
    assert verdict("in", "inclusion", "", "throughout", "") == "review"
    assert verdict("for", "domain", "", "per", "") == "review"
    # Kvantori osa on fixSR4-jargne: leksikaalsed vahetused on review,
    # fail vaid universaalse kvantori lisandumisel/eemaldumisel ja
    # taielikul kaol (pohjalikumalt test_scope_verdict_unit_quantifier_logic).
    assert verdict("", "", "many", "", "most") == "review"
    assert verdict("", "", "most", "", "many") == "review"
    assert verdict("", "", "many", "", "some") == "review"
    assert verdict("", "", "some", "", "several") == "review"
    assert verdict("", "", "many", "", "numerous") == "review"
    assert verdict("", "", "all", "", "every") == "review"
    assert verdict("", "", "some", "", "all") == "changed"
    assert verdict("", "", "many", "", "many") == "preserved"


def test_guard_scope_equivalence_restores_sr2_behavior():
    # Valvur RULE_SCOPE_EQUIVALENCE=0 ennistab fixSR2 kaitumise:
    # klassi uhinemine loetakse samavaarsuseks (many->most pass).
    os.environ["RULE_SCOPE_EQUIVALENCE"] = "0"
    try:
        result = risk(
            "In many states, operators must report spills.",
            "In most states, operators must report spills.",
            "operators", "report spills",
        )
    finally:
        os.environ.pop("RULE_SCOPE_EQUIVALENCE", None)
    assert result["acceptance_status"] == "accepted", result
    assert scope_field(result)["status"] == "preserved", scope_field(result)


# ---------------------------------------------------------------------------
# fixSR4: kvantorite otsustusloogika korrastus
# (PROMPT_KIMI_kvantoriloogika_korrastus.md).  Arvuline tugevusjarjestus
# eemaldatud: fail jaab vaid kvantori taielikule kaole ja universaalse
# kvantori lisandumisele/eemaldumisele (konservatiivne
# valideerimispoliitika, alus = esituse tasandil nahtav piirangu kadu);
# koik muud leksikaalsed kvantorivahetused on review.
# ---------------------------------------------------------------------------

def test_quantifier_some_to_many_is_review():
    # Vastupidine suund many->some-le: samuti review.
    result = risk(
        "In some states, operators must report spills.",
        "In many states, operators must report spills.",
        "operators", "report spills",
    )
    assert result["acceptance_status"] == "review", result
    assert "normative_scope:review" in d2(result)["evidence"], d2(result)


def test_quantifier_few_preserved_is_accepted():
    # Muutumatu 'few' ei tohi saada uut kvantorivea teadet.
    result = risk(
        "In few states, operators must report spills.",
        "In few states, operators must report spills.",
        "operators", "report spills",
    )
    assert result["acceptance_status"] == "accepted", result
    assert scope_field(result)["status"] == "preserved", scope_field(result)


def test_quantifier_few_changes_are_review():
    # 'few' suhe teistesse kvantoritesse pole rangelt toeendatav
    # (va universaliseerunud sihtmark) -- review, mitte fail ega pass.
    # (fixSR3 vastuolu: raport vaitis 'few' olevat tasemeta, kuid koodis
    # oli few:1, mis tegi few->many/most failiks -- kood ja raport on
    # nud kooskolas: uhtki kvantorit ei jarjestata arvuliselt.)
    for rule in (
            "In some states, operators must report spills.",
            "In many states, operators must report spills.",
            "In most states, operators must report spills."):
        result = risk(
            "In few states, operators must report spills.",
            rule,
            "operators", "report spills",
        )
        assert result["acceptance_status"] == "review", (rule, result)
        assert "normative_scope:review" in d2(result)["evidence"], \
            (rule, d2(result))


def test_quantifier_few_to_all_is_rejected():
    # 'few' -> 'all': universaalse kvantori lisandumine kustutab
    # esituse tasandil nahtava hulgalisuse piiri -- poliitika-fail.
    result = risk(
        "In few states, operators must report spills.",
        "In all states, operators must report spills.",
        "operators", "report spills",
    )
    assert result["acceptance_status"] == "rejected", result
    assert "normative_scope:changed" in d2(result)["evidence"], d2(result)
    assert any(note.startswith("quantifier_generalized:few->all")
               for note in relation_notes(result)), relation_notes(result)


def test_quantifier_all_to_some_is_rejected():
    # Universaalse kvantori EEMALDUMINE ('all' -> 'some') kustutab
    # taielikkuse vaite -- sama poliitika vastassuunas.
    result = risk(
        "In all states, operators must report spills.",
        "In some states, operators must report spills.",
        "operators", "report spills",
    )
    assert result["acceptance_status"] == "rejected", result
    assert "normative_scope:changed" in d2(result)["evidence"], d2(result)
    assert any(note.startswith("quantifier_weakened:all->some")
               for note in relation_notes(result)), relation_notes(result)


def test_negated_quantifier_no_preserved_is_accepted():
    # 'no' sailimine: kvantor JA eitus molemad samad -- ei reageerita.
    result = risk(
        "In no states, operators must report spills.",
        "In no states, operators must report spills.",
        "operators", "report spills",
    )
    assert result["acceptance_status"] == "accepted", result
    assert scope_field(result)["status"] == "preserved", scope_field(result)


def test_negated_quantifier_no_to_some_is_rejected():
    # 'no' -> 'some': eituse kadu koos kvantori muutusega on selgelt
    # tuvastatud rikkumine -- fail eituse kontrollist (negation_changed),
    # kvantorivahetus ise jaab review-tasemele.
    result = risk(
        "In no states, operators must report spills.",
        "In some states, operators must report spills.",
        "operators", "report spills",
    )
    assert result["acceptance_status"] == "rejected", result
    assert "normative_scope:changed" in d2(result)["evidence"], d2(result)
    assert "negation_changed" in relation_notes(result), \
        relation_notes(result)


def test_scope_verdict_unit_quantifier_logic():
    # Uhiktest fixSR4 kvantoriotsustusele: EI arvulist jarjestust;
    # fail vaid universaalse kvantori lisandumisel/eemaldumisel;
    # eitus kontrollitakse eraldi.
    from deterministic_rule_risk import _scope_relation_verdict

    def verdict(quantifier, carrier_quantifier,
                negated=False, carrier_negated=False):
        signature = {
            "marker": "", "marker_class": "",
            "quantifier": quantifier, "negated": negated,
        }
        carriers = [{
            "markers": [],
            "quantifier": carrier_quantifier,
            "negated": carrier_negated,
        }]
        return _scope_relation_verdict(signature, carriers)["status"]

    # Sama lemma sailib.
    assert verdict("many", "many") == "preserved"
    assert verdict("most", "most") == "preserved"
    assert verdict("some", "some") == "preserved"
    assert verdict("few", "few") == "preserved"
    assert verdict("no", "no", negated=True, carrier_negated=True) \
        == "preserved"
    # Leksikaalsed vahetused teadmata suhtega -- review molemas suunas.
    assert verdict("many", "most") == "review"
    assert verdict("most", "many") == "review"
    assert verdict("many", "some") == "review"
    assert verdict("some", "many") == "review"
    assert verdict("some", "several") == "review"
    assert verdict("many", "numerous") == "review"
    assert verdict("few", "some") == "review"
    assert verdict("few", "many") == "review"
    assert verdict("few", "most") == "review"
    assert verdict("some", "few") == "review"
    # all/every/each erinev sonastus: ei vordsusteta -- review.
    assert verdict("all", "every") == "review"
    assert verdict("all", "each") == "review"
    assert verdict("every", "each") == "review"
    # Universaalse kvantori lisandumine/eemaldumine -- poliitika-fail.
    assert verdict("some", "all") == "changed"
    assert verdict("many", "all") == "changed"
    assert verdict("most", "all") == "changed"
    assert verdict("few", "all") == "changed"
    assert verdict("all", "some") == "changed"
    assert verdict("all", "few") == "changed"
    # Kvantori taielik kadu -- fail (dokumenteeritud poliitika).
    assert verdict("some", "") == "changed"
    assert verdict("few", "") == "changed"
    # Eituse muutus -- fail, soltumata kvantorist.
    assert verdict("no", "some", negated=True) == "changed"
    assert verdict("some", "no", carrier_negated=True) == "changed"


TESTS = [
    test_12972_scope_drop_registers_scope_review,
    test_12972_scope_preserved_no_scope_review,
    test_quantified_spread_change_many_to_all_is_rejected,
    test_jurisdiction_drop_with_unexpressed_addressee_is_rejected,
    test_jurisdiction_preserved_in_rule_text_not_scope_failure,
    test_application_domain_drop_is_rejected,
    test_exception_drop_is_rejected,
    test_temporal_applicability_drop_is_rejected,
    test_restriction_preserved_at_other_rule_position,
    test_scope_in_structure_but_missing_in_rendered_text,
    test_multi_clause_restriction_not_transferred,
    test_discourse_frame_not_required,
    test_purpose_phrase_drop_is_review_not_fail,
    test_guard_restores_previous_behavior,
    test_exception_inverted_to_condition_is_rejected,
    test_exception_preserved_is_accepted,
    test_jurisdiction_in_to_outside_is_rejected,
    test_jurisdiction_preserved_active_is_accepted,
    test_under_these_conditions_drop_is_rejected,
    test_under_these_conditions_preserved_is_accepted,
    test_legal_basis_reference_drop_is_not_scope_failure,
    test_quantifier_some_to_all_is_rejected,
    test_quantifier_preserved_is_accepted,
    test_quantifier_drop_is_rejected,
    test_quantifier_many_to_all_active_addressee_is_rejected,
    test_quantifier_many_to_some_is_review,
    test_temporal_before_to_after_is_rejected,
    test_temporal_before_preserved_is_accepted,
    test_restriction_reordered_to_rule_end_is_accepted,
    test_placename_in_other_role_is_rejected,
    test_multi_clause_restriction_reattached_is_rejected,
    test_structure_preserved_rendering_changes_relation_is_rejected,
    test_quantifier_many_to_most_is_review,
    test_quantifier_most_to_many_is_review,
    test_quantifier_some_to_several_is_review,
    test_quantifier_many_to_numerous_is_review,
    test_quantifier_all_to_every_scope_review_existing_d3_fails,
    test_quantifier_many_preserved_is_accepted,
    test_quantifier_most_preserved_is_accepted,
    test_temporal_before_to_until_scope_reacts,
    test_temporal_before_to_by_is_rejected,
    test_temporal_until_preserved_scope_is_quiet,
    test_paraphrase_prior_to_before_scope_preserved,
    test_paraphrase_except_excluding_is_accepted,
    test_paraphrase_in_within_is_accepted,
    test_marker_in_to_throughout_is_review,
    test_rendering_changes_quantifier_is_rejected,
    test_scope_verdict_unit_paraphrase_pairs,
    test_guard_scope_equivalence_restores_sr2_behavior,
    test_quantifier_some_to_many_is_review,
    test_quantifier_few_preserved_is_accepted,
    test_quantifier_few_changes_are_review,
    test_quantifier_few_to_all_is_rejected,
    test_quantifier_all_to_some_is_rejected,
    test_negated_quantifier_no_preserved_is_accepted,
    test_negated_quantifier_no_to_some_is_rejected,
    test_scope_verdict_unit_quantifier_logic,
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
