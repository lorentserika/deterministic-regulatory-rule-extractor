import subprocess
import sys
from pathlib import Path

def run_make_passB_batch_input():
    root = Path(__file__).resolve().parent
    script_path = root / "make_passB_batch_input.py"
    passA_output = root / "out" / "passA_output.jsonl"
    out_file = root / "out" / "batch_input_passB.jsonl"

    cmd = [
        sys.executable,
        str(script_path),
        "--passA-output", str(passA_output),
        "--out", str(out_file),
        "--model", "gpt-5-mini",
        "--doc-id", "DOC2026_01"
    ]

    p = subprocess.run(cmd, cwd=str(root), capture_output=True, text=True)

    # ✅ prindi alati
    print("=== make_passB_batch_input.py RUN ===")
    print("CMD:", " ".join(cmd))
    print("RETURN CODE:", p.returncode)
    print("STDOUT:\n", p.stdout or "<empty>")
    print("STDERR:\n", p.stderr or "<empty>")
    print("====================================")

    if p.returncode != 0:
        raise RuntimeError("make_passB_batch_input.py failed (see STDERR above).")

#if __name__ == "__main__":
#    run_make_passB_batch_input()
