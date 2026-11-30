# -*- coding: utf-8 -*-
"""iter9 round 5 (fixF): M3 muster A3 -- skoop-erandid ilma modaalita.

  'X does not apply to Y'   -> 'Y is exempt from X'   (suunapoore!)
  'X is not subject to Y'   -> 'X is exempt from Y'
  'X is exempt from Y'      -> 'X is exempt from Y'

Lisaks: _validate_rule_components lubab nimisonalise tegevuse
exemption-tuubi jaoks (nagu nominal_prohibition prohibition'i jaoks).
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

# --- 1) nominal_exemption _validate_rule_components-is ---
old_v = (
    "    # Nominaliseeritud tegevuse passiivkeeld ('The use of X is prohibited.')\n"
    "    # -- action on noun.act-fraas, mille predikaat on pinna 'is prohibited'.\n"
    "    nominal_prohibition = (\n"
    "        modal_type == \"prohibition\"\n"
    "        and bool(re.match(r\"\\s*(?:is|are)\\s+prohibited\\s*$\",\n"
    "                          str(modal_text or \"\"), re.IGNORECASE))\n"
    "    )\n"
    "    if not has_predicate and not nominal_m3 and not nominal_prohibition:\n"
    "        return False"
)
new_v = (
    "    # Nominaliseeritud tegevuse passiivkeeld ('The use of X is prohibited.')\n"
    "    # -- action on noun.act-fraas, mille predikaat on pinna 'is prohibited'.\n"
    "    nominal_prohibition = (\n"
    "        modal_type == \"prohibition\"\n"
    "        and bool(re.match(r\"\\s*(?:is|are)\\s+prohibited\\s*$\",\n"
    "                          str(modal_text or \"\"), re.IGNORECASE))\n"
    "    )\n"
    "    # iter9 fixF: skoop-erandi action on nohue NP ('... reporting\n"
    "    # requirements'), predikaat on pinna 'is exempt from'.\n"
    "    nominal_exemption = (\n"
    "        modal_type == \"exemption\"\n"
    "        and bool(re.match(r\"\\s*(?:is|are|was|were)\\s+exempt\\s+from\\s*$\",\n"
    "                          str(modal_text or \"\"), re.IGNORECASE))\n"
    "    )\n"
    "    if (not has_predicate and not nominal_m3 and not nominal_prohibition\n"
    "            and not nominal_exemption):\n"
    "        return False"
)
src = replace_once(src, old_v, new_v, "fixF-validate")

# --- 2) Muster A3 enne lopplisti ---
old_m = (
    "    resolved = []\n"
    "    for rule in rules:\n"
    "        if _m3_action_is_bare_passive_requirement(rule):\n"
    "            continue"
)
new_m = (
    "    # -- Muster A3 (iter9 fixF): skoop-erandid ilma modaalita --\n"
    "    #   'X does not apply to Y'   -> 'Y is exempt from X'  (suuna-poore!)\n"
    "    #   'X is not subject to Y'   -> 'X is exempt from Y'\n"
    "    #   'X is exempt from Y'      -> 'X is exempt from Y'\n"
    "    # Grammatiline ja teema-sobtumatu: eitatud pohiklausli 'apply to' voi\n"
    "    # kopula + 'not subject to' / 'exempt from'.\n"
    "    for tok in doc_sent:\n"
    "        if tok.pos_ not in (\"VERB\", \"AUX\", \"ADJ\"):\n"
    "            continue\n"
    "        if _m3_predicate_is_embedded(tok):\n"
    "            continue\n"
    "        agent_tok = None   # vabastuse saaja\n"
    "        scope_tok = None   # noue, miltest vabastatakse\n"
    "        if (tok.lemma_.lower() == \"apply\" and tok.pos_ == \"VERB\"\n"
    "                and any(c.dep_ == \"neg\" for c in tok.children)):\n"
    "            subj = next((c for c in tok.children if c.dep_ == \"nsubj\"),\n"
    "                        None)\n"
    "            prep = next((c for c in tok.children\n"
    "                         if c.dep_ == \"prep\" and c.lemma_.lower() == \"to\"),\n"
    "                        None)\n"
    "            pobj = (next((c for c in prep.children if c.dep_ == \"pobj\"),\n"
    "                         None) if prep is not None else None)\n"
    "            if subj is None or pobj is None:\n"
    "                continue\n"
    "            agent_tok, scope_tok = pobj, subj\n"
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
    "            agent_tok, scope_tok = subj, pobj\n"
    "        if agent_tok is None:\n"
    "            continue\n"
    "        agent = (_np_of_subject(agent_tok, doc_sent)\n"
    "                 or _span_text(agent_tok.subtree))\n"
    "        scope_np = (_np_of_subject(scope_tok, doc_sent)\n"
    "                    or _span_text(scope_tok.subtree))\n"
    "        if not agent or not scope_np:\n"
    "            continue\n"
    "        be = \"are\" if agent_tok.tag_ in (\"NNS\", \"NNPS\") else \"is\"\n"
    "        if is_noise(sent_text, \"\", scope_np, agent):\n"
    "            continue\n"
    "        rule = build_rule(agent, scope_np,\n"
    "                          extract_condition(sent_text, doc_sent),\n"
    "                          \"exemption\", f\"{be} exempt from\", sent_text,\n"
    "                          doc_sent=doc_sent)\n"
    "        if rule:\n"
    "            rules.append(rule)\n"
    "\n"
    "    resolved = []\n"
    "    for rule in rules:\n"
    "        if _m3_action_is_bare_passive_requirement(rule):\n"
    "            continue"
)
src = replace_once(src, old_m, new_m, "fixF-A3")

ast.parse(src)
save(p, src)
print("rule_extractor.py: fixF OK")
