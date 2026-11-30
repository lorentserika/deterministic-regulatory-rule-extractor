"""M2 regressioonitestid: eksplitsiitne IF-THEN-ELSE."""
import spacy
import rule_extractor as extractor


def main():
    extractor.nlp = spacy.load("en_core_web_trf")
    cases = [
        (
            "If a spill occurs, then the operator must report the spill.",
            False,
            "deontilise modaaliga if-then kuulub M1-le, mitte M2-le",
        ),
        (
            "If a spill occurs, the operator must report the spill.",
            False,
            "deontilise modaaliga if-konstruktsioon ei dubleeru M2-s",
        ),
        (
            "If the operator fails to report, then notify the agency; otherwise, document the failure.",
            True,
            "eksplitsiitne ELSE-haru",
        ),
        (
            "I do not know if the inspection reveals a violation, then notify the agency.",
            False,
            "if ccomp-is ei ole tingimus",
        ),
        (
            "If a spill occurs, then report the spill if a spill occurs.",
            False,
            "tingimus ei tohi tegevuses dubleeruda",
        ),
        (
            "If a recycler recycles the aluminum frame, then EPA would consider that legitimate recycling.",
            False,
            "kirjeldav conditional ei ole norm",
        ),
        (
            "If a state fails to submit a plan, the Act requires EPA to promulgate one.",
            False,
            "leksikaalne require-kohustus kuulub M3-le, mitte M2-le",
        ),
        (
            'If we consumed less? What if we shopped less, drove less, and changed our habits?"',
            False,
            "küsimus ei ole tingimusreegel ka lõpujutumärgi korral",
        ),
        (
            "If you identify yourself, we are better able to address your concerns.",
            False,
            "kirjeldav võimekuse tagajärg ei ole norm",
        ),
        (
            "If a water system has lead service lines, limiting corrosion is a necessary step to reduce exposure.",
            False,
            "praktiline necessary-step seos ei ole norm",
        ),
        (
            "If this is your first time subscribing, we'll let you set a few options.",
            False,
            "kasutajaliidese käitumine ei ole norm",
        ),
        (
            "If you have any questions, send an.",
            False,
            "lõpetamata tegevusfragment ei ole reegel",
        ),
        (
            "If you suspect asbestos, have a professional check https://example.org More resources.",
            False,
            "URL-i ja pealkirjaga saastunud tegevus ei ole reegel",
        ),
        (
            "If you suspect fraud, waste, abuse, misconduct, or mismanagement "
            "involving the U.S. Environmental Protection Agency, please report "
            "abuse to EPA's Office of Inspector General (OIG).",
            True,
            "tingimuse koordineeritud loetelu ei tohi esimese koma juures katkeda",
        ),
    ]
    failed = []
    for sentence, expected, label in cases:
        rules = extractor.extract_explicit_conditionals(sentence)
        got = bool(rules)
        if got != expected:
            failed.append((label, sentence, expected, got))
        print(f"[{'OK' if got == expected else 'FAIL'}] {label}: {sentence}")
        for rule in rules:
            print(f"       {rule['rule_text']}")
    list_sentence = (
        "If you suspect fraud, waste, abuse, misconduct, or mismanagement "
        "involving the U.S. Environmental Protection Agency, please report "
        "abuse to EPA's Office of Inspector General (OIG)."
    )
    list_rules = extractor.extract_explicit_conditionals(list_sentence)
    if len(list_rules) != 1:
        failed.append((
            "tingimuse loetelu peab moodustama ühe reegli",
            list_sentence,
            "üks reegel",
            len(list_rules),
        ))
    else:
        list_rule = list_rules[0]
        condition = list_rule["condition"].lower()
        action = list_rule["action"].lower()
        if ("mismanagement" not in condition
                or condition.startswith("if ")
                or not action.startswith("please report")):
            failed.append((
                "tingimuse ja tegevuse dependency-piir",
                list_sentence,
                "täielik loetelu tingimuses ja report tegevuse alguses",
                list_rule,
            ))
        print(f"[{'OK' if 'mismanagement' in condition and not condition.startswith('if ') and action.startswith('please report') else 'FAIL'}] "
              "dependency-puu taastab kogu tingimusloetelu")
        print(f"       CONDITION: {list_rule['condition']}")
        print(f"       ACTION: {list_rule['action']}")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
