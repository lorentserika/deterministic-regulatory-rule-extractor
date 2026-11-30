# -*- coding: utf-8 -*-
"""passage_context.py — M1: deterministlik passage-konteksti builder.

Korpuse DOC2026_01 (out/segments_healed.jsonl) tegelik plokistruktuur:
    URL: <url> \n TITLE: <title> | US EPA     (paragraph)
    FETCHED_AT_UTC: ...                      (heading-type = crawl-meta)
    ---- (separator)
    <sisu-paragraphid>  (P ja H segmendid DUBLIKAADID sama segment_index'ga)
    ==== (separator, lehe lopp)

context_for(segment_id) tagastab:
  page_url, page_title   -- lähima eelneva URL/TITLE paragrahvi pealt
  card_title             -- kui sihtsegment on H/P sisukaart, selle juhtiv
                            Title-Case fraas (nt 'Chemicals, Pesticides and
                            Toxics Topics')
  headings               -- puhastatud eelnevad pealkirja-kandidaadid
                            (page_title + kaardi-tiitlid plokis)
  prev_paragraph         -- lähim eelnev sisu-paragraph (puhastatud)
  stopped_at             -- peatumise põhjus

Puhastus: crawl-meta read (URL:/TITLE:/START_URL:/BASE_DOMAIN:/STARTED_UTC:/
FETCHED_AT_UTC:), 'On this page:'-järgsed nimekirjad, puhtad menuu-loendid
(lauselõppude-ta pikad Title-Case jadad), P/H duplikaadid.

Puhas utiliit — spaCy't EI vaja. Käivitus prindib 10 inimloetavat näidet.
"""
import json
import os
import re
import sys
from collections import defaultdict

BASE = os.path.dirname(os.path.abspath(__file__))
SEGS = os.path.join(BASE, 'out', 'segments_healed.jsonl')

_META_LINE = re.compile(
    r'^(?:URL|TITLE|START_URL|BASE_DOMAIN|STARTED_UTC|FETCHED_AT_UTC)\s*:',
    re.IGNORECASE)
_SEP_RE = re.compile(r'^\s*(?:=+|_+|-+)\s*$')
_ON_THIS_PAGE = re.compile(r'\bOn this page\s*:', re.IGNORECASE)
_TITLE_LINE = re.compile(r'^TITLE\s*:\s*(?P<title>.*?)\s*(?:\|\s*US EPA)?\s*$',
                         re.IGNORECASE | re.MULTILINE)
_URL_LINE = re.compile(r'^URL\s*:\s*(?P<url>\S+)', re.IGNORECASE | re.MULTILINE)

_DOC_CACHE = None


def _load_doc(path=SEGS, doc_id='DOC2026_01'):
    """Tagasta (by_id, ordered): by_id segment_id->segment, ordered on
    segment_index järgi sorteeritud ja duplikaat-vaba (P/H paarid loetakse
    üheks) segmentide jada."""
    global _DOC_CACHE
    if _DOC_CACHE is not None:
        return _DOC_CACHE
    by_id = {}
    with open(path, encoding='utf-8') as f:
        for line in f:
            s = json.loads(line)
            if s.get('doc_id') != doc_id:
                continue
            by_id[s['segment_id']] = s
    seen = set()
    ordered = []
    for s in sorted(by_id.values(),
                    key=lambda x: x.get('segment_index', 0)):
        idx = s.get('segment_index', 0)
        if idx in seen:
            continue  # P/H duplikaat samal positsioonil
        seen.add(idx)
        ordered.append(s)
    _DOC_CACHE = (by_id, ordered)
    return _DOC_CACHE


def _is_separator(text):
    return bool(_SEP_RE.match(text or ''))


def _is_meta(text):
    first = (text or '').lstrip().split('\n', 1)[0]
    return bool(_META_LINE.match(first))


def _clean_text(text):
    """Eemalda crawl-meta read ja 'On this page:'-jargne menuu-osa."""
    lines = []
    for line in str(text or '').split('\n'):
        if _META_LINE.match(line.strip()):
            continue
        lines.append(line)
    cleaned = ' '.join(lines)
    m = _ON_THIS_PAGE.search(cleaned)
    if m:
        cleaned = cleaned[:m.start()]
    return ' '.join(cleaned.split())


def _looks_nav_list(text):
    """Pikk lauselõppude-ta ja valdavalt Title-Case tokenitega tekst on
    menuu-loend, mitte sisu-paragraph ega pealkiri."""
    tokens = (text or '').split()
    if len(tokens) < 12:
        return False
    if re.search(r'[.!?]', text):
        return False
    titled = sum(1 for t in tokens if t[:1].isupper())
    return titled / len(tokens) > 0.55


