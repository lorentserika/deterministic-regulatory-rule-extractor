#!/usr/bin/env python3
import pandas as pd
import matplotlib.pyplot as plt
import numpy as np

df = pd.read_excel('out_verify/master_rules_table_claude_verified.xlsx', engine='openpyxl')

print("=" * 100)
print("LOPPANALUUS - CLAUDE VERIFICATION (FINAL)")
print("=" * 100)

total = len(df)
semantic_ok = (df['claude_semantic_ok'].astype(str) == 'True')
structure_ok = (df['claude_structure_ok'].astype(str) == 'True')
both_ok = semantic_ok & structure_ok

print(f"\n1. ULDINE JAOTUS ({total} rida):\n")
print(f"   Structure OK: {structure_ok.sum()} ({100*structure_ok.sum()/total:.1f}%)")
print(f"   Semantic OK: {semantic_ok.sum()} ({100*semantic_ok.sum()/total:.1f}%)")
print(f"   BOTH OK: {both_ok.sum()} ({100*both_ok.sum()/total:.1f}%)")

# BOTH OK breakdown
claude_suggested_change = (
    both_ok &
    df['claude_fixed_rule'].notna() &
    (df['claude_fixed_rule'].astype(str) != 'nan') &
    (df['claude_fixed_rule'].astype(str) != 'NULL') &
    (df['claude_fixed_rule'].astype(str) != '')
)

no_change = both_ok & ~claude_suggested_change

print(f"\n2. BOTH OK BREAKDOWN ({both_ok.sum()} rida):\n")
print(f"   Confirmed (no changes): {no_change.sum()} ({100*no_change.sum()/both_ok.sum():.1f}%)")
print(f"   Modified (changes suggested): {claude_suggested_change.sum()} ({100*claude_suggested_change.sum()/both_ok.sum():.1f}%)")

# Sarnasuse analüüs
similar_high = 0
similar_mid = 0
similar_low = 0

for idx in df[claude_suggested_change].index:
    row = df.loc[idx]
    fixed = str(row['fixed_rule']).strip()
    claude = str(row['claude_fixed_rule']).strip()

    if len(fixed) > 0:
        fixed_words = set(fixed.lower().split())
        claude_words = set(claude.lower().split())
        common = len(fixed_words & claude_words)
        total_words = len(fixed_words | claude_words)
        similarity = (common / total_words * 100) if total_words > 0 else 0

        if similarity > 80:
            similar_high += 1
        elif similarity > 50:
            similar_mid += 1
        else:
            similar_low += 1

print(f"\n3. MUUTUSTE ANALUUS ({claude_suggested_change.sum()} rida):\n")
print(f"   Minor change (>80% similar): {similar_high} ({100*similar_high/claude_suggested_change.sum():.1f}%)")
print(f"   Moderate change (50-80%): {similar_mid} ({100*similar_mid/claude_suggested_change.sum():.1f}%)")
print(f"   Significant change (<50%): {similar_low} ({100*similar_low/claude_suggested_change.sum():.1f}%)")

# Status breakdown
status_done = (df['claude_status'] == 'done').sum()
status_error = (df['claude_status'] == 'error').sum()
status_missing = df['claude_status'].isna().sum()

print(f"\n4. VERIFICATION STATUS:\n")
print(f"   Done (verified): {status_done} ({100*status_done/total:.1f}%)")
print(f"   Error: {status_error} ({100*status_error/total:.1f}%)")
print(f"   Not processed: {status_missing} ({100*status_missing/total:.1f}%)")

# LÕPPVASTUS
problematic = similar_mid + similar_low
ok_enough = no_change.sum() + similar_high

print(f"\n" + "=" * 100)
print("5. LOPPVASTUS\n")
print(f"   BOTH OK reegleid: {both_ok.sum()}")
print(f"   - Toeliselt head: {ok_enough} ({100*ok_enough/both_ok.sum():.1f}%)")
print(f"   - Vajab tahelepanu: {problematic} ({100*problematic/both_ok.sum():.1f}%)")
print(f"\n   semantic_ok + structure_ok on: {'PIISAV' if problematic/both_ok.sum() < 0.10 else 'EBAPIISAV'}")

# LOO DIAGRAMMID
fig, axes = plt.subplots(1, 2, figsize=(12, 5))
fig.suptitle('Claude Validation Analysis - Final Results', fontsize=14, fontweight='bold')

# A) BOTH OK breakdown
ax = axes[0]
categories = ['Confirmed\n(no changes)', 'Modified\n(changes suggested)']
values = [no_change.sum(), claude_suggested_change.sum()]
colors_bar = ['#2ecc71', '#e74c3c']

bars = ax.bar(categories, values, color=colors_bar, edgecolor='black', linewidth=1.5, width=0.6)
ax.set_ylabel('Number of Rules', fontsize=12, fontweight='bold')
ax.set_title(f'A) "Both OK" Rules Breakdown\n(n={both_ok.sum()} validated rules)', fontsize=12, fontweight='bold')
ax.grid(axis='y', alpha=0.3, linestyle='--')
ax.set_ylim(0, max(values) * 1.2)

