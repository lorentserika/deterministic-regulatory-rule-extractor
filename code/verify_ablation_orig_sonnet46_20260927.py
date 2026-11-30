#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Mini-ablatsioon: Sonnet 4.6 hindab ALGSEID (Pass B) reegleid (402 rida).

Paarikaupa disain: sama SYSTEM_PROMPT, sama user_msg kuju, sama mudel
(claude-sonnet-4-6), temperature=0 ja max_tokens=1000 nagu tarnitud poole
hindamisel (verify_llm_cascade_with_sonnet46.py, batch msgbatch_01Kgq...).
Ainus vahe: judged_text asemel hinnatakse rule_original'i; SOURCE on
source_asjudged (sama tekst, mille pealt fixed-versiooni hinnati, trunc-read
samal kujul kärbituna — lisamärkusi EI lisata).

Non-blocking batch-t00voog nagu algkaudis:

    python verify_ablation_orig_sonnet46_20260927.py --action dry-run
    python verify_ablation_orig_sonnet46_20260927.py --action submit
    python verify_ablation_orig_sonnet46_20260927.py --action status
    python verify_ablation_orig_sonnet46_20260927.py --action collect
    python verify_ablation_orig_sonnet46_20260927.py --action run   # submit+poll+collect

ANTHROPIC_API_KEY peab olema keskkonnas. Valjund:
out_verify/ablation_328_20260926/sonnet_orig.jsonl
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

import anthropic

from verify_llm_cascade_with_grok420nr import SYSTEM_PROMPT, user_msg
from verify_llm_cascade_with_sonnet46 import parse_audit_reply

MODEL = "claude-sonnet-4-6"
ABL_DIR = Path("out_verify/ablation_328_20260926")
INPUT_JSONL = ABL_DIR / "ablation_input.jsonl"
OUTPUT_JSONL = ABL_DIR / "sonnet_orig.jsonl"
EXPECTED_TOTAL = 402
PROMPT_HASH = hashlib.sha256(SYSTEM_PROMPT.encode("utf-8")).hexdigest()

sys.stdout.reconfigure(encoding="utf-8")


def custom_id(rule_id: str) -> str:
    return "S46ABL_" + rule_id.replace(":", "_")


def load_rows() -> list[dict]:
    rows = [json.loads(line) for line in
            INPUT_JSONL.read_text(encoding="utf-8").splitlines() if line.strip()]
    if len(rows) != EXPECTED_TOTAL:
        raise SystemExit(f"Ootasin {EXPECTED_TOTAL} rida, sain {len(rows)}: {INPUT_JSONL}")
    ids = [r["rule_id"] for r in rows]
    if len(set(ids)) != len(ids):
        raise SystemExit("ablation_input.jsonl sisaldab korduvaid rule_id vaartuseid.")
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
    return ABL_DIR / f"sonnet46_ablation_orig_batch_{PROMPT_HASH[:8]}_{fp[:8]}"


def ensure_state(rows: list[dict], fp: str, create: bool) -> Path:
    directory = state_dir(fp)
    state_file = directory / "state.json"
    expected = {
        "model": MODEL,
        "prompt_sha256": PROMPT_HASH,
        "input_sha256": fp,
        "rows": len(rows),
        "side": "orig (Pass B rule_original, source_asjudged)",
    }
    if state_file.exists():
        existing = json.loads(state_file.read_text(encoding="utf-8"))
        if existing != expected:
            raise SystemExit(f"State fingerprint mismatch in {state_file}; keeldun jooksude segamisest.")
    elif create:
        directory.mkdir(parents=True, exist_ok=True)
        state_file.write_text(json.dumps(expected, ensure_ascii=False, indent=2), encoding="utf-8")
    return directory


def build_requests(rows: list[dict]) -> list[dict]:
    return [
        {
            "custom_id": custom_id(str(r["rule_id"])),
            "params": {
                "model": MODEL,
                "max_tokens": 1000,
                "temperature": 0,
                "system": SYSTEM_PROMPT,
                "messages": [
                    {"role": "user",
                     "content": user_msg(str(r["source_asjudged"]), str(r["rule_original"]))}
                ],
            },
        }
        for r in rows
    ]


