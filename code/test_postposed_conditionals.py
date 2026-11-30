"""M4 regressioonitestid: tegevus if/when tingimus."""
import spacy
import rule_extractor as extractor


def main():
    extractor.nlp = spacy.load("en_core_web_sm")
    cases = [
        (
            "Submit the report if the inspection reveals a violation.",
            True,
            "tavaline postposed tingimus",
        ),
        (
            "Call 911 if you need emergency help.",
            True,
            "lexical verb need peab tingimuse valideerimise läbima",
        ),
        (
            "Submit the report if the inspection reveals a violation, and retain a copy.",
            True,
            "tingimus ei tohi haarata järgmist koordineeritud imperatiivi",
        ),
        (
            "I do not know if the inspection reveals a violation.",
            False,
            "ccomp-küsimus ei ole postposed reegel",
        ),
        (
            "Welcome to EPA's Children's Environmental Health if you'd like a response.",
            False,
            "veebilehe tervitus ei ole norm",
        ),
        (
            "This includes information about maintenance records if volunteered by the participant.",
            False,
            "indikatiivne kirjeldus ei ole postposed norm",
        ),
        (
            "EPA released the report once the contractor submitted the review.",
            False,
            "ajaline kirjeldus ei ole postposed norm",
        ),
        (
            "Imagine if you could always communicate exactly what another person needed.",
            False,
            "hüpoteetiline imagine-if ei ole tingimusreegel",
        ),
        (
            "State Please enter your location if your question concerns a facility.",
            False,
            "vormivälja silt ei ole normatiivse tegevuse osa",
        ),
    ]
    failed = []
    for sentence, expected, label in cases:
        rules = extractor.extract_postposed_conditionals(sentence)
        got = bool(rules)
        if got != expected:
            failed.append((label, sentence, expected, got))
        print(f"[{'OK' if got == expected else 'FAIL'}] {label}: {sentence}")
        for rule in rules:
            print(f"       IF {rule['condition']} THEN {rule['action']}")
    coordination = extractor.extract_postposed_conditionals(
        cases[2][0]
    )
    if coordination and "retain" in coordination[0]["condition"].lower():
        failed.append(("koordineeritud imperatiiv tingimuses", cases[2][0], False, True))
        print("[FAIL] koordineeritud imperatiiv eemaldamata tingimusest")

    shared_condition = extractor.extract_postposed_conditionals(
        "Call 911 if the person is unconscious, has trouble breathing, or has convulsions."
    )
    if (not shared_condition
            or "has trouble breathing" not in shared_condition[0]["condition"].lower()
            or "has convulsions" not in shared_condition[0]["condition"].lower()):
        failed.append((
            "tingimuse elliptilised koordineeritud predikaadid",
            "Call 911 if the person is unconscious, has trouble breathing, or has convulsions.",
            True,
            bool(shared_condition),
        ))

    coordinated_action = extractor.extract_postposed_conditionals(
        "Submit the report and retain a copy if the inspection reveals a violation."
    )
    if (not coordinated_action
            or "submit the report" not in coordinated_action[0]["action"].lower()
            or "retain a copy" not in coordinated_action[0]["action"].lower()):
        failed.append((
            "koordineeritud tegevuse täielik projektsioon",
            "Submit the report and retain a copy if the inspection reveals a violation.",
            True,
            bool(coordinated_action),
        ))

    embedded_purpose = extractor.extract_postposed_conditionals(
        "Click Remove Files to replace with supported file types, or refresh the page "
        "to start over if your session has expired."
    )
    if (not embedded_purpose
            or embedded_purpose[0]["action"].lower() == "to start over"
            or "refresh the page" not in embedded_purpose[0]["action"].lower()):
        failed.append((
            "eesmärgiklausli asemel põhitegevuse projektsioon",
            "Click Remove Files ... refresh the page to start over if ...",
            True,
            bool(embedded_purpose),
        ))
    mixed_source = (
        "Records need to include delivery records if equipment is checked less "
        "frequently than every 30 days due to infrequent deliveries."
    )
    mixed = extractor.process_row(mixed_source)[0]
    if (not mixed or mixed[0].get("condition") !=
            "equipment is checked less frequently than every 30 days due to infrequent deliveries"):
        failed.append(("if enne due to", mixed_source, True, bool(mixed)))

    negative = extractor.process_row(
        "Don't discard furniture if you can safely eliminate the bed bugs."
    )[0]
    if (not negative
            or negative[0].get("modal_type") != "prohibition"
            or negative[0].get("agent") != "you"
            or negative[0].get("action") != "discard furniture"
            or negative[0].get("rule_text") != (
                "IF you can safely eliminate the bed bugs THEN you must not "
                "discard furniture."
            )):
        failed.append(("tingimuslik keeld", "Don't discard furniture if ...", True,
                       bool(negative)))

    escaped = extractor.clean_text(
        r"Don\'t discard furniture if required.\u200b"
    )
    if escaped != "Don't discard furniture if required.":
        failed.append(("tekstiescaped", escaped, True, False))
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
