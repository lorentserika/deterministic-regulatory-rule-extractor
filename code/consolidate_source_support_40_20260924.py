"""Join saved human decisions with diagnostic scores without changing source files.

The second review batch was graph/NLI-assisted, so it is deliberately kept
separate from the initial blind labels in both the output and interpretation.
"""

from collections import Counter
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill


ROOT = Path(__file__).resolve().parent / "out_verify"
HUMAN = ROOT / "source_support_human_sample_40_20260924.xlsx"
ASSISTED = ROOT / "source_support_graph_assisted_remaining_22_20260924.xlsx"
DIAGNOSTIC = ROOT / "source_support_graph_nli_triage_40_20260924.xlsx"
OUTPUT = ROOT / "source_support_human_graph_comparison_40_20260924.xlsx"


def sheet_dict(path, sheet, key="valimi_nr"):
    book = load_workbook(path, read_only=True, data_only=True)
    rows = book[sheet].values
    headers = next(rows)
    result = {dict(zip(headers, row))[key]: dict(zip(headers, row)) for row in rows}
    book.close()
    return result


def normalise_decision(value):
    value = str(value or "").strip().casefold()
    if value == "ei ole kaetud":
        return "katmata"
    if value not in {"kaetud", "katmata", "ebakindel"}:
        raise ValueError(f"Unexpected or missing human decision: {value!r}")
    return value


def write_rows(sheet, headers, rows):
    sheet.append(headers)
    for row in rows:
        sheet.append(row)
    sheet.freeze_panes = "C2"
    sheet.auto_filter.ref = sheet.dimensions
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="305496")
    for column in sheet.columns:
        sheet.column_dimensions[column[0].column_letter].width = 26
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)


