# -*- coding: utf-8 -*-
"""iter9 round 4 (fixE): M5 MD-kontroll klausli-põhiseks.

'Do not combine X, as this may produce Y' -- modaal on alistatud
pohjendus-klauslis, EI imperatiivi oma klauslis. Praegune konekontroll
(`any(t.tag_ == 'MD')`) jaatavad kogu lause vahele. Uus: vahele ainult siis,
kui modaal on pohiklausli selgroos (ei uleta embedded-dep'i).
"""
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
    "    # Kui lauses on juba finiitne modaal, ei ole see M5 paljas imperatiiv.\n"
    "    # Run-on-segmentatsioon võib muidu leida järgneva verbi valesti imperatiivse\n"
    "    # juurena ja muuta kirjeldava ``may not provide`` keelu-reegliks.\n"
    "    if any(t.tag_ == \"MD\" for t in doc_sent):\n"
    "        return rules"
)
new = (
    "    # Kui IMPERATIIVIGA SAMAS klauslis on finiitne modaal, ei ole see M5\n"
    "    # paljas imperatiiv. Run-on-segmentatsioon võib muidu leida järgneva\n"
    "    # verbi valesti imperatiivse juurena ja muuta kirjeldava\n"
    "    # ``may not provide`` keelu-reegliks. Modaal ALISTATUD klauslis\n"
    "    # ('Do not combine X, as this may produce Y') on pohjendus, mitte\n"
    "    # imperatiivi modaalsus -- sellised imperatiivid on kehtivad (iter9 fixE).\n"
    "    _m5_embedded = {\"advcl\", \"relcl\", \"ccomp\", \"acl\", \"xcomp\", \"pcomp\"}\n"
    "\n"
    "    def _md_in_main_clause(tok):\n"
    "        node, seen = tok, set()\n"
    "        while node is not None and node.i not in seen:\n"
    "            seen.add(node.i)\n"
    "            if node.dep_ in _m5_embedded:\n"
    "                return False\n"
    "            if node.head is node:\n"
    "                break\n"
    "            node = node.head\n"
    "        return True\n"
    "\n"
    "    if any(t.tag_ == \"MD\" and _md_in_main_clause(t) for t in doc_sent):\n"
    "        return rules"
)
src = replace_once(src, old, new, "fixE")
ast.parse(src)
save(p, src)
print("rule_extractor.py: fixE OK")
