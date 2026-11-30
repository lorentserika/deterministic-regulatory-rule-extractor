"""Independent source-side normative clause analysis.

This module deliberately receives only the source annotation, source text and
extraction method.  It never reads the extractor's agent, condition or action
components, so its predicate/argument frame can be used as an independent
preservation check.
"""

from __future__ import annotations

import os
import re
from collections import defaultdict
from typing import Any

from norm_bearer_semantics import norm_bearer_evidence


CLAUSE_ANALYSIS_VERSION = "1.9"
CONDITION_MARKERS = {
    "if", "when", "whenever", "unless", "provided", "providing", "once",
    "where", "wherever", "while", "after", "before", "until",
}
MODAL_LEMMAS = {"must", "shall", "should", "may", "can", "need", "ought"}
LEXICAL_NORMATIVE_PREDICATES = {
    "allow", "authorize", "compel", "encourage", "exempt", "forbid",
    "mandate", "obligate", "permit", "prohibit", "recommend", "require",
}
CONSTITUTIVE_PREDICATES = {"constitute", "define", "mean", "classify", "count"}
STRUCTURAL_METHODS = {
    "explicit_conditional", "postposed_conditional", "heading_conditional",
    "operational_signal",
}
PREDICATE_DEPS = {"ROOT", "advcl", "ccomp", "xcomp", "relcl", "conj", "parataxis"}
ACTION_CHAIN_DEPS = {"conj", "ccomp", "xcomp"}
ACTION_CARRIER_LEMMAS = {"have"}
_SUBJECT_DEPS = {"nsubj", "nsubjpass", "expl"}
_CORE_ARGUMENT_DEPS = {
    "acomp", "advmod", "attr", "dative", "dobj", "iobj", "neg",
    "npadvmod", "obj", "oprd", "prep", "prt",
}
_CLAUSAL_DEPS = {"acl", "advcl", "ccomp", "parataxis", "relcl", "xcomp"}
# Normatiivpredikaadid, mille passiivne vorm pärib nsubjpass-subjektilt
# aktiivparalleelvormi objekti (normi adressaadi) rolli.
_CONTROLLED_PASSIVE_LEMMAS = {
    "allow", "authorize", "compel", "encourage", "eligible",
    "mandate", "obligate", "permit", "prohibit", "recommend", "require",
}


def _lemma(token: dict) -> str:
    return str(token.get("lemma") or token.get("text") or "").casefold().strip()


def _children(tokens: list[dict]) -> dict[int, list[int]]:
    result: dict[int, list[int]] = defaultdict(list)
    for index, token in enumerate(tokens):
        head = token.get("head")
        if isinstance(head, int) and 0 <= head < len(tokens) and head != index:
            result[head].append(index)
    return result


def _descendants(root: int, children: dict[int, list[int]]) -> set[int]:
    selected = {root}
    pending = [root]
    while pending:
        parent = pending.pop()
        for child in children.get(parent, []):
            if child not in selected:
                selected.add(child)
                pending.append(child)
    return selected


def _depth(tokens: list[dict], index: int) -> int:
    depth = 0
    seen = set()
    while index not in seen and 0 <= index < len(tokens):
        seen.add(index)
        head = tokens[index].get("head")
        if not isinstance(head, int) or head == index or not 0 <= head < len(tokens):
            break
        depth += 1
        index = head
    return depth


def _mention_indices(tokens: list[dict], head: int,
                     children: dict[int, list[int]]) -> list[int]:
    # A norm bearer is a syntactic nominal phrase, not merely its head and
    # adjacent modifiers.  Its subtree also contains restrictive PP, ACL and
    # relative-clause material (``anyone with knowledge ...``, ``businesses
    # that handle waste``).  The governing normative predicate is the head of
    # the nominal and therefore cannot be pulled into this descendant set.
    return sorted(_descendants(head, children))


def _mention_text(tokens: list[dict], indices: list[int]) -> str:
    text = " ".join(str(tokens[index].get("text") or "") for index in indices)
    return " ".join(text.split())


def _position_rows(sentence_index: int, indices: set[int] | list[int]) -> list[list[int]]:
    return [[sentence_index, index] for index in sorted(set(indices))]


def _content_positions(
    groups: list[dict], positions: set[tuple[int, int]],
) -> set[tuple[int, int]]:
    return {
        (sentence_index, index)
        for sentence_index, index in positions
        if str(groups[sentence_index]["tokens"][index].get("pos") or "")
        not in {"PUNCT", "SPACE"}
    }


