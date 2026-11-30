#!/usr/bin/env python3
"""
Complete per-rule ELSE filler analysis for ALL rules in fixed_rule and claude_fixed_rule.

Outputs:
  1. Console: full statistics report
  2. prolog_out/semantic_verify_embed/else_analysis_all_rules.xlsx
     Sheet "rules"        – every individual rule with filler flags, matched text, cleaned text
     Sheet "rows_summary" – per-row cross-comparison (fixed vs claude)
     Sheet "patterns"     – all unique filler patterns ranked by frequency
"""

import re
import pandas as pd

EXCEL_PATH = "out_verify/master_rules_table_claude_verified.xlsx"
OUTPUT_DIR = "prolog_out/semantic_verify_embed"
OUTPUT_XLSX = f"{OUTPUT_DIR}/else_analysis_all_rules.xlsx"

# Same regex used in verify_prolog_embeddings.py
_ELSE_FILLER_RE = re.compile(
    r"\bELSE\s+"
    r"(?:"
    r"the ORIGINAL[^.;]*"
    r"|no (?:specific |alternative )?(?:action|guidance|recommendation)[^.;]*"
    r"(?:in the ORIGINAL[^.;]*)?"
    r")"
    r"[.;]?\s*",
    re.IGNORECASE,
)


def split_rules(text):
    """Split rule cell into individual IF-rules (raw, before cleaning)."""
    if not text or pd.isna(text):
        return []
    text = str(text).strip()
    if "IF " in text:
        parts = text.split("IF ")
        return [("IF " + p.strip()) for p in parts[1:] if p.strip()]
    return [r.strip() for r in text.split(';')
            if r.strip() and r.strip().upper().startswith("IF ")]


def clean_rule(text):
    """Remove ELSE filler, return cleaned text."""
    return _ELSE_FILLER_RE.sub("", text).strip()


def extract_filler(text):
    """Return all matched filler substrings from rule text."""
    return [m.strip() for m in _ELSE_FILLER_RE.findall(str(text))]


def analyse_column(df, col_name):
    """Analyse every rule in a column, return list of per-rule dicts."""
    records = []
    for row_id, row in df.iterrows():
        cell = row[col_name]
        if pd.isna(cell) or not str(cell).strip():
            continue
        rules = split_rules(cell)
        if not rules:
            # Row has text but no parseable IF-rules
            records.append({
                'row_id': row_id,
                'source': col_name,
                'rule_index': 0,
                'original_rule': str(cell).strip()[:500],
                'has_filler': False,
                'filler_matched': '',
                'cleaned_rule': str(cell).strip()[:500],
                'chars_removed': 0,
                'rule_empty_after_clean': False,
                'has_else': 'ELSE' in str(cell).upper(),
                'has_else_with_original': bool(re.search(r'\bORIGINAL\b', str(cell), re.I)),
            })
            continue
        for ri, rule in enumerate(rules):
            fillers = extract_filler(rule)
            cleaned = clean_rule(rule)
            filler_text = ' | '.join(fillers) if fillers else ''
            records.append({
                'row_id': row_id,
                'source': col_name,
                'rule_index': ri,
                'original_rule': rule,
                'has_filler': len(fillers) > 0,
                'filler_matched': filler_text,
                'cleaned_rule': cleaned,
                'chars_removed': len(rule) - len(cleaned),
                'rule_empty_after_clean': len(cleaned) == 0,
                'has_else': 'ELSE' in rule.upper(),
                'has_else_with_original': bool(re.search(r'\bORIGINAL\b', rule, re.I)),
            })
    return records


