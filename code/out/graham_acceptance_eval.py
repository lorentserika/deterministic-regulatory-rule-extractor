# -*- coding: utf-8 -*-
"""graham_acceptance_eval.py — Graham, Soltani & Isiaq (2023) lepingukorpus
läbi deterministlik ekstraktor KOOS D0-D4 acceptance-hindamisega.

Sisendid (GPL-3.0, ext_corpora/graham_contract_review/data/):
  gold_standard.csv  — 1664 gold-normi (multi-label: obligation/permission/prohibition)
  norm_dataset.csv   — norm=0 read (183 mitte-normi, FP-signaal)

Toru (sama mis iter19 ja graham_eval.py):
  rx.process_row(text)  -> reeglid
  rx._build_deontic(rule) -> deontic-komponendid
  assess_rule_risk(source_sentence, rule_text, deontic, annotation, method)
      -> risk['metrics']['deterministic_acceptance_status'] in
         {accepted, review, rejected}  (D0-D4 värav, D0_D4_VERSION 1.1)
Konfiguratsioon: kõva pass (ENABLE_SOFT=0), žanri-triggerid SEES
(GENRE_TRIGGERS=1) — sama, mis artikli numbritel (recall 60,5%).

Väljundid:
  out/graham_acceptance_eval.jsonl     — kirje kaupa
  out/graham_acceptance_summary.json   — koondarvud
  out/graham_acceptance_report.md      — aruanne

Käivitus:
  RULE_EXTRACTOR_GPU=1 .venv/Scripts/python.exe -X utf8 out/graham_acceptance_eval.py
Skript on taaskäivitatav: juba jsonl-is olevad id-d jäetakse vahele.
"""
import ast
import csv
import json
import os
import sys
import time
from collections import Counter

os.environ["RULE_EXTRACTOR_INPUT_XLSX"] = "nonexistent.xlsx"
os.environ["RULE_EXTRACTOR_ENABLE_SOFT"] = "0"
os.environ["RULE_EXTRACTOR_GENRE_TRIGGERS"] = "1"

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(BASE, "ext_corpora", "graham_contract_review", "data")
sys.path.insert(0, BASE)

OUT_JSONL = os.path.join(BASE, "out", "graham_acceptance_eval.jsonl")
OUT_SUMMARY = os.path.join(BASE, "out", "graham_acceptance_summary.json")
OUT_REPORT = os.path.join(BASE, "out", "graham_acceptance_report.md")

ARTICLE_RECALL = 0.605   # genre-trigerid sees, kõva pass
ARTICLE_FP = 0.372
ARTICLE_AGREE = 0.857


def load_records():
    """[(id, kind, text, gold_tags)]; kind in {gold, neg}."""
    records = []
    with open(os.path.join(DATA, "gold_standard.csv"),
              encoding="utf-8-sig", newline="") as f:
        n = 0
        for r in csv.reader(f):
            if len(r) < 2 or not r[0].strip() or not r[1].strip():
                continue
            if r[0].strip().lower() == "sentence":
                continue
            try:
                tags = sorted(ast.literal_eval(r[1].strip()))
            except (ValueError, SyntaxError):
                continue
            n += 1
            records.append((f"graham_gold_{n:04d}", "gold", r[0].strip(), tags))
    with open(os.path.join(DATA, "norm_dataset.csv"),
              encoding="utf-8-sig", newline="") as f:
        n = 0
        for r in csv.reader(f):
            if len(r) < 2 or not r[0].strip():
                continue
            if r[0].strip().lower() == "text":
                continue
            if r[1].strip() != "0":
                continue
            n += 1
            records.append((f"graham_neg_{n:04d}", "neg", r[0].strip(), []))
    return records


