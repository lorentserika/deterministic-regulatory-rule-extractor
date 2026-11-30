# -*- coding: utf-8 -*-
"""fixO3c: relcl pea-verbil EI tohi olla oma dobj/prep/dative last --
siis on antetsendent obliik-t2iend ('must designate X within the time
frame' / 'must take place'), mitte otsene objekt ja sisestus l2heb viltu."""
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
    '    subj = next((c for c in head.children if c.dep_ == "nsubj"), None)\n'
    '    if (subj is None or subj.pos_ not in ("NOUN", "PROPN", "PRON")\n'
    '            or subj.lower_ in {"that", "which", "who", "whom", "what"}):\n'
    '        return None\n'
)
new = (
    '    subj = next((c for c in head.children if c.dep_ == "nsubj"), None)\n'
    '    if (subj is None or subj.pos_ not in ("NOUN", "PROPN", "PRON")\n'
    '            or subj.lower_ in {"that", "which", "who", "whom", "what"}):\n'
    '        return None\n'
    '    # Kui relcl-verbil on OMA objekt/obliik-t2iend, on antetsendent\n'
    '    # obliik-gap ("designate X within the time frame", "take place") --\n'
    '    # sisestus verbi j2rgi annaks soiku-lause (iter9 fixO3c leid).\n'
    '    if any(c.dep_ in ("dobj", "prep", "dative") for c in head.children):\n'
    '        return None\n'
)
sub_once(old, new)

ast.parse(data)
with io.open(PATH, "w", encoding="utf-8", newline="") as fh:
    fh.write(data)
print("fixO3c rakendatud, ast.parse OK")
