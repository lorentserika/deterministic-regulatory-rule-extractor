"""Run the deterministic extractor in resumable, memory-bounded chunks.

Each chunk is processed by a fresh Python process. The worker writes its own
JSONL, Excel, summary and SQLite files; the coordinator records completion
after all required worker outputs exist. A later invocation resumes completed
chunks and only rebuilds the final merged outputs.

Example:
    .venv\\Scripts\\python.exe -u run_extractor_chunked.py \
        --input-xlsx out_verify_v1/master_rules_table_claude_verified.xlsx \
        --output-dir out_verify/extractor_chunked_20260915 \
        --chunk-size 400
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import time

import pandas as pd


WORKER_FILES = {
    "jsonl": "deontic_rules.jsonl",
    "summary": "deontic_summary.json",
    "xlsx": "output_rules.xlsx",
    "rows": "row_comparison.xlsx",
    "sqlite": "rules.sqlite",
}
METADATA_TABLES = (
    "semantic_schema_metadata",
    "exception_priority_schema_metadata",
    "quality_risk_schema_metadata",
)
RULE_DATA_TABLES = (
    "rule_semantic_arguments",
    "rule_semantic_mentions",
    "rule_semantic_predicates",
    "rule_deontic_crosschecks",
    "rule_exceptions",
    "rule_priority_references",
    "rule_quality_risks",
    "semantic_entities",
    "rules",
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def _chunk_paths(output_dir: Path, number: int) -> dict[str, Path]:
    directory = output_dir / "chunks" / f"chunk_{number:05d}"
    return {
        "dir": directory,
        "log": directory / "worker.log",
        **{key: directory / filename for key, filename in WORKER_FILES.items()},
    }


def _table_columns(connection: sqlite3.Connection, table: str) -> set[str]:
    """Return the columns available in a chunk or aggregate table."""
    return {
        str(row[1])
        for row in connection.execute(f"PRAGMA table_info({table})")
    }


def _worker_complete(paths: dict[str, Path]) -> bool:
    # A chunk with no extracted rules legitimately has no output_rules.xlsx.
    required = all(paths[key].exists() for key in ("jsonl", "summary", "rows"))
    has_rules = paths["jsonl"].stat().st_size > 0 if paths["jsonl"].exists() else False
    return required and (has_rules == paths["sqlite"].exists())


def _combine_counts(summaries: list[dict], key: str) -> dict:
    result: dict[str, int] = {}
    for summary in summaries:
        for name, value in (summary.get(key) or {}).items():
            result[name] = result.get(name, 0) + int(value)
    return result


def _aggregate_summaries(summaries: list[dict], chunk_count: int) -> dict:
    total_rows = sum(int(item.get("total_rows", 0)) for item in summaries)
    total_rules = sum(int(item.get("total_deontic_rules", 0)) for item in summaries)
    total_llm = sum(int(item.get("total_llm_rules", 0)) for item in summaries)
    return {
        "total_rows": total_rows,
        "total_deontic_rules": total_rules,
        "total_llm_rules": total_llm,
        "deontic_avg_per_row": round(total_rules / max(total_rows, 1), 2),
        "llm_avg_per_row": round(total_llm / max(total_rows, 1), 2),
        "rows_deontic_found_more": sum(
            int(item.get("rows_deontic_found_more", 0)) for item in summaries
        ),
        "rows_llm_found_more": sum(
            int(item.get("rows_llm_found_more", 0)) for item in summaries
        ),
        "rows_equal_count": sum(
            int(item.get("rows_equal_count", 0)) for item in summaries
        ),
        "modal_type_distribution": _combine_counts(
            summaries, "modal_type_distribution"
        ),
        "extraction_method_distribution": _combine_counts(
            summaries, "extraction_method_distribution"
        ),
        "genre_distribution": _combine_counts(summaries, "genre_distribution"),
        "quality_risk_version": next(
            (item.get("quality_risk_version") for item in summaries
             if item.get("quality_risk_version")),
            None,
        ),
        "quality_risk_distribution": _combine_counts(
            summaries, "quality_risk_distribution"
        ),
        "manual_review_required": sum(
            int(item.get("manual_review_required", 0)) for item in summaries
        ),
        "semantic_comparison_distribution": _combine_counts(
            summaries, "semantic_comparison_distribution"
        ),
        "deontic_crosscheck_distribution": _combine_counts(
            summaries, "deontic_crosscheck_distribution"
        ),
        "elapsed_seconds": round(
            sum(float(item.get("elapsed_seconds", 0)) for item in summaries), 1
        ),
        "chunk_count": chunk_count,
        "aggregation": "resumable_chunked_run",
    }


def _merge_sqlite(chunk_paths: list[dict[str, Path]], destination: Path) -> None:
    first = next((item["sqlite"] for item in chunk_paths if item["sqlite"].exists()), None)
    if first is None:
        raise FileNotFoundError("No completed chunk SQLite database found")

    temporary = destination.with_suffix(destination.suffix + ".building")
    if temporary.exists():
        temporary.unlink()
    shutil.copy2(first, temporary)
    target = sqlite3.connect(temporary)
    try:
        target.execute("PRAGMA foreign_keys = OFF")
        target_quality_columns = _table_columns(target, "rule_quality_risks")
        for table in RULE_DATA_TABLES:
            target.execute(f"DELETE FROM {table}")
        target.execute("DELETE FROM sqlite_sequence")

        for table in METADATA_TABLES:
            target.execute(f"DELETE FROM {table}")

        for item in chunk_paths:
            # ``rule_extractor._write_sqlite`` intentionally returns before
            # creating a database when a chunk contains zero rules.
            if not item["sqlite"].exists():
                continue
            source = sqlite3.connect(item["sqlite"])
            try:
                for table in METADATA_TABLES:
                    rows = source.execute(f"SELECT key, value FROM {table}").fetchall()
                    target.executemany(
                        f"INSERT OR REPLACE INTO {table} (key, value) VALUES (?, ?)",
                        rows,
                    )

                entity_rows = source.execute(
                    "SELECT entity_id, scope_id, canonical_text, entity_type "
                    "FROM semantic_entities"
                ).fetchall()
                target.executemany(
                    "INSERT OR IGNORE INTO semantic_entities "
                    "(entity_id, scope_id, canonical_text, entity_type) "
                    "VALUES (?, ?, ?, ?)",
                    entity_rows,
                )

                rule_map: dict[int, int] = {}
                for row in source.execute(
                    "SELECT id, row_id, rule_index, source_sentence, annotation, "
                    "deontic, method, rule_text FROM rules ORDER BY id"
                ):
                    cursor = target.execute(
                        "INSERT INTO rules "
                        "(row_id, rule_index, source_sentence, annotation, deontic, "
                        "method, rule_text) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        row[1:],
                    )
                    rule_map[row[0]] = int(cursor.lastrowid)

                predicate_map: dict[int, int] = {}
                for row in source.execute(
                    "SELECT id, rule_id, component, predicate_index, predicate_id, "
                    "lemma, surface, sentence_index, token_index, negated, voice "
                    "FROM rule_semantic_predicates ORDER BY id"
                ):
                    new_rule = rule_map[row[1]]
                    cursor = target.execute(
                        "INSERT INTO rule_semantic_predicates "
                        "(rule_id, component, predicate_index, predicate_id, lemma, "
                        "surface, sentence_index, token_index, negated, voice) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (new_rule, *row[2:]),
                    )
                    predicate_map[row[0]] = int(cursor.lastrowid)

                for row in source.execute(
                    "SELECT predicate_row_id, position, role, dependency, entity_id, "
                    "mention_text, inherited FROM rule_semantic_arguments"
                ):
                    target.execute(
                        "INSERT INTO rule_semantic_arguments "
                        "(predicate_row_id, position, role, dependency, entity_id, "
                        "mention_text, inherited) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (predicate_map[row[0]], *row[1:]),
                    )

                for row in source.execute(
                    "SELECT rule_id, component, entity_id, mention_index, mention_text, "
                    "sentence_index, token_start, token_end FROM rule_semantic_mentions"
                ):
                    target.execute(
                        "INSERT INTO rule_semantic_mentions "
                        "(rule_id, component, entity_id, mention_index, mention_text, "
                        "sentence_index, token_start, token_end) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (rule_map[row[0]], *row[1:]),
                    )

                for row in source.execute(
                    "SELECT rule_id, crosscheck_version, combined_status, "
                    "lexdemod_status, dragoni_status, crosschecks_json "
                    "FROM rule_deontic_crosschecks"
                ):
                    target.execute(
                        "INSERT INTO rule_deontic_crosschecks "
                        "(rule_id, crosscheck_version, combined_status, lexdemod_status, "
                        "dragoni_status, crosschecks_json) VALUES (?, ?, ?, ?, ?, ?)",
                        (rule_map[row[0]], *row[1:]),
                    )

                for row in source.execute(
                    "SELECT id, source_rule_id, exception_index, exception_key, marker, "
                    "exception_kind, effect, formalizable, applies_to, condition_text, "
                    "source_start, source_end, source_location, evidence_json "
                    "FROM rule_exceptions ORDER BY id"
                ):
                    target.execute(
                        "INSERT INTO rule_exceptions "
                        "(source_rule_id, exception_index, exception_key, marker, "
                        "exception_kind, effect, formalizable, applies_to, condition_text, "
                        "source_start, source_end, source_location, evidence_json) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (rule_map[row[1]], *row[2:]),
                    )

                for row in source.execute(
                    "SELECT id, source_rule_id, priority_index, priority_key, relation, "
                    "cue, reference_text, stronger_text, weaker_text, target_rule_id, "
                    "resolution_status, resolution_method, resolution_score, evidence_json "
                    "FROM rule_priority_references ORDER BY id"
                ):
                    target_rule = rule_map.get(row[9]) if row[9] is not None else None
                    target.execute(
                        "INSERT INTO rule_priority_references "
                        "(source_rule_id, priority_index, priority_key, relation, cue, "
                        "reference_text, stronger_text, weaker_text, target_rule_id, "
                        "resolution_status, resolution_method, resolution_score, evidence_json) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (rule_map[row[1]], *row[2:9], target_rule, *row[10:]),
                    )

                base_quality_columns = [
                    "rule_id", "risk_version", "risk_level", "risk_score",
                    "manual_review_required", "flags_json", "metrics_json",
                    "signature_version", "comparison_status",
                    "source_signature_json", "rule_signature_json",
                    "signature_comparison_json", "original_flags_json",
                    "resolved_flags_json", "resolved_flag_details_json",
                ]
                source_quality_columns = _table_columns(
                    source, "rule_quality_risks"
                )
                optional_quality_columns = [
                    column for column in (
                        "acceptance_status", "formalization_eligible"
                    ) if column in source_quality_columns
                ]
                selected_quality_columns = (
                    base_quality_columns + optional_quality_columns
                )
                quality_query = (
                    "SELECT " + ", ".join(selected_quality_columns)
                    + " FROM rule_quality_risks"
                )
                for row in source.execute(quality_query):
                    row_data = dict(zip(selected_quality_columns, row))
                    values = [rule_map[row_data["rule_id"]]]
                    values.extend(
                        row_data[column] for column in base_quality_columns[1:]
                    )

                    # Older chunk databases do not contain the two output
                    # policy columns.  Derive their values from the stored
                    # D0-D4 status instead of silently using aggregate-table
                    # defaults (review / 0).
                    metrics = {}
                    try:
                        metrics = json.loads(row_data["metrics_json"] or "{}")
                    except (TypeError, ValueError):
                        pass
                    acceptance_status = str(
                        row_data.get("acceptance_status")
                        or metrics.get("deterministic_acceptance_status")
                        or "review"
                    )
                    formalization_eligible = row_data.get(
                        "formalization_eligible"
                    )
                    if formalization_eligible is None:
                        formalization_eligible = int(
                            acceptance_status == "accepted"
                            and str(row_data["risk_level"] or "") == "low"
                        )

                    insert_columns = list(base_quality_columns)
                    if "acceptance_status" in target_quality_columns:
                        insert_columns.append("acceptance_status")
                        values.append(acceptance_status)
                    if "formalization_eligible" in target_quality_columns:
                        insert_columns.append("formalization_eligible")
                        values.append(int(bool(formalization_eligible)))
                    placeholders = ", ".join("?" for _ in insert_columns)
                    target.execute(
                        "INSERT INTO rule_quality_risks ("
                        + ", ".join(insert_columns)
                        + ") VALUES ("
                        + placeholders
                        + ")",
                        values,
                    )
            finally:
                source.close()

        target.commit()
    finally:
        target.close()
    os.replace(temporary, destination)


def _aggregate(output_dir: Path, chunk_ranges: list[tuple[int, int]]) -> None:
    paths = [_chunk_paths(output_dir, number) for number in range(len(chunk_ranges))]
    completed = [item for item in paths if _worker_complete(item)]
    if len(completed) != len(paths):
        raise RuntimeError("Cannot aggregate: not all chunks are complete")

    rules = []
    summaries = []
    rule_frames = []
    row_frames = []
    for item in completed:
        rules.extend(_read_jsonl(item["jsonl"]))
        summaries.append(json.loads(item["summary"].read_text(encoding="utf-8")))
        if item["xlsx"].exists():
            rule_frames.append(pd.read_excel(item["xlsx"], engine="openpyxl"))
        row_frames.append(pd.read_excel(item["rows"], engine="openpyxl"))

    with (output_dir / "deontic_rules.jsonl").open("w", encoding="utf-8") as handle:
        for rule in rules:
            handle.write(json.dumps(rule, ensure_ascii=False) + "\n")

    if rule_frames:
        pd.concat(rule_frames, ignore_index=True, sort=False).to_excel(
            output_dir / "output_rules.xlsx", index=False, engine="openpyxl"
        )
    pd.concat(row_frames, ignore_index=True, sort=False).to_excel(
        output_dir / "row_comparison.xlsx", index=False, engine="openpyxl"
    )
    summary = _aggregate_summaries(summaries, len(chunk_ranges))
    (output_dir / "deontic_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    _merge_sqlite(completed, output_dir / "rules.sqlite")


def _load_or_create_manifest(
    path: Path, input_path: Path, output_dir: Path, total_rows: int,
    chunk_size: int, row_start: int, row_end: int,
) -> dict:
    fingerprint = _sha256(input_path)
    if path.exists():
        manifest = json.loads(path.read_text(encoding="utf-8"))
        expected = {
            "input_sha256": fingerprint,
            "total_rows": total_rows,
            "chunk_size": chunk_size,
            "range_start": row_start,
            "range_end": row_end,
        }
        actual = {key: manifest.get(key) for key in expected}
        if actual != expected:
            raise RuntimeError(
                "Existing manifest does not match input or chunk size; "
                "choose a new output directory."
            )
        return manifest
    manifest = {
        "version": 1,
        "input": str(input_path.resolve()),
        "input_sha256": fingerprint,
        "total_rows": total_rows,
        "chunk_size": chunk_size,
        "range_start": row_start,
        "range_end": row_end,
        "output_dir": str(output_dir.resolve()),
        "chunks": {},
        "aggregation": None,
    }
    path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def main() -> int:
    # Workeri kokkuvõte sisaldab Unicode-ribagraafikut; Windowsi vanas
    # konsoolis peab koordinaator selle vigadeta edasi saatma.
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input-xlsx", default="out_verify_v1/master_rules_table_claude_verified.xlsx",
    )
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--chunk-size", type=int, default=400)
    parser.add_argument("--start", type=int, default=0)
    parser.add_argument("--end", type=int, default=None)
    parser.add_argument("--no-resume", action="store_true")
    args = parser.parse_args()
    if args.chunk_size <= 0:
        parser.error("--chunk-size must be positive")

    input_path = Path(args.input_xlsx).resolve()
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    dataframe = pd.read_excel(input_path, engine="openpyxl")
    total_rows = len(dataframe)
    start = max(0, min(args.start, total_rows))
    end = total_rows if args.end is None else max(start, min(args.end, total_rows))
    chunk_ranges = [
        (offset, min(offset + args.chunk_size, end))
        for offset in range(start, end, args.chunk_size)
    ]
    if not chunk_ranges:
        parser.error("selected row range is empty")

    manifest_path = output_dir / "manifest.json"
    if args.no_resume and manifest_path.exists():
        raise RuntimeError("--no-resume cannot reuse an existing output directory")
    manifest = _load_or_create_manifest(
        manifest_path, input_path, output_dir, total_rows, args.chunk_size, start, end
    )
    worker = Path(__file__).resolve().with_name("rule_extractor.py")

    for number, (row_start, row_end) in enumerate(chunk_ranges):
        item = _chunk_paths(output_dir, number)
        item["dir"].mkdir(parents=True, exist_ok=True)
        if not args.no_resume and _worker_complete(item):
            print(f"[chunk {number + 1}/{len(chunk_ranges)}] cached rows {row_start}:{row_end}", flush=True)
            manifest["chunks"][str(number)] = {
                "start": row_start, "end": row_end, "status": "complete",
            }
            continue

        environment = os.environ.copy()
        environment.update({
            "RULE_EXTRACTOR_INPUT_XLSX": str(input_path),
            "RULE_EXTRACTOR_OUTPUT_DIR": str(item["dir"]),
            "RULE_EXTRACTOR_SQLITE_PATH": str(item["sqlite"]),
            "RULE_EXTRACTOR_ROW_START": str(row_start),
            "RULE_EXTRACTOR_ROW_END": str(row_end),
        })
        command = [sys.executable, "-u", str(worker)]
        print(
            f"[chunk {number + 1}/{len(chunk_ranges)}] start rows "
            f"{row_start}:{row_end}", flush=True
        )
        started = time.time()
        with item["log"].open("w", encoding="utf-8") as log:
            process = subprocess.Popen(
                command, cwd=str(worker.parent), env=environment,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", bufsize=1,
            )
            assert process.stdout is not None
            for line in process.stdout:
                log.write(line)
                log.flush()
                print(f"[chunk {number + 1}/{len(chunk_ranges)}] {line.rstrip()}", flush=True)
            return_code = process.wait()
        if return_code != 0 or not _worker_complete(item):
            manifest["chunks"][str(number)] = {
                "start": row_start, "end": row_end, "status": "failed",
                "return_code": return_code,
            }
            manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
            print(
                f"[chunk {number + 1}/{len(chunk_ranges)}] FAILED after "
                f"{time.time() - started:.1f}s; rerun with the same command to resume",
                flush=True,
            )
            return return_code or 1
        manifest["chunks"][str(number)] = {
            "start": row_start, "end": row_end, "status": "complete",
            "seconds": round(time.time() - started, 1),
        }
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        print(f"[chunk {number + 1}/{len(chunk_ranges)}] complete", flush=True)

    _aggregate(output_dir, chunk_ranges)
    manifest["aggregation"] = "complete"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    summary = json.loads(
        (output_dir / "deontic_summary.json").read_text(encoding="utf-8")
    )
    print(
        f"[chunked] complete rows={summary['total_rows']} "
        f"rules={summary['total_deontic_rules']} "
        f"chunks={summary['chunk_count']}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
