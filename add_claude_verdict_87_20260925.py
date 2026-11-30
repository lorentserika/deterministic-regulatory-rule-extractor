"""Claude'i katvushinnang 87 reale, kus Grok utles unsupported ja NLI < 0.4.

Meetod sama mis 81 rea puhul: iga reegel loeti KOGU SEGMENDI vastu (mitte
kärbitud toendusakna vastu); sisusonade jargi otsiti segmendist koik laused
>=2 kattuvusega. Kuus kahtlast juhtu kontrolliti eraldi tapsotsinguga
("region 4", "war05i000", "observer", "six month" jt).

TULEMUS: 85 / 87 KAETUD, 2 katmata.

MOLEMAD VEAD ON SAMA KLASS: eitav loendikirje pealkirja alt on valesti
parsitud. Lahtetekstis on pealkiri nagu "What The International Visitors
Program Does Not Do:" voi noudeloend "Not be purchased or otherwise subsidized
with other federal funds." Mudel votab kirje, EEMALDAB eituse ja teeb sellest
tingimuse, siis taastab eituse jarelduses. Tulemus on iseendale vasturaakiv
"IF X THEN NOT X" ja TINGIMUS VAIDAB SEDA, MIDA ALLIKAS EITAB.

Sisu (jareldus) on molemal juhul allikas olemas; katmata on TINGIMUS.

NB KALIBREERIMISE KOHTA. Etaloni 109 margendust parinevad kihist, kus KOIK
KOLM hindajat utlesid not_ok. Seal andis NLI < 0.4 katmatuse tapsuseks 77,4%.
Siin, Groki-ainsas kihis, on see 2/87 = 2,3%. Tapsus EI KANDU kihtide vahel -
baasmaar on hoopis teine. Seda ei tohi artiklis uldistada.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

P = Path("out_verify/grok_only_adjudication_20260925.xlsx")
LEHT = "Otsustamiseks"

KATMATA = {
    "DOC2026_01:C002053:R0026":
        "TINGIMUS vaidab vastupidist: allikas on pealkiri 'What The International "
        "Visitors Program Does Not Do:' ja kirje 'Arrange meetings at agencies or "
        "organizations other than EPA.' Reegel teeb sellest 'IF the IVP arranges "
        "meetings ... THEN it must not arrange meetings ...' - eitus eemaldati "
        "tingimuse loomiseks ja taastati jarelduses.",
    "DOC2026_01:C001858:R0042":
        "Sama klass: allikas on noudeloendi eitav kirje 'Not be purchased or "
        "otherwise subsidized with other federal funds.' Reegel teeb sellest "
        "'IF a replacement bus is purchased with other federal funds THEN it must "
        "not be purchased ...' - iseendale vasturaakiv tingimus.",
}


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    book = pd.read_excel(P, sheet_name=None, engine="openpyxl")
    d = book[LEHT].copy()
    siht = d.min_component_nli < 0.4
    print(f"[87] leht '{LEHT}': {len(d)} rida, neist NLI<0.4: {int(siht.sum())}")
    if int(siht.sum()) != 87:
        raise SystemExit("ootasin 87 rida")

    for c in ("claude_kaetus", "claude_põhjendus"):
        if c not in d.columns:
            d[c] = ""
    d.loc[siht, "claude_kaetus"] = "KAETUD"
    for rid, põhjus in KATMATA.items():
        rida = d.rule_id == rid
        if not rida.any():
            raise SystemExit(f"ei leidnud rida {rid}")
        d.loc[rida, "claude_kaetus"] = "EI OLE KAETUD"
        d.loc[rida, "claude_põhjendus"] = põhjus

    book[LEHT] = d
    with pd.ExcelWriter(P, engine="openpyxl") as w:
        for nimi, leht in book.items():
            leht.to_excel(w, sheet_name=nimi, index=False)
        for ws in w.book:
            ws.freeze_panes = "A2"
        ws = w.book[LEHT]
        for cell in ws[1]:
            if cell.value in {"allikas_ülevaatuseks", "llm_rule", "grok420nr_reason",
                              "claude_põhjendus"}:
                ws.column_dimensions[cell.column_letter].width = 62

    s = d[siht]
    print(f"  KAETUD        : {int((s.claude_kaetus=='KAETUD').sum())}")
    print(f"  EI OLE KAETUD : {int((s.claude_kaetus=='EI OLE KAETUD').sum())}")
    print(f"\n-> {P}")


if __name__ == "__main__":
    main()
