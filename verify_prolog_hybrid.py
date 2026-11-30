#!/usr/bin/env python3
"""
Hybrid semantic verification for Prolog rules.

Approach:
1. Structural comparison - parse NL rules, compare structure
2. Part-by-part embeddings - compare conditions, actions, alternatives separately
3. LLM review - only for low-confidence cases

This is more reliable than pure embeddings or SRL.
"""
import sys
# Force unbuffered output
sys.stdout.reconfigure(line_buffering=True)

import json
import os
import re
import numpy as np
import pandas as pd
from pathlib import Path
from openai import OpenAI
from collections import defaultdict

# Configuration
EXCEL_PATH = "out_verify/master_rules_table_claude_verified.xlsx"
PROLOG_JSONL = "prolog_out/grounded_rules.jsonl"
OUTPUT_DIR = "prolog_out/semantic_verify_hybrid"

# Thresholds
EMBEDDING_THRESHOLD = 0.70  # Below this = needs review
STRUCTURE_MISMATCH_PENALTY = 0.15  # Penalty for structural differences

os.makedirs(OUTPUT_DIR, exist_ok=True)


# =============================================================================
# PART 1: NL Rule Parsing
# =============================================================================

def parse_nl_rules(text):
    """
    Parse natural language IF-THEN-ELSE rules into structured format.

    Returns list of dicts with keys: conditions, action, alternative
    """
    if not text or pd.isna(text):
        return []

    rules = []

    # Split by IF (but keep IF in the string)
    # Handle both "IF " and line-starting "IF"
    pattern = r'(?:^|\n|(?<=\. ))IF '
    parts = re.split(pattern, text, flags=re.IGNORECASE)

    for part in parts:
        part = part.strip()
        if not part:
            continue

        # Add IF back
        if not part.upper().startswith('IF '):
            part = 'IF ' + part

        rule = parse_single_nl_rule(part)
        if rule:
            rules.append(rule)

    return rules


def parse_single_nl_rule(text):
    """Parse a single IF-THEN-ELSE rule."""
    text = text.strip()

    # Patterns for THEN and ELSE (case insensitive)
    # Handle ", THEN", " THEN", ",THEN"
    then_pattern = r'[,\s]+THEN\s+'
    else_pattern = r'[,\s]+ELSE\s+'

    # Find THEN position
    then_match = re.search(then_pattern, text, re.IGNORECASE)
    if not then_match:
        # No THEN found - might be malformed
        return {
            'raw': text,
            'conditions_text': text,
            'action_text': '',
            'alternative_text': None,
            'parse_error': 'no_then_found'
        }

    conditions_text = text[:then_match.start()].strip()
    # Remove leading IF
    conditions_text = re.sub(r'^IF\s+', '', conditions_text, flags=re.IGNORECASE).strip()

    rest = text[then_match.end():].strip()

    # Find ELSE position in rest
    else_match = re.search(else_pattern, rest, re.IGNORECASE)

    if else_match:
        action_text = rest[:else_match.start()].strip()
        alternative_text = rest[else_match.end():].strip()
        # Clean up trailing period or next rule
        alternative_text = re.split(r'\.\s*IF\s', alternative_text, flags=re.IGNORECASE)[0].strip()
        alternative_text = alternative_text.rstrip('.')
    else:
        action_text = rest.strip()
        # Clean up - might end with period or next rule
        action_text = re.split(r'\.\s*IF\s', action_text, flags=re.IGNORECASE)[0].strip()
        action_text = action_text.rstrip('.')
        alternative_text = None

    return {
        'raw': text[:200],  # Truncate for storage
        'conditions_text': conditions_text,
        'action_text': action_text,
        'alternative_text': alternative_text,
        'parse_error': None
    }


# =============================================================================
# PART 2: Prolog Rule Formatting
# =============================================================================

def format_prolog_conditions(conditions):
    """Format Prolog conditions as readable text."""
    if not conditions:
        return ""

    parts = []
    for c in conditions:
        if not c or not c.get('predicate'):
            continue
        pred = c['predicate'].replace('_', ' ')
        args = c.get('args', [])
        if args:
            args_str = ', '.join(str(a) for a in args)
            parts.append(f"{pred} ({args_str})")
        else:
            parts.append(pred)

    return ' AND '.join(parts)


