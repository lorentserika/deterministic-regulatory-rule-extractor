"""Create a stratified sample of current deterministic D0-D4 decisions."""

from __future__ import annotations

import argparse
import json
import random
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

import pandas as pd

from deterministic_rule_risk import assess_rule_risk


TARGETS = (
    "component_rendering",
    "restrictive_modifiers",
    "argument_roles",
    "coordination_operator",
    "entities",
    "quantifier_scope",
    "action_predicate",
    "condition_span",
    "condition",
    "action_span",
    "temporal_relations",
    "condition_operator",
    "agent",
    "normativity",
    "event_aspect",
    "modality",
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("rules.sqlite"))
    parser.add_argument(
        "--output", type=Path,
        default=Path("analysis/d0_d4_failure_sample_20260908.xlsx"),
    )
    parser.add_argument("--per-class", type=int, default=12)
    parser.add_argument("--seed", type=int, default=20260908)
    args = parser.parse_args()

    rng = random.Random(args.seed)
    samples: dict[str, list[dict]] = defaultdict(list)
    seen = Counter()
    decisions = Counter()
    failures = Counter()
    direction_patterns = Counter()
    method_decisions = Counter()
    method_failures = Counter()
    method_criteria = Counter()
    decision_patterns = Counter()
    structural_patterns = Counter()
    span_patterns = Counter()
    span_examples: dict[tuple[str, str, str, str, str], list[dict]] = defaultdict(list)
    bearer_patterns = Counter()
    bearer_examples: dict[tuple[str, str, str, str, str], list[dict]] = defaultdict(list)
    wordnet_profile_status = Counter()
    wordnet_profile_lemmas = Counter()
    wordnet_evidence_patterns = Counter()
    wordnet_evidence_lemmas = Counter()
    wordnet_evidence_examples: dict[tuple, list[dict]] = defaultdict(list)
    decision_examples: dict[tuple[str, str], list[dict]] = defaultdict(list)

    con = sqlite3.connect(str(args.db))
    con.row_factory = sqlite3.Row
    rows = con.execute(
        "SELECT id, method, source_sentence, rule_text, annotation, deontic "
        "FROM rules ORDER BY id"
    )
    for index, row in enumerate(rows, 1):
        deontic = json.loads(row["deontic"] or "{}")
        risk = assess_rule_risk(
            row["source_sentence"] or "", row["rule_text"] or "",
            deontic, row["annotation"], row["method"] or "",
        )
        comparison = risk.get("comparison") or {}
        acceptance = comparison.get("deterministic_acceptance") or {}
        comparison_failures = set(map(
            str, comparison.get("failures") or [],
        ))
        criterion_failures = set()
        criterion_unresolved = set()
        for criterion, detail in (acceptance.get("criteria") or {}).items():
            detail = detail or {}
            status = str(detail.get("status") or "review")
            evidence = detail.get("evidence") or []
            target = (
                criterion_failures if status == "fail"
                else criterion_unresolved if status == "review"
                else None
            )
            if target is not None:
                if evidence:
                    target.update(f"{criterion}:{item}" for item in evidence)
                else:
                    target.add(criterion)
        row_failures = criterion_failures
        row_unresolved = criterion_unresolved
        decision = str(acceptance.get("status") or "review")
        method = str(row["method"] or "")
        bearer = risk.get("source_signature", {}).get("norm_bearer", {})
        candidates = bearer.get("candidates") or []
        candidate = candidates[0] if candidates else {}
        source_signature = risk.get("source_signature", {})
        clause = source_signature.get("normative_clause") or {}
        selected_clause = clause.get("selected_clause") or {}
        anchor = selected_clause.get("anchor") or (
            (clause.get("anchors") or [{}])[0]
        )
        anchor_depth = int(anchor.get("depth") or 0)
        depth_class = "root" if anchor_depth == 0 else "embedded"
        cue = str(anchor.get("cue") or "unknown")
        bearer_status = str(
            source_signature.get("norm_bearer", {}).get("status")
            or "unresolved"
        )
        normativity_decision = str(
            source_signature.get("normativity", {}).get("decision")
            or "review"
        )
        for profile in source_signature.get(
                "action", {}).get("wordnet_profiles", []):
            profile_status = str(profile.get("status") or "insufficient")
            profile_lemma = str(profile.get("lemma") or "")
            wordnet_profile_status[(method, profile_status)] += 1
            wordnet_profile_lemmas[(method, profile_status, profile_lemma)] += 1
            evidence_key = (
                method, profile_status, bearer_status, depth_class, cue,
                normativity_decision, decision,
            )
            wordnet_evidence_patterns[evidence_key] += 1
            wordnet_evidence_lemmas[evidence_key + (profile_lemma,)] += 1
            if len(wordnet_evidence_examples[evidence_key]) < 3:
                wordnet_evidence_examples[evidence_key].append({
                    "method": method,
                    "profile_status": profile_status,
                    "bearer_status": bearer_status,
                    "depth_class": depth_class,
                    "cue": cue,
                    "normativity_decision": normativity_decision,
                    "d0_d4_decision": decision,
                    "rule_id": row["id"],
                    "predicate": profile_lemma,
                    "source_sentence": row["source_sentence"],
                    "rule_text": row["rule_text"],
                })
        bearer_key = (
            method,
            str(candidate.get("syntactic_role") or "none"),
            str(candidate.get("decision") or "none"),
            str(candidate.get("wordnet_policy") or "none"),
            "+".join(candidate.get("accepted_by") or []) or "none",
        )
        bearer_patterns[bearer_key] += 1
        if len(bearer_examples[bearer_key]) < 3:
            bearer_examples[bearer_key].append({
                "method": method,
                "syntactic_role": bearer_key[1],
                "decision": bearer_key[2],
                "wordnet_policy": bearer_key[3],
                "accepted_by": bearer_key[4],
                "rule_id": row["id"],
                "candidate_head": candidate.get("head") or "",
                "candidate_text": candidate.get("text") or "",
                "source_sentence": row["source_sentence"],
                "rule_text": row["rule_text"],
            })
        surface_relation = (
            "identity"
            if " ".join(str(row["source_sentence"] or "").casefold().split())
            == " ".join(str(row["rule_text"] or "").casefold().split())
            else "transformed"
        )
        for component in ("agent_span", "condition_span", "action_span"):
            detail = (comparison.get("fields") or {}).get(component) or {}
            status = str(detail.get("status") or "unresolved")
            expected = detail.get("source") or {}
            expected_kind = (
                "expected_empty"
                if isinstance(expected, dict) and not expected.get("allowed")
                else "expected_nonempty"
            )
            key = (method, component, status, expected_kind, surface_relation)
            span_patterns[key] += 1
            if status in {"too_wide", "too_narrow", "missing", "unresolved"} \
                    and len(span_examples[key]) < 3:
                span_examples[key].append({
                    "method": method,
                    "component": component,
                    "status": status,
                    "expected_kind": expected_kind,
                    "surface_relation": surface_relation,
                    "rule_id": row["id"],
                    "expected": json.dumps(expected, ensure_ascii=False),
                    "actual": json.dumps(detail.get("rule"), ensure_ascii=False),
                    "source_sentence": row["source_sentence"],
                    "rule_text": row["rule_text"],
                })
        decisions[decision] += 1
        decision_patterns[(
            method, decision, tuple(sorted(row_failures)),
            tuple(sorted(row_unresolved)),
        )] += 1
        metrics = risk.get("metrics") or {}
        shape = "+".join(filter(None, (
            "multi_sentence" if int(metrics.get("source_sentence_count") or 0) > 1 else "",
            "multi_modal" if int(metrics.get("source_modal_count") or 0) > 1 else "",
            "multi_action" if int(metrics.get("expected_action_predicate_count") or 0) > 1 else "",
            "conditional" if int(metrics.get("condition_clause_count") or 0) > 0 else "",
            "surface_identity" if surface_relation == "identity" else "transformed",
        )))
        structural_patterns[(method, decision, shape)] += 1
        method_decisions[(
            method, decision,
        )] += 1
        for criterion, detail in (acceptance.get("criteria") or {}).items():
            method_criteria[(
                str(row["method"] or ""), criterion,
                str((detail or {}).get("status") or "review"),
            )] += 1
        decision_key = (
            method, decision,
        )
        if len(decision_examples[decision_key]) < 3:
            decision_examples[decision_key].append({
                "method": decision_key[0],
                "decision": decision_key[1],
                "rule_id": row["id"],
                "criteria": json.dumps(
                    acceptance.get("criteria") or {}, ensure_ascii=False,
                ),
                "failures": ", ".join(sorted(row_failures)),
                "unresolved": ", ".join(sorted(map(
                    str, comparison.get("unresolved") or [],
                ))),
                "source_sentence": row["source_sentence"],
                "rule_text": row["rule_text"],
            })
        failures.update(comparison_failures)
        method_failures.update(
            (str(row["method"] or ""), failure)
            for failure in comparison_failures
        )
        fields = comparison.get("fields") or {}
        for target in TARGETS:
            if target not in comparison_failures:
                continue
            seen[target] += 1
            field = fields.get(target) or {}
            source_value = field.get("source")
            rule_value = field.get("rule")
            source_empty = source_value in (None, "", [], {})
            rule_empty = rule_value in (None, "", [], {})
            direction = (
                "empty_to_nonempty" if source_empty and not rule_empty else
                "nonempty_to_empty" if not source_empty and rule_empty else
                "both_nonempty" if not source_empty and not rule_empty else
                "both_empty"
            )
            same_surface = "same_surface" if (
                " ".join(str(row["source_sentence"] or "").casefold().split())
                == " ".join(str(row["rule_text"] or "").casefold().split())
            ) else "transformed"
            direction_patterns[(target, direction, same_surface)] += 1
            record = {
                "failure_class": target,
                "rule_id": row["id"],
                "method": row["method"],
                "acceptance": acceptance.get("status"),
                "risk_level": risk.get("risk_level"),
                "all_failures": ", ".join(sorted(row_failures)),
                "field_status": field.get("status"),
                "field_reason": field.get("reason"),
                "source_evidence": json.dumps(
                    field.get("source"), ensure_ascii=False,
                ),
                "rule_evidence": json.dumps(
                    field.get("rule"), ensure_ascii=False,
                ),
                "source_sentence": row["source_sentence"],
                "rule_text": row["rule_text"],
                "agent": (deontic.get("agent") or {}).get("text", ""),
                "condition": (deontic.get("condition") or {}).get("text", ""),
                "action": (deontic.get("action") or {}).get("text", ""),
                "modal_type": deontic.get("modal_type", ""),
                "human_diagnosis": "",
                "repair_layer": "",
                "repair_note": "",
            }
            bucket = samples[target]
            if len(bucket) < args.per_class:
                bucket.append(record)
            else:
                replace = rng.randrange(seen[target])
                if replace < args.per_class:
                    bucket[replace] = record
        if index % 1000 == 0:
            print(f"[d0-d4] {index}", flush=True)
    con.close()

    sample_rows = [item for target in TARGETS for item in samples[target]]
    summary_rows = []
    for target, count in failures.most_common():
        summary_rows.append({
            "failure_class": target,
            "count": count,
            "sampled": len(samples.get(target, [])),
        })
    for decision, count in sorted(decisions.items()):
        summary_rows.append({
            "failure_class": f"DECISION:{decision}",
            "count": count,
            "sampled": 0,
        })
    pattern_rows = [
        {
            "failure_class": target,
            "direction": direction,
            "surface_relation": surface,
            "count": count,
        }
        for (target, direction, surface), count
        in direction_patterns.most_common()
    ]
    method_rows = [
        {"method": method, "decision": decision, "count": count}
        for (method, decision), count in sorted(method_decisions.items())
    ]
    method_failure_rows = [
        {"method": method, "failure_class": failure, "count": count}
        for (method, failure), count in method_failures.most_common()
    ]
    method_criteria_rows = [
        {
            "method": method, "criterion": criterion,
            "status": status, "count": count,
        }
        for (method, criterion, status), count in sorted(method_criteria.items())
    ]
    decision_example_rows = [
        item for key in sorted(decision_examples)
        for item in decision_examples[key]
    ]
    decision_pattern_rows = [
        {
            "method": method,
            "decision": decision,
            "interpretation": (
                "deterministic checks found a contradiction"
                if decision == "rejected" else
                "one or more checks are unresolved; not an error label"
                if decision == "review" else
                "all implemented checks passed; not a gold label"
            ),
            "failures": ", ".join(failure_set),
            "unresolved": ", ".join(unresolved_set),
            "count": count,
        }
        for (method, decision, failure_set, unresolved_set), count
        in decision_patterns.most_common()
    ]
    structural_pattern_rows = [
        {
            "method": method,
            "decision": decision,
            "source_shape": shape,
            "count": count,
        }
        for (method, decision, shape), count
        in structural_patterns.most_common()
    ]
    span_pattern_rows = [
        {
            "method": method,
            "component": component,
            "status": status,
            "expected_kind": expected_kind,
            "surface_relation": surface_relation,
            "count": count,
        }
        for (method, component, status, expected_kind, surface_relation), count
        in span_patterns.most_common()
    ]
    span_example_rows = [
        item for key in sorted(span_examples) for item in span_examples[key]
    ]
    bearer_pattern_rows = [
        {
            "method": method,
            "syntactic_role": syntactic_role,
            "decision": decision,
            "wordnet_policy": wordnet_policy,
            "accepted_by": accepted_by,
            "count": count,
        }
        for (method, syntactic_role, decision, wordnet_policy, accepted_by), count
        in bearer_patterns.most_common()
    ]
    bearer_example_rows = [
        item for key in sorted(bearer_examples) for item in bearer_examples[key]
    ]
    wordnet_status_rows = [
        {"method": method, "status": status, "count": count}
        for (method, status), count in wordnet_profile_status.most_common()
    ]
    wordnet_lemma_rows = [
        {
            "method": method, "status": status,
            "lemma": lemma, "count": count,
        }
        for (method, status, lemma), count in wordnet_profile_lemmas.most_common()
    ]
    wordnet_evidence_rows = [
        {
            "method": method,
            "profile_status": profile_status,
            "bearer_status": bearer_status,
            "depth_class": depth_class,
            "cue": cue,
            "normativity_decision": normativity_decision,
            "d0_d4_decision": d0_d4_decision,
            "count": count,
        }
        for (
            method, profile_status, bearer_status, depth_class, cue,
            normativity_decision, d0_d4_decision,
        ), count in wordnet_evidence_patterns.most_common()
    ]
    wordnet_evidence_example_rows = [
        item for key in sorted(wordnet_evidence_examples)
        for item in wordnet_evidence_examples[key]
    ]
    wordnet_evidence_lemma_rows = [
        {
            "method": method,
            "profile_status": profile_status,
            "bearer_status": bearer_status,
            "depth_class": depth_class,
            "cue": cue,
            "normativity_decision": normativity_decision,
            "d0_d4_decision": d0_d4_decision,
            "lemma": lemma,
            "count": count,
        }
        for (
            method, profile_status, bearer_status, depth_class, cue,
            normativity_decision, d0_d4_decision, lemma,
        ), count in wordnet_evidence_lemmas.most_common()
    ]

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(args.output, engine="openpyxl") as writer:
        pd.DataFrame(summary_rows).to_excel(
            writer, sheet_name="summary", index=False,
        )
        pd.DataFrame(sample_rows).to_excel(
            writer, sheet_name="stratified_sample", index=False,
        )
        pd.DataFrame(pattern_rows).to_excel(
            writer, sheet_name="failure_directions", index=False,
        )
        pd.DataFrame(method_rows).to_excel(
            writer, sheet_name="method_decisions", index=False,
        )
        pd.DataFrame(method_failure_rows).to_excel(
            writer, sheet_name="method_failures", index=False,
        )
        pd.DataFrame(method_criteria_rows).to_excel(
            writer, sheet_name="method_criteria", index=False,
        )
        pd.DataFrame(decision_example_rows).to_excel(
            writer, sheet_name="decision_examples", index=False,
        )
        pd.DataFrame(decision_pattern_rows).to_excel(
            writer, sheet_name="decision_patterns", index=False,
        )
        pd.DataFrame(structural_pattern_rows).to_excel(
            writer, sheet_name="structural_patterns", index=False,
        )
        pd.DataFrame(span_pattern_rows).to_excel(
            writer, sheet_name="span_patterns", index=False,
        )
        pd.DataFrame(span_example_rows).to_excel(
            writer, sheet_name="span_examples", index=False,
        )
        pd.DataFrame(bearer_pattern_rows).to_excel(
            writer, sheet_name="bearer_patterns", index=False,
        )
        pd.DataFrame(bearer_example_rows).to_excel(
            writer, sheet_name="bearer_examples", index=False,
        )
        pd.DataFrame(wordnet_status_rows).to_excel(
            writer, sheet_name="wordnet_profile_status", index=False,
        )
        pd.DataFrame(wordnet_lemma_rows).to_excel(
            writer, sheet_name="wordnet_profile_lemmas", index=False,
        )
        pd.DataFrame(wordnet_evidence_rows).to_excel(
            writer, sheet_name="wordnet_evidence", index=False,
        )
        pd.DataFrame(wordnet_evidence_lemma_rows).to_excel(
            writer, sheet_name="wordnet_evidence_lemmas", index=False,
        )
        pd.DataFrame(wordnet_evidence_example_rows).to_excel(
            writer, sheet_name="wordnet_evidence_examples", index=False,
        )
    print(f"saved={args.output} sampled_rows={len(sample_rows)}")


if __name__ == "__main__":
    main()
