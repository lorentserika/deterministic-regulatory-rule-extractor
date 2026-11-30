"""Semantically verify every locally clean extractor result with direct xAI.

This is deliberately separate from the recursive repair loop.  It sends only
rows that pass the deterministic local span precheck; no random control sample
or automatic source-code repair is performed here.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.error import HTTPError, URLError

import pandas as pd

from verify_extractor_with_grok420nr import (
    load_rows,
    local_span_precheck,
    parse_json_reply,
    user_msg,
    SYSTEM_PROMPT,
    _cell_text,
)
from verify_extractor_with_xai_direct import (
    DEFAULT_MODEL,
    call_xai,
)


def item_from_row(row):
    return (
        str(row.id), _cell_text(row.method), _cell_text(row.source_sentence),
        _cell_text(row.rule_text), _cell_text(row.agent), _cell_text(row.condition),
        _cell_text(row.action), _cell_text(row.modal_type),
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db-path", type=Path, required=True)
    parser.add_argument("--cache-path", type=Path, required=True)
    parser.add_argument("--output-xlsx", type=Path, required=True)
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    args = parser.parse_args()

    api_key = (os.environ.get("XAI_API_KEY")
               or os.environ.get("GROK_API_KEY")
               or os.environ.get("GROK API KEY"))
    if not api_key:
        raise SystemExit("XAI_API_KEY, GROK_API_KEY või GROK API KEY puudub")
    if args.concurrency < 1:
        raise SystemExit("--concurrency peab olema vähemalt 1")

    df = load_rows(args.db_path)
    all_items = [item_from_row(row) for row in df.itertuples()]
    items = [item for item in all_items if not local_span_precheck(item)]
    print(f"[all-local-ok] total={len(all_items)} local_ok={len(items)} "
          f"local_suspicious={len(all_items) - len(items)}", flush=True)

    cached = {}
    if args.cache_path.exists():
        for line in args.cache_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            entry = json.loads(line)
            if entry.get("result", {}).get("_parse_ok"):
                cached[entry["rule_id"]] = entry["result"]
    todo = [item for item in items if item[0] not in cached]
    print(f"[all-local-ok] cache_ok={len(cached)} todo={len(todo)}", flush=True)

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
                    print(f"[all-local-ok] {done}/{len(todo)}", flush=True)

    output = []
    for item in items:
        rid, method, source, rule, agent, condition, action, modal_type = item
        result = cached.get(rid, {"_parse_ok": False, "_error": "missing"})
        if result.get("_parse_ok"):
            components = result.get("component_ok") or {}
            verdict = result.get("verdict") or "not_ok"
            component_verdict = (
                "ok" if all(bool(components.get(k, True)) for k in
                             ("agent", "condition", "action", "modal_type"))
                else "not_ok"
            )
            issues = result.get("issues") or []
            component_issues = result.get("component_issues") or []
            reason = str(result.get("reason", ""))
            component_reason = str(result.get("component_reason", ""))
        else:
            verdict = component_verdict = "parse_error"
            issues = component_issues = []
            reason = str(result.get("_error", ""))
            component_reason = ""
        output.append({
            "rule_id": rid, "method": method, "source_sentence": source,
            "rule_text": rule, "agent": agent, "condition": condition,
            "action": action, "modal_type": modal_type,
            "verification_source": "xai_direct_all_local_ok",
            "xai_verdict": verdict,
            "xai_issues": "; ".join(map(str, issues)),
            "xai_reason": reason,
            "xai_component_verdict": component_verdict,
            "xai_component_issues": "; ".join(map(str, component_issues)),
            "xai_component_reason": component_reason,
        })

    args.output_xlsx.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(output).to_excel(args.output_xlsx, index=False, engine="openpyxl")
    print(f"[all-local-ok] saved={args.output_xlsx}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
