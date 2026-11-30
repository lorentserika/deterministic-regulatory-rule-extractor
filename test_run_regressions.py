"""Self-tests for the regression runner's process-level result contract."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path


RUNNER = Path(__file__).with_name("run_regressions.py").resolve()


def _run_module(source: str, name: str = "probe_module"):
    with tempfile.TemporaryDirectory(prefix="regression_runner_test_") as raw:
        work = Path(raw)
        (work / f"{name}.py").write_text(source, encoding="utf-8")
        output = work / "result.json"
        result = subprocess.run(
            [sys.executable, str(RUNNER), str(output), name],
            cwd=work,
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            check=False,
        )
        report = json.loads(output.read_text(encoding="utf-8"))
        return result, report


def test_zero_system_exit_is_success():
    result, report = _run_module("def main():\n    raise SystemExit(0)\n")
    assert result.returncode == 0, result.stderr
    assert report["probe_module"]["units"]["main()"] == "PASS"


def test_nonzero_system_exit_is_failure():
    result, report = _run_module("def main():\n    raise SystemExit(3)\n")
    assert result.returncode == 1
    assert report["probe_module"]["units"]["main()"] == "SystemExit: 3"


def test_import_error_is_failure():
    result, report = _run_module("raise RuntimeError('broken import')\n")
    assert result.returncode == 1
    assert report["probe_module"]["import"].startswith("RuntimeError:")


if __name__ == "__main__":
    test_zero_system_exit_is_success()
    test_nonzero_system_exit_is_failure()
    test_import_error_is_failure()
    print("test_run_regressions: PASS")
