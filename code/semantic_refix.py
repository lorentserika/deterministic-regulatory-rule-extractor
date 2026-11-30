#!/usr/bin/env python3
"""
Semantic re-fix pipeline: verify each rule against original text
using length-penalized cosine similarity, re-extract low-similarity
rules using gpt-5-mini with brevity constraints.

Uses OpenAI Batch API (50% cheaper, async).
Auto-resumes from last completed step on each run.

Steps:
  1. Load Excel, split fixed_rule into individual rules
  2. Clean ELSE filler patterns
  3. Find best matching 1-2 sentences from original text (word overlap)
  4. Batch-embed rule + found passage, compute length-penalized cosine similarity
  5. For adjusted cosine < 0.70: batch-send to gpt-5-mini for re-extraction
  6. Batch-embed re-extracted candidates, pick best per rule
  7. Output Excel with all stages visible + embeddings .npz
"""

import json
import os
import pickle
import re
import time

import numpy as np
import pandas as pd
from openai import OpenAI

from sklearn.metrics.pairwise import cosine_similarity as cos_sim

# ── Configuration ────────────────────────────────────────────────────
EXCEL_PATH = "out_verify/master_rules_table_claude_verified.xlsx"
OUTPUT_DIR = "prolog_out/semantic_refix"
OUTPUT_XLSX = f"{OUTPUT_DIR}/refix_results.xlsx"
COSINE_THRESHOLD = 0.70
LENGTH_PENALTY_WEIGHT = 0.15
REFIX_CANDIDATES = 3
REFIX_MODEL = "gpt-5-mini"
EMBED_MODEL = "text-embedding-3-small"
EMBED_BATCH_SIZE = 50
MAX_INPUTS_PER_BATCH = 50000  # OpenAI limit per batch job

os.makedirs(OUTPUT_DIR, exist_ok=True)

# ── State files ──────────────────────────────────────────────────────
STATE_DIR = f"{OUTPUT_DIR}/_state"
os.makedirs(STATE_DIR, exist_ok=True)

STATE_RECORDS = f"{STATE_DIR}/records.pkl"
# embed_batch_0.json, embed_batch_1.json, ... (one per part)
# embed_results_0.npz, embed_results_1.npz, ...
STATE_EMBEDDINGS = f"{STATE_DIR}/embeddings.npz"  # merged final
STATE_COSINE = f"{STATE_DIR}/cosine_results.pkl"
STATE_REFIX_BATCH = f"{STATE_DIR}/refix_batch.json"
STATE_REFIX_RESULTS = f"{STATE_DIR}/refix_results.pkl"
STATE_REFIX_EMBED_BATCH = f"{STATE_DIR}/refix_embed_batch.json"
STATE_REFIX_EMBEDDINGS = f"{STATE_DIR}/refix_embeddings.npz"

# ── Stopwords ────────────────────────────────────────────────────────
STOPWORDS = frozenset({
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "being",
    "have", "has", "had", "do", "does", "did", "will", "would", "shall",
    "should", "may", "might", "can", "could", "must",
    "and", "or", "but", "nor", "not", "no", "so", "yet",
    "in", "on", "at", "to", "for", "of", "with", "by", "from", "as",
    "into", "through", "during", "before", "after", "above", "below",
    "between", "under", "over", "about", "against", "upon",
    "that", "this", "these", "those", "it", "its",
    "if", "then", "else", "when", "where", "which", "who", "whom",
    "what", "how", "than", "whether", "while", "although",
    "all", "each", "every", "any", "some", "such", "other",
})

# ── ELSE filler removal ─────────────────────────────────────────────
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


def clean_rule(rule_text):
    return _ELSE_FILLER_RE.sub("", rule_text).strip()


def split_rules(text):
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
    for r in text.split(';'):
        r = r.strip()
        if r and r.upper().startswith("IF "):
            cleaned = clean_rule(r)
            if cleaned:
                result.append({"original_rule": r, "clean_rule": cleaned})
    return result


# ── Sentence splitting + passage finding ─────────────────────────────
def split_sentences(text):
    if not text:
        return []
    parts = re.split(r'(?<=[.!?])\s+', text.strip())
    return [p.strip() for p in parts if p.strip()]


def content_words(text):
    words = re.findall(r"[a-zA-Z0-9']+", text.lower())
    return {w for w in words if len(w) >= 3 and w not in STOPWORDS}


def find_best_passage(rule_text, sentences):
    if not sentences:
        return ""
    rule_words = content_words(rule_text)
    if not rule_words:
        return sentences[0]

    scores = []
    for i, sent in enumerate(sentences):
        sent_words = content_words(sent)
        overlap = len(rule_words & sent_words)
        scores.append((overlap, i))

    scores.sort(key=lambda x: x[0], reverse=True)
    best_idx = scores[0][1]

    if scores[0][0] == 0:
        return sentences[best_idx]

    best_passage = sentences[best_idx]
    best_coverage = len(rule_words & content_words(best_passage)) / len(rule_words)

    if best_idx > 0:
        combined = sentences[best_idx - 1] + " " + sentences[best_idx]
        cov = len(rule_words & content_words(combined)) / len(rule_words)
        if cov > best_coverage + 0.1:
            best_passage = combined
            best_coverage = cov

    if best_idx < len(sentences) - 1:
        combined = sentences[best_idx] + " " + sentences[best_idx + 1]
        cov = len(rule_words & content_words(combined)) / len(rule_words)
        if cov > best_coverage + 0.1:
            best_passage = combined

    return best_passage


# ── Embedding helpers ────────────────────────────────────────────────
MAX_EMBED_CHARS = 18000


def length_penalized_cosine(raw_cosine, rule_text, passage_text):
    r_len = max(len(rule_text.split()), 1)
    p_len = max(len(passage_text.split()), 1)
    ratio = r_len / p_len
    penalty = LENGTH_PENALTY_WEIGHT * max(0.0, ratio - 1.0)
    return round(raw_cosine * max(0.0, 1.0 - penalty), 4)


def _truncate(text):
    if len(text) <= MAX_EMBED_CHARS:
        return text
    return text[:MAX_EMBED_CHARS]


