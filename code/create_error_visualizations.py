"""
Create visual analyses of GPT-mini and Claude error types.
"""
import pandas as pd
import matplotlib.pyplot as plt
import numpy as np
from collections import Counter
import re
import os

# Load data
df = pd.read_excel('out_verify/master_rules_table_claude_verified.xlsx')
print(f'Loaded {len(df)} rows')

# Set style
plt.style.use('seaborn-v0_8-whitegrid')
plt.rcParams['font.size'] = 10
plt.rcParams['figure.facecolor'] = 'white'

os.makedirs('out_verify/analysis', exist_ok=True)

# ===========================================
# Fix type patterns
# ===========================================
FIX_PATTERNS = {
    'ELSE clause fix': [r'ELSE clause', r'ELSE\s', r'alternative'],
    'Language improvement': [r'language', r'phrasing', r'wording', r'clearer', r'concise', r'clarity'],
    'Reference fix': [r'reference', r'citation', r'source'],
    'Duplicate removal': [r'duplicate', r'redundant', r'repeated', r'removed duplicate', r'consolidated'],
    'Logical fix': [r'logic', r'conditional', r'condition'],
    'Specificity improvement': [r'specific', r'detail', r'precise', r'comprehensive'],
    'Consolidation': [r'consolidat', r'merged', r'combined', r'unified'],
    'Structure fix': [r'structure', r'IF-THEN-ELSE', r'format', r'restructur'],
    'Missing content added': [r'added', r'missing', r'included', r'new rule'],
    'Created from nan': [r'nan', r'was empty', r'no original', r'original was'],
    'Semantic correction': [r'semantic', r'meaning', r'accurate', r'correct(ed|ing)?\s+(the\s+)?meaning'],
    'Modal verb fix': [r'must\s+to\s+should', r'modal', r'should\s+instead', r'may\s+instead'],
}

def categorize_fix(note):
    if pd.isna(note) or str(note).strip() == '':
        return []
    note_lower = str(note).lower()
    cats = []
    for cat, patterns in FIX_PATTERNS.items():
        for p in patterns:
            if re.search(p, note_lower, re.IGNORECASE):
                cats.append(cat)
                break
    return cats if cats else ['Other']

# Count GPT-mini fix types
gpt_fixes = df[df['fix_applied'] == True]
fix_counts = Counter()
for note in gpt_fixes['fix_notes']:
    for cat in categorize_fix(note):
        fix_counts[cat] += 1

# ===========================================
# FIGURE 1: GPT-mini Fix Types Bar Chart
# ===========================================
print("Creating Figure 1: GPT Fix Types...")
fig1, ax1 = plt.subplots(figsize=(12, 8))

sorted_fixes = sorted(fix_counts.items(), key=lambda x: x[1], reverse=True)
categories = [x[0] for x in sorted_fixes]
counts = [x[1] for x in sorted_fixes]

colors = plt.cm.Blues(np.linspace(0.4, 0.9, len(categories)))
bars = ax1.barh(range(len(categories)), counts, color=colors)
ax1.set_yticks(range(len(categories)))
ax1.set_yticklabels(categories)
ax1.invert_yaxis()
ax1.set_xlabel('Number of Fixes', fontsize=12)
ax1.set_title('GPT-4o-mini: Types of Corrections Applied', fontsize=14, fontweight='bold')

for bar, count in zip(bars, counts):
    ax1.text(bar.get_width() + max(counts)*0.01, bar.get_y() + bar.get_height()/2,
             f'{count}', va='center', fontsize=9)

plt.tight_layout()
fig1.savefig('out_verify/analysis/gpt_fix_types.png', dpi=150, bbox_inches='tight')
print('Saved: gpt_fix_types.png')

# ===========================================
# FIGURE 2: Claude Assessment Overview
# ===========================================
print("Creating Figure 2: Claude Assessment Overview...")
fig2, axes = plt.subplots(1, 3, figsize=(15, 5))

# 2a: Is Improvement pie
ax2a = axes[0]
imp_true = (df['claude_is_improvement'] == True).sum()
imp_false = (df['claude_is_improvement'] == False).sum()
imp_nan = df['claude_is_improvement'].isna().sum()

labels = ['Improvement', 'Not Improvement', 'Not Evaluated']
sizes = [imp_true, imp_false, imp_nan]
colors_pie = ['#2ecc71', '#e74c3c', '#95a5a6']
ax2a.pie(sizes, labels=labels, autopct='%1.1f%%', colors=colors_pie, startangle=90)
ax2a.set_title('Overall Assessment', fontweight='bold')