def run_extraction(records):
    done = set()
    if os.path.exists(OUT_JSONL):
        with open(OUT_JSONL, encoding="utf-8") as f:
            for line in f:
                try:
                    done.add(json.loads(line)["id"])
                except Exception:
                    pass
    todo = [r for r in records if r[0] not in done]
    print(f"kirjeid kokku: {len(records)}, tehtud: {len(done)}, "
          f"tegemata: {len(todo)}", flush=True)
    if not todo:
        return

    import rule_extractor as rx
    from deterministic_rule_risk import assess_rule_risk

    t0 = time.time()
    with open(OUT_JSONL, "a", encoding="utf-8") as out:
        for i, (rid, kind, text, tags) in enumerate(todo):
            rec = {"id": rid, "kind": kind, "gold_label": 1 if kind == "gold" else 0,
                   "gold_tags": tags, "text": text, "rules": []}
            try:
                rules, _ = rx.process_row(text)
            except Exception as e:
                rec["error"] = f"process_row: {e}"
                rules = []
            for rule in rules or []:
                rrec = {"rule_text": rule.get("rule_text") or "",
                        "method": rule.get("method") or ""}
                try:
                    deontic = rx._build_deontic(rule)
                except Exception:
                    deontic = {}
                rrec["modal_type"] = deontic.get("modal_type") or ""
                try:
                    risk = assess_rule_risk(rule.get("source_sentence") or "",
                                            rule.get("rule_text") or "",
                                            deontic, rule.get("annotation"),
                                            rule.get("method") or "")
                    m = risk.get("metrics") or {}
                    rrec["acceptance"] = str(
                        m.get("deterministic_acceptance_status") or "review")
                    rrec["risk_level"] = risk.get("risk_level")
                    rrec["flags"] = [str(x) for x in (risk.get("flags") or [])]
                except Exception as e:
                    rrec["acceptance"] = "error"
                    rrec["error"] = str(e)
                    rrec["flags"] = []
                rec["rules"].append(rrec)
            out.write(json.dumps(rec, ensure_ascii=False) + "\n")
            out.flush()
            if (i + 1) % 100 == 0:
                el = time.time() - t0
                eta = el / (i + 1) * (len(todo) - i - 1)
                print(f"{i+1}/{len(todo)} kirjet, {el:.0f}s, "
                      f"ETA {eta:.0f}s", flush=True)
    print(f"ekstraktsioon valmis: {(time.time()-t0)/60:.1f} min", flush=True)


def pct(a, b):
    return round(100 * a / b, 2) if b else None


