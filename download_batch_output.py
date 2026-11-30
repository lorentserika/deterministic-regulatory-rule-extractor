#!/usr/bin/env python3
"""
download_batch_output.py  (FULL / ROBUST)

Downloads OpenAI Batch outputs reliably:
- Polls until the batch reaches a terminal state (completed / expired / failed / cancelled)
- Supports partial results (expired batches can still have output_file_id)
- Downloads BOTH output_file_id and error_file_id when present
- Saves/loads a state file so you can resume after timeouts or crashes
- Uses short HTTP timeouts per request (no "hang forever" single request)

Usage examples:

1) Poll + download output + error (recommended):
   python download_batch_output.py --batch-id <BATCH_ID> --out out/passA_output.jsonl --error-out out/passA_error.jsonl

2) Read batch id from a file (first line is batch id):
   python download_batch_output.py --batch-id-file out/passA_batch_id.txt --out out/passA_output.jsonl --error-out out/passA_error.jsonl

3) If you only want to check status (no download):
   python download_batch_output.py --batch-id <BATCH_ID> --status-only

Environment:
  OPENAI_API_KEY must be set (or pass --api-key directly).

Notes:
- Terminal statuses:
  * completed: output_file_id usually present
  * expired: may still have output_file_id (partial results) + error_file_id
  * failed/cancelled: likely only error_file_id
"""

import argparse
import json
import os
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import requests


DEFAULT_BASE_URL = "https://api.openai.com/v1"


# -----------------------------
# Helpers
# -----------------------------
def now_iso() -> str:
    import datetime
    return datetime.datetime.utcnow().isoformat(timespec="seconds") + "Z"


def safe_mkdir(p: Path) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)


def read_text_first_line(path: Path) -> str:
    txt = path.read_text(encoding="utf-8").strip()
    if not txt:
        raise ValueError(f"Empty file: {path}")
    return txt.splitlines()[0].strip()


