#!/usr/bin/env python3
"""
Arvutab rule_extractor.py lõpliku täpsuse/saagise hinnangu inimmärgenduse
vastu (vt build_extractor_annotation_sample.py, mis moodustab sisendvalimi).

Sammud:
  1. Loeb kahe SÕLTUMATU annotaatori täidetud failid.
  2. Raporteerib märgendajatevahelise kooskõla (IAA) -- toore protsent-
     kooskõla ja Cohen'i kappa -- ENNE lahkarvamuste lahendamist.
  3. Rea tasemel, kus annotaatorid nõustuvad, on kuldstandard automaatne.
     Lahkarvamuste jaoks kirjutatakse eraldi adjudikatsioonifail; kui see on
     täidetud, loetakse see sisse ja liidetakse kuldstandardiks. Kui pole
     veel täidetud, skript peatub selle sammu peal ja annab juhise.
  4. Kuldstandardi vastu võrreldakse rules.sqlite tegelikku süsteemi-
     väljundit (samad row_id-d) ja arvutatakse:
       - reeglitaseme täpsus, saagis, F1 (eraldi: ainult olemasolu vs.
         olemasolu+normatiivne tüüp);
       - komponenditaseme (agent/condition/action) kokkulangevus tõeselt-
         positiivsetel ridadel (täpne vaste % + pehme token-kattuvus).
  5. Valikuliselt (--llm-baseline) käivitab SAMA kuldstandardi peal ka
     grok420nr "pime" ekstraktsiooni võrdlusmeetodina -- see EI ASENDA
     kuldstandardit ega ole ainus hindaja, vaid annab teise täpsus/saagis/F1
     rea võrdluseks.

Kasutus:
  python score_extractor_annotations.py
  python score_extractor_annotations.py --llm-baseline --concurrency 8
"""
import argparse
import json
import os
import re
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd

from build_extractor_annotation_sample import (
    ANNOTATOR_FILES, MANIFEST_PATH, NORMATIVE_TYPES, OUT_DIR,
)

DB_PATH = Path("rules.sqlite")
ADJUDICATION_PATH = OUT_DIR / "extractor_annotation_needs_adjudication.xlsx"
LLM_BASELINE_CACHE = OUT_DIR / "extractor_llm_baseline_cache.jsonl"
REPORT_PATH = OUT_DIR / "extractor_accuracy_report.txt"

BOOL_MAP = {"TRUE": True, "FALSE": False, "TRUE ": True, "FALSE ": False}


# ---------------------------------------------------------------- loading --

def load_manifest() -> pd.DataFrame:
    rows = []
    with MANIFEST_PATH.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    return pd.DataFrame(rows).set_index("item_id")


def _parse_bool(v):
    if isinstance(v, bool):
        return v
    s = str(v).strip().upper()
    return BOOL_MAP.get(s)


def load_annotator(path: Path) -> pd.DataFrame:
    df = pd.read_excel(path, engine="openpyxl", dtype=str)
    df = df.set_index("item_id")
    df["rule_exists_b"] = df["rule_exists"].map(_parse_bool)
    df["normative_type"] = df["normative_type"].fillna("").str.strip()
    for col in ["agent_span", "condition_span", "action_span"]:
        df[col] = df[col].fillna("").astype(str).str.strip()
    df["effective_type"] = df.apply(
        lambda r: r["normative_type"] if r["rule_exists_b"] else "none", axis=1)
    return df


# ------------------------------------------------------------------- IAA --

def cohens_kappa(a: pd.Series, b: pd.Series) -> float:
    """Standard Cohen's kappa for two categorical raters over matched items."""
    labels = sorted(set(a) | set(b))
    if len(labels) < 2:
        return float("nan")
    idx = {lab: i for i, lab in enumerate(labels)}
    n = len(a)
    import numpy as np
    mat = np.zeros((len(labels), len(labels)))
    for x, y in zip(a, b):
        mat[idx[x], idx[y]] += 1
    po = np.trace(mat) / n
    row_marg = mat.sum(axis=1) / n
    col_marg = mat.sum(axis=0) / n
    pe = float((row_marg * col_marg).sum())
    if pe >= 1.0:
        return 1.0
    return (po - pe) / (1 - pe)


