#!/usr/bin/env python3
"""
usability_filter.py — KASUTATAVUSE filter ja aus recall-võrdlus.

Kasutatav IF-ELSE reegel peab läbima "Prolog-reasoning-väärtuse" testi:
  (1) PÄRIS EELDUS, mis ÜLDISTUB — mitte pseudo ("IF you need X") ega
      ühekordne ajalooline fakt ("IF EPA collaborated with TX, LA, ...").
  (2) DEONTILINE JÄRELDUS — kohustus/luba/keeld või regulatiivne tegevus,
      mitte navigatsioon, kirjeldus ega KLASSIFIKATSIOON ("label it as X").
  (3) MITTETRIVIAALNE — järeldus pole tingimuse kordus (tautoloogia).

Deontic-poolt hinnatakse modal_type struktuurse garantii kaudu (build_rule
eemaldab modaali THEN-osast, seega tekst-test oleks ebaõiglane).

Heuristiline — annab ka sildistatud valimi LÄHTETEKSTIGA kalibreerimiseks.
"""

import re
import sys

import pandas as pd

import rule_extractor as de  # de.nlp (spaCy) NER + POS jaoks

try:
    sys.stdout.reconfigure(encoding="utf-8")
except (AttributeError, ValueError):
    pass

COMPARISON_XLSX = "prolog_out/deontic_extract/methodology_comparison_v2.xlsx"
SAMPLE_OUT = "prolog_out/deontic_extract/usability_sample.xlsx"

REAL_MODAL_TYPES = {"obligation", "prohibition", "permission",
                    "recommendation", "exemption", "explicit_conditional"}

# ── (1a) Pseudo-tingimus (EELDUS pole reaalne) ───────────────────────
PSEUDO_COND = re.compile(
    r"\b(you need|you are developing|you want|you are interested|"
    r"you are looking|you would like|you need to|you require|"
    r"document is|the document|title is|you are seeking|you seek|"
    r"need .{0,20}(resources?|publication|equipment|funding|information))\b",
    re.IGNORECASE)

# ── (1b) Meta-tekstuaalne eeldus: räägib tekstilõigust, mitte olukorrast ─
# nt "IF the segment describes... AND mentions..." -> pole reaalne tingimus
META_COND_RE = re.compile(
    r"\b(?:the|this)\s+(?:segment|section|paragraph|passage|document|page|"
    r"text|article|chapter|topic|list|table|excerpt|content|material|original)\b"
    r"[^.;]{0,40}?\b(?:describe|mention|discuss|cover|present|state|note|"
    r"explain|show|refer|list|provide|indicate|say|report)",
    re.IGNORECASE)

# ── (1c) Fakt-valedes-riietes: ühekordne sündmus, ei üldistu ──────────
# tuvastatakse spaCy NER + minevikuvormiga (vt fact_in_disguise)
SPECIFIC_ENT = {"PERSON", "ORG", "GPE", "LOC", "FAC", "EVENT",
                "NORP", "DATE", "TIME", "LAW"}

# ── (2a) JÄRELDUS deontiline (kohustus/luba/keeld/regulatiivne tegevus) ─
DEONTIC_CONSEQ = re.compile(
    r"\b(must|shall|should|may not|shall not|cannot|must not|"
    r"require|requires|required|prohibit|prohibited|obligated|obligation|"
    r"responsible for|comply|complies|mandatory|subject to|liable|penalt|"
    r"submit|notify|register|obtain|file a|retain|record|certify|"
    r"label .{0,15}(container|waste|with)|monitor|inspect|calibrate|dispose|"
    r"report to|apply for|pay a|install|demonstrate compliance|"
    r"follow .{0,20}(practice|procedure|requirement|standard|protocol)|"
    r"adhere to|meet .{0,15}(requirement|standard|criteria|level))\b",
    re.IGNORECASE)

# ── (2b) JÄRELDUS POLE deontiline (navigatsioon/kirjeldus/narratiiv) ──
NONDEONTIC_CONSEQ = re.compile(
    r"\b(consult|see the|refer to|note that|read it|do not read|visit|"
    r"is available|for more information|learn more|click|download|"
    r"this means|indicates|reflects|describes|represents|"
    r"increase|decrease|rises?|result in|results in|leads? to|"
    r"may be needed|occurs|will test|will continue|will conduct|"
    r"use the .{0,30}(page|program|tool|resource))\b",
    re.IGNORECASE)

# ── (2c) JÄRELDUS = KLASSIFIKATSIOON (nimetamine, mitte norm) ─────────
CLASSIFICATION_CONSEQ = re.compile(
    r"\b(label (?:it|them|this|as)|labell?ed as|classif(?:y|ied)|categoriz|"
    r"designate|call (?:it|them|this)|name (?:it|them)|regard\w* as|"
    r"treat\w* as|mark (?:it|them) as|consider\w* (?:it|them) (?:a|an|as))\b",
    re.IGNORECASE)


def split_rule(text):
    t = str(text)
    m = re.search(r"\bIF\b(.*?)\bTHEN\b(.*)", t, re.IGNORECASE | re.DOTALL)
    if not m:
        return None, None
    cond = m.group(1).strip()
    conseq = re.split(r"\bELSE\b", m.group(2), flags=re.IGNORECASE)[0].strip()
    return cond, conseq


def fact_in_disguise(cond_doc):
    """Ühekordne ajalooline fakt: palju kindlaid entiteete + minevikuvorm."""
    if cond_doc is None or len(cond_doc) == 0:
        return False
    n_ent = sum(1 for e in cond_doc.ents if e.label_ in SPECIFIC_ENT)
    past = any(t.tag_ in ("VBD", "VBN") for t in cond_doc)
    if n_ent >= 5:
        return True
    if n_ent >= 3 and past:
        return True
    return False


