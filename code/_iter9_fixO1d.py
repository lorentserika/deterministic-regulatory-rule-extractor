# -*- coding: utf-8 -*-
"""fixO1d: p2rimise kvaliteedi-valvurid --
  (1) kandidaat-lause peab l6ppema lause-l6pu kirjavahem2rgiga (.!?:),
      muidu on tegu pealkirja/menyy-fragmendiga;
  (2) p2ritud agendi pea-token peab olema NOUN/PROPN/PRON."""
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


old = (
    '        if (_dist > 1\n'
    '                and not prev_sent.text.rstrip().endswith(":")):\n'
    '            break\n'
    '        if not _looks_like_sentence(prev_sent):\n'
    '            continue\n'
)
new = (
    '        if (_dist > 1\n'
    '                and not prev_sent.text.rstrip().endswith(":")):\n'
    '            break\n'
    '        if not _looks_like_sentence(prev_sent):\n'
    '            continue\n'
    '        # Pealkiri/menyy-fragment ei l6pe lausem2rgiga -- sellisest\n'
    '        # ei p2rita (muidu tulemuseks \'Use should use this Toolkit\').\n'
    "        if not re.search(r'[.!?:][\"\\')\\]]*\\s*$', prev_sent.text):\n"
    '            continue\n'
)
sub_once(old, new)

old = (
    '        subj = next((c for c in root.children\n'
    '                     if c.dep_ in ("nsubj", "nsubjpass")), None)\n'
    '        if subj is None:\n'
    '            continue\n'
    '        agent = _sanitize_agent(_np_of_subject(subj, prev_sent))\n'
    '        if agent:\n'
    '            return agent\n'
    '    return ""\n'
)
new = (
    '        subj = next((c for c in root.children\n'
    '                     if c.dep_ in ("nsubj", "nsubjpass")), None)\n'
    '        if subj is None:\n'
    '            continue\n'
    '        # P2ritud agendi pea peab olema nimis6na/eranimi/ases6na --\n'
    '        # muu (adjektiiv, verb-j22nuk) annab m6tetu agendi.\n'
    '        if subj.pos_ not in ("NOUN", "PROPN", "PRON"):\n'
    '            continue\n'
    '        agent = _sanitize_agent(_np_of_subject(subj, prev_sent))\n'
    '        if agent:\n'
    '            return agent\n'
    '    return ""\n'
)
sub_once(old, new)

ast.parse(data)
with io.open(PATH, "w", encoding="utf-8", newline="") as fh:
    fh.write(data)
print("fixO1d rakendatud, ast.parse OK")
