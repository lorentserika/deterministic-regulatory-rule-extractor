#!/usr/bin/env python3
"""
parralel_tekst1.py

Ehitab paralleelse väljundtabeli, mis ühendab:
  - out_verify/master_rules_table_claude_verified.xlsx (fixed_rule, claude_fixed_rule, jms.)
  - prolog_out/semantic_refix/refix_results_BGE.xlsx  (row_id, rule_index,
    fixed_rule_cleaned, best_passage, double_fixed_rule, double_best_passage)

Lõpptulemus salvestatakse:
  prolog_out/semantic_refix/refix_results_TOTAL_parallel.xlsx

Skript on üles ehitatud sammude kaupa eraldiseisvate funktsioonidena.
Iga funktsioon salvestab oma vahetulemuse `_state_parallel/` kausta,
nii et neid saab jooksutada mitu korda ilma eelmist tulemust rikkumata.
"""

import os
import pickle
import re

import numpy as np
import pandas as pd

# ── Konfiguratsioon ──────────────────────────────────────────────────
MASTER_XLSX = "out_verify/master_rules_table_claude_verified.xlsx"
BGE_XLSX = "prolog_out/semantic_refix/refix_results_BGE.xlsx"
OUTPUT_DIR = "prolog_out/semantic_refix"
OUTPUT_XLSX = f"{OUTPUT_DIR}/refix_results_TOTAL_parallel.xlsx"

# Metaviide: claude batch ID, mille jaoks see töötlus tehakse
CLAUDE_BATCH_REF = "batch_req_696fedf4d4f48190beec88ebe197b73a"

# Vahetulemuste seisundid (idempotentne uuesti jooksutamine)
STATE_DIR = f"{OUTPUT_DIR}/_state_parallel"
os.makedirs(STATE_DIR, exist_ok=True)

STATE_MASTER = f"{STATE_DIR}/01_master_loaded.pkl"
STATE_SPLIT = f"{STATE_DIR}/02_rules_split.pkl"
STATE_BGE = f"{STATE_DIR}/03_bge_loaded.pkl"
STATE_MERGED = f"{STATE_DIR}/04_merged.pkl"

# Veerud, mida me master Excelist sisse loeme
MASTER_COLUMNS = [
    "rules",
    "verify_structure_ok",
    "verify_issues",
    "fixed_rule",
    "fix_notes",
    "DOC_ids",
    "claude_batch_id",
    "claude_fixed_rule",
    "original",
]

# Veerud, mida me BGE Excelist sisse loeme
BGE_COLUMNS = [
    "row_id",
    "rule_index",
    "fixed_rule_cleaned",
    "best_passage",
    "double_fixed_rule",
    "double_best_passage",
    "best_rule",
    "best_cosine",
    "best_source",
]


# ── 1. funktsioon: lae master Excel ──────────────────────────────────
def load_master_data(force_reload: bool = False) -> pd.DataFrame:
    """Loe master_rules_table_claude_verified.xlsx ja vali vajalikud
    tulbad. Salvestab tulemuse pickle'isse — `force_reload=True` sunnib
    failist uuesti lugema.

    Returns: DataFrame `row_id` indeksiga (vastab master Exceli rea
    numbrile), tulbad MASTER_COLUMNS.
    """
    if os.path.exists(STATE_MASTER) and not force_reload:
        with open(STATE_MASTER, "rb") as f:
            df = pickle.load(f)
        print(f"[1] Laetud cache'ist: {len(df)} rida -> {STATE_MASTER}")
        return df

    print(f"[1] Loen {MASTER_XLSX} ...")
    df_raw = pd.read_excel(MASTER_XLSX)
    print(f"    Toorread: {len(df_raw)}, tulbad: {len(df_raw.columns)}")

    # Kontrolli puuduvaid veerge
    missing = [c for c in MASTER_COLUMNS if c not in df_raw.columns]
    if missing:
        raise ValueError(f"Master Exceli puuduvad tulbad: {missing}")

    df = df_raw[MASTER_COLUMNS].copy()
    df.index.name = "row_id"  # rea originaalne indeks 0..N-1

    with open(STATE_MASTER, "wb") as f:
        pickle.dump(df, f)
    print(f"    Salvestatud: {STATE_MASTER} ({len(df)} rida, {len(df.columns)} tulpa)")

    return df