def _condition_for_roots(
    groups: list[dict], condition_heads: set[tuple[int, int]],
    condition_scope: set[tuple[int, int]], action_roots: set[tuple[int, int]],
) -> tuple[set[tuple[int, int]], set[tuple[int, int]]]:
    ranked_heads: list[tuple[tuple[int, int], tuple[int, int]]] = []
    for sentence_index, head_index in condition_heads:
        tokens = groups[sentence_index]["tokens"]
        current = head_index
        seen = set()
        intervening_predicates = 0
        while current not in seen and 0 <= current < len(tokens):
            seen.add(current)
            parent = tokens[current].get("head")
            if not isinstance(parent, int) or parent == current:
                break
            if (sentence_index, parent) in action_roots:
                markers = {
                    _lemma(tokens[child]) for child in _children(tokens).get(
                        head_index, []
                    )
                    if _lemma(tokens[child]) in CONDITION_MARKERS
                }
                temporal_only = bool(markers) and markers.issubset(
                    {"after", "before", "until"}
                )
                ranked_heads.append((
                    (intervening_predicates, int(temporal_only)),
                    (sentence_index, head_index),
                ))
                break
            if str(tokens[parent].get("pos") or "") in {"VERB", "AUX"}:
                intervening_predicates += 1
            current = parent
    selected_heads = set()
    if ranked_heads:
        nearest = min(rank for rank, _ in ranked_heads)
        selected_heads = {
            head for rank, head in ranked_heads if rank == nearest
        }
    elif len(condition_heads) == 1:
        selected_heads = set(condition_heads)
    selected_scope = set()
    for sentence_index, head_index in selected_heads:
        descendants = _descendants(
            head_index, _children(groups[sentence_index]["tokens"])
        )
        selected_scope.update(
            (sentence_index, index) for index in descendants
            if (sentence_index, index) in condition_scope
        )
    return selected_heads, selected_scope


def _expected_action_positions(
    groups: list[dict], action_roots: set[tuple[int, int]],
    condition_scope: set[tuple[int, int]], bearer: dict | None,
    cue_positions: set[tuple[int, int]],
) -> tuple[set[tuple[int, int]], set[tuple[int, int]]]:
    allowed: set[tuple[int, int]] = set()
    core: set[tuple[int, int]] = set()
    bearer_positions = {
        tuple(position) for position in (bearer or {}).get("span_positions", [])
        if isinstance(position, list) and len(position) == 2
    }
    for sentence_index, root in action_roots:
        tokens = groups[sentence_index]["tokens"]
        children = _children(tokens)
        effective_root = root
        # In ``may have to replace`` the modal carrier ``have`` is not the
        # regulated action.  The infinitival xcomp is the action predicate;
        # keeping ``have`` as the core creates a false missing-span signal.
        if _lemma(tokens[root]) in ACTION_CARRIER_LEMMAS:
            complements = [
                child for child in children.get(root, [])
                if str(tokens[child].get("dep") or "") in {"xcomp", "ccomp"}
                and str(tokens[child].get("pos") or "") in {"VERB", "AUX"}
            ]
            if complements:
                effective_root = complements[0]
        root_descendants = _descendants(effective_root, children)
        selected_sentence_roots = {
            index for sent, index in action_roots if sent == sentence_index
        }
        other_modal_subtrees = set()
        for index, token in enumerate(tokens):
            if (str(token.get("pos") or "") != "AUX"
                    or _lemma(token) not in MODAL_LEMMAS):
                continue
            head = token.get("head")
            if (isinstance(head, int) and head not in selected_sentence_roots):
                modal_subtree = _descendants(head, children)
                # An outer modal's subtree can contain the independently
                # selected nested or coordinated clause.  Blocking that whole
                # subtree would erase the very action being compared.
                if modal_subtree.isdisjoint(selected_sentence_roots):
                    other_modal_subtrees.update(modal_subtree)
        # An explicitly expressed passive ``by`` phrase is both a possible
        # norm-bearer candidate and an argument of the regulated predicate.
        # It must remain available to the action span; blocking it here makes
        # an extractive action such as ``be fixed by a plumber`` look too wide.
        bearer_role = str((bearer or {}).get("syntactic_role") or "")
        blocked_bearer_positions = (
            set() if bearer_role == "passive_agent" else bearer_positions
        )
        blocked = (
            set(condition_scope) | blocked_bearer_positions | cue_positions
            | {(sentence_index, index) for index in other_modal_subtrees}
        )
        cue_indices = [
            index for sent, index in cue_positions if sent == sentence_index
        ]
        cue_index = min(cue_indices, default=root)
        for index in root_descendants:
            position = (sentence_index, index)
            token = tokens[index]
            dep = str(token.get("dep") or "")
            if position in blocked:
                continue
            # Preposed legal-basis and discourse adjuncts (``For example``,
            # ``However``, ``Under the Act``) are descendants of the action
            # root in a dependency tree but are not part of the regulated act.
            # Keep only material after the normative cue, plus a negation or
            # adverb placed between the cue and predicate.
            if index < root and index < cue_index:
                continue
            if dep in {"aux", "auxpass", "mark"} and index != root:
                continue
            if str(token.get("pos") or "") not in {"PUNCT", "SPACE"}:
                allowed.add(position)

        core.add((sentence_index, effective_root))
        for child in children.get(root, []):
            dep = str(tokens[child].get("dep") or "")
            child_position = (sentence_index, child)
            if child_position in blocked or dep in _SUBJECT_DEPS:
                continue
            if child < root and child < cue_index:
                continue
            if child in {index for sent, index in action_roots
                         if sent == sentence_index}:
                core.add(child_position)
                continue
            if dep not in _CORE_ARGUMENT_DEPS:
                continue
            for index in _descendants(child, children):
                position = (sentence_index, index)
                token = tokens[index]
                if position in blocked:
                    continue
                if (index != child and str(token.get("pos") or "") in {"VERB", "AUX"}
                        and str(token.get("dep") or "") in _CLAUSAL_DEPS):
                    continue
                if str(token.get("pos") or "") not in {"PUNCT", "SPACE"}:
                    core.add(position)
    return core.intersection(allowed), allowed


