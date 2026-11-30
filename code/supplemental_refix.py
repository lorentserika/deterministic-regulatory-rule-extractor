#!/usr/bin/env python3
"""
supplemental_refix.py

Töötleb ainult need 730 uut reeglit (45 patchitud reast), mis lisandusid
master Excelisse `fix_missing_fixed_rule.py` patchiga. Olemasolevat
semantic_refix.py cache'i ei muuda — see skript töötab paralleelselt.

Etapid:
  1. Tuvasta patchitud read (fix_notes sisaldab "RETRO-PATCH")
  2. Tükelda uued fixed_rule kirjed eraldi reegliteks
  3. Leia best_passage iga uue reegli jaoks
  4. Embeddi rule + passage (sync OpenAI)
  5. Arvuta cosine, kui < 0.70 → GPT-5-mini re-extract → double_fixed_rule
  6. Embeddi candidates, vali parim
  7. Lisa read olemasolevasse refix_results.xlsx-i (varundiga)

Idempotentne: säilitatud seisund `prolog_out/semantic_refix/_state_supplement/`
kausta, et saaks vajadusel etappe taasjooksutada.

Maksumus ~$0.30-0.50, aeg ~10-30 minutit.
"""

import json
import os
import pickle
import shutil
import time
from pathlib import Path

import numpy as np
import pandas as pd
from openai import OpenAI
from sklearn.metrics.pairwise import cosine_similarity as cos_sim

# Taaskasuta semantic_refix.py funktsioone
from semantic_refix import (
    split_rules, clean_rule, split_sentences, find_best_passage,
    length_penalized_cosine, embed_sync,
    COSINE_THRESHOLD, REFIX_CANDIDATES, REFIX_MODEL, EMBED_MODEL,
    EXCEL_PATH,
)

# ── Konfiguratsioon ──────────────────────────────────────────────────
OUTPUT_DIR = "prolog_out/semantic_refix"
EXISTING_REFIX_XLSX = f"{OUTPUT_DIR}/refix_results.xlsx"
STATE_DIR = f"{OUTPUT_DIR}/_state_supplement"
os.makedirs(STATE_DIR, exist_ok=True)

STATE_NEW_RECORDS = f"{STATE_DIR}/01_new_records.pkl"
STATE_EMBEDS = f"{STATE_DIR}/02_embeds.npz"
STATE_COSINE = f"{STATE_DIR}/03_cosine.pkl"
STATE_REFIX_RESULTS = f"{STATE_DIR}/04_refix.pkl"
STATE_REFIX_EMBEDS = f"{STATE_DIR}/05_refix_embeds.npz"

PATCH_TAG = "RETRO-PATCH"


# ── 1. Tuvasta uued reeglid ──────────────────────────────────────────
def find_new_records(force: bool = False) -> list:
    """Leia kõik (row_id, rule_index) paarid, mis lisandusid patchimisel.
    Need on read, kus fix_notes sisaldab 'RETRO-PATCH'."""
    if os.path.exists(STATE_NEW_RECORDS) and not force:
        with open(STATE_NEW_RECORDS, "rb") as f:
            records = pickle.load(f)
        print(f"[1] Cache'ist: {len(records)} uut reeglit")
        return records

    print(f"[1] Loen {EXCEL_PATH}...")
    df = pd.read_excel(EXCEL_PATH)

    patched = df[df["fix_notes"].astype(str).str.contains(PATCH_TAG, na=False)]
    print(f"    Patchitud read: {len(patched)}")

    records = []
    for row_id, row in patched.iterrows():
        fixed = row.get("fixed_rule")
        original = row.get("original")
        if pd.isna(fixed) or pd.isna(original):
            continue
        rules = split_rules(str(fixed))
        sentences = split_sentences(str(original))
        for ri, rule in enumerate(rules):
            passage = find_best_passage(rule["clean_rule"], sentences)
            if not passage:
                continue
            records.append({
                "row_id": int(row_id),
                "rule_index": ri,
                "fixed_rule": rule["original_rule"],
                "fixed_rule_cleaned": rule["clean_rule"],
                "best_passage": passage,
                "original_text": str(original),
            })

    with open(STATE_NEW_RECORDS, "wb") as f:
        pickle.dump(records, f)
    print(f"    Salvestatud: {len(records)} uut reeglit -> {STATE_NEW_RECORDS}")
    return records