# ── Reeglite tükeldamise abifunktsioonid (semantic_refix.py loogika) ─
_ELSE_FILLER_RE = re.compile(
    r"\bELSE\s+"
    r"(?:"
    r"the ORIGINAL[^.;]*"
    r"|no (?:specific |alternative )?(?:action|guidance|recommendation)[^.;]*"
    r"(?:in the ORIGINAL[^.;]*)?"
    r")"
    r"[.;]?\s*",
    re.IGNORECASE,
)



def clean_rule(rule_text: str) -> str:
    """Eemalda 'ELSE the ORIGINAL...' tüüpi täitetekstid."""
    return _ELSE_FILLER_RE.sub("", rule_text).strip()


def split_rules(text):
    """Tükelda 'IF ... THEN ... ELSE ...' tekst eraldi reegliteks.
    Sama loogika nagu semantic_refix.py-s, et rule_index sobiks
    refix_results_BGE.xlsx-iga."""
    if not text or pd.isna(text):
        return []
    text = str(text).strip()
    if "IF " in text:
        parts = text.split("IF ")
        rules = []
        for part in parts[1:]:
            original = "IF " + part.strip()
            cleaned = clean_rule(original)
            if cleaned:
                rules.append({"original_rule": original, "clean_rule": cleaned})
        return rules
    result = []
    for r in text.split(";"):
        r = r.strip()
        if r and r.upper().startswith("IF "):
            cleaned = clean_rule(r)
            if cleaned:
                result.append({"original_rule": r, "clean_rule": cleaned})
    return result


