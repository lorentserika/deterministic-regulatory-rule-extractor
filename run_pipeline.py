#!/usr/bin/env python3
import os
import sys
import time
import json
import requests
import subprocess
from pathlib import Path
from datetime import datetime
from typing import Dict, Any, List

# =========================
# CONFIG
# =========================
OPENAI_BASE = "https://api.openai.com/v1"
HTTP_TIMEOUT_SEC = 60
POLL_SEC = 30
MAX_WAIT_MIN = 360   # 6h
MAX_ACTIVE_BATCHES = 0

PASSA_MAX_LINES = 50
PASSB_MAX_LINES = 50

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
DEBUG = OUT / "debug"
OUT.mkdir(exist_ok=True)
DEBUG.mkdir(exist_ok=True)

PY = sys.executable

# =========================
# AUTH
# =========================
def headers():
    key = os.getenv("OPENAI_API_KEY")
    if not key:
        raise RuntimeError("OPENAI_API_KEY is not set")
    return {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }

def request_json(method, url, hdrs=None, json_body=None):
    r = requests.request(
        method,
        url,
        headers=hdrs,
        json=json_body,
        timeout=HTTP_TIMEOUT_SEC,
    )
    r.raise_for_status()
    return r.json()

# =========================
# QUEUE CONTROL
# =========================
ACTIVE_STATUSES = {"validating", "in_progress", "finalizing"}

def count_active_batches() -> int:
    info = request_json("GET", f"{OPENAI_BASE}/batches?limit=100", hdrs=headers())
    return sum(1 for b in info.get("data", []) if b.get("status") in ACTIVE_STATUSES)

def wait_for_capacity():
    while True:
        active = count_active_batches()
        if active <= MAX_ACTIVE_BATCHES:
            return
        print(f"[queue] active={active}, waiting {POLL_SEC}s")
        time.sleep(POLL_SEC)