# ── 2. Embed rules + passages ───────────────────────────────────────
def embed_new_records(records: list, force: bool = False) -> np.ndarray:
    """Embeddi sünkroonselt iga reegli ja passage'i. Tagastab massiivi
    kujul [N*2, 1536], kus paaridel on rule_emb / pass_emb järjekorras."""
    if os.path.exists(STATE_EMBEDS) and not force:
        data = np.load(STATE_EMBEDS)
        print(f"[2] Embeddings cache'ist: {data['embeddings'].shape}")
        return data["embeddings"]

    client = OpenAI()
    texts = []
    for rec in records:
        texts.append(rec["fixed_rule_cleaned"])
        texts.append(rec["best_passage"])

    print(f"[2] Embeddin {len(texts)} teksti (sync)...")
    t0 = time.time()
    embeds = embed_sync(client, texts)
    arr = np.array(
        [e if e is not None else [0.0] * 1536 for e in embeds],
        dtype=np.float32,
    )
    print(f"    Aeg: {time.time() - t0:.1f}s, kuju: {arr.shape}")

    np.savez_compressed(STATE_EMBEDS, embeddings=arr)
    return arr


# ── 3. Arvuta cosine ────────────────────────────────────────────────
def compute_cosine(records: list, embeds: np.ndarray, force: bool = False) -> tuple:
    """Arvuta cosine iga reegli + passage paari kohta. Tagastab
    (records koos cosine'iga, refix_indices). Modifitseerib records in-place."""
    if os.path.exists(STATE_COSINE) and not force:
        with open(STATE_COSINE, "rb") as f:
            state = pickle.load(f)
        print(f"[3] Cosine cache'ist: {len(state['records'])} reeglit, "
              f"{len(state['refix_indices'])} vajab refix'i")
        return state["records"], state["refix_indices"]

    print(f"[3] Arvutan cosine sarnasused...")
    refix_indices = []
    for i, rec in enumerate(records):
        r_emb = embeds[i * 2].reshape(1, -1)
        p_emb = embeds[i * 2 + 1].reshape(1, -1)
        raw = float(cos_sim(r_emb, p_emb)[0, 0])
        adj = length_penalized_cosine(raw, rec["fixed_rule_cleaned"], rec["best_passage"])
        rec["cosine_raw"] = round(raw, 4)
        rec["cosine_similarity"] = adj
        rec["rule_word_count"] = len(rec["fixed_rule_cleaned"].split())
        rec["passage_word_count"] = len(rec["best_passage"].split())
        if adj < COSINE_THRESHOLD:
            refix_indices.append(i)

    print(f"    cosine >= {COSINE_THRESHOLD}: {len(records) - len(refix_indices):,}")
    print(f"    cosine <  {COSINE_THRESHOLD}: {len(refix_indices):,} (vajavad refix'i)")

    with open(STATE_COSINE, "wb") as f:
        pickle.dump({"records": records, "refix_indices": refix_indices}, f)
    return records, refix_indices