def format_prolog_action(action):
    """Format Prolog action as readable text."""
    if not action or not action.get('predicate'):
        return ""

    pred = action['predicate'].replace('_', ' ')
    args = action.get('args', [])
    if args:
        args_str = ', '.join(str(a) for a in args)
        return f"{pred} ({args_str})"
    return pred


# =============================================================================
# PART 3: Structural Comparison
# =============================================================================

def compare_structure(nl_rule, prolog_rule):
    """
    Compare structural properties of NL and Prolog rules.

    Returns dict with structural match info and penalty score.
    """
    issues = []
    penalty = 0.0

    # Check for parse errors
    if nl_rule.get('parse_error'):
        issues.append(f"NL parse error: {nl_rule['parse_error']}")
        penalty += 0.2

    # Check ELSE presence
    nl_has_else = nl_rule.get('alternative_text') is not None
    prolog_has_else = prolog_rule.get('alternative') is not None

    if nl_has_else != prolog_has_else:
        if nl_has_else and not prolog_has_else:
            issues.append("NL has ELSE but Prolog doesn't")
        else:
            issues.append("Prolog has ELSE but NL doesn't")
        penalty += STRUCTURE_MISMATCH_PENALTY

    # Check number of conditions (approximate from "AND" count)
    nl_cond_count = nl_rule.get('conditions_text', '').upper().count(' AND ') + 1
    prolog_cond_count = len(prolog_rule.get('conditions', []))

    if abs(nl_cond_count - prolog_cond_count) > 1:
        issues.append(f"Condition count mismatch: NL~{nl_cond_count} vs Prolog={prolog_cond_count}")
        penalty += 0.1

    return {
        'structural_match': len(issues) == 0,
        'issues': issues,
        'penalty': penalty
    }


# =============================================================================
# PART 4: Embedding-based Semantic Comparison
# =============================================================================

def get_embeddings_batch(client, texts, model="text-embedding-3-small"):
    """Get embeddings for a batch of texts."""
    if not texts:
        return []

    # Replace empty strings
    texts = [t if t and t.strip() else "[empty]" for t in texts]

    response = client.embeddings.create(
        model=model,
        input=texts
    )

    return [item.embedding for item in response.data]


def cosine_similarity(vec1, vec2):
    """Compute cosine similarity between two vectors."""
    vec1 = np.array(vec1)
    vec2 = np.array(vec2)

    dot = np.dot(vec1, vec2)
    norm1 = np.linalg.norm(vec1)
    norm2 = np.linalg.norm(vec2)

    if norm1 == 0 or norm2 == 0:
        return 0.0

    return dot / (norm1 * norm2)


