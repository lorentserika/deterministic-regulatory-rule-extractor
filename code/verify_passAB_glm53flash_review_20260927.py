#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GLM-5.3-Flash hindab Pass A->B muudatusi (781) — sama ülesanne mis Sonnetil.

Sama prompt ja eval-komplekt (out_verify/passAB_sonnet_20260927/eval_input.jsonl)
ning samad inference-seaded (temperature=0, reasoning_effort=max, seed, JSON-schema)
mis GLM-i varasematel audititel — triangulatsioon Sonneti verdiktidega.

    python verify_passAB_glm53flash_review_20260927.py --action dry-run
    python verify_passAB_glm53flash_review_20260927.py --action smoke
    python verify_passAB_glm53flash_review_20260927.py --action run --concurrency 4
    python verify_passAB_glm53flash_review_20260927.py --action status
    python verify_passAB_glm53flash_review_20260927.py --action collect

Väljund: out_verify/passAB_sonnet_20260927/{glm_verdicts.jsonl, glm_report.txt}
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

from verify_llm_cascade_with_glm53flash import (
    MAX_COMPLETION_TOKENS,
    MODEL,
    REASONING_EFFORT,
    SEED,
    api_post,
    credentials,
    endpoint,
)
from verify_passAB_sonnet_review_20260927 import SYSTEM_PROMPT, user_msg, custom_id

OUT_DIR = Path("out_verify/passAB_sonnet_20260927")
EVAL_JSONL = OUT_DIR / "eval_input.jsonl"
VERDICTS_JSONL = OUT_DIR / "glm_verdicts.jsonl"
REPORT_TXT = OUT_DIR / "glm_report.txt"
SONNET_JSONL = OUT_DIR / "sonnet_verdicts.jsonl"

PROMPT_SHA256 = hashlib.sha256(SYSTEM_PROMPT.encode("utf-8")).hexdigest()

VERDICT_SCHEMA = {
    "name": "passab_justification",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "verdict": {"type": "string", "enum": ["justified", "not_justified", "unclear"]},
            "reason": {"type": "string"},
            "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
        },
        "required": ["verdict", "reason", "confidence"],
        "additionalProperties": False,
    },
}

sys.stdout.reconfigure(encoding="utf-8")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_rows() -> list[dict]:
    rows = [json.loads(l) for l in
            EVAL_JSONL.read_text(encoding="utf-8").splitlines() if l.strip()]
    ids = [custom_id(r) for r in rows]
    if len(set(ids)) != len(ids):
        raise SystemExit("Korduvad custom_id väärtused eval_input.jsonl-is.")
    return rows


def fingerprint(rows) -> str:
    digest = hashlib.sha256()
    for r in rows:
        for v in (r["segment_id"], r["custom_id"], r["cats"], r["source"],
                  r["a_rules"], r["b_rules"]):
            digest.update(str(v).encode("utf-8"))
            digest.update(b"\x1f")
        digest.update(b"\n")
    return digest.hexdigest()


def state_dir(fp: str) -> Path:
    return OUT_DIR / f"glm53flash_passAB_{PROMPT_SHA256[:8]}_{fp[:8]}"


def ensure_state(rows, fp, create):
    directory = state_dir(fp)
    state_file = directory / "state.json"
    expected = {"model": MODEL, "prompt_sha256": PROMPT_SHA256, "input_sha256": fp,
                "rows": len(rows), "temperature": 0, "seed": SEED,
                "max_completion_tokens": MAX_COMPLETION_TOKENS,
                "reasoning_effort": REASONING_EFFORT,
                "side": "PassAB active-diff justification review (same as Sonnet)"}
    if state_file.exists():
        existing = json.loads(state_file.read_text(encoding="utf-8"))
        if existing != expected:
            raise SystemExit(f"State fingerprint mismatch {state_file}; keeldun jooksude segamisest.")
    elif create:
        directory.mkdir(parents=True, exist_ok=True)
        state_file.write_text(json.dumps(expected, ensure_ascii=False, indent=2), encoding="utf-8")
    return directory


def model_request(r: dict) -> dict:
    return {
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_msg(r["source"], r["a_rules"], r["b_rules"])},
        ],
        "max_completion_tokens": MAX_COMPLETION_TOKENS,
        "temperature": 0,
        "reasoning_effort": REASONING_EFFORT,
        "seed": SEED,
        "response_format": {"type": "json_schema", "json_schema": VERDICT_SCHEMA},
    }


