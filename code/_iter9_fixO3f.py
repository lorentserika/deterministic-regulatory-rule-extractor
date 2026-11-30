# -*- coding: utf-8 -*-
"""fixO3f: relcl-action EI tohi sisaldada agenti ega modaal-sona
(tautoloogia/dubleeerimise valvur: 'You must follow the regulations you
must follow' -> action sisaldab 'you'+'must' -> lükata tagasi)."""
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
    '    agent = _sanitize_agent(_np_of_subject(subj, doc_sent))\n'
    '    if not agent or len(action) < 8:\n'
    '        return None\n'
    '    if is_noise(sent_text, modal_text, action, agent):\n'
    '        return None\n'
    '    return build_rule(agent, action,\n'
)
new = (
    '    agent = _sanitize_agent(_np_of_subject(subj, doc_sent))\n'
    '    if not agent or len(action) < 8:\n'
    '        return None\n'
    '    # Anti-tautoloogia (fixO3f): action EI tohi sisaldada agenti ega\n'
    '    # modaal-sona -- muidu on relcl-tekst dubleerunud ("follow the\n'
    '    # regulations you must follow").\n'
    '    if re.search(r"\\b" + re.escape(agent.lower()) + r"\\b",\n'
    '                 action.lower()):\n'
    '        return None\n'
    '    if (" " not in modal_text\n'
    '            and re.search(r"\\b" + re.escape(modal_text.lower()) + r"\\b",\n'
    '                          action.lower())):\n'
    '        return None\n'
    '    if is_noise(sent_text, modal_text, action, agent):\n'
    '        return None\n'
    '    return build_rule(agent, action,\n'
)
sub_once(old, new)

ast.parse(data)
with io.open(PATH, "w", encoding="utf-8", newline="") as fh:
    fh.write(data)
print("fixO3f rakendatud, ast.parse OK")
