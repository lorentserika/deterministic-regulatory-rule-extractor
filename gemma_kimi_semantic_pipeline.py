"""Gemma semantic triage followed by Kimi correction proposals."""

from __future__ import annotations

import argparse
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from threading import Lock
from urllib.request import Request, urlopen

import pandas as pd
from openai import OpenAI

from verify_extractor_with_grok420nr import (
    _cell_text, _is_ordered_subsequence, _span_tokens, load_rows,
    local_span_precheck, parse_json_reply,
)


GEMMA = "@cf/google/gemma-4-26b-a4b-it"
KIMI_CF = "@cf/moonshotai/kimi-k2.7-code"
KIMI_MOONSHOT = "kimi-k3"
JUDGE_SCHEMA_VERSION = "2.0"
ISSUES = (
    "non_normative_source, wrong_modal_force, condition_action_swap, "
    "wrong_span_boundary, fragment_incomplete, duplicated_condition, "
    "meta_document_noise, hallucinated_content, action_truncated, other"
)
ISSUE_TAGS = [item.strip() for item in ISSUES.split(",")]
COMPONENT_ISSUE_TAGS = [
    "agent_wrong_span", "agent_missing", "agent_hallucinated",
    "condition_wrong_span", "condition_missing", "condition_hallucinated",
    "action_wrong_span", "action_hallucinated", "action_truncated",
    "modal_type_wrong", "other",
]

GEMMA_TOOL = {
    "type": "function",
    "function": {
        "name": "submit_judgment",
        "description": "Return the semantic audit result for this extracted rule.",
        "parameters": {
            "type": "object",
            "properties": {
                "source_normative": {
                    "type": "string", "enum": ["yes", "no", "uncertain"]
                },
                "normativity_reason": {"type": "string"},
                "verdict": {"type": "string", "enum": ["ok", "not_ok"]},
                "issues": {"type": "array", "items": {"type": "string"}},
                "reason": {"type": "string"},
                "component_ok": {
                    "type": "object",
                    "properties": {
                        "agent": {"type": "boolean"},
                        "condition": {"type": "boolean"},
                        "action": {"type": "boolean"},
                        "modal_type": {"type": "boolean"},
                    },
                    "required": ["agent", "condition", "action", "modal_type"],
                },
                "component_issues": {"type": "array", "items": {"type": "string"}},
                "confidence": {
                    "type": "string", "enum": ["high", "medium", "low"]
                },
            },
            "required": [
                "source_normative", "normativity_reason", "verdict",
                "issues", "reason", "component_ok",
                "component_issues", "confidence",
            ],
        },
    },
}

GEMMA_PROMPT = f"""You are the first semantic judge of a deterministic rule extractor.
Compare SOURCE, RULE and COMPONENTS. Decide whether the source actually expresses
a norm and whether the rule preserves its meaning. Decide SOURCE_NORMATIVE first,
independently from extraction quality. An IF/THEN form alone is not a norm: a
descriptive prediction or causal relation is non-normative. A legal instrument
that requires or exempts an addressee is normative even when reported indirectly.
Check agent, condition, action and modal_type separately. IF/THEN reordering and
grammatical normalization are allowed. Do not require ELSE. A constitutive rule
may be a bare definition.
Use only these issue tags: {ISSUES}.
Use non_normative_source if and only if SOURCE_NORMATIVE=no. If uncertain, use
SOURCE_NORMATIVE=uncertain, VERDICT=not_ok and another applicable issue.
Return exactly these ten lines and nothing else. Do not use JSON, Markdown or
code fences. Keep REASON to one short sentence and use no newline inside it:
SOURCE_NORMATIVE=yes|no|uncertain
NORMATIVITY_REASON=one short sentence about the source only
VERDICT=ok|not_ok
ISSUES=comma_separated_issue_tags_or_none
REASON=one short sentence
AGENT=ok|bad
CONDITION=ok|bad
ACTION=ok|bad
MODAL_TYPE=ok|bad
CONFIDENCE=high|medium|low"""