# kimi-fixSR1 (valvur RULE_CLAUSE_PREPOSED_SCOPE=0 ennistab): cue-st eespool
# olev tegevusjuure alam (nt 'In many states', 'In California', 'After
# 1 January 2025') jaetakse _expected_action_positions reaga
# 'index < root and index < cue_index' action-spanidest VALJA -- see on
# teadlik valik, sest selline materjal ei kuulu reguleeritud toimingu
# teksti.  Kuid osa sellest materjalist piirab normi KEHTIVUSULATUST ja
# selle kadumist reeglist ei tohi vaikimisi lubatavaks pidada.
# _preposed_scope paljastab selle materjali eraldi valjana koos
# klassifikatsiooniga:
#   protected -- toeendatud ulatuspiirang (jurisdiktsioon, ajaline
#     kehtivus, erand, rakendusala); kadumine on ulatuse viga;
#   review -- ebaselge seos (kvantifitseeritud levik 'in many states',
#     eesmargafraas, hedge, muu adjunkt); kadumine nouab ulevaatust;
#   excluded -- diskursuseside, oiguslik alus voi anafoorne viide, mille
#     referent on valjaspool lauset; praegune kaitumine sailib.
_PREPOSED_DISCOURSE_RE = re.compile(
    r"^(?:for example|for instance|however|therefore|thus|hence|moreover|"
    r"furthermore|in addition|additionally|also|in fact|indeed|note that|"
    r"nevertheless|nonetheless|meanwhile|similarly|likewise|"
    r"finally|first|second|third)\b",
    re.IGNORECASE)
# kimi-fixSR2: 'under' on oiguslik alus AINULT koos nimetatud oigus-
# instrumendiga (sh mitmus) voi akronuum-programmiga ('the DWSRF');
# 'under these conditions' on kohaldumistingimus.
_PREPOSED_LEGAL_BASIS_RE = re.compile(
    r"^(?:under (?:the|this|that|these|those)(?: [\w-]+)*? "
    r"(?:acts?|sections?|parts?|rules?|regulations?|chapters?|articles?|"
    r"titles?|subsections?|paragraphs?|permits?|statutes?|ordinances?|"
    r"codes?|directives?)\b|"
    r"pursuant to\b|according to\b|"
    r"for (?:the )?purposes of\b|§|section \d|"
    r"\d+ c\.?f\.?r\.?\b|\d+ u\.?s\.?c\.?\b)", re.IGNORECASE)
# Akronuum-programm ('Under the DWSRF') -- tavalise tekstina, kuna
# klassifikaatori pohitekst on vaiketahtedega.
_PREPOSED_UNDER_PROGRAM_RE = re.compile(
    r"^Under (?:the|this|that) (?:[A-Z][\w-]*[A-Z\d]|[A-Z]{2,})\b")
_PREPOSED_APPLICABILITY_RE = re.compile(
    r"^under (?:these|those|the|such|aforementioned|certain) "
    r"(?:conditions?|circumstances?)\b", re.IGNORECASE)
# Anafoorsest viitest eristatakse: puhas analoogia ('as in the contract')
# on selgitav raamistus (excluded); ajaline kohaldumine ('at that time')
# ja eesmargi-anafoorika ('to do so') on review-taseme piirangud -- nende
# OLEMASOLU on piirang, kuigi referent on valjaspool lauset.
_PREPOSED_ANALOGY_RE = re.compile(r"^(?:as in\b|as with\b)", re.IGNORECASE)
_PREPOSED_ANAPHORIC_TIME_RE = re.compile(
    r"^(?:at that time\b|at this time\b)", re.IGNORECASE)
_PREPOSED_ANAPHORIC_PURPOSE_RE = re.compile(
    r"^(?:to do so\b|in doing so\b)", re.IGNORECASE)
_PREPOSED_EXCEPTION_RE = re.compile(
    r"^(?:except\b|excluding\b|barring\b|save for\b|apart from\b|"
    r"aside from\b|other than\b)", re.IGNORECASE)
_PREPOSED_TEMPORAL_HEAD_RE = re.compile(
    r"^(?:after|before|since|until|by|as of|from)\b", re.IGNORECASE)
_PREPOSED_DOMAIN_RE = re.compile(
    r"^in \w+ (?:cases|instances|situations|circumstances)\b", re.IGNORECASE)
_PREPOSED_QUANTIFIER_LEMMAS = {
    "many", "some", "several", "most", "few", "various", "certain",
    "numerous",
}
_PREPOSED_HEDGE_LEMMAS = {
    "generally", "typically", "usually", "normally", "often", "sometimes",
    "occasionally", "frequently",
}
_PREPOSED_IGNORE_POS = {"PUNCT", "SPACE", "ADP", "DET", "CCONJ", "SCONJ",
                        "PART"}

