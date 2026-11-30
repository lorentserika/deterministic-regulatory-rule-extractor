#!/usr/bin/env python3
"""
Pilootvõrdlus: milline Cloudflare Workers AI mudel sobib verify-fix rolliks
(v2, 05.07.2026). Kriteerium: MINIMAALSED HALLUTSINATSIOONID parandustes.

Disain:
  - Samad N reeglit, mille gpt-5-mini juba verifitseeris (part000-002),
    jooksevad läbi iga kandidaadi — sama prompt, sama JSON-leping.
  - Hallutsinatsioone mõõdetakse DETERMINISTLIKULT: iga mudeli fixed_rule
    jookseb läbi validate_llm_rules.validate_row oma lähtelõigu vastu
    (leiutatud numbrid, põhjenduseta ELSE, meta-viited).
  - Lisaks: JSON-parse'i õnnestumus, fix-määr, kooskõla mini otsustega.

Kasutus:
  python pilot_verify_models.py            # 200 reeglit, 3 mudelit
  python pilot_verify_models.py --n 100 --models @cf/zai-org/glm-4.7-flash

Väljund: out_verify/pilot_cf/pilot_results.xlsx + per-mudel cache-jsonl
(jätkatav — olemasolevaid vastuseid uuesti ei küsita).
"""
import argparse
import json
import os
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd
from openai import OpenAI

from validate_llm_rules import validate_row

MODELS = [
    "@cf/moonshotai/kimi-k2.7-code",
    "@cf/moonshotai/kimi-k2.6",
    "@cf/nvidia/nemotron-3-120b-a12b",
]
PILOT_N = 200
SEED = 42
CONCURRENCY = 4          # Workers AI rate limit on konservatiivne
OUT_DIR = Path("out_verify/pilot_cf")

# Sama leping nagu verify_fix_reverify_batches.py (v2) — võrdlus on aus
# ainult identse prompti korral.
SYSTEM_PROMPT = (
    "You verify and, if needed, fix a decision rule.\n"
    "Step 1: structure_ok (IF ... THEN ..., with OPTIONAL ELSE?)\n"
    "Step 2: semantic_ok (fully supported by ORIGINAL?) issues[]\n"
    "Step 3: If not ok, propose fixed_rule strictly supported by ORIGINAL.\n"
    "Step 4: Reverify fixed_rule: reverify_structure_ok, reverify_semantic_ok, reverify_issues[].\n"
    "Always return JSON with keys: structure_ok, semantic_ok, issues, "
    "fixed_rule, fix_notes, reverify_structure_ok, reverify_semantic_ok, reverify_issues.\n"
    "fixed_rule must be in IF ... THEN ... format; include ELSE ONLY if the "
    "ORIGINAL explicitly states an alternative/exception. REMOVE any invented "
    "generic ELSE (e.g. 'the requirement does not apply', 'safe', 'do nothing'); "
    "NEVER add a new ELSE. A rule without ELSE is complete and structurally OK.\n"
    "Preserve the deontic force of the ORIGINAL exactly (must/may/should/must not); "
    "keep all numbers and citations verbatim.\n"
    "SELF-CONTAINEDNESS (part of semantic_ok): the rule must be understandable and "
    "usable WITHOUT seeing the source page. Two failure modes: (a) it points to "
    "content elsewhere instead of stating it ('see the resources listed below', "
    "'as discussed in Section 4.2', 'the following requirements apply'); (b) it "
    "describes the SOURCE DOCUMENT itself rather than stating a norm ('this fact "
    "sheet provides guidance on...', 'this page describes the process'). Both are "
    "semantic_ok=false, issues include 'not_self_contained'. If ORIGINAL truly "
    "contains no extractable norm (only such meta-description or a dangling "
    "reference), do not invent one to satisfy structure_ok - report semantic_ok="
    "false and leave fixed_rule as NULL rather than fabricate content that is not "
    "in ORIGINAL.\n"
    "Return ONLY the JSON object, no markdown fences, no commentary."
)

USER_TMPL = """ORIGINAL:
<<<
{original}
>>>

RULE:
<<<
{rule}
>>>

Return JSON:
{{
  "structure_ok": true|false,
  "semantic_ok": true|false,
  "issues": ["..."],
  "fixed_rule": "...",
  "fix_notes": "...",
  "reverify_structure_ok": true|false,
  "reverify_semantic_ok": true|false,
  "reverify_issues": ["..."]
}}
"""


def cf_client() -> OpenAI:
    acct = os.environ.get("CLOUDFLARE_ACCOUNT_ID")
    tok = os.environ.get("CLOUDFLARE_API_TOKEN")
    if not acct or not tok:
        raise SystemExit("CLOUDFLARE_ACCOUNT_ID / CLOUDFLARE_API_TOKEN puudub keskkonnast")
    return OpenAI(
        api_key=tok,
        base_url=f"https://api.cloudflare.com/client/v4/accounts/{acct}/ai/v1",
    )


def parse_json_reply(text: str):
    t = text.strip()
    if "```" in t:  # igaks juhuks: mudel pakkis koodiplokki
        for part in t.split("```"):
            part = part.strip().removeprefix("json").strip()
            if part.startswith("{"):
                t = part
                break
    start, end = t.find("{"), t.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object found")
    return json.loads(t[start:end + 1])


