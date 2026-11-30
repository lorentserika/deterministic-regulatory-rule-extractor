"""Joint, same-passage similarity/NLI/graph source-support audit.

Runs on the frozen 40-rule pilot or all 1809 current rule IDs. The three
signals are computed against the *same* canonical source window. A missing
match is unresolved, never automatically 'unsupported'. Human labels are read
only for a separate post-hoc validation sheet.
"""

import argparse
from collections import Counter
import json
import os
import re
from pathlib import Path

os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
os.environ["TRANSFORMERS_VERBOSITY"] = "error"

import numpy as np
import pandas as pd
import torch
from sentence_transformers import SentenceTransformer
from transformers import pipeline

from pilot_graph_source_support_20260924 import NLP, component_matches, split_rule
from retrieve_flagged_source_passages_20260924 import retrieve


ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out_verify"
SEGMENTS = ROOT / "out_v1/segments.jsonl"
RULES = OUT / "source_support_llm_nli_comparison_20260924.xlsx"
INDEX = OUT / "current_1809_nli_audit_translated_foreign_nli_final_20260924.xlsx"
PILOT = OUT / "source_support_human_graph_comparison_40_20260924.xlsx"
BGE_MODEL = r"C:\Users\User\.cache\huggingface\hub\models--BAAI--bge-large-en-v1.5\snapshots\d4aa6901d3a41ba39fb536a557fa166f842b0e09"
NLI_MODEL = r"C:\Users\User\.cache\huggingface\hub\models--facebook--bart-large-mnli\snapshots\d7645e127eaf1aefc7862fd59a17a5aa8558b8ce"
NUM = re.compile(r"\b\d+(?:,\d{3})*(?:\.\d+)?\b")
NEG = re.compile(r"\b(?:not|no|never|without|cannot|can't|mustn't|shouldn't)\b", re.I)
OBLIGATION = re.compile(r"\b(?:must|shall|required to|requires? .{0,35} to|has to|have to)\b", re.I)
RECOMMENDATION = re.compile(r"\bshould\b", re.I)
PERMISSION = re.compile(r"\b(?:may|allowed to|permitted to)\b", re.I)


def canonical_segments(ids):
    found = {}
    with SEGMENTS.open(encoding="utf-8") as handle:
        for line in handle:
            record = json.loads(line)
            if record["segment_id"] in ids:
                found[record["segment_id"]] = record["text"]
    if len(found) != len(ids):
        raise RuntimeError(f"Missing {len(ids)-len(found)} canonical source segments")
    return found


def modal_kind(text):
    if OBLIGATION.search(text):
        return "obligation"
    if RECOMMENDATION.search(text):
        return "recommendation"
    if PERMISSION.search(text):
        return "permission"
    return "none"


def bare_imperative(text):
    doc = NLP(str(text))
    first = next((token for token in doc if not token.is_punct), None)
    return bool(first and first.pos_ == "VERB" and first.tag_ == "VB")


def source_has_imperative(text):
    doc = NLP(str(text)[:1600])
    return any(token.dep_ == "ROOT" and token.pos_ == "VERB" and
               token.tag_ == "VB" and not any(
                   child.dep_ in {"nsubj", "nsubjpass"} for child in token.children)
               for token in doc)


def guards(parts, window):
    rule = " ".join(parts.values())
    missing_numbers = sorted(set(NUM.findall(rule)) - set(NUM.findall(window)))
    rule_negated = bool(NEG.search(rule))
    source_negated = bool(NEG.search(window))
    modality = modal_kind(parts["action"])
    source_modal = modal_kind(window)
    problems = []
    if missing_numbers:
        problems.append("rule_numbers_missing:" + ",".join(missing_numbers))
    if rule_negated and not source_negated:
        problems.append("rule_negation_missing")
    if modality != "none" and source_modal != modality:
        problems.append(f"modal_force_unverified:{modality}!={source_modal}")
    if bare_imperative(parts["action"]) and not (
            source_has_imperative(window) or source_modal in
            {"obligation", "recommendation"}):
        problems.append("imperative_force_unverified")
    # No 'source negated, rule positive' gate: a long window may contain
    # unrelated negative sentences. NLI and graph still cannot prove scope.
    return problems


def candidate_windows(rule, parts, segment):
    items = []
    for query in [rule, *[v for v in parts.values() if v]]:
        for window, score in retrieve(query, segment, count=2):
            if window not in items:
                items.append(window)
    return items[:8]


