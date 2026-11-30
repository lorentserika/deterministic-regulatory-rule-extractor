"""Versioned DDL prototype export and reasoning storage for rules.sqlite.

The extractor's ``rules`` table is a replaceable snapshot: a full extraction
deletes and reinserts its rows.  DDL records therefore keep the source row id
only as a snapshot and use a content fingerprint for durable provenance.
There is deliberately no foreign key from DDL tables to ``rules.id``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Sequence

from exception_priority import (
    initialize_schema as initialize_exception_priority_schema,
    rebuild_index as rebuild_exception_priority_index,
)


SCHEMA_VERSION = "4"
EXPORTER_VERSION = "0.5.0"
DEFAULT_DB_PATH = Path("rules.sqlite")
DEFAULT_ASP_PATH = Path("ddl_out") / "rules.asp"

SUPPORTED_MODALITIES = {
    "obligation": ("prescriptiveRule", False),
    "permission": ("permissiveRule", False),
    # The selected DDL implementation represents prohibition as an
    # obligation of the negated action.
    "prohibition": ("prescriptiveRule", True),
    # These three predicates are prototype extension vocabulary. They keep
    # unsupported source modalities explicit instead of silently coercing them
    # into an obligation or permission.
    "recommendation": ("recommendatoryRule", False),
    "exemption": ("exemptionRule", False),
    "explicit_conditional": ("conditionalRule", False),
}

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS ddl_schema_metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ddl_export_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    completed_at TEXT,
    exporter_version TEXT NOT NULL,
    source_signature TEXT,
    source_rule_count INTEGER NOT NULL DEFAULT 0,
    exported_rule_count INTEGER NOT NULL DEFAULT 0,
    skipped_rule_count INTEGER NOT NULL DEFAULT 0,
    error_rule_count INTEGER NOT NULL DEFAULT 0,
    exported_branch_count INTEGER NOT NULL DEFAULT 0,
    skipped_branch_count INTEGER NOT NULL DEFAULT 0,
    error_branch_count INTEGER NOT NULL DEFAULT 0,
    superiority_count INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL CHECK (status IN ('running', 'completed', 'failed')),
    options_json TEXT NOT NULL DEFAULT '{}',
    error_message TEXT
);

CREATE TABLE IF NOT EXISTS ddl_atoms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    export_run_id INTEGER NOT NULL,
    atom_name TEXT NOT NULL,
    original_text TEXT NOT NULL,
    normalized_text TEXT NOT NULL,
    FOREIGN KEY (export_run_id) REFERENCES ddl_export_runs(id) ON DELETE CASCADE,
    UNIQUE (export_run_id, atom_name),
    UNIQUE (export_run_id, normalized_text)
);

CREATE TABLE IF NOT EXISTS ddl_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    export_run_id INTEGER NOT NULL,
    source_rule_id_snapshot INTEGER NOT NULL,
    source_branch TEXT NOT NULL DEFAULT 'then'
        CHECK (source_branch IN ('then', 'else')),
    source_row_id_snapshot INTEGER,
    source_rule_index_snapshot INTEGER,
    source_fingerprint TEXT NOT NULL,
    source_method TEXT,
    modality TEXT,
    rule_type TEXT,
    head_atom_id INTEGER,
    head_negated INTEGER NOT NULL DEFAULT 0 CHECK (head_negated IN (0, 1)),
    ddl_text TEXT,
    status TEXT NOT NULL CHECK (status IN ('exported', 'skipped', 'error')),
    skip_reason TEXT,
    FOREIGN KEY (export_run_id) REFERENCES ddl_export_runs(id) ON DELETE CASCADE,
    FOREIGN KEY (head_atom_id) REFERENCES ddl_atoms(id),
    UNIQUE (export_run_id, source_rule_id_snapshot, source_branch)
);

CREATE TABLE IF NOT EXISTS ddl_rule_body (
    ddl_rule_id INTEGER NOT NULL,
    position INTEGER NOT NULL CHECK (position >= 0),
    atom_id INTEGER NOT NULL,
    negated INTEGER NOT NULL DEFAULT 0 CHECK (negated IN (0, 1)),
    PRIMARY KEY (ddl_rule_id, position),
    FOREIGN KEY (ddl_rule_id) REFERENCES ddl_rules(id) ON DELETE CASCADE,
    FOREIGN KEY (atom_id) REFERENCES ddl_atoms(id)
);

CREATE TABLE IF NOT EXISTS ddl_superiority (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    export_run_id INTEGER NOT NULL,
    superior_ddl_rule_id INTEGER NOT NULL,
    inferior_ddl_rule_id INTEGER NOT NULL,
    source_priority_reference_id_snapshot INTEGER NOT NULL,
    source_priority_key TEXT NOT NULL,
    source_relation TEXT NOT NULL,
    FOREIGN KEY (export_run_id) REFERENCES ddl_export_runs(id) ON DELETE CASCADE,
    FOREIGN KEY (superior_ddl_rule_id) REFERENCES ddl_rules(id) ON DELETE CASCADE,
    FOREIGN KEY (inferior_ddl_rule_id) REFERENCES ddl_rules(id) ON DELETE CASCADE,
    UNIQUE (export_run_id, superior_ddl_rule_id, inferior_ddl_rule_id,
            source_priority_key)
);

CREATE TABLE IF NOT EXISTS ddl_reasoning_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    export_run_id INTEGER NOT NULL,
    started_at TEXT NOT NULL,
    completed_at TEXT,
    engine TEXT NOT NULL,
    engine_version TEXT,
    input_signature TEXT,
    status TEXT NOT NULL CHECK (status IN ('running', 'completed', 'failed')),
    notes TEXT,
    error_message TEXT,
    FOREIGN KEY (export_run_id) REFERENCES ddl_export_runs(id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS ddl_facts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reasoning_run_id INTEGER NOT NULL,
    atom_id INTEGER NOT NULL,
    negated INTEGER NOT NULL DEFAULT 0 CHECK (negated IN (0, 1)),
    source_text TEXT,
    FOREIGN KEY (reasoning_run_id) REFERENCES ddl_reasoning_runs(id) ON DELETE CASCADE,
    FOREIGN KEY (atom_id) REFERENCES ddl_atoms(id),
    UNIQUE (reasoning_run_id, atom_id, negated)
);

CREATE TABLE IF NOT EXISTS ddl_conclusions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reasoning_run_id INTEGER NOT NULL,
    atom_id INTEGER NOT NULL,
    modality TEXT NOT NULL,
    negated INTEGER NOT NULL DEFAULT 0 CHECK (negated IN (0, 1)),
    conclusion_status TEXT NOT NULL DEFAULT 'derived',
    raw_output TEXT,
    FOREIGN KEY (reasoning_run_id) REFERENCES ddl_reasoning_runs(id) ON DELETE CASCADE,
    FOREIGN KEY (atom_id) REFERENCES ddl_atoms(id),
    UNIQUE (reasoning_run_id, atom_id, modality, negated, conclusion_status)
);

CREATE TABLE IF NOT EXISTS ddl_conclusion_support (
    conclusion_id INTEGER NOT NULL,
    ddl_rule_id INTEGER NOT NULL,
    PRIMARY KEY (conclusion_id, ddl_rule_id),
    FOREIGN KEY (conclusion_id) REFERENCES ddl_conclusions(id) ON DELETE CASCADE,
    FOREIGN KEY (ddl_rule_id) REFERENCES ddl_rules(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_ddl_rules_source_fingerprint
    ON ddl_rules(source_fingerprint);
CREATE INDEX IF NOT EXISTS idx_ddl_rules_export_status
    ON ddl_rules(export_run_id, status);
CREATE INDEX IF NOT EXISTS idx_ddl_rules_head_atom
    ON ddl_rules(head_atom_id);
CREATE INDEX IF NOT EXISTS idx_ddl_atoms_export_name
    ON ddl_atoms(export_run_id, atom_name);
CREATE INDEX IF NOT EXISTS idx_ddl_rule_body_atom
    ON ddl_rule_body(atom_id);
CREATE INDEX IF NOT EXISTS idx_ddl_superiority_run
    ON ddl_superiority(export_run_id);
CREATE INDEX IF NOT EXISTS idx_ddl_superiority_superior
    ON ddl_superiority(superior_ddl_rule_id);
CREATE INDEX IF NOT EXISTS idx_ddl_superiority_inferior
    ON ddl_superiority(inferior_ddl_rule_id);
CREATE INDEX IF NOT EXISTS idx_ddl_reasoning_export
    ON ddl_reasoning_runs(export_run_id);
CREATE INDEX IF NOT EXISTS idx_ddl_facts_atom
    ON ddl_facts(atom_id);
CREATE INDEX IF NOT EXISTS idx_ddl_conclusions_atom
    ON ddl_conclusions(atom_id);
CREATE INDEX IF NOT EXISTS idx_ddl_support_rule
    ON ddl_conclusion_support(ddl_rule_id);
"""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(db_path: str | Path) -> sqlite3.Connection:
    con = sqlite3.connect(str(db_path))
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def _table_columns(con: sqlite3.Connection, table: str) -> set[str]:
    return {str(row["name"]) for row in con.execute(f"PRAGMA table_info({table})")}


