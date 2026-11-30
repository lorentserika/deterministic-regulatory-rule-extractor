"""Tingimuse ja tegevuse SEOSE kontroll (linkage check), 1 809 reeglil.

MIKS. v2 katvusmoodik (run_all_measures_1809_20260925.py) kontrollib iga
aatomvaite esinemist allikas ERALDI. See ei tuvasta juhtumeid, kus tingimus ja
tegevus on allika SOLUTUMATUTEST osadest kokku ommeldud (nt C000403:R0043:
kala valtimise ja elavhobedatermomeetri eraldi soovitused uhe "feeding
children" tingimuse alla).

KALIBREERIMINE (kasutaja otsus 25.09.2026). Moodik ei kontrolli deontilisust
ega siduvust. Seetottu loetakse SUUNAMIS-tuupi seos (allikas annab kontakti/
aadressi ja kusimuste esitamise vomaluse; reegel suunab lugeja sinna)
KAETUKS - nt C000292:R0004 (OECA aadress) ei tohi seosekontrolli tottu
ebaonnestuda. Seosetuup on DIAGNOSTIKA, mitte automaatne tagasilukkamine;
katvuse otsus jaab v2 skoorile.

MEETOD (parafraseerimiskindel). Toendijoondus on NLI-pohine, MITTE
sonaolekande-pohine: iga vaite entailment arvutatakse iga eelduse lause vastu
(sama bart-large-mnli, sama eeldus mis v2-s - source_premise_full on JSONL-is
salvestatud, uut otsingut pole). Sonaolekond jaab ainult kirjeldavaks
lisaks: jagatud mittegeneeriline nimisona ja tingimusmarker.

SEOSETOUBID:
  linkage_direct    uhine toendlause VOI kuugnevad toendlaued + marker/argument
  linkage_adjacent  kuugnevad toendlaued ilma markerita (kirjeldav)
  linkage_referral  suunamis-tuupi tegevus (kontakt/aadress) - LOEB KAETUKS
  linkage_split     toendlaued dist >= 2, puudub marker/argument/referral
  evidence_missing  tingimuse voi tegevuse vaitele ei leitud toendlauset
  no_condition      reeglil pole IF-osa - seost ei hinnata

Kasutamine:
  python run_linkage_check_1809_20260925.py --only DOC2026_01:C000292:R0004,...
  python run_linkage_check_1809_20260925.py --kinnitatud7
  python run_linkage_check_1809_20260925.py            # taisk jooks

Valjund: out_verify/linkage_check_1809_20260925.xlsx ja .jsonl
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
os.environ["TRANSFORMERS_VERBOSITY"] = "error"

import pandas as pd
import torch
from transformers import pipeline

from experiment_atomic_claims_20260925 import aatomvaited, TAU, _IF_THEN, _ELSE
from experiment_nli_premise_granularity_20260925 import laused, sisusõnad, NLI_MODEL, CASC

V2 = Path("out_verify/all_measures_1809_coverage_guarded_v2_20260925.jsonl")
SEGMENTS = Path("out/segments.jsonl")
EXTRACT87 = Path("out_verify/cascade_deterministic_review_three_unsupported_87_20260925.xlsx")
OUT = Path("out_verify/linkage_check_1809_20260925.xlsx")
EVIDENCE_OUT = Path("out_verify/linkage_check_1809_20260925.jsonl")
CACHE = Path("out_verify/linkage_check_nli_cache_20260925.json")

HINDAJAD = {"grok": "grok420nr_issues", "sonnet": "sonnet46_issues", "glm": "glm53flash_issues"}

# Geneerilised nimisonad, mis ei toenda jagatud argumenti
# (pilot_graph_source_support_20260924.py GENERIC, mooduli importi valtimiseks koopia).
GENERIC = {"you", "your", "one", "someone", "person", "people", "it", "they"}

_MARKER = re.compile(
    r"\b(if|when|whenever|unless|where|in case|provided that|as long as|once|"
    r"before|after|during)\b", re.I)
_REFERRAL_VERB = re.compile(
    r"\b(contact|call|mail|write|e-?mail|phone|fax|visit|reach|notify|consult|"
    r"refer|submit|send|direct|see|ask)\w*\b", re.I)
_ADDR_ORG = re.compile(
    r"\b(EPA|OECA|HQ|headquarters|office|agency|department|regions?|address|"
    r"Washington|D\.?C\.?|Street|St\.|Avenue|Ave\.|Road|Rd\.|Drive|Dr\.|Blvd|"
    r"Suite|mail code|website|www\.|https?://)\b|"
    r"\b\d{5}(?:-\d{4})?\b|[\w.+-]+@[\w-]+\.[\w.]+", re.I)

# 7 kasutaja/Erika kinnitatud juhtu (25.09) ja varava ootused.
KINNITATUD7 = {
    "DOC2026_01:C000147:R0005": ("ebaselge", "kirjeldav"),
    "DOC2026_01:C000292:R0004": ("ebaselge", "kaetud_logika"),  # OECA: suunamine LOEB KAETUKS
    "DOC2026_01:C000349:R0019": ("ebaselge", "kirjeldav"),
    "DOC2026_01:C000379:R0047": ("ebaselge", "kirjeldav"),
    "DOC2026_01:C000403:R0043": ("not ok", "lipp"),             # elavhobeda - ommeldud
    "DOC2026_01:C001377:R0006": ("ebaselge", "kirjeldav"),
    "DOC2026_01:C001389:R0003": ("kaetud", "direct"),           # IPM - peab jaama puhtaks
}


def _argumendid(lause_doc) -> set:
    """Mittegeneerilised nimisona-lemmad lausest (jagatud argumendi tuvastus)."""
    return {t.lemma_.lower() for t in lause_doc
            if t.pos_ in {"NOUN", "PROPN"} and t.lemma_.lower() not in GENERIC}


def _vaite_toendid(väited, eelduse_laused, skoorid, e_sõnad, v2_stored):
    """Vaite toendus ja toendlause asukoht.

    Toendus: vaide on toetatud, kui MÕNI lause annab entailment >= TAU
    (nli-lokalisatsioon) VÕI v2 salvestatud kogu-eelduse skoor on >= TAU
    (jaotunud toend - asukoht leitakse siis sonaolekandega,
    loc_method="lexical_fallback"). Pelk lausepohine NLI laveks liiga
    range: subjekti taastav vaide ("EPA Headquarters and Regions will
    provide...") ei saa imperativeeritud lause vastu korralikku skoori,
    kuigi sisu on lauses olemas (C001389:R0003).

    skoorid: dict[(claim_idx, sent_idx)] -> entailment (NLI, lause kaupa).
    e_sõnad: iga lause sisusonade hulk. v2_stored: vaite tekst -> v2 skoor.
    """
    out = []
    for vi, v in enumerate(väited):
        parim_idx, parim_s = -1, -1.0
        sent_set = []
        for si in range(len(eelduse_laused)):
            s = skoorid.get((vi, si))
            if s is None:
                continue
            if s >= TAU:
                sent_set.append(si)
            if s > parim_s:
                parim_idx, parim_s = si, s
        vs = sisusõnad(v)
        lex_idx, lex_jagu = -1, 0
        for si in range(len(eelduse_laused)):
            j = len(vs & e_sõnad[si])
            if j > lex_jagu:
                lex_idx, lex_jagu = si, j
        v2s = v2_stored.get(v)
        if parim_s >= TAU:
            loc_idx, loc_method = parim_idx, "nli"
            evidence = True
        elif v2s is not None and v2s >= TAU:
            loc_idx, loc_method = (lex_idx, "lexical_fallback") if lex_idx >= 0 else (-1, "none")
            evidence = loc_idx >= 0
        else:
            loc_idx, loc_method = parim_idx, "nli"
            evidence = False
        out.append({"text": v, "loc_idx": loc_idx, "loc_method": loc_method,
                    "nli_best_idx": parim_idx,
                    "nli_best_score": round(parim_s, 4) if parim_s >= 0 else None,
                    "nli_sent_set": sorted(sent_set),
                    "lex_best_idx": lex_idx, "lex_jagu": lex_jagu,
                    "evidence": evidence})
    return out


def _seosetüüp(ting_toendid, teg_toendid, marker, jagatud, referral, shared_lex, shared_nli):
    if not ting_toendid:
        return "no_condition"
    if not teg_toendid:
        return "no_action_claims"
    ting_miss = any(not t["evidence"] for t in ting_toendid)
    teg_miss = any(not t["evidence"] for t in teg_toendid)
    if ting_miss or teg_miss:
        pool = "condition" if ting_miss and not teg_miss else (
            "action" if teg_miss and not ting_miss else "both")
        return f"evidence_missing:{pool}"
    ti = {t["loc_idx"] for t in ting_toendid}
    gi = {t["loc_idx"] for t in teg_toendid}
    if ti & gi or shared_nli or shared_lex:
        return "linkage_direct"
    dist = min((abs(a - b) for a in ti for b in gi), default=None)
    if dist is None:
        return "linkage_unknown"
    if referral:
        return "linkage_referral"
    if dist <= 1 and (marker or jagatud):
        return "linkage_direct"
    if dist <= 1:
        return "linkage_adjacent"
    return "linkage_split"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="", help="komaga eraldatud rule_id-d")
    ap.add_argument("--kinnitatud7", action="store_true", help="ainult 7 kinnitatud juhtu")
    ap.add_argument("--no-graph", action="store_true", help="jata graafi abisignaal vahele")
    ap.add_argument("--from-cache", action="store_true",
                    help="loe NLI skoorid vahemalust (vaheta klassifikatsiooni ilma GPU-ta)")
    args = ap.parse_args()

    kirjed = []
    with V2.open(encoding="utf-8") as f:
        for rida in f:
            kirjed.append(json.loads(rida))
    if args.kinnitatud7:
        kirjed = [k for k in kirjed if k["rule_id"] in KINNITATUD7]
    elif args.only:
        valik = set(args.only.split(","))
        kirjed = [k for k in kirjed if k["rule_id"] in valik]
    print(f"[seos] reegleid: {len(kirjed)}", flush=True)

    seg_pikkus = {}
    with SEGMENTS.open(encoding="utf-8") as f:
        for rida in f:
            o = json.loads(rida)
            seg_pikkus[o["segment_id"]] = len(o["text"])

    casc = pd.read_excel(CASC, usecols=["rule_id", *HINDAJAD.values()], engine="openpyxl")
    hind = casc.set_index("rule_id")
    erika = {}
    if EXTRACT87.exists():
        e87 = pd.read_excel(EXTRACT87, sheet_name="Kolme_hindaja_uhisosa_87", engine="openpyxl")
        erika = dict(zip(e87["rule_id"], e87["erika hinnang"]))

    import spacy
    if spacy.prefer_gpu():
        print("[seos] spaCy kasutab GPU-d", flush=True)
    nlp = spacy.load("en_core_web_trf")

    component_matches = None
    if not args.no_graph:
        try:
            from pilot_graph_source_support_20260924 import component_matches as _cm
            component_matches = _cm
        except Exception as exc:  # graaf on abisignaal, ei tohi jooksu peatada
            print(f"[seos] graafikontroll puudub ({exc})", flush=True)

    # 1) Lagundus ja toendipaaride kogumine
    read, paarid, võtmed = [], [], []
    for n, k in enumerate(kirjed, 1):
        if n % 300 == 0:
            print(f"[seos] lagundan {n}/{len(kirjed)}", flush=True)
        reegel = str(k["llm_rule"] or "")
        m = _IF_THEN.match(reegel)
        tingimus = (m.group(1) if m else "").strip()
        tegevus = (m.group(2) if m else reegel).strip()
        els = _ELSE.search(tegevus)
        if els:
            tegevus = tegevus[: els.start()].strip()

        ting_väited = aatomvaited(tingimus, nlp) if tingimus else []
        teg_väited = aatomvaited(tegevus, nlp)

        eeldus = str(k.get("source_premise_full") or "")
        e_laused = laused(eeldus)
        # Sonaolekanne eelfiltrina: NLI-d tehakse lausetega, mille jagu >= 1
        # sisusona, pluss alati 2 korgeimat - parafraseeritud toend ei kao.
        rs = sisusõnad(reegel)
        jagamised = sorted(((len(rs & sisusõnad(s)), i) for i, s in enumerate(e_laused)),
                           reverse=True)
        valitud = {i for j, i in jagamised if j >= 1} | {i for _, i in jagamised[:2]}
        valitud = sorted(valitud)

        i = len(read)
        kõik_väited = [(v, "condition") for v in ting_väited] + \
                      [(v, "action") for v in teg_väited]
        for vi, (v, _pool) in enumerate(kõik_väited):
            for si in valitud:
                paarid.append({"text": e_laused[si][:2000], "text_pair": v[:1000]})
                võtmed.append((i, vi, si))
        paarid.append({"text": eeldus[:2000], "text_pair": reegel[:1000]})
        võtmed.append((i, "linkage_nli", -1))

        e_docs = list(nlp.pipe(e_laused))
        read.append({
            "rule_id": k["rule_id"], "segment_id": k["segment_id"], "llm_rule": reegel,
            "eeldus": eeldus, "e_laused": e_laused, "e_docs": e_docs,
            "e_sõnad": [sisusõnad(s) for s in e_laused],
            "tingimus": tingimus, "tegevus": tegevus,
            "ting_väited": ting_väited, "teg_väited": teg_väited,
            "v2_guard": k.get("atomization_guard") or "",
            "v2_faithfulness": k.get("faithfulness"),
        })

    # 2) NLI jooks (vahemalu: klassifikatsiooniviga ei tohi GPU-jooksu uuesti nõuda)
    print(f"[seos] NLI-paare {len(paarid)}", flush=True)
    if args.from_cache and CACHE.exists():
        with CACHE.open(encoding="utf-8") as f:
            puhver = json.load(f)
        assert len(puhver["skoorid"]) == len(paarid), "vahemalu ei klapi paaridega"
        skoorid = puhver["skoorid"]
        print(f"[seos] skoorid vahemalust ({CACHE})", flush=True)
    else:
        clf = pipeline("text-classification", model=NLI_MODEL, tokenizer=NLI_MODEL,
                       top_k=None, truncation=True, max_length=512,
                       device=0 if torch.cuda.is_available() else -1)
        skoorid = [0.0] * len(paarid)
        for algus in range(0, len(paarid), 256):
            for j, sildid in enumerate(clf(paarid[algus:algus + 256], batch_size=16)):
                lst = sildid if isinstance(sildid, list) else [sildid]
                skoorid[algus + j] = {str(x["label"]).lower(): float(x["score"])
                                      for x in lst}.get("entailment", 0.0)
            if (algus + 256) % 2560 < 256:
                print(f"[seos] NLI {min(algus + 256, len(paarid))}/{len(paarid)}", flush=True)
        del clf
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        with CACHE.open("w", encoding="utf-8") as f:
            json.dump({"skoorid": skoorid}, f)
        print(f"[seos] skoorid salvestatud -> {CACHE}", flush=True)

    # 3) Seosetuubid ja valjund
    salvestatud = {}
    for k in kirjed:
        salvestatud[k["rule_id"]] = {c["text"]: c.get("entailment")
                                     for c in (k.get("atomic_claims") or [])}

    tulemused = []
    for (i, vi, si), s in zip(võtmed, skoorid):
        k = read[i]
        if vi == "linkage_nli":
            k["linkage_nli"] = round(s, 4)
        else:
            k.setdefault("_skoorid", {})[(vi, si)] = s

    for i, k in enumerate(read):
        sk = k.pop("_skoorid", {})
        kõik_väited = [(v, "condition") for v in k["ting_väited"]] + \
                      [(v, "action") for v in k["teg_väited"]]
        # vaite indeksid: condition 0..len(ting)-1, action jargneb
        ting_sk = {(vi, si): s for (vi, si), s in sk.items() if vi < len(k["ting_väited"])}
        teg_sk = {(vi - len(k["ting_väited"]), si): s for (vi, si), s in sk.items()
                  if vi >= len(k["ting_väited"])}
        ting_toendid = _vaite_toendid(k["ting_väited"], k["e_laused"], ting_sk,
                                      k["e_sõnad"], salvestatud[k["rule_id"]])
        teg_toendid = _vaite_toendid(k["teg_väited"], k["e_laused"], teg_sk,
                                     k["e_sõnad"], salvestatud[k["rule_id"]])

        ti_ev = [t for t in ting_toendid if t["evidence"]]
        te_ev = [t for t in teg_toendid if t["evidence"]]
        # Tingimusmarker vahemikus, kus toendid asuvad
        idx = [t["loc_idx"] for t in ti_ev + te_ev if t["loc_idx"] >= 0]
        aken = " ".join(k["e_laused"][min(idx):max(idx) + 1]) if idx else ""
        marker = bool(_MARKER.search(aken))
        jagatud = set()
        if ti_ev and te_ev:
            ta = set().union(*[_argumendid(k["e_docs"][t["loc_idx"]]) for t in ti_ev])
            ga = set().union(*[_argumendid(k["e_docs"][t["loc_idx"]]) for t in te_ev])
            jagatud = ta & ga
        referral = bool(_REFERRAL_VERB.search(k["tegevus"]) and
                        any(_ADDR_ORG.search(k["e_laused"][t["loc_idx"]]) for t in te_ev))
        # Leksikaalselt jagatud toendlause (jagu >= 2 sisusona molemal pool):
        # korjab juhud, kus NLI lokalisatsioon eksis, kuigi toend on otseselt
        # samas lauses olemas (tavaline: passiiv pooramine, pealkirjastatud loend).
        lex_t = {t["lex_best_idx"] for t in ti_ev if t["lex_jagu"] >= 2}
        lex_g = {t["lex_best_idx"] for t in te_ev if t["lex_jagu"] >= 2}
        shared_lex = bool(lex_t & lex_g)
        # Jagatud toendlause KOGI >= TAU lausete hulgast, mitte ainult argmax:
        # argmax voib valida veidi korgema skooriga vale lause, kuigi toend
        # on otseselt samas lauses olemas (passiiv pooramine, pealkiri).
        nli_t = set().union(*[set(t["nli_sent_set"]) for t in ti_ev]) if ti_ev else set()
        nli_g = set().union(*[set(t["nli_sent_set"]) for t in te_ev]) if te_ev else set()
        shared_nli = bool(nli_t & nli_g)
        tüüp = _seosetüüp(ting_toendid, teg_toendid, marker, jagatud, referral,
                          shared_lex, shared_nli)

        dist = (min(abs(a - b) for a in {t["loc_idx"] for t in ti_ev}
                    for b in {t["loc_idx"] for t in te_ev})
                if ti_ev and te_ev and not ({t["loc_idx"] for t in ti_ev} &
                                            {t["loc_idx"] for t in te_ev}) else
                (0 if ti_ev and te_ev else None))

        graph_status = ""
        if component_matches is not None:
            try:
                graph_status = component_matches(k["llm_rule"], [aken or k["eeldus"]])["status"]
            except Exception as exc:
                graph_status = f"error:{type(exc).__name__}"

        h = hind.loc[k["rule_id"]] if k["rule_id"] in hind.index else None
        if isinstance(h, pd.DataFrame):  # kaskaadis pole dubleeritud id-sid, kaitseks
            h = h.iloc[0]
        kirje = {
            "rule_id": k["rule_id"], "segment_id": k["segment_id"], "llm_rule": k["llm_rule"],
            "linkage_type": tüüp, "evidence_distance": dist,
            "conditional_marker": marker, "shared_argument": ";".join(sorted(jagatud)),
            "shared_lexical_sentence": shared_lex, "shared_nli_sentence": shared_nli,
            "referral": referral, "linkage_nli": k.get("linkage_nli"),
            "graph_status": graph_status,
            "v2_faithfulness": k["v2_faithfulness"], "v2_guard": k["v2_guard"],
            "n_condition_claims": len(k["ting_väited"]), "n_action_claims": len(k["teg_väited"]),
            "segment_chars": seg_pikkus.get(k["segment_id"]),
            "judge_input_truncated": bool((seg_pikkus.get(k["segment_id"]) or 0) > 32767),
            "erika_hinnang": erika.get(k["rule_id"]),
            **{f"{nimi}_issues": (None if h is None else h[col])
               for nimi, col in HINDAJAD.items()},
            "_claims": [{"text": v, "component": pool,
                         "v2_entailment": salvestatud[k["rule_id"]].get(v),
                         **(ting_toendid[vi] if pool == "condition"
                            else teg_toendid[vi - len(k["ting_väited"])])}
                        for vi, (v, pool) in enumerate(kõik_väited)],
            "_premise": k["eeldus"],
        }
        tulemused.append(kirje)

    # 4) Valjundfailid
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with EVIDENCE_OUT.open("w", encoding="utf-8") as ef:
        for t in tulemused:
            ef.write(json.dumps({
                "rule_id": t["rule_id"], "segment_id": t["segment_id"],
                "llm_rule": t["llm_rule"], "linkage_type": t["linkage_type"],
                "evidence_distance": t["evidence_distance"],
                "conditional_marker": t["conditional_marker"],
                "shared_argument": t["shared_argument"],
                "shared_lexical_sentence": t["shared_lexical_sentence"],
                "shared_nli_sentence": t["shared_nli_sentence"],
                "referral": t["referral"],
                "linkage_nli": t["linkage_nli"], "graph_status": t["graph_status"],
                "v2_faithfulness": t["v2_faithfulness"], "v2_guard": t["v2_guard"],
                "segment_chars": t["segment_chars"],
                "judge_input_truncated": t["judge_input_truncated"],
                "claims": [{kk: vv for kk, vv in c.items()} for c in t["_claims"]],
                "premise_sentences": laused(t["_premise"]),
                "erika_hinnang": t["erika_hinnang"],
            }, ensure_ascii=False) + "\n")

    t = pd.DataFrame([{kk: vv for kk, vv in x.items() if not kk.startswith("_")}
                      for x in tulemused])

    k7 = t[t.rule_id.isin(KINNITATUD7)].copy()
    if len(k7):
        def värav(r):
            ootus = KINNITATUD7.get(r.rule_id, ("", ""))[1]
            if ootus == "kaetud_logika":
                # Suunamine loeb kaetuks: direct voi referral, ei tohi olla split
                return ("OK" if r.linkage_type in ("linkage_direct", "linkage_referral")
                        else "EI LÄBI")
            if ootus == "direct":
                return "OK" if r.linkage_type == "linkage_direct" else "EI LÄBI"
            if ootus == "lipp":
                lipud = ("linkage_split", "no_condition")
                return ("OK" if (r.linkage_type in lipud
                                 or str(r.linkage_type).startswith("evidence_missing")
                                 or "condition_not_scored" in str(r.v2_guard)) else "EI LÄBI")
            return "kirjeldav"
        k7["värav_ootus"] = k7.rule_id.map(lambda x: KINNITATUD7[x][1])
        k7["värav"] = k7.apply(värav, axis=1)

    e87 = t[t.erika_hinnang.notna()].copy()
    kokku = []
    kokku.append({"leht": "koik", "jaotus": "linkage_type",
                  **t.linkage_type.value_counts().to_dict()})
    if len(e87):
        for tyyp, alam in e87.groupby("linkage_type"):
            kokku.append({"leht": "kolme_hindaja_87", "jaotus": tyyp,
                          **alam["erika_hinnang"].value_counts().to_dict()})
    kt = pd.DataFrame(kokku).fillna("")

    with pd.ExcelWriter(OUT, engine="openpyxl") as w:
        kt.to_excel(w, sheet_name="Kokkuvõte", index=False)
        t.to_excel(w, sheet_name="Read_1809", index=False)
        if len(k7):
            k7.to_excel(w, sheet_name="Kinnitatud_7", index=False)
        if len(e87):
            e87.to_excel(w, sheet_name="Kolme_hindaja_87", index=False)
        for ws in w.book:
            ws.freeze_panes = "A2"
            ws.auto_filter.ref = ws.dimensions

    print("\nSEOSETÜÜBID:")
    print(t.linkage_type.value_counts().to_string())
    if len(k7):
        print("\nVÄRAV (7 kinnitatud):")
        print(k7[["rule_id", "linkage_type", "värav"]].to_string(index=False))
    print(f"\n[seos] -> {OUT}")
    print(f"[seos] -> {EVIDENCE_OUT}")


if __name__ == "__main__":
    main()
