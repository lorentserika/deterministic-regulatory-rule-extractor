# -*- coding: utf-8 -*-
"""fixO1c: p2rimise kitsendus -- 2-3 lause tagant AINULT kooloniga l6ppevast
loetelu-introst ('X must meet the following requirements:' + alamelemendid).
1 lause tagant p2rimine j22b nagu oli (t2pne)."""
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
    '    for prev_sent in reversed(prev_sents[-3:]):\n'
    '        if prev_sent is None:\n'
    '            continue\n'
    '        if not _looks_like_sentence(prev_sent):\n'
    '            continue\n'
)
new = (
    '    for _dist, prev_sent in enumerate(reversed(prev_sents[-3:]), 1):\n'
    '        if prev_sent is None:\n'
    '            continue\n'
    '        # Kaugemalt kui 1 lause tagant p2rib AINULT kooloniga l6ppev\n'
    '        # loetelu-intro (\'Landfills must meet the following\n'
    '        # requirements:\' + alamelemendid) -- vabas proosas triivib\n'
    '        # 2-3-lause tagant haare valede subjektideni (iter9 fixO1b\n'
    '        # kvaliteediproov: ~pool valest agendist).\n'
    '        if (_dist > 1\n'
    '                and not prev_sent.text.rstrip().endswith(":")):\n'
    '            break\n'
    '        if not _looks_like_sentence(prev_sent):\n'
    '            continue\n'
)
sub_once(old, new)

ast.parse(data)
with io.open(PATH, "w", encoding="utf-8", newline="") as fh:
    fh.write(data)
print("fixO1c rakendatud, ast.parse OK")