def _migrate_rules_to_branch_schema(con: sqlite3.Connection) -> None:
    """Migrate schema v1 while preserving rule ids used by reasoning support."""
    columns = _table_columns(con, "ddl_rules")
    if not columns or "source_branch" in columns:
        return

    con.commit()
    con.execute("PRAGMA foreign_keys = OFF")
    try:
        con.executescript(
            """
            DROP TABLE IF EXISTS ddl_rules_v2;
            CREATE TABLE ddl_rules_v2 (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                export_run_id INTEGER NOT NULL,
                source_rule_id_snapshot INTEGER NOT NULL,
                source_branch TEXT NOT NULL DEFAULT 'then'
                    CHECK (source_branch IN ('then', 'else')),
                source_row_id_snapshot INTEGER,
                source_rule_index_snapshot INTEGER,
                source_fingerprint TEXT NOT NULL,
                source_method TEXT,
                modality TEXT,
                rule_type TEXT,
                head_atom_id INTEGER,
                head_negated INTEGER NOT NULL DEFAULT 0 CHECK (head_negated IN (0, 1)),
                ddl_text TEXT,
                status TEXT NOT NULL CHECK (status IN ('exported', 'skipped', 'error')),
                skip_reason TEXT,
                FOREIGN KEY (export_run_id) REFERENCES ddl_export_runs(id) ON DELETE CASCADE,
                FOREIGN KEY (head_atom_id) REFERENCES ddl_atoms(id),
                UNIQUE (export_run_id, source_rule_id_snapshot, source_branch)
            );
            INSERT INTO ddl_rules_v2(
                id, export_run_id, source_rule_id_snapshot, source_branch,
                source_row_id_snapshot, source_rule_index_snapshot,
                source_fingerprint, source_method, modality, rule_type,
                head_atom_id, head_negated, ddl_text, status, skip_reason
            )
            SELECT
                id, export_run_id, source_rule_id_snapshot, 'then',
                source_row_id_snapshot, source_rule_index_snapshot,
                source_fingerprint, source_method, modality, rule_type,
                head_atom_id, head_negated, ddl_text, status, skip_reason
            FROM ddl_rules;
            DROP TABLE ddl_rules;
            ALTER TABLE ddl_rules_v2 RENAME TO ddl_rules;
            """
        )
    finally:
        con.execute("PRAGMA foreign_keys = ON")

    violations = list(con.execute("PRAGMA foreign_key_check"))
    if violations:
        raise RuntimeError(f"DDL schema migration left foreign-key violations: {violations[:3]}")


