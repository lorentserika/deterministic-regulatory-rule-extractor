"""
Analyze fix_notes column to categorize correction types and visualize results.
"""

import pandas as pd
import matplotlib.pyplot as plt
import re
from collections import Counter
import numpy as np

# Configuration
INPUT_FILE = "out_verify/master_rules_table_claude_verified.xlsx"
OUTPUT_DIR = "out_verify/analysis"

# Define fix type patterns (keywords to look for in fix_notes)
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

def load_data(filepath):
    """Load Excel file and return dataframe."""
    print(f"Loading {filepath}...")
    df = pd.read_excel(filepath)
    print(f"Loaded {len(df)} rows")
    return df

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

def analyze_fix_notes(df):
    """Analyze fix_notes column and return category counts."""
    print("\nAnalyzing fix_notes column...")

    # Check if column exists
    if "fix_notes" not in df.columns:
        print("Warning: 'fix_notes' column not found. Available columns:")
        print(df.columns.tolist())
        # Try alternative column names
        for col in ["improvement_notes", "notes", "fix_note"]:
            if col in df.columns:
                print(f"Using '{col}' instead.")
                df["fix_notes"] = df[col]
                break
        else:
            return None, None

    # Filter rows where fix was applied
    if "fix_applied" in df.columns:
        df_fixed = df[df["fix_applied"] == True].copy()
        print(f"Rows with fix_applied=True: {len(df_fixed)}")
    else:
        df_fixed = df[df["fix_notes"].notna()].copy()
        print(f"Rows with fix_notes: {len(df_fixed)}")

    # Categorize each fix note
    all_categories = []
    category_details = {cat: [] for cat in FIX_PATTERNS.keys()}
    category_details["Other"] = []
    category_details["No fix note"] = []

    for idx, row in df_fixed.iterrows():
        note = row.get("fix_notes", "")
        categories = categorize_fix_note(note)
        all_categories.extend(categories)

        for cat in categories:
            if cat in category_details:
                category_details[cat].append(str(note)[:100])

    # Count categories
    category_counts = Counter(all_categories)

    return category_counts, category_details

def extract_common_phrases(df):
    """Extract most common phrases/words from fix_notes."""
    if "fix_notes" not in df.columns:
        return Counter()

    all_text = " ".join(df["fix_notes"].dropna().astype(str).tolist())

    # Extract meaningful phrases (2-3 word combinations)
    words = re.findall(r'\b[a-z]{3,}\b', all_text.lower())

    # Filter out common stop words
    stop_words = {'the', 'and', 'for', 'that', 'this', 'with', 'from', 'are', 'was', 'were',
                  'been', 'have', 'has', 'had', 'but', 'not', 'you', 'all', 'can', 'her',
                  'his', 'they', 'them', 'than', 'then', 'into', 'over', 'such', 'more',
                  'some', 'would', 'could', 'should', 'which', 'their', 'there', 'about'}

    filtered_words = [w for w in words if w not in stop_words and len(w) > 3]

    return Counter(filtered_words).most_common(30)

