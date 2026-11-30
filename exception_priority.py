"""Structured exception and rule-priority metadata for extracted rules.

The module deliberately separates three decisions:

* locating an explicit exception or priority cue in source text;
* deciding whether an exception is safe to formalize;
* resolving a textual priority reference to another extracted rule.

An unresolved reference is preserved for review but is never converted into a
DDL superiority edge.  This keeps extraction deterministic and prevents a
textual section reference from being mistaken for a local rule identifier.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from copy import deepcopy
from typing import Any


EXCEPTION_SEMANTICS_VERSION = "1.0"


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS exception_priority_schema_metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rule_exceptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_rule_id INTEGER NOT NULL,
    exception_index INTEGER NOT NULL,
    exception_key TEXT NOT NULL,
    marker TEXT NOT NULL,
    exception_kind TEXT NOT NULL,
    effect TEXT NOT NULL,
    formalizable INTEGER NOT NULL CHECK (formalizable IN (0, 1)),
    applies_to TEXT NOT NULL,
    condition_text TEXT,
    source_start INTEGER,
    source_end INTEGER,
    source_location TEXT,
    evidence_json TEXT NOT NULL DEFAULT '{}',
    FOREIGN KEY (source_rule_id) REFERENCES rules(id) ON DELETE CASCADE,
    UNIQUE (source_rule_id, exception_index),
    UNIQUE (source_rule_id, exception_key)
);

CREATE TABLE IF NOT EXISTS rule_priority_references (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_rule_id INTEGER NOT NULL,
    priority_index INTEGER NOT NULL,
    priority_key TEXT NOT NULL,
    relation TEXT NOT NULL,
    cue TEXT NOT NULL,
    reference_text TEXT,
    stronger_text TEXT,
    weaker_text TEXT,
    target_rule_id INTEGER,
    resolution_status TEXT NOT NULL,
    resolution_method TEXT,
    resolution_score REAL,
    evidence_json TEXT NOT NULL DEFAULT '{}',
    FOREIGN KEY (source_rule_id) REFERENCES rules(id) ON DELETE CASCADE,
    FOREIGN KEY (target_rule_id) REFERENCES rules(id) ON DELETE SET NULL,
    UNIQUE (source_rule_id, priority_index),
    UNIQUE (source_rule_id, priority_key)
);

CREATE INDEX IF NOT EXISTS idx_rule_exceptions_rule
    ON rule_exceptions(source_rule_id);
CREATE INDEX IF NOT EXISTS idx_rule_exceptions_formalizable
    ON rule_exceptions(formalizable, exception_kind);
CREATE INDEX IF NOT EXISTS idx_rule_priority_source
    ON rule_priority_references(source_rule_id);
CREATE INDEX IF NOT EXISTS idx_rule_priority_target
    ON rule_priority_references(target_rule_id);
CREATE INDEX IF NOT EXISTS idx_rule_priority_resolution
    ON rule_priority_references(resolution_status, relation);
"""


_PREPOSED_EXCEPTION_RE = re.compile(
    r"^\s*(?P<marker>unless|except\s+(?:when|where|if|in|under|for))\s+"
    r"(?P<condition>[^,;]+?)\s*[,;]\s*",
    re.IGNORECASE,
)
_PREPOSED_REFERENCE_EXCEPTION_RE = re.compile(
    r"^\s*(?P<marker>except\s+as)\s+(?P<condition>[^,;]+?)\s*[,;]\s*",
    re.IGNORECASE,
)
_FIXED_PREPOSED_UNLESS_RE = re.compile(
    r"^\s*(?P<marker>unless)\s+(?P<condition>otherwise\s+"
    r"(?:noted|specified|provided))\b(?:\s*,\s*|\s+)",
    re.IGNORECASE,
)
_POSTPOSED_EXCEPTION_RE = re.compile(
    r"(?P<separator>\s*[,;]\s*|\s+)"
    r"(?P<marker>unless|except\s+(?:when|where|if|for))\s+"
    r"(?P<condition>.+?)\s*[.!?]?\s*$",
    re.IGNORECASE,
)
_POSTPOSED_EXCEPT_THAT_RE = re.compile(
    r"(?P<separator>\s*[,;]\s*|\s+)except\s+that\s+"
    r"(?P<condition>.+?)\s*[.!?]?\s*$",
    re.IGNORECASE,
)
_POSTPOSED_EXCEPT_AS_RE = re.compile(
    r"(?P<separator>\s*[,;]\s*|\s+)except\s+as\s+"
    r"(?P<condition>.+?)\s*[.!?]?\s*$",
    re.IGNORECASE,
)
_UNSPECIFIED_EXCEPTION_RE = re.compile(
    r"(?P<separator>\s*[,;]\s*|\s+)"
    r"(?P<clause>with\s+(?:certain|limited|the following)\s+exceptions?)"
    r"\s*[.!?]?\s*$",
    re.IGNORECASE,
)

