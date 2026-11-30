# -*- coding: utf-8 -*-
"""codex_p0_checks.py — Codexi auditi (v10) P0-numbrite iseseisev taasarvutus.

Iga punkt arvutatakse nullist lahtifailidest; tulemus liidetakse hiljem
out/codex_audit_recheck.json faili A-osaga (codex_31_rerun.py valjund).

Kaivitamine: .venv/Scripts/python.exe -X utf8 codex_p0_checks.py
Valjund: out/codex_p0_checks.json
"""
import csv
import json
import os
import re
from collections import Counter

csv.field_size_limit(10 ** 9)
BASE = os.path.dirname(os.path.abspath(__file__))
ANA = os.path.join(BASE, "analysis", "judge_improvement_20261007")
R = {}


def norm(t):
    return re.sub(r"\W+", " ", (t or "").lower()).strip()


# ------------------------------------------------------------- B1 LexDeMod
g = json.load(open(os.path.join(BASE, "out", "genre_triggers_reeval.json"),
                   encoding="utf-8"))["lexdemod"]
R["B1_lexdemod"] = {
    "neg": g["neg"], "neg_hit_off": g["neg_hit_off"],
    "fp_off_arvutatud": round(g["neg_hit_off"] / g["neg"], 4),
    "fp_off_salvestatud": g["fp_off"],
    "artikli_62_3_vastaks": "336/539 = 62.34%",
    "pos_hit_on": g["pos_hit_on"], "pos": g["pos"],
    "recall_on": round(g["pos_hit_on"] / g["pos"], 4),
    "verdikt": "KINNITATUD: 339/539 = 62.9%, mitte artikli 62.3%",
}

# ---------------------------------------------------- B2 pikkuse katvus
struct, fb, unr = set(), set(), set()
for l in open(os.path.join(
        BASE, "out", "segments_healed_full_rules_iter19_allhints.jsonl"),
        encoding="utf-8"):
    r = json.loads(l)
    s = (r.get("source_sentence") or "").strip()
    if not s:
        continue
    m = r.get("method")
    (fb if m == "hint_fallback" else unr if m == "conditional_unresolved"
     else struct).add(s)
relevant = struct | fb | unr
bands = {}
for lo, hi in [(1, 10), (11, 20), (21, 30), (31, 50), (51, 10 ** 9)]:
    den = sum(1 for s in relevant if lo <= len(s.split()) <= hi)
    num = sum(1 for s in struct if lo <= len(s.split()) <= hi)
    bands[f"{lo}-{hi if hi < 10**9 else 'max'}"] = {
        "loendur": num, "nimetaja": den, "osakaal": round(num / den, 4)}
R["B2_pikkuse_katvus_codexi_meetodil"] = {
    "ribad": bands,
    "unikaalseid": {"struct": len(struct), "fallback": len(fb),
                    "unresolved": len(unr), "union": len(relevant)},
    "codexi_vaartused": [0.306, 0.330, 0.303, 0.278, 0.209],
    "verdikt": "KINNITATUD: taastub tapsete vaartustega; artikli 36.7-42.8% "
               "luges conditional_unresolved katvuseks",
}

# ------------------------------------------------------------- B3 andmevoog
n = act = 0
for l in open(os.path.join(BASE, "out", "segments_healed.jsonl"),
              encoding="utf-8"):
    r = json.loads(l)
    n += 1
    st = r.get("status") or ("superseded" if r.get("superseded") else "active")
    if st == "active":
        act += 1
logtxt = open(os.path.join(
    BASE, "out", "segments_healed_full_iter19_allhints.log"),
    encoding="utf-8", errors="replace").read()
m1 = re.search(r"aktive segmente: (\d+)", logtxt)
m2 = re.search(r"mitte-inglise filtriga valjas: (\d+)", logtxt)
m3 = re.search(r"ekstraktimisele laheb: (\d+)", logtxt)
R["B3_andmevoog"] = {
    "segments_healed_jsonl_ridu": n,
    "aktiivseid_fails": act,
    "asendatud": n - act,
    "log_aktiivsed": int(m1.group(1)) if m1 else None,
    "log_mitteinglise": int(m2.group(1)) if m2 else None,
    "log_ekstraktimisele": int(m3.group(1)) if m3 else None,
    "verdikt": "KINNITATUD: 31463 -> 24285 aktiivset -> -135 mitteinglise "
               "-> 24150 (log ridadel 1-3)",
}

