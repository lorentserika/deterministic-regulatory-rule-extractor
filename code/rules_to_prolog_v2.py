#!/usr/bin/env python3
"""
Convert fixed_rule column from Excel to structured Prolog using OpenAI Batch API.
Generates proper predicates with short names and arguments.

NOTE: Each row may contain MULTIPLE IF-THEN-ELSE rules (~31,000 total from 3,071 rows).
Uses OpenAI Batch API for 50% cost reduction.
"""

import hashlib
import json
import re
import time
from pathlib import Path

import pandas as pd
from openai import OpenAI

# =========================
# CONFIG
# =========================
INPUT_XLSX = "out_verify/master_rules_table_claude_verified.xlsx"
RULE_COLUMN = "fixed_rule"

OUTPUT_DIR = Path("prolog_out")
OUTPUT_PL = OUTPUT_DIR / "rules_v2.pl"
OUTPUT_JSONL = OUTPUT_DIR / "grounded_rules.jsonl"
BATCH_INPUT_JSONL = OUTPUT_DIR / "batch_input.jsonl"
BATCH_OUTPUT_JSONL = OUTPUT_DIR / "batch_output.jsonl"
MODULE_NAME = "rules"

MODEL = "gpt-5-mini"
ROWS_PER_REQUEST = 5  # Rows per API request (each row has ~10 rules avg)
BATCH_MAX_REQUESTS = 50  # Max requests per submitted batch (OpenAI limit considerations)

# For testing: set to small number, None for all
MAX_ROWS = None  # Process all rows

# Batch polling interval (seconds)
POLL_INTERVAL = 5
REUSE_OUTPUTS = True  # Skip submit/download if chunk output already exists
CHUNKS_PER_RUN = 1  # Process only N new chunks per run (None = all). Allows verification between runs.

client = OpenAI()

# =========================
# SYSTEM PROMPT
# =========================
SYSTEM_PROMPT = """You are a logic programming expert. Convert natural language IF-THEN-ELSE rules into structured Prolog predicates.

IMPORTANT: Each ROW may contain MULTIPLE separate IF-THEN-ELSE rules separated by semicolons or periods.
Parse ALL rules in each row.

For each rule, extract:
1. CONDITIONS (IF part): List of atomic conditions
2. ACTION (THEN part): The action/conclusion when conditions are met
3. ALTERNATIVE (ELSE part): The action when conditions are NOT met (if present)

Create SHORT, MEANINGFUL predicate names (2-4 words max, snake_case).
Identify ENTITIES/VARIABLES in the rule (Facility, Person, Chemical, etc.).

Return JSON object:
{
  "rows": [
    {
      "row_id": <row_index>,
      "rules": [
        {
          "rule_index": 0,
          "conditions": [{"predicate": "short_name", "args": ["Entity"]}],
          "action": {"predicate": "short_name", "args": ["Entity"]},
          "alternative": {"predicate": "short_name", "args": ["Entity"]} or null,
          "domain": "environmental|safety|compliance|procedure|other"
        }
      ]
    }
  ]
}

IMPORTANT:
- Predicate names should be SHORT (e.g., "is_area_source", "requires_permit", "notify_epa")
- Use PascalCase for variables/entities (Facility, Chemical, Person)
- Extract the ESSENCE of the condition/action, not the full text
- Parse EVERY IF-THEN-ELSE in the row, not just the first one
- If a rule is malformed, include "error": "reason" for that rule

Example input row with 2 rules:
"IF facility is area source THEN determine category ELSE apply standard; IF permit required THEN submit application ELSE no action needed"

Example output:
{
  "rows": [{
    "row_id": 0,
    "rules": [
      {
        "rule_index": 0,
        "conditions": [{"predicate": "is_area_source", "args": ["Facility"]}],
        "action": {"predicate": "determine_category", "args": ["Facility"]},
        "alternative": {"predicate": "apply_standard", "args": ["Facility"]},
        "domain": "environmental"
      },
      {
        "rule_index": 1,
        "conditions": [{"predicate": "permit_required", "args": ["Facility"]}],
        "action": {"predicate": "submit_application", "args": ["Facility"]},
        "alternative": {"predicate": "no_action", "args": []},
        "domain": "compliance"
      }
    ]
  }]
}"""


