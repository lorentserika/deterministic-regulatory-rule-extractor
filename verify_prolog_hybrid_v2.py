#!/usr/bin/env python3
"""
Hybrid semantic verification for Prolog rules - Version 2.

Reads clean Prolog rules from rules_v2.pl (not JSONL).
Parses actual Prolog clauses into structured format.
Compares against NL rules from Excel using OpenAI embeddings.

Features:
- Parses rules_v2.pl: % Rule ROW.IDX comments, clauses, else-clauses (negation)
- Finds best NL match for each Prolog rule
- Per-row and overall statistics
- Batched embedding calls for efficiency
"""
import sys
sys.stdout.reconfigure(line_buffering=True)

import json
import os
import re
import time
import numpy as np
import pandas as pd
from pathlib import Path
from openai import OpenAI
from collections import defaultdict

# Configuration
EXCEL_PATH = "out_verify/master_rules_table_claude_verified.xlsx"
PROLOG_PL = "prolog_out/rules_v2.pl"
OUTPUT_DIR = "prolog_out/semantic_verify_hybrid_v2"

# Thresholds
EMBEDDING_THRESHOLD = 0.60
STRUCTURE_MISMATCH_PENALTY = 0.10

# Embedding API limits
MAX_BATCH_SIZE = 2048  # OpenAI max batch size for embeddings

os.makedirs(OUTPUT_DIR, exist_ok=True)


# =============================================================================
# PART 1: Prolog Rule Parsing from .pl file
# =============================================================================

def parse_prolog_term(text):
    """
    Parse a Prolog term like 'predicate(arg1, arg2)' into dict.
    Returns {'predicate': str, 'args': list[str]}
    """
    text = text.strip()
    # Match predicate(args) or just predicate
    m = re.match(r"^(\\?\+?\s*[a-z_][a-z0-9_]*)(?:\((.+)\))?$", text, re.DOTALL)
    if not m:
        return {'predicate': text, 'args': []}

    pred = m.group(1).strip()
    negated = False
    if pred.startswith('\\+'):
        negated = True
        pred = pred[2:].strip()

    args = []
    if m.group(2):
        # Parse arguments respecting nested parentheses
        args = split_prolog_args(m.group(2))

    return {'predicate': pred, 'args': args, 'negated': negated}


def split_prolog_args(args_str):
    """Split Prolog arguments by comma, respecting nested parentheses and quotes."""
    args = []
    depth = 0
    current = []
    in_quote = False
    quote_char = None

    for ch in args_str:
        if in_quote:
            current.append(ch)
            if ch == quote_char:
                in_quote = False
            continue

        if ch in ("'", '"'):
            in_quote = True
            quote_char = ch
            current.append(ch)
        elif ch == '(':
            depth += 1
            current.append(ch)
        elif ch == ')':
            depth -= 1
            current.append(ch)
        elif ch == ',' and depth == 0:
            args.append(''.join(current).strip())
            current = []
        else:
            current.append(ch)

    if current:
        args.append(''.join(current).strip())

    return args


def parse_prolog_clause(clause_text):
    """
    Parse a single Prolog clause like:
      'head(A, B) :- cond1(A), cond2(B).'
    Returns dict with 'head' and 'body' (list of terms).
    """
    clause_text = clause_text.strip().rstrip('.')

    # Split head :- body
    parts = clause_text.split(':-', 1)
    head_str = parts[0].strip()
    head = parse_prolog_term(head_str)

    body = []
    if len(parts) > 1:
        body_str = parts[1].strip()
        # Split body by comma, respecting parentheses
        body_terms = split_prolog_args(body_str)
        for term_str in body_terms:
            term_str = term_str.strip()
            if term_str:
                body.append(parse_prolog_term(term_str))

    return {'head': head, 'body': body}


