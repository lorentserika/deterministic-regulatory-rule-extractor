"""Deterministic cross-checks inspired by LexDeMod and Dragoni et al.

This module does not claim to reproduce either research system.  LexDeMod is
used at the level supported by its published task definition: an explicit
agent, a deontic category, and a trigger span.  The Dragoni-inspired check
combines an ontology branch, a syntactic preservation branch, and a logical
predicate/argument branch.  Stanza constituency evidence can be enabled for
conditional rules, but no cross-check rewrites an extracted rule.
"""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any

CROSSCHECK_VERSION = "1.2"
LEXDEMOD_COMPAT_VERSION = "1.2"
DRAGONI_INSPIRED_VERSION = "1.2"

_OUR_TO_LEXDEMOD = {
    "obligation": {"obligation"},
    "permission": {"permission", "entitlement"},
    "prohibition": {"prohibition"},
    "exemption": {"no_obligation"},
}

_LEXDEMOD_PATTERNS = {
    "no_entitlement": (
        r"\b(?:has|have)\s+no\s+right\s+to\b",
        r"\b(?:is|are)\s+not\s+entitled\s+to\b",
        r"\bwaives?\s+(?:all\s+)?rights?\s+to\b",
    ),
    "no_obligation": (
        r"\b(?:is|are|was|were)\s+not\s+(?:required|obligated|liable)\s+to\b",
        r"\b(?:has|have)\s+no\s+(?:obligation|duty|liability)\s+to\b",
        r"\bneed(?:s)?\s+not\b",
        r"\b(?:is|are)\s+exempt\s+from\b",
        r"\b(?:is|are)\s+not\s+subject\s+to\b",
    ),
    "prohibition": (
        r"\bmust\s+not\b", r"\bshall\s+not\b", r"\bmay\s+not\b",
        r"\b(?:is|are)\s+(?:strictly\s+)?prohibited\s+from\b",
        r"\b(?:is|are)\s+not\s+(?:allowed|permitted)\s+to\b",
        r"\b(?:prohibits?|forbids?|bans?|bars?)\b",
    ),
    "obligation": (
        r"\bmust\b", r"\bshall\b", r"\b(?:has|have)\s+to\b",
        r"\bneed(?:s)?\s+to\b",
        r"\b(?:is|are)\s+(?:required|obligated)\s+to\b",
        r"\b(?:is|are)\s+responsible\s+for\b",
        r"\b(?:requires?|mandates?|obliges?|obligates?|compels?|demands?)\b",
        r"\bagrees?\s+to\b", r"\bundertakes?\s+to\b",
    ),
    "entitlement": (
        r"\b(?:is|are)\s+entitled\s+to\b",
        r"\b(?:has|have)\s+the\s+right\s+to\b",
    ),
    "permission": (
        r"\bmay\b",
        r"\b(?:is|are)\s+(?:allowed|permitted|authorized|eligible)\s+to\b",
        r"\b(?:permits?|allows?|authorizes?|authorises?)\b",
    ),
}

_STATUS_RANK = {"not_applicable": 0, "pass": 1, "review": 2, "fail": 3}
_CONDITION_RE = re.compile(
    r"\b(if|when|whenever|unless|provided\s+that|in\s+the\s+event\s+that|"
    r"once|where|until|after|before|as\s+long\s+as|so\s+long\s+as|in\s+case)\b",
    re.IGNORECASE,
)


def _entry_text(deontic: dict, key: str) -> str:
    value = deontic.get(key)
    if isinstance(value, dict):
        return str(value.get("text") or "").strip()
    return str(value or "").strip()


def _units(value: Any) -> list[str]:
    return re.findall(r"[a-z0-9]+", str(value or "").casefold())


def _coverage(left: str, right: str) -> float:
    left_units = set(_units(left))
    if not left_units:
        return 1.0 if not _units(right) else 0.0
    return len(left_units.intersection(_units(right))) / len(left_units)


