"""Freeze the current extractor implementation without modifying source data.

The repository has a deliberately dirty worktree.  A Git commit therefore
does not identify the implementation used by the current baseline.  This
script copies the relevant source and test files and records SHA-256 hashes,
Git metadata, package versions, and the working-tree diff in a versioned
analysis directory.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


CORE_FILES = (
    "rule_extractor.py",
    "structured_semantics.py",
    "deterministic_rule_risk.py",
    "normative_clause_analysis.py",
    "norm_bearer_semantics.py",
    "wordnet_action_semantics.py",
    "deontic_crosschecks.py",
    "exception_priority.py",
    "deontic_lexicon.py",
    "stanza_clauses.py",
    "run_extractor_chunked.py",
    "run_regressions.py",
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args], text=True, encoding="utf-8", errors="replace",
        capture_output=True, check=False,
    )


def _package_versions() -> dict[str, str | None]:
    versions: dict[str, str | None] = {}
    for name in (
        "pandas", "openpyxl", "spacy", "stanza", "nltk",
        "en_core_web_trf", "en_core_web_sm",
    ):
        try:
            module = __import__(name)
            versions[name] = str(getattr(module, "__version__", "unknown"))
        except Exception as exc:  # environment evidence, not a hard dependency
            versions[name] = f"unavailable: {type(exc).__name__}"
    return versions


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()

    root = Path.cwd().resolve()
    output = args.output_dir.resolve()
    source_dir = output / "source_snapshot"
    output.mkdir(parents=True, exist_ok=True)
    source_dir.mkdir(parents=True, exist_ok=True)

    selected = {Path(name) for name in CORE_FILES}
    selected.update(path.relative_to(root) for path in root.glob("test_*.py"))
    missing = sorted(str(path) for path in selected if not (root / path).is_file())
    if missing:
        raise FileNotFoundError("Missing baseline files: " + ", ".join(missing))

    file_rows = []
    for relative in sorted(selected, key=lambda item: item.as_posix().casefold()):
        source = root / relative
        target = source_dir / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        file_rows.append({
            "path": relative.as_posix(),
            "bytes": source.stat().st_size,
            "sha256": _sha256(source),
        })

    head = _git("rev-parse", "HEAD")
    branch = _git("branch", "--show-current")
    status = _git("status", "--porcelain=v1", "--untracked-files=all")
    diff = _git("diff", "--binary", "--", *[row["path"] for row in file_rows])
    cached_diff = _git(
        "diff", "--cached", "--binary", "--", *[row["path"] for row in file_rows]
    )
    (output / "git_status.txt").write_text(status.stdout, encoding="utf-8")
    (output / "working_tree.patch").write_text(diff.stdout, encoding="utf-8")
    (output / "index.patch").write_text(cached_diff.stdout, encoding="utf-8")

    manifest = {
        "schema_version": 1,
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "purpose": "pre-implementation extractor baseline",
        "workspace": str(root),
        "git_head": head.stdout.strip() if head.returncode == 0 else None,
        "git_branch": branch.stdout.strip() if branch.returncode == 0 else None,
        "git_status_sha256": _sha256(output / "git_status.txt"),
        "working_tree_patch_sha256": _sha256(output / "working_tree.patch"),
        "index_patch_sha256": _sha256(output / "index.patch"),
        "python": sys.version,
        "platform": platform.platform(),
        "packages": _package_versions(),
        "files": file_rows,
    }
    manifest_path = output / "source_manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        f"frozen_files={len(file_rows)} output={output} "
        f"manifest_sha256={_sha256(manifest_path)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