def load_prolog_rules(pl_path):
    """
    Parse rules_v2.pl and return dict: row_id -> list of rule dicts.

    Each rule dict has:
      - rule_index: int
      - domain: str
      - conditions: list[dict] (body terms)
      - action: dict (head term)
      - alternative: dict or None (head of else-clause)
      - raw_clause: str
      - raw_else_clause: str or None
    """
    rules_by_row = defaultdict(list)

    with open(pl_path, 'r', encoding='utf-8') as f:
        lines = f.readlines()

    i = 0
    while i < len(lines):
        line = lines[i].strip()

        # Look for rule marker: % Rule ROW.IDX (domain: DOMAIN)
        m = re.match(r'^% Rule (\d+)\.(\d+)\s*\(domain:\s*(\w+)\)', line)
        if not m:
            i += 1
            continue

        row_id = int(m.group(1))
        rule_idx = int(m.group(2))
        domain = m.group(3)

        # Next line should be the main clause
        i += 1
        if i >= len(lines):
            break

        clause_line = lines[i].strip()
        if not clause_line or clause_line.startswith('%') or clause_line.startswith(':'):
            i += 1
            continue

        # Parse main clause
        parsed = parse_prolog_clause(clause_line)

        # Check for else clause on next line (negated condition with \+)
        alternative = None
        raw_else = None
        if i + 1 < len(lines):
            next_line = lines[i + 1].strip()
            if next_line and not next_line.startswith('%') and not next_line.startswith(':'):
                if '\\+' in next_line:
                    else_parsed = parse_prolog_clause(next_line)
                    alternative = else_parsed['head']
                    raw_else = next_line
                    i += 1  # Skip else line

        # Build conditions from body
        conditions = []
        for term in parsed['body']:
            conditions.append({
                'predicate': term['predicate'],
                'args': term['args'],
                'negated': term.get('negated', False),
            })

        rule = {
            'rule_index': rule_idx,
            'domain': domain,
            'conditions': conditions,
            'action': {
                'predicate': parsed['head']['predicate'],
                'args': parsed['head']['args'],
            },
            'alternative': {
                'predicate': alternative['predicate'],
                'args': alternative['args'],
            } if alternative else None,
            'raw_clause': clause_line,
            'raw_else_clause': raw_else,
        }

        rules_by_row[row_id].append(rule)
        i += 1

    return dict(rules_by_row)


# =============================================================================
# PART 2: NL Rule Parsing
# =============================================================================

def parse_nl_rules(text):
    """Parse natural language IF-THEN-ELSE rules into structured format."""
    if not text or pd.isna(text):
        return []

    rules = []
    pattern = r'(?:^|\n|(?<=\. )|(?<=; ))IF '
    parts = re.split(pattern, text, flags=re.IGNORECASE)

    for part in parts:
        part = part.strip()
        if not part:
            continue
        if not part.upper().startswith('IF '):
            part = 'IF ' + part
        rule = parse_single_nl_rule(part)
        if rule:
            rule['nl_index'] = len(rules)
            rules.append(rule)

    return rules


def parse_single_nl_rule(text):
    """Parse a single IF-THEN-ELSE rule."""
    text = text.strip()

    then_pattern = r'[,\s]+THEN\s+'
    else_pattern = r'[,\s]+ELSE\s+'

    then_match = re.search(then_pattern, text, re.IGNORECASE)
    if not then_match:
        return {
            'raw': text[:300],
            'conditions_text': text,
            'action_text': '',
            'alternative_text': None,
            'parse_error': 'no_then_found'
        }

    conditions_text = text[:then_match.start()].strip()
    conditions_text = re.sub(r'^IF\s+', '', conditions_text, flags=re.IGNORECASE).strip()

    rest = text[then_match.end():].strip()
    else_match = re.search(else_pattern, rest, re.IGNORECASE)

    if else_match:
        action_text = rest[:else_match.start()].strip()
        alternative_text = rest[else_match.end():].strip()
        alternative_text = re.split(r'\.\s*IF\s', alternative_text, flags=re.IGNORECASE)[0].strip()
        alternative_text = alternative_text.rstrip('.')
    else:
        action_text = rest.strip()
        action_text = re.split(r'\.\s*IF\s', action_text, flags=re.IGNORECASE)[0].strip()
        action_text = action_text.rstrip('.')
        alternative_text = None

    return {
        'raw': text[:300],
        'conditions_text': conditions_text,
        'action_text': action_text,
        'alternative_text': alternative_text,
        'parse_error': None
    }


