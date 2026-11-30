"""
Analyze Claude's improvement corrections and cross-reference with fix_notes categories.
"""

import pandas as pd
import matplotlib.pyplot as plt
import re
from collections import Counter, defaultdict
import numpy as np

# Configuration
INPUT_FILE = "out_verify/master_rules_table_claude_verified.xlsx"
OUTPUT_DIR = "out_verify/analysis"

# Same fix patterns as before
FIX_PATTERNS = {
    "Duplicate removal": [r"duplicate", r"redundant", r"repeated", r"removed duplicate", r"consolidated"],
    "Structure fix": [r"structure", r"IF-THEN-ELSE", r"format", r"restructur"],
    "Semantic correction": [r"semantic", r"meaning", r"accurate", r"correct(ed|ing)?\s+(the\s+)?meaning"],
    "Language improvement": [r"language", r"phrasing", r"wording", r"clearer", r"concise", r"clarity"],
    "Missing content added": [r"added", r"missing", r"included", r"new rule"],
    "ELSE clause fix": [r"ELSE clause", r"ELSE\s", r"alternative"],
    "Specificity improvement": [r"specific", r"detail", r"precise", r"comprehensive"],
    "Consolidation": [r"consolidat", r"merged", r"combined", r"unified"],
    "Logical fix": [r"logic", r"conditional", r"condition"],
    "Removed incorrect": [r"removed incorrect", r"deleted", r"eliminated error"],
    "Modal verb fix": [r"must\s+to\s+should", r"modal", r"should\s+instead", r"may\s+instead"],
    "Reference fix": [r"reference", r"citation", r"source"],
    "Created from nan": [r"nan", r"was empty", r"no original", r"original was"],
}

def categorize_fix_note(note):
    """Categorize a single fix note based on patterns."""
    if pd.isna(note) or str(note).strip() == "" or str(note).lower() == "nan":
        return ["No fix note"]

    note_lower = str(note).lower()
    categories = []

    for category, patterns in FIX_PATTERNS.items():
        for pattern in patterns:
            if re.search(pattern, note_lower, re.IGNORECASE):
                categories.append(category)
                break

    if not categories:
        categories = ["Other"]

    return categories

def load_and_analyze(filepath):
    """Load data and perform Claude improvement analysis."""
    print(f"Loading {filepath}...")
    df = pd.read_excel(filepath)
    print(f"Loaded {len(df)} rows")

    # Check relevant columns
    print("\nRelevant columns found:")
    relevant_cols = ['fix_applied', 'fix_notes', 'is_improvement', 'claude_fixed_rule',
                     'claude_structure_ok', 'claude_semantic_ok', 'improvement_notes']
    for col in relevant_cols:
        if col in df.columns:
            print(f"  - {col}")

    return df

