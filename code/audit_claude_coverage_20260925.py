"""Read-only audit of Claude's coverage results; produces separate audit tables.

No model inference, adjudication overwrites, or manuscript changes.
"""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re

import pandas as pd

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out_verify"


def issue_flag(series):
    return series.fillna("").map(
        lambda value: "hallucinated_content" in {x.strip() for x in str(value).split(";")})


def kappa(predicted, target):
    observed = predicted.eq(target).mean()
    expected = predicted.mean() * target.mean() + (1-predicted.mean()) * (1-target.mean())
    return float((observed-expected)/(1-expected)) if expected != 1 else None


def main():
    cascade = pd.read_excel(OUT / "llm_cascade_grok420nr_vs_sonnet46_vs_glm53flash_evidence_bold.xlsx")
    measures = pd.read_excel(OUT / "all_measures_1809_20260925.xlsx", sheet_name="Read_1809")
    human = pd.read_excel(OUT / "source_support_human_graph_comparison_40_20260924.xlsx", sheet_name="Koond_40")
    adjudicated = pd.read_excel(OUT / "grok_only_adjudication_20260925.xlsx", sheet_name="Otsustamiseks")
    high = pd.read_excel(OUT / "grok_only_adjudication_20260925.xlsx", sheet_name="NLI_vaidleb_Grokile")
    gold = pd.read_excel(OUT / "grok_only_adjudication_20260925.xlsx", sheet_name="Etalon_109")
    calibration = pd.read_excel(OUT / "nli_premise_granularity_20260925.xlsx", sheet_name="Read_75")
    assert len(cascade) == len(measures) == 1809
    assert cascade.rule_id.is_unique and measures.rule_id.is_unique
    prefixes = {"Grok": "grok420nr", "Sonnet": "sonnet46", "GLM": "glm53flash"}
    for name, prefix in prefixes.items():
        cascade[name+"_unsupported"] = issue_flag(cascade[prefix+"_issues"])
    joined = measures.merge(cascade, on="rule_id", validate="one_to_one", suffixes=("", "_cascade"))
    assert joined.llm_rule.eq(joined.judged_text).all()
    agreement = []
    for metric, threshold in [("faithfulness", .8), ("ifthen_min", .7),
                              ("action_nli", .7), ("bge_cosine", .8)]:
        valid = joined[metric].notna()
        for name, prefix in prefixes.items():
            predicted = joined.loc[valid, metric].ge(threshold)
            unsupported = joined.loc[valid, name+"_unsupported"]
            overall_ok = joined.loc[valid, prefix+"_verdict"].eq("ok")
            agreement.append({
                "metric": metric, "threshold": threshold, "judge": name,
                "n": int(valid.sum()),
                "kappa_overall_ok": kappa(predicted, overall_ok),
                "kappa_no_unsupported_flag": kappa(predicted, ~unsupported),
                "metric_support_and_judge_no_flag": int((predicted & ~unsupported).sum()),
                "metric_support_and_judge_flag": int((predicted & unsupported).sum()),
                "metric_no_support_and_judge_no_flag": int((~predicted & ~unsupported).sum()),
                "metric_no_support_and_judge_flag": int((~predicted & unsupported).sum()),
            })

    segments = {}
    with (ROOT / "out/segments.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            segments[row["segment_id"]] = row["text"]
    cases = {
        "DOC2026_01:C000642:R0015": "statute",
        "DOC2026_01:C000643:R0015": "six months",
        "DOC2026_01:C000665:R0048": "Subpart C",
    }
    evidence = []
    for rid, phrase in cases.items():
        row = cascade.loc[cascade.rule_id.eq(rid)].iloc[0]
        full = segments[row.segment_id]
        source = row.segment_text
        match = re.search(re.escape(phrase), full, re.I)
        assert match
        label = calibration.loc[calibration.rule_id.eq(rid)].iloc[0]
        evidence.append({
            "rule_id": rid, "rule": row.judged_text,
            "calibration_label": label.etalon,
            "saved_min_nli": label.salvestatud_min_nli,
            "searched_phrase": phrase,
            "phrase_present_in_canonical_source": True,
            "phrase_present_in_judge_xlsx_source": bool(re.search(re.escape(phrase), source, re.I)),
            "judge_source_chars": len(source), "canonical_source_chars": len(full),
            "judge_source_is_canonical_prefix": full.startswith(source),
            "canonical_char_offset": match.start(),
            "canonical_evidence": full[max(0, match.start()-220):match.end()+420],
            "interpretation": "Wrong negative for full-source coverage calibration; judge's actual truncated input omits this evidence.",
        })

    overlap = adjudicated.merge(human[["rule_id", "valimi_nr", "inimese_otsus",
                                      "katmata_osa_voi_markus", "hindamine"]],
                                 on="rule_id", validate="one_to_one")
    overlap["label_conflict"] = (overlap.claude_kaetus.str.casefold().eq("kaetud") !=
                                overlap.inimese_otsus.eq("kaetud"))
    gold_join = gold.merge(cascade, on="rule_id", validate="one_to_one")
    supported = gold_join.loc[gold_join.kuld.eq("KAETUD")].copy()
    flags = [name+"_unsupported" for name in prefixes]
    supported["all_three_unsupported"] = supported[flags].all(axis=1)
    hashes = {name: sha256((ROOT/name).read_bytes()).hexdigest()
              for name in ("out/segments.jsonl", "out_v1/segments.jsonl")}
    summary = [
        ("judged_rows", len(cascade)),
        ("xlsx_source_cells_at_32767", int(cascade.segment_text.str.len().eq(32767).sum())),
        ("canonical_sources_identical", len(set(hashes.values())) == 1),
        ("rules_with_ELSE_omitted_by_NLI_scripts", int(cascade.judged_text.str.contains(r"\bELSE\b", case=False, na=False).sum())),
        ("claude_adjudicated_rows", len(adjudicated)),
        ("claude_covered", int(adjudicated.claude_kaetus.eq("KAETUD").sum())),
        ("claude_uncovered", int(adjudicated.claude_kaetus.eq("EI OLE KAETUD").sum())),
        ("explicit_human_confirmations_in_high_NLI_sheet", int(high.inim_kaetus.notna().sum())),
        ("overlap_with_latest_human40", len(overlap)),
        ("conflicts_with_latest_human40", int(overlap.label_conflict.sum())),
        ("human_supported_among109", len(supported)),
        ("all_three_unsupported_among32_supported", int(supported.all_three_unsupported.sum())),
        ("wrong_fullsource_negative_examples_verified", len(evidence)),
    ]
    destination = OUT / "claude_coverage_audit_20260925.xlsx"
    with pd.ExcelWriter(destination, engine="openpyxl") as writer:
        pd.DataFrame(summary, columns=["check", "result"]).to_excel(writer, sheet_name="Audit", index=False)
        pd.DataFrame(agreement).to_excel(writer, sheet_name="Kappa_correct_target", index=False)
        pd.DataFrame(evidence).to_excel(writer, sheet_name="Three_wrong_negatives", index=False)
        overlap.to_excel(writer, sheet_name="Human_Claude_conflicts", index=False)
        supported[["rule_id", "kuld", "erika hinnang", *flags, "all_three_unsupported"]].to_excel(
            writer, sheet_name="32_supported_scope", index=False)
        pd.DataFrame(list(hashes.items()), columns=["file", "sha256"]).to_excel(writer, sheet_name="Source_hashes", index=False)
        for sheet in writer.book:
            sheet.freeze_panes = "B2"
            sheet.auto_filter.ref = sheet.dimensions
    print(destination)
    print(json.dumps(dict(summary), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