# =============================================================================
# PART 3: Prolog Rule Formatting (for embedding comparison)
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
        neg = "NOT " if c.get('negated') else ""
        args = c.get('args', [])
        if args:
            args_str = ', '.join(str(a) for a in args)
            parts.append(f"{neg}{pred} ({args_str})")
        else:
            parts.append(f"{neg}{pred}")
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


def format_prolog_rule_full(rule):
    """Format entire Prolog rule as readable IF-THEN-ELSE text."""
    cond = format_prolog_conditions(rule.get('conditions', []))
    action = format_prolog_action(rule.get('action'))
    alt = format_prolog_action(rule.get('alternative'))

    result = f"IF {cond} THEN {action}"
    if alt:
        result += f" ELSE {alt}"
    return result


# =============================================================================
# PART 4: Embeddings
# =============================================================================

def get_embeddings_batch(client, texts, model="text-embedding-3-small"):
    """Get embeddings for a batch of texts, handling API limits."""
    if not texts:
        return []

    texts = [t if t and t.strip() else "[empty]" for t in texts]

    all_embeddings = []
    for start in range(0, len(texts), MAX_BATCH_SIZE):
        batch = texts[start:start + MAX_BATCH_SIZE]
        response = client.embeddings.create(model=model, input=batch)
        all_embeddings.extend([item.embedding for item in response.data])

    return all_embeddings


def cosine_similarity(vec1, vec2):
    """Compute cosine similarity between two vectors."""
    vec1 = np.array(vec1)
    vec2 = np.array(vec2)

    dot = np.dot(vec1, vec2)
    norm1 = np.linalg.norm(vec1)
    norm2 = np.linalg.norm(vec2)

    if norm1 == 0 or norm2 == 0:
        return 0.0

    return float(dot / (norm1 * norm2))


# =============================================================================
# PART 5: Smart Matching
# =============================================================================

def compute_all_similarities(client, nl_rules, prolog_rules):
    """
    Compute similarity matrix between all NL rules and all Prolog rules.
    Returns matrix[prolog_idx][nl_idx] = similarity score
    """
    if not nl_rules or not prolog_rules:
        return None, [], []

    nl_texts = []
    for nl in nl_rules:
        full_text = f"IF {nl.get('conditions_text', '')} THEN {nl.get('action_text', '')}"
        if nl.get('alternative_text'):
            full_text += f" ELSE {nl['alternative_text']}"
        nl_texts.append(full_text)

    prolog_texts = [format_prolog_rule_full(p) for p in prolog_rules]

    # Get embeddings for all texts in one batch
    all_texts = nl_texts + prolog_texts
    embeddings = get_embeddings_batch(client, all_texts)

    nl_embeddings = embeddings[:len(nl_texts)]
    prolog_embeddings = embeddings[len(nl_texts):]

    similarity_matrix = []
    for p_emb in prolog_embeddings:
        row = [cosine_similarity(p_emb, nl_emb) for nl_emb in nl_embeddings]
        similarity_matrix.append(row)

    return similarity_matrix, nl_texts, prolog_texts


def find_best_matches(similarity_matrix):
    """For each Prolog rule, find the best matching NL rule."""
    if similarity_matrix is None:
        return []

    matches = []
    for prolog_idx, sims in enumerate(similarity_matrix):
        best_nl_idx = int(np.argmax(sims))
        best_sim = sims[best_nl_idx]
        matches.append({
            'prolog_idx': prolog_idx,
            'best_nl_idx': best_nl_idx,
            'similarity': float(best_sim),
            'all_similarities': [float(s) for s in sims]
        })

    return matches


