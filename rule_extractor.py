#!/usr/bin/env python3
"""
Rule Extractor — deterministic decision-rule extraction (no LLM, 0 hallucination).

(Endine 'deontic_extractor.py' — vt git-ajalugu. Nimi muudetud, sest siht EI ole
ainult deontilised normid, vaid SWI-Prologis opereeritavad OTSUSTUSREEGLID
'IF <situatsioon> THEN <tegevus> [ELSE <fallback>]'. Deontiline (O/P/F) on üks
alamhulk; vt PassA-definitsioon make_manifest.py-s.)

Ekstraktsiooni-meetodid:
  M1. Deontiline modaal (must, shall, should, may, require, prohibit...)
  M2. Eksplitsiitne IF...THEN tekstis
  M3. Modaalita kohustus (require/prohibit-predikaadid)
  M4. Tagantjärele tingimus ('Y if X' -> IF X THEN Y, sh imperatiiv)
  (+ tingimus = Stanza constituency SBAR; run-on segmenteerimine; spaCy parse)

Input:  out_verify/master_rules_table_claude_verified.xlsx (column: original)
Output: prolog_out/deontic_extract/
  - output_rules.xlsx        (all extracted rules)
  - deontic_summary.json     (statistics)
  - deontic_rules.jsonl      (machine-readable)
"""

import json
import os
import re
import sqlite3
import time
import sys
from functools import lru_cache
from pathlib import Path
from collections import defaultdict

import pandas as pd
import spacy
from spacy.matcher import DependencyMatcher
from spacy.tokens import Doc
from nltk.corpus import wordnet as _wn
from enumerated_lists import parse_enumerations

from structured_semantics import (
    enrich_deontic,
    initialize_semantic_schema,
    rebuild_semantic_index,
)
from deterministic_rule_risk import (
    assess_rule_risk,
    initialize_quality_risk_schema,
    rebuild_quality_risk_index,
)
from deontic_crosschecks import (
    evaluate_deontic_crosschecks,
    initialize_crosscheck_schema,
    rebuild_crosscheck_index,
)
from exception_priority import (
    apply_to_deontic as apply_exception_priority_to_deontic,
    enrich_rule_dict as enrich_exception_priority_rule,
    initialize_schema as initialize_exception_priority_schema,
    rebuild_index as rebuild_exception_priority_index,
)

# Deontiline sõnavara (teema-sõltumatu) — keskne, FrameNet/WordNet-seemnega leksikon.
from deontic_lexicon import (
    MODALS as DEONTIC_MODALS,
    OBLIGATION_VERBS,
    PROHIBITION_VERBS,
)

# Taga, et WordNet-andmed on olemas (üldine inglise leksikon, mitte tekstipõhine)
try:
    _wn.synsets("person")
except LookupError:                       # pragma: no cover
    import nltk
    nltk.download("wordnet")
    nltk.download("omw-1.4")

# ============================================================
# CONFIG
# ============================================================
INPUT_XLSX = os.environ.get(
    "RULE_EXTRACTOR_INPUT_XLSX",
    "out_verify_v1/master_rules_table_claude_verified.xlsx",
)
ROW_START = max(0, int(os.environ.get("RULE_EXTRACTOR_ROW_START", "0")))
_ROW_END_ENV = os.environ.get("RULE_EXTRACTOR_ROW_END")
ROW_END = (int(_ROW_END_ENV) if _ROW_END_ENV is not None else None)
from norm_bearer_semantics import (
    is_agentive_text as _shared_is_agentive,
    is_genuine_propername as _shared_is_genuine_propername,
    norm_bearer_group_policy as _shared_norm_bearer_group_policy,
    synset_is_agentive as _shared_synset_is_agentive,
    word_is_animate as _shared_word_is_animate,
    word_norm_bearer_policy as _shared_word_norm_bearer_policy,
)
OUTPUT_DIR = os.environ.get(
    "RULE_EXTRACTOR_OUTPUT_DIR",
    "prolog_out/deontic_extract",
)
COMPARE_COLUMN = "fixed_rule"  # LLM-extracted rules for comparison
SQLITE_PATH = os.environ.get("RULE_EXTRACTOR_SQLITE_PATH", "rules.sqlite")  # tabel 'rules' (row_id, rule_index, source_sentence,
                               # annotation, deontic, method, rule_text) — kasutaja
                               # loodud skeem, vt _write_sqlite() docstring

Path(OUTPUT_DIR).mkdir(parents=True, exist_ok=True)

# Load spaCy syntax analyser (dependency parser). Transformer model = täpsem
# parse keerukatel lausetel; vaheta 'en_core_web_sm' vastu kui vajad kiirust.
SPACY_MODEL = "en_core_web_trf"
if os.environ.get("RULE_EXTRACTOR_GPU") == "1":
    import spacy as _spacy_gpu
    _spacy_gpu.prefer_gpu()
print(f"[deontic] Loading spaCy model {SPACY_MODEL}...")
nlp = spacy.load(SPACY_MODEL)
# Increase max length for long texts
nlp.max_length = 50000

# ============================================================
# DEONTIC PATTERNS
# ============================================================

# Deontic modals — DEONTIC_MODALS imporditud deontic_lexicon.MODALS-ist (vt ülal).
# Suletud grammatiline klass, teema-sõltumatu; siin ainult regex-kompileerimine.

# Eitus modaali ees ('does not have to', "doesn't need to") pöörab kohustuse
# vabastuseks — EI tohi muutuda 'must'-iks (tähenduse inversioon). Tuvastatakse
# SÜNTAKTILISELT (spaCy 'neg' sõltuvus), mitte string-mustriga -> vt _modal_is_negated.

# Compile deontic regex — longer patterns first to match "must not" before "must"
_DEONTIC_PATTERNS = sorted(DEONTIC_MODALS.keys(), key=len, reverse=True)
DEONTIC_RE = re.compile(
    r"\b(" + "|".join(re.escape(p) for p in _DEONTIC_PATTERNS) + r")\b",
    re.IGNORECASE,
)

# Conditional keywords that signal IF-conditions
CONDITION_STARTERS = re.compile(
    r"\b(if\s+and\s+only\s+if|only\s+if|except\s+when|"
    r"provided\s+that|in\s+the\s+event\s+that|as\s+long\s+as|"
    r"so\s+long\s+as|in\s+case|in\s+cases\s+where|in\s+the\s+case\s+of|"
    r"if|when|where|whenever|unless|provided|prior\s+to|before|after|"
    r"upon|once)\b",
    re.IGNORECASE,
)

# Causal / post-modal condition starters (reason comes after the action)
CAUSAL_STARTERS = re.compile(
    r"\b(because of|because|due to|owing to|as a result of|since|given that|"
    r"on account of|in light of|by reason of)\b",
    re.IGNORECASE,
)

# Patterns for explicit IF...THEN in source text.
# Mustrit rakendatakse LAUSE KAUPA (vt extract_explicit_conditionals) — seega
# lause-piiri haldab spaCy segmenteerija (mitte regex). See on TAHTLIK: spaCy
# teab, et 'U.S.' ja '3.5' EI ole lause-lõpud, nii et lühendid/kümnendkohad
# tingimuses/tegevuses SÄILIVAD (vrd vana 're.DOTALL' versioon, mis ületas
# lause-piire ja neelas mitu lauset; ja '[^.?!;\n]' versioon, mis kaotas
# lühendi/kümnendkohaga tingimused täielikult). Siin keelame ainult '\n'-i
# (lause sees neid pole — clean_text normaliseerib whitespace'i).
EXPLICIT_IF_THEN = re.compile(
    r"\bif\b\s+([^;\n]+?)\s*[,;]\s*(?:then\s+)?([^\n]+?)\s*[.?!]?\s*$",
    re.IGNORECASE,
)
EXPLICIT_IF_THEN_EXPLICIT = re.compile(
    r"\bif\b\s+(.+?)\s*,\s*then\s+([^\n]+?)\s*[.?!]?\s*$",
    re.IGNORECASE,
)

# NB: ENTITY_PATTERNS (EPA-entiteetide loend) EEMALDATUD — agent tuvastatakse
# nüüd grammatika (sõltuvuspuu) + NER + WordNet-elususe kaudu, tekstist sõltumatult.

# ============================================================
# MODAL-LESS TRIGGERS (recall-laiendus: süntaktiline)
# ============================================================
# Kohustus-/keelu-predikaadid, mis väljendavad normi ILMA modaalita
# (nt "The SNURs require X to submit...", "Develop exercise plans...").
# OBLIGATION_VERBS / PROHIBITION_VERBS / _MODALLESS_VERBS imporditud
# deontic_lexicon-ist (FrameNet+WordNet-seemnega, polaarsus-kureeritud).

# NB: REGULATORY_ACTION_VERBS (paljaste imperatiivide lubatud-loend) ja
# REGULATORY_CONTEXT_RE (domeeni-kontekst) EEMALDATUD — universaalsus (kasutaja
# nõue): mõlemad olid TEEMA-lekkivad (eeldasid juriidilist/bürokraatlikku teemat).
# Paljas imperatiiv ('Submit the form' vs 'Wash your hands' vs 'Protect nature')
# on grammatiliselt sama direktiiv; "regulatiivsus" pole leksikaalne kategooria ->
# ei saa universaalselt eristada. Method 3 hoiab nüüd AINULT intrinsilise deontilise
# signaaliga konstruktsioone (require/prohibit-predikaadid leksikonist). Vt muster A.

# ── M0: NORMIKANDJA SOBIVUSKONTROLL ────────────────────────────────────────
# Korpuse inventuuris esinenud 26 WordNeti lexname-klassi ja 16 tehnilist
# lisarühma. Need on KOLMESE poliitika sisendid, mitte positiivsete sõnade loend:
# kontekstist sõltuvat või negatiivset klassi ei tohi automaatselt normikandjaks
# muuta. Inventuuri allikas: analysis/norm_bearer_inventory/group_review.csv.
_POTENTIAL_NORM_BEARER = "POTENTIAL_NORM_BEARER"
_CONTEXT_DEPENDENT = "CONTEXT_DEPENDENT"
_NON_NORM_BEARER = "NON_NORM_BEARER"

_WORDNET_POTENTIAL_CLASSES = {
    "noun.person",
}
_WORDNET_CONTEXT_CLASSES = {
    "noun.Tops",
    "noun.artifact",
    "noun.cognition",
    "noun.group",
    "noun.location",
}
_WORDNET_NON_BEARER_CLASSES = {
    "noun.act",
    "noun.animal",
    "noun.attribute",
    "noun.body",
    "noun.communication",
    "noun.event",
    "noun.feeling",
    "noun.food",
    "noun.motive",
    "noun.object",
    "noun.phenomenon",
    "noun.plant",
    "noun.possession",
    "noun.process",
    "noun.quantity",
    "noun.relation",
    "noun.shape",
    "noun.state",
    "noun.substance",
    "noun.time",
}

_TECHNICAL_POTENTIAL_GROUPS = {
    "NER_ORG",
    "NER_PERSON",
}
_TECHNICAL_CONTEXT_GROUPS = {
    "NER_FAC",
    "NER_GPE",
    "NER_NORP",
    "NO_WORDNET_SYNSET",
    "PRONOUN",
    "WSD_UNCERTAIN",
}
_TECHNICAL_NON_BEARER_GROUPS = {
    "NER_CARDINAL",
    "NER_DATE",
    "NER_LANGUAGE",
    "NER_LAW",
    "NER_MONEY",
    "NER_PERCENT",
    "NER_PRODUCT",
    "NER_WORK_OF_ART",
}

_WORDNET_CLASS_POLICY = {
    **{name: _POTENTIAL_NORM_BEARER for name in _WORDNET_POTENTIAL_CLASSES},
    **{name: _CONTEXT_DEPENDENT for name in _WORDNET_CONTEXT_CLASSES},
    **{name: _NON_NORM_BEARER for name in _WORDNET_NON_BEARER_CLASSES},
}
_TECHNICAL_GROUP_POLICY = {
    **{name: _POTENTIAL_NORM_BEARER for name in _TECHNICAL_POTENTIAL_GROUPS},
    **{name: _CONTEXT_DEPENDENT for name in _TECHNICAL_CONTEXT_GROUPS},
    **{name: _NON_NORM_BEARER for name in _TECHNICAL_NON_BEARER_GROUPS},
}

# Import-aegsed invariandid hoiavad poliitika täieliku ja üheselt määratuna.
assert len(_WORDNET_CLASS_POLICY) == 26
assert len(_TECHNICAL_GROUP_POLICY) == 16

# Agentiivsed WordNeti hüperonüümankrud on kontekstist sõltuva klassi
# täiendav positiivne signaal (nt operator või agency), mitte kogu M0 otsus.
_AGENTIVE_SYNSETS = {
    "person.n.01",
    "social_group.n.01",
    "organization.n.01",
    "causal_agent.n.01",
}

# Ainult need kontekstiklassid võivad aktiivse, mittestatiivse tegevuse puhul
# metonüümiliselt või institutsionaalselt normikandjat tähistada. Pelk tundmatu
# sõna (NO_WORDNET_SYNSET) ei muutu seetõttu automaatselt positiivseks.
_ACTION_CAPABLE_CONTEXT_CLASSES = {
    "noun.artifact",
    "noun.cognition",
    "noun.group",
    "noun.location",
}

# Pronoomenid (WordNetis nõrgalt kaetud) — universaalne, mitte tekstipõhine.
_AGENT_PRONOUNS = {"you", "we", "they", "i", "he", "she", "one", "who", "whom"}


def _norm_bearer_group_policy(group):
    """Tagasta inventuuri rühma M0 eelhinnang; tundmatu rühm vajab kontrolli."""
    return _shared_norm_bearer_group_policy(group)


def _synset_is_agentive(synset):
    return _shared_synset_is_agentive(synset)


@lru_cache(maxsize=8192)
def _word_norm_bearer_policy(word):
    """Liigita üldnimisõna kõik WordNeti tähendused M0 kolme klassi.

    Kui lemma tähendused langevad eri poliitikaklassidesse, ei vali see kiire
    käitusaegne kontroll tähendust oletuslikult, vaid tagastab CONTEXT_DEPENDENT.
    Korpusepõhine BGE WSD jääb eraldi analüüsietappi.
    """
    return _shared_word_norm_bearer_policy(word)


@lru_cache(maxsize=8192)
def _word_is_animate(word, allow_context=False):
    """Kas üldnimisõna võib M0 poliitika järgi normi kanda?

    Vaikimisi aktsepteeritakse ainult üheselt positiivne klass. Aktiivse ja
    mittestatiivse modaalkonstruktsiooni korral võib kutsuja lubada ka sellise
    kontekstiklassi, mille esimene WordNeti tähendus on tegevusvõimeline või
    mille mõni tähendus jõuab agentiivse hüperonüümankruni.
    """
    return _shared_word_is_animate(word, allow_context)


def _is_agentive(text, allow_context=False):
    """Kas tekst sisaldab agentiivset ÜLDnimisõna? Pronoomenid + WordNet-elusus.
    Tekstist sõltumatu (WordNet = üldine inglise leksikon). Nimega entiteedid
    (nt 'EPA') tuvastatakse eraldi NER-iga -> _agent_is_animate.
    """
    return _shared_is_agentive(text, allow_context)


@lru_cache(maxsize=8192)
def _is_genuine_propername(word):
    """Ehtne pärisnimi = WordNetis POLE üldnime-tähendust (nt EPA, FEMA, Microsoft).
    'radon'/'mold' on WordNeti ÜLDsõnad -> NER võib need ekslikult ORG-iks märkida
    (lause-alguse suurtäht), aga need POLE norm-kandjad -> WordNet vetostab NER-i.
    """
    return _shared_is_genuine_propername(word)


def _agent_is_animate(agent_text, doc_sent):
    """M0 värav aktiivse, mittestatiivse modaalkonstruktsiooni subjektile.

    Siin võib kontekstiklass olla positiivne, sest kutsuja on tegevuse süntaksi
    ja episteemilisuse juba kontrollinud. NER-i usaldatakse ainult ehtsa
    pärisnime korral; WordNet vetostab üldnimede ekslikud NER-märgendid.
    """
    if not agent_text:
        return False
    if _is_agentive(agent_text, allow_context=True):
        return True
    al = agent_text.lower()
    for e in doc_sent.ents:
        technical_group = f"NER_{e.label_}"
        policy = _norm_bearer_group_policy(technical_group)
        if (policy in {_POTENTIAL_NORM_BEARER, _CONTEXT_DEPENDENT}
                and e.text.lower() in al
                and _is_genuine_propername(e.root.lemma_.lower())):
            return True
    return False


_PREREQUISITE_REQUIRED_HEADS = {
    "approval", "authorization", "certificate", "certification",
    "clearance", "consent", "licence", "license", "permit",
    "registration", "waiver",
}
_PRACTICAL_REQUIRED_HEADS = {"energy"}


def _required_to_has_nonagent_controller(modal_token, agent_text, doc_sent):
    """Detect ``X is required to Y`` where inanimate X cannot perform Y.

    In ``a permit is required to deviate``, the permit is a prerequisite for
    an implicit actor; it is not the actor that deviates.  Passive complements
    such as ``forms are required to be completed`` are excluded because there
    X is correctly the patient of the regulated action.
    """
    if modal_token is None or not agent_text:
        return False
    predicate = modal_token
    if predicate.lemma_.lower() == "be" and predicate.head is not predicate:
        predicate = predicate.head
    elif predicate.pos_ == "AUX" and predicate.head is not predicate:
        predicate = predicate.head
    if predicate.lemma_.lower() != "require":
        return False
    complement = next(
        (child for child in predicate.children
         if child.dep_ in {"xcomp", "ccomp", "advcl"}
         and child.i > predicate.i),
        None,
    )
    if complement is None:
        return False
    complement_is_passive = (
        complement.tag_ == "VBN"
        and any(child.dep_ == "auxpass" for child in complement.children)
    )
    subject = next(
        (child for child in predicate.children
         if child.dep_ in {"nsubj", "nsubjpass"}),
        None,
    )
    if subject is None:
        return False
    subject_head = subject.lemma_.lower()
    return (not complement_is_passive
            and subject_head in (
                _PREREQUISITE_REQUIRED_HEADS | _PRACTICAL_REQUIRED_HEADS
            ))


_AGENT_SELECTING_ACTIONS = {
    "advise", "authorize", "contact", "notify", "report", "request",
    "submit",
}


def _is_deverbal_noun(lemma):
    # WordNeti derivatsioon: nimisona on tuletatud verbist
    # (transporter <- transport.v) -> grammatiliselt potentsiaalne
    # tegija ka siis, kui synset ei ole agentiivne (iter9 j22k:
    # 'the transporter must notify...').
    for synset in _wn.synsets(lemma, pos="n"):
        for lem in synset.lemmas():
            if lem.name().lower() != lemma:
                continue
            for derived in lem.derivationally_related_forms():
                if derived.synset().pos() == "v":
                    return True
    return False


def _active_action_lacks_actor(modal_token, doc_sent):
    """Check active predicates whose subject must be able to communicate."""
    if modal_token is None:
        return False
    head = _modal_head_verb(doc_sent, modal_token.idx)
    if head is None or head.lemma_.lower() not in _AGENT_SELECTING_ACTIONS:
        return False
    if any(child.dep_ == "auxpass" for child in head.children):
        return False
    subject = _modal_subject_token(doc_sent, modal_token.idx)
    if subject is None:
        return True
    if subject.lower_ in {
            "anybody", "anyone", "everybody", "everyone", "nobody",
            "one", "somebody", "someone", "they", "we", "who", "you"}:
        return False
    lemma = subject.lemma_.lower()
    noun_synsets = _wn.synsets(lemma, pos="n")
    if any(_synset_is_agentive(synset) for synset in noun_synsets):
        return False
    if (len(lemma) >= 6 and re.search(r"(?:er|or)$", lemma)
            and (not noun_synsets or _is_deverbal_noun(lemma))):
        return False
    if lemma in {
            "agency", "authority", "company", "facility", "operator",
            "organization", "program", "source", "system"}:
        return False
    return subject.ent_type_ not in {"ORG", "PERSON", "NORP", "GPE"}

# Episteemiline 'may/can' (võimalikkus seisundi kohta) EI ole deontiline luba.
# 'operator may discharge' (luba) vs 'EPA may have accumulated' / 'water may
# contain' (episteemiline -> sisu-müra). Eristus on PRINTSIPIAALNE, mitte
# verbiloend: kombineerime spaCy süntaksi + WordNet-statiivsuse (tekstist sõltumatu).
@lru_cache(maxsize=4096)
def _verb_is_stative(lemma):
    """WordNet: kas verbi LEVINUIM tähendus on statiivne (be/contain/exist/
    consist/depend/include/constitute...)? verb.stative = üldine inglise leksika."""
    syns = _wn.synsets(lemma, pos="v")
    return bool(syns) and syns[0].lexname() == "verb.stative"


@lru_cache(maxsize=4096)
def _verb_is_cognition_or_perception(lemma):
    """WordNet: verbi LEVINUIM tahendus on verb.cognition voi
    verb.perception (know/think/notice/see...). Eitatud 'may not' +
    selline pea-verb on episteemiline ('ei pruugi teada'), mitte keeld."""
    syns = _wn.synsets(lemma, pos="v")
    return bool(syns) and syns[0].lexname() in ("verb.cognition",
                                                "verb.perception")


def _is_epistemic_modal(head):
    """Kas modaali pea-verb märgib SEISUNDIT/võimalikkust, mitte tegevus-luba?
    Kolm tekstist sõltumatut signaali:
      (a) WordNet: pea-verb statiivne (contain/exist/consist...)
      (b) kopulaarne: predikatiivkomplement (acomp/attr/oprd) ILMA objektita
          (be/become/remain/seem 'X may be/become Y')
      (c) perfekt-aspekt 'may have <VBN>' (may have accumulated) — võimalikkus
    NB: 'may have to', 'may be required to' jäävad alles (Method 3 annab kohustuse).
    """
    if head is None:
        return False
    # (c) perfekt: pea-verb on mineviku kesksõna 'have'-abiverbiga
    if head.tag_ == "VBN" and any(c.lemma_ == "have" and c.dep_ == "aux"
                                  for c in head.children):
        return True
    # (d) 'may have <objekt>' = omamine/võimalikkus, MITTE luba ('levels may have
    #     high levels', 'you may have legal requirements'). 'have' + (otse)objekt.
    if head.lemma_ == "have" and any(c.dep_ in ("dobj", "dative")
                                     for c in head.children):
        return True
    # (e) passiiv 'may be <VBN>' = võimalikkus/seisund — subjekt on PATSIENT, mitte
    #     loa-saaja ('may be called upon/needed/affected/approved'). Regulatiivne luba
    #     on aktiivne ('you may submit'); passiiv-luba haruldane ja kohmakas.
    if head.tag_ == "VBN" and any(c.dep_ == "auxpass" for c in head.children):
        return True
    # (f) volitsioon/soov 'may want/wish/prefer' — ei ole deontiline luba
    if head.lemma_ in ("want", "wish", "prefer", "hope", "desire"):
        return True
    # Evaluative ``may find X useful/helpful`` reports a possible assessment,
    # not permission to perform the act of finding. Keep this narrow so legal
    # discretionary findings such as ``may find a party liable`` remain.
    if head.lemma_ == "find" and any(
            c.dep_ in {"acomp", "oprd", "ccomp"}
            and c.lemma_.lower() in {
                "useful", "helpful", "valuable", "beneficial", "effective",
            }
            for c in head.children):
        return True
    # (b) kopulaarne: predikatiiv ilma (otse)objektita
    has_pred = any(c.dep_ in ("acomp", "attr", "oprd") for c in head.children)
    has_obj = any(c.dep_ in ("dobj", "dative", "nsubjpass", "ccomp")
                  for c in head.children)
    if has_pred and not has_obj:
        return True
    # (a) WordNet-statiivsus
    return _verb_is_stative(head.lemma_.lower())


# WordNeti lausemallid, mille SUBJEKT on elus ("Somebody ----s ..."). Ülejäänud
# mallid (1, 3, 4, 5, 6, 10, 11, 12, 34, 35) nõuavad elutut subjekti
# ("Something ----s ..."). Need on WordNeti enda selektsioonipiirangud, mitte
# meie koostatud loend, ja need on sensepõhised.
_ANIMATE_SUBJECT_FRAMES = frozenset({
    2, 7, 8, 9, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22,
    24, 25, 26, 27, 28, 29, 30, 31, 32, 33,
})


@lru_cache(maxsize=4096)
def _verb_admits_agentive_subject(lemma):
    """Kas verbil on MITTESTATIIVNE sense, mis lubab elusat subjekti?

    'submit'/'collect'/'discharge' lubavad ("Somebody submit something");
    'slope'/'occur' ei luba üheski senses ("Something slope"). Statiivsed
    sensed jäetakse välja, sest need on juba `_verb_is_stative` pärusmaa.
    """
    for synset in _wn.synsets(lemma, pos="v"):
        if synset.lexname() == "verb.stative":
            continue
        lem = next((l for l in synset.lemmas()
                    if l.name().lower() == lemma), None)
        if lem is None:
            continue
        try:
            frames = set(lem.frame_ids())
        except Exception:
            continue
        if frames & _ANIMATE_SUBJECT_FRAMES:
            return True
    return False


def _context_agent_lacks_verb_support(agent_text, head, doc_sent):
    """Kontekstiklassi agent üksi ei tõenda deontilist luba.

    `_agent_is_animate` lubab M0 kontekstiklassid (`noun.artifact`,
    `noun.cognition`, `noun.group`, `noun.location`, `noun.Tops`) positiivseks
    eeldusel, et episteemilisuse värav on juba tegevuse kontrollinud. See
    eeldus ei kehti, sest `_is_epistemic_modal` otsustab lemma tasandil.
    Kui agent kvalifitseerub AINULT kontekstiklassi kaudu, nõua verbilt
    sõltumatut tõendit: mõni mittestatiivne sense peab lubama elusat subjekti.

    Konservatiivne: kui verbi WordNetis ei ole, otsust ei tehta.
    """
    if head is None or not agent_text:
        return False
    # Tingimusteta normikandja (WordNeti `noun.person` vms) ei vaja tuge.
    if _is_agentive(agent_text, allow_context=False):
        return False
    # Ehtne pärisnimi ORG/PERSON-ina on M0 poliitikas samuti tingimusteta.
    agent_lower = agent_text.lower()
    for ent in doc_sent.ents:
        if (_norm_bearer_group_policy(f"NER_{ent.label_}") == _POTENTIAL_NORM_BEARER
                and ent.text.lower() in agent_lower
                and _is_genuine_propername(ent.root.lemma_.lower())):
            return False
    lemma = head.lemma_.lower()
    if not _wn.synsets(lemma, pos="v"):
        return False
    return not _verb_admits_agentive_subject(lemma)


# Meta-tekstuaalne subjekt ("the section describes..." / "this fact sheet
# provides...") — kirjeldab RESSURSSI (dokument/väljaanne/veebileht), mitte
# norm ise. Laiendatud 20.07.2026: ressursi-nimisõnad (fact sheet/webinar/
# toolkit/handbook/publication/guide/guidance/brochure/report/manual/video/
# training/presentation) + kirjeldavad verbid (provide/review/summarize/
# outline/highlight/offer/contain/include) — leid kasutaja käsitsi 300-
# reeglise ülevaatuse käigus (LLM-haru dokumendi-/lingiloendi müra; sama
# muster kordub determ. harus, nt 'This fact sheet provides...THEN
# Community water systems must do after a lead action level exceedance').
META_SUBJ_RE = re.compile(
    r"\b(?:the|this|that|these|those)\s+(?:following\s+)?(?:segment|section|paragraph|passage|document|page|"
    r"topic|table|list|article|chapter|text|fact\s*sheet|webinar|toolkit|"
    r"handbook|publication|guidance(?:\s+document)?|guide|brochure|report|"
    r"manual|video|training|presentation|module|resource)s?\b\s+\w*\s*"
    # Konjugeeritud vormid EKSPLITSIITSELT, AINULT olevik (-s): mineviku
    # kesksõnad (outlined/provided/presented jne) EEMALDATUD, sest need on
    # mitmeti mõistetavad vähendatud relatiivlausena ('the training OUTLINED
    # in the rule' = training MIDA on kirjeldatud, mitte 'training kirjeldab
    # midagi') -> kadus päris kohustus 'Noncertified applicators have to
    # complete the training outlined in the rule...' (leid 25.07.2026).
    # 'state' tüvi kattuks alamstringina 'States'-iga (USA osariigid, väga
    # sage EPA korpuses; leid 25.07.2026, kadus 'The guidance requires
    # States to respond...') -> 'state[s]' nõuab eraldi 'that'-komplementi.
    r"\b(?:describes?|mentions?|discuss(?:es)?|covers?|presents?|notes?|"
    r"explains?|shows?|provides?|reviews?|summarizes?|outlines?|highlights?|"
    r"offers?|contains?|includes?|states?\s+that)\b",
    re.IGNORECASE,
)
# Deontiline modaal meta-fraasi SEES ('This report must include X')
# tahendab, et meta-naoline fraas on lause SUBJEKT koos deontilise
# predikaadiga -- noue dokumendi sisule, mitte meta-kirjeldus ressursist
# (iter9 j22kdiagnostika valepositiiv).
_META_DEONTIC_RE = re.compile(
    r"\b(?:must|shall|should|needs?\s+to|has\s+to|have\s+to|had\s+to|"
    r"(?:is|are|was|were)\s+required\s+to|required\s+to)\b",
    re.IGNORECASE,
)


def _is_meta_textual(sent_text):
    """META_SUBJ_RE match, milles EI esine deontilist modaali."""
    m = META_SUBJ_RE.search(sent_text)
    if not m:
        return False
    if _META_DEONTIC_RE.search(m.group()):
        return False
    return True


# Eesmärgi-konstruktsioon ("is intended/designed to...") — pole norm
PURPOSE_RE = re.compile(
    r"\b(?:is|are|was|were)\s+(?:intended|designed|meant|aimed)\s+to\b",
    re.IGNORECASE,
)

# Reportatiivne dokumendikeel, mitte adressaadile suunatud soovitus või kohustus.
# Piirame mustri kindlate verbidega, et tavaline "should submit" säiliks.
REPORTATIVE_SHOULD_RE = re.compile(
    r"\bshould\s+(?:be\s+)?(?:noted|understood|remembered|emphasized)\b",
    re.IGNORECASE,
)

# Informational page/title construction, not a duty to possess knowledge.
# The anchored form avoids filtering ordinary clauses such as
# ``Landlords need to know the inspection date before filing``.
NEED_TO_KNOW_TITLE_RE = re.compile(
    r"^\s*what\s+.+?\s+need(?:s)?\s+to\s+know(?:\s+about\b|\s*$)",
    re.IGNORECASE,
)

# First-person FAQ/request descriptions state the writer's immediate need,
# rather than imposing a norm on a class of addressees. Keep this deliberately
# narrow: ordinary ``I need to`` and all second/third-person duties remain.
FIRST_PERSON_LIMITED_NEED_RE = re.compile(
    r"^\s*I\s+(?:only|just)\s+need\s+to\b",
    re.IGNORECASE,
)

EVALUATIVE_MAY_FIND_RE = re.compile(
    r"\bmay\s+(?:also\s+)?find\b[^.;!?]{0,320}\b"
    r"(?:useful|helpful|valuable|beneficial|effective)\b",
    re.IGNORECASE,
)

# ``should automatically be <VBN>`` normally predicts system behaviour or an
# expected outcome (``the request should automatically be accepted``).  It
# does not recommend an action to the grammatical patient.  Keep the pattern
# narrow: ordinary recommendations such as ``operators should be trained``
# remain eligible.
EXPECTED_AUTOMATIC_OUTCOME_RE = re.compile(
    r"\bshould\s+automatically\s+be\s+\w+(?:ed|en)\b",
    re.IGNORECASE,
)

# ``may face a risk/chance`` describes an outcome for the subject; it does not
# grant that subject permission to perform the following event.  This is a
# structural lexical frame, not a list of domain-specific subject nouns.
MAY_OUTCOME_FRAME_RE = re.compile(
    r"\bmay\s+(?:face|encounter|experience)\s+(?:a|an|the)?\s*"
    r"(?:greater\s+|increased\s+|significant\s+|potential\s+)?"
    r"(?:risk|chance|possibility|likelihood|probability)\b",
    re.IGNORECASE,
)

# Availability and interpretive-variation statements use an agentive subject
# and an active verb, so WordNet agentivity alone cannot distinguish them from
# permissions.  Keep these patterns narrow and anchored to lexical evidence
# that states possibility rather than a right to act.
DESCRIPTIVE_MAY_ACTION_RE = re.compile(
    r"(?:\bsome\s+(?:vendors?|providers?|companies?)\s+may\s+"
    r"(?:offer|provide)\s+(?:services?|information|assistance)\b|"
    r"\bmay\s+take\s+(?:different|varying)\s+"
    r"(?:interpretations?|views?|approaches?)\b)",
    re.IGNORECASE,
)

# A colon-introduced list of legitimacy factors or criteria describes what
# counts as a member of a class.  ``must involve/include`` in that frame is a
# necessary definitional condition, not an obligation borne by the subject.
CONSTITUTIVE_CRITERION_MUST_RE = re.compile(
    r"\b(?:factors?|criteria)\s+(?:are|include)\b[^:]{0,160}:"
    r"[^.!?]{0,240}\bmust\s+(?:involve|include|consist\s+of|contain)\b",
    re.IGNORECASE,
)

# Discourse about a need, or a request to explain a quoted requirement, does
# not itself assert that requirement.  These forms are anchored to their
# reporting frame so ordinary ``X needs to ...`` obligations remain eligible.
REPORTED_NORM_RE = re.compile(
    r"(?:^\s*please\s+explain\s+(?:why|whether|how)\b.*\b"
    r"(?:required|must|should|need(?:s)?\s+to)\b|"
    r"\b(?:this|that|it)\s+(?:emphasizes?|highlights?|underscores?|"
    r"illustrates?)\s+the\s+need\s+to\b|"
    r"\bshould\s+go\s+without\s+saying\b)",
    re.IGNORECASE,
)

# Lause, mis ainult REFERERIB teisele normile, ei ole iseseisev normiallikas.
# Näiteks ``This rule states that EPA must ...`` sisaldab küll modaali, kuid
# allikas väidab dokumentaalselt, mida üks teine reegel ütleb. Modaali
# esivanemate kontroll toimub süntaksipuul, sest pelk stringimuster võiks
# blokeerida ehtsa normi, mille subjektiks on näiteks ``the state``.
_REPORTATIVE_HEADS = {
    "say", "state", "describe", "explain", "indicate", "note",
    "mention", "report", "summarize", "outline", "confirm",
}


# Normi-teksti tähisevad nimisõnad (suletud grammatiline klass, üldine
# õigus-register, mitte domeenisonavara): kui raportoiva verbi subjekt VÕI
# klausli pea on selline nimisõna, on klausli sisu norm ISE, mitte jutustus.
_NORM_DOC_NOUNS = frozenset({
    "requirement", "regulation", "rule", "standard", "provision",
    "section", "subsection", "paragraph", "statute", "ordinance",
    "guideline", "criterion", "specification", "directive",
    "restriction", "prohibition", "condition",
    # iter8: täiendatud vihje-jäägi analüüsist — normi-dokumendi liigid.
    # ("guidance" EI kuulu siia: guidance-dokumendid on sõnaselgelt
    # mitte-siduvad, vt is_noise/disclaimer-käsitlust.)
    "statement", "policy", "notice", "order", "permit",
})


def _head_has_norm_doc_subject(verb_tok):
    """Kas verbi subjekt on normi-teksti nimisõna ('requirements state')?"""
    return any(c.dep_ in ("nsubj", "nsubjpass")
               and c.lemma_.lower() in _NORM_DOC_NOUNS
               for c in verb_tok.children)


def _modal_is_reported_clause(modal_token):
    """Return True when a modal is embedded under a reporting predicate."""
    if modal_token is None:
        return False
    node = modal_token
    seen = set()
    while node is not None and node.i not in seen:
        seen.add(node.i)
        head = node.head
        if head is node:
            break
        if (head.pos_ in {"VERB", "AUX"}
                and head.lemma_.lower() in _REPORTATIVE_HEADS
                and node.dep_ in {"ccomp", "xcomp", "advcl"}):
            # iter7 klass 4: normi-tekst ise räägib ('the transporter
            # requirements state that a transporter must not ...') --
            # sisu on asserteeritud norm, jäta raportoiv raam vahele ja
            # jätka ronimist (ülalpool võib olla ehe jutustusraam).
            if _head_has_norm_doc_subject(head):
                node = head
                continue
            # iter9 fixD: adressatiivne subjektita imperatiiv
            # ('Please note that X must Y' / 'Remember that ...') --
            # ccomp-sisu on lausega vahetult edastatav norm, mitte
            # kolmanda osapoole jutustus (paralleel iter5b erandiga
            # _modal_is_embedded-is).
            if _is_addressive_frame(head):
                return False
            return True
        node = head
    return False


def _must_perfect_is_non_deontic(modal_text, modal_token, doc_sent, sent_text):
    """Reject epistemic/definitional ``must have <VBN>`` readings.

    Perfect ``must`` with a stative predicate is an inference (``must have
    had``), not an obligation.  A perfect passive over a lexical non-bearer
    without a deadline normally specifies the state/provenance of an object
    (``used oil must have been refined``), not an action addressed to it.
    Explicit actor subjects and temporal compliance deadlines remain valid.
    """
    if modal_text.lower() != "must" or modal_token is None:
        return False
    if re.search(r"\bmust\s+have\s+had\b", sent_text, re.IGNORECASE):
        return True
    head = _modal_head_verb(doc_sent, modal_token.idx)
    perfect_passive = bool(re.search(
        r"\bmust\s+have\s+been\s+\w+(?:ed|en)\b",
        sent_text, re.IGNORECASE,
    ))
    if head is None or (head.tag_ != "VBN" and not perfect_passive):
        return False
    if (not perfect_passive
            and not any(child.dep_ == "aux" and child.lemma_.lower() == "have"
                        for child in head.children)):
        return False
    if _verb_is_stative(head.lemma_.lower()):
        return True
    if re.search(
            r"\b(?:by|before|no\s+later\s+than|within|as\s+of)\b",
            sent_text, re.IGNORECASE):
        return False
    subject = _modal_subject_token(doc_sent, modal_token.idx)
    if subject is None:
        return True
    return not _word_is_animate(
        subject.lemma_.lower(), allow_context=True
    )


def _modal_is_colon_list(sent_text, modal_end):
    """Return True for a modal clause whose missing action continues as a list.

    ``must meet the following characteristics: ...; and ...`` cannot be
    rendered safely from the first dependency subtree alone. Until list
    projection is implemented, rejecting the incomplete candidate is safer
    than presenting the introductory fragment as a complete rule.
    """
    tail = sent_text[modal_end:]
    return bool(re.search(
        r":\s*[A-Za-z][^.!?]{0,180};\s*(?:and\s+)?[A-Za-z]",
        tail,
    ))


def _split_semicolons_top_level(text):
    """Jaga semikooloni kohal ainult sulgude tasemel 0.

    kimi-fixCIT1: tsitaatide sees olev semikoolon ('(Memo, Lowrance to
    Citizen; July 12, 1991 (RCRA Online #11628))') ei ole koordinatsiooni-
    eraldaja -- tavaline re.split(';') lõikas tsitaadi pooleli ja kaotas
    kuupäeva/numbri (vt juhtumid 3147, 4162). Valvur
    RULE_EXTRACTOR_SEMICOLON_PAREN=0 ennistab naiviivse tükeldamise.
    """
    if os.environ.get("RULE_EXTRACTOR_SEMICOLON_PAREN", "1") == "0":
        return re.split(r"\s*;\s*", text)
    parts = []
    depth = 0
    current = []
    for ch in text:
        if ch in "([":
            depth += 1
        elif ch in ")]" and depth > 0:
            depth -= 1
        if ch == ";" and depth == 0:
            parts.append("".join(current).strip())
            current = []
        else:
            current.append(ch)
    parts.append("".join(current).strip())
    return parts


def _colon_list_actions(sent_text, modal_end):
    """Extract independent actions from a controlled ``following:`` list."""
    tail = sent_text[modal_end:]
    colon = re.search(r"\bfollowing\b[^:]{0,100}:", tail, re.IGNORECASE)
    if colon is None:
        return []
    items = _split_semicolons_top_level(tail[colon.end():].strip(" ."))
    actions = []
    for item in items:
        item = re.sub(r"^(?:and|or|then)\s+", "", item.strip(),
                      flags=re.IGNORECASE).strip(" ,.")
        if len(item) < MIN_ACTION_LENGTH:
            continue
        # Shared modal requires the base form (``must provide``), while list
        # prose often starts with a finite, capitalised verb (``Provides``).
        # Lemmatise only the initial root verb of this controlled list item.
        try:
            item_doc = nlp(item)
            root = next((t for t in item_doc if t.dep_ == "ROOT"), None)
            root_lemma = root.lemma_ if root is not None else ""
            # ``Focuses on reducing ...`` võib olla parseris ekslikult NOUN;
            # WordNeti verbimorfoloogia lubab selle piiratud mustri taastada.
            if (root is not None and root.i == 0 and root.pos_ == "NOUN"
                    and any(t.pos_ == "VERB" for t in item_doc[1:])):
                root_lemma = _wn.morphy(root.text.lower(), "v") or ""
            if (root is not None and root.i == 0 and root_lemma
                    and root_lemma.lower() != root.text.lower()):
                item = root_lemma + item[len(root.text):]
        except Exception:
            pass
        fragment_type = _fragment_type(item)
        if fragment_type in {"vp", "clause"}:
            actions.append(item)
            continue
        # Loendi elemendid võivad olla suurtähega algavad finiitvormid
        # (``Provides ...``, ``Focuses ...``), mida parser märgendab vahel
        # NP-laadsena. Need on lubatud ainult ilma oma subjektita, sest siis
        # on tegevuse subjektiks ülemise klausli jagatud agent.
        try:
            item_doc = nlp(item)
            has_verb = _toks_have_verb(list(item_doc))
            has_subject = any(t.dep_ in {"nsubj", "nsubjpass"}
                              for t in item_doc)
        except Exception:
            has_verb = has_subject = False
        if has_verb and not has_subject:
            actions.append(item)
    return actions if len(actions) >= 2 else []

# Nimisõnad, mis võivad küll olla lause grammatiline subjekt, kuid ei saa
# selles süsteemis olla tegevusloa adressaadid. Need on nähtuse, tulemuse või
# info kandjad, mitte tegutsevad normikandjad.
_NON_AGENTIVE_MAY_HEADS = {
    "result", "finding", "data", "datum", "information", "emission", "level",
    "water", "floodwater", "flood", "issue", "effect", "protectiveness",
    "assessment", "consideration", "ingredient", "irritant", "marsh",
    "forest", "pile", "requirement",
}


def _subject_head_lemma(doc_sent, modal_pos):
    """Tagasta modaali põhiverbi subjekti põhisõna lemma."""
    subj = _modal_subject_token(doc_sent, modal_pos)
    if subj is None:
        return ""
    head = subj
    while head.dep_ in {"conj", "compound", "appos"} and head.head is not head:
        head = head.head
    return head.lemma_.lower()


def _is_descriptive_responsibility(doc_sent, modal_pos, modal_text):
    """Filtreeri ressursi/programmi kirjeldus, mitte adressaadile suunatud norm.

    ``operator is responsible for`` jääb lubatud konstruktsiooniks; filter
    rakendub ainult dokumenteeriva või programmi-laadse subjektiga.
    """
    if "responsible for" not in modal_text.lower():
        return False
    subj = _modal_subject_token(doc_sent, modal_pos)
    if subj is None:
        return False
    phrase = " ".join(t.text.lower() for t in subj.subtree)
    return bool(re.search(
        r"\b(?:program|survey|assessment|fact\s+sheet|webinar|guide|"
        r"report|website|resource|publication|video|manual)\b", phrase,
        re.IGNORECASE))


def _responsibility_complement_is_nominal(doc_sent, modal_end, modal_text):
    """Reject ``responsible for`` followed by a thing rather than an act."""
    if "responsible for" not in str(modal_text).lower():
        return False
    candidates = [
        token for token in doc_sent
        if token.idx >= modal_end
        and token.pos_ not in {"PUNCT", "DET", "SPACE"}
    ]
    if not candidates:
        return True
    # A verb buried in ``programs that protect X`` must not turn the nominal
    # portfolio description into a regulated action.
    return candidates[0].pos_ in {"NOUN", "PROPN", "PRON"}

# ============================================================
# NOISE FILTERS
# ============================================================

# "May" as month name (not modal verb) — e.g. "May 4, 2024"
DATE_MAY_RE = re.compile(r"\bMay\s+\d", re.IGNORECASE)

# Navigation / boilerplate text
NAV_TEXT_RE = re.compile(
    r"\b(Learn more|Read more|Click here|Visit\s|Download\s|Sign up|"
    r"Contact us|See also|Go to|For more information|Subscribe|"
    r"Share this|Print this|Back to top|Skip to|Table of Contents|"
    r"Related (?:Links|Resources|Topics)|Last updated on|"
    r"Disclaimer|Privacy Policy|Copyright|All rights reserved)\b",
    re.IGNORECASE,
)

# iter6 gap1: paljas 'Copyright' alternatiiv tappis ka REGULEERITUD sisu
# ('copyrighted items', 'the copyright owner' — lause 'Permission to
# reproduce copyrighted items ... must be secured from the copyright
# owner.' kadus). Jaluse-'Copyright' nõuab konteksti (©/(c)/aastaarv/
# koolon/'notice'). Valvur: RULE_EXTRACTOR_NAV_COPYRIGHT_CTX=0 taastab vana.
NAV_TEXT_RE_COPYRIGHT_CTX = re.compile(
    r"\b(Learn more|Read more|Click here|Visit\s|Download\s|Sign up|"
    r"Contact us|See also|Go to|For more information|Subscribe|"
    r"Share this|Print this|Back to top|Skip to|Table of Contents|"
    r"Related (?:Links|Resources|Topics)|Last updated on|"
    r"Disclaimer|Privacy Policy|All rights reserved)\b|"
    r"\bCopyright\s*(?:©|\(c\)|\d{4}|:|notice)",
    re.IGNORECASE,
)

# Non-English content (CJK, Arabic, Cyrillic, Japanese, etc.)
NON_ENGLISH_RE = re.compile(
    r"[\u0600-\u06ff\u0400-\u04ff\u3040-\u309f\u30a0-\u30ff"
    r"\u4e00-\u9fff\uac00-\ud7af\u0900-\u097f\u0e00-\u0e7f]"
)

# NB: episteemilise "may/can" eristamine deontilisest (6 verbiloendit:
# FACTUAL_MAY/CAN_CAPABILITY/PASSIVE_DESC/STATUS/INFORMATIONAL/CAN_ALSO/
# DESCRIPTIVE) ja REGULATORY_AGENT_RE on EEMALDATUD — asendatud ühe
# printsipiaalse, tekstist sõltumatu signaaliga: kas modaali subjekt on
# AGENTIIVNE (WordNet-elusus + NER). Vt _agent_is_animate / _word_is_animate.

# Table/list data patterns (chemical IDs, dates in columns, etc.)
TABLE_DATA_RE = re.compile(
    r"(?:\d{2,4}[-/]\d{2}[-/]\d{2,4}\s*){2,}|"  # multiple dates
    r"(?:[A-Z]{2,}-\d{3,}\s*){2,}|"               # IDs like GDCI-009801
    r"\d{3,}-\d{2,}-\d{1,}",                       # CAS numbers like 741-58-2
)

# Minimum action length (lubab lühikesi päris-tegevusi nagu 'wear a mask')
MIN_ACTION_LENGTH = 10

# Minimum source sentence length
MIN_SENTENCE_LENGTH = 25


def is_noise(sent_text, modal_text, action_text, agent_text="",
             min_action_len=MIN_ACTION_LENGTH):
    """Check if a detected rule is noise that should be filtered out.

    Enhanced v2: deep permission filtering for 'can'/'may' noise.
    `min_action_len`: tingimuslikud meetodid (eksplitsiitne/tagantjärele IF-THEN)
    annavad madalama läve — seal on klausli-verbi-kontroll juba tugev tõend, nii et
    lühikesed päris-tegevused ('call 911') ei ole müra.
    """
    modal_lower = modal_text.lower()

    # 1. "May" as month name
    if modal_lower == "may" and DATE_MAY_RE.search(sent_text):
        may_pos = sent_text.lower().find("may")
        if may_pos >= 0:
            after = sent_text[may_pos + 3:may_pos + 6].strip()
            if after and after[0].isdigit():
                return True

    # 2. Navigation/boilerplate
    _nav_re = (NAV_TEXT_RE_COPYRIGHT_CTX
               if os.environ.get("RULE_EXTRACTOR_NAV_COPYRIGHT_CTX", "1")
               == "1"
               else NAV_TEXT_RE)
    # iter9 fixG: nav-fraas on boilerplate VETO ainult lause-alguses (pos < 30)
    # voi modaalita kontekstis (M3/M5). Modaaliga normilause keskel olev
    # 'for more information'/'go to' on tegevuse sihtotstarve, mitte
    # veebi-navigatsioon ('All inquiries must go to EPA press office').
    _nav_m = _nav_re.search(sent_text)
    if _nav_m and (not modal_lower or _nav_m.start() < 30):
        return True

    # 3. Non-English content
    non_eng_chars = len(NON_ENGLISH_RE.findall(sent_text))
    if non_eng_chars > 3:
        return True

    # 4. Questions — not regulatory rules
    if re.search(r"\?[\"'”’]?\s*$", sent_text):
        return True

    # 5. Table/list data
    _sent_for_table = sent_text
    if os.environ.get("RULE_EXTRACTOR_NOISE_PHONE_MASK", "1") == "1":
        # Telefoninumber ('1-800-424-8802') pole tabeliandmed — maskeeri enne
        # TABLE_DATA_RE kontrolli, muidu kaob tegelik kohustus ('... should be
        # reported through the National Response Center at 1-800-424-8802.',
        # iter6 gap1). CAS-numbri muster (741-58-2) telefoni ei kata.
        _sent_for_table = re.sub(r"\b1?-?\d{3}-\d{3}-\d{4}\b", " ",
                                 sent_text)
    if TABLE_DATA_RE.search(_sent_for_table):
        return True

    # 6. Action too short or empty
    # fixQ2: luhike, aga TAIELIK klausel (agent+modaal+tegevus leitud,
    # nt repair-poolitatud 'firms must be certified.') -- pindmine
    # pikkuseheuristika ei tohi seda tappa. Valvur:
    # RULE_EXTRACTOR_FIXQ_SHORT_CLAUSE=0.
    # fixQ5: leevendus AINULT kova-modaaliga taisklauslile (pehme
    # 'should'-luhiklauselid olid embedded-konteksti toraked);
    # lause-pikkuse leevendus eemaldatud (4 halba : 1 hea).
    _hard_modal = bool(re.search(
        r"\b(?:must|shall|required|prohibited|needs?\s+to|"
        r"ha(?:ve|s)\s+to)\b",
        str(modal_text or ""), re.IGNORECASE))
    _full_clause = (
        os.environ.get("RULE_EXTRACTOR_FIXQ_SHORT_CLAUSE", "1") == "1"
        and _hard_modal
        and bool(str(modal_text or "").strip())
        and bool(str(agent_text or "").strip()))
    _eff_min_action = (min(min_action_len, 8) if _full_clause
                       else min_action_len)
    if not action_text or len(action_text.strip()) < _eff_min_action:
        return True
    if _full_clause and len(action_text.strip()) < min_action_len:
        # Junk-varavad AINULT leevendatud rajal (fixQ5):
        # - paljas aktiivne verb ilma komplemendita ('consider.')
        # - sidekriips/jutumark-torakas ('-address', 'be like "')
        # - agent == tegevuse verb ('use should use the tool')
        _act = action_text.strip()
        _words = re.findall(r"[A-Za-z][a-z-]+", _act)
        if (len(_words) == 1
                and _words[0].lower() not in {"be", "been", "being",
                                              "get"}):
            return True
        if _act.startswith(("-", '"', "'")) or _act.count('"') % 2 == 1:
            return True
        _agent_words = re.findall(r"[A-Za-z]+", str(agent_text or ""))
        if (_agent_words and _words
                and _agent_words[-1].lower() == _words[0].lower()):
            return True
        # fixQ6: lause l6peb lyhendi-taolise punktiiriga
        # ('you must be a U.S.' = poolitatud NP, mitte norm).
        if re.search(r"(?:\b[A-Za-z]\.){2,}\s*$", sent_text.strip()):
            return True

    # 7. Source sentence too short
    if len(sent_text.strip()) < MIN_SENTENCE_LENGTH:
        return True

    # A scrape fragment ending in a determiner, preposition or unresolved
    # wh-word cannot support a complete action, regardless of modal evidence.
    # (?<!-): käini-koodi lõpp ('SF-428-A.') pole fragment — sidekriipsu
    # j?rel olev 'A' ei ole vaba määr sõna (iter7 juhtum 37).
    if re.search(
            r"(?<!-)\b(?:a|an|the|of|to|for|with|from|by|and|or|which|"
            r"what|whose|as)[.?!\"'”’]*\s*$",
            sent_text, re.IGNORECASE):
        return True
    if (re.search(r"\bnot\s+required\s*$", sent_text, re.IGNORECASE)
            and modal_lower not in {"is not required to", "are not required to"}):
        return True
    if (not re.search(r"[.!?;:)\]\"'”’]\s*$", sent_text.strip())
            and re.search(
                r"(?:\b(?:spec|cert)\b|\bPrevention\s+of\s+Sign)\s*$",
                sent_text, re.IGNORECASE)):
        return True

    # 8. Action is mostly numbers/codes (not meaningful)
    alpha_chars = sum(1 for c in action_text if c.isalpha())
    if alpha_chars < len(action_text) * 0.4:
        return True

    # 9. Bad agent — too short, punctuation artifacts, or conjunction fragments
    if agent_text:
        clean_agent = agent_text.strip()
        if (len(clean_agent) < 3
                and clean_agent.lower() not in _AGENT_PRONOUNS):
            return True
        punct_ratio = sum(1 for c in clean_agent if c in "()[]{}|/\\<>@#$%^&*") / max(len(clean_agent), 1)
        if punct_ratio > 0.3:
            return True
        # Agent is just a conjunction/fragment (should have been caught by _sanitize_agent)
        if clean_agent.lower() in _BAD_SOLE_AGENTS:
            return True

    # NB: may/can episteemiline-vs-deontiline eristus ('levels may rise' vs
    # 'operator may discharge') tehakse nüüd extract_deontic_from_sentence-is
    # _agent_is_animate kaudu (vajab NER-i tokeneid). See asendab 6 verbiloendit
    # + REGULATORY_AGENT_RE ühe printsipiaalse elusus-signaaliga (WordNet + NER).
    return False


# ============================================================
# TEXT PREPROCESSING
# ============================================================

_SCRAPE_BULLET_LINE_RE = re.compile(
    r"^\s*(?:(?:[\u2022\u2023\u25e6\u2043\u25aa\u25cf])|"
    r"(?:[-*](?=\s+))|(?:\d{1,3}[.)](?=\s+)))\s*(?P<content>.+?)\s*$"
)
_SCRAPE_HEADING_CUE_RE = re.compile(
    r"\b(?:must|shall|should|may|can|need|if|when|unless|provided|"
    r"because|which|that|is|are|was|were|do|does|did)\b",
    re.IGNORECASE,
)
_SCRAPE_CONDITIONAL_HEADING_RE = re.compile(
    r"^\s*(?:if|when|whenever|in\s+case\s+of|in\s+the\s+event\s+of)\b",
    re.IGNORECASE,
)


def _looks_like_scraped_heading_line(line: str) -> bool:
    """Return true only for an unambiguous standalone web heading.

    Ordinary wrapped prose is deliberately excluded.  A heading is either a
    short title-cased/all-caps line without a finite-clause cue, or a short
    label ending in a colon.  Conditional headings remain intact for M5a.
    """
    value = str(line or "").strip()
    if not value or _SCRAPE_CONDITIONAL_HEADING_RE.match(value):
        return False
    if value.endswith((".", "?", "!", ";")):
        return False
    words = re.findall(r"[A-Za-z][A-Za-z'’-]*", value)
    if not words or len(words) > 12:
        return False
    if _SCRAPE_HEADING_CUE_RE.search(value):
        return False
    if value.endswith(":"):
        return len(words) <= 10
    title_case = sum(word[:1].isupper() for word in words) / len(words)
    all_caps = sum(word.isupper() for word in words) / len(words)
    return (len(words) >= 2 and title_case >= 0.75) or all_caps >= 0.75


def _normalize_scraped_layout(text: str) -> str:
    """Restore only strong block boundaries lost by web scraping.

    Bullet and numbered items are independent extraction units.  Other line
    breaks are treated as visual wrapping and joined with a space, so a
    sentence split between two HTML/text lines is not changed into two
    propositions.  The function intentionally does not infer boundaries from
    capitalization alone; that remains the parser-based run-on layer below.
    """
    blocks: list[str] = []
    for raw_line in str(text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        bullet = _SCRAPE_BULLET_LINE_RE.match(line)
        if bullet:
            if blocks:
                previous = blocks[-1].rstrip()
                if previous and previous[-1] not in ".!?;:":
                    blocks[-1] = previous + "."
            blocks.append(bullet.group("content").strip())
            continue
        if _looks_like_scraped_heading_line(line):
            if blocks:
                previous = blocks[-1].rstrip()
                if previous and previous[-1] not in ".!?;:":
                    blocks[-1] = previous + "."
            # A title without punctuation must remain a separate parser unit;
            # a colon is retained because M5a may use it as a heading marker.
            blocks.append(line if line.endswith(":") else line + ".")
            continue
        if blocks:
            blocks[-1] = f"{blocks[-1].rstrip()} {line}"
        else:
            blocks.append(line)
    return "\n".join(blocks)

def clean_text(text):
    """Clean and normalize input text."""
    if not text or pd.isna(text):
        return ""
    text = str(text)
    # Convert literal \n to actual newlines first
    text = text.replace("\\n", "\n")
    # Some exported JSON/CSV rows retain escape spelling as visible text.
    # Normalise only unambiguous escapes used in prose; do not decode arbitrary
    # backslash sequences or alter citations.
    text = text.replace("\\'", "'").replace('\\"', '"')
    text = re.sub(r"\\u(?:200b|200c|200d|feff)", "", text,
                  flags=re.IGNORECASE)
    # Remove START_URL/URL lines entirely
    text = re.sub(r"(?:START_)?URL:\s*https?://\S+", "", text)
    # Remove BASE_DOMAIN lines entirely
    text = re.sub(r"BASE_DOMAIN:\s*[^\n]+", "", text)
    # TITLE lines: remove "TITLE: ... | US EPA" prefix, keep content after it
    text = re.sub(r"TITLE:\s*[^|\n]+\|\s*US\s+EPA\s*", "", text)
    # Fallback: if TITLE without pipe, remove just the TITLE: prefix
    text = re.sub(r"TITLE:\s*", "", text)
    # Remove common page furniture
    text = re.sub(
        r"^\s*(?:Share|Print|Email|Tweet|Facebook|Twitter|LinkedIn|"
        r"Table of Contents|Skip to (?:main )?content|"
        r"Breadcrumb|Footer|Header|Navigation|Menu|Sidebar)\s*$",
        "", text, flags=re.IGNORECASE | re.MULTILINE
    )
    # Remove standalone dates like "Last updated on May 1, 2025"
    text = re.sub(r"Last updated on [A-Z][a-z]+ \d{1,2},? \d{4}", "", text)
    # Scraped bullet labels can be fused between two independent clauses.
    # The year and label are provenance, not part of either proposition.
    text = re.sub(
        r"(?<![.!?])\s+\d{4}\s+Requirement:\s*", ". ", text,
        flags=re.IGNORECASE,
    )
    # Keep strong scrape-layout boundaries long enough to turn list items and
    # standalone headings into independent sentence candidates. Ordinary line
    # wrapping is joined by _normalize_scraped_layout instead.
    text = _normalize_scraped_layout(text)
    # Normalize whitespace
    text = re.sub(r"\s+", " ", text).strip()
    return text


def split_sentences(text):
    """Split text into sentences using spaCy."""
    if not text:
        return []
    doc = nlp(text)
    return [sent.text.strip() for sent in doc.sents if sent.text.strip()]


# ============================================================
# SÜNTAKTILINE LAUSE-VORMISTUSE DETEKTOR (pealkiri/menüü/nimisõna-hunnik filter)
# ============================================================
# Pealkiri/menüü/loend EI ole hästivormistatud lause — puudub finiitne verb +
# subjekt-predikaat. Süntaktiline värav filtreerib need ILMA teemasõnata.

def _has_finite_verb(doc_sent):
    """Kas lauses on FINIITNE (ajavormiga) verb? Ilma selleta = nimisõna-/menüü-
    hunnik, mitte klausel. VBZ/VBP/VBD = tensed; MD = modaal; aux-iga = finiitne."""
    for t in doc_sent:
        if t.tag_ in ("VBZ", "VBP", "VBD", "MD"):
            return True
        if t.pos_ in ("VERB", "AUX") and any(
                c.dep_ in ("aux", "auxpass") and c.tag_ in ("VBZ", "VBP", "VBD", "MD")
                for c in t.children):
            return True
    return False


def _looks_like_sentence(doc_sent):
    """Süntaktiline 'kas see on lause?' värav (teema-sõltumatu):
      - toru-eraldatud menüü ('A | B | C')
      - finiitse verbita nimisõna-hunnik
      - pealkirja-hunnik: liiga palju Title-Case ÜLDsõnu (mitte pärisnimed/lause-algus)
    """
    txt = doc_sent.text
    if txt.count("|") >= 2:                      # navigatsioonimenüü
        return False
    if not _has_finite_verb(doc_sent):           # nimisõna-/menüü-hunnik
        return False
    content = [t for t in doc_sent if t.is_alpha and not t.is_stop]
    if len(content) >= 6:
        first_i = doc_sent[0].i
        # Title-Case ÜLDsõnad (mitte PROPN ega lause-algus) = pealkirja-artefakt
        caps = sum(1 for t in content
                   if t.text[:1].isupper() and t.pos_ != "PROPN" and t.i != first_i)
        if caps / len(content) > 0.4:
            return False
    return True


def _after_modal_has_verb(doc_sent, abs_modal_end, lookahead=25):
    """Kas modaali JÄREL on verbaalne tegevus? 'must submit' (verb) vs 'is
    responsible for several states' (nimisõna -> 'must <noun>' praht). Teemast
    sõltumatu: deontiline tegevus PEAB olema verbaalne (verb/aux/gerund)."""
    n = 0
    for t in doc_sent:
        if t.idx < abs_modal_end:
            continue
        if n >= lookahead:
            break
        n += 1
        if t.pos_ in ("VERB", "AUX") or t.tag_ in ("VBG", "VBN"):
            return True
    return False


# ============================================================
# RUN-ON SEGMENTEERIMINE (puuduvad lause-piirid scrape-tekstis)
# ============================================================
# Veebi-scrape kleebib pealkirjad/nupud/lõigud kokku ILMA kirjavahemärgita
# ('...immediate danger Heat-related illness can cause death'). spaCy ei suuda
# neid lahutada -> tingimus/agent lekib üle ploki-piiri. Tuvastame piiri
# DETERMINISTLIKULT (teema-sõltumatu, parse + suurtähe-signaal), lisame '. ' ja
# parsime uuesti. KÕIK väravad nõuavad, et MÕLEMAD pooled on terved klauslid ->
# ei lõhu nimisõnafraase ega lühendeid.

def _has_finite_verb_range(doc, lo, hi):
    """Kas token-indeksite [lo, hi) vahemikus on finiitne (ajavormiga) verb?"""
    for t in doc[lo:hi]:
        if t.tag_ in ("VBZ", "VBP", "VBD", "MD"):
            return True
        if t.pos_ in ("VERB", "AUX") and any(
                c.dep_ in ("aux", "auxpass") and c.tag_ in ("VBZ", "VBP", "VBD", "MD")
                for c in t.children):
            return True
    return False


def _starts_new_clause(doc, lo, hi):
    """Kas vahemik [lo, hi) sisaldab UUT klauslit = subjekt (nsubj/nsubjpass) +
    finiitne verb? Parem-poole värav: ilma selleta pole tegu iseseisva lausega."""
    has_subj = any(t.dep_ in ("nsubj", "nsubjpass") for t in doc[lo:hi])
    return has_subj and _has_finite_verb_range(doc, lo, hi)


def _is_finite(tok):
    """Finiitne verb: ajavorm (VBZ/VBP/VBD) või modaal (MD), kas ise või aux'iga."""
    return (tok.tag_ in ("VBZ", "VBP", "VBD", "MD")
            or (tok.pos_ in ("VERB", "AUX")
                and any(c.dep_ in ("aux", "auxpass")
                        and c.tag_ in ("VBZ", "VBP", "VBD", "MD")
                        for c in tok.children)))


def _has_clause_pred_range(doc, lo, hi):
    """Kas vahemikus [lo, hi) on klausli predikaat: finiitne verb VÕI imperatiiv
    (VB-verb ROOT/advcl/parataxis/conj ilma subjektita, nt 'Call 911', 'See X').
    Imperatiivid on EPA tekstis sagedad ja on terved klauslid ilma finiitsuseta."""
    for t in doc[lo:hi]:
        if _is_finite(t):
            return True
        if (t.pos_ == "VERB" and t.tag_ == "VB"
                and t.dep_ in ("ROOT", "advcl", "parataxis", "conj", "ccomp")
                and not any(c.dep_ in ("nsubj", "nsubjpass") for c in t.children)):
            return True
    return False


def _has_unmarked_modal_clause_start(doc, lo, hi):
    """Detect ``... object The agency must ...`` after a scrape join.

    Some English spaCy parses attach the second clause as a relative clause
    because the source has no punctuation or coordinator.  Require a local
    nominal start followed by a modal and a verbal predicate.  A relative
    marker such as ``that`` or ``which`` is not a nominal start and therefore
    keeps the embedded clause intact.
    """
    if not (0 <= lo < hi):
        return False
    # An introductory conditional or other subordinate clause is commonly
    # followed by its main clause after a comma: ``If X, you must Y``.  That
    # comma is an explicit clause boundary, but it is not a scraped run-on
    # boundary.  The detector is for genuinely unmarked joins such as
    # ``... the UST You must notify ...``.
    if lo > 0:
        previous = doc[lo - 1]
        if previous.lower_ in {"that", "which", "who", "whom", "whose"}:
            return False
        if previous.is_punct or previous.dep_ in {"cc", "mark"}:
            return False
    start = doc[lo]
    if start.pos_ not in {"DET", "NOUN", "PROPN", "PRON"}:
        return False
    if start.lower_ in {"that", "which", "who", "whom", "whose"}:
        return False
    if (start.pos_ in {"NOUN", "PROPN", "PRON"}
            and start.dep_ not in {"nsubj", "nsubjpass"}):
        return False
    # A parser may attach a genuine relative clause as ``relcl`` to the noun
    # immediately on the left (``steps The EEOC will take``).  It has the
    # same local subject+modal shape as a scraped join, but the dependency
    # attachment proves that it still belongs to the left noun phrase.
    # With a proper-name/NER subject this is a reliable relative-clause
    # signal (``steps The EEOC will take``).  Small-model parses of ordinary
    # scraped joins such as ``report The agency must retain`` may attach the
    # predicate to the left noun as ``relcl`` even though no relative marker
    # exists; those joins must remain recoverable.
    # The subject must begin at the candidate clause start (optionally after
    # a determiner/adjective).  Scanning the complete suffix here made every
    # candidate boundary revisit the rest of a long scraped page.
    subject = next(
        (token for token in doc[lo:min(hi, lo + 3)]
         if token.dep_ in {"nsubj", "nsubjpass"}
         and token.pos_ in {"NOUN", "PROPN", "PRON"}),
        None,
    )
    if subject is None or subject.i - lo > 2:
        return False
    if (_modifies_left_noun(subject)
            and (subject.pos_ == "PROPN" or bool(subject.ent_type_))):
        return False
    if start.pos_ == "DET" and any(
            token.pos_ not in {"DET", "ADJ", "NOUN", "PROPN"}
            for token in doc[lo + 1:subject.i]
    ):
        return False
    following = list(doc[subject.i + 1:min(hi, subject.i + 5)])
    modal = next(
        (token for token in following
         if token.pos_ == "AUX" and token.tag_ == "MD"),
        None,
    )
    if modal is None:
        return False
    if os.environ.get("RULE_EXTRACTOR_UMC_GUARDS", "1") == "1":
        # Relatiivpronoomen subjekti ja modaali vahel ('the notice who
        # will be submitted') tõestab nimisõna-järgset relatiivklauslit,
        # mitte uut pealauset -> scrape-piiri pole.
        if any(token.lower_ in {"who", "whom", "whose", "which", "that"}
               for token in doc[subject.i + 1:modal.i]):
            return False
    predicate = next(
        (token for token in following
         if token.pos_ in {"VERB", "AUX"}
         and token.i > modal.i
         and token.dep_ in {"ROOT", "relcl", "ccomp", "xcomp", "conj", "acl"}),
        None,
    )
    if predicate is None:
        return False
    # fixQ4 (endine fixQ3b): wh-sona j2rel, mille klausli predikaat
    # on VASAKU verbi komplement ('show how it will make progress' --
    # make on ccomp of show), on sissetatud kusimus, mitte run-on-piir.
    # Iseseisev wh-klausel (predikaat on ROOT, nt '... in other words,
    # what species should be the focus') voib piir olla oige.
    if (os.environ.get("RULE_EXTRACTOR_FIXQ_WH_GUARD", "1") == "1"
            and doc[lo - 1].lower_ in {"how", "when", "what", "why",
                                       "where", "whether", "if", "as"}
            and predicate.head is not predicate
            and predicate.head.i < lo):
        return False
    if os.environ.get("RULE_EXTRACTOR_UMC_GUARDS", "1") == "1":
        # Null-that komplement: '... conditions indicate they might be
        # vulnerable' - ccomp-predikaat kuulub vahetult vasakul oleva
        # verbi sisse ja asesõna-subjekt viitab tagasi; see pole uus
        # pealause ega scrape-piir.
        if (subject.pos_ == "PRON" and predicate.dep_ == "ccomp"
                and predicate.head.i == lo - 1):
            return False
        # fixR0: relcl-predikaadil on NAHTAV relativisaator
        # ('actions that agencies should take' -- 'that' on verbi dobj)
        # -- ehe relatiivklausel taidetud gapiga, mitte markerita
        # scrape-piir.
        if (predicate.dep_ == "relcl"
                and any(t.lower_ in {"that", "which", "who", "whom",
                                     "whose"}
                        and t.dep_ in {"dobj", "nsubj", "nsubjpass",
                                       "pobj"}
                        for t in predicate.children)):
            return False
    return True


# Tagantjärele TUGEV tingimus tegevuse lõpus -> kärbi (salvestatakse eraldi
# condition-välja). AINULT tugevad tingimus-sõnad: if/unless/whenever/provided
# that... — MITTE before/after/upon/once/when, mis on sageli tegevuse SISU
# ('submit before the deadline', 'inspect once a year') -> ära kaota.
_TRAILING_STRONG_COND_RE = re.compile(
    r"\s*\b(?:if\s+and\s+only\s+if|only\s+if|if|unless|whenever|"
    r"provided\s+that|in\s+the\s+event\s+that|in\s+cases\s+where|"
    r"except\s+when|as\s+long\s+as|so\s+long\s+as|in\s+case)\b.*$",
    re.IGNORECASE | re.DOTALL)


def _cut_trailing_strong_condition(action):
    """Eemalda tegevuse lõpust tagantjärele tugev tingimus ('restore service if
    power fails' -> 'restore service'), et see ei dubleeruks (tingimus on eraldi
    condition-väljas). Vt _TRAILING_STRONG_COND_RE — ainult tugevad sõnad."""
    m = _TRAILING_STRONG_COND_RE.search(action)
    if m and m.start() > 0:
        return action[:m.start()].strip(" ,;:")
    return action


def _cut_duplicated_condition_prefix(action, condition):
    """Remove an exact extracted condition duplicated at action start."""
    if not action or not condition or not condition.get("text"):
        return action
    pattern = re.compile(
        r"^\s*,?\s*" + re.escape(str(condition["text"]).strip())
        + r"\s*,?\s*",
        re.IGNORECASE,
    )
    cleaned = pattern.sub("", action, count=1).strip(" ,;:")
    return cleaned or action


# Kõik tingimus-sidesõnad (tugevad + nõrgad when/before/after/while/once/upon/
# during) — erinevalt _TRAILING_STRONG_COND_RE-st, mis kärbib NEED sõnad alati
# (nõrku EI, sest sageli tegevuse sisu, nt 'submit before the deadline').
# Siin on kärpimise eeltingimus range TEKSTILINE vaste juba tuvastatud
# tingimusega, nii et nõrku sidesõnu on ohutu kaasata.
_TRAILING_ANY_COND_RE = re.compile(
    r"\s*\b(?:if\s+and\s+only\s+if|only\s+if|if|unless|whenever|"
    r"provided\s+that|in\s+the\s+event\s+that|in\s+cases\s+where|"
    r"except\s+when|as\s+long\s+as|so\s+long\s+as|in\s+case|"
    r"because\s+of|because|due\s+to|owing\s+to|as\s+a\s+result\s+of|"
    r"when|before|after|while|once|upon|during)\b"
    r"\s*(.*)$",
    re.IGNORECASE | re.DOTALL)

_CONTRAST_MODAL_TAIL_RE = re.compile(
    r"\s+but\s+(?:(?:the\s+)?[A-Za-z][A-Za-z0-9.'-]*"
    r"(?:\s+[A-Za-z][A-Za-z0-9.'-]*){0,5}\s+)?"
    r"(?:do(?:es)?\s+not\s+need\s+to|need\s+not|"
    r"(?:is|are|was|were)\s+not\s+required\s+to|"
    r"must\s+not|should\s+not)\b.*$",
    re.IGNORECASE | re.DOTALL,
)


def _cut_contrast_modal_tail(action):
    """Keep a later contrastive modal clause out of the current action."""
    match = _CONTRAST_MODAL_TAIL_RE.search(str(action or ""))
    if match and match.start() > 0:
        return action[:match.start()].strip(" ,;:")
    return action


def _norm_cmp(text):
    """Normaliseeri tekstivõrdluseks: whitespace-kokkusurumine + lõpp-kirjavahemärk + väiketäht."""
    return re.sub(r"\s+", " ", str(text).strip()).rstrip(" .,;:").casefold()


def _cut_duplicated_condition_tail(action, cond_text):
    """Kui tegevuse LÕPUS kordub SÕNA-SÕNALT juba eraldi tuvastatud tingimus
    ('...must X when <sama tingimus>', '...before <sama tingimus>') -> kärbi
    dubleeriv saba, ÜKSKÕIK MILLISE sidesõnaga (vt _TRAILING_ANY_COND_RE).
    Erinevalt _cut_trailing_strong_condition'ist nõuab TÄPSET (normaliseeritud)
    teksti-vastet tingimusega -> ei puuduta legitiimset when/before-sisu, mis
    EI kattu tingimusega, ega osalist kattuvust (kus sabas on dubleeritud
    tingimuse kõrval ka päris lisasisu, nt järgnev loend).
    Leid 20.07.2026: 521 unikaalset dubleeritud-tingimuse viga; kaks lünka —
    Method 1 kärpis ainult tugevaid sõnu, Method 3 ei kärpinud üldse."""
    if not cond_text:
        return action
    cond_norm = _norm_cmp(cond_text)
    if not cond_norm:
        return action
    m = _TRAILING_ANY_COND_RE.search(action)
    if not m or m.start() == 0:
        return action
    if _norm_cmp(m.group(1)) != cond_norm:
        return action
    cut = action[:m.start()].strip(" ,;:")
    return cut if len(cut) >= 5 else action


def _governing_finite(tok, max_hops=12):
    """tok-i juhtiv finiitne verb (üles head-ahelat), või None."""
    node = tok
    seen = set()
    hops = 0
    while node.i not in seen and hops < max_hops:
        seen.add(node.i)
        if _is_finite(node):
            return node
        if node.head is node:
            break
        node = node.head
        hops += 1
    return None


def _attaches_left_arg(cur):
    """ÜHINE kaitse (variandid 3+5): cur-i juhtiv finiitne predikaat on VASAKUL ->
    cur kuulub vasakusse klauslisse argumendina ('EPA has Regional offices' ->
    'Regional'->'has' vasakul; 'Agreement to End X' -> 'End'->'Reach' vasakul).
    Run-on'is jääb cur OMA finiitne predikaat paremale ('illness can cause') -> OK."""
    gov = _governing_finite(cur)
    return gov is not None and gov.i < cur.i


def _modifies_left_noun(cur):
    """Variant-3 LISA-kaitse: cur-i finiitne predikaat (paremal) modifitseerib
    NIMISÕNA vasakul -> relatiivlause ('offices that have...') = NP osa, mitte uus
    klausel. EI rakendu variant 5-le (seal on suurtähe-signaal usaldusväärne ja
    NER/PROPN-väravad katavad pärisnimed)."""
    gov = _governing_finite(cur)
    return (gov is not None and gov.head is not gov
            and gov.head.i < cur.i and gov.head.pos_ in ("NOUN", "PROPN", "PRON"))


def _semicolon_list_clause(cur):
    """Kas cur algatab semikoolon-loetelu liikme, millel on OMA modaal?

    spaCy liidab semikoolon-loetelu liikmed konjunktidena eelmise
    liikme kulge; oma MD-modaaliga (should/must/shall) liige on aga
    soltumatu klausel ja run-on-piir enne seda on oige (iter5b).
    """
    pred = cur if cur.pos_ in {"VERB", "AUX"} else cur.head
    if not any(c.dep_ == "aux" and c.tag_ == "MD"
               for c in pred.children):
        return False
    j = cur.left_edge.i - 1
    steps = 0
    while j >= 0 and steps < 3:
        tok = cur.doc[j]
        if tok.dep_ == "cc" or tok.text in {",", "and", "or"}:
            j -= 1
            steps += 1
            continue
        return tok.text == ";"
    return False


def _inside_subordinate_conj(cur, max_hops=12):
    """Kas cur-i juhtiv predikaat on konjunkt KÕRVALLAUSE sees?

    '... only if a program is available, accepts X, and collection or
    hauling services are procured' - kolmas konjunkt kuulub tingimus-
    klauslisse, mitte uude pealausesse; run-on-piir seal oleks vale.
    """
    # iter5b: semikoolon-loetelu liige oma modaaliga on soltumatu
    # klausel, mitte korvallause konjunkt (P013475).
    if (os.environ.get("RULE_EXTRACTOR_SUBORD_CONJ_SEMICOLON", "1")
            == "1" and _semicolon_list_clause(cur)):
        return False
    node = cur.head
    hops = 0
    while node is not node.head and hops < max_hops:
        if node.dep_ == "conj":
            anc = node.head
            while anc.dep_ == "conj" and anc is not anc.head:
                anc = anc.head
            if anc.dep_ in {"advcl", "ccomp", "xcomp", "relcl",
                            "acl", "pcomp"}:
                # iter5b: acl, mille pea on nimisonaline ROOT, on
                # pealkirja-kokkukleepumise artefakt ('National
                # Pollution Prevention Policy The Act establishes:
                # X should be Y; and Z should be W') -- nimekirja-
                # verbid pole tegelikult korvallause sees (P013475).
                if not (os.environ.get(
                            "RULE_EXTRACTOR_SUBORD_CONJ_NOUN_ROOT", "1") == "1"
                        and anc.dep_ == "acl"
                        and anc.head is not anc
                        and anc.head.head is anc.head
                        and anc.head.pos_ in {"NOUN", "PROPN"}):
                    return True
        node = node.head
        hops += 1
    return False


def _segment_boundaries(doc):
    """Absoluutsed char-offsetid, kuhu lisada lause-piir (run-on lahutamiseks).

    Kaks deterministlikku signaali (mõlemad nõuavad: vasak pool = terve klausel
    finiitse verbiga, parem pool = uus subjekt+finiitne verb):
      (5) väiketäht-sõna -> Title-Case-sõna (scrape-cap artefakt), väravatega:
          parem pole NER-nimi / ALL-CAPS akronüüm / PROPN ega vasakut modifitseeriv.
      (3) süntaktiline klausli-kõrvuolek: prev lõpetab NP/PP, cur on uue verbi
          subjekt (cur.head paremal), vahel POLE sidesõna/kirjavahemärki.
    """
    cuts = []
    for sent in doc.sents:
        toks = list(sent)
        if len(toks) < 4:
            continue
        sent_start = toks[0].i
        # These prefix sums preserve the original range predicates while
        # avoiding repeated scans of the same long sentence.  Scraped EPA
        # pages can contain thousands of tokens in one parser sentence.
        finite_prefix = [0]
        subject_prefix = [0]
        clause_prefix = [0]
        for token in toks:
            finite = _is_finite(token)
            subject = token.dep_ in ("nsubj", "nsubjpass")
            clause_predicate = finite or (
                token.pos_ == "VERB" and token.tag_ == "VB"
                and token.dep_ in ("ROOT", "advcl", "parataxis", "conj", "ccomp")
                and not any(c.dep_ in ("nsubj", "nsubjpass")
                            for c in token.children)
            )
            finite_prefix.append(finite_prefix[-1] + int(finite))
            subject_prefix.append(subject_prefix[-1] + int(subject))
            clause_prefix.append(clause_prefix[-1] + int(clause_predicate))

        def _prefix_has(prefix, lo, hi):
            left = max(0, lo - sent_start)
            right = min(len(toks), hi - sent_start)
            return prefix[right] > prefix[left]

        unit_start = toks[0].i             # jooksva ühiku algus (token-indeks)
        sent_end = toks[-1].i + 1
        for k in range(1, len(toks)):
            prev, cur = toks[k - 1], toks[k]
            # Vasak pool = terve klausel (finiitne VÕI imperatiiv); parem = uus klausel.
            if not _prefix_has(clause_prefix, unit_start, cur.i):
                continue
            if (not _prefix_has(subject_prefix, cur.i, sent_end)
                    or not _prefix_has(finite_prefix, cur.i, sent_end)):
                continue
            unmarked_modal_clause = _has_unmarked_modal_clause_start(
                doc, cur.i, sent_end,
            )
            # ÜHINE KAITSE (3+5): cur ei tohi olla vasaku klausli argument
            # ('has Regional offices', 'to End X' -> finiitne predikaat vasakul).
            if _attaches_left_arg(cur) and not unmarked_modal_clause:
                continue
            # Parem 'uus klausel' võib olla tegelikult kõrvallause SEES
            # olev konjunkt ('only if a program is available, accepts X,
            # and collection services are procured') - pole pealause piir.
            if (os.environ.get("RULE_EXTRACTOR_SUBORD_CONJ_GUARD", "1") == "1"
                    and _inside_subordinate_conj(cur)):
                continue
            boundary = False
            if unmarked_modal_clause:
                boundary = True
            # (5) väiketäht -> Title-Case, range väravatega
            if (not boundary and prev.is_alpha and prev.text.islower()
                    and cur.is_alpha and cur.text[:1].isupper()
                    and not cur.text.isupper()        # mitte akronüüm (EPA)
                    and cur.ent_type_ == ""           # mitte NER-nimi (U.S., Microsoft)
                    and cur.pos_ != "PROPN"
                    and cur.head.i >= cur.i           # cur ei sõltu vasakust (NP-kaitse)
                    and prev.head.i != cur.head.i     # prev+cur EI modifitseeri sama NP-d
                    and not _modifies_left_noun(cur)):
                                                       # ('our Regional offices' -> ära poolita)
                boundary = True
            # (3) süntaktiline klausli-kõrvuolek ilma sidesõna/kirjavahemärgita.
            # LISA-kaitse _modifies_left_noun: väldi relatiivlause poolitamist
            # ('offices that have...') — variant 5 seda EI vaja (suurtähe-signaal).
            elif (not boundary and cur.dep_ in ("nsubj", "nsubjpass")
                  and cur.head.i > cur.i               # cur subjekt PAREMAL asuvale verbile
                  and prev.pos_ in ("NOUN", "PROPN", "PRON", "NUM")
                  and prev.dep_ not in ("compound", "amod", "nmod", "flat",
                                        "poss", "nummod")
                  and not _modifies_left_noun(cur)
                  # Only a connector immediately adjacent to the proposed
                  # boundary blocks it. Earlier commas/condition markers are
                  # ordinary content of the complete left clause.
                  and prev.dep_ not in ("cc", "mark", "punct")):
                boundary = True
            if boundary:
                # Nihuta piir uue klausli NP vasakusse serva, et determinant/
                # modifikaator ('the Owner' -> mitte 'the. Owner') ei jääks rippuma.
                cut_tok = cur.left_edge if unit_start < cur.left_edge.i <= cur.i else cur
                # Re-valideeri: vasak pool peab piiri-nihke järel ikka klausel olema.
                if cut_tok.i > cur.i:
                    cut_tok = cur
                elif not _prefix_has(finite_prefix, unit_start, cut_tok.i):
                    # Vasak pool ei ole nihke järel klausel. Naasmine cur-i
                    # juurde poolitaks subjekti NP seest ('Note: Only
                    # Authorized | Officials may submit ...'; '... software,
                    # all | users must register ...') - mõlemad pooled
                    # fragmenteeruksid. Sellisel juhul piiri üldse ei lisata.
                    if (cut_tok.i < cur.i
                            and os.environ.get(
                                "RULE_EXTRACTOR_SKIP_NP_SPLIT", "1") == "1"):
                        continue
                    cut_tok = cur
                cuts.append(cut_tok.idx)
                unit_start = cut_tok.i
    return cuts


def _coordinate_clause_boundaries(doc):
    """Variant 4: lahuta KOORDINEERITUD iseseisvad klauslid ('A and B', kus B-l on
    OMA subjekt) eraldi ühikuteks, et üks reegel ei neelaks teise klausli teksti.
    EI lahuta jagatud subjektiga VP-koordinatsiooni ('must submit X and retain Y')
    ega relatiiv-/kõrvallause koordinatsiooni (head peab olema ROOT)."""
    cuts = []
    for sent in doc.sents:
        for tok in sent:
            if (tok.dep_ == "conj" and tok.pos_ in ("VERB", "AUX")
                    and tok.head.dep_ == "ROOT"           # ainult ülemtasandi klauslid
                    # esimene konjunkt peab ka ise olema SVO-klausel (oma subjekt) —
                    # blokeerib relcl-/imperatiiv-koord vale lahutuse (parse-ambiguus).
                    and any(c.dep_ in ("nsubj", "nsubjpass")
                            for c in tok.head.children)):
                subj = next((c for c in tok.children
                             if c.dep_ in ("nsubj", "nsubjpass")), None)
                if subj is None:                         # jagatud subjekt -> ära lahuta
                    continue
                # ``annually and any other time the estimate increases`` is a
                # temporal modifier of the governing action, not a second
                # top-level assertion. spaCy can attach its finite predicate
                # as a root conjunction; the preceding npadvmod identifies
                # the local temporal frame and must remain in the action.
                if any(
                        child.dep_ == "npadvmod"
                        and child.i < subj.i
                        and child.lemma_.lower() in {
                            "time", "day", "moment", "occasion", "year",
                        }
                        for child in tok.children):
                    continue
                le = subj.left_edge                      # uue klausli NP vasak serv
                # In scraped bullet sequences spaCy can misread ``... sources
                # or GWUDI Establishes ...`` as a coordinated clause whose
                # subject is GWUDI.  The acronym actually completes the left
                # object's ``or`` alternative; start the next fragment at the
                # title-cased verb so the alternative is not discarded.
                if (subj.text.isupper() and subj.i > sent.start
                        and doc[subj.i - 1].lower_ in {"or", "and"}):
                    le = tok
                # Konjunktsiooni EES olev markeriga kõrvallause ('; and if
                # releases occur, they must be reported') kuulub uude
                # harusse - nihuta piir tingimuse algusesse, muidu jääb
                # tingimus orbiks eelmise klausli külge.
                if os.environ.get(
                        "RULE_EXTRACTOR_COORD_FRONTED_COND", "1") == "1":
                    for child in tok.children:
                        if child.dep_ != "advcl" or child.i >= le.i:
                            continue
                        if any(c.dep_ == "mark" for c in child.children):
                            le = child.left_edge
                            break
                if le.i > sent.start:
                    cuts.append(le.idx)
    return cuts


_TRAIL_CONNECTIVE_RE = re.compile(r"[\s,;]*\b(?:and|or|but|nor)\s*$", re.IGNORECASE)


def _dash_clause_boundaries(doc):
    """Kriips ('-'/'--') kahe finiitklausli vahel toimib kraabitud tekstis
    lauselõpuna ('You should not burn X - they are made for Y'). spaCy trf
    kinnitab sellise esimese klausli teise alla (ccomp) ja norm kaob.
    Tagasta kriipsude char-offsetid, kus: molemal pool on finiitverb,
    jargneval klauslil on oma subjekt, kriips on tühikutega ümbritsetud ja
    lauses pole teist kriipsu (sulgeva paari valtimiseks).
    """
    cuts = []
    dash_texts = {"\u2013", "\u2014", "--"}
    for sent in doc.sents:
        toks = list(sent)
        dash_idx = [i for i, t in enumerate(toks)
                    if t.text in dash_texts]
        if len(dash_idx) != 1:
            continue
        i = dash_idx[0]
        t = toks[i]
        # tühikutega ümbritsetud (mitte sidesõna/arvuvahemik)
        if t.idx == 0 or not doc.text[t.idx - 1].isspace():
            continue
        if t.idx + len(t.text) >= len(doc.text) \
                or not doc.text[t.idx + len(t.text)].isspace():
            continue
        before, after = toks[:i], toks[i + 1:]
        if not any(x.pos_ in ("VERB", "AUX") for x in before):
            continue
        if not any(x.dep_ in ("nsubj", "nsubjpass", "expl")
                   for x in after):
            continue
        if not any(x.pos_ in ("VERB", "AUX") for x in after):
            continue
        cuts.append(t.idx)
    return cuts


_LEAD_DASH_RE = re.compile(r"^[\u2013\u2014-]+\s*")


# iter10 fixP-A: eelnev tingimusklausel (komaga l6ppev) ei tohi
# run-on-paranduses p6hiklauslist lahutada, kui j2rg on normatiivne
# (modaal voi paljas imperatiiv). Muidu poolitub
# "If X, PWS operators must report Y" -> tingimus kaob.
_SECTION_LABEL_PREFIX = r"(?:(?:\([A-Za-z0-9]+\)|[A-Za-z]\.)\s*)*"
_PREP_COND_GUARD_RE = re.compile(
    r"^\s*" + _SECTION_LABEL_PREFIX + r"(?:(?:however|for example|for instance|likewise|also|"
    r"additionally|in addition|moreover|therefore|thus|generally|"
    r"typically|sometimes|often|normally|usually)\s*,\s*)*"
    r"(?:if|when|whenever|once|unless|where|provided\s+that|"
    r"in\s+the\s+event(?:\s+that)?|as\s+long\s+as|so\s+long\s+as|"
    r"in\s+case)\b",
    re.IGNORECASE,
)
_IMP_LEAD_SKIP = {"please", "do", "not", "never", "always", "n't"}


def _preposed_cond_guard(seg, tail, doc, tail_abs_idx):
    """Kas l6ikekoht on eelneva tingimusklausli ja p6hiklausli piir?"""
    if os.environ.get("RULE_EXTRACTOR_FIXP_REPAIR_GUARD", "1") != "1":
        return False
    if not _PREP_COND_GUARD_RE.match(seg.lstrip()):
        return False
    if not seg.rstrip().endswith(","):
        # fixP-A2: komata tingimusklausel ("... disciplines you must
        # submit ...") -- l6ige on tingimus/p6hiklausli piir ainult siis,
        # kui klausel ise on modaalita ja saba on modaalne.
        if DEONTIC_RE.search(seg):
            return False
        # fixP-A4: seg l6ppeb komplementisaatoriga ("... inform X that")
        # -- l6ige eraldab sisestatud normi oma lauseks; liitmine
        # kaotaks selle. Ara t8usta.
        if re.search(r"\b(?:that|whether)\b[.\s]*$", seg.rstrip(),
                     re.IGNORECASE):
            return False
        return bool(DEONTIC_RE.search(tail[:200]))
    mod_m = DEONTIC_RE.search(tail[:200])
    if mod_m:
        # fixP-A3: modaal on that/whether-t2ienduse sees -> p6hiklausel
        # ise pole deontiline; liitmine kaotaks sisestatud normi, mille
        # varem andis l6ige eraldi lausena.
        if doc is not None and any(
                token.lower_ in {"that", "whether"} and token.dep_ == "mark"
                for token in doc
                if tail_abs_idx <= token.idx < tail_abs_idx + mod_m.start()):
            return False
        return True
    if doc is None:
        return False
    seen = 0
    for tok in doc:
        if tok.idx < tail_abs_idx:
            continue
        if tok.pos_ == "PUNCT" or tok.lower_ in _IMP_LEAD_SKIP:
            continue
        seen += 1
        if seen > 4:
            return False
        if (tok.tag_ == "VB"
                and tok.dep_ in {"ROOT", "conj", "parataxis"}):
            return True
        return False
    return False


def _repair_runons(text, doc):
    """Lisa tuvastatud piiridele '. ' (run-on + koordinatsioon lahutamine).
    Tagasta parandatud tekst või sama tekst, kui piire ei leitud."""
    cuts = sorted(set(_segment_boundaries(doc))
                  | set(_coordinate_clause_boundaries(doc))
                  | set(_dash_clause_boundaries(doc)))
    if not cuts:
        return text
    parts, prev = [], 0
    for c in cuts:
        raw_seg = text[prev:c].rstrip()
        if _preposed_cond_guard(raw_seg, text[c:], doc, c):
            continue  # fixP-A: tingimusklausel jaab p6hiklausliga kokku
        seg = raw_seg
        seg = _TRAIL_CONNECTIVE_RE.sub("", seg).rstrip()  # kaota rippuv 'and'/'or'
        seg = _LEAD_DASH_RE.sub("", seg)  # kriipsu-piir: viska kriips
        if seg:
            parts.append(seg)
        prev = c
    tail = _LEAD_DASH_RE.sub("", text[prev:].strip())
    if tail:
        parts.append(tail)
    return ". ".join(parts)


def segment_scraped_text(text, doc=None):
    """Segment scraped text and return auditable deterministic diagnostics.

    The returned ``segments`` are parser units after layout normalization and
    run-on repair.  ``boundary_offsets`` are character offsets in
    ``cleaned_text`` where the dependency-based repair inserted a boundary.
    This is an evidence-producing helper for validation; extraction itself
    continues to use the established ``_fast_repair_and_coref`` pipeline.
    """
    raw_text = str(text or "").replace("\\n", "\n")
    layout_normalized = _normalize_scraped_layout(raw_text)
    cleaned = clean_text(text)
    parsed = doc if doc is not None and getattr(doc, "text", "") == cleaned else nlp(cleaned)
    boundary_offsets = sorted(
        set(_segment_boundaries(parsed))
        | set(_coordinate_clause_boundaries(parsed))
    )
    repaired = _repair_runons(cleaned, parsed)
    final_doc = parsed if repaired == cleaned else nlp(repaired)
    segments = [sent.text.strip() for sent in final_doc.sents if sent.text.strip()]
    return {
        "cleaned_text": cleaned,
        "segmented_text": final_doc.text,
        "segments": segments,
        "boundary_offsets": boundary_offsets,
        "boundary_count": len(boundary_offsets),
        "layout_changed": layout_normalized != re.sub(
            r"\s+", " ", raw_text,
        ).strip(),
        "changed": repaired != cleaned,
        "status": "repaired" if repaired != cleaned else "unchanged",
    }


# ============================================================
# KOREFERENTS (teksti-tasemel, konservatiivne, deterministlik)
# ============================================================
# Umbmäärane subjekt-asesõna ('They must meet requirements' -> mis?) asendatakse
# lähima ÜHILDUVA eelneva agentiivse NP-ga. 0-hallutsinatsioon: asenda AINULT kui
# arv + elusus ühtivad ja kandidaat on olemas; muidu jäta asesõna alles.
# ('it/this/one' JÄETUD välja — liiga mitmetähenduslik -> vale antetsedent risk.)
_RESOLVABLE_PRON = {"they": "plural", "them": "plural", "these": "plural",
                    "those": "plural", "he": "person", "she": "person",
                    "him": "person", "her": "person"}

# Laiendus: 'it' (asi) + objekt-asesõnad. (number, tüüp): tüüp any=agentiivne/subj,
# person=isik, thing='it' (EI viita isikule). 'this/one' väljas (deiksis/mitmetähendus).
_RESOLVABLE_PRON2 = {
    "they": ("plural", "any"), "them": ("plural", "any"), "these": ("plural", "any"),
    "those": ("plural", "any"), "their": ("plural", "any"),
    "he": ("singular", "person"), "she": ("singular", "person"),
    "him": ("singular", "person"), "her": ("singular", "person"),
    "it": ("singular", "thing"), "its": ("singular", "thing"),
}
_SUBJ_DEPS = ("nsubj", "nsubjpass")
_OBJ_DEPS = ("dobj", "dative", "pobj", "attr", "oprd")
# Antetsedent peab olema SALIENT (klausli tuum-argument), mitte süvamodifikaator.
_SALIENT_DEPS = _SUBJ_DEPS + _OBJ_DEPS + ("conj", "ROOT")


def _full_np(chunk):
    """Laienda noun_chunk TÄIS-NP-ks: kaasa järelmodifikaatorid (relatiivlause,
    eessõnafraas) tuum-tokeni alampuust ('Facilities' -> 'Facilities that store
    chemicals'; 'owners' -> 'owners of underground storage tanks'). Pikkuse-lae
    (>80 tm) korral tagane baas-NP-le (väldi hiigel-relatiivlauset)."""
    root = chunk.root
    span = chunk.doc[root.left_edge.i: root.right_edge.i + 1]
    txt = span.text.strip(" ,;:")
    return txt if 3 <= len(txt) <= 80 else chunk.text.strip()


_ABSTRACT_NOUN_LEXNAMES = frozenset({
    "noun.communication", "noun.act", "noun.cognition",
    "noun.state", "noun.attribute",
})


@lru_cache(maxsize=4096)
def _noun_is_abstract(lemma):
    """Kas nimisonal on abstraktne (teatmik/nagus/seisund) sense?

    Koreferentsi agentiivsuse override'i varav (iter5): abstraktset
    antetsedenti ('provisions', 'applications') tohib agentiivne
    kandidaat alistada; konkreetset ('sensors', 'plants') mitte.
    """
    # Ainult PRIMAAR-sense (sagedusjarjestuse esimene): peaaegu igal
    # konkreetsel nimisonal on moni abstraktne korvalsense ('facility'
    # noun.cognition), mis muudaks any()-varianti kasutuks.
    synsets = _wn.synsets(lemma, pos="n")
    return bool(synsets) and synsets[0].lexname() in _ABSTRACT_NOUN_LEXNAMES


def _resolve_coref(text, doc):
    """Asenda asesõna lähima ühilduva NP-ga (teksti-tasemel koreferents).
    Subjekt-asesõna (they/he/she) JA objekt/it (report it, dispose of it).
    Konservatiivne: arv+tüüp+salient positsioon kokku; muidu jäta asesõna
    (0-hallutsinatsioon). 'it'/objekt: tihedam aken (400), 'it' EI viita isikule."""
    chunks = list(doc.noun_chunks)
    repls = []                                        # (start, end, replacement)
    for tok in doc:
        if tok.pos_ != "PRON":
            continue
        is_subj = tok.dep_ in _SUBJ_DEPS
        is_obj = tok.dep_ in _OBJ_DEPS
        if not (is_subj or is_obj):
            continue
        spec = _RESOLVABLE_PRON2.get(tok.lemma_.lower()) \
            or _RESOLVABLE_PRON2.get(tok.text.lower())
        if not spec:
            continue
        number, ptype = spec
        # aken: agentiivne subjekt-mitmus laiem (600); it/objekt tihedam (400)
        window = 600 if (is_subj and number == "plural") else 400
        cands = []
        local_relaxed = []  # iter5: arvu-filtrisse jaanud sama-lause agentiivsed
        for ch in chunks:
            if ch.end > tok.i:                        # ainult ENNE asesõna
                break
            root = ch.root
            if root.pos_ == "PRON":
                continue
            if tok.idx - ch.start_char > window:
                continue
            plural = root.tag_ in ("NNS", "NNPS")
            if number == "plural" and not plural:
                if (os.environ.get("RULE_EXTRACTOR_COREF_ANIMACY", "1") == "1"
                        and ch.start_char >= tok.sent.start_char
                        and root.dep_ in _SALIENT_DEPS
                        and (any(e.label_ == "PERSON" for e in ch.ents)
                             or _is_agentive(ch.text, allow_context=False))):
                    # iter5: disjunktiivne koordinatsioon ('a manager or
                    # instructor ... they') jaab arvu-filtrisse
                    local_relaxed.append(ch)
                continue
            if number == "singular" and plural:
                continue
            if (os.environ.get("RULE_EXTRACTOR_COREF_ANIMACY", "1") == "1"
                    and root.right_edge.i >= tok.i):
                # iter5: asesona on kandidaadi alampuus (relcl) --
                # eneseviide, _full_np kordaks asesona oma asenduses
                continue
            if root.dep_ not in _SALIENT_DEPS:        # ainult salient argument
                continue
            # SIDUMINE: objekt-asesõna ei coreferi OMA lause argumendiga
            # ('operator must report it' -> 'it' != 'operator') -> nõua varasemat lauset
            if is_obj and ch.start_char >= tok.sent.start_char:
                continue
            is_person = (any(e.label_ == "PERSON" for e in ch.ents)
                         or _agent_is_animate(ch.text, ch.sent))
            if ptype == "person" and not is_person:
                continue
            if ptype == "thing" and any(e.label_ == "PERSON" for e in ch.ents):
                continue                              # 'it' ei viita isikule
            if ptype == "any" and not (root.dep_ in _SUBJ_DEPS + ("conj",)
                                       or _agent_is_animate(ch.text, ch.sent)):
                continue
            cands.append(ch)
        # EELISTA subjekt-antetsedenti (teema-järjepidevus), siis lähimat
        best = max(cands, key=lambda c: (c.root.dep_ in _SUBJ_DEPS, c.start_char)) \
            if cands else None
        if (best is not None
                and os.environ.get("RULE_EXTRACTOR_COREF_ANIMACY", "1") == "1"):
            # iter5 (fresh3 n=99/n=72): alistatud klausli asesona
            # viitab enamasti OMA lause argumendile, mitte eelneva
            # lause teemale.
            sent_start = tok.sent.start_char
            local_cands = [c for c in cands if c.start_char >= sent_start]
            if not local_cands and local_relaxed:
                local_cands = local_relaxed
            if (tok.head.dep_ != "ROOT" and local_cands
                    and best.start_char < sent_start):
                best = max(local_cands,
                           key=lambda c: (c.root.dep_ in _SUBJ_DEPS,
                                          any(cc.dep_ == "conj"
                                              for cc in c.root.children),
                                          -c.start_char))
            # iter5 (fresh3 n=5/n=72): kui predikaat nouab elusat
            # tegijat, alista mitteagentiivne/abstraktne valik
            # agentiivse kandidaadiga.
            if (is_subj and tok.head.pos_ == "VERB"
                    and any(c.dep_ == "aux" and c.tag_ == "MD"
                            for c in tok.head.children)
                    and _verb_admits_agentive_subject(
                        tok.head.lemma_.lower())):
                best_strict = (
                    any(e.label_ == "PERSON" for e in best.ents)
                    or _is_agentive(best.text, allow_context=False))
                if not best_strict:
                    pool = local_cands or cands
                    strict_anim = [
                        c for c in pool
                        if any(e.label_ == "PERSON" for e in c.ents)
                        or _is_agentive(c.text, allow_context=False)]
                    if local_cands:
                        if strict_anim:
                            best = max(strict_anim,
                                       key=lambda c: c.start_char)
                    elif _noun_is_abstract(best.root.lemma_.lower()):
                        if strict_anim:
                            best = max(strict_anim,
                                       key=lambda c: c.start_char)
                        else:
                            # n=5: abstraktne antetsedent + agentiivne
                            # alternatiiv puudub -> jata asesona
                            # lahendamata (parem umbmaarane 'they' kui
                            # vale omistamine)
                            best = None
        if best is not None and 3 <= len(best.text.strip()) <= 60:
            rep = _full_np(best)                      # täis-NP (relcl/PP kaasa)
            is_proper = (best.root.pos_ == "PROPN"
                         or any(e.label_ in ("ORG", "PERSON", "GPE", "LAW", "NORP")
                                for e in best.ents))
            if tok.text[:1].isupper():                # asesõna lause-alguses -> suurtäht
                rep = rep[:1].upper() + rep[1:]
            elif rep[:1].isupper() and not is_proper:  # keset lauset + mitte pärisnimi
                rep = rep[:1].lower() + rep[1:]        # 'A spill' -> 'a spill'
            repls.append((tok.idx, tok.idx + len(tok.text), rep))
    if not repls:
        return text
    new = text
    for s, e, r in sorted(repls, reverse=True):       # paremalt vasakule (offsetid)
        new = new[:s] + r + new[e:]
    return new


# ============================================================
# LEHE-TASEMEL PARSIMISE OPTIMEERIMINE (run-on-parandus lause-kaupa)
# ============================================================
# Vana ahel (clean_text -> nlp -> _repair_runons -> nlp -> _resolve_coref -> nlp)
# parsib TERVE lehe kuni 3x. _segment_boundaries/_coordinate_clause_boundaries
# on JUBA lause-kaupa (sõltuvuskaared ei ületa lause-piire), nii et cutte
# saab leida odavalt doc0 pealt ja run-on-parandus saab turvaliselt re-
# parsida AINULT tegelikult muudetud lause, mitte kogu lehte; ülejäänud
# lause `Span.as_doc()` taaskasutab juba tehtud parse.
#
# HÜBRIID-VERSIOON (valitud 4 katsetatud variandi seast, leid 16.08.2026):
#   (a) doc0-konteksti taaskasutus muutmata lausetel + INKREMENTAALNE
#       koreferents: 17/30 vastavus, 1,68x kiirem, aga koreferentsi viga
#       levib (üks isoleeritult parsitud lause moonutab järgnevate
#       asesõnade kandidaate).
#   (b) HÜBRIID (see versioon): AINULT cut-mõjutatud lause re-parsitakse
#       isoleeritult, koreferents jääb ÜHEKS sammuks kogu (juba run-on-
#       parandatud) doc'i peal — 25/30 vastavus, 1,32x kiirem. PARIM
#       leitud tulemus.
#   (c) K=3 lauset aken IGA lause jaoks: 21/30, 0,22x (4,5x AEGLASEM) —
#       liiga palju eraldi mudelikutseid.
#   (d) 2000/500 tm aken IGA lause jaoks: 23/30, 0,09x (11x AEGLASEM) —
#       veel hullem, suurem aken + iga lause suurendab kulu mõlemalt poolt.
# (c) ja (d) tõestasid, et IGA lause re-parsimine (olenemata akna
# suurusest) on HALVEM mõlemal teljel kui AINULT tegelikult muudetud
# lausete re-parsimine — seetõttu (b).
#
# NB jääkebakõla (~17%, 5/30) kohta: en_core_web_trf (spacy-curated-
# transformers) töötleb PIKKI dokumente SISEMISELT kattuvate akendena
# (config.cfg: WithStridedSpans, window=144 tokenit ~550 tm, stride=104
# tokenit) alates sisestatud teksti ALGUSEST. See tähendab, et OLD-i
# täisdoc-i re-parse'i tulemus SÕLTUB juba ISE ainult ~550 tm kohalikust
# kontekstist, lihtsalt NIHKEGA, mis muutub iga kord, kui MUJAL tekstis
# midagi parandatakse — bait-bait täpne vastavus OLD-iga on seetõttu
# mitmel üksikjuhul saavutamatu (OLD "õige" vastus on ISE juhuslik selle
# nihke tõttu), sõltumata meie enda akna-strateegiast.
def _join_split_fronted_condition(doc):
    """Reparse a conditional split before its comma and modal consequent."""
    sentences = list(doc.sents)
    protected = []
    for left, right in zip(sentences, sentences[1:]):
        if (_PREP_COND_GUARD_RE.match(left.text)
                and not left.text.rstrip().endswith((".", "!", "?"))
                and right.text.lstrip().startswith(",")
                and DEONTIC_RE.search(right.text)):
            protected.append((left.start_char, right.end_char))
    if not protected:
        return doc
    repaired = nlp.make_doc(doc.text)
    for name, component in nlp.pipeline:
        if name == "parser":
            for token in repaired:
                if any(start < token.idx < end for start, end in protected):
                    token.is_sent_start = False
        repaired = component(repaired)
    return repaired


def _fast_repair_and_coref(doc0):
    """Nagu _repair_runons + _resolve_coref, aga run-on-parandus re-parsib
    ainult MUUDETUD laused (mitte kogu lehte); koreferents jääb üheks
    täisdoc-i sammuks (kontekstitundlik, vt ülal). Tagastab lõpliku Doc-i
    (samaväärne vana clean_text->nlp->repair->nlp->coref->nlp ahela
    väljundiga, ~83% teksti-taseme vastavusega, vt jääkebakõla ülal)."""
    doc0 = _join_split_fronted_condition(doc0)
    all_cuts = sorted(set(_segment_boundaries(doc0))
                      | set(_coordinate_clause_boundaries(doc0))
                      | set(_dash_clause_boundaries(doc0)))

    # --- FAAS 1: run-on parandus, lause kaupa ---
    stage1_docs = []
    for sent in doc0.sents:
        cuts_in_sent = [c for c in all_cuts if sent.start_char <= c < sent.end_char]
        if not cuts_in_sent:
            stage1_docs.append(sent.as_doc())
            continue
        local_cuts = [c - sent.start_char for c in cuts_in_sent]
        sent_text = sent.text
        # Doc.from_docs(ensure_whitespace=False) usaldab IGA doc-i enda
        # lõpp-tokeni whitespace_-atribuuti -> algse lause TRAILING tühik
        # peab säilima, muidu jääb see naabersõna vahelt (või vastupidi
        # lisandub vale tühik, kui ensure_whitespace=True eeldaks tühikut).
        # NB (leid 16.08.2026): Span.text (sent.text) EI SISALDA lõpp-tokeni
        # trailing tühikut, ISEGI kui token.whitespace_ pole tühi (spaCy
        # Span.text-i enda konventsioon) — seepärast loe tegelik tühik
        # otse viimase tokeni whitespace_-ist, mitte sent_text.rstrip()-ist.
        trailing_ws = sent[-1].whitespace_
        parts, prev = [], 0
        for c in local_cuts:
            raw_seg = sent_text[prev:c].rstrip()
            if _preposed_cond_guard(
                    raw_seg, sent_text[c:], doc0, sent.start_char + c):
                continue  # fixP-A: tingimusklausel jaab p6hiklausliga kokku
            seg = raw_seg
            seg = _TRAIL_CONNECTIVE_RE.sub("", seg).rstrip()
            seg = _LEAD_DASH_RE.sub("", seg)  # kriipsu-piir
            if seg:
                parts.append(seg)
            prev = c
        tail = _LEAD_DASH_RE.sub("", sent_text[prev:].strip())
        if tail:
            parts.append(tail)
        new_text = ". ".join(parts) + trailing_ws
        stage1_docs.append(nlp(new_text) if new_text.strip() else sent.as_doc())

    if not stage1_docs:
        return doc0
    stage1_final = (stage1_docs[0] if len(stage1_docs) == 1
                    else Doc.from_docs(stage1_docs, ensure_whitespace=False))

    # --- FAAS 2: koreferents, KOGU (juba run-on-parandatud) doc'i peal korraga ---
    resolved_text = _resolve_coref(stage1_final.text, stage1_final)
    if resolved_text == stage1_final.text:
        return stage1_final
    return nlp(resolved_text)


# ============================================================
# CORE EXTRACTION
# ============================================================

def _relcl_antecedent_agent(modal_token, doc_sent):
    """Relcl/acl-sisese modaali agent: antetsendendi nimisõnafraas.

    Rakendub ainult siis, kui klausli pea on normi-teksti nimisõna
    (_NORM_DOC_NOUNS) — siis lubab embedded-värav (iter7 klass 4b) modaali
    läbi ja põhja-eelneva-teksti agent haaraks relcl'i enda +
    koordinatsiooni-sõsed sisse. Tagasta fraas ILMA relcl/acl/conj-alampuudeta.
    """
    if modal_token is None:
        return None
    node = modal_token
    seen = set()
    while node is not None and node.i not in seen:
        seen.add(node.i)
        head = node.head
        if head is node:
            break
        if (node.dep_ in ("relcl", "acl")
                and head.pos_ in ("NOUN", "PROPN")
                and head.lemma_.lower() in _NORM_DOC_NOUNS):
            # Override KEHTIB ainult subjektita relcl-i korral
            # ('which must be performed', subjekt = sidesõna) — siis on
            # normi kandja antetsendent. Omale subjektiga klausli
            # ('that the generator must keep') agent on klausli subjekt
            # ja extract_agent'i tulemus jääb kehtima.
            clause_root = node
            own_subj = next(
                (c for c in clause_root.children
                 if c.dep_ in ("nsubj", "nsubjpass")
                 and c.lemma_.lower() not in {"that", "which", "who",
                                              "whom", "whose"}), None)
            if own_subj is not None:
                return None
            # Antetsendendi fraas: kärbi KÕIK sügavuti olevad
            # relcl/acl/conj-alampuud ja cc-sidetokenid; tekst
            # ehitatakse tokenitest (char-span jätaks keskmise relcl'i
            # sisse ja tühistatud sulud v?lja).
            drop = set()
            for t in head.subtree:
                if t is head:
                    continue
                if t.dep_ in ("relcl", "acl", "conj"):
                    drop.update(u.i for u in t.subtree)
                elif t.dep_ == "cc":
                    drop.add(t.i)
            toks = [t for t in head.subtree if t.i not in drop]
            if not toks:
                return None
            span = "".join(t.text_with_ws for t in toks).strip(" ,;:")
            return _sanitize_agent(span)
        node = head
    return None


def _inherit_prev_subject(prev_sents, doc_sent, modal_token):
    """Subjektita fragment ('must meet X ...') -- p2ri l2hima EELNEVA
    lause pohiklausli subjekt, otsides kuni 3 lause tagant (l2hemast
    kaugemasse). Subjektita fragmendid ja veebi-jaluselaused ('Last
    updated on ...') kukuvad loomulikult l2bi valvurite (neil pole
    nsubj/pass-i) ja otsing j2tkub kaugema lause juures.
    (iter9 j22k-klass agent_puudub, ~13% j22gist.)
    Valvurid:
      - modaali pea-verbil pole enda subjekti;
      - enne modaali pole lause sees uhtegi VERB/AUX tokenit (puhas
        fragment, mitte klausel, kus subjekt lihtsalt m6ista-eelduslik);
      - kandidaat-lause on korrektne lause, root VERB/AUX + nsubj/pass;
      - subjekt labib _sanitize_agent (it/this/that j2etakse v2lja).
    Valvur: RULE_EXTRACTOR_SUBJ_INHERIT=0 lylitab v2lja.
    `prev_sents` on eelnevad laused J2RJESTATUNA (viimane = l2him);
    aksepteeritakse ka ??ksikut span-i (tagasi?hilduvus)."""
    if (prev_sents is None or modal_token is None
            or os.environ.get("RULE_EXTRACTOR_SUBJ_INHERIT", "1") != "1"):
        return ""
    if not isinstance(prev_sents, (list, tuple)):
        prev_sents = [prev_sents]
    head = _modal_head_verb(doc_sent, modal_token.idx)
    if head is None:
        return ""
    if any(c.dep_ in ("nsubj", "nsubjpass") for c in head.children):
        return ""
    for tok in doc_sent:
        if tok.i >= modal_token.i:
            break
        if tok.pos_ in ("VERB", "AUX"):
            return ""
    for _dist, prev_sent in enumerate(reversed(prev_sents[-3:]), 1):
        if prev_sent is None:
            continue
        # Kaugemalt kui 1 lause tagant p2rib AINULT kooloniga l6ppev
        # loetelu-intro ('Landfills must meet the following
        # requirements:' + alamelemendid) -- vabas proosas triivib
        # 2-3-lause tagant haare valede subjektideni (iter9 fixO1b
        # kvaliteediproov: ~pool valest agendist).
        if (_dist > 1
                and not prev_sent.text.rstrip().endswith(":")):
            break
        if not _looks_like_sentence(prev_sent):
            continue
        # Pealkiri/menyy-fragment ei l6pe lausem2rgiga -- sellisest
        # ei p2rita (muidu tulemuseks 'Use should use this Toolkit').
        if not re.search(r'[.!?:]["\')\]]*\s*$', prev_sent.text):
            continue
        root = prev_sent.root
        if root is None or root.pos_ not in ("VERB", "AUX"):
            continue
        subj = next((c for c in root.children
                     if c.dep_ in ("nsubj", "nsubjpass")), None)
        if subj is None:
            continue
        # P2ritud agendi pea peab olema nimis6na/eranimi/ases6na --
        # muu (adjektiiv, verb-j22nuk) annab m6tetu agendi.
        if subj.pos_ not in ("NOUN", "PROPN", "PRON"):
            continue
        agent = _sanitize_agent(_np_of_subject(subj, prev_sent))
        if agent:
            return agent
    return ""


_RELCL_NORM_MODALS = frozenset({
    "must", "shall", "should", "is required to", "are required to",
    "has to", "have to", "needs to", "need to"})


def _object_gap_relcl_rule(doc_sent, modal_token, modal_text,
                           modal_type, sent_text):
    """Zero-/that-relatiivne objektiga-deontiline norm (iter9 fixO3).

    Muster: relcl-predikaadil on OMA nsubj (mitte relativisaator) ja
    antetsendent-nimisona on tegevuse OBJEKT:
      "... guide actions states, tribes and EPA must take ..."
      -> agent "states, tribes and EPA", action "take actions ...".
    Ainult kohustus-perekonna modaalid (episteemiline may/can v2lja).
    Passiivne relcl ("data that must be submitted") ja subjekti-ga
    relcl ("methods that must be considered") j22vad vahele -- need
    on modifikaatorid, mida kasitlevad olemasolevad v2ravad.
    Valvur: RULE_EXTRACTOR_RELCL_NORM=0."""
    if (os.environ.get("RULE_EXTRACTOR_RELCL_NORM", "1") != "1"
            or modal_token is None
            or modal_text.lower() not in _RELCL_NORM_MODALS):
        return None
    head = _modal_head_verb(doc_sent, modal_token.idx)
    if head is None or head.dep_ != "relcl" or head.pos_ != "VERB":
        return None
    if head.head is head or head.head.pos_ not in ("NOUN", "PROPN"):
        return None
    if any(c.dep_ == "auxpass" for c in head.children):
        return None
    subj = next((c for c in head.children if c.dep_ == "nsubj"), None)
    if (subj is None or subj.pos_ not in ("NOUN", "PROPN", "PRON")
            or subj.lower_ in {"that", "which", "who", "whom", "what"}):
        return None
    # Kui relcl-verbil on OMA objekt/obliik-t2iend, on antetsendent
    # obliik-gap ("designate X within the time frame", "take place") --
    # sisestus verbi j2rgi annaks soiku-lause (iter9 fixO3c leid).
    # Relativisaator "that/which" parsitakse sageli dobj-na -- see ON
    # antetsendendi gap, mitte verbi oma objekt (fixO3d).
    # fixR3: kui relativisaator taidab objekti-gapi, on prep-laps
    # ehtne modifikaator ('self-tests which trainees must pass WITH A
    # GRADE'), mitte obliik-gap -> prep lubatud ainult siis, kui gap
    # on relativisaatori poolt taidetud.
    _gap_filled = any(c.dep_ in ("dobj", "nsubj")
                      and c.lower_ in {"that", "which", "who", "whom"}
                      for c in head.children)
    if any(c.dep_ in ("dobj", "dative")
           and c.lower_ not in {"that", "which"}
           for c in head.children):
        return None
    if (not _gap_filled
            and any(c.dep_ == "prep" for c in head.children)):
        return None
    ante = head.head
    drop = {t.i for t in head.subtree}
    ante_toks = [t for t in ante.subtree if t.i not in drop]
    if not ante_toks:
        return None
    # Anti-spliss (fixR5): sama varav ka xcomp-rajal.
    if any(t.dep_ == "relcl" or (t.dep_ == "aux" and t.tag_ == "MD")
           for t in ante_toks):
        return None
    ante_text = _span_text(sorted(ante_toks, key=lambda x: x.i))
    subj_drop = {t.i for t in subj.subtree}
    # Eemalda ainult pea-verbi ENDA aux-tokenid (modaal) -- alam-
    # klauslite auxid ("to improve") peavad sa2ilima.
    head_aux = {c.i for c in head.children
                if c.dep_ in ("aux", "auxpass")}
    rest = [t for t in sorted(head.subtree, key=lambda x: x.i)
            if t.i > head.i and t.i not in subj_drop
            and t.i not in head_aux and t.dep_ != "punct"]
    rest_text = _span_text(rest) if rest else ""
    action = head.text
    if ante_text:
        action = "%s %s" % (action, ante_text)
    if rest_text:
        action = "%s %s" % (action, rest_text)
    agent = _sanitize_agent(_np_of_subject(subj, doc_sent))
    if not agent or len(action) < 8:
        return None
    # Anti-tautoloogia (fixO3f): action EI tohi sisaldada agenti ega
    # modaal-sona -- muidu on relcl-tekst dubleerunud ("follow the
    # regulations you must follow").
    if re.search(r"\b" + re.escape(agent.lower()) + r"\b",
                 action.lower()):
        return None
    if (" " not in modal_text
            and re.search(r"\b" + re.escape(modal_text.lower()) + r"\b",
                          action.lower())):
        return None
    if is_noise(sent_text, modal_text, action, agent):
        return None
    return build_rule(agent, action,
                      extract_condition(sent_text, doc_sent),
                      modal_type, modal_text, sent_text,
                      doc_sent=doc_sent)


def _passive_relcl_rule(doc_sent, modal_token, modal_text,
                        modal_type, sent_text):
    """fixR1: passiivne relcl, antetsendent on tegevuse PATSIENT
    ('procedures that must be met', 'the number that should be
    entered'). Agent = antetsendendi NP, tegevus = passiivne VP
    (verbatim-tokenid, modaal valjas, auxpass sees).
    M22rus-v2rav: antetsendent on loetelu-verbi (include/consist/
    comprise) subjekt -> relcl defineerib klassi, mitte normi
    ('Measures that should be considered ... include: ...').
    Valvur: RULE_EXTRACTOR_FIXR_PASSIVE_RELCL=0."""
    if (os.environ.get("RULE_EXTRACTOR_FIXR_PASSIVE_RELCL", "1") != "1"
            or modal_token is None
            or modal_text.lower() not in {"must", "shall", "should"}):
        return None
    head = _modal_head_verb(doc_sent, modal_token.idx)
    if (head is None or head.dep_ != "relcl" or head.pos_ != "VERB"
            or head.tag_ != "VBN"):
        return None
    if not any(c.dep_ == "auxpass" for c in head.children):
        return None
    if head.head is head or head.head.pos_ not in ("NOUN", "PROPN"):
        return None
    if any(c.dep_ == "neg" for c in head.children):
        return None
    subj = next((c for c in head.children if c.dep_ == "nsubjpass"),
                None)
    if subj is not None and subj.lower_ not in {"that", "which", "who",
                                                "whom"}:
        return None
    if any(c.dep_ == "nsubj" for c in head.children):
        return None
    ante = head.head
    # fixR5: normi-dokumendi nimisona antetsendendi kasitleb olemasolev
    # 4b/M1-tee (koordinatsiooni-loetelu korral paremini; P006238) --
    # fixR1 on AINULT mitte-norm-dok antetsendentidele.
    if (ante.pos_ == "NOUN"
            and ante.lemma_.lower() in _NORM_DOC_NOUNS):
        return None
    if (ante.dep_ in ("nsubj", "nsubjpass") and ante.head is not ante
            and ante.head.pos_ == "VERB"
            and ante.head.lemma_.lower() in {"include", "consist",
                                             "comprise"}):
        return None
    drop = {t.i for t in head.subtree}
    ante_toks = [t for t in ante.subtree if t.i not in drop]
    if not ante_toks:
        return None
    # Anti-spliss: antetsendendi j22k ei tohi sisaldada teist relcl-i
    # ega modaali (koordineeritud loetelu oma normidega).
    if any(t.dep_ == "relcl" or (t.dep_ == "aux" and t.tag_ == "MD")
           for t in ante_toks):
        return None
    # fixR6a: peale relcl-i voib j22gis olla ainult kirjavahem2rki --
    # j22rgnenud sisutokeni sidumine on ebaselge ('key principles
    # that ... , including details ...').
    _relcl_end = max(t.i for t in head.subtree)
    if any(t.i > _relcl_end and t.dep_ != "punct" for t in ante_toks):
        return None
    # fixR6e: m22rus-varav -- relcl on mittefiniitse loetelu-verbi
    # (include/consist/comprise) gerundium-ahelas ('calls to action
    # include ... storing food that should be consumed soon').
    _node, _seen, _via_nf = ante, set(), False
    while _node is not _node.head and _node.i not in _seen:
        _seen.add(_node.i)
        _node = _node.head
        if _node.pos_ in ("VERB", "AUX"):
            if not _is_finite(_node):
                _via_nf = True
            elif (_node.lemma_.lower() in {"include", "consist",
                                          "comprise"} and _via_nf):
                return None
            else:
                break
    # fixR6f: agent valitud-tokenite renderdusega -- _span_text
    # haaraks mitte-kontiguousse l6iku kustutatud relcl-i sisse.
    ante_toks = [t for t in ante_toks if t.dep_ != "punct"]
    agent = _sanitize_agent(_selected_span_text(ante_toks))
    head_aux = {c.i for c in head.children if c.dep_ == "aux"}
    rel_ids = {subj.i} if subj is not None else set()
    rest = [t for t in sorted(head.subtree, key=lambda x: x.i)
            if t.i not in head_aux and t.i not in rel_ids
            and t.dep_ != "punct"]
    if not rest or not any(t.pos_ in ("VERB", "AUX") for t in rest):
        return None
    # fixR4: tegevus ei tohi l6ppeda siduv/funktsioon-s6naga --
    # koolon-loetelu j2tk on alampuust v2ljas ('devoted to each
    # topic using: 745.225(d)').
    if rest[-1].pos_ in {"ADP", "PART", "SCONJ", "CCONJ", "DET"}:
        return None
    # fixR4b: VP-le j2rgneb vahetult koolon -> loetelu-j2tk pooldab
    # tegevust; poolikat fragmenti ei renderdata.
    _doc = rest[-1].doc
    if (rest[-1].i + 1 < len(_doc)
            and _doc[rest[-1].i + 1].text == ":"):
        return None
    # fixM9a: paljas VBG-l6pp ilma komplemendita on scrape-torakas
    # ("...devoted to each topic using:") -- gerundium ootab t2iendit.
    if (rest[-1].tag_ == "VBG"
            and not any(c.dep_ in ("dobj", "prep", "pobj", "xcomp",
                                   "ccomp", "advcl", "attr", "acomp",
                                   "dative")
                        for c in rest[-1].children)):
        return None
    action = _span_text(rest).strip(" ,;:.")
    if not agent or len(action) < 5:
        return None
    # fixM9b: tasakaalustamata jutum2rk tegevuses = scrape-torakas
    # ("- 68 FR 33139 \"Information which ...").
    if action.count(chr(34)) % 2 == 1:
        return None
    # fixR6c: anti-duplikatsioon -- tegevus ei tohi olla agendi
    # substring ega modaal tegevuse substring.
    if (action.lower() in agent.lower()
            or modal_text.lower() in action.lower()):
        return None
    # fixR6d: agent ei tohi olla tasakaalustamata jutum2rkidega ega
    # alata i.e./e.g. loendimarkeriga.
    if agent.count(chr(34)) % 2 == 1:
        return None
    if re.match(r"^(?:i\.?\s*e|e\.?\s*g)\b", agent, re.IGNORECASE):
        return None
    # Struktuurne t6end (relativisaator + passiiv) lubab madalamat
    # pikkusl2ve -- analoogia tingimus-meetoditega.
    if is_noise(sent_text, modal_text, action, agent, min_action_len=6):
        return None
    rule = build_rule(agent, action,
                      extract_condition(sent_text, doc_sent),
                      modal_type, modal_text, sent_text,
                      doc_sent=doc_sent)
    if rule is not None:
        rule["relcl_extended"] = True
    return rule


def _required_xcomp_relcl_rule(doc_sent, modal_token, modal_text,
                               modal_type, sent_text):
    """fixR2: 'measures that all applicators are required to follow' --
    relcl-i pea on passiivne 'require', tegelik tegevus on xcomp-verb
    ja antetsendent on selle OBJEKT (gap). Agent = kohustuse kandja
    (nsubjpass). Valvur: RULE_EXTRACTOR_FIXR_XCOMP_RELCL=0."""
    if (os.environ.get("RULE_EXTRACTOR_FIXR_XCOMP_RELCL", "1") != "1"
            or modal_token is None
            or modal_text.lower() not in _RELCL_NORM_MODALS):
        return None
    head = _modal_head_verb(doc_sent, modal_token.idx)
    if (head is None or head.dep_ != "relcl" or head.pos_ != "VERB"
            or head.lemma_.lower() != "require"):
        return None
    if not any(c.dep_ == "auxpass" for c in head.children):
        return None
    if head.head is head or head.head.pos_ not in ("NOUN", "PROPN"):
        return None
    if any(c.dep_ == "neg" for c in head.children):
        return None
    subj = next((c for c in head.children if c.dep_ == "nsubjpass"),
                None)
    if (subj is None
            or subj.lower_ in {"that", "which", "who", "whom"}
            or subj.pos_ not in ("NOUN", "PROPN", "PRON")):
        return None
    xcomps = [c for c in head.children
              if c.dep_ == "xcomp" and c.pos_ == "VERB"]
    if len(xcomps) != 1:
        return None
    verb = xcomps[0]
    if any(c.dep_ == "neg" for c in verb.children):
        return None
    if any(c.dep_ == "aux" and c.tag_ == "MD" for c in verb.children):
        return None
    # xcomp-verbil ei tohi olla OMA objekti/obliiki -- siis oleks
    # antetsendent obliik-gap (analoogia fixO3c-ga).
    if any(c.dep_ in ("dobj", "prep", "dative")
           and c.lower_ not in {"that", "which"}
           for c in verb.children):
        return None
    ante = head.head
    drop = {t.i for t in head.subtree}
    ante_toks = [t for t in ante.subtree if t.i not in drop]
    if not ante_toks:
        return None
    ante_text = _span_text(sorted(ante_toks, key=lambda x: x.i))
    verb_aux = {c.i for c in verb.children if c.dep_ == "aux"}
    rest = [t for t in sorted(verb.subtree, key=lambda x: x.i)
            if t.i > verb.i and t.i not in verb_aux
            and t.dep_ != "punct"]
    # fixR4: sama l6pp-varav ka xcomp-tegevusele.
    if rest and rest[-1].pos_ in {"ADP", "PART", "SCONJ", "CCONJ",
                                  "DET"}:
        return None
    if rest:
        _doc = rest[-1].doc
        if (rest[-1].i + 1 < len(_doc)
                and _doc[rest[-1].i + 1].text == ":"):
            return None
    # fixM9a: sama paljas-VBG-l6pu v2rav ka xcomp-rajal.
    if (rest and rest[-1].tag_ == "VBG"
            and not any(c.dep_ in ("dobj", "prep", "pobj", "xcomp",
                                   "ccomp", "advcl", "attr", "acomp",
                                   "dative")
                        for c in rest[-1].children)):
        return None
    rest_text = _span_text(rest) if rest else ""
    action = verb.text
    if ante_text:
        action = "%s %s" % (action, ante_text)
    if rest_text:
        action = "%s %s" % (action, rest_text)
    agent = _sanitize_agent(_np_of_subject(subj, doc_sent))
    if not agent or len(action) < 8:
        return None
    # fixM9b: tasakaalustamata jutum2rk tegevuses = scrape-torakas.
    if action.count(chr(34)) % 2 == 1:
        return None
    # fixR6c: sama anti-duplikatsioon ka xcomp-rajal.
    if (action.lower() in agent.lower()
            or modal_text.lower() in action.lower()):
        return None
    if not _agent_is_animate(agent, doc_sent):
        return None
    if re.search(r"\b" + re.escape(agent.lower()) + r"\b",
                 action.lower()):
        return None
    if is_noise(sent_text, modal_text, action, agent):
        return None
    rule = build_rule(agent, action,
                      extract_condition(sent_text, doc_sent),
                      modal_type, modal_text, sent_text,
                      doc_sent=doc_sent)
    if rule is not None:
        rule["relcl_extended"] = True
    return rule


def _vp_conjunct_actions(doc_sent, abs_modal_start, abs_modal_end, action):
    """fixQ1: koordineeritud VP-loetelu uhe modaali all -> iga konjunkt
    eraldi tegevus ('must inspect A, maintain B, and report C').

    Tagasta list tegevuse-tekstidest (>=2) voi None. K0IK varavad peavad
    olema taidetud, muidu None (tervikreegel jaab ainsaks):
      - konjunktide ahel on modaali pea-verbi conj-lapsed (2..5)
      - koordinaator peab olema 'and' voi komma; 'or'/'nor' on ALTERNATIIV
        ('be labeled or marked') ja tukeldamine pooraks tahenduse
      - uhelgi konjunktil pole oma subjekti (nsubj/nsubjpass/expl) --
        see oleks soltumatu klausel (Q2), mitte VP-koordinatsioon
      - uhelgi pole oma MD-modaali ega neg-margi (tahendus erineks)
      - uhelgi pole markeriga advcl-lasta (tingimuse scope ebaselge)
      - modaal ise pole eitatud (_modal_is_negated)
      - fused-tegevus sisaldab koordinatsiooni-pindmarki (','/' and '/' or ')
    Valvur: RULE_EXTRACTOR_FIXQ_VP_SPLIT=0.
    """
    if os.environ.get("RULE_EXTRACTOR_FIXQ_VP_SPLIT", "1") != "1":
        return None
    if not re.search(r",|and|or", str(action or "")):
        return None
    if _modal_is_negated(doc_sent, abs_modal_start):
        return None
    head = _modal_head_verb(doc_sent, abs_modal_start)
    if head is None or head.pos_ not in {"VERB", "AUX"}:
        return None
    if head.idx < abs_modal_start:
        return None
    # 'are required to analyze ...' / 'have to keep ...': modaali pea on
    # koppel-verb, konjunktide ahel on xcomp-komplemendi all.
    while not any(c.dep_ == "conj" and c.pos_ in {"VERB", "AUX"}
                  for c in head.children):
        xcomps = [c for c in head.children
                  if c.dep_ == "xcomp" and c.pos_ in {"VERB", "AUX"}]
        if (len(xcomps) == 1
                and head.lemma_.lower() in {"require", "need", "have", "be"}):
            head = xcomps[0]
        else:
            break
    chain = [head]
    seen = {head.i}
    frontier = [head]
    while frontier:
        nxt = []
        for v in frontier:
            for c in v.children:
                if (c.dep_ == "conj" and c.pos_ in {"VERB", "AUX"}
                        and c.i not in seen):
                    seen.add(c.i)
                    chain.append(c)
                    nxt.append(c)
        frontier = nxt
    if not (2 <= len(chain) <= 5):
        return None
    for v in chain:
        # Subjekti- ja modaali-varav kehtib ainult KONJUNKTIDELE:
        # ahela pea-verb kannab lause subjekti ja modaali.
        if v is not head:
            if any(c.dep_ in {"nsubj", "nsubjpass", "expl"}
                   for c in v.children):
                return None
            if any(c.dep_ == "aux" and c.tag_ == "MD"
                   for c in v.children):
                return None
        if any(c.dep_ == "neg" for c in v.children):
            return None
        # Modaali-EELNE markeriga advcl on koond-tingimus (uhine
        # koikidele konjunktidele) ja lubatud; modaali-JARGNE oma
        # tingimus muudaks scope'i -> tyhista.
        if any(c.dep_ == "advcl" and c.idx >= abs_modal_start
               and any(g.dep_ == "mark" for g in c.children)
               for c in v.children):
            return None
        cc_words = [c.lower_ for c in v.children if c.dep_ == "cc"]
        if v.head is not v:
            cc_words += [c.lower_ for c in v.head.children if c.dep_ == "cc"]
        if any(w in {"or", "nor"} for w in cc_words):
            return None
    chain = sorted(chain, key=lambda t: t.i)
    _COMPLEMENT_DEPS = {"dobj", "pobj", "attr", "acomp", "oprd",
                        "dative", "xcomp", "ccomp", "advcl", "prep",
                        "agent"}
    head_auxpass = sorted(
        (t for t in head.children
         if t.dep_ == "auxpass" and t.idx >= abs_modal_start),
        key=lambda t: t.i)
    parts = []
    for v in chain:
        v_ids = {t.i for t in v.subtree}
        skip = set()
        for w in chain:
            if w is v or w.i not in v_ids:
                continue
            skip |= {t.i for t in w.subtree}
        toks = sorted(
            (t for t in v.subtree
             if t.i not in skip
             and t.dep_ not in {"cc", "punct"}
             and not (t.dep_ == "aux" and t.tag_ == "MD")
             and not (t.dep_ == "aux" and t.lower_ == "to")
             # fixQ3a: auxpass ('be'/'been') kuulub passiivi morfo-
             # loogikasse ja JAAB teksti ('must be recognized').
             and t.idx >= abs_modal_start),
            key=lambda t: t.i)
        if not toks or not any(t.pos_ in {"VERB", "AUX"} for t in toks):
            return None
        # fixQ5: passiivse konjunkt-verbi auxpass voib olla pea-verbi
        # kuljes ('must be placed ... and expressed ...') -- lisa pea
        # 'be' konjunkti teksti (sama sona, ekstraktiivne).
        # fixQ7: kontrolli konjunkti ENDA lapsi, mitte kogu alampuud --
        # sisemine passiiv ('render it likely to be read') ei tohi
        # paringut blokeerida (P014362 'must expressed' ->
        # 'must be expressed').
        # fixQ7c: paritud 'be' JAANAKSE toks-ist valja ja renderdatakse
        # eraldi jarjestikuna spanina, sest taisspan (_span_text)
        # taastab filtreeritud tokenid ('to', 'and') loigu seest --
        # _selected_span_text kaotaks need (fixQ7b viga).
        inherited_auxpass = []
        if (v is not head and v.tag_ == "VBN" and head_auxpass
                and not any(c.dep_ == "auxpass" for c in v.children)):
            inherited_auxpass = head_auxpass
        # fixQ5: aktiivne verb ILMA argumendita JA ilma passiivita on
        # jagatud ellips ('compile, publish, and submit an inventory'
        # -- objekt kuulub vilmasele) -> tukeldus tervikuna tyhistatakse.
        _gate_toks = toks + inherited_auxpass
        if (not any(t.dep_ in _COMPLEMENT_DEPS for t in _gate_toks)
                and not any(t.dep_ == "auxpass" for t in _gate_toks)):
            return None
        text = _span_text(toks).strip(" ,;:.")
        if inherited_auxpass and toks:
            _inh = _span_text(inherited_auxpass).strip(" ,;:.")
            if inherited_auxpass[-1].i < toks[0].i:
                text = (_inh + " " + text).strip(" ,;:.")
            else:
                text = (text + " " + _inh).strip(" ,;:.")
        if len(text) < 5:
            return None
        parts.append(text)
    if len(parts) < 2 or len(set(p.lower() for p in parts)) != len(parts):
        return None
    return parts


def _existential_there_be(modal_token, doc_sent, sent_text):
    """iter17 fix1: eksistentsiaalne 'There shall/must be X (VBN ...)' --
    eksplikatiiv 'there' pole subjekt, aga lause on tervikuna normatiivne
    ja renderdatav VERBATIM (build_rule _HAS_SUBJ_MODAL_RE kaudu).
    Tagastab action-teksti alates 'there'-tokenist lause lopuni
    (kapitaliseeritud, lopupunktita) voi None.
    """
    if modal_token is None or doc_sent is None or len(doc_sent) == 0:
        return None
    if "?" in sent_text:
        return None
    head = modal_token.head
    if head is modal_token or head.lemma_.lower() != "be":
        return None
    if head.pos_ not in {"AUX", "VERB"}:
        return None
    expl = None
    np_ok = False
    for ch in head.children:
        if ch.dep_ == "expl" and ch.lower_ == "there":
            expl = ch
        elif (ch.dep_ in {"attr", "oprd", "dobj", "acomp"}
                and ch.pos_ in {"NOUN", "PROPN", "PRON"}):
            np_ok = True
    if expl is None or not np_ok:
        return None
    sent_base = doc_sent[0].idx
    start = expl.idx - sent_base
    if start < 0 or start >= len(sent_text):
        return None
    action = sent_text[start:].strip().rstrip(".").strip()
    if not action:
        return None
    return action[0].upper() + action[1:]


def extract_deontic_from_sentence(sent_text, doc_sent, prev_sent=None):
    """
    Extract deontic rules from a single sentence.
    Returns list of rule dicts.
    """
    rules = []

    # Find all deontic modals in sentence
    matches = list(DEONTIC_RE.finditer(sent_text))
    if not matches:
        return rules

    # SÜNTAKTILINE VÄRAV: pealkiri/menüü/nimisõna-hunnik pole lause -> jäta vahele.
    if not _looks_like_sentence(doc_sent):
        return rules

    if (DESCRIPTIVE_MAY_ACTION_RE.search(sent_text)
            or CONSTITUTIVE_CRITERION_MUST_RE.search(sent_text)):
        return rules

    # Meta-tekstuaalne lause ('this fact sheet provides...', 'is intended to...')
    # kirjeldab RESSURSSI, mitte normi -> varem ainult Method 3-s, laiendatud
    # ka Method 1-le (enamik dokumendi-/veebilehe-kirjelduse müra on deontic_modal).
    if (PURPOSE_RE.search(sent_text) or _is_meta_textual(sent_text)
            or NEED_TO_KNOW_TITLE_RE.search(sent_text)
            or FIRST_PERSON_LIMITED_NEED_RE.search(sent_text)
            or EVALUATIVE_MAY_FIND_RE.search(sent_text)
            or EXPECTED_AUTOMATIC_OUTCOME_RE.search(sent_text)
            or MAY_OUTCOME_FRAME_RE.search(sent_text)
            or REPORTED_NORM_RE.search(sent_text)):
        return rules
    if REPORTATIVE_SHOULD_RE.search(sent_text):
        return rules

    # sent_text (stripitud) esimese märgi absoluutne offset doc-is — modal_start
    # teisendamiseks token.idx-iga ühilduvaks (vt abs_modal_start allpool).
    sent_base = doc_sent[0].idx if len(doc_sent) else doc_sent.start_char

    for match in matches:
        modal_text = match.group(1).lower()
        modal_type = None
        for pattern, mtype in DEONTIC_MODALS.items():
            if modal_text == pattern.lower():
                modal_type = mtype
                break
        if not modal_type:
            modal_type = "unknown"

        modal_start = match.start()
        modal_end = match.end()
        # In ``may have to`` / ``may need to`` the outer ``may`` marks
        # contingency; it is not a separate permission.  The following
        # requirement phrase is matched independently and supplies the rule.
        if (modal_text == "may" and re.match(
                r"\s+(?:also\s+)?(?:have\s+to|need\s+to|be\s+required\s+to)\b",
                sent_text[modal_end:], re.IGNORECASE)):
            continue
        # 'may need to'/'may have to': valine 'may' margib
        # KONTINGENTSUST. Uleval jaetakse 'may'-match vahele, aga siis
        # ei tohi 'need to' paljastuda kohustusena (fresh3 n=209/247:
        # 'you may need to clean up' -> 'You need to clean up') -- seo
        # pinna-modaal, mis renderdub verbatim (vt _SURFACE_MODALS).
        if (os.environ.get("RULE_EXTRACTOR_MAY_NEED_SURFACE", "1") == "1"
                and modal_text in ("need to", "needs to",
                                   "have to", "has to")
                and re.search(r"(?:^|[^A-Za-z])may\s+(?:also\s+)?$",
                              sent_text[:modal_start], re.IGNORECASE)):
            modal_text = "may " + modal_text
        # ABSOLUUTNE char-positsioon doc-is: regex jookseb sent_text-il (0-baas),
        # aga token.idx on doc-absoluutne. Reas-mitte-esimestel lausetel (start_char>0)
        # peab teisendama, muidu _find_modal_token/_agent_via_modal ei leia tokenit
        # (agent -> tühi 'the entity', eitus/episteem. värav ei rakendu).
        abs_modal_start = sent_base + modal_start

        # A modal inside the IF/WHEN adverbial clause belongs to the
        # condition, not to the rule's consequent.  Without this guard,
        # ``If you must use a product, then ...`` is projected once as
        # ``IF you must use a product THEN you must use a product``.
        modal_token = _find_modal_token(doc_sent, abs_modal_start)
        # ``need to`` is a modal only when *need* is verbal. Nominal frames
        # such as ``recognized/met the need to act`` report a need but do not
        # impose the embedded action as a duty.
        if ("need" in modal_text
                and modal_token is not None
                and modal_token.pos_ not in {"VERB", "AUX"}):
            continue
        if modal_token is not None and _modal_is_inside_condition(
                modal_token, doc_sent):
            continue

        # ``The rule states that EPA must ...`` on raporteeritud klausli
        # sisemine modaal ei ole selle lähteklausli enda normatiivne jõud.
        # Jäta see vahele; võimaliku viidatud normi peab leidma selle algallika
        # või eraldi kontekstitöötluse kaudu.
        if _modal_is_reported_clause(modal_token):
            continue

        # A deontic-looking phrase embedded below a hypothetical auxiliary is
        # not an activated norm: ``would not need to`` and ``could be
        # required to`` describe a possible consequence.  The matched phrase
        # starts at ``need``/``required``, so the outer auxiliary must be
        # checked from the dependency chain rather than from the regex span.
        if _modal_has_hypothetical_aux(modal_token):
            continue
        if _need_has_descriptive_future(
                modal_text, modal_token, doc_sent):
            continue
        if _must_perfect_is_non_deontic(
                modal_text, modal_token, doc_sent, sent_text):
            continue

        # Introductory modal + colon-separated list needs a dedicated list
        # projection. The dependency subtree otherwise ends at the first
        # introductory verb and produces an incomplete ACTION span.
        colon_actions = _colon_list_actions(sent_text, modal_end)
        colon_np_truncate = False
        if _modal_is_colon_list(sent_text, modal_end) and not colon_actions:
            # iter9 fixL: NP-loetelu ('...to help clean up, including:
            # a bag; a towel') pole tegevusloetelu -- tegevust karbitakse
            # koolonist (allpool), kogu lauset ei jateta vahele.
            colon_np_truncate = True

        # 'shall mean' ja 'shall be defined/deemed as' on konstitutiivsed,
        # mitte preskriptiivsed normid. Need töötleb eraldi konstitutiivne meetod.
        if _is_constitutive_modal(doc_sent, abs_modal_start, sent_text):
            continue
        # iter9 fixM3: 'Such term shall not include X; Y; ...' on
        # definitsiooni-piirang (konstitutiivne), mitte keeld. Agent on
        # '(such) term' + predikaat 'include' -> M1 ei tohi renderdada.
        if re.match(r"\s*(?:such|the|this|a|an)\s+term\b",
                    sent_text[:modal_start], re.IGNORECASE) and re.match(
                r"\s*(?:not\s+)?(?:includ|mean|cover|encompass)",
                sent_text[modal_end:], re.IGNORECASE):
            continue

        # iter9 fixO3e: relcl objekti-ga deontiline norm -- katse ENNE
        # embedded-vaarava, sest norm-nimis6na antetsendent (4b-erind,
        # nt "requirements that Tribes must fulfill") ei joua kunagi
        # embedded-harusse ja kaotaks objekti-rollise antetsendendi.
        relcl_rule = _object_gap_relcl_rule(
            doc_sent, modal_token, modal_text, modal_type, sent_text)
        if relcl_rule is not None:
            rules.append(relcl_rule)
            continue
        # fixR1/fixR2: passiivne patsient-relcl ja
        # 'required to VERB' objekti-ga relcl (kitsad v2ravad
        # funktsioonide sees, lipuga relcl_extended).
        relcl_rule = _passive_relcl_rule(
            doc_sent, modal_token, modal_text, modal_type, sent_text)
        if relcl_rule is not None:
            rules.append(relcl_rule)
            continue
        relcl_rule = _required_xcomp_relcl_rule(
            doc_sent, modal_token, modal_text, modal_type, sent_text)
        if relcl_rule is not None:
            rules.append(relcl_rule)
            continue

        # A modal governed by a relative, adverbial or complement clause is
        # embedded content, not the normative force of the current sentence.
        # Apply this gate to all modal families (not only may/can): otherwise
        # ``Generators that are not required ... must ...`` can emit the
        # inner ``required`` clause and lose the actual requirement.
        if modal_token is not None and _modal_is_embedded(
                doc_sent, abs_modal_start):
            continue

        # Pööratud tingimus ('should X occur' = 'if X occurs') pole norm -> vahele.
        if _modal_is_inverted(doc_sent, abs_modal_start):
            continue

        # Fraasimodaal ('have to'/'need to') nõuab VAHETULT baasverbi: 'have to
        # submit' OK, aga 'questions applicants may have TO the following contact'
        # (have=omamine, to=eessõna) on valepositiiv -> vahele.
        if (modal_text.endswith(" to")
                and not _next_token_is_base_verb(doc_sent, sent_base + modal_end)):
            continue

        # Extract agent (subject before modal)
        before_modal = sent_text[:modal_start].strip()
        after_modal = sent_text[modal_end:].strip()

        # Eitus modaali ees -> kohustus muutub VABASTUSEKS (mitte 'must'!).
        # 'does not have to be completed' = ei ole kohustatud, MITTE kohustatud.
        if modal_type == "obligation" and _modal_is_negated(doc_sent, abs_modal_start):
            modal_type = "exemption"

        # iter17 fix1: eksistentsiaalne 'There shall/must/should be X ...' --
        # subjektilaadsust pole (eksplikatiiv), normaaltee l6peks
        # 'if not agent: continue'. Renderda lause VERBATIM. 'may' on
        # episteemiline ('there may be X' = voimalus) ja ei kuulu siia.
        _tb_action = (
            _existential_there_be(modal_token, doc_sent, sent_text)
            if (os.environ.get("RULE_EXTRACTOR_THERE_BE", "1") == "1"
                and modal_text in ("shall", "must", "should",
                                   "shall not", "must not", "should not"))
            else None)
        if _tb_action is not None:
            _tb_cond = extract_condition(sent_text, doc_sent)
            _tb_rule = build_rule("", _tb_action, _tb_cond, modal_type,
                                  modal_text, sent_text, doc_sent=doc_sent)
            if _tb_rule:
                _tb_rule["there_be"] = True
                rules.append(_tb_rule)
            continue

        agent = extract_agent(before_modal, doc_sent, abs_modal_start)
        # iter7 klass 4b: relcl/acl-sisene modaal normi-nimisõna all —
        # agent on antetsendendi puhas fraas, mitte kogu eelnev span.
        relcl_agent = _relcl_antecedent_agent(modal_token, doc_sent)
        if relcl_agent:
            agent = relcl_agent
        action = _action_from_modal_subtree(
            doc_sent, abs_modal_start, sent_base + modal_end
        ) or extract_action(after_modal)
        if colon_np_truncate and action:
            if ":" in action:
                action = action[:action.index(":")]
            action = re.sub(r"[\s,]+(?:including|such as|as follows)$",
                            "", action, flags=re.IGNORECASE).strip(" ,;.")
            # iter9 fixM1: koolon jargnes intro-verbile vahetult
            # ('must include (at a minimum):' / 'evaluate whether:') --
            # karbitud tegevus on rippuv intro-fraas, mitte tegevus.
            if re.search(
                    r"\b(?:include|contain|cover|comprise|consist|"
                    r"evaluate|assess|determine|whether|following)"
                    r"(?:\s*\([^()]*\))?\s*$",
                    action, re.IGNORECASE):
                continue
        # M1 represents clauses with an expressed modal.  If such a clause has
        # no recoverable subject, it is a scrape fragment (``must submit ...``),
        # not an imperative: genuine imperatives are handled by M5.  Rendering
        # an invented ``the entity`` would violate the extractive contract.
        agent_inherited = False
        if not agent:
            # iter9 fixO1: subjektita fragment -- p2ri eelmise lause
            # pohiklausli subjekt (t2iskorpusel on kontekst olemas).
            agent = _inherit_prev_subject(prev_sent, doc_sent,
                                          modal_token)
            agent_inherited = bool(agent)
        if not agent:
            continue
        if ("required to" in modal_text.lower()
                and _required_to_has_nonagent_controller(
                    modal_token, agent, doc_sent)):
            # M3 preserves this as a prerequisite proposition instead of
            # inventing an action performed by the required object.
            continue
        if _active_action_lacks_actor(modal_token, doc_sent):
            continue
        condition = extract_condition(sent_text, doc_sent)
        if condition is None:
            condition = _condition_from_modal_subtree(doc_sent, abs_modal_start)
        # A reduced tail such as ``ready to take over driving if needed``
        # modifies only the nearest action conjunct.  Promoting it to a global
        # IF antecedent would incorrectly condition every preceding duty.
        if (condition is not None
                and str(condition.get("keyword", "")).lower() == "if"
                and re.fullmatch(
                    r"(?:it\s+is\s+)?(?:needed|necessary|appropriate|applicable)",
                    str(condition.get("text", "")).strip(),
                    re.IGNORECASE,
                )
                and re.search(
                    r"\bif\s+(?:it\s+is\s+)?"
                    r"(?:needed|necessary|appropriate|applicable)\s*[.!?]?\s*$",
                    sent_text,
                    re.IGNORECASE,
                )):
            condition = None
        action = _cut_duplicated_condition_prefix(action, condition)
        # Kui tingimus on tagantjärele ('...action if X'), kärbi see tegevusest
        # (säilib eraldi condition-väljas) — väldib dubleerimist Method 1 ja
        # Method 4 vahel ning puhastab tegevuse.
        if condition is not None:
            action = _cut_duplicated_condition_tail(
                action, condition.get("text", "")
            )
            if (not condition.get("scope")
                    and not _PREP_COND_RESCUE_RE.match(sent_text)):
                action = _cut_trailing_strong_condition(action)
        action = _cut_contrast_modal_tail(action)
        # Restrictive relative/participial modifiers are retained in AGENT by
        # _np_of_subject. They identify the addressed noun phrase and are not
        # duplicated as an artificial IF condition.

        if not action:
            continue

        # ``A program/report is responsible for ...`` is usually a descriptive
        # statement about a resource, not a direct rule for the resource.
        if _is_descriptive_responsibility(doc_sent, abs_modal_start, modal_text):
            continue
        if _responsibility_complement_is_nominal(
                doc_sent, sent_base + modal_end, modal_text):
            continue

        # Komplement peab olema VERBAALNE tegevus ('must submit' / 'must be tested')
        # mitte nimisõnafraas ('is responsible for several states' -> 'must <noun>').
        if not _after_modal_has_verb(doc_sent, sent_base + modal_end):
            continue

        # Filter noise
        if is_noise(
                sent_text, modal_text, action, agent,
                min_action_len=(6 if condition is not None
                                or modal_type == "prohibition"
                                else MIN_ACTION_LENGTH)):
            continue

        # Permission/prohibition (may/can/may not): kaks väravat —
        #  (1) pea-verb EI tohi märkida seisundit/võimalikkust (süntaks + WordNet:
        #      'may have accumulated' / 'may contain' / 'may be X' -> episteemiline);
        #  (2) subjekt peab olema AGENTIIVNE (WordNet + NER): 'operator may discharge'
        #      (luba) vs 'levels may rise' (episteemiline -> müra).
        # 'may not' kuulub siia (mitte ainult 'may'/'can'): episteemiline 'may not
        # be acceptable/accurate' (= 'ehk pole X') on SAMA konstruktsioon kui
        # episteemiline 'may' -> ilma väravata renderdub valesti keeluna 'must not
        # be acceptable' (leid 03.07.2026, 303 unikaalset viga).
        if modal_text.lower() in ("may", "can", "may not"):
            if _modal_is_embedded(doc_sent, abs_modal_start):
                continue
            may_head = _modal_head_verb(doc_sent, abs_modal_start)
            if _is_epistemic_modal(may_head):
                continue
            # (h) Eitatud 'may not' + WordNet cognition/perception
            #     pea-verb on episteemiline ('responders may not know...'
            #     = 'ei pruugi teada'), MITTE keeld -- renderdus 'must not
            #     know' pooraks tahenduse (fresh3 n=117/136/239).
            #     Positiivne 'may consider' (diskretsioon) ja mitte-
            #     kognitiivne 'may not discharge' jaavad alles.
            if (os.environ.get("RULE_EXTRACTOR_EPISTEMIC_MAY_NOT", "1")
                    == "1"
                    and modal_text.lower() == "may not"
                    and may_head is not None
                    and _verb_is_cognition_or_perception(
                        may_head.lemma_.lower())):
                continue
            if _subject_head_lemma(doc_sent, abs_modal_start) in _NON_AGENTIVE_MAY_HEADS:
                continue
            if not _agent_is_animate(agent, doc_sent):
                continue
            # (g) Kontekstiklassi agent + verb, mis üheski mittestatiivses
            #     senses elusat subjekti ei luba ('this line may slope upward')
            #     -> episteemiline. Vt _context_agent_lacks_verb_support.
            if _context_agent_lacks_verb_support(agent, may_head, doc_sent):
                continue

        # Eksplitsiitne alternatiiv eraldatakse enne semikoolon-loendi jagamist,
        # et 'must A; otherwise B' ei muutuks kaheks tavaliseks THEN-tegevuseks.
        then_action, else_action = (_split_else(action) if condition is not None
                                    else (action, None))
        action = then_action or action

        # Semikoolon-koordineeritud kohustused -> mitu eraldi reeglit (jagavad
        # subjekti+modaali): 'must submit X; retain Y; notify Z' -> 3 reeglit.
        # Mitme THEN-tegevuse korral seotakse ühine ELSE ainult esimese reegliga,
        # et formaalsesse väljundisse ei tekiks sama alternatiivharu duplikaate.
        _rules_before_modal = len(rules)
        action_clauses = colon_actions or _split_action_clauses(action)
        for action_index, sub_action in enumerate(action_clauses):
            sub_modal_text = modal_text
            sub_modal_type = modal_type
            # iter9 fixM2: loetelu-element 'Do not mix X' obligation-
            # modaaliga ('must: ...; Do not mix ...') on KEELD --
            # muidu renderdub tahenduse inversioon 'must do not mix'.
            if (modal_type == "obligation" and re.match(
                    r"\s*(?:do\s+not|don't|never)\s+",
                    str(sub_action or ""), re.IGNORECASE)):
                sub_action = re.sub(
                    r"^\s*(?:do\s+not|don't|never)\s+", "",
                    str(sub_action), flags=re.IGNORECASE)
                sub_modal_text = "must not"
                sub_modal_type = "prohibition"
            rule = build_rule(agent, sub_action, condition, sub_modal_type,
                              sub_modal_text, sent_text, doc_sent=doc_sent,
                              else_action=else_action if action_index == 0 else None)
            if rule:
                if len(action_clauses) > 1:
                    # fixQ1b: semikoolon-/koolon-tukeldus jagab sama
                    # koordinatsiooni-teabe lipu VP-tukkidega.
                    rule["coordination_split"] = True
                if agent_inherited:
                    # iter9 fixO1e: p2ritud agent on konteksti-oletus --
                    # riski-hindaja EI tohi seda T0-klassi paigutada.
                    rule["agent_inherited"] = True
                rules.append(rule)

        # fixQ1: koordineeritud VP-loetelu uhe modaali all -- tervik-
        # reegel JAAB alles (verbatim-korrektne), tukeldused lisanduvad
        # lipuga coordination_split=True. K6ik-voi-mitte-midagi: kui uks
        # konjunkt ei l2bi build_rule valideerimist, tukeldust ei tehta.
        if (len(action_clauses) == 1
                and len(rules) > _rules_before_modal):
            _vp_parts = _vp_conjunct_actions(
                doc_sent, abs_modal_start, sent_base + modal_end, action)
            if _vp_parts:
                _vp_rules = []
                for _vp_action in _vp_parts:
                    _vp_rule = build_rule(
                        agent, _vp_action, condition, modal_type,
                        modal_text, sent_text, doc_sent=doc_sent)
                    if _vp_rule is None:
                        _vp_rules = None
                        break
                    _vp_rules.append(_vp_rule)
                if _vp_rules:
                    for _vp_rule in _vp_rules:
                        _vp_rule["coordination_split"] = True
                        if agent_inherited:
                            _vp_rule["agent_inherited"] = True
                        rules.append(_vp_rule)

    return rules


def _find_modal_token(doc_sent, modal_pos):
    """Leia modaalile lähim token char-positsiooni järgi."""
    best = None
    for t in doc_sent:
        if t.idx <= modal_pos < t.idx + len(t.text):
            return t
        if t.idx <= modal_pos and (best is None or t.idx > best.idx):
            best = t
    return best


def _modal_is_inside_condition(modal_token, doc_sent):
    """Return whether a modal is dominated by an explicit condition clause."""
    node = modal_token
    for _ in range(12):
        if node.dep_ == "advcl":
            if any(
                child.dep_ == "mark"
                    and child.lemma_.lower() in {
                        "if", "when", "whenever", "once", "unless",
                        "provided", "where", "before", "after", "until",
                    }
                    for child in node.children
            ):
                return True
        if node.head is node:
            break
        node = node.head
    return False


def _modal_head_verb(doc_sent, modal_pos):
    """Modaali (aux 'may'/'can') pea-verb = tegevus, mida modaal modifitseerib."""
    tok = _find_modal_token(doc_sent, modal_pos)
    if tok is None:
        return None
    return tok.head if tok.head is not tok else tok


# Otse-adressatiivsed raamiverbid ('Remember that, by law, X must Y'):
# subjektita (kaiskuva) maatriksverbi ccomp on ASSERTEERITUD norm,
# mitte raporteeritud sisuklausel (vrdl REPORTED_NORM_RE, kus
# maatriksil on raporteerija-subjekt).
_ADDRESSIVE_FRAME_LEMMAS = {"remember", "note", "keep", "aware"}

# Soovitus-raami verbid (FrameNet Advice, suletud grammatiline klass):
# nende ccomp-sisu on soovitus-norm, mitte jutustus (iter9 fixH).
_RECOMMEND_FRAME_LEMMAS = {
    "recommend", "suggest", "advise", "urge", "encourage",
}


def _is_addressive_frame(head):
    """Adressatiivne raam: juhulik subjektita imperatiiv
    ('Note that ...' / 'Remember that ...') VOI ekstrapositsioon
    ('It is important to note that ...' -- xcomp be-kopula all,
    subjektiks 'it'). Sisu on lugejale edastatav norm (iter9 fixI).
    """
    if head is None or head.pos_ not in ("VERB", "AUX"):
        return False
    if head.lemma_.lower() not in _ADDRESSIVE_FRAME_LEMMAS:
        return False
    if any(c.dep_ in ("nsubj", "nsubjpass") for c in head.children):
        return False
    if head.dep_ == "ROOT":
        return True
    if (head.dep_ in ("xcomp", "ccomp", "advcl")
            and head.head is not head
            and head.head.lemma_.lower() == "be"
            and any(c.dep_ in ("nsubj", "expl")
                    and c.lemma_.lower() == "it"
                    for c in head.head.children)):
        return True
    return False


def _modal_is_embedded(doc_sent, modal_pos):
    """Kas modaal kuulub alistatud klauslisse, mitte põhiklausli predikaati?

    Näiteks ``issues that may affect exposure`` sisaldab sõna *may*, kuid
    see ei anna kellelegi tegevusluba. Põhiklausli konstruktsioonid, sh
    ``If X, the operator may Y``, jäävad lubatuks; tingimuslause sees oleva
    modaali filtreerib eraldi tingimusvärav.
    """
    tok = _find_modal_token(doc_sent, modal_pos)
    if tok is None:
        return False
    embedded_deps = {"relcl", "ccomp", "advcl", "acl", "xcomp"}
    # Lexical multi-token modals such as ``need to`` are themselves clause
    # predicates. Starting only from their heads misses ``risk that schools
    # will need to close``, where *need* is an ACL below the asserted event.
    if tok.dep_ in embedded_deps:
        return True
    node = tok.head if tok.head is not tok else tok
    seen = set()
    while node is not None and node.i not in seen:
        seen.add(node.i)
        if node.dep_ in embedded_deps:
            # iter5b: 'Remember that, by law, permitting agencies must
            # consider...' -- ccomp subjektita adressatiiv-verbi all
            # on asserteeritud norm, mitte embedded sisu (P020404).
            if (node.dep_ == "ccomp"
                    and os.environ.get(
                        "RULE_EXTRACTOR_ADDRESSIVE_FRAME", "1") == "1"
                    and node.head is not node
                    and _is_addressive_frame(node.head)):
                return False
            # iter7 klass 4a: ccomp normi-teksti subjektiga raportoiva
            # verbi all ('requirements state that ... must ...') --
            # normi sisu, mitte tsitaat. J?tka ronimist.
            if (node.dep_ == "ccomp"
                    and node.head is not node
                    and node.head.pos_ in ("VERB", "AUX")
                    and _head_has_norm_doc_subject(node.head)):
                node = node.head
                continue
            # iter9 fixJ: soovitus-raami ccomp ('EPA recommends that
            # residents should see ...') on soovitus-norm -- M1 kasitleb
            # modaali otse (agent = ccomp subjekt).
            if (node.dep_ == "ccomp"
                    and node.head is not node
                    and node.head.pos_ == "VERB"
                    and node.head.lemma_.lower() in _RECOMMEND_FRAME_LEMMAS
                    and any(c.dep_ == "nsubj"
                            for c in node.head.children)
                    and not any(c.dep_ == "neg"
                                for c in node.head.children)):
                return False
            # iter7 klass 4b: normi-teksti nimisõna klausli-täiend
            # ('a requirement that the generator must keep ...') --
            # acl/relcl/ccomp/xcomp, mille pea on normi-nimisõna, ON norm.
            if (node.dep_ in {"acl", "relcl", "ccomp", "xcomp"}
                    and node.head is not node
                    and node.head.pos_ == "NOUN"
                    and node.head.lemma_.lower() in _NORM_DOC_NOUNS):
                node = node.head
                continue
            return True
        if (node.dep_ == "pcomp"
                and any(child.dep_ == "mark"
                        and child.lemma_.lower() in {"whether", "if"}
                        for child in node.children)):
            return True
        if node.head is node:
            break
        node = node.head
    return False


# Teadmis-/kontrolliverbid (FrameNet Scrutiny + Becoming_aware, suletud
# grammatiline klass): nende if-komplement on KÜSIMUS ('check if ...'),
# mitte aktiveerimistingimus. if=whether lugemine on leksikaalselt
# määratud — universaalne, mitte domeenipõhine.
_INQUIRY_VERBS = frozenset({
    "check", "determine", "verify", "ascertain", "confirm", "see",
    "decide", "know", "ask", "wonder", "establish", "find", "tell",
    "learn", "assess", "evaluate",
})


def _projected_subtree_tokens(root, *, min_i=None, min_char=None, excluded=None,
                              condition_marks=None):
    """Project a complete predicate subtree while preserving its arguments.

    Conditions are excluded only when they are explicit adverbial branches.
    Internal punctuation, coordination and relative clauses remain part of
    the projected span; sentence-final punctuation is discarded.
    """
    excluded = set(excluded or ())
    condition_marks = set(condition_marks or ())
    for child in root.subtree:
        # Remove only a condition attached directly to the modal predicate.
        # A condition below a coordinated action (``enter N/A if needed``)
        # belongs to that action and must remain in the projected span.
        if (child is root or child.dep_ not in {"advcl", "ccomp"}
                or child.head.i != root.i):
            continue
        if any(c.lemma_.lower() in condition_marks
               and c.dep_ in {"mark", "advmod"}
               for c in child.children):
            # iter7 klass 3: 'should check if ...' — if-klausel on
            # teadmis-verbi KÜSIMUS-komplement ja KUULUB tegevusse.
            interrogative_if = (
                root.lemma_.lower() in _INQUIRY_VERBS
                and any(c.lemma_.lower() == "if"
                        and c.dep_ in {"mark", "advmod"}
                        for c in child.children))
            if interrogative_if:
                continue
            # iter7 fix I: 'as if'-v?rdlus jääb samuti tegevusse.
            as_if = any(
                c.lemma_.lower() in {"if", "though"}
                and c.dep_ in {"mark", "advmod"}
                and c.i > 0
                and c.doc[c.i - 1].lemma_.lower() == "as"
                for c in child.children)
            if as_if:
                continue
            excluded.update(t.i for t in child.subtree)
    tokens = []
    for token in sorted(root.subtree, key=lambda t: t.i):
        if (token.i in excluded
                or (min_i is not None and token.i < min_i)
                or (min_char is not None and token.idx < min_char)):
            continue
        if token.pos_ == "PUNCT" and token.text in {".", "?", "!"}:
            continue
        tokens.append(token)
    return tokens


def _projected_clause_tokens(root, *, excluded=None, min_i=None, max_i=None):
    """Project the action clause rooted at ``root`` without a prefix fragment.

    A dependency subtree can contain a pre-verbal PP that is merely an
    introductory context (``For pesticide poisoning, call 911``).  The old
    character-slice projection included that PP and any fused page heading in
    the action.  Keep only the root and its descendants; retain pre-verbal
    auxiliaries and negation so ``do not call`` remains complete.
    """
    excluded = set(excluded or ())
    tokens = []
    for token in sorted(root.subtree, key=lambda item: item.i):
        if token.i in excluded:
            continue
        if min_i is not None and token.i < min_i:
            continue
        if max_i is not None and token.i >= max_i:
            continue
        if token.i < root.i and token.dep_ not in {"aux", "auxpass", "neg"}:
            continue
        if token.pos_ == "PUNCT" and token.text in {".", "?", "!"}:
            continue
        tokens.append(token)
    return tokens


def _modal_subject_token(doc_sent, modal_pos):
    """Modaali pea-verbi subjekt-token (nsubj/nsubjpass), ankurdatud head-ahelat
    pidi (sama loogika mis _agent_via_modal, aga tagastab tokeni)."""
    tok = _find_modal_token(doc_sent, modal_pos)
    seen = set()
    while tok is not None and tok.i not in seen:
        seen.add(tok.i)
        subj = [c for c in tok.children if c.dep_ in ("nsubj", "nsubjpass")]
        if subj:
            # Scraped headings can be concatenated directly before the real
            # clause. If both phrases attach as subjects, choose the clause-
            # local phrase nearest the predicate.
            return max(subj, key=lambda item: item.i)
        if tok.head is not None and tok.head is not tok:
            tok = tok.head
        else:
            break
    return None


def _relcl_condition(subj_tok):
    """Restriktiivne relatiivlause subjektil ('complaints THAT address X') ->
    tingimus-dict. Asenda juhtiv relatiivpronoomen antetsedendiga. EI võta
    MITTE-restriktiivset (komaga eraldatud: 'EPA, which oversees…') — see on
    parentees, mitte piirang."""
    if subj_tok is None:
        return None
    relcl = [c for c in subj_tok.children if c.dep_ == "relcl"]
    if not relcl:
        return None
    rc = relcl[0]
    toks = sorted(rc.subtree, key=lambda t: t.i)
    if not toks:
        return None
    # Mitte-restriktiivne (koma vahetult relatiivlause ees) -> parentees, jäta vahele
    first = toks[0]
    if first.i > 0 and first.doc[first.i - 1].text == ",":
        return None
    text = " ".join(t.text for t in toks)
    text = re.sub(r"^(?:that|which|who|whom)\b", subj_tok.text, text,
                  flags=re.IGNORECASE).strip(" ,;:.")
    if len(text) < 5:
        return None
    return {"keyword": "relcl", "text": text, "negated": False}


def _subject_pp_condition(subj_tok):
    """Restriktiivne eessõnafraas subjektil ('owners OF underground storage tanks')
    -> tingimus. PP piiritleb, MILLISED subjektid (sama loogika mis relcl). Säilita
    oluline piirang, mis _np_of_subject tuum-chunk muidu ära viskaks."""
    if subj_tok is None:
        return None
    preps = [c for c in subj_tok.children if c.dep_ == "prep"]
    if not preps:
        return None
    toks = sorted(preps[0].subtree, key=lambda t: t.i)
    pp_text = " ".join(t.text for t in toks).strip(" ,;:.")
    if len(pp_text) < 3:
        return None
    text = f"{subj_tok.text} {pp_text}".strip(" ,;:.")
    return {"keyword": "subject_pp", "text": text, "negated": False}


def _subject_restriction_condition(subj_tok):
    """Return a restrictive relative clause as a condition.

    A prepositional phrase attached to the subject (for example ``a permit
    for hazardous waste``) narrows the agent noun phrase; it is not by itself
    an activating circumstance.  Such PPs are retained in the agent by
    ``_np_of_subject`` instead of being rendered as ``IF <subject> <PP>``.
    """
    return _relcl_condition(subj_tok)


def _modal_is_negated(doc_sent, modal_pos):
    """Kas modaalil on SÜNTAKTILINE eitus (spaCy 'neg')? 'does not have to' ->
    kohustus eitatud. Kontrollib modaali-tokenit ja selle pead (aux-ahel)."""
    tok = _find_modal_token(doc_sent, modal_pos)
    if tok is None:
        return False
    for t in (tok, tok.head):
        if t is not None and any(c.dep_ == "neg" for c in t.children):
            return True
    return False


def _next_token_is_base_verb(doc_sent, abs_pos):
    """Kas esimene token positsioonilt abs_pos on baasvormis verb (VB)?
    Fraasimodaali ('have to'/'need to') komplement on rangelt infinitiiv."""
    for t in doc_sent:
        if t.idx >= abs_pos and t.is_alpha:
            return t.tag_ == "VB"
    return False


def _modal_is_inverted(doc_sent, modal_pos):
    """Kas modaal on PÖÖRATUD tingimuslauses ('...clean up releases should these
    standards occur' = 'if these standards occur')? See on tingimus, MITTE norm —
    signatuur: modaali pea-verbi subjekt paikneb modaali ja verbi VAHEL."""
    tok = _find_modal_token(doc_sent, modal_pos)
    if tok is None:
        return False
    head = tok.head if tok.head is not tok else tok
    return any(c.dep_ in ("nsubj", "nsubjpass") and tok.i < c.i < head.i
               for c in head.children)


def _np_of_subject(subj, doc_sent):
    """Subjekti TUUM-nimisõnafraas (noun chunk), mitte kogu alampuu —
    väldib relatiivlausete/sabade paisumist ('EPA has developed... that...').
    """
    # relatiivpronoomen ('that/which/who') -> antetsedent (modifitseeritud nimisõna)
    if subj.lemma_ in ("that", "which", "who", "whom") and subj.head.head is not subj.head:
        subj = subj.head.head

    def _trim_scraped_heading_prefix(chunk, text):
        """Trim a heading fused to a sentence-initial subject noun phrase.

        Two parser-visible structures are sufficiently specific: a nested
        compound followed by an acronym directly modifying the subject head
        (``... revenue debt DWSRF programs``), and a hyphenated participial
        modifier headed by a compact proper name (``DfE-certified products``).
        """
        if chunk.start != doc_sent.start:
            return text
        direct_compounds = sorted(
            (child for child in subj.children
             if child.dep_ == "compound" and child.i < subj.i),
            key=lambda token: token.i,
        )
        if (len(direct_compounds) >= 2
                and direct_compounds[-1].text.isupper()
                and direct_compounds[-1].i > chunk.start):
            return doc_sent.doc[direct_compounds[-1].i:chunk.end].text
        participles = [
            child for child in subj.children
            if child.dep_ == "amod" and child.tag_ == "VBN"
            and child.lemma_.lower() == "certify"
            and child.i >= chunk.start + 2
            and doc_sent.doc[child.i - 1].text == "-"
            and doc_sent.doc[child.i - 2].pos_ == "PROPN"
        ]
        if participles:
            start = min(child.i - 2 for child in participles)
            if start > chunk.start:
                return doc_sent.doc[start:chunk.end].text
        return text

    def _chunk_of(tok):
        for ch in doc_sent.noun_chunks:
            if ch.start <= tok.i < ch.end:
                text = _trim_scraped_heading_prefix(ch, ch.text)
                if (os.environ.get(
                        "RULE_EXTRACTOR_HEADING_AGENT_TRIM", "1") == "1"
                        and ch.start == doc_sent.start):
                    dropped = set()
                    # Kokkukleepunud veebipealkiri subjekti-NP vasakus
                    # servas: verbita prenominaalne nmod/appos-ahel
                    # ('Reporting and Recordkeeping PWSs', 'Level 1 and
                    # Level 2 Assessments and Corrective Actions PWSs')
                    # ei ole subjekti osa.
                    for child in tok.children:
                        # cc + mitmus-nimisona: pealkirja-ahel on
                        # koordineeritud teemade loend ('Level 1 and
                        # Level 2 Assessments and Corrective Actions');
                        # lihtne prenominaalne nmod ('Grade 6-12
                        # applicants') voi koordineeritud omadussoneline
                        # maare ('All EPA and non-EPA organizations')
                        # on oigusvaene modifikaator ja peab jaama.
                        if (child.dep_ in {"nmod", "appos"}
                                and child.i < tok.i
                                and not _toks_have_verb(list(child.subtree))
                                # iter5b: peaks loend peab olema
                                # Title-Case ('Reporting and Recordkeeping');
                                # vaiketaheline liit-maare ('Labor and
                                # capital investment') jaab subjekti
                                # (P026535).
                                and (os.environ.get(
                                        "RULE_EXTRACTOR_HEADING_TRIM_TITLECASE",
                                        "1") != "1"
                                     or all(
                                         t.text[:1].isupper()
                                         for t in child.subtree
                                         if t.pos_ in {"NOUN", "PROPN",
                                                       "ADJ"}))
                                and any(t.dep_ == "cc"
                                        for t in child.subtree)
                                and any(t.tag_ in {"NN", "NNS", "NNPS"}
                                        for t in child.subtree)):
                            dropped.update(t.i for t in child.subtree)
                    # 'each/every' + MITMUS-peasõna on grammatiliselt
                    # võimatu ('Each Discipline Inspectors may perform') -
                    # 'Each X' on kokkukleepunud pealkiri, mitte määrend.
                    for child in tok.lefts:
                        if (child.dep_ == "det"
                                and child.lemma_.lower() in {"each", "every"}
                                and tok.tag_ in {"NNS", "NNPS"}):
                            dropped.update(range(child.i, tok.i))
                    if dropped:
                        kept = [t for t in doc_sent.doc[ch.start:ch.end]
                                if t.i not in dropped]
                        if kept and any(t.i == tok.i for t in kept):
                            text = (_span_text(kept).strip(" ,;:.")
                                    or text)
                # Restrictive participial/relative modifiers identify which
                # members of the noun class are addressed by the rule. Keep
                # them in the agent span instead of losing them or duplicating
                # them as a separate IF condition.
                modifiers = [c for c in tok.children
                             if c.dep_ in ("relcl", "acl") and c.i > tok.i]
                if modifiers:
                    mod = min(modifiers, key=lambda c: c.i)
                    mod_tokens = sorted(mod.subtree, key=lambda t: t.i)
                    if mod_tokens:
                        prev = next((t for t in doc_sent
                                     if t.i == mod_tokens[0].i - 1), None)
                        if not (prev is not None and prev.text == ","):
                            suffix = _span_text(mod_tokens).strip(" ,;:.")
                            # A restrictive relative clause is part of the
                            # addressed class.  The old 240-character cap
                            # silently dropped long but essential restrictors
                            # (for example a list of jurisdictions), turning
                            # a narrow rule into a broader one.
                            if suffix and len(text) + len(suffix) + 1 <= 900:
                                text = f"{text} {suffix}"
                # Post-nominal adjectival restrictions with a complement are
                # part of the addressed class: ``ABs interested in ...`` and
                # ``Anyone subject to ...``.  Plain prenominal adjectives are
                # already included by the noun chunk.
                qualifiers = [
                    child for child in tok.children
                    if child.dep_ == "amod" and child.i > tok.i
                    and any(grand.dep_ in {"prep", "xcomp", "ccomp"}
                            for grand in child.children)
                ]
                if qualifiers:
                    qualifier = min(qualifiers, key=lambda child: child.i)
                    qualifier_text = _span_text(
                        sorted(qualifier.subtree, key=lambda token: token.i)
                    ).strip(" ,;:.")
                    if (qualifier_text
                            and len(text) + len(qualifier_text) + 1 <= 900):
                        text = f"{text} {qualifier_text}"
                # Keep a restrictive PP attached directly to the subject in
                # the agent span.  Treating it as a condition duplicates the
                # subject in the rendered rule (``IF a permit ... THEN a
                # permit must ...``) and changes a noun-phrase restriction
                # into an unsupported activation condition.
                prep_children = [c for c in tok.children if c.dep_ == "prep"]
                if prep_children:
                    pp_tokens = sorted(
                        {token for prep in prep_children for token in prep.subtree},
                        key=lambda token: token.i,
                    )
                    if pp_tokens and pp_tokens[0].i > tok.i:
                        pp_text = _span_text(pp_tokens).strip(" ,;:.")
                        if pp_text and len(text) + len(pp_text) + 1 <= 600:
                            text = f"{text} {pp_text}"
                return text
        lefts = [t for t in tok.lefts
                 if t.dep_ in ("det", "amod", "compound", "poss", "nummod")]
        return " ".join(t.text for t in sorted(lefts + [tok], key=lambda t: t.i))

    # Konjunktsioon subjektis ('Operators AND facility owners') -> kaasa KÕIK agendid
    conjuncts, stack = [], [subj]
    while stack:
        for c in stack.pop().children:
            if c.dep_ == "conj":
                conjuncts.append(c)
                stack.append(c)
    if conjuncts:
        # Preserve the original contiguous span so a trailing PP/relative
        # modifier remains shared by the coordinated phrase rather than being
        # moved onto its first member (``owners and operators of facilities``).
        tokens = sorted(subj.subtree, key=lambda token: token.i)
        text = _span_text(tokens).strip(" ,;:.") if tokens else ""
        if (os.environ.get("RULE_EXTRACTOR_HEADING_AGENT_TRIM", "1") == "1"
                and subj.i == doc_sent.start
                and subj.pos_ not in {"NOUN", "PROPN", "PRON"}
                and any(c.pos_ in {"NOUN", "PROPN"} for c in conjuncts)):
            # Kokkukleepunud pealkiri parsituna subjekti-konjunktsioonina:
            # lause-algne esimene "liige" on gerundi-misparse (mittesoimiv
            # subjekt, nt 'Reporting ... are required') ja tegelik subjekt
            # on hilisem nimisonaline konjunkt ('Reporting and Recordkeeping
            # PWSs are required...' -> PWSs). Pea-sona prenominaalsed
            # compound-id, mis j2rgnevad kukutatud piirkonna cc-le, kuuluvad
            # samuti pealkirja koordinatsiooni.
            keep_heads = [c for c in conjuncts
                          if c.pos_ in {"NOUN", "PROPN"}]
            nominal = sorted({t for h in keep_heads for t in h.subtree},
                             key=lambda t: t.i)
            dropped_region = (set(t.i for t in subj.subtree)
                              - set(t.i for t in nominal))
            cc_idxs = {i for i in dropped_region
                       if doc_sent.doc[i].dep_ == "cc"}
            kept = [t for t in nominal
                    if not (t.dep_ == "compound"
                            and any(ci < t.i for ci in cc_idxs))]
            if kept and any(t.i == h.i for t in kept for h in keep_heads):
                trimmed = _span_text(kept).strip(" ,;:.")
                if trimmed and len(trimmed) <= 900:
                    return trimmed
        if text and len(text) <= 900:
            return text
        members = sorted([subj] + conjuncts, key=lambda t: t.i)
        cc = next((c.text for m in members for c in m.children if c.dep_ == "cc"), "and")
        return f" {cc} ".join(_chunk_of(m) for m in members)

    return _chunk_of(subj)


def _agent_via_modal(doc_sent, modal_pos):
    """Ankurda agent modaali PEA-VERBI subjekti külge.

    Alusta modaali tokenist ja käi head-ahelat üles (aux/conj/komplement),
    kuni leiad nsubj/nsubjpass. Tagasta subjekti tuum-NP. Nii seotakse agent
    õige tegevusega, mitte string-positsiooniga (väldib 'does not' jms jama).
    """
    tok = _find_modal_token(doc_sent, modal_pos)
    seen = set()
    while tok is not None and tok.i not in seen:
        seen.add(tok.i)
        subj = [c for c in tok.children if c.dep_ in ("nsubj", "nsubjpass")]
        if subj:
            return _np_of_subject(max(subj, key=lambda item: item.i), doc_sent)
        if tok.head is not None and tok.head is not tok:
            tok = tok.head            # liigu pea-verbi / pealause poole
        else:
            break
    return ""


def _agentive_fallback(doc_sent, modal_pos):
    """Teema-agnostiline tagavara: viimane AGENTIIVNE entiteet enne modaali.
    Signaalid: spaCy NER (PERSON/ORG/NORP/GPE) + WordNet-elusus (üldnimed).
    Tagastab tuum-NP, mitte klausli-saba.
    """
    cand = None
    # Do not inherit a noun from a previous independent clause.  In
    # ``Submit inventory information; must not endanger ...`` the inventory
    # is the object of the imperative, not the missing subject after ``;``.
    sentence_text = doc_sent.text
    relative_modal = max(0, modal_pos - doc_sent.start_char)
    clause_floor = max(
        sentence_text.rfind(";", 0, relative_modal),
        sentence_text.rfind(":", 0, relative_modal),
    )
    clause_floor_abs = (
        doc_sent.start_char + clause_floor + 1 if clause_floor >= 0
        else doc_sent.start_char
    )
    for t in doc_sent:
        if t.idx < clause_floor_abs:
            continue
        if t.idx >= modal_pos:
            break
        ner_policy = _TECHNICAL_GROUP_POLICY.get(f"NER_{t.ent_type_}")
        if (ner_policy in {_POTENTIAL_NORM_BEARER, _CONTEXT_DEPENDENT}
                or (t.pos_ in ("NOUN", "PROPN")
                    and _word_is_animate(t.lemma_.lower(), allow_context=True))):
            cand = t
    return _np_of_subject(cand, doc_sent) if cand is not None else ""


def extract_agent(before_modal, doc_sent, modal_pos):
    """Extract the agent (subject), ankurdatud modaali pea-verbile."""
    # 1. Sõltuvuspuu: agent = modaali pea-verbi subjekt (teema-agnostiline)
    agent = _agent_via_modal(doc_sent, modal_pos)
    if (agent and len(agent) <= 900
            and (len(agent) > 2 or agent.lower() in _AGENT_PRONOUNS)):
        cleaned = _sanitize_agent(agent.strip())
        if cleaned:
            return cleaned

    # 2. Tagavara: teema-agnostiline agentiivne entiteet (NER + üldised rollid)
    agent = _agentive_fallback(doc_sent, modal_pos)
    if agent:
        cleaned = _sanitize_agent(agent.strip())
        if cleaned:
            return cleaned

    # NB: eemaldatud 'viimased 1-3 sõna enne modaali' fallback (jama nagu 'does not').
    return ""


# Conjunction/fragment prefixes that are never valid agent starts
_BAD_AGENT_PREFIXES = re.compile(
    r"^(?:and|but|or|nor|also|yet|so|thus|hence|therefore|"
    r"however|moreover|furthermore|additionally|alternatively|"
    r"but also|and also|or also)\s+",
    re.IGNORECASE,
)

# Words that alone cannot be a valid agent
_BAD_SOLE_AGENTS = frozenset({
    "and", "but", "or", "nor", "also", "yet", "so", "thus", "hence",
    "therefore", "however", "moreover", "furthermore", "which", "that",
    "this", "these", "those", "such", "it", "its", "there", "here",
})


def _sanitize_agent(agent):
    """Clean up extracted agent; return empty string if unsalvageable."""
    if not agent:
        return ""
    # Strip leading conjunctions/adverbs repeatedly
    prev = None
    while agent != prev:
        prev = agent
        agent = _BAD_AGENT_PREFIXES.sub("", agent).strip()
    # Strip separators, but preserve a balanced closing parenthesis from a
    # source span such as ``the Minnesota Chippewa Tribe (Bois Forte)``.
    # Removing all trailing parentheses made long restrictive agents
    # syntactically incomplete and changed the copied source span.
    agent = agent.strip(" ,;:-–—'\"")
    if agent.startswith("(") and not agent.endswith(")"):
        agent = agent[1:].lstrip()
    if agent.endswith(")") and agent.count("(") != agent.count(")"):
        agent = agent[:-1].rstrip()
    # Sulu-jäänuk dubleerib sidesõna: 'importers (or TSDF' -> 'importers or or TSDF'
    agent = re.sub(r"\b(or|and)\s+\1\b", r"\1", agent, flags=re.IGNORECASE)
    # Reject if it's just a bad sole word
    if agent.lower() in _BAD_SOLE_AGENTS:
        return ""
    if agent.lower() in _AGENT_PRONOUNS:
        return agent
    # Reject if too short after cleanup
    if len(agent) < 3:
        return ""
    return agent


def extract_action(after_modal):
    """Extract the action (predicate + object) after the modal."""
    if not after_modal:
        return ""
    # Clean up
    action = after_modal.strip().rstrip(".")
    # Modaali-järgne KIIL-adverbiaal ('should, to the extent practicable, provide
    # X') -> eemalda kiil, muidu kaob pea-verb kiilu taha ('should the extent...').
    m0 = re.match(r"^,\s*[^,]{1,80},\s*", action)
    if m0:
        action = action[m0.end():]
    # Sama kiil ILMA komadeta ('must to the extent possible coordinate with...')
    action = re.sub(
        r"^to the (?:maximum\s+|greatest\s+)?extent "
        r"(?:possible|practicable|feasible|necessary)\s*,?\s*",
        "", action, flags=re.IGNORECASE)
    # Lause-piir: AINULT väiketäht + '. ' + suurtäht (päris piir) — MITTE lühend
    # ('U.S. EPA', 'C.F.R. Part', 'e.g. fire'), mis varem kärpis kogu tegevuse.
    m = re.search(r"(?<=[a-z])\.\s+[A-Z]", action)
    if m and m.start() > 10:
        action = action[:m.start()]
    # Kontrasti-/möönmisklauslid (eraldi mõte). NB: ';' EI kärbi enam — semikolon-
    # koordineeritud kohustused tükeldatakse mitmeks reegliks (_split_action_clauses).
    for sep in [" however,", " although"]:
        idx = action.lower().find(sep)
        if idx > 10:
            action = action[:idx]
    # Truncate at causal markers (reason belongs to condition, not action)
    causal_hit = CAUSAL_STARTERS.search(action)
    if causal_hit and causal_hit.start() > 5:
        action = action[:causal_hit.start()].strip().rstrip(",;:")
    # Limit length — loend-piiril (mitte elementi pooleli, ilma '...')
    return action.strip()


# Odav eelkontroll: kas lauses on ÜLDSE mõni alistav tingimus-sõna? Stanza
# constituency (aeglane) on mõtet kutsuda AINULT siis — SBAR-tingimus saab eksisteerida
# vaid alistava sõnaga. Ilma selleta tagastame kohe None (ei kutsu Stanzat).
# Suurim kiirusvõit: enamik 'must/shall' lauseid ei sisalda ühtki tingimus-sõna.
_COND_CUE_RE = re.compile(
    r"\b(if\s+and\s+only\s+if|only\s+if|except\s+when|provided\s+that|"
    r"in\s+the\s+event(?:\s+that)?|as\s+long\s+as|so\s+long\s+as|in\s+case|"
    r"if|when|whenever|once|unless|where|until|after|before|provided|"
    r"except)\b",
    re.IGNORECASE,
)

# DependencyMatcher is used only for a cheap, parser-grounded clause lookup.
# It does not introduce a second model or a lexical domain list: the matcher
# merely makes the dependency relation ``mark -> advcl`` explicit and reusable.
_DEPENDENCY_CONDITION_MARKERS = frozenset({
    "if", "when", "whenever", "once", "unless", "where", "until",
    "after", "before", "provided", "that", "as",
})
_DEPENDENCY_MATCHERS = {}


def _dependency_condition_matches(doc_sent):
    """Return ``(marker, conditional_root)`` pairs from the dependency tree.

    spaCy's dependency labels are the primary evidence.  The matcher is a
    small reusable fallback for cases where several condition markers occur in
    one sentence; it avoids a positional regex deciding which clause owns a
    marker.  Token ids returned for a Span are sentence-relative.
    """
    vocab = doc_sent.vocab
    key = id(vocab)
    matcher = _DEPENDENCY_MATCHERS.get(key)
    if matcher is None:
        matcher = DependencyMatcher(vocab, validate=False)
        matcher.add("CONDITIONAL_MARK", [[
            {
                "RIGHT_ID": "marker",
                "RIGHT_ATTRS": {
                    "LOWER": {"IN": sorted(_DEPENDENCY_CONDITION_MARKERS)},
                    "DEP": {"IN": ["mark", "advmod"]},
                },
            },
            {
                "LEFT_ID": "marker",
                "REL_OP": "<",
                "RIGHT_ID": "clause",
                "RIGHT_ATTRS": {"DEP": "advcl"},
            },
        ]])
        _DEPENDENCY_MATCHERS[key] = matcher
    matches = []
    seen = set()
    for _, token_ids in matcher(doc_sent):
        if len(token_ids) != 2:
            continue
        marker, clause = (doc_sent[index] for index in token_ids)
        # iter7 klass 3: interrogatiivne if teadmis-verbi all
        # ('check if they need to ...') pole tingimusmarker.
        if (marker.lemma_.lower() == "if"
                and clause.head is not clause
                and clause.head.pos_ == "VERB"
                and clause.head.lemma_.lower() in _INQUIRY_VERBS):
            continue
        # iter7 fix I: 'as if'/'as though' on võrdlus-hüpotees
        # ('managed as if they were hazardous waste'), mitte tingimus.
        if (marker.lemma_.lower() in {"if", "though"}
                and marker.i > 0
                and marker.doc[marker.i - 1].lemma_.lower() == "as"):
            continue
        if (marker.lemma_.lower() == "as"
                and marker.i + 1 < len(marker.doc)
                and marker.doc[marker.i + 1].lemma_.lower()
                in {"if", "though"}):
            continue
        key = (marker.i, clause.i)
        if key not in seen:
            seen.add(key)
            matches.append((marker, clause))

    # Multiword conditionals are attached differently by spaCy.  In
    # ``provided that X``, ``except when X`` and ``if and only if X`` the
    # marker may govern a pcomp/acl/conj branch instead of an advcl directly.
    # This supplement remains parser-grounded; extract_condition applies the
    # main-clause gate before accepting the branch.
    for marker in doc_sent:
        if (marker.dep_ not in {"mark", "advmod"}
                or marker.lower_ not in _DEPENDENCY_CONDITION_MARKERS):
            continue
        keyword, _ = _condition_marker_info(marker, doc_sent)
        if keyword not in _CONDITION_MARKER_KEYWORDS:
            continue
        clause = marker.head
        if clause.dep_ not in {"advcl", "pcomp", "acl", "conj"}:
            continue
        # iter7: samad valvurid kui põhimatšis — interrogatiivne if
        # teadmis-verbi komplemendina ja 'as if'-võrdlus pole tingimus.
        if (marker.lemma_.lower() in {"if", "though"}
                and marker.i > 0
                and marker.doc[marker.i - 1].lemma_.lower() == "as"):
            continue
        if (marker.lemma_.lower() == "as"
                and marker.i + 1 < len(marker.doc)
                and marker.doc[marker.i + 1].lemma_.lower()
                in {"if", "though"}):
            continue
        if (marker.lemma_.lower() == "if"
                and clause.head is not clause
                and clause.head.pos_ == "VERB"
                and clause.head.lemma_.lower() in _INQUIRY_VERBS):
            continue
        key = (marker.i, clause.i)
        if key not in seen:
            seen.add(key)
            matches.append((marker, clause))
    return sorted(matches, key=lambda pair: pair[0].i)


_CONDITION_MARKER_KEYWORDS = frozenset({
    "if", "if and only if", "only if", "when", "whenever", "once",
    "unless", "where", "until", "after", "before", "provided that",
    "except when", "as long as", "so long as", "in case",
    "in the event that",
})


def _condition_marker_info(marker, doc_sent):
    """Return the complete conditional marker and its token indices."""
    tokens = list(doc_sent)
    local_index = next((i for i, token in enumerate(tokens)
                        if token.i == marker.i), None)
    if local_index is None:
        return marker.lemma_.lower(), {marker.i}
    words = [token.lower_ for token in tokens]
    keyword = marker.lemma_.lower()
    indices = {marker.i}

    def take(start, end, value):
        nonlocal keyword
        if start < 0 or end > len(tokens):
            return False
        keyword = value
        indices.update(tokens[item].i for item in range(start, end))
        return True

    if keyword == "if":
        if (local_index >= 3
                and words[local_index - 3:local_index + 1]
                == ["if", "and", "only", "if"]):
            take(local_index - 3, local_index + 1, "if and only if")
        elif local_index > 0 and words[local_index - 1] == "only":
            take(local_index - 1, local_index + 1, "only if")
        elif (local_index > 0 and words[local_index - 1] == "even"
              and os.environ.get("RULE_EXTRACTOR_EVEN_IF", "1") == "1"):
            # Koncessiivne 'even if': 'even' on markeri osa, mitte
            # tingimuse tekst ('IF even if X THEN' -> 'IF X THEN').
            take(local_index - 1, local_index + 1, "if")
    elif keyword == "when" and local_index > 0 \
            and words[local_index - 1] == "except":
        take(local_index - 1, local_index + 1, "except when")
    elif keyword == "that":
        if local_index > 0 and words[local_index - 1] == "provided":
            take(local_index - 1, local_index + 1, "provided that")
        elif (local_index >= 3
              and words[local_index - 3:local_index + 1]
              == ["in", "the", "event", "that"]):
            take(local_index - 3, local_index + 1, "in the event that")
        elif (local_index >= 2
              and words[local_index - 2:local_index + 1]
              == ["in", "event", "that"]):
            take(local_index - 2, local_index + 1, "in the event that")
    elif keyword == "as" and local_index >= 2 \
            and words[local_index - 2:local_index + 1] == ["as", "long", "as"]:
        take(local_index - 2, local_index + 1, "as long as")

    return keyword, indices

_FRONTED_APPLICABILITY_RE = re.compile(
    r"^\s*(?:>\s*)?(?P<scope>"
    r"by\s+(?:[A-Z][a-z]+\s+\d{1,2},\s+\d{4}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})"
    r"(?:\s+Date\s+TBD)?|"
    r"within\s+[^,;:]+|"
    r"in\s+(?:that|these|certain|extreme)\s+(?:event|events|case|cases)\b[^,;:]*|"
    r"in\s+(?:the\s+)?event\s+of\b[^,;:]*|"
    r"in\s+(?:communities|areas|cases)\s+where\b[^,;:]*|"
    r"in\s+areas\b[^,;:]*\b(?:not\s+meeting|meeting|subject\s+to|located)\b[^,;:]*|"
    r"at\s+(?:the\s+)?time\b[^,;:]*|"
    r"as\s+of\s+[^,;:]*|"
    r"as\s+part\s+of\b[^,;:]*|"
    r"as\s+[^,;:]+\b(?:is|are|was|were)\s+\w+(?:ed|en)\b[^,;:]*|"
    r"to\s+(?:be\s+eligible\b|qualify\b|meet\b[^,;:]*\brequirements?\b)"
    r"[^,;:]*|"
    r"for\s+[^,;:]+?\s+to\s+be\s+(?:eligible|considered)\b[^,;:]*"
    r")\s*[,;:]",
    re.IGNORECASE,
)

_INLINE_UPON_APPLICABILITY_RE = re.compile(
    r"\b(?P<scope>upon\s+(?:approval|authorization|receipt|completion|"
    r"submission|notification)\b[^,;]{0,100})\s*[,;]",
    re.IGNORECASE,
)


def _extract_applicability_scope(sent_text):
    """Return an explicit applicability or temporal scope copied from source."""
    match = _FRONTED_APPLICABILITY_RE.search(sent_text)
    if match is None:
        match = _INLINE_UPON_APPLICABILITY_RE.search(sent_text)
    if match is None:
        return None
    scope = match.group("scope").strip(" ,;:")
    keyword = re.match(
        r"(?:as\s+of|as\s+part\s+of|in|at|to|for|upon|by)\b",
        scope,
        re.IGNORECASE,
    )
    return {
        "keyword": keyword.group(0).lower() if keyword else "scope",
        "text": scope,
        "negated": False,
        "scope": True,
    }


_PREP_COND_RESCUE_RE = re.compile(
    r"^\s*" + _SECTION_LABEL_PREFIX + r"(?:(?:however|for example|for instance|likewise|also|"
    r"additionally|in addition|moreover|therefore|thus|generally|"
    r"typically|sometimes|often|normally|usually)\s*,\s*)*"
    r"(?P<marker>if|when|whenever|once|unless|where|provided\s+that|"
    r"in\s+the\s+event(?:\s+that)?|as\s+long\s+as|so\s+long\s+as|"
    r"in\s+case)\b",
    re.IGNORECASE,
)


def _preposed_condition_rescue(sent_text, doc_sent):
    """Lause-alguse tingimuse p88ste, kui parser advcl-i ei liitnud.

    Explicit fronted markers bound the condition before the main modal
    clause's subject. A comma/colon supplies the fallback boundary when
    the parser cannot identify that subject. The condition needs a predicate
    and the consequent needs an expressed modal. Restrictive clauses and
    coordinated prerequisites remain inside the copied source span.
    Valvur: RULE_EXTRACTOR_FIXP_COND_RESCUE=0.
    """
    if (os.environ.get("RULE_EXTRACTOR_FIXP_COND_RESCUE", "1") != "1"
            or doc_sent is None or len(doc_sent) == 0):
        return None
    if "?" in sent_text:
        return None
    m = _PREP_COND_RESCUE_RE.match(sent_text)
    if m is None:
        return None
    keyword = re.sub(r"\s+", " ", m.group("marker").lower())
    if keyword == "in the event":
        keyword = "in the event that"
    sent_start = doc_sent[0].idx
    abs_marker_end = sent_start + m.end()
    main_start = None
    for modal in DEONTIC_RE.finditer(sent_text, m.end()):
        head = _modal_head_verb(doc_sent, sent_start + modal.start())
        if head is None or head.dep_ != "ROOT":
            continue
        subject = _modal_subject_token(doc_sent, sent_start + modal.start())
        if subject is not None:
            subject_prefix = [token.idx for token in subject.subtree
                              if token.idx < sent_start + modal.start()]
            if subject_prefix:
                main_start = min(subject_prefix)
                break
    if main_start is not None and main_start <= abs_marker_end:
        return None
    depth = 0
    sep_idx = None
    for tok in doc_sent:
        if tok.idx < abs_marker_end:
            continue
        if main_start is not None and tok.idx >= main_start:
            break
        if tok.text in ("(", "[", "{"):
            depth += 1
        elif tok.text in (")", "]", "}"):
            depth = max(0, depth - 1)
        elif depth == 0 and tok.text in (",", ":"):
            sep_idx = tok.idx
            if main_start is None:
                break
    if sep_idx is None and main_start is not None:
        sep_idx = main_start
    if sep_idx is None:
        return None
    cond_text = sent_text[m.end():sep_idx - sent_start].strip(" ,;:.")
    main_offset = sep_idx - sent_start
    if sent_text[main_offset:main_offset + 1] in {",", ":"}:
        main_offset += 1
    main_text = sent_text[main_offset:].strip()
    if len(cond_text) < 5 or len(main_text) < 15:
        return None
    cond_toks = [t for t in doc_sent
                 if abs_marker_end <= t.idx < sep_idx]
    if not _toks_have_verb(cond_toks):
        return None
    if DEONTIC_RE.search(cond_text):
        return None
    if not DEONTIC_RE.search(main_text):
        return None
    return {
        "keyword": keyword,
        "text": cond_text,
        "negated": keyword in ("unless", "except when"),
    }



_FIXU_DISCOURSE = frozenset({
    "however", "moreover", "furthermore", "in addition", "additionally",
    "also", "for example", "for instance", "in particular", "in general",
    "generally", "typically", "normally", "usually", "often", "sometimes",
    "therefore", "thus", "hence", "consequently", "as a result",
    "nevertheless", "nonetheless", "similarly", "likewise", "in contrast",
    "on the other hand", "finally", "in summary", "in short",
    "in practice", "in effect", "in fact", "indeed", "specifically",
    "notably", "importantly", "overall", "meanwhile", "alternatively",
    "instead", "otherwise", "in any case", "in any event", "please note",
    "note", "further",
})

_FIXU_CITATION_RE = re.compile(
    r"^(?:pursuant\s+to|according\s+to|in\s+accordance\s+with|"
    r"per\s+(?:the\s+)?(?:section|article|paragraph|annex|regulation|"
    r"directive|agreement|lease|contract|rule|order)\b|"
    r"under\s+(?:the\s+|this\s+)?(?:section|article|paragraph|annex|"
    r"regulation|directive|act|agreement|lease|contract|rule|order)\b|"
    r"as\s+\w+(?:ed|en)\s+(?:in|by|under)\b)",
    re.IGNORECASE,
)

_FIXU_COND_LEAD = frozenset({
    "if", "when", "whenever", "once", "unless", "where", "while",
    "although", "though", "because", "since", "before", "after",
    "until", "provided", "except", "as",
})


_FIXU2_NOCOMMA_LEAD_RE = re.compile(
    r"^(?:in\s+case\s+of|in\s+the\s+event\s+of|upon|for|during)\b"
    r"|^(?:before|after)\s+\w+ing\b",
    re.IGNORECASE)


def _fronted_scope_nocomma(sent_text, doc_sent):
    """iter17 fix2: komata fronted-scope AINULT luhikese suletud-klassi
    fraasi korral ('In case of fire the operator must ...'). Komata variant
    on ohtlik (voib haarata pohiklausli osa), seega range suletud klass +
    token-ulempiir + fraas peab loppema vahetult enne ROOT-i subjekt-NP-d.
    """
    if doc_sent is None or len(doc_sent) == 0:
        return None
    if "?" in sent_text:
        return None
    root = next((t for t in doc_sent if t.dep_ == "ROOT"), None)
    if root is None or root.pos_ not in {"VERB", "AUX"}:
        return None
    subj = next((t for t in root.children
                 if t.dep_ in {"nsubj", "nsubjpass"}), None)
    if subj is None:
        return None
    sent_base = doc_sent[0].idx
    np_start_tok = min((t for t in subj.subtree), key=lambda t: t.idx)
    if np_start_tok.idx <= sent_base:
        return None
    frag = sent_text[:np_start_tok.idx - sent_base].strip()
    frag_toks = [t for t in doc_sent
                 if sent_base <= t.idx < np_start_tok.idx]
    if not (2 <= len(frag_toks) <= 6):
        return None
    if not (3 <= len(frag) <= 60):
        return None
    if "," in frag or ";" in frag or ":" in frag:
        return None
    first = frag_toks[0]
    if first.pos_ not in {"ADP", "SCONJ"}:
        return None
    # SCONJ-tagged 'upon/before/after' ainult nimisonalise fraasi korral:
    # fraasis ei tohi olla finiitverbi ('Before the train enters ...' on
    # klausel, mitte skoop-PP).
    if any(t.pos_ in {"VERB", "AUX"}
           and not set(t.morph.get("VerbForm")) & {"Ger", "Part"}
           for t in frag_toks):
        return None
    if not _FIXU2_NOCOMMA_LEAD_RE.match(frag):
        return None
    norm = re.sub(r"[^a-z ]", " ", frag.lower())
    norm = re.sub(r"\s+", " ", norm).strip()
    if norm in _FIXU_DISCOURSE:
        return None
    if _FIXU_CITATION_RE.match(frag):
        return None
    if DEONTIC_RE.search(frag):
        return None
    head = first
    while head.head is not head and head.dep_ != "ROOT":
        head = head.head
    if head.dep_ != "ROOT":
        return None
    main_text = sent_text[np_start_tok.idx - sent_base:]
    if not DEONTIC_RE.search(main_text):
        return None
    return {
        "keyword": first.lemma_.lower(),
        "text": frag,
        "negated": False,
        "scope": True,
        "fixu": True,
    }


def _fronted_scope_dependency(sent_text, doc_sent):
    """iter16 fixU: lause-eelne tingimus-/skoop-/tahtajafraas reegli
    tingimus-ossaks. Kui lauset alustab komaga eraldatud PP/advcl (ilma
    if/when-tuupi tingimusmarkerita), mis ankurduub PARAST koma asuvasse
    ROOT-verbi, tagasta fraas scope-tingimusena (verbatim prefiks-
    renderdus, mitte IF/THEN -- ekstraktiivsem). Varavad:
    (a) tsitaat/raportoivad fraasid ('As explained in 40 CFR ...',
        'pursuant to Article 5') -- _FIXU_CITATION_RE + _REPORTATIVE_HEADS;
    (b) diskursuse-konnektorid (suletud klass _FIXU_DISCOURSE);
    (c) tingimusmarkeriga klauslid jaavad olemasolevatele teedele
        (_FIXU_COND_LEAD);
    (d) fragment ei tohi sisaldada ROOT-i subjekti ega deontilist modaali;
        ROOT peab asuma parast koma (vlistab teise klausli alla kuuluvuse).
    Valvur: RULE_EXTRACTOR_FIXU_SCOPE=0.
    """
    if (os.environ.get("RULE_EXTRACTOR_FIXU_SCOPE", "1") != "1"
            or doc_sent is None or len(doc_sent) == 0):
        return None
    if "?" in sent_text:
        return None
    depth = 0
    sep_idx = None
    for tok in doc_sent:
        if tok.text in ("(", "[", "{"):
            depth += 1
        elif tok.text in (")", "]", "}"):
            depth = max(0, depth - 1)
        elif depth == 0 and tok.text == ",":
            sep_idx = tok.idx
            break
    if sep_idx is None:
        # iter17 fix2: komata luhike suletud-klassi skoop-fraas
        # ('In case of fire the operator must ...').
        if os.environ.get("RULE_EXTRACTOR_FIXU2_NOCOMMA", "1") == "1":
            return _fronted_scope_nocomma(sent_text, doc_sent)
        return None
    sent_start = doc_sent[0].idx
    frag = sent_text[:sep_idx - sent_start].strip()
    if not (3 <= len(frag) <= 160):
        return None
    frag_toks = [t for t in doc_sent if t.idx < sep_idx]
    if not frag_toks or len(frag_toks) > 20:
        return None
    first = frag_toks[0]
    if (first.dep_ == "advcl" and first.pos_ in {"VERB", "AUX"}
            and first.morph.get("VerbForm")
            and not set(first.morph.get("VerbForm")) & {"Ger", "Part"}):
        # finiitverbiga algav 'lause' on imperatiiv/pealkiri ('Access the
        # App To use the app, ...'), mitte skoop-partitsip
        return None
    lead_ok = first.pos_ in {"ADP", "ADV", "SCONJ"} or first.dep_ == "advcl"
    if not lead_ok and first.lower_ in {
            "subject", "due", "owing", "pursuant", "according"}:
        lead_ok = True
    if not lead_ok:
        return None
    norm = re.sub(r"[^a-z ]", " ", frag.lower())
    norm = re.sub(r"\s+", " ", norm).strip()
    if norm in _FIXU_DISCOURSE:
        return None
    if _FIXU_CITATION_RE.match(frag):
        return None
    if (first.lemma_.lower() == "as"
            and any(t.pos_ in {"VERB", "AUX"}
                    and t.lemma_.lower() in _REPORTATIVE_HEADS
                    for t in frag_toks)):
        return None
    if first.lemma_.lower() in _FIXU_COND_LEAD:
        return None
    if DEONTIC_RE.search(frag):
        return None
    # fixU5: rippuv that/whether-klausel (koma l6ikas eesm2rgi- v6i
    # sisuklausli poolelt) -- pole iseseisev skoop-fraas.
    for _ti, _t in enumerate(frag_toks):
        if (_t.lower_ in {"that", "whether"} and _t.pos_ == "SCONJ"
                and not any(_u.pos_ in {"VERB", "AUX"}
                            for _u in frag_toks[_ti + 1:])):
            return None
    root = next((t for t in doc_sent if t.dep_ == "ROOT"), None)
    if root is None or root.idx <= sep_idx:
        return None
    head = first
    while head.head is not head and head.dep_ != "ROOT":
        head = head.head
    if head.dep_ != "ROOT":
        return None
    for t in frag_toks:
        if (t.dep_ in {"nsubj", "nsubjpass", "csubj", "csubjpass"}
                and t.head.i == root.i):
            return None
    main_text = sent_text[sep_idx - sent_start + 1:]
    if re.match(r"\s*(?:and|but|or|nor|so|yet)\b", main_text,
                re.IGNORECASE):
        return None
    if not DEONTIC_RE.search(main_text):
        return None
    return {
        "keyword": first.lemma_.lower(),
        "text": frag,
        "negated": False,
        "scope": True,
        "fixu": True,
    }


def extract_condition(sent_text, doc_sent=None):
    """Extract conditional clause from sentence.

    PRIMAARNE: Stanza constituency SBAR (kasutaja otsus A, 25.06.2026) — tingimus
    on AINULT päris alistatud klausel (SBAR), nii ei teki PP/partikkel-valetingimust
    ('called UPON to provide', 'submit BEFORE the deadline'), mille regex
    CONDITION_STARTERS tekitas. Stanzat kutsutakse AINULT kui lauses on alistav
    tingimus-sõna (_COND_CUE_RE) — muidu kohe None (kiirus). Kausaalne 'because/
    due to' eraldi regex. Tagavara (Stanza puudub/krahh): vana täisregex-loogika.
    """
    applicability = _extract_applicability_scope(sent_text)
    if applicability is None:
        applicability = _fronted_scope_dependency(sent_text, doc_sent)
    # Iteratsioon 3: päris alistatud tingimus (advcl/SBAR) on TäHSEM kui
    # fronted-scope - 'Within required timeframes, the PWS must ... if X'
    # päris tingimus on 'if X', mitte scope. Scope on allpool varuväljund.
    if (applicability is not None
            and os.environ.get("RULE_EXTRACTOR_COND_BEFORE_SCOPE", "1") != "1"):
        return applicability
    fronted = _PREP_COND_RESCUE_RE.match(sent_text)
    if fronted:
        rescued = _preposed_condition_rescue(sent_text, doc_sent)
        if rescued is not None:
            return rescued
    has_cue = _COND_CUE_RE.search(sent_text)
    causal_match = CAUSAL_STARTERS.search(sent_text)
    if not has_cue and not causal_match:
        # odav väljapääs: ei Stanzat; fronted-scope ('In that event, ...')
        # on siis ainus tingimus-signaal ja tagastatakse otse.
        return applicability
    if doc_sent is not None and has_cue:
        # SpaCy dependency-filter: Stanzat ei ole vaja kutsuda PP-ajamääruse
        # puhul ('before the deadline'). Ainult marker, mis juhib advcl-i,
        # võib olla SBAR-tingimuse kandidaat.
        dependency_conditions = _dependency_condition_matches(doc_sent)
        if os.environ.get("RULE_EXTRACTOR_NO_TEMPORAL_COND", "1") == "1":
            # Iteratsioon 2: puht-ajalised markerid (before/after/until) EI ole
            # normi tingimus - ajaklausel jaab tegevusse (verbatim sailib).
            dependency_conditions = [
                (m, c) for m, c in dependency_conditions
                if m.lemma_.lower() not in {"before", "after", "until"}
            ]
        possible_advcl = bool(dependency_conditions)
        if not possible_advcl:
            rescued = _preposed_condition_rescue(sent_text, doc_sent)
            if rescued is not None:
                return rescued
            return applicability
        governor_blocked = False
        # Kui sõltuvuspuu annab markeriga advcl-i juba terviklikult, ei ole
        # constituency-puud vaja uuesti arvutada. Stanza jääb allolevaks
        # varuteeks ainult juhul, kui spaCy klausi tekst ei õnnestu koostada.
        for marker, child in dependency_conditions:
            condition_root = child
            while (condition_root.head is not condition_root
                   and condition_root.head.dep_ == "advcl"):
                condition_root = condition_root.head
            # fixP-D: 'as <raportoiv-verb> in/by X' on viide allikale
            # ('As explained in 40 CFR 152.15(a), ...'), mitte tingimus.
            # Suletud klass: olemasolev _REPORTATIVE_HEADS. Tsukkel
            # jatkub jargmise advcl-kandidaadiga ('when a person ...').
            # Valvur: RULE_EXTRACTOR_FIXP_AS_CITATION=0.
            if (os.environ.get("RULE_EXTRACTOR_FIXP_AS_CITATION", "1") == "1"
                    and marker.lemma_.lower() == "as"
                    and condition_root.pos_ in {"VERB", "AUX"}
                    and condition_root.lemma_.lower() in _REPORTATIVE_HEADS):
                continue
            # The modal's lexical predicate is often an xcomp
            # (``records need [to include ... if X]``).  Accept an advcl
            # attached there when the complement chain reaches the sentence
            # root.  A condition buried in a relative clause still fails
            # because its chain ends at relcl/acl rather than ROOT.
            governor = condition_root.head
            # Multiword markers may introduce wrapper nodes such as prep,
            # pcomp, pobj, acl or conj before reaching the main predicate.
            while (governor.head is not governor
                   and governor.dep_ in {
                       "prep", "pcomp", "pobj", "acl", "conj", "advmod",
                   }):
                governor = governor.head
            while (governor.head is not governor
                   and governor.dep_ in {"xcomp", "ccomp"}):
                governor = governor.head
            if governor.dep_ not in {"ROOT", "conj"}:
                # Tingimus põimitud nimisõna-/relatiivfraasi ('exam (if
                # required for ...)') - ei ole lause-globaalne tingimus.
                governor_blocked = True
                continue
            tokens = sorted(
                _conditional_subtree(condition_root), key=lambda token: token.i)
            marker_keyword, marker_indices = _condition_marker_info(
                marker, doc_sent,
            )
            tokens = [token for token in tokens
                      if token.i not in marker_indices and token.pos_ != "PUNCT"]
            if (fronted is not None
                    and marker.idx == doc_sent.start_char + fronted.start("marker")):
                tokens = [token for token in tokens
                          if token.idx >= doc_sent.start_char + fronted.end()]
            text = _span_text(tokens).strip(" ,;:.!?")
            if text.count("(") > text.count(")") and tokens:
                # fixP-B: PUNCT-filter v2ljutas l6petava sulgu
                # ("...(d" ilma ")") -- fixK l1kkaks reegli tagasi.
                # Taasta vahetult j2rgnevad sulud l2htetekstist.
                _src = doc_sent.text
                _base = doc_sent[0].idx if len(doc_sent) else 0
                _end = tokens[-1].idx + len(tokens[-1].text) - _base
                while (text.count("(") > text.count(")")
                       and 0 <= _end < len(_src)
                       and _src[_end] == ")"):
                    text += ")"
                    _end += 1
            if len(text) >= 5 and _toks_have_verb(tokens):
                return {
                    "keyword": marker_keyword,
                    "text": text,
                    "negated": marker_keyword in {"unless", "except when"},
                }
        # Väga pikkade scrape-lausete constituency-analüüs võib olla suurusjagu
        # kallim kui tavapärase lause puhul. Kui spaCy ei suutnud sellises
        # lauses advcl-i juba tekstiks vormida, jääme konservatiivselt ilma
        # tingimuseta ega lase Stanzal täisjooksu blokeerida.
        if len(sent_text) > 600:
            return applicability
        # spaCy leidis markeriga kõrvallause(d), kuid need jäid põimitud
        # fraasi sisse. Stanza leiaks sama põimitud klausli ja promouks
        # selle ekslikult lause-globaalseks tingimuseks -> ära kutsu.
        if (governor_blocked
                and os.environ.get("RULE_EXTRACTOR_STANZA_GOV_GATE", "1") == "1"):
            return applicability
    try:
        if has_cue:
            from stanza_clauses import conditional_condition
            cond = conditional_condition(sent_text)
            if (cond is not None and doc_sent is not None
                    and os.environ.get(
                        "RULE_EXTRACTOR_STANZA_PRED_GATE", "1") == "1"
                    and not _component_has_predicate(
                        cond.get("text") or "", doc_sent)):
                # Elliptiline idiomi-fragment ('if at all') pole tingimus:
                # tingimusel peab olema lähteklauses tuvastatav predikaat.
                cond = None
            if cond is not None:
                return cond
        # Tingimuslikku SBAR-i polnud -> ainult kausaalne tingimus (mitte CONDITION_STARTERS)
        if causal_match:
            causal = _parse_causal_condition(sent_text, causal_match, doc_sent)
            return causal if causal is not None else applicability
        return applicability
    except Exception:
        fallback = _extract_condition_regex(sent_text)
        return fallback if fallback is not None else applicability


def _extract_condition_regex(sent_text):
    """Tagavara (Stanza puudub): vana regex-loogika. NB: CONDITION_STARTERS eksib
    PP/partikkel peal ('upon/before') — seepärast eelistame Stanza SBAR-i."""
    # 1. Try explicit conditional starters first
    cond_match = CONDITION_STARTERS.search(sent_text)
    if cond_match:
        return _parse_pre_condition(sent_text, cond_match)

    # 2. Try causal starters (because, due to, ...)
    causal_match = CAUSAL_STARTERS.search(sent_text)
    if causal_match:
        return _parse_causal_condition(sent_text, causal_match)

    return None


def _parse_pre_condition(sent_text, cond_match):
    """Parse a pre-modal condition (if/when/unless ...)."""
    cond_keyword = " ".join(cond_match.group(1).lower().split())
    cond_start = cond_match.start()

    # Find where condition ends (usually at comma, semicolon, or deontic modal)
    rest = sent_text[cond_start:]

    # Condition typically ends at comma before main clause
    comma_pos = rest.find(",")
    deontic_pos = DEONTIC_RE.search(rest[len(cond_keyword):])

    if deontic_pos:
        end_pos = len(cond_keyword) + deontic_pos.start()
    elif comma_pos > 5:
        end_pos = comma_pos
    else:
        end_pos = len(rest)

    condition = rest[:end_pos].strip().rstrip(",;:")

    # Remove the condition keyword itself for cleaner formatting
    condition_clean = re.sub(
        r"^(if\s+and\s+only\s+if|only\s+if|except\s+when|"
        r"provided\s+that|in\s+the\s+event\s+that|as\s+long\s+as|"
        r"so\s+long\s+as|in\s+case|if|when|where|whenever|unless|"
        r"provided|before|after|until|once)\s+",
        "", condition, flags=re.IGNORECASE
    ).strip()

    return {
        "keyword": cond_keyword,
        "text": condition_clean if condition_clean else condition,
        "negated": cond_keyword in ("unless", "except when"),
    }


def _parse_causal_condition(sent_text, causal_match, doc_sent=None):
    """Parse a causal/reason condition (because/due to/since ...)."""
    cond_keyword = causal_match.group(1).lower()
    cond_start = causal_match.start()

    # The reason text runs from keyword to end of sentence (or next clause break)
    rest = sent_text[cond_start:]

    # Remove the keyword itself
    reason_text = rest[len(causal_match.group(1)):].strip()

    # Trim at sentence-ending punctuation or clause break
    end_match = re.search(r"[.;]", reason_text)
    if end_match:
        reason_text = reason_text[:end_match.start()].strip()

    # A leading causal PP is commonly followed by the main clause after a
    # comma: ``Due to X, businesses may Y``.  The old parser consumed both
    # clauses, which rendered the main subject and action twice.  Stop at a
    # comma whose following text contains a normative/modal predicate.
    main_clause = re.search(
        r",\s+(?=[A-Za-z][^,.;]{0,180}\b(?:must|shall|may|should|can|"
        r"is required to|are required to|has to|have to|need to|"
        r"requir(?:e|es|ed|ing)|mandat(?:e|es|ed|ing)|"
        r"obligat(?:e|es|ed|ing)|prohibit(?:s|ed|ing)?|"
        r"forbid(?:s|den|ding)?)\b)",
        reason_text,
        flags=re.IGNORECASE,
    )
    if main_clause:
        reason_text = reason_text[:main_clause.start()].strip()

    reason_text = reason_text.rstrip(",;:")

    if len(reason_text) < 5:
        return None

    # ``since`` also introduces temporal noun phrases (``Since 2005``), which
    # are context, not activating clauses. Require an actual predicate when a
    # parsed sentence is available; the regex-only fallback stays conservative.
    if cond_keyword == "since":
        if doc_sent is None:
            return None
        relative_start = sent_text.casefold().find(
            reason_text.casefold(), cond_start + len(causal_match.group(1))
        )
        base = doc_sent[0].idx if len(doc_sent) else doc_sent.start_char
        absolute_start = base + max(relative_start, 0)
        absolute_end = absolute_start + len(reason_text)
        if not any(
                token.pos_ in {"VERB", "AUX"}
                and absolute_start <= token.idx < absolute_end
                for token in doc_sent):
            return None

    return {
        "keyword": cond_keyword,
        "text": reason_text,
        "negated": False,
    }


# Modaalitüüp -> normaliseeritud modaalverb THEN-klauslis (puhas formaalne keel)
_MODAL_VERB = {
    "obligation": "must",
    "prohibition": "must not",
    "permission": "may",
    "recommendation": "should",
    "exemption": "is exempt from",
}
# Action juba sisaldab subjekti + modaali (nt Method 3 ccomp "X must monitor")
_HAS_SUBJ_MODAL_RE = re.compile(
    r"^[A-Z].*?\b(?:must|shall|may|should|"
    r"(?:is|are|was|were)(?:\s+not)?\s+required)\b",
    re.DOTALL,
)

# Action sisaldab subjekti + 'will/would be required' (iter5,
# fresh3 n=52/n=56) -- kontingent-tulevik, renderdakse verbatim.
_HAS_SUBJ_FUTURE_REQUIRED_RE = re.compile(
    r"^[A-Z].*?\b(?:will|would)\s+be\s+(?:not\s+)?required\b",
    re.DOTALL,
)


def _clean_action(action):
    """Puhasta tegevus ilma semantilist sisu pikkuse tõttu kärpimata."""
    a = str(action).strip().strip(" ,;:.")
    # NB: EI eemalda 'do not'/'does not' — see pööraks keelu loaks (tähenduse
    # inversioon). Ainult juhtiv infinitiiv/sidesõna.
    a = re.sub(r"^(?:to\s+|that\s+)", "", a, flags=re.IGNORECASE)
    if not re.search(r"\bif\s+not\s+applicable\s*$", a, re.IGNORECASE):
        a = re.sub(r"\s+(?:not\s+applicable|similar)\s*$", "", a,
                   flags=re.IGNORECASE)
    # Tingimuse/erandi eemaldamise järel võib jääda tühi sulupaar
    # või avanev sulg ('comply with EPA's regulations ()', '... exam (').
    a = re.sub(r"\s*\(\s*\)?$", "", a)
    # iter9 fixL3: rippuv loetelu-sidend lopus ('... to help clean up,
    # including:' / '... including') -- loetelu on koolon-loendi karbe
    # voi repair-piira jaak, mitte tegevuse osa.
    a = re.sub(r"[\s,;]+(?:including|such as|as follows)[\s,:;]*$", "", a,
               flags=re.IGNORECASE)
    # NB: EI võta enam '[0]' semikooloni järelt — koordineeritud kohustused
    # ('submit X; retain Y; notify Z') tükeldatakse mitmeks reegliks enne
    # build_rule kutset (vt _split_action_clauses). Siin jääb tegevus terveks.
    return a.strip(" ,;:.")


def _list_shared_verb(head_text):
    """Koolon-loendi JAGATUD verb: 'maintain the following records (...):' ->
    'maintain'. AINULT kataforne 'the following <N>' muster (deterministlik):
    'following' pea-nimisõna peab olema verbi otsene objekt — just SEE verb
    jagub loendi-elementidele ('maintain a copy of X'), mitte suvaline viimane
    verb enne koolonit ('...before a tenant is obligated to RENT the property:')."""
    try:
        doc = nlp(head_text)
    except Exception:
        return None
    for t in doc:
        if t.lower_ == "following" and t.head.pos_ in ("NOUN", "PROPN"):
            noun = t.head
            if noun.dep_ in ("dobj", "obj") and noun.head.pos_ == "VERB":
                verb = noun.head
                prt = next((c.text for c in verb.children if c.dep_ == "prt"), "")
                return f"{verb.text} {prt}".strip()
    return None


def _fragment_type(fragment):
    """Semikooloni-fragmendi süntaktiline tüüp:
      'vp'     — modaali taha sobiv verbifraas ('retain copies', 'be tested')
      'clause' — OMA subjektiga täislause ('the plan then becomes enforceable')
                 -> EI sobi modaali taha; kui sisaldab oma modaali, leiab M1
                 selle samast lausest eraldi matchina
      'np'     — nimisõnafraas/partitsiip-fragment ('A copy of each manifest',
                 'the type and quantity ... received') -> vajab jagatud verbi"""
    try:
        doc = nlp(fragment)
    except Exception:
        return "np"
    root = next((t for t in doc if t.dep_ == "ROOT"), None)
    if root is None or root.pos_ not in ("VERB", "AUX"):
        return "np"
    if any(c.dep_ in ("nsubj", "nsubjpass") for c in root.children):
        return "clause"
    if root.tag_ in ("VB", "VBP") or any(c.dep_ in ("aux", "auxpass")
                                         for c in root.children):
        return "vp"
    return "np"                      # paljas VBN/VBG/VBZ-juur ilma subjekti/aux-ita


def _split_action_clauses(action):
    """Tükelda semikooloniga koordineeritud klauslid, mis jagavad subjekti+modaali:
    'submit X; retain Y; and notify Z' -> 3 eraldi tegevust (3 reeglit). Eemalda
    juhtiv sidesõna. Tagasta [action], kui semikoolonit pole.

    Koolon-loend ('keep the following records: A copy of X; A copy of Y') — loendi-
    elemendid on NP-d, jagatud verb jagatakse neile ('keep a copy of X'); pea-klausel
    jääb eraldi reegliks (kannab nt säilitus-tähtaja). Verbita NP-fragment ILMA
    jagatud verbita = praht ('must the number of firms') -> välja."""
    parts = _split_semicolons_top_level(str(action))
    if len(parts) == 1:
        return [action]
    shared_verb = None
    m = re.match(r"(.*?):\s+(.+)$", parts[0], re.DOTALL)
    if m:
        head, first_item = m.group(1).strip(), m.group(2).strip()
        shared_verb = _list_shared_verb(head)
        if shared_verb:
            parts = [head, first_item] + parts[1:]
    out = []
    for i, p in enumerate(parts):
        p = re.sub(r"^(?:and|or|but)\s+", "", p.strip(), flags=re.IGNORECASE).strip()
        if len(p) < MIN_ACTION_LENGTH:
            continue
        if i == 0:
            # Esimene osa = modaali VAHETU komplement (verbi-värav juba läbitud
            # _after_modal_has_verb-is; nt gerund 'responsible for submitting X')
            # või koolon-loendi pea-klausel — ära filtreeri.
            out.append(p)
            continue
        ftype = _fragment_type(p)
        if ftype == "vp":
            out.append(p)
        elif ftype == "np" and shared_verb:
            out.append(f"{shared_verb} {_lc_first(p)}")
        # 'clause' ja NP ilma jagatud verbita -> välja (praht modaali taga)
    return out


_GERUND_RE = re.compile(r"^(\w+ing)\b", re.IGNORECASE)


def _prohibition_clause(action):
    """Grammatiline keelu-klausel. Gerund ('diluting waste') -> 'must not engage
    in diluting waste'; bare-verb ('exceed limit') -> 'must not exceed limit'.
    Eemaldab Method-3 jäägi 'from '."""
    a = re.sub(r"^from\s+", "", action.strip(), flags=re.IGNORECASE)
    a = _lc_first(a)
    if _GERUND_RE.match(a):
        return f"must not engage in {a}"
    return f"must not {a}"


def _subject(agent):
    """Agendist puhas subjekt THEN-klausli jaoks (eemalda 'types of' pealkiri)."""
    if not agent:
        return "the entity"
    a = re.sub(r"^(?:types?|kinds?|sorts?|categor\w+|list)\s+of\s+", "",
               agent.strip(), flags=re.IGNORECASE)
    return a.strip() or "the entity"


def _lc_first(s):
    """Väiketäht action'i algusesse subjekti+modaali järel (v.a. akronüüm)."""
    if s and s[0].isupper() and not s[:3].isupper():
        return s[0].lower() + s[1:]
    return s


def _cap_first(s):
    """Suurtäht lause algusesse (kategooriline standalone-norm). Akronüüm jääb."""
    return s[0].upper() + s[1:] if s and s[0].islower() else s


# ============================================================
# ANNOTATSIOON (lause-kaupa token-tasandi lingvistiline info, rules.sqlite jaoks)
# ============================================================
# Formaalkirjelduse (ℓᵢ,pᵢ,τᵢ,δᵢ,hᵢ,eᵢ) <-> spaCy (lemma_,pos_,tag_,dep_,head,
# ent_type_) kaardistus, kasutaja kinnitatud 16.08.2026. Katab TERVE source_
# sentence tokenid (mitte ainult agent/action span), grupeeritud lause kaupa
# (source_sentence võib katta mitut lauset). head on LAUSE-SISENE indeks
# (0-baasiline selle lause piires), et JSON oleks iseseisvalt loetav ilma
# originaaldoc'ita.
def _serialize_annotation(sents):
    """spaCy lause-Span(id)e loend -> JSON-serialiseeritav lause-kaupa
    token-annotatsioon."""
    out = []
    for sent in sents:
        if sent is None:
            continue
        toks = list(sent)
        if not toks:
            continue
        start = toks[0].i
        out.append({
            "sentence": sent.text,
            "tokens": [
                {
                    "text": t.text,
                    "lemma": t.lemma_,
                    "pos": t.pos_,
                    "tag": t.tag_,
                    "dep": t.dep_,
                    "head": t.head.i - start,
                    "ent_type": t.ent_type_,
                }
                for t in toks
            ],
        })
    return out


# Pinna-modaalid, mida tohib reegli tekstis verbatim kasutada normaliseeritud
# _MODAL_VERB kuju asemel (iteratsioon 1: modaali t6rukus). Teadlikult VALJAS:
# 'can'/'could'/'might' (dunaamilise modaali risk - v6ime vs luba) ja
# eitatud vormid (need kasitleb _prohibition_clause / exemption-haru).
_SURFACE_MODALS = frozenset({
    'must', 'shall', 'should', 'ought to',
    'need to', 'needs to', 'have to', 'has to',
    # iter4: kontingent-need/have ('you may need to clean up') --
    # RULE_EXTRACTOR_MAY_NEED_SURFACE seob need M1-s; siin lubatud
    # verbatim-renderduseks.
    'may need to', 'may needs to', 'may have to', 'may has to',
    # iter5: kontingent-tuleviku kohustus ('you will be required to
    # provide') -- verbatim pinnas RULE_EXTRACTOR_M3_FUTURE_REQUIRED
    # all (fresh3 n=52/n=56).
    'will be required to', 'would be required to',
    'is required to', 'are required to', 'is to', 'are to',
    'is encouraged to', 'are encouraged to', 'is recommended to',
    'are recommended to', 'is recommended', 'are recommended',
    'may',
    'is authorized to', 'are authorized to', 'is eligible to',
    'are eligible to', 'is permitted to', 'are permitted to',
    'is allowed to', 'are allowed to',
})


def _surface_modal(modal_text):
    """Tagasta puhastatud pinna-modaal, kui see on lubatud hulgas, muidu None.

    Lulitatav: RULE_EXTRACTOR_SURFACE_MODAL=0 taastab vana kaitumise
    (alati normaliseeritud _MODAL_VERB) - iteratsioonide A/B-v6rdluseks."""
    import os as _os
    if _os.environ.get('RULE_EXTRACTOR_SURFACE_MODAL', '1') != '1':
        return None
    m = re.sub(r'\s+', ' ', str(modal_text or '').strip().lower())
    if 'not' in m.split() or 'never' in m.split():
        return None
    return m if m in _SURFACE_MODALS else None


def _render_normative_clause(agent, action, modal_type, modal_text):
    """Renderda üks sama normikandja ja modaalsusega tegevusharu."""
    if _HAS_SUBJ_MODAL_RE.match(action):
        return action
    if (os.environ.get("RULE_EXTRACTOR_M3_FUTURE_REQUIRED", "1") == "1"
            and _HAS_SUBJ_FUTURE_REQUIRED_RE.match(action)):
        return action

    subject = _subject(agent)
    mv = _MODAL_VERB.get(modal_type)
    if modal_type == "exemption":
        historical_exemption = re.match(
            r"(was|were)\s+not\s+required(?:\s+to)?\b",
            modal_text, re.IGNORECASE,
        )
        if historical_exemption:
            return (
                f"{subject} {historical_exemption.group(1).lower()} "
                f"not required to {_lc_first(action)}"
            )
        if re.match(r"(?:is|are|was|were)\s+(?:exempt|not\s+subject)",
                    modal_text, re.IGNORECASE):
            be = "are" if modal_text.lower().lstrip().startswith(("are", "were")) else "is"
            # 'not subject to' normaliseeritakse samatähenduslikuks
            # 'exempt from' (polaarsust EI tohi kaotada).
            return f"{subject} {be} exempt from {_lc_first(action)}"
        # Säilita lähteteksti abiverbi arv ('are not required to' mitte
        # alati 'is not required to') — muidu muutub mitmuse subjekt
        # grammatiliselt valeks ('Authorized states is not required...').
        present_exemption = re.match(
            r"(is|are)\s+not\s+required(?:\s+to)?\b",
            modal_text, re.IGNORECASE,
        )
        if present_exemption:
            return (
                f"{subject} {present_exemption.group(1).lower()} "
                f"not required to {_lc_first(action)}"
            )
        # 'need not'/'needs not' renderdatakse verbatim — modaal ise
        # kannab arvu-kokkulangemist ('They need not', 'She needs not'),
        # normaliseeritud 'is not required to' rikuks mitmuse.
        need_not = re.match(r"needs?\s+not\b", modal_text, re.IGNORECASE)
        if need_not:
            return f"{subject} {need_not.group(0).lower()} {_lc_first(action)}"
        return f"{subject} is not required to {_lc_first(action)}"
    # Žanri-trigger (RULE_EXTRACTOR_GENRE_TRIGGERS): nominaliseeritud
    # soovitus / kontraindikatsioon — action on nimisõna-põhine
    # tegevusfraas ja agent tühi ('Annual screening for women over 50' +
    # 'is recommended' -> 'Annual screening for women over 50 is
    # recommended.'). Eitus säilib pinna-modaalis verbatim (modaalsust
    # ei tugevdata). Need modal_text-väärtused tekivad ainult
    # žanri-ekstraktorist, seega lipp OFF korral haru ei rakendu.
    if modal_type in ("recommendation", "prohibition"):
        nominal_genre = re.fullmatch(
            r"(?:is|are)\s+(?:not\s+)?(?:recommended|suggested|advised|"
            r"indicated|contraindicated)",
            str(modal_text or "").strip(), re.IGNORECASE)
        if nominal_genre and not str(agent or "").strip():
            surf_genre = re.sub(r"\s+", " ", str(modal_text).strip().lower())
            return f"{_cap_first(action)} {surf_genre}"
    if modal_type == "prohibition":
        # 'should not'/'ought not' on SOOVITUSLIK eitus, mitte
        # kategooriline keeld -- sailita pinna-modaal (fresh3 n=63:
        # 'should not be characterized' -> 'must not' oli
        # modaalsuse tugevdamine). Tugev keel jaeb must not/shall
        # not/may not perekonnale (_prohibition_clause).
        # Nominaliseeritud tegevuse keeld: 'The use of X is prohibited.'
        # (action on noun.act-fraas, agent implitsiitne).
        # Modal voib kanda ka keelu taiendit ("are prohibited as an
        # allowable cost ...") -- taiend sailitatakse algvormis (mitte
        # lower-case!), seega kasutatakse group(1) muutmata kujul, kui
        # selles on rohkem kui pelk "be prohibited" (iter9 fixO2b).
        nominal_bare = re.match(
            r"\s*((?:is|are|remains?|stays?)\s+prohibited(?:\s+\S.*)?)"
            r"\s*$",
            str(modal_text or ""), re.IGNORECASE)
        if nominal_bare:
            surf_neg_full = nominal_bare.group(1)
            if re.fullmatch(r"(?:is|are|remains?|stays?)\s+prohibited",
                            surf_neg_full, re.IGNORECASE):
                surf_neg_full = surf_neg_full.lower()
            return f"{_cap_first(action)} {surf_neg_full}"
        # iter14 fixS: lipu RULE_EXTRACTOR_ENABLE_SOFT all renderdub
        # "may not" VERBATIM (pehme keeld), mitte "must not"
        # (modaalsuse tugevdamine). Liputa on regex baidiidentne.
        _weak_neg_src = (
            r"\s*(should\s+(?:not|never)|ought\s+not(?:\s+to)?"
            + (r"|may\s+not" if os.environ.get(
               "RULE_EXTRACTOR_ENABLE_SOFT", "0") == "1" else "")
            + r")\s*$")
        weak_neg = re.match(
            _weak_neg_src,
            str(modal_text or ""), re.IGNORECASE)
        if (weak_neg and os.environ.get(
                "RULE_EXTRACTOR_SHOULD_NOT_SURFACE", "1") == "1"):
            surf_neg = re.sub(r"\s+", " ", weak_neg.group(1).lower())
            return f"{subject} {surf_neg} {_lc_first(action)}"
        return f"{subject} {_prohibition_clause(action)}"
    if modal_type == "obligation" and "responsible for" in modal_text.lower():
        return f"{subject} {modal_text.strip().lower()} {_lc_first(action)}"
    historical_requirement = re.match(
        r"(was|were)\s+required(?:\s+to)?\b",
        modal_text, re.IGNORECASE,
    )
    if modal_type == "obligation" and historical_requirement:
        return (
            f"{subject} {historical_requirement.group(1).lower()} "
            f"required to {_lc_first(action)}"
        )
    if modal_type in ("obligation", "permission", "recommendation"):
        surf = _surface_modal(modal_text)
        if surf:
            return f"{subject} {surf} {_lc_first(action)}"
    if mv:
        return f"{subject} {mv} {_lc_first(action)}"
    return action


def _component_words(text):
    """Tagasta komponendi võrdlemiseks väiketähelised sõnad."""
    return set(re.findall(r"[A-Za-z]+(?:['-][A-Za-z]+)?", str(text or "").lower()))


_SUBORD_CUT_RE = re.compile(
    r"\b(?:that|because|since|if|when|whenever|whether|before|after|"
    r"although|though|unless|until|while|so\s+that|in\s+order\s+to)\b",
    re.IGNORECASE)


def _main_clause_words(text):
    """Sõnad ainult põhiklauslist (esimese alamis-sidesõnani).

    Alamklauslis (that/because/whether ...) korduvalt mainitud agent ei tee
    tegevust agendiga samaks fraasiks -- nt coref-asendus 'to ensure that
    <agent> is working' ei tohi reeglit blokeerida."""
    s = str(text or "")
    m = _SUBORD_CUT_RE.search(s)
    return _component_words(s[:m.start()] if m else s)


def _component_has_predicate(text, doc_sent):
    """Kontrolli, kas komponent sisaldab lähteklausest tuvastatavat predikaati.

    Komponentide tekst moodustatakse eri meetodites eri viisil. Seetõttu ei
    parsita seda uuesti, vaid võrreldakse komponendi sõnu juba olemasoleva
    spaCy annotatsiooniga. See väldib olukorda, kus tühi või nimisõnaline
    fragment kirjutatakse näiliselt normatiivse tegevusena välja.
    """
    words = _component_words(text)
    if not words or doc_sent is None:
        return False
    modal_lemmas = {"must", "shall", "should", "may", "can", "could",
                    "might", "would", "will", "need"}
    return any(
        t.pos_ in ("VERB", "AUX")
        and (t.lemma_.lower() not in modal_lemmas or t.pos_ == "VERB")
        and
        (t.lower_ in words or t.lemma_.lower() in words)
        for t in doc_sent
    )


def _validate_rule_components(agent, action, condition, modal_type, doc_sent,
                              modal_text=None):
    """Ühine minimaalne väljundikontroll.

    Meetodid võivad kandidaadi leida, kuid väljundisse lubatakse see alles siis,
    kui tegevus on tegelik verbifraas ning agent ja tegevus ei ole sama fraas.
    Tingimusliku reegli puhul kontrollitakse sama tingimuse kohta. Funktsioon on
    tahtlikult konservatiivne: ebakindel kandidaat jäetakse kõrvale, mitte ei
    renderdata näiliselt korrektse reeglina.
    """
    action = str(action or "").strip()
    if len(action) < 5:
        return False
    # iter17 fix3: tegevus l6peb artikli/possessiivi/'another'-ga
    # ('send a .', 'retain the') -- katkine objekt (page-furniture v6i
    # katkine ekstraktsioon); taielik VP nii ei l6pe.
    if (os.environ.get("RULE_EXTRACTOR_FIX3_BROKEN_OBJ", "1") == "1"
            and re.search(
                r"\s(?:a|an|the|its|his|her|their|our|your|my|another)"
                r"\s*[.!?]?\s*$",
                action, re.IGNORECASE)):
        return False
    # Scraped fragments often end at a continuation marker (``so that``,
    # ``and``, ``or`` or a colon). They are not complete rule components even
    # when a verb is present.
    if re.search(r"(?:\bso\s+that|\band|\bor|\bbut|\bif|\bwhen|:)[\s,;:]*$",
                 action, re.IGNORECASE):
        return False
    has_predicate = _component_has_predicate(action, doc_sent)
    # M3 toetab teadlikult ka nimelist require-konstruktsiooni ('requires a
    # completed application'). See on lubatud ainult selle meetodi signaali
    # korral; muidu ei tohi nimisõnafraas tegevust asendada.
    nominal_m3 = (
        modal_type == "obligation"
        and str(action).lower().split(" ", 1)[0] not in {"must", "shall", "may"}
        and any(re.search(rf"\b{re.escape(verb)}(?:s|ed)?\b",
                          str(doc_sent.text if doc_sent is not None else ""),
                          re.IGNORECASE)
                for verb in ("require", "mandate", "oblige", "obligate"))
    )
    # Nominaliseeritud tegevuse passiivkeeld ('The use of X is prohibited.')
    # -- action on noun.act-fraas, mille predikaat on pinna 'is prohibited'.
    nominal_prohibition = (
        modal_type == "prohibition"
        and bool(re.match(r"\s*(?:is|are|remains?|stays?)\s+prohibited"
                          r"(?:\s+\S.*)?\s*$",
                          str(modal_text or ""), re.IGNORECASE))
    )
    # iter9 fixF: skoop-erandi action on nohue NP ('... reporting
    # requirements'), predikaat on pinna 'is exempt from'.
    nominal_exemption = (
        modal_type == "exemption"
        and bool(re.match(r"\s*(?:is|are|was|were)\s+exempt\s+from\s*$",
                          str(modal_text or ""), re.IGNORECASE))
    )
    # Žanri-trigger (RULE_EXTRACTOR_GENRE_TRIGGERS): nominaliseeritud
    # soovitus/kontraindikatsioon — action on nimisõnafraas, predikaat
    # on pinna 'is (not) recommended/indicated/contraindicated'.
    nominal_genre = (
        modal_type in ("recommendation", "prohibition")
        and not str(agent or "").strip()
        and bool(re.fullmatch(
            r"(?:is|are)\s+(?:not\s+)?(?:recommended|suggested|advised|"
            r"indicated|contraindicated)",
            str(modal_text or "").strip(), re.IGNORECASE))
    )
    if (not has_predicate and not nominal_m3 and not nominal_prohibition
            and not nominal_exemption and not nominal_genre):
        return False

    agent_words = _component_words(agent)
    action_words = _component_words(action)
    # Võrdle agendit ainult tegevuse PÕHIKLAUSLI sõnadega: alamklauslis
    # (to ensure that <agent> is working / because <agent> ...) korduv
    # agent ei ole duplikaat.
    main_action_words = _main_clause_words(action)
    if agent_words and len(agent_words) > 1:
        # Agent kordub tegevuse PREFIKSINA -> tegevus on tegelikult kogu
        # klausel koos subjektiga (duplikaat). Agendi mainimine tegevuse
        # sisemises PP-s ('retain records at the address specified on the
        # training provider application') EI ole duplikaat (iter9).
        agent_seq = " ".join(str(agent or "").casefold().split())
        action_full = str(action or "")
        m_sub = _SUBORD_CUT_RE.search(action_full)
        main_seq = " ".join(
            (action_full[:m_sub.start()] if m_sub else action_full)
            .casefold().split())
        if main_seq.startswith(agent_seq):
            return False

    if condition and condition.get("text"):
        cond_text = str(condition["text"]).strip()
        # iter9 fixK: tasakaalustamata sulgudega tingimus on katkine
        # tsitaat/loetelu-jaak ('(75 - 150 Bq/m 3' ilma lopeta) --
        # alati renderdusviga, mitte kantida edasi.
        if cond_text.count("(") != cond_text.count(")"):
            return False
        if modal_type == "explicit_conditional" and not _component_has_predicate(
                cond_text, doc_sent):
            return False
        # Kaitse olukorra vastu, kus sama tingimus jõuab nii tingimuse kui ka
        # tegevuse väljale. build_rule() eemaldab tavapärase lõpus oleva korduse;
        # siin püüame kinni kogu komponendi kattumise.
        cond_words = _component_words(cond_text)
        cond_norm = " ".join(cond_text.casefold().split())
        action_norm = " ".join(action.casefold().split())
        if ((len(cond_words) >= 4 and cond_words.issubset(action_words))
                or (len(cond_norm) >= 10 and cond_norm in action_norm)):
            return False
    return True


def build_rule(agent, action, condition, modal_type, modal_text, source_sent,
                doc_sent=None, else_action=None, normative_source=None):
    """Koosta lihtne, korrektne IF-THEN reegel loomulikus formaalses keeles.

    Vorming (variant 2): 'IF {tingimus} THEN {subjekt} {modaal} {tegevus}.'
    Ilma kaunistuseta — ei 'entity is', ei 'ELSE non-compliance with'.
    """
    # Production-voos antakse parsitud lause kaasa. Otsene helper/unit-test
    # kutse võib anda ainult lähteklausest; loo siis annotatsioon varuteena,
    # et komponentide kontroll ja ELSE-renderdus ei sõltuks kutsuja sisemisest
    # parseriseisust.
    if doc_sent is None and source_sent:
        fallback_doc = nlp(str(source_sent))
        doc_sent = next(iter(fallback_doc.sents), fallback_doc[:])
    action = _clean_action(action)
    if not action or len(action) < 5:
        return None
    # Dubleeritud tingimuse saba ('...because <sama tingimus>') tuleb
    # kärpida ENNE komponentide valideerimist -- muidu lükatakse hea reegel
    # tagasi cond⊆action kattuvuse tõttu.
    cond_text = ""
    negated = False
    if condition and condition.get("text"):
        cond_text = condition["text"].strip().rstrip(" ,;:.")
        negated = bool(condition.get("negated"))
        action = _cut_duplicated_condition_tail(action, cond_text)
    if not _validate_rule_components(agent, action, condition, modal_type,
                                     doc_sent, modal_text=modal_text):
        # iter16 fixU3: fixU-fronted-scope'iga reegel kukkus valideerimises
        # (nt scope-tekst kordub tegevuses voi tasakaalustamata sulg
        # lahte-fragmendis) -- fixU ei tohi reeglit KAOTADA: lange tagasi
        # kategoorilisele (fixU-eelsele) kujule.
        if (condition is not None and condition.get("fixu")
                and os.environ.get("RULE_EXTRACTOR_FIXU_FALLBACK", "1") == "1"):
            if not _validate_rule_components(agent, action, None, modal_type,
                                             doc_sent, modal_text=modal_text):
                return None
            condition = None
            cond_text = ""
            negated = False
        else:
            return None
    else_action = _clean_action(else_action) if else_action else None
    if else_action and len(else_action) < 5:
        else_action = None

    # THEN-osa (deontiline klausel): subjekt + modaalverb + tegevus.
    then_part = _render_normative_clause(agent, action, modal_type, modal_text)

    # Modaali sisaldav ELSE on iseseisev normiklausel, mille agenti/modaalsust
    # ei tohi põhiharust vaikimisi pärida. Modaali puudumisel on ELSE sama normi
    # elliptiline jätk ja jagab põhiharu normikandjat ning normatiivset tüüpi.
    else_inherits_normativity = None
    else_part = None
    if else_action:
        else_has_own_modal = bool(DEONTIC_RE.search(else_action))
        else_inherits_normativity = not else_has_own_modal
        else_part = (else_action if else_has_own_modal else
                     _render_normative_clause(agent, else_action, modal_type, modal_text))

    # TINGIMUSLIK vs KATEGOORILINE norm.
    # Kategoorilisel (tingimuseta) EI panda võltsi 'IF applicable' — see oli
    # sisutühi kohatäide. Kirjuta standalone deontiline lause; condition=None
    # (= kehtib alati). Resoneerimiskiht annab olukorra/eesmärgi PÄRINGUS,
    # mitte salvestatud tingimusena. Vt 'categorical' väli.
    categorical = not bool(cond_text)
    if categorical:
        rule_text = _cap_first(then_part).rstrip(".") + "."
    elif (condition.get("scope")
            and os.environ.get("RULE_EXTRACTOR_SCOPE_PREFIX", "1") == "1"):
        # Kohaldamis-/ajaline ulatus ('Within required timeframes',
        # 'In that event', 'As of 1996') pole aktiveerimistingimus -
        # renderda lause-eelse ulatusfraasina (verbatim), mitte
        # IF/THEN-raamis ('IF Within required timeframes THEN' on vale).
        rule_text = f"{_cap_first(cond_text)}, {_lc_first(then_part)}."
        if else_part:
            rule_text = rule_text[:-1] + f" ELSE {else_part}."
    else:
        condition_keyword = str(condition.get("keyword") or "").lower()
        temporal_keywords = {"before", "after", "until", "once"}
        rendered_condition = cond_text
        # kimi-fixKW1 (valvur RULE_EXTRACTOR_TEMPORAL_KEYWORD_DEDUP=0
        # ennistab): ära lisa ajavõtmesõna ette, kui tingimustekst sisaldab
        # seda juba eraldi sõnana -- 'before' + '30 days before you close'
        # andis 'IF before 30 days before you close' (vt juhtum 10760).
        # Võtmesõna puudumisel ('we will stamp ...' + 'before') lisatakse
        # see endiselt.
        keyword_dedup = (
            os.environ.get("RULE_EXTRACTOR_TEMPORAL_KEYWORD_DEDUP", "1")
            == "1")
        keyword_already_present = bool(re.search(
            rf"\b{re.escape(condition_keyword)}\b", cond_text,
            re.IGNORECASE)) if condition_keyword else False
        if (condition_keyword in temporal_keywords
                and not cond_text.casefold().startswith(
                    condition_keyword + " ")
                and not (keyword_dedup and keyword_already_present)):
            rendered_condition = f"{condition_keyword} {cond_text}"
        if_part = (
            f"NOT ({rendered_condition})" if negated
            else rendered_condition
        )
        rule_text = f"IF {if_part} THEN {then_part}."
        if else_part:
            rule_text = rule_text[:-1] + f" ELSE {else_part}."

    return {
        "rule_text": rule_text,
        "agent": agent,
        "action": action,
        "condition": cond_text or None,
        "condition_keyword": condition["keyword"] if condition else None,
        "categorical": categorical,
        "modal": modal_text,
        "modal_type": modal_type,
        "else_action": else_action,
        "else_condition_negated": bool(else_action),
        "else_inherits_normativity": else_inherits_normativity,
        "normative_source": normative_source or None,
        "source_sentence": source_sent,
        "annotation": json.dumps(_serialize_annotation([doc_sent] if doc_sent is not None else []),
                                  ensure_ascii=False),
    }


def _span_has_verb(doc_sent, rel_start, rel_end):
    """Kas lause antud char-vahemikus (suhtelised lause-alguse offsetid) on verb?
    Klausli-kontroll: tingimus JA tegevus peavad olema verbiga klauslid, mitte
    nimisõna-/fragment-hunnik (nt 'to a great extent, and other factors')."""
    base = doc_sent.start_char
    for t in doc_sent:
        off = t.idx - base
        if rel_start <= off < rel_end and (
                t.pos_ in ("VERB", "AUX")
                or t.tag_ in ("VBG", "VBN", "VBZ", "VBP", "VBD")):
            return True
    return False


# Method 5c: ELSE/fallback (PassA vorm IF..THEN..ELSE). Marker peab algama
# kirjavahemärgiga eraldatud uue klausli alguses. Nii ei muutu ELSE-ks fraasid
# 'licensed or otherwise authorized', 'someone else' ega 'would otherwise apply'.
_ELSE_RE = re.compile(
    r"(?P<delimiter>[;:,])\s*(?P<marker>otherwise|or\s+else|else)\b"
    r"\s*[,;:]?\s+",
    re.IGNORECASE,
)


def _split_else(action):
    """Eralda tegevusest eksplitsiitne ELSE-fallback ('do X otherwise do Y').
    Tagasta (then_action, else_action|None). Mõlemad pooled peavad olema verbiga
    tegevusklauslid; mitmetähenduslik fraas jäetakse puutumata."""
    for m in _ELSE_RE.finditer(str(action)):
        then_action = action[:m.start()].strip(" ,;:.")
        else_action = action[m.end():].strip(" ,;:.")
        if len(then_action) < 5 or len(else_action) < 5:
            continue
        if (_fragment_type(then_action) in ("vp", "clause")
                and _fragment_type(else_action) in ("vp", "clause")):
            return then_action, else_action
    return action, None


def _explicit_if_is_conditional(sent, match):
    """Kontrolli, et regexi leitud ``if`` on süntaktiline tingimusmarker."""
    if_token = next(
        (t for t in sent
         if t.lower_ == "if"
         and sent.start_char + match.start() <= t.idx
         < sent.start_char + match.end()),
        None,
    )
    if if_token is None:
        return False
    if if_token.dep_ != "mark" or if_token.head.dep_ != "advcl":
        return False
    # Tingimus peab rippuma põhiklausli küljes. Näiteks ``I know if X``
    # võib spaCy-s saada samuti advcl-märgendi, kuid selle pea kuulub ccomp-i,
    # mitte lause põhiverbi juurde.
    parent = if_token.head.head
    if parent.dep_ in {"ROOT", "conj"}:
        return True
    # ELSE-haruga lauses võib THEN-klausel olla spaCy jaoks ccomp, sest
    # parser valib hilisema alternatiivse verbi lause juureks.
    return (parent.dep_ == "ccomp"
            and bool(re.search(r"\b(?:otherwise|or\s+else|else)\b",
                               match.group(2), re.IGNORECASE)))


def _explicit_action_is_normative(action, sent):
    """M2 minimaalne normatiivse tegevuse värav.

    IF-THEN kuju üksi ei tee lausest normi: ``if X, then EPA would consider Y``
    on kirjeldav otsustuslause. Lubame modaali/normatiivse signaali või selge
    subjektita imperatiivi; ülejäänud juhud jäävad konservatiivselt välja.
    """
    if re.search(
            r"\b(?:a|an|the|of|to|for|with|from|by|and|or)"
            r"[.?!\"'”’]*\s*$",
            action, re.IGNORECASE):
        return False
    if re.search(
            r"\b(?:must|shall|should|may\s+not|is\s+required|are\s+required|"
            r"is\s+permitted|are\s+permitted|prohibited|forbidden)\b",
            action, re.IGNORECASE):
        return True
    if re.search(r"\b(?:would|could|might|will)\b", action, re.IGNORECASE):
        return False
    # Parse the THEN span as its own clause. Looking for any subjectless VB in
    # the whole sentence mistakes purpose/xcomp verbs (``to reduce``, ``let
    # you set``) for imperatives even when the THEN clause is descriptive.
    try:
        action_doc = nlp(action)
        action_sent = next(action_doc.sents, None)
    except Exception:
        action_sent = None
    return action_sent is not None and _imperative_root(action_sent) is not None


def _modal_has_hypothetical_aux(modal_token):
    """Return True when a matched deontic phrase is scoped by might/could/would."""
    if modal_token is None:
        return False
    nodes = {modal_token}
    if modal_token.head is not modal_token:
        nodes.add(modal_token.head)
    return any(
        child.dep_ == "aux" and child.lemma_.lower() in {"might", "could", "would"}
        for node in nodes for child in node.children
    )


def _need_has_descriptive_future(modal_text, modal_token, doc_sent):
    """Whether ``will need to`` predicts an outcome for a non-actor subject."""
    if modal_token is None or "need" not in modal_text.lower():
        return False
    head = _modal_head_verb(doc_sent, modal_token.idx)
    if head is None or not any(
            child.dep_ == "aux" and child.lemma_.lower() == "will"
            for child in head.children):
        return False
    subject = _modal_subject_token(doc_sent, modal_token.idx)
    if subject is None:
        return True
    head = subject.lemma_.lower()
    actor_capable = (
        any(_synset_is_agentive(synset)
            for synset in _wn.synsets(head, pos="n"))
        or head in {
            "application", "document", "facility", "form", "notice",
            "plan", "program", "record", "report", "source", "system",
        }
        or subject.ent_type_ in {"ORG", "PERSON", "NORP", "GPE"}
    )
    return not actor_capable


_EXPLICIT_DEONTIC_IN_ACTION_RE = re.compile(
    r"\b(?:must|shall|should|may(?:\s+not)?|can|need\s+to|"
    r"is\s+required\s+to|are\s+required\s+to|"
    r"requires?|mandates?|obligates?|compels?|"
    r"prohibits?|forbids?|bans?|bars?|"
    r"is\s+exempt\s+from|are\s+exempt\s+from)\b",
    re.IGNORECASE,
)


def _explicit_action_is_navigation(action):
    """Reject M2 page/help instructions that are not domain norms."""
    if re.search(r"https?://|\bwww\.", action, re.IGNORECASE):
        return True
    return bool(re.search(
        r"\b(?:please\s+)?(?:refer|visit|contact|find|see|read|access|"
        r"download)\b.*\b(?:page|website|site|web|email|staff|helpline|"
        r"information|link)\b",
        action, re.IGNORECASE,
    ))


def _explicit_action_agent(sent, start_char, end_char):
    """Return the grammatical subject expressed inside the THEN clause."""
    absolute_start = sent.start_char + start_char
    absolute_end = sent.start_char + end_char
    candidates = []
    for token in sent:
        if not (absolute_start <= token.idx < absolute_end):
            continue
        if token.pos_ not in {"VERB", "AUX"}:
            continue
        for child in token.children:
            if (child.dep_ in {"nsubj", "nsubjpass"}
                    and absolute_start <= child.idx < absolute_end):
                candidates.append((token.dep_ != "ROOT", token.i, child))
    if not candidates:
        return ""
    subject = min(candidates, key=lambda item: (item[0], item[1]))[2]
    return _sanitize_agent(_np_of_subject(subject, sent))


def _dependency_explicit_condition_spans(sent, match):
    """Resolve an explicit ``if`` construction from dependency subtrees.

    The regular expression deliberately finds a cheap candidate, but a comma
    is not a reliable clause boundary: commas can separate coordinated nouns
    inside the condition (``fraud, waste, abuse``).  When spaCy provides the
    expected ``mark -> advcl`` relation, use the conditional subtree and the
    sentence root to recover the complete condition and action spans.
    """
    absolute_start = sent.start_char + match.start()
    absolute_end = sent.start_char + match.end()
    if_token = next(
        (token for token in sent
         if token.lower_ == "if"
         and absolute_start <= token.idx < absolute_end),
        None,
    )
    if (if_token is None or if_token.dep_ != "mark"
            or if_token.head.dep_ != "advcl"):
        return None

    condition_root = if_token.head
    action_root = sent.root
    if action_root is condition_root or action_root.dep_ not in {
            "ROOT", "conj", "ccomp", "parataxis",
    }:
        return None

    condition_nodes = {
        token for token in condition_root.subtree
        if token.i != if_token.i
    }
    action_nodes = {
        token for token in action_root.subtree
        if token.i not in {node.i for node in condition_nodes}
        and token.i != if_token.i
    }
    if not condition_nodes or not action_nodes:
        return None

    condition_tokens = sorted(condition_nodes, key=lambda token: token.i)
    action_tokens = sorted(action_nodes, key=lambda token: token.i)
    condition_start = condition_tokens[0].idx - sent.start_char
    condition_end = (
        condition_tokens[-1].idx + len(condition_tokens[-1].text)
        - sent.start_char
    )
    action_start = action_tokens[0].idx - sent.start_char
    action_end = (
        action_tokens[-1].idx + len(action_tokens[-1].text)
        - sent.start_char
    )
    condition = _span_text(condition_tokens).strip(" ,;:.!?\"'")
    action = _span_text(action_tokens).strip(" ,;:.!?\"'")
    action = re.sub(r"^then\s+", "", action, flags=re.IGNORECASE).strip()
    if (len(condition) < 5 or len(action) < 5
            or not _span_has_verb(sent, condition_start, condition_end)
            or not _span_has_verb(sent, action_start, action_end)):
        return None
    return {
        "condition": condition,
        "action": action,
        "condition_start": condition_start,
        "condition_end": condition_end,
        "action_start": action_start,
        "action_end": action_end,
    }



# ------------------------------------------------------------------
# Lahendamata tingimuslause-kandidaatide spetsiaalklass
# (tingimus_teisend-rinne). Vaikimisi kaob värava tagasilükatud
# IF-THEN/M4-kandidaat jäljetult. Valvuriga
# RULE_EXTRACTOR_EMIT_UNRESOLVED_COND=1 kandidaat säilitatakse klassis
# 'conditional_unresolved' koos gate-koodi ja eestikeelse kommentaariga.
# rule_text on parimal projektsioonil EALDATAV kandidaat, mitte
# sertifitseeritud reegel.
# ------------------------------------------------------------------
UNRESOLVED_COND_GATES = {
    "lyhike_pool": "Tingimus või tegevus on alla 5 märgi (fragment).",
    "jatku_orphan": ("Tegevus algab 'and/or/but' — tõenäoline "
                     "koordinatsiooni-jätk, mitte iseseisev tingimusreegel."),
    "if_mitte_tingimuslik": ("'If' ei ole siin tingimusmarker "
                             "(nt 'to determine if ...' = 'kas')."),
    "verb_puudub": ("Tingimusel või tegevusel puudub verb — tõenäoliselt "
                    "pealkiri või fragment, mitte klausel."),
    "komponent_valideerimata": ("Komponendi valideerimine ebaõnnestus "
                                "(agent/tingimus ei vasta nõuetele)."),
    "tegevus_mitte_normatiivne": "Then-pool ei ole normatiivne tegevus.",
    "deontiline_M1": ("Tegevuses on deontiline modaal — reegel kuulub "
                      "M1-le, kuid M1 seda lauset ei lahendanud."),
    "navigatsioon": "Tegevus on veebinavigatsioon või metatekst.",
    "else_predikaadita": "ELSE-harul puudub predikaat.",
    "mura": "Üldine mürafilter lükkas kandidaadi tagasi.",
    "modalne_pealause_M1": ("Pealauses on deontiline modaal — kuulub "
                            "M1-le (duplikaadi vältimine), kuid M1 ei "
                            "lahendanud."),
    "imperatiiv_puudub": ("Pealauses pole imperatiivi ega modaali — "
                          "tingimuslik juhis pole normatiivselt "
                          "tuvastatav."),
    "mitte_normatiivne_juur": ("Peaverb on mitte-normatiivne "
                               "(tervitus/navigatsioon/infolink)."),
    "veebivormi_prompt": "Veebivormi välja-prompt, mitte norm.",
    "mitte_normatiivne_tegevus": ("Tegevus on indikatiivne kirjeldus "
                                  "või vormiväli, mitte normatiivne "
                                  "juhis."),
    "modaal_tegevuses": ("Tegevustekstis on modaal — duplikaadi "
                         "vältimine M1-ga; M1 ei lahendanud."),
}


def _record_unresolved_conditional(rejected, gate, condition, action,
                                   agent, sent, keyword, origin):
    """Salvesta värava tagasilükatud tingimuslause-kandidaat."""
    if rejected is None:
        return
    rejected.append({
        "rule_text": f"IF {condition} THEN {action}".strip(),
        "agent": agent or "",
        "action": action,
        "condition": condition,
        "condition_keyword": keyword,
        "categorical": False,
        "modal": "",
        "modal_type": "conditional_unresolved",
        "else_action": None,
        "source_sentence": sent.text,
        "annotation": json.dumps(_serialize_annotation([sent]),
                                 ensure_ascii=False),
        "unresolved_gate": gate,
        "unresolved_origin": origin,
        "review_comment": UNRESOLVED_COND_GATES.get(gate, gate),
    })


def extract_explicit_conditionals(text, doc=None, rejected=None):
    """Extract rules from explicit IF...THEN patterns in source text.

    Töötleb LAUSE KAUPA (spaCy doc.sents): nii ei saa tingimus ületada lause-piiri.
    MÕLEMAD pooled (tingimus + tegevus) peavad olema verbiga klauslid — vastasel
    juhul on tegu pealkirja/fragmendiga, mitte päris reegliga.
    """
    rules = []
    if doc is None:
        doc = nlp(text)
    _fronted_seen = set()                       # iter23 fixIC2 dedupe
    for sent in doc.sents:
        sent_text = sent.text
        matches = list(EXPLICIT_IF_THEN_EXPLICIT.finditer(sent_text))
        occupied = [(m.start(), m.end()) for m in matches]
        for fallback in EXPLICIT_IF_THEN.finditer(sent_text):
            if not any(start < fallback.end() and fallback.start() < end
                       for start, end in occupied):
                matches.append(fallback)
        for match in sorted(matches, key=lambda item: item.start()):
            condition = match.group(1).strip(" ,;:")
            action = match.group(2).strip(" ,;:")
            dependency_spans = _dependency_explicit_condition_spans(
                sent, match)
            if dependency_spans is not None:
                condition = dependency_spans["condition"]
                action = dependency_spans["action"]
                condition_start = dependency_spans["condition_start"]
                condition_end = dependency_spans["condition_end"]
                action_start = dependency_spans["action_start"]
                action_end = dependency_spans["action_end"]
            else:
                condition_start = match.start(1)
                condition_end = match.end(1)
                action_start = match.start(2)
                action_end = match.end(2)
            if len(condition) < 5 or len(action) < 5:
                _record_unresolved_conditional(rejected, "lyhike_pool", condition, action, None, sent, "if", "M2")
                continue
            # A comma followed by a coordinated predicate can be the tail of
            # an already detected modal rule (``must A if X, and B``), not a
            # new IF rule. Reject the orphaned continuation rather than
            # emitting a rule with no agent or modal force.
            if re.match(r"^(?:and|or|but)\b", action, re.IGNORECASE):
                _record_unresolved_conditional(rejected, "jatku_orphan", condition, action, None, sent, "if", "M2")
                continue
            if not _explicit_if_is_conditional(sent, match):
                _record_unresolved_conditional(rejected, "if_mitte_tingimuslik", condition, action, None, sent, "if", "M2")
                continue
            # Klausli-värav: mõlemad pooled vajavad verbi (mitte fragment/pealkiri)
            if not (_span_has_verb(sent, condition_start, condition_end)
                    and _span_has_verb(sent, action_start, action_end)):
                _record_unresolved_conditional(rejected, "verb_puudub", condition, action, None, sent, "if", "M2")
                continue
            # Do not cut either span at an arbitrary character position.
            # Long instructions commonly contain citations, parentheses and
            # coordinated actions; character slicing creates malformed rules.

            then_action, else_action = _split_else(action)   # Method 5c
            action = then_action or action
            agent = _explicit_action_agent(
                sent, action_start, action_end)
            if not _validate_rule_components(
                    agent, action, {"text": condition},
                    "explicit_conditional", sent):
                _record_unresolved_conditional(rejected, "komponent_valideerimata", condition, action, agent, sent, "if", "M2")
                continue
            if not _explicit_action_is_normative(action, sent):
                _record_unresolved_conditional(rejected, "tegevus_mitte_normatiivne", condition, action, agent, sent, "if", "M2")
                continue
            # A modal action belongs to M1. Keeping it in M2 creates a second
            # rule with modal_type=explicit_conditional and frequently loses
            # the modal force or duplicates the condition.
            if _EXPLICIT_DEONTIC_IN_ACTION_RE.search(action):
                _record_unresolved_conditional(rejected, "deontiline_M1", condition, action, agent, sent, "if", "M2")
                continue
            if _explicit_action_is_navigation(action):
                _record_unresolved_conditional(rejected, "navigatsioon", condition, action, agent, sent, "if", "M2")
                continue
            if else_action and not _component_has_predicate(else_action, sent):
                _record_unresolved_conditional(rejected, "else_predikaadita", condition, action, agent, sent, "if", "M2")
                continue
            rule_text = f"IF {condition} THEN {action}"
            if else_action:
                rule_text += f" ELSE {else_action}"
            # Filter noise (madal action-lävi: klausli-verbi-kontroll juba tehtud)
            if is_noise(sent.text, "", action, min_action_len=6):
                _record_unresolved_conditional(rejected, "mura", condition, action, agent, sent, "if", "M2")
                continue
            rules.append({
                "rule_text": rule_text,
                "agent": agent,
                "action": action,
                "condition": condition,
                "condition_keyword": "if",
                "categorical": False,            # alati tingimuslik (eksplitsiitne IF...THEN)
                "modal": "",
                "modal_type": "explicit_conditional",
                "else_action": else_action,
                "source_sentence": sent.text,
                "annotation": json.dumps(_serialize_annotation([sent]), ensure_ascii=False),
            })
        # iter23 fixIC2: frontitud tingimus + imperatiivne pealause
        # ('When hiring an irrigation professional, make sure ...').
        # Regex-tee (EXPLICIT_IF_THEN) püüab ainult ','/';'-ga 'if'-markereid
        # ja M4 jätab pre-posed klausli M2-le -> need lausestused langesid
        # mõlema vahel. Süntaktiline tee: pre-posed advcl, mille marker on
        # mark VÕI ekslikult advmod'na kinnitunud sidesõna, ja mille
        # pea-klausel on (modaalita) imperatiiv -- modaaliga pealause
        # kuulub M1-le. 'if' kaasatakse ainult siis, kui regex-tee lauset
        # ei sobinanud (nt kriipsu-/koolon-eraldus: 'If X - act quickly').
        # Valvur RULE_EXTRACTOR_FRONTED_COND=0.
        if os.environ.get("RULE_EXTRACTOR_FRONTED_COND", "1") == "1":
            _first = next((t for t in sent if t.pos_ != "PUNCT"), None)
            _wh_start = (_first is not None and _first.lemma_.lower()
                         in {"what", "how", "why", "who", "which", "whose"})
            for tok in sent:
                if tok.dep_ != "advcl" or _wh_start:
                    continue                     # wh-algus: pealkiri/küsimus
                marker = next(
                    (c for c in tok.children
                     if c.dep_ == "mark"
                     and c.lemma_.lower() in _FRONTED_COND_MARKS), None)
                if marker is None:
                    marker = next(
                        (c for c in tok.children
                         if c.dep_ == "advmod"
                         and c.lemma_.lower()
                         in _FRONTED_COND_ADVMOD_MARKS), None)
                if marker is None and not matches:
                    marker = next(
                        (c for c in tok.children
                         if c.dep_ == "mark" and c.lemma_.lower() == "if"),
                        None)
                if marker is None or tok.i > tok.head.i:
                    continue                     # postposed -> Method 4
                marker_keyword = marker.lemma_.lower()
                cond_toks = sorted(_conditional_subtree(tok),
                                   key=lambda x: x.i)
                cond_ids = set(t.i for t in cond_toks)
                action_head = _m4_action_anchor(tok.head, tok)
                act_toks = sorted(
                    (t for t in action_head.subtree if t.i not in cond_ids),
                    key=lambda x: x.i)
                # Modaalne pealause kuulub M1-le (sama jaotus nagu M4-l).
                # iter23 fixIC8: alistatud sabaklausli modaal ei blokeeri.
                _md_block = (
                    _m4_main_clause_modal(action_head, act_toks)
                    if os.environ.get("RULE_EXTRACTOR_M4_MAIN_MD", "1") == "1"
                    else any(t.tag_ == "MD" for t in act_toks))
                if _md_block:
                    continue
                if not (_toks_have_verb(
                        [t for t in cond_toks if t.i != marker.i])
                        and _toks_have_verb(act_toks)):
                    continue                     # mõlemad pooled klauslid
                if not _m4_is_imperative_predicate(action_head):
                    continue
                if action_head.lemma_.lower() in _M4_NON_NORMATIVE_ROOTS:
                    continue
                action_toks = _projected_clause_tokens(
                    action_head, excluded=cond_ids,
                    min_i=cond_toks[-1].i + 1)
                action_toks = list({
                    token.i: token
                    for token in action_toks + _m4_action_tail_tokens(
                        action_head, tok)
                }.values())
                action = _selected_span_text(action_toks).strip(" ,;:.!?")
                # Komponendi tekst on alati markerita; ajaline marker
                # renderdub IF-osa algusesse (vt allpool).
                cond_right = cond_toks[-1].idx + len(cond_toks[-1].text)
                condition = text[marker.idx + len(marker.text):
                                 cond_right].strip(" ,;:.!?")
                condition = re.sub(r",\s*(?:and|or)\s*$", "", condition,
                                   flags=re.IGNORECASE).strip(" ,;:.!?")
                if len(condition) < 5 or len(action) < 5:
                    _record_unresolved_conditional(rejected, "lyhike_pool", condition, action, None, sent, marker_keyword, "M2s")
                    continue
                if _is_form_field_prompt(sent.text, sent, action_head,
                                         action):
                    _record_unresolved_conditional(rejected, "veebivormi_prompt", condition, action, None, sent, marker_keyword, "M2s")
                    continue
                if _M4_NON_NORMATIVE_ACTION_RE.search(action):
                    _record_unresolved_conditional(rejected, "mitte_normatiivne_tegevus", condition, action, None, sent, marker_keyword, "M2s")
                    continue
                key = (condition.lower(), action.lower())
                if key in _fronted_seen:
                    continue
                _fronted_seen.add(key)
                if not _validate_rule_components(
                        "", action, {"text": condition},
                        "explicit_conditional", sent):
                    _record_unresolved_conditional(rejected, "komponent_valideerimata", condition, action, None, sent, marker_keyword, "M2s")
                    continue
                if is_noise(sent.text, "", action, min_action_len=6):
                    _record_unresolved_conditional(rejected, "mura", condition, action, None, sent, marker_keyword, "M2s")
                    continue
                then_action, else_action = _split_else(action)   # Method 5c
                action = then_action or action
                # Tegevus renderdatakse VERBATIM imperatiivina (ilma M5-
                # signaali normaliseerimiseta) -- 'you must not' agent/modaal
                # tõi verifikaatoris agent_hallucinated/modal_force_risk
                # lipud, verbatim-kuju säilitab allika jõu puutumatult.
                if (marker_keyword in _FRONTED_TEMPORAL_MARKS
                        and not condition.casefold().startswith(
                            marker_keyword + " ")):
                    rule_condition = f"{marker_keyword} {condition}"
                else:
                    rule_condition = condition
                rule_text = f"IF {rule_condition} THEN {action}"
                if else_action:
                    rule_text += f" ELSE {else_action}"
                rules.append({
                    "rule_text": rule_text,
                    "agent": "",
                    "action": action,
                    "condition": condition,
                    "condition_keyword": marker_keyword,
                    "categorical": False,
                    "modal": "",
                    "modal_type": "explicit_conditional",
                    "else_action": else_action,
                    "source_sentence": sent.text,
                    "annotation": json.dumps(_serialize_annotation([sent]), ensure_ascii=False),
                })
    return rules


# Tagantjärele tingimuse markerid (post-posed 'Y if/when X'). AINULT POSITIIVSED:
# 'unless' = 'if NOT' -> tingimuse loogika pööraks ('do not enter unless authorized'
# = 'if NOT authorized, do not enter'). Negatsiooni korralik käsitlus on eraldi töö;
# vale reegli vältimiseks 'unless' praegu välja.
_POSTPOSED_COND_MARKS = {"if", "when", "once", "whenever"}
# iter23 fixIC1/fixIC2: spaCy trf kinnitab tingimus-sidesõnad gerundium- või
# redutseeritud advcl pea küljes sageli advmod'na, mitte mark'ina
# ('When hiring a professional, do X' / 'do X when developing Y').
# Lemma-põhine tuvastus laiendatakse advmod-laste üle (valvuritega).
_POSTPOSED_ADVMOD_COND_MARKS = {"when", "whenever", "where", "once"}
# iter23 fixIC3: tagantjärele AJALINE tingimus ('... after you complete
# cleanup' / '... BEFORE you need forecasts') — positiivne marker, ei pööra
# tingimusloogikat (vrd 'unless', mis jääb teadlikult välja). Renderduseks
# säilitatakse marker IF-osas (sama kokkulepe nagu build_rule
# temporal_keywords), komponendi tekst jääb markerita.
_POSTPOSED_TEMPORAL_MARKS = {"after", "before", "until"}
_FRONTED_COND_MARKS = {"when", "whenever", "where", "once", "while",
                       "after", "before", "until"}
_FRONTED_COND_ADVMOD_MARKS = {"when", "whenever", "where", "once", "while"}
# Ajalised markerid säilitavad markeri tingimus-tekstis ('IF after you leave
# ... THEN ...') — sama kokkulepe nagu build_rule temporal_keywords.
_FRONTED_TEMPORAL_MARKS = {"after", "before", "until", "once"}
_M4_NON_NORMATIVE_ROOTS = {
    "welcome", "learn", "discover", "search", "explore", "visit", "imagine",
}
_M4_NON_NORMATIVE_ACTION_RE = re.compile(
    r"^(?:then\s+)?(?:there\s+(?:is|are)|this\s+(?:includes|describes|means)|"
    r"note\s+that|please\b|(?:state|name|email|address|city|zip\s+code)\s+please\b|"
    r"optional\s*:|phone\s+number\b|"
    r"the\s+(?:costs?|results?|fees?|periods?)\b)",
    re.IGNORECASE,
)
_M4_FORM_FIELD_PROMPT_RE = re.compile(
    r"\b(?:enter|select|choose|type|specify|provide)\b[^.!?]{0,80}\b"
    r"(?:address|city|state|zip|postal|phone|email|location|name|question|"
    r"facility|organization)\b",
    re.IGNORECASE,
)


def _is_form_field_prompt(sent_text, sent, root, action):
    """Reject web-form labels, while leaving domain instructions available."""
    prefix = sent_text[:root.idx - sent.start_char].strip()
    if not re.search(r"\bplease\s*$", prefix, re.IGNORECASE):
        return False
    return bool(_M4_FORM_FIELD_PROMPT_RE.search(action))


def _toks_have_verb(toks):
    """Kas token-loendis on (mis tahes) verb/aux? Klausli-kontroll."""
    return any(t.pos_ in ("VERB", "AUX")
               or t.tag_ in ("VBG", "VBN", "VBZ", "VBP", "VBD", "VB") for t in toks)


def _conditional_subtree(root):
    """Tagasta tingimusklausel ilma peaverbi järel oleva imperatiivse konjunktsioonita.

    spaCy võib analüüsida vormi ``if X happens, and do Y`` nii, et ``do Y``
    kinnitub tingimuse verbile. Selline konjunktsioon kuulub tegevuse järgmisse
    harusse, mitte tingimusse. Elliptilised finiitsed konjunktid, näiteks
    ``is unconscious, has trouble breathing`` jäävad tingimusse alles.
    """
    excluded = set()
    subtree = list(root.subtree)
    sentence_tokens = list(root.sent)
    for child in root.children:
        if child.dep_ != "conj" or child.tag_ != "VB":
            continue
        if not any(grand.dep_ in ("nsubj", "nsubjpass")
                   for grand in child.children):
            # A comma-separated bare VB after a condition is normally a new
            # imperative branch (``if X, and retain Y``). Without a separator,
            # a shared-subject coordination such as ``are ... and need ...``
            # belongs to the condition. Finite forms such as ``has`` are kept
            # even when they are analysed as subjectless conjuncts.
            separated = any(
                token.dep_ == "punct"
                and token.text in {",", ";", ":"}
                and root.i < token.i < child.i
                for token in subtree
            )
            if separated:
                excluded.update(t.i for t in child.subtree)
    tokens = [t for t in root.subtree if t.i not in excluded]
    # spaCy may attach an ellipted finite conjunct from the condition to the
    # main action instead of to ``root`` (``is unconscious, has trouble...``).
    # Keep such a conjunct when it is finite; a bare VB after a comma remains
    # an imperative branch and is handled as action material below.
    for child in root.head.children:
        if (child.dep_ != "conj" or child.tag_ == "VB"
                or child.i <= root.i
                or any(grand.dep_ in {"nsubj", "nsubjpass", "csubj"}
                       for grand in child.children)):
            continue
        between = [token for token in sentence_tokens
                   if root.i < token.i < child.i]
        if not any(token.dep_ == "punct"
                   and token.text in {",", ";", ":"}
                   for token in between):
            continue
        tokens.extend(child.subtree)
    return list({t.i: t for t in tokens}.values())


def _postposed_action_sibling_tokens(root):
    """Return a comma-separated imperative branch attached to the condition.

    Some parses attach ``and retain a copy`` to the postposed conditional
    predicate rather than to the main action. It is still an action branch,
    not condition material, when it is a bare VB after a clause separator.
    The returned punctuation/conjunction keeps the projected action readable.
    """
    sentence_tokens = list(root.sent)
    siblings = []
    for child in root.children:
        if (child.dep_ != "conj" or child.tag_ != "VB"
                or any(grand.dep_ in ("nsubj", "nsubjpass")
                       for grand in child.children)):
            continue
        between = [
            token for token in sentence_tokens
            if root.i < token.i < child.i
        ]
        if not any(token.dep_ == "punct"
                   and token.text in {",", ";", ":"}
                   for token in between):
            continue
        siblings.extend(
            token for token in between if token.dep_ in {"punct", "cc"}
        )
        siblings.extend(child.subtree)
    unique = {token.i: token for token in siblings}
    return sorted(unique.values(), key=lambda token: token.i)


def _m4_is_imperative_predicate(root):
    """Check whether ``root`` is an imperative action predicate.

    The condition may be attached to a local action predicate whose dependency
    label is ``advcl`` because an introductory PP or scraped heading became
    the sentence root. M4 therefore checks the local predicate instead of
    requiring the global sentence ROOT, while retaining the subject and
    finite-auxiliary safeguards of the ordinary imperative detector.
    """
    if root is None or root.pos_ != "VERB":
        return False
    if root.tag_ not in {"VB", "VBP"}:
        return False
    if root.dep_ not in {"ROOT", "advcl", "conj", "parataxis"}:
        return False
    if any(child.dep_ in {"nsubj", "nsubjpass", "csubj"}
           for child in root.children):
        return False
    # iter23 fixIC7: eksistentiaalne 'there' ('There are no reports after
    # X') pole imperatiiv -- expl-subjekt jäi nsubj-kontrollist välja.
    # Valvur RULE_EXTRACTOR_M4_EXPL_GUARD=0.
    if (os.environ.get("RULE_EXTRACTOR_M4_EXPL_GUARD", "1") == "1"
            and any(child.dep_ == "expl" for child in root.children)):
        return False
    if any(child.dep_ in {"aux", "auxpass"}
           and child.lemma_.lower() not in {"do", "to"}
           for child in root.children):
        return False
    return True


def _m4_main_clause_modal(action_head, act_toks):
    """Kas MD-modaal kuulub TEGEVUSE pea-klauslisse (mitte alistatud saba)?

    iter23 fixIC8: senine ``any(MD in act_toks)``-kontroll blokeeris ka
    juhud, kus modaal on tegevuse ALISTATUD sabaklauslis ('use as little
    water as you can', 'do not breathe the powder as it can be toxic') --
    need ei dubleeri M1-i (M1 ei tõmba 'can'-i ja alistatud modaalile
    rakendub _modal_is_embedded). Pea-klausli modaal = MD, mille pea on
    action_head ise või tema konjunkt. Valvur RULE_EXTRACTOR_M4_MAIN_MD=0
    taastab laia kontrolli.
    """
    for tok in act_toks:
        if tok.tag_ != "MD":
            continue
        head = tok.head
        if head is action_head:
            return True
        if head.dep_ == "conj" and head.head is action_head:
            return True
    return False


def _m4_action_anchor(head, condition_root):
    """Select the local imperative predicate whose scope owns the condition.

    A trailing condition can be attached to an embedded purpose/result
    predicate (``refresh the page to start over if ...``). In that case the
    embedded predicate is not the complete regulated action. Climb one level
    only when its parent is itself an imperative predicate. For a condition
    attached directly to the last member of a coordinated imperative, include
    the preceding coordinated root only when the condition has an expressed
    subject; a reduced ``seek treatment if needed`` remains local to ``seek``.
    """
    action_head = head
    if head.dep_ in {"xcomp", "advcl", "ccomp"}:
        parent = head.head
        has_to_aux = any(
            child.dep_ == "aux" and child.lemma_.lower() == "to"
            for child in head.children
        )
        if has_to_aux and _m4_is_imperative_predicate(parent):
            action_head = parent
        elif (action_head is head and head.tag_ == "VBG"
                and os.environ.get(
                    "RULE_EXTRACTOR_M4_GERUND_CLIMB", "1") == "1"
                and _m4_is_imperative_predicate(parent)):
            # iter23 fixIC4: gerundium-täiend imperatiivi all ('Consider
            # purchasing a vented heater when replacing an unvented one')
            # -- tingimus kuulub kogu tegevusele, mitte gerundiumile.
            action_head = parent
    if action_head is head and head.dep_ == "conj":
        condition_has_subject = any(
            token.dep_ in {"nsubj", "nsubjpass"}
            for token in condition_root.subtree
        )
        parent = head.head
        if condition_has_subject and _m4_is_imperative_predicate(parent):
            action_head = parent
    return action_head


def _m4_action_tail_tokens(action_root, condition_root):
    """Return coordinated action branches that occur after the condition.

    Parsers may attach ``and retain a copy`` either to the conditional verb or
    to the main action. In the latter case it is outside the pre-condition
    slice, although it is still a coordinated imperative belonging to the
    projected action.
    """
    subtree = list(action_root.subtree)
    tails = []
    for child in action_root.children:
        if (child.dep_ != "conj" or child.tag_ not in {"VB", "VBP"}
                or child.i <= condition_root.i
                or any(grand.dep_ in {"nsubj", "nsubjpass", "csubj"}
                       for grand in child.children)):
            continue
        between = [
            token for token in subtree
            if condition_root.i < token.i < child.i
            and token.dep_ in {"punct", "cc"}
        ]
        tails.extend(between)
        tails.extend(child.subtree)
    unique = {token.i: token for token in tails}
    return sorted(unique.values(), key=lambda token: token.i)


def extract_postposed_conditionals(text, doc=None, rejected=None):
    """Tagantjärele tingimus: 'TEGEVUS if/when/unless TINGIMUS' -> IF TINGIMUS THEN TEGEVUS.
    Nt 'Call 911 if you need emergency help' -> IF you need emergency help THEN Call 911.

    SÜNTAKTILINE (mitte regex): tingimus peab olema conditional 'mark'-iga `advcl`
    (kõrvallause) — see eristab PÄRIS tingimust sissepõimitud 'if=kas'-ist, mis on
    `ccomp` ('I don't know IF it works' -> EI ole reegel). Lubab PALJAST imperatiivi
    tegevusena, sest if-saba ON selge tingimus-signaal (vrd paljas imperatiiv üksi,
    mille tahtlikult vahele jätame). Modaal SÄILIB (action = pea-verbi alampuu)."""
    rules = []
    if doc is None:
        doc = nlp(text)
    seen = set()
    for sent in doc.sents:
        for tok in sent:
            if tok.dep_ != "advcl":
                continue
            mark = next((c for c in tok.children if c.dep_ == "mark"
                         and c.lemma_.lower() in _POSTPOSED_COND_MARKS), None)
            if (mark is None
                    and os.environ.get(
                        "RULE_EXTRACTOR_M4_ADVMOD_MARK", "1") == "1"):
                # iter23 fixIC1: 'when/where/whenever/once' võib olla
                # advcl pea küljes advmod'na ('...when developing the
                # strategy') — sama lemma-kontroll nagu mark-puhul.
                mark = next((c for c in tok.children if c.dep_ == "advmod"
                             and c.lemma_.lower()
                             in _POSTPOSED_ADVMOD_COND_MARKS), None)
            if (mark is None
                    and os.environ.get(
                        "RULE_EXTRACTOR_M4_TEMPORAL", "1") == "1"):
                # iter23 fixIC3: tagantjärele ajaline tingimus.
                mark = next((c for c in tok.children
                             if c.dep_ in ("mark", "advmod")
                             and c.lemma_.lower()
                             in _POSTPOSED_TEMPORAL_MARKS), None)
            if mark is None:
                continue
            head = tok.head                      # pea-klausli predikaat
            if tok.i <= head.i:                  # tingimus ENNE pead = pre-posed (Method 2)
                continue
            # Mitmesonaline marker ('only if', 'if and only if') - sama
            # tuvastus nagu Method 1-l; 'only if' ON eeltingimus (vt
            # deterministic_rule_risk ONLY_IF), mitte tavaline 'if'.
            if os.environ.get("RULE_EXTRACTOR_M4_MARKER_INFO", "1") == "1":
                marker_keyword, _mi = _condition_marker_info(mark, sent)
            else:
                marker_keyword = mark.lemma_.lower()
            # iter23 fixIC3: komponendi tekst on ALATI markerita; ajalise
            # markeri puhul lisatakse marker IF-osa renderduses (sama
            # kokkulepe nagu build_rule temporal_keywords).
            cond_left = mark.idx + len(mark.text)
            cond_toks = sorted(_conditional_subtree(tok), key=lambda x: x.i)
            cond_ids = set(t.i for t in cond_toks)
            tail_action_toks = _postposed_action_sibling_tokens(tok)
            action_head = _m4_action_anchor(head, tok)
            tail_action_toks.extend(
                _m4_action_tail_tokens(action_head, tok)
            )
            act_toks = sorted((t for t in action_head.subtree if t.i not in cond_ids),
                              key=lambda x: x.i)
            # Kui pea-klauslis on deontiline modaal (MD), teeb selle Method 1
            # (puhta tingimusega tänu _cut_trailing_strong_condition) -> väldi dubl.
            # iter23 fixIC8: alistatud sabaklausli modaal ei blokeeri.
            _md_block = (
                _m4_main_clause_modal(action_head, act_toks)
                if os.environ.get("RULE_EXTRACTOR_M4_MAIN_MD", "1") == "1"
                else any(t.tag_ == "MD" for t in act_toks))
            if _md_block:
                if rejected is not None:
                    _cnd = text[cond_left:cond_toks[-1].idx + len(cond_toks[-1].text)].strip(" ,;:.!?")
                    _act = _selected_span_text(act_toks).strip(" ,;:.!?")
                    _record_unresolved_conditional(rejected, "modalne_pealause_M1", _cnd, _act, None, sent, mark.lemma_.lower(), "M4")
                continue
            if not (_toks_have_verb([t for t in cond_toks if t.i != mark.i])
                    and _toks_have_verb(act_toks)):
                if rejected is not None:
                    _cnd = text[cond_left:cond_toks[-1].idx + len(cond_toks[-1].text)].strip(" ,;:.!?")
                    _act = _selected_span_text(act_toks).strip(" ,;:.!?")
                    _record_unresolved_conditional(rejected, "verb_puudub", _cnd, _act, None, sent, mark.lemma_.lower(), "M4")
                continue                          # mõlemad pooled peavad olema klauslid
            # M4 projitseerib tingimusliku tegevusjuhise, mitte kirjeldavat
            # indikatiivlauset. ``This includes ... if ...`` ja ``EPA released
            # ... once ...`` ei ole ilma modaali või imperatiivita normid.
            imperative_root = (action_head
                               if _m4_is_imperative_predicate(action_head)
                               else None)
            if imperative_root is None:
                if rejected is not None:
                    _cnd = text[cond_left:cond_toks[-1].idx + len(cond_toks[-1].text)].strip(" ,;:.!?")
                    _act = _selected_span_text(act_toks).strip(" ,;:.!?")
                    _record_unresolved_conditional(rejected, "imperatiiv_puudub", _cnd, _act, None, sent, mark.lemma_.lower(), "M4")
                continue
            # Postposed ``if`` üksi ei muuda tervitust, veebinavigatsiooni või
            # infolinki normiks. Need juhud on tavaliselt veebilehe metatekst.
            if imperative_root.lemma_.lower() in _M4_NON_NORMATIVE_ROOTS:
                if rejected is not None:
                    _cnd = text[cond_left:cond_toks[-1].idx + len(cond_toks[-1].text)].strip(" ,;:.!?")
                    _act = _selected_span_text(act_toks).strip(" ,;:.!?")
                    _record_unresolved_conditional(rejected, "mitte_normatiivne_juur", _cnd, _act, None, sent, mark.lemma_.lower(), "M4")
                continue
            # Projektsioon lähtub pealause juurest, mitte kogu lause alguse
            # char-lõigust.  Nii ei satu ``For pesticide poisoning,`` või
            # kokkukleepunud veebipealkiri tegevusse, kuid ``do not`` jääb
            # alles, sest see on juurega seotud abiverb/eitus.
            action_toks = _projected_clause_tokens(
                action_head, excluded=cond_ids, max_i=cond_toks[0].i,
            )
            action_toks = list({
                token.i: token for token in action_toks + tail_action_toks
            }.values())
            action = _selected_span_text(action_toks).strip(" ,;:.!?")
            adv_right = cond_toks[-1].idx + len(cond_toks[-1].text)
            condition = text[cond_left:adv_right].strip(" ,;:.!?")
            condition = re.sub(r",\s*(?:and|or)\s*$", "", condition,
                               flags=re.IGNORECASE).strip(" ,;:.!?")
            if len(condition) < 5 or len(action) < 5:
                _record_unresolved_conditional(rejected, "lyhike_pool", condition, action, None, sent, marker_keyword, "M4")
                continue
            if _is_form_field_prompt(sent.text, sent, imperative_root, action):
                _record_unresolved_conditional(rejected, "veebivormi_prompt", condition, action, None, sent, marker_keyword, "M4")
                continue
            if _M4_NON_NORMATIVE_ACTION_RE.search(action):
                _record_unresolved_conditional(rejected, "mitte_normatiivne_tegevus", condition, action, None, sent, marker_keyword, "M4")
                continue
            # M4 lubab paljast imperatiivi, kuid ei tohi muuta võimekuse või
            # võimalikkuse kirjeldust tingimuslikuks normiks.
            if re.search(
                    r"\b(?:can|could|may|might|must|shall|should|will|would)\b",
                    action, re.IGNORECASE):
                _record_unresolved_conditional(rejected, "modaal_tegevuses", condition, action, None, sent, marker_keyword, "M4")
                continue
            key = (condition.lower(), action.lower())
            if key in seen:
                continue
            seen.add(key)
            if not _validate_rule_components(
                    "", action, {"text": condition},
                    "explicit_conditional", sent):
                _record_unresolved_conditional(rejected, "komponent_valideerimata", condition, action, None, sent, marker_keyword, "M4")
                continue
            if is_noise(sent.text, "", action, min_action_len=6):
                _record_unresolved_conditional(rejected, "mura", condition, action, None, sent, marker_keyword, "M4")
                continue
            then_action, else_action = _split_else(action)   # Method 5c
            action = then_action or action
            # M4 normally records an untyped conditional instruction. When
            # the imperative itself carries an explicit M5 signal, preserve
            # that deontic force and apply the same mood-to-modality
            # normalisation as M5 (``Don't X if Y`` -> ``IF Y THEN you must
            # not X``). An independently modal ELSE needs separate semantics,
            # so retain the established M4 representation in that case.
            neg, always, urgent = _operational_signals(sent, imperative_root)
            if (neg or always or urgent) and not else_action:
                normalized_tokens = _imperative_action_tokens(imperative_root)
                normalized_action = _span_text(normalized_tokens).strip(" ,;:.")
                if normalized_action:
                    modal_type = "prohibition" if neg else "obligation"
                    trigger = ("do not" if neg else
                               "always" if always else "immediately")
                    rule = build_rule(
                        "you", normalized_action,
                        {"text": condition, "keyword": marker_keyword},
                        modal_type, trigger, sent.text,
                        doc_sent=sent,
                    )
                    if rule:
                        rules.append(rule)
                    continue
            # iter23 fixIC3: ajaline marker renderdub IF-osa algusesse
            # ('IF after you complete cleanup THEN ...'); komponendi tekst
            # jääb markerita (build_rule temporal_keywords kokkulepe).
            if (marker_keyword in _POSTPOSED_TEMPORAL_MARKS
                    and not condition.casefold().startswith(
                        marker_keyword + " ")):
                rule_condition = f"{marker_keyword} {condition}"
            else:
                rule_condition = condition
            rule_text = f"IF {rule_condition} THEN {action}"
            if else_action:
                rule_text += f" ELSE {else_action}"
            rules.append({
                "rule_text": rule_text,
                "agent": "",
                "action": action,
                "condition": condition,
                "condition_keyword": marker_keyword,
                "categorical": False,
                "modal": "",
                "modal_type": "explicit_conditional",
                "else_action": else_action,
                "source_sentence": sent.text,
                "annotation": json.dumps(_serialize_annotation([sent]), ensure_ascii=False),
            })
    return rules


def _span_text(tokens):
    """Tokenite jada tekstina ALGSE tühikustuse järgi (doc.text-i lõik esimese
    ja viimase tokeni char-vahemikus), MITTE ' '.join, mis lisab tühiku iga
    tokeni ette ja tekitab detokeniseerimis-prahti ('farm 's' -> 'farm's',
    'wall , insulation' -> 'wall, insulation'). Leid M3 'NP is required'
    kvaliteedi-auditist (~494 uniq, osa neist puhtalt tühikustuse-praht)."""
    toks = sorted(tokens, key=lambda t: t.i)
    if not toks:
        return ""
    doc = toks[0].doc
    start = toks[0].idx
    end = toks[-1].idx + len(toks[-1].text)
    s = doc.text[start:end].strip(" ,;:")
    return s


def _selected_span_text(tokens):
    """Render selected tokens when an internal dependency branch was removed.

    ``_span_text`` deliberately returns a contiguous source slice. That is
    correct for ordinary spans, but it would re-introduce an excluded
    conditional branch between two retained coordinated actions. This helper
    detokenizes only the selected tokens and is used for such projected spans.
    """
    toks = sorted(tokens, key=lambda token: token.i)
    if not toks:
        return ""
    if all(left.i + 1 == right.i for left, right in zip(toks, toks[1:])):
        return _span_text(toks)
    text = " ".join(token.text for token in toks)
    text = re.sub(r"\s+([,.;:!?%)\]])", r"\1", text)
    text = re.sub(r"([(\[])[ ]+", r"\1", text)
    text = re.sub(r"\s+(['’]s|n't|'re|'ve|'ll|'d|'m|'t)\b", r"\1", text,
                  flags=re.IGNORECASE)
    text = re.sub(r"\s+", " ", text).strip(" ,;:")
    return text


def _subtree_text(token):
    """Tokeni täielik alampuu tekstina positsiooni järjekorras."""
    return _span_text(token.subtree)


def _complete_subtree_text(token, *, min_i=None):
    """Return the complete dependency subtree without an arbitrary cut.

    Used by M3 where a required/prohibited predicate can govern a long
    infinitival complement, coordination or citation.
    """
    tokens = _projected_subtree_tokens(token, min_i=min_i)
    return _span_text(tokens) if tokens else ""


def _strip_lead(text):
    """Eemalda action'i algusest juhtiv infinitiiv, sidesõna või loendimarker."""
    return re.sub(r"^(?:to\b\s*:?\s+|that\s+|:\s*)", "", str(text).strip(),
                  flags=re.IGNORECASE).strip(" ,;:")


def _restore_omitted_acronym_alternative(action, source_text):
    """Restore a directly adjacent ``or ACRONYM`` omitted by the parse tree."""
    if not action:
        return action
    match = re.search(
        re.escape(str(action).strip())
        + r"\s+(or\s+[A-Z][A-Z0-9-]{2,})\b",
        str(source_text),
    )
    return f"{action} {match.group(1)}" if match else action


def _trim_agent_at_infinitive(agent):
    """Lõika agent enne infinitiivi ('...firms ... to be certified' -> '...firms ...')."""
    m = re.search(r"\bto\s+(?:be\s+)?[a-z]+", agent)
    return agent[:m.start()].strip() if (m and m.start() > 3) else agent


_HEDGE_FREQ_ADV = {"often", "sometimes", "usually", "typically", "generally",
                    "occasionally", "frequently", "rarely", "seldom", "normally"}
# Method 1 MODALS-modaalid (must/shall/may/should) + episteemilised
# võimalikkuse-modaalid (might/could/would) -> vt kommentaar allpool.
_M3_DEFER_MODALS = {"must", "shall", "may", "should", "might", "could", "would"}
_M3_ABSTRACT_NECESSITY_SUBJECTS = {
    "process", "amount", "time", "effort", "understanding", "knowledge",
    "information", "attention", "experience", "care", "challenge",
    "challenges", "success", "implementation", "change", "changes",
    "problem", "problems", "impact", "impacts", "energy", "need", "needs",
}
_M3_QUANTIFIED_NECESSITY_SUBJECTS = {
    "less", "more", "enough", "much", "little",
}
_M3_NON_AGENTIVE_SUBJECTS = {
    "form", "forms", "report", "reports", "tool", "tools", "guide",
    "guidance", "document", "documents", "inventory", "assessment",
    "program", "programs", "system", "systems", "equipment", "method",
    "methods", "approach", "approaches", "result", "results", "finding",
    "findings",
}
_M3_NORMATIVE_SOURCE_HEADS = {
    "agency", "agencies", "regulation", "regulations", "rule", "rules",
    "law", "laws", "statute", "statutes", "standard", "standards",
    "requirement", "requirements", "authority", "authorities",
    "act", "acts", "code", "codes", "order", "orders", "permit", "permits",
    "policy", "policies", "agreement", "agreements",
}
_M3_REPEAL_HEADS = {
    "withdraw", "repeal", "rescind", "supersede", "terminate", "expire",
}


def _m3_subject_is_non_normative(subject, doc_sent):
    """Combine dependency, NER and WordNet evidence for nominal ``require``.

    The grammatical subject is the source of the requirement in
    ``The agency requires an application``.  In contrast, a form, report or
    process can require information/time in an ordinary descriptive sense.
    The gate is intentionally limited to the nominal M3 branch; canonical
    ``require X to Y`` frames and explicit regulatory sources remain intact.
    """
    if subject is None:
        return False
    head = subject.lemma_.lower()
    if head in _M3_ABSTRACT_NECESSITY_SUBJECTS or head in _M3_NON_AGENTIVE_SUBJECTS:
        return True
    if (head in _M3_NORMATIVE_SOURCE_HEADS
            or any(token.lemma_.lower() in _M3_NORMATIVE_SOURCE_HEADS
                   for token in subject.subtree)):
        return False
    phrase = _np_of_subject(subject, doc_sent)
    # Trust NER only when the subject head itself is a genuine proper name.
    # A scientific name in a modifier must not turn ``bed bugs require heat``
    # into a norm merely because the modifier was tagged PERSON/ORG.
    if (subject.ent_type_ in {"ORG", "PERSON", "NORP", "GPE"}
            and _is_genuine_propername(head)):
        return False
    if head in _AGENT_PRONOUNS:
        return False
    return bool(phrase) and not _word_is_animate(head, allow_context=True)


def _m3_governing_subject(predicate):
    """Return the expressed or inherited subject of a coordinated predicate."""
    node = predicate
    seen = set()
    while node is not None and node.i not in seen:
        seen.add(node.i)
        subject = next(
            (child for child in node.children
             if child.dep_ in {"nsubj", "nsubjpass", "csubj"}),
            None,
        )
        if subject is not None:
            return subject
        if node.dep_ != "conj" or node.head is node:
            break
        node = node.head
    return None


def _m3_normative_source_text(subject, doc_sent):
    """Return the governing source NP without its relative requirement."""
    if subject is None:
        return ""
    resolved = subject
    if (subject.lemma_.lower() in {"that", "which", "who", "whom"}
            and subject.head is not subject
            and subject.head.head is not subject.head):
        resolved = subject.head.head
    allowed = {
        "det", "amod", "compound", "poss", "nummod", "appos", "flat",
        "fixed", "quantmod", "prep", "pobj", "nmod",
    }
    selected = {resolved}
    pending = [resolved]
    while pending:
        parent = pending.pop()
        for child in parent.children:
            if child in selected or child.dep_ not in allowed:
                continue
            if child.pos_ in {"VERB", "AUX"}:
                continue
            selected.add(child)
            pending.append(child)
    return _sanitize_agent(_span_text(sorted(selected, key=lambda token: token.i)))


def _m3_has_explicit_normative_source(subject, doc_sent):
    """Whether a non-agent object is required by an explicit authority."""
    if subject is None:
        return False
    head = subject.lemma_.lower()
    if (head in _M3_NORMATIVE_SOURCE_HEADS
            or any(token.lemma_.lower() in _M3_NORMATIVE_SOURCE_HEADS
                   for token in subject.subtree)):
        return True
    # Named authorities such as EPA can impose a requirement even when the
    # required object is not animate (``EPA requires monitoring to continue``).
    return (subject.ent_type_ in {"ORG", "PERSON", "NORP", "GPE"}
            and (_is_genuine_propername(head)
                 or (subject.text.isupper() and len(subject.text) >= 2)))


def _m3_required_object_is_agentive(obj):
    """Assess the required object's syntactic head, not nested PP nouns."""
    if obj is None:
        return False
    head = obj.lemma_.lower()
    if head in _AGENT_PRONOUNS:
        return True
    # M3 needs evidence that X can actively perform the infinitive in
    # ``require X to Y``.  The broader M0 context classes deliberately include
    # cognition/artifact nouns, which would incorrectly make ``data`` the
    # actor of ``support``.  Here we require an agentive WordNet path, with a
    # small institutional-artifact allowance for legal facilities/sources.
    if any(_synset_is_agentive(synset)
           for synset in _wn.synsets(head, pos="n")):
        return True
    if head in {"facility", "source", "system", "program"}:
        return True
    return (obj.ent_type_ in {"ORG", "PERSON", "NORP", "GPE"}
            and (_is_genuine_propername(head)
                 or (obj.text.isupper() and len(obj.text) >= 2)))


_M3_BARE_PASSIVE_REQUIREMENT_RE = re.compile(
    r"^\s*(?:is|are|was|were)\s+required\b", re.IGNORECASE)


def _m3_action_is_bare_passive_requirement(rule):
    """M3 sobitas `require` kirjeldavas relatiiv- või kopulaarlauses.

    ``elements of an NPDES permit fact sheet that ARE REQUIRED by the NPDES
    regulations`` ei ole norm, vaid väide selle kohta, mis on nõutav.
    Normikandjat ei ole, mistõttu renderdaja asendab agendi kohatäitega ja
    tulemuseks on grammatiliselt võimatu ``The entity must are required by
    the NPDES regulations``.

    Värav on tahtlikult kitsas: tegevus peab ALGAMA paljas passiivse
    ``is/are/was/were required`` vormiga JA normikandja peab puuduma.
    Sama meetodi õiguspärane ``<NP> is required`` kuju (kus nimisõnafraas on
    ees) ja agendiga ``X is required to Y`` jäävad puutumata.
    """
    action = str(rule.get("action") or "")
    if not _M3_BARE_PASSIVE_REQUIREMENT_RE.match(action):
        return False
    return not str(rule.get("agent") or "").strip()


_M3_DROP = object()

# Modaali järel peab tulema VAHETULT tegevus. Kui vahel on ettepaigutatud
# adverbiaal (``should, to the greatest extent practicable, provide ...``),
# jääb ümberankurdamine tegemata: modaali eraldamine jätaks lause algusesse
# rippuva määruse ja tulemus oleks agrammatiline.
_M3_INNER_MODAL_RE = re.compile(
    r"^\s*(must|shall|should|may|can|will|might|could)(\s+not)?\s+(?=[A-Za-z])",
    re.IGNORECASE)


def _m3_reanchor_inner_modal(rule, sent_text, doc_sent):
    """M3 mähkis oma `require`-trigeri juba modaliseeritud klausli ümber.

    ``The final rule requires: Public water systems must monitor for these
    PFAS`` annab praegu ``Public water systems must must monitor ...``, sest
    väline `requires` sai trigeriks ja sisemine `must` jäi tegevusse. Norm on
    olemas, aga vales kohas: **sisemine modaal ongi reegli õige modaal**.

    Ümberankurdamine parandab ühtlasi modaalsuse, mille M3 sunnib
    kohustuseks: allika ``should`` on soovitus ja ``may`` luba, mitte
    kohustus.

    Kui sisemine modaal ei ole deontiline (``can``/``will``/``might``/
    ``could``), ei ole tegemist normiga ja kandidaat kõrvaldatakse.

    Tagastab uue reegli, `_M3_DROP` või None (muutust pole vaja).
    """
    match = _M3_INNER_MODAL_RE.match(str(rule.get("action") or ""))
    if not match:
        return None
    modal_text = match.group(1).lower()
    if match.group(2):
        modal_text += " not"
    modal_type = DEONTIC_MODALS.get(modal_text)
    if not modal_type:
        return _M3_DROP
    inner_action = str(rule.get("action") or "")[match.end():].strip()
    if len(inner_action) < 5:
        return _M3_DROP
    return build_rule(
        rule.get("agent", ""), inner_action,
        extract_condition(sent_text, doc_sent),
        modal_type, modal_text, sent_text,
        doc_sent=doc_sent,
        normative_source=rule.get("normative_source"),
    )


def _m3_predicate_is_embedded(tok):
    """Kas require/prohibit/required predikaat on alistatud klauslis?

    M3-l puudub M1 `_modal_is_embedded` ekvivalent: sisemine klausel
    ("the process for determining whether such services are required",
    "the agency's right to deny such requests when ...") kirjeldab
    protsessi/oigust, ei kehtesta kohustust (fresh3 n=248). relcl/acl
    JAavad valjapoole -- neid kasitlevad eraldi varavad (vt iter2/iter3)."""
    node = tok
    seen = set()
    while node is not None and node.i not in seen:
        seen.add(node.i)
        if node.dep_ in {"pcomp", "ccomp", "advcl", "xcomp"}:
            return True
        if any(child.dep_ == "mark"
               and child.lemma_.lower() in {"whether", "if"}
               for child in node.children):
            return True
        if node.head is node:
            break
        node = node.head
    return False


def _is_act_nominal(token):
    """Kas nimisõna-token on tegevuse-nominalisatsioon (WordNet noun.act)?

    Universalne (leksikaalne, mitte tekstipõhine) kriteerium: lemma vahemalt
    üks WordNeti sunnus kuulub noun.act-klassi (use, disposal, storage,
    release, application, sale, attempt ...)."""
    if token is None or token.pos_ not in ("NOUN", "PROPN"):
        return False
    lemma = token.lemma_.lower()
    return any(s.lexname() == "noun.act"
               for s in _wn.synsets(lemma, pos=_wn.NOUN))


def _m3_passive_prohibition_rule(tok, sent_text, doc_sent):
    """Passiivne keeld ILMA 'from'-komplemendita (iter6 gap1).

    'Unauthorized attempts to upload or change information on this site
    are strictly prohibited.' — keelatud TEGEVUS on subjekti-patsiendi
    infinitiivne taiend ('attempts TO UPLOAD OR CHANGE ...'); agent jaab
    implitsiitseks (renderduse kohatäide 'the entity'). Noutav tugev
    passiivsignaal (auxpass + nsubjpass): aktiivne 'prohibit DOBJ' jaab
    endiselt vahele (puuduv > vale).
    """
    if not any(c.dep_ == "auxpass" for c in tok.children):
        # iter9 fixO2a: kopula-verb remain/stay + kesksona on samuti
        # passiivne oleku-keeld ("products remain prohibited").
        if not any(c.dep_ == "aux"
                   and c.lemma_.lower() in {"remain", "stay"}
                   for c in tok.children):
            return None
    subj = next((c for c in tok.children if c.dep_ == "nsubjpass"), None)
    if subj is None:
        return None
    if any(c.dep_ == "neg" for c in tok.children):
        return None
    # Subjekt peab olema nimisonaline ("2% were prohibited" on myra);
    # gerund-subjekt (VBG, "Smoking is prohibited") on lubatud.
    if (subj.pos_ not in ("NOUN", "PROPN", "PRON")
            and subj.tag_ != "VBG"):
        return None
    inf = next((c for c in subj.children
                if c.dep_ in {"acl", "xcomp", "relcl"} and c.pos_ == "VERB"
                and any(g.dep_ == "aux" and g.lemma_.lower() == "to"
                        for g in c.children)), None)
    surface_modal = tok.lemma_
    if inf is not None:
        action = _strip_lead(_subtree_text(inf))
    elif subj.tag_ == "VBG":
        # Gerund-subjekt ise on keelatud tegevus ('Smoking is prohibited.').
        action = _strip_lead(_subtree_text(subj))
    elif _is_act_nominal(subj):
        # Nominaliseeritud tegevus-subjekt ('the use of existing stocks is
        # prohibited') -- keelatud tegevus on noun.act-nimisona ise. Pinna-
        # keeluverb sailitatakse, sest normaliseeritud 'must not use of ...'
        # oleks grammatiliselt vale (nimisona pole infinitiiv).
        action = _strip_lead(_subtree_text(subj))
        aux = next((c for c in tok.children if c.dep_ == "auxpass"), None)
        surface_modal = (f"{aux.lower_} prohibited" if aux is not None
                         else "is prohibited")
    else:
        # iter9 fixO2b: keelatud TEGEVUS pole taastatav, aga prep-taiend
        # (as/in/under/by/from) annab keelu skoobi -- renderda sona-
        # sonaline pinna-keeld ("costs are prohibited as an allowable
        # cost", "products remain prohibited in all uses").
        if (os.environ.get("RULE_EXTRACTOR_M3_PROHIBIT_SURFACE", "1")
                != "1"):
            return None
        prep = next((c for c in tok.children
                     if c.dep_ == "prep"
                     and c.text.lower() in {"as", "in", "under", "by",
                                            "from"}), None)
        if prep is None:
            return None
        subject_text = _np_of_subject(subj, doc_sent)
        if not subject_text:
            return None
        aux = next((c for c in tok.children
                    if c.dep_ in ("auxpass", "aux")), None)
        be = aux.text.lower() if aux is not None else (
            "are" if subj.tag_ in ("NNS", "NNPS") else "is")
        tail_tokens = [t for t in sorted(tok.subtree, key=lambda x: x.i)
                       if t.i > tok.i and t.pos_ != "PUNCT"]
        tail = _span_text(tail_tokens) if tail_tokens else ""
        # action = AINULT subjekti-NP; modal_text kannab "be prohibited"
        # + taiendi -> renderer liidab "NP are prohibited as ...".
        action = subject_text.strip()
        surface_modal = "%s %s" % (be, tok.lower_)
        if tail:
            surface_modal = "%s %s" % (surface_modal, tail)
    if not action or len(action) < 5:
        return None
    if is_noise(sent_text, tok.lemma_, action, ""):
        return None
    return build_rule("", action, extract_condition(sent_text, doc_sent),
                      "prohibition", surface_modal, sent_text, doc_sent=doc_sent)


# ------------------------------------------------------------------
# fixM8 (iter13): nominaalne/impersooniline deontika ilma modaalverbita.
# K6ik harud lipuga nominal_deontic=True ja env-valvuritega
# RULE_EXTRACTOR_FIXM8_*.
# ------------------------------------------------------------------

def _m8_condition(sent_text, doc_sent, action=""):
    """fixM8c4: tingimus M8-harudele. Stanza kausaal-tee ("since")
    v6ib panna kogu lause (pealausega kaasa) tingimusse -- selline
    torakas j2etakse v2lja: tingimus, mis sisaldab tegevust ennast
    v6i katab >60% lausest, pole tingimus. Reegel j22b tingimuseta."""
    cond = extract_condition(sent_text, doc_sent)
    if not cond:
        return None
    ctext = str(cond.get("text") or "")
    if len(ctext) > 0.6 * len(sent_text):
        return None
    if action and action[:25].lower() in ctext.lower():
        return None
    return cond


_M8_ILLEGAL_ADJ = frozenset({
    "illegal", "unlawful", "illicit", "forbidden", "prohibited"})
_M8_MANDATORY_ADJ = frozenset({"mandatory", "compulsory", "obligatory"})


def _m8_is_mandative_clause(comp):
    """Mandatiivne that-klausel: mark "that" + paljas subjunktiiv
    (requires that X be/receive ...). Subjunktiiv on puhtalt grammatiline
    deontika-t6end, s6ltumatu maatriks-subjekti liigist."""
    if comp is None or comp.pos_ not in ("VERB", "AUX"):
        return False
    if not any(c.dep_ == "mark" and c.lower_ == "that"
               for c in comp.children):
        return False
    if comp.tag_ == "VB":
        return True
    return (comp.tag_ == "VBN"
            and any(c.dep_ in ("aux", "auxpass") and c.tag_ == "VB"
                    and c.lemma_.lower() == "be"
                    for c in comp.children))


def _m8_one_that_rule(comp, sent_text, doc_sent):
    """Uks mandatiivne that-klausel -> reegel (agent = klausli subjekt)."""
    if not _m8_is_mandative_clause(comp):
        return None
    if any(c.dep_ == "neg" for c in comp.children):
        return None
    subj = next((c for c in comp.children
                 if c.dep_ in ("nsubj", "nsubjpass")), None)
    if subj is None or subj.pos_ == "PRON":
        return None
    agent = _sanitize_agent(_np_of_subject(subj, doc_sent))
    subj_end = max(t.i for t in subj.subtree)
    # fixM8c2: koordineeritud that-klausel (", and that Y be Z") ei
    # kuulu esimese klausli tegevusse -- eraldi reegel tuleb konjunist.
    conj_ids = set()
    for g in comp.children:
        if (g.dep_ == "conj" and g.pos_ in ("VERB", "AUX")
                and any(c.dep_ == "mark" for c in g.children)):
            conj_ids.update(t.i for t in g.subtree)
    action = _strip_lead(_span_text(
        [t for t in _projected_subtree_tokens(comp, min_i=subj_end + 1)
         if t.i not in conj_ids]))
    if conj_ids:
        action = re.sub(r"[\s,;]*\b(?:and|or|but)\s*$", "", action)
    if not agent or not action or len(action) < 5:
        return None
    if re.search(r"\b" + re.escape(agent.lower()) + r"\b",
                 action.lower()):
        return None
    if action.count(chr(34)) % 2 == 1:
        return None
    if is_noise(sent_text, "require", action, agent):
        return None
    rule = build_rule(agent, action,
                      _m8_condition(sent_text, doc_sent, action),
                      "obligation", "require", sent_text,
                      doc_sent=doc_sent)
    if rule is not None:
        rule["nominal_deontic"] = True
    return rule


def _m8_require_that_rules(tok, sent_text, doc_sent, exclude_ids=None):
    """fixM8a: requires that X be V(, and that Y be Z) -- that-klausel
    parsitakse sageli advcl/conj-na (mitte ccomp), j2ttes M3 A2-st v2lja.
    exclude_ids: juba M3 A2 ccomp-harus k2ideldud klausli pea-indeksid
    (duplikaat-v2ltimine). Valvur: RULE_EXTRACTOR_FIXM8_REQUIRE_THAT=0."""
    if exclude_ids is None:
        exclude_ids = frozenset()
    if (os.environ.get("RULE_EXTRACTOR_FIXM8_REQUIRE_THAT", "1") != "1"
            or tok.lemma_ not in OBLIGATION_VERBS):
        return []
    comps = [c for c in tok.children
             if c.dep_ in ("ccomp", "advcl", "conj")
             and c.pos_ in ("VERB", "AUX")]
    extra = []
    for c in comps:
        extra.extend(g for g in c.children
                     if g.dep_ == "conj" and g.pos_ in ("VERB", "AUX"))
    comps.extend(extra)
    out = []
    seen = set(exclude_ids)
    for comp in comps:
        if comp.i in seen:
            continue
        seen.add(comp.i)
        rule = _m8_one_that_rule(comp, sent_text, doc_sent)
        if rule is not None:
            out.append(rule)
    return out


def _m8_gerund_require_rule(tok, sent_text, doc_sent):
    """fixM8b: by requiring <agentiivne NP> to V -- mehhanismi-PP sees on
    require deontiline; NP kannab kohustuse. Valvur:
    RULE_EXTRACTOR_FIXM8_BY_REQUIRING=0."""
    if (os.environ.get("RULE_EXTRACTOR_FIXM8_BY_REQUIRING", "1") != "1"
            or tok.lemma_ != "require" or tok.tag_ != "VBG"):
        return None
    if (tok.dep_ != "pcomp" or tok.head is tok
            or tok.head.lower_ != "by"):
        return None
    if any(c.dep_ == "neg" for c in tok.children):
        return None
    dobj = next((c for c in tok.children if c.dep_ == "dobj"), None)
    xcomp = next((c for c in tok.children
                  if c.dep_ == "xcomp" and c.pos_ == "VERB"), None)
    if dobj is None or xcomp is None or dobj.pos_ == "PRON":
        return None
    if any(c.dep_ == "neg" for c in xcomp.children):
        return None
    if not _m3_required_object_is_agentive(dobj):
        return None
    xcomp_ids = {t.i for t in xcomp.subtree}
    a_toks = [t for t in sorted(dobj.subtree, key=lambda x: x.i)
              if t.i not in xcomp_ids]
    agent = _sanitize_agent(_trim_agent_at_infinitive(_span_text(a_toks)))
    action = _strip_lead(_complete_subtree_text(xcomp))
    if not agent or not action or len(action) < 5:
        return None
    if action.count(chr(34)) % 2 == 1:
        return None
    if is_noise(sent_text, "require", action, agent):
        return None
    rule = build_rule(agent, action,
                      _m8_condition(sent_text, doc_sent, action),
                      "obligation", "require", sent_text,
                      doc_sent=doc_sent)
    if rule is not None:
        rule["nominal_deontic"] = True
    return rule


def _m8_infinitive_action(vcomp, exclude_ids=None):
    """Infinitiiv-komplemendi tegevustekst ilma to-m2rgita.
    exclude_ids: tegevusest v2lja j2etavad tokeni-indeksid (nt
    mark-"for" + for-NP subjekti alampuu: "makes it unlawful for
    agencies to retaliate" -> "retaliate", agent "agencies")."""
    if exclude_ids is None:
        exclude_ids = frozenset()
    toks = [t for t in sorted(vcomp.subtree, key=lambda x: x.i)
            if not (t.dep_ == "aux" and t.lower_ == "to"
                    and t.head is vcomp and t.i < vcomp.i)
            and t.dep_ != "punct"
            and t.i not in exclude_ids]
    if not toks:
        return ""
    return _strip_lead(_selected_span_text(toks))


def _m8_impersonal_adj_rule(adj, sent_text, doc_sent):
    """fixM8c: it is illegal/unlawful/mandatory (for NP) to V ja
    makes it illegal (for NP) to V -- impersonaalne deontiline
    adjektiiv. Atributiivne adjektiiv (mandatory reporting) ja eitatud
    vorm (is not mandatory = vabatahtlik) j22vad v2lja.
    Valvur: RULE_EXTRACTOR_FIXM8_IMPERSSIONAL=0."""
    if os.environ.get("RULE_EXTRACTOR_FIXM8_IMPERSSIONAL", "1") != "1":
        return None
    lemma = adj.lemma_.lower()
    if lemma in _M8_ILLEGAL_ADJ:
        modal_type = "prohibition"
    elif lemma in _M8_MANDATORY_ADJ:
        modal_type = "obligation"
    else:
        return None
    if any(c.dep_ == "neg" for c in adj.children):
        return None
    head = adj.head
    if head is adj:
        return None
    if any(c.dep_ == "neg" for c in head.children):
        return None
    # impersonaalsuse t6end: ekspletiivne it-subjekt adjektiivil endal
    # (ccomp-kuju: makes it mandatory) v6i pea-koopulal (it is illegal).
    it_subj = any(c.dep_ in ("nsubj", "expl") and c.lower_ == "it"
                  for c in adj.children)
    if not it_subj:
        it_subj = (head.pos_ in ("VERB", "AUX")
                   and any(c.dep_ in ("nsubj", "expl") and c.lower_ == "it"
                           for c in head.children))
    if not it_subj:
        # fixM8c2: coref-asendus kirjutab ekspletiivse "it" umber
        # antetsedendiks ("makes it unlawful" -> "makes the statute
        # unlawful"). ccomp-adjektiivi nsubj make-tuupi kausatiivi all
        # ON see ekspletiivne positsioon (ehe NP oleks dobj/oprd).
        it_subj = (adj.dep_ == "ccomp"
                   and head.pos_ in ("VERB", "AUX")
                   and head.lemma_.lower() in {"make", "render",
                                               "declare", "deem"}
                   and any(c.dep_ in ("nsubj", "expl")
                           for c in adj.children))
    if not it_subj:
        return None
    # infinitiivne komplement: xcomp/advcl VB millel on aux to
    vcomp = next((c for c in adj.children
                  if c.dep_ in ("xcomp", "advcl") and c.pos_ == "VERB"
                  and any(g.dep_ == "aux" and g.lower_ == "to"
                          for g in c.children)), None)
    if vcomp is None and head.pos_ in ("VERB", "AUX"):
        vcomp = next((c for c in head.children
                      if c.dep_ in ("xcomp", "advcl") and c.pos_ == "VERB"
                      and c is not adj
                      and any(g.dep_ == "aux" and g.lower_ == "to"
                              for g in c.children)), None)
    if vcomp is None:
        return None
    if any(c.dep_ == "neg" for c in vcomp.children):
        return None
    # fixM8c3: koordineeritud infinitiiv-ahel ("to take, fail to take,
    # threaten to take, ...") renderdub ilma to/eituseta k2busana --
    # j2ta vahele (t2psus > katvus).
    if any(c.dep_ == "conj" and c.pos_ in ("VERB", "AUX")
           for c in vcomp.children):
        return None
    # agent: for NP to V -- spaCy parsib "for" kas prep+pobj-na v6i
    # mark(SCONJ)+nsubj-na infinitiivi all; pronoomen-agendi korral
    # anafoori ei lahenda (j2tame vahele).
    agent = ""
    excl = set()
    mark_for = next((c for c in vcomp.children
                     if c.dep_ == "mark" and c.lower_ == "for"), None)
    if mark_for is not None:
        vsubj = next((c for c in vcomp.children
                      if c.dep_ == "nsubj"), None)
        if vsubj is not None:
            if vsubj.pos_ == "PRON":
                return None
            if vsubj.pos_ in ("NOUN", "PROPN"):
                agent = _sanitize_agent(
                    _np_of_subject(vsubj, doc_sent) or "")
                excl.add(mark_for.i)
                excl.update(t.i for t in vsubj.subtree)
    if not agent:
        for scope in (adj, vcomp):
            for c in scope.children:
                if c.dep_ == "prep" and c.lower_ == "for":
                    pobj = next((g for g in c.children if g.dep_ == "pobj"),
                                None)
                    if pobj is not None:
                        if pobj.pos_ == "PRON":
                            return None
                        if pobj.pos_ in ("NOUN", "PROPN"):
                            agent = _sanitize_agent(
                                _np_of_subject(pobj, doc_sent) or "")
            if agent:
                break
    if agent and not _agent_is_animate(agent, doc_sent):
        return None
    action = _m8_infinitive_action(vcomp, exclude_ids=excl)
    if not action or len(action) < 5:
        return None
    if agent and re.search(r"\b" + re.escape(agent.lower()) + r"\b",
                           action.lower()):
        return None
    if action.count(chr(34)) % 2 == 1:
        return None
    if is_noise(sent_text, "it is " + lemma, action, agent):
        return None
    rule = build_rule(agent, action,
                      _m8_condition(sent_text, doc_sent, action),
                      modal_type, "it is " + lemma, sent_text,
                      doc_sent=doc_sent)
    if rule is not None:
        rule["nominal_deontic"] = True
    return rule


def _m8_obligation_inf_rule(noun, sent_text, doc_sent):
    """fixM8d: obligation of NP to V / NP-lisa obligation to V -- kohustuse
    kandja on genitiiv/of-taiend. AINULT obligation: requirement-i
    genitiiv on t88piliselt n6ude ESITAJA, mitte kandja; pronoomen-
    possessiivi (their obligation) anafoori ei lahenda.
    Valvur: RULE_EXTRACTOR_FIXM8_OBLIGATION=0."""
    if (os.environ.get("RULE_EXTRACTOR_FIXM8_OBLIGATION", "1") != "1"
            or noun.lemma_.lower() != "obligation"):
        return None
    head = noun.head
    acl = next((c for c in noun.children
                if c.dep_ in ("acl", "xcomp") and c.pos_ == "VERB"
                and any(g.dep_ == "aux" and g.lower_ == "to"
                        for g in c.children)), None)
    if acl is None and head is not noun and head.pos_ in ("VERB", "AUX"):
        acl = next((c for c in head.children
                    if c.dep_ in ("xcomp", "advcl") and c.pos_ == "VERB"
                    and any(g.dep_ == "aux" and g.lower_ == "to"
                            for g in c.children)), None)
    if acl is None:
        return None
    if any(c.dep_ == "neg" for c in acl.children):
        return None
    agent = ""
    poss = next((c for c in noun.children if c.dep_ == "poss"), None)
    if poss is not None:
        if poss.pos_ == "PRON":
            return None
        # genitiiv-kandja: AINULT possessiiv-markeroija alampuu --
        # _np_of_subject haaraks kogu noun-chunki ("EPA's obligation").
        poss_text = _selected_span_text(sorted(poss.subtree,
                                               key=lambda x: x.i))
        poss_text = re.sub(r"\s*'s$|'$", "", poss_text).strip()
        agent = _sanitize_agent(poss_text)
    else:
        of_prep = next((c for c in noun.children
                        if c.dep_ == "prep" and c.lower_ == "of"), None)
        pobj = (next((g for g in of_prep.children if g.dep_ == "pobj"),
                     None) if of_prep is not None else None)
        if pobj is None or pobj.pos_ not in ("NOUN", "PROPN"):
            return None
        agent = _sanitize_agent(_np_of_subject(pobj, doc_sent) or "")
    if not agent or not _agent_is_animate(agent, doc_sent):
        return None
    action = _m8_infinitive_action(acl)
    if not action or len(action) < 5:
        return None
    if re.search(r"\b" + re.escape(agent.lower()) + r"\b",
                 action.lower()):
        return None
    if action.count(chr(34)) % 2 == 1:
        return None
    if is_noise(sent_text, "obligation", action, agent):
        return None
    rule = build_rule(agent, action,
                      _m8_condition(sent_text, doc_sent, action),
                      "obligation", "obligation to", sent_text,
                      doc_sent=doc_sent)
    if rule is not None:
        rule["nominal_deontic"] = True
    return rule



def _m8_responsible_for_rule(adj, sent_text, doc_sent):
    """fixM8e: <agentiivne 3. isiku NP> is responsible for V-ing --
    kohustus AINULT koopula + gerundium-komplemendi korral.
    NP-komplement (responsible for the release = syyline/roll),
    pronoomen-subjekt (I am responsible = rollikirjeldus) ja eitus
    j22vad v2lja. Valvur: RULE_EXTRACTOR_FIXM8_RESPONSIBLE=0."""
    if (os.environ.get("RULE_EXTRACTOR_FIXM8_RESPONSIBLE", "1") != "1"
            or adj.lemma_.lower() != "responsible"):
        return None
    head = adj.head
    if (head is adj or head.pos_ not in ("AUX", "VERB")
            or head.lemma_.lower() != "be"):
        return None
    if any(c.dep_ == "neg" for c in head.children):
        return None
    # fixM8c3: parsi-v2raga embedded koopula ("Since ... requires ...,
    # this facility is also responsible for ..." -- "is" l2ks "requires"i
    # alla) m2sib tingimus-ekstrakti; j2ta vahele.
    if _m3_predicate_is_embedded(head):
        return None
    subj = next((c for c in head.children if c.dep_ == "nsubj"), None)
    if subj is None or subj.pos_ == "PRON":
        return None
    prep = next((c for c in adj.children
                 if c.dep_ == "prep" and c.lower_ == "for"), None)
    if prep is None:
        return None
    ger = next((c for c in prep.children
                if c.dep_ == "pcomp" and c.pos_ == "VERB"
                and c.tag_ == "VBG"), None)
    if ger is None:
        return None
    if any(c.dep_ == "neg" for c in ger.children):
        return None
    agent = _sanitize_agent(_np_of_subject(subj, doc_sent))
    if not agent or not _agent_is_animate(agent, doc_sent):
        return None
    # Pind-vorm: gerundium s2ilitatakse (renderder hoiab "is/are
    # responsible for V-ing" pinna) ja koopula arv sobitatakse subjekti
    # numbriga ("Portal users ARE responsible ...").
    ger_toks = [t for t in sorted(ger.subtree, key=lambda x: x.i)
                if t.dep_ != "punct"]
    action = _selected_span_text(ger_toks) if ger_toks else ""
    if not action or len(action) < 5:
        return None
    # fixM8c: agent-substring kontroll eemaldatud -- gerundium-
    # komplemendis pole tautoloogia-ohtu ja coref-asendus ("they" ->
    # subjekt) lükkas ehtsa reegli tagasi ("Portal users are solely
    # responsible for ensuring that they are in compliance ...").
    if action.count(chr(34)) % 2 == 1:
        return None
    if is_noise(sent_text, "is responsible for", action, agent):
        return None
    be_form = ("are" if subj.tag_ in ("NNS", "NNPS") else "is")
    rule = build_rule(agent, action,
                      _m8_condition(sent_text, doc_sent, action),
                      "obligation", be_form + " responsible for",
                      sent_text, doc_sent=doc_sent)
    if rule is not None:
        rule["nominal_deontic"] = True
    return rule


_M8_COMM_VERBS = frozenset({"remind", "inform", "notify"})


def _m8_communicated_obligation_rule(noun, sent_text, doc_sent):
    """fixM8f: <teavitus-verb> <NP> of [their/the/NP-lisa] obligation/
    requirement to V ("The alert reminds operators of their obligation
    to conduct ...", "This notice informs recipients of the requirement
    to use ID.me ..."). Kohustuse kandja on teavitus-verbi OTSEOBJEKT
    (teavitatav), mitte normi-nimisona possessiiv (see voib olla noude
    ALLIKAS, nt "Grants.gov requirement").
    Valvur: RULE_EXTRACTOR_FIXM8_COMM_OBLIGATION=0."""
    if (os.environ.get("RULE_EXTRACTOR_FIXM8_COMM_OBLIGATION", "1") != "1"
            or noun.lemma_.lower() not in {"obligation", "requirement"}):
        return None
    if noun.dep_ != "pobj":
        return None
    prep = noun.head
    if (prep is noun or prep.dep_ != "prep" or prep.lower_ != "of"):
        return None
    verb = prep.head
    dobj = None
    if verb.pos_ == "VERB":
        dobj = next((c for c in verb.children if c.dep_ == "dobj"), None)
    elif (verb.pos_ == "NOUN" and verb.dep_ == "dobj"
          and verb.head is not verb and verb.head.pos_ == "VERB"):
        # fixM8c6: of-PP kinnitub teavitatava NP (dobj) kylge
        # ("informs recipients ... of the requirement to use ID.me").
        dobj = verb
        verb = verb.head
    else:
        return None
    if verb.lemma_.lower() not in _M8_COMM_VERBS:
        return None
    if _m3_predicate_is_embedded(verb):
        return None
    if any(c.dep_ == "neg" for c in verb.children):
        return None
    acl = next((c for c in noun.children
                if c.dep_ in ("acl", "xcomp") and c.pos_ == "VERB"
                and any(g.dep_ == "aux" and g.lower_ == "to"
                        for g in c.children)), None)
    if acl is None:
        return None
    if any(c.dep_ == "neg" for c in acl.children):
        return None
    if dobj is None or dobj.pos_ == "PRON":
        return None
    # fixM8c7: kui of-PP on dobj-NP kuljes, j2ta see alampuu agendist
    # v2lja (muidu haarab agent n6ude teksti enda sisse).
    _of_ids = {u.i for u in prep.subtree}
    a_toks = [t for t in sorted(dobj.subtree, key=lambda x: x.i)
              if t.i not in _of_ids and t.dep_ != "punct"]
    agent = _sanitize_agent(
        _trim_agent_at_infinitive(_span_text(a_toks)))
    if not agent or not _agent_is_animate(agent, doc_sent):
        return None
    action = _m8_infinitive_action(acl)
    if not action or len(action) < 5:
        return None
    if re.search(r"\b" + re.escape(agent.lower()) + r"\b",
                 action.lower()):
        return None
    if action.count(chr(34)) % 2 == 1:
        return None
    modal_text = noun.lemma_.lower() + " to"
    if is_noise(sent_text, modal_text, action, agent):
        return None
    rule = build_rule(agent, action,
                      _m8_condition(sent_text, doc_sent, action),
                      "obligation", modal_text, sent_text,
                      doc_sent=doc_sent)
    if rule is not None:
        rule["nominal_deontic"] = True
    return rule


def extract_nominal_deontic_from_sentence(sent_text, doc_sent):
    """fixM8 (iter13): nominaalne/impersooniline deontika ilma
    modaalverbita. Alamharud: impersonaalne deontiline adjektiiv (M8c),
    obligation of/to (M8d), responsible for + gerundium (M8e).
    Valvur: RULE_EXTRACTOR_FIXM8_NOMINAL=0."""
    if os.environ.get("RULE_EXTRACTOR_FIXM8_NOMINAL", "1") != "1":
        return []
    rules = []
    if not _looks_like_sentence(doc_sent):
        return rules
    for tok in doc_sent:
        if tok.pos_ == "ADJ":
            rule = _m8_impersonal_adj_rule(tok, sent_text, doc_sent)
            if rule is not None:
                rules.append(rule)
            rule = _m8_responsible_for_rule(tok, sent_text, doc_sent)
            if rule is not None:
                rules.append(rule)
        elif tok.pos_ == "NOUN":
            rule = _m8_obligation_inf_rule(tok, sent_text, doc_sent)
            if rule is not None:
                rules.append(rule)
            rule = _m8_communicated_obligation_rule(tok, sent_text,
                                                    doc_sent)
            if rule is not None:
                rules.append(rule)
    return rules

def extract_modalless_from_sentence(sent_text, doc_sent):
    """Method 3: deontiline reegel ILMA modaalita — süntaktiline tuvastus.

    AINULT intrinsilise deontilise signaaliga predikaadid (teema-sõltumatu):
      A1) keeld  — 'X (is) prohibited/barred/outlawed FROM Ying'
      A2) kohustus — 'X requires/compels/obligates Y to Z'
    (Endine muster B — paljas imperatiiv — EEMALDATUD: pole intrinsilist deontilist
     signaali, "regulatiivsus" pole universaalselt eristatav. Vt CONFIG-kommentaar.)
    Väravad: eesmärgi-konstruktsioon ja meta-subjekt -> pole reegel.
    """
    rules = []
    # VÄRAVAD: pole lause (pealkiri/menüü) VÕI kirjeldav/meta kontekst -> pole reegel
    has_passive_required = any(
        tok.lemma_ in OBLIGATION_VERBS
        and any(child.dep_ == "nsubjpass" for child in tok.children)
        and any(child.dep_ == "auxpass" for child in tok.children)
        for tok in doc_sent
    )
    if not _looks_like_sentence(doc_sent) and not has_passive_required:
        return rules
    if (PURPOSE_RE.search(sent_text) or META_SUBJ_RE.search(sent_text)
            or REPORTED_NORM_RE.search(sent_text)):
        return rules
    # ILUSTRATIIVNE naide ("For example, California requires ...") ei ole
    # uldine norm -- jurisdiktsiooni-naide renderduks muidu universaalse
    # kohustusena (fresh3 n=93). M3 jatab sellise lause vahele.
    if (os.environ.get("RULE_EXTRACTOR_M3_SKIP_ILLUSTRATIVE", "1") == "1"
            and re.match(r"\s*(?:for\s+example|for\s+instance|e\.\s*g\.?)",
                         sent_text, re.IGNORECASE)):
        return rules

    # ── Muster A: kohustus-/keelu-predikaat komplemendiga ──
    for tok in doc_sent:
        if tok.pos_ not in ("VERB", "AUX"):
            continue
        # Alistatud klausli (pcomp/ccomp/advcl/xcomp, whether/if-mark)
        # require/required ei kehtesta normi (fresh3 n=248).
        # Kopula remain/stay + kesksona ("products remain prohibited")
        # parsitakse ccomp-na, aga on pohiklausli oleku-predikaat --
        # EI ole embedded sisu (iter9 fixO2d).
        _copula_state = any(
            c.dep_ == "aux" and c.lemma_.lower() in {"remain", "stay"}
            for c in tok.children)
        if (os.environ.get("RULE_EXTRACTOR_M3_EMBEDDED_GATE", "1") == "1"
                and not _copula_state
                and _m3_predicate_is_embedded(tok)):
            # fixM8b: by requiring <agentiivne NP> to V on mehhanismi-PP,
            # milles require on deontiline (kohustus NP-le).
            _m8b = _m8_gerund_require_rule(tok, sent_text, doc_sent)
            if _m8b is not None:
                rules.append(_m8b)
            continue

        if tok.lemma_ in OBLIGATION_VERBS and re.search(
                r"\b(?:encourages?\s+or\s+requires?|"
                r"requires?\s+or\s+encourages?)\b",
                sent_text, re.IGNORECASE):
            continue

        ancestor = tok
        repealed_context = False
        future_context = False
        for _ in range(10):
            if ancestor.lemma_.lower() in _M3_REPEAL_HEADS:
                repealed_context = True
                break
            if any(child.dep_ == "aux" and child.lemma_.lower() == "will"
                   for child in ancestor.children):
                future_context = True
            if ancestor.head is ancestor:
                break
            ancestor = ancestor.head
        if repealed_context:
            continue
        if tok.tag_ == "VBG" and future_context:
            continue

        # A relative requirement is contextual when the sentence already has
        # its own root-level strong deontic predicate.  Extracting both would
        # turn a modifier such as ``which the insurer is obligated to pay``
        # into an unrelated second top-level rule.
        if tok.dep_ in {"relcl", "acl"} and any(
                root.dep_ == "ROOT" and any(
                    child.tag_ == "MD"
                    and child.lemma_.lower() in {"must", "shall", "should"}
                    for child in root.children
                )
                for root in doc_sent):
            continue

        # Passiivne 'required' RELATIIVLAUSES (nt '...the "six per waste
        # stream" that are required in Item 13', 'documents that are
        # federally required by EPA') on modifikaator, mitte iseseisev
        # norm -- antetsendipohine ekstrakt kordaks relcl-sisu
        # tautoloogiana ('documents that are federally required by EPA
        # are required by EPA').
        if (os.environ.get("RULE_EXTRACTOR_M3_RELCL_SKIP", "1") == "1"
                and tok.dep_ == "relcl"
                and any(child.dep_ == "nsubjpass"
                        and child.lemma_.lower() in {"that", "which",
                                                     "who", "whom"}
                        for child in tok.children)):
            continue

        # Meetodi nimi 'modalless_obligation' TÕOTAB modaalita predikaati —
        # aga kui require/prohibit ISE on modaali all ('may require', 'should
        # prohibit'), kuulub see kas Method 1 (deontic_modal, MODALS-leksikoni
        # modaalid must/shall/may/should — dubleerimise vältimiseks) VÕI on
        # episteemiline võimalikkuse-leevendus (might/could/would), mis pole
        # kategooriline norm. Ilma väravata renderdus episteemiline leevendus
        # valeks kategooriliseks normiks: 'Not all utilities... MAY require
        # assistance.' -> 'Assistance is required.' (leid M3-auditist, 494
        # uniq 'is required' klassi seas). NB: 'will'/'can' JÄÄVAD väljapoole
        # (kindel tulevik / võimekus-väide, pole leevendus, MODALS-is puudu —
        # välistamine tekitaks kadu, mitte täpsust). Sagedus-määrsõna ('often
        # require') on sama nõrgendus, aga ilma modaalita — samuti värava alla.
        if any(c.dep_ == "aux" and c.lemma_.lower() in _M3_DEFER_MODALS
               for c in tok.children):
            continue
        if any(c.dep_ == "advmod" and c.lemma_.lower() in _HEDGE_FREQ_ADV
               for c in tok.children):
            continue

        # ── A1: KEELD (prohibit/forbid/ban/bar) — 'X (is) prohibited FROM Ying' ──
        # Käsitle AINULT 'from'-komplementi (puhas gerund). 'prohibit DOBJ' ilma
        # 'from' annab segase agent/tegevuse -> jäta vahele (puuduv > vale).
        if tok.lemma_ in PROHIBITION_VERBS:
            from_prep = next((c for c in tok.children
                              if c.dep_ == "prep" and c.text.lower() == "from"), None)
            if from_prep is None:
                # iter6 gap1: PASSIIVNE keeld ilma 'from'-komplemendita
                # ('Unauthorized attempts to upload or change information on
                # this site are strictly prohibited.'). Keelatud tegevus on
                # subjekti-patsiendi infinitiivne taiend; agent on
                # implitsiitne. Valvur: RULE_EXTRACTOR_M3_PASSIVE_PROHIBIT=0.
                if (os.environ.get(
                        "RULE_EXTRACTOR_M3_PASSIVE_PROHIBIT", "1") == "1"):
                    rule = _m3_passive_prohibition_rule(
                        tok, sent_text, doc_sent)
                    if rule:
                        rules.append(rule)
                # iter8 K7: AKTIIVNE (perfektne) keeld nimisõna-objektiga —
                # 'EPA has prohibited the use of X'. Keelatud tegevus on
                # noun.act-objekt; pinna-renderdus 'X is prohibited.'
                # Valvurid: ei eitust, ei hüpot.teetilist aux, ei toimunud-
                # lõpetust (would have prohibited).
                if (os.environ.get(
                        "RULE_EXTRACTOR_M3_ACTIVE_PROHIBIT", "1") == "1"
                        and not any(c.dep_ == "auxpass"
                                    for c in tok.children)
                        and not any(c.dep_ == "neg" for c in tok.children)):
                    dobj = next((c for c in tok.children
                                 if c.dep_ == "dobj"), None)
                    if dobj is not None and _is_act_nominal(dobj):
                        action = _strip_lead(_subtree_text(dobj))
                        if (action and len(action) >= 5
                                and not is_noise(sent_text, tok.lemma_,
                                                 action, "")):
                            rule = build_rule(
                                "", action,
                                extract_condition(sent_text, doc_sent),
                                "prohibition", "is prohibited", sent_text,
                                doc_sent=doc_sent)
                            if rule:
                                rules.append(rule)
                continue
            comp = [g for g in from_prep.children if g.dep_ in ("pcomp", "pobj")]
            if not comp:
                continue
            action = _strip_lead(_subtree_text(comp[0]))
            # agent: passiiv -> nsubjpass; aktiiv 'prohibit X from' -> dobj
            subj = [c for c in tok.children if c.dep_ in ("nsubjpass", "dobj")]
            agent = (_sanitize_agent(_trim_agent_at_infinitive(
                _np_of_subject(subj[0], doc_sent))) if subj else "")
            # Keeluverb + 'from'-gerund struktuur ON ise deontiline signaal
            # (teema-sõltumatu) — väravat pole vaja.
            if action and not is_noise(sent_text, tok.lemma_, action, agent):
                rule = build_rule(agent, action, extract_condition(sent_text, doc_sent),
                                  "prohibition", tok.lemma_, sent_text, doc_sent=doc_sent)
                if rule:
                    rules.append(rule)
            continue

        # ── iter8 K8: EKSTRAPOSITSIOON — 'It is required that S be V' ──
        # Formaalne subjekt 'it' + ccomp-klausel: normi kandja on ccomp-i
        # subjekt, tegevus on ccomp-i predikaat (subjunktiiv 'be informed').
        if tok.lemma_ in OBLIGATION_VERBS and any(
                c.dep_ == "auxpass" for c in tok.children):
            # spaCy märgib ekstrapositsiooni 'it' kas expl või nsubjpass-na
            expl = next((c for c in tok.children
                         if (c.dep_ in ("expl", "nsubjpass", "nsubj")
                             and c.lower_ == "it")), None)
            ccomp = next((c for c in tok.children
                          if c.dep_ in ("ccomp", "xcomp")
                          and c.pos_ in ("VERB", "AUX")), None)
            if expl is not None and ccomp is not None:
                subj = next((c for c in ccomp.children
                             if c.dep_ in ("nsubj", "nsubjpass")), None)
                if subj is not None:
                    agent = _sanitize_agent(
                        _np_of_subject(subj, doc_sent)) or ""
                    # Tegevus = ccomp ILMA oma subjekti ja mark-tokensita
                    # (muidu agent⊆action-duplikaat lükkab reegli tagasi).
                    drop_ids = {t.i for t in subj.subtree}
                    drop_ids.update(c.i for c in ccomp.children
                                    if c.dep_ == "mark")
                    toks = [t for t in ccomp.subtree
                            if t.i not in drop_ids]
                    action = _strip_lead(
                        "".join(t.text_with_ws for t in toks)
                        .strip(" ,;:."))
                    if (agent and action and len(action) >= 5
                            and not is_noise(sent_text, tok.lemma_,
                                             action, agent)):
                        rule = build_rule(
                            agent, action,
                            extract_condition(sent_text, doc_sent),
                            "obligation", tok.lemma_, sent_text,
                            doc_sent=doc_sent)
                        if rule:
                            rules.append(rule)
                # Ekstrapositsioon tuvastatud -> A2 enam ei jooksuta;
                # muidu (tavaline nsubjpass-subjekt) jätku A2-ga.
                if expl is not None and ccomp is not None:
                    continue

        # ── A2: KOHUSTUS (require/mandate/oblige/obligate) — 'require X to Y' ──
        if tok.lemma_ in OBLIGATION_VERBS:
            # ``can by rule require`` expresses an institution's legal power,
            # not a presently activated obligation on the extracted object.
            if re.search(r"\bcan\s+(?:by\s+\w+\s+)?(?:require|mandate|obligate)\b",
                         sent_text, re.IGNORECASE):
                continue
            # Passiivne ``X is required (for/to ...)`` on juba terviklik
            # normatiivne predikaat. Seda ei tohi käsitleda require-verbi
            # objektina, sest ``for ...`` või ``to ...`` on siin täiend,
            # mitte uus tegevus, mida renderdada kujul ``X must for ...``.
            passive_subject = next(
                (child for child in tok.children if child.dep_ == "nsubjpass"),
                None,
            )
            passive_aux = any(child.dep_ == "auxpass" for child in tok.children)
            if tok.lemma_ in {"mandate", "mandates"}:
                subject = next((child for child in tok.children
                                if child.dep_ in ("nsubj", "nsubjpass")), None)
                if subject is not None:
                    subject_phrase = " ".join(t.text.lower() for t in subject.subtree)
                    if re.search(r"\b(?:program|survey|guidance|webinar|report)\b",
                                 subject_phrase):
                        continue

            # Sama allikasubjekti värav kehtib ka ``require that X Y`` puhul.
            # Ilma selleta muutuks kirjeldav lause ``The report requires that
            # operators submit ...`` otse normiks, sest ekstraktor vaataks
            # ainult embedded-klausli agenti ``operators``.
            source_subject = _m3_governing_subject(tok)
            normative_source = ""
            if (source_subject is not None
                    and source_subject.dep_ == "nsubj"):
                normative_source = _m3_normative_source_text(
                    source_subject, doc_sent,
                )
            # fixM9c: fixM8a2-erand (anafoorne/nimetatud allikas +
            # mandatiivne subjunktiiv) eraldi tunnusena -- seda rada
            # saab lisav2ravatega piirata ilma baas-rajata puutumata.
            _m8a2_except = (
                source_subject is not None
                and source_subject.pos_ in ("PRON", "PROPN")
                and any(_m8_is_mandative_clause(c)
                        for c in tok.children
                        if c.dep_ in ("ccomp", "advcl")))
            if (tok.lemma_ == "require" and source_subject is not None
                    and source_subject.lemma_.lower() in {"need", "needs"}):
                continue
            # fixM8a2: anafoorne pronoomen-subjekt (This requires that ...)
            # + mandatiivne subjunktiiv -- pronoomen viitab vahetult eelneval
            # nimetatud normatiivsele allikale ja subjunktiiv on iseseisev
            # deontika-t6end. fixM8b: ka PROPN-subjekt (nimetatud instrument);
            # fixM9c: erandi tingimus eelarvutatud (_m8a2_except).
            if (source_subject is not None
                    and any(child.dep_ == "ccomp" for child in tok.children)
                    and not _m8a2_except
                    and _m3_subject_is_non_normative(source_subject, doc_sent)):
                continue

            if passive_subject is not None and passive_aux:
                subject_text = (
                    _np_of_subject(passive_subject, doc_sent)
                    if os.environ.get(
                        "RULE_EXTRACTOR_M3_NP_SUBJECT", "1") == "1"
                    else _span_text(passive_subject.subtree))
                passive_be = next(
                    (child.text.lower() for child in tok.children
                     if child.dep_ == "auxpass"),
                    "are" if passive_subject.tag_ in ("NNS", "NNPS") else "is",
                )
                # 'will/would be required to' on KONTINGENT-tulevik, mitte
                # kategooriline kohustus -- sailita pinnas (fresh3 n=52:
                # 'you will be required to provide...' -> 'You must
                # provide...' tugevdas modaalsust). Renderdub verbatim
                # (vt _SURFACE_MODALS).
                if (os.environ.get("RULE_EXTRACTOR_M3_FUTURE_REQUIRED", "1")
                        == "1" and passive_be == "be"):
                    _fut = next(
                        (child.text.lower() for child in tok.children
                         if child.dep_ == "aux"
                         and child.lemma_.lower() in {"will", "would"}),
                        None,
                    )
                    if _fut:
                        passive_be = f"{_fut} be"
                passive_xcomp = next(
                    (child for child in tok.children
                    if child.dep_ in ("xcomp", "ccomp", "advcl")
                    and child.i > tok.i),
                    None,
                )
                # ``X is required to do Y`` expresses an obligation on X.
                # Keep X as the agent and use the infinitival complement as
                # the action; otherwise the passive subject is swallowed into
                # the action and the structured agent remains empty.
                if passive_xcomp is not None:
                    action = _strip_lead(_complete_subtree_text(passive_xcomp))
                    negated = any(child.dep_ == "neg" for child in tok.children)
                    complement_is_passive = (
                        passive_xcomp.tag_ == "VBN"
                        and any(child.dep_ == "auxpass"
                                for child in passive_xcomp.children)
                    )
                    subject_head = passive_subject.lemma_.lower()
                    prerequisite_subject = (
                        subject_head in _PREREQUISITE_REQUIRED_HEADS
                    )
                    if (not complement_is_passive
                            and subject_head in (
                                _M3_ABSTRACT_NECESSITY_SUBJECTS
                                | _M3_QUANTIFIED_NECESSITY_SUBJECTS
                            )):
                        continue
                    if prerequisite_subject and not complement_is_passive:
                        # Preserve prerequisite semantics without claiming
                        # that the permit/registration itself performs the
                        # infinitival action.
                        be = next(
                            (child.text.lower() for child in tok.children
                             if child.dep_ == "auxpass"),
                            "is",
                        )
                        requirement = (
                            f"{_cap_first(subject_text)} {be} "
                            f"{'not ' if negated else ''}required to {action}"
                        )
                        rule = build_rule(
                            "", requirement,
                            extract_condition(sent_text, doc_sent),
                            "exemption" if negated else "obligation",
                            f"{passive_be} {'not ' if negated else ''}required to",
                            sent_text,
                            doc_sent=doc_sent,
                        )
                        if rule:
                            rules.append(rule)
                        continue
                    if action and not is_noise(sent_text, tok.lemma_, action,
                                               subject_text):
                        rule = build_rule(
                            _sanitize_agent(subject_text), action,
                            extract_condition(sent_text, doc_sent),
                            "exemption" if negated else "obligation",
                            f"{passive_be} {'not ' if negated else ''}required to",
                            sent_text,
                            doc_sent=doc_sent,
                        )
                        if rule:
                            rules.append(rule)
                    continue
                # Keep only dependants of this passive predicate.  Reading all
                # later sentence tokens caused a fronted concessive exemption
                # (``Although X is not required, Y must ...``) to swallow the
                # independent main clause into the exemption action.
                tail_tokens = [
                    token for token in sorted(tok.subtree, key=lambda item: item.i)
                    if token.i > tok.i and token.pos_ != "PUNCT"
                ]
                tail = _span_text(tail_tokens) if tail_tokens else ""
                negated = any(child.dep_ == "neg" for child in tok.children)
                auxpass = next(
                    (child for child in tok.children if child.dep_ == "auxpass"),
                    None,
                )
                be = auxpass.text.lower() if auxpass is not None else (
                    "are" if passive_subject.tag_ in ("NNS", "NNPS") else "is"
                )
                if (os.environ.get("RULE_EXTRACTOR_M3_FUTURE_REQUIRED", "1")
                        == "1" and be == "be"):
                    _fut = next(
                        (child.text.lower() for child in tok.children
                         if child.dep_ == "aux"
                         and child.lemma_.lower() in {"will", "would"}),
                        None,
                    )
                    if _fut:
                        be = f"{_fut} be"
                if be in ("were", "was"):
                    required_phrase = f"{be} not required" if negated else f"{be} required"
                else:
                    required_phrase = f"{be} not required" if negated else f"{be} required"
                action = f"{_cap_first(subject_text)} {required_phrase}"
                if tail:
                    action = f"{action} {tail}"
                if action and not is_noise(sent_text, tok.lemma_, action, ""):
                    rule = build_rule(
                        "", action, extract_condition(sent_text, doc_sent),
                        "exemption" if negated else "obligation",
                        required_phrase, sent_text, doc_sent=doc_sent,
                    )
                    if rule:
                        rules.append(rule)
                continue

            # Aktiivne ``does/did not require`` ei väljenda siin positiivset
            # kohustust. Passiivne ``X is not required`` käsitleti ülal
            # vabastusena ja peab säilima.
            if any(child.dep_ == "neg" for child in tok.children):
                continue

            dobj = [c for c in tok.children if c.dep_ in ("dobj", "nsubjpass")]
            # tegevus = komplement AINULT predikaadi JÄRELT (väldib tagasi-parse'i)
            xcomp = [c for c in tok.children
                     if c.dep_ in ("xcomp", "ccomp", "advcl") and c.i > tok.i]
            xcomp_ids = set(t.i for t in xcomp[0].subtree) if xcomp else set()
            # agent = dobj nimisõnafraas ILMA komplemendita (väldib agent=action dubleerimist)
            if dobj:
                a_toks = [t for t in sorted(dobj[0].subtree, key=lambda x: x.i)
                          if t.i not in xcomp_ids]
                agent = _sanitize_agent(
                    _trim_agent_at_infinitive(_span_text(a_toks)))
            else:
                agent = ""
            # VÄRAV (teema-agnostiline): aktsepteeri kui (a) kanoonilne 'require X
            # to Y' struktuur (dobj + komplement = struktuurne kohustus) VÕI (b)
            # agentiivne subjekt. Mõlemad universaalsed (mitte domeeni-kontekst).
            if xcomp:
                comp = xcomp[0]
                csubj = next((c for c in comp.children
                              if c.dep_ in ("nsubj", "nsubjpass")), None)
                if comp.dep_ == "ccomp" and csubj is not None:
                    # 'require that X do Y' -> agent = X, tegevus = Y (verbist
                    # edasi); muidu subjekt dubleerub ('must the requirements
                    # contain...'). Struktuurne kohustus — lisaväravat pole vaja.
                    subj_end = max(t.i for t in csubj.subtree)
                    agent = _sanitize_agent(_trim_agent_at_infinitive(
                        _span_text(csubj.subtree)))
                    action = _span_text(
                        _projected_subtree_tokens(comp, min_i=subj_end + 1))
                    if (os.environ.get("RULE_EXTRACTOR_M3_REQUIRE_NEED", "1")
                            == "1" and comp.lemma_.lower() == "need"):
                        # 'require that X need to be Ved' -- 'need to' on
                        # tautoloogiline kiht require all; muidu tekib
                        # 'must need to be Ved' modaalide virn (P021234).
                        need_comp = next(
                            (c for c in comp.children
                             if c.dep_ in ("xcomp", "ccomp") and c.i > comp.i),
                            None,
                        )
                        if need_comp is not None:
                            action = _span_text(
                                _projected_subtree_tokens(need_comp))
                elif not dobj:
                    # fixM8a: mandatiivne that-klausel parsitakse vahel
                    # advcl/conj-na (requires that all toilets be labeled) --
                    # M3 ccomp-haru ei k2i; struktuurne subjunktiiv-t6end.
                    rules.extend(
                        _m8_require_that_rules(tok, sent_text, doc_sent))
                    continue
                else:
                    # ``require X to Y`` is deontic only when X can bear the
                    # duty, unless a legal/institutional source explicitly
                    # imposes a requirement on a non-agent proposition.
                    object_is_agentive = _m3_required_object_is_agentive(
                        dobj[0]
                    )
                    explicit_source = _m3_has_explicit_normative_source(
                        source_subject, doc_sent
                    )
                    if not object_is_agentive and not explicit_source:
                        continue
                    complement_action = _strip_lead(
                        _complete_subtree_text(comp)
                    )
                    complement_is_passive = (
                        comp.tag_ == "VBN"
                        and any(child.dep_ == "auxpass"
                                for child in comp.children)
                    )
                    if not object_is_agentive and not complement_is_passive:
                        np_text = agent or _span_text(dobj[0].subtree)
                        be = "are" if dobj[0].tag_ in ("NNS", "NNPS") else "is"
                        action = (
                            f"{_cap_first(np_text)} {be} required to "
                            f"{complement_action}"
                        )
                        agent = ""
                    else:
                        action = complement_action
            elif dobj:
                # 'requires <NP>' (nominalisatsioon, verbita komplement) ->
                # 'NP is required.' Varem sai agent JA action sama NP ->
                # 'The replacement of lead pipes must the replacement of...' praht.
                # AINULT pea-predikaat (ROOT/conj-ahel): sissepõimitud 'require'
                # (relcl 'an Order which required X'; advcl 'before a buyer is
                # obligated under a contract') kirjeldab/piirab, ei kehtesta normi.
                node, hops = tok, 0
                while node.dep_ == "conj" and node.head is not node and hops < 6:
                    node = node.head
                    hops += 1
                if node.dep_ != "ROOT":
                    continue
                if dobj[0].pos_ == "PRON":
                    continue                    # relatiivpronoomen 'that/which' dobj
                # Aktiivse nominal-require konstruktsiooni grammatiline subjekt
                # on nõude allikas, mitte adressaat: ``The agency requires an
                # application`` ei ütle, kes peab taotluse esitama. Säilitame
                # nõutava propositsiooni, kuid ei leiuta normikandjat.
                subject = next((child for child in tok.children
                                if child.dep_ in ("nsubj", "nsubjpass", "csubj")), None)
                # A heading fragment (``Requires information ...``) has no
                # normative source, while a clausal subject (``Determining X
                # requires Y``) expresses ordinary necessity rather than an
                # obligation imposed by an actor or legal source.
                if subject is None or subject.dep_ == "csubj":
                    continue
                if _m3_subject_is_non_normative(subject, doc_sent):
                    continue
                agent = ""
                np_text = _span_text(dobj[0].subtree)
                # raha-NP ('obligate the remaining $93 million') = vahendite
                # sidumine, mitte deontiline kohustus; mitte-tähega algav NP ei
                # moodusta puhast 'NP is required' klauslit
                if ("$" in np_text or dobj[0].ent_type_ == "MONEY"
                        or not np_text[:1].isalpha()):
                    continue
                be = "are" if dobj[0].tag_ in ("NNS", "NNPS") else "is"
                action = f"{_cap_first(np_text)} {be} required"
            else:
                continue
            action = _strip_lead(action)
            action = _restore_omitted_acronym_alternative(
                action, sent_text
            )
            # fixM9c: eranditee tegevuse tasakaalustamata jutum2rk on
            # poolitatud tsitaat (P008977) -> torakas. Valvur:
            # RULE_EXTRACTOR_FIXM9C_QUOTE=0.
            if (_m8a2_except
                    and os.environ.get("RULE_EXTRACTOR_FIXM9C_QUOTE", "1")
                    == "1"
                    and action.count(chr(34)) % 2 == 1):
                continue
            if action and not is_noise(sent_text, tok.lemma_, action, agent):
                rule = build_rule(agent, action, extract_condition(sent_text, doc_sent),
                                  "obligation", tok.lemma_, sent_text,
                                  doc_sent=doc_sent,
                                  normative_source=normative_source)
                if rule:
                    rules.append(rule)
            # fixM8c: koordineeritud that-klauslid ("requires that X be A,
            # and that Y be B") -- esimene klausel l2bis M3 A2 ccomp-haru,
            # teine (conj) j22b muidu k2sitlemata. Esimene v2listatakse
            # exclude_ids-ga (duplikaat-v2ltimine).
            _m8_handled = {xcomp[0].i} if xcomp else set()
            rules.extend(_m8_require_that_rules(
                tok, sent_text, doc_sent, exclude_ids=_m8_handled))

    # -- Muster A3 (iter9 fixF): skoop-erandid ilma modaalita --
    #   'X does not apply to Y'   -> 'Y is exempt from X'  (suuna-poore!)
    #   'X is not subject to Y'   -> 'X is exempt from Y'
    #   'X is exempt from Y'      -> 'X is exempt from Y'
    # Grammatiline ja teema-sobtumatu: eitatud pohiklausli 'apply to' voi
    # kopula + 'not subject to' / 'exempt from'.
    for tok in doc_sent:
        if tok.pos_ not in ("VERB", "AUX", "ADJ"):
            continue
        if _m3_predicate_is_embedded(tok):
            continue
        # acomp-adjektiivi pea (kopula 'are') voib olla alistatud
        # ('products that ARE not subject to X' -- relcl) -- kontrolli pead.
        # A3 jaoks on relcl/acl-sisene 'subject/exempt' kirjeldav
        # modifikaator, mitte norm (M3 uldvärav jatab relcl/acl valja).
        if tok.dep_ == "acomp" and tok.head is not tok:
            _h = tok.head
            if (_h.dep_ in ("relcl", "acl")
                    or _m3_predicate_is_embedded(_h)):
                continue
        agent_tok = None   # vabastuse saaja
        scope_tok = None   # noue, miltest vabastatakse
        if (tok.lemma_.lower() == "apply" and tok.pos_ == "VERB"
                and any(c.dep_ == "neg" for c in tok.children)):
            subj = next((c for c in tok.children if c.dep_ == "nsubj"),
                        None)
            prep = next((c for c in tok.children
                         if c.dep_ == "prep" and c.lemma_.lower() == "to"),
                        None)
            pobj = (next((c for c in prep.children if c.dep_ == "pobj"),
                         None) if prep is not None else None)
            if subj is None or pobj is None:
                continue
            agent_tok, scope_tok = pobj, subj
        elif (tok.lemma_.lower() == "subject" and tok.pos_ == "ADJ"
                and tok.dep_ == "acomp"
                and tok.head.lemma_.lower() == "be"
                and any(c.dep_ == "neg" for c in tok.head.children)):
            # 'X are not subject to Y': neg+nsubj kinnituvad kopula kulge.
            subj = next((c for c in tok.head.children
                         if c.dep_ in ("nsubj", "nsubjpass")), None)
            prep = next((c for c in tok.children
                         if c.dep_ == "prep" and c.lemma_.lower() == "to"),
                        None)
            pobj = (next((c for c in prep.children if c.dep_ == "pobj"),
                         None) if prep is not None else None)
            if subj is None or pobj is None:
                continue
            agent_tok, scope_tok = subj, pobj
        elif (tok.lemma_.lower() == "exempt" and tok.pos_ in ("ADJ", "VERB")
                and tok.dep_ in ("acomp", "ROOT", "conj")
                and tok.head.lemma_.lower() == "be"
                and not any(c.dep_ == "neg" for c in tok.head.children)):
            subj = next((c for c in tok.head.children
                         if c.dep_ in ("nsubj", "nsubjpass")), None)
            prep = next((c for c in tok.children
                         if c.dep_ == "prep"
                         and c.lemma_.lower() == "from"), None)
            pobj = (next((c for c in prep.children if c.dep_ == "pobj"),
                         None) if prep is not None else None)
            if subj is None or pobj is None:
                continue
            agent_tok, scope_tok = subj, pobj
        if agent_tok is None:
            continue
        agent = (_np_of_subject(agent_tok, doc_sent)
                 or _span_text(agent_tok.subtree))
        scope_np = (_np_of_subject(scope_tok, doc_sent)
                    or _span_text(scope_tok.subtree))
        if not agent or not scope_np:
            continue
        be = ("are" if agent_tok.tag_ in ("NNS", "NNPS")
              or agent_tok.text.lower() in ("they", "these", "those")
              else "is")
        if is_noise(sent_text, "", scope_np, agent):
            continue
        rule = build_rule(agent, scope_np,
                          extract_condition(sent_text, doc_sent),
                          "exemption", f"{be} exempt from", sent_text,
                          doc_sent=doc_sent)
        if rule:
            rules.append(rule)

    # -- Muster A4 (iter9 fixH): soovitus-raam --
    # 'EPA recommends that anyone ... contact ...' (subjunktiiv)
    # 'CDC recommends that residents should see ...' (modaal)
    # ccomp oma subjektiga = soovitus-norm; agent on ccomp subjekt.
    for tok in doc_sent:
        if (tok.pos_ != "VERB"
                or tok.lemma_.lower() not in _RECOMMEND_FRAME_LEMMAS):
            continue
        if _m3_predicate_is_embedded(tok):
            continue
        if not any(c.dep_ == "nsubj" for c in tok.children):
            continue
        ccomp = next((c for c in tok.children if c.dep_ == "ccomp"),
                     None)
        if ccomp is None:
            continue
        # iter9 fixJ: EITATUD raam ('We do not recommend that you open...')
        # on soovituse eitus -- sisu renderdamine pooreks tahenduse.
        if any(c.dep_ == "neg" for c in tok.children):
            continue
        subj = next((c for c in ccomp.children
                     if c.dep_ in ("nsubj", "nsubjpass")), None)
        if subj is None:
            continue
        # fixJ: AINULT paljas subjunktiiv (ccomp root baaskujul, ilma
        # finiit-aux'ita). Indikatiiv ('suggests that mold IS growing')
        # on vaidevait, mitte soovitus; modaaliga ccomp kasi labi M1
        # (_modal_is_embedded soovitus-erand).
        if ccomp.tag_ != "VB":
            continue
        # 'do not V' on eitatud subjunktiiv -- lubatud, renderdub 'should not';
        # muud finiit-aux'id ('is growing') teevad indikatiivi (vaide) -> vahele.
        _auxes = [c for c in ccomp.children if c.dep_ in ("aux", "auxpass")]
        _neg = [c for c in ccomp.children if c.dep_ == "neg"]
        if _auxes and not (len(_auxes) == 1 and _auxes[0].lemma_.lower() == "do"
                           and _neg):
            continue
        agent = (_np_of_subject(subj, doc_sent)
                 or _span_text(subj.subtree))
        neg_tok = next((c for c in ccomp.children if c.dep_ == "neg"),
                       None)
        modal_txt = "should not" if neg_tok is not None else "should"
        mtype = "prohibition" if neg_tok is not None else "obligation"
        excl = set(t.i for t in subj.subtree)
        if neg_tok is not None:
            excl.add(neg_tok.i)
        # 'do not V' subjunktiivis 'do' ei kuulu tegevusse
        excl.update(c.i for c in ccomp.children if c.dep_ == "aux")
        atoks = [t for t in ccomp.subtree
                 if t.i not in excl and t.i >= ccomp.i
                 and t.dep_ not in ("mark", "punct")]
        action = _span_text(atoks).strip(" ,;:.") if atoks else ""
        if not action or len(action) < 5:
            continue
        if is_noise(sent_text, modal_txt, action, agent):
            continue
        rule = build_rule(agent, action,
                          extract_condition(sent_text, doc_sent),
                          mtype, modal_txt, sent_text, doc_sent=doc_sent)
        if rule:
            rules.append(rule)

    resolved = []
    for rule in rules:
        if _m3_action_is_bare_passive_requirement(rule):
            continue
        repaired = _m3_reanchor_inner_modal(rule, sent_text, doc_sent)
        if repaired is _M3_DROP:
            continue
        resolved.append(rule if repaired is None else repaired)
    return resolved


# ============================================================
# METHOD 5: OPERATSIOONIREEGLID (otsustusreegel, mitte ainult deontic)
# ============================================================
# Reegli-signaal triggerid (PassA RULE_SIGNAL): NEVER/DO NOT -> keeld, ALWAYS ->
# kohustus, IMMEDIATELY/ASAP -> kiire kohustus. Need annavad PALJALE imperatiivile
# normatiivse signaali -> opereeritav reegel. ILMA triggerita imperatiivi EI võeta
# (väldib nav-müra 'consult page'). Nav-värav lisaks.
_SIG_NEG = re.compile(r"\b(do not|don't|never)\b", re.IGNORECASE)
_SIG_ALWAYS = re.compile(r"\balways\b", re.IGNORECASE)
_SIG_URGENT = re.compile(
    r"\b(immediately|as soon as possible|right away|without delay|at once)\b",
    re.IGNORECASE)
_NAV_VERBS_OP = {"consult", "read", "see", "visit", "find", "discover", "register",
                 "explore", "contact", "download", "subscribe", "browse", "access",
                 "learn", "review", "watch", "view", "refer", "navigate", "search"}
_NAV_OBJ_OP = re.compile(
    r"\b(page|site|website|web|resource|news|release|webinar|booklet|guide|document|"
    r"link|more|section|list|tool|calculator|map|portal|index|topics?|directory|"
                 r"brochure|factsheet)\b", re.IGNORECASE)
_UI_INSTRUCTION_RE = re.compile(
    r"\b(?:refresh|reload|leave|close|click|scroll|type|select|enter|submit)\b"
    r"[^.!?]{0,100}\b(?:page|browser|form|field|window|screen|tip|button)\b",
    re.IGNORECASE)
_TRIGGER_STRIP = {"never", "always"}


def _imperative_root(doc_sent):
    """Ehtne imperatiiv-juurverb: VB ILMA subjektita ja ILMA modaal/finiitse aux-ita
    (ainult 'do' lubatud, nt 'do not enter'). Välistab 'you can't see' (modaal-
    klausel, MITTE imperatiiv -> väldib cannot/can't lekkimist) ja infinitiivi 'to X'.
    Ainult ROOT/conj (mitte ccomp/advcl = sissepõimitud)."""
    for t in doc_sent:
        # VB = imperatiiv; VBP = spaCy märgib lühikese imperatiivi vahel olevikuks
        # (nt 'Always wear') — subjektita VBP on praktikas imperatiiv.
        if t.pos_ != "VERB" or t.tag_ not in ("VB", "VBP"):
            continue
        if t.dep_ not in ("ROOT", "conj"):
            continue
        if any(node.dep_ == "csubj" for node in t.subtree):
            continue                                  # väide, mitte imperatiiv
        # Jagatud subjekt konj-ahela kaudu -> FINIITNE klausel, mitte imperatiiv.
        # 'if you... and need help' -> 'need' conj 'are', 'are' nsubj 'you' -> välista
        # (andis prahti 'must need emergency help'). Koordineeritud imperatiivid
        # ('Freeze X and use Y') jäävad: konj-juurel pole subjekti.
        node, hops = t, 0
        while node.dep_ == "conj" and node.head is not node and hops < 6:
            node = node.head
            hops += 1
        if t.dep_ == "conj" and node.dep_ != "ROOT":
            continue                                  # coordinated infinitive/xcomp
        if any(c.dep_ in ("nsubj", "nsubjpass") for c in node.children):
            continue                                  # klausli subjekt olemas -> mitte imperatiiv
        bad_aux = any(c.dep_ in ("aux", "auxpass") and c.lemma_ != "do"
                      and (c.tag_ in ("MD", "VBZ", "VBP", "VBD") or c.lemma_ == "to")
                      for c in t.children)
        if bad_aux:
            continue                                  # modaal/finiitne/infinitiiv -> pole imperatiiv
                                                       # ('do' lubatud: 'do not enter')
        return t
    return None


def _imperative_action_tokens(root, keep_temporal_advcl=False):
    """Imperatiivi tegevustokenid, säilitades sisemise eituse."""
    excluded = set()
    # Relative and participial clauses attached to the object are part of the
    # regulated action (``inspect containers that store waste``). A ccomp is
    # also part of the action unless it is explicitly conditional; this keeps
    # complements such as ``ensure scraps are covered`` intact.
    conditional_marks = {"if", "when", "unless", "until", "before", "after",
                         "once", "provided"}
    temporal_marks = {"until", "before", "after"}
    for child in root.children:
        if child.dep_ == "advcl":
            # Ajapiirang ('until/before/after') EI OLE tingimus (iter1 otsus,
            # vt RULE_EXTRACTOR_NO_TEMPORAL_COND) — kui M5 on lause emiteerida
            # otsustanud, JAAB ajaklausel tegevusse (verbatim). Karbitakse
            # ainult MITTE-ajalise markeriga advcl; markerita advcl-taiend
            # (nt koreferentsi umberparsimisel juurde kleepunud 'tested and
            # safe to use') kuulub ajaklausli sisse ja samuti jaab.
            if keep_temporal_advcl:
                child_marks = {c.lemma_.lower() for c in child.children
                               if c.dep_ in {"mark", "advmod"}}
                if not (child_marks & (conditional_marks - temporal_marks)):
                    continue
            excluded.update(t.i for t in child.subtree)
        elif (child.dep_ == "ccomp"
                and any(c.dep_ in {"mark", "advmod"}
                        and c.lemma_.lower() in conditional_marks
                        for c in child.children)):
            excluded.update(t.i for t in child.subtree)
    return [
        t for t in sorted(root.subtree, key=lambda x: x.i)
        if t.i >= root.i and t.i not in excluded
        # spaCy märgendab infinitiivi ``to`` abiverbina, kuid see on tegevuse
        # tekstiline osa (``try to level``, ``to help``) ja tuleb säilitada.
        if (t.dep_ != "punct"
        and not (t.dep_ == "aux" and t.lemma_.lower() != "to"))
        and not (t.dep_ == "neg" and t.head.i == root.i)
        and t.lemma_.lower() not in _TRIGGER_STRIP
    ]


def _imperative_has_postposed_condition(root):
    """Kas imperatiivi järel on ``if/until/before/...`` tingimuslause?"""
    return bool(_imperative_postposed_condition_marks(root))


def _imperative_postposed_condition_marks(root):
    """Tagasta imperatiivile järgnevate tingimusmarkerite lemmade hulk.

    Skaneerib ainult JUURVERBI LAUSET. Varem skaneeriti ``root.doc``'d
    ehk KOGU dokumenti, mistõttu pikal veebilehel summutus iga M5-reegel,
    kui dokumendis hiljem esines suvaline 'if'/'when'/'until' (iter6
    gap3: 'Never use a generator ...' kadus lehekontekstis).
    Valvur: RULE_EXTRACTOR_M5_POSTPOSED_SENT_SCOPE=0 taastab vana
    dokumendi-ulatuse käitumise.
    """
    marks = {"if", "when", "unless", "once", "provided", "until",
             "before", "after", "while"}
    if os.environ.get("RULE_EXTRACTOR_M5_POSTPOSED_SENT_SCOPE", "1") == "1":
        try:
            tokens = root.sent
        except ValueError:
            tokens = root.doc
    else:
        tokens = root.doc
    found = set()
    for token in tokens:
        if token.i <= root.i or token.lemma_.lower() not in marks:
            continue
        if token.dep_ == "mark" and token.head.dep_ in {"advcl", "ccomp"}:
            found.add(token.lemma_.lower())
    return found


def _token_reaches_root(token, root):
    """Kas token kuulub sama imperatiivse klausli sõltuvuspuusse?"""
    node = token
    for _ in range(12):
        if node.i == root.i:
            return True
        if node.head is node:
            return False
        node = node.head
    return False


def _action_from_modal_subtree(doc_sent, abs_modal_start, abs_modal_end):
    """M1 tegevus modaali juhitud põhiverbi alampuust.

    Toortekst modaali järel võib sisaldada järgmise klausli, tingimuse või
    veebilehe sabateksti. Sõltuvuspuu annab tegevusele väiksema ja kontrollitava
    ulatuse; tingimuslikud ``advcl``-harud eemaldatakse tegevusest.
    """
    modal = _find_modal_token(doc_sent, abs_modal_start)
    if modal is None:
        return ""
    head = _modal_head_verb(doc_sent, abs_modal_start)
    if head is None or head.i <= modal.i:
        return ""
    if os.environ.get("RULE_EXTRACTOR_NO_TEMPORAL_COND", "1") == "1":
        # Iteratsioon 2: before/after/until on ajapiirang, mitte tingimus -
        # ajaklausel JAAB tegevusse (verbatim sailib, ei "IF before..." viga).
        condition_marks = {"if", "when", "whenever", "once", "unless",
                           "provided"}
    else:
        condition_marks = {"if", "when", "whenever", "once", "unless",
                           "provided", "before", "after", "until"}
    if _PREP_COND_RESCUE_RE.match(doc_sent.text):
        # The fronted condition is stored globally. Later guards remain with
        # their action or alternative, even when the parser attaches them to
        # the same predicate. Prefix tokens are excluded by min_char below.
        condition_marks = set()
    tokens = _projected_subtree_tokens(
        head, min_char=abs_modal_end, condition_marks=condition_marks)
    if os.environ.get("RULE_EXTRACTOR_PUNCT_NOUN_TRIM", "1") == "1":
        # Parse-jama: nimisõna dep='punct' ('... by the adult sponsors/
        # co-sponsors Frequently Asked Questions' - kokkukleepunud
        # pealkiri) ei kuulu tegevusse; eemalda kogu selle alampuu.
        junk = set()
        for token in list(tokens):
            if token.dep_ == "punct" and token.pos_ in {"NOUN", "PROPN"}:
                junk.update(d.i for d in token.subtree)
        if junk:
            tokens = [t for t in tokens if t.i not in junk]
    # A coordinated predicate with its own modal is a separate M1 rule. Do not
    # duplicate it inside the current action (``must A but should B``).
    foreign = set()
    for token in list(tokens):
        if token.i == head.i or token.dep_ not in {"conj", "parataxis"}:
            continue
        if any(child.dep_ == "aux" and child.tag_ == "MD"
               for child in token.children):
            foreign.update(descendant.i for descendant in token.subtree)
            coordinators = [
                child for child in token.head.children
                if child.dep_ == "cc" and token.head.i < child.i < token.i
            ]
            if coordinators:
                foreign.add(max(coordinators, key=lambda child: child.i).i)
    if foreign:
        tokens = [token for token in tokens if token.i not in foreign]
    # The dependency subtree already bounds the action to the predicate and
    # its arguments. Do not cut a citation, parenthesis or coordinated tail at
    # an arbitrary character position.
    return _selected_span_text(tokens) if tokens else ""


def _condition_from_modal_subtree(doc_sent, abs_modal_start):
    """M1 spaCy-varutee markeriga tingimusliku ``advcl`` jaoks."""
    head = _modal_head_verb(doc_sent, abs_modal_start)
    if head is None:
        return None
    marks = {"if", "when", "whenever", "once", "unless", "provided"}
    for child in head.children:
        if child.dep_ != "advcl":
            continue
        mark = next((c for c in child.children
                     if c.dep_ in {"mark", "advmod"}
                     and c.lemma_.lower() in marks), None)
        if mark is None:
            continue
        # iter7: 'as if'-võrdlus ja interrogatiivne if (teadmis-verb)
        # pole tingimus — samad valvurid kui _dependency_condition_matches.
        if (mark.lemma_.lower() in {"if", "though"}
                and mark.i > 0
                and mark.doc[mark.i - 1].lemma_.lower() == "as"):
            continue
        if (mark.lemma_.lower() == "if"
                and head.lemma_.lower() in _INQUIRY_VERBS):
            continue
        tokens = sorted(_conditional_subtree(child), key=lambda t: t.i)
        tokens = [t for t in tokens if t.i != mark.i and not (
            t.pos_ == "PUNCT" and t.text in {".", "?", "!"})]
        condition = _span_text(tokens).strip(" ,;:.!?")
        if len(condition) >= 5 and _toks_have_verb(tokens):
            return {
                "keyword": mark.lemma_.lower(),
                "text": condition,
                "negated": mark.lemma_.lower() == "unless",
            }
    return None


def _operational_signals(doc_sent, root):
    """Leia M5 signaalid ainult imperatiivse juurverbi klauslist."""
    relevant = [t for t in doc_sent if _token_reaches_root(t, root)]
    neg = any(t.dep_ == "neg" and t.head.i == root.i for t in relevant)
    neg = neg or any(t.lemma_.lower() == "never" and t.head.i == root.i
                     for t in relevant)
    always = any(t.lemma_.lower() == "always" and t.head.i == root.i
                 for t in relevant)
    urgent_words = {"immediately", "right", "away", "delay", "once"}
    urgent = any(t.lemma_.lower() in urgent_words and t.head.i == root.i
                 for t in relevant)
    # Mitmesõnalised kiirussignaalid võivad spaCy-s saada erineva pea; lubame
    # need ainult siis, kui fraas paikneb samas lauses enne või vahetult pärast
    # imperatiivset juurverbi, mitte suvalises alistatud klauslis.
    if not urgent:
        root_text = doc_sent.text[root.idx - doc_sent.start_char:]
        urgent = bool(_SIG_URGENT.search(root_text[:100]))
    return neg, always, urgent


def _imperative_is_quoted_or_labelled(sent_text, doc_sent, root):
    """Reject quoted imperatives and title/label fragments in M5.

    ``... "or do not come into contact with" ...`` is descriptive text, not
    a direct instruction.  Likewise, a prefix such as ``Parking:`` or a
    heading followed by an en dash belongs to the document layout, not to the
    regulated action span.
    """
    quote_tokens = [t for t in doc_sent
                    if t.text in {'"', "'", "“", "”", "‘", "’", "``", "''"}]
    if len(quote_tokens) >= 2:
        for left, right in zip(quote_tokens[::2], quote_tokens[1::2]):
            if left.i < root.i < right.i:
                return True

    prefix = sent_text[:root.idx - doc_sent.start_char].strip()
    if prefix and re.search(r"(?:[:\u2013\u2014]|\s[-]\s)\s*$", prefix):
        return True

    # Short title with an attribution in parentheses, e.g. a linked EPA/ATSDR
    # resource title. It lacks a sentence-final mark and is not an instruction.
    if (not re.search(r"[.!?]\s*$", sent_text)
            and re.search(r"\([^)]{1,100}\)\s*$", sent_text)
            and len(doc_sent) <= 16):
        return True
    return False


# ============================================================
# ŽANRI-PROFIILID (dokumendi-tasemel deterministlik otsustus)
# ============================================================
# Method 5 imperatiivi-trigger-nõue (NEVER/ALWAYS/DO NOT/IMMEDIATELY) on
# häälestatud PRAEGUSE korpuse jaoks (EPA veebi-raapimine, palju nav-müra:
# 'Learn more', 'Visit our website') — paljas imperatiiv ILMA triggerita
# jäetakse vahele, sest nav-lause on süntaktiliselt eristamatu ehtsast
# operatsioonireeglist. Kasutusjuhendi-/SOP-tüüpi tekstis on olukord
# VASTUPIDINE: paljas imperatiiv ('Ensure containers are labeled') ON juba
# ise piisav signaal ja nav-müra on haruldane -- trigeri nõudmine tekitaks
# alakatvuse, mitte täpsust. Otsus TEHAKSE lehe/dokumendi enda lause-
# statistikast (nav-tihedus, imperatiivi-tihedus, modaali-tihedus), MITTE
# käsitsi žanri-sildistusest -- sama teema-sõltumatuse põhimõte, mis
# ülejäänud väravates (vt deontic_lexicon.py docstring).
GENRE_WEB = "web"
GENRE_MANUAL = "manual"

_GENRE_MIN_SENTENCES = 5            # liiga lühike leht -> statistika ebausaldusväärne
_GENRE_NAV_DENSITY_MIN = 0.05        # nav-lause/lause -> jääb web-žanriks
_GENRE_IMPERATIVE_DENSITY_MIN = 0.30  # bare-imperatiivi-lause/lause (ehtne SOP: valdav enamus, mitte lihtsalt 'üle poole')
_GENRE_MODAL_DENSITY_MAX = 0.05      # palju modaale -> ikka regulatiivne prosa, mitte SOP

# EPA veebilehtede korduv CTA-/vormi-praht ('Contact Us about X', 'Learn more',
# 'Sign up for...', 'View the final rule', 'Leave this field blank') on
# süntaktiliselt EHTNE bare imperatiiv, aga sisuliselt nav-müra -- ei matchi
# _NAV_OBJ_OP kitsast nimisõnaloendit (objekt on 'us'/'rule'/'field', mitte
# 'page'/'site'). Leid: 60-lehelisel pistelisel EPA-valimil klassifitseerus
# ilma selle värava 6/60 (10%) valesti 'manual'-iks, KÕIK 'Contact Us' jms
# domineeritud (14.08.2026 audit). Eraldi loend M5 enda nav-värava kõrval,
# et mitte muuta M5 juba kalibreeritud käitumist.
_GENRE_CTA_RE = re.compile(
    r"\b(contact us|learn more|learn about|sign up|join the|subscribe|"
    r"register for|view the|read the|send us|explore|click here|click to|"
    r"leave this field|rsvp|follow us|for more information)\b", re.IGNORECASE)


def classify_genre(doc):
    """Lehe žanr deterministlikult lause-statistikast: GENRE_WEB (vaikimisi,
    konservatiivne) või GENRE_MANUAL (bare-imperatiivid lubatud triggerita).

    'Puuduv > vale' kehtib ka žanri-otsuse enda kohta: ebaselge/lühike/
    nav-tihe leht -> alati GENRE_WEB, sest valepositiivne 'manual' laseks
    nav-müra läbi Method 5 kaudu."""
    sents = list(doc.sents)
    n = len(sents)
    if n < _GENRE_MIN_SENTENCES:
        return GENRE_WEB
    nav_hits = imperative_hits = modal_hits = 0
    for sent in sents:
        sent_text = sent.text
        if (_GENRE_CTA_RE.search(sent_text)
                or (_NAV_OBJ_OP.search(sent_text)
                    and any(t.lemma_.lower() in _NAV_VERBS_OP for t in sent))):
            nav_hits += 1
        if _imperative_root(sent) is not None:
            imperative_hits += 1
        if DEONTIC_RE.search(sent_text):
            modal_hits += 1
    if nav_hits / n >= _GENRE_NAV_DENSITY_MIN:
        return GENRE_WEB
    if (imperative_hits / n >= _GENRE_IMPERATIVE_DENSITY_MIN
            and modal_hits / n <= _GENRE_MODAL_DENSITY_MAX):
        return GENRE_MANUAL
    return GENRE_WEB


def extract_operational_from_sentence(sent_text, doc_sent, genre=GENRE_WEB):
    """Method 5: operatsioonireegel reegli-signaaliga imperatiivist (PassA-stiil).
    NEVER/DO NOT -> keeld; ALWAYS -> kohustus; IMMEDIATELY/ASAP -> kiire kohustus.
    Subjekt = 'you' (implitsiitne adressaat). GENRE_WEB: ainult trigeriga (paljas
    imperatiiv = nav-müra risk -> vahele jäetud). GENRE_MANUAL: paljas imperatiiv
    ON juba piisav signaal (vt classify_genre). Nav-värav kehtib MÕLEMAL juhul."""
    rules = []
    # Kui IMPERATIIVIGA SAMAS klauslis on finiitne modaal, ei ole see M5
    # paljas imperatiiv. Run-on-segmentatsioon võib muidu leida järgneva
    # verbi valesti imperatiivse juurena ja muuta kirjeldava
    # ``may not provide`` keelu-reegliks. Modaal ALISTATUD klauslis
    # ('Do not combine X, as this may produce Y') on pohjendus, mitte
    # imperatiivi modaalsus -- sellised imperatiivid on kehtivad (iter9 fixE).
    _m5_embedded = {"advcl", "relcl", "ccomp", "acl", "xcomp", "pcomp"}

    def _md_in_main_clause(tok):
        node, seen = tok, set()
        while node is not None and node.i not in seen:
            seen.add(node.i)
            if node.dep_ in _m5_embedded:
                return False
            if node.head is node:
                break
            node = node.head
        return True

    if any(t.tag_ == "MD" and _md_in_main_clause(t) for t in doc_sent):
        return rules
    root = _imperative_root(doc_sent)
    if root is None:
        return rules
    if _imperative_is_quoted_or_labelled(sent_text, doc_sent, root):
        return rules
    neg, always, urgent = _operational_signals(doc_sent, root)
    bare_manual = genre == GENRE_MANUAL and not (neg or always or urgent)
    if not (neg or always or urgent or bare_manual):
        return rules                                  # pole reegli-signaali
    # Tingimuslik pealkiri kuulub M5a-le, mitte kategoorilisele M5-le.
    if re.match(
            r"^\s*(?:if|when|whenever|in case of|in the event of)\b"
            r"[^:]{3,120}:\s*",
            sent_text, re.IGNORECASE):
        return rules
    # Fronted comma conditionals belong to M2/M4. Do not let a malformed
    # dependency parse fold the condition into the imperative action.
    if re.match(
            r"^\s*(?:if|when|whenever|once|unless|while|until|before|after)\b"
            r"[^,]{3,180},\s*(?:do\s+not|don't|never|always|immediately)\b",
            sent_text, re.IGNORECASE):
        return rules
    a_toks = _imperative_action_tokens(root)
    action = _span_text(a_toks).strip(" ,;:.")
    # ``Please`` is a politeness marker, not part of the regulated act.
    action = re.sub(r"^please\s+", "", action, flags=re.IGNORECASE)
    # TINGIMUSLIK lause kuulub Method 2/4-le -> ära emiteeri poolikut KATEGOORILIST
    # reeglit (mis kaotaks tingimuse). Nt 'ALWAYS CALL 911 if you are in danger' ->
    # Method 4 annab 'IF danger THEN CALL 911'; Method 5 EI tohi lisada 'must CALL 911'.
    _cond_marks = {
        "if", "when", "unless", "once", "whenever", "provided",
        "until", "before", "after",
    }
    _temporal_cond_marks = {"until", "before", "after"}
    root_advcl_marks = set()
    for ch in root.children:
        if ch.dep_ == "advcl":
            root_advcl_marks.update(
                g.lemma_.lower() for g in ch.children
                if g.dep_ == "mark" and g.lemma_.lower() in _cond_marks)
    postposed_marks = _imperative_postposed_condition_marks(root)
    if os.environ.get("RULE_EXTRACTOR_M5_TEMPORAL_ADVCL", "1") == "1":
        all_cond_marks = root_advcl_marks | postposed_marks
        if all_cond_marks - _temporal_cond_marks:
            return rules
        if all_cond_marks:
            # Ainult AJAPIIRANG ('until/before/after'): see EI OLE tingimus
            # (iter1 otsus, vt RULE_EXTRACTOR_NO_TEMPORAL_COND) ja M4 ei kata
            # neid markereid — ilma erandita lause KAOB täielikult (iter6
            # gap2: 'Do not drink or wash ... until it is tested ...').
            # Ajaklausel jaab tegevusse verbatim.
            a_toks = _imperative_action_tokens(root, keep_temporal_advcl=True)
            action = _span_text(a_toks).strip(" ,;:.")
            action = re.sub(r"^please\s+", "", action, flags=re.IGNORECASE)
        if _cut_trailing_strong_condition(action) != action:
            return rules
    else:
        has_cond_advcl = bool(root_advcl_marks)
        if (has_cond_advcl or bool(postposed_marks)
                or _cut_trailing_strong_condition(action) != action):
            return rules
    if not action or len(action) < 5:
        return rules
    # Veebivormi kasutusjuhis võib sisaldada tugevat ``do not`` signaali,
    # kuid see ei ole regulatiivne keeld (nt ``do not refresh the page``).
    if _UI_INSTRUCTION_RE.search(action):
        return rules
    if re.match(r"^please\s+do\s+not\s+hesitate\b", sent_text,
                re.IGNORECASE):
        return rules
    first_verb = root.lemma_.lower()
    if first_verb in _NAV_VERBS_OP and _NAV_OBJ_OP.search(action):
        return rules                                  # navigatsioon, mitte operatsioon
    if is_noise(sent_text, "", action, min_action_len=6):
        return rules
    modal_type = "prohibition" if neg else "obligation"
    if neg:
        trigger = "do not"
    elif always:
        trigger = "always"
    elif urgent:
        trigger = "immediately"
    else:
        trigger = "bare imperative (manual genre)"
    rule = build_rule("you", action, None, modal_type, trigger, sent_text, doc_sent=doc_sent)
    if rule:
        rules.append(rule)
    return rules


# Method 5a: TINGIMUSLIK PEALKIRI ('If you lose power:') reguleerib järgnevaid
# imperatiive. Pealkiri annab SITUATSIOONI -> paljas imperatiiv saab opereeritava
# reegli (situatsioon taastatav -> ei ole nav-müra). Ainult selgelt tingimuslik
# pealkirja-starter (if/when/whenever/in case of/in the event of).
_HEADING_COND_RE = re.compile(
    r"\b(if|when|whenever|in case of|in the event of)\b\s+([^:.;\n]{3,90}):\s+",
    re.IGNORECASE)


def extract_heading_conditionals(text, doc=None):
    """Method 5a: 'IF <pealkiri> THEN <järgnev imperatiiv>'. Pealkiri 'If you lose
    power:' reguleerib järgnevaid imperatiive kuni järgmise pealkirjani."""
    rules = []
    matches = list(_HEADING_COND_RE.finditer(text))
    if not matches:
        return rules
    for i, m in enumerate(matches):
        # Tingimuslik pealkiri peab algama lõigu või lause alguses. See välistab
        # tekstisisese konstruktsiooni 'the guidance states if X: ...', mida ei
        # tohi käsitleda uue reegli pealkirjana.
        prefix = text[:m.start()]
        last_break = max(prefix.rfind("\n"), prefix.rfind("\r"))
        after_break = prefix[last_break + 1:].strip()
        if after_break:
            last_sentence_end = max(
                prefix.rfind("."), prefix.rfind("?"), prefix.rfind("!")
            )
            if prefix[last_sentence_end + 1:].strip():
                continue
        starter = m.group(1).lower()
        phrase = m.group(2).strip(" ,;:")
        heading_agent = ""
        heading_modal = ""
        # Veebilehe navigatsiooniline pealkiri ei ole normatiivne tingimus.
        if re.search(r"\b(?:on\s+this\s+page|this\s+page|contents?|navigation)\b",
                     phrase, re.IGNORECASE):
            continue
        # ``When X, X can: Do ...`` kirjeldab võimalikkust, mitte kohustust
        # ega luba. M5a aktsepteerib siin ainult toetatud deontilisi modaale.
        if re.search(r",\s*.+\s+can\s*$", phrase, re.IGNORECASE):
            continue
        # A colon later in the phrase means that the regex has swallowed the
        # beginning of the instruction body (``If X, keep the following: ...``)
        # rather than identifying a heading condition.
        if re.search(r",\s*(?:keep|follow|take|use)\s+the\s+following\b",
                     phrase, re.IGNORECASE):
            continue
        # Kuju ``If X, the service provider should:`` sisaldab pealkirjas
        # juba normikandjat ja modaali; need ei kuulu tingimuse sisse.
        agent_modal = re.search(
            r",\s*(?P<agent>.+?)\s+(?P<modal>should|must|shall|may)\s*$",
            phrase, re.IGNORECASE,
        )
        if agent_modal:
            heading_agent = agent_modal.group("agent").strip(" ,;:")
            heading_modal = agent_modal.group("modal").lower()
            phrase = phrase[:agent_modal.start()].strip(" ,;:")
        # Pealkirjalaadne vorm ``If X, then you should:`` annab tingimuse X;
        # juhtlause ei kuulu tingimuse semantilisse komponenti.
        phrase = re.sub(
            r",?\s*then\s+(?:you\s+)?(?:should|must|may)\s*$",
            "",
            phrase,
            flags=re.IGNORECASE,
        ).strip(" ,;:")
        condition = phrase if starter in ("if", "when", "whenever") \
            else f"{starter} {phrase}"
        # 'if/when/whenever' peab kirjeldama sündmust või seisundit; paljas
        # nimisõnafraas kuulub pigem ajalise või temaatilise pealkirja alla.
        try:
            heading_doc = nlp(m.group(0))
            heading_sent = next(iter(heading_doc.sents), None)
        except Exception:
            heading_doc = None
            heading_sent = None
        if starter in ("if", "when", "whenever") and not _component_has_predicate(
                condition, heading_sent):
            continue
        body_start = m.end()
        body_end = matches[i + 1].start() if i + 1 < len(matches) \
            else len(text)
        body = text[body_start:body_end].strip()
        # KONSERVATIIVNE ulatus: ainult ESIMENE lause pärast pealkirja. Kokkukleepunud
        # tekstil on pealkirja ulatus üle mitme lause ebausaldusväärne (scope over-reach
        # -> mitteseotud imperatiivid saaksid vale tingimuse). Parem vähem, aga täpne.
        fp = re.search(r"[.?!](?:\s|$)", body)
        if fp:
            body = body[:fp.start() + 1]
        if len(body) < 5:
            continue
        try:
            bdoc = nlp(body)
        except Exception:
            continue
        for sent in bdoc.sents:
            root = _imperative_root(sent)
            if root is None:
                continue
            a_toks = _imperative_action_tokens(root)
            action = _span_text(a_toks).strip(" ,;:.")
            if len(action) < 5:
                continue
            fv = next((t.lemma_.lower() for t in a_toks if t.pos_ == "VERB"), "")
            if fv in _NAV_VERBS_OP and _NAV_OBJ_OP.search(action):
                continue                              # navigatsioon, mitte operatsioon
            # imperatiivi OMA tagantjärele tingimus ('use ice chests if power is out')
            # -> kärbi (postposed püüab selle eraldi); pealkiri annab põhitingimuse.
            action = _cut_trailing_strong_condition(action)
            if len(action) < 5:
                continue
            if is_noise(body, "", action, min_action_len=6):
                continue
            then_action, else_action = _split_else(action)   # Method 5c
            action = then_action or action
            if not _component_has_predicate(action, sent):
                continue
            rendered_action = action
            if heading_agent and heading_modal:
                rendered_action = f"{heading_agent} {heading_modal} {action}"
            rule_text = f"IF {condition} THEN {rendered_action}"
            if else_action:
                rule_text += f" ELSE {else_action}"
            modal_type = {
                "should": "recommendation",
                "must": "obligation",
                "shall": "obligation",
                "may": "permission",
            }.get(heading_modal, "explicit_conditional")
            rules.append({
                "rule_text": rule_text,
                "agent": heading_agent,
                "action": action,
                "condition": condition,
                "condition_keyword": starter.split()[0],
                "categorical": False,
                "modal": heading_modal,
                "modal_type": modal_type,
                "else_action": else_action,
                "source_sentence": m.group(0) + body,
                "annotation": json.dumps(_serialize_annotation([heading_sent, sent]),
                                          ensure_ascii=False),
            })
    return rules


# ============================================================
# CONSTITUTIVE RULES
# ============================================================

# Only explicit definitional or counts-as anchors are accepted. Evaluative
# phrases such as 'is considered important' are intentionally outside v1.
_CONSTITUTIVE_PATTERNS = (
    ("defined_as", "definition", re.compile(
        r"\b(?:is|are|was|were|shall\s+be)\s+(?:hereby\s+)?defined\s+as\b",
        re.IGNORECASE)),
    ("means", "definition", re.compile(
        r"\b(?:shall\s+)?means?\b", re.IGNORECASE)),
    ("deemed_as", "classification", re.compile(
        r"\bshall\s+be\s+(?:hereby\s+)?deemed(?:\s+to\s+be)?\b",
        re.IGNORECASE)),
    ("classified_as", "classification", re.compile(
        r"\b(?:is|are|shall\s+be)\s+classified\s+as\b", re.IGNORECASE)),
    ("counts_as", "classification", re.compile(
        r"\bcounts?\s+as\b", re.IGNORECASE)),
    ("constitutes", "classification", re.compile(
        r"\bconstitutes?\b", re.IGNORECASE)),
)

_CONSTITUTIVE_VERBS = {"mean", "define", "deem", "classify", "count", "constitute"}
_CONSTITUTIVE_BAD_SUBJECTS = {"this", "that", "it", "which", "what"}
_CONSTITUTIVE_SUBJECT_STOPWORDS = {
    "a", "an", "and", "as", "at", "by", "for", "in", "of", "on", "or", "the", "to"
}


def _is_constitutive_modal(doc_sent, modal_pos, sent_text):
    """Kas deontilise modaali pea on eksplitsiitne konstitutiivne predikaat?"""
    head = _modal_head_verb(doc_sent, modal_pos)
    if head is None or head.lemma_.lower() not in _CONSTITUTIVE_VERBS:
        return False
    for _, _, pattern in _CONSTITUTIVE_PATTERNS:
        for match in pattern.finditer(sent_text):
            relation_token = _constitutive_relation_token(doc_sent, match)
            if relation_token is None or relation_token.i != head.i:
                continue
            subjects = [
                child for child in relation_token.children
                if child.dep_ in {"nsubj", "nsubjpass"}
            ]
            subject_is_negative = any(
                child.lower_ == "no"
                for subject in subjects for child in subject.children
            )
            if subject_is_negative or _constitutive_is_negated(
                    relation_token, sent_text, match):
                return False
            return True
    return False


def _constitutive_relation_token(sent, match):
    left = sent.start_char + match.start()
    right = sent.start_char + match.end()
    candidates = [
        token for token in sent
        if token.idx < right and token.idx + len(token.text) > left
        and token.pos_ == "VERB" and token.lemma_.lower() in _CONSTITUTIVE_VERBS
    ]
    return candidates[-1] if candidates else None


def _constitutive_is_negated(token, sent_text, match):
    if any(child.dep_ == "neg" for child in token.children):
        return True
    if re.search(r"\bin\s+no\s+case\b", sent_text[:match.start()], re.IGNORECASE):
        return True
    if (re.search(r"\bnor\b", sent_text[:match.start()], re.IGNORECASE)
            and any(child.lemma_.lower() == "shall" for child in token.children)):
        return True
    prefix = sent_text[max(0, match.start() - 24):match.start()]
    return bool(re.search(
        r"(?:\b(?:not|never|no)\s*$|\bnor\s+shall\s*$)",
        prefix,
        re.IGNORECASE,
    ))


def _constitutive_subject_text(subject_token):
    """Keep restrictive nominal complements that are part of the classified item."""
    return _span_text(list(subject_token.subtree)).strip(" \t,;:.\"'")


def _constitutive_subject_has_repetition(text):
    words = [
        word.casefold() for word in re.findall(r"[A-Za-z][A-Za-z-]*", text)
        if word.casefold() not in _CONSTITUTIVE_SUBJECT_STOPWORDS
    ]
    return len(words) >= 3 and len(words) != len(set(words))


def _constitutive_complement_text(relation_token, relation, match, sent_text):
    """Return only the syntactic complement of the constitutive relation."""
    if relation in {"defined_as", "classified_as", "counts_as"}:
        as_token = next(
            (child for child in relation_token.children
             if child.lower_ == "as" and child.dep_ == "prep"),
            None,
        )
        if as_token is not None:
            tokens = [
                token for token in as_token.subtree
                if token.i != as_token.i
            ]
            value = _span_text(tokens).strip(" \t,;:.\"'")
            if value:
                return value, None

    complement = next(
        (child for child in relation_token.children
         if child.dep_ in {"attr", "dobj", "obj", "oprd", "acomp", "xcomp", "ccomp"}
         and child.i > relation_token.i),
        None,
    )
    if complement is not None:
        tokens = list(complement.subtree)
        value = _span_text(tokens).strip(" \t,;:.\"'")
        return value, complement.dep_

    # Legal forms such as "shall be deemed to be X" can attach X below the
    # auxiliary "be" consumed by the lexical anchor. Keep a bounded fallback.
    value = sent_text[match.end():].strip(" \t,;:.\"'")
    return value, None


def extract_constitutive_rules(text, doc=None):
    """Extract explicit definitions and counts-as classifications.

    Definition direction: ``X means Y`` -> definiendum X, definiens Y.
    Classification direction: ``X counts as Y`` -> definiendum Y, definiens X.
    """
    if doc is None:
        doc = nlp(text)
    rules = []
    seen = set()
    for sent in doc.sents:
        sent_text = sent.text.strip()
        if (len(sent_text) < 12 or "?" in sent_text
                or re.search(r"\bto\s+\.\d", sent_text)):
            continue
        for relation, direction, pattern in _CONSTITUTIVE_PATTERNS:
            for match in pattern.finditer(sent_text):
                relation_token = _constitutive_relation_token(sent, match)
                if relation_token is None or _constitutive_is_negated(
                        relation_token, sent_text, match):
                    continue
                if relation_token.dep_ not in {"ROOT", "conj", "relcl"}:
                    continue
                if any(child.lemma_.lower() == "do" and child.dep_ in {"aux", "auxpass"}
                       for child in relation_token.children):
                    continue
                if (relation == "means"
                        and any(child.tag_ == "MD" and child.lemma_.lower() != "shall"
                                for child in relation_token.children)):
                    continue
                subjects = [
                    child for child in relation_token.children
                    if child.dep_ in ("nsubj", "nsubjpass")
                ]
                if not subjects:
                    continue
                subject_token = subjects[0]
                if subject_token.i >= relation_token.i:
                    continue
                subject_end = max(
                    token.idx + len(token.text) for token in subject_token.subtree
                    if token.i < relation_token.i
                )
                if relation_token.idx - subject_end > 40:
                    continue
                explicit_legal_mean = relation == "means" and bool(
                    re.match(r"shall\s+mean", match.group(0), re.IGNORECASE)
                )
                if (subject_token.lemma_.lower() in _CONSTITUTIVE_BAD_SUBJECTS
                        or (subject_token.pos_ not in ("NOUN", "PROPN")
                            and not (explicit_legal_mean and subject_token.pos_ == "ADJ"))):
                    continue

                source_subject = _constitutive_subject_text(subject_token)
                if _constitutive_subject_has_repetition(source_subject):
                    continue
                if re.match(
                    r"^(?:this|that|these|those)\b",
                    source_subject,
                    re.IGNORECASE,
                ):
                    continue
                source_complement, complement_dep = _constitutive_complement_text(
                    relation_token, relation, match, sent_text
                )
                if (relation == "means" and complement_dep == "ccomp"
                        and not explicit_legal_mean):
                    continue
                if relation == "means" and not explicit_legal_mean:
                    subject_norm = _norm_cmp(source_subject)
                    complement_norm = _norm_cmp(source_complement)
                    if (len(source_subject.split()) > 12
                            or subject_norm in {"term", "the term"}
                            or re.match(r"^(?:more|less|fewer|lower|higher)\b",
                                        subject_norm)
                            or re.match(
                                r"^(?:that\b|more\b|less\b|fewer\b|hotter\b|"
                                r"colder\b|higher\b|lower\b|a healthier\b)",
                                complement_norm,
                            )
                            or re.search(r"\bon this page\b", sent_text[:match.start()],
                                         re.IGNORECASE)):
                        continue
                if re.match(r"^nor\b", source_complement, re.IGNORECASE):
                    continue
                if (relation == "classified_as"
                        and (len(source_complement) > 220
                             or len(source_complement.split()) > 25)):
                    continue
                if relation == "classified_as":
                    raw_after = sent_text[match.end():].strip()
                    if raw_after.casefold().startswith(source_complement.casefold()):
                        remainder = raw_after[len(source_complement):].lstrip()
                        if remainder and not re.match(
                            r"^(?:[,;.]|and\b|because\b|if\b|provided\b|"
                            r"unless\b|when\b|where\b)",
                            remainder,
                            re.IGNORECASE,
                        ):
                            continue
                if not (2 <= len(source_subject) <= 180
                        and 3 <= len(source_complement) <= 500):
                    continue
                if not re.search(r"[A-Za-z]", source_complement):
                    continue

                if direction == "definition":
                    definiendum, definiens = source_subject, source_complement
                else:
                    definiendum, definiens = source_complement, source_subject
                key = (
                    relation,
                    _norm_cmp(definiendum),
                    _norm_cmp(definiens),
                )
                if key in seen:
                    continue
                seen.add(key)

                constitutive_clause = (
                    f"{_cap_first(source_subject)} {match.group(0).upper()} "
                    f"{source_complement}."
                )
                condition = extract_condition(sent_text, sent)
                cond_text = (
                    condition.get("text", "").strip().rstrip(" ,;:.")
                    if condition else ""
                )
                rule_text = (
                    f"IF {cond_text} THEN {constitutive_clause}"
                    if cond_text else constitutive_clause
                )
                rules.append({
                    "rule_text": rule_text,
                    "rule_type": "constitutive",
                    "constitutive_relation": relation,
                    "constitutive_direction": direction,
                    "source_subject": source_subject,
                    "source_complement": source_complement,
                    "definiendum": definiendum,
                    "definiens": definiens,
                    "agent": "",
                    "action": None,
                    "condition": cond_text or None,
                    "condition_keyword": (
                        condition.get("keyword") if condition else None
                    ),
                    "categorical": not bool(cond_text),
                    "modal": match.group(0),
                    "modal_type": "constitutive",
                    "else_action": None,
                    "else_condition_negated": False,
                    "else_inherits_normativity": None,
                    "source_sentence": sent_text,
                    "annotation": json.dumps(
                        _serialize_annotation([sent]), ensure_ascii=False
                    ),
                })
    return rules


# ============================================================
# ROW PROCESSING
# ============================================================

# iter7 klass 1: meta-eesliited. Lause-algne silt rikub sõltuvusparse'i
# (label + koolon muudab pealause appositsiooniks) -> eemalda ENNE nlp-d.
# (a) Suletud diskursuse-siltide loend (universaalsed kõnemarkerid).
_META_LABEL_WORDS = (
    r"note|n\.\s*b\.?|warning|caution|important(?:ly)?|attention|"
    r"remember|disclaimer|tip|summary|overview|background|definitions?|"
    r"examples?|answer|question|q|a"
)
_META_LABEL_CLOSED_RE = re.compile(
    rf"(?:^|(?<=[.!?]\s))(?:{_META_LABEL_WORDS})\s*:\s*",
    re.IGNORECASE)
# (b) Verbita nimisõna-fraas kooloniga ('Polymer exemption flag: The ...').
# Kaitse: silt ei tohi sisaldada modaali ega finiitverbi ja jäärejääk peab
# sisaldama deontilist signaali -- muidu pole stripist kasu.
_META_LABEL_GENERIC_RE = re.compile(
    r"(?:^|(?<=[.!?]\s))"
    r"([A-Z][\w'&/-]*(?:\s+[A-Za-z][\w'&/-]*){0,4})\s*:\s*(?=[A-Z])")
_META_LABEL_VERB_RE = re.compile(
    r"\b(?:is|are|was|were|be|been|being|has|have|had|do|does|did|"
    r"will|would|can|could|shall|should|may|might|must)\b",
    re.IGNORECASE)
# (c) Docket/viitenumbri + kuupäeva j?rg lause alguses ('LC11-413; 5/19/11').
_DOCKET_PREFIX_RE = re.compile(
    r"^(?:[A-Z]{1,8}\d[\w-]*(?:\s*[;,]\s*|\s+))+"
    r"\d{1,2}/\d{1,2}/\d{2,4}\s*[;,]?\s+")
_DEONTIC_SIGNAL_RE = re.compile(
    r"\b(?:must|shall|should|may\s+not|may|required?|requires|"
    r"prohibited?|prohibits|mandated?|mandates|permitted|allowed|"
    r"exempt)\b", re.IGNORECASE)


def _strip_meta_prefixes(text):
    """Eemalda lause-algsed meta-sildid/docket-prefiksid (iter7 klass 1)."""
    def _generic_repl(m):
        label = m.group(1)
        if _META_LABEL_VERB_RE.search(label) or DEONTIC_RE.search(label):
            return m.group(0)
        after = m.string[m.end():m.end() + 400]
        if not _DEONTIC_SIGNAL_RE.search(after):
            return m.group(0)
        return ""

    def _docket_repl(m):
        after = m.string[m.end():m.end() + 400]
        if not _DEONTIC_SIGNAL_RE.search(after):
            return m.group(0)
        return ""

    text = _META_LABEL_CLOSED_RE.sub("", text)
    text = _META_LABEL_GENERIC_RE.sub(_generic_repl, text)
    text = _DOCKET_PREFIX_RE.sub(_docket_repl, text)
    return text


_COLON_TAIL_END_RE = re.compile(r"[.?!](?=\s|$)")
_COLON_ABBREV_WORDS = {
    "e", "g", "i", "etc", "cf", "vs", "fig", "no", "nos", "p", "pp",
    "sec", "ca", "mr", "mrs", "dr", "st", "approx", "inc", "corp",
}


def _truncate_verbless_colon_lists(text):
    """Kärbi verbita nimisõna-loendi saba, mis rikub sõltuvusparse'i.

    Muster: '... must include the following X: <nimisõna-loend>.' —
    spaCy teeb loendi-sabast vale pealause-klausli (hiline ROOT-verb nagu
    'Locate' v?tab kogu eelneva enda alla). Kärpe ainult siis, kui
    saba on pikk ja täiesti verbita; VP-loendid ('must: be ...') ja
    modaali sisaldavad sabad jäävad puutumata.
    """
    res = []
    pos = 0
    blocked_sent = None  # lause, kus kaitse tõkestas kärbe — edasised
                         # koolonid on sama loendi sise-ehitus
    while True:
        c = text.find(": ", pos)
        if c < 0:
            res.append(text[pos:])
            break
        sent_start = max(text.rfind(". ", 0, c), text.rfind("! ", 0, c),
                         text.rfind("? ", 0, c), -2) + 2
        before = text[sent_start:c]
        if blocked_sent is not None and sent_start == blocked_sent:
            res.append(text[pos:c + 2])
            pos = c + 2
            continue
        # lõpu punktuatsioon: esimene [.?!] + tühik/lõpp, lühendid välja
        k = c + 2
        end = -1
        while True:
            m = _COLON_TAIL_END_RE.search(text, k)
            if not m:
                break
            cand = m.start()
            frag = text[k:cand].split()
            last_word = (frag[-1].strip("()[]{},") if frag else "").lower()
            if last_word in _COLON_ABBREV_WORDS:
                k = cand + 1
                continue
            end = cand
            break
        if end < 0:
            res.append(text[pos:])
            break
        tail = text[c + 2:end]
        # (a) VP-loendi kaitse: verb-dominantne esisõna ('submit ...',
        # 'publish ...') tähendab tegevusloendit, mitte nimisõna-saba.
        first_word_m = re.match(r"[A-Za-z]+", tail)
        first_word = first_word_m.group(0).lower() if first_word_m else ""
        fw_synsets = _wn.synsets(first_word) if first_word else []
        verb_dominant = (
            bool(fw_synsets)
            and any(s.pos() == "v" for s in fw_synsets)
            and not any(s.pos() == "n" for s in fw_synsets)
        )
        # (b) rippuva eess?na/m??rs?na kaitse: '... you consume by.'
        before_last = re.findall(r"[A-Za-z]+", before)
        dangling_prep = bool(
            before_last
            and before_last[-1].lower() in {
                "a", "an", "the", "of", "to", "for", "with", "from",
                "by", "and", "or", "in", "on", "at", "as", "into",
            })
        if (len(tail) >= 20
                and _DEONTIC_SIGNAL_RE.search(before)
                and not _META_LABEL_VERB_RE.search(tail)
                and not _DEONTIC_SIGNAL_RE.search(tail)
                and not verb_dominant
                and not dangling_prep):
            res.append(text[pos:c])
            res.append(". ")
            pos = end + 1
        else:
            if dangling_prep or verb_dominant:
                blocked_sent = sent_start
            res.append(text[pos:c + 2])
            pos = c + 2
    return "".join(res)


# ============================================================
# iter14 fixS: pehmed modaalid eraldi klassidena (R_soft / R_perm)
# ============================================================
_SOFT_MODAL_RE = re.compile(
    r"\b(should\s+not|should|may\s+not|may)\b", re.IGNORECASE)

_SOFT_MODAL_TYPE = {
    "should": "recommendation",
    "should not": "prohibition",
    "may": "permission",
    "may not": "prohibition",
}


@lru_cache(maxsize=4096)
def _verb_is_inchoative(lemma):
    """WordNet: verbi LEVINUIM sense on verb.change (muutus-sündmus:
    change/occur/happen/vary/emerge/improve). Objektita aktiivne may +
    inohatiiv = võimalikkus-avaldus, mitte tegevus-luba (fixS2c).
    """
    syns = _wn.synsets(lemma, pos="v")
    return bool(syns) and syns[0].lexname() == "verb.change"


def _soft_agent_is_actor(pobj_token, np_text, doc_sent):
    """fixS3: range tegija-test luba-passiivi by-agendile.

    Episteemilise võimalikkus-passiivi by-fraas nimetab MEHHANISMI
    ('by disturbance/evaluation/revenue/vegetation'), luba-passiivi oma
    TEGIJAT ('by individuals/state authorities'). Kolm universaalset
    tunnust (WordNet + suletud klassid + NER; domeeniloendeid pole):
      1. range animaatsus (pronomen / kõik-tähendused noun.person);
      2. by-fraasi PEASÕNA (või selle amod/compound-määraja) mõni
         WordNeti tähendus agentiivse hüperonüüm-ankru all
         (person/social_group/organization/causal_agent) -- katab
         'states/government/authorities/applicants'; kõrvalfraasid
         ('systems and other factors', 'management purposes') jäävad
         välja, sest kontrollitakse PEAD, mitte kogu alampuud;
      3. ehtne pärisnimi (NER ORG/PERSON..., WordNet vetostab
         üldnimede ekslikud NER-märgendid) -- EPA, DWSRF.
    """
    if pobj_token is not None:
        # Range animaatsus ainult nimisõnalistel tokenitel: adjektiiv
        # ('seasonal' = WordNetis ka 'seasonal worker' noun.person) EI
        # tohi by-fraasi agentiivseks muuta.
        _np_lemmas = " ".join(t.lemma_.lower() for t in pobj_token.subtree
                              if t.pos_ in ("NOUN", "PROPN", "PRON"))
        if _is_agentive(_np_lemmas, allow_context=False):
            return True
        heads = [pobj_token.lemma_.lower()]
        heads.extend(c.lemma_.lower() for c in pobj_token.children
                     if c.dep_ in ("amod", "compound", "nmod")
                     and c.pos_ in ("NOUN", "PROPN"))
        for lemma in heads:
            if any(_synset_is_agentive(s)
                   for s in _wn.synsets(lemma, pos="n")):
                return True
    al = np_text.lower()
    for e in doc_sent.ents:
        policy = _norm_bearer_group_policy(f"NER_{e.label_}")
        if (policy in {_POTENTIAL_NORM_BEARER, _CONTEXT_DEPENDENT}
                and e.text.lower() in al
                and _is_genuine_propername(e.root.lemma_.lower())):
            return True
    return False


def _soft_passive_verb_is_action(head, pobj_token, np_text, doc_sent):
    """fixS3c: kas positiivse luba-passiivi pea-verb on TEGEVUS?

    Pea-verbi ESMANE WordNeti tähendus verb.stative/verb.emotion
    ('may be dominated/overshadowed/preceded/overwhelmed by X') =
    seisundi-võimalikkus, MITTE luba -- välja, KUI by-agent pole
    TUGEV tegija. Tugev = peasõna (või nimisõnaline määraja) esmane
    tähendus noun.person/agentiivne ankur, või range animaatsus,
    või ehtne pärisnimi (NER, WordNet vetostab). Nõrk agent on
    selline, mille agentiivsus tuleb harva tähendusest (contact.n.05,
    letter.n.03).
    """
    syns = _wn.synsets(head.lemma_.lower(), pos="v")
    if not syns or syns[0].lexname() not in ("verb.stative",
                                             "verb.emotion"):
        return True
    heads = [pobj_token.lemma_.lower()]
    heads.extend(c.lemma_.lower() for c in pobj_token.children
                 if c.dep_ in ("amod", "compound", "nmod")
                 and c.pos_ in ("NOUN", "PROPN"))
    for lemma in heads:
        ns = _wn.synsets(lemma, pos="n")
        if ns and (ns[0].lexname() == "noun.person"
                   or _synset_is_agentive(ns[0])):
            return True
    _np_lemmas = " ".join(t.lemma_.lower() for t in pobj_token.subtree
                          if t.pos_ in ("NOUN", "PROPN", "PRON"))
    if _is_agentive(_np_lemmas, allow_context=False):
        return True
    al = np_text.lower()
    for e in doc_sent.ents:
        policy = _norm_bearer_group_policy(f"NER_{e.label_}")
        if (policy in {_POTENTIAL_NORM_BEARER, _CONTEXT_DEPENDENT}
                and e.text.lower() in al
                and _is_genuine_propername(e.root.lemma_.lower())):
            return True
    return False


def _soft_passive_by_agent(head, doc_sent):
    """Passiivse 'may be VBN by X' by-fraasi objekt, kui agentiivne.

    Episteemiline voimalikkus-passiiv on ilma agentuurita ('may be
    affected'); luba-passiivil on tegija valja oeldud ('may be submitted
    by individuals'). Tagastab by-fraasi nimisonafraasi teksti voi None.

    iter15 fixT2a: by-agent võib olla koordineeritud eessõnafraasi
    kooslülis ('in classrooms ... or by individuals exploring') --
    spaCy ei märgi seda 'agent'-dep'iks. Kandidaat-pobj'id
    kogutakse nii agent-dep'ist kui by-prep-fraasidest; samad
    fixS2/fixS3/fixS3c väravad kehtivad mõlema allika peale.
    """
    if head is None:
        return None
    if not (head.tag_ == "VBN"
            and any(c.dep_ == "auxpass" for c in head.children)):
        return None
    _pobjs = []
    for c in head.children:
        if c.dep_ == "agent":
            for gc in c.children:
                if gc.dep_ == "pobj":
                    _pobjs.append(gc)
    # by-prep-fraasid: headi prep-lapsed lemma 'by' ja nende
    # koordineeritud lisad (conj-ahel võib olla mitme taseme
    # sügavusel: 'in classrooms ..., in other settings, or by
    # individuals' -- fixT2d).
    _by_preps = [c for c in head.children
                 if c.dep_ == "prep" and c.lemma_.lower() == "by"]
    _stack = [c for c in head.children if c.dep_ == "prep"]
    _seen = set()
    while _stack:
        c = _stack.pop()
        if c.i in _seen:
            continue
        _seen.add(c.i)
        for g in c.children:
            if g.dep_ == "conj" and g.tag_ == "IN":
                if g.lemma_.lower() == "by":
                    _by_preps.append(g)
                _stack.append(g)
    for c in _by_preps:
        for gc in c.children:
            if gc.dep_ == "pobj":
                _pobjs.append(gc)
    for gc in _pobjs:
        np_text = " ".join(t.text for t in gc.subtree)
        # fixS2: määramata kvantoriga by-agent ("by some
        # building occupants") = esinemis-võimalikkus, mitte
        # KLASSILE antud luba -- suletud kvantorite klass.
        _first = (np_text.lower().split() or [""])[0]
        if _first in {"some", "several", "many", "few",
                      "certain", "various"}:
            continue
        # fixS3: range tegija-test (vt _soft_agent_is_actor)
        if _soft_agent_is_actor(gc, np_text, doc_sent):
            # fixS3c: statiivse/emotsionaalse esmase
            # tähendusega passiiv + nõrk by-agent =
            # seisundi-võimalikkus, mitte luba.
            if not _soft_passive_verb_is_action(
                    head, gc, np_text, doc_sent):
                continue
            return np_text
    return None


# fixS2: interrogaratiivsed/ehitus-sõnad, mille mark/algmäärusega
# klausel on KÜSIMUSE sisu (komplement), mitte normatiivne luba.
_SOFT_WH_WORDS = {"how", "whether", "what", "why", "who", "whom",
                  "which"}


# iter15 fixT2b: deontilised markerid (suletud leksikaalne klass) --
# nende olemasolu teeb agentuurita passiivi / kopulaar-seisundi
# luba-kandidaadiks: 'provided (that)' tingimus-partikkel, piirav
# 'only' (eligibility), 'legally' õigusraamistik; pea-verbi/täiendi
# lemma authorize/allow/permit/eligible/entitle = luba
# definitsiooniliselt.
_SOFT_DEONTIC_HEAD_LEMMAS = {"authorize", "allow", "permit",
                             "eligible", "entitle"}


def _soft_deontic_marker_near(head, sent_text):
    """Kas modaali pea-verbi klauslis on deontiline marker?

    Kasutatakse AINULT luba-passiivi / eligibility-kopula
    vabastamiseks agentuuri-nõudest (iter15 fixT2b). Grammatilised
    ankrud (mitte vaba tekstimatch): 'provided' peab olema spaCy
    paras prep/advcl/mark (tingimus-partikkel, mitte pea-verb),
    'only'/'legally' pea-verbi advmod-laps, luba-lemmad
    pea-verb või selle acomp/attr/oprd/xcomp-täiend.
    """
    if head is None:
        return False
    for t in head.subtree:
        if (t.lemma_.lower() == "provide"
                and t.dep_ in ("prep", "advcl", "mark", "pcomp")):
            return True
    if any(c.dep_ == "advmod" and c.lemma_.lower() == "only"
           for c in head.children):
        return True
    if any(c.dep_ == "advmod" and c.lemma_.lower() == "legally"
           for c in head.children):
        return True
    if head.lemma_.lower() in _SOFT_DEONTIC_HEAD_LEMMAS:
        return True
    if any(c.dep_ in ("acomp", "attr", "oprd", "xcomp")
           and c.lemma_.lower() in _SOFT_DEONTIC_HEAD_LEMMAS
           for c in head.children):
        return True
    return False


def _soft_modal_in_wh_complement(modal_token, doc_sent):
    """Kas modaali klausel (või selle ülemklausel) on wh-komplement?

    'Another line of work examines how plankton communities may change' --
    'how ... may change' on küsimuse sisu, mitte luba. Käiakse ÜLES
    modaali pea-verbi ahelat; tüüpiline tingimuslause (if/when-advcl)
    on modaali klausli ALAM, mitte ülem, seega neid see ei taba.
    """
    if modal_token is None:
        return False
    node = modal_token.head if modal_token.head is not modal_token \
        else modal_token
    seen = set()
    while node is not None and node.i not in seen:
        seen.add(node.i)
        if node.dep_ in ("ccomp", "xcomp", "advcl", "acl", "relcl",
                         "pcomp", "conj"):
            for c in node.children:
                if (c.dep_ in ("mark", "advmod")
                        and c.lemma_.lower() in _SOFT_WH_WORDS):
                    return True
        if node.head is node:
            break
        node = node.head
    return False


def extract_soft_modal_from_sentence(sent_text, doc_sent, prev_sent=None):
    """Pehme-modaali reeglid (should-soovitused / may-load) uhest lausest.

    Taaskasutab M1 masinavarku ja kvaliteediv\u00e4ravaid; erinevused on
    dokumenteeritud fixS-pasis (fail _iter14_fixS.py). Tagastab reegli-
    dictide loendi (method maarab kutsuja; siin rule_class/soft_modal/
    modal_strength).
    """
    rules = []
    if os.environ.get("RULE_EXTRACTOR_ENABLE_SOFT", "0") != "1":
        return rules
    matches = list(_SOFT_MODAL_RE.finditer(sent_text))
    if not matches:
        return rules
    if not _looks_like_sentence(doc_sent):
        return rules
    if (DESCRIPTIVE_MAY_ACTION_RE.search(sent_text)
            or CONSTITUTIVE_CRITERION_MUST_RE.search(sent_text)):
        return rules
    if (PURPOSE_RE.search(sent_text) or _is_meta_textual(sent_text)
            or NEED_TO_KNOW_TITLE_RE.search(sent_text)
            or FIRST_PERSON_LIMITED_NEED_RE.search(sent_text)
            or EVALUATIVE_MAY_FIND_RE.search(sent_text)
            or EXPECTED_AUTOMATIC_OUTCOME_RE.search(sent_text)
            or MAY_OUTCOME_FRAME_RE.search(sent_text)
            or REPORTED_NORM_RE.search(sent_text)):
        return rules
    if REPORTATIVE_SHOULD_RE.search(sent_text):
        return rules
    # fixS3: "may or may not" on teadlik avatus-võimalikkus, mitte
    # keeld ega luba (modaali polaarsus on lauses lahtine).
    if re.search(r"\bmay\s+or\s+may\s+not\b", sent_text,
                 re.IGNORECASE):
        return rules

    sent_base = doc_sent[0].idx if len(doc_sent) else doc_sent.start_char
    for match in matches:
        modal_text = re.sub(r"\s+", " ", match.group(1).lower())
        modal_type = _SOFT_MODAL_TYPE[modal_text]
        modal_start = match.start()
        modal_end = match.end()
        # 'may have to/need to/be required to': valine 'may' margib
        # kontingentsust, mitte luba (M1 parity).
        if (modal_text == "may" and re.match(
                r"\s+(?:also\s+)?(?:have\s+to|need\s+to|be\s+required\s+to)\b",
                sent_text[modal_end:], re.IGNORECASE)):
            continue
        abs_modal_start = sent_base + modal_start
        modal_token = _find_modal_token(doc_sent, abs_modal_start)
        if modal_token is not None and _modal_is_inside_condition(
                modal_token, doc_sent):
            continue
        if _modal_is_reported_clause(modal_token):
            continue
        if _modal_has_hypothetical_aux(modal_token):
            continue
        if _is_constitutive_modal(doc_sent, abs_modal_start, sent_text):
            continue
        if re.match(r"\s*(?:such|the|this|a|an)\s+term\b",
                    sent_text[:modal_start], re.IGNORECASE) and re.match(
                r"\s*(?:not\s+)?(?:includ|mean|cover|encompass)",
                sent_text[modal_end:], re.IGNORECASE):
            continue
        if modal_token is not None and _modal_is_embedded(
                doc_sent, abs_modal_start):
            continue
        if _modal_is_inverted(doc_sent, abs_modal_start):
            continue
        # fixS2: wh-komplement (examines how X may change) --
        # küsimuse sisu, mitte luba/soovitus.
        if _soft_modal_in_wh_complement(modal_token, doc_sent):
            continue
        # fixS2b: lausepoolitaja eraldab wh-komplemendi sabatüki
        # eraldi "lauseks" ('how X may change.') -- ehtne norm-lause
        # ei alga wh-sõnaga.
        if re.match(r"(?:how|whether|what|why|who|whom|which)\b",
                    sent_text.strip(), re.IGNORECASE):
            continue
        # Koolon-loetelu projektsioon jata soft-klassis tegemata
        # (konservatiivne: keeruka loendi korral ei tuleta).
        if _modal_is_colon_list(sent_text, modal_end):
            continue

        # Kontraktsioon-negatsioon ("shouldn't"/"may ... n't") -- regex
        # sobitas palja modaali; keera prohibition-klassi (M1 eitus-parity).
        if (modal_text in ("should", "may")
                and _modal_is_negated(doc_sent, abs_modal_start)):
            modal_text = modal_text + " not"
            modal_type = "prohibition"

        before_modal = sent_text[:modal_start].strip()
        after_modal = sent_text[modal_end:].strip()
        agent = extract_agent(before_modal, doc_sent, abs_modal_start)
        relcl_agent = _relcl_antecedent_agent(modal_token, doc_sent)
        if relcl_agent:
            agent = relcl_agent
        action = _action_from_modal_subtree(
            doc_sent, abs_modal_start, sent_base + modal_end
        ) or extract_action(after_modal)
        agent_inherited = False
        if not agent:
            agent = _inherit_prev_subject(prev_sent, doc_sent, modal_token)
            agent_inherited = bool(agent)
        if not agent:
            continue
        if _active_action_lacks_actor(modal_token, doc_sent):
            continue
        condition = extract_condition(sent_text, doc_sent)
        if condition is None:
            condition = _condition_from_modal_subtree(doc_sent, abs_modal_start)
        if (condition is not None
                and str(condition.get("keyword", "")).lower() == "if"
                and re.fullmatch(
                    r"(?:it\s+is\s+)?(?:needed|necessary|appropriate|applicable)",
                    str(condition.get("text", "")).strip(),
                    re.IGNORECASE,
                )
                and re.search(
                    r"\bif\s+(?:it\s+is\s+)?"
                    r"(?:needed|necessary|appropriate|applicable)\s*[.!?]?\s*$",
                    sent_text,
                    re.IGNORECASE,
                )):
            condition = None
        # iter15 fixT1: 'may not' + unless-erind peab reeglis
        # SÄILIMA (M2 renderdab unless -> IF NOT). Kui tingimuseks
        # valiti mõni TEINE klausel (nt 'once registered') ja
        # unless-erind jäi reeglist välja, pöörab reegel allika
        # tähenduse ümber -- lükka tagasi.
        if (modal_text == "may not"
                and re.search(r"\bunless\b", sent_text, re.IGNORECASE)
                and (condition is None
                     or str(condition.get("keyword", "")).lower()
                        != "unless")):
            continue
        action = _cut_duplicated_condition_prefix(action, condition)
        if condition is not None:
            action = _cut_duplicated_condition_tail(
                action, condition.get("text", "")
            )
            if not condition.get("scope"):
                action = _cut_trailing_strong_condition(action)
        action = _cut_contrast_modal_tail(action)
        # fixS3: ", such as ..." näidisloendi saba on mitte-
        # restriktiivne -- kärbi (normi tuum jääb korrektseks).
        if action and ", such as" in action:
            action = action.split(", such as", 1)[0].rstrip(" ,;:.")
        if not action:
            continue
        # iter15 fixT3: üks-sõnaline tegevus on katkend
        # ('consider.', 'include.', 're-') -- tegevus peab
        # olema vähemalt 2 sõna ('be tested/worn/used/placed'
        # on korrektsed passiiv-tegevused).
        if len(action.split()) < 2:
            continue
        if not _after_modal_has_verb(doc_sent, sent_base + modal_end):
            continue
        # fixS: pehme klass on review-tasand (ei paase T0-sse) --
        # tingimuslike meetodite pretsedendi jargi madalam pikkuslave
        # ('Protective clothing should be worn' -- action 'be worn').
        if is_noise(sent_text, modal_text, action, agent, min_action_len=6):
            continue
        # fixS3: action-is teine finiitne eitatud klausel ("..., e.g.,.
        # the expedited process does not allow ...") on lõikamata
        # jätklause, mitte modaali tegevus.
        if re.search(r"\b(?:do|does|did)\s+not\b", action):
            continue

        if modal_text in ("may", "may not"):
            # EPISTEEMILISE-MAY FILTER (kohustuslik) -- M1 varavad +
            # dokumenteeritud erindid (vt _iter14_fixS.py pesa):
            may_head = _modal_head_verb(doc_sent, abs_modal_start)
            passive = (may_head is not None and may_head.tag_ == "VBN"
                       and any(c.dep_ == "auxpass" for c in may_head.children))
            # fixS3: episteemilise võimalikkuse signaalid (suletud
            # klassid / grammatika): perfekt, "yet", concessive
            # "despite", NPI "at all", lausealgeline "depending on",
            # meta-deiktiline "the following".
            if passive and any(c.lemma_ == "have" and c.dep_ == "aux"
                               for c in may_head.children):
                continue
            if may_head is not None and any(
                    c.dep_ == "advmod" and c.lemma_.lower() == "yet"
                    for c in may_head.children):
                continue
            if re.search(r"\bdespite\b", sent_text, re.IGNORECASE):
                continue
            if re.search(r"\bat\s+all\b", sent_text, re.IGNORECASE):
                continue
            if re.match(r"\s*depending\s+on\b", sent_text,
                        re.IGNORECASE):
                continue
            if re.match(r"\s*the\s+following\b", sent_text,
                        re.IGNORECASE):
                continue
            passive_ok = False
            if passive:
                if modal_text == "may":
                    passive_ok = (_soft_passive_by_agent(may_head, doc_sent)
                                  is not None)
                    # iter15 fixT2b: deontilised markerid (suletud
                    # klass) vabastavad agentuurita passiivi --
                    # 'items may be sold individually provided ...'.
                    if not passive_ok and _soft_deontic_marker_near(
                            may_head, sent_text):
                        passive_ok = True
                else:
                    # 'may not be <tegevus-VBN>' on keelu standardvorm;
                    # statiivne passiiv ('may not be included') jaab valja.
                    passive_ok = not _verb_is_stative(may_head.lemma_.lower())
                if not passive_ok:
                    continue
            elif _is_epistemic_modal(may_head):
                # iter15 fixT2c: kopulaarne 'may only be <acomp>' on
                # eligibility-luba ('Some positions may only be open
                # to candidates with status'), mitte episteemiline
                # kopula -- erand AINULT deontilise markeri ja
                # acomp/attr-täiendi koosolu korral.
                if (modal_text == "may"
                        and may_head is not None
                        and may_head.lemma_.lower() == "be"
                        and any(c.dep_ in ("acomp", "attr")
                                for c in may_head.children)
                        and _soft_deontic_marker_near(
                            may_head, sent_text)):
                    passive_ok = True
                else:
                    continue
            # fixS2c: aktiivne may + objektita inohatiivne pea-verb
            # ('plankton communities may change') = võimalikkus.
            if (not passive and may_head is not None
                    and _verb_is_inchoative(may_head.lemma_.lower())
                    and not any(c.dep_ in ("dobj", "dative", "ccomp",
                                           "xcomp", "oprd", "acomp")
                                for c in may_head.children)):
                continue
            if (os.environ.get("RULE_EXTRACTOR_EPISTEMIC_MAY_NOT", "1")
                    == "1"
                    and modal_text == "may not"
                    and may_head is not None
                    and _verb_is_cognition_or_perception(
                        may_head.lemma_.lower())):
                continue
            if _subject_head_lemma(doc_sent, abs_modal_start) in \
                    _NON_AGENTIVE_MAY_HEADS:
                continue
            if not passive_ok:
                if not _agent_is_animate(agent, doc_sent):
                    continue
                if _context_agent_lacks_verb_support(agent, may_head, doc_sent):
                    continue
        else:
            # fixS should-lisavarav: kopulaarne predikatiiv ILMA objekti
            # ja passiivita ('should be available/useful') on episteemiline
            # ootus, mitte adressaadi-soovitus. Passiivne tegevus
            # ('should be tested') jaab alles.
            sh_head = _modal_head_verb(doc_sent, abs_modal_start)
            if (sh_head is not None
                    and not (sh_head.tag_ == "VBN"
                             and any(c.dep_ == "auxpass"
                                     for c in sh_head.children))):
                has_pred = any(c.dep_ in ("acomp", "attr", "oprd")
                               for c in sh_head.children)
                has_obj = any(c.dep_ in ("dobj", "dative", "nsubjpass",
                                         "ccomp")
                              for c in sh_head.children)
                if has_pred and not has_obj:
                    continue

        # fixS3: trunkatsioon-junk. Mitte-passiivne pea-verb ILMA
        # täiendita ("These products may release.", "You may also
        # re-.") on parsimis-/lõikamisjääk, mitte norm; interrogatiivne
        # if/whether-komplement ("You should consider if ...") on
        # küsimuse sisu (tingimus-advcl "worn if available" on advcl,
        # ei taba).
        _soft_head = _modal_head_verb(doc_sent, abs_modal_start)
        if _soft_head is None:
            if len(action.split()) <= 2:
                continue
        else:
            _soft_passive_head = (
                (_soft_head.tag_ == "VBN"
                 and any(c.dep_ == "auxpass"
                         for c in _soft_head.children))
                or any(c.dep_ == "nsubjpass"
                       for c in _soft_head.children))
            if not _soft_passive_head:
                if not any(c.dep_ in ("dobj", "dative", "prep", "xcomp",
                                      "ccomp", "acomp", "attr", "oprd",
                                      "agent")
                           and c.idx > abs_modal_start
                           for c in _soft_head.children):
                    continue
                if any(c.dep_ == "ccomp" and c.idx > abs_modal_start
                       and any(g.dep_ == "mark"
                               and g.lemma_.lower() in ("if", "whether")
                               for g in c.children)
                       for c in _soft_head.children):
                    continue

        rule = build_rule(agent, action, condition, modal_type,
                          modal_text, sent_text, doc_sent=doc_sent)
        if rule:
            # fixS3: tasakaalustamata jutumärk rule_text-is on
            # tsiteerimis-jääk (M9c muster); "to should/may" on
            # grammatiliselt võimatu modaalpositsioon -> malformeerunud
            # agent (sulgudega vahetekst kleebitud subjekti sisse).
            if rule["rule_text"].count('"') % 2 == 1:
                continue
            # iter15 fixT4: tasakaalustamata sulg rule_text-is on
            # katkise agent-uri jääk (sama muster nagu
            # jutumärgi-värav ülal).
            if (rule["rule_text"].count("(")
                    != rule["rule_text"].count(")")):
                continue
            if re.search(r"\bto\s+(?:should|may)\b",
                         rule["rule_text"]):
                continue
            rule["rule_class"] = ("R_soft" if modal_text.startswith("should")
                                  else "R_perm")
            rule["soft_modal"] = True
            rule["modal_strength"] = ("recommendation"
                                      if rule["rule_class"] == "R_soft"
                                      else "permission")
            if agent_inherited:
                rule["agent_inherited"] = True
            rules.append(rule)
    return rules


# ============================================================
# ŽANRI-TRIGGERID (valvur RULE_EXTRACTOR_GENRE_TRIGGERS, vaikimisi "0")
# ============================================================
# Triggerite allikas on AINULT žanri välisdokumentatsioon / üldteadmus
# žanri fraasoloogia-konventsioonidest, MITTE hindamiskorpuste
# vahelejäänud juhtumid (testhulga leke oleks metodoloogiliselt
# keelatud). Iga triggeri provenience on kommentaaris allikaga:
#
#   G1 passiiv-soovitus 'X is/are (not) recommended/suggested/advised':
#      GRADE Working Group (Guyatt et al., BMJ 2008;336:924) —
#      tugev/nõrk soovitus; USPSTF ja NICE juhendite standardfraasid
#      'X is recommended' / 'X is not recommended' (recommend against).
#   G1b ekstrapositsioon 'It is recommended that S (be) V' — sama
#      kliinilise juhendi konventsiooni passiiv-ekstrapositsioon.
#   G2 'X is indicated / contraindicated (for/in ...)': kliiniliste
#      ravijuhendite ja ravimi infolehe (FDA label / SmPC)
#      konventsioon — 'indicated for' = soovituslik kasutus,
#      'contraindicated' = keeld.
#   G3 lausealgeline 'Consider (offering) X': NICE juhendi
#      stiilikonventsioon nõrga soovituse jaoks.
#   G4 'X hereby agrees/covenants to Y': lepingu-keele konventsioon
#      (contract-drafting kirjandus, nt Adams, A Manual of Style for
#      Contract Drafting) — 'hereby agrees to' on kohustus-keel.
_GENRE_RECOMMEND_LEMMAS = {"recommend", "suggest", "advise"}
_GENRE_HEREBY_LEMMAS = {"agree", "covenant"}


def _genre_nominal_action(tok, drop_ids):
    """Nominaaltegevuse tekst: verbi alampuu ilma verbi, abiverbide,
    eituse ja agentuur-PP-ta ('MRI for women over 50'). Kirjavahemärgid
    jaavad teksti sisse (muidu kleepuksid sõnad kokku); servast
    eemaldab strip."""
    toks = [t for t in tok.subtree
            if t.i not in drop_ids and t.dep_ != "agent"]
    return _strip_lead(
        "".join(t.text_with_ws for t in toks).strip(" ,;:."))


def extract_genre_frame_from_sentence(sent_text, doc_sent):
    """Žanri-üldised trigger-raamid ühest lausest.

    AINULT valvuri RULE_EXTRACTOR_GENRE_TRIGGERS=1 all (vaikimisi
    VÄLJAS). Triggerite provenience on dokumenteeritud mooduli
    päise-kommentaaris (_GENRE_RECOMMEND_LEMMAS kohal): allikaks on
    žanri välisdokumentatsioon, mitte hindamiskorpuste vahelejäänud.
    Tagastab reegli-dictide loendi (method määrab kutsuja); iga reegel
    kannab genre_frame-tunnust (G1/G1b/G2/G3/G4).
    """
    rules = []
    if os.environ.get("RULE_EXTRACTOR_GENRE_TRIGGERS", "0") != "1":
        return rules
    looks_like = _looks_like_sentence(doc_sent)
    if (PURPOSE_RE.search(sent_text) or _is_meta_textual(sent_text)
            or REPORTED_NORM_RE.search(sent_text)):
        return rules
    # Illustratiivne näide ('For example, ... is recommended') pole
    # üldine norm — sama värav nagu M3-l.
    if re.match(r"\s*(?:for\s+example|for\s+instance|e\.\s*g\.?)",
                sent_text, re.IGNORECASE):
        return rules

    def _be_number(subj_tok):
        return ("are" if subj_tok.tag_ in ("NNS", "NNPS")
                or subj_tok.lower_ in ("they", "these", "those")
                else "is")

    def _emit(agent, action, mtype, modal_text, tag):
        if not action or len(action) < 5:
            return
        if is_noise(sent_text, modal_text, action, agent):
            return
        rule = build_rule(agent, action,
                          extract_condition(sent_text, doc_sent),
                          mtype, modal_text, sent_text, doc_sent=doc_sent)
        if rule:
            rule["genre_frame"] = tag
            rules.append(rule)

    # ── G1/G1b: passiiv-soovitus ──
    if looks_like:
      for tok in doc_sent:
        if (tok.pos_ != "VERB"
                or tok.lemma_.lower() not in _GENRE_RECOMMEND_LEMMAS):
            continue
        if not any(c.dep_ == "auxpass" for c in tok.children):
            continue
        if _m3_predicate_is_embedded(tok):
            continue
        # Modaali all ('should be recommended') kuulub M1/soft-passile.
        if any(c.dep_ == "aux" and c.lemma_.lower() in _M3_DEFER_MODALS
               for c in tok.children):
            continue
        negated = any(c.dep_ == "neg" for c in tok.children)
        subj = next((c for c in tok.children
                     if c.dep_ in ("nsubjpass", "nsubj")), None)
        if subj is None:
            continue
        ccomp = next((c for c in tok.children
                      if c.dep_ in ("ccomp", "xcomp")
                      and c.pos_ in ("VERB", "AUX")), None)
        # G1b: 'It is (not) recommended that S (be) V' — normi kandja on
        # ccomp-i subjekt, tegevus ccomp-i predikaat (K8/finA4 muster).
        if subj.lower_ == "it":
            if ccomp is None or ccomp.dep_ != "ccomp":
                continue
            csubj = next((c for c in ccomp.children
                          if c.dep_ in ("nsubj", "nsubjpass")), None)
            if csubj is None:
                continue
            # Infinitiivne ccomp ('it is suggested not to add X') pole
            # that-klausel oma subjektiga — agent ja polaarsus muutuksid
            # ebaselgeks; jäta vahele (puuduv > vale).
            if any(c.dep_ == "mark" and c.lower_ == "to"
                   for c in ccomp.children):
                continue
            # Modaaliga ccomp käib M1 kaudu (fixJ soovitus-erand).
            if any(c.tag_ == "MD" for c in ccomp.children):
                continue
            agent = _sanitize_agent(_np_of_subject(csubj, doc_sent)) or ""
            # A4-muster: action'i jäävad ccomp-juure kohal/pärast olevad
            # tokenid + juure OMA aux/neg-lapsed ('be screened' — 'be'
            # on enne juurt); lause-eelne PP (parseri haakinud ccomp
            # alampuu alla) jääb välja, sest pole juure otsene aux-laps.
            excl = {t.i for t in csubj.subtree}
            atoks = [t for t in ccomp.subtree
                     if t.i not in excl and t.dep_ not in ("mark", "punct")
                     and (t.i >= ccomp.i
                          or (t.head.i == ccomp.i
                              and t.dep_ in ("aux", "auxpass", "neg")))]
            action = (_span_text(atoks).strip(" ,;:.") if atoks else "")
            action = _strip_lead(action)
            if negated:
                _emit(agent, action, "prohibition", "should not", "G1b")
            else:
                _emit(agent, action, "recommendation", "should", "G1b")
            continue
        # Tavapassziiv: 'MRI is recommended (for/to ...)'.
        # ccomp-laps koos mitte-'it' subjektiga on coref-asenduse
        # segamini parsitud ekstrapositsioon ('For patients with X, it is
        # recommended that ...' -> 'it' asendatud antetsendiga) —
        # nominaal-tegevus neelaks ccomp-i sisu; jätka konservatiivselt
        # vahele (puuduv > vale).
        if ccomp is not None and ccomp.dep_ == "ccomp":
            continue
        if negated:
            # Eitatud soovitus renderdatakse verbatim-pinnana
            # ('X is not recommended ...'), et modaalsust ei tugevdataks.
            drop_ids = {tok.i}
            drop_ids.update(c.i for c in tok.children
                            if c.dep_ in ("aux", "auxpass", "neg"))
            drop_ids.update(t.i for c in tok.children if c.dep_ == "agent"
                            for t in c.subtree)
            action = _genre_nominal_action(tok, drop_ids)
            _emit("", action, "recommendation",
                  f"{_be_number(subj)} not {tok.text.lower()}", "G1")
            continue
        if ccomp is not None and ccomp.dep_ == "xcomp":
            # 'MRI is recommended to diagnose X' — agent + infinitiiv.
            # Komplemendi EITUS ('X is suggested not to be used') kannab
            # soovituse polaarsust: eitus liigub modaali ('should not'),
            # mitte tegevuse teksti (muidu '... should not to be used').
            agent = _sanitize_agent(_np_of_subject(subj, doc_sent)) or ""
            if not agent:
                continue
            xneg = next((c for c in ccomp.children if c.dep_ == "neg"),
                        None)
            if xneg is not None:
                toks = [t for t in ccomp.subtree if t.i != xneg.i]
                action = _strip_lead(
                    "".join(t.text_with_ws for t in toks).strip(" ,;:."))
                _emit(agent, action, "prohibition", "should not", "G1")
            else:
                action = _strip_lead(_complete_subtree_text(ccomp))
                _emit(agent, action, "recommendation",
                      f"{_be_number(subj)} {tok.text.lower()} to", "G1")
            continue
        # Paljas/PP-komplement ('Screening is recommended for women'):
        # nominaal-renderdus — action on subjekt + täiendid.
        drop_ids = {tok.i}
        drop_ids.update(c.i for c in tok.children
                        if c.dep_ in ("aux", "auxpass", "neg"))
        drop_ids.update(t.i for c in tok.children if c.dep_ == "agent"
                        for t in c.subtree)
        action = _genre_nominal_action(tok, drop_ids)
        _emit("", action, "recommendation",
              f"{_be_number(subj)} {tok.text.lower()}", "G1")

    # ── G2: 'X is indicated / contraindicated (for/in ...)' ──
    if looks_like:
      for tok in doc_sent:
        low = tok.lemma_.lower()
        head_verb = None
        subj = None
        if tok.pos_ == "VERB" and low in {"indicate", "contraindicate"}:
            if not any(c.dep_ == "auxpass" for c in tok.children):
                continue
            # 'indicated that ...' on väide, mitte soovitus.
            if any(c.dep_ == "ccomp" for c in tok.children):
                continue
            head_verb = tok
            subj = next((c for c in tok.children
                         if c.dep_ == "nsubjpass"), None)
        elif (tok.lower_ in ("indicated", "contraindicated")
              and tok.dep_ in ("acomp", "attr")
              and tok.head.lemma_.lower() == "be"
              and tok.head.dep_ == "ROOT"):
            head_verb = tok.head
            subj = next((c for c in tok.head.children
                         if c.dep_ in ("nsubj", "nsubjpass")), None)
        else:
            continue
        if subj is None or subj.lower_ == "it":
            continue
        if (_m3_predicate_is_embedded(tok)
                or _m3_predicate_is_embedded(head_verb)):
            continue
        if any(c.dep_ == "aux" and c.lemma_.lower() in _M3_DEFER_MODALS
               for c in head_verb.children):
            continue
        negated = any(c.dep_ == "neg" for c in head_verb.children)
        is_contra = (low == "contraindicate"
                     or tok.lower_ == "contraindicated")
        drop_ids = {tok.i, head_verb.i}
        drop_ids.update(c.i for c in head_verb.children
                        if c.dep_ in ("aux", "auxpass", "neg"))
        action = _genre_nominal_action(head_verb, drop_ids)
        be = _be_number(subj)
        neg = "not " if negated else ""
        if is_contra:
            # Kontraindikatsioon on kliiniline keeld (prohibition-klass),
            # pinna-renderdus verbatim ('X is contraindicated in ...').
            _emit("", action, "prohibition",
                  f"{be} {neg}contraindicated", "G2")
        else:
            _emit("", action, "recommendation",
                  f"{be} {neg}indicated", "G2")

    # ── G3: lausealgeline 'Consider (offering) X' (NICE nõrk soovitus) ──
    if re.match(r"\s*consider\b", sent_text, re.IGNORECASE):
        for tok in doc_sent:
            if not (tok.pos_ == "VERB" and tok.lemma_.lower() == "consider"
                    and tok.dep_ == "ROOT" and tok.tag_ in ("VB", "VBP")):
                continue
            if any(c.dep_ in ("nsubj", "nsubjpass", "neg")
                   for c in tok.children):
                break
            comp = next((c for c in tok.children
                         if c.dep_ in ("xcomp", "dobj")), None)
            if comp is None:
                break
            action = _strip_lead(
                _span_text(list(comp.subtree)).strip(" ,;:."))
            _emit("", action, "recommendation", "is recommended", "G3")
            break

    # ── G4: 'X hereby agrees/covenants to Y' (lepingu kohustus-keel) ──
    if looks_like:
      for tok in doc_sent:
        if (tok.pos_ != "VERB"
                or tok.lemma_.lower() not in _GENRE_HEREBY_LEMMAS):
            continue
        if not any(c.dep_ == "advmod" and c.lower_ == "hereby"
                   for c in tok.children):
            continue
        if _m3_predicate_is_embedded(tok):
            continue
        # Modaaliga vorm ('shall hereby agree') kuulub M1-le.
        if any(c.tag_ == "MD" for c in tok.children):
            continue
        if any(c.dep_ == "neg" for c in tok.children):
            continue
        subj = next((c for c in tok.children if c.dep_ == "nsubj"), None)
        xcomp = next((c for c in tok.children
                      if c.dep_ == "xcomp" and c.pos_ == "VERB"), None)
        if subj is None or xcomp is None:
            continue
        agent = _sanitize_agent(_np_of_subject(subj, doc_sent)) or ""
        action = _strip_lead(_complete_subtree_text(xcomp))
        _emit(agent, action, "obligation", "must", "G4")

    return rules


_LONG_TEXT_CHUNK_LIMIT = 30000
_LONG_TEXT_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+")


def _split_long_text(text, limit=_LONG_TEXT_CHUNK_LIMIT):
    """Jaga pikk tekst lause-piiridel <= limit-tähelisteks tükkideks.

    spaCy nlp.max_length (=50000) ületavad segmendid põhjustavad nlp()
    erindi; ilma tükelduseta kaoks kogu segment vaikselt. Lõikamine toimub
    ainult lause-lõpumärgi järel, nii et ükski lause ei katke.
    """
    sentences = _LONG_TEXT_SENT_SPLIT.split(text)
    chunks = []
    current = ""
    for sent in sentences:
        if current and len(current) + 1 + len(sent) > limit:
            chunks.append(current)
            current = sent
        else:
            current = f"{current} {sent}" if current else sent
    if current:
        chunks.append(current)
    return chunks


_HINT_WEAK_MODAL_RE = re.compile(r"\b(?:should|may|could|might)\b",
                                 re.IGNORECASE)
_HINT_NORMATIVE_RE = re.compile(
    r"\b(?:require[sd]?|requiring|prohibit[sd]?|forbid(?:s|den)?|"
    r"obligat\w+|responsible\s+for|supposed\s+to|ha(?:ve|s)\s+to|"
    r"need(?:s)?\s+to|mandatory|compulsory|"
    r"allow(?:s|ed)?\s+to|permit(?:s|ted)?\s+to)\b",
    re.IGNORECASE,
)


def _restore_encoded_exception_condition(rule):
    """Taasta condition-komponent, kui aktiveerimiserand on reegli
    teksti kodeeritud ('IF NOT (X) THEN ...').

    exception_priority.analyze_rule t6stab unless-erandi exceptions[]
    metaandmetesse ja tuhjendab condition-valja (tingimus elab
    rule_text-is edasi). Verifikaatori D2-vaade kasutab aga
    condition-komponenti: tuhja valja korral lipitsetakse
    condition_missing, kuigi tingimus on reeglis verbatim olemas.
    Taasta vali AINULT siis, kui erandi tingimus on reegli tekstis
    verbatim renderdatud -- semantika ei muutu, komponent hakkab
    kajastama juba olemasolevat.
    """
    if rule.get("condition"):
        return rule
    text = str(rule.get("rule_text") or "")
    if not text.lstrip().casefold().startswith("if not ("):
        return rule
    for exception in rule.get("exceptions") or []:
        condition = str(exception.get("condition") or "").strip()
        if (exception.get("kind") == "activation_exception"
                and exception.get("formalizable")
                and condition
                and condition.casefold() in text.casefold()):
            rule["condition"] = condition
            rule["condition_keyword"] = exception.get("marker") or "unless"
            return rule
    return rule


def _hint_types(sent_text):
    """Tagasta lauses leiduvate reegli-vihjete tüübid (või tühi list)."""
    hints = []
    if DEONTIC_RE.search(sent_text):
        hints.append("strong_modal")
    if _HINT_WEAK_MODAL_RE.search(sent_text):
        hints.append("weak_modal")
    if _HINT_NORMATIVE_RE.search(sent_text):
        hints.append("normative_verb")
    if CONDITION_STARTERS.search(sent_text):
        hints.append("conditional")
    return hints


def _extract_enumerated_rules(original_text):
    """Keep a list's governing clause, local guards and explicit coordination."""
    rules = []
    spans = []
    for block in parse_enumerations(str(original_text or "")):
        lead = re.sub(r"^(?:\s*\([A-Za-z0-9]+\)\s*)+", "", block["lead"])
        lead = re.sub(r"\s+", " ", lead).strip()
        if (not DEONTIC_RE.search(lead)
                or len(lead) > nlp.max_length
                or len(block["source"]) > nlp.max_length):
            continue
        lead_doc = nlp(lead)
        sent = next(iter(lead_doc.sents), None)
        if sent is None:
            continue
        selected = None
        for match in DEONTIC_RE.finditer(lead):
            head = _modal_head_verb(sent, match.start())
            if head is not None and head.dep_ == "ROOT":
                selected = match
                break
        if selected is None:
            continue
        modal = selected.group(0)
        modal_type = DEONTIC_MODALS.get(modal.lower())
        if modal_type is None:
            continue
        agent = extract_agent(lead[:selected.start()], sent, selected.start())
        if not agent:
            continue
        # Permission still needs an actor or an explicit passive construction.
        if (modal_type == "permission" and not _agent_is_animate(agent, sent)
                and not re.match(r"\s*be\b", lead[selected.end():], re.I)):
            continue
        source = block["source"]
        body = source[source.find(":") + 1:].strip()
        action = lead[selected.end():].strip() + ": " + body
        condition = extract_condition(lead, sent)
        condition_text = condition.get("text") if condition else None
        role = "action"
        temporal = re.search(r"\b(after|before|until)\b[^:]*$", lead[selected.end():], re.I)
        if temporal:
            role = "condition"
            if not condition_text:
                offset = selected.end() + temporal.start()
                condition_text = lead[offset:] + ": " + body
                action = lead[selected.end():offset].strip()
                condition = {"text": condition_text, "keyword": temporal.group(1).lower()}
        elif all(re.match(r"\s*(?:after|before|until|considering)\b", item["text"], re.I)
                 for item in block["tree"]["items"]):
            role = "condition"
            if not condition_text:
                condition_text = body
                condition = {"text": body, "keyword": "and"}
                action = lead[selected.end():].strip()
        enumeration = {"version": block["version"], "role": role,
                       "source_text": source, "tree": block["tree"]}
        source_doc = nlp(source)
        rules.append({
            "rule_text": re.sub(r"\s+", " ", source).strip(),
            "agent": agent, "action": action,
            "condition": condition_text,
            "condition_keyword": condition.get("keyword") if condition else None,
            "categorical": not bool(condition_text),
            "modal": modal, "modal_type": modal_type,
            "source_sentence": source,
            "annotation": json.dumps(_serialize_annotation(list(source_doc.sents)), ensure_ascii=False),
            "enumerations": [enumeration],
            "method": "enumerated_rule",
        })
        spans.append((block["start"], block["end"]))
    remainder = str(original_text or "")
    for start, end in reversed(spans):
        remainder = remainder[:start] + " " + remainder[end:]
    return rules, remainder


def process_row(original_text):
    """Extract rules while retaining complete governing colon-list spans."""
    list_rules, remainder = _extract_enumerated_rules(original_text)
    other_rules, genre = _process_plain_row(remainder)
    for rule in list_rules:
        enrich_exception_priority_rule(rule)
        _restore_encoded_exception_condition(rule)
    return list_rules + other_rules, genre


def _process_plain_row(original_text):
    """Extract all deontic rules from a single row's original text."""
    text = clean_text(original_text)
    if not text or len(text) < 20:
        return [], GENRE_WEB
    text = _strip_meta_prefixes(text)
    # Colon-list content is source evidence and must survive preprocessing.

    all_candidates = []

    def add_candidates(rules, method):
        for rule in rules:
            rule["method"] = method
            all_candidates.append(rule)

    # Process with spaCy
    try:
        doc = nlp(text)
    except Exception:
        # RULE_EXTRACTOR_CHUNK_LONG (default "1"): >max_length segmendid
        # ei tohi vaikselt kaduda — tükelda lause-piiridel ja töötle
        # tükk kaupa rekursiivselt. Kui tükeldada ei õnnestu (üksik
        # ülipikk "lause"), jääb vana käitumine (tühi tulemus).
        if (os.environ.get("RULE_EXTRACTOR_CHUNK_LONG", "1") == "1"
                and len(text) > nlp.max_length):
            merged = []
            genre_out = GENRE_WEB
            # tüki piir arvutatakse kehtiva max_length'i suhtes (turvavaru
            # 60%), nii et madalamal max_length'il rekursioon koondub
            chunk_limit = max(200, int(nlp.max_length * 0.6))
            chunks = _split_long_text(text, limit=chunk_limit)
            if len(chunks) > 1 or (chunks and len(chunks[0]) < len(text)):
                for chunk in chunks:
                    if len(chunk.strip()) < 20:
                        continue
                    chunk_rules, genre_out = process_row(chunk)
                    merged.extend(chunk_rules)
                return merged, genre_out
        return [], GENRE_WEB

    # Run-on parandus + koreferents: _fast_repair_and_coref (hübriid-versioon,
    # vt selle docstring) re-parsib AINULT tegelikult muudetud laused kogu
    # lehe asemel (~1,3x kiirem), koreferents jääb üheks täisdoc-i sammuks.
    # ~83% teksti-tasemel identne varasema clean_text->nlp->repair->nlp->
    # coref->nlp ahelaga (jääkebakõla põhjus dokumenteeritud funktsiooni
    # docstring'is — spaCy trf sisemine akendus pikkadel lehtedel).
    try:
        doc = _fast_repair_and_coref(doc)
        text = doc.text
    except Exception:
        pass

    # Žanri-otsus TERVE lehe kohta (üks kord, mitte lause kaupa) -- vt
    # classify_genre docstring. Mõjutab ainult Method 5 trigeri-nõuet.
    genre = classify_genre(doc)

    # Method 1: Deontic modal extraction per sentence
    prev_sents = []
    for sent in doc.sents:
        sent_text = sent.text.strip()
        if len(sent_text) >= 15:
            add_candidates(
                extract_deontic_from_sentence(sent_text, sent, prev_sents),
                "deontic_modal",
            )
        prev_sents.append(sent)
        if len(prev_sents) > 3:
            prev_sents.pop(0)

    # Method 3: Modal-less obligations (require/prohibit + imperative)
    for sent in doc.sents:
        sent_text = sent.text.strip()
        if len(sent_text) < 15:
            continue
        add_candidates(
            extract_modalless_from_sentence(sent_text, sent),
            "modalless_obligation",
        )

    # fixM8 (iter13): nominaalne/impersooniline deontika (ilma modaalverbita)
    for sent in doc.sents:
        sent_text = sent.text.strip()
        if len(sent_text) < 15:
            continue
        add_candidates(
            extract_nominal_deontic_from_sentence(sent_text, sent),
            "modalless_obligation",
        )

    # Lahendamata tingimuslause-kandidaatide kogumine (valvur
    # RULE_EXTRACTOR_EMIT_UNRESOLVED_COND=1). Lisatakse PEALE dedup'i
    # eraldi klassina 'conditional_unresolved' — ei osale dedup'is ega
    # muuda olemasolevate meetodite käitumist.
    _unresolved_cond = ([] if os.environ.get(
        "RULE_EXTRACTOR_EMIT_UNRESOLVED_COND", "0") == "1" else None)

    # Method 2: Explicit IF...THEN patterns (kasuta juba arvutatud doc'i)
    add_candidates(
        extract_explicit_conditionals(text, doc, _unresolved_cond), "explicit_conditional"
    )

    # Method 4: Tagantjärele tingimus ('Y if X' -> IF X THEN Y), sh paljas imperatiiv
    add_candidates(
        extract_postposed_conditionals(text, doc, _unresolved_cond), "postposed_conditional"
    )

    # Method 5: Operatsioonireeglid (reegli-signaal imperatiivid: NEVER/ALWAYS/DO NOT/IMMEDIATELY)
    for sent in doc.sents:
        sent_text = sent.text.strip()
        if len(sent_text) < 15:
            continue
        add_candidates(
            extract_operational_from_sentence(sent_text, sent, genre=genre),
            "operational_signal",
        )

    # Method 5a: Tingimuslik pealkiri ('If you lose power:') -> järgnevad imperatiivid
    add_candidates(
        extract_heading_conditionals(text, doc), "heading_conditional"
    )

    # Explicit definitions and counts-as classifications use their own
    # component key; they must not participate in action-based deduplication.
    add_candidates(extract_constitutive_rules(text, doc), "constitutive_rule")

    # iter14 fixS: pehmed modaalid (should/may) eraldi klassidena
    # R_soft/R_perm. Vaikimisi VALJAS (RULE_EXTRACTOR_ENABLE_SOFT=1
    # lulitab sisse). Puhtalt lisanduv: toodeldakse ainult laused,
    # millest kovad meetodid reeglit ei andnud (duplikaat-valtimine).
    if os.environ.get("RULE_EXTRACTOR_ENABLE_SOFT", "0") == "1":
        _covered_src = set()
        for _r in all_candidates:
            _s = (_r.get("source_sentence") or "").strip()
            if _s:
                _covered_src.add(_s)
        _prev_soft = []
        for sent in doc.sents:
            sent_text = sent.text.strip()
            if len(sent_text) >= 15 and sent_text not in _covered_src:
                add_candidates(
                    extract_soft_modal_from_sentence(
                        sent_text, sent, _prev_soft),
                    "soft_modal",
                )
            _prev_soft.append(sent)
            if len(_prev_soft) > 3:
                _prev_soft.pop(0)

    # Žanri-üldised trigger-raamid (valvur RULE_EXTRACTOR_GENRE_TRIGGERS=1,
    # vaikimisi VÄLJAS). Triggerite allikas on žanri välisdokumentatsioon
    # (GRADE/USPSTF/NICE kliiniline fraasoloogia, lepingu-keele
    # konventsioonid) — MITTE hindamiskorpuste vahelejäänud juhtumid.
    # Puhtalt lisanduv: töödeldakse ainult laused, millest olemasolevad
    # meetodid reeglit ei andnud (sama muster nagu soft-modal).
    if os.environ.get("RULE_EXTRACTOR_GENRE_TRIGGERS", "0") == "1":
        _covered_genre = set()
        for _r in all_candidates:
            _s = (_r.get("source_sentence") or "").strip()
            if _s:
                _covered_genre.add(_s)
        for sent in doc.sents:
            sent_text = sent.text.strip()
            if len(sent_text) >= 15 and sent_text not in _covered_genre:
                add_candidates(
                    extract_genre_frame_from_sentence(sent_text, sent),
                    "genre_frame",
                )

    # Exceptions and priority cues are part of semantic identity.  Enrich every
    # candidate before deduplication so rules that differ by exception/scope
    # cannot collapse merely because their bare actions match.
    for rule in all_candidates:
        enrich_exception_priority_rule(rule)
        _restore_encoded_exception_condition(rule)

    # Merge only provably identical semantics.  Similar/partial candidates
    # remain visible and receive a possible-overlap group from the helper.
    # Valvur RULE_EXTRACTOR_KEEP_DUPLICATES=1: duplikaate EI liideta — iga
    # esinemiskoht jääb alles ja saab review_comment='korduv reegel ...'.
    from dedup_rules import deduplicate_rules
    all_rules = deduplicate_rules(
        all_candidates,
        keep_duplicates=os.environ.get(
            "RULE_EXTRACTOR_KEEP_DUPLICATES", "0") == "1",
    )

    if _unresolved_cond:
        for cand in _unresolved_cond:
            cand["method"] = "conditional_unresolved"
            cand["rule_class"] = "R_unresolved_conditional"
        all_rules.extend(_unresolved_cond)

    # Hint-fallback (valvur RULE_EXTRACTOR_EMIT_HINT_FALLBACK=1): iga lause,
    # millel on reegli-vihje, kuid mida ükski meetod ega unresolved-raja ei
    # katnud, saab parima-võimaliku kirje koos review_comment-iga, mis
    # kirjeldab puudujääki. Ei osale dedup'is (lisatakse peale dedup'i),
    # et mitte muuta olemasolevate meetodite käitumist.
    if os.environ.get("RULE_EXTRACTOR_EMIT_HINT_FALLBACK", "0") == "1":
        covered_src = {
            re.sub(r"\s+", " ", (rule.get("source_sentence") or "").strip())
            for rule in all_rules
        }
        covered_src.discard("")
        for sent in doc.sents:
            sent_text = re.sub(r"\s+", " ", sent.text.strip())
            if len(sent_text) < 15 or sent_text in covered_src:
                continue
            hints = _hint_types(sent_text)
            if not hints:
                continue
            comment = (
                f"reegli-vihje ({', '.join(hints)}) olemas, kuid "
                "struktuurne ekstrakt ebaõnnestus (agent/tegevus/tingimus "
                "jäi eraldamata) — vajab inimülevaadet"
            )
            if sent_text.rstrip().endswith("?"):
                comment += "; küsimus — tõenäoliselt mitte reegel"
            all_rules.append({
                "rule_text": sent_text,
                "agent": "",
                "action": sent_text,
                "condition": None,
                "condition_keyword": None,
                "categorical": False,
                "modal": "",
                "modal_type": "hint_fallback",
                "else_action": None,
                "source_sentence": sent_text,
                "annotation": json.dumps(_serialize_annotation([sent]),
                                         ensure_ascii=False),
                "method": "hint_fallback",
                "rule_class": "R_hint_fallback",
                "hint_types": hints,
                "review_comment": comment,
            })

    return all_rules, genre


# ============================================================
# COMPARISON
# ============================================================

def count_llm_rules(fixed_rule_text):
    """Count IF-rules in LLM-extracted fixed_rule column."""
    if not fixed_rule_text or pd.isna(fixed_rule_text):
        return 0
    return str(fixed_rule_text).upper().count("IF ")


# Deontilise JSON-objekti 8 välja (kasutaja kinnitatud 16.08.2026). Teksti-
# väljad (agent/condition/action/modal/else_action) saavad KUJU {"text":...,
# "annotation":[...]} — annotation on vastavate tokenite lingvistiline info
# (vt _serialize_annotation), leitud SÕNA-JADA TÄPSE vastega lause tokenite
# seast (mitte tähemärgi-offset — otsime juba tokeniseeritud loendist).
# Kategoorilised/tuletatud väljad (condition_keyword/modal_type/categorical)
# jäävad lihtväärtusteks, neil pole "annotatsiooni" (pole verbatim tsitaat).
_DEONTIC_TEXT_KEYS = (
    "agent", "condition", "action", "modal", "else_action",
    "normative_source",
)
_CONSTITUTIVE_TEXT_KEYS = (
    "definiendum", "definiens", "source_subject", "source_complement"
)
_DEONTIC_PLAIN_KEYS = (
    "condition_keyword",
    "modal_type",
    "categorical",
    "else_condition_negated",
    "else_inherits_normativity",
)


def _match_span_annotation(sent_groups, text):
    """Otsi 'text' (nt agent/action väärtus) sõna-jadana annotatsiooni
    lause-gruppide tokenite seast (tähemärgitundetu, sõna-kaupa TÄPNE
    vaste). Tagastab vastavad token-annotatsioonid, või [] kui täpset
    vastet ei leitud (0-hallutsinatsioon: puuduv > vale vaste — nt kui
    väärtus sai puhastuskäigus ümber kirjutatud, mitte otse tsiteeritud)."""
    if not text:
        return []
    words = str(text).split()
    if not words:
        return []
    for group in sent_groups:
        toks = group.get("tokens", [])
        n, m = len(toks), len(words)
        for start in range(n - m + 1):
            if all(toks[start + j]["text"].lower() == words[j].lower()
                   for j in range(m)):
                return toks[start:start + m]
    return []


def _find_root_annotation(sent_groups):
    """Leia lause peaverb (dep=='ROOT') esimesest annotatsiooni lause-
    grupist -> {"text":..., "annotation":[<see üks token>]}. root(s)
    formaalkirjelduse mõttes (vt kasutaja 16.08.2026 kirjeldust A(s)=
    <root,subj,aux,obj,cond>) -- NB aux(s)/cond(s) allikas EI OLE veel
    meetodite lõikes ühtlustatud (teadlikult praegu kõrvale jäetud)."""
    for group in sent_groups:
        for tok in group.get("tokens", []):
            if tok.get("dep") == "ROOT":
                return {"text": tok["text"], "annotation": [tok]}
    return {"text": None, "annotation": []}


def _is_elliptical_condition(annotation_tokens):
    """Kas tingimuse tokenite seas PUUDUB subjekt (nsubj/nsubjpass) JA
    esimene token on mineviku kesksõna (VBN) — nt 'if submitted'/'when
    recycled'/'unless specified'. Subjekt+koopula on ELIDEERITUD ('if
    [it is] submitted'); referent (kui üldse) tuleb kusagilt mujalt
    lausest, mitte tingimuse enda tekstist. Leid 17.08.2026: 27/443
    (~6%) reaalse EPA-korpuse tingimusest. 0-hallutsinatsioon: MÄRGISTA
    (mitte üritata referenti ise ära arvata ega reeglit vaikimisi
    kõrvale jätta)."""
    if not annotation_tokens:
        return False
    if any(t.get("dep") in ("nsubj", "nsubjpass") for t in annotation_tokens):
        return False
    return annotation_tokens[0].get("tag") == "VBN"


def _build_deontic(rule):
    """Ehita deontic-objekt: tekstiväljad {"text":..., "annotation":[...]}
    kujul (vt _match_span_annotation), kategoorilised/tuletatud väljad
    lihtväärtustena, + root (lause peaverb, vt _find_root_annotation).
    condition saab lisaks "elliptical" lipu (vt _is_elliptical_condition)."""
    sent_groups = json.loads(rule.get("annotation") or "[]")
    deontic = {"root": _find_root_annotation(sent_groups)}
    for k in _DEONTIC_TEXT_KEYS:
        val = rule.get(k)
        ann = _match_span_annotation(sent_groups, val)
        entry = {"text": val, "annotation": ann}
        if k == "condition":
            entry["elliptical"] = _is_elliptical_condition(ann)
        deontic[k] = entry
    if rule.get("rule_type") == "constitutive":
        for k in _CONSTITUTIVE_TEXT_KEYS:
            val = rule.get(k)
            deontic[k] = {
                "text": val,
                "annotation": _match_span_annotation(sent_groups, val),
            }
        deontic["constitutive_relation"] = rule.get("constitutive_relation")
        deontic["constitutive_direction"] = rule.get("constitutive_direction")
    deontic["rule_type"] = rule.get("rule_type") or "normative"
    if rule.get("action_source"):
        action_source = rule.get("action_source")
        deontic["action_source"] = {
            "text": action_source,
            "annotation": _match_span_annotation(sent_groups, action_source),
        }
    for key in (
        "exceptions",
        "priority_references",
        "has_exceptions",
        "defeasible",
        "exception_semantics_version",
        "rule_text_source",
        "deduplication_version",
        "duplicate_group_id",
        "duplicate_count",
        "source_methods",
        "provenance",
        "possible_overlap_group_id",
        "possible_overlap_group_size",
        "enumerations",
    ):
        if key in rule:
            deontic[key] = rule.get(key)
    for k in _DEONTIC_PLAIN_KEYS:
        if k == "else_condition_negated":
            deontic[k] = bool(rule.get("else_action"))
        elif k == "else_inherits_normativity" and rule.get("else_action"):
            # M1 määrab selle välja eksplitsiitselt. M2/M4/M5a ei anna
            # reeglitaseme deontilist modaalsust, seega ei ole pärimine lubatud.
            deontic[k] = bool(rule.get(k, False))
        else:
            deontic[k] = rule.get(k)
    deontic = enrich_deontic(
        deontic,
        sent_groups,
        rule.get("source_sentence") or "",
        scope_key=(f"row:{rule.get('row_id')}"
                   if rule.get("row_id") is not None else None),
    )
    deontic, _ = apply_exception_priority_to_deontic(
        deontic,
        rule.get("source_sentence") or "",
        sent_groups,
        rule.get("rule_text") or "",
    )
    deontic["quality_risk"] = assess_rule_risk(
        rule.get("source_sentence") or "",
        rule.get("rule_text") or "",
        deontic,
        sent_groups,
        method=rule.get("method") or "",
    )
    # Some audit exporters omit quality_risk; retain bearer evidence in the
    # structured JSON as well as in risk.metrics, without a schema migration.
    deontic["bearer_expression"] = (
        deontic["quality_risk"].get("metrics") or {}
    ).get("bearer_expression") or {}
    deontic["deontic_crosschecks"] = evaluate_deontic_crosschecks(
        rule.get("source_sentence") or "",
        deontic,
        semantic_evidence=deontic["quality_risk"],
        use_constituency=True,
        method=rule.get("method") or "",
    )
    return deontic


def _write_sqlite(all_extracted, db_path=SQLITE_PATH, prebuilt_deontics=None):
    """Kirjuta kõik ekstraheeritud reeglid rules.sqlite tabelisse 'rules'
    (skeem: id PK, row_id, rule_index, source_sentence, annotation, deontic,
    method, rule_text). Kustutab olemasolevad read enne (täisjooksu
    väljund, mitte kumulatiivne lisandus)."""
    if not all_extracted:
        return 0
    con = sqlite3.connect(db_path)
    try:
        con.execute("PRAGMA foreign_keys = ON")
        initialize_semantic_schema(con)
        initialize_exception_priority_schema(con)
        cur = con.cursor()
        cur.execute(
            """CREATE TABLE IF NOT EXISTS rules (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                row_id INTEGER NOT NULL,
                rule_index INTEGER,
                source_sentence TEXT,
                annotation TEXT,
                deontic TEXT,
                method TEXT,
                rule_text TEXT
            )"""
        )
        initialize_quality_risk_schema(con)
        initialize_crosscheck_schema(con)
        cur.execute("DELETE FROM rules")
        rows = []
        for index, rule in enumerate(all_extracted):
            deontic = (prebuilt_deontics[index] if prebuilt_deontics is not None
                       else _build_deontic(rule))
            rows.append((
                rule.get("row_id"),
                rule.get("rule_index"),
                rule.get("source_sentence"),
                rule.get("annotation"),
                json.dumps(deontic, ensure_ascii=False),
                rule.get("method"),
                rule.get("rule_text"),
            ))
        cur.executemany(
            "INSERT INTO rules (row_id, rule_index, source_sentence, annotation, "
            "deontic, method, rule_text) VALUES (?, ?, ?, ?, ?, ?, ?)",
            rows,
        )
        rebuild_semantic_index(con, initialize=False)
        rebuild_exception_priority_index(con, initialize=False)
        rebuild_quality_risk_index(con, initialize=False)
        rebuild_crosscheck_index(con, initialize=False)
        con.commit()
        return len(rows)
    finally:
        con.close()


_EXCEL_CELL_CHAR_LIMIT = 32767


def _rules_excel_frame(all_extracted):
    """Valmista reeglid Exceliks ilma ühegi pika tekstivälja andmekadudeta.

    Exceli lahter mahutab kuni 32 767 märki. JSONL ja SQLite säilitavad algse
    väärtuse; Excelis jagatakse iga liiga pikk tekst nähtavateks ``*_part_N``
    veergudeks ja ``*_parts`` näitab taastamiseks vajalike osade arvu.
    ``annotation_parts`` lisatakse tagasiühilduvuseks alati.
    """
    frame = pd.DataFrame(all_extracted)
    if "risk_flags" in frame.columns:
        frame["risk_flags"] = frame["risk_flags"].map(
            lambda value: "; ".join(map(str, value))
            if isinstance(value, list) else value
        )
    for column in (
        "source_signature", "rule_signature", "semantic_comparison",
        "deontic_crosschecks", "original_risk_flags", "resolved_risk_flags",
        "resolved_flag_details", "source_methods", "provenance",
    ):
        if column in frame.columns:
            frame[column] = frame[column].map(
                lambda value: json.dumps(value, ensure_ascii=False)
                if isinstance(value, (dict, list)) else value
            )
    if frame.empty:
        return frame

    original_columns = list(frame.columns)
    insertions = {}
    for column in original_columns:
        values = frame[column].map(
            lambda value: (
                json.dumps(value, ensure_ascii=False)
                if isinstance(value, (dict, list, tuple)) else value
            )
        )
        text_values = values.map(
            lambda value: (
                "" if value is None
                or (isinstance(value, float) and pd.isna(value))
                else str(value)
            )
        )
        force = column == "annotation"
        if not force and not text_values.map(len).gt(
                _EXCEL_CELL_CHAR_LIMIT).any():
            frame[column] = values
            continue
        part_counts = text_values.map(
            lambda value: max(
                1,
                (len(value) + _EXCEL_CELL_CHAR_LIMIT - 1)
                // _EXCEL_CELL_CHAR_LIMIT,
            )
        )
        frame[column] = text_values.str.slice(0, _EXCEL_CELL_CHAR_LIMIT)
        generated = [f"{column}_parts"]
        frame[generated[0]] = part_counts
        for part_number in range(2, int(part_counts.max()) + 1):
            part_column = f"{column}_part_{part_number}"
            start = (part_number - 1) * _EXCEL_CELL_CHAR_LIMIT
            end = part_number * _EXCEL_CELL_CHAR_LIMIT
            frame[part_column] = text_values.str.slice(start, end)
            generated.append(part_column)
        insertions[column] = generated

    ordered = []
    for column in original_columns:
        ordered.append(column)
        ordered.extend(insertions.get(column, []))
    return frame[ordered]


# ============================================================
# MAIN
# ============================================================

def main():
    # Väldi cp1252-konsooli krahhi summaarse tulpdiagrammi Unicode-märkidel (█).
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    print(f"[deontic] Loading {INPUT_XLSX}...")
    df = pd.read_excel(INPUT_XLSX, engine="openpyxl")
    total_input_rows = len(df)
    row_start = min(ROW_START, total_input_rows)
    row_end = total_input_rows if ROW_END is None else min(max(row_start, ROW_END), total_input_rows)
    if row_start or row_end != total_input_rows:
        df = df.iloc[row_start:row_end]
        print(f"[deontic] {len(df)} rows loaded (global rows {row_start}:{row_end}/{total_input_rows})")
    else:
        print(f"[deontic] {len(df)} rows loaded")

    all_extracted = []
    row_stats = []
    t_start = time.time()

    for idx, row in df.iterrows():
        if idx % 100 == 0:
            elapsed = time.time() - t_start
            rate = idx / elapsed if elapsed > 0 else 0
            print(f"[deontic] Row {idx}/{len(df)} ({rate:.1f} rows/s)...",
                  flush=True)

        original = row.get("original", "")
        rules, genre = process_row(original)

        # Count LLM rules for comparison
        llm_count = count_llm_rules(row.get(COMPARE_COLUMN, ""))

        for i, rule in enumerate(rules):
            rule["row_id"] = idx
            rule["rule_index"] = i
            all_extracted.append(rule)

        row_stats.append({
            "row_id": idx,
            "deontic_rules": len(rules),
            "llm_rules": llm_count,
            "diff": len(rules) - llm_count,
            "original_length": len(str(original)),
            "genre": genre,
        })

    elapsed = time.time() - t_start
    print(f"[deontic] Processing done in {elapsed:.1f}s")

    # ---- Statistics ----
    total_deontic = sum(r["deontic_rules"] for r in row_stats)
    total_llm = sum(r["llm_rules"] for r in row_stats)
    rows_deontic_more = sum(1 for r in row_stats if r["diff"] > 0)
    rows_llm_more = sum(1 for r in row_stats if r["diff"] < 0)
    rows_equal = sum(1 for r in row_stats if r["diff"] == 0)

    # Modal type distribution
    modal_dist = defaultdict(int)
    method_dist = defaultdict(int)
    for rule in all_extracted:
        modal_dist[rule.get("modal_type", "unknown")] += 1
        method_dist[rule.get("method", "unknown")] += 1
    genre_dist = defaultdict(int)
    for r in row_stats:
        genre_dist[r["genre"]] += 1

    summary = {
        "total_rows": len(df),
        "total_deontic_rules": total_deontic,
        "total_llm_rules": total_llm,
        "deontic_avg_per_row": round(total_deontic / max(len(df), 1), 2),
        "llm_avg_per_row": round(total_llm / max(len(df), 1), 2),
        "rows_deontic_found_more": rows_deontic_more,
        "rows_llm_found_more": rows_llm_more,
        "rows_equal_count": rows_equal,
        "modal_type_distribution": dict(modal_dist),
        "extraction_method_distribution": dict(method_dist),
        "genre_distribution": dict(genre_dist),
        "elapsed_seconds": round(elapsed, 1),
    }

    # Enrich once and expose the review gate in every output format.  The same
    # deontic objects are reused by SQLite writing below.
    prebuilt_deontics = []
    risk_dist = defaultdict(int)
    comparison_dist = defaultdict(int)
    crosscheck_dist = defaultdict(int)
    for rule in all_extracted:
        deontic = _build_deontic(rule)
        prebuilt_deontics.append(deontic)
        risk = deontic.get("quality_risk") or {}
        rule["risk_version"] = risk.get("risk_version")
        rule["risk_level"] = risk.get("risk_level")
        rule["risk_score"] = risk.get("risk_score")
        rule["manual_review_required"] = risk.get("manual_review_required")
        rule["risk_flags"] = risk.get("flags") or []
        rule["original_risk_flags"] = risk.get("original_flags") or []
        rule["resolved_risk_flags"] = risk.get("resolved_flags") or []
        rule["resolved_flag_details"] = risk.get("resolved_flag_details") or []
        rule["risk_summary"] = risk.get("summary") or ""
        rule["bearer_expression"] = (risk.get("metrics") or {}).get(
            "bearer_expression") or {}
        rule["predicate_coverage"] = (risk.get("metrics") or {}).get(
            "predicate_coverage")
        comparison = risk.get("comparison") or {}
        rule["semantic_signature_version"] = risk.get("signature_version")
        rule["semantic_comparison_status"] = comparison.get("status")
        rule["semantic_comparison_failures"] = comparison.get("failures") or []
        rule["source_signature"] = risk.get("source_signature") or {}
        rule["rule_signature"] = risk.get("rule_signature") or {}
        rule["semantic_comparison"] = comparison
        crosschecks = deontic.get("deontic_crosschecks") or {}
        rule["deontic_crosscheck_version"] = crosschecks.get("version")
        rule["deontic_crosscheck_status"] = crosschecks.get("status")
        rule["lexdemod_crosscheck_status"] = (
            crosschecks.get("lexdemod") or {}).get("status")
        rule["dragoni_crosscheck_status"] = (
            crosschecks.get("dragoni") or {}).get("status")
        rule["deontic_crosschecks"] = crosschecks
        risk_dist[str(risk.get("risk_level") or "unknown")] += 1
        comparison_dist[str(comparison.get("status") or "review")] += 1
        crosscheck_dist[str(crosschecks.get("status") or "review")] += 1
    summary["quality_risk_version"] = (
        prebuilt_deontics[0].get("quality_risk", {}).get("risk_version")
        if prebuilt_deontics else None
    )
    summary["quality_risk_distribution"] = dict(risk_dist)
    summary["manual_review_required"] = risk_dist.get("high", 0)
    summary["semantic_comparison_distribution"] = dict(comparison_dist)
    summary["deontic_crosscheck_distribution"] = dict(crosscheck_dist)

    # ---- Save outputs ----
    # 1. Summary JSON
    summary_path = Path(OUTPUT_DIR) / "deontic_summary.json"
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)
    print(f"[deontic] Saved {summary_path}")

    # 2. All rules JSONL
    jsonl_path = Path(OUTPUT_DIR) / "deontic_rules.jsonl"
    with open(jsonl_path, "w", encoding="utf-8") as f:
        for rule in all_extracted:
            f.write(json.dumps(rule, ensure_ascii=False) + "\n")
    print(f"[deontic] Saved {jsonl_path} ({len(all_extracted)} rules)")

    # 3. Rules Excel
    if all_extracted:
        rules_df = _rules_excel_frame(all_extracted)
        xlsx_path = Path(OUTPUT_DIR) / "output_rules.xlsx"
        rules_df.to_excel(xlsx_path, index=False, engine="openpyxl")
        print(f"[deontic] Saved {xlsx_path}")

    # 4. Row comparison
    stats_df = pd.DataFrame(row_stats)
    stats_path = Path(OUTPUT_DIR) / "row_comparison.xlsx"
    stats_df.to_excel(stats_path, index=False, engine="openpyxl")
    print(f"[deontic] Saved {stats_path}")

    # 5. SQLite (rules.sqlite, tabel 'rules')
    n_sqlite = _write_sqlite(
        all_extracted, prebuilt_deontics=prebuilt_deontics)
    print(f"[deontic] Saved {SQLITE_PATH} ({n_sqlite} rows)")

    # ---- Print summary ----
    print(f"\n{'='*60}")
    print(f"[deontic] EXTRACTION SUMMARY")
    print(f"{'='*60}")
    print(f"  Rows processed:        {len(df)}")
    print(f"  Deontic rules found:   {total_deontic}")
    print(f"  LLM rules (existing):  {total_llm}")
    print(f"  Deontic avg/row:       {summary['deontic_avg_per_row']}")
    print(f"  LLM avg/row:           {summary['llm_avg_per_row']}")
    print(f"")
    print(f"  Rows where deontic > LLM:  {rows_deontic_more}")
    print(f"  Rows where LLM > deontic:  {rows_llm_more}")
    print(f"  Rows equal count:          {rows_equal}")
    print(f"")
    print(f"  Modal type distribution:")
    for mtype, count in sorted(modal_dist.items(), key=lambda x: -x[1]):
        pct = count / max(total_deontic, 1) * 100
        bar = "█" * int(pct / 2)
        print(f"    {mtype:25s}: {count:>6} ({pct:5.1f}%) {bar}")
    print(f"")
    print(f"  Extraction method:")
    for method, count in sorted(method_dist.items(), key=lambda x: -x[1]):
        pct = count / max(total_deontic, 1) * 100
        print(f"    {method:25s}: {count:>6} ({pct:5.1f}%)")
    print(f"")
    print(f"  Time: {elapsed:.1f}s")


if __name__ == "__main__":
    main()
