#!/usr/bin/env python3
"""
classify_llm_only.py — mõõda deterministliku ekstraktori RECALL-LÜNK.

Konteks: LLM-pipeline (PassA, make_manifest.py) sihib OTSUSTUSREEGLEID
'IF <situatsioon> THEN <tegevus> ELSE <fallback>' — MITTE ainult deontilisi norme.
deontic_extractor püüab ainult deontilist alamhulka. Küsimus: kui suur osa
'llm_only' reeglitest (mida deontic EI leidnud) on PÄRIS otsustusreeglid (=
tegelik lünk), vs navigatsiooni-/kirjeldus-müra (= LLM üle-ekstraktsioon)?

Klassid (llm_best_rule THEN-osa põhjal):
  operational  — päris tegevus situatsioonil (call 911, report spill, comply, screen)
  nav_info     — 'IF you want info THEN consult/read <page>' (navigatsioon, müra)
  descriptive  — THEN on seisund/definitsioon ('the RAP is a modified version') (üle-ekstr.)
  fragment     — liiga lühike / verbita

Rist `llm_best_passage` signaaliga (kas allikas sisaldab IF/WHEN/MUST...):
  operational + signaal  = PÕHJENDATUD lünk (deterministlik PEAKS suutma)
  operational - signaal  = implitsiitne / võimalik LLM-inference

Sisend:  prolog_out/deontic_extract/methodology_comparison_v2.xlsx (veerg llm_best_rule)
Väljund: prolog_out/deontic_extract/llm_only_classified.xlsx + konsooli kokkuvõte
"""

import sys
import re
from functools import lru_cache
from pathlib import Path

import pandas as pd
import spacy

sys.stdout.reconfigure(encoding="utf-8")

COMPARISON_XLSX = "prolog_out/deontic_extract/methodology_comparison_v2.xlsx"
OUTPUT_XLSX = "prolog_out/deontic_extract/llm_only_classified.xlsx"

print("[classify] Loading spaCy en_core_web_sm...")
nlp = spacy.load("en_core_web_sm", disable=["ner"])

# Kopulaarsed/statiivsed juurverbid -> THEN kirjeldab seisundit, mitte tegevust
STATIVE = {
    "be", "become", "remain", "seem", "appear", "mean", "refer", "consist",
    "include", "comprise", "describe", "represent", "constitute", "enable",
    "involve", "exist", "come", "reflect", "indicate", "depend", "concern",
}
# Navigatsiooni-/info-tegevusverbid (THEN = 'mine loe lehte', mitte opereeritav)
NAV_VERBS = {
    "consult", "read", "see", "visit", "find", "discover", "register", "explore",
    "contact", "download", "subscribe", "browse", "access", "learn", "review",
    "watch", "view", "refer", "navigate", "search",
}
NAV_OBJ = re.compile(
    r"\b(page|site|website|web|resource|news|release|webinar|booklet|guide|"
    r"document|link|more|section|list|tool|calculator|map|portal|hotline|"
    r"brochure|factsheet|fact sheet|memorandum|index|topics?|directory)\b", re.I)
# IF-osa = info-soov ('you want to learn/know X')
WANT_INFO = re.compile(
    r"\byou (?:want|need|wish|would like|are looking|are interested|seek)\b.*\b"
    r"(?:information|info|learn|know|find|more about|details|guidance|understand)\b",
    re.I)
# Allika-passage normatiivne/tingimuslik signaal
PASSAGE_SIGNAL = re.compile(
    r"\b(must|shall|should|may|require[sd]?|prohibit(?:ed|s)?|do not|never|"
    r"always|immediately|if|when|unless|whenever|need to|have to|has to)\b", re.I)


