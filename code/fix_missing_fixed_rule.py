#!/usr/bin/env python3
"""
fix_missing_fixed_rule.py

Retrospektiivne patch `verify_fix_reverify_batches.py` bug-i jaoks:
kui `fix_applied=False` ja struktuur+semantika olid OK, jäi `fixed_rule`
veerg tühjaks. Skripti uus versioon kannab originaalreeglid `rules`-ist
edasi, aga eelmised väljundfailid vajavad käsitsi parandust.

Töötab idempotentselt — kui patch on juba rakendatud (st. fixed_rule
veerus on sama tekst kui rules veerus), ei muuda midagi.

Mõjutatud failid:
  - out_verify/master_rules_table_verified.xlsx
  - out_verify/master_rules_table_claude_verified.xlsx
"""

import shutil
import sys
import time
from pathlib import Path

import pandas as pd

PATCH_TAG = "[RETRO-PATCH 2026-06] fix_applied=False, kopeeritud rules -> fixed_rule"

TARGET_FILES = [
    "out_verify/master_rules_table_verified.xlsx",
    "out_verify/master_rules_table_claude_verified.xlsx",
]


def patch_file(path: str, dry_run: bool = False) -> dict:
    """Patch ühe Exceli faili. Tagastab statistika."""
    p = Path(path)
    if not p.exists():
        print(f"  [SKIP] {path} — fail puudub")
        return {"file": path, "patched": 0, "skipped_existing": 0, "reason": "no file"}

    df = pd.read_excel(p)
    print(f"\n[{path}]")
    print(f"  Ridu: {len(df)}, tulpasid: {len(df.columns)}")

    # Leia kandidaadid
    has_rules = df["rules"].notna() & df["rules"].astype(str).str.strip().ne("")
    no_fixed = df["fixed_rule"].isna() | df["fixed_rule"].astype(str).str.strip().isin(["", "NULL", "nan"])
    # fix_applied võib olla bool, str või nan
    fix_false = df["fix_applied"].astype(str).str.lower().isin(["false", "0", "0.0"])

    candidates = df[has_rules & no_fixed & fix_false]
    print(f"  Kandidaate (rules olemas, fixed_rule tühi, fix_applied=False): {len(candidates)}")

    if len(candidates) == 0:
        print(f"  [SKIP] midagi pole parandada")
        return {"file": path, "patched": 0, "skipped_existing": 0, "reason": "no candidates"}

    if dry_run:
        print(f"  [DRY RUN] ei tee muudatusi")
        return {"file": path, "patched": 0, "skipped_existing": 0, "reason": "dry_run", "would_patch": len(candidates)}

    # Varundus
    ts = time.strftime("%Y%m%d_%H%M%S")
    backup = p.parent / (p.stem + f"_prebackup_{ts}" + p.suffix)
    shutil.copy2(p, backup)
    print(f"  Varundatud: {backup.name}")

    # Rakenda patch
    patched = 0
    for idx in candidates.index:
        rules_text = str(df.at[idx, "rules"]).strip()
        df.at[idx, "fixed_rule"] = rules_text

        # Lisa märkus fix_notes-i (säilita olemasolev)
        existing_notes = df.at[idx, "fix_notes"]
        if pd.notna(existing_notes) and str(existing_notes).strip():
            new_notes = f"{existing_notes} | {PATCH_TAG}"
        else:
            new_notes = PATCH_TAG
        df.at[idx, "fix_notes"] = new_notes
        patched += 1

    # Salvesta tagasi
    df.to_excel(p, index=False, engine="openpyxl")
    print(f"  PATCH RAKENDATUD: {patched} rida")
    return {"file": path, "patched": patched, "backup": str(backup)}


def main():
    dry_run = "--dry-run" in sys.argv
    if dry_run:
        print(">>> DRY RUN — ei muuda midagi <<<")

    results = []
    for target in TARGET_FILES:
        results.append(patch_file(target, dry_run=dry_run))

    print()
    print("=" * 70)
    print("KOKKUVÕTE")
    print("=" * 70)
    for r in results:
        if "would_patch" in r:
            print(f"  {r['file']}: hakkaks patchima {r['would_patch']} rida")
        elif r.get("patched", 0) > 0:
            print(f"  {r['file']}: PATCHITUD {r['patched']} rida, varund: {Path(r['backup']).name}")
        else:
            print(f"  {r['file']}: nothing to do ({r.get('reason', 'n/a')})")


if __name__ == "__main__":
    main()