KIMI_PROMPT = f"""You propose a conservative correction for a deterministic rule.
Use SOURCE as the only authority. Never invent text, numbers, dates, citations or
ELSE branches. Preserve the source's normative force. Correct only fields that are
wrong; if no safe correction exists, set corrected_rule_text to null.
Return JSON only:
{{"corrected_rule_text":null,"corrected_agent":null,
"corrected_condition":null,"corrected_action":null,
"corrected_modal_type":null,"reason":"short sentence"}}
Allowed modal types: obligation, prohibition, permission, recommendation,
exemption, explicit_conditional, constitutive."""

KIMI_JUDGE_PROMPT = f"""You are an independent semantic judge of a deterministic,
extractive rule extractor. Compare SOURCE, RULE and COMPONENTS. Decide whether the
source expresses a norm before deciding whether RULE preserves its meaning. A norm may
express an obligation, prohibition, permission, recommendation, exemption,
conditional legal consequence, or constitutive relation. An IF/THEN form alone is
not normative: predictions, causal relations and interface behavior remain
descriptive. A statute, regulation or order that requires, permits, prohibits or
exempts an addressee is normative even when the sentence reports that legal norm
indirectly. Descriptive, navigational, organizational, or purely informational
text is not normative. Check the agent, condition, action and modal_type separately.
IF/THEN reordering and imperative normalization are allowed. Do not require an ELSE
branch. The extractor may only select, reorder and lightly normalize source text;
it must not invent content.

Return source_normative independently as yes, no or uncertain. Use
non_normative_source if and only if source_normative=no. If source_normative=yes,
never use non_normative_source even when RULE is wrong. If source_normative is
uncertain, set verdict=not_ok and use another applicable issue.

Return JSON only:
{{"source_normative":"yes|no|uncertain",
"normativity_reason":"one short sentence about SOURCE only",
"verdict":"ok|not_ok","issues":[],"reason":"one short sentence about RULE",
"component_ok":{{"agent":true,"condition":true,"action":true,"modal_type":true}},
"component_issues":[],"confidence":"high|medium|low"}}
Use these issue tags where applicable: {ISSUES}."""

KIMI_JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        "source_normative": {
            "type": "string", "enum": ["yes", "no", "uncertain"]
        },
        "normativity_reason": {"type": "string"},
        "verdict": {"type": "string", "enum": ["ok", "not_ok"]},
        "issues": {
            "type": "array", "items": {"type": "string", "enum": ISSUE_TAGS}
        },
        "reason": {"type": "string"},
        "component_ok": {
            "type": "object",
            "properties": {
                "agent": {"type": "boolean"},
                "condition": {"type": "boolean"},
                "action": {"type": "boolean"},
                "modal_type": {"type": "boolean"},
            },
            "required": ["agent", "condition", "action", "modal_type"],
            "additionalProperties": False,
        },
        "component_issues": {
            "type": "array",
            "items": {"type": "string", "enum": COMPONENT_ISSUE_TAGS},
        },
        "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
    },
    "required": [
        "source_normative", "normativity_reason", "verdict", "issues",
        "reason", "component_ok",
        "component_issues", "confidence",
    ],
    "allOf": [
        {
            "if": {
                "properties": {"source_normative": {"const": "no"}},
                "required": ["source_normative"],
            },
            "then": {
                "properties": {
                    "verdict": {"const": "not_ok"},
                    "issues": {"contains": {"const": "non_normative_source"}},
                }
            },
        },
        {
            "if": {
                "properties": {
                    "source_normative": {"enum": ["yes", "uncertain"]}
                },
                "required": ["source_normative"],
            },
            "then": {
                "properties": {
                    "issues": {
                        "not": {"contains": {"const": "non_normative_source"}}
                    }
                }
            },
        },
        {
            "if": {
                "properties": {
                    "component_issues": {
                        "contains": {"const": "condition_missing"}
                    }
                },
                "required": ["component_issues"],
            },
            "then": {
                "properties": {
                    "component_ok": {
                        "properties": {"condition": {"const": False}}
                    }
                }
            },
        },
    ],
    "additionalProperties": False,
}