def _ensure_export_run_branch_counts(con: sqlite3.Connection) -> None:
    columns = _table_columns(con, "ddl_export_runs")
    for name in (
        "exported_branch_count",
        "skipped_branch_count",
        "error_branch_count",
        "superiority_count",
    ):
        if name not in columns:
            con.execute(
                f"ALTER TABLE ddl_export_runs ADD COLUMN {name} "
                "INTEGER NOT NULL DEFAULT 0"
            )


def initialize_schema(con: sqlite3.Connection) -> None:
    con.executescript(SCHEMA_SQL)
    _ensure_export_run_branch_counts(con)
    _migrate_rules_to_branch_schema(con)
    # Recreate ddl_rules indexes dropped by the table-rebuild migration.
    con.executescript(SCHEMA_SQL)
    con.execute(
        "INSERT INTO ddl_schema_metadata(key, value) VALUES ('schema_version', ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (SCHEMA_VERSION,),
    )
    con.commit()


def _text_field(deontic: dict, key: str) -> str:
    value = deontic.get(key)
    if isinstance(value, dict):
        value = value.get("text")
    return str(value or "").strip()


def _normalize_space(text: str) -> str:
    return " ".join(str(text or "").split()).strip()


def atom_name(text: str) -> tuple[str, str]:
    """Return a deterministic ground ASP atom and its normalized source text."""
    normalized = _normalize_space(text).lower()
    ascii_text = unicodedata.normalize("NFKD", normalized).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "_", ascii_text).strip("_")
    if not slug:
        slug = "statement"
    if slug[0].isdigit():
        slug = "a_" + slug
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:12]
    return f"{slug[:72]}_{digest}", normalized


def _source_payload(row: sqlite3.Row, deontic: dict | None, raw_deontic: str) -> dict:
    if deontic is None:
        semantic = {"raw_deontic": raw_deontic}
    else:
        else_action = _text_field(deontic, "else_action")
        semantic = {
            "agent": _text_field(deontic, "agent"),
            "condition": _text_field(deontic, "condition"),
            "action": _text_field(deontic, "action"),
            "else_action": else_action,
            "modal_type": str(deontic.get("modal_type") or ""),
            "categorical": bool(deontic.get("categorical")),
            "exceptions": [
                {
                    "marker": str(item.get("marker") or ""),
                    "kind": str(item.get("kind") or ""),
                    "effect": str(item.get("effect") or ""),
                    "formalizable": bool(item.get("formalizable")),
                    "condition": _text_field(item, "condition"),
                }
                for item in (deontic.get("exceptions") or [])
                if isinstance(item, dict)
            ],
            "priority_references": [
                {
                    "relation": str(item.get("relation") or ""),
                    "cue": str(item.get("cue") or ""),
                    "reference_text": _normalize_space(
                        item.get("reference_text") or ""
                    ),
                    "stronger_text": _normalize_space(
                        item.get("stronger_text") or ""
                    ),
                    "weaker_text": _normalize_space(
                        item.get("weaker_text") or ""
                    ),
                }
                for item in (deontic.get("priority_references") or [])
                if isinstance(item, dict)
            ],
        }
        # Keep pre-v2 fingerprints stable when the new branch metadata is absent.
        if else_action and "else_condition_negated" in deontic:
            semantic["else_condition_negated"] = bool(
                deontic.get("else_condition_negated")
            )
        if else_action and "else_inherits_normativity" in deontic:
            semantic["else_inherits_normativity"] = deontic.get(
                "else_inherits_normativity"
            )
        if deontic.get("rule_type") == "constitutive":
            semantic.update({
                "rule_type": "constitutive",
                "constitutive_relation": str(
                    deontic.get("constitutive_relation") or ""
                ),
                "definiendum": _text_field(deontic, "definiendum"),
                "definiens": _text_field(deontic, "definiens"),
            })
    return {
        "row_id": row["row_id"],
        "rule_index": row["rule_index"],
        "source_sentence": _normalize_space(row["source_sentence"] or ""),
        "method": row["method"] or "",
        "semantic": semantic,
    }


