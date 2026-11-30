# -*- coding: utf-8 -*-
"""iter9 fixF4: A3 acomp-pea relcl/acl kontroll (M3 embedded-värav jatab
relcl/acl teadlikult valja -- A3 jaoks on relcl-sisene 'subject/exempt'
kirjeldav modifikaator, mitte norm)."""
import ast
import io
import re

ROOT = r"C:\Users\User\OneDrive\Documents\teadustoo_2024_2025\text_transformation"


def load(path):
    with io.open(path, encoding="utf-8", newline="") as f:
        return f.read()


def save(path, text):
    with io.open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def replace_once(text, old, new, tag):
    pattern = r"\r?\n".join(re.escape(line) for line in old.split("\n"))
    hits = list(re.finditer(pattern, text))
    if len(hits) != 1:
        raise SystemExit(f"{tag}: leidsin {len(hits)} vasteid (ootasin 1)")
    return text[:hits[0].start()] + new + text[hits[0].end():]


p = ROOT + r"\rule_extractor.py"
src = load(p)

old = (
    "        # acomp-adjektiivi pea (kopula 'are') voib olla alistatud\n"
    "        # ('products that ARE not subject to X' -- relcl) -- kontrolli pead.\n"
    "        if (tok.dep_ == \"acomp\" and tok.head is not tok\n"
    "                and _m3_predicate_is_embedded(tok.head)):\n"
    "            continue\n"
)
new = (
    "        # acomp-adjektiivi pea (kopula 'are') voib olla alistatud\n"
    "        # ('products that ARE not subject to X' -- relcl) -- kontrolli pead.\n"
    "        # A3 jaoks on relcl/acl-sisene 'subject/exempt' kirjeldav\n"
    "        # modifikaator, mitte norm (M3 uldvärav jatab relcl/acl valja).\n"
    "        if tok.dep_ == \"acomp\" and tok.head is not tok:\n"
    "            _h = tok.head\n"
    "            if (_h.dep_ in (\"relcl\", \"acl\")\n"
    "                    or _m3_predicate_is_embedded(_h)):\n"
    "                continue\n"
)
src = replace_once(src, old, new, "fixF4")
ast.parse(src)
save(p, src)
print("rule_extractor.py: fixF4 OK")