def main():
    initial = sheet_dict(HUMAN, "Hinda_40")
    meta = sheet_dict(HUMAN, "Meta_40")
    quick = sheet_dict(ASSISTED, "Kinnita_7")
    remaining = sheet_dict(ASSISTED, "Ulejaanud_15")
    diagnostic = sheet_dict(DIAGNOSTIC, "Koik_40")
    assisted = quick | remaining
    assert len(initial) == len(meta) == len(diagnostic) == 40
    assert len(assisted) == 22 and set(assisted) == {f"S{i:02d}" for i in range(19, 41)}
    assert all(initial[f"S{i:02d}"]["sinu_otsus"] for i in range(1, 19))

    headers = [
        "valimi_nr", "rule_id", "hindamine", "inimese_otsus", "katmata_osa_voi_markus",
        "LLM_reegel", "kiire_katvuse_kandidaat", "graafi_tervik_kandidaat",
        "NLI_ja_graafi_kandidaat", "laiem_NLI_kandidaat", "condition_NLI",
        "action_NLI", "else_NLI", "Grok_katmata", "Sonnet_katmata", "GLM_katmata",
        "LLM_haalte_arv", "valimi_kiht", "disainikaal", "tingimuse_toend", "tegevuse_toend",
    ]
    records = []
    for number in range(1, 41):
        key = f"S{number:02d}"
        source, m, d = initial[key], meta[key], diagnostic[key]
        if number <= 18:
            decision = normalise_decision(source["sinu_otsus"])
            stage = "esialgne pime hindamine"
            note = source["katmata_reegliosa"] or source["kommentaar"]
            evidence_condition, evidence_action = "", ""
            quick_candidate = None
        else:
            review = assisted[key]
            assert review["rule_id"] == source["rule_id"] == d["rule_id"]
            decision = normalise_decision(review["minu hinnang"])
            stage = "graafi/NLI abiga hindamine"
            note = review.get("katmata")
            evidence_condition = review["tingimuse_toend"]
            evidence_action = review["tegevuse_toend"]
            quick_candidate = review["kiire_katvuse_kandidaat"]
        adjudication = source if number <= 18 else assisted[key]
        if adjudication.get("otsuse_paritolu"):
            stage = adjudication["otsuse_paritolu"]
            note = adjudication.get("labivaatuse_pohjendus") or note
        condition = d["condition_nli_entailment"] or 0
        action = d["action_nli_entailment"] or 0
        else_claim = d["else_claim"]
        else_score = d["else_nli_entailment"] or 0
        broad = bool(d["graafi_tervik_kandidaat"]) or (
            condition >= 0.8 and action >= 0.8 and (not else_claim or else_score >= 0.8)
        )
        records.append([
            key, source["rule_id"], stage, decision, note, source["LLM_reegel"],
            quick_candidate, bool(d["graafi_tervik_kandidaat"]),
            bool(d["hybrid_support_candidate"]), broad,
            d["condition_nli_entailment"], d["action_nli_entailment"],
            d["else_nli_entailment"],
            bool(m["grok420nr_hallucinated_content"]),
            bool(m["sonnet46_hallucinated_content"]),
            bool(m["glm53flash_hallucinated_content"]),
            m["llm_vote_count"], m["stratum"], m["design_weight"],
            evidence_condition, evidence_action,
        ])

    idx = {name: i for i, name in enumerate(headers)}
    decisions = Counter(row[idx["inimese_otsus"]] for row in records)
    assert decisions["ebakindel"] == 0
    assert len(records) == 40
    metrics = []
    for name, col, positive in [
        ("Täpne graaf: kaetud kandidaat", "graafi_tervik_kandidaat", "kaetud"),
        ("Graaf+NLI: kaetud kandidaat", "NLI_ja_graafi_kandidaat", "kaetud"),
        ("Laiem NLI: kaetud kandidaat", "laiem_NLI_kandidaat", "kaetud"),
        ("Grok: katmata", "Grok_katmata", "katmata"),
        ("Sonnet: katmata", "Sonnet_katmata", "katmata"),
        ("GLM: katmata", "GLM_katmata", "katmata"),
    ]:
        tp = sum(r[idx[col]] and r[idx["inimese_otsus"]] == positive for r in records)
        fp = sum(r[idx[col]] and r[idx["inimese_otsus"]] != positive for r in records)
        fn = sum(not r[idx[col]] and r[idx["inimese_otsus"]] == positive for r in records)
        tn = len(records) - tp - fp - fn
        metrics.append([name, positive, tp, fp, fn, tn, "Kirjeldav; sama valimiga sõel valiti/kohandati."])

    total_weight = sum(r[idx["disainikaal"]] for r in records)
    assert total_weight == 1809
    weighted_uncovered = sum(
        r[idx["disainikaal"]] for r in records if r[idx["inimese_otsus"]] == "katmata"
    ) / total_weight

    book = Workbook()
    write_rows(book.active, headers, records)
    book.active.title = "Koond_40"
    write_rows(book.create_sheet("Sola_tulemused"),
               ["meetod", "positiivne_klass", "TP", "FP", "FN", "TN", "piirang"], metrics)
    write_rows(book.create_sheet("Arvud_ja_piirangud"), ["naidik", "vaartus"], [
        ["Inimene: kaetud", decisions["kaetud"]],
        ["Inimene: katmata", decisions["katmata"]],
        ["Esialgne pime / abiga hindamine", "Algne jaotus 18 / 22; hilisemad läbivaatused on rea hindamine-veerus."],
        ["Kihilise valimi kaalude summa", total_weight],
        ["Disainikaaludega katmata osakaal (eksploratiivne)", weighted_uncovered],
        ["Tõlgendus", f"40 reeglit valiti 8 kihist, 5 igast. Toorprotsent {decisions['katmata']}/40 ei ole korpuse hinnang."],
        ["Oluline piirang", "Viimased 22 märgendit tehti graafi/NLI abiga; 40 rida ei ole sõltumatu pime valideerimisvalim."],
        ["Mudelisõel", "Kaetud kandidaati ei tohi võrdsustada inimese otsusega; sõel ei kinnita katmata juhtumeid."],
        ["Allikad", f"{HUMAN.name}; {ASSISTED.name}; {DIAGNOSTIC.name}"],
    ])
    book["Koond_40"].column_dimensions["F"].width = 75
    book["Koond_40"].column_dimensions["T"].width = 75
    book["Koond_40"].column_dimensions["U"].width = 75
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    book.save(OUTPUT)
    print(OUTPUT)
    print(f"human: {dict(decisions)}; weighted uncovered (exploratory): {weighted_uncovered:.3%}")
    for row in metrics:
        print(row[:6])


if __name__ == "__main__":
    main()
