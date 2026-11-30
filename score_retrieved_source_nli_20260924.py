"""NLI follow-up on newly retrieved passages; diagnostics, never gold labels."""
from pathlib import Path
import pandas as pd
import torch
from transformers import pipeline

ROOT = Path(__file__).resolve().parent / "out_verify"
INPUT = ROOT / "source_support_flagged_true_fulltext_retrieval_20260924.xlsx"
OUTPUT = ROOT / "source_support_flagged_fulltext_nli_20260924.xlsx"
MODEL = r"C:\Users\User\.cache\huggingface\hub\models--facebook--bart-large-mnli\snapshots\d7645e127eaf1aefc7862fd59a17a5aa8558b8ce"


def main():
    data = pd.read_excel(INPUT, sheet_name="Flagged_445")
    assert len(data) == 445 and data.rule_id.is_unique
    pairs, positions = [], []
    for i, row in data.iterrows():
        for rank in (1, 2):
            passage = row[f"retrieved_{rank}"]
            if pd.notna(passage) and str(passage).strip():
                pairs.append({"text": str(passage)[:1600], "text_pair": str(row.llm_rule)[:1600]})
                positions.append((i, rank))
    clf = pipeline("text-classification", model=MODEL, tokenizer=MODEL,
                   top_k=None, truncation=True, max_length=512,
                   device=0 if torch.cuda.is_available() else -1)
    scores = clf(pairs, batch_size=2)
    assert len(scores) == len(positions)
    for (i, rank), row in zip(positions, scores):
        values = {str(x["label"]).lower(): float(x["score"]) for x in row}
        for label in ("entailment", "contradiction", "neutral"):
            data.loc[i, f"retrieved_{rank}_{label}"] = round(values.get(label, 0.0), 6)
    data["best_retrieved_rank"] = data[["retrieved_1_entailment", "retrieved_2_entailment"]].fillna(-1).values.argmax(axis=1) + 1
    data["best_retrieved_entailment"] = data[["retrieved_1_entailment", "retrieved_2_entailment"]].max(axis=1)
    data["retrieval_nli_evidence"] = data.best_retrieved_entailment.map(
        lambda x: "support_candidate" if x >= .70 else "possible_support_candidate" if x >= .45 else "unresolved")
    data["new_support_candidate_after_old_doubt"] = (
        data.original_nli_status.isin(["review", "possible_support", "contradiction"])
        & data.retrieval_nli_evidence.eq("support_candidate"))
    notes = pd.DataFrame([
        ("Model", "Frozen local facebook/bart-large-mnli, source window -> whole LLM rule."),
        ("Passages", "The first two non-overlapping retrieved windows from the row's canonical full source segment."),
        ("Interpretation", "NLI support_candidate is not a confirmed correct rule; low entailment is NOT a hallucination verdict."),
        ("Thresholds", ">=.70 support candidate; >=.45 possible support candidate; otherwise unresolved. Historical diagnostic cutoffs only."),
        ("Truncation", "Canonical full source text was recovered even for rows whose older Excel source cell was truncated."),
    ], columns=["item", "meaning"])
    with pd.ExcelWriter(OUTPUT, engine="openpyxl") as writer:
        data.to_excel(writer, sheet_name="Flagged_445", index=False)
        data.loc[data.new_support_candidate_after_old_doubt].to_excel(writer, sheet_name="Uus_toend_kahtlustele", index=False)
        notes.to_excel(writer, sheet_name="Selgitused", index=False)
        for sheet in writer.book:
            sheet.freeze_panes = "D2"
            sheet.auto_filter.ref = sheet.dimensions
    print(OUTPUT)
    print("pairs", len(pairs), "device", "cuda" if torch.cuda.is_available() else "cpu")
    print(data.retrieval_nli_evidence.value_counts().to_string())
    print("new support candidates after old doubt", int(data.new_support_candidate_after_old_doubt.sum()))


if __name__ == "__main__":
    main()