def compare_semantics(client, nl_rule, prolog_rule):
    """
    Compare semantic similarity of rule parts using embeddings.

    Compares:
    - conditions (IF part)
    - action (THEN part)
    - alternative (ELSE part) if present
    """
    # Prepare texts for embedding
    texts_to_embed = []
    text_labels = []

    # NL parts
    nl_cond = nl_rule.get('conditions_text', '') or ''
    nl_action = nl_rule.get('action_text', '') or ''
    nl_alt = nl_rule.get('alternative_text')

    # Prolog parts (formatted as readable text)
    prolog_cond = format_prolog_conditions(prolog_rule.get('conditions', []))
    prolog_action = format_prolog_action(prolog_rule.get('action'))
    prolog_alt = format_prolog_action(prolog_rule.get('alternative')) if prolog_rule.get('alternative') else None

    # Add conditions
    texts_to_embed.extend([nl_cond, prolog_cond])
    text_labels.extend(['nl_cond', 'prolog_cond'])

    # Add actions
    texts_to_embed.extend([nl_action, prolog_action])
    text_labels.extend(['nl_action', 'prolog_action'])

    # Add alternatives if both present
    if nl_alt and prolog_alt:
        texts_to_embed.extend([nl_alt, prolog_alt])
        text_labels.extend(['nl_alt', 'prolog_alt'])

    # Get embeddings
    embeddings = get_embeddings_batch(client, texts_to_embed)

    # Create embedding dict
    emb_dict = {label: emb for label, emb in zip(text_labels, embeddings)}

    # Calculate similarities
    similarities = {}

    similarities['conditions'] = cosine_similarity(
        emb_dict['nl_cond'],
        emb_dict['prolog_cond']
    )

    similarities['action'] = cosine_similarity(
        emb_dict['nl_action'],
        emb_dict['prolog_action']
    )

    if 'nl_alt' in emb_dict and 'prolog_alt' in emb_dict:
        similarities['alternative'] = cosine_similarity(
            emb_dict['nl_alt'],
            emb_dict['prolog_alt']
        )

    # Calculate weighted average
    weights = {'conditions': 0.4, 'action': 0.4, 'alternative': 0.2}

    total_weight = 0
    weighted_sum = 0
    for part, sim in similarities.items():
        w = weights.get(part, 0.2)
        weighted_sum += sim * w
        total_weight += w

    avg_similarity = weighted_sum / total_weight if total_weight > 0 else 0

    return {
        'similarities': similarities,
        'weighted_average': float(avg_similarity),
        'texts_compared': {
            'nl_conditions': nl_cond[:100],
            'prolog_conditions': prolog_cond[:100],
            'nl_action': nl_action[:100],
            'prolog_action': prolog_action[:100],
        }
    }


# =============================================================================
# PART 5: Combined Verification
# =============================================================================

def verify_rule_pair(client, nl_rule, prolog_rule, row_id, rule_idx):
    """
    Perform full hybrid verification of a rule pair.
    """
    # Step 1: Structural comparison
    structure_result = compare_structure(nl_rule, prolog_rule)

    # Step 2: Semantic comparison
    semantic_result = compare_semantics(client, nl_rule, prolog_rule)

    # Step 3: Calculate final score
    raw_score = semantic_result['weighted_average']
    final_score = raw_score - structure_result['penalty']
    final_score = max(0, min(1, final_score))  # Clamp to [0, 1]

    # Determine status
    if final_score >= EMBEDDING_THRESHOLD and structure_result['structural_match']:
        status = 'pass'
    elif final_score >= EMBEDDING_THRESHOLD - 0.1:
        status = 'review'  # Borderline - needs LLM review
    else:
        status = 'fail'

    return {
        'row_id': row_id,
        'rule_index': rule_idx,
        'status': status,
        'final_score': float(final_score),
        'raw_semantic_score': float(raw_score),
        'structural_penalty': float(structure_result['penalty']),
        'structural_match': structure_result['structural_match'],
        'structural_issues': structure_result['issues'],
        'part_similarities': semantic_result['similarities'],
        'texts_compared': semantic_result['texts_compared'],
        'nl_rule_raw': nl_rule.get('raw', '')[:150],
    }


# =============================================================================
# MAIN
# =============================================================================

def load_data():
    """Load Excel and Prolog JSONL data."""
    print(f"[hybrid] Loading {EXCEL_PATH}...")
    df = pd.read_excel(EXCEL_PATH)

    print(f"[hybrid] Loading {PROLOG_JSONL}...")
    prolog_rules = {}
    with open(PROLOG_JSONL, 'r', encoding='utf-8') as f:
        for line in f:
            data = json.loads(line)
            prolog_rules[data['row_id']] = data['rules']

    return df, prolog_rules


