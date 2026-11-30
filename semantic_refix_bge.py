#!/usr/bin/env python3
"""
Re-embed best rules + passages from refix_results.xlsx using local
BAAI/bge-large-en-v1.5 model and recompute cosine similarities.

Input:  prolog_out/semantic_refix/refix_results.xlsx  (best_rule, best_passage columns)
Output: prolog_out/semantic_refix/refix_results_BGE.xlsx
        prolog_out/semantic_refix/rule_embeddings_BGE.npz
        prolog_out/semantic_refix/passage_embeddings_BGE.npz
"""

import numpy as np
import pandas as pd
from sentence_transformers import SentenceTransformer
from sklearn.metrics.pairwise import cosine_similarity as cos_sim
import os

# ── Configuration ────────────────────────────────────────────────────
INPUT_XLSX = "prolog_out/semantic_refix/refix_results.xlsx"
OUTPUT_DIR = "prolog_out/semantic_refix"
OUTPUT_XLSX = f"{OUTPUT_DIR}/refix_results_BGE.xlsx"
BGE_MODEL = "BAAI/bge-large-en-v1.5"
ENCODE_BATCH_SIZE = 512
COSINE_THRESHOLD = 0.70
LENGTH_PENALTY_WEIGHT = 0.15


def length_penalized_cosine(raw_cosine, rule_text, passage_text):
    r_len = max(len(rule_text.split()), 1)
    p_len = max(len(passage_text.split()), 1)
    ratio = r_len / p_len
    penalty = LENGTH_PENALTY_WEIGHT * max(0.0, ratio - 1.0)
    return round(raw_cosine * max(0.0, 1.0 - penalty), 4)


