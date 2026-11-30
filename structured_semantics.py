"""Deterministic predicate, argument, and entity enrichment for extracted rules.

The module consumes the spaCy token annotation already stored with each rule.
It deliberately performs dependency-derived argument extraction, not semantic
role labelling: roles such as ``subject`` and ``object`` remain traceable to the
parser, while ``norm_bearer`` comes from the extractor's explicit agent field.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import unicodedata
from collections import defaultdict
from typing import Any, Iterable


SEMANTIC_VERSION = "1.4"
SEMANTIC_COMPONENTS = ("condition", "action", "else_action")

# Matching units deliberately split punctuation-bound compounds because spaCy
# may tokenize ``General's`` and ``lead-based`` differently from stored text.
_WORD_RE = re.compile(r"[\w]+", re.UNICODE)
_PREDICATE_DEPS = {"ROOT", "advcl", "ccomp", "xcomp", "relcl", "conj", "parataxis"}
_COPULAR_COMPLEMENTS = {"acomp", "attr", "oprd"}
_DIRECT_ARGUMENT_ROLES = {
    "nsubj": "subject",
    "nsubjpass": "patient",
    "dobj": "object",
    "obj": "object",
    "iobj": "indirect_object",
    "dative": "recipient",
    "oprd": "object_complement",
}
_ENTITY_POS = {"NOUN", "PROPN", "PRON", "NUM"}
_MENTION_DEPS = {
    "det", "compound", "amod", "nummod", "poss", "case", "quantmod",
    "appos", "flat", "fixed", "prep", "pobj", "nmod", "conj", "cc",
}

# These signatures are intentionally lexical plus dependency-scoped.  They
# describe what the parser found; they do not decide whether a source is
# normative.  That separation keeps the extractor deterministic while making
# coordination, quantifier, comparator, and temporal scope available to DDL.
_COORDINATION_OPERATORS = {"and": "AND", "or": "OR", "nor": "NOR"}
_QUANTIFIER_LEMMAS = {
    "all", "both", "each", "either", "every", "few", "fewer", "many",
    "most", "neither", "no", "none", "any", "several", "some", "such",
}
_COMPARATOR_PATTERNS = (
    (("no", "more", "than"), "LE"),
    (("no", "less", "than"), "GE"),
    (("at", "least"), "GE"),
    (("at", "most"), "LE"),
    (("more", "than"), "GT"),
    (("greater", "than"), "GT"),
    (("less", "than"), "LT"),
    (("fewer", "than"), "LT"),
    (("exactly",), "EQ"),
)
_TEMPORAL_PATTERNS = (
    (("no", "later", "than"), "NO_LATER_THAN"),
    (("prior", "to"), "BEFORE"),
    (("as", "soon", "as"), "AS_SOON_AS"),
    (("before",), "BEFORE"),
    (("after",), "AFTER"),
    (("until",), "UNTIL"),
    (("within",), "WITHIN"),
    (("during",), "DURING"),
    (("since",), "SINCE"),
    (("once",), "ONCE"),
)

_CONDITION_OPERATOR_ALIASES = {
    "if": ("IF", "activation", "condition_to_action", "positive", "none"),
    "if and only if": ("IFF", "biconditional", "bidirectional", "positive", "none"),
    "only if": ("ONLY_IF", "prerequisite", "action_to_condition", "positive", "none"),
    "when": ("WHEN", "activation", "condition_to_action", "positive", "none"),
    "whenever": ("WHENEVER", "activation", "condition_to_action", "positive", "none"),
    "where": ("WHERE", "activation", "condition_to_action", "positive", "none"),
    "provided": ("PROVIDED_THAT", "activation", "condition_to_action", "positive", "none"),
    "provided that": ("PROVIDED_THAT", "activation", "condition_to_action", "positive", "none"),
    "as long as": ("AS_LONG_AS", "activation", "condition_to_action", "positive", "none"),
    "so long as": ("SO_LONG_AS", "activation", "condition_to_action", "positive", "none"),
    "in case": ("IN_CASE", "activation", "condition_to_action", "positive", "none"),
    "in the event that": ("IN_EVENT_THAT", "activation", "condition_to_action", "positive", "none"),
    "unless": ("UNLESS", "exception", "condition_to_action", "negative", "none"),
    "except when": ("EXCEPT_WHEN", "exception", "condition_to_action", "negative", "none"),
    "prior to": ("PRIOR_TO", "temporal", "condition_to_action", "positive", "PRIOR_TO"),
    "before": ("BEFORE", "temporal", "condition_to_action", "positive", "BEFORE"),
    "after": ("AFTER", "temporal", "condition_to_action", "positive", "AFTER"),
    "until": ("UNTIL", "temporal", "condition_to_action", "positive", "UNTIL"),
    "once": ("ONCE", "temporal", "condition_to_action", "positive", "ONCE"),
}


SEMANTIC_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS semantic_schema_metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS semantic_entities (
    entity_id TEXT PRIMARY KEY,
    scope_id TEXT NOT NULL,
    canonical_text TEXT NOT NULL,
    entity_type TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rule_semantic_mentions (
    rule_id INTEGER NOT NULL,
    component TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    mention_index INTEGER NOT NULL,
    mention_text TEXT NOT NULL,
    sentence_index INTEGER,
    token_start INTEGER,
    token_end INTEGER,
    PRIMARY KEY (rule_id, component, entity_id, mention_index),
    FOREIGN KEY (rule_id) REFERENCES rules(id) ON DELETE CASCADE,
    FOREIGN KEY (entity_id) REFERENCES semantic_entities(entity_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS rule_semantic_predicates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rule_id INTEGER NOT NULL,
    component TEXT NOT NULL,
    predicate_index INTEGER NOT NULL,
    predicate_id TEXT NOT NULL,
    lemma TEXT NOT NULL,
    surface TEXT NOT NULL,
    sentence_index INTEGER,
    token_index INTEGER,
    negated INTEGER NOT NULL DEFAULT 0 CHECK (negated IN (0, 1)),
    voice TEXT NOT NULL,
    UNIQUE (rule_id, component, predicate_index),
    FOREIGN KEY (rule_id) REFERENCES rules(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS rule_semantic_arguments (
    predicate_row_id INTEGER NOT NULL,
    position INTEGER NOT NULL,
    role TEXT NOT NULL,
    dependency TEXT,
    entity_id TEXT NOT NULL,
    mention_text TEXT NOT NULL,
    inherited INTEGER NOT NULL DEFAULT 0 CHECK (inherited IN (0, 1)),
    PRIMARY KEY (predicate_row_id, position),
    FOREIGN KEY (predicate_row_id) REFERENCES rule_semantic_predicates(id)
        ON DELETE CASCADE,
    FOREIGN KEY (entity_id) REFERENCES semantic_entities(entity_id)
);

CREATE INDEX IF NOT EXISTS idx_rule_semantic_mentions_entity
    ON rule_semantic_mentions(entity_id);
CREATE INDEX IF NOT EXISTS idx_rule_semantic_predicates_rule
    ON rule_semantic_predicates(rule_id, component);
CREATE INDEX IF NOT EXISTS idx_rule_semantic_predicates_id
    ON rule_semantic_predicates(predicate_id);
CREATE INDEX IF NOT EXISTS idx_rule_semantic_arguments_entity
    ON rule_semantic_arguments(entity_id);
"""