def load_rules(scope):
    rules = pd.read_excel(RULES, sheet_name="Reeglid_1809", usecols=[
        "rule_id", "llm_rule", "LLM_unsupported_votes",
        "grok420nr_hallucinated_content", "sonnet46_hallucinated_content",
        "glm53flash_hallucinated_content",
    ])
    idx = pd.read_excel(INDEX, usecols=["rule_id", "segment_id"])
    rules = rules.merge(idx, on="rule_id", validate="one_to_one")
    assert len(rules) == 1809 and rules.rule_id.is_unique
    human = pd.read_excel(PILOT, sheet_name="Koond_40", usecols=[
        "rule_id", "valimi_nr", "inimese_otsus", "hindamine",
    ])
    if scope == "sample":
        rules = rules.loc[rules.rule_id.isin(human.rule_id)]
    elif scope == "flagged":
        rules = rules.loc[rules.LLM_unsupported_votes.gt(0)]
    rules = rules.merge(human, on="rule_id", how="left", validate="one_to_one")
    return rules.reset_index(drop=True)


def run(scope, max_rows=None):
    rules = load_rules(scope)
    if max_rows:
        rules = rules.head(max_rows).copy()
    segments = canonical_segments(set(rules.segment_id))
    prepared = []
    unique_windows = {}
    for i, row in enumerate(rules.itertuples(index=False)):
        parts = split_rule(row.llm_rule)
        windows = candidate_windows(row.llm_rule, parts, segments[row.segment_id])
        prepared.append((parts, windows))
        for window in windows:
            unique_windows.setdefault(window, len(unique_windows))
        if (i + 1) % 200 == 0:
            print(f"retrieval {i+1}/{len(rules)}", flush=True)
    print(f"rules={len(rules)}; unique source windows={len(unique_windows)}", flush=True)

    bge = SentenceTransformer(BGE_MODEL, device="cuda" if torch.cuda.is_available() else "cpu")
    rule_embeddings = bge.encode(rules.llm_rule.fillna("").tolist(), batch_size=32,
                                 normalize_embeddings=True, show_progress_bar=False)
    windows_list = list(unique_windows)
    window_embeddings = bge.encode(windows_list, batch_size=32,
                                   normalize_embeddings=True, show_progress_bar=False)
    del bge
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    print("BGE similarity complete", flush=True)

    selected = []
    nli_pairs = []
    nli_keys = []
    for i, (parts, windows) in enumerate(prepared):
        scores = [(float(window_embeddings[unique_windows[w]] @ rule_embeddings[i]), w)
                  for w in windows]
        # Top semantic windows plus first retrieved window for each component;
        # NLI still evaluates all claims against each selected *same* window.
        top = [w for _, w in sorted(scores, reverse=True)[:3]]
        anchors = windows[:min(len(windows), 3)]
        chosen = list(dict.fromkeys([*top, *anchors]))[:6]
        lookup = dict((w, score) for score, w in scores)
        selected.append([(w, lookup[w]) for w in chosen])
        for j, (window, _) in enumerate(selected[-1]):
            for part, claim in parts.items():
                if claim:
                    nli_pairs.append({"text": window[:1600], "text_pair": claim[:1000]})
                    nli_keys.append((i, j, part))
    del window_embeddings, rule_embeddings
    print(f"same-window NLI pairs={len(nli_pairs)}", flush=True)

    clf = pipeline("text-classification", model=NLI_MODEL, tokenizer=NLI_MODEL,
                   top_k=None, truncation=True, max_length=512,
                   device=0 if torch.cuda.is_available() else -1)
    scores = {}
    for start in range(0, len(nli_pairs), 128):
        chunk = clf(nli_pairs[start:start+128], batch_size=4)
        for key, labels in zip(nli_keys[start:start+128], chunk):
            found = {str(x["label"]).lower(): float(x["score"]) for x in labels}
            scores[key] = (found.get("entailment", 0), found.get("contradiction", 0))
        if (start + 128) % 1024 < 128:
            print(f"NLI {min(start+128,len(nli_pairs))}/{len(nli_pairs)}", flush=True)
    del clf
    if torch.cuda.is_available():
        torch.cuda.empty_cache()

    output = []
    for i, row in enumerate(rules.itertuples(index=False)):
        parts, _ = prepared[i]
        needed = [part for part, claim in parts.items() if claim]
        candidates = []
        for j, (window, similarity) in enumerate(selected[i]):
            part_scores = {part: scores[(i, j, part)][0] for part in needed}
            contradictions = {part: scores[(i, j, part)][1] for part in needed}
            min_entailment = min(part_scores.values()) if part_scores else 0
            problems = guards(parts, window)
            graph = {part: component_matches(parts[part], [window]) for part in needed}
            graph_all = all(v["status"] == "all_events_matched" for v in graph.values())
            graph_anchor = any(v["status"] == "all_events_matched" for v in graph.values())
            # Both source-to-rule NLI and a role-preserving exact graph check
            # are required. Similarity is a weak retrieval floor, not proof.
            strong = (similarity >= .65 and min_entailment >= .80 and graph_all
                      and not problems)
            corroborated = (similarity >= .60 and min_entailment >= .80 and
                            graph_anchor and not problems)
            candidates.append({
                "window": window, "bge": similarity, "scores": part_scores,
                "contradictions": contradictions, "min_entailment": min_entailment,
                "graph": graph, "graph_all": graph_all, "graph_anchor": graph_anchor,
                "guards": problems, "strong": strong, "corroborated": corroborated,
            })
        best = max(candidates, key=lambda c: (c["strong"], c["corroborated"],
                                            c["min_entailment"], c["bge"])) if candidates else None
        if not best:
            verdict = "lahendamata"
        elif best["strong"]:
            verdict = "tugev_kaetuse_kandidaat"
        elif best["corroborated"]:
            verdict = "kaetuse_kontrolli_kandidaat"
        else:
            verdict = "lahendamata"
        item = {
            "rule_id": row.rule_id, "segment_id": row.segment_id,
            "valimi_nr": row.valimi_nr, "inimese_otsus": row.inimese_otsus,
            "hindamise_viis": row.hindamine, "llm_rule": row.llm_rule,
            "llm_unsupported_votes": row.LLM_unsupported_votes,
            "grok_unsupported": row.grok420nr_hallucinated_content,
            "sonnet_unsupported": row.sonnet46_hallucinated_content,
            "glm_unsupported": row.glm53flash_hallucinated_content,
            "uhiskontroll": verdict,
            "nli_vastuolu_kandidaat": any(
                max(c["contradictions"].values(), default=0) >= .90
                and c["bge"] >= .65 and c["graph_anchor"] for c in candidates
            ),
            "tested_source_windows": len(candidates),
            "best_bge_cosine": round(best["bge"], 6) if best else None,
            "min_component_nli": round(best["min_entailment"], 6) if best else None,
            "condition_nli": round(best["scores"].get("condition", 0), 6) if best else None,
            "action_nli": round(best["scores"].get("action", 0), 6) if best else None,
            "else_nli": round(best["scores"].get("else", 0), 6) if best else None,
            "graph_all_components": best["graph_all"] if best else None,
            "graph_anchor": best["graph_anchor"] if best else None,
            "guards": "; ".join(best["guards"]) if best else "no_evidence_window",
            "same_source_window": best["window"] if best else "",
        }
        for part in ("condition", "action", "else"):
            result = best["graph"].get(part) if best else None
            item[part+"_graph_status"] = result["status"] if result else "not_applicable"
            item[part+"_graph_evidence"] = " || ".join(
                m["source_sentence"] for m in result["matches"]) if result else ""
        output.append(item)
        if (i + 1) % 200 == 0:
            print(f"graph and guards {i+1}/{len(rules)}", flush=True)

    result = pd.DataFrame(output)
    path = OUT / f"source_support_joint_evidence_{scope}_20260924.xlsx"
    if max_rows:
        path = OUT / f"source_support_joint_evidence_{scope}_{max_rows}_smoke_20260924.xlsx"
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        result.to_excel(writer, sheet_name="Koik", index=False)
        if result.inimese_otsus.notna().any():
            pd.crosstab(result.inimese_otsus, result.uhiskontroll).to_excel(
                writer, sheet_name="Inimvalimi_vordlus")
        pd.DataFrame([
            ("Purpose", "All three signals refer to one canonical source window per rule, not disconnected snippets."),
            ("Strong", "BGE >=.65 AND every IF/THEN/ELSE component NLI >=.80 AND exact role-preserving graph match for each component AND no numeric/negation/modal guard."),
            ("Corroborated", "BGE >=.60 AND all component NLI >=.80 AND at least one exact graph anchor AND no guard; human review still needed."),
            ("Conflict", "NLI contradiction >=.90 plus similarity and graph anchor is only a review candidate; it is never an automatic unsupported verdict."),
            ("Limit", "High scores are not logical proof. Graphs do not establish IF->THEN relation; source coverage may be elsewhere in a long segment."),
            ("Gold", "Human judgments and LLM labels are read-only and never used in the decision logic."),
            ("Reproduction", "Frozen 2026-09-24 BGE and BART local models; candidate windows from canonical segments.jsonl; same-window scoring."),
        ], columns=["item", "meaning"]).to_excel(writer, sheet_name="Selgitused", index=False)
        for sheet in writer.book:
            sheet.freeze_panes = "D2"
            sheet.auto_filter.ref = sheet.dimensions
        writer.book["Koik"].column_dimensions["Y"].width = 100
    print(path, flush=True)
    print(Counter(result.uhiskontroll), flush=True)
    if result.inimese_otsus.notna().any():
        print(pd.crosstab(result.inimese_otsus, result.uhiskontroll), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--scope", choices=["sample", "flagged", "all"], default="sample")
    parser.add_argument("--max-rows", type=int)
    args = parser.parse_args()
    run(args.scope, args.max_rows)
