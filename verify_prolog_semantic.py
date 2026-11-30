#!/usr/bin/env python3
"""
Semantic verification: Compare natural language rules with Prolog rules.
Uses OpenAI Batch API to verify semantic equivalence.
"""

import json
import os
import time
import pandas as pd
from openai import OpenAI
from pathlib import Path

# Configuration
EXCEL_PATH = "out_verify/master_rules_table_claude_verified.xlsx"
PROLOG_JSONL = "prolog_out/grounded_rules.jsonl"
OUTPUT_DIR = "prolog_out/semantic_verify"
BATCH_SIZE = 50  # requests per batch
CHUNKS_PER_RUN = 1  # process 1 chunk per run for verification
REUSE_OUTPUTS = True

# Create output directory
os.makedirs(OUTPUT_DIR, exist_ok=True)

SYSTEM_PROMPT = """You are a semantic equivalence verifier. Your task is to compare natural language IF-THEN-ELSE rules with their Prolog predicate representations.

For each rule pair, determine if the Prolog rule correctly captures the semantic meaning of the natural language rule.

Consider:
1. Are the CONDITIONS equivalent? (IF part)
2. Is the ACTION equivalent? (THEN part)
3. Is the ALTERNATIVE equivalent? (ELSE part, if present)
4. Are the variable bindings correct?
5. Is any meaning lost or incorrectly added?

Respond with a JSON object for each rule:
{
  "rule_index": <number>,
  "semantic_match": true/false,
  "confidence": "high"/"medium"/"low",
  "issues": ["issue1", "issue2"] or [],
  "explanation": "brief explanation"
}

Return a JSON array with one object per rule."""

def load_data():
    """Load Excel and Prolog JSONL data."""
    print(f"[verify] Loading {EXCEL_PATH}...")
    df = pd.read_excel(EXCEL_PATH)

    print(f"[verify] Loading {PROLOG_JSONL}...")
    prolog_rules = {}
    with open(PROLOG_JSONL, 'r', encoding='utf-8') as f:
        for line in f:
            data = json.loads(line)
            prolog_rules[data['row_id']] = data['rules']

    return df, prolog_rules

def format_prolog_rule(rule):
    """Format a Prolog rule as readable text."""
    def format_args(args):
        if not args:
            return ''
        return ', '.join(str(a) for a in args)

    # Handle conditions
    conditions_list = rule.get('conditions', [])
    if conditions_list:
        conditions = " AND ".join([
            f"{c['predicate']}({format_args(c.get('args', []))})"
            for c in conditions_list if c and c.get('predicate')
        ])
    else:
        conditions = "true"

    # Handle action
    action_data = rule.get('action')
    if action_data and action_data.get('predicate'):
        action = f"{action_data['predicate']}({format_args(action_data.get('args', []))})"
    else:
        action = "unknown_action"

    result = f"IF {conditions} THEN {action}"

    # Handle alternative
    alt = rule.get('alternative')
    if alt and alt.get('predicate'):
        result += f" ELSE {alt['predicate']}({format_args(alt.get('args', []))})"

    return result

def build_verification_request(row_id, nl_rules_text, prolog_rules):
    """Build a single verification request."""
    # Format Prolog rules as readable text
    prolog_text = ""
    for i, rule in enumerate(prolog_rules):
        prolog_text += f"\n[Prolog Rule {i}]: {format_prolog_rule(rule)}"

    user_content = f"""Compare the following natural language rules with their Prolog representations:

=== NATURAL LANGUAGE RULES ===
{nl_rules_text}

=== PROLOG RULES ==={prolog_text}

Verify semantic equivalence for each Prolog rule. Return JSON array."""

    return {
        "custom_id": f"verify_{row_id}",
        "method": "POST",
        "url": "/v1/chat/completions",
        "body": {
            "model": "gpt-4o-mini",
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_content}
            ],
            "response_format": {"type": "json_object"}
        }
    }

