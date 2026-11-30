# -*- coding: utf-8 -*-
"""iter9 round 3 (fixD): _modal_is_reported_clause -- adressatiivne
subjektita imperatiiv ('Please note that X must Y') EI ole jutustusraam:
sisu on asserteeritud norm (paralleel iter5b erandiga _modal_is_embedded-is).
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
    "        if (head.pos_ in {\"VERB\", \"AUX\"}\n"
    "                and head.lemma_.lower() in _REPORTATIVE_HEADS\n"
    "                and node.dep_ in {\"ccomp\", \"xcomp\", \"advcl\"}):\n"
    "            # iter7 klass 4: normi-tekst ise räägib ('the transporter\n"
    "            # requirements state that a transporter must not ...') --\n"
    "            # sisu on asserteeritud norm, jäta raportoiv raam vahele ja\n"
    "            # jätka ronimist (ülalpool võib olla ehe jutustusraam).\n"
    "            if not _head_has_norm_doc_subject(head):\n"
    "                return True"
)
new = (
    "        if (head.pos_ in {\"VERB\", \"AUX\"}\n"
    "                and head.lemma_.lower() in _REPORTATIVE_HEADS\n"
    "                and node.dep_ in {\"ccomp\", \"xcomp\", \"advcl\"}):\n"
    "            # iter7 klass 4: normi-tekst ise räägib ('the transporter\n"
    "            # requirements state that a transporter must not ...') --\n"
    "            # sisu on asserteeritud norm, jäta raportoiv raam vahele ja\n"
    "            # jätka ronimist (ülalpool võib olla ehe jutustusraam).\n"
    "            if _head_has_norm_doc_subject(head):\n"
    "                node = head\n"
    "                continue\n"
    "            # iter9 fixD: adressatiivne subjektita imperatiiv\n"
    "            # ('Please note that X must Y' / 'Remember that ...') --\n"
    "            # ccomp-sisu on lausega vahetult edastatav norm, mitte\n"
    "            # kolmanda osapoole jutustus (paralleel iter5b erandiga\n"
    "            # _modal_is_embedded-is).\n"
    "            if (head.dep_ == \"ROOT\"\n"
    "                    and head.lemma_.lower() in _ADDRESSIVE_FRAME_LEMMAS\n"
    "                    and not any(\n"
    "                        c.dep_ in (\"nsubj\", \"nsubjpass\")\n"
    "                        for c in head.children)):\n"
    "                return False\n"
    "            return True"
)
src = replace_once(src, old, new, "fixD")
ast.parse(src)
save(p, src)
print("rule_extractor.py: fixD OK")
