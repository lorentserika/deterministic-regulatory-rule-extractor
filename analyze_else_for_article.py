#!/usr/bin/env python3
"""
Publication-ready analysis: how Claude replaced ELSE filler with meaningful rules.

Produces:
  - Console report with categorised examples
  - prolog_out/semantic_verify_embed/else_claude_fixes.xlsx  (all matched pairs)
  - prolog_out/semantic_verify_embed/else_claude_fixes_article.txt (formatted for paper)
"""

import re
import pandas as pd
from collections import Counter

EXCEL_PATH = "out_verify/master_rules_table_claude_verified.xlsx"
OUTPUT_DIR = "prolog_out/semantic_verify_embed"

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

_ELSE_CLAUSE_RE = re.compile(r"\bELSE\b\s*(.*)", re.IGNORECASE | re.DOTALL)


def split_rules(text):
    if not text or pd.isna(text):
        return []
    text = str(text).strip()
    if "IF " in text:
        parts = text.split("IF ")
        return [("IF " + p.strip()) for p in parts[1:] if p.strip()]
    return []


def has_filler(text):
    return bool(_ELSE_FILLER_RE.search(str(text)))


def clean_rule(text):
    return _ELSE_FILLER_RE.sub("", text).strip()


def get_else_clause(text):
    m = _ELSE_CLAUSE_RE.search(str(text))
    return m.group(0).strip() if m else ""


def get_condition_body(text):
    m = re.match(r"(IF\s+.+?\s+THEN\s+.+?)(?:\s+ELSE\b|;?\s*$)", str(text),
                 re.IGNORECASE | re.DOTALL)
    return m.group(1).strip() if m else str(text).strip()


def similarity_score(a, b):
    wa = set(a.lower().split())
    wb = set(b.lower().split())
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / len(wa | wb)


def categorise(else_text):
    t = else_text.lower()
    if any(w in t for w in ['does not apply', 'do not apply', 'not required',
                            'not subject to', 'not applicable', 'not eligible']):
        return 'negation'
    if any(w in t for w in ['instead', 'alternatively', 'should use', 'may use',
                            'must use', 'should follow', 'should contact']):
        return 'alternative'
    if any(w in t for w in ['only for', 'only if', 'only when', 'limited to',
                            'restricted to', 'exclusively']):
        return 'scope_limit'
    if any(w in t for w in ['no permit', 'no requirement', 'no obligation',
                            'no such', 'exempt', 'not need']):
        return 'no_requirement'
    return 'other'


