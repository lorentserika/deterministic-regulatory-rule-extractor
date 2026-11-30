# -*- coding: utf-8 -*-
"""fixO1e: p2ritud agendiga reeglid saavad lipu agent_inherited=True
(riski-hindaja ei tohi neid T0-klassi paigutada)."""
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
    '        if not agent:\n'
    '            # iter9 fixO1: subjektita fragment -- p2ri eelmise lause\n'
    '            # pohiklausli subjekt (t2iskorpusel on kontekst olemas).\n'
    '            agent = _inherit_prev_subject(prev_sent, doc_sent,\n'
    '                                          modal_token)\n'
    '        if not agent:\n'
    '            continue\n'
)
new = (
    '        agent_inherited = False\n'
    '        if not agent:\n'
    '            # iter9 fixO1: subjektita fragment -- p2ri eelmise lause\n'
    '            # pohiklausli subjekt (t2iskorpusel on kontekst olemas).\n'
    '            agent = _inherit_prev_subject(prev_sent, doc_sent,\n'
    '                                          modal_token)\n'
    '            agent_inherited = bool(agent)\n'
    '        if not agent:\n'
    '            continue\n'
)
sub_once(old, new)

old = (
    '            rule = build_rule(agent, sub_action, condition, sub_modal_type,\n'
    '                              sub_modal_text, sent_text, doc_sent=doc_sent,\n'
    '                              else_action=else_action if action_index == 0 else None)\n'
    '            if rule:\n'
    '                rules.append(rule)\n'
)
new = (
    '            rule = build_rule(agent, sub_action, condition, sub_modal_type,\n'
    '                              sub_modal_text, sent_text, doc_sent=doc_sent,\n'
    '                              else_action=else_action if action_index == 0 else None)\n'
    '            if rule:\n'
    '                if agent_inherited:\n'
    '                    # iter9 fixO1e: p2ritud agent on konteksti-oletus --\n'
    '                    # riski-hindaja EI tohi seda T0-klassi paigutada.\n'
    '                    rule["agent_inherited"] = True\n'
    '                rules.append(rule)\n'
)
sub_once(old, new)

ast.parse(data)
with io.open(PATH, "w", encoding="utf-8", newline="") as fh:
    fh.write(data)
print("fixO1e rakendatud, ast.parse OK")