# kimi-fixSR2: seose kandvad markerlemmad ja nende loogilised klassid.
# Sisu-sonade leidumine iksi ei toeenda piirangu sailimist -- kaitsta tuleb
# seost (sees/valjas, enne/parast, tingimus/erand), kvantorit ja eitust.
_PREPOSED_MARKER_CLASSES = {
    "in": "inclusion", "within": "inclusion", "inside": "inclusion",
    "throughout": "inclusion", "across": "inclusion",
    "except": "exclusion", "excluding": "exclusion", "outside": "exclusion",
    "without": "exclusion", "save": "exclusion", "barring": "exclusion",
    "apart": "exclusion", "aside": "exclusion",
    "after": "temporal_after", "following": "temporal_after",
    "since": "temporal_after",
    "before": "temporal_before", "until": "temporal_before",
    "by": "temporal_before", "prior": "temporal_before",
    "for": "domain", "per": "domain",
    "under": "condition_under",
}
_PREPOSED_QUANTIFIER_CLASSES = {
    "all": "universal", "every": "universal", "each": "universal",
    "some": "existential", "several": "existential",
    "various": "existential", "certain": "existential",
    # kimi-fixSR3: 'most' on OMA klass -- enamik (>50%) ei ole
    # sama tahendusega kui suur mitte-enamikuline hulk ('many' /
    # 'numerous'); klassi uhine nimi ei toeenda samavaarsust.
    "many": "plural_quantity", "numerous": "plural_quantity",
    "most": "majority",
    "few": "few",
    "no": "none",
}
_PREPOSED_NEGATION_LEMMAS = {"not", "no", "never", "without", "nor"}


def _classify_preposed_phrase(
        tokens: list[dict], indices: list[int]) -> tuple[str, str] | None:
    """Classify one cue-preposed phrase; return (category, protection)."""
    texts = [str(tokens[i].get("text") or "") for i in indices]
    joined = " ".join(texts).strip().lower()
    content = [
        i for i in indices
        if str(tokens[i].get("pos") or "") not in _PREPOSED_IGNORE_POS
    ]
    if not content:
        return None
    if _PREPOSED_DISCOURSE_RE.search(joined):
        return "discourse", "excluded"
    if _PREPOSED_LEGAL_BASIS_RE.search(joined):
        return "legal_basis", "excluded"
    if _PREPOSED_UNDER_PROGRAM_RE.search(" ".join(texts).strip()):
        return "legal_basis", "excluded"
    if _PREPOSED_ANALOGY_RE.search(joined):
        return "analogy", "excluded"
    if _PREPOSED_APPLICABILITY_RE.search(joined):
        return "applicability_condition", "protected"
    if _PREPOSED_ANAPHORIC_TIME_RE.search(joined):
        return "temporal_anaphor", "review"
    if _PREPOSED_ANAPHORIC_PURPOSE_RE.search(joined):
        return "purpose", "review"
    if _PREPOSED_EXCEPTION_RE.search(joined):
        return "exception", "protected"
    # Eesmargafraas ENNE ajalist: 'To comply with the monthly MCL ...'
    # sisaldab DATE-enti ('monthly'), kuid on infinitiivne eesmark.
    if re.match(r"^to \w", joined) and any(
            str(tokens[i].get("pos") or "") == "VERB" for i in indices):
        return "purpose", "review"
    # 'For retraining, ...' (gerundiline deverbaal) on eesmark, mitte
    # rakendusala; 'For facilities/personnel actions ...' on rakendusala.
    if re.match(r"^for\b", joined):
        pobj = next(
            (str(tokens[i].get("text") or "").casefold()
             for i in indices
             if str(tokens[i].get("dep") or "") == "pobj"),
            "")
        if pobj.endswith("ing"):
            return "purpose", "review"
        return "application_domain", "protected"
    ents = {str(tokens[i].get("ent_type") or "") for i in indices}
    if ents & {"DATE", "TIME"}:
        return "temporal", "protected"
    if _PREPOSED_TEMPORAL_HEAD_RE.search(joined) and any(
            str(tokens[i].get("pos") or "") == "NUM"
            or any(ch.isdigit() for ch in str(tokens[i].get("text") or ""))
            for i in indices):
        return "temporal", "protected"
    lemmas = {_lemma(tokens[i]) for i in indices}
    # Kvantifitseeritud levik ENNE jurisdiktsiooni: 'in many states' ei
    # nimeta konkreetset jurisdiktsiooni -- leviku kirjeldus, review-tase.
    if lemmas & _PREPOSED_QUANTIFIER_LEMMAS:
        return "quantified_spread", "review"
    if any(str(tokens[i].get("ent_type") or "") in {"GPE", "LOC"}
           and str(tokens[i].get("text") or "")[:1].isupper()
           for i in indices):
        return "jurisdiction", "protected"
    if _PREPOSED_DOMAIN_RE.search(joined):
        return "application_domain", "protected"
    if lemmas & _PREPOSED_HEDGE_LEMMAS:
        return "hedge", "review"
    return "adjunct", "review"


def _preposed_relation_signature(
        tokens: list[dict], indices: list[int]) -> dict:
    """Cue-eelse fraasi loogiline signatuur: dominantne seosemarker,
    kvantor ja eitus.  Sisusõnad (mis asenduvad kattuvuskontrollis) siia
    EI kuulu -- signatuur kannab just fraasi seose tähendust.
    """
    marker = ""
    marker_class = ""
    quantifier = ""
    negated = False
    for index in indices:
        lemma = _lemma(tokens[index])
        if not marker and lemma in _PREPOSED_MARKER_CLASSES:
            marker = lemma
            marker_class = _PREPOSED_MARKER_CLASSES[lemma]
        if not quantifier and lemma in _PREPOSED_QUANTIFIER_CLASSES:
            quantifier = lemma
        if lemma in _PREPOSED_NEGATION_LEMMAS:
            negated = True
    return {
        "marker": marker,
        "marker_class": marker_class,
        "quantifier": quantifier,
        "negated": negated,
    }


