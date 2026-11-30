"""Line up LLM explanations, D0-D4 evidence, and saved human source labels.

This is a comparison aid, not an automatic conversion of D-stage failures to
unsupported-content verdicts. Original spreadsheets are read-only.
"""

from collections import Counter
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill


ROOT = Path(__file__).resolve().parent / "out_verify"
LLM = ROOT / "source_support_llm_nli_comparison_20260924.xlsx"
DETERMINISTIC = ROOT / "cascade_deterministic_review.xlsx"
HUMAN = ROOT / "source_support_human_graph_comparison_40_20260924.xlsx"
OUT = ROOT / "llm_deterministic_comment_crosswalk_20260924.xlsx"


def records(path, sheet):
    book = load_workbook(path, read_only=True, data_only=True)
    rows = book[sheet].values
    head = next(rows)
    data = [dict(zip(head, row)) for row in rows]
    book.close()
    return data


def style(sheet, widths=None):
    sheet.freeze_panes = "D2"
    sheet.auto_filter.ref = sheet.dimensions
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="305496")
    for col in sheet.columns:
        sheet.column_dimensions[col[0].column_letter].width = 25
    for name, width in (widths or {}).items():
        sheet.column_dimensions[name].width = width
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")


def main():
    llm = records(LLM, "Reeglid_1809")
    det = {r["rule_id"]: r for r in records(DETERMINISTIC, "Sheet1")}
    human = {r["rule_id"]: r for r in records(HUMAN, "Koond_40")}
    assert len(llm) == len(det) == 1809 and len(human) == 40
    assert {r["rule_id"] for r in llm} == set(det)

    headings = [
        "rule_id", "valimi_nr", "inimese_allikatoe_otsus", "hindamise_viis",
        "inimese_markus", "LLM_reegel", "Grok_unsupported", "Grok_issues",
        "Grok_pohjendus", "Sonnet_unsupported", "Sonnet_issues", "Sonnet_pohjendus",
        "GLM_unsupported", "GLM_issues", "GLM_pohjendus", "Grok_vs_inimene",
        "Sonnet_vs_inimene", "GLM_vs_inimene", "D0", "D0_toend", "D1",
        "D1_toend", "D2", "D2_toend", "D3", "D3_toend", "D4", "D4_toend",
        "deterministlik_koondstaatus", "deterministlikud_lipud",
        "segmendi_D1", "segmendi_D1_toend", "passage",
    ]
    book = Workbook()
    reviewed = book.active
    reviewed.title = "Inimese_40"
    reviewed.append(headings)
    all_rows = book.create_sheet("Koik_1809")
    all_rows.append(headings)

    def comparison(flag, verdict):
        if not verdict:
            return "inimotsus puudub"
        if flag and verdict == "kaetud":
            return "LLM katmata; inimene kaetud"
        if flag and verdict == "katmata":
            return "mõlemad katmata"
        if not flag and verdict == "katmata":
            return "LLM ei märkinud; inimene katmata"
        return "mõlemad kaetud"

    for l in llm:
        rid = l["rule_id"]
        d = det[rid]
        h = human.get(rid, {})
        verdict = h.get("inimese_otsus")
        flags = [bool(l[f"{model}_hallucinated_content"]) for model in
                 ("grok420nr", "sonnet46", "glm53flash")]
        record = [
            rid, h.get("valimi_nr"), verdict, h.get("hindamine"),
            h.get("katmata_osa_voi_markus"), l["llm_rule"],
            flags[0], l["grok420nr_issues"], l["grok420nr_reason"],
            flags[1], l["sonnet46_issues"], l["sonnet46_reason"],
            flags[2], l["glm53flash_issues"], l["glm53flash_reason"],
            *(comparison(flag, verdict) for flag in flags),
            d["D0"], d["D0_tõendid"], d["D1"], d["D1_tõendid"],
            d["D2"], d["D2_tõendid"], d["D3"], d["D3_tõendid"],
            d["D4"], d["D4_tõendid"], d["koondstaatus"],
            d["kõik_lipud"], d["D1_segment"], d["D1_tõendid_segment"],
            l["effective_best_passage"],
        ]
        all_rows.append(record)
        if h:
            reviewed.append(record)

    assert reviewed.max_row == 41 and all_rows.max_row == 1810
    summary = book.create_sheet("Kokkuvote")
    summary.append(["naidik", "vaartus", "tõlgendus"])
    human_rows = list(reviewed.values)[1:]
    ix = {v: i for i, v in enumerate(headings)}
    counts = Counter(row[ix["inimese_allikatoe_otsus"]] for row in human_rows)
    summary.append(["Inimese 40: kaetud", counts["kaetud"], "Sisu allikaga kaetud, mitte reegli vajalikkuse hinnang."])
    summary.append(["Inimese 40: katmata", counts["katmata"], "Vähemalt üks sisuline osa katmata."])
    for name in ("Grok", "Sonnet", "GLM"):
        fp = sum(row[ix[f"{name}_vs_inimene"]] == "LLM katmata; inimene kaetud" for row in human_rows)
        tp = sum(row[ix[f"{name}_vs_inimene"]] == "mõlemad katmata" for row in human_rows)
        summary.append([f"{name}: unsupported vs inimene kaetud", fp,
                        "LLM-vea kandidaat sellel valimil; kontrolli konkreetset põhjendust ja tõendit."])
        summary.append([f"{name}: mõlemad katmata", tp,
                        "Sama binaarne otsus ei tõenda, et põhjendus kattub."])
    scored = [r for r in human_rows if r[ix["D1"]] is not None]
    summary.append(["D1 hinnatud", len(scored), "Ülejäänud ridadel D1 puudub, mitte pass."])
    summary.append(["D1 fail, inimene kaetud", sum(r[ix["D1"]] == "fail" and r[ix["inimese_allikatoe_otsus"]] == "kaetud" for r in scored),
                    "D1 fail ei kinnita üksinda unsupported-content viga."])
    summary.append(["D1 fail, inimene katmata", sum(r[ix["D1"]] == "fail" and r[ix["inimese_allikatoe_otsus"]] == "katmata" for r in scored),
                    "D1 võib sobida järjekorra seadmiseks, mitte lõppotsuseks."])
    summary.append(["D1 pass", sum(r[ix["D1"]] == "pass" for r in scored),
                    "Praegune D1 ei anna 40-valimis positiivseid tõendeid."])
    summary.append(["Metoodiline piir", "18 pimedat + 22 abiga märgendit",
                    "Sama valimiga ei saa sõltumatut täpsust hinnata."])
    summary.append(["D0-D4 ei ole üks mõõdik", "D0 normatiivsus; D1 allikaseos; D2 rollid; D3 detailid; D4 modaalsus",
                    "Võrdle LLM-i konkreetset issue/reason-välja sobiva etapiga."])
    summary.append(["D1 teadaolev piirang", "Parafraasid võivad põhjustada üleliigseid fail-lippe",
                    "Koondfailis pole automaatset LLM-hinnangu ümberlükkamist."])

    style(reviewed, {"F": 75, "I": 80, "L": 80, "O": 80, "W": 60, "Y": 60, "AG": 75})
    style(all_rows)
    style(summary, {"A": 38, "B": 35, "C": 90})
    book.save(OUT)
    print(OUT)
    for row in list(summary.values)[1:]:
        print(row[0], row[1])


if __name__ == "__main__":
    main()