# ── 4. GPT-5-mini re-extraction ─────────────────────────────────────
def run_refix(records: list, refix_indices: list, force: bool = False) -> dict:
    """Saada cosine < 0.70 reeglid GPT-5-mini'le re-extraktimiseks
    (sünkroonselt). Tagastab dict: rec_idx -> [(rule, passage), ...]."""
    if os.path.exists(STATE_REFIX_RESULTS) and not force:
        with open(STATE_REFIX_RESULTS, "rb") as f:
            refix_data = pickle.load(f)
        print(f"[4] Refix cache'ist: {len(refix_data)} reeglit")
        return refix_data

    if not refix_indices:
        print(f"[4] Ükski reegel ei vaja refix'i")
        with open(STATE_REFIX_RESULTS, "wb") as f:
            pickle.dump({}, f)
        return {}

    client = OpenAI()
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

    refix_data = {}
    print(f"[4] GPT-5-mini re-extract {len(refix_indices)} reeglile...")
    t0 = time.time()
    for n, rec_idx in enumerate(refix_indices, 1):
        rec = records[rec_idx]
        user_msg = (
            f"SOURCE PASSAGE:\n{rec['best_passage']}\n\n"
            f"EXISTING RULE (cosine similarity = {rec['cosine_similarity']:.3f}):\n"
            f"{rec['fixed_rule_cleaned']}\n\n"
            f"Produce ONE improved IF ... THEN ... ELSE rule for the source passage. "
            f"The rule must be SHORTER or equal length to the existing rule. "
            f"Capture only the core condition and action, nothing extra."
        )
        try:
            resp = client.chat.completions.create(
                model=REFIX_MODEL,
                messages=[
                    {"role": "system", "content": system_msg},
                    {"role": "user", "content": user_msg},
                ],
                max_completion_tokens=2000,
                reasoning_effort="low",
                n=REFIX_CANDIDATES,
            )
        except Exception as e:
            print(f"    [WARN] rec {rec_idx} ebaõnnestus: {e}")
            continue

        candidates = []
        sentences = split_sentences(rec["original_text"])
        for choice in resp.choices:
            text = choice.message.content
            if text and text.strip():
                cleaned = clean_rule(text.strip()) or text.strip()
                passage = find_best_passage(cleaned, sentences)
                if passage:
                    candidates.append((cleaned, passage))
        if candidates:
            refix_data[rec_idx] = candidates

        if n % 20 == 0 or n == len(refix_indices):
            print(f"    {n}/{len(refix_indices)} ({time.time() - t0:.0f}s)")

    print(f"    Refix valmis: {len(refix_data)}/{len(refix_indices)} õnnestus, "
          f"{time.time() - t0:.0f}s")

    with open(STATE_REFIX_RESULTS, "wb") as f:
        pickle.dump(refix_data, f)
    return refix_data


# ── 5. Embed candidate rules + cosine ───────────────────────────────
def embed_and_score_candidates(records: list, refix_data: dict,
                                pass_embeds: np.ndarray,
                                force: bool = False) -> None:
    """Embeddi kandidaadid, leia parim, kirjuta records-i."""
    if not refix_data:
        return

    if os.path.exists(STATE_REFIX_EMBEDS) and not force:
        data = np.load(STATE_REFIX_EMBEDS)
        cand_embs = data["embeddings"]
        flat_index = json.loads(data["flat_index"].item())
        print(f"[5] Refix embeddings cache'ist: {cand_embs.shape}")
    else:
        client = OpenAI()
        flat_rules = []
        flat_index = []  # (rec_idx, candidate_idx)
        for rec_idx, pairs in refix_data.items():
            for ci, (rule, _) in enumerate(pairs):
                flat_rules.append(rule)
                flat_index.append([rec_idx, ci])

        print(f"[5] Embeddin {len(flat_rules)} kandidaati...")
        embeds = embed_sync(client, flat_rules)
        cand_embs = np.array(
            [e if e is not None else [0.0] * 1536 for e in embeds],
            dtype=np.float32,
        )
        np.savez_compressed(STATE_REFIX_EMBEDS,
                            embeddings=cand_embs,
                            flat_index=np.array(json.dumps(flat_index)))

    # Skoorimine
    print(f"[5] Skoorin kandidaate...")
    scores = {}
    for fi, (rec_idx, ci) in enumerate(flat_index):
        rec = records[rec_idx]
        p_emb = pass_embeds[rec_idx * 2 + 1].reshape(1, -1)
        c_emb = cand_embs[fi].reshape(1, -1)
        raw = float(cos_sim(c_emb, p_emb)[0, 0])
        rule_text = refix_data[rec_idx][ci][0]
        adj = length_penalized_cosine(raw, rule_text, rec["best_passage"])
        scores.setdefault(rec_idx, []).append((adj, ci, raw))

    for rec_idx, sc in scores.items():
        best = max(sc, key=lambda x: x[0])
        adj, ci, raw = best
        rule, _ = refix_data[rec_idx][ci]
        rec = records[rec_idx]
        rec["double_fixed_rule"] = rule
        rec["double_best_passage"] = rec["best_passage"]
        rec["double_cosine_raw"] = round(raw, 4)
        rec["double_cosine_similarity"] = adj
        rec["double_rule_word_count"] = len(rule.split())
        rec["candidates_tested"] = len(sc)


