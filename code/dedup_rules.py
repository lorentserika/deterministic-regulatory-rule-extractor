"""Conservative semantic deduplication for extracted rules.

Rules are merged only when every available semantic component agrees.  Close
or partial candidates remain separate and receive a possible-overlap group so
later counting/review can reason about them without silently losing either.

With ``keep_duplicates=True`` nothing is merged: every occurrence stays
visible (iga tekstiesinemine näidatav) and members of an exact-duplicate
group are marked with ``review_comment`` ("korduv reegel") instead of being
collapsed into one rule.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import unicodedata
from collections import defaultdict
from typing import Any, Iterable


DEDUP_VERSION = "semantic-rule-dedup-1.0"
_NON_SEMANTIC_KEYS = {
    "annotation", "annotations", "evidence", "start", "end", "span",
    "token_start", "token_end", "char_start", "char_end", "source_span",
}


def _text(value: Any) -> str:
    value = unicodedata.normalize("NFKC", str(value or ""))
    return re.sub(r"\s+", " ", value).strip().casefold()


def _structured(value: Any) -> Any:
    if isinstance(value, str):
        return _text(value)
    if isinstance(value, dict):
        return tuple(
            (str(key), _structured(item))
            for key, item in sorted(value.items())
            if key not in _NON_SEMANTIC_KEYS
        )
    if isinstance(value, (list, tuple)):
        return tuple(_structured(item) for item in value)
    if isinstance(value, set):
        return tuple(sorted(_structured(item) for item in value))
    return value


def semantic_rule_key(rule: dict[str, Any]) -> tuple[Any, ...]:
    rule_type = _text(rule.get("rule_type") or "normative")
    if rule_type == "constitutive":
        return (
            rule_type,
            _text(rule.get("constitutive_relation")),
            _text(rule.get("constitutive_direction")),
            _text(rule.get("definiendum")),
            _text(rule.get("definiens")),
            _text(rule.get("source_subject")),
            _text(rule.get("source_complement")),
            _structured(rule.get("exceptions")),
            _structured(rule.get("priority_references")),
        )
    return (
        rule_type,
        _text(rule.get("agent")),
        _text(rule.get("action")),
        _text(rule.get("modal")),
        _text(rule.get("modal_type")),
        _structured(rule.get("negated")),
        _structured(rule.get("is_negative")),
        _text(rule.get("polarity")),
        _text(rule.get("condition")),
        _text(rule.get("condition_keyword")),
        _structured(rule.get("condition_operator")),
        _structured(rule.get("categorical")),
        _text(rule.get("else_action")),
        _structured(rule.get("else_condition_negated")),
        _structured(rule.get("else_inherits_normativity")),
        _structured(rule.get("exceptions")),
        _structured(rule.get("priority_references")),
        _structured(rule.get("normative_scope")),
        _structured(rule.get("has_exceptions")),
        _structured(rule.get("defeasible")),
    )


def _key_id(prefix: str, key: Any) -> str:
    payload = json.dumps(key, ensure_ascii=False, sort_keys=True, default=str)
    return prefix + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _origin(rule: dict[str, Any]) -> dict[str, Any]:
    origin = {
        "method": rule.get("method"),
        "source_sentence": rule.get("source_sentence"),
        "annotation": rule.get("annotation"),
    }
    for key in ("trigger", "action_source", "rule_text_source"):
        if rule.get(key) is not None:
            origin[key] = rule.get(key)
    origin["origin_id"] = _key_id("O-", _structured(origin))
    return origin


def _origins(rule: dict[str, Any]) -> list[dict[str, Any]]:
    existing = rule.get("provenance")
    if isinstance(existing, list) and existing:
        return [copy.deepcopy(item) for item in existing]
    return [_origin(rule)]


def _completeness(rule: dict[str, Any]) -> tuple[int, int, str]:
    structural = sum(
        value not in (None, "", [], {}, ())
        for key, value in rule.items()
        if key not in {"source_sentence", "annotation", "method", "provenance"}
    )
    annotation_size = len(str(rule.get("annotation") or ""))
    deterministic = _key_id("", _structured({
        key: value for key, value in rule.items() if key != "provenance"
    }))
    return structural, annotation_size, deterministic


def _merge_exact(group: list[dict[str, Any]], key: tuple[Any, ...]) -> dict[str, Any]:
    preferred = max(group, key=_completeness)
    merged = copy.deepcopy(preferred)
    for candidate in group:
        for field, value in candidate.items():
            if field not in merged or merged[field] in (None, "", [], {}, ()):
                merged[field] = copy.deepcopy(value)
    origins_by_id = {}
    for candidate in group:
        for origin in _origins(candidate):
            origins_by_id[origin["origin_id"]] = origin
    provenance = [origins_by_id[key] for key in sorted(origins_by_id)]
    merged["deduplication_version"] = DEDUP_VERSION
    merged["duplicate_group_id"] = _key_id("D-", key)
    merged["duplicate_count"] = len(provenance)
    merged["source_methods"] = sorted({
        str(origin.get("method")) for origin in provenance if origin.get("method")
    })
    merged["provenance"] = provenance
    return merged


def _overlap_key(rule: dict[str, Any]) -> tuple[str, str, str]:
    source = _text(rule.get("source_sentence"))
    action = _text(
        rule.get("action") or rule.get("definiens") or rule.get("rule_text")
    )
    return _text(rule.get("rule_type") or "normative"), source, action


def deduplicate_rules(
    rules: Iterable[dict[str, Any]],
    keep_duplicates: bool = False,
) -> list[dict[str, Any]]:
    exact_groups: dict[tuple[Any, ...], list[dict[str, Any]]] = defaultdict(list)
    key_order: list[tuple[Any, ...]] = []
    for rule in rules:
        key = semantic_rule_key(rule)
        if key not in exact_groups:
            key_order.append(key)
        exact_groups[key].append(rule)
    if keep_duplicates:
        # Mitte midagi ei kustutata: iga esinemiskoht jääb väljundisse.
        # Täpsete duplikaatide rühma liikmed märgistatakse kommentaariga.
        result = []
        for key in key_order:
            group = exact_groups[key]
            if len(group) > 1:
                group_id = _key_id("D-", key)
                for rule in group:
                    rule["deduplication_version"] = DEDUP_VERSION
                    rule["duplicate_group_id"] = group_id
                    rule["duplicate_count"] = len(group)
                    rule["review_comment"] = (
                        "korduv reegel — sama semantikaga reegel esineb "
                        f"selles segmendis {len(group)} korda "
                        f"(grupp {group_id})"
                    )
            result.extend(group)
    else:
        result = [_merge_exact(exact_groups[key], key) for key in key_order]

    overlaps: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for rule in result:
        key = _overlap_key(rule)
        if key[1] and key[2]:
            overlaps[key].append(rule)
    for key, group in overlaps.items():
        if len(group) < 2:
            continue
        identifier = _key_id("P-", key)
        for rule in group:
            rule["possible_overlap_group_id"] = identifier
            rule["possible_overlap_group_size"] = len(group)
    return result

