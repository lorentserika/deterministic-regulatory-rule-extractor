#!/usr/bin/env python3
"""
precision_check.py — hindab, kas LLM-i 'lisareeglid' (llm_only, struktuurne osa,
kus passage'is pole deontilist modaali) on PÄRIS kohustused või üle-ekstraktsioon.

Klassifitseerib iga llm_best_rule deterministlike signaalide järgi kategooriatesse
ja annab sildistatud valimi käsitsi kontrolliks. NB: heuristiline hinnang, mitte
gold-standard — valim on kalibreerimiseks.
"""

import re
import pandas as pd

import rule_extractor as de

COMPARISON_XLSX = "prolog_out/deontic_extract/methodology_comparison_v2.xlsx"
SAMPLE_OUT = "prolog_out/deontic_extract/llm_only_precision_sample.xlsx"

# Päris deontiline kohustus/keeld/luba (modaaliga või modaalita)
GENUINE = re.compile(
    r"\b(must|shall|may not|required to|is required|are required|requires|"
    r"prohibited|forbidden|is obligated|obligation|mandatory|responsible for|"
    r"no person|it is unlawful|failure to|subject to penalt|enforce|"
    r"shall not|comply with|complies with)\b", re.IGNORECASE)

# Navigatsioon / info / abitekst (POLE reegel)
NAV = re.compile(
    r"\b(consult|see the|refer to|for more information|contact|visit|"
    r"resources?|publication|web ?page|website|learn more|available at|"
    r"download|click|page\b|guidance and resources|more details)\b", re.IGNORECASE)

# Episteemiline / kirjeldav / teaduslik (POLE reegel)
DESCRIPTIVE = re.compile(
    r"\b(may be needed|might be|can be|may occur|may result|may cause|may lead|"
    r"help ensure|helps?|is optimized|are developed|reflects|indicates|"
    r"describes|represents|consists|is associated|contributes to|"
    r"is exported|emphasize)\b", re.IGNORECASE)

# Nõuandev / soovituslik (nõrk; pole range kohustus)
ADVISORY = re.compile(
    r"\b(consider|explore|recommend|encourage|may want|are encouraged|"
    r"is encouraged|best practice|tips?\b)\b", re.IGNORECASE)

# Lehe-mööbel passage'is (peaaegu kindlalt mitte-reegel)
BOILERPLATE = re.compile(r"(URL:|TITLE:|Last updated on|BASE_DOMAIN:)", re.IGNORECASE)


def classify(rule_text, passage):
    r = str(rule_text)
    p = str(passage)
    # prioriteet: genuine võidab kõik (kui on selge kohustus-marker)
    if GENUINE.search(r):
        return "1_PÄRIS_kohustus"
    if BOILERPLATE.search(p):
        return "2_navigatsioon"  # lehe-mööbel -> info
    if NAV.search(r):
        return "2_navigatsioon"
    if DESCRIPTIVE.search(r):
        return "3_kirjeldav_episteemiline"
    if ADVISORY.search(r):
        return "4_nõuandev"
    return "5_määramata"


def main():
    df = pd.read_excel(COMPARISON_XLSX)
    lo = df[df["llm_only"].fillna(False).astype(bool)].copy()
    lo["has_modal"] = lo["llm_best_passage"].fillna("").astype(str).apply(
        lambda t: bool(de.DEONTIC_RE.search(t)))
    struct = lo[~lo["has_modal"]].copy()
    n = len(struct)

    struct["kat"] = [classify(r, p) for r, p in
                     zip(struct["llm_best_rule"], struct["llm_best_passage"])]

    print("=" * 64)
    print(f"LLM-i STRUKTUURSED 'lisareeglid' (llm_only, modaalita): {n:,}")
    print("=" * 64)
    vc = struct["kat"].value_counts().sort_index()
    for k, c in vc.items():
        print(f"  {k:28s}: {c:>6,} ({100*c/n:4.1f}%)")
    genuine = int(vc.get("1_PÄRIS_kohustus", 0))
    print("-" * 64)
    print(f"  PÄRIS reegleid (hinnang):    {genuine:,} ({100*genuine/n:.1f}%)")
    print(f"  ÜLE-EKSTRAKTSIOON (hinnang): {n-genuine:,} ({100*(n-genuine)/n:.1f}%)")

    # boilerplate eraldi
    bp = struct["llm_best_passage"].fillna("").astype(str).apply(
        lambda t: bool(BOILERPLATE.search(t))).sum()
    print(f"\n  Passage'is lehe-mööbel (URL/TITLE/Last updated): {bp:,} ({100*bp/n:.1f}%)")

    # sildistatud valim käsitsi kontrolliks (igast kategooriast)
    parts = []
    for k in vc.index:
        sub = struct[struct["kat"] == k]
        parts.append(sub.sample(min(6, len(sub)), random_state=42))
    sample = pd.concat(parts)[
        ["kat", "llm_best_rule", "llm_best_passage", "llm_best_source"]]
    sample.to_excel(SAMPLE_OUT, index=False)
    print(f"\n  Sildistatud valim käsitsi kontrolliks: {SAMPLE_OUT}")
    print(f"  ({len(sample)} rida, ~6 igast kategooriast — kontrolli, kas sildid klapivad)")


if __name__ == "__main__":
    main()