# 2b: Structure OK
ax2b = axes[1]
struct_true = (df['claude_structure_ok'] == True).sum()
struct_false = (df['claude_structure_ok'] == False).sum()
struct_nan = df['claude_structure_ok'].isna().sum()
ax2b.pie([struct_true, struct_false, struct_nan],
         labels=['Structure OK', 'Structure Issues', 'Not Evaluated'],
         autopct='%1.1f%%', colors=['#3498db', '#e74c3c', '#95a5a6'], startangle=90)
ax2b.set_title('Structure Validation', fontweight='bold')

# 2c: Semantic OK
ax2c = axes[2]
sem_true = (df['claude_semantic_ok'] == True).sum()
sem_false = (df['claude_semantic_ok'] == False).sum()
sem_nan = df['claude_semantic_ok'].isna().sum()
ax2c.pie([sem_true, sem_false, sem_nan],
         labels=['Semantic OK', 'Semantic Issues', 'Not Evaluated'],
         autopct='%1.1f%%', colors=['#9b59b6', '#e74c3c', '#95a5a6'], startangle=90)
ax2c.set_title('Semantic Validation', fontweight='bold')

fig2.suptitle('Claude Sonnet 4: Validation Results Overview', fontsize=14, fontweight='bold', y=1.02)
plt.tight_layout()
fig2.savefig('out_verify/analysis/claude_validation_overview.png', dpi=150, bbox_inches='tight')
print('Saved: claude_validation_overview.png')

# ===========================================
# FIGURE 3: Cross-analysis - Fix Types vs Claude Rejection Rate
# ===========================================
print("Creating Figure 3: GPT vs Claude Rejection...")
fig3, ax3 = plt.subplots(figsize=(14, 8))

# Calculate rejection rate per category
category_stats = []
all_categories = list(FIX_PATTERNS.keys()) + ['Other']

for cat in all_categories:
    cat_rows = []
    for idx, row in gpt_fixes.iterrows():
        if cat in categorize_fix(row.get('fix_notes', '')):
            cat_rows.append(row)

    if cat_rows:
        cat_df = pd.DataFrame(cat_rows)
        total = len(cat_df)
        rejected = len(cat_df[cat_df['claude_is_improvement'] == False])
        rate = (rejected / total * 100) if total > 0 else 0
        category_stats.append((cat, total, rejected, rate))

# Sort by rejection rate
category_stats.sort(key=lambda x: x[3], reverse=True)

cats = [x[0] for x in category_stats]
totals = [x[1] for x in category_stats]
rejected = [x[2] for x in category_stats]
rates = [x[3] for x in category_stats]

x = np.arange(len(cats))
width = 0.35

bars1 = ax3.bar(x - width/2, totals, width, label='Total Fixes', color='#3498db', alpha=0.8)
bars2 = ax3.bar(x + width/2, rejected, width, label='Rejected by Claude', color='#e74c3c', alpha=0.8)

ax3.set_xlabel('Fix Category', fontsize=12)
ax3.set_ylabel('Count', fontsize=12)
ax3.set_title('GPT-4o-mini Fix Categories vs Claude Rejection', fontsize=14, fontweight='bold')
ax3.set_xticks(x)
ax3.set_xticklabels(cats, rotation=45, ha='right')
ax3.legend()

# Add rejection rate labels
for i, (bar, rate) in enumerate(zip(bars2, rates)):
    if rejected[i] > 0:
        ax3.text(bar.get_x() + bar.get_width()/2, bar.get_height() + max(rejected)*0.02,
                 f'{rate:.1f}%', ha='center', va='bottom', fontsize=8, color='#e74c3c', fontweight='bold')

plt.tight_layout()
fig3.savefig('out_verify/analysis/gpt_vs_claude_rejection.png', dpi=150, bbox_inches='tight')
print('Saved: gpt_vs_claude_rejection.png')

# ===========================================
# FIGURE 4: Claude Error Types Detail
# ===========================================
print("Creating Figure 4: Claude Error Details...")
fig4, axes = plt.subplots(1, 2, figsize=(14, 6))

# 4a: Claude issues breakdown (structure vs semantic vs both)
ax4a = axes[0]
struct_issues = df['claude_structure_ok'] == False
sem_issues = df['claude_semantic_ok'] == False
both_issues = struct_issues & sem_issues
only_struct = struct_issues & ~sem_issues
only_sem = sem_issues & ~struct_issues

issue_counts = [only_struct.sum(), only_sem.sum(), both_issues.sum()]
issue_labels = ['Structure Only', 'Semantic Only', 'Both Issues']
colors_issues = ['#3498db', '#9b59b6', '#e74c3c']

bars = ax4a.bar(issue_labels, issue_counts, color=colors_issues)
ax4a.set_ylabel('Number of Rows')
ax4a.set_title('Claude: Error Type Breakdown', fontweight='bold')

