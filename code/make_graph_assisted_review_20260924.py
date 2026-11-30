"""Compact helper for the 22 unfinished human rows; never alters gold workbook."""
from pathlib import Path
import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill

ROOT=Path(__file__).resolve().parent/"out_verify"
INPUT=ROOT/"source_support_graph_nli_triage_40_20260924.xlsx"
OUTPUT=ROOT/"source_support_graph_assisted_remaining_22_20260924.xlsx"


def main():
    data=pd.read_excel(INPUT,sheet_name="Koik_40")
    unlabeled=data.loc[data.kasutaja_otsus_ainult_valideerimiseks.isna()].copy()
    assert len(unlabeled)==22
    both_high=unlabeled.condition_nli_entailment.ge(.8)&unlabeled.action_nli_entailment.ge(.8)
    no_critical=(unlabeled.kriitilised_arvud_puuduvad_loikudes.isna()
                 &~unlabeled.eituse_kontroll.eq("critical_token_review"))
    unlabeled["kiire_katvuse_kandidaat"]=(unlabeled.graafi_tervik_kandidaat.fillna(False)
                                      |(both_high&no_critical))
    unlabeled["miks"]=""
    unlabeled.loc[unlabeled.graafi_tervik_kandidaat.fillna(False),"miks"]="täpne tegija–tegevuse graafivaste"
    unlabeled.loc[~unlabeled.graafi_tervik_kandidaat.fillna(False)&both_high&no_critical,"miks"]="tingimus ja tegevus eraldi NLI-s tugevalt kaetud"
    unlabeled.loc[unlabeled.valimi_nr.eq("S33"),"miks"]+="; KONTROLLI: allikas ütleb, et nõudeid mainitakse, reegel ütleb must be followed"
    unlabeled["tingimuse_toend"]=(unlabeled.condition_vastavad_allikalaused
        .combine_first(unlabeled.condition_best_source_window))
    unlabeled["tegevuse_toend"]=(unlabeled.action_vastavad_allikalaused
        .combine_first(unlabeled.action_best_source_window))
    # A blank graph phrase is represented as NaN in pandas, so the NLI window
    # remains visible even when a predicate itself had no exact match.
    for part in ("condition","action"):
        col="tingimuse_toend" if part=="condition" else "tegevuse_toend"
        unlabeled[col]=unlabeled[col].where(unlabeled[col].fillna("").str.strip().ne(""),
                                          unlabeled[part+"_best_source_window"])
    columns=["valimi_nr","rule_id","LLM_reegel","kiire_katvuse_kandidaat","miks",
             "tingimuse_toend","tegevuse_toend","condition_nli_entailment","action_nli_entailment",
             "graafi_tervik_kandidaat","llm_vote_count"]
    quick=unlabeled.loc[unlabeled.kiire_katvuse_kandidaat,columns].copy()
    remaining=unlabeled.loc[~unlabeled.kiire_katvuse_kandidaat,columns].copy()
    assert len(quick)==7 and len(remaining)==15
    guidance=pd.DataFrame([
        ("Eesmärk","See fail aitab 22 tühja rida üle vaadata; algset source_support_human_sample_40_20260924.xlsx faili ei ole muudetud."),
        ("Kiired 7","Väited näivad allikaga kaetud. Palun kinnita ise algse töövihiku Hinda_40 lehel; ära jäta inimstandardisse masinahinnangut."),
        ("S33","Eriline modaalsusküsimus: allikas mainib TSCA PCB nõudeid, reegel nõuab nende järgimist. Kontrolli eraldi."),
        ("Ülejäänud 15","Graaf/NLI ei andnud piisavat katvustõendit. See ei ole katmata-sisu otsus."),
        ("Valideerimine","18 salvestatud hinnangus kattus abisignaal 8/11 kaetud ja 0/7 katmata ridadega. Valim on väike ning ei anna üldistatavat täpsust."),
    ],columns=["teema","juhis"])
    with pd.ExcelWriter(OUTPUT,engine="openpyxl") as writer:
        quick.to_excel(writer,sheet_name="Kinnita_7",index=False)
        remaining.to_excel(writer,sheet_name="Ulejaanud_15",index=False)
        guidance.to_excel(writer,sheet_name="Juhend",index=False)
        for sheet in writer.book:
            sheet.freeze_panes="C2"
            sheet.auto_filter.ref=sheet.dimensions
            for cell in sheet[1]:
                cell.font=Font(bold=True,color="FFFFFF")
                cell.fill=PatternFill("solid",fgColor="305496")
            for column in sheet.columns:
                sheet.column_dimensions[column[0].column_letter].width=52 if column[0].column_letter in {"C","E","F","G"} else 23
            for row in sheet.iter_rows(min_row=2):
                for cell in row:
                    cell.alignment=Alignment(wrap_text=True,vertical="top")
    print(OUTPUT)
    print("quick",quick.valimi_nr.tolist())
    print("remaining",len(remaining))


if __name__=="__main__":
    main()