def analyze_claude_improvements(df):
    """Analyze how often Claude needed to make corrections."""
    print("\n" + "=" * 60)
    print("CLAUDE IMPROVEMENT ANALYSIS")
    print("=" * 60)

    # Filter to rows where fix was applied
    if 'fix_applied' in df.columns:
        df_fixed = df[df['fix_applied'] == True].copy()
    else:
        df_fixed = df.copy()

    total_fixed = len(df_fixed)
    print(f"\nTotal rows with GPT fix applied: {total_fixed}")

    # Analyze claude_is_improvement column (correct column name)
    results = {}

    col_name = 'claude_is_improvement' if 'claude_is_improvement' in df.columns else 'is_improvement'

    if col_name in df_fixed.columns:
        # Count improvement values
        improvement_counts = df_fixed[col_name].value_counts(dropna=False)
        print(f"\n{col_name} distribution:")
        for val, count in improvement_counts.items():
            pct = count / total_fixed * 100
            print(f"  {val}: {count} ({pct:.1f}%)")

        # Cases where Claude said it's NOT an improvement
        not_improvement = df_fixed[df_fixed[col_name] == False]
        results['not_improvement_count'] = len(not_improvement)
        results['not_improvement_pct'] = len(not_improvement) / total_fixed * 100

        # Cases where Claude said it IS an improvement
        is_improvement = df_fixed[df_fixed[col_name] == True]
        results['is_improvement_count'] = len(is_improvement)
        results['is_improvement_pct'] = len(is_improvement) / total_fixed * 100

        # Cases not evaluated (NaN)
        not_evaluated = df_fixed[df_fixed[col_name].isna()]
        results['not_evaluated_count'] = len(not_evaluated)
        results['not_evaluated_pct'] = len(not_evaluated) / total_fixed * 100
        print(f"Not evaluated (NaN): {len(not_evaluated)} ({results['not_evaluated_pct']:.1f}%)")

    # Analyze claude_fixed_rule column (where Claude provided its own fix)
    if 'claude_fixed_rule' in df.columns:
        # Claude provided a fix when the value is not null/nan/empty/"null"/"NULL"
        claude_provided_fix = df_fixed[
            df_fixed['claude_fixed_rule'].notna() &
            (df_fixed['claude_fixed_rule'].astype(str).str.lower() != 'nan') &
            (df_fixed['claude_fixed_rule'].astype(str).str.lower() != 'null') &
            (df_fixed['claude_fixed_rule'].astype(str).str.strip() != '')
        ]
        results['claude_provided_fix_count'] = len(claude_provided_fix)
        results['claude_provided_fix_pct'] = len(claude_provided_fix) / total_fixed * 100

        print(f"\nClaude provided its own fix: {len(claude_provided_fix)} ({results['claude_provided_fix_pct']:.1f}%)")

    # Analyze structure and semantic OK
    if 'claude_structure_ok' in df.columns:
        structure_fail = df_fixed[df_fixed['claude_structure_ok'] == False]
        results['structure_fail_count'] = len(structure_fail)
        results['structure_fail_pct'] = len(structure_fail) / total_fixed * 100
        print(f"Claude found structure issues: {len(structure_fail)} ({results['structure_fail_pct']:.1f}%)")

    if 'claude_semantic_ok' in df.columns:
        semantic_fail = df_fixed[df_fixed['claude_semantic_ok'] == False]
        results['semantic_fail_count'] = len(semantic_fail)
        results['semantic_fail_pct'] = len(semantic_fail) / total_fixed * 100
        print(f"Claude found semantic issues: {len(semantic_fail)} ({results['semantic_fail_pct']:.1f}%)")

    return df_fixed, results

def cross_analyze_categories(df_fixed):
    """Cross-analyze fix_notes categories with Claude's assessment."""
    print("\n" + "=" * 60)
    print("CROSS-ANALYSIS: Fix Categories vs Claude Corrections")
    print("=" * 60)

    # Initialize tracking
    category_stats = defaultdict(lambda: {
        'total': 0,
        'not_improvement': 0,
        'claude_fixed': 0,
        'structure_fail': 0,
        'semantic_fail': 0
    })

    # Analyze each row
    for idx, row in df_fixed.iterrows():
        fix_note = row.get('fix_notes', '')
        categories = categorize_fix_note(fix_note)

        is_not_improvement = row.get('claude_is_improvement', True) == False

        claude_fix = row.get('claude_fixed_rule', '')
        has_claude_fix = (
            pd.notna(claude_fix) and
            str(claude_fix).lower() not in ['nan', 'null', ''] and
            str(claude_fix).strip() != ''
        )

        structure_fail = row.get('claude_structure_ok', True) == False
        semantic_fail = row.get('claude_semantic_ok', True) == False

        for cat in categories:
            category_stats[cat]['total'] += 1
            if is_not_improvement:
                category_stats[cat]['not_improvement'] += 1
            if has_claude_fix:
                category_stats[cat]['claude_fixed'] += 1
            if structure_fail:
                category_stats[cat]['structure_fail'] += 1
            if semantic_fail:
                category_stats[cat]['semantic_fail'] += 1

    # Calculate percentages and create summary
    summary_data = []
    for cat, stats in category_stats.items():
        total = stats['total']
        if total > 0:
            summary_data.append({
                'Category': cat,
                'Total': total,
                'Not Improvement': stats['not_improvement'],
                'Not Improvement %': stats['not_improvement'] / total * 100,
                'Claude Fixed': stats['claude_fixed'],
                'Claude Fixed %': stats['claude_fixed'] / total * 100,
                'Structure Fail': stats['structure_fail'],
                'Structure Fail %': stats['structure_fail'] / total * 100,
                'Semantic Fail': stats['semantic_fail'],
                'Semantic Fail %': stats['semantic_fail'] / total * 100,
            })

    # Sort by "Not Improvement %" descending
    summary_data.sort(key=lambda x: x['Not Improvement %'], reverse=True)

    # Print table
    print(f"\n{'Category':<25} {'Total':>6} {'Not Impr.':>10} {'%':>7} {'Claude Fix':>11} {'%':>7}")
    print("-" * 75)
    for row in summary_data:
        print(f"{row['Category']:<25} {row['Total']:>6} {row['Not Improvement']:>10} {row['Not Improvement %']:>6.1f}% {row['Claude Fixed']:>11} {row['Claude Fixed %']:>6.1f}%")

    return summary_data

