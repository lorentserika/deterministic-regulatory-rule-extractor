# -*- coding: utf-8 -*-
"""review2_computations.py — LNCS retsensiooni (v9) mõõdikute arvutamine
OLEMASOLEVATEST andmetest. Uut inimmärgendust ei tehta.

Sisendid (kõik olemasolevad failid):
  - analysis/judge_improvement_20261007/det_precision_valim_400.json (405 valim)
  - analysis/judge_improvement_20261007/det_precision_verdiktid.jsonl (328 ok / 77 not_ok)
  - analysis/judge_improvement_20261007/det_precision_summary.json (artikli tabeli 1 andmed)
  - out_verify/extractor_chunked_full_20260918/rules.sqlite (riskitasemed v5.5, rule_id kaupa)
  - analysis/judge_improvement_20261007/det_extractor_valim_982.json (det-reeglid 982 segmendil)
  - analysis/judge_improvement_20261007/baseline_1809.jsonl (kaskaadi reeglid + segmendid)
  - documentation/cascade_review_provenance_20261026/review_coverage_1809.csv (inimverdiktid)
  - out/segments.jsonl (+ analysis/judge_improvement_20261007/source_overrides.jsonl)
  - out/segments_healed_full_rules_iter19_allhints.jsonl (iter19 täiskorpus)
  - out/genre_triggers_reeval.json (väliskorpuste mõõdikud)
  - analysis/judge_improvement_20261007/_detektor_data/exttest_minkova.jsonl
  - ext_corpora/graham_contract_review/data/norm_dataset.csv
  - out/a_tier_stability.jsonl
  - deterministic_rule_risk.py (kaalud/läved impordi teel)

Väljund: out/review2_computations.json (+ konsoolikokkuvõte).

Kasutus:
  .venv/Scripts/python.exe -X utf8 review2_computations.py
"""
import csv
import json
import os
import random
import re
import sqlite3
import sys
from collections import Counter, defaultdict

BASE = os.path.dirname(os.path.abspath(__file__))
ANA = os.path.join(BASE, "analysis", "judge_improvement_20261007")
sys.path.insert(0, ANA)
sys.path.insert(0, BASE)

from grounding_v3 import content  # noqa: E402  (sama tokeniseerimine mis olemasolevates analüüsidest)

OUT = os.path.join(BASE, "out", "review2_computations.json")
RESULTS = {}


def wilson(k, n, z=1.959964):
    if n == 0:
        return None
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    h = z * ((p * (1 - p) + z * z / (4 * n)) / n) ** 0.5
    return [round((c - h) / d, 4), round((c + h) / d, 4)]


def cov_match(cand_texts, gold_text):
    """Sama mõõt mis det_recall_vs_cascade: gold sisusõnade katvus >= 0.5."""
    gw = set(content(gold_text))
    if not gw:
        return 0.0
    best = 0.0
    for ct in cand_texts:
        cw = set(content(ct))
        if not cw:
            continue
        c = len(gw & cw) / len(gw)
        if c > best:
            best = c
    return best


# ---------------------------------------------------------------- sisendid
print("Loen sisendeid...", flush=True)
valim = json.load(open(os.path.join(ANA, "det_precision_valim_400.json"),
                       encoding="utf-8"))
verd = {r["n"]: r for r in (json.loads(l) for l in open(
    os.path.join(ANA, "det_precision_verdiktid.jsonl"), encoding="utf-8"))}
summary405 = json.load(open(os.path.join(ANA, "det_precision_summary.json"),
                            encoding="utf-8"))

db = sqlite3.connect(os.path.join(
    BASE, "out_verify", "extractor_chunked_full_20260918", "rules.sqlite"))
risk_by_id = {}
acc_by_id = {}
for rid, lvl, sc, fl, mj in db.execute(
        "SELECT rule_id, risk_level, risk_score, flags_json, metrics_json "
        "FROM rule_quality_risks"):
    risk_by_id[rid] = (lvl, sc)
    try:
        acc_by_id[rid] = (json.loads(mj or "{}")
                          .get("deterministic_acceptance_status") or "")
    except Exception:
        acc_by_id[rid] = ""

