#!/usr/bin/env python3
"""
LLM-toru sihitud+kontrollvalimi (13 375 reeglit) verifitseerimine grok420nr abil.

Mudeli-valik (18.08.2026 analüüs): kohtuniku-piloodis 9 testitud mudelist
oli grok420nr (grok-4.20-0309-non-reasoning, CF AI Gateway) vale-OK määralt
KASUTAJA TÕELISE etaloni vastu parim (47,1%, vs valitud Sonnet 4.6 66,2%) —
vt memory judge-pilot-models.md. Taaskasutab SAMA prompti/kriteeriumeid,
mis kohtuniku-piloodis (verify_with_claude_batch.SYSTEM_PROMPT): struktuur
(IF/THEN/valikuline ELSE), semantiline vastavus (arvud/kuupäevad/deontiline
jõud lähtetekstis), iseseisvus.

Väljund: out_verify/master_rules_long_grok420nr_verified.xlsx
  veerud: rule_id, segment_text, rule, fixed_rule,
          grok420nr_verdict (ok/not_ok), grok420nr_reason (kommentaar)

Jätkatav cache: out_verify/grok420nr_verify_cache.jsonl (katkemisel
piisab sama käsu uuesti käivitamisest).

Kasutus: python verify_with_grok420nr.py [--n N] [--concurrency 12]
Vajab: CLOUDFLARE_ACCOUNT_ID, CLOUDFLARE_AIG_TOKEN.
"""
import argparse
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd
from openai import OpenAI

from verify_with_claude_batch import SYSTEM_PROMPT, user_msg, select_rows, parse_json_reply

MODEL = "grok/grok-4.20-0309-non-reasoning"
CF_GATEWAY = "rules"
INPUT_XLSX = "out_verify/master_rules_long_verified.xlsx"
CACHE_PATH = Path("out_verify/grok420nr_verify_cache.jsonl")
OUTPUT_XLSX = Path("out_verify/master_rules_long_grok420nr_verified.xlsx")


def cf_gateway_client() -> OpenAI:
    acct = os.environ["CLOUDFLARE_ACCOUNT_ID"]
    tok = os.environ["CLOUDFLARE_AIG_TOKEN"]
    return OpenAI(api_key=tok,
                   base_url=f"https://gateway.ai.cloudflare.com/v1/{acct}/{CF_GATEWAY}/compat",
                   default_headers={"cf-aig-authorization": f"Bearer {tok}"})


def call_judge(client, original: str, orig_rule: str, fixed_rule: str) -> dict:
    resp = client.chat.completions.create(
        model=MODEL, max_tokens=1500, temperature=0,
        messages=[{"role": "system", "content": SYSTEM_PROMPT},
                  {"role": "user", "content": user_msg(original, orig_rule, fixed_rule)}])
    choice = resp.choices[0]
    txt = choice.message.content or ""
    if not txt.strip():
        txt = str((choice.message.model_extra or {}).get("reasoning_content") or "")
    try:
        out = parse_json_reply(txt)
        out["_parse_ok"] = True
    except Exception as e:
        out = {"_parse_ok": False, "_error": f"json: {e}", "_raw": txt[:300]}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=None, help="piira valimi suurust (test)")
    ap.add_argument("--concurrency", type=int, default=12)
    args = ap.parse_args()

    print(f"[grok420nr] Loading {INPUT_XLSX}...")
    df = pd.read_excel(INPUT_XLSX, engine="openpyxl")
    targeted, control = select_rows(df)
    idx = list(targeted) + list(control)
    if args.n:
        idx = idx[:args.n]
    sel = df.loc[idx]
    print(f"[grok420nr] valim: {len(sel)} rida (sihitud {len(targeted)} + kontroll {len(control)})")

    items = []
    for _, r in sel.iterrows():
        fixed = str(r["fixed_rule"]).strip()
        if not fixed or fixed.upper() in ("NULL", "NAN"):
            fixed = str(r["rule"]).strip()
        items.append((str(r["rule_id"]), str(r["segment_text"]), str(r["rule"]), fixed))

    cached = {}
    if CACHE_PATH.exists():
        with CACHE_PATH.open("r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    o = json.loads(line)
                    if o["result"].get("_parse_ok"):
                        cached[o["rule_id"]] = o["result"]
    todo = [it for it in items if it[0] not in cached]
    print(f"[grok420nr] cache: {len(cached)}, teha: {len(todo)}")

    client = cf_gateway_client()
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    f_cache = CACHE_PATH.open("a", encoding="utf-8")

    def work(it):
        rid, seg, rule, fixed = it
        for attempt in range(5):
            try:
                return rid, call_judge(client, seg, rule, fixed)
            except Exception as e:
                msg = str(e)
                if any(t in msg.lower() for t in ("429", "rate", "503", "502", "timeout")):
                    time.sleep(5 * (attempt + 1))
                    continue
                return rid, {"_parse_ok": False, "_error": msg[:300]}
        return rid, {"_parse_ok": False, "_error": "rate limit retries exhausted"}

    t_start = time.time()
    n_done = 0
    with ThreadPoolExecutor(max_workers=args.concurrency) as ex:
        futs = {ex.submit(work, it): it for it in todo}
        for fut in as_completed(futs):
            rid, res = fut.result()
            cached[rid] = res
            f_cache.write(json.dumps({"rule_id": rid, "result": res}, ensure_ascii=False) + "\n")
            f_cache.flush()
            n_done += 1
            if n_done % 200 == 0:
                elapsed = time.time() - t_start
                rate = n_done / elapsed if elapsed > 0 else 0
                remaining = (len(todo) - n_done) / max(rate, 0.001)
                print(f"[grok420nr] {n_done}/{len(todo)} ({rate:.2f}/s, ~{remaining/60:.0f} min left)",
                      flush=True)
    f_cache.close()

    # ---- Koosta väljund ----
    rows = []
    n_ok = n_notok = n_parse_fail = 0
    for rid, seg, rule, fixed in items:
        res = cached.get(rid, {"_parse_ok": False, "_error": "missing"})
        if res.get("_parse_ok"):
            ok = bool(res.get("claude_structure_ok")) and bool(res.get("claude_semantic_ok"))
            verdict = "ok" if ok else "not_ok"
            issues = res.get("claude_issues") or []
            reason = "; ".join(str(i) for i in issues) if not ok else ""
            if ok:
                n_ok += 1
            else:
                n_notok += 1
        else:
            verdict = "parse_error"
            reason = str(res.get("_error", ""))[:300]
            n_parse_fail += 1
        rows.append({
            "rule_id": rid,
            "segment_text": seg,
            "rule": rule,
            "fixed_rule": fixed,
            "grok420nr_verdict": verdict,
            "grok420nr_reason": reason,
        })

    out_df = pd.DataFrame(rows)
    out_df.to_excel(OUTPUT_XLSX, index=False, engine="openpyxl")
    print(f"[grok420nr] Saved {OUTPUT_XLSX}")
    print(f"[grok420nr] ok={n_ok} ({n_ok/len(rows)*100:.1f}%), "
          f"not_ok={n_notok} ({n_notok/len(rows)*100:.1f}%), "
          f"parse_error={n_parse_fail} ({n_parse_fail/len(rows)*100:.1f}%)")


if __name__ == "__main__":
    main()
