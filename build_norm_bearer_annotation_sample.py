#!/usr/bin/env python3
"""Build a reproducible annotation sample from the norm-bearer inventory.

The script groups context-dependent candidates by lexical and syntactic
properties, draws a deterministic stratified sample for LLM pre-annotation,
and marks a smaller validation subset for human review. It does not call an
LLM and does not modify the rule extractor or the source inventory.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd
from openpyxl.formatting.rule import ColorScaleRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation


DEFAULT_INVENTORY_DIR = Path("analysis/norm_bearer_inventory")
DEFAULT_SEGMENTS = Path("out_v1/segments.jsonl")
DEFAULT_OUTPUT_DIR = DEFAULT_INVENTORY_DIR / "annotation_all"
DEFAULT_SAMPLE_SIZE = 0
DEFAULT_HUMAN_REVIEW_SIZE = 200
DEFAULT_SEED = 20260820

ANNOTATION_COLUMNS = [
    "llm_potential_norm_bearer",
    "llm_actual_norm_bearer",
    "llm_modality_reading",
    "llm_bearer_category",
    "llm_action_control",
    "llm_expected_output",
    "llm_confidence",
    "llm_reason",
    "human_potential_norm_bearer",
    "human_actual_norm_bearer",
    "human_modality_reading",
    "human_bearer_category",
    "human_action_control",
    "human_expected_output",
    "human_confidence",
    "human_note",
    "annotator_id",
    "final_label",
    "adjudication_note",
]

LABEL_DEFINITIONS = [
    ("potential_norm_bearer", "YES", "The referent type can in principle receive a duty, permission, prohibition, recommendation, or exemption."),
    ("potential_norm_bearer", "NO", "The referent type cannot normally hold a deontic position in the regulatory domain."),
    ("potential_norm_bearer", "UNCERTAIN", "The phrase or context does not support a reliable type-level decision."),
    ("actual_norm_bearer", "YES", "In this sentence, the candidate is the addressee or holder of the expressed deontic position."),
    ("actual_norm_bearer", "NO", "In this sentence, the candidate is not the holder of a deontic position."),
    ("actual_norm_bearer", "UNCERTAIN", "The sentence is genuinely ambiguous or lacks enough context."),
    ("actual_norm_bearer", "NOT_APPLICABLE", "No deontic reading is present, so no actual norm-bearer is assigned."),
    ("modality_reading", "DEONTIC", "The expression imposes, permits, prohibits, recommends, or exempts conduct."),
    ("modality_reading", "EPISTEMIC", "The expression describes possibility, probability, or inference."),
    ("modality_reading", "CAPABILITY", "The expression describes ability or practical capacity."),
    ("modality_reading", "DESCRIPTIVE", "The predicate describes a fact, relation, or state rather than a norm."),
    ("modality_reading", "UNCERTAIN", "The modal meaning cannot be resolved reliably from the available context."),
    ("action_control", "DIRECT", "The referent can perform or control the action directly."),
    ("action_control", "INSTITUTIONAL", "An organization, authority, or collective can act through authorized people."),
    ("action_control", "METONYMIC", "A place, facility, system, or artifact stands for its responsible operator or organization."),
    ("action_control", "NONE", "The referent does not control the action."),
    ("action_control", "UNCERTAIN", "Control cannot be determined reliably."),
    ("expected_output", "RULE", "The extractor should output a normative rule for this occurrence."),
    ("expected_output", "NO_RULE", "The extractor should not output a normative rule for this occurrence."),
    ("expected_output", "REVIEW", "The occurrence requires adjudication before an output decision."),
    ("confidence", "0-1", "Annotator confidence as a decimal number from 0 to 1."),
    ("final_label", "NORM_BEARER", "Adjudicated occurrence-level norm-bearer."),
    ("final_label", "NOT_NORM_BEARER", "Adjudicated occurrence-level non-bearer."),
    ("final_label", "UNRESOLVED", "Adjudication remains unresolved."),
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory-dir", type=Path, default=DEFAULT_INVENTORY_DIR)
    parser.add_argument("--segments", type=Path, default=DEFAULT_SEGMENTS)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument(
        "--sample-size",
        type=int,
        default=DEFAULT_SAMPLE_SIZE,
        help="Number of LLM rows; 0 (default) includes every candidate row.",
    )
    parser.add_argument("--human-review-size", type=int, default=DEFAULT_HUMAN_REVIEW_SIZE)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    return parser.parse_args()


def normalize_space(value: object) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def stable_hash(value: str, length: int = 16) -> str:
    return hashlib.sha1(value.encode("utf-8")).hexdigest()[:length]


def replace_first(text: str, phrase: str, replacement: str) -> str:
    phrase = normalize_space(phrase)
    if not phrase:
        return text
    return re.sub(re.escape(phrase), replacement, text, count=1, flags=re.IGNORECASE)


def sentence_skeleton(row: pd.Series) -> str:
    text = normalize_space(row["sentence"])
    text = replace_first(text, normalize_space(row["candidate_phrase"]), "<CANDIDATE>")
    text = replace_first(text, normalize_space(row["trigger"]), "<TRIGGER>")
    text = re.sub(r"\b\d+(?:[.,]\d+)?\b", "<NUM>", text)
    return text


def load_context_dependent(inventory_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    candidates = pd.read_csv(inventory_dir / "candidate_occurrences.csv")
    review = pd.read_csv(inventory_dir / "group_review.csv")
    context_groups = set(
        review.loc[review["proposed_label"].eq("CONTEXT_DEPENDENT"), "wordnet_lexname"]
    )
    data = candidates[candidates["wordnet_lexname"].isin(context_groups)].copy()
    data.insert(0, "candidate_row_id", [f"C{index + 1:06d}" for index in data.index])
    data["source_count"] = pd.to_numeric(data["source_count"], errors="coerce").fillna(1).astype(int)

    for column in [
        "candidate_lemma",
        "wordnet_lexname",
        "trigger_kind",
        "norm_type",
        "candidate_role",
        "predicate_lemma",
        "wsd_status",
    ]:
        data[column] = data[column].fillna("MISSING").astype(str)

    lemma_weight = data.groupby("candidate_lemma", dropna=False)["source_count"].sum()
    lemma_rows = data.groupby("candidate_lemma", dropna=False).size()
    lemma_order = sorted(
        lemma_weight.index,
        key=lambda lemma: (-int(lemma_weight.loc[lemma]), -int(lemma_rows.loc[lemma]), str(lemma)),
    )
    lemma_rank = {lemma: rank + 1 for rank, lemma in enumerate(lemma_order)}
    data["lemma_weighted_frequency"] = data["candidate_lemma"].map(lemma_weight).astype(int)
    data["lemma_row_frequency"] = data["candidate_lemma"].map(lemma_rows).astype(int)
    data["lemma_rank"] = data["candidate_lemma"].map(lemma_rank).astype(int)
    data["lemma_frequency_band"] = pd.cut(
        data["lemma_rank"],
        bins=[0, 50, 250, np.inf],
        labels=["HIGH_1_50", "MEDIUM_51_250", "TAIL_251_PLUS"],
    ).astype(str)
    data["sentence_skeleton"] = data.apply(sentence_skeleton, axis=1)
    pattern_columns = [
        "candidate_lemma",
        "wordnet_lexname",
        "trigger_kind",
        "norm_type",
        "candidate_role",
        "predicate_lemma",
        "wsd_status",
        "sentence_skeleton",
    ]
    data["pattern_key"] = data[pattern_columns].astype(str).agg(" | ".join, axis=1)
    data["pattern_id"] = data["pattern_key"].map(lambda value: f"P{stable_hash(value)}")
    data["stratum"] = data[
        ["wordnet_lexname", "lemma_frequency_band", "trigger_kind"]
    ].astype(str).agg(" | ".join, axis=1)
    return data, review


def build_pattern_summary(data: pd.DataFrame) -> pd.DataFrame:
    grouped = data.groupby("pattern_id", sort=True, dropna=False)
    summary = grouped.agg(
        pattern_key=("pattern_key", "first"),
        wordnet_lexname=("wordnet_lexname", "first"),
        candidate_lemma=("candidate_lemma", "first"),
        trigger_kind=("trigger_kind", "first"),
        norm_type=("norm_type", "first"),
        candidate_role=("candidate_role", "first"),
        predicate_lemma=("predicate_lemma", "first"),
        wsd_status=("wsd_status", "first"),
        sentence_skeleton=("sentence_skeleton", "first"),
        unique_rows=("candidate_row_id", "size"),
        weighted_occurrences=("source_count", "sum"),
        example_sentence=("sentence", "first"),
    ).reset_index()
    return summary.sort_values(
        ["weighted_occurrences", "unique_rows", "pattern_id"], ascending=[False, False, True]
    )


def allocate_quotas(counts: pd.Series, target: int) -> pd.Series:
    counts = counts.sort_index().astype(int)
    total = int(counts.sum())
    if target <= 0:
        raise ValueError("Sample size must be positive.")
    if target >= total:
        return counts.copy()
    if target < len(counts):
        raise ValueError(f"Sample size {target} is smaller than the {len(counts)} strata.")

    quotas = pd.Series(1, index=counts.index, dtype=int)
    remaining = target - int(quotas.sum())
    weights = counts.map(math.sqrt)
    while remaining:
        eligible = quotas < counts
        priorities = (weights / (quotas + 1)).where(eligible, -1.0)
        chosen = priorities.sort_values(ascending=False, kind="stable").index[0]
        quotas.loc[chosen] += 1
        remaining -= 1
    return quotas


def sample_diverse_rows(data: pd.DataFrame, quotas: pd.Series, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    selected_indices: list[int] = []
    for stratum in quotas.index:
        frame = data[data["stratum"].eq(stratum)].copy()
        quota = int(quotas.loc[stratum])
        pattern_ids = sorted(frame["pattern_id"].unique())
        rng.shuffle(pattern_ids)
        chosen: list[int] = []
        for pattern_id in pattern_ids:
            indices = frame.index[frame["pattern_id"].eq(pattern_id)].to_numpy()
            chosen.append(int(rng.choice(indices)))
            if len(chosen) == quota:
                break
        if len(chosen) < quota:
            remaining = frame.index[~frame.index.isin(chosen)].to_numpy()
            fill = rng.choice(remaining, size=quota - len(chosen), replace=False)
            chosen.extend(int(index) for index in fill)
        selected_indices.extend(chosen)

    sample = data.loc[selected_indices].copy()
    stratum_rows = data.groupby("stratum").size()
    stratum_weight = data.groupby("stratum")["source_count"].sum()
    sample["stratum_rows"] = sample["stratum"].map(stratum_rows).astype(int)
    sample["stratum_weighted_occurrences"] = sample["stratum"].map(stratum_weight).astype(int)
    sample["stratum_quota"] = sample["stratum"].map(quotas).astype(int)
    sample["row_sampling_weight"] = sample["stratum_rows"] / sample["stratum_quota"]
    sample["weighted_sampling_weight"] = (
        sample["stratum_weighted_occurrences"] / sample["stratum_quota"]
    )
    return sample


def select_human_review(sample: pd.DataFrame, target: int, seed: int) -> pd.DataFrame:
    sample = sample.copy()
    target = min(max(target, 0), len(sample))
    sample["human_review_required"] = "NO"
    sample["human_review_priority"] = "NOT_SELECTED"
    if not target:
        return sample

    rng = np.random.default_rng(seed + 17)
    selected: list[int] = []

    # First cover every semantic group, frequency band, trigger type, and role.
    coverage_columns = [
        "wordnet_lexname",
        "lemma_frequency_band",
        "trigger_kind",
        "candidate_role",
        "norm_type",
    ]
    for column in coverage_columns:
        for value in sorted(sample[column].astype(str).unique()):
            candidates = sample.index[sample[column].astype(str).eq(value) & ~sample.index.isin(selected)]
            if len(candidates):
                selected.append(int(rng.choice(candidates.to_numpy())))

    # Then prioritize provisional WSD failures and rare lexical classes.
    uncertain_mask = sample["wsd_status"].astype(str).str.contains(
        "ambiguous|uncertain|no_noun|not_applicable", case=False, regex=True
    )
    priority_pool = sample.index[
        uncertain_mask & ~sample.index.isin(selected)
    ].to_numpy(copy=True)
    rng.shuffle(priority_pool)
    selected.extend(int(index) for index in priority_pool[: max(0, target - len(selected))])

    if len(selected) < target:
        remaining = sample.index[~sample.index.isin(selected)].to_numpy()
        fill = rng.choice(remaining, size=target - len(selected), replace=False)
        selected.extend(int(index) for index in fill)

    selected = selected[:target]
    sample.loc[selected, "human_review_required"] = "YES"
    sample.loc[selected, "human_review_priority"] = np.where(
        uncertain_mask.loc[selected], "WSD_OR_LEXICAL_UNCERTAINTY", "STRATIFIED_COVERAGE"
    )
    return sample


def first_segment_id(value: object) -> str:
    text = normalize_space(value)
    return text.split("|")[0].strip() if text else ""


def load_segments(path: Path, needed: set[str]) -> dict[str, str]:
    found: dict[str, str] = {}
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            item = json.loads(line)
            segment_id = str(item.get("segment_id", ""))
            if segment_id in needed:
                found[segment_id] = normalize_space(item.get("text", ""))
                if len(found) == len(needed):
                    break
    return found


def context_excerpt(segment: str, sentence: str, max_chars: int = 1_400) -> str:
    segment = normalize_space(segment)
    sentence = normalize_space(sentence)
    if not segment:
        return ""
    position = segment.lower().find(sentence.lower()) if sentence else -1
    if position < 0 and sentence:
        position = segment.lower().find(sentence[:80].lower())
    if position < 0:
        return segment[:max_chars]
    center = position + min(len(sentence), max_chars) // 2
    start = max(0, center - max_chars // 2)
    end = min(len(segment), start + max_chars)
    start = max(0, end - max_chars)
    prefix = "... " if start else ""
    suffix = " ..." if end < len(segment) else ""
    return prefix + segment[start:end].strip() + suffix


def attach_context(sample: pd.DataFrame, segments_path: Path) -> pd.DataFrame:
    sample = sample.copy()
    sample["context_segment_id"] = sample["segment_ids"].map(first_segment_id)
    needed = set(sample["context_segment_id"]) - {""}
    segments = load_segments(segments_path, needed)
    sample["context_excerpt"] = sample.apply(
        lambda row: context_excerpt(
            segments.get(row["context_segment_id"], ""), row["sentence"]
        ),
        axis=1,
    )
    sample["context_found"] = sample["context_segment_id"].isin(segments).map({True: "YES", False: "NO"})
    return sample


def assign_sample_ids(sample: pd.DataFrame) -> pd.DataFrame:
    sample = sample.sort_values(
        ["wordnet_lexname", "lemma_frequency_band", "candidate_lemma", "candidate_row_id"]
    ).reset_index(drop=True)
    sample.insert(0, "sample_id", [f"NB{index + 1:04d}" for index in range(len(sample))])
    for column in ANNOTATION_COLUMNS:
        sample[column] = ""
    return sample


def build_stratum_summary(data: pd.DataFrame, sample: pd.DataFrame) -> pd.DataFrame:
    population = data.groupby("stratum").agg(
        population_rows=("candidate_row_id", "size"),
        population_weighted_occurrences=("source_count", "sum"),
        population_patterns=("pattern_id", "nunique"),
        population_lemmas=("candidate_lemma", "nunique"),
    )
    selected = sample.groupby("stratum").agg(
        sampled_rows=("sample_id", "size"),
        sampled_patterns=("pattern_id", "nunique"),
        sampled_lemmas=("candidate_lemma", "nunique"),
        human_review_rows=("human_review_required", lambda values: int((values == "YES").sum())),
    )
    summary = population.join(selected, how="left").fillna(0).reset_index()
    summary["row_inclusion_rate"] = summary["sampled_rows"] / summary["population_rows"]
    return summary


def write_llm_files(sample: pd.DataFrame, output_dir: Path) -> None:
    instructions = """# Norm-bearer occurrence annotation