# 405 valim koos verdikti, riski ja väravaga
rows405 = []
for i, v in enumerate(valim, 1):
    vd = verd.get(i, {})
    lvl, score = risk_by_id.get(v["rule_id"], (None, None))
    acc = acc_by_id.get(v["rule_id"], "")
    gate = ("fail" if acc == "rejected"
            else "review" if acc == "review"
            else "pass" if acc == "accepted" else "?")
    rows405.append({"n": i, "rule_id": v["rule_id"],
                    "segment_id": v["segment_id"], "method": v["method"],
                    "verdict": vd.get("verdict"), "risk": lvl,
                    "risk_score": score, "gate": gate})
n_ok = sum(1 for r in rows405 if r["verdict"] == "ok")
assert len(rows405) == 405 and n_ok == 328, (len(rows405), n_ok)
risk_missing = sum(1 for r in rows405 if r["risk"] is None)
gate_missing = sum(1 for r in rows405 if r["gate"] == "?")

# ------------------------------------------------------------------ T1
print("T1: risk x korrektsus", flush=True)
t1 = {"risk_missing": risk_missing, "levels": {}}
for lvl in ("low", "medium", "high"):
    sub = [r for r in rows405 if r["risk"] == lvl]
    ok = sum(1 for r in sub if r["verdict"] == "ok")
    t1["levels"][lvl] = {"n": len(sub), "ok": ok,
                         "precision": round(ok / len(sub), 4) if sub else None,
                         "wilson95": wilson(ok, len(sub))}
trusted = [r for r in rows405 if r["risk"] in ("low", "medium")]
ok_tr = sum(1 for r in trusted if r["verdict"] == "ok")
t1["trusted_low_medium"] = {
    "n": len(trusted), "ok": ok_tr,
    "precision": round(ok_tr / len(trusted), 4) if trusted else None,
    "wilson95": wilson(ok_tr, len(trusted))}
t1["all"] = {"n": 405, "ok": 328, "precision": round(328 / 405, 4),
             "wilson95": wilson(328, 405)}
# kas riskitase eristab korrektseid? (Fisher, low+medium vs high)
from scipy.stats import fisher_exact  # noqa: E402

_lm_ok = ok_tr
_lm_n = len(trusted)
_hi_ok = sum(1 for r in rows405 if r["risk"] == "high" and r["verdict"] == "ok")
_hi_n = sum(1 for r in rows405 if r["risk"] == "high")
_or, _p = fisher_exact([[_lm_ok, _lm_n - _lm_ok], [_hi_ok, _hi_n - _hi_ok]])
t1["eristusvoime_fisher"] = {
    "low_medium": f"{_lm_ok}/{_lm_n}", "high": f"{_hi_ok}/{_hi_n}",
    "odds_ratio": round(_or, 3), "p_vaartus": round(_p, 4),
    "leid": "riskitase EI erista korrektseid reegleid selles valimis "
            "(80,0% vs 81,0%, p>0,9) - riskiskoor ei ennusta inimverdiktit"}
RESULTS["T1_risk_x_korrektsus"] = t1

# ------------------------------------------------------------------ T2
print("T2: kontrollija pass/review/fail x korrektsus", flush=True)
t2 = {"gate_missing": gate_missing, "gatejaotus": {}, "risttabel": {}}
for g in ("pass", "review", "fail"):
    sub = [r for r in rows405 if r["gate"] == g]
    ok = sum(1 for r in sub if r["verdict"] == "ok")
    t2["gatejaotus"][g] = {"n": len(sub), "ok": ok, "not_ok": len(sub) - ok}
for g in ("pass", "review", "fail"):
    for vd in ("ok", "not_ok"):
        t2["risttabel"][f"{g}/{vd}"] = sum(
            1 for r in rows405 if r["gate"] == g and r["verdict"] == vd)
notok = [r for r in rows405 if r["verdict"] == "not_ok"]
oks = [r for r in rows405 if r["verdict"] == "ok"]
t2["veatuvastus"] = {
    "not_ok_kokku": len(notok),
    "not_ok_review_voi_fail": sum(1 for r in notok if r["gate"] != "pass"),
    "maar": round(sum(1 for r in notok if r["gate"] != "pass") / len(notok), 4)}
t2["liigsed_tagasilukkamised"] = {
    "ok_kokku": len(oks),
    "ok_review_voi_fail": sum(1 for r in oks if r["gate"] != "pass"),
    "maar": round(sum(1 for r in oks if r["gate"] != "pass") / len(oks), 4)}
