#!/usr/bin/env python3
"""Batch semantic audit of extracted rules with Moonshot Kimi K3."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from gemma_kimi_semantic_pipeline import (
    KIMI_JUDGE_PROMPT,
    KIMI_MOONSHOT,
    _cell_text,
    client,
    extract_response_text,
    parse_json_reply,
)
from verify_extractor_with_grok420nr import load_rows


BATCH_PROMPT = KIMI_JUDGE_PROMPT + """

You will receive ITEMS as a JSON array. Judge every item independently. Return
one JSON object with exactly one result per input rule_id:
{"results":[{"rule_id":"...","verdict":"ok|not_ok","issues":[],
"reason":"one short sentence","component_ok":{"agent":true,
"condition":true,"action":true,"modal_type":true},
"component_issues":[],"confidence":"high|medium|low"}]}
Do not omit, merge, reorder, or duplicate rule_ids. Return JSON only.
"""

UNCACHED_INPUT_USD_PER_M = 3.00
OUTPUT_USD_PER_M = 15.00


def row_payload(row):
    return {
        "rule_id": str(row.id),
        "source": _cell_text(row.source_sentence),
        "rule": _cell_text(row.rule_text),
        "agent": _cell_text(row.agent),
        "condition": _cell_text(row.condition),
        "action": _cell_text(row.action),
        "modal_type": _cell_text(row.modal_type),
    }


def parse_batch(raw, expected_ids):
    parsed = parse_json_reply(raw)
    results = parsed.get("results")
    if not isinstance(results, list):
        raise ValueError("missing results array")
    by_id = {}
    for result in results:
        if not isinstance(result, dict):
            continue
        rid = str(result.get("rule_id", ""))
        if rid in expected_ids and rid not in by_id:
            result["_parse_ok"] = True
            by_id[rid] = result
    missing = expected_ids - set(by_id)
    if missing:
        raise ValueError("missing rule_ids: " + ",".join(sorted(missing)))
    return by_id


def call_batch(api, rows, max_tokens):
    expected_ids = {str(row.id) for row in rows}
    response = api.chat.completions.create(
        model=KIMI_MOONSHOT,
        max_tokens=max_tokens,
        temperature=1,
        messages=[
            {"role": "system", "content": BATCH_PROMPT},
            {"role": "user", "content": "ITEMS:\n" + json.dumps(
                [row_payload(row) for row in rows], ensure_ascii=False)},
        ],
    )
    usage = response.usage
    prompt_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
    completion_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
    conservative_cost = (
        prompt_tokens * UNCACHED_INPUT_USD_PER_M
        + completion_tokens * OUTPUT_USD_PER_M
    ) / 1_000_000
    return parse_batch(extract_response_text(response), expected_ids), {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": int(getattr(usage, "total_tokens", 0) or 0),
        "conservative_cost_usd": conservative_cost,
    }


def load_cache(path):
    cached = {}
    if not path.exists():
        return cached
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        if item.get("result", {}).get("_parse_ok"):
            cached[str(item["rule_id"])] = item["result"]
    return cached


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db-path", type=Path, default=Path("rules.sqlite"))
    parser.add_argument("--output-dir", type=Path,
                        default=Path("out_verify/kimi_k3_batch_audit"))
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--batch-size", type=int, default=5)
    parser.add_argument("--max-tokens", type=int, default=12000)
    parser.add_argument("--rpm", type=float, default=3.0)
    args = parser.parse_args()
    if args.batch_size < 1 or args.rpm <= 0:
        raise SystemExit("batch-size and rpm must be positive")

    rows = list(load_rows(args.db_path).itertuples())
    if args.limit:
        rows = rows[:args.limit]
    args.output_dir.mkdir(parents=True, exist_ok=True)
    cache_path = args.output_dir / "kimi_k3_batch_cache.jsonl"
    usage_path = args.output_dir / "kimi_k3_batch_usage.jsonl"
    cached = load_cache(cache_path)
    todo = [row for row in rows if str(row.id) not in cached]
    batches = [todo[i:i + args.batch_size]
               for i in range(0, len(todo), args.batch_size)]
    print(f"[kimi-batch] rows={len(rows)} cached={len(cached)} todo={len(todo)} "
          f"batches={len(batches)} batch_size={args.batch_size}", flush=True)

    api = client(KIMI_MOONSHOT)
    interval = 60.0 / args.rpm + 1.0
    next_request_at = 0.0
    completed = 0
    with (cache_path.open("a", encoding="utf-8") as handle,
          usage_path.open("a", encoding="utf-8") as usage_handle):
        for batch_index, batch in enumerate(batches, 1):
            delay = next_request_at - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            try:
                results, usage = call_batch(api, batch, args.max_tokens)
            except Exception as exc:
                print(f"[kimi-batch] batch={batch_index}/{len(batches)} error="
                      f"{str(exc)[:300]}", flush=True)
                next_request_at = time.monotonic() + interval
                continue
            next_request_at = time.monotonic() + interval
            for row in batch:
                rid = str(row.id)
                result = results[rid]
                cached[rid] = result
                handle.write(json.dumps({"rule_id": rid, "result": result},
                                        ensure_ascii=False) + "\n")
            handle.flush()
            usage_record = {"batch": batch_index, "rows": len(batch), **usage}
            usage_handle.write(json.dumps(usage_record, ensure_ascii=False) + "\n")
            usage_handle.flush()
            completed += len(batch)
            print(f"[kimi-batch] batch={batch_index}/{len(batches)} "
                  f"rows_done={completed}/{len(todo)} "
                  f"tokens={usage['total_tokens']} "
                  f"cost_usd<={usage['conservative_cost_usd']:.4f}", flush=True)

    ok = sum(result.get("verdict") == "ok" for result in cached.values())
    not_ok = sum(result.get("verdict") == "not_ok" for result in cached.values())
    print(f"[kimi-batch] cached_total={len(cached)} ok={ok} not_ok={not_ok} "
          f"cache={cache_path}", flush=True)


if __name__ == "__main__":
    main()
