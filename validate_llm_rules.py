#!/usr/bin/env python3
"""
Deterministlik reegli-eelfilter (v2, 03.07.2026) — LLM-reeglite valideerimine
OMA LÄHTELÕIGU vastu enne kallimat LLM-verifitseerimist (Claude).

Kontrollid on täpselt need, mida 03.07 kvaliteedianalüüs näitas LLM-verifitseerija
pimealadena (LLM-kontroll EI püüdnud neid kinni; deterministlik kontroll on
garanteeritud):
  KÕVA (det_pass=False -> Claude'ile EI saadeta, reegel märgitakse prahiks):
    - structure_missing   : pole IF ... THEN vormi
    - hallucinated_number : reeglis on arv, mida lähtelõigus pole
    - meta_deixis         : reegel viitab dokumendile ('this page', 'as stated')
    - else_ungrounded     : ELSE-haru, millel pole lõigus alust (leiutatud fallback)
    - no_signal_in_segment: lõigus pole ÜHTEGI normatiivset/operatiivset signaali
                            (sundreeglistamise klass — 87% vanast LLM-väljundist)
  PEHME (det_pass jääb True, aga kirjas det_issues veerus):
    - force_mismatch      : reegli deontiline jõud ei vasta lõigu markeritele
    - nested_structure    : >1 IF/THEN (pesastus)
    - unresolved_pronoun  : tingimus algab lahendamata asesõnaga

Sisend : out/master_rules_long.xlsx  (merge_passB_outputs.py v2 väljund)
Väljund: out/master_rules_long_validated.xlsx (+ det_pass, det_issues,
         det_else_present veerud)

Ainult regex + leksikon (deontic_lexicon) — ei spaCy-t, jookseb sekunditega.
"""
import argparse
import re
import sys
from pathlib import Path

import pandas as pd

from deontic_lexicon import (MODALS, OBLIGATION_VERBS, PROHIBITION_VERBS,
                             PERMISSION_VERBS, EXEMPTION_VERBS)

# ---------------------------------------------------------------------------
# Mustrid
# ---------------------------------------------------------------------------
STRUCTURE_RE = re.compile(r"^\s*IF\b.+?\bTHEN\b.+", re.IGNORECASE | re.DOTALL)
ELSE_RE = re.compile(r"\bELSE\b(.*)$", re.IGNORECASE | re.DOTALL)
NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")

META_DEIXIS_RE = re.compile(
    r"\b(?:this (?:page|website|site|section|document)|the page|on this page|"
    r"listed (?:above|below|here|on)|described (?:above|below|here)|"
    r"see (?:above|below)|as stated|as described|the source (?:states|says)|"
    r"in the original|the passage|the following table)\b",
    re.IGNORECASE)

# Lõigu normatiivse/operatiivse signaali klassid (lai — retsall-sõbralik):
# modaalid+perifrastilised (leksikonist), normatiivsed verbid (lemma-tüved),
# tingimus-sidesõnad, operatiivsed triggerid, tähtaja-mustrid.
_MODAL_ALTS = sorted((re.escape(m) for m in MODALS), key=len, reverse=True)
_VERB_STEMS = sorted(OBLIGATION_VERBS | PROHIBITION_VERBS
                     | PERMISSION_VERBS | EXEMPTION_VERBS)
SIGNAL_RE = re.compile(
    r"\b(?:" + "|".join(_MODAL_ALTS) + r")\b"
    r"|\b(?:" + "|".join(_VERB_STEMS) + r")\w*\b"
    r"|\b(?:if|when|whenever|unless|once|until|before|after|where|provided that|"
    r"in case of|in the event)\b"
    r"|\b(?:do not|don't|never|always|immediately|as soon as possible)\b"
    r"|\b(?:no later than|within \d+|at least \d+|prior to)\b"
    r"|\b(?:is|are) (?:mandatory|optional|compulsory|obligatory|voluntary)\b",
    re.IGNORECASE)

# ELSE aluse markerid lõigus (eksplitsiitne alternatiiv/erand)
ALT_MARKER_RE = re.compile(
    r"\b(?:otherwise|unless|except|if not|failure to|in the absence of|"
    r"instead|alternatively|if you (?:do not|don't|cannot)|else)\b",
    re.IGNORECASE)

PRONOUN_COND_RE = re.compile(r"^\s*IF\s+(?:it|they|he|she|this|these|those)\b",
                             re.IGNORECASE)

# Reegli deontilise jõu markerid -> jõud (järjekord loeb: pikemad enne)
RULE_FORCE_PATTERNS = [
    (re.compile(r"\b(?:must not|shall not|may not|is prohibited|are prohibited|"
                r"is not allowed|is not permitted|do not|never)\b", re.I), "prohibition"),
    (re.compile(r"\b(?:is not required|are not required|is exempt|are exempt|"
                r"need not|is not subject)\b", re.I), "exemption"),
    (re.compile(r"\b(?:must|shall|is required|are required|is obligated|"
                r"are obligated|has to|have to|need to|needs to)\b", re.I), "obligation"),
    (re.compile(r"\bshould\b", re.I), "recommendation"),
    (re.compile(r"\b(?:may|is allowed|are allowed|is permitted|are permitted|"
                r"is eligible|are eligible|is authorized|can)\b", re.I), "permission"),
]

