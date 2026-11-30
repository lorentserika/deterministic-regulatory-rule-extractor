#!/usr/bin/env python3
"""
match_deontic_llm.py

Vastendab output_rules.xlsx ja refix_results_BGE.xlsx reeglid
**source-teksti kattumuse** põhjal:

PRIMAARNE: kui deontic.source_sentence on llm.best_passage substring
           (peale normaliseerimist) → suure usaldusega `same_source`-paar.
SEKUNDAARNE (fallback): cosine similarity ≥ 0.75 ja modaaltüüp klapib
           → madalama usaldusega `cosine_match`-paar.

Lisaks tuvastab orphan-reeglid mõlemast pool:
  - `llm_only`     — LLM-reegel, mille best_passage ei sisalda ühtegi
                      deontic source_sentence'i
  - `deontic_only` — deontic-reegel, mille source_sentence pole üheski
                      LLM best_passage'is

Tulemus: methodology_comparison.xlsx
"""

import re
import shutil
import time
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics.pairwise import cosine_similarity as cos_sim

# ── Konfiguratsioon ──────────────────────────────────────────────────
BGE_XLSX = "prolog_out/semantic_refix/refix_results_BGE.xlsx"
DEONTIC_XLSX = "prolog_out/deontic_extract/output_rules.xlsx"
OUTPUT_XLSX = "prolog_out/deontic_extract/methodology_comparison.xlsx"

# BGE embeddings (cosine fallback'i jaoks)
BGE_RULE_NPZ = "prolog_out/semantic_refix/rule_embeddings_BGE.npz"
BGE_PASS_NPZ = "prolog_out/semantic_refix/passage_embeddings_BGE.npz"
DEONTIC_EMB_NPZ = "prolog_out/deontic_extract/deontic_embeddings_BGE.npz"

COSINE_THRESHOLD = 0.75


# ── Teksti normaliseerimine ──────────────────────────────────────────
_WS_RE = re.compile(r"\s+")
_PUNCT_RE = re.compile(r"[^\w\s]")


def normalize(text: str) -> str:
    """Lowercase, eemalda kirjavahemärgid, kokku surutud whitespace."""
    if not text or pd.isna(text):
        return ""
    t = str(text).lower()
    t = _PUNCT_RE.sub(" ", t)
    t = _WS_RE.sub(" ", t).strip()
    return t


