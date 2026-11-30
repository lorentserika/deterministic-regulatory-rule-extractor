#!/usr/bin/env python3
"""
Kohtuniku-pilot: Haiku 4.5 vs Sonnet 4.6 samadel reeglitel (v2, 07.07.2026).

Küsimus: kui palju kehvem on Haiku KOHTUNIKU rollis? Kriitiline mõõdik on
VALE-OK määr — juhud, kus Sonnet ütleb not-ok, aga Haiku laseb läbi (vale-OK
laseb halva reegli 'verifitseerituna' edasi; vale-häire maksab ainult asjatu
Opus-eskalatsiooni sendid).

Valim: ~300 reeglit TEGELIKUST Claude-valikust (targeted+control,
verify_with_claude_batch.select_rows), st samast jaotusest, mida päris
kohtunik näeks. Sama prompt mõlemale.

Kasutus: python pilot_judge_models.py [--n 300]
Vajab: ANTHROPIC_API_KEY. Kulu ~10 USD (sünkroonne, mõlemad mudelid).
Väljund: out_verify/pilot_judge/judge_pilot.xlsx + kokkuvõte stdout'i.
"""
import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import os

import pandas as pd
import anthropic
from openai import OpenAI

from verify_with_claude_batch import (SYSTEM_PROMPT, user_msg, select_rows,
                                      parse_json_reply)
from pilot_verify_models import cf_client as workers_ai_client

# sonnet-5: tutvustushind kuni 31.08.2026 ($2/$10, batch $1/$5) — odavam kui 4.6
# cf:provider/mudel = Cloudflare AI Gateway unified billing (Gemini, Grok jt);
# vajab CLOUDFLARE_ACCOUNT_ID + CLOUDFLARE_AIG_TOKEN, gateway 'default'.
MODELS = ["claude-haiku-4-5", "claude-sonnet-4-6", "claude-sonnet-5"]
CF_GATEWAY = "rules"   # authenticated gateway (unified billing nõue)


def cf_gateway_client() -> OpenAI:
    acct = os.environ["CLOUDFLARE_ACCOUNT_ID"]
    tok = os.environ["CLOUDFLARE_AIG_TOKEN"]
    # Unified billing: authenticated gateway compat endpoint + AIG token
    # mõlemas päises. Provideri slugid: google-ai-studio/..., grok/...
    return OpenAI(api_key=tok,
                  base_url=f"https://gateway.ai.cloudflare.com/v1/{acct}/{CF_GATEWAY}/compat",
                  default_headers={"cf-aig-authorization": f"Bearer {tok}"})
SEED = 42
CONCURRENCY = 8
OUT_DIR = Path("out_verify/pilot_judge")


def call_judge(client, model: str, original: str, orig_rule: str, fixed: str) -> dict:
    if model.startswith(("cf:", "wai:")):
        # cf:  = AI Gateway compat (Gemini/Grok unified billing)
        # wai: = Workers AI /ai/v1 (@cf/... avatud mudelid, nt Gemma 4)
        resp = client.chat.completions.create(
            model=model.split(":", 1)[1], max_tokens=1500, temperature=0,
            messages=[{"role": "system", "content": SYSTEM_PROMPT},
                      {"role": "user", "content": user_msg(original, orig_rule, fixed)}])
        choice = resp.choices[0]
        txt = choice.message.content or ""
        if not txt.strip():
            txt = str((choice.message.model_extra or {}).get("reasoning_content") or "")
    else:
        resp = client.messages.create(
            model=model, max_tokens=1500, system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_msg(original, orig_rule, fixed)}])
        txt = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
    try:
        out = parse_json_reply(txt)
        out["_parse_ok"] = True
    except Exception as e:
        out = {"_parse_ok": False, "_error": f"json: {e}", "_raw": txt[:300]}
    return out