def _preposed_scope(
    groups: list[dict], action_roots: set[tuple[int, int]],
    condition_scope: set[tuple[int, int]], bearer: dict | None,
    cue_positions: set[tuple[int, int]],
) -> list[dict]:
    """Cue-st eespool olevad tegevusjuure (voi ankru) alamad fraas kaupa.

    Kasutab samu valistusi nagu _expected_action_positions (kandja span,
    tingimusskoop, cue, subjekti-deps), nii et tulem on komponentide
    oodatud spanidega disjunktne.  Mitme klausli korral koostatakse
    iga klausli piirang ainult SELLE klausli juurtest/ankrust -- ulekanne
    teisele klauslile on valistatud.
    """
    if os.environ.get("RULE_CLAUSE_PREPOSED_SCOPE", "1") == "0":
        return []
    bearer_positions = {
        tuple(position) for position in (bearer or {}).get("span_positions", [])
        if isinstance(position, list) and len(position) == 2
    }
    blocked = set(condition_scope) | bearer_positions | set(cue_positions)
    results = []
    seen = set()
    for sentence_index, root in sorted(action_roots):
        if not (0 <= sentence_index < len(groups)):
            continue
        tokens = groups[sentence_index]["tokens"]
        if not (0 <= root < len(tokens)):
            continue
        children = _children(tokens)
        cue_indices = [
            index for sent, index in cue_positions if sent == sentence_index
        ]
        boundary = min([root] + cue_indices)
        # Kinnitusvoimalused: klausli tegevusjuur JA ankru-token ise.
        # Passiivse 'X is required to Y' ankru ('required') voib olla
        # tegevusjuure ('report') vanem, mistottu juure alamate kontroll
        # uksi cue-eelset fraasi ei pruugi katta.
        attach_points = {root} | {
            index for index in cue_indices if 0 <= index < len(tokens)
        }
        for attach in sorted(attach_points):
            for child in children.get(attach, []):
                if child >= boundary or (sentence_index, child) in blocked:
                    continue
                dep = str(tokens[child].get("dep") or "")
                if (dep in _SUBJECT_DEPS
                        or dep in {"aux", "auxpass", "mark", "punct"}):
                    continue
                phrase = sorted(
                    index for index in _descendants(child, children)
                    if index < boundary
                    and (sentence_index, index) not in blocked
                    and str(tokens[index].get("pos") or "")
                    not in {"PUNCT", "SPACE"}
                )
                if not phrase:
                    continue
                key = (sentence_index, tuple(phrase))
                if key in seen:
                    continue
                seen.add(key)
                classified = _classify_preposed_phrase(tokens, phrase)
                if classified is None:
                    continue
                category, protection = classified
                results.append({
                    "positions": [
                        [sentence_index, index] for index in phrase
                    ],
                    "text": " ".join(
                        str(tokens[index].get("text") or "")
                        for index in phrase),
                    "category": category,
                    "protection": protection,
                    "relation": _preposed_relation_signature(tokens, phrase),
                })
    return results


def _condition_partition(groups: list[dict]) -> tuple[set[tuple[int, int]], set[tuple[int, int]]]:
    heads: set[tuple[int, int]] = set()
    scope: set[tuple[int, int]] = set()
    for sentence_index, group in enumerate(groups):
        tokens = group["tokens"]
        children = _children(tokens)
        for index, token in enumerate(tokens):
            head = token.get("head")
            marker_dependency = str(token.get("dep") or "")
            head_is_clause = (
                isinstance(head, int) and 0 <= head < len(tokens)
                and str(tokens[head].get("pos") or "") in {"VERB", "AUX"}
                and str(tokens[head].get("dep") or "")
                in {"advcl", "ccomp", "relcl", "acl"}
            )
            if (_lemma(token) in CONDITION_MARKERS
                    and marker_dependency in {"mark", "advmod"}
                    and head_is_clause):
                heads.add((sentence_index, head))
                scope.update((sentence_index, child) for child in _descendants(head, children))
    return heads, scope