def load_state(state_path: Path) -> Dict[str, Any]:
    if not state_path.exists():
        return {}
    try:
        return json.loads(state_path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_state(state_path: Path, state: Dict[str, Any]) -> None:
    safe_mkdir(state_path)
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def request_json(
    method: str,
    url: str,
    headers: Dict[str, str],
    timeout_s: float,
    max_retries: int = 6,
    backoff_s: float = 2.0,
) -> Dict[str, Any]:
    """
    Robust JSON request with exponential backoff on 429/5xx/network.
    """
    last_err = None
    for attempt in range(1, max_retries + 1):
        try:
            r = requests.request(method, url, headers=headers, timeout=timeout_s)
            if r.status_code in (429, 500, 502, 503, 504):
                last_err = RuntimeError(f"HTTP {r.status_code}: {r.text[:500]}")
                sleep_s = backoff_s * (2 ** (attempt - 1))
                time.sleep(min(sleep_s, 60))
                continue
            r.raise_for_status()
            return r.json()
        except Exception as e:
            last_err = e
            sleep_s = backoff_s * (2 ** (attempt - 1))
            time.sleep(min(sleep_s, 60))
    raise RuntimeError(f"Request failed after {max_retries} retries: {last_err}")


def request_text(
    method: str,
    url: str,
    headers: Dict[str, str],
    timeout_s: float,
    max_retries: int = 6,
    backoff_s: float = 2.0,
) -> str:
    """
    Robust text request with exponential backoff on 429/5xx/network.
    """
    last_err = None
    for attempt in range(1, max_retries + 1):
        try:
            r = requests.request(method, url, headers=headers, timeout=timeout_s)
            if r.status_code in (429, 500, 502, 503, 504):
                last_err = RuntimeError(f"HTTP {r.status_code}: {r.text[:500]}")
                sleep_s = backoff_s * (2 ** (attempt - 1))
                time.sleep(min(sleep_s, 60))
                continue
            r.raise_for_status()
            return r.text
        except Exception as e:
            last_err = e
            sleep_s = backoff_s * (2 ** (attempt - 1))
            time.sleep(min(sleep_s, 60))
    raise RuntimeError(f"Request failed after {max_retries} retries: {last_err}")


def get_batch(base_url: str, batch_id: str, headers: Dict[str, str], timeout_s: float) -> Dict[str, Any]:
    return request_json("GET", f"{base_url}/batches/{batch_id}", headers, timeout_s=timeout_s)


def download_file_content(base_url: str, file_id: str, headers: Dict[str, str], timeout_s: float) -> str:
    return request_text("GET", f"{base_url}/files/{file_id}/content", headers, timeout_s=timeout_s)


def summarize_batch(batch: Dict[str, Any]) -> str:
    status = batch.get("status")
    created_at = batch.get("created_at")
    completed_at = batch.get("completed_at")
    output_file_id = batch.get("output_file_id")
    error_file_id = batch.get("error_file_id")
    req_counts = batch.get("request_counts", {})
    return (
        f"status={status} created_at={created_at} completed_at={completed_at} "
        f"output_file_id={output_file_id} error_file_id={error_file_id} "
        f"request_counts={req_counts}"
    )


def is_terminal(status: str) -> bool:
    return status in ("completed", "expired", "failed", "cancelled")


# -----------------------------
# Main
# -----------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch-id", default="", help="Batch ID (e.g., batch_...)")
    ap.add_argument("--batch-id-file", default="", help="File containing batch id (first line)")
    ap.add_argument("--out", default="out/batch_output.jsonl", help="Where to save output_file content (jsonl)")
    ap.add_argument("--error-out", default="out/batch_error.jsonl", help="Where to save error_file content (jsonl)")
    ap.add_argument("--state-file", default="out/batch_download_state.json", help="State file for resume")
    ap.add_argument("--base-url", default=DEFAULT_BASE_URL, help="OpenAI base URL (default: https://api.openai.com/v1)")
    ap.add_argument("--api-key", default="", help="API key (if empty, uses env OPENAI_API_KEY)")
    ap.add_argument("--api-key-env", default="OPENAI_API_KEY", help="Env var name for API key (default: OPENAI_API_KEY)")

    ap.add_argument("--poll-seconds", type=int, default=30, help="Polling interval seconds (default: 30)")
    ap.add_argument("--max-wait-seconds", type=int, default=0,
                    help="Stop polling after N seconds (0 = no limit).")
    ap.add_argument("--http-timeout", type=float, default=20.0, help="Per-request HTTP timeout seconds (default: 20)")
    ap.add_argument("--status-only", action="store_true", help="Only print status once, do not poll or download.")
    ap.add_argument("--no-download", action="store_true", help="Poll to terminal but do not download files.")

    ap.add_argument("--expect-output-text", action="store_true",
                    help="Warn if downloaded output doesn't contain 'output_text' (do not fail).")
    ap.add_argument("--allow-expired", action="store_true",
                    help="Treat expired as acceptable and download partial outputs (recommended).")

    args = ap.parse_args()

    # Resolve API key
    key = args.api_key.strip() or os.getenv(args.api_key_env, "").strip()
    if not key:
        raise RuntimeError(
            f"No API key found. Set {args.api_key_env} environment variable or pass --api-key."
        )

    headers = {"Authorization": f"Bearer {key}"}

    # Resolve batch_id (CLI > file > state)
    state_path = Path(args.state_file)
    state = load_state(state_path)

    batch_id = args.batch_id.strip()
    if not batch_id and args.batch_id_file:
        batch_id = read_text_first_line(Path(args.batch_id_file))
    if not batch_id and state.get("batch_id"):
        batch_id = str(state["batch_id"]).strip()

    if not batch_id:
        raise RuntimeError("No batch id. Provide --batch-id or --batch-id-file (or have it in state-file).")

    out_path = Path(args.out)
    err_path = Path(args.error_out)
    safe_mkdir(out_path)
    safe_mkdir(err_path)

    print("=== download_batch_output.py (FULL) ===")
    print("TIME:", now_iso())
    print("BATCH_ID:", batch_id)
    print("BASE_URL:", args.base_url)
    print("OUT:", out_path.resolve())
    print("ERROR_OUT:", err_path.resolve())
    print("STATE_FILE:", state_path.resolve())

    # One-shot status mode
    if args.status_only:
        batch = get_batch(args.base_url, batch_id, headers, timeout_s=args.http_timeout)
        print("[status-only]", summarize_batch(batch))
        return

    # Polling loop
    start = time.time()
    last_status = None

    # Keep output/error ids across polls and persist for resume
    output_file_id = state.get("output_file_id")
    error_file_id = state.get("error_file_id")

    while True:
        batch = get_batch(args.base_url, batch_id, headers, timeout_s=args.http_timeout)
        status = batch.get("status", "")
        output_file_id = batch.get("output_file_id") or output_file_id
        error_file_id = batch.get("error_file_id") or error_file_id

        if status != last_status:
            print("[batch]", summarize_batch(batch))
            last_status = status

        # Persist state so restart continues
        state_update = {
            "batch_id": batch_id,
            "last_status": status,
            "output_file_id": output_file_id,
            "error_file_id": error_file_id,
            "last_checked_utc": now_iso(),
            "request_counts": batch.get("request_counts", {}),
        }
        save_state(state_path, state_update)

        if is_terminal(status):
            break

        if args.max_wait_seconds and (time.time() - start) > args.max_wait_seconds:
            raise TimeoutError(
                f"Timed out polling after {args.max_wait_seconds}s. "
                f"Batch still status={status}. You can rerun later; state saved to {state_path}."
            )

        time.sleep(max(5, args.poll_seconds))

    # Terminal state reached
    status = last_status or batch.get("status", "")

    if status == "expired" and not args.allow_expired:
        raise RuntimeError(
            "Batch ended as expired. Re-run with --allow-expired to download partial outputs "
            "(often output_file_id still exists)."
        )

    if args.no_download:
        print("[done] Terminal status reached, downloads disabled (--no-download).")
        return

    # Download output file if present
    if output_file_id:
        print(f"[download] output_file_id={output_file_id}")
        content = download_file_content(args.base_url, output_file_id, headers, timeout_s=args.http_timeout)
        out_path.write_text(content, encoding="utf-8")
        print(f"[saved] {out_path.resolve()} ({len(content)} chars)")

        if args.expect_output_text and "output_text" not in content:
            print("[warn] 'output_text' not found in output content. "
                  "This may be okay depending on your API output shape.")
    else:
        print("[info] No output_file_id present.")

    # Download error file if present
    if error_file_id:
        print(f"[download] error_file_id={error_file_id}")
        err_content = download_file_content(args.base_url, error_file_id, headers, timeout_s=args.http_timeout)
        err_path.write_text(err_content, encoding="utf-8")
        print(f"[saved] {err_path.resolve()} ({len(err_content)} chars)")
    else:
        print("[info] No error_file_id present.")

    print("[done] Finished. Terminal status:", status)
    print("TIP: If output is partial (expired), inspect error_out for failed requests.")


if __name__ == "__main__":
    main()
