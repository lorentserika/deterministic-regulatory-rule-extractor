#!/usr/bin/env python3
"""
Visual analysis of cosine similarity results from verify_prolog_embeddings.py.

1. Histogram of fixed_rule similarity for all rules
2. Comparative analysis (fixed vs claude) where both exist:
   - Side-by-side histograms
   - Box plots
   - Error (delta) distribution with +/- breakdown
   - Summary statistics
"""

import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker

INPUT_XLSX = "prolog_out/semantic_verify_embed/rules_detail.xlsx"
OUTPUT_DIR = "prolog_out/semantic_verify_embed"

plt.rcParams.update({
    'figure.dpi': 150,
    'font.size': 10,
    'axes.titlesize': 12,
    'axes.labelsize': 11,
})


def main():
    print(f"[viz] Loading {INPUT_XLSX}...")
    df = pd.read_excel(INPUT_XLSX)

    all_fixed = df[df['fixed_similarity'].notna()].copy()
    both = df[df['fixed_similarity'].notna() & df['claude_similarity'].notna()].copy()
    both['delta'] = both['claude_similarity'] - both['fixed_similarity']

    print(f"[viz] Total rules: {len(df)}")
    print(f"[viz] Rules with fixed_similarity: {len(all_fixed)}")
    print(f"[viz] Rules with both: {len(both)}")

    # ── 1. Histogram: all fixed_rule similarities ────────────────────
    fig, ax = plt.subplots(figsize=(10, 5))
    bins = np.arange(0, 1.02, 0.02)
    counts, _, patches = ax.hist(all_fixed['fixed_similarity'], bins=bins,
                                  color='#4C72B0', edgecolor='white', alpha=0.85)
    ax.set_xlabel('Cosine Similarity')
    ax.set_ylabel('Rules count')
    ax.set_title(f'fixed_rule Similarity Distribution (n={len(all_fixed):,})')

    mean_val = all_fixed['fixed_similarity'].mean()
    median_val = all_fixed['fixed_similarity'].median()
    ax.axvline(mean_val, color='red', linestyle='--', linewidth=1.5, label=f'Mean: {mean_val:.4f}')
    ax.axvline(median_val, color='orange', linestyle='--', linewidth=1.5, label=f'Median: {median_val:.4f}')
    ax.legend(fontsize=9)
    ax.set_xlim(0, 1)

    # Add text summary
    stats_text = (
        f"n = {len(all_fixed):,}\n"
        f"mean = {mean_val:.4f}\n"
        f"median = {median_val:.4f}\n"
        f"std = {all_fixed['fixed_similarity'].std():.4f}\n"
        f"min = {all_fixed['fixed_similarity'].min():.4f}\n"
        f"max = {all_fixed['fixed_similarity'].max():.4f}"
    )
    ax.text(0.02, 0.95, stats_text, transform=ax.transAxes, fontsize=9,
            verticalalignment='top', bbox=dict(boxstyle='round', facecolor='wheat', alpha=0.8))

    plt.tight_layout()
    path1 = f"{OUTPUT_DIR}/fig1_fixed_similarity_histogram.png"
    fig.savefig(path1)
    print(f"[viz] Saved {path1}")
    plt.close(fig)

    # ── 2. Comparative: side-by-side histograms ──────────────────────
    fig, axes = plt.subplots(1, 2, figsize=(14, 5), sharey=True)
    bins = np.arange(0, 1.02, 0.02)

    for ax, col, label, color in [
        (axes[0], 'fixed_similarity', 'fixed_rule', '#4C72B0'),
        (axes[1], 'claude_similarity', 'claude_fixed_rule', '#DD8452'),
    ]:
        vals = both[col]
        ax.hist(vals, bins=bins, color=color, edgecolor='white', alpha=0.85)
        m = vals.mean()
        md = vals.median()
        ax.axvline(m, color='red', linestyle='--', linewidth=1.2, label=f'Mean: {m:.4f}')
        ax.axvline(md, color='orange', linestyle='--', linewidth=1.2, label=f'Median: {md:.4f}')
        ax.set_xlabel('Cosine Similarity')
        ax.set_title(f'{label} (n={len(both):,})')
        ax.legend(fontsize=8)
        ax.set_xlim(0, 1)

    axes[0].set_ylabel('Rules count')
    fig.suptitle('Similarity Comparison: fixed_rule vs claude_fixed_rule (paired rules only)', fontsize=13)
    plt.tight_layout()
    path2 = f"{OUTPUT_DIR}/fig2_comparison_histograms.png"
    fig.savefig(path2)
    print(f"[viz] Saved {path2}")
    plt.close(fig)

    # ── 3. Box plots ─────────────────────────────────────────────────
    fig, ax = plt.subplots(figsize=(8, 5))
    bp_data = [both['fixed_similarity'].values, both['claude_similarity'].values]
    bp = ax.boxplot(bp_data, tick_labels=['fixed_rule', 'claude_fixed_rule'],
                    patch_artist=True, widths=0.5,
                    medianprops=dict(color='black', linewidth=2))
    bp['boxes'][0].set_facecolor('#4C72B0')
    bp['boxes'][1].set_facecolor('#DD8452')
    for box in bp['boxes']:
        box.set_alpha(0.7)
    ax.set_ylabel('Cosine Similarity')
    ax.set_title(f'Similarity Box Plot (n={len(both):,} paired rules)')
    ax.grid(axis='y', alpha=0.3)

    # Add means as diamonds
    means = [both['fixed_similarity'].mean(), both['claude_similarity'].mean()]
    ax.scatter([1, 2], means, marker='D', color='red', zorder=5, s=50, label='Mean')
    ax.legend(fontsize=9)

    plt.tight_layout()
    path3 = f"{OUTPUT_DIR}/fig3_comparison_boxplots.png"
    fig.savefig(path3)
    print(f"[viz] Saved {path3}")
    plt.close(fig)

    # ── 4. Delta (error) distribution ────────────────────────────────
    delta = both['delta']  # claude - fixed: positive = claude better
    pos_delta = delta[delta > 0]
    neg_delta = delta[delta < 0]
    zero_delta = delta[delta == 0]

    fig, axes = plt.subplots(2, 1, figsize=(12, 9))

    # 4a. Delta histogram
    ax = axes[0]
    bins_d = np.arange(-0.5, 0.52, 0.01)
    ax.hist(delta, bins=bins_d, color='#64B5F6', edgecolor='white', alpha=0.85)
    ax.axvline(0, color='black', linestyle='-', linewidth=1)
    ax.axvline(delta.mean(), color='red', linestyle='--', linewidth=1.5,
               label=f'Mean delta: {delta.mean():+.4f}')
    ax.axvline(delta.median(), color='orange', linestyle='--', linewidth=1.5,
               label=f'Median delta: {delta.median():+.4f}')
    ax.set_xlabel('Delta (claude - fixed)')
    ax.set_ylabel('Rules count')
    ax.set_title('Error Distribution: claude_similarity − fixed_similarity')
    ax.legend(fontsize=9)

    summary = (
        f"claude better (+): {len(pos_delta)} ({len(pos_delta)/len(delta)*100:.1f}%)\n"
        f"fixed better (−):  {len(neg_delta)} ({len(neg_delta)/len(delta)*100:.1f}%)\n"
        f"equal (0):         {len(zero_delta)} ({len(zero_delta)/len(delta)*100:.1f}%)\n"
        f"\n"
        f"mean delta: {delta.mean():+.4f}\n"
        f"median delta: {delta.median():+.4f}\n"
        f"std delta: {delta.std():.4f}\n"
        f"MAE: {delta.abs().mean():.4f}\n"
        f"RMSE: {np.sqrt((delta**2).mean()):.4f}"
    )
    ax.text(0.02, 0.95, summary, transform=ax.transAxes, fontsize=9,
            verticalalignment='top', bbox=dict(boxstyle='round', facecolor='lightyellow', alpha=0.9),
            family='monospace')

    # 4b. Positive vs negative error breakdown
    ax = axes[1]
    if len(pos_delta) > 0:
        ax.hist(pos_delta, bins=np.arange(0, 0.52, 0.01),
                color='#66BB6A', edgecolor='white', alpha=0.75,
                label=f'Claude better (n={len(pos_delta)}, mean=+{pos_delta.mean():.4f})')
    if len(neg_delta) > 0:
        ax.hist(neg_delta.abs(), bins=np.arange(0, 0.52, 0.01),
                color='#EF5350', edgecolor='white', alpha=0.75,
                label=f'Fixed better (n={len(neg_delta)}, mean=−{neg_delta.abs().mean():.4f})')
    ax.set_xlabel('|Delta| (absolute difference)')
    ax.set_ylabel('Rules count')
    ax.set_title('Error Magnitude: Claude Better (green) vs Fixed Better (red)')
    ax.legend(fontsize=9)

    plt.tight_layout()
    path4 = f"{OUTPUT_DIR}/fig4_delta_distribution.png"
    fig.savefig(path4)
    print(f"[viz] Saved {path4}")
    plt.close(fig)

    # ── 5. Scatter plot: fixed vs claude ─────────────────────────────
    fig, ax = plt.subplots(figsize=(8, 8))
    ax.scatter(both['fixed_similarity'], both['claude_similarity'],
               alpha=0.3, s=10, c='#4C72B0')
    ax.plot([0, 1], [0, 1], 'r--', linewidth=1, alpha=0.7, label='y = x (equal)')
    ax.set_xlabel('fixed_rule similarity')
    ax.set_ylabel('claude_fixed_rule similarity')
    ax.set_title(f'fixed vs claude Similarity (n={len(both):,})')
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.set_aspect('equal')
    ax.grid(alpha=0.2)
    ax.legend(fontsize=9)

    # Count above/below diagonal
    above = (both['claude_similarity'] > both['fixed_similarity']).sum()
    below = (both['fixed_similarity'] > both['claude_similarity']).sum()
    ax.text(0.05, 0.92, f'Above line (claude>fixed): {above}',
            transform=ax.transAxes, fontsize=9, color='green')
    ax.text(0.05, 0.87, f'Below line (fixed>claude): {below}',
            transform=ax.transAxes, fontsize=9, color='red')

    plt.tight_layout()
    path5 = f"{OUTPUT_DIR}/fig5_scatter_fixed_vs_claude.png"
    fig.savefig(path5)
    print(f"[viz] Saved {path5}")
    plt.close(fig)

    # ── 6. Publication figure: delta histogram + scatter side by side ─
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 5))

    # 6a. Delta histogram (left)
    bins_d = np.arange(-0.5, 0.52, 0.01)
    ax1.hist(delta, bins=bins_d, color='#64B5F6', edgecolor='white',
             linewidth=0.3, alpha=0.85)
    ax1.axvline(0, color='black', linestyle='-', linewidth=0.8)
    ax1.axvline(delta.mean(), color='#D32F2F', linestyle='--', linewidth=1.3,
                label=f'Mean: {delta.mean():+.4f}')
    ax1.axvline(delta.median(), color='#F57C00', linestyle='--', linewidth=1.3,
                label=f'Median: {delta.median():+.4f}')
    ax1.set_xlabel('$\\Delta$ (claude $-$ fixed)', fontsize=11)
    ax1.set_ylabel('Number of rules', fontsize=11)
    ax1.set_title('(a) Similarity difference distribution', fontsize=11, fontweight='bold')
    ax1.legend(fontsize=8, loc='upper left')

    stats_txt = (
        f"n = {len(delta):,}\n"
        f"MAE = {delta.abs().mean():.4f}\n"
        f"RMSE = {np.sqrt((delta**2).mean()):.4f}\n"
        f"claude > fixed: {len(pos_delta)} ({len(pos_delta)/len(delta)*100:.1f}%)\n"
        f"fixed > claude: {len(neg_delta)} ({len(neg_delta)/len(delta)*100:.1f}%)"
    )
    ax1.text(0.97, 0.95, stats_txt, transform=ax1.transAxes, fontsize=8,
             verticalalignment='top', horizontalalignment='right',
             bbox=dict(boxstyle='round,pad=0.4', facecolor='white', edgecolor='#BDBDBD', alpha=0.9),
             family='monospace')

    # 6b. Scatter (right)
    ax2.scatter(both['fixed_similarity'], both['claude_similarity'],
                alpha=0.25, s=8, c='#4C72B0', edgecolors='none')
    ax2.plot([0, 1], [0, 1], color='#D32F2F', linestyle='--', linewidth=1,
             alpha=0.7, label='$y = x$')
    ax2.set_xlabel('fixed_rule cosine similarity', fontsize=11)
    ax2.set_ylabel('claude_fixed_rule cosine similarity', fontsize=11)
    ax2.set_title('(b) Pairwise similarity comparison', fontsize=11, fontweight='bold')
    ax2.set_xlim(0, 1)
    ax2.set_ylim(0, 1)
    ax2.set_aspect('equal')
    ax2.grid(alpha=0.15)
    ax2.legend(fontsize=8, loc='lower right')

    above = (both['claude_similarity'] > both['fixed_similarity']).sum()
    below = (both['fixed_similarity'] > both['claude_similarity']).sum()
    ax2.text(0.05, 0.95, f'claude > fixed: {above}',
             transform=ax2.transAxes, fontsize=8, color='#2E7D32')
    ax2.text(0.05, 0.90, f'fixed > claude: {below}',
             transform=ax2.transAxes, fontsize=8, color='#C62828')

    plt.tight_layout(w_pad=3)
    path6 = f"{OUTPUT_DIR}/fig6_publication_delta_scatter.png"
    fig.savefig(path6, dpi=300, bbox_inches='tight')
    print(f"[viz] Saved {path6}")
    plt.close(fig)

    # ── Console summary ──────────────────────────────────────────────
    print(f"\n{'='*60}")
    print(f"[viz] ANALYSIS SUMMARY")
    print(f"{'='*60}")
    print(f"  All fixed_rule rules: {len(all_fixed):,}")
    print(f"    mean={all_fixed['fixed_similarity'].mean():.4f}, "
          f"median={all_fixed['fixed_similarity'].median():.4f}")
    print(f"\n  Paired rules (both sources): {len(both):,}")
    print(f"    fixed:  mean={both['fixed_similarity'].mean():.4f}, "
          f"median={both['fixed_similarity'].median():.4f}")
    print(f"    claude: mean={both['claude_similarity'].mean():.4f}, "
          f"median={both['claude_similarity'].median():.4f}")
    print(f"\n  Delta (claude − fixed):")
    print(f"    mean={delta.mean():+.4f}, median={delta.median():+.4f}")
    print(f"    MAE={delta.abs().mean():.4f}, RMSE={np.sqrt((delta**2).mean()):.4f}")
    print(f"    claude better: {len(pos_delta)} ({len(pos_delta)/len(delta)*100:.1f}%)")
    print(f"    fixed  better: {len(neg_delta)} ({len(neg_delta)/len(delta)*100:.1f}%)")
    print(f"    equal:         {len(zero_delta)} ({len(zero_delta)/len(delta)*100:.1f}%)")
    print(f"\n  Figures saved to {OUTPUT_DIR}/")


if __name__ == "__main__":
    main()