_POSITIVE_NORM_REASON_RE = re.compile(
    r"\b(?:source|sentence)\s+(?:contains|expresses|states|imposes|presents|"
    r"includes)\s+(?:a\s+|an\s+)?(?:genuine\s+)?(?:norm|normative|"
    r"obligation|permission|prohibition|recommendation|exemption|directive|"
    r"conditional\s+norm|legal\s+requirement|regulatory\s+requirement)",
    re.IGNORECASE,
)
_NEGATIVE_NORM_REASON_RE = re.compile(
    r"\b(?:descriptive|purely\s+informational|factual\s+statement|"
    r"not\s+normative|non[- ]normative|no\s+(?:clear\s+)?norm|"
    r"does\s+not\s+(?:directly\s+)?(?:express|contain|constitute|impose|"
    r"create)\s+(?:a\s+|an\s+|any\s+)?(?:norm|normative|obligation|"
    r"permission|prohibition|requirement))",
    re.IGNORECASE,
)


def normalize_judge_result(result):
    """Normalize judge fields without repairing semantic contradictions."""
    normalized = dict(result)
    normalized["source_normative"] = str(
        normalized.get("source_normative", "")
    ).strip().lower()
    normalized["normativity_reason"] = str(
        normalized.get("normativity_reason", "")
    ).strip()
    normalized["verdict"] = str(normalized.get("verdict", "")).strip().lower()
    normalized["confidence"] = str(
        normalized.get("confidence", "")
    ).strip().lower()
    normalized["issues"] = list(map(str, normalized.get("issues", [])))
    normalized["component_issues"] = list(
        map(str, normalized.get("component_issues", []))
    )
    return normalized


def validate_judge_result(result):
    """Reject malformed or internally contradictory semantic judgments."""
    source_normative = result.get("source_normative")
    if source_normative not in {"yes", "no", "uncertain"}:
        raise ValueError("invalid source_normative")
    if not str(result.get("normativity_reason") or "").strip():
        raise ValueError("missing normativity_reason")
    if result.get("verdict") not in {"ok", "not_ok"}:
        raise ValueError("invalid verdict")
    if result.get("confidence") not in {"high", "medium", "low"}:
        raise ValueError("invalid confidence")

    issues = set(map(str, result.get("issues", [])))
    non_normative = "non_normative_source" in issues
    if source_normative == "no" and not non_normative:
        raise ValueError("source_normative=no requires non_normative_source")
    if source_normative != "no" and non_normative:
        raise ValueError(
            "non_normative_source conflicts with source_normative="
            f"{source_normative}"
        )
    if source_normative in {"no", "uncertain"} and result.get("verdict") != "not_ok":
        raise ValueError(f"source_normative={source_normative} requires not_ok")

    reason = str(result.get("normativity_reason") or "")
    if source_normative == "no" and _POSITIVE_NORM_REASON_RE.search(reason):
        raise ValueError("normativity_reason affirms a norm but source_normative=no")
    if source_normative == "yes" and _NEGATIVE_NORM_REASON_RE.search(reason):
        raise ValueError("normativity_reason denies a norm but source_normative=yes")

    component_ok = result.get("component_ok")
    if not isinstance(component_ok, dict):
        raise ValueError("missing component_ok")
    for key in ("agent", "condition", "action", "modal_type"):
        if not isinstance(component_ok.get(key), bool):
            raise ValueError(f"invalid component_ok.{key}")
    if (result.get("verdict") == "not_ok" and not issues
            and all(component_ok.values())):
        raise ValueError("not_ok has no supporting issue or component error")
    component_issues = set(map(str, result.get("component_issues", [])))
    if "condition_missing" in component_issues and component_ok.get("condition"):
        raise ValueError("condition_missing conflicts with condition_ok=true")
    return result

KIMI_CORRECTION_SCHEMA = {
    "type": "object",
    "properties": {
        "corrected_rule_text": {"type": ["string", "null"]},
        "corrected_agent": {"type": ["string", "null"]},
        "corrected_condition": {"type": ["string", "null"]},
        "corrected_action": {"type": ["string", "null"]},
        "corrected_modal_type": {"type": ["string", "null"]},
        "reason": {"type": "string"},
    },
    "required": [
        "corrected_rule_text", "corrected_agent", "corrected_condition",
        "corrected_action", "corrected_modal_type", "reason",
    ],
    "additionalProperties": False,
}