_WORD = re.compile(r"[a-z]{4,}")


def is_tautology(cond, conseq):
    """Järeldus kordab suures osas tingimust."""
    cs = set(_WORD.findall(conseq.lower()))
    if len(cs) < 3:
        return False
    cc = set(_WORD.findall(cond.lower()))
    return len(cc & cs) / len(cs) >= 0.75


def classify_rule(cond, conseq, cond_doc, modal_type, side):
    if cond is None or not conseq:
        return False, "pole_struktuuri"
    if PSEUDO_COND.search(cond):
        return False, "pseudo_eeldus"
    if META_COND_RE.search(cond):
        return False, "meta_tingimus"
    if fact_in_disguise(cond_doc):
        return False, "fakt_valedes_riietes"
    if CLASSIFICATION_CONSEQ.search(conseq):
        return False, "klassifikatsioon_jareldus"
    if is_tautology(cond, conseq):
        return False, "tautoloogia"
    # deontic-pool: modal_type struktuurne garantii
    if side == "deontic":
        if str(modal_type) in REAL_MODAL_TYPES and len(conseq.strip()) >= 8:
            return True, "OK_deontiline_konstruktsioon"
    if NONDEONTIC_CONSEQ.search(conseq):
        return False, "jareldus_mitte_deontiline"
    if DEONTIC_CONSEQ.search(conseq):
        return True, "OK_deontiline"
    return False, "jareldus_ebaselge"


def evaluate(df, rule_col, side):
    splits = [split_rule(r) for r in df[rule_col].astype(str)]
    conds = [c if c else "" for c, _ in splits]
    docs = list(de.nlp.pipe(conds, disable=["parser", "lemmatizer"], batch_size=256))
    mtypes = (df["deontic_modal_type"].tolist() if side == "deontic"
              else [None] * len(df))
    out = [classify_rule(c, q, d, mt, side)
           for (c, q), d, mt in zip(splits, docs, mtypes)]
    return [u for u, _ in out], [r for _, r in out]


def report(df, rule_col, side, label):
    usable, reason = evaluate(df, rule_col, side)
    df = df.assign(_usable=usable, _reason=reason)
    n, u = len(df), int(sum(usable))
    print(f"\n{label}: {n:,} reeglit")
    print(f"  KASUTATAV: {u:,} ({100*u/n:.1f}%)   mittekasutatav: {n-u:,} ({100*(n-u)/n:.1f}%)")
    for rs, c in pd.Series(reason)[[not x for x in usable]].value_counts().items():
        print(f"      {rs:28s}: {c:>6,}")
    return df


def main():
    df = pd.read_excel(COMPARISON_XLSX)
    lo_src = df[df["llm_only"].fillna(False).astype(bool)]
    do_src = df[df["deontic_only"].fillna(False).astype(bool)]

    print("=" * 66)
    print("KASUTATAVUSE FILTER (+ fakt-valedes-riietes / klassifikatsioon / tautoloogia)")
    print("=" * 66)
    lo = report(lo_src, "llm_best_rule", "llm", "LLM-ONLY (LLM leidis, deontic ei)")
    do = report(do_src, "deontic_rule", "deontic", "DEONTIC-ONLY (deontic leidis, LLM ei)")

    lo_u, do_u = int(lo["_usable"].sum()), int(do["_usable"].sum())
    print("\n" + "=" * 66)
    print("AUS RECALL-LÜNKA (ainult kasutatavad reeglid):")
    print(f"  LLM-i tõeline recall-eelis:     {lo_u:,}")
    print(f"  Deontic'u tõeline recall-eelis: {do_u:,}")
    print(f"  (toornumbrid: llm_only 18 259 vs deontic_only 5 905)")
    print("=" * 66)

    # valim LÄHTETEKSTIGA: rõhk uutel kategooriatel
    def view(rows, side, rule_col, src_col, n):
        sub = rows.sample(min(n, len(rows)), random_state=1)
        return pd.DataFrame({
            "pool": side, "auto_usable": sub["_usable"].values,
            "reason": sub["_reason"].values, "rule": sub[rule_col].values,
            "source_text": sub[src_col].fillna("").astype(str).str.slice(0, 600).values})

    def lo_block(reason, n):
        return view(lo[lo["_reason"] == reason], "LLM_only",
                    "llm_best_rule", "llm_best_passage", n)

    blocks = [
        view(lo[lo["_usable"]], "LLM_only", "llm_best_rule", "llm_best_passage", 10),
        lo_block("meta_tingimus", 6),
        lo_block("fakt_valedes_riietes", 6),
        lo_block("klassifikatsioon_jareldus", 6),
        lo_block("tautoloogia", 6),
        lo_block("jareldus_mitte_deontiline", 6),
        lo_block("jareldus_ebaselge", 8),
        view(do[do["_usable"]], "deontic_only", "deontic_rule",
             "deontic_source_sentence", 10),
    ]
    s = pd.concat([b for b in blocks if len(b)], ignore_index=True)
    s.to_excel(SAMPLE_OUT, index=False)
    print(f"\nSildistatud valim + LÄHTETEKST: {SAMPLE_OUT} ({len(s)} rida)")
    print("  plokid: LLM kasutatav / fakt-valedes-riietes / klassifikatsioon / ebaselge / deontic kasutatav")


if __name__ == "__main__":
    main()
