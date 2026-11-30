# -*- coding: utf-8 -*-
"""Mini-ablatsiooni det-seosekontrolli statistika (402 paari orig/fixed).

Kasutab k6iki det-v2lji: struktuur (conditional_marker, referral, linkage_type,
lausepaigutus), leksikaalne tugi (lex_jagu, shared_argument), semantika
(nli_best_score, linkage_nli, loc_method). Paarikaupa orig->fixed deltad,
rühmade kaupa (changed_328 vs unflagged_rewritten_74) ja trunc-jaotus.
"""
import json, sys, statistics as st
from collections import Counter

sys.stdout.reconfigure(encoding="utf-8")

ABL = "out_verify/ablation_328_20260926"
det = [json.loads(l) for l in open(f"{ABL}/det_linkage_ablation_20260926.jsonl", encoding="utf-8")]
inp = {r["rule_id"]: r for r in
       (json.loads(l) for l in open(f"{ABL}/ablation_input.jsonl", encoding="utf-8"))}

by_id = {}
for r in det:
    by_id.setdefault(r["rule_id"], {})[r["version"]] = r
ids = sorted(by_id)
assert len(ids) == 402 and all(set(v) == {"orig", "fixed"} for v in by_id.values())


def cat(t):
    if t.startswith("evidence_missing"):
        return "missing"
    if t.startswith("no_"):
        return "none"
    return "linked"


def claims_of(row, comp=None):
    cs = row.get("claims") or []
    return [c for c in cs if comp is None or c.get("component") == comp]


def mean(xs):
    xs = [x for x in xs if x is not None]
    return st.mean(xs) if xs else None


def med(xs):
    xs = [x for x in xs if x is not None]
    return st.median(xs) if xs else None


def pct(a, b):
    return f"{a}/{b} ({a / b:.1%})" if b else "–"


def fnum(x, nd=3):
    return f"{x:.{nd}f}" if x is not None else "–"


def row_stats(row):
    """Yhe rea (yhe versiooni) agregaadid."""
    cs = claims_of(row)
    cond = claims_of(row, "condition")
    act = claims_of(row, "action")
    ev = lambda cl: sum(1 for c in cl if c.get("evidence"))
    loc_idx = [c.get("loc_idx") for cl in (cond, act) for c in cl if c.get("loc_idx") is not None]
    cond_idx = {c.get("loc_idx") for c in cond if c.get("loc_idx") is not None}
    act_idx = {c.get("loc_idx") for c in act if c.get("loc_idx") is not None}
    same_sent = bool(cond_idx & act_idx) if (cond_idx and act_idx) else None
    return {
        "cat": cat(row["linkage_type"]),
        "ltype": row["linkage_type"],
        "marker": bool(row.get("conditional_marker")),
        "referral": bool(row.get("referral")),
        "linkage_nli": row.get("linkage_nli"),
        "shared_lex": bool(row.get("shared_lexical_sentence")),
        "shared_nli": bool(row.get("shared_nli_sentence")),
        "n_shared_arg": len([w for w in (row.get("shared_argument") or "").split(";") if w]),
        "n_cond": len(cond), "n_act": len(act),
        "ev_cond": (ev(cond), len(cond)),
        "ev_act": (ev(act), len(act)),
        "same_sent": same_sent,
        "m_nli": mean([c.get("nli_best_score") for c in cs]),
        "m_lex": mean([c.get("lex_jagu") for c in cs]),
        "m_nli_cond": mean([c.get("nli_best_score") for c in cond]),
        "m_nli_act": mean([c.get("nli_best_score") for c in act]),
        "m_lex_cond": mean([c.get("lex_jagu") for c in cond]),
        "m_lex_act": mean([c.get("lex_jagu") for c in act]),
        "loc_methods": Counter(c.get("loc_method") for c in cs),
    }


S = {rid: {v: row_stats(r) for v, r in d.items()} for rid, d in by_id.items()}

print("=" * 78)
print("MINI-ABLATSIOONI DET-SEOSEKONTROLL: STATISTIKA (402 reeglipaari)")
print("=" * 78)

# --- 1. Kategooriad ---------------------------------------------------------
print("\n[1] linkage_type jaotus (orig / fixed)")
lt = {v: Counter(S[r][v]["ltype"] for r in ids) for v in ("orig", "fixed")}
for t in sorted(set(lt["orig"]) | set(lt["fixed"]), key=lambda t: -lt["orig"][t]):
    print(f"  {t:28s} {lt['orig'][t]:4d} ({lt['orig'][t] / 402:5.1%})  ->  {lt['fixed'][t]:4d} ({lt['fixed'][t] / 402:5.1%})")