def _anchor_candidates(
    groups: list[dict], method: str, rule_type: str,
    condition_scope: set[tuple[int, int]],
) -> list[dict]:
    anchors = []
    for sentence_index, group in enumerate(groups):
        tokens = group["tokens"]
        sentence_anchors = []
        roots = []
        for index, token in enumerate(tokens):
            pos = str(token.get("pos") or "")
            dep = str(token.get("dep") or "")
            lemma = _lemma(token)
            if dep == "ROOT" and pos in {"VERB", "AUX"}:
                roots.append(index)
            if (pos == "AUX" and lemma in MODAL_LEMMAS
                    and isinstance(token.get("head"), int)):
                head = int(token["head"])
                if (sentence_index, head) not in condition_scope:
                    sentence_anchors.append({
                        "sentence_index": sentence_index,
                        "token_index": head,
                        "cue_index": index,
                        "cue": lemma,
                        "kind": "modal",
                        "depth": _depth(tokens, head),
                    })
            if (pos in {"VERB", "AUX"}
                    and lemma in LEXICAL_NORMATIVE_PREDICATES
                    and (sentence_index, index) not in condition_scope):
                sentence_anchors.append({
                    "sentence_index": sentence_index,
                    "token_index": index,
                    "cue_index": index,
                    "cue": lemma,
                    "kind": "lexical_normative",
                    "depth": _depth(tokens, index),
                })
            if (pos == "ADJ" and lemma == "eligible"
                    and any(
                        str(tokens[child].get("dep") or "") == "xcomp"
                        for child in _children(tokens).get(index, [])
                    )):
                sentence_anchors.append({
                    "sentence_index": sentence_index,
                    "token_index": index,
                    "cue_index": index,
                    "cue": lemma,
                    "kind": "lexical_normative",
                    "depth": _depth(tokens, index),
                })
            if (rule_type == "constitutive" and pos in {"VERB", "AUX"}
                    and lemma in CONSTITUTIVE_PREDICATES):
                sentence_anchors.append({
                    "sentence_index": sentence_index,
                    "token_index": index,
                    "cue_index": index,
                    "cue": lemma,
                    "kind": "constitutive",
                    "depth": _depth(tokens, index),
                })

        if sentence_anchors:
            # Preserve every independently detected normative clause. A source
            # can contain an outer descriptive modal and a nested deontic modal;
            # alignment with one extracted rule happens only after discovery.
            anchors.extend(sentence_anchors)
        elif method in STRUCTURAL_METHODS:
            for index in roots:
                if (sentence_index, index) not in condition_scope:
                    anchors.append({
                        "sentence_index": sentence_index,
                        "token_index": index,
                        "cue_index": index,
                        "cue": "imperative" if method == "operational_signal" else "structural",
                        "kind": "imperative" if method == "operational_signal" else "structural",
                        "depth": 0,
                    })
    return anchors


def _action_roots(
    groups: list[dict], anchors: list[dict],
    condition_scope: set[tuple[int, int]],
) -> set[tuple[int, int]]:
    roots: set[tuple[int, int]] = set()
    for anchor in anchors:
        sentence_index = anchor["sentence_index"]
        index = anchor["token_index"]
        tokens = groups[sentence_index]["tokens"]
        children = _children(tokens)
        lemma = _lemma(tokens[index])
        complements = [
            child for child in children.get(index, [])
            if str(tokens[child].get("dep") or "") in {"xcomp", "ccomp", "advcl"}
            and str(tokens[child].get("pos") or "") in {"VERB", "AUX"}
            # A fronted purpose adjunct can be attached directly to the
            # lexical cue (``To demonstrate X, rules require Y to Z``).  It
            # motivates the requirement but is not one of its regulated acts.
            and child > index
        ]
        seeds = complements if anchor["kind"] == "lexical_normative" and complements else [index]
        pending = list(seeds)
        while pending:
            current = pending.pop()
            position = (sentence_index, current)
            if position in roots or position in condition_scope:
                continue
            roots.add(position)
            current_lemma = _lemma(tokens[current])
            for child in children.get(current, []):
                dep = str(tokens[child].get("dep") or "")
                has_own_modal = any(
                    str(tokens[grandchild].get("dep") or "") == "aux"
                    and _lemma(tokens[grandchild]) in MODAL_LEMMAS
                    for grandchild in children.get(child, [])
                )
                # A coordinated predicate with its own modal is a separate
                # normative clause. An unmarked conjunct inherits the current
                # modal and remains part of this clause.
                if dep == "conj" and has_own_modal:
                    continue
                follows = dep == "conj" or (
                    dep in {"xcomp", "ccomp", "advcl"}
                    and current_lemma in {"allow", "authorize", "compel",
                                          "encourage", "eligible", "mandate",
                                          "obligate", "permit", "prohibit",
                                          "recommend", "require"}
                )
                if follows and str(tokens[child].get("pos") or "") in {"VERB", "AUX"}:
                    pending.append(child)
    return roots


