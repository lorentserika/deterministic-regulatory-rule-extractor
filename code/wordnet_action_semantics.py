"""Explainable WordNet evidence for a selected action predicate.

The profile is deliberately diagnostic.  WordNet relations describe lexical
possibilities, not deontic force, so no single relation accepts a permission.
"""

from __future__ import annotations

from functools import lru_cache

from nltk.corpus import wordnet as wn

from norm_bearer_semantics import synset_is_agentive


WORDNET_ACTION_PROFILE_VERSION = "1.0"

ANIMATE_SUBJECT_FRAMES = frozenset({
    2, 7, 8, 9, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22,
    24, 25, 26, 27, 28, 29, 30, 31, 32, 33,
})
INANIMATE_SUBJECT_FRAMES = frozenset({1, 3, 4, 5, 6, 10, 11, 12, 34, 35})


def _names(items) -> list[str]:
    return sorted({item.name() for item in items})


@lru_cache(maxsize=8192)
def wordnet_action_profile(lemma: str) -> dict:
    """Return a compact, sense-aware evidence profile for one verb lemma."""
    normalized = str(lemma or "").casefold().strip().replace(" ", "_")
    synsets = wn.synsets(normalized, pos=wn.VERB) if normalized else []
    senses = []
    verb_groups = set()
    entailments = set()
    causes = set()
    domains = set()
    hypernyms = set()
    synonyms = set()
    derivational_nouns: dict[str, bool] = {}

    for synset in synsets:
        exact_lemmas = [
            item for item in synset.lemmas()
            if item.name().casefold() == normalized
        ]
        frame_ids = sorted({
            frame
            for item in exact_lemmas
            for frame in item.frame_ids()
        })
        animate = bool(set(frame_ids).intersection(ANIMATE_SUBJECT_FRAMES))
        inanimate = bool(set(frame_ids).intersection(INANIMATE_SUBJECT_FRAMES))
        senses.append({
            "synset": synset.name(),
            "lexname": synset.lexname(),
            "frame_ids": frame_ids,
            "animate_subject": animate,
            "inanimate_subject": inanimate,
            "stative": synset.lexname() == "verb.stative",
        })
        synonyms.update(item.name() for item in synset.lemmas())
        verb_groups.update(_names(synset.verb_groups()))
        entailments.update(_names(synset.entailments()))
        causes.update(_names(synset.causes()))
        hypernyms.update(_names(synset.hypernyms()))
        domains.update(_names(
            synset.topic_domains()
            + synset.region_domains()
            + synset.usage_domains()
        ))
        for item in exact_lemmas:
            for related in item.derivationally_related_forms():
                related_synset = related.synset()
                if related_synset.pos() != wn.NOUN:
                    continue
                name = related.name()
                derivational_nouns[name] = (
                    derivational_nouns.get(name, False)
                    or synset_is_agentive(related_synset)
                )

    agentive_senses = sum(
        bool(item["animate_subject"] and not item["stative"])
        for item in senses
    )
    nonagentive_senses = sum(
        bool(item["inanimate_subject"] or item["stative"])
        for item in senses
    )
    if agentive_senses and nonagentive_senses:
        status = "mixed"
    elif agentive_senses:
        status = "strong_agentive"
    elif nonagentive_senses:
        status = "nonagentive_only"
    else:
        status = "insufficient"

    return {
        "profile_version": WORDNET_ACTION_PROFILE_VERSION,
        "lemma": normalized,
        "status": status,
        "sense_count": len(senses),
        "agentive_sense_count": agentive_senses,
        "nonagentive_sense_count": nonagentive_senses,
        "lexnames": sorted({item["lexname"] for item in senses}),
        "senses": senses,
        "synonyms": sorted(synonyms),
        "verb_groups": sorted(verb_groups),
        "derivational_nouns": [
            {"lemma": name, "agentive": agentive}
            for name, agentive in sorted(derivational_nouns.items())
        ],
        "domains": sorted(domains),
        "hypernyms": sorted(hypernyms),
        "entailments": sorted(entailments),
        "causes": sorted(causes),
        # Similar-to pointers are adjective-oriented in WordNet.  They are
        # intentionally not used to expand the verb candidate inventory.
        "similar_to_used": False,
    }

