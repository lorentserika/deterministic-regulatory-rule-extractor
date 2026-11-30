# -*- coding: utf-8 -*-
"""fixO3b: rest-span ei tohi eemaldada alamklauslite aux-tokeneid
('to improve' kaotas 'to' -- eemaldada ainult pea-verbi ENDA aux'id)."""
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
    '    subj_drop = {t.i for t in subj.subtree}\n'
    '    rest = [t for t in sorted(head.subtree, key=lambda x: x.i)\n'
    '            if t.i > head.i and t.i not in subj_drop\n'
    '            and t.dep_ not in ("aux", "auxpass", "punct")]\n'
)
new = (
    '    subj_drop = {t.i for t in subj.subtree}\n'
    '    # Eemalda ainult pea-verbi ENDA aux-tokenid (modaal) -- alam-\n'
    '    # klauslite auxid ("to improve") peavad sa2ilima.\n'
    '    head_aux = {c.i for c in head.children\n'
    '                if c.dep_ in ("aux", "auxpass")}\n'
    '    rest = [t for t in sorted(head.subtree, key=lambda x: x.i)\n'
    '            if t.i > head.i and t.i not in subj_drop\n'
    '            and t.i not in head_aux and t.dep_ != "punct"]\n'
)
sub_once(old, new)

ast.parse(data)
with io.open(PATH, "w", encoding="utf-8", newline="") as fh:
    fh.write(data)
print("fixO3b rakendatud, ast.parse OK")