def create_visualizations(summary_data, results, output_dir):
    """Create visualizations for Claude improvement analysis."""
    import os
    os.makedirs(output_dir, exist_ok=True)

    plt.style.use('seaborn-v0_8-whitegrid')

    # ========== Figure 1: Overall Claude Assessment ==========
    fig1, axes = plt.subplots(1, 2, figsize=(14, 6))

    # Left: Pie chart of is_improvement
    ax1 = axes[0]
    if 'is_improvement_count' in results and 'not_improvement_count' in results:
        labels = ['Is Improvement\n(GPT fix OK)', 'Not Improvement\n(Needs Claude fix)']
        sizes = [results['is_improvement_count'], results['not_improvement_count']]
        colors = ['#2ecc71', '#e74c3c']
        explode = (0, 0.05)

        wedges, texts, autotexts = ax1.pie(sizes, labels=labels, autopct='%1.1f%%',
                                            colors=colors, explode=explode, startangle=90)
        ax1.set_title('Claude\'s Assessment of GPT Fixes', fontsize=12, fontweight='bold')

    # Right: Bar chart of issue types
    ax2 = axes[1]
    issue_types = []
    issue_counts = []

    if 'not_improvement_count' in results:
        issue_types.append('Not an\nImprovement')
        issue_counts.append(results['not_improvement_count'])
    if 'claude_provided_fix_count' in results:
        issue_types.append('Claude\nProvided Fix')
        issue_counts.append(results['claude_provided_fix_count'])
    if 'structure_fail_count' in results:
        issue_types.append('Structure\nIssues')
        issue_counts.append(results['structure_fail_count'])
    if 'semantic_fail_count' in results:
        issue_types.append('Semantic\nIssues')
        issue_counts.append(results['semantic_fail_count'])

    if issue_types:
        x_pos = np.arange(len(issue_types))
        bars = ax2.bar(x_pos, issue_counts, color=['#e74c3c', '#f39c12', '#9b59b6', '#3498db'])
        ax2.set_xticks(x_pos)
        ax2.set_xticklabels(issue_types)
        ax2.set_ylabel('Count')
        ax2.set_title('Types of Issues Found by Claude', fontsize=12, fontweight='bold')

        for bar, count in zip(bars, issue_counts):
            ax2.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 10,
                    f'{count}', ha='center', fontsize=10)

    plt.tight_layout()
    fig1.savefig(f"{output_dir}/claude_assessment_overview.png", dpi=150, bbox_inches='tight')
    print(f"Saved: {output_dir}/claude_assessment_overview.png")

    # ========== Figure 2: Category vs Claude Corrections (Horizontal Bar) ==========
    fig2, ax = plt.subplots(figsize=(14, 10))

    # Sort by "Not Improvement %"
    sorted_data = sorted(summary_data, key=lambda x: x['Not Improvement %'], reverse=True)

    categories = [d['Category'] for d in sorted_data]
    not_impr_pct = [d['Not Improvement %'] for d in sorted_data]
    claude_fix_pct = [d['Claude Fixed %'] for d in sorted_data]

    y_pos = np.arange(len(categories))
    bar_height = 0.35

    bars1 = ax.barh(y_pos - bar_height/2, not_impr_pct, bar_height,
                    label='Not Improvement %', color='#e74c3c', alpha=0.8)
    bars2 = ax.barh(y_pos + bar_height/2, claude_fix_pct, bar_height,
                    label='Claude Provided Fix %', color='#f39c12', alpha=0.8)

    ax.set_yticks(y_pos)
    ax.set_yticklabels(categories)
    ax.invert_yaxis()
    ax.set_xlabel('Percentage (%)', fontsize=12)
    ax.set_title('Claude Corrections by Fix Category\n(Higher % = More corrections needed)',
                 fontsize=14, fontweight='bold')
    ax.legend(loc='lower right')

    # Add percentage labels
    for bar, pct in zip(bars1, not_impr_pct):
        if pct > 1:
            ax.text(bar.get_width() + 0.5, bar.get_y() + bar.get_height()/2,
                   f'{pct:.1f}%', va='center', fontsize=8)

    plt.tight_layout()
    fig2.savefig(f"{output_dir}/claude_corrections_by_category.png", dpi=150, bbox_inches='tight')
    print(f"Saved: {output_dir}/claude_corrections_by_category.png")

    # ========== Figure 3: Heatmap-style visualization ==========
    fig3, ax = plt.subplots(figsize=(12, 10))

    # Create matrix data
    metrics = ['Not Improvement %', 'Claude Fixed %', 'Structure Fail %', 'Semantic Fail %']
    matrix_data = []
    for d in sorted_data:
        matrix_data.append([
            d['Not Improvement %'],
            d['Claude Fixed %'],
            d['Structure Fail %'],
            d['Semantic Fail %']
        ])

    matrix = np.array(matrix_data)

    im = ax.imshow(matrix, cmap='YlOrRd', aspect='auto')

    ax.set_xticks(np.arange(len(metrics)))
    ax.set_yticks(np.arange(len(categories)))
    ax.set_xticklabels(metrics, rotation=45, ha='right')
    ax.set_yticklabels(categories)

    # Add text annotations
    for i in range(len(categories)):
        for j in range(len(metrics)):
            text = ax.text(j, i, f'{matrix[i, j]:.1f}%',
                          ha='center', va='center', color='black', fontsize=8)

    ax.set_title('Claude Assessment Heatmap by Fix Category\n(Darker = Higher %)',
                 fontsize=14, fontweight='bold')

    cbar = plt.colorbar(im, ax=ax)
    cbar.set_label('Percentage (%)')

    plt.tight_layout()
    fig3.savefig(f"{output_dir}/claude_assessment_heatmap.png", dpi=150, bbox_inches='tight')
    print(f"Saved: {output_dir}/claude_assessment_heatmap.png")

    # ========== Figure 4: Combined Summary ==========
    fig4, axes = plt.subplots(2, 2, figsize=(16, 12))

    # Top left: Overall pie
    ax1 = axes[0, 0]
    if 'is_improvement_count' in results and 'not_improvement_count' in results:
        labels = ['GPT Fix OK', 'Needs Correction']
        sizes = [results['is_improvement_count'], results['not_improvement_count']]
        colors = ['#2ecc71', '#e74c3c']
        ax1.pie(sizes, labels=labels, autopct='%1.1f%%', colors=colors, startangle=90)
        ax1.set_title('Overall: Is GPT Fix an Improvement?', fontweight='bold')

    # Top right: Top 10 categories needing corrections
    ax2 = axes[0, 1]
    top10 = sorted_data[:10]
    cats = [d['Category'] for d in top10]
    pcts = [d['Not Improvement %'] for d in top10]

    y_pos = np.arange(len(cats))
    colors = plt.cm.Reds(np.linspace(0.3, 0.8, len(cats)))
    bars = ax2.barh(y_pos, pcts, color=colors)
    ax2.set_yticks(y_pos)
    ax2.set_yticklabels(cats)
    ax2.invert_yaxis()
    ax2.set_xlabel('Not Improvement %')
    ax2.set_title('Top 10 Categories Needing Claude Corrections', fontweight='bold')

    for bar, pct in zip(bars, pcts):
        ax2.text(bar.get_width() + 0.3, bar.get_y() + bar.get_height()/2,
                f'{pct:.1f}%', va='center', fontsize=9)

    # Bottom left: Totals by category
    ax3 = axes[1, 0]
    totals = [d['Total'] for d in sorted_data]
    cats_all = [d['Category'] for d in sorted_data]

    y_pos = np.arange(len(cats_all))
    colors = plt.cm.Blues(np.linspace(0.3, 0.8, len(cats_all)))
    bars = ax3.barh(y_pos, totals, color=colors)
    ax3.set_yticks(y_pos)
    ax3.set_yticklabels(cats_all)
    ax3.invert_yaxis()
    ax3.set_xlabel('Total Count')
    ax3.set_title('Total Fixes per Category', fontweight='bold')

    # Bottom right: Stacked comparison
    ax4 = axes[1, 1]

    cats_short = [d['Category'][:15] + '...' if len(d['Category']) > 15 else d['Category'] for d in sorted_data[:10]]
    ok_pcts = [100 - d['Not Improvement %'] for d in sorted_data[:10]]
    not_ok_pcts = [d['Not Improvement %'] for d in sorted_data[:10]]

    y_pos = np.arange(len(cats_short))

    ax4.barh(y_pos, ok_pcts, color='#2ecc71', label='GPT Fix OK')
    ax4.barh(y_pos, not_ok_pcts, left=ok_pcts, color='#e74c3c', label='Needs Correction')

    ax4.set_yticks(y_pos)
    ax4.set_yticklabels(cats_short)
    ax4.invert_yaxis()
    ax4.set_xlabel('Percentage (%)')
    ax4.set_title('GPT Fix Quality by Category (Top 10)', fontweight='bold')
    ax4.legend(loc='lower right')
    ax4.set_xlim(0, 100)

    fig4.suptitle('Claude Improvement Analysis Summary', fontsize=16, fontweight='bold', y=1.02)
    plt.tight_layout()
    fig4.savefig(f"{output_dir}/claude_improvement_summary.png", dpi=150, bbox_inches='tight')
    print(f"Saved: {output_dir}/claude_improvement_summary.png")

    plt.close('all')