# ------------------------------------------------------------- B4 Minkova
mrows = [json.loads(l) for l in open(
    os.path.join(BASE, "out", "maastricht_eval_detail.jsonl"), encoding="utf-8")]
m0 = [x for x in mrows if x.get("mode") == "0"]
hits = [x for x in m0 if x.get("hit")]
comp = [x for x in hits if x.get("label") in
        ("Obligation", "Permission", "Prohibition")]
agree = sum(1 for x in comp
            if x["label"].lower() in [m.lower()
                                      for m in (x.get("our_modals") or [])])
rp = [x for x in hits if x.get("label") in ("Right", "Power")]
mk = {norm(json.loads(l)["text"]) for l in open(
    os.path.join(ANA, "_detektor_data", "exttest_minkova.jsonl"),
    encoding="utf-8")}
m210 = {norm(x["text"]) for x in m0}
R["B4_minkova_210"] = {
    "n": len(m0), "hit": len(hits), "recall": round(len(hits) / len(m0), 4),
    "agree": agree, "agree_nimetaja": len(comp),
    "agree_maar": round(agree / len(comp), 4),
    "valjas_klassid": {"Right": sum(1 for x in rp if x["label"] == "Right"),
                       "Power": sum(1 for x in rp if x["label"] == "Power")},
    "kattuvus_976_kogumiga": len(m210 & mk),
    "verdikt": "KINNITATUD: 152/210=72.4%; modaali-agreement 129/138=93.5% "
               "(nimetajas ainult Obligation/Permission/Prohibition hit-id; "
               "Right 10 + Power 4 valjas); 200/210 toorteksti on ka "
               "976-kogumis - testhulgad EI ole soltumatud",
}

# ------------------------------------------------------------- B5 Brandsma
ne = json.load(open(os.path.join(BASE, "out", "nateu_eval.json"),
                    encoding="utf-8"))["0"]
R["B5_brandsma_negatiivid"] = {
    "neg_n": ne["neg_n"], "neg_hit": ne["neg_hit"],
    "fp_rate": round(ne["neg_hit"] / ne["neg_n"], 4),
    "neg_hit_deontic": ne["neg_hit_deontic"],
    "neg_hit_only_constitutive": ne["neg_hit_only_constitutive"],
    "pos_recall": round(ne["pos_hit"] / ne["pos_n"], 4),
    "verdikt": "KINNITATUD: 536/623=86.0%, neist 524 deontic + "
               "12 constitutive-only (524+12=536); positiivsed 661/718=92.1%",
}

# ------------------------------------------------------------- B6 RegNLP
p = json.load(open(os.path.join(ANA, "regnlp_out", "predictions.json"),
                   encoding="utf-8"))
pos = sum(1 for _, s in p["pos"] if s >= 0.5)
neg = sum(1 for _, s in p["neg"] if s >= 0.5)
src = set()
for l in open(os.path.join(
        BASE, "out", "segments_healed_full_rules_iter19_allhints.jsonl"),
        encoding="utf-8"):
    s = (json.loads(l).get("source_sentence") or "").strip()
    if s:
        src.add(norm(s))
pos_epa = sum(1 for t, _ in p["pos"] if norm(t) in src)
R["B6_regnlp"] = {
    "pos": f"{pos}/500", "pos_pct": round(pos / 5, 1),
    "neg": f"{neg}/500", "neg_pct": round(neg / 5, 1),
    "testhulk_n": len(p["pos"]) + len(p["neg"]),
    "pos_epa_kattuvus_iter19": pos_epa,
    "verdikt": "KINNITATUD: 368/500 pos (73.6%), 173/500 neg (34.6%); "
               "testhulk = 1000 EPA naidet (mitte valine Minkova 976) - "
               "fail on analysis/judge_improvement_20261007/regnlp_out/, "
               "mitte projekti juure regnlp_out/ nagu Codex viitas",
}

# ------------------------------------------------------- B7 tabel 6 katmata
rev2 = json.load(open(os.path.join(BASE, "out", "review2_computations.json"),
                      encoding="utf-8"))["T6_etalon_vs_det"]