def main():
    print(f"Loen {BGE_XLSX}...")
    df_bge = pd.read_excel(BGE_XLSX)
    print(f"  BGE read: {len(df_bge):,}")

    print(f"Loen {DEONTIC_XLSX}...")
    df_de = pd.read_excel(DEONTIC_XLSX)
    print(f"  Deontic read: {len(df_de):,}")

    # ── Normaliseeri tekstid ─────────────────────────────────────────
    print("Normaliseerin tekstid (lowercase + eemalda kirjavahemärgid)...")
    df_bge["_norm_passage"] = df_bge["best_passage"].apply(normalize)
    df_de["_norm_source"] = df_de["source_sentence"].apply(normalize)

    # ── Grupeeri row_id järgi (kiirem otsing) ────────────────────────
    print("Grupeerin row_id järgi...")
    bge_by_row = defaultdict(list)
    for idx, row in df_bge.iterrows():
        bge_by_row[int(row["row_id"])].append((idx, row["_norm_passage"]))

    de_by_row = defaultdict(list)
    for idx, row in df_de.iterrows():
        de_by_row[int(row["row_id"])].append((idx, row["_norm_source"]))

    # ── Primaarne: substring containment ─────────────────────────────
    print("Otsin substring-vasteid (deontic.source IS_IN llm.passage)...")
    t0 = time.time()
    pairs_same_source = []  # list of (bge_idx, de_idx)
    llm_matched = set()
    de_matched = set()

    for row_id in bge_by_row.keys():
        bge_rows = bge_by_row[row_id]
        de_rows = de_by_row.get(row_id, [])
        if not de_rows:
            continue
        for bge_idx, norm_pass in bge_rows:
            if not norm_pass:
                continue
            for de_idx, norm_src in de_rows:
                if not norm_src or len(norm_src) < 10:
                    continue
                # Substring match
                if norm_src in norm_pass:
                    pairs_same_source.append((bge_idx, de_idx))
                    llm_matched.add(bge_idx)
                    de_matched.add(de_idx)

    print(f"  same_source paare: {len(pairs_same_source):,} ({time.time()-t0:.1f}s)")
    print(f"  LLM ridu vastendatud: {len(llm_matched):,} / {len(df_bge):,}")
    print(f"  Deontic ridu vastendatud: {len(de_matched):,} / {len(df_de):,}")

    # ── Sekundaarne: cosine similarity LLM-le, mis pole vastendatud ──
    print()
    print("Cosine fallback nendele LLM-reeglitele, mis pole vastendatud...")
    pairs_cosine = []

    if Path(BGE_RULE_NPZ).exists() and Path(DEONTIC_EMB_NPZ).exists():
        llm_embs = np.load(BGE_RULE_NPZ)["embeddings"]  # (30906, 1024)
        de_embs = np.load(DEONTIC_EMB_NPZ)["embeddings"]
        print(f"  LLM embeddings: {llm_embs.shape}")
        print(f"  Deontic embeddings: {de_embs.shape}")

        unmatched_llm = [i for i in range(len(df_bge)) if i not in llm_matched]
        print(f"  Vastendamata LLM ridu: {len(unmatched_llm):,}")

        # Tee row_id-põhine kohaldatud cosine — ainult sama dokumendi sees
        t1 = time.time()
        for bge_idx in unmatched_llm:
            row_id = int(df_bge.iloc[bge_idx]["row_id"])
            de_rows = de_by_row.get(row_id, [])
            if not de_rows:
                continue
            de_indices = [d_idx for d_idx, _ in de_rows]
            de_emb_subset = de_embs[de_indices]
            llm_emb = llm_embs[bge_idx].reshape(1, -1)
            sims = cos_sim(llm_emb, de_emb_subset)[0]
            best_i = int(np.argmax(sims))
            best_sim = float(sims[best_i])
            if best_sim >= COSINE_THRESHOLD:
                pairs_cosine.append((bge_idx, de_indices[best_i], best_sim))
                llm_matched.add(bge_idx)
                de_matched.add(de_indices[best_i])
        print(f"  cosine_match paare: {len(pairs_cosine):,} ({time.time()-t1:.1f}s)")
    else:
        print(f"  WARNING: embedding-failid puuduvad, jätan cosine fallback'i vahele")
        print(f"    {BGE_RULE_NPZ} olemas: {Path(BGE_RULE_NPZ).exists()}")
        print(f"    {DEONTIC_EMB_NPZ} olemas: {Path(DEONTIC_EMB_NPZ).exists()}")

    # ── Ehita väljund-ridade nimekirja ───────────────────────────────
    print()
    print("Ehitan väljund-tabeli...")

    def make_lause_id(row):
        return f"{int(row['row_id'])}_{int(row['rule_index'])}"

    output_rows = []

    # 1. same_source paarid
    for bge_idx, de_idx in pairs_same_source:
        bge_row = df_bge.iloc[bge_idx]
        de_row = df_de.iloc[de_idx]
        output_rows.append({
            "tüüp": "same_source",
            "lause_id_bge": make_lause_id(bge_row),
            "deontic_id": make_lause_id(de_row),
            "deontic_rule": de_row["rule_text"],
            "deontic_source_sentence": de_row["source_sentence"],
            "llm_best_rule": bge_row.get("best_rule"),
            "llm_best_passage": bge_row["best_passage"],
            "match_score": 1.0,
            "deontic_modal": de_row.get("modal"),
            "deontic_modal_type": de_row.get("modal_type"),
            "llm_best_source": bge_row.get("best_source"),
            "bge_cosine": bge_row.get("bge_cosine"),
        })

    # 2. cosine_match paarid
    for bge_idx, de_idx, score in pairs_cosine:
        bge_row = df_bge.iloc[bge_idx]
        de_row = df_de.iloc[de_idx]
        output_rows.append({
            "tüüp": "cosine_match",
            "lause_id_bge": make_lause_id(bge_row),
            "deontic_id": make_lause_id(de_row),
            "deontic_rule": de_row["rule_text"],
            "deontic_source_sentence": de_row["source_sentence"],
            "llm_best_rule": bge_row.get("best_rule"),
            "llm_best_passage": bge_row["best_passage"],
            "match_score": round(score, 4),
            "deontic_modal": de_row.get("modal"),
            "deontic_modal_type": de_row.get("modal_type"),
            "llm_best_source": bge_row.get("best_source"),
            "bge_cosine": bge_row.get("bge_cosine"),
        })

    # 3. llm_only — LLM-reeglid ilma vasteta
    for bge_idx in range(len(df_bge)):
        if bge_idx in llm_matched:
            continue
        bge_row = df_bge.iloc[bge_idx]
        output_rows.append({
            "tüüp": "llm_only",
            "lause_id_bge": make_lause_id(bge_row),
            "deontic_id": "",
            "deontic_rule": "",
            "deontic_source_sentence": "",
            "llm_best_rule": bge_row.get("best_rule"),
            "llm_best_passage": bge_row["best_passage"],
            "match_score": None,
            "deontic_modal": "",
            "deontic_modal_type": "",
            "llm_best_source": bge_row.get("best_source"),
            "bge_cosine": bge_row.get("bge_cosine"),
        })

    # 4. deontic_only — deontic-reeglid ilma vasteta
    for de_idx in range(len(df_de)):
        if de_idx in de_matched:
            continue
        de_row = df_de.iloc[de_idx]
        output_rows.append({
            "tüüp": "deontic_only",
            "lause_id_bge": "",
            "deontic_id": make_lause_id(de_row),
            "deontic_rule": de_row["rule_text"],
            "deontic_source_sentence": de_row["source_sentence"],
            "llm_best_rule": "",
            "llm_best_passage": "",
            "match_score": None,
            "deontic_modal": de_row.get("modal"),
            "deontic_modal_type": de_row.get("modal_type"),
            "llm_best_source": "",
            "bge_cosine": None,
        })

    df_out = pd.DataFrame(output_rows)

    # Sorteeri loogilises järjekorras
    type_order = {
        "same_source": 1, "cosine_match": 2,
        "llm_only": 3, "deontic_only": 4,
    }
    df_out["_sort"] = df_out["tüüp"].map(type_order)
    df_out = df_out.sort_values(["_sort", "lause_id_bge", "deontic_id"]).drop(columns="_sort").reset_index(drop=True)

    # ── Varundus ja salvestus ────────────────────────────────────────
    if Path(OUTPUT_XLSX).exists():
        ts = time.strftime("%Y%m%d_%H%M%S")
        backup = OUTPUT_XLSX.replace(".xlsx", f"_prebackup_{ts}.xlsx")
        shutil.copy2(OUTPUT_XLSX, backup)
        print(f"Varund: {backup}")

    df_out.to_excel(OUTPUT_XLSX, index=False, engine="openpyxl")
    print(f"Salvestatud: {OUTPUT_XLSX} ({len(df_out):,} rida, {len(df_out.columns)} tulpa)")

    # ── Statistika ───────────────────────────────────────────────────
    print()
    print("=" * 70)
    print("KOKKUVÕTE")
    print("=" * 70)
    counts = df_out["tüüp"].value_counts()
    for t in ["same_source", "cosine_match", "llm_only", "deontic_only"]:
        n = counts.get(t, 0)
        print(f"  {t:20s} {n:6,}")
    print()
    print(f"LLM-reegleid kokku:     {len(df_bge):,}")
    print(f"  vastendatud:          {len(llm_matched):,}")
    print(f"  vastendamata (llm_only): {len(df_bge) - len(llm_matched):,}")
    print()
    print(f"Deontic-reegleid kokku: {len(df_de):,}")
    print(f"  vastendatud:            {len(de_matched):,}")
    print(f"  vastendamata (deontic_only): {len(df_de) - len(de_matched):,}")


if __name__ == "__main__":
    main()