for bar, val in zip(bars, values):
    height = bar.get_height()
    ax.text(bar.get_x() + bar.get_width()/2., height + 30,
            f'{int(val)}\n({100*val/both_ok.sum():.1f}%)',
            ha='center', va='bottom', fontweight='bold', fontsize=11)

# B) Severity breakdown
ax = axes[1]
categories_sev = [f'False Positives\n({claude_suggested_change.sum()} rules)']
width = 0.5
x = np.arange(len(categories_sev))

bar1 = ax.bar(x, similar_high, width,
              label=f'Minor change (>80% similar): {similar_high} ({100*similar_high/claude_suggested_change.sum():.0f}%)',
              color='#f39c12', edgecolor='black', linewidth=1.5)
bar2 = ax.bar(x, similar_mid, width, bottom=similar_high,
              label=f'Moderate change (50-80%): {similar_mid} ({100*similar_mid/claude_suggested_change.sum():.0f}%)',
              color='#e67e22', edgecolor='black', linewidth=1.5)
bar3 = ax.bar(x, similar_low, width, bottom=[similar_high + similar_mid],
              label=f'Significant change (<50%): {similar_low} ({100*similar_low/claude_suggested_change.sum():.0f}%)',
              color='#e74c3c', edgecolor='black', linewidth=1.5)

ax.set_ylabel('Number of Rules', fontsize=12, fontweight='bold')
ax.set_title('B) Severity of Model Modifications\n(False Positive Analysis)', fontsize=12, fontweight='bold')
ax.set_xticks(x)
ax.set_xticklabels(categories_sev, fontsize=11)
ax.legend(loc='upper right', fontsize=9, framealpha=0.9)
ax.grid(axis='y', alpha=0.3, linestyle='--')

# Add segment labels
cumsum = 0
for val in [similar_high, similar_mid, similar_low]:
    if val > 20:
        ax.text(0, cumsum + val/2, f'{val}', ha='center', va='center',
                fontweight='bold', fontsize=11, color='white')
    cumsum += val

plt.tight_layout()
plt.savefig('out_verify/diagram_validation_FINAL.png', dpi=150, bbox_inches='tight')
print("\nDiagramm salvestatud: out_verify/diagram_validation_FINAL.png")

# PUBLIKATSIOONI TEKST
text_et = f"""Reeglite valideerimiseks kasutati Claude mudelit (claude-sonnet-4-20250514), mis hindas
iga reegli struktuurilist korrektsust (IF-THEN-ELSE formaat) ja semantilist vastavust
algtekstiga. Kokku 3125 reeglist said {both_ok.sum()} ({100*both_ok.sum()/total:.1f}%) molema
kriteeriumi jargi positiivse hinnangu. Siiski ilmnes oluline metodoloogiline probleem:
{claude_suggested_change.sum()} juhul ({100*claude_suggested_change.sum()/both_ok.sum():.1f}%
positiivsetest) pakkus mudel ise parandusi, mis viitab vastuolule hinnangu ja tegeliku
kvaliteedi vahel. Nendest muutustest {problematic} ({100*problematic/claude_suggested_change.sum():.1f}%)
olid sisulised, muutes reegli sisu rohkem kui 20%. See näitab, et ainuuksi struktuuri- ja
semantikakontroll ei ole piisav reeglite kvaliteedi hindamiseks ning vajab taiendavat
kasitsi ulevaatust."""

text_en = f"""For rule validation, we employed the Claude model (claude-sonnet-4-20250514) to assess
each rule's structural correctness (IF-THEN-ELSE format) and semantic alignment with
the source text. Of 3,125 rules, {both_ok.sum()} ({100*both_ok.sum()/total:.1f}%) received positive
validation on both criteria. However, a significant methodological issue emerged: in
{claude_suggested_change.sum()} cases ({100*claude_suggested_change.sum()/both_ok.sum():.1f}% of
validated rules), the model itself suggested modifications, indicating a discrepancy
between the validation assessment and actual quality. Of these modifications, {problematic}
({100*problematic/claude_suggested_change.sum():.1f}%) were substantial, altering more than 20% of
the rule content. This finding demonstrates that structural and semantic validation alone
is insufficient for assessing rule quality and requires supplementary manual review."""

pub_text = f"""
TEKST PUBLIKATSIOONI JAOKS (eesti keeles):
================================================================================

{text_et}

================================================================================
TEKST PUBLIKATSIOONI JAOKS (inglise keeles):
================================================================================

{text_en}

================================================================================
"""

print(pub_text)

with open('out_verify/publication_text_validation_FINAL.txt', 'w', encoding='utf-8') as f:
    f.write(pub_text)

print("Tekst salvestatud: out_verify/publication_text_validation_FINAL.txt")
