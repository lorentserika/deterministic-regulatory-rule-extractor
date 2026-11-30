# -*- coding: utf-8 -*-
"""iter9 fixM: kolm kvaliteedi-parandust koolon-loendite piirilt.

M1) fixL karbe jareldus: kui koolon JARGNEB intro-verbile vahetult
    ('must include (at a minimum):', 'should evaluate whether:'),
    on karbitud tegevus rippuv fraas -> vahele.
M2) koolon-loendi element 'Do not mix X' obligation-modaaliga ('must')
    -> keeld: 'must not mix X' (mitte 'must do not mix').
M3) 'Such term shall (not) include ...' on konstitutiivne definitsiooni-
    pirang, mitte keeld -> M1 jatab vahele (agent on 'term').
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

# --- M1: rippuva intro-verbi karbe lakkamine ---
old1 = (
    "        if colon_np_truncate and action:\n"
    "            if \":\" in action:\n"
    "                action = action[:action.index(\":\")]\n"
    "            action = re.sub(r\"[\\s,]+(?:including|such as|as follows)$\",\n"
    "                            \"\", action, flags=re.IGNORECASE).strip(\" ,;.\")"
)
new1 = (
    "        if colon_np_truncate and action:\n"
    "            if \":\" in action:\n"
    "                action = action[:action.index(\":\")]\n"
    "            action = re.sub(r\"[\\s,]+(?:including|such as|as follows)$\",\n"
    "                            \"\", action, flags=re.IGNORECASE).strip(\" ,;.\")\n"
    "            # iter9 fixM1: koolon jargnes intro-verbile vahetult\n"
    "            # ('must include (at a minimum):' / 'evaluate whether:') --\n"
    "            # karbitud tegevus on rippuv intro-fraas, mitte tegevus.\n"
    "            if re.search(\n"
    "                    r\"\\b(?:include|contain|cover|comprise|consist|\"\n"
    "                    r\"evaluate|assess|determine|whether|following)\"\n"
    "                    r\"(?:\\s*\\([^()]*\\))?\\s*$\",\n"
    "                    action, re.IGNORECASE):\n"
    "                continue"
)
src = replace_once(src, old1, new1, "fixM1")

# --- M2: 'do not' loetelu-element -> keeld ---
old2 = (
    "        action_clauses = colon_actions or _split_action_clauses(action)\n"
    "        for action_index, sub_action in enumerate(action_clauses):\n"
    "            rule = build_rule(agent, sub_action, condition, modal_type,\n"
    "                              modal_text, sent_text, doc_sent=doc_sent,\n"
    "                              else_action=else_action if action_index == 0 else None)\n"
    "            if rule:\n"
    "                rules.append(rule)"
)
new2 = (
    "        action_clauses = colon_actions or _split_action_clauses(action)\n"
    "        for action_index, sub_action in enumerate(action_clauses):\n"
    "            sub_modal_text = modal_text\n"
    "            sub_modal_type = modal_type\n"
    "            # iter9 fixM2: loetelu-element 'Do not mix X' obligation-\n"
    "            # modaaliga ('must: ...; Do not mix ...') on KEELD --\n"
    "            # muidu renderdub tahenduse inversioon 'must do not mix'.\n"
    "            if (modal_type == \"obligation\" and re.match(\n"
    "                    r\"\\s*(?:do\\s+not|don't|never)\\s+\",\n"
    "                    str(sub_action or \"\"), re.IGNORECASE)):\n"
    "                sub_action = re.sub(\n"
    "                    r\"^\\s*(?:do\\s+not|don't|never)\\s+\", \"\",\n"
    "                    str(sub_action), flags=re.IGNORECASE)\n"
    "                sub_modal_text = \"must not\"\n"
    "                sub_modal_type = \"prohibition\"\n"
    "            rule = build_rule(agent, sub_action, condition, sub_modal_type,\n"
    "                              sub_modal_text, sent_text, doc_sent=doc_sent,\n"
    "                              else_action=else_action if action_index == 0 else None)\n"
    "            if rule:\n"
    "                rules.append(rule)"
)
src = replace_once(src, old2, new2, "fixM2")

# --- M3: 'Such term shall (not) include' on konstitutiivne ---
old3 = (
    "        # 'shall mean' ja 'shall be defined/deemed as' on konstitutiivsed,\n"
    "        # mitte preskriptiivsed normid. Need töötleb eraldi konstitutiivne meetod.\n"
    "        if _is_constitutive_modal(doc_sent, abs_modal_start, sent_text):\n"
    "            continue"
)
new3 = (
    "        # 'shall mean' ja 'shall be defined/deemed as' on konstitutiivsed,\n"
    "        # mitte preskriptiivsed normid. Need töötleb eraldi konstitutiivne meetod.\n"
    "        if _is_constitutive_modal(doc_sent, abs_modal_start, sent_text):\n"
    "            continue\n"
    "        # iter9 fixM3: 'Such term shall not include X; Y; ...' on\n"
    "        # definitsiooni-piirang (konstitutiivne), mitte keeld. Agent on\n"
    "        # '(such) term' + predikaat 'include' -> M1 ei tohi renderdada.\n"
    "        if re.match(r\"\\s*(?:such|the|this|a|an)\\s+term\\b\",\n"
    "                    before_modal, re.IGNORECASE) and re.match(\n"
    "                r\"(?:not\\s+)?(?:includ|mean|cover|encompass)\",\n"
    "                after_modal, re.IGNORECASE):\n"
    "            continue"
)
src = replace_once(src, old3, new3, "fixM3")

ast.parse(src)
save(p, src)
print("rule_extractor.py: fixM1+M2+M3 OK")