# ── 6. Lisa olemasoleva refix_results.xlsx külge ────────────────────
def append_to_existing(records: list) -> str:
    """Loe olemasolev refix_results.xlsx, lisa uued read,
    salvesta varundiga."""
    if not os.path.exists(EXISTING_REFIX_XLSX):
        raise FileNotFoundError(f"Puudub: {EXISTING_REFIX_XLSX}")

    df_existing = pd.read_excel(EXISTING_REFIX_XLSX)
    print(f"[6] Olemasolev refix_results.xlsx: {len(df_existing)} rida")

    # Ehita uued read sama veergude komplektiga
    new_rows = []
    for rec in records:
        row = {
            "row_id": rec["row_id"],
            "rule_index": rec["rule_index"],
            "fixed_rule": rec["fixed_rule"],
            "fixed_rule_cleaned": rec["fixed_rule_cleaned"],
            "rule_word_count": rec.get("rule_word_count", 0),
            "best_passage": rec["best_passage"],
            "passage_word_count": rec.get("passage_word_count", 0),
            "cosine_raw": rec.get("cosine_raw"),
            "cosine_similarity": rec.get("cosine_similarity", 0),
            "double_fixed_rule": rec.get("double_fixed_rule", ""),
            "double_rule_word_count": rec.get("double_rule_word_count"),
            "double_best_passage": rec.get("double_best_passage", ""),
            "double_cosine_raw": rec.get("double_cosine_raw"),
            "double_cosine_similarity": rec.get("double_cosine_similarity"),
            "candidates_tested": rec.get("candidates_tested"),
        }
        old = row["cosine_similarity"]
        new = row["double_cosine_similarity"]
        if new is not None:
            row["improved"] = new > old
            row["delta"] = round(new - old, 4)
            old_wc = row["rule_word_count"]
            new_wc = row["double_rule_word_count"]
            row["shorter"] = new_wc < old_wc if old_wc and new_wc else None
        else:
            row["improved"] = None
            row["delta"] = None
            row["shorter"] = None
        new_rows.append(row)

    df_new = pd.DataFrame(new_rows)

    # Eemalda olemasolevatest võimalik duplikaat (kui skripti jooksutati varem)
    keys_new = set(zip(df_new["row_id"], df_new["rule_index"]))
    df_existing_clean = df_existing[~df_existing.apply(
        lambda r: (r["row_id"], r["rule_index"]) in keys_new, axis=1
    )]
    if len(df_existing_clean) < len(df_existing):
        n_removed = len(df_existing) - len(df_existing_clean)
        print(f"    Eemaldatud {n_removed} olemasolevat duplikaati")

    df_combined = pd.concat([df_existing_clean, df_new], ignore_index=True)
    df_combined = df_combined.sort_values(["row_id", "rule_index"]).reset_index(drop=True)

    # Varundus + salvestus
    ts = time.strftime("%Y%m%d_%H%M%S")
    backup = EXISTING_REFIX_XLSX.replace(".xlsx", f"_prebackup_{ts}.xlsx")
    shutil.copy2(EXISTING_REFIX_XLSX, backup)
    df_combined.to_excel(EXISTING_REFIX_XLSX, index=False, engine="openpyxl")
    print(f"    Varund: {backup}")
    print(f"    Salvestatud: {EXISTING_REFIX_XLSX} ({len(df_combined)} rida)")
    return EXISTING_REFIX_XLSX


# ── Main ────────────────────────────────────────────────────────────
def main():
    import sys
    force = "--force" in sys.argv

    print(">>> SUPPLEMENTAL REFIX <<<")
    records = find_new_records(force=force)
    if not records:
        print("Midagi pole töödelda")
        return

    embeds = embed_new_records(records, force=force)
    records, refix_indices = compute_cosine(records, embeds, force=force)
    refix_data = run_refix(records, refix_indices, force=force)
    embed_and_score_candidates(records, refix_data, embeds, force=force)
    append_to_existing(records)

    print(">>> VALMIS <<<")
    print(f"Statistika:")
    n_above = sum(1 for r in records if r.get("cosine_similarity", 0) >= COSINE_THRESHOLD)
    n_below = len(records) - n_above
    n_refix = sum(1 for r in records if r.get("double_cosine_similarity") is not None)
    print(f"  Reegleid kokku:     {len(records)}")
    print(f"  cosine >= {COSINE_THRESHOLD}:  {n_above}")
    print(f"  cosine <  {COSINE_THRESHOLD}:  {n_below}")
    print(f"  Refix'itud:         {n_refix}")


if __name__ == "__main__":
    main()