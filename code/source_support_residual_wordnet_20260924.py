"""Auditable lexical/paraphrase follow-up for source support, not rule validity.

The output is evidence for manual review. WordNet matches, missing words and NLI
scores are never converted into a confirmed hallucination verdict.
"""
from functools import lru_cache
from pathlib import Path
import re

from nltk.corpus import wordnet as wn
import pandas as pd
import spacy


ROOT = Path(__file__).resolve().parent
INPUT = ROOT / "out_verify/current_1809_nli_audit_translated_foreign_nli_final_20260924.xlsx"
COMPARISON = ROOT / "out_verify/source_support_llm_nli_comparison_20260924.xlsx"
SAMPLE = ROOT / "out_verify/current_1809_nli_validation_sample_20260924.xlsx"
OUTPUT = ROOT / "out_verify/source_support_residual_wordnet_pos_20260924.xlsx"
NLP = spacy.load("en_core_web_sm", disable=["ner"])

WORD = re.compile(r"[A-Za-z]+(?:[-'][A-Za-z]+)*")
SENTENCE = re.compile(r"(?<=[.!?])\s+|[\r\n]+")
STOP = set("a an the and or if then else of to in on for from with by as at is are be been being was were this that these those it its their our your you we they he she them his her about into during after before through under over between which who whom whose where when how what there here also more most such than due per each other".split())
PROTECTED = set("not no never without must shall may should can cannot can't required require needs need only all any none every each at least at most except unless".split())


def words(text):
    return [w.lower() for w in WORD.findall(str(text or ""))]


@lru_cache(maxsize=30000)
def content(text):
    return tuple((t.lemma_.lower(), t.pos_) for t in NLP(str(text or ""))
                 if t.is_alpha and t.lower_ not in STOP and t.lower_ not in PROTECTED
                 and len(t.text) > 2)


@lru_cache(maxsize=30000)
def phrase_tokens(text):
    return tuple(t.lemma_.lower() for t in NLP(str(text or "")) if t.is_alpha)


def shared_ngrams(component, window, maximum=5):
    """Return maximal exact lemma phrases; WordNet never fabricates a phrase hit."""
    rule, source = phrase_tokens(component), phrase_tokens(window)
    if len(rule) < 2 or len(source) < 2:
        return []
    source_grams = {n: {source[j:j+n] for j in range(len(source) - n + 1)}
                    for n in range(2, min(maximum, len(source)) + 1)}
    hits, used = [], set()
    for n in range(min(maximum, len(rule), len(source)), 1, -1):
        for i in range(len(rule) - n + 1):
            if any(j in used for j in range(i, i+n)):
                continue
            gram = rule[i:i+n]
            if gram in source_grams[n] and any(w not in STOP for w in gram):
                hits.append(" ".join(gram))
                used.update(range(i, i+n))
    return hits


@lru_cache(maxsize=50000)
def synonyms(word, part_of_speech):
    # Multiple senses are deliberately retained only as *candidate* evidence.
    positions = {"NOUN": (wn.NOUN,), "VERB": (wn.VERB,),
                 "ADJ": (wn.ADJ, wn.ADJ_SAT), "ADV": (wn.ADV,)}.get(part_of_speech, ())
    return frozenset(name.lower() for pos in positions for syn in wn.synsets(word, pos=pos)
                     for item in syn.lemmas() for name in [item.name()]
                     if "_" not in name and "-" not in name)


def split_rule(rule):
    match = re.match(r"^\s*IF\s+(.*?)\s+THEN\s+(.*)$", str(rule), re.I | re.S)
    if not match:
        return {"condition": "", "action": str(rule), "else": ""}
    action = re.split(r"\s+ELSE\s+", match.group(2), maxsplit=1, flags=re.I)
    return {"condition": match.group(1), "action": action[0],
            "else": action[1] if len(action) > 1 else ""}


def windows(passage):
    sentences = [s.strip() for s in SENTENCE.split(str(passage or "")) if s.strip()]
    if not sentences:
        return [""]
    # Two adjacent sentences preserve local cross-sentence evidence.
    result = sentences + [" ".join(sentences[i:i + 2]) for i in range(len(sentences) - 1)]
    return list(dict.fromkeys(result))