_PREPOSED_PRIORITY_RE = re.compile(
    r"^\s*(?P<cue>notwithstanding|subject\s+to)\s+"
    r"(?P<reference>[^,;]+?)\s*[,;]\s*",
    re.IGNORECASE,
)
_POSTPOSED_PRIORITY_RE = re.compile(
    r"(?P<separator>\s*[,;]\s*|\s+)"
    r"(?P<cue>notwithstanding)\s+(?P<reference>.+?)\s*[.!?]?\s*$",
    re.IGNORECASE,
)
_POSTPOSED_SUBJECT_TO_RE = re.compile(
    r"(?P<separator>\s*[,;]\s*)subject\s+to\s+"
    r"(?P<reference>.+?)\s*[.!?]?\s*$",
    re.IGNORECASE,
)

_SUPERSEDE_RE = re.compile(
    r"(?P<stronger>[A-Z][^.;]{1,180}?)\s+"
    r"(?:(?:shall|must|should|will|may)\s+"
    r"(?P<modal_cue>supersede|prevail\s+over|take\s+precedence\s+over)"
    r"|(?P<finite_cue>supersedes|prevails\s+over|takes\s+precedence\s+over))\s+"
    r"(?P<weaker>[^.;]{2,220})",
    re.IGNORECASE,
)
_TAKE_PRECEDENCE_RE = re.compile(
    r"(?P<stronger>[^,;.]{2,180}?)\s+"
    r"(?:shall|must|should|will|may)\s+take\s+precedence\b",
    re.IGNORECASE,
)

_REFERENCE_STOPWORDS = {
    "a", "an", "and", "as", "at", "be", "by", "for", "from", "in",
    "is", "of", "on", "or", "otherwise", "provided", "rule", "section",
    "that", "the", "this", "to", "under", "when", "where", "with",
}
_EXTERNAL_LEGAL_REFERENCE_RE = re.compile(
    r"\b(?:cfr|section|subsection|paragraph|subparagraph|part|subpart|"
    r"chapter|subchapter|provision|appendix)\b",
    re.IGNORECASE,
)


def _normalize_space(value: Any) -> str:
    return " ".join(str(value or "").split()).strip()


def _text_value(value: Any) -> str:
    if isinstance(value, dict):
        value = value.get("text")
    return _normalize_space(value)


def _stable_key(prefix: str, *parts: Any) -> str:
    material = "|".join(_normalize_space(part).casefold() for part in parts)
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]
    return f"{prefix}_{digest}"


def _trim_base(text: str, start: int) -> str:
    return text[:start].rstrip(" ,;")


def _source_offsets(source: str, raw_clause: str) -> tuple[int | None, int | None]:
    if not source or not raw_clause:
        return None, None
    start = source.casefold().find(raw_clause.casefold())
    if start < 0:
        return None, None
    return start, start + len(raw_clause)


def _exception(
    marker: str,
    condition: str,
    kind: str,
    effect: str,
    formalizable: bool,
    raw_clause: str,
    source: str,
    location: str,
) -> dict:
    marker = _normalize_space(marker).lower()
    condition = _normalize_space(condition).rstrip(".,; ")
    raw_clause = _normalize_space(raw_clause).rstrip(".,; ")
    start, end = _source_offsets(source, raw_clause)
    key = _stable_key("exc", marker, condition, kind, start)
    return {
        "exception_id": key,
        "marker": marker,
        "kind": kind,
        "effect": effect,
        "formalizable": bool(formalizable),
        "applies_to": "rule",
        "condition": condition,
        "raw_clause": raw_clause,
        "source_start": start,
        "source_end": end,
        "source_location": location,
    }


