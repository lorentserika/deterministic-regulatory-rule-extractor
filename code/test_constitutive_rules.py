import unittest

import rule_extractor as extractor


class ConstitutiveRulesTest(unittest.TestCase):
    def test_definition_is_extracted_in_source_direction(self):
        sentence = (
            "Major sources are defined as stationary sources that emit "
            "ten tons of a pollutant."
        )
        rules = extractor.extract_constitutive_rules(sentence)

        self.assertEqual(len(rules), 1)
        rule = rules[0]
        self.assertEqual(rule["rule_type"], "constitutive")
        self.assertEqual(rule["constitutive_relation"], "defined_as")
        self.assertEqual(rule["definiendum"], "Major sources")
        self.assertEqual(
            rule["definiens"],
            "stationary sources that emit ten tons of a pollutant",
        )

    def test_counts_as_is_normalized_to_concept_and_basis(self):
        sentence = "Renovation of the unit counts as a regulated modification."
        rules = extractor.extract_constitutive_rules(sentence)

        self.assertEqual(len(rules), 1)
        rule = rules[0]
        self.assertEqual(rule["constitutive_direction"], "classification")
        self.assertEqual(rule["definiendum"], "a regulated modification")
        self.assertEqual(rule["definiens"], "Renovation of the unit")

        rule = extractor.extract_constitutive_rules(
            "Failure to comply constitutes a separate violation."
        )[0]
        self.assertEqual(rule["definiendum"], "a separate violation")
        self.assertEqual(rule["definiens"], "Failure to comply")

    def test_classification_excludes_independent_coordinated_clause(self):
        sentence = (
            "Terms and conditions are classified as administrative or "
            "programmatic, and EPA may establish additional conditions."
        )
        rule = extractor.extract_constitutive_rules(sentence)[0]
        self.assertEqual(rule["definiendum"], "administrative or programmatic")
        self.assertEqual(rule["definiens"], "Terms and conditions")

    def test_conditional_classification_preserves_postposed_if_clause(self):
        sentence = (
            "The requested evaluations must constitute 25-50% of EPA-initiated "
            "evaluations, if EPA receives sufficient compliant requests."
        )
        rule = extractor.extract_constitutive_rules(sentence)[0]
        self.assertEqual(
            rule["condition"], "EPA receives sufficient compliant requests"
        )
        self.assertEqual(rule["condition_keyword"], "if")
        self.assertFalse(rule["categorical"])
        self.assertTrue(rule["rule_text"].startswith("IF EPA receives"))

    def test_negated_and_anaphoric_relations_are_rejected(self):
        cases = [
            "Inclusion of a product does not constitute an endorsement.",
            "Nor shall the act of distribution constitute any warranty.",
            "In no case shall disclosure constitute a contractual relationship.",
            "This means a permit is required.",
            "If liquid fuels are used, an accident can mean severe injuries.",
            "The new value means that more children will be identified.",
            "Less water means more water available for wildlife.",
            "Description of Marshes Marshes are defined as wetlands.",
            "Failure to .965 shall constitute grounds for removal.",
            (
                "Hazardous wastes are classified as characteristic waste "
                "exhibits hazardous characteristics and acutely hazardous "
                "waste is fatal to humans at low doses and otherwise capable "
                "of causing a significant increase in serious illness."
            ),
        ]
        for sentence in cases:
            with self.subTest(sentence=sentence):
                self.assertEqual(
                    extractor.extract_constitutive_rules(sentence),
                    [],
                )

    def test_shall_mean_is_not_extracted_as_an_obligation(self):
        sentence = "Safe shall mean free from an unreasonable risk of injury."
        doc = extractor.nlp(sentence)
        sent = next(iter(doc.sents))

        self.assertEqual(
            extractor.extract_deontic_from_sentence(sentence, sent),
            [],
        )
        constitutive = extractor.extract_constitutive_rules(sentence, doc)
        self.assertEqual(len(constitutive), 1)
        self.assertEqual(constitutive[0]["modal_type"], "constitutive")

    def test_negative_deemed_form_is_not_silently_consumed(self):
        sentence = "No device shall be deemed in violation of FIFRA."
        sent = next(iter(extractor.nlp(sentence).sents))
        self.assertFalse(
            extractor._is_constitutive_modal(
                sent,
                sentence.index("shall"),
                sentence,
            )
        )

    def test_built_rule_contains_traceable_structured_definition(self):
        sentence = "Major sources are defined as stationary sources."
        rule = extractor.extract_constitutive_rules(sentence)[0]
        rule["row_id"] = 91
        rule["method"] = "constitutive_rule"

        deontic = extractor._build_deontic(rule)

        self.assertEqual(deontic["rule_type"], "constitutive")
        self.assertEqual(
            deontic["constitutive_semantics"]["status"],
            "parsed",
        )
        self.assertEqual(
            deontic["constitutive_semantics"]["predicates"][0]["lemma"],
            "defined_as",
        )


if __name__ == "__main__":
    unittest.main()