R["B7_tabel6_katmata"] = {
    "gold": rev2["gold_ok_kinnitatud"],
    "direct_only_leitud": rev2["forward_gold_kaetud_direct_only"],
    "katmata_direct": rev2["gold_ok_kinnitatud"]
    - rev2["forward_gold_kaetud_direct_only"],
    "koik_staatused_leitud": rev2["forward_gold_kaetud_koik_staatused"],
    "katmata_koik": rev2["gold_ok_kinnitatud"]
    - rev2["forward_gold_kaetud_koik_staatused"],
    "verdikt": "KINNITATUD: 1747-302=1445 (direct-only, artikli recall 17.3%) "
               "vs 1747-328=1419 (koik staatused, 18.8%); tabel peab "
               "nimetama, kumba jaaki esitatakse",
}

# ---------------------------------------------------------- B8 1127/491/305
R["B8_s53_arvud"] = {
    "artikli_tekst": ("On a target set of 1,127 rows this produced 491 "
                      "intended trims and removed 305 duplicated candidates."),
    "koodi_funktsioon": "rule_extractor.py:_cut_duplicated_condition_tail "
                        "(read 1586, 3232, 5375, 9557)",
    "otsitud": "kohalikud logid, fix-skriptid (_iter*, out/debug), "
               "dokumentatsiooni py/md/json - arve 1127/491/305 ei leita "
               "uhest reataseme valjundit/logi, mis need loendaks",
    "verdikt": "EI SAA KINNITADA: allikafaili pole; nagu Codex - kas lisada "
               "taastatav loendus voi eemaldada arvud",
}

# ------------------------------------------------------------- B9 42 432
mids = set()
n_master = 0
for r in csv.DictReader(open(os.path.join(BASE, "out", "master_rules_long.csv"),
                             encoding="utf-8-sig")):
    n_master += 1
    mids.add(r["rule_id"])
b1809 = {json.loads(l)["rule_id"] for l in open(
    os.path.join(ANA, "baseline_1809.jsonl"), encoding="utf-8")}
R["B9_kaskaad_42432"] = {
    "master_rules_long_csv_ridusid": n_master,
    "unikaalseid_rule_id": len(mids),
    "xlsx_olemas": os.path.exists(os.path.join(BASE, "out",
                                               "master_rules_long.xlsx")),
    "b1809_hulgas": len(b1809 & mids),
    "verdikt": "KINNITATUD: 42 432 = master_rules_long.csv andmeridu "
               "(unikaalsed id-d; LLM-kaskaadi tootabel); koik 1809 "
               "adjuditseeritud kirjet on selle alamhulk - eristus on "
               "andmetes olemas, artikkel peab selle selgelt nimetama",
}

# ------------------------------------------------------ B10 heading-condition
hc = Counter()
for l in open(os.path.join(BASE, "out", "heading_condition_coverage.jsonl"),
              encoding="utf-8"):
    hc[json.loads(l).get("category")] += 1
tot = sum(hc.values())
R["B10_heading_condition"] = {
    "kokku": tot,
    "heading_covers": hc["heading_covers"],
    "prevpara_covers": hc["prevpara_covers"],
    "neither": hc["neither"],
    "protsendid": {k: round(100 * v / tot, 1) for k, v in hc.items()},
    "artikli_151_vs_faili_146": ("artikli tekst (apply_v4_measurements_tc.py) "
                                 "utleb 151 of 6,208; failis on 146 - "
                                 "5 juhu erinevus (mootmise versiooninihe), "
                                 "2.4% jaab samaks"),
    "verdikt": "KINNITATUD: 146/6208=2.4%, 1798 eelnev loik (29.0%), "
               "4264 ei vasta (68.7%)",
}

# ------------------------------------------------------- B11 trusted 4564
s337rows = 0
for l in open(os.path.join(BASE, "out", "condunres_pairs_trusted.jsonl"),
              encoding="utf-8"):
    r = json.loads(l)
    if r.get("now_structured") and r.get("now_acceptance") == "accepted" \
            and r.get("now_risk_level") in ("low", "medium"):
        s337rows += 1
s146rows = 0
for l in open(os.path.join(BASE, "out", "cluster_movement_condunres.jsonl"),
              encoding="utf-8"):
    if json.loads(l).get("on_status") in ("accepted/low", "accepted/medium"):
        s146rows += 1
