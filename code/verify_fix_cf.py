#!/usr/bin/env python3
"""
Verify-fix täisjooks Cloudflare Workers AI kaudu (v2, 05.07.2026).

Mudel: @cf/nvidia/nemotron-3-120b-a12b — valitud 200-reeglise piloodi põhjal
(pilot_verify_models.py): 0 deterministlikku hallutsinatsiooni, 0 parse-viga,
konservatiivseim toimetaja, 2x odavam kui Kimi K2.7. Vt pilot_results.xlsx.

Roll arhitektuuris: PARANDAJA on kolmandast treening-sugupuust (NVIDIA),
sõltumatu nii genereerijast (OpenAI mini) kui kohtunikust (Anthropic Claude).

- Sisend : out/master_rules_long_validated.xlsx (ainult det_pass=True read)
- Väljund: out_verify/master_rules_long_verified.xlsx — SAMAD veerud nagu
  verify_fix_reverify_batches.py toodab, et verify_with_claude.py töötaks
  muutmata; lisaks det_fix_pass/det_fix_issues (deterministlik järelkontroll
  PARANDATUD reeglil — hallutsineeritud parandus püütakse kinni mudelist
  sõltumata).
- Jätkatav: vastused kirjutatakse jooksvalt cache-jsonl'i; taaskäivitus
  jätkab pooleliolevast kohast. Piloodi Nemotron-cache loetakse sisse.

Kasutus: python verify_fix_cf.py [--limit N] [--concurrency 6]
Vajab: CLOUDFLARE_ACCOUNT_ID, CLOUDFLARE_API_TOKEN keskkonnas.
"""
import argparse
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd
from openai import OpenAI

from validate_llm_rules import validate_row
from pilot_verify_models import (SYSTEM_PROMPT, USER_TMPL, cf_client,
                                 parse_json_reply)

MODEL = "@cf/nvidia/nemotron-3-120b-a12b"
INPUT_XLSX = "out/master_rules_long_validated.xlsx"
OUTPUT_XLSX = "out_verify/master_rules_long_verified.xlsx"
CACHE_JSONL = Path("out_verify/cf_verify_cache.jsonl")
PILOT_CACHE = Path("out_verify/pilot_cf/pilot_nemotron-3-120b-a12b.jsonl")

EXCEL_CELL_LIMIT = 32767


def normalize_cell(val):
    if not isinstance(val, str):
        return val
    txt = " ".join(val.replace("\r", " ").replace("\n", " ").split())
    if len(txt) > EXCEL_CELL_LIMIT:
        txt = txt[:EXCEL_CELL_LIMIT - 3] + "..."
    return txt


def issues_to_str(issues) -> str:
    if not issues:
        return ""
    out = []
    for it in issues:
        out.append(it if isinstance(it, str) else json.dumps(it, ensure_ascii=False))
    return "; ".join(out)


def call_one(client: OpenAI, original: str, rule: str) -> dict:
    resp = client.chat.completions.create(
        model=MODEL,
        max_tokens=4000,
        temperature=0,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": USER_TMPL.format(original=original, rule=rule)},
        ],
    )
    choice = resp.choices[0]
    raw = choice.message.content or ""
    if not raw.strip():
        raw = str((choice.message.model_extra or {}).get("reasoning_content") or "")
    try:
        out = parse_json_reply(raw)
        out["_parse_ok"] = True
    except Exception as e:
        out = {"_parse_ok": False, "_error": f"json: {e}",
               "_finish": choice.finish_reason, "_raw": raw[:400]}
    return out


