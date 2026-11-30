#!/usr/bin/env python3
"""
diag_recall.py — recall-diagnostika deontic_extractor jaoks.

Eesmärk: mõista, KAS ja KUS deontic-skript kaotab reegleid LLM-iga võrreldes,
et otsustada andmepõhiselt, kas coref / filtrite leevendus / modaalita-tuvastus
tasub ära. EI muuda midagi — ainult loendab.

Sektsioonid:
  1. Agendi-kvaliteet (coref'i tasuvus)
  2. Recall-lünka: LLM leidis, deontic ei — kas STRUKTUURNE (passage'is pole
     modaali → deontic ei SAAGI) või TAASTATAV (modaal on olemas → filter/bug)
  3. Filtri-kadu: instrumenteeritud valim — mis filter kõige rohkem tapab
  4. Modaalita kohustus-vihjed struktuurses lüngas (mida LLM püüab)
"""

import re
from collections import Counter

import pandas as pd

import rule_extractor as de  # taaskasutab nende regexe/konstante/nlp

DEONTIC_XLSX = "prolog_out/deontic_extract/output_rules.xlsx"
COMPARISON_XLSX = "prolog_out/deontic_extract/methodology_comparison_v2.xlsx"
MASTER_XLSX = "out/master_rules_table_clean.xlsx"

PRONOUNS = {"they", "it", "you", "we", "he", "she", "one", "i"}
DEMONSTR = ("these ", "those ", "such ", "this ", "that ")

# Modaalita kohustus-vihjed (LLM näeb, modaali-regex ei)
MODALLESS_CUES = re.compile(
    r"\b(comply with|complies with|subject to|in accordance with|"
    r"responsible for|ensure|provide|submit|maintain|report|"
    r"prohibited|required to|no person|each \w+ shall|"
    r"it is unlawful|failure to)\b",
    re.IGNORECASE,
)


def sec(title):
    print("\n" + "=" * 70)
    print(title)
    print("=" * 70)


# ── 1. AGENDI-KVALITEET ──────────────────────────────────────────────
def section_agents():
    sec("1. AGENDI-KVALITEET (coref'i tasuvus)")
    df = pd.read_excel(DEONTIC_XLSX, usecols=["agent"])
    n = len(df)
    agent = df["agent"].fillna("").astype(str).str.strip()
    empty = (agent == "").sum()
    pron = agent.str.lower().isin(PRONOUNS).sum()
    demo = agent.str.lower().str.startswith(DEMONSTR).sum()
    good = n - empty - pron - demo
    print(f"  Reegleid kokku:           {n:>7,}")
    print(f"  Agent PUUDUB:             {empty:>7,} ({100*empty/n:4.1f}%)")
    print(f"  Agent = paljas asesõna:   {pron:>7,} ({100*pron/n:4.1f}%)  <- coref VAJALIK")
    print(f"  Agent = demonstratiiv+nimi:{demo:>6,} ({100*demo/n:4.1f}%)  <- coref OSALINE")
    print(f"  Agent = korralik:         {good:>7,} ({100*good/n:4.1f}%)")
    print(f"  => coref'i max sihtmärk: {100*(pron+demo)/n:.1f}% reeglitest")


# ── 2. RECALL-LÜNKA: STRUKTUURNE vs TAASTATAV ────────────────────────
def section_gap():
    sec("2. RECALL-LÜNKA: LLM leidis, deontic EI (struktuurne vs taastatav)")
    df = pd.read_excel(COMPARISON_XLSX)
    llm_only = df[df["llm_only"].fillna(False).astype(bool)].copy()
    n = len(llm_only)
    passage = llm_only["llm_best_passage"].fillna("").astype(str)
    has_modal = passage.apply(lambda t: bool(de.DEONTIC_RE.search(t)))
    structural = (~has_modal).sum()      # modaali pole -> deontic ei SAAGI
    recoverable = has_modal.sum()        # modaal on -> filter/bug/granulaarsus
    print(f"  llm_only reegleid:        {n:>7,}  (LLM leidis, deontic ei)")
    print(f"  STRUKTUURNE lünka:        {structural:>7,} ({100*structural/n:4.1f}%)  passage'is POLE modaali")
    print(f"    -> deontic ei saagi neid leida (vajab modaalita-tuvastust)")
    print(f"  TAASTATAV lünka:          {recoverable:>7,} ({100*recoverable/n:4.1f}%)  modaal OLEMAS")
    print(f"    -> filter/bug/granulaarsus (taastatav puhastusega)")
    return llm_only[~has_modal]