# ── 2. funktsioon: tükelda fixed_rule ja claude_fixed_rule reegliteks
def split_master_rules(force_reload: bool = False) -> pd.DataFrame:
    """Tükelda master Exceli `fixed_rule` ja `claude_fixed_rule` eraldi
    reegliteks. Iga rida väljundis = üks reegel (row_id + rule_index
    võtmega).

    Mõlemad allikad tükeldatakse sõltumatult ja liidetakse OUTER JOIN'iga
    (row_id, rule_index) järgi — kui claude'l on rohkem/vähem reegleid kui
    fixed_rule'l, säilitatakse mõlemad.

    Returns: DataFrame veergudega
        row_id, rule_index,
        fixed_rule, fixed_rule_cleaned,
        claude_fixed_rule, claude_fixed_rule_cleaned,
        verify_structure_ok, verify_issues, fix_notes,
        DOC_ids, claude_batch_id, original
    """
    if os.path.exists(STATE_SPLIT) and not force_reload:
        with open(STATE_SPLIT, "rb") as f:
            df = pickle.load(f)
        print(f"[2] Laetud cache'ist: {len(df)} reeglit -> {STATE_SPLIT}")
        return df

    df_master = load_master_data()

    fixed_rows = []
    claude_rows = []
    rules_rows = []
    for row_id, row in df_master.iterrows():
        # passthrough väljad iga reegli juures
        meta = {
            "verify_structure_ok": row.get("verify_structure_ok"),
            "verify_issues": row.get("verify_issues"),
            "fix_notes": row.get("fix_notes"),
            "DOC_ids": row.get("DOC_ids"),
            "claude_batch_id": row.get("claude_batch_id"),
            "original": row.get("original"),
        }

        # fixed_rule pool
        fr_text = row.get("fixed_rule")
        if pd.notna(fr_text):
            for ri, rule in enumerate(split_rules(fr_text)):
                fixed_rows.append({
                    "row_id": row_id,
                    "rule_index": ri,
                    "fixed_rule": rule["original_rule"],
                    "fixed_rule_cleaned": rule["clean_rule"],
                    **meta,
                })

        # claude_fixed_rule pool
        cfr_text = row.get("claude_fixed_rule")
        if pd.notna(cfr_text):
            for ri, rule in enumerate(split_rules(cfr_text)):
                claude_rows.append({
                    "row_id": row_id,
                    "rule_index": ri,
                    "claude_fixed_rule": rule["original_rule"],
                    "claude_fixed_rule_cleaned": rule["clean_rule"],
                })

        # rules pool (fikseerimata, originaal genereeritud reeglid)
        r_text = row.get("rules")
        if pd.notna(r_text):
            for ri, rule in enumerate(split_rules(r_text)):
                rules_rows.append({
                    "row_id": row_id,
                    "rule_index": ri,
                    "rules": rule["original_rule"],
                    "rules_cleaned": rule["clean_rule"],
                })

    df_fixed = pd.DataFrame(fixed_rows)
    df_claude = pd.DataFrame(claude_rows)
    df_rules = pd.DataFrame(rules_rows)

    print(f"    fixed_rule reeglid:        {len(df_fixed):,}")
    print(f"    claude_fixed_rule reeglid: {len(df_claude):,}")
    print(f"    rules reeglid:             {len(df_rules):,}")

    # Outer-join (row_id, rule_index) järgi
    if df_claude.empty:
        df = df_fixed.copy()
        df["claude_fixed_rule"] = None
        df["claude_fixed_rule_cleaned"] = None
    else:
        df = pd.merge(
            df_fixed, df_claude,
            on=["row_id", "rule_index"],
            how="outer",
        )

    if not df_rules.empty:
        df = pd.merge(df, df_rules, on=["row_id", "rule_index"], how="outer")
    else:
        df["rules"] = None
        df["rules_cleaned"] = None

    # fixed_rule_previous: kui `rules` puhastatud erineb fixed_rule_cleaned'ist,
    # talleta originaal `rules` tekst; muidu None (et mitte korrata sama infot).
    def _diff_or_none(row):
        r_cleaned = row.get("rules_cleaned")
        f_cleaned = row.get("fixed_rule_cleaned")
        if pd.isna(r_cleaned):
            return None
        if pd.isna(f_cleaned):
            return row.get("rules")
        if str(r_cleaned).strip() == str(f_cleaned).strip():
            return None
        return row.get("rules")

    df["fixed_rule_previous"] = df.apply(_diff_or_none, axis=1)
    n_prev = df["fixed_rule_previous"].notna().sum()
    print(f"    fixed_rule_previous (erinev rules vs fixed_rule): {n_prev:,}")

    df = df.sort_values(["row_id", "rule_index"]).reset_index(drop=True)

    # Veerud korraliku järjestusega
    col_order = [
        "row_id", "rule_index",
        "rules",
        "fixed_rule", "fixed_rule_cleaned",
        "fixed_rule_previous",
        "claude_fixed_rule", "claude_fixed_rule_cleaned",
        "verify_structure_ok", "verify_issues", "fix_notes",
        "DOC_ids", "claude_batch_id", "original",
    ]
    df = df[[c for c in col_order if c in df.columns]]

    with open(STATE_SPLIT, "wb") as f:
        pickle.dump(df, f)
    print(f"    Salvestatud: {STATE_SPLIT} ({len(df)} reeglit)")

    return df


# ── 3. funktsioon: lae refix_results_BGE.xlsx ────────────────────────
def load_bge_data(force_reload: bool = False) -> pd.DataFrame:
    """Loe refix_results_BGE.xlsx ja vali ainult vajalikud tulbad:
    row_id, rule_index, fixed_rule_cleaned, best_passage,
    double_fixed_rule, double_best_passage.

    Salvestab pickle'isse — `force_reload=True` sunnib uuesti lugema.
    """
    if os.path.exists(STATE_BGE) and not force_reload:
        with open(STATE_BGE, "rb") as f:
            df = pickle.load(f)
        print(f"[3] Laetud cache'ist: {len(df)} rida -> {STATE_BGE}")
        return df

    print(f"[3] Loen {BGE_XLSX} ...")
    df_raw = pd.read_excel(BGE_XLSX)
    print(f"    Toorread: {len(df_raw)}, tulbad: {len(df_raw.columns)}")

    missing = [c for c in BGE_COLUMNS if c not in df_raw.columns]
    if missing:
        raise ValueError(f"BGE Exceli puuduvad tulbad: {missing}")

    df = df_raw[BGE_COLUMNS].copy()

    # Veendu, et row_id ja rule_index oleksid täisarvud
    df["row_id"] = df["row_id"].astype(int)
    df["rule_index"] = df["rule_index"].astype(int)

    with open(STATE_BGE, "wb") as f:
        pickle.dump(df, f)
    print(f"    Salvestatud: {STATE_BGE} ({len(df)} rida, {len(df.columns)} tulpa)")

    return df