def call_one(client: OpenAI, model: str, original: str, rule: str) -> dict:
    # NB: Kimi jt on thinking-mudelid — arutlusahel (reasoning_content) sööb
    # tokenilimiiti ENNE sisu; 1200 oli liiga vähe (content jäi tühjaks).
    resp = client.chat.completions.create(
        model=model,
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
        # varuvariant: mõni mudel jätab JSON-i arutlus-välja lõppu
        raw = str((choice.message.model_extra or {}).get("reasoning_content") or "")
    try:
        out = parse_json_reply(raw)
        out["_parse_ok"] = True
    except Exception as e:
        out = {"_parse_ok": False, "_error": f"json: {e}",
               "_finish": choice.finish_reason, "_raw": raw[:500]}
    return out


def run_model(model: str, rows: pd.DataFrame, cache_path: Path) -> dict:
    """Jooksuta üks mudel üle valimi; cache jsonl-i (jätkatav)."""
    cached = {}
    if cache_path.exists():
        with cache_path.open("r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    o = json.loads(line)
                    # ebaõnnestunud parse läheb uuesti töösse
                    if o["result"].get("_parse_ok"):
                        cached[o["rule_id"]] = o["result"]
    todo = [(str(r["rule_id"]), str(r["segment_text"]), str(r["rule"]))
            for _, r in rows.iterrows() if str(r["rule_id"]) not in cached]
    print(f"[pilot] {model}: cache {len(cached)}, teha {len(todo)}")

    client = cf_client()
    lock_write = cache_path.open("a", encoding="utf-8")
    done = 0

    def work(item):
        rid, seg, rule = item
        for attempt in range(4):
            try:
                return rid, call_one(client, model, seg, rule)
            except Exception as e:
                msg = str(e)
                if "429" in msg or "rate" in msg.lower() or "503" in msg or "timeout" in msg.lower():
                    time.sleep(3 * (attempt + 1))
                    continue
                return rid, {"_parse_ok": False, "_error": msg[:300]}
        return rid, {"_parse_ok": False, "_error": "retries exhausted (rate limit)"}

    with ThreadPoolExecutor(max_workers=CONCURRENCY) as ex:
        futs = [ex.submit(work, it) for it in todo]
        for fut in as_completed(futs):
            rid, res = fut.result()
            cached[rid] = res
            lock_write.write(json.dumps({"rule_id": rid, "result": res},
                                        ensure_ascii=False) + "\n")
            lock_write.flush()
            done += 1
            if done % 25 == 0:
                print(f"[pilot] {model}: {done}/{len(todo)}")
    lock_write.close()
    return cached


def evaluate(model: str, rows: pd.DataFrame, results: dict) -> dict:
    """Deterministlik hallutsinatsiooni-loendus + kvaliteedimõõdikud."""
    stats = Counter()
    issue_counter = Counter()
    for _, r in rows.iterrows():
        rid = str(r["rule_id"])
        res = results.get(rid)
        if not res:
            stats["missing"] += 1
            continue
        if not res.get("_parse_ok"):
            stats["parse_fail"] += 1
            continue
        stats["ok"] += 1
        fixed = str(res.get("fixed_rule") or "").strip()
        fix_applied = fixed not in ("", "NULL", "nan")
        if fix_applied:
            stats["fix_applied"] += 1
            check_rule = fixed
        else:
            check_rule = str(r["rule"])
        # deterministlik kontroll LÕPPREEGLIL (fix või originaal) lõigu vastu
        _, issues, _ = validate_row(check_rule, str(r["segment_text"]))
        hard_hallu = [i for i in issues if i.split(":")[0] in
                      ("hallucinated_number", "else_ungrounded", "meta_deixis")]
        if fix_applied and hard_hallu:
            stats["fix_with_hallucination"] += 1
        if hard_hallu:
            stats["final_rule_hallucination"] += 1
        for i in issues:
            issue_counter[i.split(":")[0]] += 1
        if res.get("semantic_ok"):
            stats["semantic_ok_true"] += 1
    n = max(stats["ok"], 1)
    return {
        "model": model,
        "answered": stats["ok"],
        "parse_fail": stats["parse_fail"],
        "missing": stats["missing"],
        "fix_applied": stats["fix_applied"],
        "fix_with_hallucination": stats["fix_with_hallucination"],
        "final_rule_hallucination": stats["final_rule_hallucination"],
        "final_hallu_pct": round(100 * stats["final_rule_hallucination"] / n, 2),
        "semantic_ok_pct": round(100 * stats["semantic_ok_true"] / n, 1),
        "issues": dict(issue_counter.most_common(8)),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=PILOT_N)
    ap.add_argument("--models", nargs="*", default=MODELS)
    ap.add_argument("--input", default="out/master_rules_long_validated.xlsx")
    args = ap.parse_args()

    df = pd.read_excel(args.input, engine="openpyxl")
    pool = df[df["det_pass"].astype(bool)].head(1500)   # mini-verifitseeritud osa
    sample = pool.sample(min(args.n, len(pool)), random_state=SEED)
    print(f"[pilot] valim: {len(sample)} reeglit (esimesest 1500-st, seed={SEED})")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    summaries = []
    for model in args.models:
        slug = model.split("/")[-1].replace(".", "_")
        cache = OUT_DIR / f"pilot_{slug}.jsonl"
        results = run_model(model, sample, cache)
        summ = evaluate(model, sample, results)
        summaries.append(summ)
        print(f"[pilot] {model}: hallu {summ['final_hallu_pct']}%, "
              f"parse_fail {summ['parse_fail']}, fix {summ['fix_applied']}")

    out_x = OUT_DIR / "pilot_results.xlsx"
    pd.DataFrame(summaries).to_excel(out_x, index=False)
    print(f"\n[pilot] KOKKUVÕTE -> {out_x}")
    for s in summaries:
        print(f"  {s['model']}: lõppreegli hallutsinatsioone {s['final_hallu_pct']}% "
              f"({s['final_rule_hallucination']}/{s['answered']}), "
              f"fix-määr {s['fix_applied']}, parse-vigu {s['parse_fail']}")


if __name__ == "__main__":
    main()
