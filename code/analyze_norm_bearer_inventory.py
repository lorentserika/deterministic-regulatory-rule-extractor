#!/usr/bin/env python3
"""Build a corpus inventory of potential norm-bearer arguments.

The script deliberately separates two questions:

1. Which arguments occur with modal or lexical normative triggers?
2. How can those arguments be grouped in WordNet's noun hierarchy?

It does not decide whether an argument is a norm-bearer. The generated
``group_review.csv`` is the hand-off point for LLM or human annotation.
Word-sense disambiguation is provisional and its confidence is retained.
"""

from __future__ import annotations

import argparse
import gc
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd
import spacy
from nltk.corpus import wordnet as wn
from nltk.wsd import lesk

from deontic_lexicon import MODALS, VERB_FORCE


DEFAULT_INPUT = Path("out_v1/segments.jsonl")
DEFAULT_OUTPUT_DIR = Path("analysis/norm_bearer_inventory")
DEFAULT_SPACY_MODEL = "en_core_web_trf"
DEFAULT_EMBEDDING_MODEL = "BAAI/bge-large-en-v1.5"
DEFAULT_MAX_SENTENCE_CHARS = 4_000

_MODAL_PATTERNS = sorted(MODALS, key=len, reverse=True)
MODAL_RE = re.compile(
    r"\b(" + "|".join(re.escape(pattern) for pattern in _MODAL_PATTERNS) + r")\b",
    re.IGNORECASE,
)

# This prefilter is intentionally permissive. Exact lexical triggers are checked
# from spaCy lemmas after parsing.
_LEXICAL_SURFACES = sorted(
    {
        form
        for lemma in VERB_FORCE
        for form in (lemma, f"{lemma}s", f"{lemma}d", f"{lemma}ed", f"{lemma}ing")
    },
    key=len,
    reverse=True,
)
PREFILTER_RE = re.compile(
    r"\b(?:"
    + "|".join(re.escape(pattern) for pattern in _MODAL_PATTERNS + _LEXICAL_SURFACES)
    + r")\b",
    re.IGNORECASE,
)

SUBJECT_DEPS = {"nsubj", "nsubjpass"}
OBJECT_DEPS = {"dobj", "obj", "dative"}
CONTENT_POS = {"NOUN", "PROPN", "PRON"}

