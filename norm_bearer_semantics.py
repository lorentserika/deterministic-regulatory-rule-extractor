"""Shared deterministic M0 norm-bearer policy and explainable evidence.

The policy distinguishes a referent's lexical potential from its actual
syntactic role in one clause.  WordNet and NER provide lexical evidence; the
dependency role decides whether the referent is presented as the actor or as
an animate passive subject that can still hold the deontic position.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

from nltk.corpus import wordnet as _wn


POTENTIAL_NORM_BEARER = "POTENTIAL_NORM_BEARER"
CONTEXT_DEPENDENT = "CONTEXT_DEPENDENT"
NON_NORM_BEARER = "NON_NORM_BEARER"

WORDNET_POTENTIAL_CLASSES = {"noun.person"}
WORDNET_CONTEXT_CLASSES = {
    "noun.Tops", "noun.artifact", "noun.cognition", "noun.group",
    "noun.location",
}
WORDNET_NON_BEARER_CLASSES = {
    "noun.act", "noun.animal", "noun.attribute", "noun.body",
    "noun.communication", "noun.event", "noun.feeling", "noun.food",
    "noun.motive", "noun.object", "noun.phenomenon", "noun.plant",
    "noun.possession", "noun.process", "noun.quantity", "noun.relation",
    "noun.shape", "noun.state", "noun.substance", "noun.time",
}

TECHNICAL_POTENTIAL_GROUPS = {"NER_ORG", "NER_PERSON"}
TECHNICAL_CONTEXT_GROUPS = {
    "NER_FAC", "NER_GPE", "NER_NORP", "NO_WORDNET_SYNSET", "PRONOUN",
    "WSD_UNCERTAIN",
}
TECHNICAL_NON_BEARER_GROUPS = {
    "NER_CARDINAL", "NER_DATE", "NER_LANGUAGE", "NER_LAW", "NER_MONEY",
    "NER_PERCENT", "NER_PRODUCT", "NER_WORK_OF_ART",
}

WORDNET_CLASS_POLICY = {
    **{name: POTENTIAL_NORM_BEARER for name in WORDNET_POTENTIAL_CLASSES},
    **{name: CONTEXT_DEPENDENT for name in WORDNET_CONTEXT_CLASSES},
    **{name: NON_NORM_BEARER for name in WORDNET_NON_BEARER_CLASSES},
}
TECHNICAL_GROUP_POLICY = {
    **{name: POTENTIAL_NORM_BEARER for name in TECHNICAL_POTENTIAL_GROUPS},
    **{name: CONTEXT_DEPENDENT for name in TECHNICAL_CONTEXT_GROUPS},
    **{name: NON_NORM_BEARER for name in TECHNICAL_NON_BEARER_GROUPS},
}

assert len(WORDNET_CLASS_POLICY) == 26
assert len(TECHNICAL_GROUP_POLICY) == 16

AGENTIVE_SYNSETS = {
    "person.n.01", "social_group.n.01", "organization.n.01",
    "causal_agent.n.01",
}
ACTION_CAPABLE_CONTEXT_CLASSES = {
    "noun.artifact", "noun.cognition", "noun.group", "noun.location",
}
AGENT_PRONOUNS = {"you", "we", "they", "i", "he", "she", "one", "who", "whom"}


def norm_bearer_group_policy(group: str) -> str:
    return (WORDNET_CLASS_POLICY.get(group)
            or TECHNICAL_GROUP_POLICY.get(group)
            or CONTEXT_DEPENDENT)


def synset_is_agentive(synset: Any) -> bool:
    return any(
        hypernym.name() in AGENTIVE_SYNSETS
        for path in synset.hypernym_paths()
        for hypernym in path
    )


@lru_cache(maxsize=8192)
def word_norm_bearer_policy(word: str) -> str:
    synsets = _wn.synsets((word or "").lower(), pos="n")
    if not synsets:
        return TECHNICAL_GROUP_POLICY["NO_WORDNET_SYNSET"]
    policies = {norm_bearer_group_policy(synset.lexname()) for synset in synsets}
    if policies == {POTENTIAL_NORM_BEARER}:
        return POTENTIAL_NORM_BEARER
    if policies == {NON_NORM_BEARER}:
        return NON_NORM_BEARER
    return CONTEXT_DEPENDENT


@lru_cache(maxsize=8192)
def word_is_animate(word: str, allow_context: bool = False) -> bool:
    policy = word_norm_bearer_policy(word)
    if policy == POTENTIAL_NORM_BEARER:
        return True
    if policy != CONTEXT_DEPENDENT or not allow_context:
        return False
    synsets = _wn.synsets((word or "").lower(), pos="n")
    if not synsets:
        return False
    # iter9: ka POSITIIVSE klassi (noun.person) esmane tahendus voi
    # kanooniline isiku-sunset (person.n.01) on tegevusvoimeline -- muidu
    # jaavad 'person'/'persons' (segu-tahendused -> CONTEXT_DEPENDENT)
    # valesti mitte-agentiivseks.
    if (synsets[0].lexname() in (ACTION_CAPABLE_CONTEXT_CLASSES
                                 | WORDNET_POTENTIAL_CLASSES)
            or synsets[0].name() in AGENTIVE_SYNSETS
            or synset_is_agentive(synsets[0])):
        return True
    agentive_count = sum(synset_is_agentive(synset) for synset in synsets)
    return agentive_count > len(synsets) / 2


def is_agentive_text(text: str, allow_context: bool = False) -> bool:
    words = re.findall(r"[a-z]+", str(text or "").lower())
    if any(word in AGENT_PRONOUNS for word in words):
        return True
    return any(
        word_is_animate(word, allow_context)
        or (word.endswith("s") and word_is_animate(word[:-1], allow_context))
        for word in words
    )


@lru_cache(maxsize=8192)
def is_genuine_propername(word: str) -> bool:
    return not _wn.synsets((word or "").lower(), pos="n")


def norm_bearer_evidence(
    lemma: str,
    text: str = "",
    ent_type: str = "",
    pos: str = "",
    syntactic_role: str = "subject",
    predicate_lemma: str = "",
) -> dict[str, Any]:
    """Return an explainable M0 decision for one source-clause candidate."""
    normalized = (lemma or text or "").casefold().strip()
    if normalized.endswith("s") and len(normalized) > 3:
        singular = normalized[:-1]
        if not _wn.synsets(normalized, pos="n") and _wn.synsets(singular, pos="n"):
            normalized = singular

    technical_group = "PRONOUN" if pos == "PRON" else (
        f"NER_{ent_type}" if ent_type else ""
    )
    synsets = _wn.synsets(normalized, pos="n") if normalized else []
    synset_rows = [
        {
            "name": synset.name(),
            "lexname": synset.lexname(),
            "agentive": synset_is_agentive(synset),
        }
        for synset in synsets
    ]
    lexical_policy = word_norm_bearer_policy(normalized) if normalized else CONTEXT_DEPENDENT
    accepted_by = []
    if normalized in AGENT_PRONOUNS:
        accepted_by.append("personal_pronoun")
    if lexical_policy == POTENTIAL_NORM_BEARER:
        accepted_by.append("wordnet_positive_class")
    if word_is_animate(normalized, allow_context=True):
        accepted_by.append("wordnet_agentive_or_action_capable")
    technical_policy = norm_bearer_group_policy(technical_group) if technical_group else ""
    if (technical_policy in {POTENTIAL_NORM_BEARER, CONTEXT_DEPENDENT}
            and ent_type and (not synsets or is_genuine_propername(normalized))):
        accepted_by.append("named_entity")

    actual_actor_role = syntactic_role in {"subject", "passive_agent", "inherited_object"}
    if syntactic_role == "patient":
        all_senses_agentive = bool(synset_rows) and all(
            row["agentive"] for row in synset_rows
        )
        strong_passive_addressee = (
            lexical_policy == POTENTIAL_NORM_BEARER
            or "personal_pronoun" in accepted_by
            or all_senses_agentive
            or (
                "named_entity" in accepted_by
                and technical_policy == POTENTIAL_NORM_BEARER
            )
        )
        if strong_passive_addressee:
            decision = "accepted"
            reason = (
                "animate passive subject can hold the deontic position even "
                "when it is not the semantic actor"
            )
        else:
            decision = "not_expressed"
            reason = "passive patient lacks strong deontic-addressee evidence"
    elif not actual_actor_role:
        decision = "review"
        reason = "candidate is not in an actor-bearing dependency role"
    elif accepted_by:
        decision = "accepted"
        reason = "lexical and syntactic evidence supports a possible norm bearer"
    elif lexical_policy == NON_NORM_BEARER or technical_policy == NON_NORM_BEARER:
        decision = "rejected"
        reason = "lexical class normally cannot hold a deontic position"
    else:
        decision = "review"
        reason = "context-dependent lexical evidence is insufficient"

    return {
        "decision": decision,
        "reason": reason,
        "text": text or lemma,
        "lemma": normalized,
        "syntactic_role": syntactic_role,
        "predicate_lemma": predicate_lemma,
        "pos": pos,
        "ent_type": ent_type,
        "technical_group": technical_group,
        "technical_policy": technical_policy,
        "wordnet_policy": lexical_policy,
        "synsets": synset_rows,
        "agentive_synset_count": sum(row["agentive"] for row in synset_rows),
        "accepted_by": sorted(set(accepted_by)),
    }


# Compatibility aliases used by the extractor's established private API.
_POTENTIAL_NORM_BEARER = POTENTIAL_NORM_BEARER
_CONTEXT_DEPENDENT = CONTEXT_DEPENDENT
_NON_NORM_BEARER = NON_NORM_BEARER
_WORDNET_CLASS_POLICY = WORDNET_CLASS_POLICY
_TECHNICAL_GROUP_POLICY = TECHNICAL_GROUP_POLICY
_AGENTIVE_SYNSETS = AGENTIVE_SYNSETS
_ACTION_CAPABLE_CONTEXT_CLASSES = ACTION_CAPABLE_CONTEXT_CLASSES
_AGENT_PRONOUNS = AGENT_PRONOUNS
_norm_bearer_group_policy = norm_bearer_group_policy
_synset_is_agentive = synset_is_agentive
_word_norm_bearer_policy = word_norm_bearer_policy
_word_is_animate = word_is_animate
_is_agentive = is_agentive_text
_is_genuine_propername = is_genuine_propername
