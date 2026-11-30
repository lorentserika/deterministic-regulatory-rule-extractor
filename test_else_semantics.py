import unittest

import rule_extractor as extractor


class ElseSemanticsTest(unittest.TestCase):
    def test_explicit_alternative_clause_is_split(self):
        cases = [
            (
                "request an extension; otherwise, submit the report by the deadline",
                "request an extension",
                "submit the report by the deadline",
            ),
            (
                "continue operation, or else stop operation",
                "continue operation",
                "stop operation",
            ),
            (
                "continue operation; else stop operation",
                "continue operation",
                "stop operation",
            ),
        ]
        for text, expected_then, expected_else in cases:
            with self.subTest(text=text):
                self.assertEqual(
                    extractor._split_else(text),
                    (expected_then, expected_else),
                )

    def test_ambiguous_else_words_are_not_split(self):
        cases = [
            "use a product licensed or otherwise authorized by EPA",
            "have someone else contact the agency",
            "remain available if otherwise on duty",
            "store, transport, or otherwise handle hazardous material",
            "follow the requirements unless otherwise noted",
            "the requirements would otherwise apply",
            "dispose of the material nowhere else",
        ]
        for text in cases:
            with self.subTest(text=text):
                self.assertEqual(extractor._split_else(text), (text, None))

    def test_m1_rule_inherits_normativity_for_elliptical_else(self):
        rule = extractor.build_rule(
            "the operator",
            "continue operation",
            {"keyword": "if", "text": "the permit is valid", "negated": False},
            "obligation",
            "must",
            "If the permit is valid, the operator must continue operation; "
            "otherwise, stop operation.",
            else_action="stop operation",
        )
        self.assertEqual(
            rule["rule_text"],
            "IF the permit is valid THEN the operator must continue operation "
            "ELSE the operator must stop operation.",
        )
        self.assertTrue(rule["else_condition_negated"])
        self.assertTrue(rule["else_inherits_normativity"])

    def test_independent_else_modal_is_not_inherited(self):
        rule = extractor.build_rule(
            "the operator",
            "continue operation",
            {"keyword": "if", "text": "the permit is valid", "negated": False},
            "obligation",
            "must",
            "If the permit is valid, the operator must continue operation; "
            "otherwise, EPA may suspend the permit.",
            else_action="EPA may suspend the permit",
        )
        self.assertFalse(rule["else_inherits_normativity"])
        self.assertIn("ELSE EPA may suspend the permit", rule["rule_text"])


if __name__ == "__main__":
    unittest.main()