def get_client() -> anthropic.Anthropic:
    try:
        return anthropic.Anthropic()
    except Exception as exc:
        raise SystemExit(f"Anthropic kliendi loomine eba6nnestus: {exc}") from exc


def submit(rows: list[dict], fp: str) -> None:
    directory = ensure_state(rows, fp, create=True)
    batch_id_file = directory / "batch_id.txt"
    if batch_id_file.exists():
        print(f"[abl-sonnet] Batch juba olemas: {batch_id_file.read_text(encoding='utf-8').strip()}")
        return
    requests = build_requests(rows)
    if len(requests) != EXPECTED_TOTAL:
        raise SystemExit(f"Keeldun esitamast: {len(requests)} p2ringut (ootasin {EXPECTED_TOTAL}).")
    batch = get_client().messages.batches.create(requests=requests)
    batch_id_file.write_text(batch.id, encoding="utf-8")
    print(f"[abl-sonnet] Esitatud {batch.id}, {len(requests)} p2ringut. State: {directory}")


def retrieve(rows: list[dict], fp: str):
    directory = ensure_state(rows, fp, create=False)
    batch_id_file = directory / "batch_id.txt"
    if not batch_id_file.exists():
        raise SystemExit("Batchi pole esitatud (batch_id.txt puudub).")
    batch_id = batch_id_file.read_text(encoding="utf-8").strip()
    client = get_client()
    return directory, client, client.messages.batches.retrieve(batch_id)


def print_status(batch) -> None:
    c = batch.request_counts
    print(f"[abl-sonnet] batch={batch.id} status={batch.processing_status} "
          f"processing={c.processing} succeeded={c.succeeded} errored={c.errored} "
          f"expired={c.expired} canceled={c.canceled}")


def normalize(result: dict) -> dict:
    """Sama verdikti-normaliseerimine nagu fixed-poolel (sonnet46 collect)."""
    structure_ok = bool(result.get("structure_ok"))
    semantic_ok = bool(result.get("semantic_ok"))
    computed = "ok" if structure_ok and semantic_ok else "not_ok"
    declared = str(result.get("verdict", "")).strip().lower()
    verdict = declared if declared in {"ok", "not_ok"} else computed
    if verdict == "ok" and computed == "not_ok":
        verdict = "not_ok"
    return {
        "verdict": verdict,
        "structure_ok": structure_ok,
        "semantic_ok": semantic_ok,
        "issues": [str(i) for i in (result.get("issues") or [])],
        "reason": str(result.get("reason", "")),
        "confidence": str(result.get("confidence", "")),
    }