for v in ("orig", "fixed"):
    g = Counter(S[r][v]["cat"] for r in ids)
    print(f"  [{v}] linked {g['linked']} | missing {g['missing']} | none {g['none']}")

# --- 2. Struktuur -----------------------------------------------------------
print("\n[2] STRUKTUURSED tunnused")
for v in ("orig", "fixed"):
    n = len(ids)
    mk = sum(S[r][v]["marker"] for r in ids)
    rf = sum(S[r][v]["referral"] for r in ids)
    ss = [S[r][v]["same_sent"] for r in ids if S[r][v]["same_sent"] is not None]
    nc = mean([S[r][v]["n_cond"] for r in ids])
    na = mean([S[r][v]["n_act"] for r in ids])
    print(f"  {v:5s}: IF-THEN marker {pct(mk, n)}; referral {pct(rf, n)}; "
          f"tingimus+tegevus samas lauses {pct(sum(ss), len(ss))}; "
          f"claimsid keskmiselt: tingimus {fnum(nc, 2)}, tegevus {fnum(na, 2)}")

# --- 3. Leksikaalne tugi ----------------------------------------------------
print("\n[3] LEKSIKAALNE tugi (lex_jagu = jagatud sisus6nade ARV claimi <-> parima lause vahel)")
for v in ("orig", "fixed"):
    print(f"  {v:5s}: lex_jagu k6ik claims {fnum(mean([S[r][v]['m_lex'] for r in ids]))} "
          f"(mediaan {fnum(med([S[r][v]['m_lex'] for r in ids]))}); "
          f"tingimus {fnum(mean([S[r][v]['m_lex_cond'] for r in ids]))}, "
          f"tegevus {fnum(mean([S[r][v]['m_lex_act'] for r in ids]))}; "
          f"jagatud argumente keskmiselt {fnum(mean([S[r][v]['n_shared_arg'] for r in ids]), 1)}; "
          f"yhine leksikaalne lause {pct(sum(S[r][v]['shared_lex'] for r in ids), 402)}")

# --- 4. Semantiline tugi ----------------------------------------------------
print("\n[4] SEMANTILINE tugi (NLI entailment, 0..1)")
for v in ("orig", "fixed"):
    lm = Counter()
    for r in ids:
        lm.update(S[r][v]["loc_methods"])
    ln = [S[r][v]["linkage_nli"] for r in ids if S[r][v]["linkage_nli"] is not None]
    print(f"  {v:5s}: nli_best_score k6ik claims {fnum(mean([S[r][v]['m_nli'] for r in ids]))} "
          f"(mediaan {fnum(med([S[r][v]['m_nli'] for r in ids]))}); "
          f"tingimus {fnum(mean([S[r][v]['m_nli_cond'] for r in ids]))}, "
          f"tegevus {fnum(mean([S[r][v]['m_nli_act'] for r in ids]))}")
    print(f"        linkage_nli (k6ik read, n={len(ln)}): keskm {fnum(mean(ln))}, mediaan {fnum(med(ln))}; "
          f"yhine NLI-lause {pct(sum(S[r][v]['shared_nli'] for r in ids), 402)}; "
          f"paigutusmeetodid: {dict(lm)} (ainult 'nli', sest v2_stored={{}} peletab lexical_fallback'i paarikaupa 6igluseks)")

# --- 5. Paarikaupa deltad ---------------------------------------------------
print("\n[5] PAARIKAUPA muutused (fixed - orig)")
for key, nimi in [("m_lex", "lex_jagu"), ("m_nli", "nli_best_score"), ("n_shared_arg", "jagatud argumendid")]:
    ds = [S[r]["fixed"][key] - S[r]["orig"][key] for r in ids
          if S[r]["fixed"][key] is not None and S[r]["orig"][key] is not None]
    up = sum(1 for d in ds if d > 1e-9)
    dn = sum(1 for d in ds if d < -1e-9)
    print(f"  {nimi:20s}: keskm delta {fnum(mean(ds), +4)} (mediaan {fnum(med(ds), +4)}); "
          f"t6usis {up}, langes {dn}, samaks {len(ds) - up - dn} (n={len(ds)})")