from scipy.stats import fisher_exact as _fe  # noqa: E402

_pass_ok = sum(1 for r in rows405 if r["gate"] == "pass" and r["verdict"] == "ok")
_pass_n = sum(1 for r in rows405 if r["gate"] == "pass")
_rest_ok = len(oks) - _pass_ok
_rest_n = 405 - _pass_n
_or2, _p2 = _fe([[_pass_ok, _pass_n - _pass_ok], [_rest_ok, _rest_n - _rest_ok]])
t2["eristusvoime_pass_vs_muud_fisher"] = {
    "pass": f"{_pass_ok}/{_pass_n}", "review_fail": f"{_rest_ok}/{_rest_n}",
    "odds_ratio": round(_or2, 3), "p_vaartus": round(_p2, 4),
    "leid": "pass-olek ei erista korrektseid (84,8% vs 80,6%, p=0,65); "
            "vaartus on agregatsioonis, mitte reeglitaseme ennustuses"}
RESULTS["T2_gate_x_korrektsus"] = t2

# ------------------------------------------------------------------ T3
print("T3: segmendi-taseme bootstrap (10 000)", flush=True)
by_seg = defaultdict(list)
for r in rows405:
    by_seg[r["segment_id"]].append(1 if r["verdict"] == "ok" else 0)
clusters = list(by_seg.values())
rng = random.Random(42)
B = 10000
est = []
for _ in range(B):
    ok_b = tot_b = 0
    for _ in range(len(clusters)):
        c = clusters[rng.randrange(len(clusters))]
        ok_b += sum(c)
        tot_b += len(c)
    est.append(ok_b / tot_b)
est.sort()
t3 = {
    "segmente_valimis": len(clusters),
    "reegleid_segmendi_kohta": round(405 / len(clusters), 2),
    "punkthinnang": round(328 / 405, 4),
    "klasterbootstrap95": [round(est[int(0.025 * B)], 4),
                           round(est[int(0.975 * B) - 1], 4)],
    "wilson95_vordlus": wilson(328, 405),
}
# meetodi-kihiline klasterbootstrap: kihid = meetod, klastrid = kihi segmendid
strata = {}
for m in sorted({r["method"] for r in rows405}):
    mrows = [r for r in rows405 if r["method"] == m]
    segm = defaultdict(list)
    for r in mrows:
        segm[r["segment_id"]].append(1 if r["verdict"] == "ok" else 0)
    strata[m] = segm
pop_by_method = {m: v["pop"] for m, v in summary405["per_meetod"].items()}
pop_total = sum(pop_by_method.values())
est_w = []
for _ in range(B):
    prec_w = 0.0
    for m, segm in strata.items():
        cls = list(segm.values())
        ok_b = tot_b = 0
        n_draw = sum(len(c) for c in cls)
        for _ in range(len(cls)):
            c = cls[rng.randrange(len(cls))]
            ok_b += sum(c)
            tot_b += len(c)
        prec_w += (pop_by_method[m] / pop_total) * (ok_b / tot_b)
    est_w.append(prec_w)
est_w.sort()
t3["kihiline_klasterbootstrap95_kaalutud"] = [
    round(est_w[int(0.025 * B)], 4), round(est_w[int(0.975 * B) - 1], 4)]
t3["kihiline_kaalutud_punkthinnang"] = summary405["kaalutud_precision"]
RESULTS["T3_bootstrap"] = t3

# ---------------------------------------------------------- T6 ja T7 ühised
print("T6/T7: gold ja det-reeglid 982 segmendil", flush=True)
gold_label = {r["rule_id"]: r["reconstructed_label"] for r in csv.DictReader(
    open(os.path.join(BASE, "documentation", "cascade_review_provenance_20261026",
                      "review_coverage_1809.csv"),
         encoding="utf-8-sig"), delimiter=";")}
base1809 = {}
for l in open(os.path.join(ANA, "baseline_1809.jsonl"), encoding="utf-8"):
    r = json.loads(l)
    base1809[r["rule_id"]] = r
gold_rules = [{"rule_id": rid, "segment_id": base1809[rid]["segment_id"],
               "text": base1809[rid]["llm_rule"]}
              for rid, lab in gold_label.items()
              if lab == "ok" and rid in base1809]