# =============================================================================
# PART 6: Structural Comparison
# =============================================================================

def compare_structure(nl_rule, prolog_rule):
    """Compare structural properties."""
    issues = []
    penalty = 0.0

    if nl_rule.get('parse_error'):
        issues.append(f"NL parse error: {nl_rule['parse_error']}")
        penalty += 0.15

    nl_has_else = nl_rule.get('alternative_text') is not None
    prolog_has_else = prolog_rule.get('alternative') is not None

    if nl_has_else != prolog_has_else:
        if nl_has_else and not prolog_has_else:
            issues.append("NL has ELSE but Prolog doesn't")
        else:
            issues.append("Prolog has ELSE but NL doesn't")
        penalty += STRUCTURE_MISMATCH_PENALTY

    return {
        'structural_match': len(issues) == 0,
        'issues': issues,
        'penalty': penalty
    }


# =============================================================================
# PART 7: Row Verification
# =============================================================================

def verify_row(client, row_id, nl_rules, prolog_rules):
    """
    Verify all Prolog rules for a single row.
    Returns list of verification results for each Prolog rule.
    """
    results = []

    if not nl_rules or not prolog_rules:
        return results

    sim_matrix, nl_texts, prolog_texts = compute_all_similarities(
        client, nl_rules, prolog_rules
    )

    if sim_matrix is None:
        return results

    matches = find_best_matches(sim_matrix)

    for match in matches:
        prolog_idx = match['prolog_idx']
        best_nl_idx = match['best_nl_idx']
        similarity = match['similarity']

        prolog_rule = prolog_rules[prolog_idx]
        nl_rule = nl_rules[best_nl_idx]

        structure = compare_structure(nl_rule, prolog_rule)

        final_score = similarity - structure['penalty']
        final_score = max(0, min(1, final_score))

        if final_score >= EMBEDDING_THRESHOLD:
            status = 'pass'
        elif final_score >= EMBEDDING_THRESHOLD - 0.10:
            status = 'review'
        else:
            status = 'fail'

        result = {
            'row_id': row_id,
            'prolog_rule_index': prolog_rule['rule_index'],
            'rule_id': f"R{row_id:04d}_P{prolog_rule['rule_index']:03d}",
            'domain': prolog_rule.get('domain', ''),
            'matched_nl_index': best_nl_idx,
            'match_id': f"R{row_id:04d}_NL{best_nl_idx:03d}",
            'status': status,
            'final_score': float(final_score),
            'raw_similarity': float(similarity),
            'structural_penalty': float(structure['penalty']),
            'structural_match': structure['structural_match'],
            'structural_issues': structure['issues'],
            'alternative_nl_scores': match['all_similarities'],
            'prolog_text': prolog_texts[prolog_idx][:300],
            'matched_nl_text': nl_texts[best_nl_idx][:300],
            'nl_conditions': nl_rule.get('conditions_text', '')[:150],
            'nl_action': nl_rule.get('action_text', '')[:150],
            'prolog_conditions': format_prolog_conditions(
                prolog_rule.get('conditions', [])
            )[:150],
            'prolog_action': format_prolog_action(
                prolog_rule.get('action')
            )[:150],
            'raw_clause': prolog_rule.get('raw_clause', '')[:300],
            'raw_else_clause': prolog_rule.get('raw_else_clause', '')[:300]
            if prolog_rule.get('raw_else_clause') else None,
        }

        results.append(result)

    return results


# =============================================================================
# PART 8: Main
# =============================================================================

def load_data():
    """Load Excel and parse Prolog .pl file."""
    print(f"[hybrid-v2] Loading {EXCEL_PATH}...")
    df = pd.read_excel(EXCEL_PATH)

    print(f"[hybrid-v2] Parsing {PROLOG_PL}...")
    prolog_rules = load_prolog_rules(PROLOG_PL)

    return df, prolog_rules