# ── 4. funktsioon: liida master (split) + BGE kokku ─────────────────
def merge_master_and_bge(force_reload: bool = False) -> pd.DataFrame:
    """Liida master split tulemused (funktsioon 2) ja BGE tulemused
    (funktsioon 3) kokku `(row_id, rule_index)` võtme järgi.

    OUTER JOIN — säilitatakse read mõlemast pool, ka kui üks pool puudub.

    Tulpade järjestus (vastavalt kasutaja spetsifikatsioonile):
        row_id, rule_index,
        fixed_rule (master),
        claude_fixed_rule (master),
        fixed_rule_cleaned (BGE),
        best_passage (BGE),
        double_fixed_rule (BGE),
        double_best_passage (BGE),
        claude_fixed_rule_cleaned, + meta tulbad master'ist.

    Kui `fixed_rule_cleaned` esineb mõlemal pool, võetakse BGE versioon
    (autoritatiivne, sest BGE failis oli sama tükeldamise tulemus).
    """
    if os.path.exists(STATE_MERGED) and not force_reload:
        with open(STATE_MERGED, "rb") as f:
            df = pickle.load(f)
        print(f"[4] Laetud cache'ist: {len(df)} rida -> {STATE_MERGED}")
        return df

    df_master = split_master_rules()
    df_bge = load_bge_data()

    # Master'i fixed_rule_cleaned ei vaja — BGE-l on sama veerg
    overlap_check = pd.merge(
        df_master[["row_id", "rule_index", "fixed_rule_cleaned"]],
        df_bge[["row_id", "rule_index", "fixed_rule_cleaned"]],
        on=["row_id", "rule_index"],
        how="inner",
        suffixes=("_master", "_bge"),
    )
    n_total = len(overlap_check)
    n_diff = (
        overlap_check["fixed_rule_cleaned_master"].fillna("")
        != overlap_check["fixed_rule_cleaned_bge"].fillna("")
    ).sum()
    print(f"    fixed_rule_cleaned kontrolloverlap: {n_total} ühisrida, "
          f"{n_diff} erinevust master vs BGE")

    df_master_no_cleaned = df_master.drop(columns=["fixed_rule_cleaned"])

    df = pd.merge(
        df_master_no_cleaned,
        df_bge,
        on=["row_id", "rule_index"],
        how="outer",
    )

    # Tulpade järjestus
    col_order = [
        "row_id", "rule_index",
        "rules",
        "fixed_rule",
        "fixed_rule_previous",
        "claude_fixed_rule",
        "fixed_rule_cleaned",
        "best_passage",
        "double_fixed_rule",
        "double_best_passage",
        "claude_fixed_rule_cleaned",
        "best_rule", "best_source", "best_cosine",
        "verify_structure_ok", "verify_issues", "fix_notes",
        "DOC_ids", "claude_batch_id", "original",
    ]
    df = df[[c for c in col_order if c in df.columns]]
    df = df.sort_values(["row_id", "rule_index"]).reset_index(drop=True)

    with open(STATE_MERGED, "wb") as f:
        pickle.dump(df, f)
    print(f"    Salvestatud: {STATE_MERGED} ({len(df)} rida, {len(df.columns)} tulpa)")

    return df


