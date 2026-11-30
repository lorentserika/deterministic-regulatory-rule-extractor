"""M5a regressioonitestid: tingimuslik pealkiri ja järgnev imperatiiv."""
import spacy
import rule_extractor as extractor


def main():
    extractor.nlp = spacy.load("en_core_web_sm")
    cases = [
        (
            "If a spill occurs: report the spill immediately.",
            True,
            "lõigu alguses olev tingimuslik pealkiri",
        ),
        (
            "The guidance states if a spill occurs: report the spill immediately.",
            False,
            "tekstisisene if-fraas ei ole pealkiri",
        ),
        (
            "If a spill: report the spill immediately.",
            False,
            "if-pealkiri vajab sündmust või seisundit väljendavat verbi",
        ),
        (
            "If a spill occurs: report the spill immediately. Then consult the website.",
            True,
            "pealkiri ei tohi haarata järgmist lauset",
        ),
    ]
    failed = []
    for sentence, expected, label in cases:
        rules = extractor.extract_heading_conditionals(sentence)
        got = bool(rules)
        if got != expected:
            failed.append((label, sentence, expected, got))
        print(f"[{'OK' if got == expected else 'FAIL'}] {label}: {sentence}")
        for rule in rules:
            print(f"       {rule['rule_text']}")
    if failed:
        raise SystemExit(1)

    sample = (
        "If you decide to permit the use of a biocide, the service provider "
        "should: Show you the biocide label."
    )
    doc = extractor.nlp(sample)
    rules = extractor.extract_heading_conditionals(sample, doc)
    if not rules or rules[0]["agent"].lower() != "the service provider":
        raise SystemExit("[FAIL] headingu agent ei eraldatud")
    if rules[0]["modal"] != "should" or rules[0]["modal_type"] != "recommendation":
        raise SystemExit("[FAIL] headingu modaali tüüp ei eraldatud")
    print("[OK] headingu agent ja modaal eraldatud")

    meta = (
        "when Remodeling Your Home On this page: Good Work Practices "
        "Use Barriers to Contain Dust & Pollutants."
    )
    if extractor.extract_heading_conditionals(meta):
        raise SystemExit("[FAIL] veebilehe meta-pealkiri läks M5a-sse")
    print("[OK] veebilehe meta-pealkiri filtreeritud")

    possibility = (
        "When sufficient ozone enters the leaves of a sensitive plant, "
        "sufficient ozone can: Reduce photosynthesis."
    )
    if extractor.extract_heading_conditionals(possibility):
        raise SystemExit("[FAIL] can-võimalikkus läks M5a-sse")
    print("[OK] can-võimalikkus filtreeritud")


if __name__ == "__main__":
    main()