_SENT_STARTER = {
    'the', 'this', 'that', 'these', 'those', 'it', 'its', 'each', 'anyone',
    'any', 'when', 'if', 'in', 'on', 'for', 'with', 'as', 'by', 'at',
    'from', 'to', 'we', 'you', 'they', 'he', 'she', 'summary', 'a', 'an',
    'epa', 'our', 'your', 'their', 'his', 'her', 'all', 'many', 'most',
    'some', 'no', 'not', 'there', 'here', 'what', 'how', 'why', 'who',
}


def _card_title(text):
    """Juhtiv Title-Case fraas sisukaardi alguses (2-10 tokenit).

    Peatub esimesel lauselõpul, lause-alguslikul sidesona-/nihkesonal,
    korduval tüvel voi 10. tokenil."""
    text = _clean_text(text)
    if not text:
        return ''
    tokens = text.split()
    out = []
    stems = set()
    for i, tok in enumerate(tokens):
        bare = tok.strip('.,:;()"“”')
        if not bare:
            continue
        stem = bare.lower().rstrip('s')
        if i > 0 and (bare.lower() in _SENT_STARTER or stem in stems):
            break
        if re.search(r'[.!?]$', tok):
            break
        if i > 0 and bare[:1].islower():
            break
        out.append(bare)
        stems.add(stem)
        if len(out) >= 10:
            break
    title = ' '.join(out).strip('.,:;')
    return title if 2 <= len(title.split()) <= 10 else ''


def context_for(segment_id, path=SEGS, doc_id='DOC2026_01',
                max_steps=50):
    """Lähimad eelnevad pealkirja-kontekstid + lähim eelnev paragraph."""
    by_id, ordered = _load_doc(path, doc_id)
    seg = by_id.get(segment_id)
    if seg is None:
        return {'segment_id': segment_id, 'error': 'segment_not_found'}
    pos = next(i for i, s in enumerate(ordered)
               if s['segment_index'] == seg.get('segment_index', 0))

    page_url = page_title = ''
    prev_paragraph = ''
    headings = []
    stopped_at = 'max_steps'
    steps = 0
    j = pos - 1
    while j >= 0 and steps < max_steps:
        cand = ordered[j]
        text = cand.get('text') or ''
        steps += 1
        if _is_separator(text):
            if set(text.strip()) == {'='}:  # === on lehe piir
                stopped_at = 'page_boundary'
                break
            j -= 1
            continue
        if _is_meta(text):
            m = _URL_LINE.search(text)
            t = _TITLE_LINE.search(text)
            if m and not page_url:
                page_url = m.group('url')
            if t and not page_title:
                page_title = t.group('title')
            j -= 1
            continue
        cleaned = _clean_text(text)
        if cleaned and not _looks_nav_list(cleaned):
            if not prev_paragraph and j != pos:
                prev_paragraph = cleaned
            card = _card_title(text)
            if card:
                headings.append(card)
        j -= 1
    # sihtsegmendi enda kaardi-tiitel (kui sisu kaart)
    own_card = _card_title(seg.get('text') or '')
    headings_out = []
    if page_title:
        headings_out.append(page_title)
    if own_card and own_card not in headings_out:
        headings_out.append(own_card)
    for h in headings:
        if h not in headings_out and h != page_title:
            headings_out.append(h)
    return {
        'segment_id': segment_id,
        'page_url': page_url,
        'page_title': page_title,
        'card_title': own_card,
        'headings': headings_out,
        'prev_paragraph': prev_paragraph,
        'own_text': _clean_text(seg.get('text') or ''),
        'stopped_at': stopped_at,
    }


def _demo():
    cov = os.path.join(BASE, 'out', 'fallback_llm_coverage.jsonl')
    rows = defaultdict(list)
    with open(cov, encoding='utf-8') as f:
        for line in f:
            r = json.loads(line)
            if r.get('status') == 'paired':
                rows[r['segment_id']].append(r)
    shown = 0
    for sid in sorted(rows):
        if shown >= 10:
            break
        ctx = context_for(sid)
        r = rows[sid][0]
        print('=' * 100)
        print(f'[{sid}]')
        print(f'  page_title:     {ctx.get("page_title")}')
        print(f'  card_title:     {ctx.get("card_title")}')
        print(f'  headings:       {ctx.get("headings")}')
        print(f'  prev_paragraph: {(ctx.get("prev_paragraph") or "")[:140]}')
        print(f'  stopped_at:     {ctx.get("stopped_at")}')
        print(f'  lause:          {r["source_sentence"][:140]}')
        m = re.search(r'\bIF\b(.*?)\bTHEN\b', r.get('llm_rule') or '',
                      re.I | re.S)
        print(f'  llm-tingimus:   {(m.group(1).strip() if m else "")[:140]}')
        shown += 1


if __name__ == '__main__':
    _demo()