def main():
    # ── Load data ─────────────────────────────────────────────────────
    print(f"Loading {INPUT_XLSX}...")
    df = pd.read_excel(INPUT_XLSX)
    print(f"  {len(df):,} rows")

    # Extract best_rule and best_passage (use passage from winning source)
    rules = []
    passages = []
    for _, row in df.iterrows():
        source = row.get('best_source', 'fixed_rule')
        rule = row.get('best_rule', '')
        if pd.isna(rule) or not str(rule).strip():
            rule = str(row.get('fixed_rule_cleaned', '')).strip()

        # Pick passage matching the winning source
        if source == 'claude_fixed_rule' and pd.notna(row.get('claude_passage')):
            passage = str(row['claude_passage']).strip()
        elif source == 'double_refix' and pd.notna(row.get('double_best_passage')):
            passage = str(row['double_best_passage']).strip()
        else:
            passage = str(row.get('best_passage', '')).strip()

        rules.append(str(rule).strip() if rule else "")
        passages.append(passage if passage else "")

    print(f"  Rules: {sum(1 for r in rules if r):,} non-empty")
    print(f"  Passages: {sum(1 for p in passages if p):,} non-empty")

    # ── Load or reuse BGE embeddings ─────────────────────────────────────
    rule_npz = f"{OUTPUT_DIR}/rule_embeddings_BGE.npz"
    pass_npz = f"{OUTPUT_DIR}/passage_embeddings_BGE.npz"
    if os.path.exists(rule_npz) and os.path.exists(pass_npz):
        print("Found existing embeddings; loading from disk and skipping re-embedding.")
        rule_embs = np.load(rule_npz)["embeddings"]
        pass_embs = np.load(pass_npz)["embeddings"]
        print(f"  Loaded rule embeddings: {rule_embs.shape}")
        print(f"  Loaded passage embeddings: {pass_embs.shape}")
    else:
        # ── Load BGE model ────────────────────────────────────────────────
        print(f"\nLoading {BGE_MODEL}...")
        model = SentenceTransformer(BGE_MODEL)
        dim = model.get_sentence_embedding_dimension()
        print(f"  Dimension: {dim}")

        # ── Embed rules ───────────────────────────────────────────────────
        # BGE recommends prepending "Represent this sentence: " for retrieval
        # but for similarity comparison raw text works well
        print(f"\nEmbedding {len(rules):,} rules...")
        rule_embs = model.encode(
            rules,
            batch_size=ENCODE_BATCH_SIZE,
            show_progress_bar=True,
            normalize_embeddings=True,
        )
        print(f"  Shape: {rule_embs.shape}")

        # ── Embed passages ────────────────────────────────────────────────
        print(f"\nEmbedding {len(passages):,} passages...")
        pass_embs = model.encode(
            passages,
            batch_size=ENCODE_BATCH_SIZE,
            show_progress_bar=True,
            normalize_embeddings=True,
        )
        print(f"  Shape: {pass_embs.shape}")

    # ── Compute cosine similarities ───────────────────────────────────
    print(f"\nComputing cosine similarities...")
    bge_raw = []
    bge_adj = []
    for i in range(len(df)):
        raw = float(cos_sim(
            rule_embs[i].reshape(1, -1),
            pass_embs[i].reshape(1, -1),
        )[0, 0])
        adj = length_penalized_cosine(raw, rules[i], passages[i])
        bge_raw.append(round(raw, 4))
        bge_adj.append(adj)

    # ── Build output ──────────────────────────────────────────────────
    df_out = df.copy()
    df_out['bge_cosine_raw'] = bge_raw
    df_out['bge_cosine'] = bge_adj
    df_out['bge_rule_word_count'] = [len(r.split()) for r in rules]
    df_out['bge_passage_word_count'] = [len(p.split()) for p in passages]

    # Delta vs OpenAI best cosine
    openai_best = df_out['best_cosine'].fillna(0).astype(float)
    df_out['bge_vs_openai_delta'] = [
        round(b - o, 4) for b, o in zip(bge_adj, openai_best)
    ]

    # ── Stats ─────────────────────────────────────────────────────────
    total = len(df_out)
    bge_arr = np.array(bge_adj)
    above = (bge_arr >= COSINE_THRESHOLD).sum()
    openai_arr = openai_best.values

    print(f"\n{'='*70}")
    print(f"  BGE EMBEDDING RESULTS ({BGE_MODEL})")
    print(f"{'='*70}")
    print(f"  Total rules:              {total:,}")
    print(f"  BGE mean cosine:          {bge_arr.mean():.4f}")
    print(f"  BGE above {COSINE_THRESHOLD}:          {above:,} ({above/total*100:.1f}%)")
    print(f"  OpenAI mean cosine:       {openai_arr.mean():.4f}")
    openai_above = (openai_arr >= COSINE_THRESHOLD).sum()
    print(f"  OpenAI above {COSINE_THRESHOLD}:        {openai_above:,} ({openai_above/total*100:.1f}%)")
    print()
    delta = bge_arr - openai_arr
    print(f"  Mean delta (BGE - OpenAI): {delta.mean():+.4f}")
    bge_better = (delta > 0).sum()
    openai_better = (delta < 0).sum()
    same = (delta == 0).sum()
    print(f"  BGE better:   {bge_better:,} ({bge_better/total*100:.1f}%)")
    print(f"  OpenAI better: {openai_better:,} ({openai_better/total*100:.1f}%)")
    print(f"  Same:          {same:,}")

    # Per source breakdown
    print(f"\n  By source:")
    for src in df_out['best_source'].unique():
        mask = df_out['best_source'] == src
        n = mask.sum()
        bge_mean = bge_arr[mask].mean()
        oai_mean = openai_arr[mask].mean()
        print(f"    {src} ({n:,}): BGE={bge_mean:.4f}  OpenAI={oai_mean:.4f}  delta={bge_mean-oai_mean:+.4f}")
    print(f"{'='*70}")

    # ── Save ──────────────────────────────────────────────────────────
    df_out.to_excel(OUTPUT_XLSX, index=False, engine='openpyxl')
    print(f"\n  Saved: {OUTPUT_XLSX}")

    np.savez_compressed(
        f"{OUTPUT_DIR}/rule_embeddings_BGE.npz",
        embeddings=rule_embs.astype(np.float32),
    )
    np.savez_compressed(
        f"{OUTPUT_DIR}/passage_embeddings_BGE.npz",
        embeddings=pass_embs.astype(np.float32),
    )
    print(f"  Saved: {OUTPUT_DIR}/rule_embeddings_BGE.npz ({rule_embs.shape[0]} x {rule_embs.shape[1]})")
    print(f"  Saved: {OUTPUT_DIR}/passage_embeddings_BGE.npz ({pass_embs.shape[0]} x {pass_embs.shape[1]})")
    print(f"  Row order matches {OUTPUT_XLSX}")
    print(f"\n  DONE!")


if __name__ == "__main__":
    main()