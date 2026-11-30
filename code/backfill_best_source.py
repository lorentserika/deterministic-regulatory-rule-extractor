#!/usr/bin/env python3
"""
backfill_best_source.py

Täidab puuduvad `best_rule`, `best_source`, `best_cosine` veerud
730 uue reegli jaoks refix_results_BGE.xlsx-is (need lisati
supplemental_refix.py-iga, aga see ei arvutanud best_*-i).

Loogika (sama nagu patch_claude_rules() semantic_refix.py-s):
  default: best_source = "fixed_rule", best_rule = fixed_rule_cleaned,
           best_cosine = cosine_similarity
  KUI double_cosine_similarity > cosine_similarity JA double_fixed_rule olemas:
    best_source = "double_refix", best_rule = double_fixed_rule,
    best_cosine = double_cosine_similarity

Idempotentne — kui best_source on juba mitte-NaN, ei muuda.
"""

import shutil
import time
from pathlib import Path

import pandas as pd

TARGET = "prolog_out/semantic_refix/refix_results_BGE.xlsx"


def main():
    p = Path(TARGET)
    print(f"Loen {p}...")
    df = pd.read_excel(p)
    print(f"  Ridu: {len(df)}, tulpasid: {len(df.columns)}")

    # Leia read, kus best_source on tühi (NaN/empty)
    is_empty = df["best_source"].isna() | (df["best_source"].astype(str).str.strip() == "")
    print(f"  Read, kus best_source puudub: {is_empty.sum()}")

    if is_empty.sum() == 0:
        print("Midagi pole täita")
        return

    # Varundus
    ts = time.strftime("%Y%m%d_%H%M%S")
    backup = str(p).replace(".xlsx", f"_prebackup_backfill_{ts}.xlsx")
    shutil.copy2(p, backup)
    print(f"  Varundatud: {backup}")

    n_fixed = 0
    n_double = 0
    for idx in df[is_empty].index:
        row = df.loc[idx]
        cos = row.get("cosine_similarity")
        dbl_cos = row.get("double_cosine_similarity")
        dbl_rule = row.get("double_fixed_rule")
        fixed_cleaned = row.get("fixed_rule_cleaned")

        use_double = (
            pd.notna(dbl_cos) and pd.notna(cos) and float(dbl_cos) > float(cos)
            and pd.notna(dbl_rule) and str(dbl_rule).strip()
        )
        if use_double:
            df.at[idx, "best_source"] = "double_refix"
            df.at[idx, "best_rule"] = dbl_rule
            df.at[idx, "best_cosine"] = round(float(dbl_cos), 4)
            n_double += 1
        else:
            df.at[idx, "best_source"] = "fixed_rule"
            df.at[idx, "best_rule"] = fixed_cleaned
            df.at[idx, "best_cosine"] = round(float(cos), 4) if pd.notna(cos) else None
            n_fixed += 1

    df.to_excel(p, index=False, engine="openpyxl")
    print()
    print(f"  Täidetud: {n_fixed + n_double} rida")
    print(f"    fixed_rule:   {n_fixed}")
    print(f"    double_refix: {n_double}")
    print(f"  Salvestatud: {p}")

    # Lõpuverifitseerimine
    print()
    print("Lõplik best_source jagunemine:")
    print(df["best_source"].value_counts(dropna=False))


if __name__ == "__main__":
    main()