# -*- coding: utf-8 -*-
"""Agregeerib Sonnet-68 ja Grok/GLM-134 läbivaatused hindajate kaupa:
Grok-170 (grok_hc ∧ ¬meie) ja GLM-57 (glm_hc ∧ ¬meie) verdiktide jaotused Tabeli 10 jaoks."""
import json
from collections import Counter

S68 = json.load(open("out_verify/sonnet68_minu_labivaatus_20260925.json", encoding="utf-8"))
G134 = json.load(open("out_verify/grok_glm134_minu_labivaatus_20260926.json", encoding="utf-8"))

grok_rows = [r for r in S68 if r["grok_hc"]] + [r for r in G134 if "G" in r["muster"]]
glm_rows = [r for r in S68 if r["glm_hc"]] + [r for r in G134 if "L" in r["muster"]]

def summ(rows, name):
    c = Counter(r["verdict"] for r in rows)
    n = len(rows)
    k, e, h = c.get("kaetud", 0), c.get("ebaselge", 0), c.get("hallutsioon", 0)
    print(f"{name}: kokku {n} | kaetud {k} ({100*k/n:.1f}%) | ebaselge {e} ({100*e/n:.1f}%) | hallutsioon {h} ({100*h/n:.1f}%)")
    return {"hulk": name, "kokku": n, "kaetud": k, "ebaselge": e, "hallutsioon": h,
            "kaetud_pct": round(100*k/n, 1), "ebaselge_pct": round(100*e/n, 1), "hallutsioon_pct": round(100*h/n, 1)}

out = [
    summ(grok_rows, "ainult-Grok hc (n=170)"),
    summ(glm_rows, "ainult-GLM hc (n=57)"),
    summ(S68, "ainult-Sonnet hc (n=68)"),
]
json.dump(out, open("out_verify/tabel10_hindajate_verdiktid_20260926.json", "w", encoding="utf-8"),
          ensure_ascii=False, indent=1)

print("\nKontroll (disjunktne jaotus, peab olema G:105 S:17 L:13 GS:23 GL:16 SL:2 GSL:26):")
s68_ids = {r["rule_id"] for r in S68}
print("  S68 hulgas grok_hc:", sum(1 for r in S68 if r["grok_hc"]), "| glm_hc:", sum(1 for r in S68 if r["glm_hc"]))
print("  G134 mustrid:", dict(Counter(r["muster"] for r in G134)))
print("\nHallutsioon-verdiktid hindajate kaupa:")
for name, rows in (("Grok", grok_rows), ("GLM", glm_rows)):
    hs = [r["rule_id"] for r in rows if r["verdict"] == "hallutsioon"]
    print(f"  {name}: {len(hs)} — {hs}")
