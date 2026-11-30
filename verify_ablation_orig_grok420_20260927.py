#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Mini-ablatsioon: Grok 4.20 non-reasoning hindab ALGSEID (Pass B) reegleid (402).

Paarikaupa disain: sama mudel (grok-4.20-0309-non-reasoning), sama SYSTEM_PROMPT
(sha 3982e55f...), sama user_msg kuju, temperature=0, max_output_tokens=1000 —
identne fixed-poole auditiga (verify_llm_cascade_with_grok420nr.py). Ainus vahe:
judged_text asemel rule_original; SOURCE = source_asjudged (trunc k6ige kaasa).

Kulu-pidur: xAI Responses API tagastab usage-tokenid; skript hindab jooksvalt
kulu (vaikimisi hinnad $3/M sisend, $15/M valjund) ja PEATAB uute ridade
saatmise, kui --max-usd l2vi on t2is (vahem2lu j22b, j2tkamine tasuta).

    python verify_ablation_orig_grok420_20260927.py --action dry-run
    python verify_ablation_orig_grok420_20260927.py --action smoke
    python verify_ablation_orig_grok420_20260927.py --action run --concurrency 8
    python verify_ablation_orig_grok420_20260927.py --action status
    python verify_ablation_orig_grok420_20260927.py --action collect

V6ti: env XAI_API_KEY / GROK_API_KEY / 'GROK API KEY' v6i fail xai_api_key.txt
(repo juur, gitignore'itud). Valjund: out_verify/ablation_328_20260926/grok_orig.jsonl
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

from verify_llm_cascade_with_grok420nr import (
    ENDPOINT, MODEL, SYSTEM_PROMPT, user_msg, response_text,
)
from verify_llm_cascade_with_glm53flash import api_post  # noqa: F401  (kirjeldus)
from verify_with_claude_batch import parse_json_reply
from urllib.request import Request, urlopen

ABL_DIR = Path("out_verify/ablation_328_20260926")
INPUT_JSONL = ABL_DIR / "ablation_input.jsonl"
OUTPUT_JSONL = ABL_DIR / "grok_orig.jsonl"
KEY_FILE = Path("xai_api_key.txt")
EXPECTED_TOTAL = 402
PROMPT_SHA256 = hashlib.sha256(SYSTEM_PROMPT.encode("utf-8")).hexdigest()
EXPECTED_PROMPT_SHA256 = "3982e55fa73c0baad036fbb35a7dfa627081d53fdbe89a9240c466d138106372"

# Hinnangulised hinnad (grok-4 klassi); --max-usd pidur kasutab neid.
PRICE_IN_PER_M = 3.0
PRICE_OUT_PER_M = 15.0

sys.stdout.reconfigure(encoding="utf-8")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_rows() -> list[dict]:
    rows = [json.loads(l) for l in
            INPUT_JSONL.read_text(encoding="utf-8").splitlines() if l.strip()]
    if len(rows) != EXPECTED_TOTAL:
        raise SystemExit(f"Ootasin {EXPECTED_TOTAL} rida, sain {len(rows)}")
    if len({r["rule_id"] for r in rows}) != len(rows):
        raise SystemExit("Korduvad rule_id v22rtused.")
    return rows


def fingerprint(rows: list[dict]) -> str:
    d = hashlib.sha256()
    for r in rows:
        for v in (r["rule_id"], r["source_asjudged"], r["rule_original"]):
            d.update(str(v).encode("utf-8")); d.update(b"\x1f")
        d.update(b"\n")
    return d.hexdigest()


def state_dir(fp: str) -> Path:
    return ABL_DIR / f"grok420nr_ablation_orig_{PROMPT_SHA256[:8]}_{fp[:8]}"


def ensure_state(rows: list[dict], fp: str, create: bool) -> Path:
    directory = state_dir(fp)
    sf = directory / "state.json"
    expected = {"model": MODEL, "prompt_sha256": PROMPT_SHA256, "input_sha256": fp,
                "rows": len(rows), "temperature": 0, "max_output_tokens": 1000,
                "side": "orig (Pass B rule_original, source_asjudged)"}
    if sf.exists():
        if json.loads(sf.read_text(encoding="utf-8")) != expected:
            raise SystemExit(f"State mismatch {sf}; keeldun segamisest.")
    elif create:
        directory.mkdir(parents=True, exist_ok=True)
        sf.write_text(json.dumps(expected, ensure_ascii=False, indent=2), encoding="utf-8")
    return directory


def resolve_key() -> str:
    import os
    for name in ("XAI_API_KEY", "GROK_API_KEY", "GROK API KEY"):
        key = os.environ.get(name)
        if key and key.strip():
            return key.strip()
    if KEY_FILE.exists():
        key = KEY_FILE.read_text(encoding="utf-8").strip()
        if key:
            return key
    raise SystemExit("xAI v6ti puudub: sea env XAI_API_KEY v6i kirjuta faili xai_api_key.txt")


def call_judge(api_key: str, source: str, rule: str) -> dict:
    body = {
        "model": MODEL,
        "input": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_msg(source, rule)},
        ],
        "temperature": 0,
        "max_output_tokens": 1000,
    }
    request = Request(ENDPOINT, data=json.dumps(body).encode("utf-8"),
                      headers={"Content-Type": "application/json",
                               "Authorization": f"Bearer {api_key}"}, method="POST")
    with urlopen(request, timeout=180) as response:
        payload = json.loads(response.read().decode("utf-8"))
    usage = payload.get("usage") or {}
    txt = response_text(payload)
    try:
        out = parse_json_reply(txt)
        out["_parse_ok"] = True
    except Exception as exc:
        out = {"_parse_ok": False, "_error": f"json: {exc}", "_raw": txt[:300]}
    out["_usage"] = {"input_tokens": int(usage.get("input_tokens") or 0),
                     "output_tokens": int(usage.get("output_tokens") or 0)}
    return out