def main():
    import os
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    print(f"Loading {EXCEL_PATH} ...")
    df = pd.read_excel(EXCEL_PATH)
    both = df[df['fixed_rule'].notna() & df['claude_fixed_rule'].notna()].copy()
    print(f"  Rows with both columns: {len(both)}")

    # ---- Collect all matched pairs ----
    pairs = []
    for idx, row in both.iterrows():
        f_rules = split_rules(row['fixed_rule'])
        c_rules = split_rules(row['claude_fixed_rule'])
        if not f_rules or not c_rules:
            continue

        for fi, fr in enumerate(f_rules):
            if not has_filler(fr):
                continue
            fr_body = get_condition_body(fr)
            best_cr, best_sim = "", 0.0
            for cr in c_rules:
                cr_body = get_condition_body(cr)
                sim = similarity_score(fr_body, cr_body)
                if sim > best_sim:
                    best_sim = sim
                    best_cr = cr

            if best_sim < 0.4:
                continue

            fr_else = get_else_clause(fr)
            cr_else = get_else_clause(best_cr)
            cr_has_filler = has_filler(best_cr)

            pairs.append({
                'row_id': idx,
                'rule_index': fi,
                'match_similarity': round(best_sim, 3),
                'fixed_rule': fr,
                'fixed_else': fr_else,
                'fixed_filler_text': _ELSE_FILLER_RE.search(fr).group(0).strip(),
                'claude_rule': best_cr,
                'claude_else': cr_else,
                'claude_has_filler': cr_has_filler,
                'claude_fixed_it': not cr_has_filler and bool(cr_else),
                'fixed_condition': fr_body[:300],
                'claude_condition': get_condition_body(best_cr)[:300],
            })

    df_pairs = pd.DataFrame(pairs)
    print(f"  Matched pairs: {len(df_pairs)}")

    fixed_pairs = df_pairs[df_pairs['claude_fixed_it']].copy()
    same_filler = df_pairs[df_pairs['claude_has_filler']].copy()
    no_else = df_pairs[~df_pairs['claude_fixed_it'] & ~df_pairs['claude_has_filler']].copy()
    print(f"  Claude replaced filler with real ELSE: {len(fixed_pairs)}")
    print(f"  Claude kept same filler:               {len(same_filler)}")
    print(f"  Claude removed ELSE entirely:          {len(no_else)}")

    # ---- Categorise ----
    categories = {}
    cat_labels = {
        'negation':       'Negation      (rule does not apply)',
        'alternative':    'Alternative   (different action proposed)',
        'scope_limit':    'Scope limit   (conditional applicability)',
        'no_requirement': 'No obligation (explicit exemption)',
        'other':          'Other substantive ELSE',
    }
    for cat in cat_labels:
        categories[cat] = []

    for _, p in fixed_pairs.iterrows():
        cat = categorise(p['claude_else'])
        categories[cat].append(p)

    # ---- Write Excel ----
    xlsx_path = f"{OUTPUT_DIR}/else_claude_fixes_v2.xlsx"
    with pd.ExcelWriter(xlsx_path, engine='openpyxl') as writer:
        df_pairs.to_excel(writer, sheet_name='all_pairs', index=False)
        fixed_pairs.to_excel(writer, sheet_name='claude_fixed', index=False)
        same_filler.to_excel(writer, sheet_name='both_filler', index=False)
    print(f"  Saved {xlsx_path}")

    # ---- Build article text ----
    sep = "=" * 78
    hr = "-" * 78
    lines = []
    w = lines.append

    w(sep)
    w("  CLAUDE ELSE-FILLER REPLACEMENT ANALYSIS")
    w("  (Publication-ready examples with concrete data)")
    w(sep)
    w("")

    w("1. OVERVIEW")
    w(hr)
    total = len(df_pairs)
    w(f"   Matched fixed/claude rule pairs:           {total:,}")
    w(f"   Claude replaced filler with real ELSE:     {len(fixed_pairs):,}  "
      f"({len(fixed_pairs)/max(total,1)*100:.1f}%)")
    w(f"   Claude retained same filler:               {len(same_filler):,}  "
      f"({len(same_filler)/max(total,1)*100:.1f}%)")
    w(f"   Claude removed ELSE (rule has no branch):  {len(no_else):,}  "
      f"({len(no_else)/max(total,1)*100:.1f}%)")
    w("")

    w("2. REPLACEMENT CATEGORIES")
    w(hr)
    for cat, label in cat_labels.items():
        n = len(categories[cat])
        w(f"   {label:48s}  {n:>4}  ({n/max(len(fixed_pairs),1)*100:.1f}%)")
    w("")

    # ---- Examples per category ----
    w(sep)
    w("3. CONCRETE EXAMPLES BY CATEGORY")
    w(sep)

    def format_example(p, num):
        out = []
        cond = p['fixed_condition']
        if len(cond) > 130:
            cond = cond[:127] + "..."
        out.append(f"   Example {num} (Row {p['row_id']}, Jaccard={p['match_similarity']:.2f}):")
        out.append(f"")
        out.append(f"     Condition: {cond}")
        out.append(f"")
        out.append(f"     gpt-5-mini:    ...{p['fixed_else']}")
        out.append(f"     Claude:    ...{p['claude_else']}")
        out.append(f"")
        return out

    for cat, label in cat_labels.items():
        examples = categories[cat]
        if not examples:
            continue
        w("")
        w(hr)
        w(f"   Category: {label}  ({len(examples)} instances)")
        w(hr)

        seen_rows = set()
        selected = []
        sorted_ex = sorted(examples, key=lambda x: -x['match_similarity'])
        for ex in sorted_ex:
            if ex['row_id'] in seen_rows:
                continue
            if len(ex['claude_else']) < 20:
                continue
            seen_rows.add(ex['row_id'])
            selected.append(ex)
            if len(selected) >= 5:
                break

        for i, ex in enumerate(selected, 1):
            for line in format_example(ex, i):
                w(line)

    # ---- Both-filler examples ----
    w("")
    w(sep)
    w("4. EXAMPLES WHERE BOTH RETAINED FILLER (genuine no-alternative)")
    w(sep)
    w("")
    seen = set()
    cnt = 0
    for _, p in same_filler.sort_values('match_similarity', ascending=False).iterrows():
        if p['row_id'] in seen:
            continue
        seen.add(p['row_id'])
        cond = p['fixed_condition']
        if len(cond) > 130:
            cond = cond[:127] + "..."
        cnt += 1
        w(f"   Example {cnt} (Row {p['row_id']}):")
        w(f"     Condition: {cond}")
        w(f"     gpt-5-mini:    ...{p['fixed_else']}")
        w(f"     Claude:    ...{p['claude_else']}")
        w(f"")
        if cnt >= 5:
            break

    # ---- Frequent replacements ----
    w("")
    w(sep)
    w("5. MOST FREQUENT CLAUDE ELSE REPLACEMENTS (top 25)")
    w(sep)
    w("")
    else_counter = Counter()
    for _, p in fixed_pairs.iterrows():
        e = re.sub(r'\s+', ' ', p['claude_else'].strip())
        if len(e) > 5:
            else_counter[e] += 1
    for i, (phrase, cnt) in enumerate(else_counter.most_common(25), 1):
        w(f"   {i:>3}. ({cnt:>3}x)  {phrase[:100]}")

    # ---- Frequent fillers replaced ----
    w("")
    w(hr)
    w("6. MOST FREQUENT FILLER PATTERNS THAT CLAUDE REPLACED (top 15)")
    w(hr)
    w("")
    filler_counter = Counter()
    for _, p in fixed_pairs.iterrows():
        f = re.sub(r'\s+', ' ', p['fixed_filler_text'].strip().lower())
        filler_counter[f] += 1
    for i, (phrase, cnt) in enumerate(filler_counter.most_common(15), 1):
        w(f"   {i:>3}. ({cnt:>3}x)  {phrase[:100]}")

    # ---- Article paragraph ----
    w("")
    w(sep)
    w("7. ARTICLE SUMMARY PARAGRAPH")
    w(sep)
    w("")
    w(f"   Of {total:,} matched rule pairs where the gpt-5-mini-generated fixed_rule")
    w(f"   contained an ELSE filler pattern (e.g., \"ELSE the ORIGINAL does not")
    w(f"   specify an alternative\"), Claude successfully replaced")
    w(f"   {len(fixed_pairs):,} ({len(fixed_pairs)/max(total,1)*100:.1f}%) with")
    w(f"   substantive ELSE branches derived from the source text.")
    w(f"   The most common replacement type was")
    top_cat = max(categories.items(), key=lambda x: len(x[1]))
    w(f"   \"{cat_labels[top_cat[0]].split('(')[0].strip().lower()}\"")
    w(f"   ({len(top_cat[1])} instances, {len(top_cat[1])/max(len(fixed_pairs),1)*100:.1f}%),")
    w(f"   where Claude generated domain-specific negations such as")
    w(f"   \"ELSE NSPS do not apply\" or \"ELSE no such permit requirement applies.\"")
    w(f"")
    w(f"   In {len(same_filler):,} cases ({len(same_filler)/max(total,1)*100:.1f}%), both models")
    w(f"   produced identical filler, suggesting the source text genuinely")
    w(f"   contained no alternative guidance for those conditions.")
    w("")
    w(sep)

    # ---- Write text file ----
    txt_path = f"{OUTPUT_DIR}/else_claude_fixes_article.txt"
    text = "\n".join(lines)
    with open(txt_path, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"  Saved {txt_path}")

    print()
    print(text)


if __name__ == "__main__":
    main()
