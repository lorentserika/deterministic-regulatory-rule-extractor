import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from backfill_structured_semantics import backfill
from structured_semantics import (
    SEMANTIC_VERSION,
    enrich_deontic,
    rebuild_semantic_index,
)


def token(text, lemma, pos, dep, head, ent_type="", tag=""):
    return {
        "text": text,
        "lemma": lemma,
        "pos": pos,
        "tag": tag,
        "dep": dep,
        "head": head,
        "ent_type": ent_type,
    }


ANNOTATION = [{
    "sentence": (
        "If the permit is valid, the operator must submit the report; "
        "otherwise, retain records."
    ),
    "tokens": [
        token("If", "if", "SCONJ", "mark", 3),
        token("the", "the", "DET", "det", 2),
        token("permit", "permit", "NOUN", "nsubj", 3),
        token("is", "be", "AUX", "advcl", 8),
        token("valid", "valid", "ADJ", "acomp", 3),
        token(",", ",", "PUNCT", "punct", 8),
        token("the", "the", "DET", "det", 7),
        token("operator", "operator", "NOUN", "nsubj", 8),
        token("submit", "submit", "VERB", "ROOT", 8, tag="VB"),
        token("the", "the", "DET", "det", 10),
        token("report", "report", "NOUN", "dobj", 8),
        token(";", ";", "PUNCT", "punct", 8),
        token("otherwise", "otherwise", "ADV", "advmod", 13),
        token("retain", "retain", "VERB", "conj", 8, tag="VB"),
        token("records", "record", "NOUN", "dobj", 13),
        token(".", ".", "PUNCT", "punct", 8),
    ],
}]

SOURCE = ANNOTATION[0]["sentence"]

CONSTITUTIVE_ANNOTATION = [{
    "sentence": "Major sources are defined as stationary sources.",
    "tokens": [
        token("Major", "major", "ADJ", "amod", 1),
        token("sources", "source", "NOUN", "nsubjpass", 3),
        token("are", "be", "AUX", "auxpass", 3),
        token("defined", "define", "VERB", "ROOT", 3, tag="VBN"),
        token("as", "as", "ADP", "prep", 3),
        token("stationary", "stationary", "ADJ", "amod", 6),
        token("sources", "source", "NOUN", "pobj", 4),
        token(".", ".", "PUNCT", "punct", 3),
    ],
}]

CONSTITUTIVE_SOURCE = CONSTITUTIVE_ANNOTATION[0]["sentence"]

FEATURE_ANNOTATION = [{
    "sentence": (
        "Each facility must inspect every valve at least 10 bar and record "
        "the results before the deadline."
    ),
    "tokens": [
        token("Each", "each", "DET", "det", 1),
        token("facility", "facility", "NOUN", "nsubj", 3),
        token("must", "must", "AUX", "aux", 3),
        token("inspect", "inspect", "VERB", "ROOT", 3),
        token("every", "every", "DET", "det", 5),
        token("valve", "valve", "NOUN", "dobj", 3),
        token("at", "at", "ADP", "prep", 7),
        token("least", "least", "ADV", "advmod", 8),
        token("10", "10", "NUM", "nummod", 9),
        token("bar", "bar", "NOUN", "pobj", 6),
        token("and", "and", "CCONJ", "cc", 3),
        token("record", "record", "VERB", "conj", 3),
        token("the", "the", "DET", "det", 13),
        token("results", "result", "NOUN", "dobj", 11),
        token("before", "before", "ADP", "prep", 11),
        token("the", "the", "DET", "det", 16),
        token("deadline", "deadline", "NOUN", "pobj", 14),
        token(".", ".", "PUNCT", "punct", 3),
    ],
}]


def base_deontic():
    return {
        "agent": {"text": "the operator", "annotation": []},
        "condition": {"text": "the permit is valid", "annotation": []},
        "action": {"text": "submit the report", "annotation": []},
        "else_action": {"text": "retain records", "annotation": []},
        "modal": {"text": "must", "annotation": []},
        "condition_keyword": "if",
        "modal_type": "obligation",
        "categorical": False,
        "else_condition_negated": True,
        "else_inherits_normativity": True,
    }