def _field(value, name, default=None):
    if isinstance(value, dict):
        return value.get(name, default)
    return getattr(value, name, default)


def extract_response_text(response):
    """Extract text from the response shapes used by Workers AI/OpenAI clients."""
    if isinstance(response, str):
        return response.strip()
    for name in ("response", "answer", "text", "output_text"):
        value = _field(response, name)
        if isinstance(value, str) and value.strip():
            return value.strip()

    choices = _field(response, "choices", []) or []
    if choices:
        message = _field(choices[0], "message")
        for name in ("content", "text", "reasoning_content"):
            value = _field(message, name)
            text = _content_parts(value)
            if text:
                return text
        # OpenAI's Pydantic model stores provider-specific Workers AI fields
        # such as reasoning_content in model_extra.
        model_extra = _field(message, "model_extra", {}) or {}
        text = _content_parts(_field(model_extra, "reasoning_content"))
        if text:
            return text

    for name in ("content", "output"):
        text = _content_parts(_field(response, name))
        if text:
            return text
    return ""


def _content_parts(value):
    if isinstance(value, str):
        return value.strip()
    if not isinstance(value, list):
        return ""
    parts = []
    for item in value:
        if isinstance(item, str):
            parts.append(item)
            continue
        text = _field(item, "text")
        if isinstance(text, str):
            parts.append(text)
            continue
        nested = _field(item, "content")
        if nested is not None:
            nested_text = _content_parts(nested)
            if nested_text:
                parts.append(nested_text)
    return "\n".join(part for part in parts if part).strip()


def parse_gemma_reply(raw):
    """Parse Gemma's compact line protocol instead of relying on JSON compliance."""
    fields = {}
    for line in raw.replace("```", "").splitlines():
        # Accept the requested KEY=value protocol and the Markdown-style
        # KEY: value protocol Gemma sometimes emits despite the instruction.
        match = re.match(
            r"^[\s>*#-]*(?:\d+[.)]\s*)?\*{0,2}"
            r"([A-Za-z_]+)\*{0,2}\s*[:=]\s*(.*?)\s*$",
            line,
        )
        if match:
            fields[match.group(1).upper()] = match.group(2).strip().strip("*` ")
    required = (
        "SOURCE_NORMATIVE", "NORMATIVITY_REASON", "VERDICT", "ISSUES",
        "REASON", "AGENT", "CONDITION", "ACTION", "MODAL_TYPE", "CONFIDENCE",
    )
    missing = [key for key in required if not fields.get(key)]
    if missing:
        # Some already-running/older requests may still return the previous
        # JSON schema. Accept a valid JSON result as a compatibility fallback.
        try:
            result = parse_json_reply(raw)
            component_ok = result.get("component_ok", {})
            normalized = {
                "source_normative": str(
                    result.get("source_normative", "")
                ).lower(),
                "normativity_reason": str(
                    result.get("normativity_reason", "")
                ),
                "verdict": str(result["verdict"]).lower(),
                "issues": list(result.get("issues", [])),
                "reason": str(result.get("reason", "")),
                "component_ok": {
                    key: bool(component_ok.get(key))
                    for key in ("agent", "condition", "action", "modal_type")
                },
                "component_issues": list(result.get("component_issues", [])),
                "confidence": str(result.get("confidence", "medium")).lower(),
            }
            if (normalized["verdict"] in {"ok", "not_ok"}
                    and normalized["confidence"] in {"high", "medium", "low"}):
                return normalized
        except Exception:
            pass
        raise ValueError("missing Gemma fields: " + ",".join(missing))
    verdict = fields["VERDICT"].lower()
    if verdict not in {"ok", "not_ok"}:
        raise ValueError("invalid Gemma VERDICT")
    statuses = {key.lower(): fields[key].lower() == "ok"
                for key in ("AGENT", "CONDITION", "ACTION", "MODAL_TYPE")}
    confidence = fields["CONFIDENCE"].lower()
    if confidence not in {"high", "medium", "low"}:
        raise ValueError("invalid Gemma CONFIDENCE")
    issues = [] if fields["ISSUES"].lower() in {"none", ""} else [
        item.strip() for item in fields["ISSUES"].split(",") if item.strip()
    ]
    return {
        "source_normative": fields["SOURCE_NORMATIVE"].lower(),
        "normativity_reason": fields["NORMATIVITY_REASON"],
        "verdict": verdict,
        "issues": issues,
        "reason": fields["REASON"],
        "component_ok": statuses,
        "component_issues": [],
        "confidence": confidence,
    }