def _priority(
    relation: str,
    cue: str,
    reference_text: str,
    source: str,
    raw_clause: str,
    stronger_text: str = "",
    weaker_text: str = "",
) -> dict:
    cue = _normalize_space(cue).lower()
    reference_text = _normalize_space(reference_text).rstrip(".,; ")
    start, end = _source_offsets(source, raw_clause)
    key = _stable_key("prio", relation, cue, reference_text, stronger_text, weaker_text)
    return {
        "priority_id": key,
        "relation": relation,
        "cue": cue,
        "reference_text": reference_text,
        "stronger_text": _normalize_space(stronger_text),
        "weaker_text": _normalize_space(weaker_text),
        "target_rule_id": None,
        "resolution_status": "unresolved",
        "resolution_method": None,
        "resolution_score": None,
        "raw_clause": _normalize_space(raw_clause),
        "source_start": start,
        "source_end": end,
    }


def _deduplicate(items: list[dict], id_key: str) -> list[dict]:
    result = []
    seen = set()
    for item in items:
        key = item.get(id_key)
        if key and key not in seen:
            seen.add(key)
            result.append(item)
    return result


def analyze_rule(
    source_sentence: str,
    action: str,
    condition: str = "",
    condition_keyword: str = "",
    has_else: bool = False,
) -> dict:
    """Return exception/priority analysis and a clean action component."""
    source = _normalize_space(source_sentence)
    original_action = _normalize_space(action).rstrip(". ")
    clean_action = original_action
    exceptions: list[dict] = []
    priorities: list[dict] = []
    moved_condition = False

    keyword = _normalize_space(condition_keyword).casefold()
    if condition and keyword in {"unless", "except when", "except where", "except if"}:
        marker = keyword
        raw_clause = f"{marker} {_normalize_space(condition)}"
        exceptions.append(_exception(
            marker, condition, "activation_exception", "blocks_rule",
            not has_else, raw_clause, source, "preposed",
        ))
        moved_condition = True

    preposed = _PREPOSED_EXCEPTION_RE.search(source)
    if preposed:
        marker = preposed.group("marker")
        condition_text = preposed.group("condition")
        exceptions.append(_exception(
            marker, condition_text, "activation_exception", "blocks_rule",
            not has_else, preposed.group(0), source, "preposed",
        ))
    else:
        fixed_unless = _FIXED_PREPOSED_UNLESS_RE.search(source)
        if fixed_unless:
            exceptions.append(_exception(
                fixed_unless.group("marker"), fixed_unless.group("condition"),
                "activation_exception", "blocks_rule", not has_else,
                fixed_unless.group(0), source, "preposed",
            ))

    preposed_ref = _PREPOSED_REFERENCE_EXCEPTION_RE.search(source)
    if preposed_ref:
        ref = preposed_ref.group("condition")
        exceptions.append(_exception(
            preposed_ref.group("marker"), ref, "reference_exception",
            "unresolved", False, preposed_ref.group(0), source, "preposed",
        ))
        priorities.append(_priority(
            "self_inferior_to_reference", "except as", ref, source,
            preposed_ref.group(0),
        ))

    postposed_patterns = (
        (_POSTPOSED_EXCEPT_THAT_RE, "except that", "replacement_norm",
         "requires_separate_rule", False),
        (_POSTPOSED_EXCEPT_AS_RE, "except as", "reference_exception",
         "unresolved", False),
        (_POSTPOSED_EXCEPTION_RE, None, None, None, None),
    )
    for pattern, fixed_marker, fixed_kind, fixed_effect, fixed_formalizable in postposed_patterns:
        match = pattern.search(clean_action)
        if not match:
            continue
        marker = fixed_marker or match.group("marker").lower()
        condition_text = match.group("condition")
        if fixed_kind is None:
            if marker == "except for":
                kind, effect, formalizable = "scope_exclusion", "unresolved", False
            else:
                kind, effect, formalizable = (
                    "activation_exception", "blocks_rule", not has_else
                )
        else:
            kind, effect, formalizable = fixed_kind, fixed_effect, fixed_formalizable
        raw_clause = clean_action[match.start("separator"):].strip(" ,;")
        exceptions.append(_exception(
            marker, condition_text, kind, effect, formalizable,
            raw_clause, source, "postposed",
        ))
        if marker == "except as":
            priorities.append(_priority(
                "self_inferior_to_reference", marker, condition_text,
                source, raw_clause,
            ))
        clean_action = _trim_base(clean_action, match.start("separator"))
        break

    unspecified = _UNSPECIFIED_EXCEPTION_RE.search(clean_action)
    if unspecified:
        raw_clause = unspecified.group("clause")
        exceptions.append(_exception(
            "with exceptions", raw_clause, "unspecified", "unresolved", False,
            raw_clause, source, "postposed",
        ))
        clean_action = _trim_base(clean_action, unspecified.start("separator"))

    priority_match = _PREPOSED_PRIORITY_RE.search(source)
    if priority_match:
        cue = _normalize_space(priority_match.group("cue")).lower()
        relation = (
            "self_superior_to_reference" if cue == "notwithstanding"
            else "self_inferior_to_reference"
        )
        priorities.append(_priority(
            relation, cue, priority_match.group("reference"), source,
            priority_match.group(0),
        ))

    for pattern, cue, relation in (
        (_POSTPOSED_PRIORITY_RE, "notwithstanding", "self_superior_to_reference"),
        (_POSTPOSED_SUBJECT_TO_RE, "subject to", "self_inferior_to_reference"),
    ):
        match = pattern.search(clean_action)
        if not match:
            continue
        reference = match.group("reference")
        raw_clause = clean_action[match.start("separator"):].strip(" ,;")
        priorities.append(_priority(
            relation, cue, reference, source, raw_clause,
        ))
        clean_action = _trim_base(clean_action, match.start("separator"))
        break

    explicit = _SUPERSEDE_RE.search(source)
    if explicit:
        stronger = explicit.group("stronger")
        weaker = explicit.group("weaker")
        cue = explicit.group("modal_cue") or explicit.group("finite_cue")
        priorities.append(_priority(
            "textual_superiority", cue, weaker, source,
            explicit.group(0), stronger_text=stronger, weaker_text=weaker,
        ))
    else:
        precedence = _TAKE_PRECEDENCE_RE.search(source)
        if precedence:
            priorities.append(_priority(
                "textual_superiority", "take precedence",
                condition, source, precedence.group(0),
                stronger_text=precedence.group("stronger"),
                weaker_text=condition,
            ))

    exceptions = _deduplicate(exceptions, "exception_id")
    priorities = _deduplicate(priorities, "priority_id")
    return {
        "action": clean_action,
        "action_source": original_action if clean_action != original_action else None,
        "condition": "" if moved_condition else _normalize_space(condition),
        "condition_keyword": None if moved_condition else condition_keyword or None,
        "categorical": bool(moved_condition),
        "exceptions": exceptions,
        "priority_references": priorities,
        "has_exceptions": bool(exceptions),
        "defeasible": bool(exceptions or priorities),
    }