Annotate one candidate occurrence at a time. Use the sentence and its local
context. Do not infer the label merely from the candidate word: decide whether
the modal or normative predicate has a deontic reading in this occurrence and
whether the candidate is the holder or addressee of that deontic position.

Return these fields:

- `potential_norm_bearer`: `YES`, `NO`, or `UNCERTAIN`
- `actual_norm_bearer`: `YES`, `NO`, `UNCERTAIN`, or `NOT_APPLICABLE`
- `modality_reading`: `DEONTIC`, `EPISTEMIC`, `CAPABILITY`, `DESCRIPTIVE`, or `UNCERTAIN`
- `bearer_category`: a short domain category, such as person, role-holder, organization, authority, collective, facility-as-operator, system-as-operator, or non-agent entity
- `action_control`: `DIRECT`, `INSTITUTIONAL`, `METONYMIC`, `NONE`, or `UNCERTAIN`
- `expected_output`: `RULE`, `NO_RULE`, or `REVIEW`
- `confidence`: a number from 0 to 1
- `reason`: one concise sentence grounded in the supplied text

The task file deliberately omits WordNet classes and provisional inventory
labels so that they do not determine the annotation.
"""
    (output_dir / "llm_annotation_instructions.md").write_text(instructions, encoding="utf-8")
    with (output_dir / "llm_tasks_all.jsonl").open("w", encoding="utf-8") as handle:
        for row in sample.itertuples(index=False):
            task = {
                "custom_id": row.sample_id,
                "task": "norm_bearer_occurrence_annotation",
                "input": {
                    "sentence": normalize_space(row.sentence),
                    "context": normalize_space(row.context_excerpt),
                    "candidate_phrase": normalize_space(row.candidate_phrase),
                    "candidate_head": normalize_space(row.candidate_head),
                    "candidate_lemma": normalize_space(row.candidate_lemma),
                    "trigger": normalize_space(row.trigger),
                    "trigger_kind": normalize_space(row.trigger_kind),
                    "predicate": normalize_space(row.predicate),
                    "candidate_role": normalize_space(row.candidate_role),
                },
            }
            handle.write(json.dumps(task, ensure_ascii=False) + "\n")


def add_validation(worksheet, column_name: str, values: Iterable[str]) -> None:
    headers = {cell.value: cell.column for cell in worksheet[1]}
    if column_name not in headers:
        return
    formula = '"' + ",".join(values) + '"'
    validation = DataValidation(type="list", formula1=formula, allow_blank=True)
    worksheet.add_data_validation(validation)
    letter = get_column_letter(headers[column_name])
    validation.add(f"{letter}2:{letter}{worksheet.max_row}")


def style_workbook(path: Path) -> None:
    from openpyxl import load_workbook

    workbook = load_workbook(path)
    header_fill = PatternFill("solid", fgColor="1F4E78")
    review_fill = PatternFill("solid", fgColor="FFF2CC")
    for worksheet in workbook.worksheets:
        worksheet.freeze_panes = "A2"
        worksheet.auto_filter.ref = worksheet.dimensions
        for cell in worksheet[1]:
            cell.fill = header_fill
            cell.font = Font(color="FFFFFF", bold=True)
            cell.alignment = Alignment(wrap_text=True, vertical="top")
        for column_cells in worksheet.columns:
            header = str(column_cells[0].value or "")
            width = 14
            if any(token in header for token in ("sentence", "context", "reason", "note", "definition", "example", "pattern_key")):
                width = 55
            elif any(token in header for token in ("phrase", "skeleton", "category", "stratum")):
                width = 28
            worksheet.column_dimensions[get_column_letter(column_cells[0].column)].width = width
        if worksheet.title == "sample":
            headers = {cell.value: cell.column for cell in worksheet[1]}
            review_column = headers.get("human_review_required")
            if review_column:
                for row in range(2, worksheet.max_row + 1):
                    if worksheet.cell(row, review_column).value == "YES":
                        for cell in worksheet[row]:
                            cell.fill = review_fill
            confidence_columns = [
                headers.get("llm_confidence"),
                headers.get("human_confidence"),
            ]
            for column in confidence_columns:
                if column:
                    letter = get_column_letter(column)
                    worksheet.conditional_formatting.add(
                        f"{letter}2:{letter}{worksheet.max_row}",
                        ColorScaleRule(
                            start_type="num", start_value=0, start_color="F8696B",
                            mid_type="num", mid_value=0.5, mid_color="FFEB84",
                            end_type="num", end_value=1, end_color="63BE7B",
                        ),
                    )

            for prefix in ("llm", "human"):
                add_validation(worksheet, f"{prefix}_potential_norm_bearer", ["YES", "NO", "UNCERTAIN"])
                add_validation(worksheet, f"{prefix}_actual_norm_bearer", ["YES", "NO", "UNCERTAIN", "NOT_APPLICABLE"])
                add_validation(worksheet, f"{prefix}_modality_reading", ["DEONTIC", "EPISTEMIC", "CAPABILITY", "DESCRIPTIVE", "UNCERTAIN"])
                add_validation(worksheet, f"{prefix}_action_control", ["DIRECT", "INSTITUTIONAL", "METONYMIC", "NONE", "UNCERTAIN"])
                add_validation(worksheet, f"{prefix}_expected_output", ["RULE", "NO_RULE", "REVIEW"])
            add_validation(worksheet, "final_label", ["NORM_BEARER", "NOT_NORM_BEARER", "UNRESOLVED"])
    workbook.save(path)


def write_excel(
    sample: pd.DataFrame,
    patterns: pd.DataFrame,
    strata: pd.DataFrame,
    output_dir: Path,
) -> None:
    path = output_dir / "norm_bearer_annotation_all.xlsx"
    definitions = pd.DataFrame(LABEL_DEFINITIONS, columns=["field", "value", "definition"])
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        sample.to_excel(writer, sheet_name="sample", index=False)
        patterns.to_excel(writer, sheet_name="patterns", index=False)
        strata.to_excel(writer, sheet_name="strata", index=False)
        definitions.to_excel(writer, sheet_name="labels", index=False)
    style_workbook(path)


def write_reports(
    data: pd.DataFrame,
    sample: pd.DataFrame,
    patterns: pd.DataFrame,
    strata: pd.DataFrame,
    args: argparse.Namespace,
) -> None:
    group_counts = data.groupby("wordnet_lexname")["source_count"].sum().sort_values(ascending=False)
    context_rate = float((sample["context_found"] == "YES").mean())
    report = f"""# Kontekstist sõltuvate normikandjakandidaatide valim