def is_kimi_model(model):
    return model in {KIMI_CF, KIMI_MOONSHOT}


def client(model) -> OpenAI:
    if model == KIMI_MOONSHOT:
        token = os.environ.get("MOONSHOT_API_KEY")
        if not token:
            raise SystemExit("MOONSHOT_API_KEY puudub Windowsi keskkonnast")
        return OpenAI(
            api_key=token,
            base_url="https://api.moonshot.ai/v1",
            timeout=75.0,
            max_retries=0,
        )
    account = os.environ.get("CLOUDFLARE_ACCOUNT_ID")
    token = os.environ.get("CLOUDFLARE_API_TOKEN")
    if not account or not token:
        raise SystemExit("CLOUDFLARE_ACCOUNT_ID / CLOUDFLARE_API_TOKEN puudub")
    return OpenAI(
        api_key=token,
        base_url=f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/v1",
        timeout=75.0,
        max_retries=0,
    )


def call_model(api, model, prompt, row):
    judge_request = prompt in {GEMMA_PROMPT, KIMI_JUDGE_PROMPT}
    source = _cell_text(row.source_sentence)
    content = (f"SOURCE:\n<<<{source}>>>\nRULE:\n<<<{_cell_text(row.rule_text)}>>>\n"
               f"AGENT: <<<{_cell_text(row.agent)}>>>\n"
               f"CONDITION: <<<{_cell_text(row.condition)}>>>\n"
               f"ACTION: <<<{_cell_text(row.action)}>>>\n"
               f"MODAL_TYPE: <<<{_cell_text(row.modal_type)}>>>")
    request = dict(
        # Kimi is a thinking model: the proven pilot needed 4000 tokens so the
        # final JSON remained after reasoning. Gemma uses the compact limit.
        model=model,
        max_tokens=4000 if is_kimi_model(model) else 600,
        temperature=1 if model == KIMI_MOONSHOT else 0,
        messages=[{"role": "system", "content": prompt},
                  {"role": "user", "content": content}],
    )
    if model == GEMMA:
        request["tools"] = [GEMMA_TOOL]
        request["tool_choice"] = {
            "type": "function",
            "function": {"name": "submit_judgment"},
        }
    response = api.chat.completions.create(**request)
    message = response.choices[0].message
    tool_calls = getattr(message, "tool_calls", None) or []
    if model == GEMMA and tool_calls:
        arguments = tool_calls[0].function.arguments
        try:
            result = parse_json_reply(arguments)
        except Exception as exc:
            return {
                "_parse_ok": False,
                "_error": f"tool_json_parse: {str(exc)[:300]}",
                "_raw_preview": repr(str(arguments)[:300]),
            }
        if judge_request:
            try:
                result = validate_judge_result(normalize_judge_result(result))
            except ValueError as exc:
                return {
                    "_parse_ok": False,
                    "_error": f"judge_validation: {str(exc)[:300]}",
                    "_raw_preview": repr(str(arguments)[:300]),
                }
            result["_judge_schema_version"] = JUDGE_SCHEMA_VERSION
        result["_parse_ok"] = True
        return result
    raw = extract_response_text(response)
    try:
        result = parse_gemma_reply(raw) if model == GEMMA else parse_json_reply(raw)
        if judge_request:
            result = validate_judge_result(normalize_judge_result(result))
            result["_judge_schema_version"] = JUDGE_SCHEMA_VERSION
    except Exception as exc:
        # A formatting failure is a usable triage outcome: Kimi can review the
        # original row later. Retrying the same non-JSON text wastes most of the
        # run time and does not improve the evidence.
        return {
            "_parse_ok": False,
            "_error": f"format_parse: {str(exc)[:300]}",
            "_raw_preview": repr(raw[:300]),
        }
    result["_parse_ok"] = True
    return result