def main():
    client = OpenAI()

    # Load data
    df, prolog_rules = load_data()
    print(f"[hybrid] Found {len(df)} rows, {len(prolog_rules)} with Prolog rules")

    all_results = []
    stats = defaultdict(int)

    # Process each row
    total_rows = min(len(df), len(prolog_rules))

    for idx, row in df.iterrows():
        if idx not in prolog_rules:
            continue

        if idx % 50 == 0:
            print(f"[hybrid] Processing row {idx}/{total_rows}...")

        # Get natural language rules
        nl_text = row.get('fixed_rule') if pd.notna(row.get('fixed_rule')) else row.get('rules', '')
        if not nl_text or pd.isna(nl_text):
            continue

        # Parse NL rules
        nl_rules = parse_nl_rules(nl_text)
        prolog = prolog_rules[idx]

        if not nl_rules or not prolog:
            continue

        # Match NL rules to Prolog rules (by index for now)
        # In practice, you might want smarter matching
        n_pairs = min(len(nl_rules), len(prolog))

        for i in range(n_pairs):
            try:
                result = verify_rule_pair(client, nl_rules[i], prolog[i], idx, i)
                all_results.append(result)
                stats[result['status']] += 1
            except Exception as e:
                print(f"[hybrid] Error at row {idx}, rule {i}: {e}")
                stats['error'] += 1

    # Generate summary statistics
    total = len(all_results)

    if total > 0:
        scores = [r['final_score'] for r in all_results]

        summary = {
            'total_rules_verified': total,
            'pass': stats['pass'],
            'review': stats['review'],
            'fail': stats['fail'],
            'error': stats['error'],
            'pass_rate': f"{(stats['pass']/total)*100:.1f}%",
            'mean_score': float(np.mean(scores)),
            'median_score': float(np.median(scores)),
            'std_score': float(np.std(scores)),
            'score_distribution': {
                '0.9-1.0 (excellent)': sum(1 for s in scores if s >= 0.9),
                '0.8-0.9 (good)': sum(1 for s in scores if 0.8 <= s < 0.9),
                '0.7-0.8 (acceptable)': sum(1 for s in scores if 0.7 <= s < 0.8),
                '0.6-0.7 (borderline)': sum(1 for s in scores if 0.6 <= s < 0.7),
                '<0.6 (poor)': sum(1 for s in scores if s < 0.6),
            },
            'threshold': EMBEDDING_THRESHOLD
        }
    else:
        summary = {'error': 'No results'}

    # Save results
    results_path = f"{OUTPUT_DIR}/hybrid_results.json"
    with open(results_path, 'w', encoding='utf-8') as f:
        json.dump(all_results, f, indent=2, ensure_ascii=False)
    print(f"[hybrid] Saved {results_path}")

    # Save summary
    summary_path = f"{OUTPUT_DIR}/hybrid_summary.json"
    with open(summary_path, 'w', encoding='utf-8') as f:
        json.dump(summary, f, indent=2)
    print(f"[hybrid] Saved {summary_path}")

    # Save cases needing review
    review_cases = [r for r in all_results if r['status'] in ['review', 'fail']]
    review_path = f"{OUTPUT_DIR}/needs_review.json"
    with open(review_path, 'w', encoding='utf-8') as f:
        json.dump(review_cases, f, indent=2, ensure_ascii=False)
    print(f"[hybrid] Saved {review_path} ({len(review_cases)} cases)")

    # Print summary
    print(f"\n[hybrid] === VERIFICATION SUMMARY ===")
    print(f"  Total rules verified: {summary.get('total_rules_verified', 0)}")
    print(f"  Pass: {summary.get('pass', 0)} ({summary.get('pass_rate', 'N/A')})")
    print(f"  Needs review: {summary.get('review', 0)}")
    print(f"  Fail: {summary.get('fail', 0)}")
    print(f"  Errors: {summary.get('error', 0)}")
    print(f"\n  Mean score: {summary.get('mean_score', 0):.3f}")
    print(f"  Median score: {summary.get('median_score', 0):.3f}")

    print(f"\n[hybrid] Score distribution:")
    for bucket, count in summary.get('score_distribution', {}).items():
        pct = (count / total * 100) if total > 0 else 0
        bar = '█' * int(pct / 2)
        print(f"  {bucket}: {count:4d} ({pct:5.1f}%) {bar}")

    if review_cases:
        print(f"\n[hybrid] Sample cases needing review:")
        for case in review_cases[:5]:
            print(f"  Row {case['row_id']}, Rule {case['rule_index']}: score={case['final_score']:.2f}")
            if case['structural_issues']:
                print(f"    Issues: {', '.join(case['structural_issues'])}")


if __name__ == "__main__":
    main()
