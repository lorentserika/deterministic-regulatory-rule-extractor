import json
import sqlite3
import unittest

import exception_priority as ep


class ExceptionPriorityExtractionTest(unittest.TestCase):
    def test_postposed_unless_is_removed_from_action(self):
        rule = {
            "source_sentence": (
                "The operator must submit the report unless the agency grants "
                "an extension."
            ),
            "action": "submit the report unless the agency grants an extension",
            "condition": None,
            "condition_keyword": None,
            "categorical": True,
            "else_action": None,
            "rule_text": (
                "The operator must submit the report unless the agency grants "
                "an extension."
            ),
        }
        ep.enrich_rule_dict(rule)
        self.assertEqual(rule["action"], "submit the report")
        self.assertEqual(rule["action_source"], (
            "submit the report unless the agency grants an extension"
        ))
        self.assertTrue(rule["has_exceptions"])
        self.assertTrue(rule["exceptions"][0]["formalizable"])
        self.assertEqual(
            rule["exceptions"][0]["condition"],
            "the agency grants an extension",
        )
        self.assertIn("EXCEPT WHEN the agency grants an extension", rule["rule_text"])

    def test_preposed_except_is_preserved_as_activation_exception(self):
        rule = {
            "source_sentence": (
                "Except in an emergency, all committee meetings must be open."
            ),
            "action": "be open",
            "condition": None,
            "condition_keyword": None,
            "categorical": True,
            "else_action": None,
            "rule_text": "All committee meetings must be open.",
        }
        ep.enrich_rule_dict(rule)
        exception = rule["exceptions"][0]
        self.assertEqual(exception["marker"], "except in")
        self.assertEqual(exception["condition"], "an emergency")
        self.assertEqual(exception["source_location"], "preposed")
        self.assertTrue(exception["formalizable"])

    def test_except_that_requires_a_separate_rule(self):
        analysis = ep.analyze_rule(
            "The operator must stop, except that EPA may permit continued operation.",
            "stop, except that EPA may permit continued operation",
        )
        self.assertEqual(analysis["action"], "stop")
        self.assertEqual(analysis["exceptions"][0]["kind"], "replacement_norm")
        self.assertFalse(analysis["exceptions"][0]["formalizable"])

    def test_unspecified_exception_is_not_formalized(self):
        analysis = ep.analyze_rule(
            "The requirements apply with certain exceptions.",
            "apply with certain exceptions",
        )
        self.assertEqual(analysis["action"], "apply")
        self.assertEqual(analysis["exceptions"][0]["kind"], "unspecified")
        self.assertFalse(analysis["exceptions"][0]["formalizable"])

    def test_notwithstanding_is_an_unresolved_superiority_reference(self):
        analysis = ep.analyze_rule(
            "Notwithstanding section 5, the operator may start the process.",
            "start the process",
        )
        priority = analysis["priority_references"][0]
        self.assertEqual(priority["relation"], "self_superior_to_reference")
        self.assertEqual(priority["reference_text"], "section 5")
        self.assertEqual(priority["resolution_status"], "unresolved")

    def test_exception_noun_does_not_create_exception_semantics(self):
        analysis = ep.analyze_rule(
            "The operator may request an exception from EPA.",
            "request an exception from EPA",
        )
        self.assertEqual(analysis["exceptions"], [])
        self.assertEqual(analysis["priority_references"], [])

    def test_enrichment_is_idempotent(self):
        rule = {
            "source_sentence": "The operator must stop unless EPA grants a waiver.",
            "action": "stop unless EPA grants a waiver",
            "rule_text": "The operator must stop unless EPA grants a waiver.",
            "categorical": True,
        }
        ep.enrich_rule_dict(rule)
        first = json.dumps(rule, sort_keys=True)
        ep.enrich_rule_dict(rule)
        self.assertEqual(json.dumps(rule, sort_keys=True), first)


class ExceptionPriorityIndexTest(unittest.TestCase):
    def setUp(self):
        self.con = sqlite3.connect(":memory:")
        self.con.execute("PRAGMA foreign_keys=ON")
        self.con.execute(
            "CREATE TABLE rules (id INTEGER PRIMARY KEY, row_id INTEGER, "
            "source_sentence TEXT, rule_text TEXT, deontic TEXT)"
        )

    def tearDown(self):
        self.con.close()

    def test_unique_same_row_reference_is_resolved(self):
        target = {
            "action": {"text": "submit the annual emissions report"},
            "exceptions": [],
            "priority_references": [],
        }
        source = {
            "action": {"text": "submit a corrected report"},
            "exceptions": [],
            "priority_references": [{
                "priority_id": "prio_test",
                "relation": "self_inferior_to_reference",
                "cue": "subject to",
                "reference_text": "submit the annual emissions report",
                "resolution_status": "unresolved",
            }],
        }
        self.con.executemany(
            "INSERT INTO rules(id,row_id,source_sentence,rule_text,deontic) "
            "VALUES (?,?,?,?,?)",
            [
                (1, 7, "Submit the annual emissions report.",
                 "Submit the annual emissions report.", json.dumps(target)),
                (2, 7, "Submit a corrected report subject to the annual rule.",
                 "Submit a corrected report.", json.dumps(source)),
            ],
        )
        ep.initialize_schema(self.con)
        result = ep.rebuild_index(self.con, initialize=False)
        self.assertEqual(result["resolved_priority_count"], 1)
        row = self.con.execute(
            "SELECT target_rule_id, resolution_status FROM rule_priority_references"
        ).fetchone()
        self.assertEqual(row, (1, "resolved"))


if __name__ == "__main__":
    unittest.main()
