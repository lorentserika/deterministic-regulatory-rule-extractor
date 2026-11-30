"""Apply the seven user-approved source-coverage judgments with a backup."""
from datetime import datetime
from pathlib import Path
from shutil import copy2
from tempfile import NamedTemporaryFile
import os
import time

import openpyxl
from openpyxl.comments import Comment

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / 'out_verify' / 'cascade_deterministic_review.xlsx'
BACKUP_DIR = ROOT / 'out_verify' / 'annotation_backups'
DECISIONS = {
    74: ('DOC2026_01:C000147:R0005', 'ebaselge', 'Puhastamissoovitus on allikas, kuid action levels ja reegli post-abatement clearance levels samasus vajab kinnitust.'),
    132: ('DOC2026_01:C000292:R0004', 'ebaselge', 'OECA aadress ja küsimuse esitamine on lehel, kuid allikas ei seo küsimust kindlalt selle postiaadressiga.'),
    147: ('DOC2026_01:C000349:R0019', 'ebaselge', 'LSASD tegevused on allikas; vajadusest sõltuv IF-tingimus ei ole sõnaselgelt toetatud.'),
    181: ('DOC2026_01:C000379:R0047', 'ebaselge', 'Katastroofieelne plaan on allikas; sõnastus after a disaster jätab ajastuse mitmetähenduslikuks.'),
    193: ('DOC2026_01:C000403:R0043', 'not ok', 'Laste toitmise tingimus seob ekslikult kaks eraldi elavhõbedaohutuse soovitust.'),
    917: ('DOC2026_01:C001377:R0006', 'ebaselge', 'Allikas nimetab konkreetsete koosolekute tähtaegu; reegel üldistab need kõigile kohtumistele ja lisab must-kohustuse.'),
    919: ('DOC2026_01:C001389:R0003', 'kaetud', 'EPA peakontori ja piirkondade koolide IPM-i tehniline abi, tööriistad ja ressursid on allikas otseselt olemas.'),
}

def main():
    wb = openpyxl.load_workbook(SOURCE)
    ws = wb.active
    headers = [cell.value for cell in ws[1]]
    label_col = headers.index('erika hinnang') + 1
    assert label_col == 12
    original_labels = [ws.cell(row, label_col).value for row in range(2, ws.max_row + 1)]
    originals = {}
    for row, (rule_id, new_label, reason) in DECISIONS.items():
        assert ws.cell(row, 2).value == rule_id, (row, ws.cell(row, 2).value)
        cell = ws.cell(row, label_col)
        originals[row] = cell.value
        note = f'Varasem märgend: {cell.value}\nUus otsus: {new_label}\nPõhjus: {reason}\nErika kinnitas Codexi ettepaneku 25.09.2026.'
        cell.value = new_label
        cell.comment = Comment(note, 'Codex / Erika')
    BACKUP_DIR.mkdir(exist_ok=True)
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    backup = BACKUP_DIR / f'cascade_deterministic_review_before_7_adjudications_{stamp}.xlsx'
    copy2(SOURCE, backup)
    try:
        with NamedTemporaryFile(prefix='_erika_seven_', suffix='.xlsx', dir=SOURCE.parent, delete=False) as f:
            temp = Path(f.name)
        try:
            wb.save(temp)
            wb.close()
            check = openpyxl.load_workbook(temp, data_only=True)
            assert check.active.max_row == ws.max_row
            assert check.active.max_column == ws.max_column
            assert check.active.auto_filter.ref == ws.auto_filter.ref
            for row in range(2, ws.max_row + 1):
                actual = check.active.cell(row, label_col).value
                expected = DECISIONS[row][1] if row in DECISIONS else original_labels[row - 2]
                assert actual == expected, (row, actual, expected)
            check.close()
            for attempt in range(5):
                try:
                    os.replace(temp, SOURCE)
                    break
                except PermissionError:
                    if attempt == 4:
                        raise
                    time.sleep(1)
        finally:
            if temp.exists():
                try:
                    temp.unlink()
                except PermissionError:
                    print(f'Ajutine fail jäi avatuks: {temp}')
    finally:
        wb.close()
    print(f'Muudetud fail: {SOURCE}')
    print(f'Varukoopia: {backup}')
    for row in DECISIONS:
        print(f'{row}: {originals[row]!r} -> {DECISIONS[row][1]!r}')

if __name__ == '__main__':
    main()