for bar, count in zip(bars, issue_counts):
    ax4a.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 1,
              f'{count}', ha='center', va='bottom', fontweight='bold')

# 4b: Claude provided fix vs no fix needed
ax4b = axes[1]
claude_fixed = df['claude_fixed_rule'].notna() & (df['claude_fixed_rule'] != '') & (df['claude_fixed_rule'].astype(str).str.lower() != 'nan')
claude_fixed_count = claude_fixed.sum()
accepted_count = (df['claude_is_improvement'] == True).sum()
not_evaluated = df['claude_is_improvement'].isna().sum()
rejected_no_fix = (df['claude_is_improvement'] == False).sum()

fix_data = [accepted_count, claude_fixed_count, rejected_no_fix]
fix_labels = ['GPT Fix\nAccepted', 'Claude Provided\nOwn Fix', 'GPT Fix\nRejected']
colors_fix = ['#2ecc71', '#f39c12', '#e74c3c']

bars = ax4b.bar(fix_labels, fix_data, color=colors_fix)
ax4b.set_ylabel('Number of Rows')
ax4b.set_title('Claude: Assessment Actions', fontweight='bold')

for bar, count in zip(bars, fix_data):
    ax4b.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 10,
              f'{count}', ha='center', va='bottom', fontweight='bold')

fig4.suptitle('Claude Sonnet 4: Detailed Error Analysis', fontsize=14, fontweight='bold', y=1.02)
plt.tight_layout()
fig4.savefig('out_verify/analysis/claude_error_details.png', dpi=150, bbox_inches='tight')
print('Saved: claude_error_details.png')

# ===========================================
# FIGURE 5: Heatmap - Fix Category vs Claude Issues
# ===========================================
print("Creating Figure 5: Heatmap...")
fig5, ax5 = plt.subplots(figsize=(12, 8))

# Create matrix for heatmap
heatmap_data = []
row_labels = []

for cat in all_categories:
    cat_rows = []
    for idx, row in gpt_fixes.iterrows():
        if cat in categorize_fix(row.get('fix_notes', '')):
            cat_rows.append(row)

    if len(cat_rows) > 10:  # Only show categories with enough data
        cat_df = pd.DataFrame(cat_rows)
        total = len(cat_df)
        struct_issue_pct = (cat_df['claude_structure_ok'] == False).sum() / total * 100
        sem_issue_pct = (cat_df['claude_semantic_ok'] == False).sum() / total * 100
        rejected_pct = (cat_df['claude_is_improvement'] == False).sum() / total * 100
        claude_fix_pct = (cat_df['claude_fixed_rule'].notna() & (cat_df['claude_fixed_rule'].astype(str).str.lower() != 'nan')).sum() / total * 100

        heatmap_data.append([struct_issue_pct, sem_issue_pct, rejected_pct, claude_fix_pct])
        row_labels.append(f'{cat} (n={total})')

heatmap_array = np.array(heatmap_data)
col_labels = ['Structure\nIssues %', 'Semantic\nIssues %', 'Rejected %', 'Claude\nFixed %']

im = ax5.imshow(heatmap_array, cmap='YlOrRd', aspect='auto')

ax5.set_xticks(np.arange(len(col_labels)))
ax5.set_yticks(np.arange(len(row_labels)))
ax5.set_xticklabels(col_labels)
ax5.set_yticklabels(row_labels)

# Add text annotations
for i in range(len(row_labels)):
    for j in range(len(col_labels)):
        text = ax5.text(j, i, f'{heatmap_array[i, j]:.1f}%',
                       ha='center', va='center', color='black' if heatmap_array[i, j] < 10 else 'white')

ax5.set_title('Fix Category vs Claude Issue Detection Rate', fontsize=14, fontweight='bold')
fig5.colorbar(im, ax=ax5, label='Percentage')

plt.tight_layout()
fig5.savefig('out_verify/analysis/fix_category_heatmap.png', dpi=150, bbox_inches='tight')
print('Saved: fix_category_heatmap.png')

plt.close('all')

# ===========================================
# Print Summary
# ===========================================
print("\n" + "="*60)
print("SUMMARY")
print("="*60)
print(f"Total rows: {len(df)}")
print(f"GPT fixes applied: {len(gpt_fixes)}")
print(f"Claude accepted: {imp_true} ({imp_true/len(gpt_fixes)*100:.1f}%)")
print(f"Claude rejected: {imp_false} ({imp_false/len(gpt_fixes)*100:.1f}%)")
print(f"Structure issues: {struct_false}")
print(f"Semantic issues: {sem_false}")
print(f"Claude provided own fix: {claude_fixed_count}")
print("\nAll visualizations saved to out_verify/analysis/")
