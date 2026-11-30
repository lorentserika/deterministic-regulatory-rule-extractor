# -*- coding: utf-8 -*-
"""iter9 fixK + fixL.

fixK: _validate_rule_components -- TINGIMUSE tekst peab olema sulgude
pooal tasakaalus ('(75 - 150 Bq/m 3' ilma lopeta — katkine tsitaat/
loetelu-jaak). Tasakaalustamata tingimus on alati renderdusviga.

fixL: _modal_is_colon_list värav -- NP-loetelu ('including: a bag; a towel')
pole tegevusloetelu: karbi tegevus koolonist (eemalda ' including' jm
rippsaba), mitte kogu lause vahele jattma.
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

# --- fixK: tasakaalustamata sulud tingimuses ---
old_k = (
    "    if condition and condition.get(\"text\"):\n"
    "        cond_text = str(condition[\"text\"]).strip()\n"
    "        if modal_type == \"explicit_conditional\" and not _component_has_predicate(\n"
    "                cond_text, doc_sent):\n"
    "            return False"
)
new_k = (
    "    if condition and condition.get(\"text\"):\n"
    "        cond_text = str(condition[\"text\"]).strip()\n"
    "        # iter9 fixK: tasakaalustamata sulgudega tingimus on katkine\n"
    "        # tsitaat/loetelu-jaak ('(75 - 150 Bq/m 3' ilma lopeta) --\n"
    "        # alati renderdusviga, mitte kantida edasi.\n"
    "        if cond_text.count(\"(\") != cond_text.count(\")\"):\n"
    "            return False\n"
    "        if modal_type == \"explicit_conditional\" and not _component_has_predicate(\n"
    "                cond_text, doc_sent):\n"
    "            return False"
)
src = replace_once(src, old_k, new_k, "fixK")

# --- fixL: NP-loetelu koolon-karbe ---
old_l = (
    "        colon_actions = _colon_list_actions(sent_text, modal_end)\n"
    "        if _modal_is_colon_list(sent_text, modal_end) and not colon_actions:\n"
    "            continue"
)
new_l = (
    "        colon_actions = _colon_list_actions(sent_text, modal_end)\n"
    "        colon_np_truncate = False\n"
    "        if _modal_is_colon_list(sent_text, modal_end) and not colon_actions:\n"
    "            # iter9 fixL: NP-loetelu ('...to help clean up, including:\n"
    "            # a bag; a towel') pole tegevusloetelu -- tegevust karbitakse\n"
    "            # koolonist (allpool), kogu lauset ei jateta vahele.\n"
    "            colon_np_truncate = True"
)
src = replace_once(src, old_l, new_l, "fixL-gate")

old_l2 = (
    "        action = _action_from_modal_subtree(\n"
    "            doc_sent, abs_modal_start, sent_base + modal_end\n"
    "        ) or extract_action(after_modal)"
)
new_l2 = (
    "        action = _action_from_modal_subtree(\n"
    "            doc_sent, abs_modal_start, sent_base + modal_end\n"
    "        ) or extract_action(after_modal)\n"
    "        if colon_np_truncate and action and \":\" in action:\n"
    "            action = action[:action.index(\":\")]\n"
    "            action = re.sub(r\"\\s+(?:including|such as|as follows)$\",\n"
    "                            \"\", action, flags=re.IGNORECASE).strip(\" ,;.\")"
)
src = replace_once(src, old_l2, new_l2, "fixL-truncate")

ast.parse(src)
save(p, src)
print("rule_extractor.py: fixK + fixL OK")