# Lõigu jõu-markerid: modaalid + leksikaalsed verbid + operatiivsed triggerid
SEG_FORCE_EXTRAS = {
    "obligation": re.compile(
        r"\b(?:requir|mandat|oblig|compel|demand)\w*\b"
        r"|\b(?:always|immediately|no later than|within \d+|is mandatory|"
        r"are mandatory|ensure|make sure)\b", re.I),
    "prohibition": re.compile(
        r"\b(?:prohibit|forbid|ban(?:ned|s)?|bar(?:red|s)?|outlaw|proscrib|"
        r"disallow)\w*\b|\b(?:do not|don't|never|not allowed|not permitted)\b", re.I),
    "permission": re.compile(
        r"\b(?:permit|allow|authoriz|authoris|entitle|eligib)\w*\b|\bcan\b", re.I),
    "recommendation": re.compile(
        r"\b(?:recommend|encourag|advis|suggest)\w*\b", re.I),
    "exemption": re.compile(
        r"\b(?:exempt|excus|waiv)\w*\b|\bneed not\b|\bnot (?:required|subject)\b", re.I),
}
_STOP = set("the a an of to in on for and or is are be with that this those such "
            "as by from at it its their any all each if then else not no".split())


def _norm_nums(text: str):
    return {n.replace(",", "") for n in NUM_RE.findall(str(text))}


def _rule_forces(rule: str):
    forces, consumed = set(), str(rule)
    for pat, force in RULE_FORCE_PATTERNS:
        if pat.search(consumed):
            forces.add(force)
            consumed = pat.sub(" ", consumed)   # 'must not' ei loeks ka 'must'
    return forces


def _segment_has_force(seg: str, force: str) -> bool:
    for m, f in MODALS.items():
        if f == force and re.search(r"\b" + re.escape(m) + r"\b", seg, re.I):
            return True
    extra = SEG_FORCE_EXTRAS.get(force)
    return bool(extra and extra.search(seg))


def _content_words(text: str):
    return {w for w in re.findall(r"[a-z]+", str(text).lower())
            if len(w) > 2 and w not in _STOP}


def validate_row(rule: str, segment: str):
    """Tagasta (det_pass: bool, issues: list[str], else_present: bool)."""
    issues = []
    rule = str(rule or "").strip()
    segment = str(segment or "")
    seg_low = segment.lower()

    # 1) struktuur
    if not STRUCTURE_RE.match(rule):
        return False, ["structure_missing"], False

    # 2) numbrid: reegli arvud peavad esinema lõigus
    ghost = _norm_nums(rule) - _norm_nums(segment)
    if ghost:
        issues.append("hallucinated_number:" + ",".join(sorted(ghost)[:5]))

    # 3) meta/deiksis
    if META_DEIXIS_RE.search(rule):
        issues.append("meta_deixis")

    # 4) ELSE alus: eksplitsiitne alternatiivi-marker VÕI ELSE sisu kattub lõiguga
    m_else = ELSE_RE.search(rule)
    else_present = bool(m_else)
    if m_else:
        else_words = _content_words(m_else.group(1))
        overlap = (len(else_words & _content_words(segment)) / len(else_words)
                   if else_words else 0.0)
        if not ALT_MARKER_RE.search(seg_low) and overlap < 0.6:
            issues.append("else_ungrounded")

    # 5) lõigu normatiivne signaal (sundreeglistamise värav)
    if not SIGNAL_RE.search(segment):
        issues.append("no_signal_in_segment")

    # 6) PEHMED: jõu vastavus, pesastus, asesõna
    for force in _rule_forces(rule):
        if segment and not _segment_has_force(segment, force):
            issues.append(f"force_mismatch:{force}")
    if len(re.findall(r"\bIF\b", rule, re.I)) > 1 or \
       len(re.findall(r"\bTHEN\b", rule, re.I)) > 1:
        issues.append("nested_structure")
    if PRONOUN_COND_RE.match(rule):
        issues.append("unresolved_pronoun")

    HARD = ("structure_missing", "hallucinated_number", "meta_deixis",
            "else_ungrounded", "no_signal_in_segment")
    det_pass = not any(i.split(":")[0] in HARD for i in issues)
    return det_pass, issues, else_present


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="out/master_rules_long.xlsx")
    ap.add_argument("--output", default="out/master_rules_long_validated.xlsx")
    args = ap.parse_args()

    in_path = Path(args.input)
    if not in_path.exists():
        sys.exit(f"Input not found: {in_path}")
    df = pd.read_excel(in_path, engine="openpyxl")
    for col in ("rule", "segment_text"):
        if col not in df.columns:
            sys.exit(f"Missing column '{col}' — expected master_rules_long format")

    # Chunk'ide overlap (overlap-segments=2) toodab sama lõigu reegli kaks
    # korda eri chunk'ides — eemalda täpsed (segment_id, rule) duplikaadid.
    n0 = len(df)
    df = df.drop_duplicates(subset=["segment_id", "rule"], keep="first").reset_index(drop=True)
    if len(df) < n0:
        print(f"[validate] eemaldatud {n0 - len(df)} overlap-duplikaati ({n0} -> {len(df)})")

    passes, issue_strs, elses = [], [], []
    for _, row in df.iterrows():
        ok, issues, has_else = validate_row(row["rule"], row["segment_text"])
        passes.append(ok)
        issue_strs.append(";".join(issues))
        elses.append(has_else)
    df["det_pass"] = passes
    df["det_issues"] = issue_strs
    df["det_else_present"] = elses

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_excel(out_path, index=False, engine="openpyxl")

    n = len(df)
    npass = sum(passes)
    print(f"[validate] {n} reeglit: det_pass={npass} ({npass/max(n,1)*100:.1f}%), "
          f"fail={n-npass}")
    from collections import Counter
    c = Counter(i.split(":")[0] for s in issue_strs for i in s.split(";") if i)
    for k, v in c.most_common():
        print(f"  {k}: {v}")
    print(f"[validate] -> {out_path}")


if __name__ == "__main__":
    main()