def build_batch_requests(df, prolog_rules):
    """Build all batch requests."""
    requests = []

    for idx, row in df.iterrows():
        if idx not in prolog_rules:
            continue

        # Get natural language rules (use fixed_rule if available, otherwise rules)
        nl_rules = row.get('fixed_rule') if pd.notna(row.get('fixed_rule')) else row.get('rules', '')
        if not nl_rules or pd.isna(nl_rules):
            continue

        prolog = prolog_rules[idx]
        if not prolog:
            continue

        request = build_verification_request(idx, nl_rules, prolog)
        requests.append(request)

    return requests

def chunk_requests(requests, chunk_size):
    """Split requests into chunks."""
    return [requests[i:i + chunk_size] for i in range(0, len(requests), chunk_size)]

def submit_batch(client, input_file_path):
    """Upload file and submit batch."""
    with open(input_file_path, 'rb') as f:
        file_obj = client.files.create(file=f, purpose="batch")

    batch = client.batches.create(
        input_file_id=file_obj.id,
        endpoint="/v1/chat/completions",
        completion_window="24h"
    )
    return batch

def wait_for_batch(client, batch_id):
    """Wait for batch to complete."""
    print(f"[batch] Waiting for batch {batch_id}...")
    while True:
        batch = client.batches.retrieve(batch_id)
        completed = batch.request_counts.completed
        total = batch.request_counts.total
        print(f"[batch] Status: {batch.status} ({completed}/{total} requests done)")

        if batch.status in ['completed', 'failed', 'expired', 'cancelled']:
            break
        time.sleep(10)

    print(f"[batch] Batch ended with status: {batch.status}")
    return batch

def download_results(client, batch, output_path):
    """Download batch results."""
    if batch.output_file_id:
        content = client.files.content(batch.output_file_id)
        with open(output_path, 'wb') as f:
            f.write(content.read())
        print(f"[verify] Saved {output_path}")
        return True
    return False

def parse_results():
    """Parse all batch output files and generate summary."""
    results = []

    # Find all output files
    output_files = sorted(Path(OUTPUT_DIR).glob("batch_output.jsonl.part*"))

    for output_file in output_files:
        with open(output_file, 'r', encoding='utf-8') as f:
            for line in f:
                data = json.loads(line)
                custom_id = data['custom_id']
                row_id = int(custom_id.replace('verify_', ''))

                try:
                    response = data['response']['body']['choices'][0]['message']['content']
                    verification = json.loads(response)

                    # Handle both array and object responses
                    if isinstance(verification, dict):
                        if 'rules' in verification:
                            verification = verification['rules']
                        elif 'results' in verification:
                            verification = verification['results']
                        else:
                            verification = [verification]

                    results.append({
                        'row_id': row_id,
                        'verification': verification,
                        'error': None
                    })
                except Exception as e:
                    results.append({
                        'row_id': row_id,
                        'verification': None,
                        'error': str(e)
                    })

    return results

def generate_summary(results):
    """Generate verification summary."""
    total_rules = 0
    matching_rules = 0
    issues_by_type = {}
    low_confidence = []
    mismatches = []

    for result in results:
        if result['error']:
            continue

        for rule in result['verification'] or []:
            total_rules += 1

            if rule.get('semantic_match', False):
                matching_rules += 1
            else:
                mismatches.append({
                    'row_id': result['row_id'],
                    'rule_index': rule.get('rule_index'),
                    'issues': rule.get('issues', []),
                    'explanation': rule.get('explanation', '')
                })

            if rule.get('confidence') == 'low':
                low_confidence.append({
                    'row_id': result['row_id'],
                    'rule_index': rule.get('rule_index')
                })

            for issue in rule.get('issues', []):
                issues_by_type[issue] = issues_by_type.get(issue, 0) + 1

    summary = {
        'total_rules_verified': total_rules,
        'semantic_matches': matching_rules,
        'semantic_mismatches': len(mismatches),
        'match_rate': f"{(matching_rules/total_rules*100):.1f}%" if total_rules > 0 else "N/A",
        'low_confidence_count': len(low_confidence),
        'common_issues': dict(sorted(issues_by_type.items(), key=lambda x: -x[1])[:10]),
        'sample_mismatches': mismatches[:20]
    }

    return summary