def analyze():
    from scipy.stats import fisher_exact

    records = [json.loads(l) for l in open(OUT_JSONL, encoding="utf-8")]
    gold = [r for r in records if r["kind"] == "gold"]
    neg = [r for r in records if r["kind"] == "neg"]
    assert len(gold) == 1664 and len(neg) == 183, (len(gold), len(neg))

    all_rules = [rr for r in records for rr in r["rules"]]
    acc_dist = Counter(rr["acceptance"] for rr in all_rules)

    def has_any(r, pred=lambda rr: True):
        return any(pred(rr) for rr in r["rules"])

    # --- b: recall/FP/agreement kontroll (kõik reeglid, nagu artikkel) ---
    gold_hit = sum(1 for r in gold if r["rules"])
    neg_hit = sum(1 for r in neg if r["rules"])
    agree_n = 0
    for r in gold:
        if not r["rules"]:
            continue
        our = {rr["modal_type"] for rr in r["rules"]} - {""}
        if our & set(r["gold_tags"]):
            agree_n += 1

    # --- c: accepted-kiht goldi suhtes ---
    gold_acc = sum(1 for r in gold if has_any(r, lambda rr: rr["acceptance"] == "accepted"))
    acc_rules = [rr for rr in all_rules if rr["acceptance"] == "accepted"]
    acc_on_gold = sum(1 for r in gold for rr in r["rules"]
                      if rr["acceptance"] == "accepted")
    neg_acc = sum(1 for r in neg if has_any(r, lambda rr: rr["acceptance"] == "accepted"))
    neg_review_only = sum(
        1 for r in neg
        if r["rules"] and not has_any(r, lambda rr: rr["acceptance"] == "accepted"))

    # reegli-taseme jaotus accepted/review/rejected gold vs neg kirjetel
    by_kind_acc = {"gold": Counter(), "neg": Counter()}
    for r in records:
        for rr in r["rules"]:
            by_kind_acc[r["kind"]][rr["acceptance"]] += 1

    # kirje-tase: kas on accepted-reegel (kirjetel, millel >=1 reegel) x gold/neg
    g_acc, g_noacc = gold_acc, gold_hit - gold_acc
    n_acc, n_noacc = neg_acc, neg_hit - neg_acc
    or_hit, p_hit = fisher_exact([[g_acc, g_noacc], [n_acc, n_noacc]])
    # sama kõigil kirjetel (sh reeglita kirjed)
    or_all, p_all = fisher_exact(
        [[gold_acc, len(gold) - gold_acc], [neg_acc, len(neg) - neg_acc]])

    # --- d: kategooria-agreement accepted-reeglitega ---
    acc_agree_n = 0
    acc_hit_gold = 0
    for r in gold:
        acc_rules_r = [rr for rr in r["rules"] if rr["acceptance"] == "accepted"]
        if not acc_rules_r:
            continue
        acc_hit_gold += 1
        our = {rr["modal_type"] for rr in acc_rules_r} - {""}
        if our & set(r["gold_tags"]):
            acc_agree_n += 1

    modal_by_gold = {}
    for r in gold:
        acc_rules_r = [rr for rr in r["rules"] if rr["acceptance"] == "accepted"]
        if not acc_rules_r:
            continue
        key = "+".join(r["gold_tags"])
        mc = modal_by_gold.setdefault(key, Counter())
        for rr in acc_rules_r:
            if rr["modal_type"]:
                mc[rr["modal_type"]] += 1

    flag_top = Counter(f for rr in all_rules for f in rr["flags"]).most_common(15)
    method_dist = Counter(rr["method"] for rr in all_rules).most_common()

    summary = {
        "andmed": {
            "gold_n": len(gold), "neg_n": len(neg),
            "allikas": ("ext_corpora/graham_contract_review/data/: "
                        "gold_standard.csv (1664 normi) + norm_dataset.csv "
                        "norm=0 (183 mitte-normi)"),
        },
        "toru": {
            "extraktor": "rule_extractor.process_row, kova pass "
                         "(RULE_EXTRACTOR_ENABLE_SOFT=0), zanri-triggerid SEES "
                         "(RULE_EXTRACTOR_GENRE_TRIGGERS=1)",
            "acceptance": ("deterministic_rule_risk.assess_rule_risk -> "
                           "metrics['deterministic_acceptance_status'] "
                           "(D0-D4 varav, sama loogika mis iter19 kirjetel)"),
        },
        "a_reeglid": {
            "kokku": len(all_rules),
            "acceptance_jaotus": {
                k: {"n": v, "pct": pct(v, len(all_rules))}
                for k, v in sorted(acc_dist.items())},
            "meetodid": dict(method_dist),
            "top_lipud": dict(flag_top),
        },
        "b_recall_kontroll": {
            "gold_hit": gold_hit,
            "recall": round(gold_hit / len(gold), 4),
            "artikkel_recall": ARTICLE_RECALL,
            "neg_hit": neg_hit,
            "fp_rate": round(neg_hit / len(neg), 4),
            "artikkel_fp": ARTICLE_FP,
            "modal_agree_on_hits": agree_n,
            "modal_agreement": round(agree_n / gold_hit, 4) if gold_hit else None,
            "artikkel_agreement": ARTICLE_AGREE,
        },
        "c_accepted_kiht": {
            "i_accepted_recall": {
                "gold_accepted_reegliga": gold_acc,
                "maar": round(gold_acc / len(gold), 4),
            },
            "ii_accepted_kihi_puhtus": {
                "accepted_reegleid_kokku": len(acc_rules),
                "neist_gold_kirjetel": acc_on_gold,
                "maar": round(acc_on_gold / len(acc_rules), 4) if acc_rules else None,
            },
            "iii_accepted_fp_signaal": {
                "neg_kokku": len(neg),
                "neg_accepted_reegliga": neg_acc,
                "maar": round(neg_acc / len(neg), 4),
                "neg_ainult_review_rejected": neg_review_only,
            },
            "iv_reeglite_jaotus_gold_vs_neg": {
                k: dict(v) for k, v in by_kind_acc.items()},
            "iv_fisher_kirjetase_hitudel": {
                "tabel": {"gold": [g_acc, g_noacc], "neg": [n_acc, n_noacc]},
                "odds_ratio": round(or_hit, 3),
                "p_vaartus": p_hit,
            },
            "iv_fisher_kirjetase_koik": {
                "tabel": {"gold": [gold_acc, len(gold) - gold_acc],
                          "neg": [neg_acc, len(neg) - neg_acc]},
                "odds_ratio": round(or_all, 3),
                "p_vaartus": p_all,
            },
        },
        "d_kategooria_accepted": {
            "gold_accepted_hit": acc_hit_gold,
            "agree": acc_agree_n,
            "agreement": (round(acc_agree_n / acc_hit_gold, 4)
                          if acc_hit_gold else None),
            "modal_by_gold_accepted": {k: dict(v) for k, v in modal_by_gold.items()},
        },
    }
    with open(OUT_SUMMARY, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    b = summary["b_recall_kontroll"]
    c = summary["c_accepted_kiht"]
    d = summary["d_kategooria_accepted"]
    lines = [
        "# Graham-korpus: deterministlik ekstraktor + D0-D4 acceptance",
        "",
        "## Toru",
        f"- Ekstraktor: {summary['toru']['extraktor']}",
        f"- Acceptance: {summary['toru']['acceptance']}",
        f"- Andmed: {summary['andmed']['allikas']}",
        "",
        "## a. Reeglid ja acceptance-jaotus",
        f"Reegleid kokku: **{len(all_rules)}** "
        f"({len(all_rules)/len(records):.2f} kirje kohta)",
        "",
        "| staatus | n | % |", "|---|---|---|",
    ]
    for k, v in summary["a_reeglid"]["acceptance_jaotus"].items():
        lines.append(f"| {k} | {v['n']} | {v['pct']} |")
    lines += [
        "",
        "## b. Recall-kontroll (kõik reeglid, artikli mõõt)",
        f"- recall: {b['gold_hit']}/{len(gold)} = **{b['recall']*100:.1f}%** "
        f"(artikkel {ARTICLE_RECALL*100:.1f}%)",
        f"- FP 183 mitte-normil: {b['neg_hit']}/{len(neg)} = "
        f"**{b['fp_rate']*100:.1f}%** (artikkel {ARTICLE_FP*100:.1f}%)",
        f"- kategooria-agreement hitudel: {b['modal_agree_on_hits']}/"
        f"{b['gold_hit']} = **{b['modal_agreement']*100:.1f}%** "
        f"(artikkel {ARTICLE_AGREE*100:.1f}%)",
        "",
        "## c. Accepted-kiht goldi suhtes",
        f"- (i) accepted-recall: {c['i_accepted_recall']['gold_accepted_reegliga']}"
        f"/{len(gold)} = **{c['i_accepted_recall']['maar']*100:.1f}%** gold-normidest "
        f"sai >=1 accepted-reegli",
        f"- (ii) accepted-kihi puhtus: {c['ii_accepted_kihi_puhtus']['neist_gold_kirjetel']}"
        f"/{c['ii_accepted_kihi_puhtus']['accepted_reegleid_kokku']} = "
        f"**{c['ii_accepted_kihi_puhtus']['maar']*100:.1f}%** accepted-reeglitest "
        f"on gold-normi kirjetel",
        f"- (iii) FP-signaal accepted-kihis: "
        f"{c['iii_accepted_fp_signaal']['neg_accepted_reegliga']}/{len(neg)} = "
        f"**{c['iii_accepted_fp_signaal']['maar']*100:.1f}%** mitte-normidest "
        f"sai accepted-reegli (vs {b['fp_rate']*100:.1f}% ilma väravata)",
        f"- (iv) Fisher (kirjetase, hitudel: accepted vs mitte): "
        f"gold {c['iv_fisher_kirjetase_hitudel']['tabel']['gold']}, "
        f"neg {c['iv_fisher_kirjetase_hitudel']['tabel']['neg']}, "
        f"OR={c['iv_fisher_kirjetase_hitudel']['odds_ratio']}, "
        f"p={c['iv_fisher_kirjetase_hitudel']['p_vaartus']:.2e}",
        f"- (iv) Fisher (kõik kirjed): "
        f"OR={c['iv_fisher_kirjetase_koik']['odds_ratio']}, "
        f"p={c['iv_fisher_kirjetase_koik']['p_vaartus']:.2e}",
        "",
        "Reegli-taseme jaotus:",
        "",
        "| korpus | accepted | review | rejected |", "|---|---|---|---|",
    ]
    for k in ("gold", "neg"):
        v = summary["c_accepted_kiht"]["iv_reeglite_jaotus_gold_vs_neg"][k]
        lines.append(f"| {k} | {v.get('accepted', 0)} | {v.get('review', 0)} "
                     f"| {v.get('rejected', 0)} |")
    lines += [
        "",
        "## d. Kategooria-agreement accepted-reeglitel",
        f"- accepted-hitudel: {d['agree']}/{d['gold_accepted_hit']} = "
        f"**{(d['agreement'] or 0)*100:.1f}%** "
        f"(kõigil hitudel {b['modal_agreement']*100:.1f}%)",
        "",
    ]
    with open(OUT_REPORT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print("VALMIS ->", OUT_SUMMARY, "ja", OUT_REPORT, flush=True)
    print(json.dumps(summary, ensure_ascii=False, indent=1)[:3000], flush=True)


def main():
    records = load_records()
    run_extraction(records)
    analyze()


if __name__ == "__main__":
    main()
