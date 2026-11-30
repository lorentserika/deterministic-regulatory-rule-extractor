#!/usr/bin/env python3
"""
Semantic verification: compare 'fixed_rule' and 'claude_fixed_rule' vs 'original'
using BM25 passage retrieval + OpenAI embedding cosine similarity.

For each row:
  1. Split fixed_rule (and claude_fixed_rule if present) into individual IF-rules
  2. Clean ELSE filler phrases that reference the ORIGINAL
  3. BM25 finds best sentence in original, then take ±1 sentence context window
  4. Cosine similarity between rule embedding and passage embedding
  5. Output both fixed_similarity and claude_similarity per rule for comparison
"""

import json
import os
import time
import math
import re
import numpy as np
import pandas as pd
import tiktoken
from openai import OpenAI
from sklearn.metrics.pairwise import cosine_similarity

# Configuration
EXCEL_PATH = "out_verify/master_rules_table_claude_verified.xlsx"
OUTPUT_DIR = "prolog_out/semantic_verify_embed"
BATCH_SIZE = 100
BM25_K1 = 1.5
BM25_B = 0.75

os.makedirs(OUTPUT_DIR, exist_ok=True)

# ── ELSE filler removal ─────────────────────────────────────────────
# Matches "ELSE <filler about ORIGINAL not providing something>."
_ELSE_FILLER_RE = re.compile(
    r"\bELSE\s+"
    r"(?:"
    r"the ORIGINAL[^.;]*"           # "ELSE the ORIGINAL does not …"
    r"|no (?:specific |alternative )?(?:action|guidance|recommendation)[^.;]*"
    r"(?:in the ORIGINAL[^.;]*)?"   # "ELSE no action … in the ORIGINAL"
    r")"
    r"[.;]?\s*",
    re.IGNORECASE,
)


def clean_rule(rule_text):
    """Remove ELSE filler phrases that reference the ORIGINAL."""
    return _ELSE_FILLER_RE.sub("", rule_text).strip()


def split_rules(text):
    """Split a rule cell into individual IF-rules, returning (original, cleaned) pairs."""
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
    # Fallback: semicolon split, keep only IF-rules
    result = []
    for r in text.split(';'):
        r = r.strip()
        if r and r.upper().startswith("IF "):
            cleaned = clean_rule(r)
            if cleaned:
                result.append({"original_rule": r, "clean_rule": cleaned})
    return result


# ── Tiktoken ─────────────────────────────────────────────────────────
MAX_TOKENS_PER_TEXT = 8000
_enc = tiktoken.encoding_for_model("text-embedding-3-small")


def count_tokens(text):
    return len(_enc.encode(text))


# ── Sentence / passage helpers ───────────────────────────────────────
def split_sentences(text):
    if not text:
        return []
    parts = re.split(r'(?<=[.!?])\s+', text.strip())
    return [p.strip() for p in parts if p.strip()]


def build_context_passage(sentences, idx):
    """Sentence at idx plus ±1 sentence context."""
    start = max(idx - 1, 0)
    end = min(idx + 2, len(sentences))
    return " ".join(sentences[start:end]).strip()


# ── BM25 ─────────────────────────────────────────────────────────────
def tokenize(text):
    return re.findall(r"[a-zA-Z0-9']+", text.lower())


def bm25_prepare(sentences):
    tokenized = [tokenize(s) for s in sentences]
    doc_lens = [len(t) for t in tokenized]
    avgdl = sum(doc_lens) / max(len(doc_lens), 1)
    df = {}
    for toks in tokenized:
        for term in set(toks):
            df[term] = df.get(term, 0) + 1
    idf = {}
    n = max(len(tokenized), 1)
    for term, freq in df.items():
        idf[term] = math.log(1 + (n - freq + 0.5) / (freq + 0.5))
    return tokenized, doc_lens, avgdl, idf


