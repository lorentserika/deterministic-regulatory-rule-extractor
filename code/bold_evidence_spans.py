#!/usr/bin/env python3
"""
Rasvasta kohtunike-tabeli 'lahtelõik' veerus laused, mis reeglit kõige
otsesemalt toetavad (sisusõnade + arvude kattuvus). Rich-text säilitab
ülejäänud teksti ja rea vormingu (kollane taust jm). Lisab ka eraldi
'tõenduslause' veeru (ainult valitud laused, plain text) tabeli lõppu —
et ei peaks käsitsi hindamisel terve lõiku lugema.

NB: võõrkeelsete lõikude (PT/ZH/VI/...) puhul inglise reegliga kattuvust
ei teki — need read jäävad boldimata (aus, mitte suvaline).
"""
import re

from openpyxl import load_workbook
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont
from openpyxl.styles import PatternFill
from openpyxl.utils import get_column_letter

XLSX = "out_verify/pilot_judge/kohtunike_vordlus_300.xlsx"

_STOP = set("""the a an of to in on for and or is are be with that this those such as by
from at it its their any all each if then else not no you your they them he she we our
when while where which who whom whose what how why can could may might must shall should
will would do does did done have has had having about into over under between during
please use used using more than other others including include includes""".split())

WORD_RE = re.compile(r"[a-z]+")
NUM_RE = re.compile(r"\d[\d,\.]*")
SENT_SPLIT = re.compile(r"(?<=[.!?;])\s+|(?<=[。！？])")


def content_words(text: str):
    return {w for w in WORD_RE.findall(text.lower()) if len(w) > 2 and w not in _STOP}


def sentences_with_spans(text: str):
    """Tagasta [(algus, lõpp, lause)] positsioonidega algtekstis."""
    out = []
    pos = 0
    for part in SENT_SPLIT.split(text):
        if part is None or not part.strip():
            if part:
                pos += len(part)
            continue
        start = text.find(part, pos)
        if start == -1:
            start = pos
        out.append((start, start + len(part), part))
        pos = start + len(part)
    return out


def pick_spans(segment: str, rule: str, max_sents: int = 4):
    """Vali boldimiseks laused: sisusõnade + arvu-kattuvuse skoor."""
    r_words = content_words(rule)
    r_nums = set(NUM_RE.findall(rule))
    if not r_words and not r_nums:
        return []
    scored = []
    for start, end, sent in sentences_with_spans(segment):
        s_words = content_words(sent)
        if not s_words:
            continue
        ov = len(r_words & s_words)
        num_ov = len(r_nums & set(NUM_RE.findall(sent)))
        score = ov + 2 * num_ov
        if ov >= 3 or num_ov >= 1 and ov >= 1:
            scored.append((score, start, end))
    if not scored:
        return []
    scored.sort(reverse=True)
    best = scored[0][0]
    keep = [(s, e) for sc, s, e in scored if sc >= max(3, 0.5 * best)][:max_sents]
    return sorted(keep)


def to_rich(text: str, spans):
    """Ehita CellRichText, kus spans-vahemikud on rasvased."""
    if not spans:
        return None
    bold = InlineFont(b=True)
    parts = []
    pos = 0
    for s, e in spans:
        s, e = max(s, pos), max(e, pos)
        if s > pos:
            parts.append(text[pos:s])
        if e > s:
            parts.append(TextBlock(bold, text[s:e]))
        pos = e
    if pos < len(text):
        parts.append(text[pos:])
    return CellRichText(*parts)


def main():
    wb = load_workbook(XLSX, rich_text=True)
    ws = wb.active
    hdr = {c.value: i + 1 for i, c in enumerate(ws[1])}
    col_seg, col_rule = hdr["lahtelõik"], hdr["reegel_parandatud"]
    col_eri = hdr.get("ERIARVAMUS")
    col_ev = hdr.get("tõenduslause") or ws.max_column + 1
    ws.cell(row=1, column=col_ev, value="tõenduslause")
    yellow = PatternFill(start_color="FFF3B0", end_color="FFF3B0", fill_type="solid")
    done = skipped = 0
    for row_i in range(2, ws.max_row + 1):
        cell = ws.cell(row=row_i, column=col_seg)
        seg = str(cell.value) if cell.value is not None else ""
        rule = str(ws.cell(row=row_i, column=col_rule).value or "")
        spans = pick_spans(seg, rule)
        rich = to_rich(seg, spans)
        if rich is not None:
            cell.value = rich
        ev_cell = ws.cell(row=row_i, column=col_ev)
        if spans:
            ev_cell.value = " / ".join(seg[s:e].strip() for s, e in spans)
            done += 1
        else:
            ev_cell.value = "(vaste puudub — loe terve lõik)"
            skipped += 1
        if col_eri and ws.cell(row=row_i, column=col_eri).value == 1:
            ev_cell.fill = yellow
    ws.column_dimensions[get_column_letter(col_ev)].width = 55
    wb.save(XLSX)
    print(f"[bold] rasvastatud {done} rida; ilma vasteta (nt võõrkeelsed) {skipped}")
    print(f"[evidence] uus veerg 'tõenduslause' -> {get_column_letter(col_ev)}")


if __name__ == "__main__":
    main()