def source_fingerprint(row: sqlite3.Row, deontic: dict | None, raw_deontic: str) -> str:
    payload = _source_payload(row, deontic, raw_deontic)
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _get_or_create_atom(
    con: sqlite3.Connection,
    export_run_id: int,
    original_text: str,
) -> tuple[int, str]:
    name, normalized = atom_name(original_text)
    row = con.execute(
        "SELECT id, atom_name FROM ddl_atoms "
        "WHERE export_run_id=? AND normalized_text=?",
        (export_run_id, normalized),
    ).fetchone()
    if row:
        return int(row["id"]), str(row["atom_name"])
    cur = con.execute(
        "INSERT INTO ddl_atoms(export_run_id, atom_name, original_text, normalized_text) "
        "VALUES (?, ?, ?, ?)",
        (export_run_id, name, _normalize_space(original_text), normalized),
    )
    return int(cur.lastrowid), name


def _head_text(agent: str, action: str) -> str:
    agent_clean = _normalize_space(agent)
    action_clean = _normalize_space(action)
    if action_clean.lower().startswith(agent_clean.lower() + " "):
        return action_clean
    return f"{agent_clean} {action_clean}".strip()


def _insert_skipped_rule(
    con: sqlite3.Connection,
    export_run_id: int,
    row: sqlite3.Row,
    fingerprint: str,
    modality: str | None,
    reason: str,
    source_branch: str = "then",
    status: str = "skipped",
) -> None:
    con.execute(
        "INSERT INTO ddl_rules("
        "export_run_id, source_rule_id_snapshot, source_branch, source_row_id_snapshot, "
        "source_rule_index_snapshot, source_fingerprint, source_method, modality, "
        "status, skip_reason) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            export_run_id,
            row["id"],
            source_branch,
            row["row_id"],
            row["rule_index"],
            fingerprint,
            row["method"],
            modality,
            status,
            reason,
        ),
    )


def _exception_conditions(deontic: dict) -> tuple[list[str], str | None]:
    """Return formal exception conditions or a conservative skip reason."""
    conditions: list[str] = []
    for item in deontic.get("exceptions") or []:
        if not isinstance(item, dict):
            return [], "invalid_exception_metadata"
        condition = _text_field(item, "condition")
        if not item.get("formalizable") or item.get("effect") != "blocks_rule":
            return [], "unresolved_exception"
        if not condition:
            return [], "missing_exception_condition"
        conditions.append(condition)
    return conditions, None


def _unresolved_priority_reason(deontic: dict) -> str | None:
    for item in deontic.get("priority_references") or []:
        if not isinstance(item, dict):
            return "invalid_priority_metadata"
        if item.get("relation") not in {
            "self_superior_to_reference",
            "self_inferior_to_reference",
        }:
            continue
        if item.get("resolution_status") != "resolved" or not item.get("target_rule_id"):
            return "unresolved_priority_reference"
    return None


def _export_rule_branch(
    con: sqlite3.Connection,
    export_run_id: int,
    row: sqlite3.Row,
    fingerprint: str,
    source_branch: str,
    modality: str,
    agent: str,
    action: str,
    condition: str,
    categorical: bool,
    condition_negated: bool = False,
    exception_conditions: Sequence[str] = (),
) -> str:
    """Store one THEN/ELSE branch and return exported/skipped status."""
    mapping = SUPPORTED_MODALITIES.get(modality)
    if mapping is None:
        reason = "unsupported_modal_type" if modality else "missing_modal_type"
        _insert_skipped_rule(
            con, export_run_id, row, fingerprint, modality or None, reason,
            source_branch=source_branch,
        )
        return "skipped"
    # M2's explicit conditional output is intentionally agent-neutral: its
    # action is already a complete clause (for example, "you must report").
    # Other modalities still require an extracted norm bearer.
    if not agent and modality != "explicit_conditional":
        _insert_skipped_rule(
            con, export_run_id, row, fingerprint, modality, "missing_agent",
            source_branch=source_branch,
        )
        return "skipped"
    if not action:
        _insert_skipped_rule(
            con, export_run_id, row, fingerprint, modality, "missing_action",
            source_branch=source_branch,
        )
        return "skipped"
    if not categorical and not condition:
        reason = "else_without_condition" if source_branch == "else" else "missing_condition"
        _insert_skipped_rule(
            con, export_run_id, row, fingerprint, modality, reason,
            source_branch=source_branch,
        )
        return "skipped"

    rule_predicate, head_negated = mapping
    head_text = action if modality == "explicit_conditional" and not agent else _head_text(agent, action)
    head_atom_id, head_name = _get_or_create_atom(con, export_run_id, head_text)
    label = f"r{export_run_id}_{int(row['id'])}_{source_branch}"
    ddl_head = f"non({head_name})" if head_negated else head_name
    ddl_lines = [f"{rule_predicate}({label}, {ddl_head})."]

    body_specs: list[tuple[int, bool, str]] = []
    if condition:
        body_atom_id, body_name = _get_or_create_atom(con, export_run_id, condition)
        body_literal = f"non({body_name})" if condition_negated else body_name
        ddl_lines.append(f"body({label}, {body_literal}).")
        body_specs.append((body_atom_id, bool(condition_negated), body_name))
    for exception_condition in exception_conditions:
        exception_atom_id, exception_name = _get_or_create_atom(
            con, export_run_id, exception_condition
        )
        ddl_lines.append(f"body({label}, non({exception_name})).")
        body_specs.append((exception_atom_id, True, exception_name))

    cur = con.execute(
        "INSERT INTO ddl_rules("
        "export_run_id, source_rule_id_snapshot, source_branch, "
        "source_row_id_snapshot, source_rule_index_snapshot, source_fingerprint, "
        "source_method, modality, rule_type, head_atom_id, head_negated, ddl_text, status) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'exported')",
        (
            export_run_id,
            row["id"],
            source_branch,
            row["row_id"],
            row["rule_index"],
            fingerprint,
            row["method"],
            modality,
            rule_predicate,
            head_atom_id,
            int(head_negated),
            "\n".join(ddl_lines),
        ),
    )
    for position, (body_atom_id, negated, _) in enumerate(body_specs):
        con.execute(
            "INSERT INTO ddl_rule_body(ddl_rule_id, position, atom_id, negated) "
            "VALUES (?, ?, ?, ?)",
            (int(cur.lastrowid), position, body_atom_id, int(negated)),
        )
    return "exported"