# ── Batch API helpers ────────────────────────────────────────────────
def create_embedding_batch_jsonl(texts, output_path, global_offset=0):
    """Create .jsonl file for Batch API embedding requests.
    global_offset: added to custom_id indices so results map back to full list."""
    with open(output_path, 'w', encoding='utf-8') as f:
        for batch_start in range(0, len(texts), EMBED_BATCH_SIZE):
            batch_end = min(batch_start + EMBED_BATCH_SIZE, len(texts))
            batch_texts = [_truncate(t) if t else " " for t in texts[batch_start:batch_end]]
            g_start = global_offset + batch_start
            g_end = global_offset + batch_end
            request = {
                "custom_id": f"emb-{g_start}-{g_end}",
                "method": "POST",
                "url": "/v1/embeddings",
                "body": {
                    "model": EMBED_MODEL,
                    "input": batch_texts,
                }
            }
            f.write(json.dumps(request, ensure_ascii=False) + "\n")
    n_requests = (len(texts) + EMBED_BATCH_SIZE - 1) // EMBED_BATCH_SIZE
    print(f"  Created {output_path}: {n_requests} requests for {len(texts)} texts (offset {global_offset})")
    return n_requests


def create_refix_batch_jsonl(refix_items, output_path):
    """Create .jsonl for Batch API chat completion requests (GPT refix)."""
    system_msg = (
        "You are a rule-extraction engine that produces CONCISE rules. "
        "Given a source passage and an existing rule that poorly matches it, "
        "produce a single improved IF ... THEN rule that accurately "
        "captures the CORE requirement from the source passage. "
        "CRITICAL: Keep the rule as SHORT as possible. "
        "Use only the essential condition and action — no extra qualifiers, "
        "no paraphrasing of the entire passage, no filler words. "
        "A good rule is 1-2 short clauses, not a paragraph. "
        "Only include an ELSE clause if the source passage explicitly describes "
        "an alternative action or condition. If there is no meaningful ELSE, "
        "omit it entirely — just write IF ... THEN. "
        "Output ONLY the rule, nothing else."
    )
    with open(output_path, 'w', encoding='utf-8') as f:
        for i, item in enumerate(refix_items):
            user_msg = (
                f"SOURCE PASSAGE:\n{item['passage']}\n\n"
                f"EXISTING RULE (cosine similarity = {item['cosine']:.3f}):\n{item['rule']}\n\n"
                f"Produce ONE improved IF ... THEN ... ELSE rule for the source passage. "
                f"The rule must be SHORTER or equal length to the existing rule. "
                f"Capture only the core condition and action, nothing extra."
            )
            request = {
                "custom_id": f"refix-{item['record_idx']}",
                "method": "POST",
                "url": "/v1/chat/completions",
                "body": {
                    "model": REFIX_MODEL,
                    "messages": [
                        {"role": "system", "content": system_msg},
                        {"role": "user", "content": user_msg},
                    ],
                    "max_completion_tokens": 2000,
                    "reasoning_effort": "low",
                    "n": REFIX_CANDIDATES,
                }

            }
            f.write(json.dumps(request, ensure_ascii=False) + "\n")
    print(f"  Created {output_path}: {len(refix_items)} requests")
    return len(refix_items)