S982 = sorted({r["segment_id"] for r in base1809.values()})
gold_by_seg = defaultdict(list)
for g in gold_rules:
    gold_by_seg[g["segment_id"]].append(g)

det_raw = json.load(open(os.path.join(ANA, "det_extractor_valim_982.json"),
                         encoding="utf-8"))
seen = set()
det_rules = []
for r in det_raw:
    k = (r["segment_ids"][0], r["rule_text"])
    if k in seen or not (r["rule_text"] or "").strip():
        continue
    seen.add(k)
    lvl, _ = risk_by_id.get(r["rule_id"], (None, None))
    det_rules.append({"rule_id": r["rule_id"], "segment_id": r["segment_ids"][0],
                      "text": r["rule_text"], "method": r["method"],
                      "status": r.get("status"), "risk": lvl})
det_by_seg = defaultdict(list)
for d in det_rules:
    det_by_seg[d["segment_id"]].append(d)
# direct-only hulk dedupeeritakse ERALDI (sama (seg,text) voib esineda
# nii direct kui unique_inferred reana; eraldi dedup annab 3769 reeglit
# ja taastab tapselt artikli 302/1747)
det_direct = []
_seen_d = set()
for r in det_raw:
    if r.get("status") != "direct":
        continue
    k = (r["segment_ids"][0], r["rule_text"])
    if k in _seen_d or not (r["rule_text"] or "").strip():
        continue
    _seen_d.add(k)
    lvl, _ = risk_by_id.get(r["rule_id"], (None, None))
    det_direct.append({"rule_id": r["rule_id"], "segment_id": r["segment_ids"][0],
                       "text": r["rule_text"], "method": r["method"],
                       "status": "direct", "risk": lvl})
det_direct_by_seg = defaultdict(list)
for d in det_direct:
    det_direct_by_seg[d["segment_id"]].append(d)


def forward_match(cands_by_seg):
    """Mitu gold-normil on samal segmendil det-vaste (gold-katvus >= 0.5)."""
    matched = 0
    n_match = Counter()
    for g in gold_rules:
        gw = set(content(g["text"]))
        if not gw:
            continue
        n_m = sum(1 for d in cands_by_seg.get(g["segment_id"], [])
                  if (lambda cw: len(gw & cw) / len(gw) if cw else 0.0
                      )(set(content(d["text"]))) >= 0.5)
        n_match[min(n_m, 5)] += 1
        if n_m:
            matched += 1
    return matched, n_match


# --- T6: etalon vs det (mõlemad suunad; artikli 302 taastub direct-only hulgal) ---
fwd_matched, gold_n_match = forward_match(det_by_seg)
fwd_direct, _ = forward_match(det_direct_by_seg)
rev_matched = 0
for d in det_rules:
    dw = set(content(d["text"]))
    if not dw:
        continue
    best = 0.0
    for g in gold_by_seg.get(d["segment_id"], []):
        gw = set(content(g["text"]))
        if not gw:
            continue
        c = len(dw & gw) / len(dw)
        if c > best:
            best = c
    if best >= 0.5:
        rev_matched += 1
t6 = {
    "gold_ok_kinnitatud": len(gold_rules),
    "gold_segmente": len(gold_by_seg),
    "det_reegleid_unikaalseid": len(det_rules),
    "det_reegleid_direct_only": sum(len(v) for v in det_direct_by_seg.values()),
    "forward_gold_kaetud_koik_staatused": fwd_matched,
    "forward_recall_koik": round(fwd_matched / len(gold_rules), 4),
    "forward_gold_kaetud_direct_only": fwd_direct,
    "forward_recall_direct_only": round(fwd_direct / len(gold_rules), 4),
    "forward_katmata_direct_only": len(gold_rules) - fwd_direct,
    "reverse_det_kask_vastega": rev_matched,
    "reverse_det_ilma_vasteta": len(det_rules) - rev_matched,
    "reverse_ilma_vasteta_osakaal": round(1 - rev_matched / len(det_rules), 4),
    "gold_mitu_det_vastet_jaotus": {str(k): gold_n_match[k] for k in sorted(gold_n_match)},
    "moot": "gold sisusonade osa, mille parim samasegmendiline kandidaat katab >= 0.5",
    "artikli_nimetus_kontroll": {
        "det_recall_vs_cascade_json": {"n_ok": 1747, "matched_05": 302,
                                       "recall_05": 0.1729},
        "minu_direct_only": fwd_direct,
        "taastub": fwd_direct == 302,
        "selgitus": ("artikli 302/1747=17,3% kasutab AINULT staatusega 'direct' "
                     "det-reegleid; koos 'unique_inferred' (825 rida, dedup-jarel "
                     "+386 reeglit) on tulem 328/1747=18,8%. Tapsuse valimi "
                     "populatsioon (4147) sisaldab inferred-reegleid (valimis 40/405), "
                     "kuid avaldatud recall neid ei sisalda - populatsioonid EI ole "
                     "samad."),
    },
}
RESULTS["T6_etalon_vs_det"] = t6