def _normalize_space(value: Any) -> str:
    return " ".join(str(value or "").split()).strip()


def _slug(value: str) -> str:
    ascii_value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", ascii_value.lower()).strip("_") or "unknown"


def _digest(value: str, length: int = 16) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:length]


def _text_entry(deontic: dict, key: str) -> dict:
    value = deontic.get(key)
    if isinstance(value, dict):
        return value
    return {"text": value, "annotation": []}


def _token_units_from_text(text: str) -> list[str]:
    normalized = str(text or "").casefold().replace("’", "'")
    if normalized.strip() == "n't":
        return ["not"]
    normalized = re.sub(r"\bwon't\b", "will not", normalized)
    normalized = re.sub(r"\bshan't\b", "shall not", normalized)
    normalized = re.sub(r"\b([a-z]+)n't\b", r"\1 not", normalized)
    return [match.group(0) for match in _WORD_RE.finditer(normalized)]


def _token_unit(token: dict) -> str:
    words = _token_units_from_text(str(token.get("text") or ""))
    return words[0] if words else ""


def _annotation_groups(annotation: Any) -> list[dict]:
    if isinstance(annotation, str):
        try:
            annotation = json.loads(annotation or "[]")
        except json.JSONDecodeError:
            return []
    if not isinstance(annotation, list):
        return []
    return [group for group in annotation if isinstance(group, dict)
            and isinstance(group.get("tokens"), list)]


def _target_units(entry: dict) -> list[str]:
    annotation = entry.get("annotation")
    if isinstance(annotation, list) and annotation:
        units = [_token_unit(token) for token in annotation if isinstance(token, dict)]
        units = [unit for unit in units if unit]
        if units:
            return units
    return _token_units_from_text(str(entry.get("text") or ""))