# Broad-class triage only. These labels prioritize recall: a class is
# CONTEXT_DEPENDENT if at least some members can denote an accountable actor or
# a regulated entity metonymically. They are not occurrence-level gold labels.
PROVISIONAL_GROUP_REVIEW = {
    "noun.person": ("POTENTIAL_NORM_BEARER", "high", "People and role-holders can receive deontic positions."),
    "NER_PERSON": ("POTENTIAL_NORM_BEARER", "high", "Named persons can receive deontic positions."),
    "NER_ORG": ("POTENTIAL_NORM_BEARER", "high", "Named organizations and authorities can act through representatives."),
    "noun.group": ("CONTEXT_DEPENDENT", "medium", "Human collectives can be bearers, but WordNet noun.group also contains non-agent collections."),
    "NER_GPE": ("CONTEXT_DEPENDENT", "medium", "A polity can act institutionally, while the same mention can denote a location."),
    "NER_NORP": ("CONTEXT_DEPENDENT", "medium", "National, religious or political groups may denote collective actors."),
    "PRONOUN": ("CONTEXT_DEPENDENT", "high", "Personal pronouns can refer to actors; it, this and relative pronouns often do not."),
    "noun.artifact": ("CONTEXT_DEPENDENT", "medium", "Facilities, systems and vessels may denote regulated entities metonymically; most artifacts cannot act."),
    "noun.location": ("CONTEXT_DEPENDENT", "medium", "Jurisdictions can denote authorities, while ordinary places cannot bear norms."),
    "NER_FAC": ("CONTEXT_DEPENDENT", "low", "A named facility may metonymically denote its responsible organization."),
    "noun.cognition": ("CONTEXT_DEPENDENT", "low", "Programs and projects can be institutional shorthand, but most concepts and requirements cannot act."),
    "noun.Tops": ("CONTEXT_DEPENDENT", "low", "The WordNet top category is too broad for a class-level decision."),
    "WSD_UNCERTAIN": ("CONTEXT_DEPENDENT", "low", "The contextual WordNet sense was not separated reliably."),
    "NO_WORDNET_SYNSET": ("CONTEXT_DEPENDENT", "low", "Unknown terms, acronyms and domain roles require contextual review."),
    "noun.communication": ("NON_NORM_BEARER", "medium", "Documents, messages and information normally express or record norms rather than bear them."),
    "noun.act": ("NON_NORM_BEARER", "high", "Actions and procedures are governed content, not accountable actors."),
    "noun.substance": ("NON_NORM_BEARER", "high", "Substances and materials do not control deontic actions."),
    "noun.possession": ("NON_NORM_BEARER", "high", "Funds, costs and benefits are resources or relations, not actors."),
    "noun.attribute": ("NON_NORM_BEARER", "high", "Properties, quantities and risks do not control actions."),
    "noun.state": ("NON_NORM_BEARER", "high", "States and conditions in this WordNet class are situations, not actors."),
    "noun.phenomenon": ("NON_NORM_BEARER", "high", "Physical or abstract phenomena do not bear deontic positions."),
    "noun.event": ("NON_NORM_BEARER", "high", "Events and outcomes do not control actions."),
    "noun.relation": ("NON_NORM_BEARER", "high", "Relations, ratios and parts are not accountable actors."),
    "noun.animal": ("NON_NORM_BEARER", "medium", "Animals are normally regulated objects in this corpus, not legal addressees."),
    "noun.process": ("NON_NORM_BEARER", "high", "Processes do not control deontic actions."),
    "noun.object": ("NON_NORM_BEARER", "high", "Physical objects and natural features are not accountable actors."),
    "noun.quantity": ("NON_NORM_BEARER", "high", "Measurements and quantities cannot bear norms."),
    "noun.time": ("NON_NORM_BEARER", "high", "Dates, periods and deadlines cannot bear norms."),
    "noun.plant": ("NON_NORM_BEARER", "high", "Plants and molds do not control deontic actions."),
    "noun.food": ("NON_NORM_BEARER", "high", "Food and beverages are regulated objects, not actors."),
    "noun.shape": ("NON_NORM_BEARER", "high", "Shapes and boundaries cannot bear norms."),
    "noun.body": ("NON_NORM_BEARER", "high", "Body parts and physiological entities cannot bear norms independently."),
    "noun.motive": ("NON_NORM_BEARER", "high", "Motives and incentives are not actors."),
    "noun.feeling": ("NON_NORM_BEARER", "high", "Feelings are not accountable actors."),
    "NER_LAW": ("NON_NORM_BEARER", "medium", "Laws and rules are norm sources, not norm addressees."),
    "NER_PRODUCT": ("NON_NORM_BEARER", "medium", "Products and software names do not normally bear legal duties themselves."),
    "NER_DATE": ("NON_NORM_BEARER", "high", "Dates cannot bear norms."),
    "NER_WORK_OF_ART": ("NON_NORM_BEARER", "medium", "Named documents and works are not accountable actors."),
    "NER_EVENT": ("NON_NORM_BEARER", "high", "Named events cannot bear norms."),
    "NER_LOC": ("NON_NORM_BEARER", "medium", "Natural and geographic locations are not actors unless separately identified as a polity."),
    "NER_CARDINAL": ("NON_NORM_BEARER", "high", "Cardinal numbers cannot bear norms."),
    "NER_PERCENT": ("NON_NORM_BEARER", "high", "Percentages cannot bear norms."),
    "NER_MONEY": ("NON_NORM_BEARER", "high", "Monetary amounts cannot bear norms."),
    "NER_LANGUAGE": ("NON_NORM_BEARER", "high", "Languages cannot bear norms."),
}


@dataclass
class SentenceRecord:
    text: str
    source_count: int = 0
    document_ids: set[str] = field(default_factory=set)
    segment_ids: set[str] = field(default_factory=set)

    def add_source(self, doc_id: str, segment_id: str) -> None:
        self.source_count += 1
        if doc_id:
            self.document_ids.add(doc_id)
        if segment_id:
            self.segment_ids.add(segment_id)


@dataclass(frozen=True)
class Trigger:
    text: str
    start: int
    end: int
    kind: str
    force: str
    token_i: int


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--spacy-model", default=DEFAULT_SPACY_MODEL)
    parser.add_argument(
        "--wsd-method",
        choices=("bge", "lesk", "first", "none"),
        default="bge",
        help="Provisional WordNet sense-selection method.",
    )
    parser.add_argument("--embedding-model", default=DEFAULT_EMBEDDING_MODEL)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument(
        "--max-sentence-chars",
        type=int,
        default=DEFAULT_MAX_SENTENCE_CHARS,
        help="Skip malformed/navigation sentence blobs above this length.",
    )
    parser.add_argument(
        "--wsd-margin",
        type=float,
        default=0.015,
        help="Minimum BGE top-1/top-2 score margin for an accepted sense.",
    )
    parser.add_argument(
        "--max-unique-sentences",
        type=int,
        default=None,
        help="Development-only limit after sentence deduplication.",
    )
    return parser.parse_args()