def build_row_summary(df, fixed_records, claude_records):
    """Build per-row cross-comparison summary."""
    # Index by row_id
    def group_by_row(records):
        d = {}
        for r in records:
            d.setdefault(r['row_id'], []).append(r)
        return d

    fixed_by_row = group_by_row(fixed_records)
    claude_by_row = group_by_row(claude_records)
    all_rows = sorted(set(list(fixed_by_row.keys()) + list(claude_by_row.keys())))

    rows = []
    for row_id in all_rows:
        fr = fixed_by_row.get(row_id, [])
        cr = claude_by_row.get(row_id, [])

        f_total = len(fr)
        f_filler = sum(1 for r in fr if r['has_filler'])
        f_else = sum(1 for r in fr if r['has_else'])
        f_else_orig = sum(1 for r in fr if r['has_else_with_original'])
        f_empty = sum(1 for r in fr if r['rule_empty_after_clean'])

        c_total = len(cr)
        c_filler = sum(1 for r in cr if r['has_filler'])
        c_else = sum(1 for r in cr if r['has_else'])
        c_else_orig = sum(1 for r in cr if r['has_else_with_original'])
        c_empty = sum(1 for r in cr if r['rule_empty_after_clean'])

        # Cross-comparison category
        f_has = f_filler > 0
        c_has = c_filler > 0
        if c_total == 0:
            cross = 'fixed_only'
        elif f_has and not c_has:
            cross = 'fixed_filler_claude_clean'
        elif f_has and c_has:
            cross = 'both_filler'
        elif not f_has and c_has:
            cross = 'fixed_clean_claude_filler'
        else:
            cross = 'both_clean'

        rows.append({
            'row_id': row_id,
            'fixed_rules': f_total,
            'fixed_with_filler': f_filler,
            'fixed_with_else': f_else,
            'fixed_else_mentions_original': f_else_orig,
            'fixed_empty_after_clean': f_empty,
            'claude_rules': c_total,
            'claude_with_filler': c_filler,
            'claude_with_else': c_else,
            'claude_else_mentions_original': c_else_orig,
            'claude_empty_after_clean': c_empty,
            'cross_category': cross,
        })
    return rows


def build_pattern_table(records):
    """Build pattern frequency table from all records."""
    patterns = {}
    for r in records:
        if not r['has_filler']:
            continue
        for filler in r['filler_matched'].split(' | '):
            filler = filler.strip()
            if not filler:
                continue
            key = re.sub(r'\s+', ' ', filler.lower().strip())
            if key not in patterns:
                patterns[key] = {
                    'pattern': key,
                    'count_fixed': 0,
                    'count_claude': 0,
                    'example': filler,
                }
            if r['source'] == 'fixed_rule':
                patterns[key]['count_fixed'] += 1
            else:
                patterns[key]['count_claude'] += 1

    rows = []
    for p in patterns.values():
        p['count_total'] = p['count_fixed'] + p['count_claude']
        if p['count_fixed'] > 0 and p['count_claude'] > 0:
            p['appears_in'] = 'both'
        elif p['count_fixed'] > 0:
            p['appears_in'] = 'fixed_only'
        else:
            p['appears_in'] = 'claude_only'
        rows.append(p)
    return sorted(rows, key=lambda x: -x['count_total'])


def pct(n, total):
    return f"{n/max(total,1)*100:.1f}%"


