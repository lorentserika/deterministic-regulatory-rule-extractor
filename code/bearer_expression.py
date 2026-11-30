"""Normikandja väljendatus ja tegevuse tegija (claude-bearer-20261130).

Puhas, deterministlik abimoodul. Eristab kaht asja, mis passiivis lahku lähevad:

* **normikandja väljendatus** (``bearer_status``) -- kas lähtelause nimetab, kellele
  norm on suunatud;
* **tegevuse tegija** (``action_performer``) -- by-fraasiga väljendatud tegija
  (``Reports must be submitted by the operator``).

By-fraasi tegijat EI tõsteta normikandjaks (``promoted_to_bearer`` on alati False):
``The applicant must be represented by a sponsor`` kohustab taotlejat, mitte
sponsorit. Moodul ei täida puuduvat kandjat ühegi oletusega.

Olemasolev ``agent`` väli ei muutu: passiivis on seal patsient (renderduse
kontrakt). ``agent_field_role`` ütleb ainult, mis rollis see tekst lähtelauses on.
"""
from __future__ import annotations

from typing import Any, Iterable

from norm_bearer_semantics import norm_bearer_evidence, NON_NORM_BEARER

BEARER_EXPRESSION_VERSION = "bearer-expression-1.1"

EXPRESSED = "expressed"
UNEXPRESSED = "unexpressed"
UNRESOLVED = "unresolved"
IMPLICIT_ADDRESSEE = "implicit_addressee"


def _rows(positions: Iterable) -> set[tuple[int, int]]:
    return {
        (int(p[0]), int(p[1])) for p in positions or []
        if isinstance(p, (list, tuple)) and len(p) == 2
    }


def _subtree(tokens: list[dict], root: int) -> list[int]:
    children: dict[int, list[int]] = {}
    for index, token in enumerate(tokens):
        head = token.get("head")
        if isinstance(head, int) and head != index:
            children.setdefault(head, []).append(index)
    out, stack, seen = [], [root], set()
    while stack:
        current = stack.pop()
        if current in seen or not 0 <= current < len(tokens):
            continue
        seen.add(current)
        out.append(current)
        stack.extend(children.get(current, []))
    return sorted(out)


def _text(tokens: list[dict], indices: list[int]) -> str:
    return " ".join(str(tokens[i].get("text") or "") for i in indices).strip()


def _performer_type(evidence: dict) -> str:
    """Lexical evidence about the by-object, independent of norm-bearer policy.

    The old bearer policy allows artifacts as action-capable. That does not
    establish whether a system is an actor or an instrument in this clause.
    Uncertain cases therefore remain explicit instead of being called agents.
    """
    accepted_by = set(evidence.get("accepted_by") or [])
    if "personal_pronoun" in accepted_by:
        return "agentive"
    if (evidence.get("ent_type") in {"PERSON", "ORG"}
            and "named_entity" in accepted_by):
        return "agentive"
    senses = evidence.get("synsets") or []
    if any(s.get("agentive") for s in senses[:2]):
        return "agentive"
    if (evidence.get("wordnet_policy") == NON_NORM_BEARER
            or evidence.get("technical_policy") == NON_NORM_BEARER):
        return "non_agentive_adjunct"
    return "unresolved"


