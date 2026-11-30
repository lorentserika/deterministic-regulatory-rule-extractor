#!/usr/bin/env python3
"""
Compare deontic rules against existing BGE-embedded rules.

- Loads output_rules.xlsx (rule_text column)
- Embeds deontic rules with BAAI/bge-large-en-v1.5
- Loads pre-computed rule embeddings from rule_embeddings_BGE.npz
- For each deontic rule, finds the most similar existing rule (top-1 cosine)
- Outputs results to deontic_vs_rules_BGE.xlsx
"""

import numpy as np
import pandas as pd
from sentence_transformers import SentenceTransformer
from sklearn.metrics.pairwise import cosine_similarity
import os

# ── Configuration ────────────────────────────────────────────────────
DEONTIC_XLSX = "prolog_out/deontic_extract/output_rules.xlsx"
RULE_EMB_NPZ = "prolog_out/semantic_refix/rule_embeddings_BGE.npz"
RULES_XLSX = "prolog_out/semantic_refix/refix_results_BGE.xlsx"
OUTPUT_DIR = "prolog_out/deontic_extract"
OUTPUT_XLSX = f"{OUTPUT_DIR}/deontic_vs_rules_BGE.xlsx"
DEONTIC_EMB_NPZ = f"{OUTPUT_DIR}/deontic_embeddings_BGE.npz"

BGE_MODEL = "BAAI/bge-large-en-v1.5"
ENCODE_BATCH_SIZE = 512
TOP_K = 3  # save top-K matches per deontic rule


def main():
    # ── Load deontic rules ─────────────────────────────────────────
    print(f"Loading {DEONTIC_XLSX}...")
    df_deontic = pd.read_excel(DEONTIC_XLSX)
    deontic_texts = df_deontic['rule_text'].fillna('').astype(str).tolist()
    print(f"  {len(deontic_texts):,} deontic rules")

    # ── Load existing rule embeddings + texts ──────────────────────
    print(f"Loading existing rule embeddings from {RULE_EMB_NPZ}...")
    rule_embs = np.load(RULE_EMB_NPZ)['embeddings']
    print(f"  Shape: {rule_embs.shape}")

    print(f"Loading rule texts from {RULES_XLSX}...")
    df_rules = pd.read_excel(RULES_XLSX, usecols=['row_id', 'rule_index', 'best_rule'])
    rule_texts = df_rules['best_rule'].fillna('').astype(str).tolist()
    print(f"  {len(rule_texts):,} existing rules")

    # ── Embed deontic rules (or load cache) ────────────────────────
    if os.path.exists(DEONTIC_EMB_NPZ):
        print(f"Loading cached deontic embeddings from {DEONTIC_EMB_NPZ}...")
        deontic_embs = np.load(DEONTIC_EMB_NPZ)['embeddings']
        print(f"  Shape: {deontic_embs.shape}")
    else:
        print(f"\nLoading {BGE_MODEL}...")
        model = SentenceTransformer(BGE_MODEL)
        print(f"  Dimension: {model.get_sentence_embedding_dimension()}")

        print(f"Embedding {len(deontic_texts):,} deontic rules...")
        deontic_embs = model.encode(
            deontic_texts,
            batch_size=ENCODE_BATCH_SIZE,
            show_progress_bar=True,
            normalize_embeddings=True,
        )
        print(f"  Shape: {deontic_embs.shape}")

        np.savez_compressed(DEONTIC_EMB_NPZ, embeddings=deontic_embs.astype(np.float32))
        print(f"  Saved: {DEONTIC_EMB_NPZ}")

    # ── Compute cosine similarity in chunks ────────────────────────
    print(f"\nComputing cosine similarity ({len(deontic_embs):,} x {len(rule_embs):,})...")
    CHUNK = 500
    n_deontic = len(deontic_embs)

    top1_idx = np.zeros(n_deontic, dtype=int)
    top1_cos = np.zeros(n_deontic, dtype=float)
    # For top-K
    topk_indices = np.zeros((n_deontic, TOP_K), dtype=int)
    topk_cosines = np.zeros((n_deontic, TOP_K), dtype=float)

    for start in range(0, n_deontic, CHUNK):
        end = min(start + CHUNK, n_deontic)
        sim_block = cosine_similarity(deontic_embs[start:end], rule_embs)  # (chunk, n_rules)

        for k in range(TOP_K):
            if k == 0:
                topk_indices[start:end, k] = sim_block.argmax(axis=1)
                topk_cosines[start:end, k] = sim_block.max(axis=1)
            else:
                # mask previous picks
                for prev in range(k):
                    rows = np.arange(end - start)
                    sim_block[rows, topk_indices[start:end, prev]] = -1
                topk_indices[start:end, k] = sim_block.argmax(axis=1)
                topk_cosines[start:end, k] = sim_block.max(axis=1)

        if (start // CHUNK) % 10 == 0:
            print(f"  {end:,}/{n_deontic:,}")

    top1_idx = topk_indices[:, 0]
    top1_cos = topk_cosines[:, 0]

    # ── Build output ───────────────────────────────────────────────
    print(f"\nBuilding output...")
    df_out = df_deontic.copy()

    for k in range(TOP_K):
        suffix = f"_top{k+1}"
        df_out[f'match_rule{suffix}'] = [rule_texts[i] for i in topk_indices[:, k]]
        df_out[f'match_cosine{suffix}'] = [round(float(c), 4) for c in topk_cosines[:, k]]
        df_out[f'match_row_id{suffix}'] = [int(df_rules.iloc[i]['row_id']) for i in topk_indices[:, k]]
        df_out[f'match_rule_index{suffix}'] = [int(df_rules.iloc[i]['rule_index']) for i in topk_indices[:, k]]

    # ── Stats ──────────────────────────────────────────────────────
    cos_arr = top1_cos
    print(f"\n{'='*60}")
    print(f"  DEONTIC vs EXISTING RULES (BGE cosine)")
    print(f"{'='*60}")
    print(f"  Deontic rules:     {len(df_out):,}")
    print(f"  Existing rules:    {len(rule_embs):,}")
    print(f"  Mean top-1 cosine: {cos_arr.mean():.4f}")
    print(f"  Median:            {np.median(cos_arr):.4f}")
    print(f"  Std:               {cos_arr.std():.4f}")
    for t in [0.90, 0.85, 0.80, 0.70, 0.60, 0.50]:
        n = (cos_arr >= t).sum()
        print(f"  >= {t}: {n:,} ({n/len(cos_arr)*100:.1f}%)")

    # By modal_type
    if 'modal_type' in df_out.columns:
        print(f"\n  By modal_type:")
        for mt in df_out['modal_type'].dropna().unique():
            mask = df_out['modal_type'] == mt
            n = mask.sum()
            m = cos_arr[mask].mean()
            print(f"    {mt} ({n:,}): mean={m:.4f}")
    print(f"{'='*60}")

    # ── Save ───────────────────────────────────────────────────────
    df_out.to_excel(OUTPUT_XLSX, index=False, engine='openpyxl')
    print(f"\n  Saved: {OUTPUT_XLSX}")
    print(f"  DONE!")


if __name__ == "__main__":
    main()
