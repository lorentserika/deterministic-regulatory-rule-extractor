# -*- coding: utf-8 -*-
"""Sonnet ablatsiooni flip-analyys: orig (Pass B) vs fixed verdiktid paarikaupa.

- 2x2 + McNemari t2pne test
- veaklassi nihe (error laundering: kas hallucinated_content osakaal t6useb?)
- det-linkage ristsoel (flip x det-kategooria yleminek; det+ flip = kinnitatud)
- r2hmad (changed_328 vs unflagged_rewritten_74) ja trunc-tundlikkus
"""
import json, sys, math
from collections import Counter

sys.stdout.reconfigure(encoding="utf-8")
ABL = "out_verify/ablation_328_20260926"

orig = {r["rule_id"]: r for r in
        (json.loads(l) for l in open(f"{ABL}/sonnet_orig.jsonl", encoding="utf-8"))}
inp = {r["rule_id"]: r for r in
       (json.loads(l) for l in open(f"{ABL}/ablation_input.jsonl", encoding="utf-8"))}
det = {}
for l in open(f"{ABL}/det_linkage_ablation_20260926.jsonl", encoding="utf-8"):
    r = json.loads(l)
    det.setdefault(r["rule_id"], {})[r["version"]] = r

ids = sorted(set(orig) & set(inp) & set(det))
assert len(ids) == 402, len(ids)


def dcat(rid, v):
    t = det[rid][v]["linkage_type"]
    return "missing" if t.startswith("evidence_missing") else ("none" if t.startswith("no_") else "linked")


def vpair(rid):
    o = orig[rid].get("sonnet46_orig_verdict")
    f = str(inp[rid].get("sonnet_verdict_fixed") or "").lower()
    return o, f


# --- 2x2 + McNemar ----------------------------------------------------------
c = Counter(vpair(r) for r in ids)
b = c[("not_ok", "ok")]   # parandus
d = c[("ok", "not_ok")]   # regressioon
n = b + d
tail = sum(math.comb(n, k) for k in range(max(b, d), n + 1)) / 2 ** n
p_mcnemar = min(1.0, 2 * tail)

print("=" * 76)
print("SONNET 4.6 ABLATSIOON: orig (Pass B) vs fixed (Nemotroni j2rel), n=402")
print("=" * 76)
print("\n[1] Verdikti 2x2 (orig rida x fixed veerg)")
print(f"              fixed ok   fixed not_ok")
print(f"  orig ok     {c[('ok','ok')]:8d}   {c[('ok','not_ok')]:12d}")
print(f"  orig not_ok {c[('not_ok','ok')]:8d}   {c[('not_ok','not_ok')]:12d}")
ok_o = c[('ok', 'ok')] + c[('ok', 'not_ok')]
ok_f = c[('ok', 'ok')] + c[('not_ok', 'ok')]
print(f"\n  orig not_ok  {402 - ok_o} ({(402 - ok_o) / 402:.1%})  ->  fixed not_ok {402 - ok_f} ({(402 - ok_f) / 402:.1%})")
print(f"  flipid: not_ok->ok {b} ({b / 402:.1%}), ok->not_ok {d} ({d / 402:.1%}), neto {b - d:+d}")
print(f"  McNemar t2pne: b={b}, d={d}, p={p_mcnemar:.4f} {'*** oluline' if p_mcnemar < 0.05 else '(m6ju ei ole statistiliselt oluline)'}")

# --- veaklassi nihe ---------------------------------------------------------
def issues_of(side, rid):
    if side == "orig":
        return orig[rid].get("sonnet46_orig_issues") or []
    raw = inp[rid].get("sonnet_issues_fixed")
    if isinstance(raw, list):
        return raw
    return [t.strip() for t in str(raw or "").split(";") if t.strip()]

print("\n[2] VEEKLASSI nihe (issue-tagid, mitu reegli kohta v6ib olla)")
for side in ("orig", "fixed"):
    cnt = Counter()
    n_nok = 0
    for r in ids:
        v = orig[r].get("sonnet46_orig_verdict") if side == "orig" else str(inp[r].get("sonnet_verdict_fixed") or "").lower()
        if v == "not_ok":
            n_nok += 1
            cnt.update(issues_of(side, r))
    top = ", ".join(f"{k} {v}" for k, v in cnt.most_common(8))
    hc = cnt.get("hallucinated_content", 0)
    print(f"  {side:5s} not_ok={n_nok}: {top}")
    print(f"        hallucinated_content: {hc} ({hc / n_nok:.1%} not_ok-ist)")