# ── Värvimine: kollane = ainult rules, roosa = ainult fixed_rule ────
def _apply_highlights(xlsx_path: str, df: pd.DataFrame) -> None:
    """Värvi puuduvate reeglite read:
      - KOLLANE: `rules` olemas, `fixed_rule` puudub (kadusid fikseerimisel)
      - ROOSA:   `fixed_rule` olemas, `rules` puudub (lisati fikseerimisel)
    Värvitakse kogu rida üle (kõik tulbad)."""
    from openpyxl import load_workbook
    from openpyxl.styles import PatternFill

    yellow = PatternFill(start_color="FFFF00", end_color="FFFF00", fill_type="solid")
    pink = PatternFill(start_color="FFB6C1", end_color="FFB6C1", fill_type="solid")

    wb = load_workbook(xlsx_path)
    ws = wb.active
    n_cols = len(df.columns)

    n_yellow = n_pink = 0
    # header on rida 1, andmed algavad rea 2 juures
    for excel_row, (_, row) in enumerate(df.iterrows(), start=2):
        rules_present = pd.notna(row["rules"])
        fixed_present = pd.notna(row["fixed_rule"])
        if rules_present and not fixed_present:
            fill = yellow
            n_yellow += 1
        elif fixed_present and not rules_present:
            fill = pink
            n_pink += 1
        else:
            continue
        for col_i in range(1, n_cols + 1):
            ws.cell(row=excel_row, column=col_i).fill = fill

    wb.save(xlsx_path)
    print(f"    Värvitud: {n_yellow} kollast (ainult rules), {n_pink} roosat (ainult fixed_rule)")


# ── 5. funktsioon: salvesta lõpptulemus Excelisse ───────────────────
def save_output(force_overwrite: bool = False) -> str:
    """Salvesta funktsiooni 4 väljund Excel-failina:
    prolog_out/semantic_refix/refix_results_TOTAL_parallel.xlsx.

    Idempotentne — kui fail on juba olemas ja `force_overwrite=False`,
    teeb varundi (`*_prev_TIMESTAMP.xlsx`) enne ülekirjutamist, et eelmist
    tulemust mitte rikkuda.

    Pärast salvestamist värvitakse:
      - kollased read = ainult `rules` olemas (puudub `fixed_rule`-s)
      - roosad read   = ainult `fixed_rule` olemas (puudub `rules`-is)
    """
    df = merge_master_and_bge()

    if os.path.exists(OUTPUT_XLSX) and not force_overwrite:
        import time
        ts = time.strftime("%Y%m%d_%H%M%S")
        backup = OUTPUT_XLSX.replace(".xlsx", f"_prev_{ts}.xlsx")
        os.replace(OUTPUT_XLSX, backup)
        print(f"[5] Olemasolev fail varundatud: {backup}")

    df.to_excel(OUTPUT_XLSX, index=False, engine="openpyxl")
    print(f"[5] Salvestatud: {OUTPUT_XLSX} ({len(df)} rida, {len(df.columns)} tulpa)")

    _apply_highlights(OUTPUT_XLSX, df)
    print(f"    Värvimisega salvestatud: {OUTPUT_XLSX}")
    return OUTPUT_XLSX


# ── Mugavus: jooksuta kõik sammud järjest ───────────────────────────
def run_all(force: bool = False) -> str:
    """Jooksuta kõik funktsioonid järjest. `force=True` ehitab kõik
    vahetulemused uuesti üles (vana cache eiratakse)."""
    print(">>> RUN ALL <<<")
    load_master_data(force_reload=force)
    split_master_rules(force_reload=force)
    load_bge_data(force_reload=force)
    merge_master_and_bge(force_reload=force)
    path = save_output(force_overwrite=force)
    print(f">>> KÕIK SAMMUD VALMIS — {path}")
    return path


