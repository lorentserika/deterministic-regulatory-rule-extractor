#!/usr/bin/env python3
"""
Compare OpenAI vs BGE cosine similarities from refix_results_BGE.xlsx.
Produces:
  1. Line plot: sorted cosine values for both models
  2. Histogram: distribution of delta (BGE - OpenAI)
"""

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

INPUT_XLSX = "prolog_out/semantic_refix/refix_results_BGE.xlsx"
OUTPUT_DIR = "prolog_out/semantic_refix"
THRESHOLD = 0.70

df = pd.read_excel(INPUT_XLSX)
openai_cos = df['best_cosine'].fillna(0).astype(float).values
bge_cos = df['bge_cosine'].fillna(0).astype(float).values
delta = bge_cos - openai_cos

# Sort both by OpenAI cosine for the line plot
sort_idx = np.argsort(openai_cos)
openai_sorted = openai_cos[sort_idx]
bge_sorted = bge_cos[sort_idx]

# ── Figure 1: Line plot ──────────────────────────────────────────────
fig, ax = plt.subplots(figsize=(14, 6))
x = np.arange(len(openai_sorted))

ax.plot(x, openai_sorted, color='#e74c3c', linewidth=0.4, alpha=0.8,
        label=f'OpenAI text-embedding-3-small (mean={openai_cos.mean():.4f})')
ax.plot(x, bge_sorted, color='#2980b9', linewidth=0.4, alpha=0.8,
        label=f'BGE-large-en-v1.5 (mean={bge_cos.mean():.4f})')

ax.axhline(y=THRESHOLD, color='gray', linestyle='--', linewidth=1, alpha=0.7,
           label=f'Threshold ({THRESHOLD})')

ax.set_xlabel('Rules (sorted by OpenAI cosine)', fontsize=12)
ax.set_ylabel('Length-penalized cosine similarity', fontsize=12)
ax.set_title('Rule–passage cosine similarity: OpenAI vs BGE', fontsize=14)
ax.set_ylim(0.0, 1.05)
ax.legend(fontsize=10, loc='upper left')
ax.grid(axis='y', alpha=0.3)

# Annotate counts above threshold
oai_above = (openai_cos >= THRESHOLD).sum()
bge_above = (bge_cos >= THRESHOLD).sum()
total = len(df)
ax.text(0.98, 0.15,
        f'Above {THRESHOLD}:\n'
        f'  OpenAI: {oai_above:,} ({oai_above/total*100:.1f}%)\n'
        f'  BGE:    {bge_above:,} ({bge_above/total*100:.1f}%)',
        transform=ax.transAxes, fontsize=10, va='bottom', ha='right',
        bbox=dict(boxstyle='round', facecolor='white', alpha=0.8),
        family='monospace')

plt.tight_layout()
fig.savefig(f'{OUTPUT_DIR}/cosine_line_openai_vs_bge.png', dpi=150)
print(f'Saved: {OUTPUT_DIR}/cosine_line_openai_vs_bge.png')

# ── Figure 2: Delta histogram ────────────────────────────────────────
fig2, ax2 = plt.subplots(figsize=(12, 5))

bins = np.arange(-0.5, 0.52, 0.01)
ax2.hist(delta, bins=bins, color='#2980b9', alpha=0.7, edgecolor='white',
         linewidth=0.3)
ax2.axvline(x=0, color='#e74c3c', linestyle='--', linewidth=1.5,
            label='No difference')
ax2.axvline(x=np.mean(delta), color='#27ae60', linestyle='-', linewidth=1.5,
            label=f'Mean delta: {np.mean(delta):+.4f}')

bge_better = (delta > 0).sum()
oai_better = (delta < 0).sum()
ax2.text(0.02, 0.95,
         f'BGE better: {bge_better:,} ({bge_better/total*100:.1f}%)\n'
         f'OpenAI better: {oai_better:,} ({oai_better/total*100:.1f}%)\n'
         f'Mean delta: {np.mean(delta):+.4f}\n'
         f'Median delta: {np.median(delta):+.4f}',
         transform=ax2.transAxes, fontsize=10, va='top', ha='left',
         bbox=dict(boxstyle='round', facecolor='white', alpha=0.8),
         family='monospace')

ax2.set_xlabel('Delta (BGE − OpenAI cosine)', fontsize=12)
ax2.set_ylabel('Number of rules', fontsize=12)
ax2.set_title('Distribution of cosine similarity difference (BGE − OpenAI)', fontsize=14)
ax2.legend(fontsize=10)
ax2.grid(axis='y', alpha=0.3)

plt.tight_layout()
fig2.savefig(f'{OUTPUT_DIR}/cosine_delta_histogram.png', dpi=150)
print(f'Saved: {OUTPUT_DIR}/cosine_delta_histogram.png')

# ── Figure 3: Both models histograms overlaid ────────────────────────
fig3, ax3 = plt.subplots(figsize=(12, 5))

bins3 = np.arange(0.0, 1.02, 0.02)
ax3.hist(openai_cos, bins=bins3, color='#e74c3c', alpha=0.5,
         label=f'OpenAI (mean={openai_cos.mean():.4f})', edgecolor='white', linewidth=0.3)
ax3.hist(bge_cos, bins=bins3, color='#2980b9', alpha=0.5,
         label=f'BGE (mean={bge_cos.mean():.4f})', edgecolor='white', linewidth=0.3)

ax3.axvline(x=THRESHOLD, color='gray', linestyle='--', linewidth=1.5,
            label=f'Threshold ({THRESHOLD})')

ax3.set_xlabel('Length-penalized cosine similarity', fontsize=12)
ax3.set_ylabel('Number of rules', fontsize=12)
ax3.set_title('Cosine similarity distribution: OpenAI vs BGE', fontsize=14)
ax3.legend(fontsize=10)
ax3.grid(axis='y', alpha=0.3)

plt.tight_layout()
fig3.savefig(f'{OUTPUT_DIR}/cosine_distribution_overlay.png', dpi=150)
print(f'Saved: {OUTPUT_DIR}/cosine_distribution_overlay.png')

plt.show()
print('\nDone!')