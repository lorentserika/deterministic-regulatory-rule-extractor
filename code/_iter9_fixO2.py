# -*- coding: utf-8 -*-
"""fixO2 (M3): passiivne keeld eessona-taiendiga --
  (a) kopula 'remain/stay' + kesksona loetakse passiivsignaaliks
      ('products remain prohibited in all uses');
  (b) kui keelatud tegevus pole taastatav, aga on prep-taiend
      (as/in/under/by/from), renderdatakse sona-sonaline pinna-keeld
      ('costs are prohibited as an allowable cost')."""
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


# --- (a) passiivsignaal: auxpass VOI kopula remain/stay --------------------
old = (
    '    if not any(c.dep_ == "auxpass" for c in tok.children):\n'
    '        return None\n'
    '    subj = next((c for c in tok.children if c.dep_ == "nsubjpass"), None)\n'
    '    if subj is None:\n'
    '        return None\n'
    '    if any(c.dep_ == "neg" for c in tok.children):\n'
    '        return None\n'
)
new = (
    '    if not any(c.dep_ == "auxpass" for c in tok.children):\n'
    '        # iter9 fixO2a: kopula-verb remain/stay + kesksona on samuti\n'
    '        # passiivne oleku-keeld ("products remain prohibited").\n'
    '        if not any(c.dep_ == "aux"\n'
    '                   and c.lemma_.lower() in {"remain", "stay"}\n'
    '                   for c in tok.children):\n'
    '            return None\n'
    '    subj = next((c for c in tok.children if c.dep_ == "nsubjpass"), None)\n'
    '    if subj is None:\n'
    '        return None\n'
    '    if any(c.dep_ == "neg" for c in tok.children):\n'
    '        return None\n'
    '    # Subjekt peab olema nimisonaline ("2% were prohibited" on myra).\n'
    '    if subj.pos_ not in ("NOUN", "PROPN", "PRON"):\n'
    '        return None\n'
)
sub_once(old, new)

# --- (b) pinna-renderdus, kui tegevus pole taastatav -----------------------
old = (
    '    else:\n'
    '        return None\n'
    '    if not action or len(action) < 5:\n'
    '        return None\n'
    '    if is_noise(sent_text, tok.lemma_, action, ""):\n'
    '        return None\n'
    '    return build_rule("", action, extract_condition(sent_text, doc_sent),\n'
    '                      "prohibition", surface_modal, sent_text, doc_sent=doc_sent)\n'
)
new = (
    '    else:\n'
    '        # iter9 fixO2b: keelatud TEGEVUS pole taastatav, aga prep-taiend\n'
    '        # (as/in/under/by/from) annab keelu skoobi -- renderda sona-\n'
    '        # sonaline pinna-keeld ("costs are prohibited as an allowable\n'
    '        # cost", "products remain prohibited in all uses").\n'
    '        if (os.environ.get("RULE_EXTRACTOR_M3_PROHIBIT_SURFACE", "1")\n'
    '                != "1"):\n'
    '            return None\n'
    '        prep = next((c for c in tok.children\n'
    '                     if c.dep_ == "prep"\n'
    '                     and c.text.lower() in {"as", "in", "under", "by",\n'
    '                                            "from"}), None)\n'
    '        if prep is None:\n'
    '            return None\n'
    '        subject_text = _np_of_subject(subj, doc_sent)\n'
    '        if not subject_text:\n'
    '            return None\n'
    '        aux = next((c for c in tok.children\n'
    '                    if c.dep_ in ("auxpass", "aux")), None)\n'
    '        be = aux.text.lower() if aux is not None else (\n'
    '            "are" if subj.tag_ in ("NNS", "NNPS") else "is")\n'
    '        tail_tokens = [t for t in sorted(tok.subtree, key=lambda x: x.i)\n'
    '                       if t.i > tok.i and t.pos_ != "PUNCT"]\n'
    '        tail = _span_text(tail_tokens) if tail_tokens else ""\n'
    '        action = "%s %s %s" % (_cap_first(subject_text), be, tok.lower_)\n'
    '        if tail:\n'
    '            action = "%s %s" % (action, tail)\n'
    '        surface_modal = "%s %s" % (be, tok.lower_)\n'
    '    if not action or len(action) < 5:\n'
    '        return None\n'
    '    if is_noise(sent_text, tok.lemma_, action, ""):\n'
    '        return None\n'
    '    return build_rule("", action, extract_condition(sent_text, doc_sent),\n'
    '                      "prohibition", surface_modal, sent_text, doc_sent=doc_sent)\n'
)
sub_once(old, new)

ast.parse(data)
with io.open(PATH, "w", encoding="utf-8", newline="") as fh:
    fh.write(data)
print("fixO2 rakendatud, ast.parse OK")