def report_iaa(dfA: pd.DataFrame, dfB: pd.DataFrame, out_lines: list):
    merged = dfA.join(dfB, lsuffix="_A", rsuffix="_B")
    n = len(merged)
    exist_agree = (merged["rule_exists_b_A"] == merged["rule_exists_b_B"]).mean()
    exist_kappa = cohens_kappa(merged["rule_exists_b_A"].astype(str),
                                merged["rule_exists_b_B"].astype(str))
    type_agree = (merged["effective_type_A"] == merged["effective_type_B"]).mean()
    type_kappa = cohens_kappa(merged["effective_type_A"], merged["effective_type_B"])

    out_lines.append("=== Märgendajatevaheline kooskõla (IAA), enne lahkarvamuste lahendamist ===")
    out_lines.append(f"Ridu kokku: {n}")
    out_lines.append(f"rule_exists: toores kooskõla {exist_agree*100:.1f}%, Cohen's kappa {exist_kappa:.3f}")
    out_lines.append(f"normative_type (sh 'none'): toores kooskõla {type_agree*100:.1f}%, Cohen's kappa {type_kappa:.3f}")
    out_lines.append("")
    return merged


# --------------------------------------------------------- gold + adjud. --

def build_gold(merged: pd.DataFrame, manifest: pd.DataFrame, out_lines: list):
    agree_mask = ((merged["rule_exists_b_A"] == merged["rule_exists_b_B"]) &
                  (merged["effective_type_A"] == merged["effective_type_B"]))
    gold = pd.DataFrame(index=merged.index)
    gold["rule_exists"] = merged["rule_exists_b_A"]
    gold["normative_type"] = merged["effective_type_A"]
    for col in ["agent_span", "condition_span", "action_span"]:
        # kui märgendajad andsid sama väärtuse, kasuta seda; muidu jäta
        # esialgu A väärtus, aga see rida läheb ikkagi adjudikatsiooni,
        # kui rule_exists/type ei kattunud.
        gold[col] = merged[f"{col}_A"]
    gold["resolved"] = agree_mask
    gold["source"] = "agreement"

    n_disagree = (~agree_mask).sum()
    out_lines.append(f"Nõustuvad read: {agree_mask.sum()}/{len(merged)}; "
                      f"lahkarvamusi: {n_disagree}")

    if n_disagree == 0:
        return gold.join(manifest)

    disagree_idx = merged.index[~agree_mask]

    if ADJUDICATION_PATH.exists():
        adj = pd.read_excel(ADJUDICATION_PATH, engine="openpyxl", dtype=str).set_index("item_id")
        adj_filled = adj[adj["adjudicated_rule_exists"].notna() &
                          (adj["adjudicated_rule_exists"].astype(str).str.strip() != "")]
        for item_id in disagree_idx:
            if item_id in adj_filled.index:
                row = adj_filled.loc[item_id]
                gold.at[item_id, "rule_exists"] = _parse_bool(row["adjudicated_rule_exists"])
                atype = str(row.get("adjudicated_type", "")).strip()
                gold.at[item_id, "normative_type"] = atype if atype else "none"
                for col in ["agent_span", "condition_span", "action_span"]:
                    acol = f"adjudicated_{col}"
                    if acol in row and str(row[acol]).strip():
                        gold.at[item_id, col] = str(row[acol]).strip()
                gold.at[item_id, "resolved"] = True
                gold.at[item_id, "source"] = "adjudicated"
        still_open = gold.index[~gold["resolved"]]
        if len(still_open):
            out_lines.append(f"HOIATUS: {len(still_open)} rida on ADJUDIKATSIOONIFAILIS "
                              f"veel täitmata ({ADJUDICATION_PATH}) -- jäetakse skoorimisest välja.")
    else:
        rows = []
        for item_id in disagree_idx:
            m = merged.loc[item_id]
            rows.append({
                "item_id": item_id,
                "sentence_text": manifest.at[item_id, "sentence_text"],
                "annotatorA_rule_exists": m["rule_exists_A"],
                "annotatorB_rule_exists": m["rule_exists_B"],
                "annotatorA_type": m["effective_type_A"],
                "annotatorB_type": m["effective_type_B"],
                "annotatorA_agent_span": m["agent_span_A"],
                "annotatorB_agent_span": m["agent_span_B"],
                "annotatorA_condition_span": m["condition_span_A"],
                "annotatorB_condition_span": m["condition_span_B"],
                "annotatorA_action_span": m["action_span_A"],
                "annotatorB_action_span": m["action_span_B"],
                "adjudicated_rule_exists": "",
                "adjudicated_type": "",
                "adjudicated_agent_span": "",
                "adjudicated_condition_span": "",
                "adjudicated_action_span": "",
                "adjudicated_notes": "",
            })
        pd.DataFrame(rows).to_excel(ADJUDICATION_PATH, index=False, engine="openpyxl")
        out_lines.append(f"Lahkarvamused kirjutatud faili {ADJUDICATION_PATH} -- "
                          f"täida adjudicated_* veerud ja käivita skript uuesti.")

    return gold.join(manifest)