def bm25_best_sentence(query, sentences, prepared):
    tokenized, doc_lens, avgdl, idf = prepared
    q_terms = tokenize(query)
    if not q_terms:
        return 0
    best_idx, best_score = 0, -1.0
    for i, doc in enumerate(tokenized):
        freqs = {}
        for t in doc:
            freqs[t] = freqs.get(t, 0) + 1
        score = 0.0
        dl = doc_lens[i] or 1
        for term in q_terms:
            if term not in freqs:
                continue
            tf = freqs[term]
            denom = tf + BM25_K1 * (1 - BM25_B + BM25_B * (dl / avgdl))
            score += idf.get(term, 0.0) * (tf * (BM25_K1 + 1)) / denom
        if score > best_score:
            best_score = score
            best_idx = i
    return best_idx


# ── Embedding helpers ────────────────────────────────────────────────
def get_embeddings(client, texts, model="text-embedding-3-small", max_retries=5):
    if not texts:
        return []
    valid_texts = [t if t else " " for t in texts]
    for attempt in range(max_retries):
        try:
            response = client.embeddings.create(model=model, input=valid_texts)
            return [item.embedding for item in response.data]
        except Exception as e:
            if '429' in str(e) or 'rate_limit' in str(e):
                wait = min(2 ** attempt, 30)
                print(f"        ... rate limit, waiting {wait}s (attempt {attempt+1})")
                time.sleep(wait)
            else:
                raise
    raise RuntimeError(f"Failed after {max_retries} retries")


def embed_long_text(client, text, model="text-embedding-3-small"):
    """Chunk → embed → average for texts exceeding token limit."""
    if count_tokens(text) <= MAX_TOKENS_PER_TEXT:
        return get_embeddings(client, [text], model)[0]
    tokens = _enc.encode(text)
    step = MAX_TOKENS_PER_TEXT - 200
    chunks = []
    for i in range(0, len(tokens), step):
        ct = tokens[i:i + MAX_TOKENS_PER_TEXT]
        txt = _enc.decode(ct)
        if txt.strip():
            chunks.append(txt)
    embs = get_embeddings(client, chunks, model)
    return np.mean(embs, axis=0).tolist()