## Eesmärk

Andmestik on ette nähtud kõigi kontekstist sõltuvate kandidaatide LLM-i
eelmärgenduseks ja väiksema inimkontrolli tegemiseks. Kõik {len(sample):,}
unikaalset kandidaadirida antakse LLM-ile; käsitsi kontrollimiseks on tähistatud
{int((sample['human_review_required'] == 'YES').sum()):,} rida.

## Üldandmed

- kontekstist sõltuvaid inventuuriridu: {len(data):,}
- kaalutud esinemusi (`source_count`): {int(data['source_count'].sum()):,}
- erinevaid lemmasid: {data['candidate_lemma'].nunique():,}
- leksikaal-süntaktilisi mustreid: {len(patterns):,}
- kihte: {len(strata):,}
- LLM-ile antavaid kandidaadiridu: {len(sample):,}
- inimese kontrollvalim: {int((sample['human_review_required'] == 'YES').sum()):,}
- leitud lähtesegmendi kontekst: {context_rate:.1%}
- juhuslikkuse seeme: `{args.seed}`

## Täieliku märgendusandmestiku moodustamine

Kandidaadid koondati lemma, WordNeti leksikaalse rühma, päästiku liigi,
normatiivse tüübi, süntaktilise rolli, predikaadi lemma, WSD oleku ja
normaliseeritud lausemustri järgi. LLM-i andmestikust ridu välja ei valitud:
see sisaldab kõiki kontekstist sõltuvaid unikaalseid kandidaadiridu. Väli
`source_count` näitab, mitut lähteteksti esinemust sama koondatud rida esindab.