def main():
    client = OpenAI()

    df, prolog_rules_by_row = load_data()
    print(f"[hybrid-v2] Excel rows: {len(df)}")
    print(f"[hybrid-v2] Prolog rows with rules: {len(prolog_rules_by_row)}")

    total_prolog_rules = sum(len(rules) for rules in prolog_rules_by_row.values())
    print(f"[hybrid-v2] Total Prolog rules to verify: {total_prolog_rules}")

    all_results = []
    row_summaries = []
    stats = defaultdict(int)
    processed_rules = 0
    t_start = time.time()

    for idx, row in df.iterrows():
        if idx not in prolog_rules_by_row:
            continue

        if idx % 50 == 0:
            elapsed = time.time() - t_start
            rate = processed_rules / elapsed if elapsed > 0 else 0
            print(
                f"[hybrid-v2] Row {idx}... "
                f"({processed_rules}/{total_prolog_rules} rules, "
                f"{rate:.1f} rules/s)"
            )

        # Best NL text: prefer fixed_rule, fall back to rules
        nl_text = (
            row.get('fixed_rule')
            if pd.notna(row.get('fixed_rule'))
            else row.get('rules', '')
        )
        if not nl_text or pd.isna(nl_text):
            continue

        nl_rules = parse_nl_rules(nl_text)
        prolog_rules = prolog_rules_by_row[idx]

        if not prolog_rules:
            continue

        try:
            row_results = verify_row(client, idx, nl_rules, prolog_rules)

            for result in row_results:
                all_results.append(result)
                stats[result['status']] += 1
                processed_rules += 1

            if row_results:
                row_scores = [r['final_score'] for r in row_results]
                row_summary = {
                    'row_id': idx,
                    'n_nl_rules': len(nl_rules),
                    'n_prolog_rules': len(prolog_rules),
                    'n_verified': len(row_results),
                    'mean_score': float(np.mean(row_scores)),
                    'min_score': float(np.min(row_scores)),
                    'max_score': float(np.max(row_scores)),
                    'n_pass': sum(
                        1 for r in row_results if r['status'] == 'pass'
                    ),
                    'n_review': sum(
                        1 for r in row_results if r['status'] == 'review'
                    ),
                    'n_fail': sum(
                        1 for r in row_results if r['status'] == 'fail'
                    ),
                }
                row_summaries.append(row_summary)

        except Exception as e:
            print(f"[hybrid-v2] Error at row {idx}: {e}")
            stats['error'] += 1

    # ---- Overall statistics ----
    total = len(all_results)
    elapsed_total = time.time() - t_start

    if total > 0:
        scores = [r['final_score'] for r in all_results]

        summary = {
            'total_prolog_rules_verified': total,
            'pass': stats['pass'],
            'review': stats['review'],
            'fail': stats['fail'],
            'error': stats['error'],
            'pass_rate': f"{(stats['pass']/total)*100:.1f}%",
            'pass_review_rate': (
                f"{((stats['pass']+stats['review'])/total)*100:.1f}%"
            ),
            'mean_score': float(np.mean(scores)),
            'median_score': float(np.median(scores)),
            'std_score': float(np.std(scores)),
            'min_score': float(np.min(scores)),
            'max_score': float(np.max(scores)),
            'score_distribution': {
                '0.9-1.0 (excellent)': sum(1 for s in scores if s >= 0.9),
                '0.8-0.9 (good)': sum(
                    1 for s in scores if 0.8 <= s < 0.9
                ),
                '0.7-0.8 (acceptable)': sum(
                    1 for s in scores if 0.7 <= s < 0.8
                ),
                '0.6-0.7 (borderline)': sum(
                    1 for s in scores if 0.6 <= s < 0.7
                ),
                '0.5-0.6 (poor)': sum(
                    1 for s in scores if 0.5 <= s < 0.6
                ),
                '<0.5 (very poor)': sum(1 for s in scores if s < 0.5),
            },
            'threshold': EMBEDDING_THRESHOLD,
            'total_rows_processed': len(row_summaries),
            'elapsed_seconds': round(elapsed_total, 1),
        }

        row_means = [r['mean_score'] for r in row_summaries]
        summary['row_level_stats'] = {
            'mean_of_row_means': float(np.mean(row_means)),
            'rows_with_all_pass': sum(
                1 for r in row_summaries
                if r['n_fail'] == 0 and r['n_review'] == 0
            ),
            'rows_with_any_fail': sum(
                1 for r in row_summaries if r['n_fail'] > 0
            ),
        }
    else:
        summary = {'error': 'No results'}

    # ---- Save outputs ----
    results_path = f"{OUTPUT_DIR}/all_results.json"
    with open(results_path, 'w', encoding='utf-8') as f:
        json.dump(all_results, f, indent=2, ensure_ascii=False)
    print(f"[hybrid-v2] Saved {results_path}")

    row_summaries_path = f"{OUTPUT_DIR}/row_summaries.json"
    with open(row_summaries_path, 'w', encoding='utf-8') as f:
        json.dump(row_summaries, f, indent=2)
    print(f"[hybrid-v2] Saved {row_summaries_path}")

    summary_path = f"{OUTPUT_DIR}/summary.json"
    with open(summary_path, 'w', encoding='utf-8') as f:
        json.dump(summary, f, indent=2)
    print(f"[hybrid-v2] Saved {summary_path}")

    review_cases = [
        r for r in all_results if r['status'] in ['review', 'fail']
    ]
    review_path = f"{OUTPUT_DIR}/needs_review.json"
    with open(review_path, 'w', encoding='utf-8') as f:
        json.dump(review_cases, f, indent=2, ensure_ascii=False)
    print(f"[hybrid-v2] Saved {review_path} ({len(review_cases)} cases)")

    results_df = pd.DataFrame(all_results)
    csv_path = f"{OUTPUT_DIR}/all_results.csv"
    results_df.to_csv(csv_path, index=False, encoding='utf-8-sig')
    print(f"[hybrid-v2] Saved {csv_path}")

    row_summaries_df = pd.DataFrame(row_summaries)
    row_csv_path = f"{OUTPUT_DIR}/row_summaries.csv"
    row_summaries_df.to_csv(row_csv_path, index=False, encoding='utf-8-sig')
    print(f"[hybrid-v2] Saved {row_csv_path}")

    # ---- Print summary ----
    print(f"\n[hybrid-v2] === VERIFICATION SUMMARY ===")
    print(f"  Total Prolog rules verified: "
          f"{summary.get('total_prolog_rules_verified', 0)}")
    print(f"  Rows processed: {summary.get('total_rows_processed', 0)}")
    print(f"  Pass (>={EMBEDDING_THRESHOLD}): "
          f"{summary.get('pass', 0)} ({summary.get('pass_rate', 'N/A')})")
    print(f"  Review: {summary.get('review', 0)}")
    print(f"  Fail: {summary.get('fail', 0)}")
    print(f"  Pass+Review rate: {summary.get('pass_review_rate', 'N/A')}")
    print(f"\n  Mean score: {summary.get('mean_score', 0):.3f}")
    print(f"  Median score: {summary.get('median_score', 0):.3f}")
    print(f"  Std: {summary.get('std_score', 0):.3f}")
    print(f"  Time: {elapsed_total:.0f}s")

    print(f"\n[hybrid-v2] Score distribution:")
    for bucket, count in summary.get('score_distribution', {}).items():
        pct = (count / total * 100) if total > 0 else 0
        print(f"  {bucket}: {count} ({pct:.1f}%)")

    if 'row_level_stats' in summary:
        print(f"\n[hybrid-v2] Row-level statistics:")
        rls = summary['row_level_stats']
        print(f"  Mean of row means: "
              f"{rls.get('mean_of_row_means', 0):.3f}")
        print(f"  Rows with all pass: "
              f"{rls.get('rows_with_all_pass', 0)}")
        print(f"  Rows with any fail: "
              f"{rls.get('rows_with_any_fail', 0)}")


if __name__ == "__main__":
    main()