def _remove_clause(text: str, raw_clause: str) -> str:
    if not text or not raw_clause:
        return text
    pattern = re.compile(
        r"\s*[,;]?\s*" + re.escape(_normalize_space(raw_clause)) + r"\s*",
        re.IGNORECASE,
    )
    return pattern.sub(" ", text, count=1).strip()


def render_rule_text(base_rule_text: str, analysis: dict) -> str:
    """Render explicit exception/priority suffixes without losing provenance."""
    base = _normalize_space(base_rule_text)
    for item in (*analysis.get("exceptions", []),
                 *analysis.get("priority_references", [])):
        base = _remove_clause(base, item.get("raw_clause") or "")
    base = base.rstrip(" .;:")
    suffixes: list[str] = []
    for item in analysis.get("exceptions", []):
        condition = _text_value(item.get("condition"))
        kind = item.get("kind")
        # Kui alus-reegel on erandi juba kujul 'IF NOT (<tingimus>)'
        # kodeerinud ('IF NOT (X) THEN ... must not ...'), oleks
        # '; EXCEPT WHEN X' sama semantika duplikaat - jata lisamata
        # (erendi metadata sailib rule['exceptions'] väljal).
        if (os.environ.get("EXCEPTION_PRIORITY_SKIP_ENCODED", "1") == "1"
                and condition
                and base.casefold().startswith("if not (")
                and condition.casefold() in base.casefold()):
            continue
        if kind == "activation_exception":
            suffixes.append(f"EXCEPT WHEN {condition}")
        elif kind == "replacement_norm":
            suffixes.append(f"EXCEPT THAT {condition}")
        elif kind == "reference_exception":
            suffixes.append(f"EXCEPT AS {condition}")
        elif condition:
            suffixes.append(condition.upper() if kind == "unspecified" else f"EXCEPT {condition}")
    for item in analysis.get("priority_references", []):
        cue = item.get("cue")
        reference = _text_value(item.get("reference_text"))
        if cue in {"notwithstanding", "subject to"} and reference:
            suffixes.append(f"{cue.upper()} {reference}")
    if suffixes:
        return f"{base}; " + "; ".join(suffixes) + "."
    return (base + ".") if base else _normalize_space(base_rule_text)