# ── 3. FILTRI-KADU (instrumenteeritud valim) ─────────────────────────
def which_filter(sent_text, modal_text, action_text, agent_text=""):
    """Peegeldab de.is_noise loogikat, aga tagastab esimese tabava filtri nime
    (None = läbis). Hoia sünkroonis deontic_extractor.is_noise-ga."""
    m = modal_text.lower()
    is_perm = m in ("may", "can")
    if m == "may" and de.DATE_MAY_RE.search(sent_text):
        p = sent_text.lower().find("may")
        if p >= 0:
            a = sent_text[p+3:p+6].strip()
            if a and a[0].isdigit():
                return "1_kuu_may"
    if de.NAV_TEXT_RE.search(sent_text):
        return "2_navigatsioon"
    if len(de.NON_ENGLISH_RE.findall(sent_text)) > 3:
        return "3_mitte_inglise"
    if sent_text.rstrip().endswith("?"):
        return "4_kusimus"
    if de.TABLE_DATA_RE.search(sent_text):
        return "5_tabeliandmed"
    if not action_text or len(action_text.strip()) < de.MIN_ACTION_LENGTH:
        return "6_action_luhike"
    if len(sent_text.strip()) < de.MIN_SENTENCE_LENGTH:
        return "7_lause_luhike"
    alpha = sum(1 for c in action_text if c.isalpha())
    if alpha < len(action_text) * 0.4:
        return "8_numbrid_koodid"
    if agent_text:
        ca = agent_text.strip()
        if len(ca) < 3:
            return "9_agent_halb"
        if sum(1 for c in ca if c in "()[]{}|/\\<>@#$%^&*") / max(len(ca), 1) > 0.3:
            return "9_agent_halb"
        if ca.lower() in de._BAD_SOLE_AGENTS:
            return "9_agent_halb"
    # NB: permission-spetsiifilised filtrid (10-17, verbiloendid) on is_noise-st
    # eemaldatud — may/can episteemiline eristus käib nüüd _agent_is_animate kaudu
    # (WordNet + NER), extract_deontic_from_sentence-is, mitte is_noise-s.
    return None


def section_filters(sample_step=13):
    sec(f"3. FILTRI-KADU (valim: iga {sample_step}. rida)")
    df = pd.read_excel(MASTER_XLSX, usecols=["original"])
    sample = df.iloc[::sample_step]
    counts = Counter()
    orig_is_noise = de.is_noise

    def wrapped(sent_text, modal_text, action_text, agent_text=""):
        label = which_filter(sent_text, modal_text, action_text, agent_text)
        counts["PASSED" if label is None else label] += 1
        return orig_is_noise(sent_text, modal_text, action_text, agent_text)

    de.is_noise = wrapped
    try:
        for txt in sample["original"]:
            de.process_row(txt)
    finally:
        de.is_noise = orig_is_noise

    total = sum(counts.values())
    passed = counts.pop("PASSED", 0)
    filtered = total - passed
    print(f"  Valimi suurus:            {len(sample):,} rida")
    print(f"  Modaali-kandidaate kokku: {total:,}")
    print(f"  LÄBIS (sai reegliks):     {passed:,} ({100*passed/max(total,1):4.1f}%)")
    print(f"  FILTREERITUD:             {filtered:,} ({100*filtered/max(total,1):4.1f}%)")
    print(f"\n  Filtrid kadu järjekorras (mis tapab kõige rohkem):")
    for name, c in counts.most_common():
        print(f"    {name:24s}: {c:>6,} ({100*c/max(total,1):4.1f}% kandidaatidest)")


# ── 4. MODAALITA VIHJED STRUKTUURSES LÜNGAS ──────────────────────────
def section_modalless(structural_df):
    sec("4. STRUKTUURNE lünka: milliseid modaalita kohustusi LLM püüab")
    if structural_df is None or len(structural_df) == 0:
        print("  (struktuurseid ridu pole)")
        return
    passages = structural_df["llm_best_passage"].fillna("").astype(str)
    cue = Counter()
    for t in passages:
        for mobj in MODALLESS_CUES.finditer(t):
            cue[mobj.group(0).lower()] += 1
    n = len(structural_df)
    with_cue = passages.apply(lambda t: bool(MODALLESS_CUES.search(t))).sum()
    print(f"  Struktuurseid llm_only ridu: {n:,}")
    print(f"  ...neist tuntud modaalita-vihjega: {with_cue:,} ({100*with_cue/n:4.1f}%)")
    print(f"\n  Top modaalita-kohustuse vihjed (mida modaalita-tuvastus peaks püüdma):")
    for word, c in cue.most_common(15):
        print(f"    {word:22s}: {c:>5,}")


if __name__ == "__main__":
    section_agents()
    structural = section_gap()
    section_modalless(structural)
    section_filters()
    print("\n[diag] valmis")
