"""Regression tests for M1 reportative-clause filtering."""
import spacy
import rule_extractor as extractor


def rules(sentence):
    doc = extractor.nlp(sentence)
    return extractor.extract_deontic_from_sentence(sentence, next(doc.sents))


def main():
    extractor.nlp = spacy.load("en_core_web_sm")
    rejected = [
        "This rule states that EPA must make a determination.",
        "The document explains that operators must submit the report.",
        "The guidance confirms that facilities may discharge wastewater.",
    ]
    accepted = [
        "The operator must submit the report.",
        "The state must publish the report.",
    ]
    for sentence in rejected:
        assert not rules(sentence), f"reported clause was extracted: {sentence}"
    for sentence in accepted:
        assert rules(sentence), f"genuine norm was filtered: {sentence}"
    print("M1 reported-clause gate: OK")


if __name__ == "__main__":
    main()