def run_model(model: str, items, cache_path: Path, concurrency: int = CONCURRENCY) -> dict:
    cached = {}
    if cache_path.exists():
        with cache_path.open("r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    o = json.loads(line)
                    if o["result"].get("_parse_ok"):
                        cached[o["rule_id"]] = o["result"]
    todo = [it for it in items if it[0] not in cached]
    print(f"[judge-pilot] {model}: cache {len(cached)}, teha {len(todo)}")
    if model.startswith("cf:"):
        client = cf_gateway_client()
    elif model.startswith("wai:"):
        client = workers_ai_client()
    else:
        client = anthropic.Anthropic()
    f = cache_path.open("a", encoding="utf-8")

    def work(it):
        rid, seg, rule, fixed = it
        for attempt in range(5):
            try:
                return rid, call_judge(client, model, seg, rule, fixed)
            except anthropic.RateLimitError:
                time.sleep(5 * (attempt + 1))
            except Exception as e:
                msg = str(e)
                if any(t in msg.lower() for t in ("429", "rate", "503", "502", "timeout")):
                    time.sleep(5 * (attempt + 1))
                    continue
                return rid, {"_parse_ok": False, "_error": msg[:300]}
        return rid, {"_parse_ok": False, "_error": "rate limit retries exhausted"}

    with ThreadPoolExecutor(max_workers=concurrency) as ex:
        for fut in as_completed([ex.submit(work, it) for it in todo]):
            rid, res = fut.result()
            cached[rid] = res
            f.write(json.dumps({"rule_id": rid, "result": res}, ensure_ascii=False) + "\n")
            f.flush()
    f.close()
    return cached


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=300)
    ap.add_argument("--models", nargs="*", default=MODELS)
    ap.add_argument("--concurrency", type=int, default=CONCURRENCY)
    args = ap.parse_args()

    df = pd.read_excel("out_verify/master_rules_long_verified.xlsx", engine="openpyxl")
    targeted, control = select_rows(df, 0.05)
    sel = df.loc[list(targeted) + list(control)]
    sample = sel.sample(min(args.n, len(sel)), random_state=SEED)
    print(f"[judge-pilot] valim {len(sample)} (valiku kogumaht {len(sel)})")

    items = []
    for _, r in sample.iterrows():
        fixed = str(r["fixed_rule"]).strip()
        if not fixed or fixed.upper() in ("NULL", "NAN"):
            fixed = str(r["rule"]).strip()
        items.append((str(r["rule_id"]), str(r["segment_text"]),
                      str(r["rule"]), fixed))

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    results = {}
    for model in args.models:
        slug = (model.replace("cf:", "").replace("wai:", "").replace("@", "")
                .replace("/", "_").replace("-", "_"))
        cache = OUT_DIR / f"judge_{slug}.jsonl"
        results[model] = run_model(model, items, cache, args.concurrency)

    # ---- võrdlus (n mudelit, paarikaupa) ----
    def tag_of(model: str) -> str:
        m = model.replace("cf:", "").replace("wai:", "").split("/")[-1]
        return m.replace("claude-", "").replace("-", "")

    rows = []
    for rid, seg, rule, fixed in items:
        row = {"rule_id": rid}
        for model in results:
            t = tag_of(model)
            r = results[model].get(rid, {})
            row[f"{t}_ok"] = (bool(r.get("claude_structure_ok")) and
                              bool(r.get("claude_semantic_ok"))) if r.get("_parse_ok") else None
            row[f"{t}_conf"] = r.get("confidence", "")
            row[f"{t}_parse"] = bool(r.get("_parse_ok"))
        rows.append(row)
    cmp_df = pd.DataFrame(rows)
    cmp_df.to_excel(OUT_DIR / "judge_pilot.xlsx", index=False)

    tags = [tag_of(m) for m in results]
    print(f"\n[judge-pilot] KOKKUVÕTE ({len(cmp_df)} reeglit)")
    for t in tags:
        sub = cmp_df[cmp_df[f"{t}_parse"]]
        notok = (sub[f"{t}_ok"] == False).sum()
        print(f"  {t}: vastas {len(sub)}, not-ok {notok} "
              f"({notok/max(len(sub),1)*100:.1f}%), parse-vigu {(~cmp_df[f'{t}_parse']).sum()}")
    print()
    for a in tags:
        for b in tags:
            if a >= b:
                continue
            both = cmp_df[cmp_df[f"{a}_parse"] & cmp_df[f"{b}_parse"]]
            n = len(both)
            if not n:
                continue
            agree = (both[f"{a}_ok"] == both[f"{b}_ok"]).sum()
            a_misses = ((both[f"{b}_ok"] == False) & (both[f"{a}_ok"] == True)).sum()
            b_misses = ((both[f"{a}_ok"] == False) & (both[f"{b}_ok"] == True)).sum()
            print(f"  {a} vs {b} (n={n}): kooskõla {agree/n*100:.0f}%; "
                  f"{a} OK seal kus {b} not-ok: {a_misses}; vastupidi: {b_misses}")
    print(f"[judge-pilot] -> {OUT_DIR/'judge_pilot.xlsx'}")


if __name__ == "__main__":
    main()
