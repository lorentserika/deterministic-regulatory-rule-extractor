"""Focused regression tests for the M0 norm-bearer class policy."""

import unittest

import rule_extractor as extractor


EXPECTED_WORDNET_CLASSES = {
    "noun.Tops",
    "noun.act",
    "noun.animal",
    "noun.artifact",
    "noun.attribute",
    "noun.body",
    "noun.cognition",
    "noun.communication",
    "noun.event",
    "noun.feeling",
    "noun.food",
    "noun.group",
    "noun.location",
    "noun.motive",
    "noun.object",
    "noun.person",
    "noun.phenomenon",
    "noun.plant",
    "noun.possession",
    "noun.process",
    "noun.quantity",
    "noun.relation",
    "noun.shape",
    "noun.state",
    "noun.substance",
    "noun.time",
}

EXPECTED_TECHNICAL_GROUPS = {
    "NER_CARDINAL",
    "NER_DATE",
    "NER_FAC",
    "NER_GPE",
    "NER_LANGUAGE",
    "NER_LAW",
    "NER_MONEY",
    "NER_NORP",
    "NER_ORG",
    "NER_PERCENT",
    "NER_PERSON",
    "NER_PRODUCT",
    "NER_WORK_OF_ART",
    "NO_WORDNET_SYNSET",
    "PRONOUN",
    "WSD_UNCERTAIN",
}


class NormBearerPolicyTests(unittest.TestCase):
    def test_inventory_groups_are_fully_covered(self):
        self.assertEqual(
            set(extractor._WORDNET_CLASS_POLICY), EXPECTED_WORDNET_CLASSES
        )
        self.assertEqual(
            set(extractor._TECHNICAL_GROUP_POLICY), EXPECTED_TECHNICAL_GROUPS
        )

    def test_group_policy_keeps_positive_context_and_negative_separate(self):
        self.assertEqual(
            extractor._norm_bearer_group_policy("noun.person"),
            extractor._POTENTIAL_NORM_BEARER,
        )
        self.assertEqual(
            extractor._norm_bearer_group_policy("noun.artifact"),
            extractor._CONTEXT_DEPENDENT,
        )
        self.assertEqual(
            extractor._norm_bearer_group_policy("noun.substance"),
            extractor._NON_NORM_BEARER,
        )
        self.assertEqual(
            extractor._norm_bearer_group_policy("NER_ORG"),
            extractor._POTENTIAL_NORM_BEARER,
        )
        self.assertEqual(
            extractor._norm_bearer_group_policy("NER_GPE"),
            extractor._CONTEXT_DEPENDENT,
        )
        self.assertEqual(
            extractor._norm_bearer_group_policy("NER_DATE"),
            extractor._NON_NORM_BEARER,
        )

    def test_polysemous_words_are_not_forced_into_one_sense(self):
        self.assertEqual(
            extractor._word_norm_bearer_policy("coordinator"),
            extractor._POTENTIAL_NORM_BEARER,
        )
        self.assertEqual(
            extractor._word_norm_bearer_policy("operator"),
            extractor._CONTEXT_DEPENDENT,
        )
        self.assertEqual(
            extractor._word_norm_bearer_policy("facility"),
            extractor._CONTEXT_DEPENDENT,
        )
        self.assertEqual(
            extractor._word_norm_bearer_policy("lead"),
            extractor._CONTEXT_DEPENDENT,
        )
        self.assertEqual(
            extractor._word_norm_bearer_policy("result"),
            extractor._NON_NORM_BEARER,
        )

    def test_context_gate_accepts_actors_but_rejects_false_friends(self):
        self.assertTrue(extractor._word_is_animate("coordinator"))
        self.assertFalse(extractor._word_is_animate("operator"))
        self.assertTrue(extractor._word_is_animate("operator", allow_context=True))
        self.assertTrue(extractor._word_is_animate("facility", allow_context=True))
        self.assertFalse(extractor._word_is_animate("result", allow_context=True))
        self.assertFalse(extractor._word_is_animate("water", allow_context=True))
        self.assertFalse(extractor._word_is_animate("lead", allow_context=True))

    def test_m1_norm_bearer_regression_examples(self):
        cases = [
            (
                "A Federal On-Scene Coordinator may authorize use of the product.",
                True,
            ),
            ("The results may provide information to EPA.", False),
            ("Owners or operators may be responsible for reporting spills.", False),
            ("Flood water may have high levels of hazardous substances.", False),
            ("Lead may enter the environment.", False),
            (
                "A facility may discharge wastewater only after obtaining a permit.",
                True,
            ),
            ("The operator must inspect the facility.", True),
        ]
        for sentence, expected in cases:
            with self.subTest(sentence=sentence):
                sentence_doc = list(extractor.nlp(sentence).sents)[0]
                rules = extractor.extract_deontic_from_sentence(
                    sentence, sentence_doc
                )
                self.assertEqual(bool(rules), expected)

    def test_excel_export_splits_long_annotation_without_data_loss(self):
        annotation = "x" * (extractor._EXCEL_CELL_CHAR_LIMIT + 123)
        frame = extractor._rules_excel_frame([
            {"rule_text": "Test rule", "annotation": annotation}
        ])
        self.assertEqual(frame.loc[0, "annotation_parts"], 2)
        restored = frame.loc[0, "annotation"] + frame.loc[0, "annotation_part_2"]
        self.assertEqual(restored, annotation)
        self.assertLessEqual(
            max(len(str(value)) for value in frame.iloc[0]),
            extractor._EXCEL_CELL_CHAR_LIMIT,
        )


if __name__ == "__main__":
    unittest.main()
