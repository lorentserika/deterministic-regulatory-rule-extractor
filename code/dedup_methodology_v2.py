#!/usr/bin/env python3
"""
dedup_methodology_v2.py

methodology_comparison_v2.xlsx sisaldas duplikaate: sama deontic-reegel
(deontic_rule + deontic_source_sentence) kordus mitmel real.

Allikad:
  - deontic_only orphane, kus sama source_sentence kordub (deontic-ekstraktor
    tekitas mitu deontic_id-d sama lause kohta)  -> valdav osa
  - üks deontic-reegel, mis matchis mitu LLM-passage'it (mitu-mitmele)

Strateegia: dedup võtmega (deontic_rule, deontic_source_sentence) -> hoia igast
grupist ALLES parima match_score-ga rida (NaN skoorid lõppu). llm_only ridadel
on deontic-pool tühi, seega NEID EI dedup'ita (muidu koonduks kõik üheks).
Originaal varundatakse .bak.xlsx-i.
"""

import shutil
from pathlib import Path

import pandas as pd

XLSX = Path("prolog_out/deontic_extract/methodology_comparison_v2.xlsx")
BACKUP = XLSX.with_suffix(".bak.xlsx")
DEDUP_KEY = ["deontic_rule", "deontic_source_sentence"]


def main() -> None:
    df = pd.read_excel(XLSX, sheet_name="Sheet1")
    n0 = len(df)

    # varundus (ainult kui pole veel olemas, et mitte üle kirjutada juba puhastatut)
    if not BACKUP.exists():
        shutil.copy2(XLSX, BACKUP)
        print(f"Varukoopia: {BACKUP}")
    else:
        print(f"Varukoopia juba olemas, jätan alles: {BACKUP}")

    # llm_only ridadel pole deontic-poolt -> jäta dedup'ist välja, hoia kõik alles
    is_llm_only = df["llm_only"].fillna(False).astype(bool)
    keep_part = df[is_llm_only]
    dedup_pool = df[~is_llm_only]

    # kõrgeim match_score esimeseks (NaN lõppu), seejärel dedup deontic-reegli järgi
    deduped = (
        dedup_pool.sort_values("match_score", ascending=False, na_position="last")
        .drop_duplicates(subset=DEDUP_KEY, keep="first")
    )

    # ühenda tagasi ja taasta algne ridade järjekord (indeksi järgi)
    df_dedup = pd.concat([keep_part, deduped]).sort_index()

    removed = n0 - len(df_dedup)
    df_dedup.to_excel(XLSX, sheet_name="Sheet1", index=False)

    print(f"Read: {n0} -> {len(df_dedup)}  (eemaldatud {removed})")
    for c in ["same_source", "cosine_match", "llm_only", "deontic_only"]:
        if c in df_dedup.columns:
            print(f"  {c}: {int(df_dedup[c].fillna(False).astype(bool).sum())}")


if __name__ == "__main__":
    main()