# -*- coding: utf-8 -*-
"""iter9 fixF2: 'subject'/'exempt' on acomp -- neg ja nsubj kinnituvad
kopula ('are') kulge, mitte adjektiivi kulge. Vota need tok.head-ist."""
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
    "        elif (tok.lemma_.lower() == \"subject\" and tok.pos_ == \"ADJ\"\n"
    "                and any(c.dep_ == \"neg\" for c in tok.children)\n"
    "                and any(c.dep_ in (\"aux\", \"cop\")\n"
    "                        and c.lemma_.lower() == \"be\"\n"
    "                        for c in tok.children)):\n"
    "            subj = next((c for c in tok.children\n"
    "                         if c.dep_ in (\"nsubj\", \"nsubjpass\")), None)\n"
    "            prep = next((c for c in tok.children\n"
    "                         if c.dep_ == \"prep\" and c.lemma_.lower() == \"to\"),\n"
    "                        None)\n"
    "            pobj = (next((c for c in prep.children if c.dep_ == \"pobj\"),\n"
    "                         None) if prep is not None else None)\n"
    "            if subj is None or pobj is None:\n"
    "                continue\n"
    "            agent_tok, scope_tok = subj, pobj\n"
    "        elif (tok.lemma_.lower() == \"exempt\" and tok.pos_ in (\"ADJ\", \"VERB\")\n"
    "                and any(c.dep_ in (\"aux\", \"cop\", \"auxpass\")\n"
    "                        and c.lemma_.lower() == \"be\"\n"
    "                        for c in tok.children)\n"
    "                and not any(c.dep_ == \"neg\" for c in tok.children)):\n"
    "            subj = next((c for c in tok.children\n"
    "                         if c.dep_ in (\"nsubj\", \"nsubjpass\")), None)\n"
    "            prep = next((c for c in tok.children\n"
    "                         if c.dep_ == \"prep\"\n"
    "                         and c.lemma_.lower() == \"from\"), None)\n"
    "            pobj = (next((c for c in prep.children if c.dep_ == \"pobj\"),\n"
    "                         None) if prep is not None else None)\n"
    "            if subj is None or pobj is None:\n"
    "                continue\n"
    "            agent_tok, scope_tok = subj, pobj"
)
new = (
    "        elif (tok.lemma_.lower() == \"subject\" and tok.pos_ == \"ADJ\"\n"
    "                and tok.dep_ == \"acomp\"\n"
    "                and tok.head.lemma_.lower() == \"be\"\n"
    "                and any(c.dep_ == \"neg\" for c in tok.head.children)):\n"
    "            # 'X are not subject to Y': neg+nsubj kinnituvad kopula kulge.\n"
    "            subj = next((c for c in tok.head.children\n"
    "                         if c.dep_ in (\"nsubj\", \"nsubjpass\")), None)\n"
    "            prep = next((c for c in tok.children\n"
    "                         if c.dep_ == \"prep\" and c.lemma_.lower() == \"to\"),\n"
    "                        None)\n"
    "            pobj = (next((c for c in prep.children if c.dep_ == \"pobj\"),\n"
    "                         None) if prep is not None else None)\n"
    "            if subj is None or pobj is None:\n"
    "                continue\n"
    "            agent_tok, scope_tok = subj, pobj\n"
    "        elif (tok.lemma_.lower() == \"exempt\" and tok.pos_ in (\"ADJ\", \"VERB\")\n"
    "                and tok.dep_ in (\"acomp\", \"ROOT\", \"conj\")\n"
    "                and tok.head.lemma_.lower() == \"be\"\n"
    "                and not any(c.dep_ == \"neg\" for c in tok.head.children)):\n"
    "            subj = next((c for c in tok.head.children\n"
    "                         if c.dep_ in (\"nsubj\", \"nsubjpass\")), None)\n"
    "            prep = next((c for c in tok.children\n"
    "                         if c.dep_ == \"prep\"\n"
    "                         and c.lemma_.lower() == \"from\"), None)\n"
    "            pobj = (next((c for c in prep.children if c.dep_ == \"pobj\"),\n"
    "                         None) if prep is not None else None)\n"
    "            if subj is None or pobj is None:\n"
    "                continue\n"
    "            agent_tok, scope_tok = subj, pobj"
)
src = replace_once(src, old, new, "fixF2")
ast.parse(src)
save(p, src)
print("rule_extractor.py: fixF2 OK")