def _find_triggers(text: str) -> list[dict]:
    candidates = []
    for label, patterns in _LEXDEMOD_PATTERNS.items():
        for pattern in patterns:
            for match in re.finditer(pattern, text, flags=re.IGNORECASE):
                candidates.append({
                    "label": label,
                    "text": match.group(0),
                    "start": match.start(),
                    "end": match.end(),
                })
    candidates.sort(key=lambda item: (item["start"], -(item["end"] - item["start"])))
    accepted = []
    for candidate in candidates:
        if any(
            candidate["start"] >= item["start"]
            and candidate["end"] <= item["end"]
            for item in accepted
        ):
            continue
        accepted.append(candidate)
    return accepted


def lexdemod_crosscheck(
    source_sentence: str,
    deontic: dict,
    semantic_evidence: dict | None = None,
    method: str = "",
) -> dict:
    """Check agent, deontic category, and trigger-span consistency."""
    modal_type = str(deontic.get("modal_type") or "").casefold()
    expected = _OUR_TO_LEXDEMOD.get(modal_type)
    semantic_evidence = semantic_evidence or {}
    risk_flags = set(map(str, semantic_evidence.get("flags") or []))
    method = str(method or "")
    if method in {"operational_signal", "heading_conditional"}:
        return {
            "version": LEXDEMOD_COMPAT_VERSION,
            "status": "not_applicable",
            "expected_labels": [],
            "detected_triggers": [],
            "issues": ["implicit_or_cross_sentence_normativity"],
            "reason": "LexDeMod requires an explicit in-sentence agent and trigger",
        }
    if not expected:
        return {
            "version": LEXDEMOD_COMPAT_VERSION,
            "status": "not_applicable",
            "expected_labels": [],
            "detected_triggers": [],
            "issues": ["unsupported_deontic_category"],
            "reason": f"{modal_type or 'empty'} is outside the LexDeMod-compatible mapping",
        }

    triggers = _find_triggers(source_sentence)
    modal_text = _entry_text(deontic, "modal")
    modal_triggers = _find_triggers(modal_text) if modal_text else []
    decisive = modal_triggers or triggers
    detected_labels = {item["label"] for item in decisive}
    matching = detected_labels.intersection(expected)
    conflicting = detected_labels.difference(expected)
    issues = []

    agent = _entry_text(deontic, "agent")
    agent_present = bool(agent)
    agent_grounded = bool(agent and _coverage(agent, source_sentence) >= 0.95)
    if not agent_present:
        issues.append("explicit_agent_missing")
    elif not agent_grounded:
        issues.append("agent_not_grounded_in_source")

    if not decisive:
        issues.append("deontic_trigger_unresolved")
    elif not matching:
        issues.append("deontic_type_trigger_conflict")
    elif conflicting:
        issues.append("multiple_deontic_forces")
    if "epistemic_may_risk" in risk_flags:
        issues.append("agent_specific_none_or_epistemic_reading")
    elif ({"normative_trigger_absent", "non_normative_risk"}
          & set(risk_flags)):
        # ``non_normative_risk`` is retained as a read-only alias for databases
        # created before risk schema 2.3.
        issues.append("normative_trigger_absent")
    elif "ambiguous_normative_trigger" in risk_flags:
        issues.append("context_dependent_normative_trigger")

    if ("agent_not_grounded_in_source" in issues
            or "deontic_type_trigger_conflict" in issues
            or "agent_specific_none_or_epistemic_reading" in issues):
        status = "fail"
    elif issues:
        status = "review"
    else:
        status = "pass"

    return {
        "version": LEXDEMOD_COMPAT_VERSION,
        "status": status,
        "expected_labels": sorted(expected),
        "detected_labels": sorted(detected_labels),
        "detected_triggers": triggers,
        "modal_trigger_evidence": modal_triggers,
        "agent": agent,
        "agent_explicit": agent_present,
        "agent_grounded": agent_grounded,
        "issues": issues,
        "reason": (
            "agent, deontic category, and trigger span agree"
            if status == "pass" else "; ".join(issues)
        ),
    }


