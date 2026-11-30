# -*- coding: utf-8 -*-
"""fixO1b: subjekti p2rimine kuni 3 lause tagant (l2hemast kaugemasse).
'Last updated on ...' tyypi jalus-laused ja subjektita fragmendid j2etakse
loomulikult vahele (neil pole nsubj'i), otsing j2tkub kaugemal."""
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


# --- 1) helper: prev_sent (??k span) -> prev_sents (loend, kuni 3 tagasi)
old = (
    'def _inherit_prev_subject(prev_sent, doc_sent, modal_token):\n'
    '    """Subjektita fragment (\'must meet X ...\') -- p2ri eelmise lause\n'
    '    pohiklausli subjekt (iter9 j22k-klass agent_puudub, ~13% j22gist,\n'
    '    valimi j2rgi ~pool t2elisi norme). Valvurid:\n'
    '      - modaali pea-verbil pole enda subjekti;\n'
    '      - enne modaali pole lause sees uhtegi VERB/AUX tokenit (puhas\n'
    '        fragment, mitte klausel, kus subjekt lihtsalt m6ista-eelduslik);\n'
    '      - eelmine lause on korrektne lause, root VERB/AUX + nsubj/pass;\n'
    '      - subjekt labib _sanitize_agent (it/this/that j2etakse v2lja).\n'
    '    Valvur: RULE_EXTRACTOR_SUBJ_INHERIT=0 lylitab v2lja."""\n'
    '    if (prev_sent is None or modal_token is None\n'
    '            or os.environ.get("RULE_EXTRACTOR_SUBJ_INHERIT", "1") != "1"):\n'
    '        return ""\n'
    '    head = _modal_head_verb(doc_sent, modal_token.idx)\n'
    '    if head is None:\n'
    '        return ""\n'
    '    if any(c.dep_ in ("nsubj", "nsubjpass") for c in head.children):\n'
    '        return ""\n'
    '    for tok in doc_sent:\n'
    '        if tok.i >= modal_token.i:\n'
    '            break\n'
    '        if tok.pos_ in ("VERB", "AUX"):\n'
    '            return ""\n'
    '    if not _looks_like_sentence(prev_sent):\n'
    '        return ""\n'
    '    root = prev_sent.root\n'
    '    if root is None or root.pos_ not in ("VERB", "AUX"):\n'
    '        return ""\n'
    '    subj = next((c for c in root.children\n'
    '                 if c.dep_ in ("nsubj", "nsubjpass")), None)\n'
    '    if subj is None:\n'
    '        return ""\n'
    '    return _sanitize_agent(_np_of_subject(subj, prev_sent)) or ""\n'
)
new = (
    'def _inherit_prev_subject(prev_sents, doc_sent, modal_token):\n'
    '    """Subjektita fragment (\'must meet X ...\') -- p2ri l2hima EELNEVA\n'
    '    lause pohiklausli subjekt, otsides kuni 3 lause tagant (l2hemast\n'
    '    kaugemasse). Subjektita fragmendid ja veebi-jaluselaused (\'Last\n'
    '    updated on ...\') kukuvad loomulikult l2bi valvurite (neil pole\n'
    '    nsubj/pass-i) ja otsing j2tkub kaugema lause juures.\n'
    '    (iter9 j22k-klass agent_puudub, ~13% j22gist.)\n'
    '    Valvurid:\n'
    '      - modaali pea-verbil pole enda subjekti;\n'
    '      - enne modaali pole lause sees uhtegi VERB/AUX tokenit (puhas\n'
    '        fragment, mitte klausel, kus subjekt lihtsalt m6ista-eelduslik);\n'
    '      - kandidaat-lause on korrektne lause, root VERB/AUX + nsubj/pass;\n'
    '      - subjekt labib _sanitize_agent (it/this/that j2etakse v2lja).\n'
    '    Valvur: RULE_EXTRACTOR_SUBJ_INHERIT=0 lylitab v2lja.\n'
    '    `prev_sents` on eelnevad laused J2RJESTATUNA (viimane = l2him);\n'
    '    aksepteeritakse ka ??ksikut span-i (tagasi?hilduvus)."""\n'
    '    if (prev_sents is None or modal_token is None\n'
    '            or os.environ.get("RULE_EXTRACTOR_SUBJ_INHERIT", "1") != "1"):\n'
    '        return ""\n'
    '    if not isinstance(prev_sents, (list, tuple)):\n'
    '        prev_sents = [prev_sents]\n'
    '    head = _modal_head_verb(doc_sent, modal_token.idx)\n'
    '    if head is None:\n'
    '        return ""\n'
    '    if any(c.dep_ in ("nsubj", "nsubjpass") for c in head.children):\n'
    '        return ""\n'
    '    for tok in doc_sent:\n'
    '        if tok.i >= modal_token.i:\n'
    '            break\n'
    '        if tok.pos_ in ("VERB", "AUX"):\n'
    '            return ""\n'
    '    for prev_sent in reversed(prev_sents[-3:]):\n'
    '        if prev_sent is None:\n'
    '            continue\n'
    '        if not _looks_like_sentence(prev_sent):\n'
    '            continue\n'
    '        root = prev_sent.root\n'
    '        if root is None or root.pos_ not in ("VERB", "AUX"):\n'
    '            continue\n'
    '        subj = next((c for c in root.children\n'
    '                     if c.dep_ in ("nsubj", "nsubjpass")), None)\n'
    '        if subj is None:\n'
    '            continue\n'
    '        agent = _sanitize_agent(_np_of_subject(subj, prev_sent))\n'
    '        if agent:\n'
    '            return agent\n'
    '    return ""\n'
)
sub_once(old, new)

# --- 2) process_row M1: deque viimase 3 lausega -----------------------------
old = (
    '    # Method 1: Deontic modal extraction per sentence\n'
    '    prev_sent = None\n'
    '    for sent in doc.sents:\n'
    '        sent_text = sent.text.strip()\n'
    '        if len(sent_text) >= 15:\n'
    '            add_candidates(\n'
    '                extract_deontic_from_sentence(sent_text, sent, prev_sent),\n'
    '                "deontic_modal",\n'
    '            )\n'
    '        prev_sent = sent\n'
)
new = (
    '    # Method 1: Deontic modal extraction per sentence\n'
    '    prev_sents = []\n'
    '    for sent in doc.sents:\n'
    '        sent_text = sent.text.strip()\n'
    '        if len(sent_text) >= 15:\n'
    '            add_candidates(\n'
    '                extract_deontic_from_sentence(sent_text, sent, prev_sents),\n'
    '                "deontic_modal",\n'
    '            )\n'
    '        prev_sents.append(sent)\n'
    '        if len(prev_sents) > 3:\n'
    '            prev_sents.pop(0)\n'
)
sub_once(old, new)

ast.parse(data)
with io.open(PATH, "w", encoding="utf-8", newline="") as fh:
    fh.write(data)
print("fixO1b rakendatud, ast.parse OK")
