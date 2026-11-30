"""Independent, predicate-scoped evidence from the actual rendered text.

Source semantic annotations and modal_type are deliberately not output evidence.
Only the already installed spaCy model is used; a missing model or ambiguous
predicate alignment yields review rather than an assumed preservation.
"""
from functools import lru_cache

NEGATION_SCOPE_VERSION = "1.0"
PARSER_MODEL = "en_core_web_sm"


@lru_cache(maxsize=1)
def _parser():
    import spacy
    return spacy.load(PARSER_MODEL, disable=["ner"])


@lru_cache(maxsize=4096)
def _rendered_groups(text):
    doc = _parser()(text)
    return tuple({"tokens": [
        {"text": t.text, "lemma": t.lemma_, "pos": t.pos_,
         "dep": t.dep_, "head": t.head.i - sent.start}
        for t in sent]} for sent in doc.sents)


def _lemma(token):
    return str(token.get("lemma") or token.get("text") or "").casefold()


def _state(tokens, index):
    """Negation on this predicate or its grammatical carrier, never a child clause."""
    visited = set()
    current = index
    while current not in visited and 0 <= current < len(tokens):
        visited.add(current)
        token = tokens[current]
        children = [t for i, t in enumerate(tokens)
                    if t.get("head") == current and i != current]
        negative = any(t.get("dep") == "neg" or _lemma(t) == "never"
                       for t in children)
        if negative:
            # NOT O(p) differs from O(NOT p).  The syntactic head of
            # negation, rather than an assigned category, identifies scope.
            exempt = _lemma(token) in {"have", "need", "require"} or any(
                _lemma(t) == "need" and t.get("dep") == "aux" for t in children)
            return "exemption" if exempt else "negative"
        head = token.get("head")
        if not isinstance(head, int) or head == current or not 0 <= head < len(tokens):
            break
        dep = token.get("dep")
        if dep in {"xcomp", "ccomp"} and _lemma(tokens[head]) in {"have", "need", "require", "be"}:
            current = head
        elif dep == "conj" and not any(
                t.get("dep") in {"nsubj", "nsubjpass", "aux", "auxpass"}
                for t in children):
            current = head
        else:
            break
    return "positive"


def _subordinate(tokens, index):
    seen = set()
    while index not in seen and 0 <= index < len(tokens):
        seen.add(index)
        token = tokens[index]
        if token.get("dep") in {"relcl", "advcl"}:
            return True
        head = token.get("head")
        if not isinstance(head, int) or head == index:
            break
        index = head
    return False


def compare_action_negation(groups, frames, rendered_action, rule_type="normative"):
    evidence = {"version": NEGATION_SCOPE_VERSION, "parser": PARSER_MODEL,
                "source": [], "rule": [], "status": "not_applicable"}
    if rule_type == "constitutive":
        return evidence
    selected = []
    for frame in frames:
        sent, index = frame.get("sentence_index"), frame.get("token_index")
        if not isinstance(sent, int) or not isinstance(index, int) or not 0 <= sent < len(groups):
            continue
        tokens = groups[sent]["tokens"]
        if not 0 <= index < len(tokens):
            continue
        selected.append({"lemma": _lemma(tokens[index]), "position": [sent, index],
                         "scope": _state(tokens, index),
                         "subordinate": _subordinate(tokens, index)})
    evidence["source"] = selected
    # No negative cue anywhere: existing positive action/role checks suffice.
    import re
    negative_surface = bool(re.search(r"\b(?:not|never|cannot)\b|n['’]t\b", rendered_action, re.I))
    if not any(row["scope"] != "positive" for row in selected) and not negative_surface:
        return evidence
    try:
        parsed = _rendered_groups(rendered_action)
    except Exception as exc:
        evidence.update(status="unresolved", reason="rendered parser unavailable: " + type(exc).__name__)
        return evidence
    if not selected:
        evidence.update(status="unresolved", reason="no source action predicate aligned")
        return evidence
    states = []
    for source in selected:
        matches = [(s, i, group["tokens"]) for s, group in enumerate(parsed)
                   for i, token in enumerate(group["tokens"])
                   if _lemma(token) == source["lemma"] and token.get("pos") in {"VERB", "AUX", "ADJ"}
                   and _subordinate(group["tokens"], i) == source["subordinate"]]
        repeated_source = sum(row["lemma"] == source["lemma"] and
                              row["subordinate"] == source["subordinate"] for row in selected) > 1
        if len(matches) != 1 or repeated_source:
            states.append("unresolved")
            evidence["rule"].append({"lemma": source["lemma"], "matches": len(matches), "scope": "unresolved"})
            continue
        sent, index, tokens = matches[0]
        scope = _state(tokens, index)
        evidence["rule"].append({"lemma": source["lemma"], "position": [sent, index], "scope": scope})
        states.append("preserved" if source["scope"] == scope else "changed")
    evidence["status"] = "changed" if "changed" in states else "unresolved" if "unresolved" in states else "preserved"
    evidence["reason"] = "source action predicates compared with independently parsed rendered predicates"
    return evidence