def get_embeddings_batched(client, texts, batch_size=BATCH_SIZE):
    all_embeddings = [None] * len(texts)
    short_indices, short_texts = [], []

    for i, t in enumerate(texts):
        if count_tokens(t) > MAX_TOKENS_PER_TEXT:
            all_embeddings[i] = embed_long_text(client, t)
        else:
            short_indices.append(i)
            short_texts.append(t)

    long_count = len(texts) - len(short_texts)
    if long_count > 0:
        print(f"        ... {long_count} long texts embedded via chunking+averaging")

    batch_start = 0
    while batch_start < len(short_texts):
        batch, batch_tokens, j = [], 0, batch_start
        while j < len(short_texts) and len(batch) < batch_size:
            t_tokens = count_tokens(short_texts[j])
            if batch_tokens + t_tokens > MAX_TOKENS_PER_TEXT * batch_size:
                break
            batch.append(short_texts[j])
            batch_tokens += t_tokens
            j += 1
        if not batch:
            batch = [short_texts[j]]
            j = batch_start + 1
        embs = get_embeddings(client, batch)
        for k, emb in enumerate(embs):
            all_embeddings[short_indices[batch_start + k]] = emb
        if batch_start > 0 and (batch_start // batch_size) % 50 == 0:
            print(f"        ... {batch_start}/{len(short_texts)} short texts embedded")
        batch_start = j

    return all_embeddings


# ── Main ─────────────────────────────────────────────────────────────
def main():
    client = OpenAI()

    print(f"[embed] Loading {EXCEL_PATH}...")
    df = pd.read_excel(EXCEL_PATH)
    print(f"[embed] {len(df)} rows")

    # Phase 1: Collect texts to embed
    print(f"[embed] Phase 1: Splitting rules, BM25 passage selection...")
    row_data_list = []
    all_texts = []

    for idx, row in df.iterrows():
        fixed = row.get('fixed_rule')
        original = row.get('original')
        if pd.isna(fixed) or pd.isna(original):
            continue

        fixed_str = str(fixed).strip()
        original_str = str(original).strip()
        if not fixed_str or not original_str:
            continue

        fixed_rules = split_rules(fixed_str)
        if not fixed_rules:
            continue

        sentences = split_sentences(original_str)
        if not sentences:
            continue

        prepared = bm25_prepare(sentences)

        # BM25 best sentence for each fixed_rule
        fixed_best_idxs = []
        for r in fixed_rules:
            fixed_best_idxs.append(bm25_best_sentence(r["clean_rule"], sentences, prepared))

        # claude_fixed_rule (optional)
        claude_val = row.get('claude_fixed_rule')
        claude_rules = []
        claude_best_idxs = []
        if pd.notna(claude_val) and str(claude_val).strip():
            claude_rules = split_rules(str(claude_val))
            for r in claude_rules:
                claude_best_idxs.append(bm25_best_sentence(r["clean_rule"], sentences, prepared))

        rd = {
            'row_id': idx,
            'fixed_rule_full': fixed_str,
            'original_text': original_str,
            'sentences': sentences,
            'fixed_rules': fixed_rules,
            'fixed_best_idxs': fixed_best_idxs,
            'claude_rules': claude_rules,
            'claude_best_idxs': claude_best_idxs,
        }

        # Indices into all_texts: fixed_rules clean text
        rd['fixed_embed_start'] = len(all_texts)
        for r in fixed_rules:
            all_texts.append(r["clean_rule"])

        # Passages for fixed_rules
        rd['fixed_passage_start'] = len(all_texts)
        for si in fixed_best_idxs:
            all_texts.append(build_context_passage(sentences, si))

        # claude_rules clean text
        rd['claude_embed_start'] = len(all_texts)
        for r in claude_rules:
            all_texts.append(r["clean_rule"])

        # Passages for claude_rules
        rd['claude_passage_start'] = len(all_texts)
        for si in claude_best_idxs:
            all_texts.append(build_context_passage(sentences, si))

        row_data_list.append(rd)

    n_fixed = sum(len(rd['fixed_rules']) for rd in row_data_list)
    n_claude = sum(len(rd['claude_rules']) for rd in row_data_list)
    print(f"[embed] {len(row_data_list)} rows, "
          f"{n_fixed} fixed rules, {n_claude} claude rules, "
          f"{len(all_texts)} texts to embed")

    # Phase 2: Embed
    print(f"[embed] Phase 2: Getting embeddings...")
    try:
        all_embeddings = get_embeddings_batched(client, all_texts)
    except Exception as e:
        print(f"[embed] FATAL: {e}")
        return
    print(f"[embed] Got {len(all_embeddings)} embeddings")

    # Phase 3: Cosine similarities
    print(f"[embed] Phase 3: Computing similarities...")
    rule_details = []
    row_summaries = []

    for rd in row_data_list:
        nf = len(rd['fixed_rules'])

        # fixed_rule vs passage cosines
        f_embs = np.array(all_embeddings[rd['fixed_embed_start']:rd['fixed_embed_start'] + nf])
        fp_embs = np.array(all_embeddings[rd['fixed_passage_start']:rd['fixed_passage_start'] + nf])
        f_sims = cosine_similarity(f_embs, fp_embs).diagonal()

        # claude_rule vs passage cosines (align by rule index where possible)
        nc = len(rd['claude_rules'])
        c_sims = np.full(nc, np.nan) if nc == 0 else np.empty(nc)
        if nc > 0:
            c_embs = np.array(all_embeddings[rd['claude_embed_start']:rd['claude_embed_start'] + nc])
            cp_embs = np.array(all_embeddings[rd['claude_passage_start']:rd['claude_passage_start'] + nc])
            c_sims = cosine_similarity(c_embs, cp_embs).diagonal()

        # Build detail rows — one per max(nf, nc), aligning by index
        n_max = max(nf, nc)
        row_fixed_sims = []
        row_claude_sims = []

        for i in range(n_max):
            detail = {'row_id': rd['row_id'], 'rule_index': i}

            # fixed_rule columns
            if i < nf:
                fs = float(f_sims[i])
                row_fixed_sims.append(fs)
                detail['fixed_rule'] = rd['fixed_rules'][i]["original_rule"][:500]
                detail['fixed_rule_cleaned'] = rd['fixed_rules'][i]["clean_rule"][:500]
                detail['fixed_best_passage'] = build_context_passage(
                    rd['sentences'], rd['fixed_best_idxs'][i])[:500]
                detail['fixed_similarity'] = round(fs, 4)
            else:
                detail['fixed_rule'] = ''
                detail['fixed_rule_cleaned'] = ''
                detail['fixed_best_passage'] = ''
                detail['fixed_similarity'] = None

            # claude_rule columns
            if i < nc:
                cs = float(c_sims[i])
                row_claude_sims.append(cs)
                detail['claude_rule'] = rd['claude_rules'][i]["original_rule"][:500]
                detail['claude_rule_cleaned'] = rd['claude_rules'][i]["clean_rule"][:500]
                detail['claude_best_passage'] = build_context_passage(
                    rd['sentences'], rd['claude_best_idxs'][i])[:500]
                detail['claude_similarity'] = round(cs, 4)
            else:
                detail['claude_rule'] = ''
                detail['claude_rule_cleaned'] = ''
                detail['claude_best_passage'] = ''
                detail['claude_similarity'] = None

            # Which source is better?
            fs_val = detail['fixed_similarity']
            cs_val = detail['claude_similarity']
            if fs_val is not None and cs_val is not None:
                if cs_val > fs_val:
                    detail['better_source'] = 'claude'
                elif fs_val > cs_val:
                    detail['better_source'] = 'fixed'
                else:
                    detail['better_source'] = 'equal'
            elif cs_val is not None:
                detail['better_source'] = 'claude_only'
            else:
                detail['better_source'] = 'fixed_only'

            rule_details.append(detail)

        # Row summary
        summary = {
            'row_id': rd['row_id'],
            'fixed_rules_count': nf,
            'claude_rules_count': nc,
        }
        if row_fixed_sims:
            summary['fixed_avg_sim'] = round(float(np.mean(row_fixed_sims)), 4)
            summary['fixed_min_sim'] = round(float(np.min(row_fixed_sims)), 4)
            summary['fixed_max_sim'] = round(float(np.max(row_fixed_sims)), 4)
        if row_claude_sims:
            summary['claude_avg_sim'] = round(float(np.mean(row_claude_sims)), 4)
            summary['claude_min_sim'] = round(float(np.min(row_claude_sims)), 4)
            summary['claude_max_sim'] = round(float(np.max(row_claude_sims)), 4)
        if row_fixed_sims and row_claude_sims:
            summary['better_source'] = 'claude' if np.mean(row_claude_sims) > np.mean(row_fixed_sims) else 'fixed'

        summary['original_preview'] = rd['original_text'][:300]
        row_summaries.append(summary)

    # ── Statistics ────────────────────────────────────────────────────
    fixed_sims = [r['fixed_similarity'] for r in rule_details if r['fixed_similarity'] is not None]
    claude_sims = [r['claude_similarity'] for r in rule_details if r['claude_similarity'] is not None]

    def dist(sims):
        return {
            '0.9-1.0': sum(1 for s in sims if s >= 0.9),
            '0.8-0.9': sum(1 for s in sims if 0.8 <= s < 0.9),
            '0.7-0.8': sum(1 for s in sims if 0.7 <= s < 0.8),
            '0.6-0.7': sum(1 for s in sims if 0.6 <= s < 0.7),
            '0.5-0.6': sum(1 for s in sims if 0.5 <= s < 0.6),
            '<0.5':    sum(1 for s in sims if s < 0.5),
        }

    def sim_stats(sims):
        return {
            'count': len(sims),
            'mean': round(float(np.mean(sims)), 4),
            'median': round(float(np.median(sims)), 4),
            'std': round(float(np.std(sims)), 4),
            'min': round(float(np.min(sims)), 4),
            'max': round(float(np.max(sims)), 4),
        }

    stats = {
        'total_rows': len(row_summaries),
        'fixed_rules': sim_stats(fixed_sims) if fixed_sims else {},
        'fixed_distribution': dist(fixed_sims) if fixed_sims else {},
    }
    if claude_sims:
        stats['claude_rules'] = sim_stats(claude_sims)
        stats['claude_distribution'] = dist(claude_sims)
        # Comparison on rows that have both
        both = [r for r in rule_details if r['fixed_similarity'] is not None and r['claude_similarity'] is not None]
        stats['comparison'] = {
            'rules_with_both': len(both),
            'claude_better': sum(1 for r in both if r['claude_similarity'] > r['fixed_similarity']),
            'fixed_better': sum(1 for r in both if r['fixed_similarity'] > r['claude_similarity']),
            'equal': sum(1 for r in both if r['fixed_similarity'] == r['claude_similarity']),
        }

    # ── Save ──────────────────────────────────────────────────────────
    with open(f"{OUTPUT_DIR}/embedding_stats.json", 'w', encoding='utf-8') as f:
        json.dump(stats, f, indent=2)
    print(f"[embed] Saved embedding_stats.json")

    with open(f"{OUTPUT_DIR}/all_review_cases.json", 'w', encoding='utf-8') as f:
        json.dump(rule_details, f, indent=2, ensure_ascii=False)
    print(f"[embed] Saved all_review_cases.json ({len(rule_details)} cases)")

    rule_df = pd.DataFrame(rule_details)
    rule_df.to_excel(f"{OUTPUT_DIR}/rules_detail.xlsx", index=False, engine='openpyxl')
    print(f"[embed] Saved rules_detail.xlsx ({len(rule_details)} rules)")

    row_df = pd.DataFrame(row_summaries)
    row_df.to_excel(f"{OUTPUT_DIR}/rows_summary.xlsx", index=False, engine='openpyxl')
    print(f"[embed] Saved rows_summary.xlsx ({len(row_summaries)} rows)")

    # ── Print summary ─────────────────────────────────────────────────
    print(f"\n{'='*60}")
    print(f"[embed] SUMMARY")
    print(f"{'='*60}")
    fs = stats.get('fixed_rules', {})
    print(f"  fixed_rule:  {fs.get('count',0)} rules, "
          f"mean={fs.get('mean',0):.4f}, median={fs.get('median',0):.4f}, "
          f"min={fs.get('min',0):.4f}")
    cs = stats.get('claude_rules', {})
    if cs:
        print(f"  claude_rule: {cs.get('count',0)} rules, "
              f"mean={cs.get('mean',0):.4f}, median={cs.get('median',0):.4f}, "
              f"min={cs.get('min',0):.4f}")
        cmp = stats.get('comparison', {})
        print(f"\n  Comparison ({cmp.get('rules_with_both',0)} rules with both):")
        print(f"    claude better: {cmp.get('claude_better',0)}")
        print(f"    fixed  better: {cmp.get('fixed_better',0)}")
        print(f"    equal:         {cmp.get('equal',0)}")

    print(f"\n  fixed_rule distribution:")
    for bucket, count in stats.get('fixed_distribution', {}).items():
        total = fs.get('count', 1) or 1
        bar = '█' * int(count / total * 50)
        print(f"    {bucket:>7}: {count:>6} ({count/total*100:5.1f}%) {bar}")

    if cs:
        print(f"\n  claude_rule distribution:")
        for bucket, count in stats.get('claude_distribution', {}).items():
            total = cs.get('count', 1) or 1
            bar = '█' * int(count / total * 50)
            print(f"    {bucket:>7}: {count:>6} ({count/total*100:5.1f}%) {bar}")


if __name__ == "__main__":
    main()
