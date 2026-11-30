"""Regressioonitestid ühisele komponendikontrollile.

Kasutab väikest spaCy mudelit, sest kontroll testib komponentide loogikat,
mitte transformer-mudeli kvaliteeti.
"""
import spacy
import rule_extractor as extractor


def main():
    extractor.nlp = spacy.load("en_core_web_sm")
    cases = [
        (
            "The operator must submit the report.",
            True,
            "kehtiv agent ja tegevus",
        ),
        (
            "The operator must the operator.",
            False,
            "agent ei tohi olla tegevusena dubleeritud",
        ),
        (
            "If a spill occurs, the operator must report it.",
            True,
            "kehtiv tingimuslik reegel",
        ),
        (
            "If a spill occurs, the operator must the spill.",
            False,
            "tegevus peab sisaldama predikaati",
        ),
    ]
    failed = []
    for sentence, expected, label in cases:
        rules, _ = extractor.process_row(sentence)
        got = bool(rules)
        if got != expected:
            failed.append((label, sentence, expected, got))
        print(f"[{'OK' if got == expected else 'FAIL'}] {label}: {sentence}")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