Inimkontrollvalim katab esmalt kõik leksikaalsed rühmad, sagedusvahemikud,
päästikuliigid, süntaktilised rollid ja normatiivsed tüübid. Ülejäänud kohad
anti WSD või leksikaalse ebakindlusega juhtumitele. Kollase taustaga Exceli
read kuuluvad inimkontrolli.

## Leksikaalsed rühmad (kaalutud esinemused)

"""
    report += "\n".join(f"- `{name}`: {int(count):,}" for name, count in group_counts.items())
    report += """

## Kasutamine

`llm_tasks_all.jsonl` ja `llm_annotation_instructions.md` on pimedaks
eelmärgenduseks: neis ei näidata WordNeti rühma ega esialgset rühmahinnangut.
LLM-i vastused tuleb siduda väljaga `custom_id` ja kanda Exceli `llm_*`
veergudesse. Seejärel kontrollib inimene ainult ridu, mille
`human_review_required` väärtus on `YES`, ning kõiki LLM-i madala kindluse või
vastuolulise väljundiga ridu. Lõplik otsus kantakse väljale `final_label`.

## Piirang

LLM-i märgendusandmestik hõlmab kõiki inventuuri kontekstist sõltuvaid ridu,
kuid inventuuris võivad identsed kandidaadikontekstid olla koondatud. Korpuse
esinemuspõhiste osakaalude hindamisel tuleb seetõttu kasutada `source_count`
välja. WordNeti rühm on abivahend inimkontrolli katvuse tagamiseks, mitte
märgenduse kuldstandard.
"""
    (args.output_dir / "sampling_report_et.md").write_text(report, encoding="utf-8")

    metadata = {
        "inventory_dir": str(args.inventory_dir),
        "segments": str(args.segments),
        "seed": args.seed,
        "population_rows": len(data),
        "population_weighted_occurrences": int(data["source_count"].sum()),
        "unique_lemmas": int(data["candidate_lemma"].nunique()),
        "unique_patterns": len(patterns),
        "strata": len(strata),
        "llm_annotation_rows": len(sample),
        "human_review_rows": int((sample["human_review_required"] == "YES").sum()),
        "context_found_rows": int((sample["context_found"] == "YES").sum()),
        "frequency_bands": {
            "HIGH_1_50": "weighted lemma ranks 1-50",
            "MEDIUM_51_250": "weighted lemma ranks 51-250",
            "TAIL_251_PLUS": "weighted lemma ranks 251 and higher",
        },
        "annotation_scope": "all unique context-dependent candidate rows",
        "annotation_status": "unlabeled; ready for blind LLM pre-annotation",
    }
    (args.output_dir / "sampling_metadata.json").write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def main() -> None:
    args = parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    data, _ = load_context_dependent(args.inventory_dir)
    annotation_size = len(data) if args.sample_size == 0 else args.sample_size
    if annotation_size > len(data):
        raise ValueError(f"Requested {annotation_size} rows, but only {len(data)} are available.")

    patterns = build_pattern_summary(data)
    counts = data.groupby("stratum").size()
    quotas = allocate_quotas(counts, annotation_size)
    sample = sample_diverse_rows(data, quotas, args.seed)
    sample = select_human_review(sample, args.human_review_size, args.seed)
    sample = attach_context(sample, args.segments)
    sample = assign_sample_ids(sample)
    strata = build_stratum_summary(data, sample)

    data.to_csv(args.output_dir / "context_dependent_occurrences.csv", index=False)
    patterns.to_csv(args.output_dir / "context_pattern_summary.csv", index=False)
    strata.to_csv(args.output_dir / "stratum_summary.csv", index=False)
    sample.to_csv(args.output_dir / "annotation_all_occurrences.csv", index=False)
    sample[sample["human_review_required"].eq("YES")].to_csv(
        args.output_dir / "human_review_sample.csv", index=False
    )
    write_llm_files(sample, args.output_dir)
    write_excel(sample, patterns, strata, args.output_dir)
    write_reports(data, sample, patterns, strata, args)

    print(f"Population rows: {len(data):,}")
    print(f"Weighted occurrences: {int(data['source_count'].sum()):,}")
    print(f"Patterns: {len(patterns):,}")
    print(f"Strata: {len(strata):,}")
    print(f"LLM annotation rows: {len(sample):,}")
    print(f"Human review rows: {(sample['human_review_required'] == 'YES').sum():,}")
    print(f"Contexts found: {(sample['context_found'] == 'YES').sum():,}/{len(sample):,}")
    print(f"Output: {args.output_dir}")


if __name__ == "__main__":
    main()
