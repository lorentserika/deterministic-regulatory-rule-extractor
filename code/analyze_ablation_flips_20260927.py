# -*- coding: utf-8 -*-
"""Ablatsiooni flip-analyys mis tahes hindajale (sonnet|glm|grok), n=402.

Sama meetodika mis analyze_ablation_sonnet_flips_20260927.py:
2x2 + McNemar, veaklassi nihe, det-ristsoel, kohtulahenduse kandidaadid,
r2hmad + trunc. Kasutus:
    python analyze_ablation_flips_20260927.py sonnet
    python analyze_ablation_flips_20260927.py glm
"""
import json, sys, math
from collections import Counter

sys.stdout.reconfigure(encoding="utf-8")
ABL = "out_verify/ablation_328_20260926"

JUDGES = {
    "sonnet": ("sonnet_orig.jsonl", "sonnet46_orig_", "sonnet_verdict_fixed", "sonnet_issues_fixed"),
    "glm": ("glm_orig.jsonl", "glm53flash_orig_", "glm_verdict_fixed", "glm_issues_fixed"),
    "grok": ("grok_orig.jsonl", "grok420nr_orig_", "grok_verdict_fixed", "grok_issues_fixed"),
}
judge = sys.argv[1].lower()
if judge not in JUDGES:
    raise SystemExit(f"Tundmatu hindaja '{judge}'; vali {list(JUDGES)}")
orig_file, OP, FX_V, FX_I = JUDGES[judge]

orig = {r["rule_id"]: r for r in
        (json.loads(l) for l in open(f"{ABL}/{orig_file}", encoding="utf-8"))}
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
    return orig[rid].get(OP + "verdict"), str(inp[rid].get(FX_V) or "").lower()


c = Counter(vpair(r) for r in ids)
b = c[("not_ok", "ok")]
d = c[("ok", "not_ok")]
n = b + d
tail = sum(math.comb(n, k) for k in range(max(b, d), n + 1)) / 2 ** n
p_mc = min(1.0, 2 * tail)

print("=" * 76)
print(f"{judge.upper()} ABLATSIOON: orig (Pass B) vs fixed (Nemotroni j2rel), n=402")
print("=" * 76)
print("\n[1] Verdikti 2x2 (orig rida x fixed veerg)")
print(f"              fixed ok   fixed not_ok")
print(f"  orig ok     {c[('ok','ok')]:8d}   {c[('ok','not_ok')]:12d}")
print(f"  orig not_ok {c[('not_ok','ok')]:8d}   {c[('not_ok','not_ok')]:12d}")
ok_o = c[('ok', 'ok')] + c[('ok', 'not_ok')]
ok_f = c[('ok', 'ok')] + c[('not_ok', 'ok')]
print(f"\n  orig not_ok  {402 - ok_o} ({(402 - ok_o) / 402:.1%})  ->  fixed not_ok {402 - ok_f} ({(402 - ok_f) / 402:.1%})")
print(f"  flipid: not_ok->ok {b} ({b / 402:.1%}), ok->not_ok {d} ({d / 402:.1%}), neto {b - d:+d}")
print(f"  McNemar t2pne: b={b}, d={d}, p={p_mc:.4f} {'*** oluline' if p_mc < 0.05 else '(ei ole oluline)'}")


def issues_of(side, rid):
    if side == "orig":
        return orig[rid].get(OP + "issues") or []
    raw = inp[rid].get(FX_I)
    if isinstance(raw, list):
        return raw
    return [t.strip() for t in str(raw or "").split(";") if t.strip()]


print("\n[2] VEEKLASSI nihe")
for side in ("orig", "fixed"):
    cnt = Counter()
    n_nok = 0
    for r in ids:
        v = orig[r].get(OP + "verdict") if side == "orig" else str(inp[r].get(FX_V) or "").lower()
        if v == "not_ok":
            n_nok += 1
            cnt.update(issues_of(side, r))
    top = ", ".join(f"{k} {v}" for k, v in cnt.most_common(8))
    hc = cnt.get("hallucinated_content", 0)
    print(f"  {side:5s} not_ok={n_nok}: {top}")
    print(f"        hallucinated_content: {hc} ({hc / n_nok:.1%} not_ok-ist)")

print("\n[3] DET rists6el flip-kategooriates")
for fname, pred in [("not_ok->ok (parandus)", lambda o, f: o == "not_ok" and f == "ok"),
                    ("ok->not_ok (regress.)", lambda o, f: o == "ok" and f == "not_ok"),
                    ("samaks j22nud", lambda o, f: o == f)]:
    rids = [r for r in ids if pred(*vpair(r))]
    ml = sum(1 for r in rids if dcat(r, "orig") == "missing" and dcat(r, "fixed") == "linked")
    lm = sum(1 for r in rids if dcat(r, "orig") == "linked" and dcat(r, "fixed") == "missing")
    same = sum(1 for r in rids if dcat(r, "orig") == dcat(r, "fixed"))
    print(f"  {fname:22s} n={len(rids):3d} | det missing->linked {ml} | linked->missing {lm} | muutumatu {same}")

print("\n[4] KINNITAMIST vajavad flipid")
kinnitatud = 0
vajab = []
for r in ids:
    o, f = vpair(r)
    if o == f or o not in {"ok", "not_ok"} or f not in {"ok", "not_ok"}:
        continue
    do, df = dcat(r, "orig"), dcat(r, "fixed")
    if (o == "not_ok" and do == "missing" and df == "linked") or \
       (o == "ok" and do == "linked" and df == "missing"):
        kinnitatud += 1
    else:
        vajab.append(r)
print(f"  flipid kokku: {kinnitatud + len(vajab)}; det+ kinnitatud: {kinnitatud}; inim-kohtulahendus: {len(vajab)}")
with open(f"{ABL}/{judge}_flip_adjudication_20260927.jsonl", "w", encoding="utf-8") as fh:
    for r in vajab:
        o, f = vpair(r)
        fh.write(json.dumps({"rule_id": r, "flip": f"{o}->{f}",
                             "det_orig": dcat(r, "orig"), "det_fixed": dcat(r, "fixed"),
                             "group": inp[r].get("group"),
                             "trunc": bool(inp[r].get("segment_truncated")),
                             "reason_orig": orig[r].get(OP + "reason", "")[:300],
                             "reason_fixed": str(inp[r].get(FX_V.replace("verdict", "reason"), ""))[:300]},
                            ensure_ascii=False) + "\n")
print(f"  -> {ABL}/{judge}_flip_adjudication_20260927.jsonl")

print("\n[5] RÜHMAD ja trunc")
for nimi, rids in [("changed_328", [r for r in ids if inp[r]["group"] == "changed_328"]),
                   ("unflagged_74", [r for r in ids if inp[r]["group"] != "changed_328"]),
                   ("trunc (n=41)", [r for r in ids if inp[r].get("segment_truncated")]),
                   ("t2is (n=361)", [r for r in ids if not inp[r].get("segment_truncated")])]:
    nn = len(rids)
    bb = sum(1 for r in rids if vpair(r) == ("not_ok", "ok"))
    dd = sum(1 for r in rids if vpair(r) == ("ok", "not_ok"))
    nok_o = sum(1 for r in rids if vpair(r)[0] == "not_ok")
    nok_f = sum(1 for r in rids if vpair(r)[1] == "not_ok")
    print(f"  {nimi:14s} (n={nn:3d}): not_ok {nok_o / nn:.1%} -> {nok_f / nn:.1%}; parandas {bb}, halvenes {dd}, neto {bb - dd:+d}")