def main():
    import os
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    print(f"Loading {EXCEL_PATH} ...")
    df = pd.read_excel(EXCEL_PATH)
    total_rows = len(df)
    print(f"  Rows: {total_rows}")

    # -- Per-rule analysis --------------------------------------------
    print("Analysing fixed_rule ...")
    fixed_records = analyse_column(df, 'fixed_rule')
    print(f"  -> {len(fixed_records):,} individual rules")

    print("Analysing claude_fixed_rule ...")
    claude_records = analyse_column(df, 'claude_fixed_rule')
    print(f"  -> {len(claude_records):,} individual rules")

    all_records = fixed_records + claude_records

    # -- Per-row summary ----------------------------------------------
    print("Building row summary ...")
    row_summary = build_row_summary(df, fixed_records, claude_records)

    # -- Pattern table ------------------------------------------------
    pattern_table = build_pattern_table(all_records)

    # -- Write Excel --------------------------------------------------
    print(f"Writing {OUTPUT_XLSX} ...")
    df_rules = pd.DataFrame(all_records)
    df_rows = pd.DataFrame(row_summary)
    df_pats = pd.DataFrame(pattern_table)

    with pd.ExcelWriter(OUTPUT_XLSX, engine='openpyxl') as writer:
        df_rules.to_excel(writer, sheet_name='rules', index=False)
        df_rows.to_excel(writer, sheet_name='rows_summary', index=False)
        df_pats.to_excel(writer, sheet_name='patterns', index=False)
    print(f"  -> Saved ({len(df_rules):,} rules, {len(df_rows):,} rows, {len(df_pats):,} patterns)")

    # -- Console report -----------------------------------------------
    sep = "=" * 70
    hr = "-" * 70

    # Helper aggregations
    f_total = len(fixed_records)
    f_filler = sum(1 for r in fixed_records if r['has_filler'])
    f_else = sum(1 for r in fixed_records if r['has_else'])
    f_else_orig = sum(1 for r in fixed_records if r['has_else_with_original'])
    f_empty = sum(1 for r in fixed_records if r['rule_empty_after_clean'])
    f_clean = f_total - f_filler

    c_total = len(claude_records)
    c_filler = sum(1 for r in claude_records if r['has_filler'])
    c_else = sum(1 for r in claude_records if r['has_else'])
    c_else_orig = sum(1 for r in claude_records if r['has_else_with_original'])
    c_empty = sum(1 for r in claude_records if r['rule_empty_after_clean'])
    c_clean = c_total - c_filler

    f_rows = sum(1 for r in row_summary if r['fixed_rules'] > 0)
    f_rows_filler = sum(1 for r in row_summary if r['fixed_with_filler'] > 0)
    c_rows = sum(1 for r in row_summary if r['claude_rules'] > 0)
    c_rows_filler = sum(1 for r in row_summary if r['claude_with_filler'] > 0)

    print(f"\n{sep}")
    print("  COMPLETE ELSE FILLER PATTERN ANALYSIS — ALL RULES")
    print(f"{sep}")

    # -- 1. Overall ---------------------------------------------------
    print(f"\n1. OVERALL")
    print(f"   Excel rows:          {total_rows:,}")
    print(f"   Total rules parsed:  {f_total + c_total:,}  (fixed: {f_total:,}, claude: {c_total:,})")

    # -- 2. fixed_rule detail -----------------------------------------
    print(f"\n{hr}")
    print(f"2. FIXED_RULE — ALL {f_total:,} RULES")
    print(f"{hr}")
    print(f"   Rules with any ELSE clause:       {f_else:>6,}  ({pct(f_else, f_total)})")
    print(f"   Rules with ELSE mentioning ORIG:  {f_else_orig:>6,}  ({pct(f_else_orig, f_total)})")
    print(f"   Rules matched by filler regex:    {f_filler:>6,}  ({pct(f_filler, f_total)})")
    print(f"   Rules clean (no filler):          {f_clean:>6,}  ({pct(f_clean, f_total)})")
    print(f"   Rules empty after filler removal: {f_empty:>6,}  ({pct(f_empty, f_total)})")
    print(f"   Rows affected (at least 1 rule):  {f_rows_filler:>6,}  / {f_rows:,} rows ({pct(f_rows_filler, f_rows)})")

    # -- 3. claude_fixed_rule detail ----------------------------------
    print(f"\n{hr}")
    print(f"3. CLAUDE_FIXED_RULE — ALL {c_total:,} RULES")
    print(f"{hr}")
    print(f"   Rules with any ELSE clause:       {c_else:>6,}  ({pct(c_else, c_total)})")
    print(f"   Rules with ELSE mentioning ORIG:  {c_else_orig:>6,}  ({pct(c_else_orig, c_total)})")
    print(f"   Rules matched by filler regex:    {c_filler:>6,}  ({pct(c_filler, c_total)})")
    print(f"   Rules clean (no filler):          {c_clean:>6,}  ({pct(c_clean, c_total)})")
    print(f"   Rules empty after filler removal: {c_empty:>6,}  ({pct(c_empty, c_total)})")
    print(f"   Rows affected (at least 1 rule):  {c_rows_filler:>6,}  / {c_rows:,} rows ({pct(c_rows_filler, c_rows)})")

    # -- 4. Cross-comparison ------------------------------------------
    cross_cats = {}
    for r in row_summary:
        cross_cats[r['cross_category']] = cross_cats.get(r['cross_category'], 0) + 1

    both_count = sum(1 for r in row_summary if r['claude_rules'] > 0)
    fc = cross_cats.get('fixed_filler_claude_clean', 0)
    bf = cross_cats.get('both_filler', 0)
    cf = cross_cats.get('fixed_clean_claude_filler', 0)
    bc = cross_cats.get('both_clean', 0)
    fo = cross_cats.get('fixed_only', 0)

    print(f"\n{hr}")
    print(f"4. CROSS-COMPARISON — ROWS WITH BOTH COLUMNS: {both_count:,}")
    print(f"{hr}")
    print(f"   fixed has filler, claude CLEAN:   {fc:>5}  ({pct(fc, both_count)})")
    print(f"   BOTH have filler:                 {bf:>5}  ({pct(bf, both_count)})")
    print(f"   fixed clean, claude has filler:   {cf:>5}  ({pct(cf, both_count)})")
    print(f"   BOTH clean (no filler):           {bc:>5}  ({pct(bc, both_count)})")
    print(f"   fixed_rule only (no claude):      {fo:>5}")

    if fc + bf > 0:
        print(f"\n   -> When fixed had filler, claude was already clean: {pct(fc, fc+bf)}")
    if cf > 0:
        print(f"   -> When claude had filler but fixed didn't: {cf} rows")

    # -- 5. All unique patterns ---------------------------------------
    print(f"\n{hr}")
    print(f"5. ALL UNIQUE FILLER PATTERNS ({len(pattern_table)} distinct)")
    print(f"{hr}")
    for i, p in enumerate(pattern_table, 1):
        print(f"   {i:>3}. ({p['count_total']:>4}x) [{p['appears_in']:12s}]"
              f"  fixed={p['count_fixed']:>4}  claude={p['count_claude']:>3}"
              f"  │ {p['pattern'][:70]}")

    # -- 6. Rules with ELSE but NOT caught by regex -------------------
    f_else_not_caught = [r for r in fixed_records if r['has_else'] and not r['has_filler']]
    c_else_not_caught = [r for r in claude_records if r['has_else'] and not r['has_filler']]

    print(f"\n{hr}")
    print(f"6. RULES WITH ELSE *NOT* CAUGHT BY FILLER REGEX (legitimate ELSE)")
    print(f"{hr}")
    print(f"   fixed_rule:        {len(f_else_not_caught):,}  (these have real ELSE branches)")
    print(f"   claude_fixed_rule: {len(c_else_not_caught):,}")

    # Show sample of uncaught ELSE patterns
    else_snippets = set()
    for r in (f_else_not_caught + c_else_not_caught)[:500]:
        m = re.search(r'\bELSE\b[^.;]{0,80}', r['original_rule'], re.I)
        if m:
            else_snippets.add(m.group().strip())
    sorted_snippets = sorted(else_snippets)[:20]
    if sorted_snippets:
        print(f"\n   Sample legitimate ELSE clauses:")
        for s in sorted_snippets:
            print(f"     • {s[:100]}")

    # -- 7. Summary table ---------------------------------------------
    print(f"\n{hr}")
    print(f"7. SUMMARY TABLE")
    print(f"{hr}")
    print(f"   {'':30s} {'fixed_rule':>12s}  {'claude':>12s}")
    print(f"   {'':30s} {'-'*12:>12s}  {'-'*12:>12s}")
    print(f"   {'Total rules':30s} {f_total:>12,}  {c_total:>12,}")
    print(f"   {'With any ELSE':30s} {f_else:>12,}  {c_else:>12,}")
    print(f"   {'ELSE mentions ORIGINAL':30s} {f_else_orig:>12,}  {c_else_orig:>12,}")
    print(f"   {'Filler regex matched':30s} {f_filler:>12,}  {c_filler:>12,}")
    print(f"   {'  % of total':30s} {pct(f_filler,f_total):>12s}  {pct(c_filler,c_total):>12s}")
    print(f"   {'Clean (no filler)':30s} {f_clean:>12,}  {c_clean:>12,}")
    print(f"   {'  % of total':30s} {pct(f_clean,f_total):>12s}  {pct(c_clean,c_total):>12s}")
    print(f"   {'Legitimate ELSE (not filler)':30s} {len(f_else_not_caught):>12,}  {len(c_else_not_caught):>12,}")
    print(f"   {'Empty after clean':30s} {f_empty:>12,}  {c_empty:>12,}")

    print(f"\n{sep}")
    print(f"  Output: {OUTPUT_XLSX}")
    print(f"{sep}")


if __name__ == "__main__":
    main()