def enrich_rule_dict(rule: dict, force: bool = False) -> dict:
    """Add exception metadata to an extractor rule dictionary in place."""
    if rule.get("rule_type") == "constitutive":
        rule.setdefault("exception_semantics_version", EXCEPTION_SEMANTICS_VERSION)
        rule.setdefault("has_exceptions", False)
        rule.setdefault("defeasible", False)
        rule.setdefault("exceptions", [])
        rule.setdefault("priority_references", [])
        return rule
    if rule.get("exception_semantics_version") == EXCEPTION_SEMANTICS_VERSION and not force:
        return rule

    source_action = _text_value(rule.get("action_source")) or _text_value(rule.get("action"))
    analysis = analyze_rule(
        _text_value(rule.get("source_sentence")),
        source_action,
        _text_value(rule.get("condition")),
        _text_value(rule.get("condition_keyword")),
        bool(_text_value(rule.get("else_action"))),
    )
    if analysis["action_source"]:
        rule["action_source"] = analysis["action_source"]
    rule["action"] = analysis["action"]
    rule["condition"] = analysis["condition"] or None
    rule["condition_keyword"] = analysis["condition_keyword"]
    if analysis["categorical"]:
        rule["categorical"] = True
    rule["exceptions"] = analysis["exceptions"]
    rule["priority_references"] = analysis["priority_references"]
    rule["has_exceptions"] = analysis["has_exceptions"]
    rule["defeasible"] = analysis["defeasible"]
    source_rule_text = _text_value(rule.get("rule_text_source")) or _text_value(
        rule.get("rule_text")
    )
    if source_rule_text and (analysis["exceptions"] or analysis["priority_references"]):
        rule["rule_text_source"] = source_rule_text
        rule["rule_text"] = render_rule_text(source_rule_text, analysis)
    rule["exception_semantics_version"] = EXCEPTION_SEMANTICS_VERSION
    return rule


def _annotation_groups(annotation: Any) -> list[dict]:
    if isinstance(annotation, str):
        try:
            annotation = json.loads(annotation or "[]")
        except json.JSONDecodeError:
            return []
    return annotation if isinstance(annotation, list) else []


def _match_annotation(groups: list[dict], text: str) -> list[dict]:
    words = _normalize_space(text).split()
    if not words:
        return []
    for group in groups:
        tokens = group.get("tokens") or []
        for start in range(len(tokens) - len(words) + 1):
            if all(
                str(tokens[start + offset].get("text") or "").casefold()
                == word.casefold()
                for offset, word in enumerate(words)
            ):
                return deepcopy(tokens[start:start + len(words)])
    return []