def find_by_phrase_performers(
    groups: list[dict], action_roots: Iterable = (),
) -> list[dict[str, Any]]:
    """By-fraasi tegijad (spaCy ``agent`` + ``pobj``) valitud tegevusjuurte küljes.

    Iga kandidaat saab ``performer_type``:
    ``agentive`` (norm_bearer_evidence aktsepteerib passive_agent rollis) või
    ``non_agentive_adjunct`` (nt vahend ``by vitrification``, ``by data``).
    Ajamäärus ``by Friday`` on spaCy-s tavaliselt ``prep``, mitte ``agent``, ja
    jääb siit välja.
    """
    roots = _rows(action_roots)
    found = []
    for sentence_index, group in enumerate(groups or []):
        tokens = group.get("tokens") or []
        for index, token in enumerate(tokens):
            if str(token.get("dep") or "") != "agent":
                continue
            head = token.get("head")
            if not isinstance(head, int) or not 0 <= head < len(tokens):
                continue
            if roots and (sentence_index, head) not in roots:
                continue
            pobj = next((
                j for j, child in enumerate(tokens)
                if child.get("head") == index
                and str(child.get("dep") or "") in {"pobj", "obj"}
            ), None)
            if pobj is None:
                continue
            mention = _subtree(tokens, pobj)
            text = _text(tokens, mention)
            evidence = norm_bearer_evidence(
                str(tokens[pobj].get("lemma") or "").lower(), text,
                str(tokens[pobj].get("ent_type") or ""),
                str(tokens[pobj].get("pos") or ""), "passive_agent",
                str(tokens[head].get("lemma") or "").lower(),
            )
            found.append({
                "text": text,
                "head": str(tokens[pobj].get("lemma") or "").lower(),
                "span_positions": [[sentence_index, i] for i in mention],
                "predicate": {
                    "lemma": str(tokens[head].get("lemma") or "").lower(),
                    "position": [sentence_index, head],
                },
                "method": "spacy_dep_agent",
                "performer_type": _performer_type(evidence),
                "evidence_decision": evidence.get("decision"),
                "performer_evidence": {
                    "wordnet_policy": evidence.get("wordnet_policy"),
                    "accepted_by": evidence.get("accepted_by"),
                    "interpretation": "lexical evidence; no automatic bearer assignment",
                },
                "promoted_to_bearer": False,
            })
    return found


def derive_bearer_expression(
    groups: list[dict], bearer_candidates: Iterable[dict],
    agent_text: str, clause_signature: dict | None = None,
    imperative: bool = False,
) -> dict[str, Any]:
    """Tagasta kandja väljendatuse kirje (ei muuda sisendeid)."""
    clause_signature = clause_signature or {}
    candidates = [c for c in bearer_candidates or [] if isinstance(c, dict)]
    roles = [(str(c.get("syntactic_role") or ""), str(c.get("decision") or ""))
             for c in candidates]
    performers = find_by_phrase_performers(
        groups, clause_signature.get("action_roots") or [],
    )
    if imperative and not candidates:
        status, reason = IMPLICIT_ADDRESSEE, "imperative clause; addressee is the implicit second person"
    elif any(r in {"subject", "inherited_object"} and d == "accepted" for r, d in roles):
        status, reason = EXPRESSED, "accepted subject bearer in the selected clause"
    elif any(r == "patient" and d == "not_expressed" for r, d in roles) and len(candidates) == 1:
        status, reason = UNEXPRESSED, "passive clause; the only subject is a non-agentive patient"
    elif any(r == "passive_agent" for r, _ in roles):
        # Olemasolev signatuur aktsepteerib by-fraasi kandjana; siin hoitakse see
        # tegevuse tegijana ja kandja jääb väljendamata (ei tõsteta automaatselt).
        status, reason = UNRESOLVED, (
            "a by-phrase performer is expressed; whether it bears the norm "
            "is not established by the dependency role alone"
        )
    else:
        status, reason = UNRESOLVED, "bearer expression could not be established from the clause analysis"
    agent_role = "unknown"
    agent_norm = " ".join(str(agent_text or "").lower().split())
    for candidate in candidates:
        if " ".join(str(candidate.get("text") or "").lower().split()) == agent_norm and agent_norm:
            agent_role = {
                "patient": "passive_patient", "subject": "bearer",
                "inherited_object": "bearer", "passive_agent": "action_performer",
            }.get(str(candidate.get("syntactic_role") or ""), "unknown")
    return {
        "version": BEARER_EXPRESSION_VERSION,
        "bearer_status": status,
        "reason": reason,
        "agent_field_role": agent_role,
        "action_performer": performers[0] if performers else None,
        "action_performer_candidates": performers,
        "addressee_assignable": status in {EXPRESSED, IMPLICIT_ADDRESSEE},
    }
