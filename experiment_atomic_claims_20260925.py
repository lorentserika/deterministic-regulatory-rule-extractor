"""Aatomvaidete kaupa katvuse mootmine, IF/THEN-jaotuse asemel.

IDEE ON LAENATUD RAGAS-e faithfulness'ilt, RAGAS-t ennast EI KASUTATA: tema
vaidete lagundaja ja kontrollija on molemad LLM-id, mis tooks tagasi just selle
soltuvuse, mida see too valtida puuab. Siin teeb lagundamise SOLTUVUSPUU ja
kontrolli sama promptivaba NLI-mudel, mida kasutati varem.

MIKS IF/THEN-jaotus ei sobi. `min_component_nli` votab miinimumi ule IF- ja
THEN-osa. Mootmine naitas, et 4 juhul 7-st lohistas skoori alla TINGIMUS, mille
kaskaad ehitas uldiseks raamiks ("IF making decisions about waste management for
homes and businesses"), samal ajal kui normatiivne sisu THEN-osas oli taielikult
toetatud (action_nli 0,75-0,98). Uldine raam ei ole vaide, mida allikas peaks
kinnitama; aatomvaidete kaupa ta kaob.

MOODIK. faithfulness = toetatud vaited / koik vaited, kus vaide loetakse
toetatuks kui entailment >= tau. Sama kuju mis RAGAS-el.

TEADAOLEV PIIRANG, mida siin MOODETAKSE, mitte ei peideta: RAGAS-e LLM-lagundaja
toodab ENESESISALDUVAD vaited (lahendab pronoomenid). Soltuvuspuu seda ei tee -
"use it as an energy substitute" jaab ilma viiteta. Osaliselt leevendatud:
alistatud osalause parib ulemuselt subjekti. Jaakmoju on naha veerus
`vaide_ilma_subjektita`.

Etalon: 75 margendatud binaarset rida, PARANDATUD sildid (vt
experiment_nli_premise_granularity_20260925.py).

Valjund: out_verify/atomic_claims_20260925.xlsx
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
os.environ["TRANSFORMERS_VERBOSITY"] = "error"

import pandas as pd
import torch
from transformers import pipeline

from experiment_nli_premise_granularity_20260925 import (
    PARANDA_KAETUD, kuldsilt, laused, sisusõnad, NLI_MODEL, REVIEW, EVID, CASC)

OUT = Path("out_verify/atomic_claims_20260925.xlsx")
TAU = 0.5          # vaide toetatuse lavi, RAGAS-e mottes "supported"
_IF_THEN = re.compile(r"^\s*IF\s+(.*?)\s+THEN\s+(.*)$", re.I | re.S)
_ELSE = re.compile(r"\s+ELSE\b[\s,:-]*(.*)$", re.I | re.S)
# Osalause pea: verb, mis juhib oma klauslit.
_PEAD = {"ROOT", "conj", "advcl", "relcl", "ccomp"}
_SIDESÕNAD = {"and", "or", "but", "nor"}


def _scope_reason(span) -> str:
    """Detect coordination of verbal heads whose logic the splitter loses."""
    for token in span:
        if token.dep_ != "conj" or token.pos_ not in {"VERB", "AUX"}:
            continue
        head = token.head
        if head.pos_ not in {"VERB", "AUX"}:
            continue
        coordinators = {c.lower_ for node in (head, token)
                        for c in node.children if c.dep_ == "cc"}
        if coordinators & {"or", "nor"}:
            return "alternative_scope"
        if coordinators & {"and", "but"} and any(
            c.dep_ == "neg" for node in (head, token) for c in node.children
        ):
            return "negation_coordination_scope"
    return ""


def atomization_guard_reason(tekst: str, nlp) -> str:
    return next((reason for sent in nlp(tekst).sents
                 if (reason := _scope_reason(sent))), "")


def aatomvaited(tekst: str, nlp, *, return_guard: bool = False):
    """Lagunda tekst osalauseteks soltuvuspuu jargi.

    Iga predikaadipea annab uhe vaite: tema alampuu, millest on valja jaetud
    teiste predikaadipeade alampuud (muidu korduks sisu pesastatult). Alistatud
    osalause, millel oma subjekti ei ole, parib selle ulemuselt - ilma selleta
    kaoks "and use it as X" subjekt ara ja NLI ei saaks vaitest aru.
    """
    doc = nlp(tekst)
    out = []
    guard_reasons = []
    for sent in doc.sents:
        reason = _scope_reason(sent)
        if reason:
            if reason not in guard_reasons:
                guard_reasons.append(reason)
            if len(sent.text.split()) >= 3:
                out.append(sent.text.strip())
            continue
        pead = [t for t in sent
                if t.pos_ in {"VERB", "AUX"} and (t.dep_ in _PEAD
                                                  or any(c.dep_ in {"nsubj", "nsubjpass"}
                                                         for c in t.children))]
        if not pead:
            if len(sent.text.split()) >= 3:
                out.append(sent.text.strip())
            continue
        # Pea klausel = tema alampuu MIINUS tema sees olevate teiste peade
        # alampuud. Nii ei korduks pesastatud sisu mitmes vaites.
        for pea in pead:
            oma = list(pea.subtree)
            oma_hulk = set(oma)
            välista = set()
            for muu in pead:
                if muu is not pea and muu in oma_hulk:
                    välista |= set(muu.subtree)
            märgid = [t for t in oma if t not in välista]
            if not any(c.dep_ in {"nsubj", "nsubjpass"} for c in pea.children):
                ülem = next((a for a in pea.ancestors if a in set(pead)), None)
                if ülem is not None:
                    subj = next((c for c in ülem.children
                                 if c.dep_ in {"nsubj", "nsubjpass"}), None)
                    # Abiverbi parib AINULT siis, kui osalausel oma ei ole -
                    # muidu tekib topeltmodaal ("must may require").
                    aux = ([] if any(c.dep_ in {"aux", "auxpass"} for c in pea.children)
                           else [c for c in ülem.children if c.dep_ in {"aux", "auxpass"}])
                    if subj is not None:
                        märgid = list(subj.subtree) + aux + märgid
            tekst_v = " ".join(t.text for t in sorted(set(märgid), key=lambda t: t.i))
            tekst_v = re.sub(r"\s+([,.;:])", r"\1", tekst_v).strip(" ,;.")
            # Lohisev voi juhtiv sidesona teeb vaite ebagrammatiliseks.
            sõnad = tekst_v.split()
            while sõnad and sõnad[-1].casefold() in _SIDESÕNAD:
                sõnad.pop()
            while sõnad and sõnad[0].casefold() in _SIDESÕNAD:
                sõnad.pop(0)
            tekst_v = " ".join(sõnad)
            if len(tekst_v.split()) >= 3:
                out.append(tekst_v)
    # eemalda duplikaadid ja teiste sees taielikult sisalduvad
    uniq = []
    for v in sorted(set(out), key=len, reverse=True):
        if not any(v.casefold() in u.casefold() for u in uniq):
            uniq.append(v)
    return (uniq, ";".join(guard_reasons)) if return_guard else uniq


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    import spacy
    rev = pd.read_excel(REVIEW, engine="openpyxl")
    rev["kuld"] = rev["erika hinnang"].map(kuldsilt)
    ev = pd.read_excel(EVID, sheet_name="Koik_1809", engine="openpyxl")
    casc = pd.read_excel(CASC, usecols=["rule_id", "segment_text"], engine="openpyxl")
    d = (rev.loc[rev.kuld != "", ["rule_id", "kuld", "llm_rule"]]
         .merge(ev[["rule_id", "min_component_nli"]], on="rule_id")
         .merge(casc, on="rule_id", how="left"))
    d = d[d.kuld.isin(["KAETUD", "EI OLE KAETUD"])].copy()
    d["etalon"] = d.apply(lambda r: "KAETUD" if r.rule_id in PARANDA_KAETUD else r.kuld, axis=1)
    print(f"[atom] ridu {len(d)}; etalon KAETUD {int((d.etalon=='KAETUD').sum())}, "
          f"EI OLE {int((d.etalon=='EI OLE KAETUD').sum())}")

    nlp = spacy.load("en_core_web_trf")
    clf = pipeline("text-classification", model=NLI_MODEL, tokenizer=NLI_MODEL,
                   top_k=None, truncation=True, max_length=512,
                   device=0 if torch.cuda.is_available() else -1)

    def entail(eeldus, järeldus):
        if not eeldus.strip() or not järeldus.strip():
            return 0.0
        out = clf({"text": eeldus[:2000], "text_pair": järeldus[:1000]})
        sildid = out[0] if isinstance(out[0], list) else out
        return {str(x["label"]).lower(): float(x["score"]) for x in sildid}.get("entailment", 0.0)

    read = []
    for n, r in enumerate(d.itertuples(), 1):
        if n % 15 == 0:
            print(f"[atom] {n}/{len(d)} ...", flush=True)
        reegel = str(r.llm_rule or "")
        m = _IF_THEN.match(reegel)
        tingimus = (m.group(1) if m else "").strip()
        tegevus = (m.group(2) if m else reegel).strip()
        els = _ELSE.search(tegevus)
        guard_reasons = []
        if els:
            guard_reasons.append("else_not_scored")
            tegevus = tegevus[: els.start()].strip()

        # Sama eeldus molemale meetodile - vordlus peab olema kontrollitud.
        seg = str(r.segment_text or "")
        ls = laused(seg)
        rs = sisusõnad(reegel)
        hinnatud = sorted(((len(rs & sisusõnad(s)), i, s) for i, s in enumerate(ls)), reverse=True)
        eeldus = " ".join(s for _, _, s in sorted(hinnatud[:3], key=lambda z: z[1]))

        vaited, action_guard = aatomvaited(tegevus, nlp, return_guard=True)
        if action_guard and action_guard not in guard_reasons:
            guard_reasons.append(action_guard)
        if tingimus:
            condition_claims, condition_guard = aatomvaited(tingimus, nlp, return_guard=True)
            vaited += [v for v in condition_claims if v not in vaited]
            if not condition_claims:
                guard_reasons.append("condition_not_scored")
            if condition_guard and condition_guard not in guard_reasons:
                guard_reasons.append(condition_guard)
        skoorid = [entail(eeldus, v) for v in vaited]
        toetatud = sum(1 for s in skoorid if s >= TAU)

        kirje = {
            "rule_id": r.rule_id, "etalon": r.etalon, "llm_rule": reegel,
            "salvestatud_min_nli": r.min_component_nli,
            "ifthen_min": (None if els else round(min(
                entail(eeldus, tingimus) if tingimus else 1.0,
                entail(eeldus, tegevus)), 4)),
            "vaiteid": len(vaited),
            "toetatud": toetatud,
            "atomization_guard": ";".join(guard_reasons),
            "faithfulness": (round(toetatud / len(vaited), 4)
                             if vaited and not guard_reasons else None),
            "vaidete_min": (round(min(skoorid), 4)
                            if skoorid and not guard_reasons else None),
            "vaited": " | ".join(f"{v} [{s:.2f}]" for v, s in zip(vaited, skoorid)),
            "vaide_ilma_subjektita": sum(
                1 for v in vaited if not re.match(r"^(the|a|an|you|it|they|we|epa|[A-Z])", v.strip())),
            "eeldus": eeldus[:900],
        }
        read.append(kirje)

    t = pd.DataFrame(read)
    kokku = []
    for nimi, veerg, läved in (("IF/THEN min (sama eeldus)", "ifthen_min", (0.4, 0.7)),
                               ("aatomvaited: faithfulness", "faithfulness", (0.5, 0.8)),
                               ("aatomvaited: min", "vaidete_min", (0.4, 0.7)),
                               ("toru retrieve() min", "salvestatud_min_nli", (0.4, 0.7))):
        all_, üle = läved
        a, b = t[t[veerg] < all_], t[t[veerg] >= üle]
        kokku.append({
            "meetod": nimi, f"n>={üle}": len(b),
            "täpsus KAETUD": round((b.etalon == "KAETUD").mean(), 4) if len(b) else None,
            f"n<{all_}": len(a),
            "täpsus EI OLE": round((a.etalon == "EI OLE KAETUD").mean(), 4) if len(a) else None,
            "otsustamata": len(t) - len(a) - len(b)})
    k = pd.DataFrame(kokku)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(OUT, engine="openpyxl") as w:
        k.to_excel(w, sheet_name="Kokkuvõte", index=False)
        t.to_excel(w, sheet_name="Read_75", index=False)
        for ws in w.book:
            ws.freeze_panes = "A2"
    print("\n" + k.to_string(index=False))
    print(f"\nvaiteid reegli kohta: mediaan {t.vaiteid.median():.1f}, "
          f"max {t.vaiteid.max()};  subjektita vaiteid kokku {int(t.vaide_ilma_subjektita.sum())}")
    print(f"\n[atom] -> {OUT}")


if __name__ == "__main__":
    main()