# ------------------------------------------------------------ system I/O --

def load_system_rules(row_ids) -> pd.DataFrame:
    con = sqlite3.connect(str(DB_PATH))
    placeholders = ",".join("?" * len(row_ids))
    df = pd.read_sql_query(
        f"SELECT row_id, source_sentence, rule_text, method, deontic "
        f"FROM rules WHERE row_id IN ({placeholders})",
        con, params=[int(r) for r in row_ids])
    con.close()

    def parse_deontic(raw):
        try:
            d = json.loads(raw) if raw else {}
        except Exception:
            d = {}
        mtype = str(d.get("modal_type") or "").strip().lower()
        if d.get("rule_type") == "constitutive":
            mtype = "constitutive"
        return pd.Series({
            "sys_type": mtype or "unknown",
            "sys_agent": str((d.get("agent") or {}).get("text", "")),
            "sys_condition": str((d.get("condition") or {}).get("text", "")),
            "sys_action": str((d.get("action") or {}).get("text", "")),
        })

    parsed = df["deontic"].apply(parse_deontic)
    return pd.concat([df, parsed], axis=1)


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", str(s).strip().lower())


def _token_overlap(a: str, b: str) -> float:
    ta, tb = set(_norm(a).split()), set(_norm(b).split())
    if not ta and not tb:
        return 1.0
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def match_system_to_sentence(sys_df: pd.DataFrame, row_id: int, sentence_text: str):
    """Tagasta parim (nurjumisel None) süsteemireegel, mis vastab sellele lausele."""
    cand = sys_df[sys_df["row_id"] == row_id]
    if cand.empty:
        return None
    norm_sent = _norm(sentence_text)
    exact = cand[cand["source_sentence"].map(_norm) == norm_sent]
    if not exact.empty:
        return exact.iloc[0]
    scored = cand.assign(
        overlap=cand["source_sentence"].map(lambda s: _token_overlap(s, sentence_text)))
    scored = scored[scored["overlap"] >= 0.6].sort_values("overlap", ascending=False)
    if scored.empty:
        return None
    return scored.iloc[0]


# --------------------------------------------------------------- scoring --

