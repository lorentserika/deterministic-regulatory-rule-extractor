"""Lisa Claude'i katvushinnang lehele NLI_vaidleb_Grokile.

Hinnang on antud KOGU SEGMENDI vastu (mediaan 8154 marki), mitte kärbitud
tõendusakna vastu. Meetod: iga reegli sisusonade jargi otsiti segmendist koik
laused >=2 kattuvusega ja need loeti labi. Kaks kahtlast juhtu kontrolliti
eraldi tapsotsinguga segmendis ("are you human", "equitable factors",
"settlor/cooperate", "exemptions for safety").

TULEMUS: 81 / 81 on semantiliselt KAETUD. Groki `hallucinated_content` ei pea
katvusvaitena paika UHELGI real.

See EI tahenda, et reeglid on head. ~25 real on paris defekt, aga see ei ole
katvus:
  ringlik        tingimus ja jareldus on sama lause (IF X THEN X)
  navigatsioon   vormivali voi lingisilt, korrektselt kaetud, sisutu normina
  minevikuvorm   uhekordne fakt/aruanne tingimusreeglina
  joud lisatud   kirjeldus -> kohustus (see on D4, mitte katvus)

Veerg `claude_kontrolli` margib read, kus MINU jareldus ulatus ule lausepiiri
voi noudis anafoori lahendamist - seal on minu eksimise risk suurim ja need
tasub esimesena ule vaadata.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

P = Path("out_verify/grok_only_adjudication_20260925.xlsx")
LEHT = "NLI_vaidleb_Grokile"

# Jarjekorranumbrid lehel (NLI kahanevalt), nii nagu need labi loeti.
RINGLIK = {3, 5, 6, 17, 20, 29, 30}
NAVIGATSIOON = {7, 9, 13, 24, 27, 43, 51, 57, 66, 74, 80, 81}
MINEVIK = {10, 16, 22, 61}
JÕUD_LISATUD = {1, 2, 14, 15, 25, 49, 55, 69, 77}
# Siin ulatus minu jareldus ule lausepiiri voi noudis anafoori lahendamist.
KONTROLLI = {
    4:  "lisa 'RCRA, Superfund, state clean-up' tuleb KÕRVALLAUSEST",
    8:  "reegel valib loendist ÜHE punkti neljast ja esitab selle sisuna",
    26: "tingimus ja tegevus on KAHEST eri lausest",
    50: "'even hotter' + '45°C' on kahest lausest; anafoor lahendatud",
    63: "kaks eri kirjet samast loendist liidetud üheks reegliks",
    70: "ELSE 'exemptions for safety' on lause lõpus, aknast väljas",
    79: "kaks lauset liidetud: 'contain provisions requiring' + 'can also require'",
}


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    book = pd.read_excel(P, sheet_name=None, engine="openpyxl")
    d = book[LEHT].copy()
    if len(d) != 81:
        raise SystemExit(f"ootasin 81 rida, on {len(d)}")

    nr = pd.Series(range(1, len(d) + 1), index=d.index)
    d["claude_kaetus"] = "KAETUD"

    def defekt(i: int) -> str:
        osad = []
        if i in RINGLIK:
            osad.append("ringlik (IF X THEN X)")
        if i in NAVIGATSIOON:
            osad.append("navigatsioon/vormiväli")
        if i in MINEVIK:
            osad.append("minevikuvorm, ühekordne fakt")
        if i in JÕUD_LISATUD:
            osad.append("jõud lisatud (kirjeldus -> kohustus)")
        return "; ".join(osad)

    d["claude_defekt_mitte_katvus"] = nr.map(defekt)
    d["claude_kontrolli"] = nr.map(lambda i: KONTROLLI.get(i, ""))
    d.insert(0, "nr", nr)

    book[LEHT] = d
    with pd.ExcelWriter(P, engine="openpyxl") as w:
        for nimi, leht in book.items():
            leht.to_excel(w, sheet_name=nimi, index=False)
        for ws in w.book:
            ws.freeze_panes = "A2"
            ws.auto_filter.ref = ws.dimensions
        ws = w.book[LEHT]
        for cell in ws[1]:
            if cell.value in {"allikas_ülevaatuseks", "llm_rule", "grok420nr_reason",
                              "claude_kontrolli"}:
                ws.column_dimensions[cell.column_letter].width = 62
            elif cell.value == "claude_defekt_mitte_katvus":
                ws.column_dimensions[cell.column_letter].width = 40

    print(f"[claude] {LEHT}: {len(d)} rida")
    print(f"  claude_kaetus = KAETUD : {int((d.claude_kaetus == 'KAETUD').sum())}")
    print(f"  defektiga (mitte katvus): {int((d.claude_defekt_mitte_katvus != '').sum())}")
    print(d.claude_defekt_mitte_katvus.value_counts().to_string())
    print(f"  ülevaatuseks märgitud (minu järelduse risk): "
          f"{int((d.claude_kontrolli != '').sum())}")
    print(f"\n-> {P}")


if __name__ == "__main__":
    main()