def _export_constitutive_rule(
    con: sqlite3.Connection,
    export_run_id: int,
    row: sqlite3.Row,
    fingerprint: str,
    deontic: dict,
) -> str:
    definiendum = _text_field(deontic, "definiendum")
    definiens = _text_field(deontic, "definiens")
    relation = str(deontic.get("constitutive_relation") or "").strip()
    for value, reason in (
        (definiendum, "missing_definiendum"),
        (definiens, "missing_definiens"),
        (relation, "missing_constitutive_relation"),
    ):
        if not value:
            _insert_skipped_rule(
                con, export_run_id, row, fingerprint, "constitutive", reason
            )
            return "skipped"

    head_atom_id, head_name = _get_or_create_atom(con, export_run_id, definiendum)
    body_atom_id, body_name = _get_or_create_atom(con, export_run_id, definiens)
    label = f"r{export_run_id}_{int(row['id'])}_then"
    ddl_text = "\n".join((
        f"constitutiveRule({label}, {head_name}).",
        f"body({label}, {body_name}).",
    ))
    cur = con.execute(
        "INSERT INTO ddl_rules("
        "export_run_id, source_rule_id_snapshot, source_branch, "
        "source_row_id_snapshot, source_rule_index_snapshot, source_fingerprint, "
        "source_method, modality, rule_type, head_atom_id, head_negated, ddl_text, status) "
        "VALUES (?, ?, 'then', ?, ?, ?, ?, 'constitutive', 'constitutiveRule', "
        "?, 0, ?, 'exported')",
        (
            export_run_id,
            row["id"],
            row["row_id"],
            row["rule_index"],
            fingerprint,
            row["method"],
            head_atom_id,
            ddl_text,
        ),
    )
    con.execute(
        "INSERT INTO ddl_rule_body(ddl_rule_id, position, atom_id, negated) "
        "VALUES (?, 0, ?, 0)",
        (int(cur.lastrowid), body_atom_id),
    )
    return "exported"


def _export_superiority(con: sqlite3.Connection, export_run_id: int) -> int:
    """Map resolved source-rule references to exported THEN-branch DDL rules."""
    count = 0
    references = con.execute(
        "SELECT id, source_rule_id, target_rule_id, priority_key, relation "
        "FROM rule_priority_references "
        "WHERE resolution_status='resolved' AND target_rule_id IS NOT NULL "
        "AND relation IN ('self_superior_to_reference', "
        "'self_inferior_to_reference') ORDER BY id"
    ).fetchall()
    for reference in references:
        source_ddl = con.execute(
            "SELECT id FROM ddl_rules WHERE export_run_id=? "
            "AND source_rule_id_snapshot=? AND source_branch='then' "
            "AND status='exported'",
            (export_run_id, reference["source_rule_id"]),
        ).fetchone()
        target_ddl = con.execute(
            "SELECT id FROM ddl_rules WHERE export_run_id=? "
            "AND source_rule_id_snapshot=? AND source_branch='then' "
            "AND status='exported'",
            (export_run_id, reference["target_rule_id"]),
        ).fetchone()
        if source_ddl is None or target_ddl is None:
            continue
        if reference["relation"] == "self_superior_to_reference":
            superior_id, inferior_id = int(source_ddl["id"]), int(target_ddl["id"])
        else:
            superior_id, inferior_id = int(target_ddl["id"]), int(source_ddl["id"])
        cur = con.execute(
            "INSERT OR IGNORE INTO ddl_superiority("
            "export_run_id, superior_ddl_rule_id, inferior_ddl_rule_id, "
            "source_priority_reference_id_snapshot, source_priority_key, "
            "source_relation) VALUES (?, ?, ?, ?, ?, ?)",
            (
                export_run_id, superior_id, inferior_id, int(reference["id"]),
                reference["priority_key"], reference["relation"],
            ),
        )
        count += int(cur.rowcount == 1)
    return count