# =========================
# Helpers
# =========================
def make_request_id(batch_idx: int) -> str:
    """Create unique request ID for batch request."""
    return f"request-{batch_idx:05d}"


def create_batch_request(request_id: str, rows_batch: list[tuple[int, str]]) -> dict:
    """Create a single batch request for a group of rows."""
    user_content = "Parse ALL IF-THEN-ELSE rules in each row into Prolog predicates:\n\n"
    for row_id, rule_text in rows_batch:
        # Truncate very long texts to avoid token limits
        text = rule_text[:8000] if len(rule_text) > 8000 else rule_text
        user_content += f"[ROW {row_id}]\n{text}\n\n---\n\n"

    return {
        "custom_id": request_id,
        "method": "POST",
        "url": "/v1/chat/completions",
        "body": {
            "model": MODEL,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_content}
            ],
        }
    }


def upload_batch_file(jsonl_path: Path) -> str:
    """Upload JSONL file to OpenAI and return file ID."""
    with open(jsonl_path, "rb") as f:
        file_obj = client.files.create(file=f, purpose="batch")
    return file_obj.id


def create_batch(input_file_id: str) -> str:
    """Create a batch job and return batch ID."""
    batch = client.batches.create(
        input_file_id=input_file_id,
        endpoint="/v1/chat/completions",
        completion_window="24h"
    )
    return batch.id


def wait_for_batch(batch_id: str):
    """Poll until batch reaches terminal state and return batch object."""
    print(f"[batch] Waiting for batch {batch_id}...")
    while True:
        batch = client.batches.retrieve(batch_id)
        status = batch.status

        if status in ("completed", "failed", "expired", "cancelled"):
            print(f"[batch] Batch ended with status: {status}")
            return batch

        completed = batch.request_counts.completed
        total = batch.request_counts.total
        print(f"[batch] Status: {status} ({completed}/{total} requests done)")
        time.sleep(POLL_INTERVAL)


def download_batch_results(output_file_id: str, output_path: Path) -> None:
    """Download batch results to file."""
    content = client.files.content(output_file_id)
    output_path.write_bytes(content.read())