def align(component, window):
    requested = content(component)
    available = set(content(window))
    exact, paraphrase, missing = [], [], []
    for term, pos in requested:
        if (term, pos) in available:
            exact.append(term)
        else:
            candidate = sorted(synonyms(term, pos) & {w for w, source_pos in available if source_pos == pos})
            if candidate:
                paraphrase.append(f"{term} -> {candidate[0]}")
            else:
                missing.append(term)
    # Operators are not treated as synonyms. A missing operator is a review cue,
    # not a contradiction verdict: e.g. "avoid" can express a prohibition.
    requested_ops = sorted(set(words(component)) & PROTECTED)
    present_ops = sorted(set(words(window)) & PROTECTED)
    absent_ops = sorted(set(requested_ops) - set(present_ops))
    lexical_fraction = (len(exact) + .5 * len(paraphrase)) / max(1, len(requested))
    ngrams = shared_ngrams(component, window)
    return {"exact": exact, "paraphrase": paraphrase, "missing": missing,
            "rule_operators": requested_ops, "source_operators": present_ops,
            "operator_absent": absent_ops, "shared_ngrams": ngrams,
            "score": lexical_fraction}


def best_alignment(component, passage):
    if not component.strip():
        return {"window": "", "exact": [], "paraphrase": [], "missing": [],
                "rule_operators": [], "source_operators": [], "operator_absent": [],
                "shared_ngrams": [], "score": 1.0, "evidence_class": "not_applicable"}
    alternatives = [(align(component, w), w) for w in windows(passage)]
    match, window = max(alternatives, key=lambda pair: (pair[0]["score"],
                         sum(len(g.split()) for g in pair[0]["shared_ngrams"]),
                         len(pair[0]["exact"]), -len(pair[1])))
    if match["missing"] or match["operator_absent"]:
        status = "unresolved_review"
    elif match["paraphrase"]:
        status = "wordnet_paraphrase_candidate"
    else:
        status = "exact_lexical_candidate"
    return {"window": window, **match, "evidence_class": status}