def export_rules(
    db_path: str | Path = DEFAULT_DB_PATH,
    asp_path: str | Path | None = DEFAULT_ASP_PATH,
) -> dict:
    """Create a versioned DDL export from the current ``rules`` snapshot."""
    con = connect(db_path)
    export_run_id: int | None = None
    try:
        initialize_schema(con)
        initialize_exception_priority_schema(con)
        rebuild_exception_priority_index(con, initialize=False)
        con.commit()
        options = {
            "supported_modalities": sorted((*SUPPORTED_MODALITIES, "constitutive")),
            "else_semantics": "negated_main_condition",
            "exception_semantics": "explicit_negative_body_literal",
            "unresolved_exceptions": "skip_rule",
            "priority_semantics": "resolved_superior_edges_only",
        }
        cur = con.execute(
            "INSERT INTO ddl_export_runs(started_at, exporter_version, status, options_json) "
            "VALUES (?, ?, 'running', ?)",
            (_utc_now(), EXPORTER_VERSION, json.dumps(options, sort_keys=True)),
        )
        export_run_id = int(cur.lastrowid)
        con.commit()

        rows = con.execute(
            "SELECT id, row_id, rule_index, source_sentence, deontic, method, rule_text "
            "FROM rules ORDER BY id"
        ).fetchall()
        fingerprints: list[str] = []
        exported = skipped = errors = 0
        exported_branches = skipped_branches = error_branches = 0

        con.execute("BEGIN IMMEDIATE")
        for row in rows:
            raw_deontic = row["deontic"] or ""
            try:
                deontic = json.loads(raw_deontic)
                if not isinstance(deontic, dict):
                    raise ValueError("deontic JSON is not an object")
            except (json.JSONDecodeError, ValueError) as exc:
                fingerprint = source_fingerprint(row, None, raw_deontic)
                fingerprints.append(fingerprint)
                _insert_skipped_rule(
                    con,
                    export_run_id,
                    row,
                    fingerprint,
                    None,
                    f"invalid_deontic_json: {exc}",
                    status="error",
                )
                errors += 1
                error_branches += 1
                continue

            fingerprint = source_fingerprint(row, deontic, raw_deontic)
            fingerprints.append(fingerprint)
            modality = str(deontic.get("modal_type") or "").strip().lower()
            if (deontic.get("rule_type") == "constitutive"
                    or modality == "constitutive"):
                branch_statuses = [
                    _export_constitutive_rule(
                        con, export_run_id, row, fingerprint, deontic
                    )
                ]
                exported_branches += branch_statuses.count("exported")
                skipped_branches += branch_statuses.count("skipped")
                if "exported" in branch_statuses:
                    exported += 1
                else:
                    skipped += 1
                continue
            agent = _text_field(deontic, "agent")
            condition = _text_field(deontic, "condition")
            categorical = bool(deontic.get("categorical"))
            exception_conditions, exception_reason = _exception_conditions(deontic)
            priority_reason = _unresolved_priority_reason(deontic)
            blocking_reason = exception_reason or priority_reason
            if blocking_reason:
                _insert_skipped_rule(
                    con,
                    export_run_id,
                    row,
                    fingerprint,
                    modality or None,
                    blocking_reason,
                    source_branch="then",
                )
                branch_statuses = ["skipped"]
            else:
                branch_statuses = [
                    _export_rule_branch(
                        con,
                        export_run_id,
                        row,
                        fingerprint,
                        "then",
                        modality,
                        agent,
                        _text_field(deontic, "action"),
                        condition,
                        categorical,
                        exception_conditions=exception_conditions,
                    )
                ]

            else_action = _text_field(deontic, "else_action")
            if else_action:
                if blocking_reason:
                    _insert_skipped_rule(
                        con,
                        export_run_id,
                        row,
                        fingerprint,
                        modality or None,
                        blocking_reason,
                        source_branch="else",
                    )
                    branch_statuses.append("skipped")
                elif deontic.get("else_inherits_normativity") is False:
                    _insert_skipped_rule(
                        con,
                        export_run_id,
                        row,
                        fingerprint,
                        modality or None,
                        "independent_else_modality_not_supported",
                        source_branch="else",
                    )
                    branch_statuses.append("skipped")
                elif deontic.get("else_condition_negated") is False:
                    _insert_skipped_rule(
                        con,
                        export_run_id,
                        row,
                        fingerprint,
                        modality or None,
                        "else_condition_not_negated",
                        source_branch="else",
                    )
                    branch_statuses.append("skipped")
                else:
                    branch_statuses.append(
                        _export_rule_branch(
                            con,
                            export_run_id,
                            row,
                            fingerprint,
                            "else",
                            modality,
                            agent,
                            else_action,
                            condition,
                            False,
                            condition_negated=True,
                            exception_conditions=exception_conditions,
                        )
                    )

            exported_branches += branch_statuses.count("exported")
            skipped_branches += branch_statuses.count("skipped")
            error_branches += branch_statuses.count("error")
            if "exported" in branch_statuses:
                exported += 1
            elif "error" in branch_statuses:
                errors += 1
            else:
                skipped += 1

        superiority_count = _export_superiority(con, export_run_id)
        signature_input = "\n".join(sorted(fingerprints)).encode("ascii")
        source_signature = hashlib.sha256(signature_input).hexdigest()
        con.execute(
            "UPDATE ddl_export_runs SET completed_at=?, source_signature=?, "
            "source_rule_count=?, exported_rule_count=?, skipped_rule_count=?, "
            "error_rule_count=?, exported_branch_count=?, skipped_branch_count=?, "
            "error_branch_count=?, superiority_count=?, status='completed' WHERE id=?",
            (
                _utc_now(),
                source_signature,
                len(rows),
                exported,
                skipped,
                errors,
                exported_branches,
                skipped_branches,
                error_branches,
                superiority_count,
                export_run_id,
            ),
        )
        con.commit()

        if asp_path is not None:
            write_asp_file(con, export_run_id, asp_path)

        return {
            "export_run_id": export_run_id,
            "source_signature": source_signature,
            "source_rule_count": len(rows),
            "exported_rule_count": exported,
            "skipped_rule_count": skipped,
            "error_rule_count": errors,
            "exported_branch_count": exported_branches,
            "skipped_branch_count": skipped_branches,
            "error_branch_count": error_branches,
            "superiority_count": superiority_count,
            "asp_path": str(asp_path) if asp_path is not None else None,
        }
    except Exception as exc:
        con.rollback()
        if export_run_id is not None:
            con.execute(
                "UPDATE ddl_export_runs SET completed_at=?, status='failed', error_message=? "
                "WHERE id=?",
                (_utc_now(), str(exc)[:1000], export_run_id),
            )
            con.commit()
        raise
    finally:
        con.close()


