"""Kas NLI eelduse kitsendamine parandab katvuse tuvastamist?

TAUST. `source_support_joint_evidence_20260924.py` annab NLI-le eelduseks
allikaakna (kuni 1600 marki) ja jarelduseks reegli komponendi. Kontroll naitas,
et sama jareldus saab pika akna vastu 0,001-0,35 ja UHE toetava lause vastu
0,98-0,996. Kaks vaidet vajavad kontrolli:

  1. kas eelduse kitsendamine parandab tapsust,
  2. kas `min(tingimus, tegevus)` on halvem kui ainult `tegevus`
     (varem: 4 juhul 7-st lohistas tingimus miinimumi alla).

Eelmine kontroll tehti 7 real, mis olid valitud VEA jargi - kallutatud valim.
Siin joostakse koik 75 margendatud binaarset rida.

ETALON. Erika 109 margendust failis `cascade_deterministic_review.xlsx` veerus
`erika hinnang`, PARANDATUD: 8 rida, kus silt "not ok" kais reegli kvaliteedi
(ringlik tingimus, loendist uhe punkti valik, minevikufakt, vale vormistus)
mitte katvuse kohta, on siin KAETUD. Kolm paris hallutsinatsiooni jaavad
EI OLE KAETUD. Parandused on kontrollitud tapsotsinguga kogu segmendis.

EELDUSE VALIK. Laused valitakse kattuvuse jargi KOGU REEGLIGA, mitte selle
komponendiga, mille kohta parasjagu kusitakse. Komponendipohine valik oleks
ringjas: valiks iga vaite jaoks just selle lause, mis temaga koige rohkem sonu
jagab, ja paisutaks entailment'i kunstlikult. Sama kallutatus on juba teada
veerus `evidence_text_auto`.

Valjund: out_verify/nli_premise_granularity_20260925.xlsx
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
os.environ["TRANSFORMERS_VERBOSITY"] = "error"

import pandas as pd
import torch
from transformers import pipeline

NLI_MODEL = (r"C:\Users\User\.cache\huggingface\hub\models--facebook--bart-large-mnli"
             r"\snapshots\d7645e127eaf1aefc7862fd59a17a5aa8558b8ce")
OUT = Path("out_verify/nli_premise_granularity_20260925.xlsx")
REVIEW = Path("out_verify/cascade_deterministic_review.xlsx")
EVID = Path("out_verify/source_support_joint_evidence_review_ready_20260924.xlsx")
CASC = Path("out_verify/llm_cascade_grok420nr_vs_sonnet46_vs_glm53flash_evidence_bold.xlsx")

# Kontrollitud tapsotsinguga; vt dokstring.
PARANDA_KAETUD = {
    "DOC2026_01:C000671:R0004",   # RICE 50h - ringlik tingimus, sisu kaetud
    "DOC2026_01:C000541:R0004",   # plain-writing - valib loendist uhe punkti
    "DOC2026_01:C000722:R0005",   # EPA rule development - kirjeldav protsess
    "DOC2026_01:C000562:R0006",   # BABA waivers - minevikufakt reeglina
    "DOC2026_01:C000511:R0010",   # ACR vendors - ringlik tingimus
    "DOC2026_01:C000120:R0001",   # painted surfaces - silt oli "valesti moodustatud"
    "DOC2026_01:C000389:R0014",   # siseohk - valib kolmest meetodist uhe
    "DOC2026_01:C001264:R0017",   # DOE WIPP - allikas sona-sonalt olemas
}
# Jaavad EI OLE KAETUD (kontrollitud tapsotsinguga, paris hallutsinatsioonid):
#   C000642:R0015  QMP "statute/contract/assistance agreement" - ei esine
#   C000665:R0048  universal waste "Subpart C" - ei esine
#   C000643:R0015  QMP sunset "six months" - ei esine; lõigus on ainult KKK kusimus
_IF_THEN = re.compile(r"^\s*IF\s+(.*?)\s+THEN\s+(.*)$", re.I | re.S)
_STOP = set("the a an of for to in on at by with and or that this these those its their is "
            "are was were be been if then else you your we our they them it must should may "
            "shall can will not no as from such any each all when where who which whom has "
            "have had do does did more most other than into about over under".split())


def sisusõnad(t) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", str(t).lower())
            if w not in _STOP and len(w) > 2}


def laused(t) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", str(t or ""))
            if len(s.strip()) > 25]


def kuldsilt(x) -> str:
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return ""
    x = str(x).strip().casefold()
    if not x or x == "nan":
        return ""
    if x.startswith("pole vale"):
        return "kaitstav"
    if x.startswith("kaetud") or x == "ok" or x.startswith("ok, suunamine"):
        return "KAETUD"
    if x.startswith("eviden"):
        return "tõendus puudub"
    return "EI OLE KAETUD"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    rev = pd.read_excel(REVIEW, engine="openpyxl")
    rev["kuld"] = rev["erika hinnang"].map(kuldsilt)
    ev = pd.read_excel(EVID, sheet_name="Koik_1809", engine="openpyxl")
    casc = pd.read_excel(CASC, usecols=["rule_id", "segment_text"], engine="openpyxl")

    d = (rev.loc[rev.kuld != "", ["rule_id", "kuld", "erika hinnang", "llm_rule"]]
         .merge(ev[["rule_id", "min_component_nli", "condition_nli", "action_nli"]], on="rule_id")
         .merge(casc, on="rule_id", how="left"))
    d = d[d.kuld.isin(["KAETUD", "EI OLE KAETUD"])].copy()
    d["etalon"] = d.apply(
        lambda r: "KAETUD" if r.rule_id in PARANDA_KAETUD else r.kuld, axis=1)
    print(f"[nli] binaarseid ridu: {len(d)}   "
          f"etalon KAETUD {int((d.etalon=='KAETUD').sum())}, "
          f"EI OLE {int((d.etalon=='EI OLE KAETUD').sum())}")

    clf = pipeline("text-classification", model=NLI_MODEL, tokenizer=NLI_MODEL,
                   top_k=None, truncation=True, max_length=512,
                   device=0 if torch.cuda.is_available() else -1)

    def entail(eeldus: str, järeldus: str) -> float:
        if not eeldus.strip() or not järeldus.strip():
            return 0.0
        out = clf({"text": eeldus[:2000], "text_pair": järeldus[:1000]})
        sildid = out[0] if isinstance(out[0], list) else out
        return {str(x["label"]).lower(): float(x["score"])
                for x in sildid}.get("entailment", 0.0)

    read = []
    for n, r in enumerate(d.itertuples(), 1):
        if n % 15 == 0:
            print(f"[nli] {n}/{len(d)} ...", flush=True)
        m = _IF_THEN.match(str(r.llm_rule or ""))
        tingimus = (m.group(1) if m else "").strip()
        tegevus = (m.group(2) if m else str(r.llm_rule or "")).strip()
        seg = str(r.segment_text or "")
        ls = laused(seg)
        # Eeldus valitakse KOGU reegli jargi - mitte komponendi jargi.
        reegli_sõnad = sisusõnad(r.llm_rule)
        hinnatud = sorted(((len(reegli_sõnad & sisusõnad(s)), i, s)
                           for i, s in enumerate(ls)), reverse=True)
        top1 = hinnatud[0][2] if hinnatud else ""
        top3 = " ".join(s for _, _, s in sorted(hinnatud[:3], key=lambda z: z[1]))
        eeldused = {"aken1600": seg[:1600], "kolm_lauset": top3, "üks_lause": top1}
        kirje = {"rule_id": r.rule_id, "etalon": r.etalon,
                 "erika_algne": getattr(r, "_3"), "salvestatud_min_nli": r.min_component_nli}
        for nimi, eeldus in eeldused.items():
            c = entail(eeldus, tingimus) if tingimus else None
            a = entail(eeldus, tegevus)
            kirje[f"{nimi}_tingimus"] = round(c, 4) if c is not None else None
            kirje[f"{nimi}_tegevus"] = round(a, 4)
            kirje[f"{nimi}_min"] = round(min(x for x in (c, a) if x is not None), 4)
        read.append(kirje)

    t = pd.DataFrame(read)

    kokku = []
    for eeldus in ("aken1600", "kolm_lauset", "üks_lause"):
        for komp in ("min", "tegevus"):
            c = f"{eeldus}_{komp}"
            üle, all_ = t[t[c] >= 0.7], t[t[c] < 0.4]
            kokku.append({
                "eeldus": eeldus, "komponent": komp,
                "n_üle_0.7": len(üle),
                "täpsus_KAETUD": round((üle.etalon == "KAETUD").mean(), 4) if len(üle) else None,
                "n_alla_0.4": len(all_),
                "täpsus_EI_OLE": round((all_.etalon == "EI OLE KAETUD").mean(), 4) if len(all_) else None,
                "katmata_keskel": len(t) - len(üle) - len(all_),
            })
    k = pd.DataFrame(kokku)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(OUT, engine="openpyxl") as w:
        k.to_excel(w, sheet_name="Kokkuvõte", index=False)
        t.to_excel(w, sheet_name="Read_75", index=False)
        for ws in w.book:
            ws.freeze_panes = "A2"
            ws.auto_filter.ref = ws.dimensions
    print("\n" + k.to_string(index=False))
    print(f"\n[nli] -> {OUT}")


if __name__ == "__main__":
    main()
