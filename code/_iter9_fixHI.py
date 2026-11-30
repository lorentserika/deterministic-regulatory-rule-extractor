# -*- coding: utf-8 -*-
"""iter9 round 6: fixH (soovitus-raam) + fixI (ekstrapositsioon-adressatiiv).

fixH: M3 muster A4 -- 'EPA recommends that S (should) V ...' on
soovitus-norm (suletud Advice-verbide klass). Subjunktiiv ja modaal variant.

fixI: _is_addressive_frame helper -- 'note/remember/keep/aware' kui
subjektita imperatiiv (ROOT) VOI ekstrapositsioonis ('It is important to
note that ...' -- xcomp be-kopula all, subjekt 'it'). Kasutusel nii
_modal_is_embedded kui _modal_is_reported_clause väravas.
"""
import ast
import io
import re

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


p = ROOT + r"\rule_extractor.py"
src = load(p)

# --- 1) helper + Advice-klass parast _ADDRESSIVE_FRAME_LEMMAS ---
old1 = '_ADDRESSIVE_FRAME_LEMMAS = {"remember", "note", "keep", "aware"}'
new1 = (
    '_ADDRESSIVE_FRAME_LEMMAS = {"remember", "note", "keep", "aware"}\n'
    '\n'
    '# Soovitus-raami verbid (FrameNet Advice, suletud grammatiline klass):\n'
    '# nende ccomp-sisu on soovitus-norm, mitte jutustus (iter9 fixH).\n'
    '_RECOMMEND_FRAME_LEMMAS = {\n'
    '    "recommend", "suggest", "advise", "urge", "encourage",\n'
    '}\n'
    '\n'
    '\n'
    'def _is_addressive_frame(head):\n'
    '    """Adressatiivne raam: juhulik subjektita imperatiiv\n'
    '    (\'Note that ...\' / \'Remember that ...\') VOI ekstrapositsioon\n'
    '    (\'It is important to note that ...\' -- xcomp be-kopula all,\n'
    '    subjektiks \'it\'). Sisu on lugejale edastatav norm (iter9 fixI).\n'
    '    """\n'
    '    if head is None or head.pos_ not in ("VERB", "AUX"):\n'
    '        return False\n'
    '    if head.lemma_.lower() not in _ADDRESSIVE_FRAME_LEMMAS:\n'
    '        return False\n'
    '    if any(c.dep_ in ("nsubj", "nsubjpass") for c in head.children):\n'
    '        return False\n'
    '    if head.dep_ == "ROOT":\n'
    '        return True\n'
    '    if (head.dep_ in ("xcomp", "ccomp", "advcl")\n'
    '            and head.head is not head\n'
    '            and head.head.lemma_.lower() == "be"\n'
    '            and any(c.dep_ in ("nsubj", "expl")\n'
    '                    and c.lemma_.lower() == "it"\n'
    '                    for c in head.head.children)):\n'
    '        return True\n'
    '    return False'
)
src = replace_once(src, old1, new1, "helper")

# --- 2) _modal_is_embedded: iter5b inline-kontroll -> helper ---
old2 = (
    "            if (node.dep_ == \"ccomp\"\n"
    "                    and os.environ.get(\n"
    "                        \"RULE_EXTRACTOR_ADDRESSIVE_FRAME\", \"1\") == \"1\"\n"
    "                    and node.head is not node\n"
    "                    and node.head.dep_ == \"ROOT\"\n"
    "                    and node.head.lemma_.lower()\n"
    "                    in _ADDRESSIVE_FRAME_LEMMAS\n"
    "                    and not any(\n"
    "                        c.dep_ in (\"nsubj\", \"nsubjpass\")\n"
    "                        for c in node.head.children)):\n"
    "                return False"
)
new2 = (
    "            if (node.dep_ == \"ccomp\"\n"
    "                    and os.environ.get(\n"
    "                        \"RULE_EXTRACTOR_ADDRESSIVE_FRAME\", \"1\") == \"1\"\n"
    "                    and node.head is not node\n"
    "                    and _is_addressive_frame(node.head)):\n"
    "                return False"
)
src = replace_once(src, old2, new2, "embedded-helper")