def _candidate_for_anchor(groups: list[dict], anchor: dict, action_roots: set[tuple[int, int]]) -> dict | None:
    sentence_index = anchor["sentence_index"]
    anchor_index = anchor["token_index"]
    tokens = groups[sentence_index]["tokens"]
    children = _children(tokens)
    candidate_index = None
    role = "subject"

    action_indices = sorted(index for sent, index in action_roots if sent == sentence_index)
    primary = action_indices[0] if action_indices else anchor_index
    action_children = children.get(primary, [])
    if anchor["kind"] == "lexical_normative" and primary == anchor_index:
        has_action_complement = any(
            str(tokens[child].get("dep") or "") in {"xcomp", "ccomp", "advcl"}
            for child in children.get(anchor_index, [])
        )
        has_nominal_object = any(
            str(tokens[child].get("dep") or "") in {"dobj", "obj"}
            for child in children.get(anchor_index, [])
        )
        if has_nominal_object and not has_action_complement:
            return None
    passive_agents = []
    for child in action_children:
        dependency = str(tokens[child].get("dep") or "")
        if dependency not in {"agent", "prep"} or _lemma(tokens[child]) != "by":
            continue
        candidates = [
            grandchild for grandchild in children.get(child, [])
            if str(tokens[grandchild].get("dep") or "") in {"pobj", "obj"}
        ]
        if dependency == "prep":
            # Parser fall-back for a genuine passive ``by`` phrase.  Ordinary
            # adjuncts such as ``by December`` and ``by mail`` must not become
            # the norm bearer.
            candidates = [
                candidate for candidate in candidates
                if norm_bearer_evidence(
                    _lemma(tokens[candidate]),
                    _mention_text(
                        tokens,
                        _mention_indices(tokens, candidate, children),
                    ),
                    str(tokens[candidate].get("ent_type") or ""),
                    str(tokens[candidate].get("pos") or ""),
                    "passive_agent",
                    _lemma(tokens[primary]),
                ).get("decision") == "accepted"
            ]
        passive_agents.extend(candidates)
    if passive_agents:
        candidate_index = passive_agents[0]
        role = "passive_agent"
    else:
        subjects = [
            child for child in action_children
            if str(tokens[child].get("dep") or "") in {"nsubj", "nsubjpass"}
        ]
        if subjects:
            candidate_index = subjects[0]
            role = (
                "patient"
                if str(tokens[candidate_index].get("dep") or "") == "nsubjpass"
                else "subject"
            )

    if candidate_index is None and anchor["kind"] == "lexical_normative":
        anchor_head = tokens[anchor_index].get("head")
        if isinstance(anchor_head, int) and 0 <= anchor_head < len(tokens):
            head_subjects = [
                child for child in children.get(anchor_head, [])
                if str(tokens[child].get("dep") or "") in {"nsubj", "nsubjpass"}
            ]
            anchor_lemma = _lemma(tokens[anchor_index])
            eligible_copula = anchor_lemma == "eligible"
            passive_target = (
                head_subjects
                and str(tokens[head_subjects[0]].get("dep") or "") == "nsubjpass"
                and anchor_lemma in _CONTROLLED_PASSIVE_LEMMAS
            )
            if head_subjects and (eligible_copula or passive_target):
                candidate_index = head_subjects[0]
                role = (
                    "inherited_object"
                    if str(tokens[candidate_index].get("dep") or "") == "nsubjpass"
                    else "subject"
                )

    if candidate_index is None and anchor["kind"] == "lexical_normative":
        anchor_children = children.get(anchor_index, [])
        target_objects = [
            child for child in anchor_children
            if str(tokens[child].get("dep") or "") in {"dobj", "obj", "dative"}
        ]
        if target_objects:
            candidate_index = target_objects[0]
            role = "inherited_object"
        else:
            subjects = [
                child for child in anchor_children
                if str(tokens[child].get("dep") or "") in {"nsubj", "nsubjpass"}
            ]
            if subjects:
                candidate_index = subjects[0]
                candidate_dep = str(tokens[candidate_index].get("dep") or "")
                role = (
                    "patient" if candidate_dep == "nsubjpass" else "subject"
                )
                # kimi-fixPB1 (valvur RULE_CLAUSE_PASSIVE_BEARER=0 ennistab
                # vana rolli): passiivse normatiivpredikaadi nsubjpass-subjekt
                # on aktiivparalleelvormi OBJEKT ehk normi adressaat
                # ('Permitted facilities are required to submit' =
                # '[EPA] requires facilities to submit') -- sama roll
                # 'inherited_object' nagu ROOT-kinnituse harus (2). Aga ainult
                # siis, kui kontrollitud tegevusjuur on olemas ja AKIIVNE:
                # 'The report is required to BE SUBMITTED' puhul on subjekt
                # tegevuse patsient, mitte adressaat, ja jaab rolli
                # 'patient'. Ressursivajadus ('Additional time is required to
                # complete...') saab rolli, kuid leksikaalne toendus
                # (norm_bearer_evidence) otsustab adressaadiks sobimatuse
                # eraldi -- rolli muutus uksi ei aktsepteeri kedagi.
                if (
                    candidate_dep == "nsubjpass"
                    and role == "patient"
                    and os.environ.get(
                        "RULE_CLAUSE_PASSIVE_BEARER", "1") == "1"
                    and _lemma(tokens[anchor_index])
                    in _CONTROLLED_PASSIVE_LEMMAS
                    and action_indices
                    and not any(
                        str(tokens[grandchild].get("dep") or "") == "auxpass"
                        for grandchild in children.get(primary, [])
                    )
                ):
                    role = "inherited_object"

    if candidate_index is None:
        return None
    if _lemma(tokens[candidate_index]) in {"that", "which", "who", "whom"}:
        predicate = tokens[primary]
        predicate_head = predicate.get("head")
        if (str(predicate.get("dep") or "") in {"relcl", "acl"}
                and isinstance(predicate_head, int)
                and 0 <= predicate_head < len(tokens)
                and str(tokens[predicate_head].get("pos") or "") in {"NOUN", "PROPN", "PRON"}):
            candidate_index = predicate_head
        elif str(predicate.get("dep") or "") == "advcl" and isinstance(predicate_head, int):
            antecedents = [
                index for index in range(candidate_index - 1, -1, -1)
                if tokens[index].get("head") == predicate_head
                and str(tokens[index].get("dep") or "")
                in {"nsubj", "nsubjpass", "dobj", "obj", "iobj", "attr", "oprd"}
                and str(tokens[index].get("pos") or "") in {"NOUN", "PROPN", "PRON"}
            ]
            if antecedents:
                candidate_index = antecedents[0]
    token = tokens[candidate_index]
    mention_indices = _mention_indices(tokens, candidate_index, children)
    evidence = norm_bearer_evidence(
        _lemma(token), _mention_text(tokens, mention_indices),
        str(token.get("ent_type") or ""), str(token.get("pos") or ""), role,
        _lemma(tokens[primary]),
    )
    evidence.update({
        "sentence_index": sentence_index,
        "token_index": candidate_index,
        "head": _lemma(token),
        "span_positions": _position_rows(sentence_index, mention_indices),
    })
    return evidence


