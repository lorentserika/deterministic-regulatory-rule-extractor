#!/usr/bin/env python3
import argparse
import datetime
import os
import subprocess
import sys
from pathlib import Path

def default_doc_id_from_input(input_path: Path) -> str:
    stem = input_path.stem
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_stem = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in stem)
    return f"{safe_stem}_{stamp}"

def run_manifest():
    ap = argparse.ArgumentParser(description="Run make_manifest.py with a convenient wrapper.")
    ap.add_argument("--input", default="fragment_text.txt", help="Input .txt file (default: big.txt)")
    ap.add_argument("--doc-id", default="", help="Document ID (default: derived from input filename + timestamp)")
    ap.add_argument("--outdir", default="out", help="Output directory (default: out)")
    ap.add_argument("--target-chars", type=int, default=12000, help="Target chars per chunk (default: 12000)")
    ap.add_argument("--overlap-segments", type=int, default=2, help="Overlap segments between chunks (default: 2)")
    ap.add_argument("--model-passA", default="gpt-5-mini", help="Model name stored in batch input (default: gpt-5-mini; v2 03.07.2026 — nano oli ülesande alla)")
    ap.add_argument("--make-manifest", default="make_manifest.py", help="Path to make_manifest.py (default: make_manifest.py)")
    ap.add_argument("--no-check", action="store_true", help="Do not raise error on non-zero return code (debug)")
    args = ap.parse_args()

    input_path = Path(args.input)
    if not input_path.exists():
        raise FileNotFoundError(f"Input file not found: {input_path.resolve()}")

    script_path = Path(args.make_manifest)
    if not script_path.exists():
        raise FileNotFoundError(f"make_manifest.py not found: {script_path.resolve()}")

    doc_id = args.doc_id.strip() or default_doc_id_from_input(input_path)
    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)

    cmd = [
        sys.executable,
        str(script_path),
        "--input", str(input_path),
        "--doc-id", doc_id,
        "--outdir", str(outdir),
        "--target-chars", str(args.target_chars),
        "--overlap-segments", str(args.overlap_segments),
        "--model-passA", str(args.model_passA),
    ]

    print("=== run_manifest.py ===")
    print("CMD:", " ".join(cmd))
    print("DOC_ID:", doc_id)
    print("OUTDIR:", outdir.resolve())

    p = subprocess.run(cmd, capture_output=True, text=True)

    print("RETURN CODE:", p.returncode)
    if p.stdout:
        print("\n===== STDOUT =====\n", p.stdout)
    if p.stderr:
        print("\n===== STDERR =====\n", p.stderr)

    if (p.returncode != 0) and (not args.no_check):
        raise RuntimeError("make_manifest.py failed (see STDERR above).")

if __name__ == "__main__":
    run_manifest()