def run_stage(
    rows, model, prompt, cache_path, concurrency, required_schema_version=None,
):
    cached = {}
    if cache_path.exists():
        for line in cache_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                item = json.loads(line)
                result = item.get("result", {})
                schema_matches = (
                    required_schema_version is None
                    or result.get("_judge_schema_version")
                    == required_schema_version
                )
                if result.get("_parse_ok") and schema_matches:
                    cached[item["rule_id"]] = result
    todo = [r for r in rows if str(r.id) not in cached]
    print(f"[pipeline] {model}: cached={len(cached)} todo={len(todo)}", flush=True)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    api = client(model)
    request_lock = Lock()
    next_request_at = [0.0]

    def wait_for_request_slot():
        if model != KIMI_MOONSHOT:
            return
        # Current Moonshot account reports a 3 RPM organization limit.
        with request_lock:
            delay = next_request_at[0] - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            next_request_at[0] = time.monotonic() + 21.0

    def work(row):
        for attempt in range(3):
            try:
                wait_for_request_slot()
                result = call_model(api, model, prompt, row)
                if not result.get("_parse_ok"):
                    detail = result.get("_error", "unknown format error")
                    preview = result.get("_raw_preview", "")
                    print(f"[pipeline] {model} rule={row.id} format failure; "
                          f"{detail}; preview={preview[:320]}; queued for next stage",
                          flush=True)
                    return str(row.id), result
                return str(row.id), result
            except Exception as exc:
                message = str(exc)
                print(f"[pipeline] {model} rule={row.id} attempt={attempt + 1} "
                      f"error={message[:180]}", flush=True)
                retryable = any(marker in message.lower() for marker in (
                    "429", "rate", "timeout", "timed out", "connection", "503",
                ))
                if not retryable:
                    return str(row.id), {"_parse_ok": False, "_error": message[:300]}
                if attempt == 2:
                    return str(row.id), {"_parse_ok": False, "_error": message[:300]}
                time.sleep(5 * (attempt + 1))

    with cache_path.open("a", encoding="utf-8") as handle:
        # Submit bounded batches so a large corpus does not leave thousands of
        # futures in memory and progress remains observable.
        for offset in range(0, len(todo), max(concurrency * 10, 10)):
            batch = todo[offset:offset + max(concurrency * 10, 10)]
            with ThreadPoolExecutor(max_workers=concurrency) as pool:
                futures = [pool.submit(work, row) for row in batch]
                for future in as_completed(futures):
                    rid, result = future.result()
                    if result.get("_parse_ok"):
                        cached[rid] = result
                    handle.write(json.dumps({"rule_id": rid, "result": result},
                                            ensure_ascii=False) + "\n")
                    handle.flush()
                    done = offset + sum(f.done() for f in futures)
                    if done % 100 == 0 or done == len(todo):
                        print(f"[pipeline] {model}: {done}/{len(todo)}", flush=True)
    return cached


