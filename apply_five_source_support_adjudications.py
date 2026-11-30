"""Apply five explicitly user-authorized adjudications, preserving originals."""
from datetime import datetime
from pathlib import Path
from shutil import copy2

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parent / "out_verify"
REASONS = {
    "S05": "Kaetud; IF-tingimus on kontekstist tuletatud. Allikas nõuab tootja toimivusväidete koopiate säilitamist viis aastat. Dokumentide saamine/olemasolu on säilitamise eeldus; reegel ei määra säilitustähtaja algust kättesaamisest.",
    "S09": "Kaetud. Allikas nõuab projektijuhi teavitamist aruande iEdisonis esitamisel. EPA ajutise mitteosalemise märkus puudutab nõude rakendamist, mitte selle väite olemasolu allikas.",
    "S19": "Kaetud. Täissegmendi tabel ühendab nõude 'Permit required or cease discharges' kohaldamisalaga 'Concentrated Animal Feeding Operations that discharge to a water of the U.S.'.",
    "S26": "Kaetud. Missouri jaotise pealkiri määrab kohaldamisala ning juhis nõuab kõigi Tier II aruannete esitamist MISSOURI TIER TWO elektroonilise vahendiga.",
    "S30": "Kaetud allika kontekstis: kirjalik leping peab määrama tavapärase ja vajadusel alternatiivse jäätmekäitluse eest vastutaja. Eraldiseisvas reeglibaasis tuleb säilitada jäätmete piiriülese sisseveo kontekst.",
}
PROVENANCE = "Codexi sisuline läbivaatus, kasutaja kinnitatud asendus"


def main():
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    backup = ROOT / "annotation_backups" / ("five_adjudications_" + stamp)
    backup.mkdir(parents=True, exist_ok=False)
    targets = {
        "source_support_human_sample_40_20260924.xlsx": [("Hinda_40", "sinu_otsus")],
        "source_support_graph_assisted_remaining_22_20260924.xlsx": [
            ("Kinnita_7", "minu hinnang"), ("Ulejaanud_15", "minu hinnang")],
    }
    for name in [*targets, "source_support_human_graph_comparison_40_20260924.xlsx"]:
        copy2(ROOT / name, backup / name)
    for name, sheets in targets.items():
        book = load_workbook(ROOT / name)
        for sheet_name, verdict_column in sheets:
            sheet = book[sheet_name]
            cols = {c.value: c.column for c in sheet[1] if c.value}
            for label in ("varasem_otsus", "varasem_markus", "otsuse_paritolu", "labivaatuse_pohjendus"):
                if label not in cols:
                    cols[label] = sheet.max_column + 1
                    sheet.cell(1, cols[label], label)
            for row in range(2, sheet.max_row + 1):
                key = sheet.cell(row, cols["valimi_nr"]).value
                if key not in REASONS:
                    continue
                if sheet.cell(row, cols["otsuse_paritolu"]).value != PROVENANCE:
                    old = sheet.cell(row, cols[verdict_column]).value
                    sheet.cell(row, cols["varasem_otsus"], old if old is not None else "märgendamata selles failis")
                    previous = [str(sheet.cell(row, cols[c]).value) for c in
                                ("katmata_reegliosa", "kommentaar", "katmata")
                                if c in cols and sheet.cell(row, cols[c]).value]
                    sheet.cell(row, cols["varasem_markus"], " | ".join(previous))
                sheet.cell(row, cols[verdict_column], "kaetud")
                sheet.cell(row, cols["otsuse_paritolu"], PROVENANCE)
                sheet.cell(row, cols["labivaatuse_pohjendus"], REASONS[key])
                if "kommentaar" in cols:
                    sheet.cell(row, cols["kommentaar"], REASONS[key])
                if "katmata_reegliosa" in cols:
                    sheet.cell(row, cols["katmata_reegliosa"]).value = None
            sheet.auto_filter.ref = sheet.dimensions
        book.save(ROOT / name)
    print("Backup:", backup)


if __name__ == "__main__":
    main()