def generate_report(summary_data, results, output_dir):
    """Generate detailed text report."""
    report_path = f"{output_dir}/claude_improvement_report.txt"

    with open(report_path, 'w', encoding='utf-8') as f:
        f.write("=" * 70 + "\n")
        f.write("CLAUDE IMPROVEMENT ANALYSIS REPORT\n")
        f.write("=" * 70 + "\n\n")

        f.write("OVERALL STATISTICS\n")
        f.write("-" * 40 + "\n")

        if 'is_improvement_count' in results:
            f.write(f"GPT fixes marked as improvement:     {results['is_improvement_count']:5d} ({results['is_improvement_pct']:.1f}%)\n")
        if 'not_improvement_count' in results:
            f.write(f"GPT fixes NOT marked as improvement: {results['not_improvement_count']:5d} ({results['not_improvement_pct']:.1f}%)\n")
        if 'claude_provided_fix_count' in results:
            f.write(f"Claude provided its own fix:         {results['claude_provided_fix_count']:5d} ({results['claude_provided_fix_pct']:.1f}%)\n")
        if 'structure_fail_count' in results:
            f.write(f"Structure issues found:              {results['structure_fail_count']:5d} ({results['structure_fail_pct']:.1f}%)\n")
        if 'semantic_fail_count' in results:
            f.write(f"Semantic issues found:               {results['semantic_fail_count']:5d} ({results['semantic_fail_pct']:.1f}%)\n")

        f.write("\n" + "=" * 70 + "\n")
        f.write("CROSS-ANALYSIS: Fix Categories vs Claude Corrections\n")
        f.write("=" * 70 + "\n\n")

        f.write(f"{'Category':<25} {'Total':>6} {'Not Impr':>8} {'%':>7} {'Claude Fix':>10} {'%':>7}\n")
        f.write("-" * 70 + "\n")

        for row in summary_data:
            f.write(f"{row['Category']:<25} {row['Total']:>6} {row['Not Improvement']:>8} {row['Not Improvement %']:>6.1f}% {row['Claude Fixed']:>10} {row['Claude Fixed %']:>6.1f}%\n")

        f.write("\n" + "=" * 70 + "\n")
        f.write("INTERPRETATION\n")
        f.write("-" * 40 + "\n")
        f.write("Categories with higher 'Not Improvement %' indicate areas where\n")
        f.write("GPT's fixes were less reliable and Claude found more issues.\n\n")

        # Find best and worst categories
        sorted_by_not_impr = sorted(summary_data, key=lambda x: x['Not Improvement %'])

        f.write("BEST performing categories (lowest need for Claude corrections):\n")
        for row in sorted_by_not_impr[:3]:
            f.write(f"  - {row['Category']}: {row['Not Improvement %']:.1f}% needed correction\n")

        f.write("\nWORST performing categories (highest need for Claude corrections):\n")
        for row in sorted_by_not_impr[-3:]:
            f.write(f"  - {row['Category']}: {row['Not Improvement %']:.1f}% needed correction\n")

        f.write("\n" + "=" * 70 + "\n")

    print(f"Saved: {report_path}")

def main():
    # Load data
    df = load_and_analyze(INPUT_FILE)

    # Analyze Claude improvements
    df_fixed, results = analyze_claude_improvements(df)

    # Cross-analyze with categories
    summary_data = cross_analyze_categories(df_fixed)

    # Create visualizations
    create_visualizations(summary_data, results, OUTPUT_DIR)

    # Generate report
    generate_report(summary_data, results, OUTPUT_DIR)

    print(f"\nAnalysis complete! Check {OUTPUT_DIR}/ for results.")

if __name__ == "__main__":
    main()