def apply_to_deontic(
    deontic: dict,
    source_sentence: str,
    annotation: Any,
    rule_text: str,
    force: bool = False,
) -> tuple[dict, str]:
    """Apply extraction to an existing deontic JSON object."""
    groups = _annotation_groups(annotation)
    plain = {
        "rule_type": deontic.get("rule_type"),
        "source_sentence": source_sentence,
        "agent": _text_value(deontic.get("agent")),
        "condition": _text_value(deontic.get("condition")),
        "condition_keyword": deontic.get("condition_keyword"),
        "action": _text_value(deontic.get("action")),
        "action_source": _text_value(deontic.get("action_source")),
        "else_action": _text_value(deontic.get("else_action")),
        "categorical": bool(deontic.get("categorical")),
        "rule_text": rule_text,
        "rule_text_source": deontic.get("rule_text_source"),
        "exception_semantics_version": deontic.get("exception_semantics_version"),
        "exceptions": deepcopy(deontic.get("exceptions") or []),
        "priority_references": deepcopy(deontic.get("priority_references") or []),
        "has_exceptions": bool(deontic.get("has_exceptions")),
        "defeasible": bool(deontic.get("defeasible")),
    }
    enrich_rule_dict(plain, force=force)

    for key in ("action", "condition"):
        text_value = plain.get(key)
        old = deontic.get(key)
        entry = dict(old) if isinstance(old, dict) else {}
        entry["text"] = text_value
        entry["annotation"] = _match_annotation(groups, text_value)
        if key == "condition" and not text_value:
            entry["elliptical"] = False
        deontic[key] = entry
    if plain.get("action_source"):
        deontic["action_source"] = {
            "text": plain["action_source"],
            "annotation": _match_annotation(groups, plain["action_source"]),
        }
    deontic["condition_keyword"] = plain.get("condition_keyword")
    deontic["categorical"] = bool(plain.get("categorical"))

    exceptions = []
    for item in plain.get("exceptions") or []:
        copied = deepcopy(item)
        condition_text = _text_value(copied.get("condition"))
        copied["condition"] = {
            "text": condition_text,
            "annotation": _match_annotation(groups, condition_text),
        }
        exceptions.append(copied)
    deontic["exceptions"] = exceptions
    deontic["priority_references"] = deepcopy(plain.get("priority_references") or [])
    deontic["has_exceptions"] = bool(exceptions)
    deontic["defeasible"] = bool(
        exceptions or deontic["priority_references"]
    )
    deontic["exception_semantics_version"] = EXCEPTION_SEMANTICS_VERSION
    if plain.get("rule_text_source"):
        deontic["rule_text_source"] = plain["rule_text_source"]
    return deontic, plain.get("rule_text") or rule_text


def initialize_schema(con: sqlite3.Connection) -> None:
    con.executescript(SCHEMA_SQL)
    con.execute(
        "INSERT INTO exception_priority_schema_metadata(key, value) "
        "VALUES ('exception_semantics_version', ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (EXCEPTION_SEMANTICS_VERSION,),
    )
    con.commit()


def _reference_tokens(text: str) -> set[str]:
    return {
        token for token in re.findall(r"[a-z0-9]+", text.casefold())
        if len(token) > 1 and token not in _REFERENCE_STOPWORDS
    }


def _candidate_text(row: sqlite3.Row | tuple) -> str:
    try:
        deontic = json.loads(row[4] or "{}")
    except json.JSONDecodeError:
        deontic = {}
    action = _text_value(deontic.get("action")) if isinstance(deontic, dict) else ""
    return _normalize_space(f"{row[3] or ''} {action}")


def _resolve_local_priorities(con: sqlite3.Connection) -> int:
    """Resolve only unique, high-overlap references within the same source row."""
    resolved = 0
    references = con.execute(
        "SELECT p.id, p.source_rule_id, p.reference_text, p.relation, "
        "r.row_id, r.source_sentence FROM rule_priority_references p "
        "JOIN rules r ON r.id=p.source_rule_id "
        "WHERE p.resolution_status='unresolved' "
        "AND p.relation IN ('self_superior_to_reference', "
        "'self_inferior_to_reference')"
    ).fetchall()
    for ref in references:
        reference_tokens = _reference_tokens(ref[2] or "")
        if (len(reference_tokens) < 3
                or _EXTERNAL_LEGAL_REFERENCE_RE.search(ref[2] or "")):
            continue
        candidates = con.execute(
            "SELECT id, row_id, source_sentence, rule_text, deontic FROM rules "
            "WHERE row_id=? AND id<>?",
            (ref[4], ref[1]),
        ).fetchall()
        scores: list[tuple[float, int]] = []
        for candidate in candidates:
            if _normalize_space(candidate[2]).casefold() == _normalize_space(ref[5]).casefold():
                continue
            tokens = _reference_tokens(_candidate_text(candidate))
            if not tokens:
                continue
            containment = len(reference_tokens & tokens) / len(reference_tokens)
            jaccard = len(reference_tokens & tokens) / len(reference_tokens | tokens)
            score = max(containment, jaccard)
            if containment == 1.0:
                scores.append((score, int(candidate[0])))
        scores.sort(reverse=True)
        if not scores:
            continue
        if len(scores) > 1 and abs(scores[0][0] - scores[1][0]) < 0.05:
            continue
        score, target_rule_id = scores[0]
        con.execute(
            "UPDATE rule_priority_references SET target_rule_id=?, "
            "resolution_status='resolved', resolution_method='same_row_text_overlap', "
            "resolution_score=? WHERE id=?",
            (target_rule_id, score, ref[0]),
        )
        resolved += 1
    return resolved