def _constituency_evidence(source_sentence: str, deontic: dict) -> dict:
    condition = _entry_text(deontic, "condition")
    try:
        from stanza_clauses import conditional_conditions, get_nlp
        # ``conditional_conditions`` is deliberately fail-soft for extraction.
        # Probe the pipeline here so an unavailable parser is not misreported as
        # evidence that the sentence contains no SBAR.
        get_nlp()
        clauses = [dict(item) for item in conditional_conditions(source_sentence)]
    except Exception as exc:  # optional neural parser must not break extraction
        return {"status": "unavailable", "error": type(exc).__name__, "clauses": []}
    if not clauses:
        return {"status": "absent", "clauses": [], "best_condition_coverage": 0.0}
    coverages = [_coverage(condition, item.get("text", "")) for item in clauses]
    return {
        "status": "parsed",
        "clauses": clauses,
        "best_condition_coverage": round(max(coverages, default=0.0), 4),
    }


def dragoni_crosscheck(
    source_sentence: str,
    deontic: dict,
    semantic_evidence: dict | None,
    lexdemod_evidence: dict,
    use_constituency: bool = False,
    method: str = "",
) -> dict:
    """Merge ontology, syntactic, and predicate/argument verification branches."""
    semantic_evidence = semantic_evidence or {}
    comparison = semantic_evidence.get("comparison") or {}
    fields = comparison.get("fields") or {}
    condition = _entry_text(deontic, "condition")
    has_condition_signal = bool(condition or _CONDITION_RE.search(source_sentence))

    syntax_names = ("condition", "agent", "negation")
    logic_names = ("action_predicate", "entities", "numbers", "quantifiers")
    syntax_states = {name: (fields.get(name) or {}).get("status", "unresolved")
                     for name in syntax_names}
    logic_states = {name: (fields.get(name) or {}).get("status", "unresolved")
                    for name in logic_names}
    issues = []
    failures = set(comparison.get("failures") or [])
    unresolved = set(comparison.get("unresolved") or [])

    if method == "operational_signal":
        # The extractor deliberately supplies the implicit imperative subject
        # "you".  It is not expected to occur as a source span.
        syntax_states["agent"] = "not_applicable"
        failures.discard("agent")
        unresolved.discard("agent")

    for name, state in {**syntax_states, **logic_states}.items():
        if state in {"missing", "changed"}:
            issues.append(f"{name}_not_preserved")
        elif state == "unresolved":
            issues.append(f"{name}_unresolved")

    constituency = {"status": "not_run", "clauses": []}
    if use_constituency and has_condition_signal and len(source_sentence) <= 1200:
        constituency = _constituency_evidence(source_sentence, deontic)
        if constituency["status"] == "parsed":
            coverage = float(constituency.get("best_condition_coverage") or 0.0)
            if condition and coverage < 0.65:
                issues.append("condition_not_aligned_with_sbar")
            if not condition:
                issues.append("sbar_condition_missing_from_rule")
        elif condition:
            issues.append("constituency_condition_unresolved")
    elif use_constituency and len(source_sentence) > 1200:
        issues.append("constituency_skipped_long_source")

    hard = bool(failures or any(
        issue.endswith("_not_preserved")
        or issue in {"condition_not_aligned_with_sbar", "sbar_condition_missing_from_rule"}
        for issue in issues
    ))
    ontology_status = lexdemod_evidence.get("status", "not_applicable")
    if ontology_status == "fail":
        hard = True
        issues.append("ontology_branch_conflict")
    elif ontology_status == "review":
        issues.append("ontology_branch_unresolved")

    if hard:
        status = "fail"
    elif unresolved or issues:
        status = "review"
    elif comparison.get("status") == "pass" or ontology_status == "pass":
        status = "pass"
    else:
        status = "not_applicable"

    return {
        "version": DRAGONI_INSPIRED_VERSION,
        "status": status,
        "implementation_scope": (
            "ontology + stored dependency syntax + canonical predicate/argument "
            "comparison + optional Stanza SBAR evidence; no CCG/Boxer"
        ),
        "branches": {
            "ontology": {
                "status": ontology_status,
                "issues": lexdemod_evidence.get("issues") or [],
            },
            "syntax": {"fields": syntax_states},
            "logical": {"fields": logic_states},
            "constituency": constituency,
        },
        "issues": sorted(set(issues)),
        "reason": (
            "ontology, syntax, and predicate/argument branches agree"
            if status == "pass" else "; ".join(sorted(set(issues)))
        ),
    }


