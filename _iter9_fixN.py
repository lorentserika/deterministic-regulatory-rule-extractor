# -*- coding: utf-8 -*-
"""fixN: (a) meta-vaarav vahele, kui meta-fraasi SEES on deontiline modaal
('This report must include X'); (b) -er/-or subjekt tunnistatakse tegijaks
ka siis, kui lemma on WordNetis olemas, aga on DEVERBAALNE (tuletatud
verbist, nt transporter <- transport.v)."""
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


# --- (b1) deverbaalse nimisona abifunktsioon enne _active_action_lacks_actor
old = (
    '_AGENT_SELECTING_ACTIONS = {\n'
    '    "advise", "authorize", "contact", "notify", "report", "request",\n'
    '    "submit",\n'
    '}\n'
)
new = (
    '_AGENT_SELECTING_ACTIONS = {\n'
    '    "advise", "authorize", "contact", "notify", "report", "request",\n'
    '    "submit",\n'
    '}\n'
    '\n'
    '\n'
    'def _is_deverbal_noun(lemma):\n'
    '    # WordNeti derivatsioon: nimisona on tuletatud verbist\n'
    '    # (transporter <- transport.v) -> grammatiliselt potentsiaalne\n'
    '    # tegija ka siis, kui synset ei ole agentiivne (iter9 j22k:\n'
    "    # 'the transporter must notify...').\n"
    '    for synset in _wn.synsets(lemma, pos="n"):\n'
    '        for lem in synset.lemmas():\n'
    '            if lem.name().lower() != lemma:\n'
    '                continue\n'
    '            for derived in lem.derivationally_related_forms():\n'
    '                if derived.synset().pos() == "v":\n'
    '                    return True\n'
    '    return False\n'
)
sub_once(old, new)

# --- (b2) -er/-or kaitse laiendatud deverbaalsetele lemmadele
old = (
    '    if (not noun_synsets and len(lemma) >= 6\n'
    '            and re.search(r"(?:er|or)$", lemma)):\n'
    '        return False\n'
)
new = (
    '    if (len(lemma) >= 6 and re.search(r"(?:er|or)$", lemma)\n'
    '            and (not noun_synsets or _is_deverbal_noun(lemma))):\n'
    '        return False\n'
)
sub_once(old, new)

# --- (a1) _is_meta_textual abifunktsioon parast META_SUBJ_RE definitsiooni
old = (
    '    re.IGNORECASE,\n'
    ')\n'
    '# Eesmärgi-konstruktsioon ("is intended/designed to...")'
)
new = (
    '    re.IGNORECASE,\n'
    ')\n'
    '# Deontiline modaal meta-fraasi SEES (\'This report must include X\')\n'
    '# tahendab, et meta-naoline fraas on lause SUBJEKT koos deontilise\n'
    '# predikaadiga -- noue dokumendi sisule, mitte meta-kirjeldus ressursist\n'
    '# (iter9 j22kdiagnostika valepositiiv).\n'
    '_META_DEONTIC_RE = re.compile(\n'
    '    r"\\b(?:must|shall|should|needs?\\s+to|has\\s+to|have\\s+to|had\\s+to|"\n'
    '    r"(?:is|are|was|were)\\s+required\\s+to|required\\s+to)\\b",\n'
    '    re.IGNORECASE,\n'
    ')\n'
    '\n'
    '\n'
    'def _is_meta_textual(sent_text):\n'
    '    """META_SUBJ_RE match, milles EI esine deontilist modaali."""\n'
    '    m = META_SUBJ_RE.search(sent_text)\n'
    '    if not m:\n'
    '        return False\n'
    '    if _META_DEONTIC_RE.search(m.group()):\n'
    '        return False\n'
    '    return True\n'
    '\n'
    '\n'
    '# Eesmärgi-konstruktsioon ("is intended/designed to...")'
)
sub_once(old, new)

# --- (a2) m2lema kasutuskoha vahetus (M1 rida 2237, M3 rida 5346)
sub_once("META_SUBJ_RE.search(sent_text)", "_is_meta_textual(sent_text)", count=2)

ast.parse(data)
with io.open(PATH, "w", encoding="utf-8", newline="") as fh:
    fh.write(data)
print("fixN rakendatud, ast.parse OK")