# --- 3) _modal_is_reported_clause: fixD inline-kontroll -> helper ---
old3 = (
    "            if (head.dep_ == \"ROOT\"\n"
    "                    and head.lemma_.lower() in _ADDRESSIVE_FRAME_LEMMAS\n"
    "                    and not any(\n"
    "                        c.dep_ in (\"nsubj\", \"nsubjpass\")\n"
    "                        for c in head.children)):\n"
    "                return False\n"
    "            return True"
)
new3 = (
    "            if _is_addressive_frame(head):\n"
    "                return False\n"
    "            return True"
)
src = replace_once(src, old3, new3, "reported-helper")

# --- 4) M3 muster A4 enne 'resolved = []' ---
old4 = (
    "    resolved = []\n"
    "    for rule in rules:\n"
    "        if _m3_action_is_bare_passive_requirement(rule):\n"
    "            continue"
)
new4 = (
    "    # -- Muster A4 (iter9 fixH): soovitus-raam --\n"
    "    # 'EPA recommends that anyone ... contact ...' (subjunktiiv)\n"
    "    # 'CDC recommends that residents should see ...' (modaal)\n"
    "    # ccomp oma subjektiga = soovitus-norm; agent on ccomp subjekt.\n"
    "    for tok in doc_sent:\n"
    "        if (tok.pos_ != \"VERB\"\n"
    "                or tok.lemma_.lower() not in _RECOMMEND_FRAME_LEMMAS):\n"
    "            continue\n"
    "        if _m3_predicate_is_embedded(tok):\n"
    "            continue\n"
    "        if not any(c.dep_ == \"nsubj\" for c in tok.children):\n"
    "            continue\n"
    "        ccomp = next((c for c in tok.children if c.dep_ == \"ccomp\"),\n"
    "                     None)\n"
    "        if ccomp is None:\n"
    "            continue\n"
    "        subj = next((c for c in ccomp.children\n"
    "                     if c.dep_ in (\"nsubj\", \"nsubjpass\")), None)\n"
    "        if subj is None:\n"
    "            continue\n"
    "        agent = (_np_of_subject(subj, doc_sent)\n"
    "                 or _span_text(subj.subtree))\n"
    "        modal_aux = next((c for c in ccomp.children\n"
    "                          if c.dep_ == \"aux\" and c.tag_ == \"MD\"), None)\n"
    "        modal_txt = (modal_aux.text.lower() if modal_aux is not None\n"
    "                     else \"should\")\n"
    "        mtype = \"obligation\"\n"
    "        for pat_, mt_ in DEONTIC_MODALS.items():\n"
    "            if modal_txt == pat_.lower():\n"
    "                mtype = mt_\n"
    "                break\n"
    "        excl = set(t.i for t in subj.subtree)\n"
    "        if modal_aux is not None:\n"
    "            excl.add(modal_aux.i)\n"
    "        atoks = [t for t in ccomp.subtree\n"
    "                 if t.i not in excl and t.i >= ccomp.i\n"
    "                 and t.dep_ not in (\"mark\", \"punct\")]\n"
    "        action = _span_text(atoks).strip(\" ,;:.\") if atoks else \"\"\n"
    "        if not action or len(action) < 5:\n"
    "            continue\n"
    "        if is_noise(sent_text, modal_txt, action, agent):\n"
    "            continue\n"
    "        rule = build_rule(agent, action,\n"
    "                          extract_condition(sent_text, doc_sent),\n"
    "                          mtype, modal_txt, sent_text, doc_sent=doc_sent)\n"
    "        if rule:\n"
    "            rules.append(rule)\n"
    "\n"
    "    resolved = []\n"
    "    for rule in rules:\n"
    "        if _m3_action_is_bare_passive_requirement(rule):\n"
    "            continue"
)
src = replace_once(src, old4, new4, "A4")

ast.parse(src)
save(p, src)
print("rule_extractor.py: fixH + fixI OK")