def create_visualizations(category_counts, common_phrases, output_dir):
    """Create and save visualizations."""
    import os
    os.makedirs(output_dir, exist_ok=True)

    # Set style
    plt.style.use('seaborn-v0_8-whitegrid')
    plt.rcParams['font.size'] = 10
    plt.rcParams['figure.facecolor'] = 'white'

    # Sort categories by count
    sorted_cats = sorted(category_counts.items(), key=lambda x: x[1], reverse=True)
    categories = [c[0] for c in sorted_cats if c[1] > 0]
    counts = [c[1] for c in sorted_cats if c[1] > 0]

    # Color palette
    colors = plt.cm.viridis(np.linspace(0.2, 0.8, len(categories)))

    # ========== Figure 1: Horizontal Bar Chart ==========
    fig1, ax1 = plt.subplots(figsize=(12, 8))

    y_pos = np.arange(len(categories))
    bars = ax1.barh(y_pos, counts, color=colors, edgecolor='white', linewidth=0.5)

    ax1.set_yticks(y_pos)
    ax1.set_yticklabels(categories)
    ax1.invert_yaxis()
    ax1.set_xlabel('Number of Fixes', fontsize=12)
    ax1.set_title('Types of Corrections Made (fix_notes analysis)', fontsize=14, fontweight='bold')

    # Add count labels
    for i, (bar, count) in enumerate(zip(bars, counts)):
        ax1.text(bar.get_width() + max(counts)*0.01, bar.get_y() + bar.get_height()/2,
                f'{count}', va='center', fontsize=9)

    plt.tight_layout()
    fig1.savefig(f"{output_dir}/fix_types_bar_chart.png", dpi=150, bbox_inches='tight')
    print(f"Saved: {output_dir}/fix_types_bar_chart.png")

    # ========== Figure 2: Pie Chart (Top categories) ==========
    fig2, ax2 = plt.subplots(figsize=(10, 10))

    # Group small categories into "Other"
    threshold = sum(counts) * 0.03  # 3% threshold
    main_cats = [(c, n) for c, n in zip(categories, counts) if n >= threshold]
    other_count = sum(n for c, n in zip(categories, counts) if n < threshold)

    if other_count > 0:
        main_cats.append(("Other (small categories)", other_count))

    pie_labels = [c[0] for c in main_cats]
    pie_counts = [c[1] for c in main_cats]
    pie_colors = plt.cm.Set3(np.linspace(0, 1, len(pie_labels)))

    wedges, texts, autotexts = ax2.pie(pie_counts, labels=pie_labels, autopct='%1.1f%%',
                                        colors=pie_colors, startangle=90,
                                        explode=[0.02]*len(pie_labels))

    ax2.set_title('Distribution of Correction Types', fontsize=14, fontweight='bold')

    plt.tight_layout()
    fig2.savefig(f"{output_dir}/fix_types_pie_chart.png", dpi=150, bbox_inches='tight')
    print(f"Saved: {output_dir}/fix_types_pie_chart.png")

    # ========== Figure 3: Word Frequency Bar Chart ==========
    if common_phrases:
        fig3, ax3 = plt.subplots(figsize=(12, 8))

        words = [p[0] for p in common_phrases[:20]]
        word_counts = [p[1] for p in common_phrases[:20]]

        y_pos = np.arange(len(words))
        bars = ax3.barh(y_pos, word_counts, color=plt.cm.Blues(np.linspace(0.4, 0.8, len(words))))

        ax3.set_yticks(y_pos)
        ax3.set_yticklabels(words)
        ax3.invert_yaxis()
        ax3.set_xlabel('Frequency', fontsize=12)
        ax3.set_title('Most Common Words in Fix Notes', fontsize=14, fontweight='bold')

        plt.tight_layout()
        fig3.savefig(f"{output_dir}/fix_notes_word_frequency.png", dpi=150, bbox_inches='tight')
        print(f"Saved: {output_dir}/fix_notes_word_frequency.png")

    # ========== Figure 4: Combined Summary ==========
    fig4, axes = plt.subplots(1, 2, figsize=(16, 7))

    # Left: Bar chart
    ax_left = axes[0]
    y_pos = np.arange(min(len(categories), 10))
    top_cats = categories[:10]
    top_counts = counts[:10]

    bars = ax_left.barh(y_pos, top_counts, color=plt.cm.viridis(np.linspace(0.2, 0.8, len(top_cats))))
    ax_left.set_yticks(y_pos)
    ax_left.set_yticklabels(top_cats)
    ax_left.invert_yaxis()
    ax_left.set_xlabel('Count')
    ax_left.set_title('Top 10 Correction Types')

    for bar, count in zip(bars, top_counts):
        ax_left.text(bar.get_width() + max(top_counts)*0.02, bar.get_y() + bar.get_height()/2,
                    f'{count}', va='center', fontsize=9)

    # Right: Pie chart
    ax_right = axes[1]
    wedges, texts, autotexts = ax_right.pie(pie_counts, labels=pie_labels, autopct='%1.1f%%',
                                             colors=pie_colors, startangle=90)
    ax_right.set_title('Proportion of Correction Types')

    fig4.suptitle('Fix Notes Analysis Summary', fontsize=16, fontweight='bold', y=1.02)
    plt.tight_layout()
    fig4.savefig(f"{output_dir}/fix_notes_summary.png", dpi=150, bbox_inches='tight')
    print(f"Saved: {output_dir}/fix_notes_summary.png")

    plt.close('all')

def generate_report(category_counts, common_phrases, output_dir):
    """Generate text report."""
    report_path = f"{output_dir}/fix_notes_analysis_report.txt"

    total = sum(category_counts.values())

    with open(report_path, 'w', encoding='utf-8') as f:
        f.write("=" * 60 + "\n")
        f.write("FIX NOTES ANALYSIS REPORT\n")
        f.write("=" * 60 + "\n\n")

        f.write(f"Total categorized fixes: {total}\n\n")

        f.write("CORRECTION TYPES BY FREQUENCY:\n")
        f.write("-" * 40 + "\n")

        for cat, count in sorted(category_counts.items(), key=lambda x: x[1], reverse=True):
            pct = (count / total * 100) if total > 0 else 0
            f.write(f"{cat:30s} {count:5d} ({pct:5.1f}%)\n")

        f.write("\n" + "=" * 60 + "\n")
        f.write("MOST COMMON WORDS IN FIX NOTES:\n")
        f.write("-" * 40 + "\n")

        for word, count in common_phrases[:20]:
            f.write(f"{word:20s} {count:5d}\n")

        f.write("\n" + "=" * 60 + "\n")

    print(f"Saved: {report_path}")

def main():
    # Load data
    df = load_data(INPUT_FILE)

    # Analyze fix notes
    category_counts, category_details = analyze_fix_notes(df)

    if category_counts is None:
        print("Error: Could not analyze fix_notes column.")
        return

    # Extract common phrases
    common_phrases = extract_common_phrases(df)

    # Print summary
    print("\n" + "=" * 50)
    print("CORRECTION TYPES SUMMARY")
    print("=" * 50)

    total = sum(category_counts.values())
    for cat, count in sorted(category_counts.items(), key=lambda x: x[1], reverse=True):
        pct = (count / total * 100) if total > 0 else 0
        print(f"{cat:30s} {count:5d} ({pct:5.1f}%)")

    print(f"\nTotal: {total}")

    # Create visualizations
    create_visualizations(category_counts, common_phrases, OUTPUT_DIR)

    # Generate report
    generate_report(category_counts, common_phrases, OUTPUT_DIR)

    print(f"\nAnalysis complete! Check {OUTPUT_DIR}/ for results.")

if __name__ == "__main__":
    main()
