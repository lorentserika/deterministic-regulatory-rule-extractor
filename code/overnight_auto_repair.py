"""Guarded overnight audit -> repair -> regression loop.

The repair model may propose a unified diff, but the runner applies it only
to ``rule_extractor.py`` and ``test_*.py``. Every attempt is backed up and a
failed test run restores the exact files that existed before that attempt.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from urllib.request import Request, urlopen
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPAIR_ENDPOINT = "https://api.x.ai/v1/responses"
REPAIR_MODEL = "grok-4.20-0309-non-reasoning"
ALLOWED_PREFIXES = ("rule_extractor.py", "test_")
REGRESSION_TESTS = [
    "test_m1_deontic_modal.py",
    "test_m2_explicit_conditionals.py",
    "test_m3_required_fix.py",
    "test_postposed_conditionals.py",
    "test_operational_signals.py",
    "test_heading_conditionals.py",
    "test_component_validation.py",
    "test_constitutive_rules.py",
    "test_local_span_precheck.py",
]


REPAIR_SYSTEM = """You are a conservative maintainer of a deterministic Python rule extractor.
Read the audit report and propose ONE small, generalisable repair. Return only
a unified git diff. The diff may touch only rule_extractor.py and test_*.py.
Do not rewrite unrelated code, do not remove existing tests, and do not change
databases or documentation. Add a regression test for the observed pattern.
If the report does not support a safe general repair, return NO_PATCH.
"""


def until_datetime(value: str) -> datetime:
    now = datetime.now()
    hour, minute = (int(x) for x in value.split(":", 1))
    end = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if end <= now:
        end += timedelta(days=1)
    return end


def run_tests() -> tuple[bool, str]:
    output = []
    for name in REGRESSION_TESTS:
        proc = subprocess.run(
            [sys.executable, name], cwd=ROOT, text=True,
            capture_output=True, timeout=240,
        )
        output.append(f"=== {name} ===\n{proc.stdout}\n{proc.stderr}")
        if proc.returncode != 0:
            return False, "\n".join(output)
    return True, "\n".join(output)


def patch_paths(patch: str) -> list[str]:
    return re.findall(r"^\+\+\+ b/(.+)$", patch, flags=re.MULTILINE)


def is_allowed_patch(patch: str) -> bool:
    old_paths = re.findall(r"^--- a/(.+)$", patch, flags=re.MULTILINE)
    paths = patch_paths(patch)
    if not paths or old_paths != paths:
        return False
    # A repair may not silently invent a test module or target a stale file.
    # New regression tests must be added to an existing test module selected
    # from the project's known regression suite.
    if any(not (ROOT / path).is_file() for path in paths):
        return False
    if not re.search(r"^@@ -\d+(?:,\d+)? \+\d+(?:,\d+)? @@", patch,
                    flags=re.MULTILINE):
        return False
    return all(
        path == "rule_extractor.py"
        or (path.startswith("test_") and path.endswith(".py"))
        for path in paths
    )


def request_patch(report: str, history: list[dict]) -> str:
    api_key = (os.environ.get("XAI_API_KEY")
               or os.environ.get("GROK_API_KEY")
               or os.environ.get("GROK API KEY"))
    if not api_key:
        raise RuntimeError("XAI_API_KEY, GROK_API_KEY või GROK API KEY puudub")
    prompt = (
        "AUDIT REPORT:\n<<<\n" + report[:24000] + "\n>>>\n\n"
        "CURRENT REPOSITORY CONSTRAINTS:\n"
        "The patch must apply to the current checkout, not an earlier version. "
        "Only existing rule_extractor.py and existing test_*.py files may be touched. "
        "If exact current context is unavailable, return NO_PATCH.\n\n"
        "PREVIOUS ATTEMPTS:\n<<<\n" + json.dumps(history[-5:], ensure_ascii=False)
        + "\n>>>\n\nReturn one minimal unified diff or NO_PATCH."
    )
    response = None
    last_error = None
    for delay in (30, 60, 120, 240, 300):
        try:
            payload = json.dumps({
                "model": REPAIR_MODEL,
                "input": [
                    {"role": "system", "content": REPAIR_SYSTEM},
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0,
                "max_output_tokens": 3000,
            }).encode("utf-8")
            request = Request(
                REPAIR_ENDPOINT, data=payload,
                headers={"Content-Type": "application/json",
                         "Authorization": f"Bearer {api_key}"},
                method="POST",
            )
            with urlopen(request, timeout=180) as response:
                body = json.loads(response.read().decode("utf-8"))
            chunks = []
            for item in body.get("output") or []:
                for content in item.get("content") or []:
                    if isinstance(content.get("text"), str):
                        chunks.append(content["text"])
            response_text = body.get("output_text") or "\n".join(chunks)
            break
        except Exception as exc:
            last_error = exc
            if "429" not in str(exc) and "rate" not in str(exc).lower():
                raise
            print(f"[overnight] repair API rate-limited; waiting {delay}s", flush=True)
            time.sleep(delay)
    if response is None:
        raise RuntimeError(f"repair API retries exhausted: {last_error}")
    text = response_text or ""
    if "NO_PATCH" in text.upper():
        return ""
    fenced = re.search(r"```(?:diff|patch)?\s*(.*?)```", text,
                       flags=re.DOTALL | re.IGNORECASE)
    return (fenced.group(1) if fenced else text).strip()


def apply_guarded_patch(patch: str, backup_dir: Path) -> tuple[bool, str]:
    if not is_allowed_patch(patch):
        return False, "Patch touches a disallowed path or has no file paths."
    paths = patch_paths(patch)
    backup_dir.mkdir(parents=True, exist_ok=True)
    existed = {}
    for relative in paths:
        target = ROOT / relative
        existed[relative] = target.exists()
        if target.exists():
            shutil.copy2(target, backup_dir / relative)
    (backup_dir / "existed.json").write_text(
        json.dumps(existed, indent=2), encoding="utf-8"
    )
    patch_file = backup_dir / "proposal.patch"
    patch_file.write_text(patch, encoding="utf-8")
    checked = subprocess.run(
        ["git", "apply", "--check", "--whitespace=nowarn", str(patch_file)],
        cwd=ROOT, text=True, capture_output=True,
    )
    if checked.returncode != 0:
        return False, "git apply --check failed:\n" + checked.stderr
    applied = subprocess.run(
        ["git", "apply", "--whitespace=nowarn", str(patch_file)],
        cwd=ROOT, text=True, capture_output=True,
    )
    if applied.returncode != 0:
        return False, "git apply failed:\n" + applied.stderr
    return True, "Applied paths: " + ", ".join(paths)


def restore_patch(backup_dir: Path) -> None:
    existed = json.loads((backup_dir / "existed.json").read_text(encoding="utf-8"))
    for source in backup_dir.rglob("*.py"):
        relative = source.relative_to(backup_dir)
        shutil.copy2(source, ROOT / relative)
    for relative, was_present in existed.items():
        if not was_present:
            target = ROOT / relative
            if target.exists():
                target.unlink()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--start-round", type=int, required=True)
    parser.add_argument("--until", default="10:00")
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--max-rounds", type=int, default=20)
    args = parser.parse_args()
    end = until_datetime(args.until)
    history = []
    history_path = ROOT / "out_verify" / "overnight_auto_repair_history.json"
    if history_path.exists():
        history = json.loads(history_path.read_text(encoding="utf-8"))

    for offset in range(args.max_rounds):
        if datetime.now() >= end:
            print("[overnight] end time reached")
            break
        round_no = args.start_round + offset
        seed = 20260826 + round_no
        print(f"[overnight] starting round {round_no}, until {end.isoformat()}", flush=True)
        audit = subprocess.run(
            [sys.executable, "recursive_method_audit.py", "--round", str(round_no),
             "--fraction", "0.1", "--seed", str(seed),
             "--concurrency", str(args.concurrency), "--verifier", "xai", "--run"],
            cwd=ROOT, text=True,
        )
        round_dir = ROOT / "out_verify" / "recursive_audit" / f"round_{round_no:02d}"
        report_path = round_dir / "repair_report.md"
        if audit.returncode not in (0, 1) or not report_path.exists():
            print("[overnight] audit failed; continuing with next round", flush=True)
            continue
        report = report_path.read_text(encoding="utf-8")
        if "**Repairs are needed.**" not in report:
            print("[overnight] no repairs requested", flush=True)
            break
        try:
            patch = request_patch(report, history)
        except Exception as exc:
            print(f"[overnight] repair request failed: {exc}", flush=True)
            history.append({"round": round_no, "status": "repair_request_failed",
                            "message": str(exc)[:500]})
            history_path.parent.mkdir(parents=True, exist_ok=True)
            history_path.write_text(json.dumps(history, indent=2), encoding="utf-8")
            continue
        proposal_path = round_dir / "repair_proposal.patch"
        proposal_path.write_text(patch or "NO_PATCH", encoding="utf-8")
        if not patch:
            history.append({"round": round_no, "status": "no_patch"})
            history_path.parent.mkdir(parents=True, exist_ok=True)
            history_path.write_text(json.dumps(history, indent=2), encoding="utf-8")
            continue
        backup_dir = round_dir / "repair_backup"
        applied, message = apply_guarded_patch(patch, backup_dir)
        result = {"round": round_no, "status": "applied" if applied else "rejected",
                  "message": message}
        if applied:
            passed, test_output = run_tests()
            (round_dir / "regression_tests.log").write_text(test_output, encoding="utf-8")
            if not passed:
                restore_patch(backup_dir)
                result["status"] = "rolled_back_test_failure"
                print("[overnight] tests failed; patch restored", flush=True)
            else:
                print("[overnight] patch accepted; continuing", flush=True)
        history.append(result)
        history_path.parent.mkdir(parents=True, exist_ok=True)
        history_path.write_text(json.dumps(history, indent=2), encoding="utf-8")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
