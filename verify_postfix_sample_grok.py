"""Verify the post-change sample with grok420nr."""
import argparse
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd
from openai import OpenAI

from verify_with_claude_batch import SYSTEM_PROMPT, user_msg, parse_json_reply


MODEL = "grok/grok-4.20-0309-non-reasoning"
INPUT = Path("out_verify/extractor_postfix_10pct_sample.xlsx")
OUTPUT = Path("out_verify/extractor_postfix_10pct_grok420nr.xlsx")
CACHE = Path("out_verify/extractor_postfix_10pct_grok_cache.jsonl")


def client():
    account = os.environ["CLOUDFLARE_ACCOUNT_ID"]
    token = os.environ["CLOUDFLARE_AIG_TOKEN"]
    return OpenAI(
        api_key=token,
        base_url=f"https://gateway.ai.cloudflare.com/v1/{account}/rules/compat",
        default_headers={"cf-aig-authorization": f"Bearer {token}"},
    )


def judge(api, source, rule):
    response = api.chat.completions.create(
        model=MODEL,
        max_tokens=1500,
        temperature=0,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_msg(source, rule, rule)},
        ],
    )
    text = response.choices[0].message.content or ""
    try:
        result = parse_json_reply(text)
        result["_parse_ok"] = True
        return result
    except Exception as exc:
        return {"_parse_ok": False, "_error": str(exc)[:300], "_raw": text[:500]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--concurrency", type=int, default=8)
    args = parser.parse_args()
    frame = pd.read_excel(INPUT, sheet_name="sample").fillna("")
    cached = {}
    if CACHE.exists():
        for line in CACHE.read_text(encoding="utf-8").splitlines():
            if line.strip():
                item = json.loads(line)
                if item["result"].get("_parse_ok"):
                    cached[str(item["sample_index"])] = item["result"]
    todo = [row for _, row in frame.iterrows()
            if str(row["sample_index"]) not in cached]
    print(f"Rows: {len(frame)}, cached: {len(cached)}, to judge: {len(todo)}", flush=True)
    api = client()
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    with CACHE.open("a", encoding="utf-8") as cache_file:
        def work(row):
            for attempt in range(5):
                try:
                    return str(row["sample_index"]), judge(
                        api, str(row["source_sentence"]), str(row["rule_text"])
                    )
                except Exception as exc:
                    if any(word in str(exc).lower()
                           for word in ("429", "rate", "502", "503", "timeout")):
                        time.sleep(5 * (attempt + 1))
                        continue
                    return str(row["sample_index"]), {"_parse_ok": False, "_error": str(exc)[:300]}
            return str(row["sample_index"]), {"_parse_ok": False, "_error": "retry limit"}

        with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
            futures = [pool.submit(work, row) for row in todo]
            for number, future in enumerate(as_completed(futures), 1):
                sample_index, result = future.result()
                cached[sample_index] = result
                cache_file.write(json.dumps({"sample_index": sample_index, "result": result},
                                            ensure_ascii=False) + "\n")
                cache_file.flush()
                if number % 20 == 0 or number == len(todo):
                    print(f"Completed {number}/{len(todo)}", flush=True)

    out = frame.copy()
    verdicts = []
    issues = []
    reasons = []
    for _, row in out.iterrows():
        result = cached.get(str(row["sample_index"]), {"_parse_ok": False, "_error": "missing"})
        if not result.get("_parse_ok"):
            verdicts.append("parse_error")
            issues.append("")
            reasons.append(result.get("_error", ""))
            continue
        ok = bool(result.get("claude_structure_ok")) and bool(result.get("claude_semantic_ok"))
        verdicts.append("ok" if ok else "not_ok")
        issues.append("; ".join(map(str, result.get("claude_issues") or [])))
        reasons.append(result.get("improvement_notes", ""))
    out["grok420nr_verdict"] = verdicts
    out["grok420nr_issues"] = issues
    out["grok420nr_reason"] = reasons
    out.to_excel(OUTPUT, index=False, engine="openpyxl")
    print(f"Saved {OUTPUT}")
    print(out["grok420nr_verdict"].value_counts().to_string())


if __name__ == "__main__":
    main()
