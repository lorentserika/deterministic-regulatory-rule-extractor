# -*- coding: utf-8 -*-
"""fixO3 (M1): zero-/that-relatiivne OBJEKTIGAP-deontiline norm.
'...guide actions states, tribes and EPA must take to improve air quality'
-- relcl-l on OMA subjekt (states...), antetsendent (actions) on tegevuse
objekt -> norm 'states, tribes and EPA must take actions to improve...'.
Subjekti-ga relcl ('methods that must be considered') jaab vahele
(modifikaator/definitsioon, seda kasitleb olemasolev loogika)."""
import ast
import io
import re

PATH = "rule_extractor.py"

with io.open(PATH, "r", encoding="utf-8", newline="") as fh:
    data = fh.read()


def tolerant(old_lf):
    return r"\r?\n".join(re.escape(line) for line in old_lf.split("\n"))


def sub_once(old_lf, new_lf, count=1):
    global data
    pat = tolerant(old_lf)
    data, n = re.subn(pat, new_lf.replace("\\", "\\\\"), data, count=count)
    assert n == count, "vasteid %d, oodati %d: %r" % (n, count, old_lf[:60])


# --- 1) helper enne extract_deontic_from_sentence --------------------------
old = (
    'def extract_deontic_from_sentence(sent_text, doc_sent, prev_sent=None):\n'
)
new = (
    '_RELCL_NORM_MODALS = frozenset({\n'
    '    "must", "shall", "should", "is required to", "are required to",\n'
    '    "has to", "have to", "needs to", "need to"})\n'
    '\n'
    '\n'
    'def _object_gap_relcl_rule(doc_sent, modal_token, modal_text,\n'
    '                           modal_type, sent_text):\n'
    '    """Zero-/that-relatiivne objektiga-deontiline norm (iter9 fixO3).\n'
    '\n'
    '    Muster: relcl-predikaadil on OMA nsubj (mitte relativisaator) ja\n'
    '    antetsendent-nimisona on tegevuse OBJEKT:\n'
    '      "... guide actions states, tribes and EPA must take ..."\n'
    '      -> agent "states, tribes and EPA", action "take actions ...".\n'
    '    Ainult kohustus-perekonna modaalid (episteemiline may/can v2lja).\n'
    '    Passiivne relcl ("data that must be submitted") ja subjekti-ga\n'
    '    relcl ("methods that must be considered") j22vad vahele -- need\n'
    '    on modifikaatorid, mida kasitlevad olemasolevad v2ravad.\n'
    '    Valvur: RULE_EXTRACTOR_RELCL_NORM=0."""\n'
    '    if (os.environ.get("RULE_EXTRACTOR_RELCL_NORM", "1") != "1"\n'
    '            or modal_token is None\n'
    '            or modal_text.lower() not in _RELCL_NORM_MODALS):\n'
    '        return None\n'
    '    head = _modal_head_verb(doc_sent, modal_token.idx)\n'
    '    if head is None or head.dep_ != "relcl" or head.pos_ != "VERB":\n'
    '        return None\n'
    '    if head.head is head or head.head.pos_ not in ("NOUN", "PROPN"):\n'
    '        return None\n'
    '    if any(c.dep_ == "auxpass" for c in head.children):\n'
    '        return None\n'
    '    subj = next((c for c in head.children if c.dep_ == "nsubj"), None)\n'
    '    if (subj is None or subj.pos_ not in ("NOUN", "PROPN", "PRON")\n'
    '            or subj.lower_ in {"that", "which", "who", "whom", "what"}):\n'
    '        return None\n'
    '    ante = head.head\n'
    '    drop = {t.i for t in head.subtree}\n'
    '    ante_toks = [t for t in ante.subtree if t.i not in drop]\n'
    '    if not ante_toks:\n'
    '        return None\n'
    '    ante_text = _span_text(sorted(ante_toks, key=lambda x: x.i))\n'
    '    subj_drop = {t.i for t in subj.subtree}\n'
    '    rest = [t for t in sorted(head.subtree, key=lambda x: x.i)\n'
    '            if t.i > head.i and t.i not in subj_drop\n'
    '            and t.dep_ not in ("aux", "auxpass", "punct")]\n'
    '    rest_text = _span_text(rest) if rest else ""\n'
    '    action = head.text\n'
    '    if ante_text:\n'
    '        action = "%s %s" % (action, ante_text)\n'
    '    if rest_text:\n'
    '        action = "%s %s" % (action, rest_text)\n'
    '    agent = _sanitize_agent(_np_of_subject(subj, doc_sent))\n'
    '    if not agent or len(action) < 8:\n'
    '        return None\n'
    '    if is_noise(sent_text, modal_text, action, agent):\n'
    '        return None\n'
    '    return build_rule(agent, action,\n'
    '                      extract_condition(sent_text, doc_sent),\n'
    '                      modal_type, modal_text, sent_text,\n'
    '                      doc_sent=doc_sent)\n'
    '\n'
    '\n'
    'def extract_deontic_from_sentence(sent_text, doc_sent, prev_sent=None):\n'
)
sub_once(old, new)

# --- 2) M1 embedded-vaarava juurde relcl-normi katse -----------------------
old = (
    '        if modal_token is not None and _modal_is_embedded(\n'
    '                doc_sent, abs_modal_start):\n'
    '            continue\n'
    '\n'
    '        # Pööratud tingimus (\'should X occur\' = \'if X occurs\') pole norm -> vahele.\n'
)
new = (
    '        if modal_token is not None and _modal_is_embedded(\n'
    '                doc_sent, abs_modal_start):\n'
    '            # iter9 fixO3: relcl objekti-ga deontiline norm -- relcl-l\n'
    '            # on oma subjekt, antetsendent on tegevuse objekt.\n'
    '            relcl_rule = _object_gap_relcl_rule(\n'
    '                doc_sent, modal_token, modal_text, modal_type, sent_text)\n'
    '            if relcl_rule is not None:\n'
    '                rules.append(relcl_rule)\n'
    '            continue\n'
    '\n'
    '        # Pööratud tingimus (\'should X occur\' = \'if X occurs\') pole norm -> vahele.\n'
)
sub_once(old, new)

ast.parse(data)
with io.open(PATH, "w", encoding="utf-8", newline="") as fh:
    fh.write(data)
print("fixO3 rakendatud, ast.parse OK")