def normalize(res: dict) -> dict:
    structure_ok = bool(res.get("structure_ok"))
    semantic_ok = bool(res.get("semantic_ok"))
    computed = "ok" if structure_ok and semantic_ok else "not_ok"
    declared = str(res.get("verdict", "")).strip().lower()
    verdict = declared if declared in {"ok", "not_ok"} else computed
    if verdict == "ok" and computed == "not_ok":
        verdict = "not_ok"
    issues = res.get("issues") or []
    if not isinstance(issues, list):
        issues = [str(issues)]
    return {"verdict": verdict, "structure_ok": structure_ok,
            "semantic_ok": semantic_ok, "issues": [str(i) for i in issues],
            "reason": str(res.get("reason", "")),
            "confidence": str(res.get("confidence", ""))}


def cache_path(directory: Path) -> Path:
    return directory / "cache.jsonl"


def load_cache(directory: Path) -> dict[str, dict]:
    ok: dict[str, dict] = {}
    p = cache_path(directory)
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                if rec["result"].get("_parse_ok"):
                    ok[str(rec["rule_id"])] = rec["result"]
    return ok


def smoke(rows: list[dict]) -> None:
    key = resolve_key()
    r = rows[0]
    res = call_judge(key, str(r["source_asjudged"]), str(r["rule_original"]))
    print(f"[smoke] rule_id={r['rule_id']}")
    print(f"[smoke] parse_ok={res.get('_parse_ok')} verdict={res.get('verdict')}")
    print(f"[smoke] usage={res.get('_usage')}")


