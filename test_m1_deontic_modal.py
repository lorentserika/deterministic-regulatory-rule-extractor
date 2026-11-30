"""M1 regressioonitestid: modaali ulatus ja normatiivne tähendus."""
import spacy
import rule_extractor as extractor


def extract(sentence):
    doc = extractor.nlp(sentence)
    return extractor.extract_deontic_from_sentence(sentence, next(doc.sents))


def main():
    # M1 production path uses the transformer parser; colon-introduced lists
    # must remain within the same sentence span for the list projection test.
    extractor.nlp = spacy.load("en_core_web_trf")
    cases = [
        (
            "The operator must submit the report if the inspection reveals a violation.",
            "obligation",
            "the inspection reveals a violation",
            "submit the report",
        ),
        (
            "The operator must submit the report when the inspection reveals a violation.",
            "obligation",
            "the inspection reveals a violation",
            "submit the report",
        ),
        (
            "When the destination facility has been pre-consented to receive the waste, the exporter must notify EPA.",
            "obligation",
            "the destination facility has been pre-consented to receive the waste",
            "notify EPA",
        ),
        (
            "Before treatment standards apply, a handler must characterize the waste.",
            "obligation",
            "treatment standards apply",
            "characterize the waste",
        ),
        (
            "Where an emergency affects public comments, EPA may extend the comment period.",
            "permission",
            "an emergency affects public comments",
            "extend the comment period",
        ),
        (
            "In extreme cases, you must replace the exterior drain tile.",
            "obligation",
            "In extreme cases",
            "replace the exterior drain tile",
        ),
        (
            "By October 1, 2025 Date TBD, licensed certifying bodies are required to update their certification listings.",
            "obligation",
            "By October 1, 2025 Date TBD",
            "update their certification listings",
        ),
        (
            "> In areas not meeting air quality standards, new plants must obtain offsetting emissions reductions.",
            "obligation",
            "In areas not meeting air quality standards",
            "obtain offsetting emissions reductions",
        ),
        (
            "To qualify for this exemption: the waste must be reclaimed under an agreement.",
            "obligation",
            "To qualify for this exemption",
            "be reclaimed under an agreement",
        ),
        (
            "States may, upon approval, operate their own program.",
            "permission",
            "upon approval",
            "operate their own program",
        ),
        (
            "In extreme cases, you may have to replace the exterior drain tile.",
            "obligation",
            "In extreme cases",
            "replace the exterior drain tile",
        ),
        (
            "A facility may discharge wastewater after obtaining a permit.",
            "permission",
            None,
            "discharge wastewater after obtaining a permit",
        ),
        (
            "The operator may not discharge waste.",
            "prohibition",
            None,
            "discharge waste",
        ),
        (
            "The codes must be placed on the containers but do not need to be applied before shipping.",
            "obligation",
            None,
            "be placed on the containers",
        ),
        (
            "Only permissible releases must report on energy and water use.",
            None,
            None,
            None,
        ),
        (
            "PCB disposers and commercial storers must submit an annual report.",
            "obligation",
            None,
            "submit an annual report",
        ),
        (
            "A driver in a Level 2 automated car needs to be fully alert, "
            "monitor their surroundings, and be ready to take over driving if needed.",
            "obligation",
            None,
            "be fully alert, monitor their surroundings, and be ready to take over driving if needed",
        ),
        (
            "Some vendors may offer services to streamline waste management.",
            None,
            None,
            None,
        ),
        (
            "Basel Parties may take different interpretations of the classification.",
            None,
            None,
            None,
        ),
        (
            "The legitimacy factors are as follows: legitimate recycling must "
            "involve a useful contribution.",
            None,
            None,
            None,
        ),
        (
            "The agent must initial these statements or enter N/A if not applicable.",
            "obligation",
            None,
            "initial these statements or enter N/A if not applicable",
        ),
        (
            "Submit injection well inventory information; must not endanger underground water.",
            None,
            None,
            None,
        ),
        (
            "Emissions may increase during the process.",
            None,
            None,
            None,
        ),
        (
            "The NIH must have had an insatiable curiosity.",
            None,
            None,
            None,
        ),
        (
            "Used oil must have been refined from crude oil or made from synthetic materials.",
            None,
            None,
            None,
        ),
        (
            "The operator must have completed training before beginning work.",
            "obligation",
            None,
            "have completed training before beginning work",
        ),
        (
            "Your request should automatically be accepted.",
            None,
            None,
            None,
        ),
        (
            "must reimburse EPA for inspection costs and cooperate with EPA.",
            None,
            None,
            None,
        ),
        (
            "Each permit condition should be noted that the possibility exists for enforcement.",
            None,
            None,
            None,
        ),
        (
            "The notification must include a description of the manner in which.",
            None,
            None,
            None,
        ),
        (
            "Automakers are required to follow very spec",
            None,
            None,
            None,
        ),
        (
            "Material must be stored according to specific requirements Not required",
            None,
            None,
            None,
        ),
        (
            "Firms must be certified to conduct lead abatement activities Similar",
            "obligation",
            None,
            "be certified to conduct lead abatement activities",
        ),
        (
            "If you must use a product, then you should make sure your child is not around.",
            "recommendation",
            "you must use a product",
            "make sure your child is not around",
        ),
        (
            "This rule states that EPA must make a determination before the submitter may commence manufacturing.",
            None,
            None,
            None,
        ),
        (
            "A regulatory determination is a decision on whether EPA should initiate rulemaking.",
            None,
            None,
            None,
        ),
        (
            "The results may provide information to EPA.",
            None,
            None,
            None,
        ),
        (
            "EPA's Superfund program is responsible for cleaning up contaminated land.",
            None,
            None,
            None,
        ),
        (
            "Under Title VI of the Clean Air Act, EPA is responsible for programs "
            "that protect the stratospheric ozone layer.",
            None,
            None,
            None,
        ),
        (
            "EPA is responsible for maintaining inspection records.",
            "obligation",
            None,
            "maintaining inspection records",
        ),
        (
            "Any issues may affect the protectiveness of the cleanup.",
            None,
            None,
            None,
        ),
        (
            "These reviews confirm that the remedies remain effective or identify issues that may affect the protectiveness of the cleanup.",
            None,
            None,
            None,
        ),
        (
            "Due to the alcohol content in hand sanitizer, businesses and institutions may also consider contacting the appropriate authorities.",
            "permission",
            "the alcohol content in hand sanitizer",
            "also consider contacting the appropriate authorities",
        ),
        (
            "A permit for a hazardous waste management unit located on leased property must be signed by the owner.",
            "obligation",
            None,
            "be signed by the owner",
        ),
        (
            "Pesticide safety training materials with the expanded content required by the 2015 WPS must be used by employers.",
            "obligation",
            None,
            "be used by employers",
        ),
        (
            "The conservation program must meet the following characteristics: Provides advice from individuals; and Provides site-specific guidance; and Focuses on reducing runoff.",
            "obligation",
            None,
            "provide advice from individuals",
        ),
        (
            "By securing a loan after a disaster, a community would not need to expend its own funds first.",
            None,
            None,
            None,
        ),
        (
            "If you use a garbage disposal unit, your tank will need to be pumped more frequently.",
            None,
            None,
            None,
        ),
        (
            "Facilities will need to submit updated reports next year.",
            "obligation",
            None,
            "submit updated reports next year",
        ),
        (
            "A facility could be required to submit additional records.",
            None,
            None,
            None,
        ),
        (
            "Tribes may find these resources useful.",
            None,
            None,
            None,
        ),
        (
            "Building owners may find the information about strategies to reduce exposure useful for managing their buildings.",
            None,
            None,
            None,
        ),
        (
            "Data may not align with the current release.",
            None,
            None,
            None,
        ),
        (
            "Chemical irritants may exacerbate asthma.",
            None,
            None,
            None,
        ),
        (
            "Some ingredients may change over time.",
            None,
            None,
            None,
        ),
        (
            "These resources provide information on how often you should change air filters.",
            None,
            None,
            None,
        ),
        (
            "What Landlords Need to Know about Bed Bugs",
            None,
            None,
            None,
        ),
        (
            "I only need to increase my permitted container storage for a limited time.",
            None,
            None,
            None,
        ),
        (
            "The following brochures provide information about why you should buy the right product in the right amount for your needs.",
            None,
            None,
            None,
        ),
        (
            "This emphasizes the need to reduce local threats to coral reefs.",
            None,
            None,
            None,
        ),
        (
            "The department recognized the need to close some installations.",
            None,
            None,
            None,
        ),
        (
            "Investment has not met the ongoing need to renew these systems.",
            None,
            None,
            None,
        ),
        (
            "Schools may face a greater risk that they will need to close.",
            None,
            None,
            None,
        ),
        (
            "Please explain why my home is required to have a new water meter.",
            None,
            None,
            None,
        ),
        (
            "It should go without saying that personal messages are inappropriate.",
            None,
            None,
            None,
        ),
        (
            "A handler may accumulate universal waste for no longer than one year.",
            "permission",
            None,
            "accumulate universal waste for no longer than one year",
        ),
        (
            "Recipients are required to follow the terms that were applicable when the award was funded.",
            "obligation",
            None,
            "follow the terms that were applicable when the award was funded",
        ),
        (
            "A regular vacuum cleaner should never be used.",
            "prohibition",
            None,
            "be used",
        ),
        (
            "Some skin lightening creams contain mercury and should not be used.",
            "prohibition",
            None,
            "be used",
        ),
        (
            "The steam temperature must be at least 130 F but should not have a forceful airflow.",
            "obligation",
            None,
            "be at least 130 F",
        ),
        (
            "Mobile sources Motor vehicle engines and off-road vehicles and engines "
            "must meet CAA emissions standards.",
            "obligation",
            None,
            "meet CAA emissions standards",
        ),
        (
            "The face amount, which is the total amount the insurer is obligated to "
            "pay under the policy, must be increased annually and any other time the "
            "cost estimate increases.",
            "obligation",
            None,
            "be increased annually and any other time the cost estimate increases",
        ),
    ]
    failed = []
    for sentence, expected_type, expected_condition, expected_action in cases:
        rules = extract(sentence)
        if expected_type is None:
            ok = not rules
        else:
            ok = bool(rules)
            if ok:
                rule = rules[0]
                ok = rule["modal_type"] == expected_type
                if expected_condition is not None:
                    ok = ok and rule["condition"] == expected_condition
                if expected_action is not None:
                    ok = ok and rule["action"] == expected_action
        if not ok:
            failed.append(sentence)
        if sentence.startswith("A permit for") and rules:
            expected_agent = "A permit for a hazardous waste management unit located on leased property"
            if rules[0]["agent"] != expected_agent:
                failed.append(sentence + " [agent]")
                ok = False
        if sentence.startswith("Pesticide safety") and rules:
            expected_agent = "Pesticide safety training materials with the expanded content required by the 2015 WPS"
            if rules[0]["agent"] != expected_agent:
                failed.append(sentence + " [agent]")
                ok = False
        if sentence.startswith("Mobile sources") and rules:
            expected_agent = "Motor vehicle engines and off-road vehicles and engines"
            if rules[0]["agent"] != expected_agent:
                failed.append(sentence + " [agent]")
                ok = False
        if sentence.startswith("In extreme cases, you may have to"):
            if len(rules) != 1:
                failed.append(sentence + " [duplicate modal]")
                ok = False
        if sentence.startswith("Before treatment standards") and rules:
            if not rules[0]["rule_text"].startswith(
                    "IF before treatment standards apply THEN"):
                failed.append(sentence + " [temporal direction]")
                ok = False
        print(f"[{'OK' if ok else 'FAIL'}] {sentence}")
        for rule in rules:
            print(f"       {rule['rule_text']}")
    if failed:
        raise SystemExit(1)

    temporal_source = (
        "The face amount, which is the total amount the insurer is obligated to "
        "pay under the policy, must be increased annually and any other time the "
        "cost estimate increases."
    )
    temporal_rules = extractor.process_row(temporal_source)[0]
    assert temporal_rules, temporal_source
    assert temporal_rules[0]["action"] == (
        "be increased annually and any other time the cost estimate increases"
    ), temporal_rules
    assert temporal_rules[0]["source_sentence"] == temporal_source, temporal_rules


