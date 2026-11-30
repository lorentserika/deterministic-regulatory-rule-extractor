"""Add safety and original-judge-source checks to the completed 1809 audit.

The expensive model output is retained verbatim in raw_* columns. A newly
detected imperative/modality guard can only downgrade, never upgrade, a rule.
"""

from pathlib import Path

import pandas as pd

from pilot_graph_source_support_20260924 import split_rule
from source_support_joint_evidence_20260924 import guards


ROOT = Path(__file__).resolve().parent / "out_verify"
SOURCE = ROOT / "source_support_joint_evidence_all_20260924.xlsx"
CASCADE = ROOT / "cascade_deterministic_review.xlsx"
COMMENTS = ROOT / "source_support_llm_nli_comparison_20260924.xlsx"
OUTPUT = ROOT / "source_support_joint_evidence_review_ready_20260924.xlsx"


def normalize(value):
    return " ".join(str(value or "").casefold().split())


def main():
    rows = pd.read_excel(SOURCE, sheet_name="Koik")
    cascade = pd.read_excel(CASCADE, usecols=["rule_id", "allikas_ülevaatuseks"])
    comments = pd.read_excel(COMMENTS, sheet_name="Reeglid_1809", usecols=[
        "rule_id", "grok420nr_reason", "sonnet46_reason", "glm53flash_reason",
        "grok420nr_issues", "sonnet46_issues", "glm53flash_issues",
    ])
    rows = rows.merge(cascade, on="rule_id", validate="one_to_one")
    rows = rows.merge(comments, on="rule_id", validate="one_to_one")
    rows.rename(columns={"uhiskontroll": "raw_uhiskontroll", "guards": "raw_guards"}, inplace=True)
    adjusted, extra, in_old = [], [], []
    for row in rows.itertuples(index=False):
        parts = split_rule(row.llm_rule)
        new_guards = guards(parts, row.same_source_window) if isinstance(row.same_source_window, str) else ["no_evidence_window"]
        old_guards = [] if pd.isna(row.raw_guards) else str(row.raw_guards).split("; ")
        added = [g for g in new_guards if g not in old_guards]
        extra.append("; ".join(added))
        status = row.raw_uhiskontroll
        if added and status in {"tugev_kaetuse_kandidaat", "kaetuse_kontrolli_kandidaat"}:
            status = "lahendamata_uue_kaitse_tottu"
        adjusted.append(status)
        passage = normalize(row.same_source_window)
        excerpt = normalize(row.allikas_ülevaatuseks)
        in_old.append(bool(passage and passage in excerpt))
    rows["uhiskontroll_parandatud"] = adjusted
    rows["uued_kaitsed"] = extra
    rows["uus_tervikloik_LLMile_antud_allikas"] = in_old
    rows["allikaulatuse_erisus_vajab_kontrolli"] = (
        rows.llm_unsupported_votes.gt(0) & rows.uhiskontroll_parandatud.eq("tugev_kaetuse_kandidaat")
        & ~rows.uus_tervikloik_LLMile_antud_allikas
    )
    strong = rows.loc[rows.llm_unsupported_votes.gt(0) &
                      rows.uhiskontroll_parandatud.eq("tugev_kaetuse_kandidaat")].copy()
    follow = rows.loc[rows.llm_unsupported_votes.gt(0) &
                      rows.uhiskontroll_parandatud.eq("kaetuse_kontrolli_kandidaat")].copy()
    explanatory = pd.DataFrame([
        ("Scope", "1809 current rule IDs; original LLM source excerpt is displayed separately from newly retrieved full-canonical-segment evidence."),
        ("Source mismatch", "False only means the whole new window was not an exact substring of the old LLM source excerpt; it does not prove every relevant fact was absent there."),
        ("Imperative guard", "A bare imperative in THEN requires an imperative or obligation/recommendation signal in the same source window; otherwise the support candidate is downgraded."),
        ("Strong", "Still a strong candidate, not a logical proof or an automatic override of a judge. Inspect source relation and LLM reason."),
        ("Conflict", "NLI contradiction is a review candidate only; missing retrieval/low scores never prove unsupported content."),
        ("Provenance", "raw_uhiskontroll/raw_guards preserve the expensive model run; uhiskontroll_parandatud applies only an additional conservative guard."),
    ], columns=["item", "meaning"])
    with pd.ExcelWriter(OUTPUT, engine="openpyxl") as writer:
        strong.to_excel(writer, sheet_name="LLM_ja_tugev_konflikt", index=False)
        follow.to_excel(writer, sheet_name="LLM_ja_nork_konflikt", index=False)
        rows.to_excel(writer, sheet_name="Koik_1809", index=False)
        explanatory.to_excel(writer, sheet_name="Selgitused", index=False)
        for sheet in writer.book:
            sheet.freeze_panes = "D2"
            sheet.auto_filter.ref = sheet.dimensions
    print(OUTPUT)
    print("strong LLM conflicts", len(strong), "weaker", len(follow))
    print("downgraded", sum(rows.raw_uhiskontroll.ne(rows.uhiskontroll_parandatud)))
    print("new full window absent from old judge excerpt among strong", int(strong.allikaulatuse_erisus_vajab_kontrolli.sum()))
    print(strong[["rule_id", "llm_unsupported_votes", "uus_tervikloik_LLMile_antud_allikas"]].to_string(index=False))


if __name__ == "__main__":
    main()
