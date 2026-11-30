#!/usr/bin/env python3
"""Evaluate the fixed 1,809-row delivered cascade sample with Claude Sonnet 4.6.

The script deliberately reuses the exact rule-level evaluation rubric and
SOURCE/RULE user message used for the Grok 4.20 audit. It reads the already
fixed paired-sample manifest and excludes the 191 ``det_fail`` rows from the
main delivered-output comparison.

The Anthropic Message Batches workflow is non-blocking:

    python verify_llm_cascade_with_sonnet46.py --action dry-run
    python verify_llm_cascade_with_sonnet46.py --action submit
    python verify_llm_cascade_with_sonnet46.py --action status
    python verify_llm_cascade_with_sonnet46.py --action collect

``submit`` never submits twice for the same model/prompt/sample fingerprint.
``collect`` writes the combined Grok–Sonnet workbook only after the batch has
ended. ANTHROPIC_API_KEY is required for submit/status/collect.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

import anthropic
import pandas as pd

from verify_llm_cascade_with_grok420nr import SYSTEM_PROMPT, user_msg
from verify_with_claude_batch import parse_json_reply


MODEL = "claude-sonnet-4-6"
MANIFEST_XLSX = Path("out_verify/paired_sample.xlsx")
MANIFEST_JSON = Path("out_verify/paired_sample.json")
GROK_XLSX = Path("out_verify/llm_cascade_grok420nr_precheck.xlsx")
OUTPUT_XLSX = Path("out_verify/llm_cascade_grok420nr_vs_sonnet46.xlsx")
DISAGREEMENTS_XLSX = Path(
    "out_verify/llm_cascade_grok420nr_vs_sonnet46_disagreements.xlsx"
)

EXPECTED_SAMPLE = {
    "clean": 1249,
    "nemotron_flagged": 486,
    "nemotron_changed": 74,
}
EXPECTED_TOTAL = sum(EXPECTED_SAMPLE.values())
PROMPT_HASH = hashlib.sha256(SYSTEM_PROMPT.encode("utf-8")).hexdigest()


def custom_id(rule_id: str) -> str:
    return "S46_" + rule_id.replace(":", "_")


def sample_fingerprint(frame: pd.DataFrame) -> str:
    digest = hashlib.sha256()
    for row in frame.itertuples(index=False):
        for value in (row.rule_id, row.stratum, row.judged_field,
                      row.segment_text, row.judged_text):
            digest.update(str(value).encode("utf-8"))
            digest.update(b"\x1f")
        digest.update(b"\n")
    return digest.hexdigest()


def load_sample() -> tuple[pd.DataFrame, pd.DataFrame, dict, str]:
    if not MANIFEST_XLSX.exists() or not MANIFEST_JSON.exists():
        raise SystemExit("Fixed paired-sample manifest is missing.")
    if not GROK_XLSX.exists():
        raise SystemExit(f"Grok comparison workbook is missing: {GROK_XLSX}")

    manifest = pd.read_excel(MANIFEST_XLSX, engine="openpyxl")
    if len(manifest) != 2000 or manifest["rule_id"].duplicated().any():
        raise SystemExit(
            f"Unexpected manifest: rows={len(manifest)}, "
            f"duplicate rule_id={int(manifest['rule_id'].duplicated().sum())}."
        )
    delivered = manifest[manifest["stratum"] != "det_fail"].copy()
    counts = delivered["stratum"].value_counts().to_dict()
    if counts != EXPECTED_SAMPLE or len(delivered) != EXPECTED_TOTAL:
        raise SystemExit(
            f"Delivered sample changed: rows={len(delivered)}, strata={counts}; "
            f"expected rows={EXPECTED_TOTAL}, strata={EXPECTED_SAMPLE}."
        )

    grok = pd.read_excel(GROK_XLSX, engine="openpyxl")
    grok = grok[grok["stratum"] != "det_fail"].copy()
    if grok["rule_id"].duplicated().any():
        raise SystemExit("Grok workbook has duplicate rule_id values.")
    if set(grok["rule_id"].astype(str)) != set(delivered["rule_id"].astype(str)):
        raise SystemExit("Grok and Sonnet delivered row-id sets are not identical.")

    metadata = json.loads(MANIFEST_JSON.read_text(encoding="utf-8"))
    fingerprint = sample_fingerprint(delivered)
    return delivered, grok, metadata, fingerprint


def state_dir(fingerprint: str) -> Path:
    return Path(
        "out_verify"
    ) / f"sonnet46_cascade_batch_{PROMPT_HASH[:8]}_{fingerprint[:8]}"


def state_payload(frame: pd.DataFrame, fingerprint: str) -> dict:
    return {
        "model": MODEL,
        "prompt_sha256": PROMPT_HASH,
        "sample_sha256": fingerprint,
        "rows": len(frame),
        "strata": frame["stratum"].value_counts().to_dict(),
        "manifest": str(MANIFEST_XLSX),
        "grok_workbook": str(GROK_XLSX),
        "custom_ids_sha256": hashlib.sha256(
            "\n".join(custom_id(str(x)) for x in frame["rule_id"]).encode("utf-8")
        ).hexdigest(),
    }


def ensure_state(frame: pd.DataFrame, fingerprint: str, create: bool) -> Path:
    directory = state_dir(fingerprint)
    state_file = directory / "state.json"
    expected = state_payload(frame, fingerprint)
    if state_file.exists():
        existing = json.loads(state_file.read_text(encoding="utf-8"))
        if existing != expected:
            raise SystemExit(
                f"State fingerprint mismatch in {state_file}; refusing to mix runs."
            )
    elif create:
        directory.mkdir(parents=True, exist_ok=True)
        state_file.write_text(
            json.dumps(expected, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    return directory


def build_requests(frame: pd.DataFrame) -> list[dict]:
    requests = []
    for row in frame.itertuples(index=False):
        requests.append(
            {
                "custom_id": custom_id(str(row.rule_id)),
                "params": {
                    "model": MODEL,
                    "max_tokens": 1000,
                    "temperature": 0,
                    "system": SYSTEM_PROMPT,
                    "messages": [
                        {
                            "role": "user",
                            "content": user_msg(
                                str(row.segment_text), str(row.judged_text)
                            ),
                        }
                    ],
                },
            }
        )
    return requests


def get_client() -> anthropic.Anthropic:
    try:
        return anthropic.Anthropic()
    except Exception as exc:
        raise SystemExit(f"Could not initialize Anthropic client: {exc}") from exc


def submit(frame: pd.DataFrame, fingerprint: str) -> None:
    directory = ensure_state(frame, fingerprint, create=True)
    batch_id_file = directory / "batch_id.txt"
    if batch_id_file.exists():
        print(
            f"[sonnet46] Batch already exists: "
            f"{batch_id_file.read_text(encoding='utf-8').strip()}"
        )
        print("[sonnet46] No new paid batch was submitted.")
        return

    requests = build_requests(frame)
    if len(requests) != EXPECTED_TOTAL:
        raise SystemExit(f"Refusing to submit unexpected request count: {len(requests)}")
    client = get_client()
    batch = client.messages.batches.create(requests=requests)
    batch_id_file.write_text(batch.id, encoding="utf-8")
    print(f"[sonnet46] Submitted {batch.id} with {len(requests)} requests.")
    print(f"[sonnet46] State: {directory}")


def retrieve_batch(frame: pd.DataFrame, fingerprint: str):
    directory = ensure_state(frame, fingerprint, create=False)
    batch_id_file = directory / "batch_id.txt"
    if not batch_id_file.exists():
        raise SystemExit("No submitted Sonnet batch exists for this sample fingerprint.")
    batch_id = batch_id_file.read_text(encoding="utf-8").strip()
    client = get_client()
    batch = client.messages.batches.retrieve(batch_id)
    return directory, client, batch


def print_status(batch) -> None:
    counts = batch.request_counts
    print(
        f"[sonnet46] batch={batch.id} status={batch.processing_status} "
        f"processing={counts.processing} succeeded={counts.succeeded} "
        f"errored={counts.errored} expired={counts.expired} "
        f"canceled={counts.canceled}"
    )


def response_text(message) -> str:
    return "".join(
        block.text
        for block in message.content
        if getattr(block, "type", "") == "text"
    )


def parse_audit_reply(text: str) -> dict:
    """Parse the fixed audit schema, tolerating quotes left unescaped in reason."""
    try:
        return parse_json_reply(text)
    except Exception as original_error:
        fields = {}
        for key in ("structure_ok", "semantic_ok"):
            match = re.search(
                rf'"{key}"\s*:\s*(true|false)', text, flags=re.IGNORECASE
            )
            if match:
                fields[key] = match.group(1).lower() == "true"
        for key in ("verdict", "confidence"):
            match = re.search(rf'"{key}"\s*:\s*"([^"\r\n]+)"', text)
            if match:
                fields[key] = match.group(1)
        issues_match = re.search(r'"issues"\s*:\s*(\[[^\]]*\])', text, re.DOTALL)
        if issues_match:
            try:
                fields["issues"] = json.loads(issues_match.group(1))
            except json.JSONDecodeError:
                fields["issues"] = []
        reason_match = re.search(
            r'"reason"\s*:\s*"(.*)"\s*,\s*"confidence"', text, re.DOTALL
        )
        if reason_match:
            fields["reason"] = reason_match.group(1).replace("\n", " ").strip()
        required = {"structure_ok", "semantic_ok", "verdict"}
        if required.issubset(fields):
            fields.setdefault("issues", [])
            fields.setdefault("reason", "")
            fields.setdefault("confidence", "")
            fields["_recovered_from_malformed_json"] = True
            return fields
        raise original_error


def collect(frame: pd.DataFrame, grok: pd.DataFrame, metadata: dict,
            fingerprint: str) -> None:
    directory, client, batch = retrieve_batch(frame, fingerprint)
    print_status(batch)
    if batch.processing_status != "ended":
        raise SystemExit("Batch has not ended yet; run --action status later.")

    parsed_by_custom_id: dict[str, dict] = {}
    result_lines = []
    for entry in client.messages.batches.results(batch.id):
        if entry.result.type == "succeeded":
            text = response_text(entry.result.message)
            try:
                parsed = parse_audit_reply(text)
                parsed["_parse_ok"] = True
            except Exception as exc:
                parsed = {
                    "_parse_ok": False,
                    "_error": f"json: {exc}",
                    "_raw": text[:500],
                }
        else:
            parsed = {
                "_parse_ok": False,
                "_error": f"batch_result: {entry.result.type}",
            }
        parsed_by_custom_id[entry.custom_id] = parsed
        result_lines.append(
            json.dumps(
                {"custom_id": entry.custom_id, "result": parsed},
                ensure_ascii=False,
            )
        )

    (directory / "results.jsonl").write_text(
        "\n".join(result_lines) + "\n", encoding="utf-8"
    )
    if len(parsed_by_custom_id) != EXPECTED_TOTAL:
        raise SystemExit(
            f"Batch returned {len(parsed_by_custom_id)} entries; "
            f"expected {EXPECTED_TOTAL}. Results were saved but workbook was not written."
        )

    grok_columns = [
        "rule_id",
        "grok420nr_verdict",
        "grok420nr_issues",
        "grok420nr_reason",
    ]
    grok_small = grok[grok_columns].copy()
    out = frame.merge(grok_small, on="rule_id", how="left", validate="one_to_one")

    sonnet_rows = []
    for row in frame.itertuples(index=False):
        result = parsed_by_custom_id.get(custom_id(str(row.rule_id)), {})
        if result.get("_parse_ok"):
            structure_ok = bool(result.get("structure_ok"))
            semantic_ok = bool(result.get("semantic_ok"))
            computed = "ok" if structure_ok and semantic_ok else "not_ok"
            declared = str(result.get("verdict", "")).strip().lower()
            verdict = declared if declared in {"ok", "not_ok"} else computed
            # A contradictory declared verdict is conservatively not_ok.
            if verdict == "ok" and computed == "not_ok":
                verdict = "not_ok"
            sonnet_rows.append(
                {
                    "rule_id": str(row.rule_id),
                    "sonnet46_verdict": verdict,
                    "sonnet46_structure_ok": structure_ok,
                    "sonnet46_semantic_ok": semantic_ok,
                    "sonnet46_issues": "; ".join(
                        str(item) for item in (result.get("issues") or [])
                    ),
                    "sonnet46_reason": str(result.get("reason", "")),
                    "sonnet46_confidence": str(result.get("confidence", "")),
                    "sonnet46_status": "done",
                }
            )
        else:
            sonnet_rows.append(
                {
                    "rule_id": str(row.rule_id),
                    "sonnet46_verdict": "parse_error",
                    "sonnet46_structure_ok": "",
                    "sonnet46_semantic_ok": "",
                    "sonnet46_issues": "",
                    "sonnet46_reason": str(result.get("_error", "missing"))[:500],
                    "sonnet46_confidence": "",
                    "sonnet46_status": "error",
                }
            )

    sonnet = pd.DataFrame(sonnet_rows)
    out = out.merge(sonnet, on="rule_id", how="left", validate="one_to_one")

    def pair_label(row) -> str:
        grok_verdict = str(row.grok420nr_verdict)
        sonnet_verdict = str(row.sonnet46_verdict)
        if grok_verdict not in {"ok", "not_ok"} or sonnet_verdict not in {
            "ok",
            "not_ok",
        }:
            return "parse_error"
        if grok_verdict == sonnet_verdict == "ok":
            return "both_ok"
        if grok_verdict == sonnet_verdict == "not_ok":
            return "both_not_ok"
        if grok_verdict == "not_ok":
            return "grok_only_not_ok"
        return "sonnet_only_not_ok"

    out["judge_pair"] = out.apply(pair_label, axis=1)
    out["judges_agree"] = out["judge_pair"].isin(["both_ok", "both_not_ok"])
    out.to_excel(OUTPUT_XLSX, index=False, engine="openpyxl")

    disagreements = out[
        out["judge_pair"].isin(["grok_only_not_ok", "sonnet_only_not_ok"])
    ].copy()
    disagreements.to_excel(DISAGREEMENTS_XLSX, index=False, engine="openpyxl")

    print(f"[sonnet46] Saved {OUTPUT_XLSX}")
    print(f"[sonnet46] Saved {DISAGREEMENTS_XLSX}")
    print("\n[sonnet46] Grok–Sonnet comparison:")
    print(out["judge_pair"].value_counts(dropna=False).to_string())

    valid = out[
        out["grok420nr_verdict"].isin(["ok", "not_ok"])
        & out["sonnet46_verdict"].isin(["ok", "not_ok"])
    ].copy()
    if len(valid):
        agreement = (valid["grok420nr_verdict"] == valid["sonnet46_verdict"]).mean()
        print(f"[sonnet46] Raw agreement: {agreement * 100:.1f}% (N={len(valid)})")

    population = metadata.get("population_strata", {})
    sonnet_rates = (
        valid.assign(not_ok=valid["sonnet46_verdict"].eq("not_ok").astype(int))
        .groupby("stratum")["not_ok"]
        .mean()
    )
    strata = [name for name in EXPECTED_SAMPLE if name in sonnet_rates]
    if strata and all(name in population for name in strata):
        denominator = sum(population[name] for name in strata)
        numerator = sum(sonnet_rates[name] * population[name] for name in strata)
        print(
            f"[sonnet46] Weighted Sonnet not_ok on delivered population: "
            f"{numerator / denominator * 100:.1f}% (N={denominator})"
        )


def dry_run(frame: pd.DataFrame, grok: pd.DataFrame, fingerprint: str) -> None:
    requests = build_requests(frame)
    duplicate_ids = len(requests) - len({item["custom_id"] for item in requests})
    source_chars = int(frame["segment_text"].astype(str).str.len().sum())
    rule_chars = int(frame["judged_text"].astype(str).str.len().sum())
    truncated = int(frame["segment_truncated"].astype(bool).sum())
    print(f"[dry-run] model={MODEL}")
    print(f"[dry-run] prompt_sha256={PROMPT_HASH}")
    print(f"[dry-run] sample_sha256={fingerprint}")
    print(f"[dry-run] delivered rows={len(frame)}, strata={frame['stratum'].value_counts().to_dict()}")
    print(f"[dry-run] unique rule_id={frame['rule_id'].nunique()}, duplicate custom_id={duplicate_ids}")
    print(f"[dry-run] Grok delivered rows={len(grok)}")
    print(f"[dry-run] truncated source rows={truncated}")
    print(f"[dry-run] source characters={source_chars:,}, rule characters={rule_chars:,}")
    print(f"[dry-run] requests ready={len(requests)}; no API call was made")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--action",
        choices=("dry-run", "submit", "status", "collect"),
        default="dry-run",
    )
    args = parser.parse_args()

    frame, grok, metadata, fingerprint = load_sample()
    if args.action == "dry-run":
        dry_run(frame, grok, fingerprint)
    elif args.action == "submit":
        submit(frame, fingerprint)
    elif args.action == "status":
        _, _, batch = retrieve_batch(frame, fingerprint)
        print_status(batch)
    elif args.action == "collect":
        collect(frame, grok, metadata, fingerprint)


if __name__ == "__main__":
    main()