def constitutive_deontic():
    return {
        "rule_type": "constitutive",
        "constitutive_relation": "defined_as",
        "constitutive_direction": "definition",
        "definiendum": {"text": "Major sources", "annotation": []},
        "definiens": {"text": "stationary sources", "annotation": []},
        "source_subject": {"text": "Major sources", "annotation": []},
        "source_complement": {"text": "stationary sources", "annotation": []},
        "agent": {"text": "", "annotation": []},
        "condition": {"text": None, "annotation": []},
        "action": {"text": None, "annotation": []},
        "else_action": {"text": None, "annotation": []},
        "modal": {"text": "are defined as", "annotation": []},
        "condition_keyword": None,
        "modal_type": "constitutive",
        "categorical": True,
    }


class StructuredSemanticsTest(unittest.TestCase):
    def test_adjectival_constitutive_concept_has_entity_head(self):
        annotation = [{
            "sentence": "Terms are classified as administrative.",
            "tokens": [
                token("Terms", "term", "NOUN", "nsubjpass", 2),
                token("are", "be", "AUX", "auxpass", 2),
                token("classified", "classify", "VERB", "ROOT", 2),
                token("as", "as", "ADP", "prep", 2),
                token("administrative", "administrative", "ADJ", "amod", 3),
                token(".", ".", "PUNCT", "punct", 2),
            ],
        }]
        deontic = constitutive_deontic()
        deontic.update({
            "constitutive_relation": "classified_as",
            "constitutive_direction": "classification",
            "definiendum": {"text": "administrative", "annotation": []},
            "definiens": {"text": "Terms", "annotation": []},
            "source_subject": {"text": "Terms", "annotation": []},
            "source_complement": {"text": "administrative", "annotation": []},
            "modal": {"text": "are classified as", "annotation": []},
        })

        enriched = enrich_deontic(
            deontic,
            annotation,
            annotation[0]["sentence"],
        )

        self.assertEqual(enriched["constitutive_semantics"]["status"], "parsed")
        self.assertTrue(enriched["definiendum"]["entity_id"].startswith("ent_"))

    def test_constitutive_predicate_and_concept_arguments(self):
        enriched = enrich_deontic(
            constitutive_deontic(),
            CONSTITUTIVE_ANNOTATION,
            CONSTITUTIVE_SOURCE,
            scope_key="row:77",
        )

        semantics = enriched["constitutive_semantics"]
        self.assertEqual(semantics["status"], "parsed")
        predicate = semantics["predicates"][0]
        self.assertEqual(predicate["lemma"], "defined_as")
        self.assertEqual(
            [argument["role"] for argument in predicate["arguments"]],
            ["defined_concept", "constitutive_basis"],
        )
        self.assertTrue(enriched["definiendum"]["entity_id"].startswith("ent_"))
        self.assertTrue(enriched["definiens"]["entity_id"].startswith("ent_"))

        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "rules.sqlite"
            con = sqlite3.connect(db_path)
            con.execute("PRAGMA foreign_keys = ON")
            con.execute(
                "CREATE TABLE rules (id INTEGER PRIMARY KEY, deontic TEXT NOT NULL)"
            )
            con.execute(
                "INSERT INTO rules(id, deontic) VALUES (?, ?)",
                (1, json.dumps(enriched)),
            )
            stats = rebuild_semantic_index(con)
            self.assertEqual(stats["predicates"], 1)
            self.assertEqual(stats["arguments"], 2)
            self.assertEqual(
                con.execute(
                    "SELECT count(*) FROM rule_semantic_arguments "
                    "WHERE role IN ('defined_concept', 'constitutive_basis')"
                ).fetchone()[0],
                2,
            )
            con.close()

    def test_predicates_arguments_and_scoped_entities(self):
        enriched = enrich_deontic(base_deontic(), ANNOTATION, SOURCE)

        self.assertEqual(enriched["semantic_version"], SEMANTIC_VERSION)
        self.assertEqual(enriched["entity_scope"]["scope_type"], "source_sentence")
        self.assertEqual(
            enriched["condition"]["semantics"]["predicates"][0]["lemma"],
            "valid",
        )
        self.assertEqual(
            enriched["action"]["semantics"]["predicates"][0]["lemma"],
            "submit",
        )
        self.assertEqual(
            enriched["else_action"]["semantics"]["predicates"][0]["lemma"],
            "retain",
        )

        agent_id = enriched["agent"]["entity_id"]
        for component in ("action", "else_action"):
            arguments = enriched[component]["semantics"]["predicates"][0]["arguments"]
            norm_bearer = next(arg for arg in arguments if arg["role"] == "norm_bearer")
            self.assertEqual(norm_bearer["entity_id"], agent_id)

        action_roles = {
            arg["role"]
            for arg in enriched["action"]["semantics"]["predicates"][0]["arguments"]
        }
        self.assertEqual(action_roles, {"norm_bearer", "object"})

    def test_identifiers_are_deterministic_but_sentence_scoped(self):
        first = enrich_deontic(base_deontic(), ANNOTATION, SOURCE)
        second = enrich_deontic(base_deontic(), ANNOTATION, SOURCE)
        changed = enrich_deontic(base_deontic(), ANNOTATION, SOURCE + " Additional context.")
        self.assertEqual(first["agent"]["entity_id"], second["agent"]["entity_id"])
        self.assertNotEqual(first["agent"]["entity_id"], changed["agent"]["entity_id"])

    def test_scope_signatures_bind_logical_operators_to_content(self):
        source = FEATURE_ANNOTATION[0]["sentence"]
        deontic = {
            "agent": {"text": "Each facility", "annotation": []},
            "condition": {"text": "", "annotation": []},
            "action": {
                "text": (
                    "inspect every valve at least 10 bar and record the results "
                    "before the deadline"
                ),
                "annotation": [],
            },
            "else_action": {"text": "", "annotation": []},
            "modal": {"text": "must", "annotation": []},
            "modal_type": "obligation",
        }

        enriched = enrich_deontic(deontic, FEATURE_ANNOTATION, source)
        semantics = enriched["action"]["semantics"]
        self.assertEqual(semantics["coordination"]["status"], "parsed")
        self.assertEqual(semantics["coordination"]["operators"][0]["operator"], "AND")
        quantifiers = (
            enriched["agent"]["semantics"]["quantifiers"]["items"]
            + semantics["quantifiers"]["items"]
        )
        self.assertTrue(any(
            item["lemma"] == "each" and item["target_lemma"] == "facility"
            for item in quantifiers
        ))
        self.assertTrue(any(
            item["lemma"] == "every" and item["target_lemma"] == "valve"
            for item in quantifiers
        ))
        self.assertTrue(any(
            item["operator"] == "GE" and item["value"] == "10"
            and item["unit"] == "bar"
            for item in semantics["comparators"]["items"]
        ))
        self.assertEqual(
            semantics["temporal_relations"]["items"][0]["operator"],
            "BEFORE",
        )

        self.assertEqual(
            semantics["temporal_relations"]["items"][0]["target"],
            "the deadline",
        )

    def test_condition_operator_is_exposed_for_ddl(self):
        deontic = base_deontic()
        deontic["condition_keyword"] = "only if"
        enriched = enrich_deontic(deontic, ANNOTATION, SOURCE)
        operator = enriched["condition_operator"]
        self.assertEqual(operator["status"], "parsed")
        self.assertEqual(operator["marker_type"], "ONLY_IF")
        self.assertEqual(operator["relation"], "prerequisite")
        self.assertEqual(operator["direction"], "action_to_condition")

    def test_unmatched_component_is_marked_unresolved(self):
        deontic = base_deontic()
        deontic["action"]["text"] = "perform an unstated action"
        enriched = enrich_deontic(deontic, ANNOTATION, SOURCE)
        self.assertEqual(enriched["action"]["semantics"]["status"], "unresolved")
        self.assertEqual(enriched["action"]["semantics"]["predicates"], [])

    def test_normalized_nominal_requirement_remains_source_grounded(self):
        annotation = [{
            "sentence": "The agency requires a completed application.",
            "tokens": [
                token("The", "the", "DET", "det", 1),
                token("agency", "agency", "NOUN", "nsubj", 2),
                token("requires", "require", "VERB", "ROOT", 2),
                token("a", "a", "DET", "det", 5),
                token("completed", "complete", "ADJ", "amod", 5),
                token("application", "application", "NOUN", "dobj", 2),
                token(".", ".", "PUNCT", "punct", 2),
            ],
        }]
        deontic = {
            "agent": {"text": "", "annotation": []},
            "condition": {"text": "", "annotation": []},
            "action": {
                "text": "A completed application is required",
                "annotation": [],
            },
            "else_action": {"text": "", "annotation": []},
            "modal": {"text": "requires", "annotation": []},
            "modal_type": "obligation",
        }

        enriched = enrich_deontic(
            deontic, annotation, annotation[0]["sentence"],
        )
        semantics = enriched["action"]["semantics"]
        self.assertEqual(semantics["status"], "parsed")
        self.assertEqual(semantics["reason"], "normalized_nominal_requirement")
        self.assertEqual(semantics["predicates"][0]["lemma"], "require")
        self.assertEqual(
            semantics["predicates"][0]["arguments"][0]["canonical_text"],
            "application",
        )

    def test_relational_index_matches_json(self):
        enriched = enrich_deontic(base_deontic(), ANNOTATION, SOURCE)
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "rules.sqlite"
            con = sqlite3.connect(db_path)
            con.execute("PRAGMA foreign_keys = ON")
            con.execute(
                "CREATE TABLE rules (id INTEGER PRIMARY KEY, deontic TEXT NOT NULL)"
            )
            con.execute(
                "INSERT INTO rules(id, deontic) VALUES (?, ?)",
                (1, json.dumps(enriched)),
            )
            stats = rebuild_semantic_index(con)
            con.commit()
            self.assertEqual(stats["predicates"], 3)
            self.assertEqual(stats["arguments"], 5)
            self.assertEqual(
                con.execute("SELECT count(*) FROM semantic_entities").fetchone()[0],
                4,
            )
            self.assertEqual(
                con.execute(
                    "SELECT count(*) FROM rule_semantic_arguments "
                    "WHERE role='norm_bearer'"
                ).fetchone()[0],
                2,
            )
            con.close()

    def test_backfill_updates_existing_rule_atomically(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "rules.sqlite"
            con = sqlite3.connect(db_path)
            con.execute(
                "CREATE TABLE rules ("
                "id INTEGER PRIMARY KEY, row_id INTEGER, source_sentence TEXT, "
                "annotation TEXT, deontic TEXT)"
            )
            con.execute(
                "INSERT INTO rules VALUES (?, ?, ?, ?, ?)",
                (1, 42, SOURCE, json.dumps(ANNOTATION), json.dumps(base_deontic())),
            )
            con.commit()
            con.close()

            stats = backfill(db_path)
            self.assertEqual(stats["updated_rules"], 1)
            self.assertEqual(stats["semantic_index"]["predicates"], 3)

            con = sqlite3.connect(db_path)
            deontic = json.loads(con.execute("SELECT deontic FROM rules").fetchone()[0])
            self.assertEqual(deontic["semantic_version"], SEMANTIC_VERSION)
            self.assertEqual(deontic["entity_scope"]["scope_type"], "source_row")
            self.assertEqual(
                con.execute("SELECT value FROM semantic_schema_metadata "
                            "WHERE key='semantic_version'").fetchone()[0],
                SEMANTIC_VERSION,
            )
            con.close()


if __name__ == "__main__":
    unittest.main()