def test_full_agent_and_action_spans():
    cases = [
        (
            "Generators that are not required to register for e-Manifest must "
            "make arrangements with their receiving facilities to supply the "
            "generators with paper copies of completed manifests.",
            "Generators that are not required to register for e-Manifest",
            "make arrangements with their receiving facilities to supply the generators with paper copies of completed manifests",
        ),
        (
            "Any person planning to export used, intact CRTs for reuse must "
            "submit a notification to EPA (40 CFR 261.39(a)(5)).",
            "Any person planning to export used, intact CRTs for reuse",
            "submit a notification to EPA (40 CFR 261.39(a)(5))",
        ),
        (
            "ABs interested in being recognized under the EPA Program must "
            "enter into a recognition agreement with EPA.",
            "ABs interested in being recognized under the EPA Program",
            "enter into a recognition agreement with EPA",
        ),
        (
            "Anyone subject to the TSCA section 8(e) reporting requirement "
            "should submit a report to EPA within 30 calendar days.",
            "Anyone subject to the TSCA section 8(e) reporting requirement",
            "submit a report to EPA within 30 calendar days",
        ),
        (
            "Owners and operators of hazardous waste management units must "
            "have permits during the active life of the units.",
            "Owners and operators of hazardous waste management units",
            "have permits during the active life of the units",
        ),
        (
            "For these two types of rules, we must adhere to the principles.",
            "we",
            "adhere to the principles",
        ),
        (
            "Proper ratios of carbon to nitrogen must be maintained.",
            "Proper ratios of carbon to nitrogen",
            "be maintained",
        ),
        (
            "Guarantee SRF revenue debt DWSRF programs may issue debt "
            "guaranteed by DWSRF funds.",
            "DWSRF programs",
            "issue debt guaranteed by DWSRF funds",
        ),
        (
            "Human Health DfE-certified products must meet a number of "
            "requirements related to human health.",
            "DfE-certified products",
            "meet a number of requirements related to human health",
        ),
    ]
    for source, expected_agent, expected_action in cases:
        rules = extract(source)
        assert len(rules) == 1
        assert rules[0]["agent"] == expected_agent
        assert rules[0]["action"] == expected_action


