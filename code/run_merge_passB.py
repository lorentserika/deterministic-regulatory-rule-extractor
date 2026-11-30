import subprocess
import sys
from pathlib import Path

def run_merge_passB_outputs():
    script_path = Path("merge_passB_outputs.py")
    passB_output = Path("out/passB_output.jsonl")
    out_table = Path("out/master_rules_table.md")
    print(f"output {out_table}")

    cmd = [
        sys.executable,                 # kasutab sama Python interpreeterit
        str(script_path),
        "--passB-output", str(passB_output),
        "--out-table", str(out_table),
        "--doc-id", "DOC2026_01"
    ]

    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        check=True
    )

    # Logimine (valikuline)
    if result.stdout:
        print("STDOUT:\n", result.stdout)
    if result.stderr:
        print("STDERR:\n", result.stderr)

