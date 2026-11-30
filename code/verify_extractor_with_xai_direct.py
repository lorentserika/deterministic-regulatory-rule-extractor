"""Direct xAI Responses API verifier.

This is intentionally separate from the Cloudflare verifier. It reuses the
same prompt, local span precheck, cache semantics, and output columns so the
two routes can be compared without changing the existing audit workflow.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import pandas as pd

from verify_extractor_with_grok420nr import (
    SYSTEM_PROMPT,
    _cell_text,
    load_rows,
    local_pass_result,
    local_span_precheck,
    parse_json_reply,
    stratified_sample,
    user_msg,
)


ENDPOINT = "https://api.x.ai/v1/responses"
DEFAULT_MODEL = "grok-4.20-0309-non-reasoning"


def response_text(payload: dict) -> str:
    """Extract text from Responses API output across its response variants."""
    if isinstance(payload.get("output_text"), str):
        return payload["output_text"]
    chunks = []
    for item in payload.get("output") or []:
        for content in item.get("content") or []:
            text = content.get("text")
            if isinstance(text, str):
                chunks.append(text)
    return "\n".join(chunks)


def call_xai(api_key: str, model: str, source: str, rule: str, agent: str,
             condition: str, action: str, modal_type: str) -> dict:
    body = {
        "model": model,
        "input": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_msg(
                source, rule, agent, condition, action, modal_type)},
        ],
        "temperature": 0,
        "max_output_tokens": 1200,
    }
    request = Request(
        ENDPOINT,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    with urlopen(request, timeout=180) as response:
        payload = json.loads(response.read().decode("utf-8"))
    text = response_text(payload)
    if not text.strip():
        raise ValueError("xAI response contained no output text")
    result = parse_json_reply(text)
    result["_parse_ok"] = True
    return result


def local_items(df: pd.DataFrame, fraction: float, seed: int):
    items = [
        (str(row.id), _cell_text(row.method), _cell_text(row.source_sentence),
         _cell_text(row.rule_text), _cell_text(row.agent),
         _cell_text(row.condition), _cell_text(row.action),
         _cell_text(row.modal_type))
        for row in df.itertuples()
    ]
    suspect, clean = [], []
    for item in items:
        (suspect if local_span_precheck(item) else clean).append(item)
    control_count = math.ceil(len(clean) * fraction) if fraction else 0
    controls = {
        item[0] for item in random.Random(seed).sample(
            clean, min(len(clean), control_count)
        )
    }
    local_only = {
        item[0]: local_pass_result(
            "Lokaalne spanikontroll läbitud; Grokile saadeti kontrollvalim."
        )
        for item in clean
        if item[0] not in controls
    }
    to_judge = suspect + [item for item in clean if item[0] in controls]
    return items, to_judge, local_only, len(suspect), len(controls)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db-path", type=Path, required=True)
    parser.add_argument("--cache-path", type=Path, required=True)
    parser.add_argument("--output-xlsx", type=Path, required=True)
    parser.add_argument("--n", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=20260850)
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--local-control-fraction", type=float, default=0.10)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    args = parser.parse_args()

    api_key = (os.environ.get("XAI_API_KEY")
               or os.environ.get("GROK_API_KEY")
               or os.environ.get("GROK API KEY"))
    if not api_key:
        raise SystemExit("XAI_API_KEY või GROK_API_KEY keskkonnamuutuja puudub")
    if args.concurrency < 1:
        raise SystemExit("--concurrency peab olema vähemalt 1")
    if not 0 <= args.local_control_fraction <= 1:
        raise SystemExit("--local-control-fraction peab olema vahemikus 0..1")

    df = load_rows(args.db_path)
    if args.n < len(df):
        df = stratified_sample(df, args.n, args.seed)
    items, to_judge, local_only, suspect_count, control_count = local_items(
        df, args.local_control_fraction, args.seed
    )
    print(
        f"[xai-direct] rows={len(items)} suspect={suspect_count} "
        f"control={control_count} local_only={len(local_only)}",
        flush=True,
    )

    cached = {}
    if args.cache_path.exists():
        for line in args.cache_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            entry = json.loads(line)
            if entry.get("result", {}).get("_parse_ok"):
                cached[entry["rule_id"]] = entry["result"]
    todo = [item for item in to_judge if item[0] not in cached]
    print(f"[xai-direct] cache_ok={len(cached)} todo={len(todo)}", flush=True)

    args.cache_path.parent.mkdir(parents=True, exist_ok=True)
    with args.cache_path.open("a", encoding="utf-8") as cache_file:
        def work(item):
            rid, method, source, rule, agent, condition, action, modal_type = item
            last_error = ""
            for attempt in range(5):
                try:
                    return rid, call_xai(
                        api_key, args.model, source, rule, agent,
                        condition, action, modal_type,
                    )
                except (HTTPError, URLError, TimeoutError, ValueError) as exc:
                    last_error = str(exc)[:300]
                    if isinstance(exc, HTTPError) and exc.code not in (408, 409, 429, 500, 502, 503, 504):
                        break
                    time.sleep(5 * (attempt + 1))
            return rid, {"_parse_ok": False, "_error": last_error or "request failed"}

        with ThreadPoolExecutor(max_workers=args.concurrency) as executor:
            futures = {executor.submit(work, item): item for item in todo}
            for done, future in enumerate(as_completed(futures), start=1):
                rid, result = future.result()
                cached[rid] = result
                cache_file.write(json.dumps(
                    {"rule_id": rid, "result": result}, ensure_ascii=False
                ) + "\n")
                cache_file.flush()
                if done % 100 == 0 or done == len(todo):
                    print(f"[xai-direct] {done}/{len(todo)}", flush=True)

    rows = []
    for item in items:
        rid, method, source, rule, agent, condition, action, modal_type = item
        result = local_only.get(rid) or cached.get(
            rid, {"_parse_ok": False, "_error": "missing"}
        )
        if result.get("_parse_ok"):
            verdict = result.get("verdict") or "not_ok"
            issues = result.get("issues") or []
            reason = str(result.get("reason", ""))
            components = result.get("component_ok") or {}
            component_verdict = (
                "ok" if all(bool(components.get(k, True)) for k in
                             ("agent", "condition", "action", "modal_type"))
                else "not_ok"
            )
            component_issues = result.get("component_issues") or []
            component_reason = str(result.get("component_reason", ""))
            verification_source = result.get(
                "_verification_source", "xai_direct"
            )
        else:
            verdict = component_verdict = "parse_error"
            issues = []
            reason = str(result.get("_error", ""))
            component_issues = []
            component_reason = ""
            verification_source = "xai_direct"
        rows.append({
            "rule_id": rid, "method": method, "source_sentence": source,
            "rule_text": rule, "agent": agent, "condition": condition,
            "action": action, "modal_type": modal_type,
            "verification_source": verification_source,
            "xai_verdict": verdict, "xai_issues": "; ".join(map(str, issues)),
            "xai_reason": reason,
            "xai_component_verdict": component_verdict,
            "xai_component_issues": "; ".join(map(str, component_issues)),
            "xai_component_reason": component_reason,
        })
    args.output_xlsx.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_excel(args.output_xlsx, index=False, engine="openpyxl")
    print(f"[xai-direct] saved={args.output_xlsx}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
