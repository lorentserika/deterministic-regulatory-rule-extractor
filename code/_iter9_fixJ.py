# -*- coding: utf-8 -*-
"""iter9 fixJ: A4 karmistamine + soovitus-ccomp M1-le.

1) A4 ainult PALJAS subjunktiiv (ccomp root tag == 'VB', mitte-indikatiivset
   aux'i pole). Eitatud raam ('We do not recommend...') jaatake vahele
   (semantiline poore!). ccomp-sisene neg -> 'should not', mitte kadu.
2) Modaaliga ccomp ('recommends that S should V') kasi labi M1:
   _modal_is_embedded erand soovitus-raamile (subjektiivne sisu on norm).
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

# --- 1) A4 karmistamine ---
old_a4 = (
    "        ccomp = next((c for c in tok.children if c.dep_ == \"ccomp\"),\n"
    "                     None)\n"
    "        if ccomp is None:\n"
    "            continue\n"
    "        subj = next((c for c in ccomp.children\n"
    "                     if c.dep_ in (\"nsubj\", \"nsubjpass\")), None)\n"
    "        if subj is None:\n"
    "            continue\n"
    "        agent = (_np_of_subject(subj, doc_sent)\n"
    "                 or _span_text(subj.subtree))\n"
    "        modal_aux = next((c for c in ccomp.children\n"
    "                          if c.dep_ == \"aux\" and c.tag_ == \"MD\"), None)\n"
    "        modal_txt = (modal_aux.text.lower() if modal_aux is not None\n"
    "                     else \"should\")\n"
    "        mtype = \"obligation\"\n"
    "        for pat_, mt_ in DEONTIC_MODALS.items():\n"
    "            if modal_txt == pat_.lower():\n"
    "                mtype = mt_\n"
    "                break\n"
    "        excl = set(t.i for t in subj.subtree)\n"
    "        if modal_aux is not None:\n"
    "            excl.add(modal_aux.i)\n"
    "        atoks = [t for t in ccomp.subtree\n"
    "                 if t.i not in excl and t.i >= ccomp.i\n"
    "                 and t.dep_ not in (\"mark\", \"punct\")]\n"
    "        action = _span_text(atoks).strip(\" ,;:.\") if atoks else \"\"\n"
    "        if not action or len(action) < 5:\n"
    "            continue\n"
    "        if is_noise(sent_text, modal_txt, action, agent):\n"
    "            continue\n"
    "        rule = build_rule(agent, action,\n"
    "                          extract_condition(sent_text, doc_sent),\n"
    "                          mtype, modal_txt, sent_text, doc_sent=doc_sent)\n"
    "        if rule:\n"
    "            rules.append(rule)"
)
new_a4 = (
    "        ccomp = next((c for c in tok.children if c.dep_ == \"ccomp\"),\n"
    "                     None)\n"
    "        if ccomp is None:\n"
    "            continue\n"
    "        # iter9 fixJ: EITATUD raam ('We do not recommend that you open...')\n"
    "        # on soovituse eitus -- sisu renderdamine pooreks tahenduse.\n"
    "        if any(c.dep_ == \"neg\" for c in tok.children):\n"
    "            continue\n"
    "        subj = next((c for c in ccomp.children\n"
    "                     if c.dep_ in (\"nsubj\", \"nsubjpass\")), None)\n"
    "        if subj is None:\n"
    "            continue\n"
    "        # fixJ: AINULT paljas subjunktiiv (ccomp root baaskujul, ilma\n"
    "        # finiit-aux'ita). Indikatiiv ('suggests that mold IS growing')\n"
    "        # on vaidevait, mitte soovitus; modaaliga ccomp kasi labi M1\n"
    "        # (_modal_is_embedded soovitus-erand).\n"
    "        if ccomp.tag_ != \"VB\":\n"
    "            continue\n"
    "        if any(c.dep_ in (\"aux\", \"auxpass\") for c in ccomp.children):\n"
    "            continue\n"
    "        agent = (_np_of_subject(subj, doc_sent)\n"
    "                 or _span_text(subj.subtree))\n"
    "        neg_tok = next((c for c in ccomp.children if c.dep_ == \"neg\"),\n"
    "                       None)\n"
    "        modal_txt = \"should not\" if neg_tok is not None else \"should\"\n"
    "        mtype = \"prohibition\" if neg_tok is not None else \"obligation\"\n"
    "        excl = set(t.i for t in subj.subtree)\n"
    "        if neg_tok is not None:\n"
    "            excl.add(neg_tok.i)\n"
    "        atoks = [t for t in ccomp.subtree\n"
    "                 if t.i not in excl and t.i >= ccomp.i\n"
    "                 and t.dep_ not in (\"mark\", \"punct\")]\n"
    "        action = _span_text(atoks).strip(\" ,;:.\") if atoks else \"\"\n"
    "        if not action or len(action) < 5:\n"
    "            continue\n"
    "        if is_noise(sent_text, modal_txt, action, agent):\n"
    "            continue\n"
    "        rule = build_rule(agent, action,\n"
    "                          extract_condition(sent_text, doc_sent),\n"
    "                          mtype, modal_txt, sent_text, doc_sent=doc_sent)\n"
    "        if rule:\n"
    "            rules.append(rule)"
)
src = replace_once(src, old_a4, new_a4, "fixJ-A4")

# --- 2) _modal_is_embedded: soovitus-raami erand ---
old_emb = (
    "            # iter7 klass 4a: ccomp normi-teksti subjektiga raportoiva\n"
    "            # verbi all ('requirements state that ... must ...') --\n"
    "            # normi sisu, mitte tsitaat. J?tka ronimist.\n"
    "            if (node.dep_ == \"ccomp\"\n"
    "                    and node.head is not node\n"
    "                    and node.head.pos_ in (\"VERB\", \"AUX\")\n"
    "                    and _head_has_norm_doc_subject(node.head)):\n"
    "                node = node.head\n"
    "                continue"
)
new_emb = (
    "            # iter7 klass 4a: ccomp normi-teksti subjektiga raportoiva\n"
    "            # verbi all ('requirements state that ... must ...') --\n"
    "            # normi sisu, mitte tsitaat. J?tka ronimist.\n"
    "            if (node.dep_ == \"ccomp\"\n"
    "                    and node.head is not node\n"
    "                    and node.head.pos_ in (\"VERB\", \"AUX\")\n"
    "                    and _head_has_norm_doc_subject(node.head)):\n"
    "                node = node.head\n"
    "                continue\n"
    "            # iter9 fixJ: soovitus-raami ccomp ('EPA recommends that\n"
    "            # residents should see ...') on soovitus-norm -- M1 kasitleb\n"
    "            # modaali otse (agent = ccomp subjekt).\n"
    "            if (node.dep_ == \"ccomp\"\n"
    "                    and node.head is not node\n"
    "                    and node.head.pos_ == \"VERB\"\n"
    "                    and node.head.lemma_.lower() in _RECOMMEND_FRAME_LEMMAS\n"
    "                    and any(c.dep_ == \"nsubj\"\n"
    "                            for c in node.head.children)\n"
    "                    and not any(c.dep_ == \"neg\"\n"
    "                                for c in node.head.children)):\n"
    "                return False"
)
src = replace_once(src, old_emb, new_emb, "fixJ-embed")

ast.parse(src)
save(p, src)
print("rule_extractor.py: fixJ OK")