def _find_span(groups: list[dict], entry: dict) -> tuple[int, int, int] | None:
    """Find a component as an exact or bounded-subsequence token span."""
    target = _target_units(entry)
    if not target:
        return None
    for sentence_index, group in enumerate(groups):
        source = []
        for index, token in enumerate(group["tokens"]):
            token_text = str(token.get("text") or "")
            units = _token_units_from_text(token_text)
            if token_text.casefold() in {"ca", "wo"} and token.get("lemma"):
                units = _token_units_from_text(str(token["lemma"]))
            source.extend((index, unit) for unit in units)
        units = [unit for _, unit in source]

        width = len(target)
        for start in range(0, len(units) - width + 1):
            if units[start:start + width] == target:
                return sentence_index, source[start][0], source[start + width - 1][0] + 1

        # Some extractor components normalize away relative markers or punctuation.
        # Permit a small number of intervening source tokens, but never reorder words.
        max_extra = max(3, min(10, len(target) // 3 + 2))
        for start, unit in enumerate(units):
            if unit != target[0]:
                continue
            source_pos = start
            matched_positions = [start]
            for wanted in target[1:]:
                source_pos += 1
                while source_pos < len(units) and units[source_pos] != wanted:
                    source_pos += 1
                if source_pos >= len(units):
                    break
                matched_positions.append(source_pos)
            if len(matched_positions) != len(target):
                continue
            if matched_positions[-1] - matched_positions[0] + 1 <= len(target) + max_extra:
                return (sentence_index, source[matched_positions[0]][0],
                        source[matched_positions[-1]][0] + 1)
    return None


def _children(tokens: list[dict]) -> dict[int, list[int]]:
    result: dict[int, list[int]] = defaultdict(list)
    for index, token in enumerate(tokens):
        head = token.get("head")
        if isinstance(head, int) and head != index and 0 <= head < len(tokens):
            result[head].append(index)
    return result


def _mention_indices(tokens: list[dict], head_index: int, children: dict[int, list[int]]) -> list[int]:
    selected = {head_index}
    pending = [head_index]
    while pending:
        parent = pending.pop()
        for child in children.get(parent, []):
            if child in selected or str(tokens[child].get("dep")) not in _MENTION_DEPS:
                continue
            if str(tokens[child].get("pos")) in {"VERB", "AUX"}:
                continue
            selected.add(child)
            pending.append(child)
    return sorted(selected)


def _detokenize(tokens: list[dict], indices: Iterable[int]) -> str:
    text = " ".join(str(tokens[index].get("text") or "") for index in sorted(indices))
    text = re.sub(r"\s+([,.;:?!%)])", r"\1", text)
    text = re.sub(r"([(])\s+", r"\1", text)
    return _normalize_space(text)


def _entity_type(tokens: list[dict], indices: list[int]) -> str:
    ent_types = [str(tokens[index].get("ent_type") or "") for index in indices]
    ent_types = [value for value in ent_types if value]
    if ent_types:
        return "NER_" + ent_types[0]
    positions = {str(tokens[index].get("pos") or "") for index in indices}
    if "PROPN" in positions:
        return "NAMED_ENTITY"
    if "NOUN" in positions:
        return "CONCEPT"
    if "PRON" in positions:
        return "PRONOUN"
    if "NUM" in positions and not ({"NOUN", "PROPN", "PRON"} & positions):
        return "VALUE"
    return "CONCEPT"


def _canonical_entity(tokens: list[dict], indices: list[int], fallback: str) -> str:
    content = []
    for index in indices:
        token = tokens[index]
        if str(token.get("pos")) not in _ENTITY_POS:
            continue
        lemma = _normalize_space(token.get("lemma") or token.get("text")).casefold()
        if lemma and lemma not in content:
            content.append(lemma)
    return " ".join(content) or _normalize_space(fallback).casefold()


def _mention_head(tokens: list[dict], start: int, end: int) -> int | None:
    span = set(range(start, end))
    candidates = []
    for index in range(start, end):
        token = tokens[index]
        if str(token.get("pos")) not in _ENTITY_POS:
            continue
        head = token.get("head")
        dep = str(token.get("dep") or "")
        score = 0
        if dep in {"nsubj", "nsubjpass", "dobj", "obj", "iobj", "pobj"}:
            score += 4
        if not isinstance(head, int) or head not in span:
            score += 3
        if str(token.get("pos")) in {"NOUN", "PROPN", "PRON"}:
            score += 2
        candidates.append((score, index))
    return max(candidates)[1] if candidates else None


def _constitutive_mention_head(tokens: list[dict], start: int, end: int) -> int | None:
    head = _mention_head(tokens, start, end)
    if head is not None:
        return head
    span = set(range(start, end))
    candidates = []
    for index in range(start, end):
        token = tokens[index]
        if str(token.get("pos")) not in {"ADJ", "ADV", "VERB"}:
            continue
        token_head = token.get("head")
        score = 2 if not isinstance(token_head, int) or token_head not in span else 0
        if str(token.get("dep")) in {"acomp", "amod", "oprd", "xcomp"}:
            score += 1
        candidates.append((score, -index, index))
    return max(candidates)[2] if candidates else None


def _predicate_id(lemma: str) -> str:
    normalized = _slug(lemma)
    return f"pred_{normalized[:48]}_{_digest(lemma.casefold(), 10)}"


def _feature_status(items: list[dict], unresolved: bool = False) -> str:
    if not items:
        return "not_applicable"
    return "unresolved" if unresolved else "parsed"


def _condition_operator_features(deontic: dict) -> dict:
    """Expose the condition marker as a DDL-ready logical operator."""
    condition = deontic.get("condition")
    if isinstance(condition, dict):
        condition_text = _normalize_space(condition.get("text"))
    else:
        condition_text = _normalize_space(condition)
    if not condition_text:
        return {
            "status": "not_applicable",
            "marker_type": "NONE",
            "relation": "none",
            "direction": "none",
            "antecedent_polarity": "none",
            "temporal_relation": "none",
            "evidence": [],
        }

    keyword = _normalize_space(deontic.get("condition_keyword")).casefold()
    specification = _CONDITION_OPERATOR_ALIASES.get(keyword)
    if specification is None:
        return {
            "status": "unresolved",
            "marker_type": "UNKNOWN",
            "relation": "unknown",
            "direction": "unknown",
            "antecedent_polarity": "unknown",
            "temporal_relation": "unknown",
            "evidence": [keyword] if keyword else [],
        }

    marker, relation, direction, polarity, temporal = specification
    return {
        "status": "parsed",
        "marker_type": marker,
        "relation": relation,
        "direction": direction,
        "antecedent_polarity": polarity,
        "temporal_relation": temporal,
        "evidence": [keyword],
    }


def _feature_text(tokens: list[dict], indices: Iterable[int]) -> str:
    return _detokenize(tokens, sorted(set(indices)))


def _nearest_noun(tokens: list[dict], start: int, span_indices: set[int]) -> int | None:
    """Find a nearby nominal target for a quantifier/comparator phrase."""
    for index in range(start, min(len(tokens), start + 8)):
        if index not in span_indices:
            continue
        if str(tokens[index].get("pos") or "") in {"NOUN", "PROPN", "PRON"}:
            return index
    return None


def _coordination_features(
    tokens: list[dict], span_indices: set[int], child_map: dict[int, list[int]],
) -> dict:
    items = []
    unresolved = False
    for index in sorted(span_indices):
        token = tokens[index]
        lemma = _normalize_space(token.get("lemma") or token.get("text")).casefold()
        if str(token.get("dep") or "") != "cc" or lemma not in _COORDINATION_OPERATORS:
            continue
        head = token.get("head")
        if not isinstance(head, int) or head not in span_indices:
            unresolved = True
            items.append({
                "operator": _COORDINATION_OPERATORS[lemma],
                "marker": str(token.get("text") or ""),
                "token_index": index,
                "status": "unresolved",
            })
            continue
        right = [child for child in child_map.get(head, [])
                 if child in span_indices and str(tokens[child].get("dep") or "") == "conj"]
        if not right:
            unresolved = True
        right = sorted(right)
        items.append({
            "operator": _COORDINATION_OPERATORS[lemma],
            "marker": str(token.get("text") or ""),
            "token_index": index,
            "left_head": head,
            "left_predicate": _normalize_space(
                tokens[head].get("lemma") or tokens[head].get("text")
            ).casefold(),
            "right_heads": right,
            "right_text": [_normalize_space(
                tokens[item].get("lemma") or tokens[item].get("text")
            ).casefold() for item in right],
            "scope": _feature_text(tokens, [head, index, *right]),
            "status": "parsed" if right else "unresolved",
        })
    return {
        "status": _feature_status(items, unresolved),
        "operators": items,
    }


def _quantifier_features(
    tokens: list[dict], span_indices: set[int], child_map: dict[int, list[int]],
) -> dict:
    items = []
    unresolved = False
    ordered = sorted(span_indices)
    for index in ordered:
        token = tokens[index]
        lemma = _normalize_space(token.get("lemma") or token.get("text")).casefold()
        if lemma not in _QUANTIFIER_LEMMAS:
            continue
        dep = str(token.get("dep") or "")
        head = token.get("head")
        target = None
        if (dep in {"det", "quantmod", "amod", "advmod"}
                and isinstance(head, int) and head in span_indices
                and str(tokens[head].get("pos") or "")
                in {"NOUN", "PROPN", "PRON"}):
            target = head
        if target is None:
            target = _nearest_noun(tokens, index + 1, span_indices)
        if target is None:
            unresolved = True
        items.append({
            "quantifier": str(token.get("text") or lemma),
            "lemma": lemma,
            "token_index": index,
            "target_head": target,
            "target_lemma": (_normalize_space(
                tokens[target].get("lemma") or tokens[target].get("text")
            ).casefold() if target is not None else None),
            "scope": _feature_text(
                tokens, [index, target] if target is not None else [index]
            ),
            "status": "parsed" if target is not None else "unresolved",
        })

    # Multiword determiners are represented by separate tokens in UD. Add
    # their semantic form without deleting the individual token evidence.
    for first, second in zip(ordered, ordered[1:]):
        pair = (
            _normalize_space(tokens[first].get("lemma") or tokens[first].get("text")).casefold(),
            _normalize_space(tokens[second].get("lemma") or tokens[second].get("text")).casefold(),
        )
        if pair not in {("at", "least"), ("at", "most"), ("no", "more"),
                        ("no", "less")}:
            continue
        target = _nearest_noun(tokens, second + 1, span_indices)
        if target is None:
            unresolved = True
        items.append({
            "quantifier": " ".join(pair),
            "lemma": " ".join(pair),
            "token_index": first,
            "target_head": target,
            "target_lemma": (_normalize_space(
                tokens[target].get("lemma") or tokens[target].get("text")
            ).casefold() if target is not None else None),
            "scope": _feature_text(
                tokens, [first, second, target] if target is not None
                else [first, second]
            ),
            "status": "parsed" if target is not None else "unresolved",
        })
    return {
        "status": _feature_status(items, unresolved),
        "items": items,
    }


def _comparator_features(tokens: list[dict], span_indices: set[int]) -> dict:
    ordered = sorted(span_indices)
    lemmas = [
        _normalize_space(tokens[index].get("lemma") or tokens[index].get("text")).casefold()
        for index in ordered
    ]
    items = []
    unresolved = False
    consumed: set[int] = set()
    for offset, _ in enumerate(ordered):
        if offset in consumed:
            continue
        for pattern, operator in _COMPARATOR_PATTERNS:
            width = len(pattern)
            if tuple(lemmas[offset:offset + width]) != pattern:
                continue
            end = offset + width
            value_index = next(
                (pos for pos in range(end, min(len(ordered), end + 5))
                 if str(tokens[ordered[pos]].get("pos") or "") == "NUM"),
                None,
            )
            if value_index is None:
                unresolved = True
                item = {
                    "operator": operator,
                    "text": _feature_text(tokens, ordered[offset:end]),
                    "value": None,
                    "unit": None,
                    "status": "unresolved",
                }
            else:
                value_token_index = ordered[value_index]
                unit_index = next(
                    (pos for pos in range(value_index + 1, min(len(ordered), value_index + 3))
                     if str(tokens[ordered[pos]].get("pos") or "")
                     in {"NOUN", "PROPN"}),
                    None,
                )
                item = {
                    "operator": operator,
                    "text": _feature_text(tokens, ordered[offset:value_index + 1]),
                    "value": str(tokens[value_token_index].get("text") or ""),
                    "unit": (str(tokens[ordered[unit_index]].get("lemma")
                                  or tokens[ordered[unit_index]].get("text") or "").casefold()
                             if unit_index is not None else None),
                    "status": "parsed",
                }
            items.append(item)
            consumed.update(range(offset, end))
            break
    return {
        "status": _feature_status(items, unresolved),
        "items": items,
    }


def _temporal_features(
    tokens: list[dict], span_indices: set[int], child_map: dict[int, list[int]],
) -> dict:
    ordered = sorted(span_indices)
    lemmas = [
        _normalize_space(tokens[index].get("lemma") or tokens[index].get("text")).casefold()
        for index in ordered
    ]
    items = []
    unresolved = False
    for offset, _ in enumerate(ordered):
        for pattern, operator in _TEMPORAL_PATTERNS:
            width = len(pattern)
            if tuple(lemmas[offset:offset + width]) != pattern:
                continue
            marker_indices = ordered[offset:offset + width]
            target_indices = ordered[offset + width:]
            marker_head = tokens[marker_indices[-1]].get("head")
            marker_dep = str(tokens[marker_indices[-1]].get("dep") or "")
            if marker_dep in {"prep", "case"}:
                # In a PP, the preposition is the local root (``before`` ->
                # ``deadline``). Do not use the governing action as target.
                candidate = set(_descendant_indices(marker_indices[-1], child_map))
            elif (isinstance(marker_head, int) and marker_head in span_indices
                  and marker_head not in marker_indices):
                candidate = set(_descendant_indices(marker_head, child_map))
            else:
                candidate = set()
            if candidate:
                candidate.difference_update(marker_indices)
                target_indices = sorted(candidate.intersection(span_indices))
            target_indices = [index for index in target_indices
                              if str(tokens[index].get("pos") or "") != "PUNCT"]
            if not target_indices:
                unresolved = True
            items.append({
                "operator": operator,
                "marker": _feature_text(tokens, marker_indices),
                "token_start": marker_indices[0],
                "token_end": marker_indices[-1] + 1,
                "target": _feature_text(tokens, target_indices),
                "status": "parsed" if target_indices else "unresolved",
            })
            break
    return {
        "status": _feature_status(items, unresolved),
        "items": items,
    }


def _descendant_indices(root: int, child_map: dict[int, list[int]]) -> list[int]:
    result = []
    pending = [root]
    seen = set()
    while pending:
        index = pending.pop()
        if index in seen:
            continue
        seen.add(index)
        result.append(index)
        pending.extend(child_map.get(index, []))
    return result


def _scope_features(
    tokens: list[dict], span_indices: set[int], child_map: dict[int, list[int]],
) -> dict:
    """Return deterministic operator/scope metadata for one component span."""
    return {
        "coordination": _coordination_features(tokens, span_indices, child_map),
        "quantifiers": _quantifier_features(tokens, span_indices, child_map),
        "comparators": _comparator_features(tokens, span_indices),
        "temporal_relations": _temporal_features(tokens, span_indices, child_map),
    }


def enrich_deontic(
    deontic: dict,
    annotation: Any,
    source_sentence: str,
    scope_key: str | None = None,
) -> dict:
    """Add structured predicate frames and source-scoped entity identities."""
    groups = _annotation_groups(annotation)
    source_normalized = _normalize_space(source_sentence)
    scope_material = _normalize_space(scope_key) or source_normalized.casefold()
    scope_id = "scope_" + _digest(scope_material)
    scope_type = "source_row" if scope_key else "source_sentence"
    entities: dict[str, dict] = {}

    def register_entity(
        component: str,
        sentence_index: int,
        head_index: int,
        mention_indices: list[int],
        mention_text: str | None = None,
        canonical_override: str | None = None,
        entity_type_override: str | None = None,
    ) -> dict:
        tokens = groups[sentence_index]["tokens"]
        text = _normalize_space(mention_text or _detokenize(tokens, mention_indices))
        canonical = (canonical_override or
                     _canonical_entity(tokens, mention_indices, text))
        entity_id = "ent_" + _digest(f"{scope_id}|{canonical}")
        entity = entities.setdefault(
            entity_id,
            {
                "entity_id": entity_id,
                "canonical_text": canonical,
                "entity_type": (entity_type_override or
                                _entity_type(tokens, mention_indices)),
                "scope_id": scope_id,
                "mentions": [],
            },
        )
        mention = {
            "component": component,
            "text": text,
            "sentence_index": sentence_index,
            "token_start": min(mention_indices),
            "token_end": max(mention_indices) + 1,
            "head_token_index": head_index,
        }
        key = (component, text.casefold(), sentence_index,
               mention["token_start"], mention["token_end"])
        existing_keys = {
            (item["component"], item["text"].casefold(), item["sentence_index"],
             item["token_start"], item["token_end"])
            for item in entity["mentions"]
        }
        if key not in existing_keys:
            entity["mentions"].append(mention)
        return {
            "entity_id": entity_id,
            "text": text,
            "canonical_text": canonical,
            "entity_type": entity["entity_type"],
            "sentence_index": sentence_index,
            "token_start": mention["token_start"],
            "token_end": mention["token_end"],
            "head_token_index": head_index,
            "head_lemma": _normalize_space(
                tokens[head_index].get("lemma")
                or tokens[head_index].get("text")
            ).casefold(),
        }

    agent_entry = _text_entry(deontic, "agent")
    deontic["agent"] = agent_entry
    agent_argument = None
    agent_span = _find_span(groups, agent_entry)
    if agent_span:
        sentence_index, start, end = agent_span
        tokens = groups[sentence_index]["tokens"]
        head = _mention_head(tokens, start, end)
        if head is not None:
            indices = list(range(start, end))
            agent_argument = register_entity(
                "agent", sentence_index, head, indices, agent_entry.get("text")
            )
            agent_entry["entity_id"] = agent_argument["entity_id"]
            agent_entry["canonical_text"] = agent_argument["canonical_text"]
            agent_entry["semantics"] = {
                "status": "parsed",
                "predicates": [],
                **_scope_features(tokens, set(range(start, end)), _children(tokens)),
            }

    for component in SEMANTIC_COMPONENTS:
        entry = _text_entry(deontic, component)
        deontic[component] = entry
        text = _normalize_space(entry.get("text"))
        if not text:
            entry["semantics"] = {
                "status": "empty",
                "predicates": [],
                "coordination": {"status": "not_applicable", "operators": []},
                "quantifiers": {"status": "not_applicable", "items": []},
                "comparators": {"status": "not_applicable", "items": []},
                "temporal_relations": {"status": "not_applicable", "items": []},
            }
            continue

        span = _find_span(groups, entry)
        if span is None:
            # M3 renders active nominal requirements canonically as a passive
            # proposition (``The agency requires an application`` ->
            # ``An application is required``). The rendered span is therefore
            # absent verbatim, but its predicate and object remain grounded in
            # the source dependency tree.
            normalized_requirement = None
            if (component == "action"
                    and re.search(r"\b(?:is|are|was|were)\s+required\s*$",
                                  text, re.IGNORECASE)):
                wanted = set(_token_units_from_text(re.sub(
                    r"\b(?:is|are|was|were)\s+required\s*$", "", text,
                    flags=re.IGNORECASE,
                )))
                for source_sentence_index, group in enumerate(groups):
                    source_tokens = group["tokens"]
                    source_children = _children(source_tokens)
                    for predicate_index, token in enumerate(source_tokens):
                        if str(token.get("lemma") or "").casefold() != "require":
                            continue
                        direct_objects = [
                            child for child in source_children.get(predicate_index, [])
                            if str(source_tokens[child].get("dep") or "")
                            in {"dobj", "obj"}
                        ]
                        has_clause = any(
                            str(source_tokens[child].get("dep") or "")
                            in {"xcomp", "ccomp"}
                            for child in source_children.get(predicate_index, [])
                        )
                        if not direct_objects or has_clause:
                            continue
                        object_head = direct_objects[0]
                        object_indices = _mention_indices(
                            source_tokens, object_head, source_children,
                        )
                        object_units = {
                            unit for index in object_indices
                            for unit in _token_units_from_text(
                                str(source_tokens[index].get("text") or "")
                            )
                        }
                        if wanted and not wanted.intersection(object_units):
                            continue
                        normalized_requirement = (
                            source_sentence_index, predicate_index, object_head,
                            object_indices,
                        )
                        break
                    if normalized_requirement is not None:
                        break
            if normalized_requirement is not None:
                sentence_index, predicate_index, object_head, object_indices = (
                    normalized_requirement
                )
                tokens = groups[sentence_index]["tokens"]
                argument = register_entity(
                    component, sentence_index, object_head, object_indices,
                )
                argument.update({
                    "role": "object",
                    "dependency": str(tokens[object_head].get("dep") or "obj"),
                    "inherited": False,
                })
                lemma = "require"
                entry["semantics"] = {
                    "status": "parsed",
                    "reason": "normalized_nominal_requirement",
                    "predicates": [{
                        "predicate_id": _predicate_id(lemma),
                        "lemma": lemma,
                        "surface": str(tokens[predicate_index].get("text") or ""),
                        "sentence_index": sentence_index,
                        "token_index": predicate_index,
                        "negated": False,
                        "voice": "active",
                        "copular": False,
                        "arguments": [argument],
                    }],
                }
                continue
            entry["semantics"] = {
                "status": "unresolved",
                "reason": "component_span_not_found",
                "predicates": [],
                "coordination": {"status": "unresolved", "operators": []},
                "quantifiers": {"status": "unresolved", "items": []},
                "comparators": {"status": "unresolved", "items": []},
                "temporal_relations": {"status": "unresolved", "items": []},
            }
            continue

        sentence_index, start, end = span
        tokens = groups[sentence_index]["tokens"]
        child_map = _children(tokens)
        span_indices = set(range(start, end))
        verb_indices = [
            index for index in range(start, end)
            if str(tokens[index].get("pos")) == "VERB"
            and (str(tokens[index].get("dep")) in _PREDICATE_DEPS
                 or tokens[index].get("head") not in span_indices)
        ]
        if not verb_indices:
            verb_indices = [
                index for index in range(start, end)
                if str(tokens[index].get("pos")) == "VERB"
            ]

        predicate_specs: list[dict] = []
        for index in verb_indices:
            lemma = str(tokens[index].get("lemma") or tokens[index].get("text") or "")
            particles = [
                str(tokens[child].get("lemma") or tokens[child].get("text"))
                for child in child_map.get(index, [])
                if child in span_indices and str(tokens[child].get("dep")) == "prt"
            ]
            if particles:
                lemma = "_".join([lemma, *particles])
            predicate_specs.append({"anchor": index, "syntax_root": index, "lemma": lemma})

        if not predicate_specs:
            auxiliaries = [
                index for index in range(start, end)
                if str(tokens[index].get("pos")) == "AUX"
                and (str(tokens[index].get("dep")) in _PREDICATE_DEPS
                     or tokens[index].get("head") not in span_indices)
            ]
            if not auxiliaries:
                auxiliaries = [index for index in range(start, end)
                               if str(tokens[index].get("pos")) == "AUX"]
            for aux_index in auxiliaries[:1]:
                complement = next(
                    (child for child in child_map.get(aux_index, [])
                     if child in span_indices
                     and str(tokens[child].get("dep")) in _COPULAR_COMPLEMENTS),
                    None,
                )
                anchor = complement if complement is not None else aux_index
                lemma = str(tokens[anchor].get("lemma") or tokens[anchor].get("text") or "")
                predicate_specs.append(
                    {"anchor": anchor, "syntax_root": aux_index, "lemma": lemma,
                     "copular": complement is not None}
                )

        frames = []
        inherited_subjects: list[dict] = []
        for predicate_index, spec in enumerate(predicate_specs):
            anchor = int(spec["anchor"])
            syntax_root = int(spec["syntax_root"])
            relevant_roots = {anchor, syntax_root}
            argument_heads: list[tuple[int, str, str]] = []
            for root_index in relevant_roots:
                for child in child_map.get(root_index, []):
                    if child not in span_indices or child == anchor:
                        continue
                    dep = str(tokens[child].get("dep") or "")
                    if dep in _DIRECT_ARGUMENT_ROLES:
                        argument_heads.append((child, _DIRECT_ARGUMENT_ROLES[dep], dep))
                    elif dep == "prep":
                        prep = _slug(str(tokens[child].get("lemma")
                                         or tokens[child].get("text") or "prep"))
                        for pobj in child_map.get(child, []):
                            if pobj in span_indices and str(tokens[pobj].get("dep")) in {
                                    "pobj", "pcomp"}:
                                argument_heads.append((pobj, f"prep_{prep}", "pobj"))

            arguments = []
            if component in {"action", "else_action"} and agent_argument:
                arguments.append({
                    **agent_argument,
                    "role": "norm_bearer",
                    "dependency": "rule_agent",
                    "inherited": True,
                })

            seen_arguments = {(arg["role"], arg["entity_id"]) for arg in arguments}
            for head_index, role, dependency in argument_heads:
                mention_indices = _mention_indices(tokens, head_index, child_map)
                argument = register_entity(
                    component, sentence_index, head_index, mention_indices
                )
                if (role, argument["entity_id"]) in seen_arguments:
                    continue
                # An explicit action subject equal to the rule-level agent is already
                # represented by the stronger norm_bearer role.
                if (role == "subject" and agent_argument
                        and argument["entity_id"] == agent_argument["entity_id"]):
                    continue
                argument.update({
                    "role": role,
                    "dependency": dependency,
                    "inherited": False,
                })
                arguments.append(argument)
                seen_arguments.add((role, argument["entity_id"]))

            if predicate_index > 0 and not any(
                    argument["role"] in {"subject", "patient", "norm_bearer"}
                    for argument in arguments):
                for inherited in inherited_subjects:
                    copied = dict(inherited)
                    copied["inherited"] = True
                    arguments.insert(0, copied)

            if predicate_index == 0:
                inherited_subjects = [
                    dict(argument) for argument in arguments
                    if argument["role"] in {"subject", "patient", "norm_bearer"}
                ]

            negated = any(
                str(tokens[child].get("dep")) == "neg"
                for root_index in relevant_roots for child in child_map.get(root_index, [])
            )
            passive = any(
                str(tokens[child].get("dep")) == "auxpass"
                for child in child_map.get(syntax_root, [])
            ) or any(argument["dependency"] == "nsubjpass" for argument in arguments)
            lemma = _normalize_space(spec["lemma"]).casefold()
            frames.append({
                "predicate_id": _predicate_id(lemma),
                "lemma": lemma,
                "surface": str(tokens[anchor].get("text") or ""),
                "sentence_index": sentence_index,
                "token_index": anchor,
                "negated": negated,
                "voice": "passive" if passive else "active",
                "copular": bool(spec.get("copular")),
                "arguments": arguments,
            })

        entry["semantics"] = {
            "status": "parsed" if frames else "unresolved",
            "reason": None if frames else "predicate_not_found",
            "predicates": frames,
            **_scope_features(tokens, span_indices, child_map),
        }

    if deontic.get("rule_type") == "constitutive":
        relation = str(deontic.get("constitutive_relation") or "constitutive")
        constitutive_arguments = []
        unresolved_fields = []
        for key, role, entity_type in (
            ("definiendum", "defined_concept", "CONCEPT"),
            ("definiens", "constitutive_basis", "CONSTITUTIVE_DESCRIPTION"),
        ):
            entry = _text_entry(deontic, key)
            deontic[key] = entry
            span = _find_span(groups, entry)
            if span is None:
                entry["semantics"] = {
                    "status": "unresolved",
                    "reason": "component_span_not_found",
                }
                unresolved_fields.append(key)
                continue
            sentence_index, start, end = span
            tokens = groups[sentence_index]["tokens"]
            head = _constitutive_mention_head(tokens, start, end)
            if head is None:
                entry["semantics"] = {
                    "status": "unresolved",
                    "reason": "entity_head_not_found",
                }
                unresolved_fields.append(key)
                continue
            text_value = _normalize_space(entry.get("text"))
            argument = register_entity(
                key,
                sentence_index,
                head,
                list(range(start, end)),
                text_value,
                canonical_override=text_value.casefold(),
                entity_type_override=entity_type,
            )
            entry["entity_id"] = argument["entity_id"]
            entry["canonical_text"] = argument["canonical_text"]
            entry["semantics"] = {"status": "parsed"}
            argument.update({
                "role": role,
                "dependency": "constitutive_relation",
                "inherited": False,
            })
            constitutive_arguments.append(argument)

        if unresolved_fields:
            deontic["constitutive_semantics"] = {
                "status": "unresolved",
                "reason": "unresolved_fields:" + ",".join(unresolved_fields),
                "predicates": [],
            }
        else:
            deontic["constitutive_semantics"] = {
                "status": "parsed",
                "reason": None,
                "predicates": [{
                    "predicate_id": _predicate_id(relation),
                    "lemma": relation,
                    "surface": _normalize_space(
                        _text_entry(deontic, "modal").get("text")
                    ),
                    "sentence_index": constitutive_arguments[0]["sentence_index"],
                    "token_index": None,
                    "negated": False,
                    "voice": "active",
                    "copular": False,
                    "arguments": constitutive_arguments,
                }],
            }

    deontic["condition_operator"] = _condition_operator_features(deontic)
    deontic["semantic_version"] = SEMANTIC_VERSION
    deontic["entity_scope"] = {
        "scope_id": scope_id,
        "scope_type": scope_type,
        "source_hash": _digest(source_normalized.casefold(), 32),
    }
    deontic["entities"] = sorted(entities.values(), key=lambda item: item["entity_id"])
    return deontic


def initialize_semantic_schema(con: sqlite3.Connection) -> None:
    con.executescript(SEMANTIC_SCHEMA_SQL)
    con.execute(
        "INSERT INTO semantic_schema_metadata(key, value) VALUES ('semantic_version', ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (SEMANTIC_VERSION,),
    )
    con.commit()


def rebuild_semantic_index(
    con: sqlite3.Connection,
    initialize: bool = True,
) -> dict[str, int]:
    """Rebuild normalized semantic query tables from ``rules.deontic`` JSON."""
    if initialize:
        initialize_semantic_schema(con)
    con.execute("DELETE FROM rule_semantic_arguments")
    con.execute("DELETE FROM rule_semantic_predicates")
    con.execute("DELETE FROM rule_semantic_mentions")
    con.execute("DELETE FROM semantic_entities")

    entity_count = predicate_count = argument_count = mention_count = 0
    rows = con.execute("SELECT id, deontic FROM rules ORDER BY id").fetchall()
    for row in rows:
        rule_id = int(row[0])
        try:
            deontic = json.loads(row[1] or "{}")
        except json.JSONDecodeError:
            continue
        if not isinstance(deontic, dict):
            continue

        for entity in deontic.get("entities") or []:
            if not isinstance(entity, dict) or not entity.get("entity_id"):
                continue
            cur = con.execute(
                "INSERT OR IGNORE INTO semantic_entities("
                "entity_id, scope_id, canonical_text, entity_type) VALUES (?, ?, ?, ?)",
                (
                    entity["entity_id"],
                    entity.get("scope_id") or deontic.get("entity_scope", {}).get("scope_id"),
                    entity.get("canonical_text") or "",
                    entity.get("entity_type") or "UNKNOWN",
                ),
            )
            entity_count += int(cur.rowcount == 1)
            per_component: dict[tuple[str, str], int] = defaultdict(int)
            for mention in entity.get("mentions") or []:
                component = str(mention.get("component") or "unknown")
                key = (component, entity["entity_id"])
                mention_index = per_component[key]
                per_component[key] += 1
                con.execute(
                    "INSERT INTO rule_semantic_mentions("
                    "rule_id, component, entity_id, mention_index, mention_text, "
                    "sentence_index, token_start, token_end) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        rule_id, component, entity["entity_id"], mention_index,
                        mention.get("text") or "", mention.get("sentence_index"),
                        mention.get("token_start"), mention.get("token_end"),
                    ),
                )
                mention_count += 1

        for component in (*SEMANTIC_COMPONENTS, "constitutive"):
            if component == "constitutive":
                predicates = (deontic.get("constitutive_semantics") or {}).get(
                    "predicates"
                ) or []
            else:
                entry = _text_entry(deontic, component)
                predicates = (entry.get("semantics") or {}).get("predicates") or []
            for predicate_index, predicate in enumerate(predicates):
                cur = con.execute(
                    "INSERT INTO rule_semantic_predicates("
                    "rule_id, component, predicate_index, predicate_id, lemma, surface, "
                    "sentence_index, token_index, negated, voice) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        rule_id, component, predicate_index,
                        predicate.get("predicate_id") or _predicate_id(
                            str(predicate.get("lemma") or "unknown")
                        ),
                        predicate.get("lemma") or "unknown",
                        predicate.get("surface") or "",
                        predicate.get("sentence_index"), predicate.get("token_index"),
                        int(bool(predicate.get("negated"))),
                        predicate.get("voice") or "unknown",
                    ),
                )
                predicate_row_id = int(cur.lastrowid)
                predicate_count += 1
                for position, argument in enumerate(predicate.get("arguments") or []):
                    entity_id = argument.get("entity_id")
                    if not entity_id:
                        continue
                    con.execute(
                        "INSERT INTO rule_semantic_arguments("
                        "predicate_row_id, position, role, dependency, entity_id, "
                        "mention_text, inherited) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (
                            predicate_row_id, position, argument.get("role") or "unknown",
                            argument.get("dependency"), entity_id,
                            argument.get("text") or "", int(bool(argument.get("inherited"))),
                        ),
                    )
                    argument_count += 1

    return {
        "rules": len(rows),
        "entities": entity_count,
        "mentions": mention_count,
        "predicates": predicate_count,
        "arguments": argument_count,
    }