def submit_batch(client, jsonl_path, description):
    """Upload .jsonl and submit as Batch API job. Returns batch info dict."""
    print(f"  Uploading {jsonl_path}...")
    with open(jsonl_path, 'rb') as f:
        file_obj = client.files.create(file=f, purpose="batch")
    print(f"  File ID: {file_obj.id}")

    print(f"  Submitting batch: {description}...")
    batch = client.batches.create(
        input_file_id=file_obj.id,
        endpoint="/v1/embeddings" if "embed" in description.lower() else "/v1/chat/completions",
        completion_window="24h",
        metadata={"description": description},
    )
    info = {
        "batch_id": batch.id,
        "file_id": file_obj.id,
        "status": batch.status,
        "description": description,
        "submitted_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    print(f"  Batch ID: {batch.id}, status: {batch.status}")
    return info


def check_batch(client, batch_info):
    """Check batch status. Returns (status, batch_object)."""
    batch = client.batches.retrieve(batch_info["batch_id"])
    return batch.status, batch


def download_batch_results(client, batch):
    """Download batch results as list of parsed JSON lines."""
    if not batch.output_file_id:
        print(f"  WARNING: No output file for batch {batch.id}")
        return []
    content = client.files.content(batch.output_file_id)
    lines = content.text.strip().split("\n")
    results = []
    for line in lines:
        if line.strip():
            results.append(json.loads(line))
    return results


def parse_embedding_results(results, total_texts):
    """Parse Batch API embedding results into a flat list of embeddings."""
    all_embs = [None] * total_texts
    for result in results:
        custom_id = result["custom_id"]
        # Parse "emb-{start}-{end}"
        parts = custom_id.split("-")
        batch_start = int(parts[1])

        if result["response"]["status_code"] != 200:
            print(f"  WARNING: {custom_id} failed: {result['response'].get('body', {}).get('error', 'unknown')}")
            continue

        body = result["response"]["body"]
        for item in body["data"]:
            idx = batch_start + item["index"]
            all_embs[idx] = item["embedding"]

    filled = sum(1 for e in all_embs if e is not None)
    print(f"  Parsed {filled}/{total_texts} embeddings ({total_texts - filled} missing)")
    return all_embs


def parse_refix_results(results):
    """Parse Batch API chat completion results into dict of record_idx -> [candidates]."""
    refix_map = {}
    for result in results:
        custom_id = result["custom_id"]
        # Parse "refix-{record_idx}"
        record_idx = int(custom_id.split("-")[1])

        if result["response"]["status_code"] != 200:
            print(f"  WARNING: {custom_id} failed")
            continue

        body = result["response"]["body"]
        candidates = []
        for choice in body["choices"]:
            text = choice["message"]["content"]
            if text and text.strip():
                candidates.append(text.strip())

        if candidates:
            refix_map[record_idx] = candidates

    print(f"  Parsed {len(refix_map)} successful refix results")
    return refix_map


# ── Stats and output ─────────────────────────────────────────────────
def print_stats_and_save(df_out):
    total = len(df_out)
    above = (df_out['cosine_similarity'] >= COSINE_THRESHOLD).sum()
    refixed = df_out[df_out['double_cosine_similarity'].notna()]
    improved = refixed[refixed.get('improved', False) == True] if 'improved' in refixed.columns else pd.DataFrame()
    worsened = refixed[refixed.get('improved', True) == False] if 'improved' in refixed.columns else pd.DataFrame()

    print(f"\n{'='*70}")
    print(f"  SEMANTIC RE-FIX RESULTS (cosine similarity)")
    print(f"{'='*70}")
    print(f"  Total rules:                    {total:,}")
    print(f"  Above threshold ({COSINE_THRESHOLD}):       {above:,}  ({above/total*100:.1f}%)")
    print(f"  Below threshold (re-extracted):  {len(refixed):,}  ({len(refixed)/total*100:.1f}%)")
    if len(refixed) > 0:
        print()
        print(f"  Re-extraction results:")
        print(f"    Improved:  {len(improved):,}  ({len(improved)/len(refixed)*100:.1f}%)")
        print(f"    Worsened:  {len(worsened):,}  ({len(worsened)/len(refixed)*100:.1f}%)")
        print(f"    Avg delta: {refixed['delta'].mean():+.4f}")
        print()
        print(f"  Before re-fix:  mean={refixed['cosine_similarity'].mean():.4f}")
        print(f"  After re-fix:   mean={refixed['double_cosine_similarity'].mean():.4f}")
        now_above = (refixed['double_cosine_similarity'] >= COSINE_THRESHOLD).sum()
        print(f"  Now above {COSINE_THRESHOLD}:  {now_above}  ({now_above/len(refixed)*100:.1f}%)")

    print(f"\n  Overall mean cosine similarity:")
    print(f"    Original: {df_out['cosine_similarity'].mean():.4f}")
    effective = df_out['cosine_similarity'].copy()
    emask = df_out['double_cosine_similarity'].notna()
    if 'improved' in df_out.columns:
        emask = emask & (df_out['improved'] == True)
    effective[emask] = df_out.loc[emask, 'double_cosine_similarity']
    print(f"    After re-fix (best of both): {effective.mean():.4f}")

    df_out.to_excel(OUTPUT_XLSX, index=False, engine='openpyxl')
    print(f"\n  Saved: {OUTPUT_XLSX}")

    stats = {
        'total_rules': total,
        'threshold': COSINE_THRESHOLD,
        'above_threshold': int(above),
        'below_threshold': int(len(refixed)),
        'improved': int(len(improved)),
        'worsened': int(len(worsened)),
        'mean_original': round(float(df_out['cosine_similarity'].mean()), 4),
        'mean_effective': round(float(effective.mean()), 4),
    }
    if len(refixed) > 0:
        stats['mean_before_refix'] = round(float(refixed['cosine_similarity'].mean()), 4)
        stats['mean_after_refix'] = round(float(refixed['double_cosine_similarity'].mean()), 4)
        stats['avg_delta'] = round(float(refixed['delta'].mean()), 4)

    with open(f"{OUTPUT_DIR}/refix_stats.json", "w") as f:
        json.dump(stats, f, indent=2)
    print(f"  Saved: {OUTPUT_DIR}/refix_stats.json")
    print(f"{'='*70}")


# ── Main pipeline (auto-resume) ──────────────────────────────────────
def main():
    client = OpenAI()

    # ── Step 1: Prepare records ──────────────────────────────────────
    if not os.path.exists(STATE_RECORDS):
        print(f"[step 1] Loading {EXCEL_PATH} and splitting rules...")
        df = pd.read_excel(EXCEL_PATH)
        print(f"  {len(df)} rows")

        records = []
        for idx, row in df.iterrows():
            fixed = row.get('fixed_rule')
            original = row.get('original')
            if pd.isna(fixed) or pd.isna(original):
                continue
            fixed_str = str(fixed).strip()
            original_str = str(original).strip()
            if not fixed_str or not original_str:
                continue

            rules = split_rules(fixed_str)
            if not rules:
                continue

            sentences = split_sentences(original_str)

            for ri, rule in enumerate(rules):
                passage = find_best_passage(rule["clean_rule"], sentences)
                if not passage:
                    continue
                records.append({
                    'row_id': idx,
                    'rule_index': ri,
                    'fixed_rule': rule["original_rule"],
                    'fixed_rule_cleaned': rule["clean_rule"],
                    'best_passage': passage,
                    'original_text': original_str,
                })

        with open(STATE_RECORDS, 'wb') as f:
            pickle.dump(records, f)
        print(f"  {len(records):,} individual rules saved to {STATE_RECORDS}")
    else:
        with open(STATE_RECORDS, 'rb') as f:
            records = pickle.load(f)
        print(f"[step 1] Loaded {len(records):,} records from cache")

    # ── Step 2: Embed rules + passages (split into parts if > 50k) ──
    all_texts = []
    for rec in records:
        rec['_rule_idx'] = len(all_texts)
        all_texts.append(rec['fixed_rule_cleaned'])
        rec['_pass_idx'] = len(all_texts)
        all_texts.append(rec['best_passage'])

    if not os.path.exists(STATE_EMBEDDINGS):
        # Split texts into parts of max 50k inputs each
        n_parts = (len(all_texts) + MAX_INPUTS_PER_BATCH - 1) // MAX_INPUTS_PER_BATCH
        part_size = (len(all_texts) + n_parts - 1) // n_parts
        print(f"[step 2] {len(all_texts):,} texts -> {n_parts} part(s) of ~{part_size:,}")

        # Process parts sequentially: submit, wait, download, then next
        for part_i in range(n_parts):
            part_start = part_i * part_size
            part_end = min(part_start + part_size, len(all_texts))
            part_texts = all_texts[part_start:part_end]

            results_file = f"{STATE_DIR}/embed_results_{part_i}.npz"
            batch_file = f"{STATE_DIR}/embed_batch_{part_i}.json"

            if os.path.exists(results_file):
                print(f"  Part {part_i}: already downloaded ({part_end - part_start} texts)")
                continue

            if not os.path.exists(batch_file):
                jsonl_path = f"{STATE_DIR}/embed_requests_{part_i}.jsonl"
                print(f"  Part {part_i}: creating batch for {len(part_texts):,} texts...")
                create_embedding_batch_jsonl(part_texts, jsonl_path, global_offset=part_start)
                batch_info = submit_batch(client, jsonl_path, f"Embedding part {part_i}")
                with open(batch_file, 'w') as f:
                    json.dump(batch_info, f, indent=2)
                print(f"  Part {part_i} submitted! Run script again later to check.")
                return

            with open(batch_file, 'r') as f:
                batch_info = json.load(f)
            status, batch = check_batch(client, batch_info)
            print(f"  Part {part_i} ({batch_info['batch_id']}): {status}")

            if status == "completed":
                print(f"  Downloading part {part_i}...")
                results = download_batch_results(client, batch)
                part_embs = parse_embedding_results(results, len(all_texts))
                # Extract only this part's embeddings
                part_vectors = []
                part_mask = []
                for idx in range(part_start, part_end):
                    e = part_embs[idx]
                    part_vectors.append(e if e is not None else [0.0] * 1536)
                    part_mask.append(e is not None)
                np.savez_compressed(results_file,
                                    embeddings=np.array(part_vectors, dtype=np.float32),
                                    mask=np.array(part_mask, dtype=bool),
                                    start=np.array([part_start]),
                                    end=np.array([part_end]))
                print(f"  Part {part_i} saved: {sum(part_mask)}/{len(part_mask)} embeddings")
                # Continue loop — will submit next part or merge
            elif status == "failed":
                print(f"  Part {part_i} FAILED!")
                if batch.errors and batch.errors.data:
                    for err in batch.errors.data[:10]:
                        print(f"    {err.code}: {err.message}")
                os.remove(batch_file)
                print(f"  Deleted state. Run script again to retry.")
                return
            elif status in ("in_progress", "validating", "finalizing"):
                counts = batch.request_counts
                print(f"  Progress: {counts.completed}/{counts.total} done, {counts.failed} failed")
                print(f"  Run script again later.")
                return
            else:
                print(f"  Unexpected status: {status}")
                return

        # All parts done — merge into single file
        print(f"  Merging {n_parts} parts...")
        all_vectors = np.zeros((len(all_texts), 1536), dtype=np.float32)
        all_mask = np.zeros(len(all_texts), dtype=bool)
        for part_i in range(n_parts):
            data = np.load(f"{STATE_DIR}/embed_results_{part_i}.npz")
            start = int(data['start'][0])
            end = int(data['end'][0])
            all_vectors[start:end] = data['embeddings']
            all_mask[start:end] = data['mask']
        np.savez_compressed(STATE_EMBEDDINGS, embeddings=all_vectors, mask=all_mask)
        filled = all_mask.sum()
        print(f"  Merged: {filled}/{len(all_texts)} embeddings -> {STATE_EMBEDDINGS}")

    # Load embeddings
    data = np.load(STATE_EMBEDDINGS)
    all_embs_array = data['embeddings']
    emb_mask = data['mask']
    print(f"[step 2] Loaded {emb_mask.sum()}/{len(emb_mask)} embeddings from cache")

    missing_count = (~emb_mask).sum()
    if missing_count > 0:
        print(f"  WARNING: {missing_count} embeddings missing — will use zero vectors")

    # ── Step 3: Compute cosine similarities ──────────────────────────
    if not os.path.exists(STATE_COSINE):
        print(f"[step 3] Computing cosine similarities...")
        needs_refix = []
        for rec in records:
            r_idx = rec['_rule_idx']
            p_idx = rec['_pass_idx']

            if not emb_mask[r_idx] or not emb_mask[p_idx]:
                rec['cosine_raw'] = 0.0
                rec['cosine_similarity'] = 0.0
                rec['rule_word_count'] = len(rec['fixed_rule_cleaned'].split())
                rec['passage_word_count'] = len(rec['best_passage'].split())
                needs_refix.append(rec)
                continue

            r_emb = all_embs_array[r_idx].reshape(1, -1)
            p_emb = all_embs_array[p_idx].reshape(1, -1)
            raw_sim = float(cos_sim(r_emb, p_emb)[0, 0])
            adj_sim = length_penalized_cosine(
                raw_sim, rec['fixed_rule_cleaned'], rec['best_passage']
            )
            rec['cosine_raw'] = round(raw_sim, 4)
            rec['cosine_similarity'] = adj_sim
            rec['rule_word_count'] = len(rec['fixed_rule_cleaned'].split())
            rec['passage_word_count'] = len(rec['best_passage'].split())
            if adj_sim < COSINE_THRESHOLD:
                needs_refix.append(rec)

        total = len(records)
        ok_count = total - len(needs_refix)
        print(f"  cosine >= {COSINE_THRESHOLD}: {ok_count:,} ({ok_count/total*100:.1f}%)")
        print(f"  cosine <  {COSINE_THRESHOLD}: {len(needs_refix):,} ({len(needs_refix)/total*100:.1f}%) -> will re-extract")

        # Save cosine results + refix indices
        refix_indices = []
        for rec in needs_refix:
            idx = records.index(rec)
            refix_indices.append(idx)

        cosine_state = {
            'records': records,
            'refix_indices': refix_indices,
        }
        with open(STATE_COSINE, 'wb') as f:
            pickle.dump(cosine_state, f)
        print(f"  Saved cosine results to {STATE_COSINE}")
    else:
        with open(STATE_COSINE, 'rb') as f:
            cosine_state = pickle.load(f)
        records = cosine_state['records']
        refix_indices = cosine_state['refix_indices']
        # Re-assign _rule_idx and _pass_idx
        idx = 0
        for rec in records:
            rec['_rule_idx'] = idx
            idx += 1
            rec['_pass_idx'] = idx
            idx += 1
        needs_refix = [records[i] for i in refix_indices]
        print(f"[step 3] Loaded cosine results: {len(needs_refix):,} need refix")

    # ── Step 4: Submit GPT refix batch (with retry for missing) ─────
    # Load existing refix results if any
    existing_refix = []
    if os.path.exists(STATE_REFIX_RESULTS):
        with open(STATE_REFIX_RESULTS, 'rb') as f:
            existing_refix = pickle.load(f)

    done_rec_ids = {rec_idx for rec_idx, _ in existing_refix}
    all_refix_rec_ids = set()
    for rec in needs_refix:
        all_refix_rec_ids.add(records.index(rec))
    missing_rec_ids = all_refix_rec_ids - done_rec_ids

    if needs_refix and missing_rec_ids:
        if not os.path.exists(STATE_REFIX_BATCH):
            print(f"[step 4] {len(existing_refix)} already done, {len(missing_rec_ids):,} still missing")
            print(f"  Creating refix batch for {len(missing_rec_ids):,} rules...")
            refix_items = []
            for rec_idx in sorted(missing_rec_ids):
                rec = records[rec_idx]
                refix_items.append({
                    'record_idx': rec_idx,
                    'passage': rec['best_passage'],
                    'rule': rec['fixed_rule_cleaned'],
                    'cosine': rec['cosine_similarity'],
                })
            jsonl_path = f"{STATE_DIR}/refix_requests.jsonl"
            create_refix_batch_jsonl(refix_items, jsonl_path)
            batch_info = submit_batch(client, jsonl_path, "GPT refix chat completions")
            with open(STATE_REFIX_BATCH, 'w') as f:
                json.dump(batch_info, f, indent=2)
            print(f"  Batch submitted! Run script again later to check status.")
            return
        else:
            with open(STATE_REFIX_BATCH, 'r') as f:
                batch_info = json.load(f)
            status, batch = check_batch(client, batch_info)
            print(f"[step 4] Refix batch {batch_info['batch_id']}: {status}")

            if status == "completed":
                print(f"  Downloading results...")
                results = download_batch_results(client, batch)
                refix_map = parse_refix_results(results)

                # For each refixed rule, find new best passage for each candidate
                new_refix = []
                for rec_idx, candidates in refix_map.items():
                    rec = records[rec_idx]
                    sentences = split_sentences(rec['original_text'])
                    pairs = []
                    for cand in candidates:
                        cleaned = clean_rule(cand)
                        if not cleaned:
                            cleaned = cand
                        passage = find_best_passage(cleaned, sentences)
                        if passage:
                            pairs.append((cleaned, passage))
                    if pairs:
                        new_refix.append((rec_idx, pairs))

                # Merge with existing results
                merged = existing_refix + new_refix
                with open(STATE_REFIX_RESULTS, 'wb') as f:
                    pickle.dump(merged, f)
                print(f"  New: {len(new_refix)}, total: {len(merged)} refix results saved")

                # Delete batch state so next run can check for remaining
                os.remove(STATE_REFIX_BATCH)

                # Recalculate missing
                done_rec_ids = {rec_idx for rec_idx, _ in merged}
                still_missing = all_refix_rec_ids - done_rec_ids
                if still_missing:
                    print(f"  Still missing: {len(still_missing):,} — run script again to retry")
                    # Also clear refix embeddings so they get re-done with full set
                    for f_path in [STATE_REFIX_EMBED_BATCH, STATE_REFIX_EMBEDDINGS,
                                   f"{STATE_DIR}/refix_flat_index.json"]:
                        if os.path.exists(f_path):
                            os.remove(f_path)
                    return
                else:
                    print(f"  All refix rules done!")
                    # Clear refix embeddings to redo with full set
                    for f_path in [STATE_REFIX_EMBED_BATCH, STATE_REFIX_EMBEDDINGS,
                                   f"{STATE_DIR}/refix_flat_index.json"]:
                        if os.path.exists(f_path):
                            os.remove(f_path)
            elif status == "failed":
                print(f"  Batch FAILED!")
                if batch.errors and batch.errors.data:
                    for err in batch.errors.data[:10]:
                        print(f"    {err.code}: {err.message}")
                os.remove(STATE_REFIX_BATCH)
                return
            elif status in ("in_progress", "validating", "finalizing"):
                counts = batch.request_counts
                print(f"  Progress: {counts.completed}/{counts.total} done, {counts.failed} failed")
                print(f"  Run script again later to check.")
                return
            else:
                print(f"  Unexpected status: {status}")
                return

    # Load final refix results
    if os.path.exists(STATE_REFIX_RESULTS):
        with open(STATE_REFIX_RESULTS, 'rb') as f:
            refix_data = pickle.load(f)
        print(f"[step 4] Loaded {len(refix_data)} refix results")
    else:
        refix_data = []
        if not needs_refix:
            print(f"[step 4] No rules below threshold — skipping refix")

    # ── Step 5: Embed refix candidate RULES only (passages reuse step 2) ─
    if refix_data and not os.path.exists(STATE_REFIX_EMBEDDINGS):
        # Flatten only candidate rules for embedding
        flat_rules = []
        flat_index = []  # (idx_in_refix_data, idx_in_pairs)
        for rd_i, (rec_idx, pairs) in enumerate(refix_data):
            for p_i, (rule, passage) in enumerate(pairs):
                flat_rules.append(rule)
                flat_index.append((rd_i, p_i))

        # Save flat_index early (needed for step 6)
        with open(f"{STATE_DIR}/refix_flat_index.json", 'w') as f:
            json.dump(flat_index, f)

        if not os.path.exists(STATE_REFIX_EMBED_BATCH):
            print(f"[step 5] Creating embedding batch for {len(flat_rules):,} refix candidate rules...")
            jsonl_path = f"{STATE_DIR}/refix_embed_requests.jsonl"
            create_embedding_batch_jsonl(flat_rules, jsonl_path)
            batch_info = submit_batch(client, jsonl_path, "Embedding refix candidates")
            with open(STATE_REFIX_EMBED_BATCH, 'w') as f:
                json.dump(batch_info, f, indent=2)
            print(f"  Batch submitted! Run script again later to check status.")
            return
        else:
            with open(STATE_REFIX_EMBED_BATCH, 'r') as f:
                batch_info = json.load(f)
            status, batch = check_batch(client, batch_info)
            print(f"[step 5] Refix embedding batch {batch_info['batch_id']}: {status}")

            if status == "completed":
                print(f"  Downloading results...")
                results = download_batch_results(client, batch)
                refix_embs = parse_embedding_results(results, len(flat_rules))
                np.savez_compressed(STATE_REFIX_EMBEDDINGS,
                                    embeddings=np.array([e if e is not None else [0.0]*1536 for e in refix_embs], dtype=np.float32),
                                    mask=np.array([e is not None for e in refix_embs], dtype=bool))
                print(f"  Refix rule embeddings saved ({len(flat_rules):,} vectors)")
            elif status == "failed":
                print(f"  Batch FAILED!")
                if batch.errors and batch.errors.data:
                    for err in batch.errors.data[:10]:
                        print(f"    {err.code}: {err.message}")
                os.remove(STATE_REFIX_EMBED_BATCH)
                return
            elif status in ("in_progress", "validating", "finalizing"):
                counts = batch.request_counts
                print(f"  Progress: {counts.completed}/{counts.total} done, {counts.failed} failed")
                return
            else:
                print(f"  Unexpected status: {status}")
                return

    # ── Step 6: Pick best candidate, build output ────────────────────
    print(f"[step 6] Building final output...")

    if refix_data and os.path.exists(STATE_REFIX_EMBEDDINGS):
        data = np.load(STATE_REFIX_EMBEDDINGS)
        refix_embs_array = data['embeddings']  # only rule embeddings
        refix_mask = data['mask']

        with open(f"{STATE_DIR}/refix_flat_index.json", 'r') as f:
            flat_index = json.load(f)

        # Compute cosine per candidate, pick best per refix_data entry
        # Rule embeddings from refix step, passage embeddings from step 2
        scores = {}
        for flat_i, (rd_i, p_i) in enumerate(flat_index):
            if not refix_mask[flat_i]:
                continue

            rec_idx, pairs = refix_data[rd_i]
            rec = records[rec_idx]
            p_idx = rec['_pass_idx']  # original passage embedding from step 2

            if not emb_mask[p_idx]:
                continue

            r_emb = refix_embs_array[flat_i].reshape(1, -1)
            p_emb = all_embs_array[p_idx].reshape(1, -1)
            raw_sim = float(cos_sim(r_emb, p_emb)[0, 0])

            rule_text, pass_text = pairs[p_i]
            adj_sim = length_penalized_cosine(raw_sim, rule_text, rec['best_passage'])
            scores.setdefault(rd_i, []).append((adj_sim, p_i, raw_sim, flat_i))

        # For each refix entry, pick winner and update record
        for rd_i, (rec_idx, pairs) in enumerate(refix_data):
            if rd_i not in scores:
                continue
            best = max(scores[rd_i], key=lambda x: x[0])
            adj_sim, p_i, raw_sim, flat_i = best
            winner_rule = pairs[p_i][0]
            rec = records[rec_idx]
            rec['double_fixed_rule'] = winner_rule
            rec['double_best_passage'] = rec['best_passage']
            rec['double_cosine_raw'] = round(raw_sim, 4)
            rec['double_cosine_similarity'] = adj_sim
            rec['double_rule_word_count'] = len(winner_rule.split())
            rec['candidates_tested'] = len(scores[rd_i])
            rec['_refix_rule_emb_idx'] = flat_i

    # Build output DataFrame
    output_rows = []
    for rec in records:
        out = {
            'row_id': rec['row_id'],
            'rule_index': rec['rule_index'],
            'fixed_rule': rec['fixed_rule'],
            'fixed_rule_cleaned': rec['fixed_rule_cleaned'],
            'rule_word_count': rec.get('rule_word_count', 0),
            'best_passage': rec['best_passage'],
            'passage_word_count': rec.get('passage_word_count', 0),
            'cosine_raw': rec.get('cosine_raw', None),
            'cosine_similarity': rec.get('cosine_similarity', 0),
            'double_fixed_rule': rec.get('double_fixed_rule', ''),
            'double_rule_word_count': rec.get('double_rule_word_count', None),
            'double_best_passage': rec.get('double_best_passage', ''),
            'double_cosine_raw': rec.get('double_cosine_raw', None),
            'double_cosine_similarity': rec.get('double_cosine_similarity', None),
            'candidates_tested': rec.get('candidates_tested', None),
        }
        old = rec.get('cosine_similarity', 0)
        new = rec.get('double_cosine_similarity')
        if new is not None:
            out['improved'] = new > old
            out['delta'] = round(new - old, 4)
            old_wc = rec.get('rule_word_count', 0)
            new_wc = rec.get('double_rule_word_count', 0)
            out['shorter'] = new_wc < old_wc if old_wc and new_wc else None
        else:
            out['improved'] = None
            out['delta'] = None
            out['shorter'] = None
        output_rows.append(out)

    df_out = pd.DataFrame(output_rows)
    print_stats_and_save(df_out)

    # ── Save final embeddings .npz ───────────────────────────────────
    print("[step 6] Saving final embeddings...")
    final_rule_embs = []
    final_pass_embs = []

    # Load refix embeddings if available
    refix_embs_available = os.path.exists(STATE_REFIX_EMBEDDINGS)
    if refix_embs_available:
        refix_data_embs = np.load(STATE_REFIX_EMBEDDINGS)
        refix_embs_arr = refix_data_embs['embeddings']
        refix_embs_mask = refix_data_embs['mask']

    for rec in records:
        use_refix = (
            rec.get('double_cosine_similarity') is not None
            and rec.get('_refix_rule_emb_idx') is not None
            and rec['double_cosine_similarity'] > rec.get('cosine_similarity', 0)
        )

        if use_refix and refix_embs_available:
            r_idx = rec['_refix_rule_emb_idx']
            if refix_embs_mask[r_idx]:
                final_rule_embs.append(refix_embs_arr[r_idx])
                final_pass_embs.append(all_embs_array[rec['_pass_idx']])
                continue

        # Use original Phase 2 embeddings
        r_idx = rec['_rule_idx']
        p_idx = rec['_pass_idx']
        final_rule_embs.append(all_embs_array[r_idx])
        final_pass_embs.append(all_embs_array[p_idx])

    np.savez_compressed(
        f"{OUTPUT_DIR}/passage_embeddings.npz",
        embeddings=np.array(final_pass_embs, dtype=np.float32),
    )
    np.savez_compressed(
        f"{OUTPUT_DIR}/rule_embeddings.npz",
        embeddings=np.array(final_rule_embs, dtype=np.float32),
    )
    print(f"  Saved: {OUTPUT_DIR}/passage_embeddings.npz ({len(final_pass_embs)} vectors)")
    print(f"  Saved: {OUTPUT_DIR}/rule_embeddings.npz ({len(final_rule_embs)} vectors)")
    print(f"  Row order matches {OUTPUT_XLSX}")
    print(f"\n  DONE! All steps complete.")


def embed_sync(client, texts):
    """Embed texts synchronously using OpenAI API (for small batches)."""
    all_embs = []
    for i in range(0, len(texts), EMBED_BATCH_SIZE):
        batch = [_truncate(t) if t else " " for t in texts[i:i + EMBED_BATCH_SIZE]]
        resp = client.embeddings.create(model=EMBED_MODEL, input=batch)
        batch_embs = [None] * len(batch)
        for item in resp.data:
            batch_embs[item.index] = item.embedding
        all_embs.extend(batch_embs)
        print(f"    Embedded {min(i + EMBED_BATCH_SIZE, len(texts))}/{len(texts)}")
    return all_embs


def patch_claude_rules():
    """Patch rows where claude_fixed_rule exists.
    Compares claude vs old pipeline per rule — keeps whichever has better cosine.
    Excel shows all phases; embeddings use the best rule's vectors."""
    client = OpenAI()

    # ── Load existing output + embeddings ─────────────────────────────
    if not os.path.exists(OUTPUT_XLSX):
        print("ERROR: No existing output found. Run main pipeline first.")
        return
    df_existing = pd.read_excel(OUTPUT_XLSX)
    old_rule_embs = np.load(f"{OUTPUT_DIR}/rule_embeddings.npz")['embeddings']
    old_pass_embs = np.load(f"{OUTPUT_DIR}/passage_embeddings.npz")['embeddings']
    print(f"[patch] Loaded existing output: {len(df_existing)} rows, "
          f"{old_rule_embs.shape[0]} embeddings")

    # Index old rows: (row_id, rule_index) -> df row index
    old_key_to_pos = {}
    for pos, (_, row) in enumerate(df_existing.iterrows()):
        old_key_to_pos[(int(row['row_id']), int(row['rule_index']))] = pos

    # ── Find rows with claude_fixed_rule ──────────────────────────────
    df_src = pd.read_excel(EXCEL_PATH)
    claude_rows = {}
    for idx, row in df_src.iterrows():
        cfr = row.get('claude_fixed_rule')
        if pd.notna(cfr) and str(cfr).strip():
            claude_rows[idx] = {
                'claude_fixed_rule': str(cfr).strip(),
                'original': str(row.get('original', '')).strip(),
            }
    print(f"[patch] Found {len(claude_rows)} rows with claude_fixed_rule")
    if not claude_rows:
        print("[patch] Nothing to patch.")
        return

    # ── Build claude records: split, passage, embed, cosine ───────────
    claude_records = []
    for row_id, info in claude_rows.items():
        rules = split_rules(info['claude_fixed_rule'])
        if not rules:
            continue
        sentences = split_sentences(info['original'])
        for ri, rule in enumerate(rules):
            passage = find_best_passage(rule["clean_rule"], sentences)
            if not passage:
                continue
            claude_records.append({
                'row_id': row_id,
                'rule_index': ri,
                'claude_rule': rule["original_rule"],
                'claude_rule_cleaned': rule["clean_rule"],
                'claude_passage': passage,
            })
    print(f"[patch] {len(claude_records)} individual rules from claude_fixed_rule")

    # Embed claude rules + passages
    texts_to_embed = []
    for rec in claude_records:
        rec['_rule_idx'] = len(texts_to_embed)
        texts_to_embed.append(rec['claude_rule_cleaned'])
        rec['_pass_idx'] = len(texts_to_embed)
        texts_to_embed.append(rec['claude_passage'])

    print(f"[patch] Embedding {len(texts_to_embed)} texts synchronously...")
    embeddings = embed_sync(client, texts_to_embed)
    emb_array = np.array(
        [e if e is not None else [0.0] * 1536 for e in embeddings],
        dtype=np.float32,
    )
    emb_valid = [e is not None for e in embeddings]

    # Compute claude cosine similarities
    for rec in claude_records:
        r_idx, p_idx = rec['_rule_idx'], rec['_pass_idx']
        if emb_valid[r_idx] and emb_valid[p_idx]:
            r_emb = emb_array[r_idx].reshape(1, -1)
            p_emb = emb_array[p_idx].reshape(1, -1)
            raw_sim = float(cos_sim(r_emb, p_emb)[0, 0])
            adj_sim = length_penalized_cosine(
                raw_sim, rec['claude_rule_cleaned'], rec['claude_passage']
            )
        else:
            raw_sim, adj_sim = 0.0, 0.0
        rec['claude_cosine_raw'] = round(raw_sim, 4)
        rec['claude_cosine'] = adj_sim

    # Index claude records: (row_id, rule_index) -> record
    claude_key_to_rec = {}
    for rec in claude_records:
        claude_key_to_rec[(rec['row_id'], rec['rule_index'])] = rec

    # ── Merge: for patched row_ids, compare old vs claude per rule ────
    patched_row_ids = set(claude_rows.keys())

    # Collect all rule_index values per patched row_id (union of old + claude)
    patched_keys = set()
    for key in old_key_to_pos:
        if key[0] in patched_row_ids:
            patched_keys.add(key)
    for key in claude_key_to_rec:
        patched_keys.add(key)

    # ── Build output ──────────────────────────────────────────────────
    # Non-patched rows: keep as-is, compute best from existing phases
    output_rows = []
    out_rule_embs = []
    out_pass_embs = []

    for pos, (_, row) in enumerate(df_existing.iterrows()):
        rid, ri = int(row['row_id']), int(row['rule_index'])
        if rid in patched_row_ids:
            continue  # handle below

        # Existing row — determine old best
        orig_cos = float(row.get('cosine_similarity', 0) or 0)
        dbl_cos = float(row.get('double_cosine_similarity', 0) or 0) if pd.notna(row.get('double_cosine_similarity')) else 0.0
        if dbl_cos > orig_cos and row.get('double_fixed_rule'):
            best_cos = dbl_cos
            best_rule = row['double_fixed_rule']
            best_source = 'double_refix'
        else:
            best_cos = orig_cos
            best_rule = row['fixed_rule_cleaned']
            best_source = 'fixed_rule'

        out = row.to_dict()
        out['claude_rule'] = None
        out['claude_rule_cleaned'] = None
        out['claude_passage'] = None
        out['claude_cosine_raw'] = None
        out['claude_cosine'] = None
        out['best_rule'] = best_rule
        out['best_cosine'] = round(best_cos, 4)
        out['best_source'] = best_source
        output_rows.append(out)
        out_rule_embs.append(old_rule_embs[pos])
        out_pass_embs.append(old_pass_embs[pos])

    # Patched rows: compare old vs claude per (row_id, rule_index)
    claude_wins = 0
    old_wins = 0
    claude_only = 0
    old_only = 0

    for key in sorted(patched_keys):
        rid, ri = key
        has_old = key in old_key_to_pos
        has_claude = key in claude_key_to_rec

        if has_old:
            old_pos = old_key_to_pos[key]
            old_row = df_existing.iloc[old_pos]
            orig_cos = float(old_row.get('cosine_similarity', 0) or 0)
            dbl_cos = float(old_row.get('double_cosine_similarity', 0) or 0) if pd.notna(old_row.get('double_cosine_similarity')) else 0.0
            old_effective = max(orig_cos, dbl_cos) if old_row.get('double_fixed_rule') else orig_cos
        else:
            old_effective = 0.0

        if has_claude:
            crec = claude_key_to_rec[key]
            claude_cos = crec['claude_cosine']
        else:
            claude_cos = 0.0

        # Start from old row if it exists, otherwise build from claude
        if has_old:
            out = old_row.to_dict()
        else:
            out = {
                'row_id': rid, 'rule_index': ri,
                'fixed_rule': None, 'fixed_rule_cleaned': None,
                'rule_word_count': None, 'best_passage': None,
                'passage_word_count': None, 'cosine_raw': None,
                'cosine_similarity': None,
                'double_fixed_rule': None, 'double_rule_word_count': None,
                'double_best_passage': None, 'double_cosine_raw': None,
                'double_cosine_similarity': None,
                'candidates_tested': None, 'improved': None,
                'delta': None, 'shorter': None,
            }

        # Add claude columns
        if has_claude:
            out['claude_rule'] = crec['claude_rule']
            out['claude_rule_cleaned'] = crec['claude_rule_cleaned']
            out['claude_passage'] = crec['claude_passage']
            out['claude_cosine_raw'] = crec['claude_cosine_raw']
            out['claude_cosine'] = crec['claude_cosine']
        else:
            out['claude_rule'] = None
            out['claude_rule_cleaned'] = None
            out['claude_passage'] = None
            out['claude_cosine_raw'] = None
            out['claude_cosine'] = None

        # Pick best
        if has_claude and claude_cos >= old_effective:
            out['best_rule'] = crec['claude_rule_cleaned']
            out['best_cosine'] = round(claude_cos, 4)
            out['best_source'] = 'claude_fixed_rule'
            out_rule_embs.append(emb_array[crec['_rule_idx']])
            out_pass_embs.append(emb_array[crec['_pass_idx']])
            if has_old:
                claude_wins += 1
            else:
                claude_only += 1
        elif has_old:
            if dbl_cos > orig_cos and old_row.get('double_fixed_rule'):
                out['best_rule'] = old_row['double_fixed_rule']
                out['best_cosine'] = round(dbl_cos, 4)
                out['best_source'] = 'double_refix'
            else:
                out['best_rule'] = old_row['fixed_rule_cleaned']
                out['best_cosine'] = round(orig_cos, 4)
                out['best_source'] = 'fixed_rule'
            out_rule_embs.append(old_rule_embs[old_pos])
            out_pass_embs.append(old_pass_embs[old_pos])
            if has_claude:
                old_wins += 1
            else:
                old_only += 1
        else:
            # Neither? Shouldn't happen
            out['best_rule'] = None
            out['best_cosine'] = 0.0
            out['best_source'] = 'none'
            out_rule_embs.append(np.zeros(1536, dtype=np.float32))
            out_pass_embs.append(np.zeros(1536, dtype=np.float32))

        output_rows.append(out)

    df_out = pd.DataFrame(output_rows)
    df_out = df_out.sort_values(['row_id', 'rule_index']).reset_index(drop=True)

    # Reorder embeddings to match sorted df_out
    # (non-patched rows were added first, patched rows second — need to re-sort)
    n_keep = len(df_existing) - sum(1 for k in old_key_to_pos if k[0] in patched_row_ids)
    n_patch = len(output_rows) - n_keep

    # Build sort-aligned embeddings
    pre_sort_rule = np.array(out_rule_embs, dtype=np.float32)
    pre_sort_pass = np.array(out_pass_embs, dtype=np.float32)
    # output_rows order: [non-patched rows..., patched rows sorted by key]
    # df_out order: sorted by (row_id, rule_index)
    # We need to map: for each df_out row, find its position in output_rows
    out_key_to_pre_idx = {}
    for pre_i, out in enumerate(output_rows):
        out_key_to_pre_idx[(int(out['row_id']), int(out['rule_index']))] = pre_i

    sorted_rule_embs = []
    sorted_pass_embs = []
    for _, row in df_out.iterrows():
        pre_i = out_key_to_pre_idx[(int(row['row_id']), int(row['rule_index']))]
        sorted_rule_embs.append(pre_sort_rule[pre_i])
        sorted_pass_embs.append(pre_sort_pass[pre_i])

    # ── Stats ─────────────────────────────────────────────────────────
    total = len(df_out)
    print(f"\n{'='*70}")
    print(f"  PATCH RESULTS")
    print(f"{'='*70}")
    print(f"  Total rules:  {total:,}")
    print(f"  Patched rows: {len(patched_keys)} rules from {len(patched_row_ids)} row_ids")
    print(f"    Claude wins:  {claude_wins}  (claude cosine >= old)")
    print(f"    Old wins:     {old_wins}  (old cosine > claude)")
    print(f"    Claude only:  {claude_only}  (new rule_index from claude)")
    print(f"    Old only:     {old_only}  (rule_index only in old)")
    print()

    best_cos = df_out['best_cosine'].astype(float)
    above = (best_cos >= COSINE_THRESHOLD).sum()
    print(f"  Best cosine (all rows):")
    print(f"    Mean:            {best_cos.mean():.4f}")
    print(f"    Above {COSINE_THRESHOLD}:    {above:,} ({above/total*100:.1f}%)")

    # Claude-only stats
    claude_mask = df_out['claude_cosine'].notna()
    if claude_mask.sum() > 0:
        cc = df_out.loc[claude_mask, 'claude_cosine'].astype(float)
        print(f"\n  Claude-fixed rules ({claude_mask.sum()}):")
        print(f"    Mean claude cosine:  {cc.mean():.4f}")
        c_above = (cc >= COSINE_THRESHOLD).sum()
        print(f"    Above {COSINE_THRESHOLD}:          {c_above} ({c_above/claude_mask.sum()*100:.1f}%)")

    by_source = df_out['best_source'].value_counts()
    print(f"\n  Best source breakdown:")
    for src, cnt in by_source.items():
        print(f"    {src}: {cnt}")
    print(f"{'='*70}")

    # ── Save ──────────────────────────────────────────────────────────
    df_out.to_excel(OUTPUT_XLSX, index=False, engine='openpyxl')
    print(f"\n  Saved: {OUTPUT_XLSX}")

    np.savez_compressed(
        f"{OUTPUT_DIR}/rule_embeddings.npz",
        embeddings=np.array(sorted_rule_embs, dtype=np.float32),
    )
    np.savez_compressed(
        f"{OUTPUT_DIR}/passage_embeddings.npz",
        embeddings=np.array(sorted_pass_embs, dtype=np.float32),
    )
    print(f"  Saved: {OUTPUT_DIR}/rule_embeddings.npz ({len(sorted_rule_embs)} vectors)")
    print(f"  Saved: {OUTPUT_DIR}/passage_embeddings.npz ({len(sorted_pass_embs)} vectors)")
    print(f"  Row order matches {OUTPUT_XLSX}")
    print(f"\n  PATCH DONE!")


if __name__ == "__main__":
    import sys
    if "--patch-claude" in sys.argv:
        patch_claude_rules()
    else:
        main()