# =========================
# FILE HELPERS
# =========================
def split_jsonl(src: Path, out_dir: Path, prefix: str, max_lines: int) -> List[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    parts = []
    buf = []
    idx = 1

    with src.open("r", encoding="utf-8") as f:
        for line in f:
            buf.append(line)
            if len(buf) >= max_lines:
                p = out_dir / f"{prefix}_part{idx:03d}.jsonl"
                p.write_text("".join(buf), encoding="utf-8")
                parts.append(p)
                buf = []
                idx += 1

    if buf:
        p = out_dir / f"{prefix}_part{idx:03d}.jsonl"
        p.write_text("".join(buf), encoding="utf-8")
        parts.append(p)

    return parts

# =========================
# OPENAI FILE + BATCH
# =========================
def upload_file(path: Path) -> str:
    print("Uploading:", path.name)
    with open(path, "rb") as f:
        r = requests.post(
            f"{OPENAI_BASE}/files",
            headers={"Authorization": headers()["Authorization"]},
            files={"file": f},
            data={"purpose": "batch"},
            timeout=HTTP_TIMEOUT_SEC,
        )
    r.raise_for_status()
    return r.json()["id"]

def run_batch(file_id: str) -> Dict[str, Any]:
    wait_for_capacity()

    r = requests.post(
        f"{OPENAI_BASE}/batches",
        headers=headers(),
        json={
            "input_file_id": file_id,
            "endpoint": "/v1/responses",
            "completion_window": "24h",
        },
        timeout=HTTP_TIMEOUT_SEC,
    )
    if not r.ok:
        # 400 põhjus (nt enqueued token limit) muidu kaob — prindi keha enne raise'i
        print(f"[batch] CREATE FAILED {r.status_code}: {r.text[:2000]}")
    r.raise_for_status()
    batch = r.json()
    batch_id = batch["id"]
    print("Batch submitted:", batch_id)

    deadline = time.time() + MAX_WAIT_MIN * 60
    last = None

    while True:
        info = request_json("GET", f"{OPENAI_BASE}/batches/{batch_id}", hdrs=headers())
        status = info.get("status")
        if status != last:
            print("Batch status:", status)
            last = status

        if status == "completed":
            return info

        if status in {"failed", "expired", "cancelled"}:
            dbg = DEBUG / f"batch_{batch_id}.json"
            dbg.write_text(json.dumps(info, indent=2), encoding="utf-8")
            raise RuntimeError(f"Batch failed ({status}). See {dbg}")

        if time.time() > deadline:
            raise TimeoutError("Batch timeout")

        time.sleep(POLL_SEC)

def download_output(file_id: str, out_path: Path):
    r = requests.get(
        f"{OPENAI_BASE}/files/{file_id}/content",
        headers=headers(),
        timeout=HTTP_TIMEOUT_SEC,
    )
    r.raise_for_status()
    out_path.write_text(r.text, encoding="utf-8")

def count_completed_parts(done_path: Path, tmp_path: Path, max_lines: int) -> int:
    """
    Mitu PassB osa on valmis. Esmane allikas: markerifail (üks osa-index rea
    kohta, kirjutatakse iga osa järel). Varuvariant vanade jooksude jaoks:
    tmpB.jsonl ridade arv / osa suurus, alla ümardatud — pigem teha üks osa
    topelt kui jätta vahele. (NB: varasem versioon luges IGA väljundrida
    omaette osaks ja jättis jätkamisel kõik osad vahele.)
    """
    if done_path.exists():
        with done_path.open("r", encoding="utf-8") as f:
            done = {int(x) for x in f.read().split() if x.strip().isdigit()}
        n = 0
        while (n + 1) in done:   # osad tehakse järjekorras — loe eesliidet
            n += 1
        return n
    if not tmp_path.exists():
        return 0
    with tmp_path.open("r", encoding="utf-8") as f:
        lines = sum(1 for _ in f if _.strip())
    return lines // max_lines

# =========================
# PIPELINE
# =========================
def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--doc-id", required=True)
    args = ap.parse_args()

    passA_output = OUT / "passA_output.jsonl"

    # ---------- PASS A ----------
    if not passA_output.exists():
        subprocess.run(
            [
                PY, "run_manifest.py",
                "--input", args.input,
                "--doc-id", args.doc_id,
                "--outdir", str(OUT),
            ],
            check=True,
        )

        batchA = OUT / "batch_input_passA.jsonl"
        parts = split_jsonl(batchA, OUT / "passA_parts", "passA", PASSA_MAX_LINES)
        passA_output.write_text("", encoding="utf-8")

        for p in parts:
            fid = upload_file(p)
            info = run_batch(fid)
            tmp = OUT / "tmpA.jsonl"
            download_output(info["output_file_id"], tmp)
            passA_output.write_text(
                passA_output.read_text(encoding="utf-8") + tmp.read_text(encoding="utf-8"),
                encoding="utf-8",
            )
    else:
        print("[skip] passA_output.jsonl exists")

    # ---------- PASS B ----------
    batchB = OUT / "batch_input_passB.jsonl"
    if not batchB.exists():
        subprocess.run(
            [
                PY, "make_passB_batch_input.py",
                "--passA-output", str(passA_output),
                "--out", str(batchB),
                "--doc-id", args.doc_id,
            ],
            check=True,
        )

    partsB = split_jsonl(batchB, OUT / "passB_parts", "passB", PASSB_MAX_LINES)

    passB_output = OUT / "passB_output.jsonl"
    tmpB = OUT / "tmpB.jsonl"

    # Ensure files exist
    if not passB_output.exists():
        passB_output.write_text("", encoding="utf-8")

    partsB_done = OUT / "passB_parts_done.txt"
    completed = count_completed_parts(partsB_done, tmpB, PASSB_MAX_LINES)
    total = len(partsB)

    print(f"[passB] completed parts: {completed} / {total}")

    for idx, p in enumerate(partsB, start=1):
        if idx <= completed:
            print(f"[passB] skip part {idx:03d} (already done)")
            continue

        print(f"[passB] processing part {idx:03d} / {total}")

        fid = upload_file(p)
        info = run_batch(fid)

        # download single part output
        tmp_part = OUT / "tmpB_part.jsonl"
        download_output(info["output_file_id"], tmp_part)

        # append to tmpB.jsonl (progress log)
        with tmpB.open("a", encoding="utf-8") as f:
            f.write(tmp_part.read_text(encoding="utf-8"))

        # append to final passB_output
        with passB_output.open("a", encoding="utf-8") as f:
            f.write(tmp_part.read_text(encoding="utf-8"))

        # märgi osa tehtuks (jätkamise markerifail)
        with partsB_done.open("a", encoding="utf-8") as f:
            f.write(f"{idx}\n")

    subprocess.run(
        [
            PY, "merge_passB_outputs.py",
            "--passA-output", str(passA_output),
            "--passB-output", str(passB_output),
            "--out-csv", str(OUT / "master_rules_table.csv"),
            "--out-md", str(OUT / "master_rules_table.md"),
            "--out-xlsx", str(OUT / "master_rules_table_clean.xlsx"),
            # v2 (1a): reegli-tasemel pikk tabel + deterministlik lõigu-join
            "--segments", str(OUT / "segments.jsonl"),
            "--out-rules-xlsx", str(OUT / "master_rules_long.xlsx"),
        ],
        check=True,
    )

    print("\nPIPELINE COMPLETE")  # NB: emoji kukub cp1252 konsoolil UnicodeEncodeError'iga

if __name__ == "__main__":
    main()