def collect(rows: list[dict], fp: str) -> None:
    directory, client, batch = retrieve(rows, fp)
    print_status(batch)
    if batch.processing_status != "ended":
        raise SystemExit("Batch pole l6ppenud; proovi hiljem uuesti (--action status).")

    by_cid: dict[str, dict] = {}
    raw_lines = []
    for entry in client.messages.batches.results(batch.id):
        if entry.result.type == "succeeded":
            text = "".join(b.text for b in entry.result.message.content
                           if getattr(b, "type", "") == "text")
            try:
                parsed = parse_audit_reply(text)
                parsed["_parse_ok"] = True
            except Exception as exc:
                parsed = {"_parse_ok": False, "_error": f"json: {exc}", "_raw": text[:500]}
        else:
            parsed = {"_parse_ok": False, "_error": f"batch_result: {entry.result.type}"}
        by_cid[entry.custom_id] = parsed
        raw_lines.append(json.dumps({"custom_id": entry.custom_id, "result": parsed},
                                    ensure_ascii=False))
    (directory / "results_raw.jsonl").write_text("\n".join(raw_lines) + "\n", encoding="utf-8")

    if len(by_cid) != EXPECTED_TOTAL:
        raise SystemExit(f"Batch tagastas {len(by_cid)} kirjet, ootasin {EXPECTED_TOTAL}.")

    fixed_by_id = {r["rule_id"]: r for r in rows}
    out_lines = []
    n_ok = n_nok = n_err = 0
    flips = {"ok->not_ok": 0, "not_ok->ok": 0, "same": 0, "n/a": 0}
    for r in rows:
        rid = r["rule_id"]
        res = by_cid.get(custom_id(rid), {})
        if res.get("_parse_ok"):
            norm = normalize(res)
            status = "done"
            if norm["verdict"] == "ok":
                n_ok += 1
            else:
                n_nok += 1
            vf = str(fixed_by_id[rid].get("sonnet_verdict_fixed") or "").strip().lower()
            pair = f"{norm['verdict']}->{vf}" if vf in {"ok", "not_ok"} else None
            if pair == "ok->not_ok":
                flips["ok->not_ok"] += 1
            elif pair == "not_ok->ok":
                flips["not_ok->ok"] += 1
            elif pair is not None:
                flips["same"] += 1
            else:
                flips["n/a"] += 1
        else:
            norm = {"verdict": "parse_error", "structure_ok": "", "semantic_ok": "",
                    "issues": [], "reason": str(res.get("_error", "missing"))[:500],
                    "confidence": ""}
            status = "error"
            n_err += 1
            flips["n/a"] += 1
        out_lines.append(json.dumps({"rule_id": rid, "sonnet46_orig_status": status,
                                     **{f"sonnet46_orig_{k}": v for k, v in norm.items()}},
                                    ensure_ascii=False))
    OUTPUT_JSONL.write_text("\n".join(out_lines) + "\n", encoding="utf-8")

    print(f"\n[abl-sonnet] -> {OUTPUT_JSONL} ({len(out_lines)} rida)")
    print(f"[abl-sonnet] ORIG-pool: ok {n_ok}, not_ok {n_nok}, parse_error {n_err} "
          f"(not_ok {n_nok / (n_ok + n_nok):.1%} parsitutest)")
    print(f"[abl-sonnet] Paarikaupa fixed vastu: {flips}")


def dry_run(rows: list[dict], fp: str) -> None:
    requests = build_requests(rows)
    src_chars = sum(len(str(r["source_asjudged"])) for r in rows)
    rule_chars = sum(len(str(r["rule_original"])) for r in rows)
    trunc = sum(1 for r in rows if r.get("segment_truncated"))
    dup = len(requests) - len({q["custom_id"] for q in requests})
    print(f"[dry-run] model={MODEL}  prompt_sha256={PROMPT_HASH[:12]}  input_sha256={fp[:12]}")
    print(f"[dry-run] read={len(rows)}, korduvad custom_id={dup}, trunc-read={trunc}")
    print(f"[dry-run] source_m2rke={src_chars:,}, rule_m2rke={rule_chars:,}")
    print(f"[dry-run] {len(requests)} p2ringut valmis; API-d EI kutsutud")


def run(rows: list[dict], fp: str, poll_s: int = 60, max_h: float = 3.0) -> None:
    submit(rows, fp)
    deadline = time.time() + max_h * 3600
    while True:
        _, _, batch = retrieve(rows, fp)
        print_status(batch)
        if batch.processing_status == "ended":
            break
        if time.time() > deadline:
            raise SystemExit(f"Timeout {max_h} h; batch pole l6ppenud.")
        time.sleep(poll_s)
    collect(rows, fp)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--action", choices=("dry-run", "submit", "status", "collect", "run"),
                    default="dry-run")
    args = ap.parse_args()
    rows = load_rows()
    fp = fingerprint(rows)
    if args.action == "dry-run":
        dry_run(rows, fp)
    elif args.action == "submit":
        submit(rows, fp)
    elif args.action == "status":
        _, _, batch = retrieve(rows, fp)
        print_status(batch)
    elif args.action == "collect":
        collect(rows, fp)
    elif args.action == "run":
        run(rows, fp)


if __name__ == "__main__":
    main()
