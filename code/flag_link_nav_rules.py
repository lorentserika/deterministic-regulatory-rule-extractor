#!/usr/bin/env python3
"""
flag_link_nav_rules.py

Märgistab reegli-tasemel failis (`refix_results_BGE.xlsx`) need reeglid, mis on
tuletatud NAVIGATSIOONI- / LINGI- / KONTAKTILEHE tekstist, mitte regulatiivsest
sisust. Need ei tohiks reeglistikku kuuluda (vt pipeline_workflow.md alajaotus
"Link/nav-müra eemaldamine").

Klassifitseerimine toimub IGA REEGLI kohta eraldi (mitte lehe kohta), sest lehed
on tihti segatud: osa reegleid on päris, osa nav-müra.

Signaalid:
  R1 — reegli tekst on "info-directory" kujul:
       IF (you) need/want/asked about ... info/contact/chart/leadership ...
       THEN provide/contact/see ...
  R2 — reegli THEN-osa sisaldab kontakti-kataloogi: telefon, Mail code,
       mailing address, "Officer/Director ... Phone".
  P1 — best_passage on tugevalt navigatsiooniline (markerite tihedus >= lävi)
       JA reeglis puudub sisuline tegevus.

Väljund: refix_results_BGE_linkflag.xlsx (kõik read + `link_nav_flag`,
`link_nav_reason`). EI kustuta midagi — see on ülevaatamiseks.
"""

import re
import pandas as pd

BGE_XLSX = "prolog_out/semantic_refix/refix_results_BGE.xlsx"
OUTPUT_XLSX = "prolog_out/semantic_refix/refix_results_BGE_linkflag.xlsx"

# ── Reegli-teksti mustrid (navigatsioon/info-kataloog) ───────────────────
R1_INFO_REQUEST = re.compile(
    r"\bIF\b.{0,70}?\b(need|needs|want|wants|require[sd]?|requiring|looking for|"
    r"seeking|asked about|interested in|would like|searching for)\b.{0,70}?"
    r"\b(information|info|details?|contact|number|chart|leadership|assistance|"
    r"help|page|resources?|materials?|updates?|news|links?|website|portal|"
    r"directory|list of|map of)\b",
    re.IGNORECASE | re.DOTALL,
)
R1_THEN_NAV = re.compile(
    r"\bTHEN\b.{0,90}?\b(provide|contact|see|visit|refer to|go to|consult|"
    r"access|find|read more|subscribe|sign up|follow)\b.{0,90}?"
    r"\b(organization chart|org chart|leadership|Officer|Director|Phone|"
    r"mailing address|Mail code|website|web ?page|the page|the link|newsletter|"
    r"the (chart|details|information|list|directory))\b",
    re.IGNORECASE | re.DOTALL,
)
# Kontaktikataloog otse reeglis
R2_CONTACT = re.compile(
    r"(\(\d{3}\)\s?\d{3}-\d{4})|(\bMail code\b)|(\bmailing address\b)|"
    r"((Officer|Director)\b.{0,40}\bPhone\b)|(\bPhone:\s?\(?\d)",
    re.IGNORECASE | re.DOTALL,
)

# ── Passage navigatsiooni-markerid ───────────────────────────────────────
PASS_MARKERS = [
    "Mail code", "mailing address", "News Releases", "Last updated on",
    "Skip to", "Subscribe", "Sign up", "Site Map", "Privacy", "Contact Us",
    "Leadership", "Phone:", "Director:", "Officer", "Newsroom",
    "All Other", "Press Office", "Related Topics", "On this page",
]
PASS_MARKER_RE = re.compile("|".join(re.escape(m) for m in PASS_MARKERS), re.IGNORECASE)