def evaluate_deontic_crosschecks(
    source_sentence: str,
    deontic: dict,
    semantic_evidence: dict | None = None,
    use_constituency: bool = False,
    method: str = "",
) -> dict:
    lexdemod = lexdemod_crosscheck(
        source_sentence, deontic, semantic_evidence=semantic_evidence,
        method=method,
    )
    dragoni = dragoni_crosscheck(
        source_sentence, deontic, semantic_evidence, lexdemod,
        use_constituency=use_constituency, method=method,
    )
    applicable = [item["status"] for item in (lexdemod, dragoni)
                  if item["status"] != "not_applicable"]
    combined = (max(applicable, key=lambda status: _STATUS_RANK[status])
                if applicable else "not_applicable")
    return {
        "version": CROSSCHECK_VERSION,
        "status": combined,
        "lexdemod": lexdemod,
        "dragoni": dragoni,
        "automatic_rewrite_allowed": False,
    }


CROSSCHECK_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS rule_deontic_crosschecks (
    rule_id INTEGER PRIMARY KEY,
    crosscheck_version TEXT NOT NULL,
    combined_status TEXT NOT NULL,
    lexdemod_status TEXT NOT NULL,
    dragoni_status TEXT NOT NULL,
    crosschecks_json TEXT NOT NULL,
    FOREIGN KEY (rule_id) REFERENCES rules(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_rule_deontic_crosschecks_status
    ON rule_deontic_crosschecks(combined_status, lexdemod_status, dragoni_status);
"""


def initialize_crosscheck_schema(con: sqlite3.Connection) -> None:
    con.executescript(CROSSCHECK_SCHEMA_SQL)


def rebuild_crosscheck_index(con: sqlite3.Connection, initialize: bool = True) -> dict:
    if initialize:
        initialize_crosscheck_schema(con)
    con.execute("DELETE FROM rule_deontic_crosschecks")
    counts = {"pass": 0, "review": 0, "fail": 0, "not_applicable": 0, "indexed": 0}
    for rule_id, raw in con.execute("SELECT id, deontic FROM rules ORDER BY id"):
        try:
            deontic = json.loads(raw or "{}")
        except (json.JSONDecodeError, TypeError):
            continue
        value = deontic.get("deontic_crosschecks") if isinstance(deontic, dict) else None
        if not isinstance(value, dict):
            continue
        combined = str(value.get("status") or "review")
        lex_status = str((value.get("lexdemod") or {}).get("status") or "not_applicable")
        dragoni_status = str((value.get("dragoni") or {}).get("status") or "not_applicable")
        con.execute(
            "INSERT INTO rule_deontic_crosschecks(rule_id, crosscheck_version, "
            "combined_status, lexdemod_status, dragoni_status, crosschecks_json) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (rule_id, str(value.get("version") or CROSSCHECK_VERSION), combined,
             lex_status, dragoni_status, json.dumps(value, ensure_ascii=False)),
        )
        counts.setdefault(combined, 0)
        counts[combined] += 1
        counts["indexed"] += 1
    return counts