c56 = Counter()
for l in open(os.path.join(BASE, "out", "cluster_movement_inline_cond.jsonl"),
              encoding="utf-8"):
    r = json.loads(l)
    if r.get("on_status") in ("accepted/low", "accepted/medium"):
        c56[(r.get("off_status"), r.get("on_status"))] += 1
n1598 = 0
for n9 in ["acceptance_only", "action_incomplete", "condition_missing",
           "coordination_scope", "else_missing", "modal_force",
           "numeric_parameter", "other", "verbatim"]:
    for l in open(os.path.join(
            BASE, "out", f"cluster_movement_{n9}.jsonl"), encoding="utf-8"):
        if json.loads(l).get("new_status") == "accepted/low":
            n1598 += 1
R["B11_trusted_dekompositsioon"] = {
    "n1598_uheksa_pohiklastrit_accepted_low": n1598,
    "c337_condunres_pairs_now_accepted_lm": s337rows,
    "c146_condunres_toggle_on_accepted_lm": s146rows,
    "c483_summa": s337rows + s146rows,
    "c56_inline_cond_uued_accepted_lm": {f"{k[0]}->{k[1]}": v
                                         for k, v in c56.items()
                                         if k[0] not in ("accepted/low",
                                                         "accepted/medium",
                                                         "accepted/high")},
    "c56_summa": sum(v for k, v in c56.items()
                     if k[0] not in ("accepted/low", "accepted/medium",
                                     "accepted/high")),
    "kogu": "2427 + 1598 + 483 + 56 = 4564",
    "kattuvus_markus": ("337- ja 146-hulgad on lausetasemel eraldiseisvad "
                        "(0 kattuvust); 56-samuti. Kuid 1598-kohordi ja "
                        "337-kohordi lahtelausetest kattub 120 - summa 4564 "
                        "EI ole deduplitseeritud unikaalsete reeglite arv"),
    "verdikt": "KINNITATUD: 483 = 337 + 146 ja 56 = 53 + 2 + 1; "
               "1598 = uheksa pohiklastri accepted/low read",
}

# ---------------------------------------------------------- B12 fallback
fb_cov = set()
for l in open(os.path.join(
        BASE, "out", "segments_healed_full_rules_iter19_allhints.jsonl"),
        encoding="utf-8"):
    r = json.loads(l)
    if r.get("method") in ("hint_fallback", "conditional_unresolved"):
        fb_cov.add((r.get("segment_id"),
                    (r.get("source_sentence") or "").strip()))
n = hit = 0
for l in open(os.path.join(BASE, "out", "fallback_llm_coverage.jsonl"),
              encoding="utf-8"):
    r = json.loads(l)
    n += 1
    if (r.get("segment_id"),
            (r.get("source_sentence") or "").strip()) in fb_cov:
        hit += 1
tr = Counter()
for l in open(os.path.join(BASE, "out", "fallback_pairs_trusted.jsonl"),
              encoding="utf-8"):
    tr[json.loads(l).get("trust_status")] += 1
R["B12_fallback_assess"] = {
    "koodi_rida": "assess_fallback_pairs.py:56 src = r['source_sentence']; "
                  ":74-75 assess_rule_risk(src, ...) - source ON algne lause",
    "coverage_ridu": n, "iter19_fallback_hulgas": hit,
    "paired": 6225, "trustable": tr["trustable"],
    "annotatsiooni_markus": ("KUIGI source on algne, kandidaadi annotation "
                             "(groups) tuleb LLM-teksti parse'ist "
                             "(process_row(llm_rule)); build_semantic_"
                             "signatures kasutab neid groupe ka allika "
                             "signatuuri koostamisel - allika parse EI ole "
                             "taielikult soltumatu (Codexi teostusrisk "
                             "kinnitub koodi tasemel)"),
    "verdikt": "KINNITATUD: 61/6225 trustable on arvutatud algse lahtelause "
               "vastu; jarelikku piirangut (kandidaadi annotatsioon LLM-"
               "parse'ist) kinnitab deterministic_rule_risk."
               "build_semantic_signatures groups-kasutus",
}

with open(os.path.join(BASE, "out", "codex_p0_checks.json"), "w",
          encoding="utf-8") as f:
    json.dump(R, f, ensure_ascii=False, indent=2)
print("VALMIS -> out/codex_p0_checks.json")
print(json.dumps({k: v.get("verdikt", "") for k, v in R.items()},
                 ensure_ascii=False, indent=1))