# Sisuline normatiivne/tegevuse/ohutuse signaal reeglis.
# Kui reeglis on PÄRIS tegevus (mitte "võta ühendust"/"vaata lehte"), siis see EI
# ole nav-müra, isegi kui ELSE-osa viitab lehele. Hoiab ära valepositiivid nagu
# "IF immediate danger THEN call 911".
ACTION_RE = re.compile(
    r"\b(call 911|911|emergency|evacuate|evacuation|notify|report (a|the|to|any|"
    r"immediately)|wear|avoid|dispose|disposal|store|stored|storage|test|tested|"
    r"testing|monitor|reduce|comply|complies|complied|inspect|clean up|remove|"
    r"removal|treat|treated|treatment|measure|sample|sampled|collect|wash|seal|"
    r"sealed|ventilate|ventilation|repair|replace|shut off|turn off|do not enter|"
    r"do not use|do not drink|prohibited|must not|shall not|keep away|"
    r"label|labeled|permit|permitted|register|registration|certify|certified)\b",
    re.IGNORECASE,
)

# Reegli THEN-osa "kogu sisu = viit infole" (tugevaim müra-signaal)
THEN_POINTER_RE = re.compile(
    r"\bTHEN\b.{0,120}?\b(contact us|contact epa|ask a question|provide feedback|"
    r"report a problem|subscribe|sign up|visit (the|https?)|go to (the|https?|the "
    r"appropriate)|see (the|https?)|refer to|provide (https?|the link|the page|the "
    r"organization chart|the chart|details|information))\b",
    re.IGNORECASE | re.DOTALL,
)


def classify(rule: str, passage: str):
    """Tagastab (flag: bool, reason: str)."""
    rule = "" if pd.isna(rule) else str(rule)
    passage = "" if pd.isna(passage) else str(passage)

    has_action = bool(ACTION_RE.search(rule))
    reasons = []

    # R1 — info-päring + nav-THEN, AGA ainult kui reeglis pole päris tegevust
    r1 = bool(R1_INFO_REQUEST.search(rule)) and bool(R1_THEN_NAV.search(rule))
    if r1 and not has_action:
        reasons.append("R1:info-request->nav")

    if not r1 and not has_action:
        if R1_INFO_REQUEST.search(rule) and re.search(r"\bprovide\b", rule, re.I):
            reasons.append("R1b:info-request->provide")

    # THEN-osa on puhas viit infole/kontaktile (ka ilma info-päringuta IF-is)
    if not has_action and THEN_POINTER_RE.search(rule):
        reasons.append("R3:then-is-pointer")

    # R2 — kontaktikataloog otse reeglis (telefon, Mail code). Lubatud ka tegevusega,
    # sest puhas kontaktinumber reeglis on peaaegu alati nav-müra.
    if R2_CONTACT.search(rule):
        reasons.append("R2:contact-directory-in-rule")

    marker_hits = len(PASS_MARKER_RE.findall(passage))
    if marker_hits >= 5 and not has_action and THEN_POINTER_RE.search(rule):
        reasons.append(f"P1:nav-passage({marker_hits})+pointer")

    return (len(reasons) > 0), "; ".join(reasons)


def main():
    print(f"Loen {BGE_XLSX} ...")
    df = pd.read_excel(BGE_XLSX)
    print(f"  ridu: {len(df):,}")

    flags, reasons = [], []
    for _, row in df.iterrows():
        f, r = classify(row.get("best_rule"), row.get("best_passage"))
        flags.append(f)
        reasons.append(r)

    df["link_nav_flag"] = flags
    df["link_nav_reason"] = reasons

    n_flag = sum(flags)
    print()
    print("=" * 60)
    print(f"Märgistatud link/nav-reegleid: {n_flag:,} / {len(df):,} "
          f"({100*n_flag/len(df):.1f}%)")
    print("=" * 60)

    # Põhjuste jaotus
    from collections import Counter
    rc = Counter()
    for r in reasons:
        if r:
            for part in r.split("; "):
                rc[part.split("(")[0]] += 1
    print("Põhjuste jaotus:")
    for k, v in rc.most_common():
        print(f"  {k:30s} {v:6,}")

    # Mitut lehte (row_id) puudutab
    flagged_rows = df[df["link_nav_flag"]]["row_id"].nunique()
    print(f"\nPuudutab {flagged_rows:,} unikaalset lehte (row_id).")

    df.to_excel(OUTPUT_XLSX, index=False, engine="openpyxl")
    print(f"\nSalvestatud (märgistatud, MITTE kustutatud): {OUTPUT_XLSX}")


if __name__ == "__main__":
    main()