def main():
    data = pd.read_excel(INPUT)
    assert len(data) == 1809 and data.rule_id.is_unique
    flags = pd.read_excel(COMPARISON, sheet_name="Reeglid_1809")
    flag_cols = [c for c in flags if c.endswith("_hallucinated_content")]
    data = data.merge(flags[["rule_id", *flag_cols]], on="rule_id", validate="one_to_one")
    sample = pd.read_excel(SAMPLE, sheet_name="Valim_60")
    data = data.merge(sample[["rule_id", "manual_validation", "uus"]], on="rule_id",
                      how="left", validate="one_to_one")
    output = []
    for row in data.itertuples(index=False):
        record = row._asdict()
        passage = record["translated_best_passage"] if pd.notna(record["translated_best_passage"]) else record["best_passage"]
        rule = record["llm_rule"]
        parts = split_rule(rule)
        item = {"rule_id": record["rule_id"], "segment_id": record["segment_id"],
                "llm_rule": rule, "passage_used": passage,
                "passage_origin": "translated" if pd.notna(record["translated_best_passage"]) else "original",
                "nli_status": record["translated_nli_status"] if pd.notna(record["translated_nli_status"]) else record["nli_status"],
                "human_manual_validation": record["manual_validation"], "human_uus": record["uus"]}
        for col in flag_cols:
            item[col] = record[col]
        statuses = []
        for name, component in parts.items():
            matched = best_alignment(component, passage)
            item[f"{name}_rule_text"] = component
            item[f"{name}_source_window"] = matched["window"]
            for key in ("shared_ngrams", "exact", "paraphrase", "missing", "rule_operators", "source_operators", "operator_absent"):
                item[f"{name}_{key}"] = "; ".join(matched[key])
            item[f"{name}_lexical_score"] = round(matched["score"], 3)
            item[f"{name}_evidence_class"] = matched["evidence_class"]
            if matched["evidence_class"] != "not_applicable":
                statuses.append(matched["evidence_class"])
        item["overall_evidence_class"] = ("unresolved_review" if "unresolved_review" in statuses else
                                          "wordnet_paraphrase_candidate" if "wordnet_paraphrase_candidate" in statuses else
                                          "exact_lexical_candidate")
        item["interpretation"] = "Lexical evidence only. No class is a confirmed source-support or hallucination verdict."
        output.append(item)
    result = pd.DataFrame(output)
    result["llm_unsupported_votes"] = result[flag_cols].fillna(False).astype(bool).sum(axis=1)
    # This small sheet tests whether a lexical paraphrase explains an NLI doubt.
    # It is a review queue, not an estimate of error prevalence.
    priority = result.loc[
        result.overall_evidence_class.eq("wordnet_paraphrase_candidate")
        & result.nli_status.isin(["review", "contradiction", "possible_support"])
    ].copy()
    phrase_rows = []
    for row in priority.to_dict("records"):
        for component in ("condition", "action", "else"):
            if row[f"{component}_paraphrase"]:
                phrase_rows.append({"rule_id": row["rule_id"], "component": component,
                                    "rule_phrase": row[f"{component}_rule_text"],
                                    "source_phrase_window": row[f"{component}_source_window"],
                                    "shared_ngrams": row[f"{component}_shared_ngrams"],
                                    "wordnet_clue_only": row[f"{component}_paraphrase"],
                                    "whole_rule_nli_status": row["nli_status"],
                                    "llm_unsupported_votes": row["llm_unsupported_votes"],
                                    "human_verdict": ""})
    summary = (result.groupby(["nli_status", "overall_evidence_class"], dropna=False)
               .agg(rows=("rule_id", "size"), llm_flagged=("llm_unsupported_votes", lambda x: int((x > 0).sum())))
               .reset_index())
    notes = pd.DataFrame([
        ("Metric", "Content unsupported by source only; not whether a rule should have been extracted."),
        ("Residual", "Unmatched rule content words after exact local alignment; the source text is not literally deleted."),
        ("WordNet", "Part-of-speech-compatible single-word synonyms yield candidate evidence only; no hypernym is accepted as support."),
        ("Phrase pairs", "Fraasid_kontrollida displays complete rule components with their local source windows; WordNet clues are secondary."),
        ("N-grams", "Shared 2-to-5-token lemmatized phrases anchor a rule component to its source window; they do not prove entailment."),
        ("Context", "Each IF, THEN and ELSE component is aligned to its best one- or two-sentence window in the existing best passage."),
        ("Operators", "Negation, modality and quantifier words are reported separately; absence is a review cue, not a verdict."),
        ("Limit", "Wrong passage selection, syntax, roles, domain senses and compositional paraphrases remain unresolved. The whole-rule NLI label is not a judgement of the WordNet clue."),
        ("Verdict", "No row is automatically classified as a confirmed hallucination or confirmed correctness."),
    ], columns=["item", "meaning"])
    with pd.ExcelWriter(OUTPUT, engine="openpyxl") as writer:
        result.to_excel(writer, sheet_name="Reeglid_1809", index=False)
        priority.to_excel(writer, sheet_name="Parafraasi_kontroll", index=False)
        pd.DataFrame(phrase_rows).to_excel(writer, sheet_name="Fraasid_kontrollida", index=False)
        summary.to_excel(writer, sheet_name="Koond", index=False)
        result.loc[result.overall_evidence_class.ne("exact_lexical_candidate")].to_excel(
            writer, sheet_name="Jaarelvaatus", index=False)
        notes.to_excel(writer, sheet_name="Selgitused", index=False)
        for sheet in writer.book:
            sheet.freeze_panes = "D2"
            sheet.auto_filter.ref = sheet.dimensions
    print(OUTPUT)
    print(result.overall_evidence_class.value_counts().to_string())
    print("NLI x residual evidence")
    print(pd.crosstab(result.nli_status, result.overall_evidence_class).to_string())


if __name__ == "__main__":
    main()