def load_cache() -> dict:
    cached = {}
    for path in (PILOT_CACHE, CACHE_JSONL):
        if path.exists():
            with path.open("r", encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        o = json.loads(line)
                        if o["result"].get("_parse_ok"):
                            cached[o["rule_id"]] = o["result"]
    return cached


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="0 = kõik det_pass read")
    ap.add_argument("--concurrency", type=int, default=6)
    args = ap.parse_args()

    df = pd.read_excel(INPUT_XLSX, engine="openpyxl")
    if "batch_id" in df.columns and "src_batch_id" not in df.columns:
        df = df.rename(columns={"batch_id": "src_batch_id"})

    new_cols = [
        "batch_status", "api_error",
        "verify_structure_ok", "verify_semantic_ok", "verify_issues",
        "fixed_rule", "fix_applied", "fix_notes",
        "reverify_structure_ok", "reverify_semantic_ok", "reverify_issues",
        "structure_improved", "semantic_improved", "fix_quality_score",
        "det_fix_pass", "det_fix_issues",
    ]
    for c in new_cols:
        if c not in df.columns:
            df[c] = ""
        df[c] = df[c].astype("object")

    det_pass = df["det_pass"].astype(bool)
    df.loc[~det_pass, "batch_status"] = "det_fail_skipped"

    work_idx = df.index[det_pass]
    if args.limit:
        work_idx = work_idx[:args.limit]

    cached = load_cache()
    todo = [(i, str(df.at[i, "rule_id"])) for i in work_idx
            if str(df.at[i, "rule_id"]) not in cached]
    print(f"[cf-verify] mudel={MODEL}")
    print(f"[cf-verify] det_pass={det_pass.sum()}, cache={len(cached)}, teha={len(todo)}")

    client = cf_client()
    CACHE_JSONL.parent.mkdir(parents=True, exist_ok=True)
    cache_f = CACHE_JSONL.open("a", encoding="utf-8")
    t0 = time.time()
    done = 0

    def work(item):
        i, rid = item
        seg = str(df.at[i, "segment_text"])
        rule = str(df.at[i, "rule"])
        for attempt in range(5):
            try:
                return rid, call_one(client, seg, rule)
            except Exception as e:
                msg = str(e)
                if any(t in msg.lower() for t in ("429", "rate", "503", "502",
                                                  "timeout", "connection")):
                    time.sleep(4 * (attempt + 1))
                    continue
                return rid, {"_parse_ok": False, "_error": msg[:300]}
        return rid, {"_parse_ok": False, "_error": "retries exhausted"}

    with ThreadPoolExecutor(max_workers=args.concurrency) as ex:
        futs = [ex.submit(work, it) for it in todo]
        for fut in as_completed(futs):
            rid, res = fut.result()
            cached[rid] = res
            cache_f.write(json.dumps({"rule_id": rid, "result": res},
                                     ensure_ascii=False) + "\n")
            cache_f.flush()
            done += 1
            if done % 200 == 0:
                rate = done / max(time.time() - t0, 1)
                eta_h = (len(todo) - done) / max(rate, 0.01) / 3600
                print(f"[cf-verify] {done}/{len(todo)} ({rate:.1f}/s, ETA {eta_h:.1f} h)")
    cache_f.close()

    # ---- tulemused DataFrame'i (sama loogika nagu batch-skriptis) ----
    for i in work_idx:
        rid = str(df.at[i, "rule_id"])
        res = cached.get(rid)
        if not res or not res.get("_parse_ok"):
            df.at[i, "batch_status"] = "error"
            df.at[i, "api_error"] = (res or {}).get("_error", "missing result")
            continue

        v_s = bool(res.get("structure_ok", False))
        v_m = bool(res.get("semantic_ok", False))
        df.at[i, "verify_structure_ok"] = str(v_s)
        df.at[i, "verify_semantic_ok"] = str(v_m)
        df.at[i, "verify_issues"] = issues_to_str(res.get("issues", []))

        fixed_rule = str(res.get("fixed_rule") or "NULL").strip()
        fix_applied = fixed_rule not in ("", "NULL")
        if not fix_applied:
            orig = str(df.at[i, "rule"]).strip()
            if orig:
                fixed_rule = orig
        df.at[i, "fixed_rule"] = fixed_rule
        df.at[i, "fix_applied"] = str(bool(fix_applied))
        df.at[i, "fix_notes"] = str(res.get("fix_notes", ""))

        r_s = bool(res.get("reverify_structure_ok", False))
        r_m = bool(res.get("reverify_semantic_ok", False))
        df.at[i, "reverify_structure_ok"] = str(r_s)
        df.at[i, "reverify_semantic_ok"] = str(r_m)
        df.at[i, "reverify_issues"] = issues_to_str(res.get("reverify_issues", []))
        df.at[i, "structure_improved"] = str((not v_s) and r_s)
        df.at[i, "semantic_improved"] = str((not v_m) and r_m)
        score = 0
        if (not v_m) and r_m: score += 2
        if (not v_s) and r_s: score += 1
        if v_m and not r_m: score -= 2
        if v_s and not r_s: score -= 1
        df.at[i, "fix_quality_score"] = str(score)

        # Deterministlik JÄRELKONTROLL lõppreeglil: hallutsineeritud parandus
        # (numbrid/ELSE/meta) püütakse kinni mudelist sõltumata.
        ok, issues, _ = validate_row(fixed_rule, str(df.at[i, "segment_text"]))
        df.at[i, "det_fix_pass"] = str(ok)
        df.at[i, "det_fix_issues"] = ";".join(issues)

        df.at[i, "batch_status"] = "done"
        df.at[i, "api_error"] = ""

    for c in df.columns:
        if df[c].dtype == object:
            df[c] = df[c].map(normalize_cell)
    out = Path(OUTPUT_XLSX)
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_excel(out, index=False, engine="openpyxl")

    ok_n = (df["batch_status"] == "done").sum()
    err_n = (df["batch_status"] == "error").sum()
    hallu = (df["det_fix_pass"].astype(str) == "False").sum()
    print(f"[cf-verify] valmis: done={ok_n}, error={err_n}, "
          f"det_fix_pass=False (parandus kukkus determ. kontrollis)={hallu}")
    print(f"[cf-verify] -> {out.resolve()}")


if __name__ == "__main__":
    main()
