#!/usr/bin/env python3
"""
delete_link_nav_rules.py

Eemaldab link/nav-müra reeglid (märgistatud `flag_link_nav_rules.py`-ga) REEGLI-
TASEMEL väljundfailidest. Iga reegel on neis failides omal real, seega kustutus
on puhas ridade eemaldamine võtme (row_id, rule_index) järgi.

Kanooniline allikas: refix_results_BGE_linkflag.xlsx (veerg link_nav_flag).

Sihtfailid:
  - prolog_out/semantic_refix/refix_results_BGE.xlsx          (võti row_id+rule_index)
  - prolog_out/semantic_refix/refix_results_TOTAL_parallel.xlsx (võti row_id+rule_index)
  - prolog_out/deontic_extract/methodology_comparison.xlsx     (võti lause_id_bge="row_id_rule_index")

EI puuduta lehe-tasemel master-faile (rules kokku liidetud tekstina) — vt
pipeline_workflow.md alajaotus "Link/nav-müra eemaldamine".

Iga fail varundatakse enne (_prebackup_<ts>.xlsx). Idempotentne: kui read on
juba kustutatud, ei muuda midagi. Kasuta --dry-run ülevaatuseks.
"""

import shutil
import sys
import time
from pathlib import Path

import pandas as pd

FLAG_XLSX = "prolog_out/semantic_refix/refix_results_BGE_linkflag.xlsx"


def load_flagged_keys():
    """Tagastab (set[(row_id,rule_index)], set['row_id_rule_index'])."""
    df = pd.read_excel(FLAG_XLSX)
    flagged = df[df["link_nav_flag"] == True]  # noqa: E712
    pairs = set()
    strkeys = set()
    for _, r in flagged.iterrows():
        rid = int(r["row_id"])
        ridx = int(r["rule_index"])
        pairs.add((rid, ridx))
        strkeys.add(f"{rid}_{ridx}")
    return pairs, strkeys


def backup(path: Path):
    ts = time.strftime("%Y%m%d_%H%M%S")
    bak = path.parent / f"{path.stem}_prebackup_{ts}{path.suffix}"
    shutil.copy2(path, bak)
    return bak


def delete_by_pair(path: str, pairs: set, dry: bool):
    p = Path(path)
    if not p.exists():
        print(f"  [SKIP] {path} puudub")
        return
    df = pd.read_excel(p)
    n0 = len(df)
    key = list(zip(df["row_id"].astype("Int64"), df["rule_index"].astype("Int64")))
    mask = pd.Series([(int(a), int(b)) in pairs if pd.notna(a) and pd.notna(b) else False
                      for a, b in key], index=df.index)
    n_del = int(mask.sum())
    print(f"\n[{path}]")
    print(f"  ridu={n0:,} | kustutaks={n_del:,} | jääb={n0-n_del:,}")
    if dry or n_del == 0:
        print("  [DRY/none] ei salvesta")
        return
    bak = backup(p)
    print(f"  varund: {bak.name}")
    df[~mask].to_excel(p, index=False, engine="openpyxl")
    print(f"  SALVESTATUD — eemaldatud {n_del:,} rida")


def delete_by_strkey(path: str, strkeys: set, col: str, dry: bool):
    p = Path(path)
    if not p.exists():
        print(f"  [SKIP] {path} puudub")
        return
    df = pd.read_excel(p)
    n0 = len(df)
    mask = df[col].astype(str).isin(strkeys)
    n_del = int(mask.sum())
    print(f"\n[{path}]")
    print(f"  ridu={n0:,} | kustutaks={n_del:,} (veerg {col}) | jääb={n0-n_del:,}")
    if dry or n_del == 0:
        print("  [DRY/none] ei salvesta")
        return
    bak = backup(p)
    print(f"  varund: {bak.name}")
    df[~mask].to_excel(p, index=False, engine="openpyxl")
    print(f"  SALVESTATUD — eemaldatud {n_del:,} rida")


def main():
    dry = "--dry-run" in sys.argv
    print(">>> DRY RUN <<<" if dry else ">>> REAALNE KUSTUTUS (varukoopiatega) <<<")

    pairs, strkeys = load_flagged_keys()
    print(f"Märgistatud link/nav-reegleid: {len(pairs):,} unikaalset (row_id,rule_index)")

    delete_by_pair("prolog_out/semantic_refix/refix_results_BGE.xlsx", pairs, dry)
    delete_by_pair("prolog_out/semantic_refix/refix_results_TOTAL_parallel.xlsx", pairs, dry)
    delete_by_strkey("prolog_out/deontic_extract/methodology_comparison.xlsx",
                     strkeys, "lause_id_bge", dry)

    print("\nValmis." + (" (DRY RUN — midagi ei muudetud)" if dry else ""))


if __name__ == "__main__":
    main()