def parse_result(payload) -> dict:
    raw = payload.get("result", payload)
    text = None
    if isinstance(raw, dict):
        text = raw.get("response")
        if text is None and raw.get("choices"):
            text = raw["choices"][0].get("message", {}).get("content")
    if not isinstance(text, str):
        raise ValueError(f"ootamatu result-kuju: {str(raw)[:200]}")
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("JSON puudub vastuses")
    parsed = json.loads(m.group(0))
    verdict = str(parsed.get("verdict", "")).strip().lower()
    if verdict not in {"justified", "not_justified", "unclear"}:
        raise ValueError(f"tundmatu verdict: {verdict}")
    return {"verdict": verdict,
            "reason": str(parsed.get("reason", ""))[:400],
            "confidence": str(parsed.get("confidence", "")),
            "_usage": raw.get("usage") or {}}


def call_judge(account: str, token: str, r: dict) -> dict:
    payload = api_post(endpoint(account, queued=False), token, model_request(r))
    return {"_parse_ok": True, **parse_result(payload)}


def cache_path(directory: Path) -> Path:
    return directory / "cache.jsonl"


def load_cache(directory: Path) -> dict[str, dict]:
    ok = {}
    path = cache_path(directory)
    if not path.exists():
        return ok
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        if rec["result"].get("_parse_ok"):
            ok[rec["key"]] = rec["result"]
    return ok


def smoke(rows) -> None:
    account, token = credentials()
    result = call_judge(account, token, rows[0])
    print(f"[smoke] key={custom_id(rows[0])}")
    print(f"[smoke] {json.dumps({k: v for k, v in result.items() if k != '_usage'}, ensure_ascii=False)[:600]}")


def run(rows, fp, concurrency: int) -> bool:
    directory = ensure_state(rows, fp, create=True)
    successes = load_cache(directory)
    todo = [r for r in rows if custom_id(r) not in successes]
    total = len(rows)
    print(f"[run] model={MODEL}, target={total}, cache={len(successes)}, todo={len(todo)}, concurrency={concurrency}")
    if not todo:
        return len(successes) == total
    account, token = credentials()
    started = time.time()
    done_now = err_now = 0

    def work(r):
        key = custom_id(r)
        last_error = ""
        for attempt in range(7):
            try:
                return key, call_judge(account, token, r)
            except Exception as exc:
                last_error = f"{type(exc).__name__}: {exc}"[:1200]
                low = last_error.lower()
                transient = any(m in low for m in
                                ("429", "rate", "500", "502", "503", "timeout", "capacity", "connection"))
                parse_retry = isinstance(exc, (ValueError, json.JSONDecodeError))
                if transient or (parse_retry and attempt < 1):
                    time.sleep(min(60.0, 2.0 * (2 ** attempt)) + random.uniform(0, 2))
                    continue
                break
        return key, {"_parse_ok": False, "_error": last_error or "unknown"}

    with cache_path(directory).open("a", encoding="utf-8") as fh:
        with ThreadPoolExecutor(max_workers=concurrency) as ex:
            futures = {ex.submit(work, r): r for r in todo}
            for fut in as_completed(futures):
                key, result = fut.result()
                fh.write(json.dumps({"key": key, "attempted_at": utc_now(),
                                     "result": result}, ensure_ascii=False) + "\n")
                fh.flush()
                done_now += 1
                if result.get("_parse_ok"):
                    successes[key] = result
                else:
                    err_now += 1
                if done_now % 10 == 0 or done_now == len(todo):
                    elapsed = max(time.time() - started, 0.001)
                    rate = done_now / elapsed
                    eta = (len(todo) - done_now) / max(rate, 1e-6)
                    print(f"[run] {done_now}/{len(todo)} | kokku {len(successes)}/{total} | "
                          f"erroreid {err_now} | {rate:.2f} r/s | ETA {eta / 60:.1f} min", flush=True)
    return len(successes) == total


