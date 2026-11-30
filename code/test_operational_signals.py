"""M5 regressioonitestid: signaal peab kuuluma imperatiivsele klauslile."""
import spacy
import rule_extractor as extractor


def main():
    extractor.nlp = spacy.load("en_core_web_sm")
    cases = [
        (
            "Never discharge waste into the river.",
            True,
            "never annab selge keelu",
        ),
        (
            "Always inspect the facility before operation.",
            True,
            "always annab selge kohustuse",
        ),
        (
            "Immediately report the spill to the agency.",
            True,
            "immediately annab selge kohustuse",
        ),
        (
            "The report explains that operators never discharge waste.",
            False,
            "kirjeldava alistatud klausli signaal ei ole imperatiiv",
        ),
        (
            "Never visit the website.",
            False,
            "navigatsioonijuhis ei ole operatsioonireegel",
        ),
        (
            "Please do not refresh or leave the page while we are submitting your tip.",
            False,
            "veebivormi kasutusjuhis ei ole regulatiivne keeld",
        ),
        (
            "Do not drink or wash with water from the flooded well until the well is tested.",
            True,
            "until-ajapiirang jaab tegevusse verbatim (iter6 gap2: varem kaos lause taielikult)",
        ),
        (
            "When working with a professional: Get a pest management professional involved.",
            False,
            "tingimuslik pealkiri ei lähe M5-le",
        ),
        (
            "When identifying an intersection, do not include both streets.",
            False,
            "fronted tingimus ei lähe M5 kategooriliseks reegliks",
        ),
        (
            "These circumstances are tied to the “contaminated by contact with, or do not come into contact with” threshold for permitting.",
            False,
            "tsitaadis olev do not ei ole imperatiivne norm",
        ),
        (
            "Parking: Do not park or drive on your drainfield.",
            False,
            "pealkirjasilt ei kuulu tegevusfraasi",
        ),
        (
            "Please do not hesitate to reach out to the grants team.",
            False,
            "viisakusvormel ei ole sisuline keeld",
        ),
        (
            "Don't Mess with Mercury (U.S. ATSDR)",
            False,
            "ressursi pealkiri ei ole norm",
        ),
    ]
    failed = []
    for sentence, expected, label in cases:
        doc = extractor.nlp(sentence)
        sent = next(doc.sents)
        rules = extractor.extract_operational_from_sentence(
            sentence, sent, genre=extractor.GENRE_WEB
        )
        got = bool(rules)
        if got != expected:
            failed.append((label, sentence, expected, got))
        print(f"[{'OK' if got == expected else 'FAIL'}] {label}: {sentence}")
        for rule in rules:
            print(f"       {rule['rule_text']}")
    sentence = "Don't sand or try to level asbestos flooring or its backing."
    doc = extractor.nlp(sentence)
    rules = extractor.extract_operational_from_sentence(
        sentence, next(doc.sents), genre=extractor.GENRE_WEB
    )
    if not any("try to level" in rule["action"].lower() for rule in rules):
        failed.append(("infinitiivi to säilib tegevuses", sentence, True, rules))
        print("[FAIL] infinitiivi to säilib tegevuses")
    else:
        print("[OK] infinitiivi to säilib tegevuses")
    sentence = "Please do not request agency records using this form."
    doc = extractor.nlp(sentence)
    rules = extractor.extract_operational_from_sentence(
        sentence, next(doc.sents), genre=extractor.GENRE_WEB
    )
    if not rules or rules[0]["action"].lower().startswith("please "):
        failed.append(("Please ei jää tegevusfraasi", sentence, True, rules))
        print("[FAIL] Please ei jää tegevusfraasi")
    else:
        print("[OK] Please ei jää tegevusfraasi")
    sentence = "Do not drink or wash with water from the flooded well until the well is tested."
    doc = extractor.nlp(sentence)
    rules = extractor.extract_operational_from_sentence(
        sentence, next(doc.sents), genre=extractor.GENRE_WEB
    )
    if not rules or "until the well is tested" not in rules[0]["action"].lower():
        failed.append(("postposed until ajapiirang jaab M5 tegevusse verbatim", sentence, True, rules))
        print("[FAIL] postposed until ajapiirang jaab M5 tegevusse verbatim")
    else:
        print("[OK] postposed until ajapiirang jaab M5 tegevusse verbatim")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
