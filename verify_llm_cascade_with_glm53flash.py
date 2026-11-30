#!/usr/bin/env python3
"""Evaluate the fixed 1,809-row cascade sample with GLM-5.3-Flash.

This adds a third, parallel sensitivity judge to the existing Grok 4.20 and
Claude Sonnet 4.6 audit.  It does not turn three model votes into ground truth.
The sample and the rule-level rubric are byte-for-byte the same ones used by
the previous two judges.

Cloudflare Workers AI is used through its synchronous REST API with a local,
append-only cache.  GLM-5.3-Flash returned Workers AI error 8007 for the
asynchronous queue on 2026-08-27, so requests are run concurrently and can be
continued after interruption without paying for already completed rows again.

Usage:
    python verify_llm_cascade_with_glm53flash.py --action dry-run
    python verify_llm_cascade_with_glm53flash.py --action smoke
    python verify_llm_cascade_with_glm53flash.py --action run --concurrency 4
    python verify_llm_cascade_with_glm53flash.py --action status
    python verify_llm_cascade_with_glm53flash.py --action collect

``smoke`` and ``run`` require
CLOUDFLARE_ACCOUNT_ID and either a valid CLOUDFLARE_API_TOKEN or a current
Wrangler OAuth login.  The credential must have Workers AI Read/Edit (or
``ai:write``) permission.  The cache is tied to the exact model, inference
settings, prompt, schema and sample fingerprints.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import sys
import tomllib
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import pandas as pd

from verify_llm_cascade_with_grok420nr import SYSTEM_PROMPT, user_msg
from verify_with_claude_batch import parse_json_reply


MODEL = "@cf/zai-org/glm-5.3-flash"
MODEL_LABEL = "glm53flash"
MANIFEST_XLSX = Path("out_verify/paired_sample.xlsx")
MANIFEST_JSON = Path("out_verify/paired_sample.json")
PAIR_XLSX = Path("out_verify/llm_cascade_grok420nr_vs_sonnet46.xlsx")
OUTPUT_XLSX = Path(
    "out_verify/llm_cascade_grok420nr_vs_sonnet46_vs_glm53flash.xlsx"
)
DISAGREEMENTS_XLSX = Path(
    "out_verify/llm_cascade_grok420nr_vs_sonnet46_vs_glm53flash_disagreements.xlsx"
)

EXPECTED_SAMPLE = {
    "clean": 1249,
    "nemotron_flagged": 486,
    "nemotron_changed": 74,
}
EXPECTED_TOTAL = sum(EXPECTED_SAMPLE.values())
EXPECTED_SAMPLE_SHA256 = (
    "e35569290c08886ef0055e3e0fba8967684459030c6b97d606740e1f8d3fbb66"
)
PROMPT_SHA256 = hashlib.sha256(SYSTEM_PROMPT.encode("utf-8")).hexdigest()
EXPECTED_PROMPT_SHA256 = (
    "3982e55fa73c0baad036fbb35a7dfa627081d53fdbe89a9240c466d138106372"
)

# Cloudflare documents a strict 10 MB limit for an asynchronous batch.  Leave
# enough headroom for JSON encoding and any service-side envelope changes.
MAX_BATCH_BYTES = 8_000_000
MAX_COMPLETION_TOKENS = 4000
REASONING_EFFORT = "max"
SEED = 20260827

JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        "structure_ok": {"type": "boolean"},
        "semantic_ok": {"type": "boolean"},
        "issues": {
            "type": "array",
            "items": {
                "type": "string",
                "enum": [
                    "wrong_modal_force",
                    "condition_action_swap",
                    "hallucinated_content",
                    "ungrounded_else",
                    "meta_document_noise",
                    "fragment_incomplete",
                    "non_normative_source",
                    "wrong_span_boundary",
                    "duplicated_condition",
                    "other",
                ],
            },
        },
        "verdict": {"type": "string", "enum": ["ok", "not_ok"]},
        "reason": {"type": "string"},
        "confidence": {
            "type": "string",
            "enum": ["high", "medium", "low"],
        },
    },
    "required": [
        "structure_ok",
        "semantic_ok",
        "issues",
        "verdict",
        "reason",
        "confidence",
    ],
    "additionalProperties": False,
}
SCHEMA_SHA256 = hashlib.sha256(
    json.dumps(JUDGE_SCHEMA, sort_keys=True, separators=(",", ":")).encode("utf-8")
).hexdigest()


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def custom_id(rule_id: str) -> str:
    return "GLM53_" + re.sub(r"[^A-Za-z0-9_-]", "_", rule_id)


def sample_fingerprint(frame: pd.DataFrame) -> str:
    digest = hashlib.sha256()
    for row in frame.itertuples(index=False):
        for value in (
            row.rule_id,
            row.stratum,
            row.judged_field,
            row.segment_text,
            row.judged_text,
        ):
            digest.update(str(value).encode("utf-8"))
            digest.update(b"\x1f")
        digest.update(b"\n")
    return digest.hexdigest()


def load_inputs() -> tuple[pd.DataFrame, pd.DataFrame, dict, str]:
    for path in (MANIFEST_XLSX, MANIFEST_JSON, PAIR_XLSX):
        if not path.exists():
            raise SystemExit(f"Required fixed input is missing: {path}")

    manifest = pd.read_excel(MANIFEST_XLSX, engine="openpyxl")
    if len(manifest) != 2000 or manifest["rule_id"].duplicated().any():
        raise SystemExit(
            f"Unexpected manifest: rows={len(manifest)}, "
            f"duplicate rule_id={int(manifest['rule_id'].duplicated().sum())}."
        )
    delivered = manifest[manifest["stratum"] != "det_fail"].copy()
    counts = delivered["stratum"].value_counts().to_dict()
    if len(delivered) != EXPECTED_TOTAL or counts != EXPECTED_SAMPLE:
        raise SystemExit(
            f"Delivered sample changed: rows={len(delivered)}, strata={counts}; "
            f"expected rows={EXPECTED_TOTAL}, strata={EXPECTED_SAMPLE}."
        )

    fingerprint = sample_fingerprint(delivered)
    if fingerprint != EXPECTED_SAMPLE_SHA256:
        raise SystemExit(
            "Fixed sample fingerprint changed; refusing to run. "
            f"got={fingerprint}, expected={EXPECTED_SAMPLE_SHA256}"
        )
    if PROMPT_SHA256 != EXPECTED_PROMPT_SHA256:
        raise SystemExit(
            "Judge prompt fingerprint changed; refusing to run. "
            f"got={PROMPT_SHA256}, expected={EXPECTED_PROMPT_SHA256}"
        )

    pair = pd.read_excel(PAIR_XLSX, engine="openpyxl")
    if len(pair) != EXPECTED_TOTAL or pair["rule_id"].duplicated().any():
        raise SystemExit(
            f"Unexpected Grok-Sonnet workbook: rows={len(pair)}, "
            f"duplicate rule_id={int(pair['rule_id'].duplicated().sum())}."
        )
    if set(pair["rule_id"].astype(str)) != set(delivered["rule_id"].astype(str)):
        raise SystemExit("The Grok-Sonnet workbook does not match the fixed sample.")

    metadata = json.loads(MANIFEST_JSON.read_text(encoding="utf-8"))
    return delivered, pair, metadata, fingerprint


def state_dir(fingerprint: str) -> Path:
    return Path("out_verify") / (
        f"glm53flash_cascade_sync_{PROMPT_SHA256[:8]}_{fingerprint[:8]}"
    )


def model_request(row) -> dict:
    return {
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": user_msg(str(row.segment_text), str(row.judged_text)),
            },
        ],
        "max_completion_tokens": MAX_COMPLETION_TOKENS,
        "temperature": 0,
        "reasoning_effort": REASONING_EFFORT,
        "seed": SEED,
        "response_format": {
            "type": "json_schema",
            "json_schema": JUDGE_SCHEMA,
        },
        "external_reference": custom_id(str(row.rule_id)),
    }


def payload_bytes(requests: list[dict]) -> bytes:
    return json.dumps(
        {"requests": requests}, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")


def build_batches(frame: pd.DataFrame) -> list[dict]:
    batches: list[dict] = []
    current: list[dict] = []
    # Exact compact-JSON byte accounting without re-encoding the growing batch
    # after every appended row.
    envelope_bytes = len(b'{"requests":[') + len(b"]}")
    current_bytes = envelope_bytes
    for row in frame.itertuples(index=False):
        request = model_request(row)
        request_bytes = len(
            json.dumps(
                request, ensure_ascii=False, separators=(",", ":")
            ).encode("utf-8")
        )
        candidate_bytes = current_bytes + request_bytes + (1 if current else 0)
        if current and candidate_bytes > MAX_BATCH_BYTES:
            raw = payload_bytes(current)
            batches.append(
                {
                    "requests": current,
                    "payload_bytes": len(raw),
                    "payload_sha256": hashlib.sha256(raw).hexdigest(),
                }
            )
            current = [request]
            current_bytes = envelope_bytes + request_bytes
        else:
            current.append(request)
            current_bytes = candidate_bytes
        if current_bytes > MAX_BATCH_BYTES:
            raise SystemExit(
                f"One request exceeds the safe batch size: {row.rule_id}"
            )
    if current:
        raw = payload_bytes(current)
        batches.append(
            {
                "requests": current,
                "payload_bytes": len(raw),
                "payload_sha256": hashlib.sha256(raw).hexdigest(),
            }
        )
    return batches


def state_payload(frame: pd.DataFrame, fingerprint: str, batches: list[dict]) -> dict:
    return {
        "execution_mode": "synchronous_resumable",
        "model": MODEL,
        "prompt_sha256": PROMPT_SHA256,
        "schema_sha256": SCHEMA_SHA256,
        "sample_sha256": fingerprint,
        "rows": len(frame),
        "strata": frame["stratum"].value_counts().to_dict(),
        "manifest": str(MANIFEST_XLSX),
        "pair_workbook": str(PAIR_XLSX),
        "max_completion_tokens": MAX_COMPLETION_TOKENS,
        "reasoning_effort": REASONING_EFFORT,
        "temperature": 0,
        "seed": SEED,
        "max_batch_bytes": MAX_BATCH_BYTES,
        "batches": [
            {
                "index": index,
                "rows": len(batch["requests"]),
                "payload_bytes": batch["payload_bytes"],
                "payload_sha256": batch["payload_sha256"],
                "custom_ids_sha256": hashlib.sha256(
                    "\n".join(
                        request["external_reference"]
                        for request in batch["requests"]
                    ).encode("utf-8")
                ).hexdigest(),
            }
            for index, batch in enumerate(batches)
        ],
    }


def ensure_state(
    frame: pd.DataFrame, fingerprint: str, batches: list[dict], create: bool
) -> Path:
    directory = state_dir(fingerprint)
    path = directory / "state.json"
    expected = state_payload(frame, fingerprint, batches)
    if path.exists():
        existing = json.loads(path.read_text(encoding="utf-8"))
        if existing != expected:
            raise SystemExit(
                f"State fingerprint mismatch in {path}; refusing to mix runs."
            )
    elif create:
        directory.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(expected, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    return directory


def current_wrangler_oauth_token() -> str:
    """Return an unexpired local Wrangler OAuth token without logging it."""
    config = Path.home() / ".wrangler" / "config" / "default.toml"
    if not config.exists():
        return ""
    try:
        payload = tomllib.loads(config.read_text(encoding="utf-8"))
        token = str(payload.get("oauth_token") or "").strip()
        expiration = str(payload.get("expiration_time") or "").strip()
        scopes = {str(scope) for scope in (payload.get("scopes") or [])}
        expires_at = datetime.fromisoformat(expiration.replace("Z", "+00:00"))
        if token and expires_at > datetime.now(timezone.utc) and "ai:write" in scopes:
            return token
    except (OSError, ValueError, tomllib.TOMLDecodeError):
        return ""
    return ""


def credentials() -> tuple[str, str]:
    account = (os.environ.get("CLOUDFLARE_ACCOUNT_ID") or "").strip()
    # Prefer a current Wrangler OAuth session so a fresh ``wrangler login`` can
    # replace a stale API-token environment variable without exposing secrets.
    token = current_wrangler_oauth_token() or (
        os.environ.get("CLOUDFLARE_API_TOKEN") or ""
    ).strip()
    if not account or not token:
        raise SystemExit(
            "CLOUDFLARE_ACCOUNT_ID and a valid API token or Wrangler login "
            "are required."
        )
    return account, token


def endpoint(account: str, queued: bool) -> str:
    base = f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{MODEL}"
    return base + ("?" + urlencode({"queueRequest": "true"}) if queued else "")


def api_post(url: str, token: str, body: dict, timeout: int = 300) -> dict:
    request = Request(
        url,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:1500]
        raise RuntimeError(f"Cloudflare HTTP {exc.code}: {detail}") from exc
    except URLError as exc:
        raise RuntimeError(f"Cloudflare connection failed: {exc.reason}") from exc
    if payload.get("success") is False:
        raise RuntimeError(
            "Cloudflare API error: "
            + json.dumps(payload.get("errors") or payload, ensure_ascii=False)[:1500]
        )
    return payload


def parse_audit_text(text: str) -> dict:
    """Parse the fixed audit schema, tolerating unescaped reason quotes."""
    try:
        return parse_json_reply(text)
    except Exception as original_error:
        fields: dict = {}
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
        if {"structure_ok", "semantic_ok", "verdict"}.issubset(fields):
            fields.setdefault("issues", [])
            fields.setdefault("reason", "")
            fields.setdefault("confidence", "")
            fields["_recovered_from_malformed_json"] = True
            return fields
        raise original_error


def extract_model_answer(model_result) -> dict:
    """Normalize raw Workers AI synchronous or batch response shapes."""
    value = model_result
    if isinstance(value, dict) and "result" in value and len(value) == 1:
        value = value["result"]
    if isinstance(value, dict) and "response" in value:
        value = value["response"]
    if isinstance(value, dict) and "choices" in value:
        choices = value.get("choices") or []
        if not choices:
            raise ValueError("empty choices")
        message = choices[0].get("message") or {}
        value = message.get("content") or message.get("reasoning_content") or ""
    if isinstance(value, dict):
        parsed = value
    elif isinstance(value, str):
        parsed = parse_audit_text(value)
    else:
        raise ValueError(f"unsupported response type: {type(value).__name__}")
    return parsed


def strict_bool(value, key: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.lower() in {"true", "false"}:
        return value.lower() == "true"
    raise ValueError(f"{key} is not boolean")


def normalize_judgment(raw) -> dict:
    parsed = extract_model_answer(raw)
    structure_ok = strict_bool(parsed.get("structure_ok"), "structure_ok")
    semantic_ok = strict_bool(parsed.get("semantic_ok"), "semantic_ok")
    computed = "ok" if structure_ok and semantic_ok else "not_ok"
    declared = str(parsed.get("verdict", "")).strip().lower()
    verdict = declared if declared in {"ok", "not_ok"} else computed
    if verdict == "ok" and computed == "not_ok":
        verdict = "not_ok"
    issues = parsed.get("issues") or []
    if not isinstance(issues, list):
        issues = [str(issues)]
    confidence = str(parsed.get("confidence", "")).strip().lower()
    if confidence not in {"high", "medium", "low"}:
        confidence = ""
    return {
        "structure_ok": structure_ok,
        "semantic_ok": semantic_ok,
        "verdict": verdict,
        "issues": [str(value) for value in issues],
        "reason": str(parsed.get("reason", "")),
        "confidence": confidence,
    }


def dry_run(frame: pd.DataFrame, pair: pd.DataFrame, fingerprint: str) -> None:
    batches = build_batches(frame)
    duplicate_ids = len(frame) - len(
        {custom_id(str(value)) for value in frame["rule_id"]}
    )
    source_chars = int(frame["segment_text"].astype(str).str.len().sum())
    rule_chars = int(frame["judged_text"].astype(str).str.len().sum())
    prompt_chars = len(SYSTEM_PROMPT) * len(frame)
    user_wrapper_chars = sum(
        len(user_msg(str(row.segment_text), str(row.judged_text)))
        for row in frame.itertuples(index=False)
    )
    estimated_input_tokens = (prompt_chars + user_wrapper_chars) / 4
    estimated_input_cost = estimated_input_tokens / 1_000_000 * 0.15
    max_output_cost = len(frame) * MAX_COMPLETION_TOKENS / 1_000_000 * 0.50

    print(f"[dry-run] model={MODEL}")
    print(f"[dry-run] prompt_sha256={PROMPT_SHA256}")
    print(f"[dry-run] schema_sha256={SCHEMA_SHA256}")
    print(f"[dry-run] sample_sha256={fingerprint}")
    print(
        f"[dry-run] delivered rows={len(frame)}, "
        f"strata={frame['stratum'].value_counts().to_dict()}"
    )
    print(
        f"[dry-run] unique rule_id={frame['rule_id'].nunique()}, "
        f"duplicate custom_id={duplicate_ids}, pair rows={len(pair)}"
    )
    print(f"[dry-run] source characters={source_chars:,}, rule characters={rule_chars:,}")
    print("[dry-run] execution mode=synchronous, concurrent, resumable JSONL cache")
    print(
        f"[dry-run] payload-equivalent chunks={len(batches)}, rows="
        f"{[len(batch['requests']) for batch in batches]} (size audit only; "
        "the model does not support Cloudflare's async queue)"
    )
    print(
        f"[dry-run] rough input estimate={estimated_input_tokens:,.0f} tokens, "
        f"about ${estimated_input_cost:.2f} at $0.15/M"
    )
    print(
        f"[dry-run] output ceiling={len(frame) * MAX_COMPLETION_TOKENS:,} tokens, "
        f"${max_output_cost:.2f}; actual short judgments should be well below it"
    )
    print("[dry-run] no API call was made")


def smoke(frame: pd.DataFrame) -> None:
    account, token = credentials()
    row = next(frame.itertuples(index=False))
    request_body = model_request(row)
    request_body.pop("external_reference")
    payload = api_post(endpoint(account, queued=False), token, request_body)
    raw = payload.get("result", payload)
    judgment = normalize_judgment(raw)
    usage = raw.get("usage", {}) if isinstance(raw, dict) else {}
    print(f"[smoke] model={MODEL}, rule_id={row.rule_id}")
    print(f"[smoke] judgment={json.dumps(judgment, ensure_ascii=False)}")
    if usage:
        print(f"[smoke] usage={json.dumps(usage, ensure_ascii=False)}")


def load_submissions(directory: Path) -> dict:
    path = directory / "submissions.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def save_submissions(directory: Path, submissions: dict) -> None:
    (directory / "submissions.json").write_text(
        json.dumps(submissions, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def submit(frame: pd.DataFrame, fingerprint: str) -> None:
    batches = build_batches(frame)
    directory = ensure_state(frame, fingerprint, batches, create=True)
    submissions = load_submissions(directory)
    account, token = credentials()
    for index, batch in enumerate(batches):
        key = str(index)
        if key in submissions:
            print(
                f"[submit] batch {index} already submitted: "
                f"{submissions[key]['request_id']}"
            )
            continue
        payload = api_post(
            endpoint(account, queued=True),
            token,
            {"requests": batch["requests"]},
        )
        result = payload.get("result") or {}
        request_id = str(result.get("request_id") or "").strip()
        if not request_id:
            raise SystemExit(
                f"Cloudflare did not return request_id for batch {index}: {payload}"
            )
        submissions[key] = {
            "request_id": request_id,
            "submitted_at": utc_now(),
            "rows": len(batch["requests"]),
            "payload_sha256": batch["payload_sha256"],
        }
        save_submissions(directory, submissions)
        print(
            f"[submit] batch {index}: request_id={request_id}, "
            f"rows={len(batch['requests'])}, bytes={batch['payload_bytes']:,}"
        )
    print(f"[submit] state={directory}")


def retrieve_batches(
    frame: pd.DataFrame, fingerprint: str, save_raw: bool
) -> tuple[Path, list[dict]]:
    batches = build_batches(frame)
    directory = ensure_state(frame, fingerprint, batches, create=False)
    submissions = load_submissions(directory)
    if len(submissions) != len(batches):
        raise SystemExit(
            f"Only {len(submissions)}/{len(batches)} batches are submitted; "
            "run --action submit."
        )
    account, token = credentials()
    records = []
    raw_dir = directory / "raw"
    if save_raw:
        raw_dir.mkdir(parents=True, exist_ok=True)
    for index in range(len(batches)):
        submission = submissions[str(index)]
        payload = api_post(
            endpoint(account, queued=True),
            token,
            {"request_id": submission["request_id"]},
        )
        result = payload.get("result") or {}
        status = str(result.get("status") or "").lower()
        responses = result.get("responses")
        if responses is not None:
            status = "ended"
        elif not status:
            status = "unknown"
        record = {
            "index": index,
            "request_id": submission["request_id"],
            "status": status,
            "responses": len(responses) if isinstance(responses, list) else 0,
            "usage": result.get("usage") or {},
            "payload": payload,
        }
        records.append(record)
        if save_raw:
            (raw_dir / f"batch_{index:02d}.json").write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        print(
            f"[status] batch {index}: status={status}, "
            f"responses={record['responses']}/{submission['rows']}"
        )
    status_payload = [
        {key: value for key, value in record.items() if key != "payload"}
        for record in records
    ]
    (directory / "last_status.json").write_text(
        json.dumps(status_payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return directory, records


def batch_status_unsupported(frame: pd.DataFrame, fingerprint: str) -> None:
    retrieve_batches(frame, fingerprint, save_raw=False)


def batch_collect_unsupported(
    frame: pd.DataFrame, pair: pd.DataFrame, metadata: dict, fingerprint: str
) -> None:
    directory, records = retrieve_batches(frame, fingerprint, save_raw=True)
    unfinished = [record for record in records if record["status"] != "ended"]
    if unfinished:
        raise SystemExit(
            f"{len(unfinished)} batch(es) are not finished; run --action status later."
        )

    parsed_by_custom_id: dict[str, dict] = {}
    result_lines = []
    request_batches = build_batches(frame)
    for record in records:
        responses = (record["payload"].get("result") or {}).get("responses") or []
        for entry in responses:
            reference = str(entry.get("external_reference") or "")
            if not reference:
                entry_id = entry.get("id")
                batch_requests = request_batches[record["index"]]["requests"]
                try:
                    reference = batch_requests[int(entry_id)]["external_reference"]
                except (IndexError, TypeError, ValueError):
                    reference = f"missing_reference_{record['index']}_{entry_id}"
            try:
                if entry.get("success") is False:
                    raise ValueError(
                        json.dumps(entry.get("errors") or entry, ensure_ascii=False)[:500]
                    )
                judgment = normalize_judgment(entry.get("result"))
                result = {"_parse_ok": True, **judgment}
            except Exception as exc:
                result = {
                    "_parse_ok": False,
                    "_error": f"parse: {exc}",
                    "_raw": json.dumps(entry, ensure_ascii=False)[:1000],
                }
            if reference in parsed_by_custom_id:
                raise SystemExit(f"Duplicate response reference: {reference}")
            parsed_by_custom_id[reference] = result
            result_lines.append(
                json.dumps(
                    {"custom_id": reference, "result": result}, ensure_ascii=False
                )
            )

    (directory / "results.jsonl").write_text(
        "\n".join(result_lines) + "\n", encoding="utf-8"
    )
    if len(parsed_by_custom_id) != EXPECTED_TOTAL:
        raise SystemExit(
            f"Cloudflare returned {len(parsed_by_custom_id)} unique entries; "
            f"expected {EXPECTED_TOTAL}. Results were saved, workbook was not written."
        )

    glm_rows = []
    for row in frame.itertuples(index=False):
        result = parsed_by_custom_id.get(custom_id(str(row.rule_id)), {})
        if result.get("_parse_ok"):
            glm_rows.append(
                {
                    "rule_id": str(row.rule_id),
                    "glm53flash_verdict": result["verdict"],
                    "glm53flash_structure_ok": result["structure_ok"],
                    "glm53flash_semantic_ok": result["semantic_ok"],
                    "glm53flash_issues": "; ".join(result["issues"]),
                    "glm53flash_reason": result["reason"],
                    "glm53flash_confidence": result["confidence"],
                    "glm53flash_status": "done",
                }
            )
        else:
            glm_rows.append(
                {
                    "rule_id": str(row.rule_id),
                    "glm53flash_verdict": "parse_error",
                    "glm53flash_structure_ok": "",
                    "glm53flash_semantic_ok": "",
                    "glm53flash_issues": "",
                    "glm53flash_reason": str(result.get("_error", "missing"))[:500],
                    "glm53flash_confidence": "",
                    "glm53flash_status": "error",
                }
            )

    out = pair.merge(pd.DataFrame(glm_rows), on="rule_id", how="left", validate="one_to_one")
    verdict_columns = [
        "grok420nr_verdict",
        "sonnet46_verdict",
        "glm53flash_verdict",
    ]
    out["not_ok_votes"] = out[verdict_columns].eq("not_ok").sum(axis=1)
    out["valid_judge_votes"] = out[verdict_columns].isin(["ok", "not_ok"]).sum(axis=1)
    out["three_judges_agree"] = (
        out["valid_judge_votes"].eq(3)
        & out[verdict_columns].nunique(axis=1).eq(1)
    )

    def triple_label(row) -> str:
        values = [str(row[column]) for column in verdict_columns]
        if any(value not in {"ok", "not_ok"} for value in values):
            return "parse_error"
        if values == ["ok", "ok", "ok"]:
            return "all_ok"
        if values == ["not_ok", "not_ok", "not_ok"]:
            return "all_not_ok"
        if values.count("not_ok") == 1:
            name = ("grok", "sonnet", "glm")[values.index("not_ok")]
            return f"{name}_only_not_ok"
        name = ("grok", "sonnet", "glm")[values.index("ok")]
        return f"{name}_only_ok"

    out["judge_triple"] = out.apply(triple_label, axis=1)
    out.to_excel(OUTPUT_XLSX, index=False, engine="openpyxl")
    disagreements = out[~out["three_judges_agree"]].copy()
    disagreements.to_excel(DISAGREEMENTS_XLSX, index=False, engine="openpyxl")

    print(f"[collect] saved {OUTPUT_XLSX}")
    print(f"[collect] saved {DISAGREEMENTS_XLSX}")
    print("\n[collect] three-judge pattern:")
    print(out["judge_triple"].value_counts(dropna=False).to_string())

    valid = out[out["valid_judge_votes"].eq(3)].copy()
    print("\n[collect] pairwise raw agreement:")
    pairs = [
        ("Grok-Sonnet", "grok420nr_verdict", "sonnet46_verdict"),
        ("Grok-GLM", "grok420nr_verdict", "glm53flash_verdict"),
        ("Sonnet-GLM", "sonnet46_verdict", "glm53flash_verdict"),
    ]
    for label, left, right in pairs:
        agreement = valid[left].eq(valid[right]).mean()
        print(f"  {label}: {agreement * 100:.1f}% (N={len(valid)})")

    population = metadata.get("population_strata", {})
    glm_rates = (
        valid.assign(not_ok=valid["glm53flash_verdict"].eq("not_ok").astype(int))
        .groupby("stratum")["not_ok"]
        .mean()
    )
    strata = [name for name in EXPECTED_SAMPLE if name in glm_rates]
    if strata and all(name in population for name in strata):
        denominator = sum(population[name] for name in strata)
        numerator = sum(glm_rates[name] * population[name] for name in strata)
        print(
            f"[collect] weighted GLM not_ok on delivered population: "
            f"{numerator / denominator * 100:.1f}% (N={denominator})"
        )


def sync_cache_path(directory: Path) -> Path:
    return directory / "sync_results.jsonl"


def load_sync_cache(directory: Path) -> tuple[dict[str, dict], dict[str, dict]]:
    successes: dict[str, dict] = {}
    errors: dict[str, dict] = {}
    path = sync_cache_path(directory)
    if not path.exists():
        return successes, errors
    with path.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
                rule_id = str(record["rule_id"])
                result = record["result"]
            except (json.JSONDecodeError, KeyError, TypeError) as exc:
                raise SystemExit(
                    f"Malformed cache line {line_number} in {path}: {exc}"
                ) from exc
            if result.get("_parse_ok"):
                successes[rule_id] = result
                errors.pop(rule_id, None)
            elif rule_id not in successes:
                errors[rule_id] = result
    return successes, errors


def call_sync_judge(account: str, token: str, row) -> dict:
    body = model_request(row)
    body.pop("external_reference")
    payload = api_post(endpoint(account, queued=False), token, body)
    raw = payload.get("result", payload)
    judgment = normalize_judgment(raw)
    usage = raw.get("usage") if isinstance(raw, dict) else {}
    return {"_parse_ok": True, **judgment, "_usage": usage or {}}


def run_sync(
    frame: pd.DataFrame,
    fingerprint: str,
    concurrency: int,
    limit: int | None,
) -> bool:
    batches = build_batches(frame)
    directory = ensure_state(frame, fingerprint, batches, create=True)
    successes, _ = load_sync_cache(directory)
    target = frame.head(limit).copy() if limit else frame
    todo = [
        row
        for row in target.itertuples(index=False)
        if str(row.rule_id) not in successes
    ]
    print(
        f"[run] model={MODEL}, target={len(target)}, cache={len(successes)}, "
        f"todo={len(todo)}, concurrency={concurrency}"
    )
    if not todo:
        print("[run] target rows already exist in the cache; no paid call was made.")
        return len(successes) == EXPECTED_TOTAL

    account, token = credentials()
    cache_path = sync_cache_path(directory)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    started = time.time()
    completed_now = 0
    errors_now = 0
    prompt_tokens_now = 0
    completion_tokens_now = 0

    def work(row):
        rule_id = str(row.rule_id)
        last_error = ""
        for attempt in range(7):
            try:
                return rule_id, call_sync_judge(account, token, row)
            except Exception as exc:
                last_error = f"{type(exc).__name__}: {exc}"[:1200]
                lowered = last_error.lower()
                transient = any(
                    marker in lowered
                    for marker in (
                        "429",
                        "rate",
                        "500",
                        "502",
                        "503",
                        "timeout",
                        "capacity",
                        "connection",
                        "json mode couldn't be met",
                    )
                )
                # Give a malformed structured response one immediate retry, but
                # never loop on authentication/permission or other hard errors.
                parse_retry = isinstance(exc, (ValueError, json.JSONDecodeError))
                if transient or (parse_retry and attempt < 1):
                    time.sleep(min(60.0, 2.0 * (2**attempt)) + random.uniform(0, 2))
                    continue
                break
        return rule_id, {"_parse_ok": False, "_error": last_error or "unknown"}

    with cache_path.open("a", encoding="utf-8") as handle:
        with ThreadPoolExecutor(max_workers=concurrency) as executor:
            futures = {executor.submit(work, row): row for row in todo}
            for future in as_completed(futures):
                rule_id, result = future.result()
                handle.write(
                    json.dumps(
                        {
                            "rule_id": rule_id,
                            "attempted_at": utc_now(),
                            "result": result,
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
                handle.flush()
                completed_now += 1
                if result.get("_parse_ok"):
                    successes[rule_id] = result
                    usage = result.get("_usage") or {}
                    prompt_tokens_now += int(usage.get("prompt_tokens") or 0)
                    completion_tokens_now += int(usage.get("completion_tokens") or 0)
                else:
                    errors_now += 1
                if completed_now % 10 == 0 or completed_now == len(todo):
                    elapsed = max(time.time() - started, 0.001)
                    rate = completed_now / elapsed
                    remaining = (len(todo) - completed_now) / max(rate, 1e-6)
                    print(
                        f"[run] {completed_now}/{len(todo)} this run, "
                        f"success_total={len(successes)}/{EXPECTED_TOTAL}, "
                        f"errors_now={errors_now}, {rate:.2f} rows/s, "
                        f"ETA={remaining / 60:.1f} min",
                        flush=True,
                    )

    print(
        f"[run] new usage: prompt={prompt_tokens_now:,}, "
        f"completion={completion_tokens_now:,} tokens"
    )
    print(f"[run] cache={cache_path}")
    if errors_now:
        print(
            f"[run] {errors_now} rows failed in this pass; rerun the same command "
            "to retry only unsuccessful rows."
        )
    return len(successes) == EXPECTED_TOTAL


def status_sync(frame: pd.DataFrame, fingerprint: str) -> None:
    batches = build_batches(frame)
    directory = ensure_state(frame, fingerprint, batches, create=False)
    successes, errors = load_sync_cache(directory)
    print(f"[status] state={directory}")
    print(
        f"[status] successful={len(successes)}/{EXPECTED_TOTAL}, "
        f"latest_failed={len(errors)}, remaining={EXPECTED_TOTAL - len(successes)}"
    )
    prompt_tokens = sum(
        int((result.get("_usage") or {}).get("prompt_tokens") or 0)
        for result in successes.values()
    )
    completion_tokens = sum(
        int((result.get("_usage") or {}).get("completion_tokens") or 0)
        for result in successes.values()
    )
    if prompt_tokens or completion_tokens:
        input_cost = prompt_tokens / 1_000_000 * 0.15
        output_cost = completion_tokens / 1_000_000 * 0.50
        print(
            f"[status] cached usage: prompt={prompt_tokens:,}, "
            f"completion={completion_tokens:,}; estimated model cost="
            f"${input_cost + output_cost:.2f}"
        )


def collect_sync(
    frame: pd.DataFrame, pair: pd.DataFrame, metadata: dict, fingerprint: str
) -> None:
    batches = build_batches(frame)
    directory = ensure_state(frame, fingerprint, batches, create=False)
    successes, errors = load_sync_cache(directory)
    if len(successes) != EXPECTED_TOTAL:
        raise SystemExit(
            f"Only {len(successes)}/{EXPECTED_TOTAL} rows are complete "
            f"({len(errors)} latest errors); run --action run first."
        )

    glm_rows = []
    for row in frame.itertuples(index=False):
        result = successes[str(row.rule_id)]
        glm_rows.append(
            {
                "rule_id": str(row.rule_id),
                "glm53flash_verdict": result["verdict"],
                "glm53flash_structure_ok": result["structure_ok"],
                "glm53flash_semantic_ok": result["semantic_ok"],
                "glm53flash_issues": "; ".join(result["issues"]),
                "glm53flash_reason": result["reason"],
                "glm53flash_confidence": result["confidence"],
                "glm53flash_status": "done",
            }
        )

    out = pair.merge(
        pd.DataFrame(glm_rows), on="rule_id", how="left", validate="one_to_one"
    )
    verdict_columns = [
        "grok420nr_verdict",
        "sonnet46_verdict",
        "glm53flash_verdict",
    ]
    out["not_ok_votes"] = out[verdict_columns].eq("not_ok").sum(axis=1)
    out["valid_judge_votes"] = out[verdict_columns].isin(["ok", "not_ok"]).sum(axis=1)
    out["three_judges_agree"] = (
        out["valid_judge_votes"].eq(3)
        & out[verdict_columns].nunique(axis=1).eq(1)
    )

    def triple_label(row) -> str:
        values = [str(row[column]) for column in verdict_columns]
        if any(value not in {"ok", "not_ok"} for value in values):
            return "parse_error"
        if values == ["ok", "ok", "ok"]:
            return "all_ok"
        if values == ["not_ok", "not_ok", "not_ok"]:
            return "all_not_ok"
        if values.count("not_ok") == 1:
            name = ("grok", "sonnet", "glm")[values.index("not_ok")]
            return f"{name}_only_not_ok"
        name = ("grok", "sonnet", "glm")[values.index("ok")]
        return f"{name}_only_ok"

    out["judge_triple"] = out.apply(triple_label, axis=1)
    out.to_excel(OUTPUT_XLSX, index=False, engine="openpyxl")
    disagreements = out[~out["three_judges_agree"]].copy()
    disagreements.to_excel(DISAGREEMENTS_XLSX, index=False, engine="openpyxl")

    print(f"[collect] saved {OUTPUT_XLSX}")
    print(f"[collect] saved {DISAGREEMENTS_XLSX}")
    print("\n[collect] three-judge pattern:")
    print(out["judge_triple"].value_counts(dropna=False).to_string())

    valid = out[out["valid_judge_votes"].eq(3)].copy()
    print("\n[collect] pairwise raw agreement:")
    pairs = [
        ("Grok-Sonnet", "grok420nr_verdict", "sonnet46_verdict"),
        ("Grok-GLM", "grok420nr_verdict", "glm53flash_verdict"),
        ("Sonnet-GLM", "sonnet46_verdict", "glm53flash_verdict"),
    ]
    for label, left, right in pairs:
        agreement = valid[left].eq(valid[right]).mean()
        print(f"  {label}: {agreement * 100:.1f}% (N={len(valid)})")

    population = metadata.get("population_strata", {})
    glm_rates = (
        valid.assign(not_ok=valid["glm53flash_verdict"].eq("not_ok").astype(int))
        .groupby("stratum")["not_ok"]
        .mean()
    )
    strata = [name for name in EXPECTED_SAMPLE if name in glm_rates]
    if strata and all(name in population for name in strata):
        denominator = sum(population[name] for name in strata)
        numerator = sum(glm_rates[name] * population[name] for name in strata)
        print(
            f"[collect] weighted GLM not_ok on delivered population: "
            f"{numerator / denominator * 100:.1f}% (N={denominator})"
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--action",
        choices=("dry-run", "smoke", "run", "status", "collect"),
        default="dry-run",
    )
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Run only the first N delivered rows (smoke/pilot use).",
    )
    args = parser.parse_args()

    if args.concurrency < 1 or args.concurrency > 16:
        raise SystemExit("--concurrency must be between 1 and 16.")
    if args.limit is not None and args.limit < 1:
        raise SystemExit("--limit must be positive.")

    frame, pair, metadata, fingerprint = load_inputs()
    if args.action == "dry-run":
        dry_run(frame, pair, fingerprint)
    elif args.action == "smoke":
        smoke(frame)
    elif args.action == "run":
        complete = run_sync(frame, fingerprint, args.concurrency, args.limit)
        if complete and args.limit is None:
            collect_sync(frame, pair, metadata, fingerprint)
    elif args.action == "status":
        status_sync(frame, fingerprint)
    elif args.action == "collect":
        collect_sync(frame, pair, metadata, fingerprint)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Interrupted; successful cached rows remain resumable.", file=sys.stderr)
        raise SystemExit(130)