def _sync_resolutions_to_deontic(con: sqlite3.Connection) -> None:
    rows = con.execute(
        "SELECT id, deontic FROM rules WHERE id IN "
        "(SELECT DISTINCT source_rule_id FROM rule_priority_references)"
    ).fetchall()
    for rule_id, raw_deontic in rows:
        try:
            deontic = json.loads(raw_deontic or "{}")
        except json.JSONDecodeError:
            continue
        if not isinstance(deontic, dict):
            continue
        indexed = {
            row[0]: row for row in con.execute(
                "SELECT priority_key, target_rule_id, resolution_status, "
                "resolution_method, resolution_score "
                "FROM rule_priority_references WHERE source_rule_id=?",
                (rule_id,),
            )
        }
        changed = False
        for item in deontic.get("priority_references") or []:
            row = indexed.get(item.get("priority_id"))
            if row is None:
                continue
            item["target_rule_id"] = row[1]
            item["resolution_status"] = row[2]
            item["resolution_method"] = row[3]
            item["resolution_score"] = row[4]
            changed = True
        if changed:
            con.execute(
                "UPDATE rules SET deontic=? WHERE id=?",
                (json.dumps(deontic, ensure_ascii=False), rule_id),
            )


def rebuild_index(con: sqlite3.Connection, initialize: bool = True) -> dict[str, int]:
    """Rebuild normalized exception and priority tables from rules.deontic."""
    if initialize:
        initialize_schema(con)
    con.execute("DELETE FROM rule_priority_references")
    con.execute("DELETE FROM rule_exceptions")
    exception_count = priority_count = 0
    for rule_id, raw_deontic in con.execute(
        "SELECT id, deontic FROM rules ORDER BY id"
    ):
        try:
            deontic = json.loads(raw_deontic or "{}")
        except json.JSONDecodeError:
            continue
        if not isinstance(deontic, dict):
            continue
        for index, item in enumerate(deontic.get("exceptions") or []):
            condition = _text_value(item.get("condition"))
            con.execute(
                "INSERT INTO rule_exceptions("
                "source_rule_id, exception_index, exception_key, marker, "
                "exception_kind, effect, formalizable, applies_to, condition_text, "
                "source_start, source_end, source_location, evidence_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    rule_id, index, item.get("exception_id") or _stable_key(
                        "exc", rule_id, index, condition
                    ), item.get("marker") or "unknown",
                    item.get("kind") or "unknown", item.get("effect") or "unresolved",
                    int(bool(item.get("formalizable"))), item.get("applies_to") or "rule",
                    condition, item.get("source_start"), item.get("source_end"),
                    item.get("source_location"), json.dumps(item, ensure_ascii=False),
                ),
            )
            exception_count += 1
        for index, item in enumerate(deontic.get("priority_references") or []):
            con.execute(
                "INSERT INTO rule_priority_references("
                "source_rule_id, priority_index, priority_key, relation, cue, "
                "reference_text, stronger_text, weaker_text, target_rule_id, "
                "resolution_status, resolution_method, resolution_score, evidence_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    rule_id, index, item.get("priority_id") or _stable_key(
                        "prio", rule_id, index, item.get("reference_text")
                    ), item.get("relation") or "unknown", item.get("cue") or "unknown",
                    _text_value(item.get("reference_text")),
                    _text_value(item.get("stronger_text")),
                    _text_value(item.get("weaker_text")), item.get("target_rule_id"),
                    item.get("resolution_status") or "unresolved",
                    item.get("resolution_method"), item.get("resolution_score"),
                    json.dumps(item, ensure_ascii=False),
                ),
            )
            priority_count += 1
    resolved_count = _resolve_local_priorities(con)
    _sync_resolutions_to_deontic(con)
    return {
        "exception_count": exception_count,
        "priority_reference_count": priority_count,
        "resolved_priority_count": resolved_count,
    }