# --- det ristsoel -------------------------------------------------------------
print("\n[3] DET-linkage rists6el flip-kategooriates")
hdr = ["flip", "n", "det missing->linked", "det linked->missing", "det muutumatu", "det muu"]
print("  " + " | ".join(hdr))
adj_rows = []
for fname, pred in [("not_ok->ok (parandus)", lambda o, f: o == "not_ok" and f == "ok"),
                    ("ok->not_ok (regress.)", lambda o, f: o == "ok" and f == "not_ok"),
                    ("samaks j22nud", lambda o, f: o == f)]:
    rids = [r for r in ids if pred(*vpair(r))]
    ml = sum(1 for r in rids if dcat(r, "orig") == "missing" and dcat(r, "fixed") == "linked")
    lm = sum(1 for r in rids if dcat(r, "orig") == "linked" and dcat(r, "fixed") == "missing")
    same = sum(1 for r in rids if dcat(r, "orig") == dcat(r, "fixed"))
    muu = len(rids) - ml - lm - same
    print(f"  {fname:22s} | {len(rids):3d} | {ml:20d} | {lm:20d} | {same:13d} | {muu}")
    if fname.startswith(("not_ok", "ok")):
        adj_rows += rids

# --- kohtulahenduse kandidaadid ---------------------------------------------
print("\n[4] KINNITAMIST vajavad flipid (det EI kinnita flip-suunda)")
kinnitatud = vajab = 0
vajab_list = []
for r in ids:
    o, f = vpair(r)
    if o == f or o not in {"ok", "not_ok"} or f not in {"ok", "not_ok"}:
        continue
    do, df = dcat(r, "orig"), dcat(r, "fixed")
    # det kinnitab parandust, kui missing->linked; kinnitab regressiooni, kui linked->missing
    det_kinnitab = (o == "not_ok" and do == "missing" and df == "linked") or \
                   (o == "ok" and do == "linked" and df == "missing")
    if det_kinnitab:
        kinnitatud += 1
    else:
        vajab += 1
        vajab_list.append(r)
print(f"  flipid kokku: {kinnitatud + vajab}; det+ kinnitatud automaatselt: {kinnitatud}; inim-kohtulahendus: {vajab}")
with open(f"{ABL}/sonnet_flip_adjudication_20260927.jsonl", "w", encoding="utf-8") as fh:
    for r in vajab_list:
        o, f = vpair(r)
        rec = {"rule_id": r, "flip": f"{o}->{f}",
               "det_orig": dcat(r, "orig"), "det_fixed": dcat(r, "fixed"),
               "group": inp[r].get("group"), "trunc": bool(inp[r].get("segment_truncated")),
               "reason_orig": orig[r].get("sonnet46_orig_reason", ""),
               "reason_fixed": str(inp[r].get("sonnet_reason_fixed", ""))[:300]}
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
print(f"  -> {ABL}/sonnet_flip_adjudication_20260927.jsonl ({len(vajab_list)} rida)")

# --- r2hmad ja trunc ----------------------------------------------------------
print("\n[5] RÜHMAD ja trunc-tundlikkus")
for nimi, rids in [("changed_328", [r for r in ids if inp[r]["group"] == "changed_328"]),
                   ("unflagged_74", [r for r in ids if inp[r]["group"] != "changed_328"]),
                   ("trunc (n=41)", [r for r in ids if inp[r].get("segment_truncated")]),
                   ("t2is (n=361)", [r for r in ids if not inp[r].get("segment_truncated")])]:
    nn = len(rids)
    bb = sum(1 for r in rids if vpair(r) == ("not_ok", "ok"))
    dd = sum(1 for r in rids if vpair(r) == ("ok", "not_ok"))
    nok_o = sum(1 for r in rids if vpair(r)[0] == "not_ok")
    nok_f = sum(1 for r in rids if vpair(r)[1] == "not_ok")
    print(f"  {nimi:14s} (n={nn:3d}): not_ok {nok_o / nn:.1%} -> {nok_f / nn:.1%}; "
          f"parandas {bb}, halvenes {dd}, neto {bb - dd:+d}")