# --- T7: triviaalne modaalverb-baasmeetod ---
print("T7: triviaalne baasmeetod", flush=True)
segtext = {}
with open(os.path.join(BASE, "out", "segments.jsonl"), encoding="utf-8") as f:
    for line in f:
        r = json.loads(line)
        segtext[r["segment_id"]] = r["text"]
ovp = os.path.join(ANA, "source_overrides.jsonl")
if os.path.exists(ovp):
    with open(ovp, encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            segtext[r["segment_id"]] = r["text"]

SENT_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")
MODAL_RX = re.compile(
    r"\b(?:shall|must|may|should|can|could|might|would|will|"
    r"can'?t|cannot|mustn'?t|shan'?t)\b", re.I)


def seg_sentences(sid):
    out = []
    for s in SENT_SPLIT.split(segtext.get(sid, "") or ""):
        s = s.strip()
        if len(s) >= 10 and len(s.split()) >= 5:
            out.append(s)
    return out


modal_sents_by_seg = {}
n_sents_all = n_modal = 0
for sid in S982:
    ss = seg_sentences(sid)
    ms = [s for s in ss if MODAL_RX.search(s)]
    modal_sents_by_seg[sid] = ms
    n_sents_all += len(ss)
    n_modal += len(ms)

# baasmeetme recall goldi suhtes
base_matched = 0
for g in gold_rules:
    if cov_match(modal_sents_by_seg.get(g["segment_id"], []), g["text"]) >= 0.5:
        base_matched += 1
# baasmeetme "FP-ülempiir": modaallaused ilma gold-vasteta segmendis
modal_no_gold = 0
for sid in S982:
    for s in modal_sents_by_seg[sid]:
        if cov_match([g["text"] for g in gold_by_seg.get(sid, [])], s) < 0.5 \
                and all(len(set(content(g["text"])) & set(content(s))) /
                        max(len(set(content(s))), 1) < 0.5
                        for g in gold_by_seg.get(sid, [])):
            modal_no_gold += 1

# meie ekstraktori variandid
det_lm_by_seg = defaultdict(list)
for d in det_rules:
    if d["risk"] in ("low", "medium"):
        det_lm_by_seg[d["segment_id"]].append(d)
fb_sents_by_seg = defaultdict(list)
n_fb_rows = 0
S982_SET = set(S982)
for line in open(os.path.join(
        BASE, "out", "segments_healed_full_rules_iter19_allhints.jsonl"),
        encoding="utf-8"):
    r = json.loads(line)
    if r.get("method") == "hint_fallback" and r.get("segment_id") in S982_SET:
        s = (r.get("source_sentence") or "").strip()
        if s:
            fb_sents_by_seg[r["segment_id"]].append(s)
            n_fb_rows += 1


def recall_with(cands_by_seg):
    m = 0
    for g in gold_rules:
        if cov_match(cands_by_seg.get(g["segment_id"], []), g["text"]) >= 0.5:
            m += 1
    return m


v1 = recall_with({s: [d["text"] for d in det_by_seg.get(s, [])] for s in S982})
v1d = recall_with({s: [d["text"] for d in det_direct_by_seg.get(s, [])]
                   for s in S982})
v2 = recall_with({s: [d["text"] for d in det_lm_by_seg.get(s, [])] for s in S982})
v3 = recall_with({s: [d["text"] for d in det_by_seg.get(s, [])]
                      + fb_sents_by_seg.get(s, []) for s in S982})
t7 = {
    "laused_S982": n_sents_all,
    "modaalsed_lausad": n_modal,
    "modaalsete_osakaal_lausetest": round(n_modal / n_sents_all, 4),
    "fallback_lauseid_S982": n_fb_rows,
    "baas_meetod": {
        "kirjeldus": "lause sisaldab modaalverbi (shall/must/may/should/can/could/"
                     "might/would/will/can't/cannot/mustn't/shan't) -> norm",
        "recall_gold": base_matched,
        "recall_maar": round(base_matched / len(gold_rules), 4),
        "modaalseid_lauseid_ilma_gold_vasteta": modal_no_gold,
        "fp_ulempiir_osakaal": round(modal_no_gold / n_modal, 4),
    },
    "meie_ekstraktor": {
        "v1_struktureeritud_iga_risk": {"gold_kaetud": v1,
                                        "recall": round(v1 / len(gold_rules), 4),
                                        "reegleid": len(det_rules)},
        "v1b_direct_only_artikli_moot": {
            "gold_kaetud": v1d, "recall": round(v1d / len(gold_rules), 4),
            "reegleid": sum(len(v) for v in det_direct_by_seg.values()),
            "markus": "artikli 17,3% vastab ainult-direct hulgale"},
        "v2_ainult_low_medium": {"gold_kaetud": v2,
                                 "recall": round(v2 / len(gold_rules), 4),
                                 "reegleid": sum(len(v) for v in det_lm_by_seg.values())},
        "v3_kaasa_fallback": {"gold_kaetud": v3,
                              "recall": round(v3 / len(gold_rules), 4)},
    },
    "markus_fp": ("982 segmendil pole negatiivseid märgendusi; 'FP-ülempiir' "
                  "eeldab, et kaskaadi etalon on ammendav — tegelik FP-määr "
                  "on madalam, sest etalon pole täielik."),
}
RESULTS["T7_baasmeetod"] = t7

# ------------------------------------------------------------------ T11
print("T11: lausepikkused", flush=True)
from deterministic_rule_risk import finalize_risk  # noqa: E402

fb_sents = set()
trusted_sents = set()
covered_sents = set()
for line in open(os.path.join(
        BASE, "out", "segments_healed_full_rules_iter19_allhints.jsonl"),
        encoding="utf-8"):
    r = json.loads(line)
    m = r.get("method")
    s = (r.get("source_sentence") or "").strip()
    if not s:
        continue
    if m == "hint_fallback":
        fb_sents.add(s)
    else:
        covered_sents.add(s)
        lvl = finalize_risk(r.get("flags") or [], {}).get("risk_level")
        if lvl in ("low", "medium"):
            trusted_sents.add(s)


def wlen_stats(sents):
    ls = sorted(len(s.split()) for s in sents)
    if not ls:
        return None
    n = len(ls)
    return {"n": n, "mediaan": ls[n // 2] if n % 2 else (ls[n // 2 - 1] + ls[n // 2]) / 2,
            "kvartiilid": [ls[int(0.25 * (n - 1))], ls[int(0.5 * (n - 1))],
                           ls[int(0.75 * (n - 1))]],
            "p90": ls[int(0.9 * (n - 1))],
            "keskmine": round(sum(ls) / n, 2)}


bands = [(1, 10), (11, 20), (21, 30), (31, 50), (51, 10 ** 9)]
band_stats = {}
for lo, hi in bands:
    cov_n = sum(1 for s in covered_sents if lo <= len(s.split()) <= hi)
    fb_n = sum(1 for s in fb_sents if lo <= len(s.split()) <= hi)
    tot = cov_n + fb_n
    band_stats[f"{lo}-{hi if hi < 10**9 else 'max'}"] = {
        "kaetud_lauseid": cov_n, "fallback_lauseid": fb_n,
        "katmise_osakaal": round(cov_n / tot, 4) if tot else None}
t11 = {
    "markus_23213": ("artikli 23,213 vihjega lauset pärineb varasema iteratsiooni "
                     "auditist (hint_norule_analysis_summary.json: vihjeid=23213, "
                     "reegliga=1791); iter19 seisuga fallback-lauseid 21 203 rida / "
                     f"{len(fb_sents)} unikaalset"),
    "fallback_vihjelaused_unikaalsed": wlen_stats(fb_sents),
    "reegliga_kaetud_laused": wlen_stats(covered_sents),
    "trusted_low_medium_lahtelaused": wlen_stats(trusted_sents),
    "katvus_pikkusriba_kaupa": band_stats,
}
RESULTS["T11_lausepikkused"] = t11

# ------------------------------------------------------------------ T4
t4_src = json.load(open(os.path.join(BASE, "out", "genre_triggers_reeval.json"),
                        encoding="utf-8"))["codeaccord"]
hits, n_ca = t4_src["pos_hit_off"], t4_src["n"]
t4 = {
    "n": n_ca, "hits": hits,
    "tapse_protsent": round(100 * hits / n_ca, 4),
    "ymardus_1koht": round(100 * hits / n_ca, 1),
    "salvestatud_recall_off": t4_src["recall_off"],
    "topelt_ymarduse_tee": "0.850467->0.8505 (4 kohta) -> 85.05% -> 85.1%",
    "parandatud_leid": f"{hits}/{n_ca} = 85.0% (mitte 85,1%)",
    "kontroll_820": f"820/{n_ca} = {round(100 * 820 / n_ca, 2)}%",
}
RESULTS["T4_codeaccord"] = t4

# ------------------------------------------------------------------ T5
def _norm(t):
    return re.sub(r"\W+", " ", t.lower()).strip()


mk = [json.loads(l) for l in open(
    os.path.join(ANA, "_detektor_data", "exttest_minkova.jsonl"), encoding="utf-8")]
mk_neg = {_norm(r["text"]) for r in mk if r["label"] == 0}
mk_all = {_norm(r["text"]) for r in mk}
gr = list(csv.DictReader(open(os.path.join(
    BASE, "ext_corpora", "graham_contract_review", "data", "norm_dataset.csv"),
    encoding="utf-8-sig")))
gr_neg = {_norm(r["text"]) for r in gr if r["norm"] == "0"}
mo = list(csv.DictReader(open(os.path.join(
    ANA, "_detektor_data", "minkova_original_df.csv"),
    encoding="utf-8", errors="replace")))
annot = Counter(r["annotator"] for r in mo)
maas = list(csv.DictReader(open(os.path.join(
    BASE, "ext_corpora", "maastricht_deontic", "df_a1.csv"), encoding="utf-8")))
maas_t = {_norm(r["text"]) for r in maas}
t5 = {
    "valimi_183_neg_allikas": "analysis/judge_improvement_20261007/_detektor_data/exttest_minkova.jsonl",
    "ehitaja": "_detektor_andmed.py: majority vote ule annotaatorite "
               "(minkova_original_df.csv, 1919 rida)",
    "annotaatorid": dict(annot),
    "zanr": "EL oigusaktid (lower-case, numbrid maskitud)",
    "graham_neg_n": len(gr_neg),
    "kattuvus_graham_neg": len(gr_neg & mk_neg),
    "kattuvus_graham_neg_kogu_minkovaga": len(gr_neg & mk_all),
    "maastricht_df_a1_kattuvus_minkova_orig": len(
        {_norm(r['text']) for r in mo} & maas_t),
    "maastricht_df_a1_n": len(maas_t),
    "jarel": ("183=183 on arvude kokkulangemine, mitte sama andmestik; "
              "0 teksti kattub. 'Sõltumatu annotatsioon' on minkova_ext "
              "(3 annotaatorit, majority vote; sama aluskorpus nagu Maastrichti "
              "DataverseNL doi:10.34894/D9AKUS, 200/210 df_a1 teksti leidub)."),
}
RESULTS["T5_183_negatiivi"] = t5

# ------------------------------------------------------------------ T8
iter19_methods = Counter()
for line in open(os.path.join(
        BASE, "out", "segments_healed_full_rules_iter19_allhints.jsonl"),
        encoding="utf-8"):
    iter19_methods[json.loads(line).get("method") or "?"] += 1
t8 = {
    "soft_modal_iter19_taiskorpus": iter19_methods.get("soft_modal", 0),
    "valimipopulatsiooni_meetodid": dict(Counter(d["method"] for d in det_rules)),
    "soft_modal_valimipopulatsioonis": sum(
        1 for d in det_rules if d["method"] == "soft_modal"),
    "soft_lipu_vaikimisi": "RULE_EXTRACTOR_ENABLE_SOFT vaikimisi '0' "
                           "(rule_extractor.py:5164,9429,10242)",
    "jareldus": ("soft_modal-reeglid renderduvad ainult RULE_EXTRACTOR_ENABLE_SOFT=1 "
                 "korral; 982-segmendi hindamispopulatsioon (ja 405 valim) on "
                 "tehtud kova passiga (7 kova meetodit), seega soft_modal (120 "
                 "reeglit taiskorpusel) ei kuulunud valimiraami ega tabelisse 1."),
}
RESULTS["T8_soft_modal"] = t8

# ------------------------------------------------------------------ T9
stab = [json.loads(l) for l in open(os.path.join(BASE, "out", "a_tier_stability.jsonl"),
                                    encoding="utf-8")]
moved = [r for r in stab if r["new_status"] != "accepted/low"]
new_flags_moved = Counter()
for r in moved:
    new_flags_moved.update(set(r.get("new_flags") or []) - set(r.get("old_flags") or []))
t9 = {
    "allikas": "out/a_tier_stability.jsonl (measure_a_tier_stability.py)",
    "baas_A_tase_low": len(stab),
    "liikunud_kokku": len(moved),
    "osakaal": round(len(moved) / len(stab), 4),
    "jaotus": dict(Counter(r["new_status"] for r in moved)),
    "klassifikatsioon": {
        "rule_not_reproduced": "reegel ei taastoodu praeguse versiooniga - tegelik kadumine (24)",
        "rejected/high_voi_review/high": "värav/riski karmistumine - allahindlus (21)",
        "accepted/high_voi_medium": "väljund endiselt accepted, riskitaseme tõus (15)",
    },
    "uued_lipud_liikunutel": dict(new_flags_moved.most_common(12)),
    "markus_2427": ("artikli '2,8% (68/2427)' baasi 2427 (2122 low + 305 medium) "
                    "moodu faili ei leitud; failipõhine mõõt on 60/2122 = 2,83% "
                    "(ainult low-risk A-tase)."),
}
RESULTS["T9_stabiilsus"] = t9

# ------------------------------------------------------------------ T10
import deterministic_rule_risk as drr  # noqa: E402

t10 = {
    "risk_version": drr.RISK_VERSION,
    "laved": {"high_kui_score>=": drr.HIGH_RISK_SCORE,
              "medium_kui_score>=": drr.MEDIUM_RISK_SCORE,
              "low": "score < 2",
              "automaatne_high": "semantic/acceptance status in {fail, review, rejected}"},
    "vaikimisi_kaal_tundmatule_lipule": 2,
    "kaalude_jaotus": dict(Counter(drr._FLAG_WEIGHTS.values())),
    "kaalud_tais": dict(sorted(drr._FLAG_WEIGHTS.items(), key=lambda kv: (-kv[1], kv[0]))),
    "artikli_vaste_markus": ("retsensiooni p.4 'lävi 8 punkti' ei vasta koodile: "
                             "praegune lävi high=5, medium=2 (deterministic_rule_risk.py "
                             "v5.5); artikkel peab ütlema, millise versiooni lävi on 8, "
                             "või parandama arvu."),
}
RESULTS["T10_riskikaalud"] = t10

# ------------------------------------------------------- kontekst-arvud
RESULTS["kontekst"] = {
    "valimi_riskijaotus_vs_korpus": {
        "valim405": dict(Counter(r["risk"] for r in rows405)),
        "S982_det_4155": dict(Counter(d["risk"] for d in det_rules)),
        "markus": "valim on 95% high-risk; korpuse struktureeritud reeglitest "
                  "on low+medium 20,5% (iter19: 2427/11811) - valim EI esinda "
                  "korpuse riskijaotust",
    },
    "S982_koostis": {
        "segmente": len(S982),
        "gold_ok_1747_segmente": len(gold_by_seg),
        "det_reegleid_unikaalseid": len(det_rules),
        "artikli_4147_vs_faili_4155": "8 reegli erinevus (0,19%) - "
                                      "valimiraami versiooninihe",
    },
}

with open(OUT, "w", encoding="utf-8") as f:
    json.dump(RESULTS, f, ensure_ascii=False, indent=2)
print("VALMIS ->", OUT, flush=True)
print(json.dumps({k: v for k, v in RESULTS.items() if k.startswith("T")},
                 ensure_ascii=False, indent=1)[:4000], flush=True)
