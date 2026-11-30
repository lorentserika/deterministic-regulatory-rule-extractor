# -*- coding: utf-8 -*-
"""annotate_c_tier_gaps.py — toru samm 3+4: diff-märgendus ja klastrid.

Iga trustable paari koord deterministlik komponent-vordlus det vs LLM:
  * LLM-reegel parsitakse IF/THEN/ELSE-mustritega (regex, ilma spaCy-ta).
  * det-pool: rule_text struktuur + iter19 lipud.
  * missing_components: mis LLM-is on ja det-is puudub/rikutud.
  * fix_hint: uks perekond klastrite jaoks (jarjestusreeglid allpool).

Sisend:  out/c_tier_llm_pairs_trusted.jsonl
Valjund: out/c_tier_gap_annotations.jsonl + stdout klastritabel

Kaivitamine: .venv/Scripts/python.exe -X utf8 annotate_c_tier_gaps.py
"""
import json
import re
from collections import Counter

INPUT = "out/c_tier_llm_pairs_trusted.jsonl"
OUT = "out/c_tier_gap_annotations.jsonl"

IF_THEN_RE = re.compile(
    r"^\s*IF\s+(?P<cond>.+?)\s+THEN\s+(?P<act>.+?)"
    r"(?:\s+ELSE\s+(?P<else>.+?))?\s*$",
    re.IGNORECASE | re.DOTALL)
MODAL_RE = re.compile(
    r"\b(must|shall|should|may|must not|shall not|cannot|can not|may not|"
    r"required|prohibited|needs? to|ha(?:ve|s) to)\b", re.IGNORECASE)
NUM_RE = re.compile(r"\d")


def split_llm_rule(text):
    """Tagasta dict(cond, act, else) voi None kui IF/THEN struktuuri pole."""
    m = IF_THEN_RE.match(text or "")
    if not m:
        return None
    return {k: (m.group(k) or "").strip() for k in ("cond", "act", "else")}


def det_has_condition(rule_text):
    return bool(re.match(r"^\s*IF\b", rule_text or "", re.IGNORECASE))


def det_has_else(rule_text):
    return bool(re.search(r"\bELSE\b", rule_text or "", re.IGNORECASE))


def norm(s):
    return re.sub(r"\s+", " ", (s or "").lower()).strip()


def containment(needle, hay):
    """Kui suur osa needle-margendist sisaldub hay-s (token-jada, lihtne)."""
    n, h = norm(needle), norm(hay)
    if not n:
        return 1.0
    if n in h:
        return 1.0
    ntoks = n.split()
    htoks = set(h.split())
    if not ntoks:
        return 1.0
    return sum(1 for t in ntoks if t in htoks) / len(ntoks)


def annotate(rec):
    """Tagasta (missing_components, fix_hint, detail)."""
    flags = set(rec.get("flags") or [])
    det_text = rec.get("rule_text") or ""
    llm = split_llm_rule(rec.get("llm_rule") or "")
    missing = []

    if llm:
        # tingimus
        if llm["cond"] and not det_has_condition(det_text):
            missing.append("condition")
        # else-haru
        if llm["else"] and not det_has_else(det_text):
            missing.append("else_branch")
        # modaal LLM-i tegevuses vs det-tekstis
        llm_modal = MODAL_RE.search(llm["act"])
        if llm_modal and llm_modal.group(1).lower() not in norm(det_text):
            missing.append("modal")
        # tegevuse karpe: LLM-i tegevuse sisu det-is puudu
        if llm["act"] and containment(llm["act"], det_text) < 0.6:
            missing.append("action_content")
        # numbrid/parameetrid (nt telefoninumbrid, piirvaartused)
        llm_nums = set(NUM_RE.findall(llm["act"] + " " + llm["cond"]))
        det_nums = set(NUM_RE.findall(det_text))
        if llm_nums - det_nums:
            missing.append("numeric_parameter")

    # --- fix_hint perekond: lipud on esmane signaal, diff on taiend ---
    if flags & {"coordination_scope_changed", "coordination_scope_unresolved"}:
        fix_hint = "coordination_scope"
    elif "action_truncated" in flags or "action_content" in missing \
            or "action_root_mismatch" in flags \
            or "action_predicate_missing" in flags:
        fix_hint = "action_incomplete"
    elif "condition" in missing or flags & {"condition_missing",
                                            "condition_operator_changed"}:
        fix_hint = "condition_missing"
    elif "else_branch" in missing:
        fix_hint = "else_missing"
    elif flags & {"modal_force_risk", "ambiguous_normative_trigger",
                  "normative_trigger_absent"} or "modal" in missing:
        fix_hint = "modal_force"
    elif "agent_missing_risk" in flags:
        fix_hint = "agent_missing"
    elif "restrictive_modifier_changed" in flags:
        fix_hint = "restrictive_modifier"
    elif "numeric_parameter" in missing:
        fix_hint = "numeric_parameter"
    elif flags & {"deterministic_acceptance_rejected",
                  "deterministic_acceptance_review"}:
        fix_hint = "acceptance_only"  # diff ei leidnud puudujakke
    else:
        fix_hint = "other"
    detail = {
        "llm_has_condition": bool(llm and llm["cond"]),
        "llm_has_else": bool(llm and llm["else"]),
        "llm_parsed": llm is not None,
    }
    return missing, fix_hint, detail


def main():
    rows = []
    with open(INPUT, encoding="utf-8") as f:
        for line in f:
            rows.append(json.loads(line))

    stats = Counter()
    fix_counter = Counter()
    fixable_total = 0
    with open(OUT, "w", encoding="utf-8") as out:
        for r in rows:
            if r.get("trust_status") != "trustable":
                r["missing_components"] = []
                r["fix_hint"] = None
                stats[r.get("trust_status") or "unknown"] += 1
                out.write(json.dumps(r, ensure_ascii=False) + "\n")
                continue
            fixable_total += 1
            missing, fix_hint, detail = annotate(r)
            r["missing_components"] = missing
            r["fix_hint"] = fix_hint
            r["diff_detail"] = detail
            fix_counter[fix_hint] += 1
            out.write(json.dumps(r, ensure_ascii=False) + "\n")

    print(f"kirjeid kokku: {len(rows)}")
    print(f"parandatavate baas (trustable paired): {fixable_total}")
    print("--- fix_hint klastrid (parandatavate baas) ---")
    for h, n in fix_counter.most_common():
        print(f"  {h}: {n} ({100 * n / max(fixable_total, 1):.1f}%)")
    print("--- mitte-parandatavad ---")
    for k, n in stats.most_common():
        print(f"  {k}: {n}")


if __name__ == "__main__":
    main()
