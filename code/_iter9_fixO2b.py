# -*- coding: utf-8 -*-
"""fixO2 parandusring 2:
  (a) pinna-fallback: action = AINULT subjekti-NP; modal_text kannab
      'be prohibited' + taiendi (renderer liidab, valdkond ei duplitseeru);
  (b) nominal-prohibition regex laiendatud: remains?/stays? + taiend;
  (c) gerund-subjekt (VBG) lubatud pos-valvurist labi;
  (d) M3 embedded-vaarav: kopula remain/stay + kesks6na POLE embedded."""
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


# --- (a) fallback: action = subjekt, modal kannab taiendi ------------------
old = (
    '        tail_tokens = [t for t in sorted(tok.subtree, key=lambda x: x.i)\n'
    '                       if t.i > tok.i and t.pos_ != "PUNCT"]\n'
    '        tail = _span_text(tail_tokens) if tail_tokens else ""\n'
    '        action = "%s %s %s" % (_cap_first(subject_text), be, tok.lower_)\n'
    '        if tail:\n'
    '            action = "%s %s" % (action, tail)\n'
    '        surface_modal = "%s %s" % (be, tok.lower_)\n'
)
new = (
    '        tail_tokens = [t for t in sorted(tok.subtree, key=lambda x: x.i)\n'
    '                       if t.i > tok.i and t.pos_ != "PUNCT"]\n'
    '        tail = _span_text(tail_tokens) if tail_tokens else ""\n'
    '        # action = AINULT subjekti-NP; modal_text kannab "be prohibited"\n'
    '        # + taiendi -> renderer liidab "NP are prohibited as ...".\n'
    '        action = subject_text.strip()\n'
    '        surface_modal = "%s %s" % (be, tok.lower_)\n'
    '        if tail:\n'
    '            surface_modal = "%s %s" % (surface_modal, tail)\n'
)
sub_once(old, new)

# --- (b1) renderer: nominal-prohibition modal voib kanda taiendit ----------
old = (
    '        nominal_bare = re.match(\n'
    '            r"\\s*((?:is|are)\\s+prohibited)\\s*$",\n'
    '            str(modal_text or ""), re.IGNORECASE)\n'
    '        if nominal_bare:\n'
    '            return f"{_cap_first(action)} {nominal_bare.group(1).lower()}"\n'
)
new = (
    '        # Modal voib kanda ka keelu taiendit ("are prohibited as an\n'
    '        # allowable cost ...") -- taiend sailitatakse algvormis (mitte\n'
    '        # lower-case!), seega kasutatakse group(1) muutmata kujul, kui\n'
    '        # selles on rohkem kui pelk "be prohibited" (iter9 fixO2b).\n'
    '        nominal_bare = re.match(\n'
    '            r"\\s*((?:is|are|remains?|stays?)\\s+prohibited(?:\\s+\\S.*)?)"\n'
    '            r"\\s*$",\n'
    '            str(modal_text or ""), re.IGNORECASE)\n'
    '        if nominal_bare:\n'
    '            surf_neg_full = nominal_bare.group(1)\n'
    '            if re.fullmatch(r"(?:is|are|remains?|stays?)\\s+prohibited",\n'
    '                            surf_neg_full, re.IGNORECASE):\n'
    '                surf_neg_full = surf_neg_full.lower()\n'
    '            return f"{_cap_first(action)} {surf_neg_full}"\n'
)
sub_once(old, new)

# --- (b2) has_predicate-vaarava regex sama laiendus ------------------------
old = (
    '    nominal_prohibition = (\n'
    '        modal_type == "prohibition"\n'
    '        and bool(re.match(r"\\s*(?:is|are)\\s+prohibited\\s*$",\n'
    '                          str(modal_text or ""), re.IGNORECASE))\n'
    '    )\n'
)
new = (
    '    nominal_prohibition = (\n'
    '        modal_type == "prohibition"\n'
    '        and bool(re.match(r"\\s*(?:is|are|remains?|stays?)\\s+prohibited"\n'
    '                          r"(?:\\s+\\S.*)?\\s*$",\n'
    '                          str(modal_text or ""), re.IGNORECASE))\n'
    '    )\n'
)
sub_once(old, new)

# --- (c) gerund-subjekt labi pos-valvuri -----------------------------------
old = (
    '    # Subjekt peab olema nimisonaline ("2% were prohibited" on myra).\n'
    '    if subj.pos_ not in ("NOUN", "PROPN", "PRON"):\n'
    '        return None\n'
)
new = (
    '    # Subjekt peab olema nimisonaline ("2% were prohibited" on myra);\n'
    '    # gerund-subjekt (VBG, "Smoking is prohibited") on lubatud.\n'
    '    if (subj.pos_ not in ("NOUN", "PROPN", "PRON")\n'
    '            and subj.tag_ != "VBG"):\n'
    '        return None\n'
)
sub_once(old, new)

# --- (d) embedded-vaarav: kopula remain/stay + kesks6na --------------------
old = (
    '        if (os.environ.get("RULE_EXTRACTOR_M3_EMBEDDED_GATE", "1") == "1"\n'
    '                and _m3_predicate_is_embedded(tok)):\n'
    '            continue\n'
)
new = (
    '        # Kopula remain/stay + kesksona ("products remain prohibited")\n'
    '        # parsitakse ccomp-na, aga on pohiklausli oleku-predikaat --\n'
    '        # EI ole embedded sisu (iter9 fixO2d).\n'
    '        _copula_state = any(\n'
    '            c.dep_ == "aux" and c.lemma_.lower() in {"remain", "stay"}\n'
    '            for c in tok.children)\n'
    '        if (os.environ.get("RULE_EXTRACTOR_M3_EMBEDDED_GATE", "1") == "1"\n'
    '                and not _copula_state\n'
    '                and _m3_predicate_is_embedded(tok)):\n'
    '            continue\n'
)
sub_once(old, new)

ast.parse(data)
with io.open(PATH, "w", encoding="utf-8", newline="") as fh:
    fh.write(data)
print("fixO2b rakendatud, ast.parse OK")