def test_action_scope_preserves_coordination_and_temporal_modifier():
    source = (
        "Each facility must inspect every valve and record the results "
        "before the deadline."
    )
    rules = extract(source)
    assert len(rules) == 1, rules
    assert rules[0]["agent"] == "Each facility", rules
    assert rules[0]["action"] == (
        "inspect every valve and record the results before the deadline"
    ), rules


def test_conditional_branch_does_not_split_coordinated_action():
    source = (
        "The operator must submit the report if the inspection reveals a "
        "violation, and retain a copy."
    )
    rules = extractor.process_row(source)[0]
    assert len(rules) == 1, rules
    assert rules[0]["method"] == "deontic_modal", rules
    assert rules[0]["condition"] == "the inspection reveals a violation", rules
    assert rules[0]["action"] == "submit the report, and retain a copy", rules


def test_scraped_runon_boundaries():
    release_source = (
        "If a release is confirmed, you must also report follow-up actions you "
        "plan or have taken to correct the damage caused by your UST You must "
        "notify the regulatory authority 30 days before you permanently close "
        "your UST 2015 Requirement: Beginning on October 13, 2015 when you "
        "assume ownership of an UST system, you must fill out a notification "
        "of ownership change form and submit it to your implementing agency "
        "within 30 days of acquiring the UST system"
    )
    release_rules, _ = extractor.process_row(release_source)
    report = next(rule for rule in release_rules
                  if rule["action"].startswith("also report follow-up actions"))
    assert report["condition"] == "a release is confirmed", report

    relative_source = (
        "Federal agency reports must also include a plan that sets forth steps "
        "The EEOC will take in the future to correct deficiencies or further "
        "improve efforts undertaken pursuant to MD-715."
    )
    relative_rules, _ = extractor.process_row(relative_source)
    assert len(relative_rules) == 1, relative_rules
    assert "The EEOC will take" in relative_rules[0]["action"], relative_rules