def score_against_gold(gold: pd.DataFrame, label: str, out_lines: list,
                        get_prediction):
    """get_prediction(row_id, sentence_text) -> (pred_exists: bool,
    pred_type: str|None, pred_agent, pred_condition, pred_action) | None."""
    tp = fp = fn = tn = 0
    tp_type = 0
    comp_scores = {"agent": [], "condition": [], "action": []}
    comp_exact = {"agent": [], "condition": [], "action": []}

    for item_id, row in gold.iterrows():
        gold_exists = bool(row["rule_exists"])
        pred = get_prediction(row["row_id"], row["sentence_text"])
        pred_exists = pred is not None and pred[0]

        if gold_exists and pred_exists:
            tp += 1
            pred_type = pred[1]
            if pred_type == row["normative_type"]:
                tp_type += 1
            for comp, gval, pval in [
                ("agent", row["agent_span"], pred[2]),
                ("condition", row["condition_span"], pred[3]),
                ("action", row["action_span"], pred[4]),
            ]:
                if not gval and not pval:
                    continue
                comp_scores[comp].append(_token_overlap(gval, pval))
                comp_exact[comp].append(1.0 if _norm(gval) == _norm(pval) else 0.0)
        elif gold_exists and not pred_exists:
            fn += 1
        elif not gold_exists and pred_exists:
            fp += 1
        else:
            tn += 1

    precision = tp / (tp + fp) if (tp + fp) else float("nan")
    recall = tp / (tp + fn) if (tp + fn) else float("nan")
    f1 = (2 * precision * recall / (precision + recall)
          if precision and recall and (precision + recall) else float("nan"))
    precision_t = tp_type / (tp_type + fp) if (tp_type + fp) else float("nan")
    recall_t = tp_type / (tp_type + fn) if (tp_type + fn) else float("nan")
    f1_t = (2 * precision_t * recall_t / (precision_t + recall_t)
            if precision_t and recall_t and (precision_t + recall_t) else float("nan"))

    out_lines.append(f"=== {label}: reeglitaseme skoor (kuldstandard n={len(gold)}) ===")
    out_lines.append(f"TP={tp} FP={fp} FN={fn} TN={tn}")
    out_lines.append(f"Olemasolu: täpsus={precision:.3f} saagis={recall:.3f} F1={f1:.3f}")
    out_lines.append(f"Olemasolu+tüüp: täpsus={precision_t:.3f} saagis={recall_t:.3f} F1={f1_t:.3f}")
    out_lines.append("Komponenditaseme kokkulangevus (ainult tõeselt-positiivsetel ridadel):")
    for comp in ["agent", "condition", "action"]:
        if comp_scores[comp]:
            mean_overlap = sum(comp_scores[comp]) / len(comp_scores[comp])
            exact_rate = sum(comp_exact[comp]) / len(comp_exact[comp])
            out_lines.append(f"  {comp}: täpne vaste {exact_rate*100:.1f}%, "
                              f"keskmine token-kattuvus {mean_overlap:.3f} (n={len(comp_scores[comp])})")
        else:
            out_lines.append(f"  {comp}: pole võrreldavaid ridu")
    out_lines.append("")


# ------------------------------------------------------- LLM baseline ----

LLM_EXTRACT_PROMPT = """You independently extract decision rules from a single
regulatory sentence, WITHOUT seeing any other system's output.

Given SENTENCE, decide:
1. Does this sentence express a decision rule (an obligation, permission,
   prohibition, recommendation, exemption, explicit IF-THEN conditional, or
   constitutive/counts-as definition)? Many sentences do NOT (background,
   description, examples, headings) -- in that case rule_exists is false.
2. If yes, what is its normative_type: one of obligation, permission,
   prohibition, recommendation, exemption, explicit_conditional,
   constitutive.
3. Extract agent_span, condition_span, action_span as EXACT substrings
   copied from SENTENCE (empty string if not applicable/present -- do not
   paraphrase or invent text not in SENTENCE).

Return JSON only:
{
  "rule_exists": true|false,
  "normative_type": "obligation"|"permission"|"prohibition"|"recommendation"|
                      "exemption"|"explicit_conditional"|"constitutive"|"none",
  "agent_span": "...",
  "condition_span": "...",
  "action_span": "..."
}"""


def cf_gateway_client():
    from openai import OpenAI
    acct = os.environ["CLOUDFLARE_ACCOUNT_ID"]
    tok = os.environ["CLOUDFLARE_AIG_TOKEN"]
    return OpenAI(api_key=tok,
                   base_url=f"https://gateway.ai.cloudflare.com/v1/{acct}/rules/compat",
                   default_headers={"cf-aig-authorization": f"Bearer {tok}"})