print("\n  Evidence-flipid komponendi kaupa (claims-tase):")
for comp, key in [("tingimus", "ev_cond"), ("tegevus", "ev_act")]:
    ft = sum(1 for r in ids
             if S[r]["orig"][key][1] and S[r]["fixed"][key][1]
             and S[r]["orig"][key][0] < S[r]["orig"][key][1] and S[r]["fixed"][key][0] == S[r]["fixed"][key][1])
    print(f"    {comp}: 'osaliselt katmata -> t2ielikult kaetud' reegleid: {ft}")

print("\n  Kategooria-yleminekud (orig -> fixed):")
ct = Counter((S[r]["orig"]["cat"], S[r]["fixed"]["cat"]) for r in ids)
for (a, b), n in sorted(ct.items(), key=lambda x: -x[1]):
    print(f"    {a:8s} -> {b:8s}: {n}")

# --- 6. Ryhmade kaupa -------------------------------------------------------
print("\n[6] RÜHMADE kaupa (nemotron_flagged 328 vs unflagged_rewritten 74)")
groups = {"changed_328 (flagged)": [r for r in ids if inp[r]["group"] == "changed_328"],
          "unflagged_rewritten_74": [r for r in ids if inp[r]["group"] != "changed_328"]}
for gname, rids in groups.items():
    n = len(rids)
    row = []
    for v in ("orig", "fixed"):
        g = Counter(S[r][v]["cat"] for r in rids)
        row.append(f"{v}: linked {g['linked'] / n:.1%}, missing {g['missing'] / n:.1%}")
    ml = sum(1 for r in rids if S[r]["orig"]["cat"] == "missing" and S[r]["fixed"]["cat"] == "linked")
    lm = sum(1 for r in rids if S[r]["orig"]["cat"] == "linked" and S[r]["fixed"]["cat"] == "missing")
    print(f"  {gname:26s} (n={n}): {row[0]} | {row[1]} | missing->linked {ml} ({ml / n:.1%}), linked->missing {lm} ({lm / n:.1%})")

# --- 7. Trunc ----------------------------------------------------------------
print("\n[7] KÄRPIMISE m6ju")
for tname, rids in [("trunc (n=41)", [r for r in ids if inp[r].get("segment_truncated")]),
                    ("t2is  (n=361)", [r for r in ids if not inp[r].get("segment_truncated")])]:
    n = len(rids)
    ml = sum(1 for r in rids if S[r]["orig"]["cat"] == "missing" and S[r]["fixed"]["cat"] == "linked")
    mo = sum(1 for r in rids if S[r]["orig"]["cat"] == "missing")
    print(f"  {tname}: missing orig {pct(mo, n)}; missing->linked {ml} ({ml / n:.1%})")

# --- 8. Det x hindaja (fixed-pool) -------------------------------------------
print("\n[8] DET x LLM-HINDAJA (fixed-pool, verdiktid k6igi 402 rea kohta)")
for j in ("sonnet", "grok", "glm"):
    vv = [(S[r]["fixed"]["cat"], inp[r].get(f"{j}_verdict_fixed")) for r in ids]
    vv = [(c, v) for c, v in vv if v]
    n = len(vv)
    if not n:
        continue
    nok = sum(1 for c, v in vv if v == "not_ok")
    miss_nok = sum(1 for c, v in vv if v == "not_ok" and c == "missing")
    miss = sum(1 for c, v in vv if c == "missing")
    miss_also_nok = sum(1 for c, v in vv if c == "missing" and v == "not_ok")
    print(f"  {j:6s} (n={n}): not_ok {pct(nok, n)}; not_ok-ist det-missing {pct(miss_nok, nok)}; "
          f"det-missing-ist not_ok {pct(miss_also_nok, miss)}")

print("\n" + "=" * 78)
print("KOKKUV6TE")
print("=" * 78)
g = {v: Counter(S[r][v]["cat"] for r in ids) for v in ("orig", "fixed")}
print(f"linked: {g['orig']['linked']} ({g['orig']['linked'] / 402:.1%}) -> {g['fixed']['linked']} ({g['fixed']['linked'] / 402:.1%})  "
      f"(+{(g['fixed']['linked'] - g['orig']['linked']) / 402:.1%} pp)")
print(f"missing: {g['orig']['missing']} ({g['orig']['missing'] / 402:.1%}) -> {g['fixed']['missing']} ({g['fixed']['missing'] / 402:.1%})  "
      f"({(g['fixed']['missing'] - g['orig']['missing']) / 402:+.1%} pp)")
