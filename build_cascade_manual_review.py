"""Non-destructive review interface over the frozen deterministic and LLM audits.

No model calls, no extractor imports, no new semantic verdicts.
"""
from collections import Counter
from datetime import datetime
from pathlib import Path
import hashlib
import json

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parent
DET = ROOT / 'out_verify/cascade_deterministic_review.xlsx'
LLM = ROOT / 'out_verify/llm_cascade_grok420nr_vs_sonnet46_vs_glm53flash_evidence_bold.xlsx'


def read(path):
    book = load_workbook(path, read_only=True, data_only=True)
    rows = iter(book.active.values)
    headers = next(rows)
    result = [dict(zip(headers, row)) for row in rows]
    book.close()
    assert len({r['rule_id'] for r in result}) == len(result)
    return headers, result


def write_row(ws, values):
    ws.append(values)
    # Preserve text literally, including strings beginning with '='.
    for cell in ws[ws.max_row]:
        if isinstance(cell.value, str):
            assert len(cell.value) <= 32767, 'Do not silently truncate evidence'
            cell.data_type = 's'


def main():
    fingerprints = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in (DET, LLM)}
    dh, det = read(DET)
    lh, llm = read(LLM)
    sources = {r['rule_id']: r for r in llm}
    assert len(det) == len(llm) == 1809
    assert {r['rule_id'] for r in det} == set(sources)
    out = DET.with_name('cascade_deterministic_manual_review_' + datetime.now().strftime('%Y%m%d_%H%M%S') + '.xlsx')
    book = Workbook()
    guide = book.active
    guide.title = 'Juhend'
    review = book.create_sheet('Ülevaatus_1809')
    headers = ['rule_id', 'segment_id', 'ülevaatuse_rühm', 'kontrolli_piirang',
               'llm_rule', 'lähtelause_automaatne', 'lähtesegment', 'segment_truncated',
               'grok', 'grok_põhjendus', 'sonnet', 'sonnet_põhjendus', 'glm', 'glm_põhjendus',
               'det_toorstaatus', 'det_toorstaatus_segment', 'parsimise_seis', 'evidence_match',
               'lipud_MÕLEMAS', 'lipud_ainult_lauses', 'lipud_ainult_segmenteerimisel',
               'kõik_lipud', 'kõik_lipud_segment']
    for d in range(5):
        headers += [f'D{d}', f'D{d}_tõendid', f'D{d}_segment', f'D{d}_tõendid_segment']
    humans = ['inim_D0', 'inim_D1', 'inim_D2', 'inim_D3', 'inim_D4', 'inim_kokkuvõte', 'inim_märkus']
    headers += humans
    write_row(review, headers)
    groups = Counter()
    for r in det:
        s = sources[r['rule_id']]
        assert r['llm_rule'] == s['judged_text'], f"Rule text differs: {r['rule_id']}"
        state = r.get('koondstaatus') or ''
        assessed = state in {'accepted', 'rejected', 'review'}
        all_ok = all(str(r.get(k)).lower() == 'ok' for k in ('grok', 'sonnet', 'glm'))
        flags = r.get('kõik_lipud') or r.get('kõik_lipud_segment')
        group = ('Hindamata / tehniline tõrge' if not assessed else
                 'Det-lipud; kõik LLM-id OK' if flags and all_ok else
                 'Det-lipud; vähemalt üks LLM mitte OK' if flags else 'Det-lippe ei ole')
        groups[group] += 1
        warnings = ['Toorlipud ei ole kinnitatud vead; parafraas võib põhjustada D1–D3 valelippe.']
        if not assessed:
            warnings.append('Automaatne hindamine jäi lõpetamata: ' + state)
        if 'imperatiiv' in (r.get('parsimise_seis') or ''):
            warnings.append('D4 ADAPTERI ARTEFAKT: tühi modal_type; ära käsitle D4 fail-i tõendatud modaalsusveana. Hinda lähte- ja väljundteksti käsitsi.')
        if s.get('segment_truncated'):
            warnings.append('Kontrolli segment_truncated välja: lähteandmestik võib olla kärbitud.')
        a = set((r.get('kõik_lipud') or '').split('; ')) - {''}
        b = set((r.get('kõik_lipud_segment') or '').split('; ')) - {''}
        values = dict(r)
        values.update(segment_id=s['segment_id'], ülevaatuse_rühm=group,
                      kontrolli_piirang=' '.join(warnings),
                      lähtelause_automaatne=r.get('evidence_sentence'), lähtesegment=s.get('segment_text'),
                      segment_truncated=s.get('segment_truncated'),
                      grok_põhjendus=s.get('grok420nr_reason'), sonnet_põhjendus=s.get('sonnet46_reason'),
                      glm_põhjendus=s.get('glm53flash_reason'), det_toorstaatus=state,
                      det_toorstaatus_segment=r.get('koondstaatus_segment'),
                      lipud_ainult_segmenteerimisel='; '.join(sorted(b-a)))
        write_row(review, [values.get(h) for h in headers])
    for title, columns, rows in [('Det_toorandmed', dh, det), ('LLM_toorandmed', lh, llm)]:
        ws = book.create_sheet(title)
        write_row(ws, columns)
        for row in rows:
            write_row(ws, [row.get(h) for h in columns])
    instructions = [
        ('Eesmärk', 'Sama 1809 reegli valimi käsitsi hindamine; deterministlikud leiud ja kolme LLM-i otsused kõrvuti.'),
        ('Tööseis', 'Olemasoleva deterministliku jooksu esitlus, mitte uus hindamisjooks. 1358 hinnatud; 451 hindamata. Puuduvat tulemust ei käsitleta OK-na.'),
        ('Kasutamine', 'Ava Ülevaatus_1809. Loe kõigepealt lähteteksti ja reeglit, siis automaatseid põhjendusi. Täida inim_* veerud.'),
        ('Valik', 'Filtreeri ülevaatuse_rühm. Kõigi LLM-ide OK ja det-lipud aitab leida lahkarvamusi, kuid ei tõesta, et need on raskemad või tõenäolisemad vead.'),
        ('Valimi kallutatus', 'Probleemsete ridade sihitud ülevaatus ei anna kogu kaskaadi veamäära. Ära käsitle seda juhuvalimina.'),
        ('D0', 'Kas allikas sisaldab ülesande ulatusse kuuluvat reeglit?'),
        ('D1', 'Kas reegli sisu on allikaga põhjendatud? Parafraas ei ole iseenesest hallutsinatsioon.'),
        ('D2', 'Kas tingimus, osapool ja tegevus on õigetes rollides?'),
        ('D3', 'Kas eitus, arvud, tingimused, kvantorid ja ulatus säilivad?'),
        ('D4', 'Kas kohustuse, keelu, loa või soovituse jõud säilib? Imperatiivi tühi modal_type on teadaolev adapteriprobleem, mitte automaatne viga.'),
        ('Inimhinnang', 'OK / NOT_OK / UNCERTAIN / NA. NA tähendab mitte-kohaldumist, UNCERTAIN ebapiisavat tõendit. Tühi tähendab hindamata.'),
        ('Ulatused', 'Lause- ja segmendilipud on eraldi. Lipu kadumine suuremas kontekstis ei tõesta iseenesest ei sobitaja ega kaskaadi viga.'),
        ('Lähtetekst', 'Säilitatud on auditi sisendfaili kogu segment_text, mitte ainult 400 märki. Juba sisendis kärbitud teksti siin ei taastata.'),
        ('Toorandmed', 'Kõik 43 deterministlikku ja 35 LLM-i sisendveergu on eraldi lehtedel. Inimhinnangud on üle kantud rule_id järgi; algfaile ei muudeta.'),
    ]
    for row in instructions + list(groups.items()) + list(fingerprints.items()):
        write_row(guide, row)
    for ws in book:
        ws.freeze_panes = 'E2' if ws is review else 'A2'
        ws.auto_filter.ref = ws.dimensions
        for c in ws[1]:
            c.font = Font(bold=True, color='FFFFFF')
            c.fill = PatternFill('solid', fgColor='305496')
        for row in ws.iter_rows(min_row=2):
            for c in row:
                c.alignment = Alignment(vertical='top', wrap_text=True)
        for c in ws[1]:
            ws.column_dimensions[c.column_letter].width = 24
    guide.column_dimensions['A'].width = 30
    guide.column_dimensions['B'].width = 120
    for name in ['llm_rule', 'lähtelause_automaatne', 'lähtesegment', 'kontrolli_piirang',
                 'grok_põhjendus', 'sonnet_põhjendus', 'glm_põhjendus', 'inim_märkus']:
        review.column_dimensions[get_column_letter(headers.index(name)+1)].width = 65
    dv = DataValidation(type='list', formula1='"OK,NOT_OK,UNCERTAIN,NA"', allow_blank=True)
    review.add_data_validation(dv)
    for name in humans[:-1]:
        col = get_column_letter(headers.index(name)+1)
        dv.add(f'{col}2:{col}1810')
    book.save(out)
    check = load_workbook(out, read_only=True, data_only=True)
    for title, columns, rows in [('Det_toorandmed', dh, det), ('LLM_toorandmed', lh, llm)]:
        actual = list(check[title].values)
        assert tuple(actual[0]) == tuple(columns)
        assert actual[1:] == [tuple(row.get(h) for h in columns) for row in rows]
    assert check['Ülevaatus_1809'].max_row == 1810
    assert {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in (DET, LLM)} == fingerprints
    print(out)
    print(json.dumps(dict(groups), ensure_ascii=False))
    print('Verified 1809 matched IDs/texts, raw values preserved, source hashes unchanged.')


if __name__ == '__main__':
    main()