if __name__ == "__main__":
    import sys

    cmd = sys.argv[1] if len(sys.argv) > 1 else "1"
    force = "--force" in sys.argv

    if cmd == "1":
        df = load_master_data(force_reload=force)
        print()
        print("=" * 70)
        print("FUNKTSIOON 1 — load_master_data() väljund")
        print("=" * 70)
        print(f"Read: {len(df)}")
        print(f"Tulbad: {list(df.columns)}")
        print()
        print("Mitte-null arv tulpades:")
        print(df.notna().sum())
        print()
        print(f"Claude batch viide: {CLAUDE_BATCH_REF}")

    elif cmd == "2":
        df = split_master_rules(force_reload=force)
        print()
        print("=" * 70)
        print("FUNKTSIOON 2 — split_master_rules() väljund")
        print("=" * 70)
        print(f"Read kokku: {len(df)}")
        print(f"Tulbad: {list(df.columns)}")
        print()
        print("Mitte-null tulpades:")
        print(df.notna().sum())
        print()
        print(f"Unikaalseid row_id väärtusi: {df['row_id'].nunique()}")
        print(f"Reegleid row_id kohta:")
        print(df.groupby("row_id").size().describe())
        print()
        print("Esimesed 5 rida (lühike vaade):")
        with pd.option_context("display.max_colwidth", 60, "display.width", 200):
            print(df[[
                "row_id", "rule_index",
                "fixed_rule_cleaned", "claude_fixed_rule_cleaned",
            ]].head(5))
        print()
        print("Read, kus claude_fixed_rule olemas:")
        mask = df["claude_fixed_rule"].notna()
        print(f"  {mask.sum()} reeglit ({df.loc[mask, 'row_id'].nunique()} unikaalset row_id)")

    elif cmd == "3":
        df = load_bge_data(force_reload=force)
        print()
        print("=" * 70)
        print("FUNKTSIOON 3 — load_bge_data() väljund")
        print("=" * 70)
        print(f"Read: {len(df)}")
        print(f"Tulbad: {list(df.columns)}")
        print()
        print("Mitte-null tulpades:")
        print(df.notna().sum())
        print()
        print(f"Unikaalseid row_id väärtusi: {df['row_id'].nunique()}")
        print(f"row_id vahemik: {df['row_id'].min()} – {df['row_id'].max()}")
        print(f"rule_index vahemik: {df['rule_index'].min()} – {df['rule_index'].max()}")
        print()
        print("Read, kus double_fixed_rule olemas (refix tehtud):")
        n_double = df["double_fixed_rule"].notna().sum()
        print(f"  {n_double} reeglit ({n_double / len(df) * 100:.1f}%)")
        print()
        print("Esimesed 3 rida:")
        with pd.option_context("display.max_colwidth", 60, "display.width", 200):
            print(df.head(3))

    elif cmd == "4":
        df = merge_master_and_bge(force_reload=force)
        print()
        print("=" * 70)
        print("FUNKTSIOON 4 — merge_master_and_bge() väljund")
        print("=" * 70)
        print(f"Read kokku: {len(df)}")
        print(f"Tulbad ({len(df.columns)}): {list(df.columns)}")
        print()
        print("Mitte-null arv tulpades:")
        print(df.notna().sum())
        print()
        print(f"Unikaalseid row_id: {df['row_id'].nunique()}")
        print()
        print("Read, kus claude_fixed_rule olemas:")
        n_claude = df["claude_fixed_rule"].notna().sum()
        print(f"  {n_claude}")
        print("Read, kus double_fixed_rule olemas:")
        n_double = df["double_fixed_rule"].notna().sum()
        print(f"  {n_double}")
        print("Read, kus mõlemad olemas:")
        n_both = (
            df["claude_fixed_rule"].notna() & df["double_fixed_rule"].notna()
        ).sum()
        print(f"  {n_both}")
        print()
        print("Näide rea kohta, kus on nii claude kui double:")
        ex = df[df["claude_fixed_rule"].notna() & df["double_fixed_rule"].notna()].head(1)
        if len(ex) > 0:
            with pd.option_context("display.max_colwidth", 80, "display.width", 220):
                print(ex[[
                    "row_id", "rule_index",
                    "fixed_rule_cleaned",
                    "claude_fixed_rule_cleaned",
                    "double_fixed_rule",
                ]].T)

    elif cmd == "5":
        path = save_output(force_overwrite=force)
        print()
        print("=" * 70)
        print("FUNKTSIOON 5 — save_output() väljund")
        print("=" * 70)
        size_kb = os.path.getsize(path) / 1024
        print(f"Fail: {path}")
        print(f"Suurus: {size_kb:,.1f} KB")

    elif cmd in ("all", "run_all"):
        run_all(force=force)

    else:
        print(f"Tundmatu käsk: {cmd!r}")
        print("Kasuta:  python parralel_tekst1.py [1|2|3|4|5|all] [--force]")