def test_context_class_agent_requires_verb_support_for_may():
    """`may` + kontekstiklassi agent + verb ilma animaatse subjekti raamita.

    `_agent_is_animate` lubab M0 kontekstiklassid (noun.artifact, noun.group,
    noun.cognition ...) positiivseks eeldusel, et episteemilisuse värav on
    tegevuse juba kontrollinud; see eeldus ei kehti, sest `_is_epistemic_modal`
    otsustab lemma tasandil. WordNeti lausemallid annavad puuduva tõendi.
    """
    # Viga-vallandavad: 'slope' ja 'occur' ei luba üheski mittestatiivses
    # senses elusat subjekti -> episteemiline, reeglit ei teki.
    for epistemic_source in (
            "This line may slope upward, slope downward, or remain nearly flat.",
            "Such a remote inspection may occur only during the period of the "
            "unsafe conditions.",
    ):
        rules, _ = extractor.process_row(epistemic_source)
        assert not [rule for rule in rules
                    if rule.get("modal_type") == "permission"], \
            (epistemic_source, rules)

    # Lähedased positiivsed kontrollid: samuti kontekstiklassi agent
    # (noun.group / noun.artifact), aga verb lubab elusat subjekti -> luba jääb.
    for permission_source, expected_agent in (
            ("Authorized states may expand their state universal waste "
             "programs to include additional wastes.", "Authorized states"),
            ("Callers may leave a message during non-operating hours.",
             "Callers"),
    ):
        rules, _ = extractor.process_row(permission_source)
        permissions = [rule for rule in rules
                       if rule.get("modal_type") == "permission"]
        assert len(permissions) == 1, (permission_source, rules)
        assert permissions[0]["agent"] == expected_agent, permissions

    # Tingimusteta normikandjat verbitõend ei puuduta.
    person_rules, _ = extractor.process_row(
        "You may also contact the National Pesticide Information Center."
    )
    assert [rule for rule in person_rules
            if rule.get("modal_type") == "permission"], person_rules


