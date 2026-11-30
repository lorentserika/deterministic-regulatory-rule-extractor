# -*- coding: utf-8 -*-
"""Retsensendi C3: Nemotroni abstentioni (NULL fixed_rule) moju kvantifitseerimine.
Andmed: out_verify/cf_verify_cache.jsonl (Nemotron verify-fix, 37 647 parse_ok)
        out_verify/all_measures_1809_coverage_guarded_v2_20260925.xlsx (auditi valim, 1 809)
Leiab NULL-taastatud reeglid, uhendab auditi verdiktitega, valjund JSON-iks.
"""
import json
import pandas as pd

CACHE = "out_verify/cf_verify_cache.jsonl"
AUDIT = "out_verify/all_measures_1809_coverage_guarded_v2_20260925.xlsx"
OUT = "out_verify/abstention_impact_20260928.json"

null_ids = set()
n_null = n_sem_flag = n_struct_flag = 0
with open(CACHE, encoding="utf-8") as f:
    for line in f:
        try:
            rec = json.loads(line)
        except Exception:
            continue
        r = rec.get("result", {})
        if not r.get("_parse_ok"):
            continue
        fr = r.get("fixed_rule", None)
        if fr is None or (isinstance(fr, str) and not fr.strip()):
            n_null += 1
            null_ids.add(rec["rule_id"])
            n_sem_flag += r.get("semantic_ok") is False
            n_struct_flag += r.get("structure_ok") is False

df = pd.read_excel(AUDIT, sheet_name="Read_1809")
df["abstained"] = df.rule_id.isin(null_ids)
judges = ["grok", "sonnet", "glm"]
df["maj_notok"] = df[judges].notna().sum(axis=1) >= 2
df["all3_notok"] = df[judges].notna().all(axis=1)

sub, rest = df[df.abstained], df[~df.abstained]
res = {
    "null_restored_population": n_null,
    "null_with_semantic_flag": n_sem_flag,
    "null_with_structure_flag": n_struct_flag,
    "audit_sample_abstained": int(df.abstained.sum()),
    "per_judge_notok_pct": {
        j: {"abstained": round(sub[j].notna().mean() * 100, 1),
            "others": round(rest[j].notna().mean() * 100, 1)} for j in judges},
    "majority_notok_pct": {"abstained": round(sub.maj_notok.mean() * 100, 1),
                           "others": round(rest.maj_notok.mean() * 100, 1)},
    "unanimous_notok_pct": {"abstained": round(sub.all3_notok.mean() * 100, 1),
                            "others": round(rest.all3_notok.mean() * 100, 1)},
    "estimated_delivered_notok_majority": round(n_null * sub.maj_notok.mean()),
    "estimated_delivered_notok_unanimous": round(n_null * sub.all3_notok.mean()),
    "estimated_valid_rules_saved_by_restore": round(n_null * (1 - sub.maj_notok.mean())),
}
with open(OUT, "w", encoding="utf-8") as f:
    json.dump(res, f, ensure_ascii=False, indent=2)
print(json.dumps(res, ensure_ascii=False, indent=2))
