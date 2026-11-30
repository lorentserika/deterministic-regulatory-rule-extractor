# -*- coding: utf-8 -*-
"""iter9: kolm ekstraktori parandust (jääkvalimi juurpõhjused).

A) _validate_rule_components: agent⊆action kontroll ainult PREFIKSINA
   (PP-s korduv agent ei ole duplikaat).
B) norm_bearer_semantics.word_is_animate: esimene WordNeti tähendus
   noun.person-klassis -> tegevusvõimeline (person/persons parandus).
C) _repair_runons: kriipsu-klausli piirid ('X – they are Y' -> kaks lauset).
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


# --- Fix A: rule_extractor.py ---
p = ROOT + r"\rule_extractor.py"
src = load(p)

old_a = (
    "    main_action_words = _main_clause_words(action)\n"
    "    if agent_words and len(agent_words) > 1 and agent_words.issubset(\n"
    "            main_action_words):\n"
    "        return False"
)
new_a = (
    "    main_action_words = _main_clause_words(action)\n"
    "    if agent_words and len(agent_words) > 1:\n"
    "        # Agent kordub tegevuse PREFIKSINA -> tegevus on tegelikult kogu\n"
    "        # klausel koos subjektiga (duplikaat). Agendi mainimine tegevuse\n"
    "        # sisemises PP-s ('retain records at the address specified on the\n"
    "        # training provider application') EI ole duplikaat (iter9).\n"
    "        agent_seq = \" \".join(str(agent or \"\").casefold().split())\n"
    "        action_full = str(action or \"\")\n"
    "        m_sub = _SUBORD_CUT_RE.search(action_full)\n"
    "        main_seq = \" \".join(\n"
    "            (action_full[:m_sub.start()] if m_sub else action_full)\n"
    "            .casefold().split())\n"
    "        if main_seq.startswith(agent_seq):\n"
    "            return False"
)
src = replace_once(src, old_a, new_a, "fixA")

# --- Fix C: _repair_runons + _dash_clause_boundaries ---
old_c = (
    "def _repair_runons(text, doc):\n"
    "    \"\"\"Lisa tuvastatud piiridele '. ' (run-on + koordinatsioon lahutamine).\n"
    "    Tagasta parandatud tekst või sama tekst, kui piire ei leitud.\"\"\"\n"
    "    cuts = sorted(set(_segment_boundaries(doc)) | set(_coordinate_clause_boundaries(doc)))\n"
    "    if not cuts:\n"
    "        return text\n"
    "    parts, prev = [], 0\n"
    "    for c in cuts:\n"
    "        seg = text[prev:c].rstrip()\n"
    "        seg = _TRAIL_CONNECTIVE_RE.sub(\"\", seg).rstrip()  # kaota rippuv 'and'/'or'\n"
    "        if seg:\n"
    "            parts.append(seg)\n"
    "        prev = c\n"
    "    tail = text[prev:].strip()\n"
    "    if tail:\n"
    "        parts.append(tail)\n"
    "    return \". \".join(parts)"
)
new_c = (
    "def _dash_clause_boundaries(doc):\n"
    "    \"\"\"Kriips ('-'/'--') kahe finiitklausli vahel toimib kraabitud tekstis\n"
    "    lauselõpuna ('You should not burn X - they are made for Y'). spaCy trf\n"
    "    kinnitab sellise esimese klausli teise alla (ccomp) ja norm kaob.\n"
    "    Tagasta kriipsude char-offsetid, kus: molemal pool on finiitverb,\n"
    "    jargneval klauslil on oma subjekt, kriips on tühikutega ümbritsetud ja\n"
    "    lauses pole teist kriipsu (sulgeva paari valtimiseks).\n"
    "    \"\"\"\n"
    "    cuts = []\n"
    "    dash_texts = {\"\\u2013\", \"\\u2014\", \"--\"}\n"
    "    for sent in doc.sents:\n"
    "        toks = list(sent)\n"
    "        dash_idx = [i for i, t in enumerate(toks)\n"
    "                    if t.text in dash_texts]\n"
    "        if len(dash_idx) != 1:\n"
    "            continue\n"
    "        i = dash_idx[0]\n"
    "        t = toks[i]\n"
    "        # tühikutega ümbritsetud (mitte sidesõna/arvuvahemik)\n"
    "        if t.idx == 0 or not doc.text[t.idx - 1].isspace():\n"
    "            continue\n"
    "        if t.idx + len(t.text) >= len(doc.text) \\\n"
    "                or not doc.text[t.idx + len(t.text)].isspace():\n"
    "            continue\n"
    "        before, after = toks[:i], toks[i + 1:]\n"
    "        if not any(x.pos_ in (\"VERB\", \"AUX\") for x in before):\n"
    "            continue\n"
    "        if not any(x.dep_ in (\"nsubj\", \"nsubjpass\", \"expl\")\n"
    "                   for x in after):\n"
    "            continue\n"
    "        if not any(x.pos_ in (\"VERB\", \"AUX\") for x in after):\n"
    "            continue\n"
    "        cuts.append(t.idx)\n"
    "    return cuts\n"
    "\n"
    "\n"
    "_LEAD_DASH_RE = re.compile(r\"^[\\u2013\\u2014-]+\\s*\")\n"
    "\n"
    "\n"
    "def _repair_runons(text, doc):\n"
    "    \"\"\"Lisa tuvastatud piiridele '. ' (run-on + koordinatsioon lahutamine).\n"
    "    Tagasta parandatud tekst või sama tekst, kui piire ei leitud.\"\"\"\n"
    "    cuts = sorted(set(_segment_boundaries(doc))\n"
    "                  | set(_coordinate_clause_boundaries(doc))\n"
    "                  | set(_dash_clause_boundaries(doc)))\n"
    "    if not cuts:\n"
    "        return text\n"
    "    parts, prev = [], 0\n"
    "    for c in cuts:\n"
    "        seg = text[prev:c].rstrip()\n"
    "        seg = _TRAIL_CONNECTIVE_RE.sub(\"\", seg).rstrip()  # kaota rippuv 'and'/'or'\n"
    "        seg = _LEAD_DASH_RE.sub(\"\", seg)  # kriipsu-piir: viska kriips\n"
    "        if seg:\n"
    "            parts.append(seg)\n"
    "        prev = c\n"
    "    tail = _LEAD_DASH_RE.sub(\"\", text[prev:].strip())\n"
    "    if tail:\n"
    "        parts.append(tail)\n"
    "    return \". \".join(parts)"
)
src = replace_once(src, old_c, new_c, "fixC")

ast.parse(src)
save(p, src)
print("rule_extractor.py: fixA + fixC OK, ast.parse OK")

# --- Fix B: norm_bearer_semantics.py ---
p2 = ROOT + r"\norm_bearer_semantics.py"
src2 = load(p2)
old_b = (
    "    if synsets[0].lexname() in ACTION_CAPABLE_CONTEXT_CLASSES:\n"
    "        return True"
)
new_b = (
    "    # iter9: ka POSITIIVSE klassi (noun.person) esmane tahendus on\n"
    "    # tegevusvoimeline -- muidu jaavad 'person'/'persons' (segu-tahendused\n"
    "    # -> CONTEXT_DEPENDENT) valesti mitte-agentiivseks.\n"
    "    if synsets[0].lexname() in (ACTION_CAPABLE_CONTEXT_CLASSES\n"
    "                                | WORDNET_POTENTIAL_CLASSES):\n"
    "        return True"
)
src2 = replace_once(src2, old_b, new_b, "fixB")
ast.parse(src2)
save(p2, src2)
print("norm_bearer_semantics.py: fixB OK, ast.parse OK")
