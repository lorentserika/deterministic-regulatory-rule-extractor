"""Retrieve local source evidence for the 445 LLM unsupported-content flags.

Retrieval and NLI are diagnostic, not a confirmed hallucination verdict. An
Excel-truncated source segment is explicitly marked as incomplete coverage.
"""
from pathlib import Path
import json
import re

import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer

ROOT = Path(__file__).resolve().parent / "out_verify"
INPUT = ROOT / "current_1809_nli_audit_translated_foreign_nli_final_20260924.xlsx"
FLAGS = ROOT / "source_support_llm_nli_comparison_20260924.xlsx"
OUT = ROOT / "source_support_flagged_true_fulltext_retrieval_20260924.xlsx"
FULL_SEGMENTS = Path(__file__).resolve().parent / "out_v1/segments.jsonl"


def windows(segment):
    text = str(segment or "").replace("\r", "\n")
    rough = [s.strip() for s in re.split(r"(?<=[.!?;])\s+(?=[A-Z0-9(/])|\n+", text) if s.strip()]
    units = []
    for unit in rough:
        if len(unit) <= 1400:
            units.append(unit)
        else:
            units.extend(unit[i:i+1200] for i in range(0, len(unit), 1000))
    if not units:
        return []
    candidates = units + [" ".join(units[i:i+2]) for i in range(len(units)-1)]
    return list(dict.fromkeys(s[:1600] for s in candidates if len(s) >= 25))


def retrieve(rule, segment, count=3):
    candidates = windows(segment)
    if not candidates:
        return []
    # Full source segments can be hundreds of thousands of characters; retain
    # high-overlap local windows before the more expensive character TF-IDF.
    rule_terms = set(re.findall(r"[a-z]{3,}", str(rule).lower()))
    rule_numbers = set(re.findall(r"\b\d+(?:,\d{3})*(?:\.\d+)?\b", str(rule)))
    def number_overlap(s):
        present = set(re.findall(r"\b\d+(?:,\d{3})*(?:\.\d+)?\b", s))
        return len(rule_numbers & present)
    ranked = sorted(candidates, key=lambda s: len(rule_terms & set(re.findall(r"[a-z]{3,}", s.lower())))
                    + 5 * number_overlap(s), reverse=True)
    candidates = ranked[:100]
    vectorizer = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5),
                                 strip_accents="unicode", lowercase=True,
                                 sublinear_tf=True, min_df=1)
    matrix = vectorizer.fit_transform([str(rule), *candidates])
    scores = (matrix[1:] @ matrix[0].T).toarray().ravel()
    if rule_numbers:
        scores = scores + np.array([.35 * number_overlap(s) / len(rule_numbers) for s in candidates])
    order = np.argsort(-scores)
    chosen = []
    for i in order:
        passage = candidates[int(i)]
        # Adjacent one- and two-sentence windows often overlap heavily.
        if any(passage in old or old in passage for old, _ in chosen):
            continue
        chosen.append((passage, round(float(scores[int(i)]), 4)))
        if len(chosen) == count:
            break
    return chosen


def main():
    source = pd.read_excel(INPUT)
    llm = pd.read_excel(FLAGS, sheet_name="Reeglid_1809")
    cols = [c for c in llm if c.endswith("_hallucinated_content")]
    assert len(source) == 1809 and source.rule_id.is_unique
    source = source.merge(llm[["rule_id", *cols]], on="rule_id", validate="one_to_one")
    selected = source.loc[source[cols].fillna(False).astype(bool).any(axis=1)]
    assert len(selected) == 445
    needed = set(selected.segment_id)
    full_segments = {}
    with FULL_SEGMENTS.open(encoding="utf-8") as handle:
        for line in handle:
            record = json.loads(line)
            if record["segment_id"] in needed:
                full_segments[record["segment_id"]] = record["text"]
    assert len(full_segments) == len(needed), "Missing canonical segment text"
    rows = []
    for row in selected.itertuples(index=False):
        r = row._asdict()
        full_text = full_segments[r["segment_id"]]
        found = retrieve(r["llm_rule"], full_text)
        item = {"rule_id": r["rule_id"], "segment_id": r["segment_id"],
                "llm_rule": r["llm_rule"], "original_best_passage": r["best_passage"],
                "original_nli_status": r["nli_status"],
                "source_excel_truncated": len(str(r["source_segment"] or "")) >= 32767,
                "canonical_full_source_available": True,
                "canonical_source_length": len(full_text),
                "llm_unsupported_votes": sum(pd.notna(r[c]) and bool(r[c]) for c in cols)}
        item.update({c: r[c] for c in cols})
        for i in range(3):
            item[f"retrieved_{i+1}"] = found[i][0] if i < len(found) else ""
            item[f"retrieval_similarity_{i+1}"] = found[i][1] if i < len(found) else np.nan
        rows.append(item)
    result = pd.DataFrame(rows)
    notes = pd.DataFrame([
        ("Scope", "445 of the frozen 1809 judged rules, flagged hallucinated_content by >=1 LLM."),
        ("Retrieval", "Top non-overlapping source windows from canonical out_v1/segments.jsonl; token-overlap shortlist then character 3–5-gram TF-IDF."),
        ("Status", "Retrieval similarity is not source support, contradiction or hallucination likelihood."),
        ("Truncation", "Excel source_segment has a 32,767-character limit, but all 445 canonical full segment texts were recovered. The legacy truncated flag is retained for audit."),
        ("Original passage", "Kept alongside retrieval to show when the previous selected passage missed relevant material."),
    ], columns=["item", "meaning"])
    with pd.ExcelWriter(OUT, engine="openpyxl") as writer:
        result.to_excel(writer, sheet_name="Flagged_445", index=False)
        notes.to_excel(writer, sheet_name="Selgitused", index=False)
        for sheet in writer.book:
            sheet.freeze_panes = "D2"
            sheet.auto_filter.ref = sheet.dimensions
    print(OUT)
    print("rows", len(result), "legacy truncated", int(result.source_excel_truncated.sum()),
          "full recovered", int(result.canonical_full_source_available.sum()))
    print("original NLI", result.original_nli_status.value_counts().to_dict())


if __name__ == "__main__":
    main()