def correction_is_grounded(row, result):
    source = _span_tokens(_cell_text(row.source_sentence))
    for key in ("corrected_agent", "corrected_condition", "corrected_action"):
        value = result.get(key)
        if value and not _is_ordered_subsequence(_span_tokens(value), source):
            return False
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db-path", type=Path, default=Path("rules.sqlite"))
    parser.add_argument("--output-dir", type=Path,
                        default=Path("out_verify/gemma_kimi_semantic"))
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--limit", type=int, default=0,
                        help="process only the first N rows (0 = all)")
    parser.add_argument("--primary-model", choices=("gemma", "kimi"), default="gemma",
                        help="semantic judge model; default: gemma")
    parser.add_argument("--kimi-provider", choices=("cloudflare", "moonshot"),
                        default="cloudflare",
                        help="Kimi API provider; moonshot uses kimi-k3 directly")
    parser.add_argument("--skip-corrections", action="store_true",
                        help="run only the semantic judge stage")
    args = parser.parse_args()
    rows = list(load_rows(args.db_path).itertuples())
    if args.limit:
        rows = rows[:args.limit]
    args.output_dir.mkdir(parents=True, exist_ok=True)
    kimi_model = KIMI_MOONSHOT if args.kimi_provider == "moonshot" else KIMI_CF
    primary_model = kimi_model if args.primary_model == "kimi" else GEMMA
    primary_prompt = KIMI_JUDGE_PROMPT if args.primary_model == "kimi" else GEMMA_PROMPT
    primary_cache_name = (
        f"kimi_{args.kimi_provider}_judge_cache.jsonl"
        if args.primary_model == "kimi" else "gemma_cache.jsonl"
    )
    primary = run_stage(
        rows, primary_model, primary_prompt,
        args.output_dir / primary_cache_name, args.concurrency,
        required_schema_version=JUDGE_SCHEMA_VERSION,
    )
    repair_rows = [r for r in rows
                   if (not primary.get(str(r.id), {}).get("_parse_ok")
                       or primary.get(str(r.id), {}).get("verdict") == "not_ok")]
    kimi = {} if args.skip_corrections else run_stage(
        repair_rows, kimi_model, KIMI_PROMPT,
        args.output_dir / f"kimi_{args.kimi_provider}_correction_cache.jsonl",
        args.concurrency)

    output = []
    for row in rows:
        g = primary.get(str(row.id), {})
        k = kimi.get(str(row.id), {})
        grounded = bool(k.get("_parse_ok")) and correction_is_grounded(row, k)
        output.append({
            "rule_id": str(row.id), "method": _cell_text(row.method),
            "source_sentence": _cell_text(row.source_sentence),
            "rule_text": _cell_text(row.rule_text), "agent": _cell_text(row.agent),
            "condition": _cell_text(row.condition), "action": _cell_text(row.action),
            "modal_type": _cell_text(row.modal_type),
            "heuristic_issues": "; ".join(local_span_precheck((
                str(row.id), _cell_text(row.method), _cell_text(row.source_sentence),
                _cell_text(row.rule_text), _cell_text(row.agent),
                _cell_text(row.condition), _cell_text(row.action),
                _cell_text(row.modal_type)))),
            "judge_model": primary_model,
            "judge_schema_version": g.get("_judge_schema_version", ""),
            "source_normative": g.get("source_normative", "parse_error"),
            "normativity_reason": _cell_text(g.get("normativity_reason")),
            "judge_verdict": g.get("verdict", "parse_error"),
            "judge_issues": "; ".join(map(str, g.get("issues", []))),
            "judge_reason": _cell_text(g.get("reason")),
            "judge_confidence": _cell_text(g.get("confidence")),
            # Backward-compatible aliases for earlier audit spreadsheets.
            "gemma_verdict": g.get("verdict", "parse_error"),
            "gemma_issues": "; ".join(map(str, g.get("issues", []))),
            "gemma_reason": _cell_text(g.get("reason")),
            "gemma_confidence": _cell_text(g.get("confidence")),
            "kimi_correction_grounded": grounded,
            "corrected_rule_text": k.get("corrected_rule_text", "") if grounded else "",
            "corrected_agent": k.get("corrected_agent", "") if grounded else "",
            "corrected_condition": k.get("corrected_condition", "") if grounded else "",
            "corrected_action": k.get("corrected_action", "") if grounded else "",
            "corrected_modal_type": k.get("corrected_modal_type", "") if grounded else "",
            "kimi_reason": _cell_text(k.get("reason")),
        })
    out = args.output_dir / "gemma_kimi_semantic_audit.xlsx"
    pd.DataFrame(output).to_excel(out, index=False, engine="openpyxl")
    print(f"[pipeline] rows={len(rows)} judge={args.primary_model} "
          f"repair_rows={len(repair_rows)} saved={out}")


if __name__ == "__main__":
    main()