def normalize_space(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def load_candidate_sentences(
    path: Path,
    max_unique_sentences: int | None = None,
    max_sentence_chars: int = DEFAULT_MAX_SENTENCE_CHARS,
) -> tuple[dict[str, SentenceRecord], dict]:
    sentencizer = spacy.blank("en")
    sentencizer.add_pipe("sentencizer")
    records: dict[str, SentenceRecord] = {}
    stats = Counter()

    with path.open("r", encoding="utf-8") as source:
        for line in source:
            stats["segments"] += 1
            item = json.loads(line)
            text = item.get("text", "")
            if not text or not PREFILTER_RE.search(text):
                continue
            stats["prefiltered_segments"] += 1
            doc = sentencizer(text)
            for sentence in doc.sents:
                stats["sentences_in_prefiltered_segments"] += 1
                sentence_text = normalize_space(sentence.text)
                if not sentence_text or not PREFILTER_RE.search(sentence_text):
                    continue
                stats["candidate_sentence_occurrences"] += 1
                if len(sentence_text) > max_sentence_chars:
                    stats["overlong_candidate_sentence_occurrences"] += 1
                    continue
                record = records.setdefault(sentence_text, SentenceRecord(sentence_text))
                record.add_source(item.get("doc_id", ""), item.get("segment_id", ""))
                if max_unique_sentences is not None and len(records) >= max_unique_sentences:
                    stats["input_truncated_for_development"] = 1
                    break
            if max_unique_sentences is not None and len(records) >= max_unique_sentences:
                break

    stats["unique_candidate_sentences"] = len(records)
    return records, dict(stats)


def token_at_char(doc, char_pos: int):
    best = None
    for token in doc:
        if token.idx <= char_pos < token.idx + len(token.text):
            return token
        if token.idx <= char_pos:
            best = token
    return best


def find_triggers(doc) -> list[Trigger]:
    triggers: list[Trigger] = []
    modal_spans: list[tuple[int, int]] = []

    for match in MODAL_RE.finditer(doc.text):
        token = token_at_char(doc, match.start())
        if token is None:
            continue
        modal_text = match.group(1).lower()
        # Distinguish modal may from the month May. Requiring AUX is safe only
        # for the one-word modal; periphrastic triggers start with be/have/need.
        if modal_text == "may" and token.lower_ == "may" and token.pos_ != "AUX":
            continue
        triggers.append(
            Trigger(
                text=match.group(1),
                start=match.start(),
                end=match.end(),
                kind="modal",
                force=MODALS.get(modal_text, "unknown"),
                token_i=token.i,
            )
        )
        modal_spans.append((match.start(), match.end()))

    for token in doc:
        lemma = token.lemma_.lower()
        if lemma not in VERB_FORCE or token.pos_ not in {"VERB", "AUX"}:
            continue
        if any(start <= token.idx < end for start, end in modal_spans):
            continue
        if any(
            child.dep_ in {"aux", "auxpass"}
            and child.lower_ in {"may", "must", "shall", "should"}
            for child in token.children
        ):
            continue
        triggers.append(
            Trigger(
                text=token.text,
                start=token.idx,
                end=token.idx + len(token.text),
                kind="lexical_predicate",
                force=VERB_FORCE[lemma],
                token_i=token.i,
            )
        )

    return sorted(triggers, key=lambda trigger: (trigger.start, trigger.end, trigger.kind))


def find_child(token, dependencies: set[str]):
    return next((child for child in token.children if child.dep_ in dependencies), None)


def find_subject_upwards(anchor):
    seen: set[int] = set()
    token = anchor
    while token is not None and token.i not in seen:
        seen.add(token.i)
        subject = find_child(token, SUBJECT_DEPS)
        if subject is not None:
            return subject, token
        if token.head is token:
            break
        token = token.head
    return None, anchor


def candidate_argument(doc, trigger: Trigger):
    token = doc[trigger.token_i]

    if trigger.kind == "modal":
        subject, predicate = find_subject_upwards(token)
        return subject, predicate, "modal_subject"

    # Passive lexical predicates: "operators are required to report".
    subject = find_child(token, SUBJECT_DEPS)
    if subject is not None and subject.dep_ == "nsubjpass":
        return subject, token, "passive_predicate_subject"

    # Active lexical predicates: "the rule requires operators to report".
    recipient = find_child(token, OBJECT_DEPS)
    if recipient is not None:
        return recipient, token, "active_predicate_recipient"

    # A lexical predicate's grammatical subject is normally the norm source
    # ("the rule requires...") rather than the bearer. Without a recipient,
    # retain the trigger only in unresolved_triggers.csv.
    return None, token, "lexical_predicate_without_recipient"


def coordinated_members(head) -> list:
    if head is None:
        return []
    members = [head]
    stack = [head]
    seen = {head.i}
    while stack:
        current = stack.pop()
        for child in current.children:
            if child.dep_ == "conj" and child.i not in seen:
                seen.add(child.i)
                members.append(child)
                stack.append(child)
    return sorted(members, key=lambda token: token.i)


def noun_phrase(token, doc) -> str:
    for chunk in doc.noun_chunks:
        if chunk.start <= token.i < chunk.end:
            return normalize_space(chunk.text)
    left = [
        child
        for child in token.lefts
        if child.dep_ in {"det", "amod", "compound", "poss", "nummod"}
    ]
    return " ".join(item.text for item in sorted(left + [token], key=lambda item: item.i))


def entity_type(token, doc) -> str:
    for entity in doc.ents:
        if entity.start <= token.i < entity.end:
            return entity.label_
    return token.ent_type_ or ""


def sentence_rows(doc, record: SentenceRecord) -> tuple[list[dict], list[dict]]:
    rows: list[dict] = []
    unresolved: list[dict] = []
    for trigger_index, trigger in enumerate(find_triggers(doc), start=1):
        candidate, predicate, role = candidate_argument(doc, trigger)
        if candidate is None:
            unresolved.append(
                {
                    "sentence": doc.text,
                    "source_count": record.source_count,
                    "trigger": trigger.text,
                    "trigger_start": trigger.start,
                    "trigger_kind": trigger.kind,
                    "trigger_token_pos": doc[trigger.token_i].pos_,
                    "trigger_token_tag": doc[trigger.token_i].tag_,
                    "norm_type": trigger.force,
                    "reason": "no_candidate_argument",
                }
            )
            continue

        members = [member for member in coordinated_members(candidate) if member.pos_ in CONTENT_POS]
        if not members:
            members = [candidate]

        full_phrase = noun_phrase(candidate, doc)
        for member_index, member in enumerate(members, start=1):
            phrase = noun_phrase(member, doc)
            lemma = member.lemma_.lower().strip()
            rows.append(
                {
                    "sentence": doc.text,
                    "source_count": record.source_count,
                    "document_ids": "|".join(sorted(record.document_ids)[:20]),
                    "segment_ids": "|".join(sorted(record.segment_ids)[:20]),
                    "trigger_index": trigger_index,
                    "trigger": trigger.text,
                    "trigger_kind": trigger.kind,
                    "norm_type": trigger.force,
                    "predicate": predicate.text if predicate is not None else "",
                    "predicate_lemma": predicate.lemma_.lower() if predicate is not None else "",
                    "candidate_role": role,
                    "subject_phrase": full_phrase,
                    "candidate_phrase": phrase,
                    "candidate_head": member.text,
                    "candidate_lemma": lemma,
                    "candidate_pos": member.pos_,
                    "candidate_tag": member.tag_,
                    "candidate_dep": member.dep_,
                    "candidate_ner": entity_type(member, doc),
                    "coordination_index": member_index,
                }
            )
    return rows, unresolved


def parse_candidates(
    records: dict[str, SentenceRecord], model_name: str, batch_size: int
) -> tuple[list[dict], list[dict], dict]:
    nlp = spacy.load(model_name)
    nlp.max_length = 100_000
    rows: list[dict] = []
    unresolved: list[dict] = []
    started = time.perf_counter()

    texts = list(records)
    for index, doc in enumerate(nlp.pipe(texts, batch_size=batch_size), start=1):
        found, missing = sentence_rows(doc, records[doc.text])
        rows.extend(found)
        unresolved.extend(missing)
        if index % 1000 == 0:
            elapsed = time.perf_counter() - started
            print(
                f"Parsed {index:,}/{len(texts):,} unique sentences ({elapsed:.1f}s)",
                flush=True,
            )

    stats = {
        "parsed_unique_sentences": len(texts),
        "candidate_rows": len(rows),
        "weighted_candidate_occurrences": sum(row["source_count"] for row in rows),
        "unresolved_trigger_rows": len(unresolved),
        "parse_seconds": round(time.perf_counter() - started, 3),
    }
    del nlp
    gc.collect()
    return rows, unresolved, stats


def synset_signature(synset) -> str:
    examples = " ".join(synset.examples())
    lemmas = " ".join(lemma.replace("_", " ") for lemma in synset.lemma_names())
    hypernyms = " ".join(
        lemma.replace("_", " ")
        for hypernym in synset.hypernyms()
        for lemma in hypernym.lemma_names()[:2]
    )
    return normalize_space(
        f"Dictionary sense {synset.name()}: {synset.definition()}. "
        f"Synonyms: {lemmas}. Hypernyms: {hypernyms}. Examples: {examples}"
    )


def hypernym_paths(synset) -> list[list[str]]:
    return [[item.name() for item in path] for path in synset.hypernym_paths()]


def deepest_common_hypernym(synsets: list) -> str:
    if not synsets:
        return ""
    common = set(synsets[0].closure(lambda item: item.hypernyms())) | {synsets[0]}
    for synset in synsets[1:]:
        common &= set(synset.closure(lambda item: item.hypernyms())) | {synset}
    if not common:
        return "entity.n.01"
    return max(common, key=lambda item: (item.max_depth(), item.name())).name()


def semantic_anchor(synset, target_depth: int = 3) -> str:
    """Select a reproducible, informative ancestor from the shortest path.

    Depth three yields useful broad groups in WordNet's noun hierarchy, e.g.
    person, social_group and substance, while avoiding the trivial entity root.
    """
    paths = synset.hypernym_paths()
    if not paths:
        return synset.name()
    path = min(paths, key=lambda items: (len(items), [item.name() for item in items]))
    return path[min(target_depth, len(path) - 1)].name()


def use_non_wordnet_group(row: dict) -> bool:
    return row["candidate_pos"] == "PRON" or bool(
        row["candidate_pos"] == "PROPN" and row["candidate_ner"]
    )


def assign_non_wordnet_group(row: dict) -> None:
    if row["candidate_pos"] == "PRON":
        row.update(
            wsd_status="not_applicable_pronoun",
            selected_synset="",
            selected_definition="",
            wsd_score="",
            wsd_margin="",
            wsd_top3="",
            wordnet_lexname="PRONOUN",
            common_hypernym="PRONOUN",
            hypernym_paths="[]",
        )
    elif row["candidate_ner"]:
        group = f"NER_{row['candidate_ner']}"
        row.update(
            wsd_status="no_noun_synset_named_entity",
            selected_synset="",
            selected_definition="",
            wsd_score="",
            wsd_margin="",
            wsd_top3="",
            wordnet_lexname=group,
            common_hypernym=group,
            hypernym_paths="[]",
        )
    else:
        row.update(
            wsd_status="no_noun_synset",
            selected_synset="",
            selected_definition="",
            wsd_score="",
            wsd_margin="",
            wsd_top3="",
            wordnet_lexname="NO_WORDNET_SYNSET",
            common_hypernym="NO_WORDNET_SYNSET",
            hypernym_paths="[]",
        )


def apply_selected_sense(
    row: dict,
    ranked: list[tuple[object, float]],
    method: str,
    margin_threshold: float,
) -> None:
    if not ranked:
        assign_non_wordnet_group(row)
        return

    best_synset, best_score = ranked[0]
    second_score = ranked[1][1] if len(ranked) > 1 else None
    margin = best_score - second_score if second_score is not None else 1.0
    top_synsets = [synset for synset, _ in ranked[:3]]
    top_lexnames = {synset.lexname() for synset in top_synsets}
    accepted = method != "bge" or len(ranked) == 1 or margin >= margin_threshold

    if accepted:
        status = f"selected_{method}"
        lexname = best_synset.lexname()
        common = semantic_anchor(best_synset)
        paths = hypernym_paths(best_synset)
        selected_name = best_synset.name()
        selected_definition = best_synset.definition()
    else:
        status = "ambiguous_bge_margin"
        lexname = top_lexnames.pop() if len(top_lexnames) == 1 else "WSD_UNCERTAIN"
        common = deepest_common_hypernym(top_synsets)
        paths = []
        selected_name = ""
        selected_definition = ""

    row.update(
        wsd_status=status,
        selected_synset=selected_name,
        selected_definition=selected_definition,
        wsd_score=round(float(best_score), 6),
        wsd_margin=round(float(margin), 6),
        wsd_top3=json.dumps(
            [
                {
                    "synset": synset.name(),
                    "score": round(float(score), 6),
                    "definition": synset.definition(),
                }
                for synset, score in ranked[:3]
            ],
            ensure_ascii=True,
        ),
        wordnet_lexname=lexname,
        common_hypernym=common,
        hypernym_paths=json.dumps(paths, ensure_ascii=True),
    )


def add_first_or_lesk_wsd(rows: list[dict], method: str) -> None:
    for row in rows:
        if use_non_wordnet_group(row):
            assign_non_wordnet_group(row)
            continue
        synsets = wn.synsets(row["candidate_lemma"], pos=wn.NOUN)
        if not synsets:
            assign_non_wordnet_group(row)
            continue
        if method == "first":
            selected = synsets[0]
        else:
            selected = lesk(
                re.findall(r"[A-Za-z]+", row["sentence"].lower()),
                row["candidate_lemma"],
                pos="n",
            ) or synsets[0]
        ranking = [(selected, 1.0)] + [
            (synset, 0.0) for synset in synsets if synset != selected
        ]
        apply_selected_sense(row, ranking, method, margin_threshold=0.0)


def add_no_wsd(rows: list[dict]) -> None:
    for row in rows:
        if use_non_wordnet_group(row):
            assign_non_wordnet_group(row)
            continue
        synsets = wn.synsets(row["candidate_lemma"], pos=wn.NOUN)
        if not synsets:
            assign_non_wordnet_group(row)
            continue
        row.update(
            wsd_status="not_selected",
            selected_synset="",
            selected_definition="",
            wsd_score="",
            wsd_margin="",
            wsd_top3=json.dumps(
                [
                    {"synset": synset.name(), "definition": synset.definition()}
                    for synset in synsets[:3]
                ],
                ensure_ascii=True,
            ),
            wordnet_lexname="WSD_NOT_RUN",
            common_hypernym=deepest_common_hypernym(synsets),
            hypernym_paths="[]",
        )


def add_bge_wsd(
    rows: list[dict], model_name: str, batch_size: int, margin_threshold: float
) -> None:
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    from sentence_transformers import SentenceTransformer
    from transformers.utils import logging as transformers_logging

    transformers_logging.set_verbosity_error()
    model = SentenceTransformer(model_name, device="cpu", local_files_only=True)

    eligible_indices: list[int] = []
    row_synsets: dict[int, list] = {}
    unique_synsets: dict[str, object] = {}
    queries: list[str] = []

    for index, row in enumerate(rows):
        if use_non_wordnet_group(row):
            assign_non_wordnet_group(row)
            continue
        synsets = wn.synsets(row["candidate_lemma"], pos=wn.NOUN)
        if not synsets:
            assign_non_wordnet_group(row)
            continue
        eligible_indices.append(index)
        row_synsets[index] = synsets
        unique_synsets.update({synset.name(): synset for synset in synsets})
        sentence = row["sentence"][:1800]
        queries.append(
            "Determine the dictionary meaning of the noun phrase "
            f"'{row['candidate_phrase']}' headed by '{row['candidate_lemma']}' "
            f"in this context: {sentence}"
        )

    synset_names = sorted(unique_synsets)
    signatures = [synset_signature(unique_synsets[name]) for name in synset_names]
    print(
        f"BGE WSD: encoding {len(queries):,} contexts and "
        f"{len(signatures):,} WordNet senses"
    )
    query_vectors = model.encode(
        queries,
        batch_size=batch_size,
        normalize_embeddings=True,
        show_progress_bar=True,
    )
    signature_vectors = model.encode(
        signatures,
        batch_size=batch_size,
        normalize_embeddings=True,
        show_progress_bar=True,
    )
    vector_by_name = dict(zip(synset_names, signature_vectors))

    for query_position, row_index in enumerate(eligible_indices):
        query_vector = query_vectors[query_position]
        ranked = sorted(
            (
                (synset, float(np.dot(query_vector, vector_by_name[synset.name()])))
                for synset in row_synsets[row_index]
            ),
            key=lambda item: item[1],
            reverse=True,
        )
        apply_selected_sense(rows[row_index], ranked, "bge", margin_threshold)

    del model, query_vectors, signature_vectors
    gc.collect()


def add_wsd(
    rows: list[dict], method: str, model_name: str, batch_size: int, margin: float
) -> dict:
    started = time.perf_counter()
    if method == "bge":
        add_bge_wsd(rows, model_name, max(batch_size, 8), margin)
    elif method in {"first", "lesk"}:
        add_first_or_lesk_wsd(rows, method)
    else:
        add_no_wsd(rows)
    return {
        "wsd_method": method,
        "wsd_seconds": round(time.perf_counter() - started, 3),
        "wsd_status_counts": dict(Counter(row["wsd_status"] for row in rows)),
    }


def weighted_examples(frame: pd.DataFrame, limit: int = 8) -> str:
    ordered = frame.sort_values(["source_count", "candidate_lemma"], ascending=[False, True])
    examples: list[str] = []
    for sentence in ordered["sentence"]:
        sentence = normalize_space(str(sentence))
        if sentence not in examples:
            examples.append(sentence)
        if len(examples) >= limit:
            break
    return " || ".join(examples)


def markdown_table(frame: pd.DataFrame) -> str:
    """Render a small DataFrame without pandas' optional tabulate dependency."""
    columns = [str(column) for column in frame.columns]

    def clean(value) -> str:
        return str(value).replace("|", "\\|").replace("\n", " ")

    lines = [
        "| " + " | ".join(columns) + " |",
        "| " + " | ".join("---" for _ in columns) + " |",
    ]
    for values in frame.itertuples(index=False, name=None):
        lines.append("| " + " | ".join(clean(value) for value in values) + " |")
    return "\n".join(lines)


def summarize(
    rows: list[dict],
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    frame = pd.DataFrame(rows)
    if frame.empty:
        return frame, frame, frame, frame

    def aggregate(grouped, include_definition: bool = False) -> pd.DataFrame:
        group_names = (
            [grouped.keys] if isinstance(grouped.keys, str) else list(grouped.keys)
        )
        records = []
        for key, group in grouped:
            if not isinstance(key, tuple):
                key = (key,)
            record = {
                "occurrences": int(group["source_count"].sum()),
                "unique_contexts": int(group["sentence"].nunique()),
                "unique_lemmas": int(group["candidate_lemma"].nunique()),
                "lemmas": ", ".join(
                    group.groupby("candidate_lemma")["source_count"]
                    .sum()
                    .sort_values(ascending=False)
                    .head(30)
                    .index
                ),
                "examples": weighted_examples(group),
            }
            if include_definition:
                definitions = [value for value in group["selected_definition"].unique() if value]
                record["definition"] = definitions[0] if definitions else ""
            records.append((key, record))
        return pd.DataFrame(
            [dict(zip(group_names, key)) | record for key, record in records]
        ).sort_values("occurrences", ascending=False)

    lemma_summary = aggregate(frame.groupby(["candidate_lemma"], dropna=False))
    synset_frame = frame[frame["selected_synset"] != ""]
    synset_summary = (
        aggregate(synset_frame.groupby(["selected_synset", "wordnet_lexname"]), True)
        if not synset_frame.empty
        else pd.DataFrame()
    )
    group_summary = aggregate(frame.groupby(["wordnet_lexname"], dropna=False))
    hypernym_summary = aggregate(frame.groupby(["common_hypernym"], dropna=False))
    return frame, lemma_summary, synset_summary, group_summary, hypernym_summary


def write_report(
    output_dir: Path,
    input_path: Path,
    stats: dict,
    group_summary: pd.DataFrame,
    hypernym_summary: pd.DataFrame,
) -> None:
    lines = [
        "# Norm-bearer candidate inventory",
        "",
        "This report describes semantic candidate groups before norm-bearer labeling.",
        "WordNet sense assignments are provisional and must not be treated as gold labels.",
        "",
        "## Run summary",
        "",
        f"- Input: `{input_path}`",
        f"- Segments: {stats.get('segments', 0):,}",
        f"- Candidate sentence occurrences: {stats.get('candidate_sentence_occurrences', 0):,}",
        f"- Unique candidate sentences: {stats.get('unique_candidate_sentences', 0):,}",
        f"- Candidate argument rows: {stats.get('candidate_rows', 0):,}",
        f"- Weighted candidate occurrences: {stats.get('weighted_candidate_occurrences', 0):,}",
        f"- Unresolved triggers: {stats.get('unresolved_trigger_rows', 0):,}",
        f"- Overlong sentence blobs skipped: {stats.get('overlong_candidate_sentence_occurrences', 0):,}",
        f"- WSD method: `{stats.get('wsd_method', '')}`",
        "",
        "## Broad WordNet groups",
        "",
    ]
    if group_summary.empty:
        lines.append("No groups were produced.")
    else:
        lines.append(
            markdown_table(
                group_summary[
                    ["wordnet_lexname", "occurrences", "unique_contexts", "unique_lemmas"]
                ].head(40)
            )
        )
    lines.extend(["", "## Frequent common hypernyms", ""])
    if not hypernym_summary.empty:
        lines.append(
            markdown_table(
                hypernym_summary[
                    ["common_hypernym", "occurrences", "unique_contexts", "unique_lemmas"]
                ].head(40)
            )
        )
    review_rows = []
    for label in ("POTENTIAL_NORM_BEARER", "NON_NORM_BEARER", "CONTEXT_DEPENDENT"):
        groups = [
            group
            for group in group_summary["wordnet_lexname"]
            if PROVISIONAL_GROUP_REVIEW.get(group, ("CONTEXT_DEPENDENT", "", ""))[0]
            == label
        ]
        subset = group_summary[group_summary["wordnet_lexname"].isin(groups)]
        review_rows.append(
            {
                "proposed_label": label,
                "groups": len(groups),
                "occurrences": int(subset["occurrences"].sum()),
                "group_names": ", ".join(groups),
            }
        )
    lines.extend(
        [
            "",
            "## Provisional broad-class review",
            "",
            "These are LLM-assisted triage labels for broad classes, not occurrence-level gold labels.",
            "",
            markdown_table(pd.DataFrame(review_rows)),
        ]
    )
    lines.extend(
        [
            "",
            "## Interpretation",
            "",
            "`wordnet_lexname` is a broad WordNet semantic file category, not a norm-bearer label.",
            "For a selected sense, `common_hypernym` is its depth-3 semantic anchor on the shortest WordNet path.",
            "For an ambiguous sense, it is the deepest hypernym shared by the retained top senses.",
            "Rows marked `WSD_UNCERTAIN` require contextual review before semantic conclusions.",
            "Named entities, pronouns and candidates missing from WordNet remain separate groups.",
            "",
        ]
    )
    (output_dir / "inventory_report.md").write_text("\n".join(lines), encoding="utf-8")


def write_outputs(
    output_dir: Path,
    input_path: Path,
    rows: list[dict],
    unresolved: list[dict],
    stats: dict,
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    frame, lemma_summary, synset_summary, group_summary, hypernym_summary = summarize(rows)

    frame.to_csv(output_dir / "candidate_occurrences.csv", index=False, encoding="utf-8-sig")
    lemma_summary.to_csv(output_dir / "lemma_summary.csv", index=False, encoding="utf-8-sig")
    synset_summary.to_csv(output_dir / "synset_summary.csv", index=False, encoding="utf-8-sig")
    group_summary.to_csv(output_dir / "semantic_group_summary.csv", index=False, encoding="utf-8-sig")
    hypernym_summary.to_csv(output_dir / "hypernym_summary.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(unresolved).to_csv(
        output_dir / "unresolved_triggers.csv", index=False, encoding="utf-8-sig"
    )

    review = group_summary.copy()
    if not review.empty:
        labels = review["wordnet_lexname"].map(
            lambda group: PROVISIONAL_GROUP_REVIEW.get(
                group,
                ("CONTEXT_DEPENDENT", "low", "No broad-class decision is defined."),
            )
        )
        review.insert(1, "proposed_label", labels.map(lambda item: item[0]))
        review.insert(2, "review_confidence", labels.map(lambda item: item[1]))
        review.insert(3, "review_reason", labels.map(lambda item: item[2]))
        review.insert(4, "final_label", "")
        review.insert(5, "adjudication_note", "")
    review.to_csv(output_dir / "group_review.csv", index=False, encoding="utf-8-sig")

    (output_dir / "run_metadata.json").write_text(
        json.dumps(stats, ensure_ascii=True, indent=2), encoding="utf-8"
    )
    write_report(output_dir, input_path, stats, group_summary, hypernym_summary)


def main() -> int:
    args = parse_args()
    if not args.input.exists():
        print(f"Input does not exist: {args.input}", file=sys.stderr)
        return 2

    started = time.perf_counter()
    records, sentence_stats = load_candidate_sentences(
        args.input, args.max_unique_sentences, args.max_sentence_chars
    )
    if args.max_unique_sentences is not None:
        sentence_stats["limited_unique_candidate_sentences"] = len(records)
    print(
        f"Candidate sentences: {sentence_stats['candidate_sentence_occurrences']:,} occurrences, "
        f"{len(records):,} unique selected for parsing",
        flush=True,
    )

    rows, unresolved, parse_stats = parse_candidates(
        records, args.spacy_model, args.batch_size
    )
    args.output_dir.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(
        args.output_dir / "candidate_parse_cache.csv", index=False, encoding="utf-8-sig"
    )
    pd.DataFrame(unresolved).to_csv(
        args.output_dir / "unresolved_parse_cache.csv", index=False, encoding="utf-8-sig"
    )
    wsd_stats = add_wsd(
        rows,
        args.wsd_method,
        args.embedding_model,
        args.batch_size,
        args.wsd_margin,
    )
    stats = {
        **sentence_stats,
        **parse_stats,
        **wsd_stats,
        "input": str(args.input),
        "spacy_model": args.spacy_model,
        "embedding_model": args.embedding_model if args.wsd_method == "bge" else "",
        "wsd_margin_threshold": args.wsd_margin,
        "max_sentence_chars": args.max_sentence_chars,
        "total_seconds": round(time.perf_counter() - started, 3),
    }
    write_outputs(args.output_dir, args.input, rows, unresolved, stats)
    print(f"Wrote inventory to {args.output_dir.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
