#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Mini-ablatsioon: GLM-5.3-Flash hindab ALGSEID (Pass B) reegleid (402 rida).

Paarikaupa disain: sama mudel (@cf/zai-org/glm-5.3-flash), sama SYSTEM_PROMPT
(sha 3982e55f...), sama user_msg kuju ja samad inference-seaded (temperature=0,
max_completion_tokens=4000, reasoning_effort=max, seed=20260827, JSON-schema)
nagu fixed-poole auditil (verify_llm_cascade_with_glm53flash.py). Ainus vahe:
judged_text asemel hinnatakse rule_original'i; SOURCE on source_asjudged
(trunc-read samal kujul kärbituna, lisamärkusteta).

    python verify_ablation_orig_glm53flash_20260927.py --action dry-run
    python verify_ablation_orig_glm53flash_20260927.py --action smoke
    python verify_ablation_orig_glm53flash_20260927.py --action run --concurrency 4
    python verify_ablation_orig_glm53flash_20260927.py --action status
    python verify_ablation_orig_glm53flash_20260927.py --action collect

Sünkroonne, samaaegne, taastatav JSONL-vahemälu (sama muster mis fixed-poolel).
CLOUDFLARE_ACCOUNT_ID + CLOUDFLARE_API_TOKEN (v6i Wrangler OAuth) vajalikud.
Valjund: out_verify/ablation_328_20260926/glm_orig.jsonl
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

from verify_llm_cascade_with_grok420nr import SYSTEM_PROMPT, user_msg
from verify_llm_cascade_with_glm53flash import (
    JUDGE_SCHEMA,
    MAX_COMPLETION_TOKENS,
    MODEL,
    REASONING_EFFORT,
    SEED,
    api_post,
    credentials,
    endpoint,
    normalize_judgment,
)

ABL_DIR = Path("out_verify/ablation_328_20260926")
INPUT_JSONL = ABL_DIR / "ablation_input.jsonl"
OUTPUT_JSONL = ABL_DIR / "glm_orig.jsonl"
EXPECTED_TOTAL = 402
PROMPT_SHA256 = hashlib.sha256(SYSTEM_PROMPT.encode("utf-8")).hexdigest()
EXPECTED_PROMPT_SHA256 = "3982e55fa73c0baad036fbb35a7dfa627081d53fdbe89a9240c466d138106372"

sys.stdout.reconfigure(encoding="utf-8")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_rows() -> list[dict]:
    rows = [json.loads(l) for l in
            INPUT_JSONL.read_text(encoding="utf-8").splitlines() if l.strip()]
    if len(rows) != EXPECTED_TOTAL:
        raise SystemExit(f"Ootasin {EXPECTED_TOTAL} rida, sain {len(rows)}: {INPUT_JSONL}")
    ids = [r["rule_id"] for r in rows]
    if len(set(ids)) != len(ids):
        raise SystemExit("Korduvad rule_id v22rtused sisendis.")
    return rows


def fingerprint(rows: list[dict]) -> str:
    digest = hashlib.sha256()
    for r in rows:
        for v in (r["rule_id"], r["source_asjudged"], r["rule_original"]):
            digest.update(str(v).encode("utf-8"))
            digest.update(b"\x1f")
        digest.update(b"\n")
    return digest.hexdigest()


def state_dir(fp: str) -> Path:
    return ABL_DIR / f"glm53flash_ablation_orig_{PROMPT_SHA256[:8]}_{fp[:8]}"


def ensure_state(rows: list[dict], fp: str, create: bool) -> Path:
    directory = state_dir(fp)
    state_file = directory / "state.json"
    expected = {
        "model": MODEL, "prompt_sha256": PROMPT_SHA256, "input_sha256": fp,
        "rows": len(rows), "temperature": 0, "seed": SEED,
        "max_completion_tokens": MAX_COMPLETION_TOKENS,
        "reasoning_effort": REASONING_EFFORT,
        "side": "orig (Pass B rule_original, source_asjudged)",
    }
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
            {"role": "user", "content": user_msg(str(r["source_asjudged"]), str(r["rule_original"]))},
        ],
        "max_completion_tokens": MAX_COMPLETION_TOKENS,
        "temperature": 0,
        "reasoning_effort": REASONING_EFFORT,
        "seed": SEED,
        "response_format": {"type": "json_schema", "json_schema": JUDGE_SCHEMA},
    }


def cache_path(directory: Path) -> Path:
    return directory / "cache.jsonl"


def load_cache(directory: Path) -> dict[str, dict]:
    ok: dict[str, dict] = {}
    path = cache_path(directory)
    if not path.exists():
        return ok
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        rid = str(rec["rule_id"])
        if rec["result"].get("_parse_ok"):
            ok[rid] = rec["result"]
    return ok


def call_judge(account: str, token: str, r: dict) -> dict:
    payload = api_post(endpoint(account, queued=False), token, model_request(r))
    raw = payload.get("result", payload)
    judgment = normalize_judgment(raw)
    usage = raw.get("usage") if isinstance(raw, dict) else {}
    return {"_parse_ok": True, **judgment, "_usage": usage or {}}


def smoke(rows: list[dict]) -> None:
    account, token = credentials()
    r = rows[0]
    result = call_judge(account, token, r)
    print(f"[smoke] rule_id={r['rule_id']}")
    print(f"[smoke] judgment={json.dumps({k: v for k, v in result.items() if k != '_usage'}, ensure_ascii=False)}")
    print(f"[smoke] usage={json.dumps(result.get('_usage'), ensure_ascii=False)}")