def run(rows: list[dict], fp: str, concurrency: int, max_usd: float) -> bool:
    directory = ensure_state(rows, fp, create=True)
    successes = load_cache(directory)
    todo = [r for r in rows if str(r["rule_id"]) not in successes]
    prior_in = sum(int(s.get("_usage", {}).get("input_tokens", 0)) for s in successes.values())
    prior_out = sum(int(s.get("_usage", {}).get("output_tokens", 0)) for s in successes.values())
    print(f"[run] model={MODEL} target={len(rows)} cache={len(successes)} todo={len(todo)} "
          f"conc={concurrency} max_usd=${max_usd:.2f}")
    if not todo:
        return len(successes) == EXPECTED_TOTAL
    key = resolve_key()
    started = time.time()
    lock = threading.Lock()
    spent = {"in": prior_in, "out": prior_out}
    done_now = err_now = 0
    cap_hit = False

    def est_usd() -> float:
        return spent["in"] / 1e6 * PRICE_IN_PER_M + spent["out"] / 1e6 * PRICE_OUT_PER_M

    def work(r: dict):
        rid = str(r["rule_id"])
        last = ""
        for attempt in range(8):
            try:
                return rid, call_judge(key, str(r["source_asjudged"]), str(r["rule_original"]))
            except Exception as exc:
                last = str(exc)
                if any(t in last.lower() for t in ("429", "rate", "503", "502", "timeout")):
                    time.sleep(min(60.0, 2.0 * (2 ** attempt)) + random.uniform(0, 3))
                    continue
                return rid, {"_parse_ok": False, "_error": last[:300]}
        return rid, {"_parse_ok": False, "_error": "rate limit retries exhausted"}

    with cache_path(directory).open("a", encoding="utf-8") as fh:
        with ThreadPoolExecutor(max_workers=concurrency) as ex:
            pending = set()
            it = iter(todo)
            exhausted = False
            while pending or not exhausted:
                while not exhausted and len(pending) < concurrency:
                    with lock:
                        over = est_usd() >= max_usd
                    if over:
                        cap_hit = True
                        exhausted = True
                        break
                    try:
                        r = next(it)
                    except StopIteration:
                        exhausted = True
                        break
                    pending.add(ex.submit(work, r))
                if not pending:
                    break
                for fut in as_completed(pending, timeout=None):
                    pending.discard(fut)
                    rid, res = fut.result()
                    fh.write(json.dumps({"rule_id": rid, "attempted_at": utc_now(),
                                         "result": res}, ensure_ascii=False) + "\n")
                    fh.flush()
                    done_now += 1
                    if res.get("_parse_ok"):
                        successes[rid] = res
                        u = res.get("_usage") or {}
                        with lock:
                            spent["in"] += int(u.get("input_tokens") or 0)
                            spent["out"] += int(u.get("output_tokens") or 0)
                    else:
                        err_now += 1
                    if done_now % 10 == 0 or done_now == len(todo):
                        el = max(time.time() - started, 0.001)
                        print(f"[run] {done_now}/{len(todo)} | kokku {len(successes)}/{EXPECTED_TOTAL} | "
                              f"err {err_now} | est ${est_usd():.2f} | ETA {(len(todo) - done_now) / max(done_now / el, 1e-6) / 60:.1f} min",
                              flush=True)
                    break_out = False
                    with lock:
                        break_out = est_usd() >= max_usd
                    if break_out:
                        cap_hit = True
                    break
                if cap_hit:
                    for fut in pending:
                        fut.cancel()
                    pending.clear()
                    exhausted = True
    print(f"[run] l6pp: kokku {len(successes)}/{EXPECTED_TOTAL}, est kulunud ${est_usd():.2f}"
          + ("  ** KULU-PIRAV T2IS — j2tka hiljem sama k2suga **" if cap_hit else ""))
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
        norm = normalize(successes[rid])
        if norm["verdict"] == "ok":
            n_ok += 1
        else:
            n_nok += 1
        vf = str(fixed[rid].get("grok_verdict_fixed") or "").strip().lower()
        pair = f"{norm['verdict']}->{vf}" if vf in {"ok", "not_ok"} else None
        if pair in flips:
            flips[pair] += 1
        elif pair is not None:
            flips["same"] += 1
        else:
            flips["n/a"] += 1
        out_lines.append(json.dumps({
            "rule_id": rid, "grok420nr_orig_status": "done",
            "grok420nr_orig_verdict": norm["verdict"],
            "grok420nr_orig_structure_ok": norm["structure_ok"],
            "grok420nr_orig_semantic_ok": norm["semantic_ok"],
            "grok420nr_orig_issues": norm["issues"],
            "grok420nr_orig_reason": norm["reason"],
            "grok420nr_orig_confidence": norm["confidence"],
        }, ensure_ascii=False))
    OUTPUT_JSONL.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    print(f"\n[collect] -> {OUTPUT_JSONL} ({len(out_lines)} rida)")
    print(f"[collect] ORIG-pool: ok {n_ok}, not_ok {n_nok} (not_ok {n_nok / EXPECTED_TOTAL:.1%})")
    print(f"[collect] Paarikaupa fixed vastu: {flips}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--action", choices=("dry-run", "smoke", "run", "status", "collect"),
                    default="dry-run")
    ap.add_argument("--concurrency", type=int, default=8)
    ap.add_argument("--max-usd", type=float, default=6.0,
                    help="peata uute ridade saatmine, kui hinnanguline kulu yletab selle (default 6.0)")
    args = ap.parse_args()
    if PROMPT_SHA256 != EXPECTED_PROMPT_SHA256:
        raise SystemExit(f"Prompti r2si muutunud: {PROMPT_SHA256}")
    rows = load_rows()
    fp = fingerprint(rows)
    if args.action == "dry-run":
        src = sum(len(str(r["source_asjudged"])) for r in rows)
        est_in = (src + 402 * (len(SYSTEM_PROMPT) + 250)) / 4
        est_out = 402 * 350
        print(f"[dry-run] model={MODEL} prompt={PROMPT_SHA256[:12]} input={fp[:12]} read={len(rows)}")
        print(f"[dry-run] hinnang: sisend ~{est_in / 1e6:.2f}M tok, v2ljund ~{est_out / 1e3:.0f}k tok, "
              f"kulu ~${est_in / 1e6 * PRICE_IN_PER_M + est_out / 1e6 * PRICE_OUT_PER_M:.2f}")
        print("[dry-run] API-d EI kutsutud")
    elif args.action == "smoke":
        smoke(rows)
    elif args.action == "run":
        if run(rows, fp, args.concurrency, args.max_usd):
            collect(rows, fp)
    elif args.action == "status":
        directory = ensure_state(rows, fp, create=False)
        ok = load_cache(directory)
        tin = sum(int(s.get("_usage", {}).get("input_tokens", 0)) for s in ok.values())
        tout = sum(int(s.get("_usage", {}).get("output_tokens", 0)) for s in ok.values())
        usd = tin / 1e6 * PRICE_IN_PER_M + tout / 1e6 * PRICE_OUT_PER_M
        print(f"[status] cache={len(ok)}/{EXPECTED_TOTAL} | hinnanguline kulu ${usd:.2f} "
              f"(in {tin:,}, out {tout:,})")
    elif args.action == "collect":
        collect(rows, fp)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Katkestatud; vahem2lu j22b alles.", file=sys.stderr)
        raise SystemExit(130)
