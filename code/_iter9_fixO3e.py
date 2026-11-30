# -*- coding: utf-8 -*-
"""fixO3e: relcl-normi katse TSTA embedded-vaaravast (4b-erindi p2ra).
Norm-nimisona, mis on relcl-verbi OBJEKT ('requirements that Tribes must
fulfill'), l2heb fixO3-teed; subjekti-ga/norm-dokumendi komplement
('requirement that X must keep Y') j22b 4b-teele (dobj-valvur suunab)."""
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


# --- 1) varajane relcl-katse: enne embedded-vaarava -------------------------
old = (
    '        # A modal governed by a relative, adverbial or complement clause is\n'
    '        # embedded content, not the normative force of the current sentence.\n'
)
new = (
    '        # iter9 fixO3e: relcl objekti-ga deontiline norm -- katse ENNE\n'
    '        # embedded-vaarava, sest norm-nimis6na antetsendent (4b-erind,\n'
    '        # nt "requirements that Tribes must fulfill") ei joua kunagi\n'
    '        # embedded-harusse ja kaotaks objekti-rollise antetsendendi.\n'
    '        relcl_rule = _object_gap_relcl_rule(\n'
    '            doc_sent, modal_token, modal_text, modal_type, sent_text)\n'
    '        if relcl_rule is not None:\n'
    '            rules.append(relcl_rule)\n'
    '            continue\n'
    '\n'
    '        # A modal governed by a relative, adverbial or complement clause is\n'
    '        # embedded content, not the normative force of the current sentence.\n'
)
sub_once(old, new)

# --- 2) embedded-vaarava juurde j2etud duplikaat-katse eemale ---------------
old = (
    '        if modal_token is not None and _modal_is_embedded(\n'
    '                doc_sent, abs_modal_start):\n'
    '            # iter9 fixO3: relcl objekti-ga deontiline norm -- relcl-l\n'
    '            # on oma subjekt, antetsendent on tegevuse objekt.\n'
    '            relcl_rule = _object_gap_relcl_rule(\n'
    '                doc_sent, modal_token, modal_text, modal_type, sent_text)\n'
    '            if relcl_rule is not None:\n'
    '                rules.append(relcl_rule)\n'
    '            continue\n'
)
new = (
    '        if modal_token is not None and _modal_is_embedded(\n'
    '                doc_sent, abs_modal_start):\n'
    '            continue\n'
)
sub_once(old, new)

ast.parse(data)
with io.open(PATH, "w", encoding="utf-8", newline="") as fh:
    fh.write(data)
print("fixO3e rakendatud, ast.parse OK")
