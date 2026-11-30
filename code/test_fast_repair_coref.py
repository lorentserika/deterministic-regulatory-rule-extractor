"""Kiire lause-kaupa run-on+koreferents vs vana kogu-lehe re-parse ahel.
Korrektsuse + kiiruse võrdlus. Ad-hoc regressioonitest (mitte pytest).
"""
import time
import pandas as pd
from rule_extractor import (nlp, clean_text, _repair_runons, _resolve_coref,
                             _fast_repair_and_coref)


def old_pipeline(original_text):
    text = clean_text(original_text)
    if not text or len(text) < 20:
        return None
    doc = nlp(text)
    repaired = _repair_runons(text, doc)
    if repaired != text:
        text = repaired
        doc = nlp(text)
    resolved = _resolve_coref(text, doc)
    if resolved != text:
        text = resolved
        doc = nlp(text)
    return text


def new_pipeline(original_text):
    text = clean_text(original_text)
    if not text or len(text) < 20:
        return None
    doc0 = nlp(text)
    final_doc = _fast_repair_and_coref(doc0)
    return final_doc.text


df = pd.read_excel("out_verify_v1/master_rules_table_claude_verified.xlsx",
                    engine="openpyxl", usecols=["original"])
sample = df["original"].dropna().sample(min(30, len(df)), random_state=11)

n_match = n_mismatch = n_skip = 0
mismatches = []
t_old = t_new = 0.0

for txt in sample:
    t0 = time.time()
    old_text = old_pipeline(txt)
    t1 = time.time()
    new_text = new_pipeline(txt)
    t2 = time.time()
    if old_text is None:
        n_skip += 1
        continue
    t_old += (t1 - t0)
    t_new += (t2 - t1)
    if old_text == new_text:
        n_match += 1
    else:
        n_mismatch += 1
        mismatches.append((txt[:80], old_text, new_text))

print(f"n={len(sample)} match={n_match} mismatch={n_mismatch} skip={n_skip}")
print(f"aeg vana={t_old:.1f}s uus={t_new:.1f}s (kiirendus {t_old/max(t_new,0.001):.2f}x)")
print()
if mismatches:
    print(f"=== {len(mismatches)} MITTEVASTAVUST (esimesed 10) ===")
    for src, old, new in mismatches[:10]:
        print("SRC :", src)
        # leia esimene erinev positsioon
        minlen = min(len(old or ""), len(new or ""))
        diff_pos = next((i for i in range(minlen) if old[i] != new[i]), minlen)
        print("OLD :", (old or "")[max(0, diff_pos - 60):diff_pos + 80])
        print("NEW :", (new or "")[max(0, diff_pos - 60):diff_pos + 80])
        print()