def write_asp_file(
    con: sqlite3.Connection,
    export_run_id: int,
    asp_path: str | Path,
) -> None:
    target = Path(asp_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    run = con.execute(
        "SELECT * FROM ddl_export_runs WHERE id=?", (export_run_id,)
    ).fetchone()
    if run is None:
        raise ValueError(f"Unknown DDL export run: {export_run_id}")

    lines = [
        "% Generated DDL prototype input for the CLINGO implementation.",
        f"% export_run_id={export_run_id}",
        f"% source_signature={run['source_signature']}",
        "% Propositional atoms preserve source text through ddl_atoms.",
        "",
    ]
    for atom in con.execute(
        "SELECT atom_name FROM ddl_atoms WHERE export_run_id=? ORDER BY atom_name",
        (export_run_id,),
    ):
        lines.append(f"atom({atom['atom_name']}).")
    lines.append("")
    for rule in con.execute(
        "SELECT source_rule_id_snapshot, source_branch, source_fingerprint, ddl_text "
        "FROM ddl_rules WHERE export_run_id=? AND status='exported' ORDER BY id",
        (export_run_id,),
    ):
        lines.append(
            f"% source_rule_id={rule['source_rule_id_snapshot']} "
            f"branch={rule['source_branch']} "
            f"fingerprint={rule['source_fingerprint']}"
        )
        lines.extend(str(rule["ddl_text"]).splitlines())
    superiority_rows = con.execute(
        "SELECT s.source_priority_key, "
        "sup.source_rule_id_snapshot AS superior_source_id, "
        "sup.source_branch AS superior_branch, "
        "inf.source_rule_id_snapshot AS inferior_source_id, "
        "inf.source_branch AS inferior_branch "
        "FROM ddl_superiority s "
        "JOIN ddl_rules sup ON sup.id=s.superior_ddl_rule_id "
        "JOIN ddl_rules inf ON inf.id=s.inferior_ddl_rule_id "
        "WHERE s.export_run_id=? ORDER BY s.id",
        (export_run_id,),
    ).fetchall()
    if superiority_rows:
        lines.append("")
        lines.append("% Explicitly resolved rule priorities.")
    for edge in superiority_rows:
        superior_label = (
            f"r{export_run_id}_{edge['superior_source_id']}_"
            f"{edge['superior_branch']}"
        )
        inferior_label = (
            f"r{export_run_id}_{edge['inferior_source_id']}_"
            f"{edge['inferior_branch']}"
        )
        lines.append(f"% priority_key={edge['source_priority_key']}")
        lines.append(f"superior({superior_label}, {inferior_label}).")
    target.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def create_reasoning_run(
    db_path: str | Path,
    export_run_id: int,
    engine: str = "clingo-ddl",
    engine_version: str | None = None,
    notes: str | None = None,
) -> int:
    con = connect(db_path)
    try:
        initialize_schema(con)
        run = con.execute(
            "SELECT status FROM ddl_export_runs WHERE id=?", (export_run_id,)
        ).fetchone()
        if run is None or run["status"] != "completed":
            raise ValueError("Reasoning requires a completed DDL export run")
        cur = con.execute(
            "INSERT INTO ddl_reasoning_runs("
            "export_run_id, started_at, engine, engine_version, status, notes) "
            "VALUES (?, ?, ?, ?, 'running', ?)",
            (export_run_id, _utc_now(), engine, engine_version, notes),
        )
        con.commit()
        return int(cur.lastrowid)
    finally:
        con.close()


def add_reasoning_fact(
    db_path: str | Path,
    reasoning_run_id: int,
    fact_text: str,
    negated: bool = False,
    source_text: str | None = None,
) -> int:
    con = connect(db_path)
    try:
        initialize_schema(con)
        run = con.execute(
            "SELECT export_run_id, status FROM ddl_reasoning_runs WHERE id=?",
            (reasoning_run_id,),
        ).fetchone()
        if run is None or run["status"] != "running":
            raise ValueError("Facts can only be added to a running reasoning run")
        atom_id, _ = _get_or_create_atom(con, int(run["export_run_id"]), fact_text)
        cur = con.execute(
            "INSERT OR IGNORE INTO ddl_facts("
            "reasoning_run_id, atom_id, negated, source_text) VALUES (?, ?, ?, ?)",
            (reasoning_run_id, atom_id, int(negated), source_text),
        )
        if cur.rowcount == 1:
            fact_id = int(cur.lastrowid)
        else:
            fact_id = int(
                con.execute(
                    "SELECT id FROM ddl_facts WHERE reasoning_run_id=? "
                    "AND atom_id=? AND negated=?",
                    (reasoning_run_id, atom_id, int(negated)),
                ).fetchone()["id"]
            )
        con.commit()
        return fact_id
    finally:
        con.close()


def record_reasoning_conclusion(
    db_path: str | Path,
    reasoning_run_id: int,
    conclusion_text: str,
    modality: str,
    negated: bool = False,
    raw_output: str | None = None,
    supporting_ddl_rule_ids: Sequence[int] = (),
) -> int:
    con = connect(db_path)
    try:
        initialize_schema(con)
        run = con.execute(
            "SELECT export_run_id, status FROM ddl_reasoning_runs WHERE id=?",
            (reasoning_run_id,),
        ).fetchone()
        if run is None or run["status"] != "running":
            raise ValueError("Conclusions can only be added to a running reasoning run")
        export_run_id = int(run["export_run_id"])
        atom_id, _ = _get_or_create_atom(con, export_run_id, conclusion_text)
        cur = con.execute(
            "INSERT OR IGNORE INTO ddl_conclusions("
            "reasoning_run_id, atom_id, modality, negated, raw_output) "
            "VALUES (?, ?, ?, ?, ?)",
            (reasoning_run_id, atom_id, modality, int(negated), raw_output),
        )
        if cur.rowcount == 1:
            conclusion_id = int(cur.lastrowid)
        else:
            conclusion_id = int(
                con.execute(
                    "SELECT id FROM ddl_conclusions WHERE reasoning_run_id=? AND atom_id=? "
                    "AND modality=? AND negated=? AND conclusion_status='derived'",
                    (reasoning_run_id, atom_id, modality, int(negated)),
                ).fetchone()["id"]
            )

        for ddl_rule_id in supporting_ddl_rule_ids:
            valid = con.execute(
                "SELECT 1 FROM ddl_rules WHERE id=? AND export_run_id=?",
                (ddl_rule_id, export_run_id),
            ).fetchone()
            if valid is None:
                raise ValueError(
                    f"DDL rule {ddl_rule_id} does not belong to export {export_run_id}"
                )
            con.execute(
                "INSERT OR IGNORE INTO ddl_conclusion_support(conclusion_id, ddl_rule_id) "
                "VALUES (?, ?)",
                (conclusion_id, ddl_rule_id),
            )
        con.commit()
        return conclusion_id
    finally:
        con.close()


def finish_reasoning_run(
    db_path: str | Path,
    reasoning_run_id: int,
    status: str = "completed",
    error_message: str | None = None,
) -> None:
    if status not in {"completed", "failed"}:
        raise ValueError("Reasoning run status must be 'completed' or 'failed'")
    con = connect(db_path)
    try:
        initialize_schema(con)
        facts = con.execute(
            "SELECT a.atom_name, f.negated FROM ddl_facts f "
            "JOIN ddl_atoms a ON a.id=f.atom_id WHERE f.reasoning_run_id=? "
            "ORDER BY a.atom_name, f.negated",
            (reasoning_run_id,),
        ).fetchall()
        signature_data = "\n".join(
            f"{int(row['negated'])}:{row['atom_name']}" for row in facts
        )
        input_signature = hashlib.sha256(signature_data.encode("utf-8")).hexdigest()
        cur = con.execute(
            "UPDATE ddl_reasoning_runs SET completed_at=?, input_signature=?, status=?, "
            "error_message=? WHERE id=? AND status='running'",
            (_utc_now(), input_signature, status, error_message, reasoning_run_id),
        )
        if cur.rowcount != 1:
            raise ValueError("Unknown or already finished reasoning run")
        con.commit()
    finally:
        con.close()


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Export rules.sqlite to a versioned DDL prototype")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--asp", type=Path, default=DEFAULT_ASP_PATH)
    parser.add_argument(
        "--no-asp", action="store_true", help="Store the export in SQLite without writing rules.asp"
    )
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    result = export_rules(args.db, None if args.no_asp else args.asp)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
