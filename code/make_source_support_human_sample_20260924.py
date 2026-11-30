"""Blind, reproducible 40-rule human sample for source coverage only.

Eight strata = LLM unsupported-content vote count (0..3) x diagnostic NLI
support-candidate (yes/no). Five random rules per stratum. The reviewer sheet
does not expose machine/judge labels; metadata and sampling weights are separate.
"""
import json
from pathlib import Path

import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

from retrieve_flagged_source_passages_20260924 import retrieve

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out_verify/source_support_human_sample_40_20260924.xlsx"
BASE = ROOT / "out_verify/source_support_llm_nli_comparison_20260924.xlsx"
FOLLOWUP = ROOT / "out_verify/source_support_llm_fulltext_comparison_20260924.xlsx"
SOURCE_INDEX = ROOT / "out_verify/current_1809_nli_audit_translated_foreign_nli_final_20260924.xlsx"
SEGMENTS = ROOT / "out_v1/segments.jsonl"
SEED = 20260924
PER_CELL = 5


def load_segments(ids):
    found = {}
    with SEGMENTS.open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            if row["segment_id"] in ids:
                found[row["segment_id"]] = row["text"]
    assert len(found) == len(ids), "Canonical source missing for sampled rule"
    return found


def main():
    base = pd.read_excel(BASE, sheet_name="Reeglid_1809")
    follow = pd.read_excel(FOLLOWUP, sheet_name="Reeglid_445")
    source_index = pd.read_excel(SOURCE_INDEX, usecols=["rule_id", "segment_id"])
    assert len(base) == 1809 and base.rule_id.is_unique
    base = base.merge(source_index, on="rule_id", validate="one_to_one")
    flags = [c for c in base if c.endswith("_hallucinated_content")]
    base["llm_vote_count"] = base[flags].fillna(False).astype(bool).sum(axis=1)
    base = base.merge(follow[["rule_id", "any_support_candidate"]],
                      on="rule_id", how="left", validate="one_to_one")
    base["diagnostic_support_candidate"] = base.any_support_candidate.fillna(
        base.effective_nli_status.eq("supported")).astype(bool)
    base["stratum"] = base.llm_vote_count.astype(str) + "_" + base.diagnostic_support_candidate.map({True:"support", False:"doubt"})
    pieces, population = [], []
    for votes in range(4):
        for support in (False, True):
            pool = base.loc[base.llm_vote_count.eq(votes) & base.diagnostic_support_candidate.eq(support)]
            assert len(pool) >= PER_CELL, f"Too few rules: {votes}, {support}"
            selected = pool.sample(n=PER_CELL, random_state=SEED + 10*votes + int(support))
            pieces.append(selected)
            population.append({"llm_vote_count": votes, "diagnostic_support_candidate": support,
                               "population_n": len(pool), "sample_n": PER_CELL,
                               "design_weight": len(pool)/PER_CELL})
    sample = pd.concat(pieces).sample(frac=1, random_state=SEED).reset_index(drop=True)
    assert len(sample) == 40 and sample.rule_id.is_unique
    sample.insert(0, "sample_no", [f"S{i:02d}" for i in range(1, 41)])
    segments = load_segments(set(sample.segment_id))
    blind, metadata, fulltext = [], [], []
    weights = {(r["llm_vote_count"], r["diagnostic_support_candidate"]):r["design_weight"]
               for r in population}
    for _, row in sample.iterrows():
        text = segments[row.segment_id]
        passages = retrieve(row.llm_rule, text, count=3)
        blind.append({"valimi_nr": row.sample_no, "rule_id": row.rule_id,
                      "LLM_reegel": row.llm_rule,
                      "allika_loik_1": passages[0][0] if len(passages)>0 else "",
                      "allika_loik_2": passages[1][0] if len(passages)>1 else "",
                      "allika_loik_3": passages[2][0] if len(passages)>2 else "",
                      "segmendi_id": row.segment_id,
                      "täisteksti_lõikude_arv": (len(text)+11999)//12000,
                      "sinu_otsus": "", "katmata_reegliosa": "", "kommentaar": ""})
        metadata.append({"valimi_nr":row.sample_no,"rule_id":row.rule_id,
                         "llm_vote_count":int(row.llm_vote_count),
                         "diagnostic_support_candidate":bool(row.diagnostic_support_candidate),
                         "stratum":row.stratum,
                         "population_n":int(len(base.loc[base.stratum.eq(row.stratum)])),
                         "sample_n":PER_CELL,
                         "design_weight":weights[(int(row.llm_vote_count), bool(row.diagnostic_support_candidate))],
                         **{c:bool(row[c]) for c in flags},
                         "original_nli_status":row.effective_nli_status})
        for idx in range(0, len(text), 12000):
            fulltext.append({"valimi_nr":row.sample_no,"rule_id":row.rule_id,
                             "segmendi_id":row.segment_id,
                             "loigu_nr":idx//12000+1,
                             "lahtetekst":text[idx:idx+12000]})
    guide = pd.DataFrame([
        ("Ülesanne", "Hinda ainult, kas reegli SISU on allikaga kaetud; ära hinda, kas reegel oleks üldse pidanud tekkima."),
        ("kaetud", "Kõik sisulised väited, sh tingimus, tegevus, ELSE, tegija, modaalsus, eitus, arvud ja piirangud on allikast põhjendatavad; täpne sõnastus ei pea kattuma."),
        ("katmata", "Vähemalt üks sisuline väide ei leia pärast täisteksti kontrolli allikast tuge või on sellega vastuolus. Märgi katmata osa."),
        ("ebakindel", "Tõend või tähendus jääb ebaselgeks. Ära sunni binaarset otsust."),
        ("Tõendiotsing", "Hinda_40 lehel on kolm automaatselt leitud lõiku. Kui neist ei piisa, vaata sama valimi_nr järgi Täistekst_40 lehelt kogu lähtesegmenti."),
        ("Pime hindamine", "LLM ja NLI hinnangud on eraldi Meta_40 lehel, et need ei mõjutaks sinu esmast otsust."),
        ("Valim", "Juhuslik kihiline valim fikseeritud seemnega 20260924: 5 reeglit igast 8 kihist. Ära arvuta toorprotsenti ilma Meta_40 kaaludeta."),
    ],columns=["teema","juhis"])
    with pd.ExcelWriter(OUT, engine="openpyxl") as writer:
        pd.DataFrame(blind).to_excel(writer, sheet_name="Hinda_40", index=False)
        pd.DataFrame(fulltext).to_excel(writer, sheet_name="Taustatekst_40", index=False)
        pd.DataFrame(metadata).to_excel(writer, sheet_name="Meta_40", index=False)
        pd.DataFrame(population).to_excel(writer, sheet_name="Valimi_jaotus", index=False)
        guide.to_excel(writer, sheet_name="Juhend", index=False)
        for sheet in writer.book:
            sheet.freeze_panes="C2"
            sheet.auto_filter.ref=sheet.dimensions
            sheet.row_dimensions[1].height=32
            for cell in sheet[1]:
                cell.font=Font(bold=True,color="FFFFFF")
                cell.fill=PatternFill("solid",fgColor="305496")
            for col in sheet.columns:
                letter=col[0].column_letter
                sheet.column_dimensions[letter].width=55 if letter in ("C","D","E","F") else 25
        ws=writer.book["Hinda_40"]
        ws.column_dimensions["I"].width=18
        for row in ws.iter_rows(min_row=2):
            for cell in row:
                cell.alignment=Alignment(wrap_text=True,vertical="top")
        dv=DataValidation(type="list",formula1='"kaetud,katmata,ebakindel"',allow_blank=True)
        dv.error="Vali kaetud, katmata või ebakindel."
        dv.errorTitle="Vigane otsus"
        dv.showErrorMessage=True
        ws.add_data_validation(dv)
        dv.add("I2:I41")
    print(OUT)
    print("sample", len(sample), "fulltext chunks", len(fulltext), "population strata", population)


if __name__=="__main__":
    main()