def main():
    client = OpenAI()

    # Load data
    df, prolog_rules = load_data()
    print(f"[verify] Found {len(df)} rows, {len(prolog_rules)} with Prolog rules")

    # Build requests
    print("[verify] Building verification requests...")
    requests = build_batch_requests(df, prolog_rules)
    print(f"[verify] {len(requests)} verification requests")

    # Chunk requests
    chunks = chunk_requests(requests, BATCH_SIZE)
    print(f"[verify] {len(chunks)} batch chunk(s) (max {BATCH_SIZE} per batch)")

    # Process chunks
    chunks_processed = 0
    for i, chunk in enumerate(chunks):
        output_path = f"{OUTPUT_DIR}/batch_output.jsonl.part{i:03d}"
        input_path = f"{OUTPUT_DIR}/batch_input.jsonl.part{i:03d}"

        # Check if already processed
        if REUSE_OUTPUTS and os.path.exists(output_path):
            print(f"[verify] Reusing existing output {os.path.basename(output_path)}")
            continue

        # Check chunk limit
        if chunks_processed >= CHUNKS_PER_RUN:
            break

        # Write input file
        with open(input_path, 'w', encoding='utf-8') as f:
            for req in chunk:
                f.write(json.dumps(req) + '\n')
        print(f"[verify] Created {os.path.basename(input_path)} with {len(chunk)} requests")

        # Submit and wait
        print(f"[verify] Uploading chunk {i+1}/{len(chunks)}...")
        batch = submit_batch(client, input_path)
        print(f"[verify] Submitted batch {batch.id}")

        batch = wait_for_batch(client, batch.id)

        if batch.status == 'completed':
            download_results(client, batch, output_path)
            chunks_processed += 1

    # Check remaining chunks
    remaining = sum(1 for i in range(len(chunks))
                   if not os.path.exists(f"{OUTPUT_DIR}/batch_output.jsonl.part{i:03d}"))

    if remaining > 0:
        print(f"\n[verify] PAUSED: Processed {chunks_processed} new chunk(s) this run.")
        print(f"[verify] Remaining: {remaining} chunk(s). Run again to continue.")
    else:
        print(f"\n[verify] All chunks completed!")

    # Parse and summarize results
    print("[verify] Parsing results...")
    results = parse_results()

    # Save detailed results
    results_path = f"{OUTPUT_DIR}/verification_results.json"
    with open(results_path, 'w', encoding='utf-8') as f:
        json.dump(results, f, indent=2)
    print(f"[verify] Saved {results_path}")

    # Generate and save summary
    summary = generate_summary(results)
    summary_path = f"{OUTPUT_DIR}/verification_summary.json"
    with open(summary_path, 'w', encoding='utf-8') as f:
        json.dump(summary, f, indent=2)
    print(f"[verify] Saved {summary_path}")

    # Print summary
    print(f"\n[verify] Summary:")
    print(f"  - Total rules verified: {summary['total_rules_verified']}")
    print(f"  - Semantic matches: {summary['semantic_matches']}")
    print(f"  - Semantic mismatches: {summary['semantic_mismatches']}")
    print(f"  - Match rate: {summary['match_rate']}")
    print(f"  - Low confidence: {summary['low_confidence_count']}")

    if summary['common_issues']:
        print(f"  - Common issues:")
        for issue, count in list(summary['common_issues'].items())[:5]:
            print(f"      {count}x: {issue[:60]}...")

if __name__ == "__main__":
    main()