def collect(rows, fp) -> None:
    directory = ensure_state(rows, fp, create=False)
    successes = load_cache(directory)
    total = len(rows)
    if len(successes) != total:
        raise SystemExit(f"Valmis {len(successes)}/{total}; kõigepealt --action run.")

    sonnet = {}
    if SONNET_JSONL.exists():
        for l in SONNET_JSONL.read_text(encoding="utf-8").splitlines():
            rec = json.loads(l)
            sonnet[(rec.get("custom_id") or "", rec["segment_id"])] = rec["verdict"]

    out_lines = []
    verdict_by_cat = Counter()
    agree = Counter()
    n_missing_sonnet = 0
    for r in rows:
        key = custom_id(r)
        res = successes[key]
        first_cat = r["cats"].split(";")[0]
        rec = {"segment_id": r["segment_id"], "custom_id": r["custom_id"],
               "cats": r["cats"], "verdict": res["verdict"],
               "reason": res["reason"], "confidence": res["confidence"]}
        out_lines.append(json.dumps(rec, ensure_ascii=False))
        verdict_by_cat[(first_cat, res["verdict"])] += 1
        sv = sonnet.get((r["custom_id"], r["segment_id"]))
        if sv is None:
            n_missing_sonnet += 1
        else:
            agree[("koos" if sv == res["verdict"] else "erinev")] += 1
            if sv == "justified" or res["verdict"] == "justified":
                agree[("mõlemad_justified" if sv == res["verdict"] == "justified"
                       else "ainult_sonnet" if sv == "justified" else "ainult_glm")] += 1
    VERDICTS_JSONL.write_text("\n".join(out_lines) + "\n", encoding="utf-8")

    cats = sorted({c for c, _ in verdict_by_cat})
    lines = [f"GLM-5.3-Flash PassA->B muudatuste hinnang (n={total})", ""]
    total_v = Counter()
    for cat in cats:
        j = verdict_by_cat.get((cat, "justified"), 0)
        nj = verdict_by_cat.get((cat, "not_justified"), 0)
        un = verdict_by_cat.get((cat, "unclear"), 0)
        tot = j + nj + un
        total_v.update({"j": j, "nj": nj, "un": un})
        lines.append(f"{cat:20s} n={tot:4d}  justified {j:4d} ({j / max(1, tot):.0%})  "
                     f"not_justified {nj:4d} ({nj / max(1, tot):.0%})  unclear {un:3d}")
    tj, tnj, tun = total_v["j"], total_v["nj"], total_v["un"]
    ttot = tj + tnj + tun
    lines.append("")
    lines.append(f"{'KOKKU':20s} n={ttot:4d}  justified {tj:4d} ({tj / ttot:.0%})  "
                 f"not_justified {tnj:4d} ({tnj / ttot:.0%})  unclear {tun:3d}")
    lines.append("")
    lines.append(f"Sonnet-GLM kooskõla: {dict(agree)} (sonnet-verdikt puudus {n_missing_sonnet} real)")
    report = "\n".join(lines)
    REPORT_TXT.write_text(report + "\n", encoding="utf-8")
    print("\n" + report)
    print(f"\n[collect] -> {VERDICTS_JSONL} ja {REPORT_TXT}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--action", choices=("dry-run", "smoke", "run", "status", "collect"),
                    default="dry-run")
    ap.add_argument("--concurrency", type=int, default=4)
    args = ap.parse_args()
    if not 1 <= args.concurrency <= 16:
        raise SystemExit("--concurrency peab olema 1..16")
    rows = load_rows()
    fp = fingerprint(rows)
    if args.action == "dry-run":
        src = sum(len(r["source"]) for r in rows)
        print(f"[dry-run] model={MODEL}  prompt={PROMPT_SHA256[:12]}  input={fp[:12]}")
        print(f"[dry-run] read={len(rows)}, source_m2rke={src:,}")
        print(f"[dry-run] temp=0, seed={SEED}, reasoning_effort={REASONING_EFFORT}, "
              f"max_completion={MAX_COMPLETION_TOKENS}, verdict-schema; API-d EI kutsutud")
    elif args.action == "smoke":
        smoke(rows)
    elif args.action == "run":
        if run(rows, fp, args.concurrency):
            collect(rows, fp)
    elif args.action == "status":
        directory = ensure_state(rows, fp, create=False)
        print(f"[status] cache={len(load_cache(directory))}/{len(rows)}, dir={directory}")
    elif args.action == "collect":
        collect(rows, fp)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Katkestatud; vahemälu jääb alles ja jooksu saab jätkata.", file=sys.stderr)
        raise SystemExit(130)
