import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

import ddl_exporter as ddl


def deontic(
    agent,
    condition,
    action,
    modal_type,
    categorical=False,
    else_action=None,
    else_condition_negated=None,
    else_inherits_normativity=None,
    exceptions=None,
    priority_references=None,
):
    return json.dumps(
        {
            "agent": {"text": agent, "annotation": []},
            "condition": {"text": condition, "annotation": [], "elliptical": False},
            "action": {"text": action, "annotation": []},
            "modal": {"text": "", "annotation": []},
            "else_action": {"text": else_action, "annotation": []},
            "condition_keyword": "if" if condition else None,
            "modal_type": modal_type,
            "categorical": categorical,
            "else_condition_negated": else_condition_negated,
            "else_inherits_normativity": else_inherits_normativity,
            "exceptions": exceptions or [],
            "priority_references": priority_references or [],
        }
    )


def constitutive(definiendum, definiens, relation="defined_as"):
    return json.dumps({
        "rule_type": "constitutive",
        "modal_type": "constitutive",
        "constitutive_relation": relation,
        "definiendum": {"text": definiendum, "annotation": []},
        "definiens": {"text": definiens, "annotation": []},
        "agent": {"text": "", "annotation": []},
        "condition": {"text": None, "annotation": []},
        "action": {"text": None, "annotation": []},
        "else_action": {"text": None, "annotation": []},
        "categorical": True,
    })


class DdlExporterTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.db_path = self.root / "rules.sqlite"
        self.asp_path = self.root / "rules.asp"
        con = sqlite3.connect(self.db_path)
        con.execute(
            """
            CREATE TABLE rules (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                row_id INTEGER NOT NULL,
                rule_index INTEGER,
                source_sentence TEXT,
                annotation TEXT,
                deontic TEXT,
                method TEXT,
                rule_text TEXT
            )
            """
        )
        rows = [
            (
                10,
                1,
                "If a spill occurs, the operator must report the spill.",
                deontic("the operator", "a spill occurs", "report the spill", "obligation"),
                "deontic_modal",
                "IF a spill occurs THEN the operator must report the spill.",
            ),
            (
                11,
                1,
                "EPA may collect samples.",
                deontic("EPA", None, "collect samples", "permission", categorical=True),
                "deontic_modal",
                "EPA may collect samples.",
            ),
            (
                12,
                1,
                "The operator must not discharge hazardous waste.",
                deontic(
                    "the operator",
                    None,
                    "discharge hazardous waste",
                    "prohibition",
                    categorical=True,
                ),
                "deontic_modal",
                "The operator must not discharge hazardous waste.",
            ),
            (
                13,
                1,
                "The operator should inspect the site.",
                deontic("the operator", None, "inspect the site", "recommendation", True),
                "deontic_modal",
                "The operator should inspect the site.",
            ),
            (
                14,
                1,
                "Records must be retained.",
                deontic("", None, "retain records", "obligation", True),
                "deontic_modal",
                "Records must be retained.",
            ),
            (15, 1, "Broken JSON.", "{", "deontic_modal", "Broken JSON."),
        ]
        con.executemany(
            "INSERT INTO rules(row_id, rule_index, source_sentence, annotation, "
            "deontic, method, rule_text) VALUES (?, ?, ?, '[]', ?, ?, ?)",
            rows,
        )
        con.commit()
        con.close()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_versioned_export_and_source_independence(self):
        result = ddl.export_rules(self.db_path, self.asp_path)
        self.assertEqual(result["source_rule_count"], 6)
        self.assertEqual(result["exported_rule_count"], 4)
        self.assertEqual(result["skipped_rule_count"], 1)
        self.assertEqual(result["error_rule_count"], 1)
        self.assertEqual(result["exported_branch_count"], 4)
        self.assertEqual(result["skipped_branch_count"], 1)
        self.assertEqual(result["error_branch_count"], 1)

        con = ddl.connect(self.db_path)
        self.assertEqual(
            con.execute("SELECT value FROM ddl_schema_metadata WHERE key='schema_version'").fetchone()[0],
            ddl.SCHEMA_VERSION,
        )
        reasons = dict(
            con.execute(
                "SELECT skip_reason, count(*) FROM ddl_rules "
                "WHERE export_run_id=? AND status!='exported' GROUP BY skip_reason",
                (result["export_run_id"],),
            ).fetchall()
        )
        self.assertEqual(reasons["missing_agent"], 1)
        self.assertEqual(sum(v for k, v in reasons.items() if k.startswith("invalid_deontic_json")), 1)

        prohibition = con.execute(
            "SELECT rule_type, head_negated, ddl_text FROM ddl_rules "
            "WHERE export_run_id=? AND modality='prohibition'",
            (result["export_run_id"],),
        ).fetchone()
        self.assertEqual(prohibition["rule_type"], "prescriptiveRule")
        self.assertEqual(prohibition["head_negated"], 1)
        self.assertIn("non(", prohibition["ddl_text"])

        recommendation = con.execute(
            "SELECT rule_type, ddl_text FROM ddl_rules "
            "WHERE export_run_id=? AND modality='recommendation'",
            (result["export_run_id"],),
        ).fetchone()
        self.assertEqual(recommendation["rule_type"], "recommendatoryRule")
        self.assertIn("recommendatoryRule(", recommendation["ddl_text"])

        # Source ids are snapshots, not foreign keys. A later extraction can
        # replace rules without destroying the versioned DDL export.
        con.execute("DELETE FROM rules")
        con.commit()
        self.assertEqual(
            con.execute(
                "SELECT count(*) FROM ddl_rules WHERE export_run_id=?",
                (result["export_run_id"],),
            ).fetchone()[0],
            6,
        )
        con.close()

        asp = self.asp_path.read_text(encoding="utf-8")
        self.assertIn("prescriptiveRule(", asp)
        self.assertIn("permissiveRule(", asp)
        self.assertIn("recommendatoryRule(", asp)
        self.assertIn("atom(", asp)

    def test_conditional_and_exemption_extension_modalities_export(self):
        con = sqlite3.connect(self.db_path)
        rows = [
            (
                20,
                1,
                "The operator is not required to submit the form if the permit is withdrawn.",
                deontic(
                    "the operator",
                    "the permit is withdrawn",
                    "submit the form",
                    "exemption",
                ),
                "deontic_modal",
                "IF the permit is withdrawn THEN the operator is not required to submit the form.",
            ),
            (
                21,
                1,
                "If a spill occurs, the operator must report the spill.",
                deontic(
                    "",
                    "a spill occurs",
                    "the operator must report the spill",
                    "explicit_conditional",
                ),
                "explicit_conditional",
                "IF a spill occurs THEN the operator must report the spill",
            ),
        ]
        con.executemany(
            "INSERT INTO rules(row_id, rule_index, source_sentence, annotation, "
            "deontic, method, rule_text) VALUES (?, ?, ?, '[]', ?, ?, ?)",
            rows,
        )
        con.commit()
        con.close()

        result = ddl.export_rules(self.db_path, self.asp_path)
        self.assertEqual(result["exported_rule_count"], 6)
        con = ddl.connect(self.db_path)
        exported = {
            row["modality"]: row["ddl_text"]
            for row in con.execute(
                "SELECT modality, ddl_text FROM ddl_rules "
                "WHERE export_run_id=? AND status='exported' "
                "AND modality IN ('exemption', 'explicit_conditional')",
                (result["export_run_id"],),
            )
        }
        self.assertIn("exemptionRule(", exported["exemption"])
        self.assertIn("conditionalRule(", exported["explicit_conditional"])
        self.assertIn("body(", exported["explicit_conditional"])
        con.close()

    def test_reasoning_run_storage_and_support(self):
        export = ddl.export_rules(self.db_path, self.asp_path)
        reasoning_run_id = ddl.create_reasoning_run(
            self.db_path,
            export["export_run_id"],
            engine="test-engine",
            engine_version="1",
        )
        fact_id = ddl.add_reasoning_fact(
            self.db_path,
            reasoning_run_id,
            "a spill occurs",
            source_text="Case report 1",
        )
        self.assertGreater(fact_id, 0)

        con = ddl.connect(self.db_path)
        support_rule_id = con.execute(
            "SELECT id FROM ddl_rules WHERE export_run_id=? AND modality='obligation' "
            "AND status='exported' LIMIT 1",
            (export["export_run_id"],),
        ).fetchone()[0]
        atom_count_before = con.execute(
            "SELECT count(*) FROM ddl_atoms WHERE export_run_id=?",
            (export["export_run_id"],),
        ).fetchone()[0]
        con.close()

        conclusion_id = ddl.record_reasoning_conclusion(
            self.db_path,
            reasoning_run_id,
            "the operator report the spill",
            "obligation",
            supporting_ddl_rule_ids=[support_rule_id],
        )
        self.assertGreater(conclusion_id, 0)
        ddl.finish_reasoning_run(self.db_path, reasoning_run_id)

        con = ddl.connect(self.db_path)
        run = con.execute(
            "SELECT status, input_signature FROM ddl_reasoning_runs WHERE id=?",
            (reasoning_run_id,),
        ).fetchone()
        self.assertEqual(run["status"], "completed")
        self.assertEqual(len(run["input_signature"]), 64)
        self.assertEqual(
            con.execute(
                "SELECT count(*) FROM ddl_conclusion_support WHERE conclusion_id=?",
                (conclusion_id,),
            ).fetchone()[0],
            1,
        )
        # The fact reuses the condition atom; only the new conclusion can add
        # an atom beyond those created by the export.
        atom_count_after = con.execute(
            "SELECT count(*) FROM ddl_atoms WHERE export_run_id=?",
            (export["export_run_id"],),
        ).fetchone()[0]
        self.assertLessEqual(atom_count_after, atom_count_before + 1)
        con.close()

    def test_else_branch_uses_negated_main_condition(self):
        con = sqlite3.connect(self.db_path)
        con.execute(
            "INSERT INTO rules(row_id, rule_index, source_sentence, annotation, "
            "deontic, method, rule_text) VALUES (?, ?, ?, '[]', ?, ?, ?)",
            (
                20,
                1,
                "If the permit is valid, the operator must continue operation; "
                "otherwise, stop operation.",
                deontic(
                    "the operator",
                    "the permit is valid",
                    "continue operation",
                    "obligation",
                    else_action="stop operation",
                    else_condition_negated=True,
                    else_inherits_normativity=True,
                ),
                "deontic_modal",
                "IF the permit is valid THEN the operator must continue operation "
                "ELSE the operator must stop operation.",
            ),
        )
        con.commit()
        con.close()

        result = ddl.export_rules(self.db_path, self.asp_path)
        self.assertEqual(result["source_rule_count"], 7)
        self.assertEqual(result["exported_rule_count"], 5)
        self.assertEqual(result["exported_branch_count"], 6)

        con = ddl.connect(self.db_path)
        branches = con.execute(
            "SELECT r.source_branch, r.ddl_text, b.negated "
            "FROM ddl_rules r JOIN ddl_rule_body b ON b.ddl_rule_id=r.id "
            "WHERE r.export_run_id=? AND r.source_row_id_snapshot=20 "
            "ORDER BY r.source_branch DESC",
            (result["export_run_id"],),
        ).fetchall()
        self.assertEqual([row["source_branch"] for row in branches], ["then", "else"])
        self.assertEqual([row["negated"] for row in branches], [0, 1])
        self.assertNotIn("non(", branches[0]["ddl_text"])
        self.assertIn("body(", branches[1]["ddl_text"])
        self.assertIn("non(", branches[1]["ddl_text"])
        con.close()

        asp = self.asp_path.read_text(encoding="utf-8")
        self.assertIn("branch=then", asp)
        self.assertIn("branch=else", asp)

    def test_independent_else_modality_is_not_invented(self):
        con = sqlite3.connect(self.db_path)
        con.execute(
            "INSERT INTO rules(row_id, rule_index, source_sentence, annotation, "
            "deontic, method, rule_text) VALUES (?, ?, ?, '[]', ?, ?, ?)",
            (
                21,
                1,
                "If the permit is valid, the operator must continue operation; "
                "otherwise, EPA may suspend the permit.",
                deontic(
                    "the operator",
                    "the permit is valid",
                    "continue operation",
                    "obligation",
                    else_action="EPA may suspend the permit",
                    else_condition_negated=True,
                    else_inherits_normativity=False,
                ),
                "deontic_modal",
                "IF the permit is valid THEN the operator must continue operation "
                "ELSE EPA may suspend the permit.",
            ),
        )
        con.commit()
        con.close()

        result = ddl.export_rules(self.db_path, None)
        con = ddl.connect(self.db_path)
        rows = con.execute(
            "SELECT source_branch, status, skip_reason FROM ddl_rules "
            "WHERE export_run_id=? AND source_row_id_snapshot=21 "
            "ORDER BY source_branch DESC",
            (result["export_run_id"],),
        ).fetchall()
        self.assertEqual(rows[0]["status"], "exported")
        self.assertEqual(rows[1]["status"], "skipped")
        self.assertEqual(
            rows[1]["skip_reason"], "independent_else_modality_not_supported"
        )
        con.close()

    def test_constitutive_rule_exports_definition_as_body(self):
        con = sqlite3.connect(self.db_path)
        con.execute(
            "INSERT INTO rules(row_id, rule_index, source_sentence, annotation, "
            "deontic, method, rule_text) VALUES (?, ?, ?, '[]', ?, ?, ?)",
            (
                22,
                1,
                "Major sources are defined as stationary sources that emit ten tons.",
                constitutive(
                    "major sources",
                    "stationary sources that emit ten tons",
                ),
                "constitutive_rule",
                "Major sources ARE DEFINED AS stationary sources that emit ten tons.",
            ),
        )
        con.commit()
        con.close()

        result = ddl.export_rules(self.db_path, self.asp_path)
        self.assertEqual(result["source_rule_count"], 7)
        self.assertEqual(result["exported_rule_count"], 5)
        self.assertEqual(result["exported_branch_count"], 5)

        con = ddl.connect(self.db_path)
        rule = con.execute(
            "SELECT id, rule_type, ddl_text FROM ddl_rules "
            "WHERE export_run_id=? AND source_row_id_snapshot=22",
            (result["export_run_id"],),
        ).fetchone()
        self.assertEqual(rule["rule_type"], "constitutiveRule")
        self.assertIn("constitutiveRule(", rule["ddl_text"])
        self.assertIn("body(", rule["ddl_text"])
        body_text = con.execute(
            "SELECT a.original_text FROM ddl_rule_body b "
            "JOIN ddl_atoms a ON a.id=b.atom_id WHERE b.ddl_rule_id=?",
            (rule["id"],),
        ).fetchone()[0]
        self.assertEqual(body_text, "stationary sources that emit ten tons")
        con.close()

    def test_formal_exception_is_an_explicit_negative_body_literal(self):
        con = sqlite3.connect(self.db_path)
        con.execute(
            "INSERT INTO rules(row_id, rule_index, source_sentence, annotation, "
            "deontic, method, rule_text) VALUES (?, ?, ?, '[]', ?, ?, ?)",
            (
                23,
                1,
                "If a spill occurs, the operator must report it unless EPA grants a waiver.",
                deontic(
                    "the operator",
                    "a spill occurs",
                    "report it",
                    "obligation",
                    exceptions=[{
                        "exception_id": "exc_waiver",
                        "marker": "unless",
                        "kind": "activation_exception",
                        "effect": "blocks_rule",
                        "formalizable": True,
                        "applies_to": "rule",
                        "condition": {"text": "EPA grants a waiver", "annotation": []},
                    }],
                ),
                "deontic_modal",
                "IF a spill occurs THEN the operator must report it "
                "EXCEPT WHEN EPA grants a waiver.",
            ),
        )
        con.commit()
        con.close()

        result = ddl.export_rules(self.db_path, self.asp_path)
        con = ddl.connect(self.db_path)
        body = con.execute(
            "SELECT b.position, b.negated, a.original_text "
            "FROM ddl_rules r JOIN ddl_rule_body b ON b.ddl_rule_id=r.id "
            "JOIN ddl_atoms a ON a.id=b.atom_id "
            "WHERE r.export_run_id=? AND r.source_row_id_snapshot=23 "
            "ORDER BY b.position",
            (result["export_run_id"],),
        ).fetchall()
        self.assertEqual(
            [(row["position"], row["negated"], row["original_text"]) for row in body],
            [(0, 0, "a spill occurs"), (1, 1, "EPA grants a waiver")],
        )
        con.close()
        self.assertIn("body(", self.asp_path.read_text(encoding="utf-8"))
        self.assertIn("non(epa_grants_a_waiver", self.asp_path.read_text(encoding="utf-8"))

    def test_resolved_priority_exports_superior_edge(self):
        target = deontic(
            "the operator", None, "submit the annual emissions report",
            "obligation", categorical=True,
        )
        source_data = json.loads(deontic(
            "the operator", None, "submit a corrected report",
            "obligation", categorical=True,
        ))
        source_data["priority_references"] = [{
            "priority_id": "prio_annual_report",
            "relation": "self_inferior_to_reference",
            "cue": "subject to",
            "reference_text": "submit the annual emissions report",
            "resolution_status": "unresolved",
        }]
        con = sqlite3.connect(self.db_path)
        con.executemany(
            "INSERT INTO rules(row_id, rule_index, source_sentence, annotation, "
            "deontic, method, rule_text) VALUES (?, ?, ?, '[]', ?, ?, ?)",
            [
                (30, 1, "The operator must submit the annual emissions report.",
                 target, "deontic_modal",
                 "The operator must submit the annual emissions report."),
                (30, 2, "The operator must submit a corrected report subject to "
                 "the annual emissions report rule.", json.dumps(source_data),
                 "deontic_modal", "The operator must submit a corrected report."),
            ],
        )
        con.commit()
        con.close()

        result = ddl.export_rules(self.db_path, self.asp_path)
        self.assertEqual(result["superiority_count"], 1)
        con = ddl.connect(self.db_path)
        edge = con.execute(
            "SELECT sup.source_row_id_snapshot, sup.source_rule_index_snapshot, "
            "inf.source_rule_index_snapshot "
            "FROM ddl_superiority s "
            "JOIN ddl_rules sup ON sup.id=s.superior_ddl_rule_id "
            "JOIN ddl_rules inf ON inf.id=s.inferior_ddl_rule_id "
            "WHERE s.export_run_id=?",
            (result["export_run_id"],),
        ).fetchone()
        self.assertEqual(tuple(edge), (30, 1, 2))
        con.close()
        self.assertIn("superior(", self.asp_path.read_text(encoding="utf-8"))

    def test_atom_names_are_deterministic_ground_terms(self):
        first = ddl.atom_name("The operator reports a spill.")
        second = ddl.atom_name("  The   operator reports a spill. ")
        self.assertEqual(first, second)
        self.assertRegex(first[0], r"^[a-z][a-z0-9_]*$")


if __name__ == "__main__":
    unittest.main()
