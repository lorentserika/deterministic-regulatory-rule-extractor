#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Grok 4.20 non-reasoning hindab Pass A->B muudatusi (781) — sama ülesanne mis
Sonnetil ja GLM-il (sama prompt, sama eval_input.jsonl).

    python verify_passAB_grok420_review_20260927.py --action dry-run
    python verify_passAB_grok420_review_20260927.py --action smoke
    python verify_passAB_grok420_review_20260927.py --action run --concurrency 8
    python verify_passAB_grok420_review_20260927.py --action status
    python verify_passAB_grok420_review_20260927.py --action collect

Kulu-pidur --max-usd (vaikimisi 8.0): peatab uute ridade saatmise, vahemälu jääb.
Võti: env XAI_API_KEY / GROK_API_KEY / 'GROK API KEY' või xai_api_key.txt (gitignore'itud).
Väljund: out_verify/passAB_sonnet_20260927/{grok_verdicts.jsonl, grok_report.txt}
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

from verify_llm_cascade_with_grok420nr import ENDPOINT, MODEL, response_text
from verify_passAB_sonnet_review_20260927 import SYSTEM_PROMPT, user_msg, custom_id

OUT_DIR = Path("out_verify/passAB_sonnet_20260927")
EVAL_JSONL = OUT_DIR / "eval_input.jsonl"
VERDICTS_JSONL = OUT_DIR / "grok_verdicts.jsonl"
REPORT_TXT = OUT_DIR / "grok_report.txt"
SONNET_JSONL = OUT_DIR / "sonnet_verdicts.jsonl"
GLM_JSONL = OUT_DIR / "glm_verdicts.jsonl"
KEY_FILE = Path("xai_api_key.txt")

PROMPT_SHA256 = hashlib.sha256(SYSTEM_PROMPT.encode("utf-8")).hexdigest()
PRICE_IN_PER_M = 3.0
PRICE_OUT_PER_M = 15.0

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
    d = hashlib.sha256()
    for r in rows:
        for v in (r["segment_id"], r["custom_id"], r["cats"], r["source"],
                  r["a_rules"], r["b_rules"]):
            d.update(str(v).encode("utf-8"))
            d.update(b"\x1f")
        d.update(b"\n")
    return d.hexdigest()


def state_dir(fp: str) -> Path:
    return OUT_DIR / f"grok420nr_passAB_{PROMPT_SHA256[:8]}_{fp[:8]}"


def ensure_state(rows, fp, create):
    directory = state_dir(fp)
    sf = directory / "state.json"
    expected = {"model": MODEL, "prompt_sha256": PROMPT_SHA256, "input_sha256": fp,
                "rows": len(rows), "temperature": 0, "max_output_tokens": 1000,
                "side": "PassAB active-diff justification review (same as Sonnet/GLM)"}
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
    raise SystemExit("xAI võti puudub: sea env XAI_API_KEY või kirjuta faili xai_api_key.txt")


def parse_verdict(txt: str) -> dict:
    m = re.search(r"\{.*\}", txt, re.S)
    if not m:
        raise ValueError("JSON puudub vastuses")
    parsed = json.loads(m.group(0))
    verdict = str(parsed.get("verdict", "")).strip().lower()
    if verdict not in {"justified", "not_justified", "unclear"}:
        raise ValueError(f"tundmatu verdict: {verdict}")
    return {"verdict": verdict,
            "reason": str(parsed.get("reason", ""))[:400],
            "confidence": str(parsed.get("confidence", ""))}


def call_judge(api_key: str, r: dict) -> dict:
    body = {
        "model": MODEL,
        "input": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_msg(r["source"], r["a_rules"], r["b_rules"])},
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
        out = parse_verdict(txt)
        out["_parse_ok"] = True
    except Exception as exc:
        out = {"_parse_ok": False, "_error": f"json: {exc}", "_raw": txt[:300]}
    out["_usage"] = {"input_tokens": int(usage.get("input_tokens") or 0),
                     "output_tokens": int(usage.get("output_tokens") or 0)}
    return out


def cache_path(directory: Path) -> Path:
    return directory / "cache.jsonl"


def load_cache(directory: Path) -> dict[str, dict]:
    ok = {}
    p = cache_path(directory)
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                if rec["result"].get("_parse_ok"):
                    ok[rec["key"]] = rec["result"]
    return ok


def smoke(rows) -> None:
    key = resolve_key()
    res = call_judge(key, rows[0])
    print(f"[smoke] key={custom_id(rows[0])}")
    print(f"[smoke] parse_ok={res.get('_parse_ok')} verdict={res.get('verdict')}")
    print(f"[smoke] usage={res.get('_usage')}")


def run(rows, fp, concurrency: int, max_usd: float) -> bool:
    directory = ensure_state(rows, fp, create=True)
    successes = load_cache(directory)
    todo = [r for r in rows if custom_id(r) not in successes]
    total = len(rows)
    prior_in = sum(int(s.get("_usage", {}).get("input_tokens", 0)) for s in successes.values())
    prior_out = sum(int(s.get("_usage", {}).get("output_tokens", 0)) for s in successes.values())
    print(f"[run] model={MODEL} target={total} cache={len(successes)} todo={len(todo)} "
          f"conc={concurrency} max_usd=${max_usd:.2f}")
    if not todo:
        return len(successes) == total
    key = resolve_key()
    started = time.time()
    lock = threading.Lock()
    spent = {"in": prior_in, "out": prior_out}
    done_now = err_now = 0
    cap_hit = False

    def est_usd() -> float:
        return spent["in"] / 1e6 * PRICE_IN_PER_M + spent["out"] / 1e6 * PRICE_OUT_PER_M

    def work(r):
        k = custom_id(r)
        last = ""
        for attempt in range(8):
            try:
                return k, call_judge(key, r)
            except Exception as exc:
                last = str(exc)
                low = last.lower()
                if any(t in low for t in ("429", "rate", "503", "502", "timeout")):
                    time.sleep(min(60.0, 2.0 * (2 ** attempt)) + random.uniform(0, 3))
                    continue
                if isinstance(exc, (ValueError, json.JSONDecodeError)) and attempt < 1:
                    time.sleep(2)
                    continue
                return k, {"_parse_ok": False, "_error": last[:300]}
        return k, {"_parse_ok": False, "_error": "rate limit retries exhausted"}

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
                    k, res = fut.result()
                    fh.write(json.dumps({"key": k, "attempted_at": utc_now(),
                                         "result": res}, ensure_ascii=False) + "\n")
                    fh.flush()
                    done_now += 1
                    if res.get("_parse_ok"):
                        successes[k] = res
                        u = res.get("_usage") or {}
                        with lock:
                            spent["in"] += int(u.get("input_tokens") or 0)
                            spent["out"] += int(u.get("output_tokens") or 0)
                    else:
                        err_now += 1
                    if done_now % 10 == 0 or done_now == len(todo):
                        el = max(time.time() - started, 0.001)
                        print(f"[run] {done_now}/{len(todo)} | kokku {len(successes)}/{total} | "
                              f"err {err_now} | est ${est_usd():.2f} | "
                              f"ETA {(len(todo) - done_now) / max(done_now / el, 1e-6) / 60:.1f} min",
                              flush=True)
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
    print(f"[run] lõpp: kokku {len(successes)}/{total}, est kulunud ${est_usd():.2f}"
          + ("  ** KULU-PIRAV TÄIS — jätka hiljem sama käsuga **" if cap_hit else ""))
    return len(successes) == total


def collect(rows, fp) -> None:
    directory = ensure_state(rows, fp, create=False)
    successes = load_cache(directory)
    total = len(rows)
    if len(successes) != total:
        raise SystemExit(f"Valmis {len(successes)}/{total}; kõigepealt --action run.")

    sonnet = [json.loads(l) for l in SONNET_JSONL.read_text(encoding="utf-8").splitlines()]
    glm = [json.loads(l) for l in GLM_JSONL.read_text(encoding="utf-8").splitlines()]
    assert len(sonnet) == total and len(glm) == total

    out_lines = []
    verdict_by_cat = Counter()
    maj_by_cat = Counter()
    three_way = Counter()
    for i, r in enumerate(rows):
        k = custom_id(r)
        res = successes[k]
        first_cat = r["cats"].split(";")[0]
        sv, gv = sonnet[i]["verdict"], glm[i]["verdict"]
        xv = res["verdict"]
        rec = {"segment_id": r["segment_id"], "custom_id": r["custom_id"],
               "cats": r["cats"], "verdict": xv,
               "reason": res["reason"], "confidence": res["confidence"]}
        out_lines.append(json.dumps(rec, ensure_ascii=False))
        verdict_by_cat[(first_cat, xv)] += 1
        vs = [sv, gv, xv]
        maj = "justified" if vs.count("justified") >= 2 else \
              "not_justified" if vs.count("not_justified") >= 2 else "unclear"
        maj_by_cat[(first_cat, maj)] += 1
        three_way["koik_samad" if sv == gv == xv else "eriarvamus"] += 1
    VERDICTS_JSONL.write_text("\n".join(out_lines) + "\n", encoding="utf-8")

    cats = sorted({c for c, _ in verdict_by_cat})
    lines = [f"Grok 4.20nr PassA->B muudatuste hinnang (n={total})", ""]
    total_v = Counter()
    for cat in cats:
        j = verdict_by_cat.get((cat, "justified"), 0)
        nj = verdict_by_cat.get((cat, "not_justified"), 0)
        un = verdict_by_cat.get((cat, "unclear"), 0)
        tot = j + nj + un
        total_v.update({"j": j, "nj": nj, "un": un})
        mj = maj_by_cat.get((cat, "justified"), 0)
        mn = maj_by_cat.get((cat, "not_justified"), 0)
        mu = maj_by_cat.get((cat, "unclear"), 0)
        lines.append(f"{cat:20s} n={tot:4d}  grok: just {j:4d} ({j / max(1, tot):.0%})  "
                     f"not {nj:4d}  uncl {un:3d} | 3-hindaja enamus: just {mj}, not {mn}, uncl {mu}")
    tj, tnj, tun = total_v["j"], total_v["nj"], total_v["un"]
    ttot = tj + tnj + tun
    lines.append("")
    lines.append(f"{'KOKKU (grok)':20s} n={ttot:4d}  just {tj:4d} ({tj / ttot:.0%})  "
                 f"not {tnj:4d} ({tnj / ttot:.0%})  uncl {tun:3d}")
    lines.append(f"kolmest samad verdiktid: {dict(three_way)}")
    report = "\n".join(lines)
    REPORT_TXT.write_text(report + "\n", encoding="utf-8")
    print("\n" + report)
    print(f"\n[collect] -> {VERDICTS_JSONL} ja {REPORT_TXT}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--action", choices=("dry-run", "smoke", "run", "status", "collect"),
                    default="dry-run")
    ap.add_argument("--concurrency", type=int, default=8)
    ap.add_argument("--max-usd", type=float, default=8.0)
    args = ap.parse_args()
    if not 1 <= args.concurrency <= 16:
        raise SystemExit("--concurrency peab olema 1..16")
    rows = load_rows()
    fp = fingerprint(rows)
    if args.action == "dry-run":
        chars = sum(len(r["source"]) + len(r["a_rules"]) + len(r["b_rules"]) for r in rows)
        est_in = (chars + len(rows) * (len(SYSTEM_PROMPT) + 300)) / 4
        est_out = len(rows) * 150
        print(f"[dry-run] model={MODEL} prompt={PROMPT_SHA256[:12]} input={fp[:12]} read={len(rows)}")
        print(f"[dry-run] hinnang: sisend ~{est_in / 1e6:.2f}M tok, väljund ~{est_out / 1e3:.0f}k tok, "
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
        print(f"[status] cache={len(ok)}/{len(rows)} | hinnanguline kulu ${usd:.2f} "
              f"(in {tin:,}, out {tout:,})")
    elif args.action == "collect":
        collect(rows, fp)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Katkestatud; vahemälu jääb alles.", file=sys.stderr)
        raise SystemExit(130)