def analyze_normative_clause(
    groups: list[dict], source_sentence: str = "", method: str = "",
    rule_type: str = "normative",
) -> dict[str, Any]:
    condition_heads, condition_scope = _condition_partition(groups)
    anchors = _anchor_candidates(groups, method, rule_type, condition_scope)
    clause_candidates = []
    for anchor in anchors:
        candidate_roots = _action_roots(groups, [anchor], condition_scope)
        bearer = _candidate_for_anchor(groups, anchor, candidate_roots)
        candidate_condition_heads, candidate_condition_scope = _condition_for_roots(
            groups, condition_heads, condition_scope, candidate_roots,
        )
        cue_positions = {(anchor["sentence_index"], anchor["cue_index"])}
        action_core, action_allowed = _expected_action_positions(
            groups, candidate_roots, candidate_condition_scope, bearer,
            cue_positions,
        )
        explicit_bearer = (
            bearer if bearer and (
                bearer.get("syntactic_role") != "patient"
                or bearer.get("decision") == "accepted"
            ) else None
        )
        condition_content = _content_positions(groups, candidate_condition_scope)
        condition_content.difference_update(cue_positions)
        condition_content = {
            position for position in condition_content
            if str(groups[position[0]]["tokens"][position[1]].get("dep") or "")
            != "mark"
        }
        candidate_clause_scope = (
            set(action_allowed) | set(candidate_condition_scope)
            | set(candidate_roots)
        )
        preposed_scope = _preposed_scope(
            groups, candidate_roots, candidate_condition_scope, bearer,
            cue_positions,
        )
        clause_candidates.append({
            "anchor": anchor,
            "action_roots": [list(position) for position in sorted(candidate_roots)],
            "norm_bearer_candidate": bearer,
            "preposed_scope": preposed_scope,
            "condition_heads": [
                list(position) for position in sorted(candidate_condition_heads)
            ],
            "condition_scope": [
                list(position) for position in sorted(candidate_condition_scope)
            ],
            "expected_spans": {
                "agent_core": (
                    [[explicit_bearer["sentence_index"],
                      explicit_bearer["token_index"]]]
                    if explicit_bearer else []
                ),
                "agent_allowed": list(
                    (explicit_bearer or {}).get("span_positions", [])
                ),
                "condition": [
                    list(position) for position in sorted(condition_content)
                ],
                "action_core": [
                    list(position) for position in sorted(action_core)
                ],
                "action_allowed": [
                    list(position) for position in sorted(action_allowed)
                ],
            },
            "clause_scope": [
                list(position) for position in sorted(candidate_clause_scope)
            ],
        })
    action_roots = {
        tuple(position)
        for candidate in clause_candidates
        for position in candidate["action_roots"]
    }
    candidates = []
    seen = set()
    for clause_candidate in clause_candidates:
        candidate = clause_candidate.get("norm_bearer_candidate")
        if candidate:
            key = (candidate["sentence_index"], candidate["token_index"], candidate["syntactic_role"])
            if key not in seen:
                seen.add(key)
                candidates.append(candidate)

    decisions = {candidate["decision"] for candidate in candidates}
    if "accepted" in decisions:
        bearer_status = "accepted"
    elif "rejected" in decisions:
        bearer_status = "rejected"
    elif decisions.intersection({"review", "not_expressed"}):
        bearer_status = "review"
    elif any(anchor["kind"] == "imperative" for anchor in anchors):
        bearer_status = "implicit"
    else:
        bearer_status = "unresolved"

    clause_scope = {
        tuple(position)
        for candidate in clause_candidates
        for position in candidate.get("clause_scope", [])
    }
    expected_spans = (
        dict(clause_candidates[0].get("expected_spans") or {})
        if len(clause_candidates) == 1 else {}
    )
    preposed_scope = (
        list(clause_candidates[0].get("preposed_scope") or [])
        if len(clause_candidates) == 1 else []
    )
    return {
        "analysis_version": CLAUSE_ANALYSIS_VERSION,
        "status": "parsed" if anchors and action_roots else "unresolved",
        "anchors": anchors,
        "clause_candidates": clause_candidates,
        "preposed_scope": preposed_scope,
        "condition_heads": [list(position) for position in sorted(condition_heads)],
        "condition_scope": [list(position) for position in sorted(condition_scope)],
        "action_roots": [list(position) for position in sorted(action_roots)],
        "clause_scope": [list(position) for position in sorted(clause_scope)],
        "expected_spans": expected_spans,
        "norm_bearer_status": bearer_status,
        "norm_bearer_candidates": candidates,
    }