def parse_batch_output(output_path: Path, request_to_rows: dict) -> list[dict]:
    """Parse batch output JSONL and return parsed rows."""
    all_parsed_rows = []

    with open(output_path, "r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue

            response_obj = json.loads(line)
            request_id = response_obj.get("custom_id")

            # Get the original row indices for this request
            original_rows = request_to_rows.get(request_id, [])

            response = response_obj.get("response", {})
            if response.get("status_code") == 200:
                body = response.get("body", {})
                choices = body.get("choices", [])
                if choices:
                    content = choices[0].get("message", {}).get("content", "{}")
                    try:
                        result = json.loads(content)
                        # Normalize response structure
                        if "rows" in result:
                            all_parsed_rows.extend(result["rows"])
                        elif isinstance(result, list):
                            all_parsed_rows.extend(result)
                        else:
                            all_parsed_rows.append(result)
                    except json.JSONDecodeError as e:
                        for row_id in original_rows:
                            all_parsed_rows.append({
                                "row_id": row_id,
                                "rules": [],
                                "error": f"JSON parse error: {e}"
                            })
            else:
                error_msg = response.get("error", {}).get("message", "Unknown error")
                for row_id in original_rows:
                    all_parsed_rows.append({
                        "row_id": row_id,
                        "rules": [],
                        "error": error_msg
                    })

    return all_parsed_rows


def normalize_predicate(name: str) -> str:
    """Ensure predicate name is valid Prolog atom.

    Aggressively shortens names to max 80 chars to avoid Prolog syntax errors.
    Names longer than 80 are hashed.
    """
    name = name.strip().lower()
    name = re.sub(r"[^a-z0-9_]", "_", name)
    name = re.sub(r"_+", "_", name)
    name = name.strip("_")

    # Ensure it starts with a letter
    if name and not name[0].isalpha():
        name = "p_" + name

    # Aggressive truncation: max 80 chars
    # If original is too long, hash it to something short
    if len(name) > 80:
        # Use hash suffix to keep uniqueness
        original = name
        hash_suffix = hashlib.md5(original.encode()).hexdigest()[:8]
        # Take first 60 chars + hash
        name = name[:60] + "_" + hash_suffix
        # Truncate final result to 80
        name = name[:80]

    return name or "unknown"


def normalize_arg(arg) -> str:
    """Ensure argument is valid Prolog variable, number, or atom.

    Rules:
    - Lists -> Prolog lists
    - Integers/Floats -> unquoted numbers
    - Booleans -> atoms true/false
    - Strings starting with uppercase -> variable (sanitized)
    - Valid lowercase atoms (^[a-z][a-z0-9_]*$) -> returned unquoted
    - Otherwise -> quoted atom with single quotes escaped (Prolog doubles single quotes)
    """
    # Handle list arguments - convert to Prolog list
    if isinstance(arg, list):
        items = [normalize_arg(item) for item in arg]
        return "[" + ", ".join(items) + "]"

    # Numbers stay as numbers (no quoting)
    if isinstance(arg, bool):
        return "true" if arg else "false"
    if isinstance(arg, (int, float)):
        return str(arg)

    # Convert to string if needed
    if not isinstance(arg, str):
        arg = str(arg)

    arg = arg.strip()

    # If it looks like a variable (starts with uppercase), keep it
    # Only accept it as a variable when it exactly matches the variable naming pattern
    # (letters/digits/underscore). Strings like O'Reilly contain punctuation and should
    # be treated as atoms (quoted), not variables.
    if arg and arg[0].isupper():
        if re.match(r'^[A-Z][A-Za-z0-9_]*$', arg):
            return arg
        # otherwise fall through to quoting below (it's an atom containing punctuation)

    # Empty -> anonymous placeholder
    if not arg:
        return "_"

    # If it's already a valid lowercase atom (letters, digits, underscores), return as-is
    if re.match(r"^[a-z][a-z0-9_]*$", arg):
        return arg

    # Otherwise, escape single quotes for Prolog by doubling them and quote
    escaped = arg.replace("'", "''")
    return f"'{escaped}'"


def format_predicate(pred: dict) -> str:
    """Format a predicate dict as Prolog term."""
    name = normalize_predicate(pred.get("predicate", "unknown"))
    args = pred.get("args", [])

    if not args:
        return f"{name}"

    formatted_args = ", ".join(normalize_arg(a) for a in args)
    return f"{name}({formatted_args})"


def generate_prolog_clauses(parsed_rows: list[dict]) -> tuple[list[str], set[str], dict]:
    """Generate Prolog clauses from parsed rows (each row has multiple rules)."""
    clauses = []
    exports = set()
    stats = {"total_rules": 0, "errors": 0, "skipped": 0}

    for row_data in parsed_rows:
        row_id = row_data.get("row_id", "?")

        if "error" in row_data:
            clauses.append(f"% ERROR in row {row_id}: {row_data['error']}")
            stats["errors"] += 1
            continue

        rules = row_data.get("rules", [])
        if not rules:
            continue

        clauses.append(f"% === Row {row_id} ({len(rules)} rules) ===")

        for rule in rules:
            rule_idx = rule.get("rule_index", 0)
            rule_id_full = f"{row_id}.{rule_idx}"

            if "error" in rule:
                clauses.append(f"% ERROR in rule {rule_id_full}: {rule['error']}")
                stats["errors"] += 1
                continue

            conditions = rule.get("conditions", [])
            action = rule.get("action")
            alternative = rule.get("alternative")
            domain = rule.get("domain", "other")

            if not action:
                clauses.append(f"% SKIP rule {rule_id_full}: no action defined")
                stats["skipped"] += 1
                continue

            stats["total_rules"] += 1

            # Add rule metadata
            clauses.append(f"% Rule {rule_id_full} (domain: {domain})")

            # Format head (THEN part)
            head = format_predicate(action)
            head_name = normalize_predicate(action.get("predicate", "unknown"))
            head_arity = len(action.get("args", []))
            exports.add(f"{head_name}/{head_arity}")

            # Format body (IF part)
            if conditions:
                body_parts = [format_predicate(c) for c in conditions]
                body = ", ".join(body_parts)
                clauses.append(f"{head} :- {body}.")
            else:
                # No conditions = fact
                clauses.append(f"{head}.")

            # Handle ELSE (as separate rule with negated conditions)
            if alternative:
                else_head = format_predicate(alternative)
                else_name = normalize_predicate(alternative.get("predicate", "unknown"))
                else_arity = len(alternative.get("args", []))
                exports.add(f"{else_name}/{else_arity}")

                if conditions:
                    # ELSE fires when IF conditions fail
                    neg_body = ", ".join(f"\\+ {format_predicate(c)}" for c in conditions)
                    clauses.append(f"{else_head} :- {neg_body}.")
                else:
                    clauses.append(f"{else_head}.")

        clauses.append("")  # Empty line between rows

    return clauses, exports, stats


def _remove_quoted_parts(s: str) -> str:
    # Replace single-quoted Prolog atoms (which may contain uppercase letters) with empty quotes
    # to avoid detecting variable-like tokens inside quotes.
    return re.sub(r"'([^']|'')*'", "''", s)


def fix_singleton_vars(clause: str) -> str:
    r"""Replace variables that appear only once in the clause with anonymous '_' to avoid
    SWI-Prolog singleton-variable warnings.

    Aggressively handles:
    - Variables appearing only once globally
    - Variables appearing ONLY in negation (\+) context
    - Replaces them with _ everywhere
    """
    # Do not process comment lines or module/header directives
    stripped = clause.strip()
    if not stripped or stripped.startswith('%') or stripped.startswith(':-'):
        return clause

    # Remove quoted atoms for variable counting (they shouldn't count)
    tmp = _remove_quoted_parts(clause)

    # Find variable tokens (start with uppercase letter)
    vars_found = re.findall(r"\b([A-Z][A-Za-z0-9_]*)\b", tmp)
    if not vars_found:
        return clause

    # Count total occurrences of each variable
    total_counts = {}
    for v in vars_found:
        total_counts[v] = total_counts.get(v, 0) + 1

    # Find occurrences OUTSIDE \+ context
    # Remove all \+ ... ) patterns and count again
    tmp_no_negation = re.sub(r'\\+\s*[a-zA-Z_][a-zA-Z0-9_]*\([^)]*\)', '', tmp)
    non_negation_counts = {}
    non_neg_vars = re.findall(r"\b([A-Z][A-Za-z0-9_]*)\b", tmp_no_negation)
    for v in non_neg_vars:
        non_negation_counts[v] = non_negation_counts.get(v, 0) + 1

    # Find singletons: appear only once globally OR only in \+ context
    singletons = []
    for v, count in total_counts.items():
        if count == 1:
            # Appears only once total
            singletons.append(v)
        elif non_negation_counts.get(v, 0) == 0:
            # Appears 0 times outside \+, so only in \+ (negation context)
            singletons.append(v)

    if not singletons:
        return clause

    # Replace all singleton variables with _
    fixed = clause
    for v in singletons:
        # word-boundary replacement to avoid partial matches
        fixed = re.sub(rf"\b{re.escape(v)}\b", '_', fixed)

    return fixed


# =========================
# MAIN
# =========================
def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    # === CHECK: Does grounded_rules.jsonl already exist? ===
    if OUTPUT_JSONL.exists():
        print(f"[prolog-v2] ✅ Found existing {OUTPUT_JSONL.name}")
        print(f"[prolog-v2] ⏭️  SKIPPING API processing - loading from file...")

        # Load parsed rules directly from file
        all_parsed_rows = []
        with open(OUTPUT_JSONL, "r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    row_data = json.loads(line)
                    all_parsed_rows.append(row_data)

        print(f"[prolog-v2] ✅ Loaded {len(all_parsed_rows)} parsed rules from {OUTPUT_JSONL.name}")

        # Skip to Prolog generation (jump to step 5)
        print(f"[prolog-v2] Jumping to Prolog generation...")
        generate_prolog_and_save(all_parsed_rows)
        return

    # === If grounded_rules.jsonl does NOT exist, run full pipeline ===
    print(f"[prolog-v2] {OUTPUT_JSONL.name} not found - running full pipeline with API")

    # Load data
    print(f"[prolog-v2] Loading {INPUT_XLSX}...", flush=True)
    df = pd.read_excel(INPUT_XLSX, engine="openpyxl")

    # Get valid rows with rules
    rows = []
    for idx, row in df.iterrows():
        rule_text = str(row.get(RULE_COLUMN, "")).strip()
        if rule_text and rule_text.lower() not in ("nan", "null", ""):
            rows.append((idx, rule_text))

    # Apply limit if testing
    if MAX_ROWS:
        rows = rows[:MAX_ROWS]
        print(f"[prolog-v2] TEST MODE: Processing only {MAX_ROWS} rows")

    # Count estimated rules
    total_ifs = sum(len(re.findall(r'\bIF\b', r[1], re.IGNORECASE)) for r in rows)
    print(f"[prolog-v2] Found {len(rows)} rows with ~{total_ifs} rules to process")

    # === Build all requests first ===
    print("[prolog-v2] Building batch requests...")
    all_requests = []
    request_to_rows = {}  # Map request_id -> list of row indices

    for i in range(0, len(rows), ROWS_PER_REQUEST):
        batch = rows[i:i + ROWS_PER_REQUEST]
        batch_idx = i // ROWS_PER_REQUEST
        request_id = make_request_id(batch_idx)

        # Store mapping of request -> original row IDs
        request_to_rows[request_id] = [row_id for row_id, _ in batch]

        request = create_batch_request(request_id, batch)
        all_requests.append(request)

    total_requests = len(all_requests)
    total_chunks = (total_requests + BATCH_MAX_REQUESTS - 1) // BATCH_MAX_REQUESTS
    print(f"[prolog-v2] {total_requests} requests -> {total_chunks} batch chunk(s) (max {BATCH_MAX_REQUESTS} per batch)")

    # === Process in chunks ===
    all_parsed_rows = []
    new_chunks_processed = 0  # Track newly processed chunks (not reused)

    for chunk_idx in range(total_chunks):
        start = chunk_idx * BATCH_MAX_REQUESTS
        end = min(start + BATCH_MAX_REQUESTS, total_requests)
        chunk_requests = all_requests[start:end]

        chunk_input = Path(f"{BATCH_INPUT_JSONL}.part{chunk_idx:03d}")
        chunk_output = Path(f"{BATCH_OUTPUT_JSONL}.part{chunk_idx:03d}")

        # Check if we can reuse existing output
        if REUSE_OUTPUTS and chunk_output.exists():
            print(f"[prolog-v2] Reusing existing output {chunk_output.name}")
            chunk_parsed = parse_batch_output(chunk_output, request_to_rows)
            all_parsed_rows.extend(chunk_parsed)
            continue

        # Check if we've hit the per-run chunk limit
        if CHUNKS_PER_RUN is not None and new_chunks_processed >= CHUNKS_PER_RUN:
            print(f"\n[prolog-v2] PAUSED: Processed {new_chunks_processed} new chunk(s) this run.")
            print(f"[prolog-v2] Remaining: {total_chunks - chunk_idx} chunk(s). Run again to continue.")
            break

        # Write chunk input JSONL
        chunk_lines = [json.dumps(req, ensure_ascii=False) for req in chunk_requests]
        chunk_input.parent.mkdir(parents=True, exist_ok=True)
        chunk_input.write_text("\n".join(chunk_lines), encoding="utf-8")
        print(f"[prolog-v2] Created {chunk_input.name} with {len(chunk_requests)} requests")

        # Upload and submit batch
        print(f"[prolog-v2] Uploading chunk {chunk_idx + 1}/{total_chunks}...")
        input_file_id = upload_batch_file(chunk_input)

        print(f"[prolog-v2] Submitting batch...")
        batch_id = create_batch(input_file_id)
        print(f"[prolog-v2] Submitted batch {batch_id} (requests {start}-{end-1})")

        # Wait for completion
        batch_result = wait_for_batch(batch_id)

        if batch_result.status != "completed":
            print(f"[prolog-v2] ERROR: Batch {batch_id} ended with status {batch_result.status}")
            continue

        # Download results
        output_file_id = batch_result.output_file_id
        if not output_file_id:
            print(f"[prolog-v2] ERROR: Batch completed but no output file")
            continue

        print(f"[prolog-v2] Downloading results...")
        download_batch_results(output_file_id, chunk_output)
        print(f"[prolog-v2] Saved {chunk_output.name}")

        # Parse chunk results
        chunk_parsed = parse_batch_output(chunk_output, request_to_rows)
        all_parsed_rows.extend(chunk_parsed)

        new_chunks_processed += 1
        print(f"[prolog-v2] Chunk {chunk_idx} completed ({new_chunks_processed}/{CHUNKS_PER_RUN or 'unlimited'} this run)")

    # Save combined grounded_rules.jsonl from API results
    jsonl_lines = [json.dumps(row_data, ensure_ascii=False) for row_data in all_parsed_rows]
    OUTPUT_JSONL.write_text("\n".join(jsonl_lines), encoding="utf-8")
    print(f"[prolog-v2] ✅ Saved {OUTPUT_JSONL.name}")

    # Generate Prolog from parsed rules
    generate_prolog_and_save(all_parsed_rows, source_rows=rows)

# =========================
# PROLOG GENERATION
# =========================
def generate_prolog_and_save(all_parsed_rows, source_rows=None):
    """Generate Prolog code from parsed rules and save to file.

    Args:
        all_parsed_rows: List of parsed rule dictionaries
        source_rows: Optional - list of original rows (for summary stats)
    """
    print("[prolog-v2] Generating Prolog clauses...", flush=True)
    clauses, exports, stats = generate_prolog_clauses(all_parsed_rows)

    # Write Prolog file
    with OUTPUT_PL.open("w", encoding="utf-8") as f:
        f.write(f"% Auto-generated Prolog rules from {INPUT_XLSX}\n")
        f.write(f"% Generated using {MODEL}\n")
        f.write(f"% Total parsed rows: {len(all_parsed_rows)}\n")
        f.write(f"% Total rules extracted: {stats['total_rules']}\n")
        f.write(f"% Errors: {stats['errors']}, Skipped: {stats['skipped']}\n\n")

        f.write(f":- module({MODULE_NAME}, [\n")
        f.write(",\n".join(f"    {e}" for e in sorted(exports)))
        f.write("\n]).\n\n")

        # Suppress noisy style warnings from SWI-Prolog for large generated files
        # -singleton: many autogenerated clauses produce singleton-variable warnings
        # -discontiguous: same predicate may appear in non-contiguous blocks
        f.write(":- style_check(-singleton).\n")
        f.write(":- style_check(-discontiguous).\n\n")

        # Add specific discontiguous declarations for exported predicates so SWI-Prolog
        # won't warn when clauses for the same predicate are spread across the file.
        # This is safer than disabling the check globally because it targets only the
        # predicates we actually export.
        for e in sorted(exports):
            try:
                name, arity = e.split("/")
                # ensure arity is numeric (defensive)
                int(arity)
                f.write(f":- discontiguous {MODULE_NAME}:{name}/{arity}.\n")
            except Exception:
                # If export has unexpected format, fall back to a generic discontiguous
                f.write(f":- discontiguous {MODULE_NAME}:{e}.\n")

        f.write("\n")

        for clause in clauses:
            # Apply singleton variable fix
            fixed_clause = fix_singleton_vars(clause)

            # === SANITIZE: remove leading numeric metadata tokens that may have
            # come from the generator or parsed data and would produce invalid
            # Prolog lines like "18 (domain: environmental)" before a clause.
            # We remove a leading pattern like: 123 (domain: ...)
            try:
                import re as _re
                sanitized = _re.sub(r"^\s*\d+\s*(?:\([^)]*\))?\s*", "", fixed_clause)
                # If the sanitized result starts with a lowercase letter, it's a clause;
                # otherwise, if something odd remains (empty or starts with a digit),
                # comment the original line to be safe.
                if not sanitized or not sanitized.lstrip() or _re.match(r"^\s*\d+", sanitized):
                    # fallback: comment out the original fixed_clause
                    out_line = "% " + fixed_clause.replace('\n', '\n% ')
                else:
                    out_line = sanitized
            except Exception:
                out_line = fixed_clause

            f.write(out_line + "\n")

    print(f"[prolog-v2] ✅ Saved {OUTPUT_PL}")

    # Summary
    print(f"\n[prolog-v2] 📊 Summary:", flush=True)
    if source_rows is not None:
        print(f"  - Source Excel rows: {len(source_rows)}")
    print(f"  - Parsed rules: {len(all_parsed_rows)}")
    print(f"  - Rules extracted: {stats['total_rules']}", flush=True)
    print(f"  - Errors: {stats['errors']}", flush=True)
    print(f"  - Skipped: {stats['skipped']}", flush=True)
    print(f"  - Unique predicates: {len(exports)}")


# =========================


if __name__ == "__main__":
    main()
