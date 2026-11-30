"""Compute BGE passage matches for the current 1809-row audit sample.

Each rule is matched only against sentences from its own current source
segment, so the output retains the current DOC/C/R identifiers.
"""
from pathlib import Path
import re
import numpy as np
import pandas as pd
from sentence_transformers import SentenceTransformer

INPUT = Path("out_verify/cascade_deterministic_manual_review_semantic_20260923_215325.xlsx")
OUTPUT = Path("out_verify/current_1809_bge_passages_20260923.xlsx")
MODEL_NAME = r"C:\Users\User\.cache\huggingface\hub\models--BAAI--bge-large-en-v1.5\snapshots\d4aa6901d3a41ba39fb536a557fa166f842b0e09"


def split_sentences(text: str) -> list[str]:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if not text:
        return []
    # Keep short sentence-like units; source segments sometimes contain
    # headings separated by newlines, which are already normalized above.
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", text)
    return [p.strip() for p in parts if p.strip()]


def main() -> None:
    df = pd.read_excel(INPUT, sheet_name="Ülevaatus_1809")
    # Names are preserved by pandas even when the console cannot render UTF-8.
    rule_col = "llm_rule"
    # Excel was historically written with a legacy code page on this machine,
    # so the Estonian diacritics may appear as replacement characters.  The
    # stable positional/semantic fallback selects the source-segment column.
    segment_col = next(
        (c for c in df.columns
         if str(c).lower().startswith("l")
         and "segment" in str(c).lower()
         and "trunc" not in str(c).lower()),
        df.columns[6],
    )
    print(f"Using source column: {segment_col!r}")
    if rule_col not in df.columns:
        raise KeyError(f"Missing {rule_col}; columns: {list(df.columns)}")

    # The audit already contains the deterministic extractor's selected
    # evidence sentence.  Reusing that sentence gives a bounded, aligned
    # passage for every current ID and avoids re-embedding tens of thousands
    # of repeated segment sentences.
    source_sentence_col = df.columns[5]
    row_candidates = []
    candidates = []
    for value in df[source_sentence_col].fillna(""):
        # Some deterministic evidence cells contain the whole source page;
        # cap the passage at the model's useful context window.
        text = str(value).strip()[:2000]
        units = [text] if text else [""]
        row_candidates.append(units)
        candidates.extend(units)
    unique_candidates = list(dict.fromkeys(candidates))
    rules = [str(x).strip() if pd.notna(x) else "" for x in df[rule_col]]

    print(f"Rows: {len(df):,}; unique source units: {len(unique_candidates):,}")
    model = SentenceTransformer(MODEL_NAME)
    rule_emb = model.encode(rules, batch_size=64, normalize_embeddings=True,
                            show_progress_bar=True)
    pass_emb = model.encode(unique_candidates, batch_size=128, normalize_embeddings=True,
                            show_progress_bar=True)
    lookup = {s: i for i, s in enumerate(unique_candidates)}

    best_text, best_score, second_text, second_score, tested = [], [], [], [], []
    for i, units in enumerate(row_candidates):
        valid = [(u, lookup[u]) for u in units if u]
        if not valid or not rules[i]:
            best_text.append(""); best_score.append(None)
            second_text.append(""); second_score.append(None); tested.append(len(valid)); continue
        idx = np.array([j for _, j in valid], dtype=int)
        scores = pass_emb[idx] @ rule_emb[i]
        order = np.argsort(-scores)
        u0, s0 = valid[int(order[0])][0], float(scores[int(order[0])])
        best_text.append(u0); best_score.append(round(s0, 6))
        if len(order) > 1:
            u1, s1 = valid[int(order[1])][0], float(scores[int(order[1])])
            second_text.append(u1); second_score.append(round(s1, 6))
        else:
            second_text.append(""); second_score.append(None)
        tested.append(len(valid))

    out = pd.DataFrame({
        "rule_id": df["rule_id"],
        "segment_id": df["segment_id"],
        "llm_rule": df[rule_col],
        "source_segment": df[segment_col],
        "deterministic_source_sentence": df[source_sentence_col],
        "best_passage": best_text,
        "bge_cosine": best_score,
        "second_passage": second_text,
        "second_bge_cosine": second_score,
        "candidate_sentences": tested,
    })
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    out.to_excel(OUTPUT, index=False)
    print(f"Saved: {OUTPUT}")
    vals = pd.to_numeric(out["bge_cosine"], errors="coerce")
    print(f"Mean cosine: {vals.mean():.4f}; >=0.70: {(vals >= .70).sum():,}/{len(out):,}")


if __name__ == "__main__":
    main()
