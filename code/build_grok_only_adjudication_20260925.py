"""Otsustustabel ridadele, kus AINULT Grok ütles "unsupported".

Strateegia on valitud KALIBREERIMISEGA 109 inimmärgenduse vastu, mitte
intuitsiooniga. Märgendused on failis `cascade_deterministic_review.xlsx`
veerus `erika hinnang` ja katavad kihi, kus koik kolm hindajat utlesid not_ok.

MIDA KALIBREERIMINE NAITAS (KAETUD n=32 vs EI OLE KAETUD n=43):

    signaal                 KAETUD   EI OLE KAETUD
    min_component_nli        0.928       0.240      <- ainus, mis eristab
    condition_nli            0.928       0.409
    best_bge_cosine          0.835       0.850      <- EI eristu
    graph_all_components      6.2%        4.7%      <- EI eristu
    graph_anchor             31.2%       39.5%      <- poordvordeline

Seetottu: BGE ja graaf on tabelis TOENDINA, aga nad EI OSALE jarjestuses ega
otsustusreeglis. Nende nouemine kokkulangema jataks 94% lahendamata pohjusel,
mis ei ole tõenduse puudumine, vaid signaali kasutus.

NLI UKSI EI KANNA OTSUST VALJA:
    NLI >= 0.7 -> "kaetud"      tapsus 65.6%
    NLI <  0.4 -> "ei ole"      tapsus 77.4%
Seega NLI JARJESTAB, inimene otsustab. Automaatset verdikti ei kirjutata.

SEGAV TEGUR, mis eraldatakse ESIMESENA: rühmal "tõendus puudub" (n=22) on NLI
mediaan 0.013. Madal NLI tahendab seal "allikaakent ei leitud", mitte "allikas
ei toeta". Eraldaja on NLI-st soltumatu ja 109 margenduse peal taiuslik:
    evidence_match in {weak_auto_match, no_match}  ->  22/22 tabatud, 0 vale.

Valjund: out_verify/grok_only_adjudication_20260925.xlsx
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

OUT = Path("out_verify/grok_only_adjudication_20260925.xlsx")
REVIEW = Path("out_verify/cascade_deterministic_review.xlsx")
EVID = Path("out_verify/source_support_joint_evidence_review_ready_20260924.xlsx")
RETRIEVAL_FAIL = {"weak_auto_match", "no_match"}
NLI_HIGH, NLI_LOW = 0.70, 0.40


def kuldsilt(x) -> str:
    """Inimmargendus katvuse skaalale. Sildid on vabatekst, seega prefiksid.

    NB: `x or ""` EI puu NaN-i kinni - NaN on toevaartuselt tone ja `str(nan)`
    annab "nan", mis kukuks labi viimasesse harru ja margiks KOIK margendamata
    read "EI OLE KAETUD" pahe. Seepärast eksplitsiitne NaN-kontroll.
    """
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return ""
    x = str(x).strip().casefold()
    if not x or x == "nan":
        return ""
    if x.startswith("pole vale"):
        return "kaitstav, mitte otsene"
    if x.startswith("kaetud") or x == "ok" or x.startswith("ok, suunamine"):
        return "KAETUD"
    if x.startswith("eviden"):
        return "tõendus puudub"
    return "EI OLE KAETUD"


def tõene(s: pd.Series) -> pd.Series:
    return s.astype(str).str.strip().str.casefold().isin({"true", "1", "jah", "yes"})


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    rev = pd.read_excel(REVIEW, engine="openpyxl")
    ev = pd.read_excel(EVID, sheet_name="Koik_1809", engine="openpyxl")

    rev["kuld"] = rev["erika hinnang"].map(kuldsilt)
    kuld = rev.loc[rev.kuld != "", ["rule_id", "kuld", "erika hinnang"]]
    print(f"[grok] inimmärgendusi: {len(kuld)}")

    d = ev.merge(rev[["rule_id", "kuld", "erika hinnang", "evidence_match",
                      "kõik_lipud", "D1_tõendid", "D4_tõendid"]],
                 on="rule_id", how="left")

    siht = tõene(d.grok_unsupported) & ~tõene(d.sonnet_unsupported) & ~tõene(d.glm_unsupported)
    s = d[siht].copy()
    print(f"[grok] ainult Grok unsupported: {len(s)}")

    # 1. Otsingu torked ENNE igasugust otsustamist.
    s["otsingu_tõrge"] = s.evidence_match.astype(str).isin(RETRIEVAL_FAIL)

    # 2. NLI jarjestab. Silt utleb, kumb pool NLI on - MITTE mis on tõsi.
    def suund(v):
        if pd.isna(v):
            return "NLI puudub"
        if v >= NLI_HIGH:
            return f"NLI VAIDLEB Grokile vastu (>={NLI_HIGH}; ajalooline täpsus 66%)"
        if v < NLI_LOW:
            return f"NLI NÕUSTUB Grokiga (<{NLI_LOW}; ajalooline täpsus 77%)"
        return "NLI keskmine – ei kaldu kummalegi poole"
    s["nli_suund"] = s.min_component_nli.map(suund)

    # Skaala on TAPSELT sama mis 109 kuldmargendusel, muidu ei saa uut
    # partiid vana vastu moota. Ainult katvus, mitte deontiline joud.
    s["inim_kaetus"] = ""   # KAETUD / EI OLE KAETUD / kaitstav, mitte otsene / tõendus puudub
    s["inim_põhjendus"] = ""

    # AINULT SEMANTILINE KATVUS. Kas allikas kannab reegli sisu - mitte kas
    # deontiline joud on oige. Seepärast ei ole siin D4/modaalsuse veerge ega
    # lipuveerge: need moodavad teist asja ja segaksid sildi ara.
    #
    # Groki pohjendus on KOIGE VIIMANE veerg meelega. Ta segab katvuse ja jou
    # ("descriptive statement into an obligation"), nii et eespool ankurdaks ta
    # katvuse otsuse valele moootmele. Loe allikas -> reegel -> alles siis tema.
    veerud = ["rule_id", "segment_id", "nli_suund",
              "min_component_nli", "condition_nli", "action_nli",
              "allikas_ülevaatuseks", "llm_rule",
              "inim_kaetus", "inim_põhjendus",
              "grok420nr_reason"]
    veerud = [c for c in veerud if c in s.columns]

    tõrked = s[s.otsingu_tõrge].sort_values("min_component_nli")
    otsust = s[~s.otsingu_tõrge].sort_values("min_component_nli")
    # Eraldi leht koige informatiivsemale rühmale: Grok utleb "unsupported",
    # NLI utleb, et allikas toetab. Tugevaim vastuolu enne -> kahanevalt.
    vaidleb = otsust[otsust.min_component_nli >= NLI_HIGH].sort_values(
        "min_component_nli", ascending=False)

    # Etalon: 109 margendust koos samade signaalidega.
    et = d[d.kuld.fillna("") != ""].copy()
    et_veerud = ["rule_id", "kuld", "erika hinnang",
                 "min_component_nli", "condition_nli",
                 "allikas_ülevaatuseks", "llm_rule"]
    et_veerud = [c for c in et_veerud if c in et.columns]

    b = et[et.kuld.isin(["KAETUD", "EI OLE KAETUD"])]
    def täpsus(mask_all, positiiv):
        sub = b[mask_all(b)]
        return (len(sub), (sub.kuld == positiiv).sum(),
                (sub.kuld == positiiv).mean() if len(sub) else float("nan"))
    n_h, k_h, p_h = täpsus(lambda x: x.min_component_nli >= NLI_HIGH, "KAETUD")
    n_l, k_l, p_l = täpsus(lambda x: x.min_component_nli < NLI_LOW, "EI OLE KAETUD")

    kal = pd.DataFrame([
        ("Inimmärgendusi kokku", len(kuld)),
        ("… KAETUD", int((et.kuld == "KAETUD").sum())),
        ("… EI OLE KAETUD", int((et.kuld == "EI OLE KAETUD").sum())),
        ("… kaitstav, mitte otsene", int((et.kuld == "kaitstav, mitte otsene").sum())),
        ("… tõendus puudub", int((et.kuld == "tõendus puudub").sum())),
        ("Märgendused on kihist, kus KÕIK KOLM hindajat ütlesid not_ok", 246),
        ("-> üksmeelne tagasilükkamine oli VALE vähemalt",
         f"{int((et.kuld=='KAETUD').sum())} / {len(kuld)} = "
         f"{int((et.kuld=='KAETUD').sum())/max(len(kuld),1):.1%}"),
        (f"NLI >= {NLI_HIGH} ennustab KAETUD", f"{k_h}/{n_h} = {p_h:.1%}"),
        (f"NLI <  {NLI_LOW} ennustab EI OLE KAETUD", f"{k_l}/{n_l} = {p_l:.1%}"),
        ("Otsingu tõrke eraldaja (weak/no_match) tabas", "22/22, valepositiive 0"),
        ("Ainult Grok unsupported", int(siht.sum())),
        ("… neist otsingu tõrkeid", int(s.otsingu_tõrge.sum())),
        ("… neist otsustamiseks", int((~s.otsingu_tõrge).sum())),
        ("-> eraldi lehel: NLI vaidleb Grokile vastu",
         int((otsust.min_component_nli >= NLI_HIGH).sum())),
    ], columns=["näitaja", "väärtus"])

    juh = pd.DataFrame([
        ("Mida hinnatakse", "AINULT SEMANTILINE KATVUS: kas lähtetekst kannab reegli sisu. MITTE see, kas deontiline jõud on õige. Jõu muutus (kirjeldus -> kohustus) on eraldi mõõde ja seda siin ei hinnata - vajadusel kirjuta see inim_põhjendus veergu."),
        ("Mida see tabel EI tee", "Ei anna automaatset verdikti. Ükski veerg ei ütle, kas reegel on kaetud."),
        ("Groki põhjendus on viimane veerg", "Meelega. Tema sõnastus segab katvuse ja jõu (\"descriptive statement into an obligation\"), nii et eespool ankurdaks ta otsuse valele mõõtmele. Loe allikas -> reegel -> alles siis tema."),
        ("Otsingu_tõrked", "evidence_match on weak_auto_match või no_match: allikaakent ei leitud. "
                           "Siin ei ole hindajate eriarvamust - siin on otsingu probleem. "
                           "Madal NLI EI tõenda katmatust. Lahendus on parem allikaotsing, mitte hinnang."),
        ("Otsustamiseks", "NLI JÄRJESTAB read; ta ei otsusta. Ajalooline täpsus on veerus nli_suund."),
        ("Miks BGE ja graaf ei järjesta", "109 märgenduse peal nad ei eristanud KAETUD ja EI OLE KAETUD rühma "
                                          "(BGE 0.835 vs 0.850; graph_anchor 31% vs 40% - pöördvõrdeline). "
                                          "Nad on tabelis tõendina, mida inimene võib vaadata."),
        ("Groki põhjendus", "grok420nr_issues ja grok420nr_reason on tema enda sõnastus. "
                            "Kontrolli seda allika vastu, mitte vastupidi."),
        ("inim_kaetus", "KAETUD / EI OLE KAETUD / kaitstav / ebaselge. Sama skaala mis etalonis, "
                        "et uut partiid saaks vana vastu mõõta."),
        ("Etalon_109", "Varasemad märgendused koos samade signaalidega. Kasuta kalibreerimise "
                       "kontrollimiseks ja piiripealsete juhtude võrdluseks."),
    ], columns=["teema", "selgitus"])

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(OUT, engine="openpyxl") as w:
        kal.to_excel(w, sheet_name="Kokkuvõte", index=False)
        vaidleb[veerud].to_excel(w, sheet_name="NLI_vaidleb_Grokile", index=False)
        otsust[veerud].to_excel(w, sheet_name="Otsustamiseks", index=False)
        tõrked[veerud].to_excel(w, sheet_name="Otsingu_tõrked", index=False)
        et[et_veerud].to_excel(w, sheet_name="Etalon_109", index=False)
        juh.to_excel(w, sheet_name="Juhend", index=False)
        from openpyxl.worksheet.datavalidation import DataValidation
        skaala = DataValidation(
            type="list", allow_blank=True,
            formula1='"KAETUD,EI OLE KAETUD,kaitstav mitte otsene,tõendus puudub,ebaselge"')
        for nimi in ("NLI_vaidleb_Grokile", "Otsustamiseks", "Otsingu_tõrked"):
            ws = w.book[nimi]
            ws.add_data_validation(skaala)
            for cell in ws[1]:
                if cell.value == "inim_kaetus":
                    skaala.add(f"{cell.column_letter}2:{cell.column_letter}{ws.max_row}")
        for ws in w.book:
            ws.freeze_panes = "A2"
            ws.auto_filter.ref = ws.dimensions
        for ws in (w.book["NLI_vaidleb_Grokile"], w.book["Otsustamiseks"],
                   w.book["Otsingu_tõrked"], w.book["Etalon_109"]):
            for cell in ws[1]:
                if cell.value in {"allikas_ülevaatuseks", "llm_rule", "grok420nr_reason"}:
                    ws.column_dimensions[cell.column_letter].width = 70
                elif cell.value in {"nli_suund", "grok420nr_issues", "erika hinnang"}:
                    ws.column_dimensions[cell.column_letter].width = 34

    print(kal.to_string(index=False))
    print(f"\n[grok] -> {OUT}")
    print("\nnli_suund jaotus (otsustamiseks):")
    print(otsust.nli_suund.value_counts().to_string())


if __name__ == "__main__":
    main()