def split_rule(rule):
    """Tükelda 'IF .. THEN .. ELSE ..' -> (if, then, else)."""
    s = str(rule)
    m = re.search(r"\bIF\b(.*?)\bTHEN\b(.*?)(?:\bELSE\b(.*))?$", s, re.I | re.S)
    if not m:
        return ("", s.strip(), "")
    return (m.group(1).strip(), m.group(2).strip(), (m.group(3) or "").strip())


@lru_cache(maxsize=60000)
def _then_action(then):
    """THEN juhtiv tegevus: ('modal'|'imp'|'verb'|'stative'|'none', lemma)."""
    doc = nlp(then[:200])
    if any(t.tag_ == "MD" for t in doc):
        return ("modal", "")
    root = next((t for t in doc if t.dep_ == "ROOT"), None)
    cand = root if (root is not None and root.pos_ in ("VERB", "AUX")) else \
        next((t for t in doc if t.pos_ == "VERB"), None)
    if cand is None:
        return ("none", "")
    lemma = cand.lemma_.lower()
    if cand.tag_ == "VB":                       # imperatiiv ('call', 'be prepared')
        return ("imp", lemma)
    if lemma in STATIVE:                         # kopulaarne/statiivne seisund
        return ("stative", lemma)
    return ("verb", lemma)                       # finiitne tegevusverb (agentiga)


@lru_cache(maxsize=60000)
def classify(rule):
    iff, then, _els = split_rule(rule)
    if len(then) < 3:
        return "fragment"
    kind, lemma = _then_action(then)
    # NAV/INFO esmane: info-soov VÕI nav-verb + info-objekt
    if WANT_INFO.search(iff) or (lemma in NAV_VERBS and NAV_OBJ.search(then)):
        return "nav_info"
    if kind in ("modal", "imp", "verb"):
        return "operational"
    return "descriptive"                        # stative / none


def main():
    print(f"[classify] Loading {COMPARISON_XLSX}...")
    df = pd.read_excel(COMPARISON_XLSX)
    lo = df[(df["llm_only"] == True) & df["llm_best_rule"].notna()].copy()  # noqa: E712
    u = lo.drop_duplicates(subset=["llm_best_rule"]).copy()
    print(f"[classify] llm_only ridu: {len(lo)} | unikaalseid reegleid: {len(u)}")

    u["cls"] = u["llm_best_rule"].apply(classify)
    u["has_else"] = u["llm_best_rule"].astype(str).str.contains(r"\bELSE\b", case=False)
    u["passage_signal"] = u["llm_best_passage"].fillna("").astype(str).apply(
        lambda p: bool(PASSAGE_SIGNAL.search(p)))

    n = len(u)
    print("\n=== KLASSIFIKATSIOON (unikaalsed llm_only reeglid) ===")
    for k, v in u["cls"].value_counts().items():
        print(f"  {k:12} {v:6}  ({100*v/n:4.1f}%)")

    op = u[u["cls"] == "operational"]
    print("\n=== OPERATIONAL jaotus passage-signaali järgi ===")
    g = int(op["passage_signal"].sum())
    print(f"  põhjendatud (passage signaaliga) : {g:6}  <- PÄRIS recall-lünk")
    print(f"  signaalita (implitsiitne/halluts.): {len(op)-g:6}")
    print(f"  ELSE-klausliga operational       : {int(op['has_else'].sum())}")

    # Näidised
    for cat in ["operational", "nav_info", "descriptive"]:
        print(f"\n--- {cat} näidised ---")
        for v in u[u["cls"] == cat]["llm_best_rule"].head(6):
            print("   ", str(v)[:110])

    keep = [c for c in ["llm_best_rule", "cls", "passage_signal", "has_else",
                        "llm_best_passage", "llm_best_source", "match_score"]
            if c in u.columns]
    Path(OUTPUT_XLSX).parent.mkdir(parents=True, exist_ok=True)
    u[keep].to_excel(OUTPUT_XLSX, index=False)
    print(f"\n[classify] Saved {OUTPUT_XLSX} ({len(u)} rida)")


if __name__ == "__main__":
    main()
