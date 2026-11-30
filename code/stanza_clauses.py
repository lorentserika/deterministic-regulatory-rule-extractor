#!/usr/bin/env python3
"""
Constituency-põhine klausli-eraldus Stanza-ga (eksperimentaalne).

Idee (kasutaja, 25.06.2026): spaCy dependency-puust jääb keerukate regulatiivsete
lausete puhul väheks. Constituency-parser annab fraasi-struktuuri otse:
  S      - terviklik (deklaratiivne) osalause
  SBAR   - alistatud osalause (sageli TINGIMUS: 'If ...')
  SINV   - inverteeritud klausel
  SQ     - küsiklausel
  SBARQ  - alistatud küsiklausel
  VP/NP  - verbi-/nimisõnafraas

Näide:
  "If an operator detects a leak, the operator must report it."
  -> SBAR: "If an operator detects a leak"  (tingimus)
  -> S:    "the operator must report it"     (tagajärg)

See moodul on UURIMIS-/võrdlustööriist constituency-signaali hindamiseks
(vrd meie dependency-põhine deontic_extractor). NB: Stanza constituency on
NEURAALNE mudel (nagu en_core_web_trf); EI lahenda run-on'i (puuduv lause-piir).

Paigaldus:  pip install stanza
            python -c "import stanza; stanza.download('en')"
"""

import re
from functools import lru_cache
from typing import Iterator


# Klausli-tasandi constituency-sildid (Penn Treebank)
CLAUSE_LABELS = {
    "S",       # declarative clause
    "SBAR",    # subordinate clause (sageli tingimus)
    "SINV",    # inverted clause
    "SQ",      # question clause
    "SBARQ",   # subordinate question
}

# Tingimuslikud alistavad sidesõnad (SBAR algus). NB: before/after/until/once on
# kaasatud, sest SBAR-värav eristab KLAUSLIT ('before the inspection is complete')
# PP-st ('before the deadline' = PP, mitte SBAR -> ei lipustata). Just see on
# constituency võit dependency+regex CONDITION_STARTERS ees (mis eksis PP-l).
_COND_SUBORD = re.compile(
    r"^(if\s+and\s+only\s+if|only\s+if|except\s+when|"
    r"provided\s+that|in\s+the\s+event\s+that|as\s+long\s+as|"
    r"so\s+long\s+as|in\s+case|if|when|whenever|once|unless|where|"
    r"until|after|before)\b",
    re.IGNORECASE,
)
# 'unless'/'except' = negatiivne tingimus ('if NOT')
_NEGATED_MARKERS = {"unless", "except", "except when"}


def walk_tree(node) -> Iterator:
    """Käi rekursiivselt läbi Stanza constituency-puu."""
    yield node
    for child in node.children:
        yield from walk_tree(child)


def get_leaves(node) -> list:
    """Tagasta node-i all olevad sõnad (lehed)."""
    if not node.children:
        return [node.label]
    result = []
    for child in node.children:
        result.extend(get_leaves(child))
    return result


def detokenize(tokens: list) -> str:
    """Loe constituency-lehtedest loetav tekst (korrasta tühikud kirjavahemärkide ees)."""
    text = " ".join(tokens)
    text = re.sub(r"\s+([,.;:?!])", r"\1", text)
    text = re.sub(r"\(\s+", "(", text)
    text = re.sub(r"\s+\)", ")", text)
    return text.strip()


def extract_clauses(text: str, nlp) -> list:
    """Eralda kõik klausli-tasandi constituency-sõlmed (S/SBAR/...) tekstist."""
    doc = nlp(text)
    results = []
    for sentence_id, sentence in enumerate(doc.sentences):
        tree = sentence.constituency
        for node in walk_tree(tree):
            if node.label not in CLAUSE_LABELS:
                continue
            clause_text = detokenize(get_leaves(node))
            results.append({
                "sentence_id": sentence_id,
                "label": node.label,
                "text": clause_text,
                "is_conditional": bool(_COND_SUBORD.match(clause_text)),
            })
    return results


@lru_cache(maxsize=20000)
def conditional_conditions(sent_text: str) -> tuple[dict, ...]:
    """Return every conditional SBAR with its marker and surface clause.

    The tuple form makes the cached value immutable enough for callers to share
    safely.  Keeping every SBAR is important for verification: extraction may
    intentionally choose one condition, while an independent check must still
    see additional conditional clauses.
    """
    try:
        nlp = get_nlp()
    except Exception:
        return ()
    results = []
    for clause in extract_clauses(sent_text, nlp):
        if clause["label"] != "SBAR":
            continue
        match = _COND_SUBORD.match(clause["text"])
        if not match:
            continue
        keyword = match.group(1).lower()
        text = clause["text"][match.end():].strip(" ,;:")
        if len(text) < 3:
            continue
        results.append({
            "keyword": keyword,
            "text": text,
            "clause_text": clause["text"],
            "negated": keyword in _NEGATED_MARKERS,
        })
    return tuple(results)


@lru_cache(maxsize=20000)
def conditional_condition(sent_text: str):
    """Tagasta esimene TINGIMUSLIK SBAR (marker eemaldatud) või None.

    {'keyword': str, 'text': str, 'negated': bool}. Stanza constituency leiab
    AINULT päris alistatud klauslid (SBAR) — nii ei teki PP/partikkel-valetingimust
    nagu 'called UPON to provide' või 'submit BEFORE the deadline' (need on VP/PP,
    mitte SBAR). Vorming ühildub deontic_extractor.extract_condition väljundiga.
    Tagastab ESIMESE tingimusliku SBAR-i (lineaarses järjekorras).
    """
    conditions = conditional_conditions(sent_text)
    if not conditions:
        return None
    first = conditions[0]
    return {
        "keyword": first["keyword"],
        "text": first["text"],
        "negated": first["negated"],
    }


# ============================================================
# Pipeline-loader (laisk) + demo
# ============================================================
_NLP = None


def get_nlp():
    """Laisk Stanza pipeline constituency-protsessoriga (üks kord laetav)."""
    global _NLP
    if _NLP is None:
        import stanza
        _NLP = stanza.Pipeline(
            lang="en",
            processors="tokenize,pos,constituency",
            verbose=False,
            # Verification must be reproducible and must never trigger a model
            # download during an extractor or audit run.
            download_method=None,
        )
    return _NLP


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    nlp = get_nlp()
    demo = [
        "If an operator detects a leak, the operator must report it.",
        "The operator must submit the report within 30 days unless an extension is granted.",
        "EPA may be called upon to provide support to initial responders.",
    ]
    for sent in demo:
        print("=" * 70)
        print(sent)
        for c in extract_clauses(sent, nlp):
            cond = "  <TINGIMUS>" if c["is_conditional"] else ""
            print(f"  [{c['label']:5}] {c['text']}{cond}")
