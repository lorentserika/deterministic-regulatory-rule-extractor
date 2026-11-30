# -*- coding: utf-8 -*-
"""iter9 round 2:
B2) norm_bearer_semantics: esmane tahendus ON kanooniline isiku-sünset
    (person.n.01 in AGENTIVE_SYNSETS) -> tegevusvoimeline.
C2) _fast_repair_and_coref: lisa kriipsu-piirid (need olid ainult
    _repair_runons-is, kiirtee kasutas oma cut-listi).
"""
import ast
import io
import re
import sys

ROOT = r"C:\Users\User\OneDrive\Documents\teadustoo_2024_2025\text_transformation"


def load(path):
    with io.open(path, encoding="utf-8", newline="") as f:
        return f.read()


def save(path, text):
    with io.open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def replace_once(text, old, new, tag):
    pattern = r"\r?\n".join(re.escape(line) for line in old.split("\n"))
    hits = list(re.finditer(pattern, text))
    if len(hits) != 1:
        raise SystemExit(f"{tag}: leidsin {len(hits)} vasteid (ootasin 1)")
    return text[:hits[0].start()] + new + text[hits[0].end():]


# --- B2 ---
p2 = ROOT + r"\norm_bearer_semantics.py"
src2 = load(p2)
old_b = (
    "    # iter9: ka POSITIIVSE klassi (noun.person) esmane tahendus on\n"
    "    # tegevusvoimeline -- muidu jaavad 'person'/'persons' (segu-tahendused\n"
    "    # -> CONTEXT_DEPENDENT) valesti mitte-agentiivseks.\n"
    "    if synsets[0].lexname() in (ACTION_CAPABLE_CONTEXT_CLASSES\n"
    "                                | WORDNET_POTENTIAL_CLASSES):\n"
    "        return True"
)
new_b = (
    "    # iter9: ka POSITIIVSE klassi (noun.person) esmane tahendus voi\n"
    "    # kanooniline isiku-sunset (person.n.01) on tegevusvoimeline -- muidu\n"
    "    # jaavad 'person'/'persons' (segu-tahendused -> CONTEXT_DEPENDENT)\n"
    "    # valesti mitte-agentiivseks.\n"
    "    if (synsets[0].lexname() in (ACTION_CAPABLE_CONTEXT_CLASSES\n"
    "                                 | WORDNET_POTENTIAL_CLASSES)\n"
    "            or synsets[0].name() in AGENTIVE_SYNSETS\n"
    "            or synset_is_agentive(synsets[0])):\n"
    "        return True"
)
src2 = replace_once(src2, old_b, new_b, "fixB2")
ast.parse(src2)
save(p2, src2)
print("norm_bearer_semantics.py: fixB2 OK")

# --- C2 ---
p = ROOT + r"\rule_extractor.py"
src = load(p)
old_c1 = (
    "    all_cuts = sorted(set(_segment_boundaries(doc0)) | set(_coordinate_clause_boundaries(doc0)))"
)
new_c1 = (
    "    all_cuts = sorted(set(_segment_boundaries(doc0))\n"
    "                      | set(_coordinate_clause_boundaries(doc0))\n"
    "                      | set(_dash_clause_boundaries(doc0)))"
)
src = replace_once(src, old_c1, new_c1, "fixC2-cuts")

old_c2 = (
    "        for c in local_cuts:\n"
    "            seg = sent_text[prev:c].rstrip()\n"
    "            seg = _TRAIL_CONNECTIVE_RE.sub(\"\", seg).rstrip()\n"
    "            if seg:\n"
    "                parts.append(seg)\n"
    "            prev = c\n"
    "        tail = sent_text[prev:].strip()\n"
    "        if tail:\n"
    "            parts.append(tail)"
)
new_c2 = (
    "        for c in local_cuts:\n"
    "            seg = sent_text[prev:c].rstrip()\n"
    "            seg = _TRAIL_CONNECTIVE_RE.sub(\"\", seg).rstrip()\n"
    "            seg = _LEAD_DASH_RE.sub(\"\", seg)  # kriipsu-piir\n"
    "            if seg:\n"
    "                parts.append(seg)\n"
    "            prev = c\n"
    "        tail = _LEAD_DASH_RE.sub(\"\", sent_text[prev:].strip())\n"
    "        if tail:\n"
    "            parts.append(tail)"
)
src = replace_once(src, old_c2, new_c2, "fixC2-strip")
ast.parse(src)
save(p, src)
print("rule_extractor.py: fixC2 OK")