def test_verb_admits_agentive_subject_lookup():
    """WordNeti lausemallide otsing eraldi, ilma parserita."""
    for agentive in ("submit", "collect", "discharge", "expand", "contact"):
        assert extractor._verb_admits_agentive_subject(agentive), agentive
    for non_agentive in ("slope", "occur"):
        assert not extractor._verb_admits_agentive_subject(non_agentive), non_agentive


def test_multword_condition_markers_are_preserved_and_removed_from_content():
    """Condition operators stay metadata; their words are not action content."""
    extractor.nlp = spacy.load("en_core_web_trf")
    cases = (
        ("only if", "The operator must submit the report only if the inspection reveals a violation."),
        ("provided that", "The operator must submit the report provided that the inspection passes."),
        ("as long as", "The operator must submit the report as long as the inspection passes."),
        ("if and only if", "The operator must submit the report if and only if the inspection reveals a violation."),
    )
    for expected_keyword, source in cases:
        rules = extractor.process_row(source)[0]
        assert len(rules) == 1, (source, rules)
        rule = rules[0]
        assert rule["condition_keyword"] == expected_keyword, rule
        assert rule["condition"] == (
            "the inspection passes" if expected_keyword == "provided that"
            else "the inspection reveals a violation"
            if expected_keyword in {"only if", "if and only if"}
            else "the inspection passes"
        ), rule
        assert expected_keyword not in rule["condition"].casefold(), rule
        assert expected_keyword not in rule["action"].casefold(), rule


if __name__ == "__main__":
    main()
    test_full_agent_and_action_spans()
    test_scraped_runon_boundaries()