def run_llm_baseline(gold: pd.DataFrame, concurrency: int, out_lines: list):
    from verify_with_claude_batch import parse_json_reply

    cached = {}
    if LLM_BASELINE_CACHE.exists():
        with LLM_BASELINE_CACHE.open("r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    o = json.loads(line)
                    if o["result"].get("_parse_ok"):
                        cached[o["item_id"]] = o["result"]

    todo = [(iid, row["sentence_text"]) for iid, row in gold.iterrows()
            if iid not in cached]
    print(f"[llm-baseline] cache={len(cached)}, teha={len(todo)}")
    if todo:
        client = cf_gateway_client()
        f_cache = LLM_BASELINE_CACHE.open("a", encoding="utf-8")

        def work(item):
            iid, sent = item
            for attempt in range(5):
                try:
                    resp = client.chat.completions.create(
                        model="grok/grok-4.20-0309-non-reasoning", max_tokens=500,
                        temperature=0,
                        messages=[{"role": "system", "content": LLM_EXTRACT_PROMPT},
                                  {"role": "user", "content": f"SENTENCE:\n<<<\n{sent}\n>>>\nReturn JSON only."}])
                    txt = resp.choices[0].message.content or ""
                    out = parse_json_reply(txt)
                    out["_parse_ok"] = True
                    return iid, out
                except Exception as e:
                    msg = str(e)
                    if any(t in msg.lower() for t in ("429", "rate", "503", "502", "timeout")):
                        time.sleep(5 * (attempt + 1))
                        continue
                    return iid, {"_parse_ok": False, "_error": msg[:300]}
            return iid, {"_parse_ok": False, "_error": "retries exhausted"}

        with ThreadPoolExecutor(max_workers=concurrency) as ex:
            futs = {ex.submit(work, item): item for item in todo}
            for fut in as_completed(futs):
                iid, res = fut.result()
                cached[iid] = res
                f_cache.write(json.dumps({"item_id": iid, "result": res}, ensure_ascii=False) + "\n")
                f_cache.flush()
        f_cache.close()

    def get_prediction(row_id, sentence_text):
        # item_id lookup: gold index IS item_id already
        for iid, row in gold.iterrows():
            if row["row_id"] == row_id and row["sentence_text"] == sentence_text:
                res = cached.get(iid)
                break
        else:
            return None
        if not res or not res.get("_parse_ok"):
            return None
        return (bool(res.get("rule_exists")), res.get("normative_type") or "none",
                res.get("agent_span", ""), res.get("condition_span", ""),
                res.get("action_span", ""))

    score_against_gold(gold, "grok420nr (LLM-VÕRDLUSMEETOD, MITTE kuldstandard)",
                        out_lines, get_prediction)


# ------------------------------------------------------------------ main --

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--llm-baseline", action="store_true",
                     help="lisa grok420nr pime ekstraktsioon võrdlusmeetodina")
    ap.add_argument("--concurrency", type=int, default=8)
    args = ap.parse_args()

    manifest = load_manifest()
    dfA = load_annotator(ANNOTATOR_FILES["A"])
    dfB = load_annotator(ANNOTATOR_FILES["B"])

    out_lines = []
    merged = report_iaa(dfA, dfB, out_lines)
    gold = build_gold(merged, manifest, out_lines)
    gold = gold[gold["resolved"] == True].copy()  # noqa: E712
    print("\n".join(out_lines))

    if gold.empty:
        print("[score] Kuldstandard on tühi (adjudikatsioon pooleli) -- peatun.")
        return

    print(f"\n[score] Kuldstandardis {len(gold)} lahendatud rida, "
          f"laen süsteemi väljundi rules.sqlite-st...")
    row_ids = sorted(set(gold["row_id"]))
    sys_df = load_system_rules(row_ids)

    def system_prediction(row_id, sentence_text):
        m = match_system_to_sentence(sys_df, row_id, sentence_text)
        if m is None:
            return None
        return (True, m["sys_type"], m["sys_agent"], m["sys_condition"], m["sys_action"])

    score_against_gold(gold, "rule_extractor.py (deterministlik ekstraktor)",
                        out_lines, system_prediction)

    if args.llm_baseline:
        run_llm_baseline(gold, args.concurrency, out_lines)

    REPORT_PATH.write_text("\n".join(out_lines), encoding="utf-8")
    print("\n".join(out_lines[-40:]))
    print(f"\n[score] Täisraport: {REPORT_PATH}")


if __name__ == "__main__":
    main()