def run(rows: list[dict], fp: str, concurrency: int) -> bool:
    directory = ensure_state(rows, fp, create=True)
    successes = load_cache(directory)
    todo = [r for r in rows if str(r["rule_id"]) not in successes]
    print(f"[run] model={MODEL}, target={len(rows)}, cache={len(successes)}, todo={len(todo)}, concurrency={concurrency}")
    if not todo:
        return len(successes) == EXPECTED_TOTAL
    account, token = credentials()
    started = time.time()
    done_now = err_now = 0

    def work(r: dict):
        rid = str(r["rule_id"])
        last_error = ""
        for attempt in range(7):
            try:
                return rid, call_judge(account, token, r)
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
        return rid, {"_parse_ok": False, "_error": last_error or "unknown"}

    with cache_path(directory).open("a", encoding="utf-8") as fh:
        with ThreadPoolExecutor(max_workers=concurrency) as ex:
            futures = {ex.submit(work, r): r for r in todo}
            for fut in as_completed(futures):
                rid, result = fut.result()
                fh.write(json.dumps({"rule_id": rid, "attempted_at": utc_now(),
                                     "result": result}, ensure_ascii=False) + "\n")
                fh.flush()
                done_now += 1
                if result.get("_parse_ok"):
                    successes[rid] = result
                else:
                    err_now += 1
                if done_now % 10 == 0 or done_now == len(todo):
                    elapsed = max(time.time() - started, 0.001)
                    rate = done_now / elapsed
                    eta = (len(todo) - done_now) / max(rate, 1e-6)
                    print(f"[run] {done_now}/{len(todo)} | kokku {len(successes)}/{EXPECTED_TOTAL} | "
                          f"erroreid {err_now} | {rate:.2f} r/s | ETA {eta / 60:.1f} min", flush=True)
    return len(successes) == EXPECTED_TOTAL


def collect(rows: list[dict], fp: str) -> None:
    directory = ensure_state(rows, fp, create=False)
    successes = load_cache(directory)
    if len(successes) != EXPECTED_TOTAL:
        raise SystemExit(f"Valmis {len(successes)}/{EXPECTED_TOTAL}; k6igepealt --action run.")
    fixed = {r["rule_id"]: r for r in rows}
    out_lines = []
    n_ok = n_nok = 0
    flips = {"ok->not_ok": 0, "not_ok->ok": 0, "same": 0, "n/a": 0}
    for r in rows:
        rid = r["rule_id"]
        res = successes[rid]
        if res["verdict"] == "ok":
            n_ok += 1
        else:
            n_nok += 1
        vf = str(fixed[rid].get("glm_verdict_fixed") or "").strip().lower()
        pair = f"{res['verdict']}->{vf}" if vf in {"ok", "not_ok"} else None
        if pair in flips:
            flips[pair] += 1
        elif pair is not None:
            flips["same"] += 1
        else:
            flips["n/a"] += 1
        out_lines.append(json.dumps({
            "rule_id": rid, "glm53flash_orig_status": "done",
            "glm53flash_orig_verdict": res["verdict"],
            "glm53flash_orig_structure_ok": res["structure_ok"],
            "glm53flash_orig_semantic_ok": res["semantic_ok"],
            "glm53flash_orig_issues": res["issues"],
            "glm53flash_orig_reason": res["reason"],
            "glm53flash_orig_confidence": res["confidence"],
        }, ensure_ascii=False))
    OUTPUT_JSONL.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    print(f"\n[collect] -> {OUTPUT_JSONL} ({len(out_lines)} rida)")
    print(f"[collect] ORIG-pool: ok {n_ok}, not_ok {n_nok} (not_ok {n_nok / EXPECTED_TOTAL:.1%})")
    print(f"[collect] Paarikaupa fixed vastu: {flips}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--action", choices=("dry-run", "smoke", "run", "status", "collect"),
                    default="dry-run")
    ap.add_argument("--concurrency", type=int, default=4)
    args = ap.parse_args()
    if not 1 <= args.concurrency <= 16:
        raise SystemExit("--concurrency peab olema 1..16")
    if PROMPT_SHA256 != EXPECTED_PROMPT_SHA256:
        raise SystemExit(f"Prompti r2si muutunud: {PROMPT_SHA256}")
    rows = load_rows()
    fp = fingerprint(rows)
    if args.action == "dry-run":
        src = sum(len(str(r["source_asjudged"])) for r in rows)
        print(f"[dry-run] model={MODEL}  prompt={PROMPT_SHA256[:12]}  input={fp[:12]}")
        print(f"[dry-run] read={len(rows)}, source_m2rke={src:,}, "
              f"trunc={sum(1 for r in rows if r.get('segment_truncated'))}")
        print(f"[dry-run] temp=0, seed={SEED}, reasoning_effort={REASONING_EFFORT}, "
              f"max_completion={MAX_COMPLETION_TOKENS}, JSON-schema; API-d EI kutsutud")
    elif args.action == "smoke":
        smoke(rows)
    elif args.action == "run":
        if run(rows, fp, args.concurrency):
            collect(rows, fp)
    elif args.action == "status":
        directory = ensure_state(rows, fp, create=False)
        ok = load_cache(directory)
        print(f"[status] cache={len(ok)}/{EXPECTED_TOTAL}, dir={directory}")
    elif args.action == "collect":
        collect(rows, fp)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Katkestatud; vahem2lu j22b alles ja jooksu saab j2tkata.", file=sys.stderr)
        raise SystemExit(130)
