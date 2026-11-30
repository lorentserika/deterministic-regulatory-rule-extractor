# -*- coding: utf-8 -*-
"""hint_guided_extract.py — LLM-vihjete abil suunatud deterministlik ekstrakt.

Pohimote: LLM-i parafraseeritud reegel naitab AINULT millises segmendis norm
peitub. Reegli ehitab praegune deterministlik ekstraktor (iter5b) algallika
modaaliga lausetest — verbatim. LLM-tekst ei joua valjundisse.

Sisend:
  - documentation/cascade_vs_deterministic_20261027/comparison.jsonl
    (status 'Nork vaste; puudumise kandidaat' / 'det-reeglit ei leitud')
  - out/master_rules_long.csv (segment_text rule_id kaupa)
  - analysis/judge_improvement_20261007/full_chunk_certified.jsonl +
    full_corpus_certified.jsonl (praegune valjund — uudsuse markeerimiseks)

Valjund: analysis/judge_improvement_20261007/hint_guided_rules.jsonl
  (rule_id=HINT:<segment_id>::<j>, rule_text, source_sentence, segment_id,
   method, genre, uus_vs_praegune)

Kaivitamine: .venv/Scripts/python.exe -X utf8 hint_guided_extract.py
"""
import json
import os
import re
import sys
import time
from collections import Counter

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

OUT = os.path.join(BASE, 'analysis', 'judge_improvement_20261007',
                   'hint_guided_rules.jsonl')
LOG = OUT.replace('.jsonl', '.log')

MOD = re.compile(r'\b(must|shall|should|may not|is required|are required|'
                 r'prohibited|must not|shall not|do not|never|always|'
                 r'\bmay\b|\bcan\b)\b', re.I)


def norm(s):
    s = re.sub(r'[\u2018\u2019]', "'", (s or ''))
    s = re.sub(r'[\u201c\u201d]', '"', s)
    return re.sub(r'\s+', ' ', s.strip().lower()).rstrip(' .;')


def log(msg):
    line = f'[{time.strftime("%Y-%m-%d %H:%M:%S")}] {msg}'
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(line + '\n')
    print(line, flush=True)


def main():
    import pandas as pd

    # praegune valjund (uudsuse kontroll)
    cur = set()
    for f in ('full_chunk_certified.jsonl', 'full_corpus_certified.jsonl'):
        p = os.path.join(BASE, 'analysis', 'judge_improvement_20261007', f)
        for line in open(p, encoding='utf-8'):
            r = json.loads(line)
            cur.add(norm(r.get('rule_text') or ''))
    log(f'praegune valjund: {len(cur)} unikaalset')

    # kandidaat-segmendid
    kand_ids = set()
    cmp_p = os.path.join(BASE, 'documentation',
                         'cascade_vs_deterministic_20261027',
                         'comparison.jsonl')
    for line in open(cmp_p, encoding='utf-8'):
        r = json.loads(line)
        if r['status'] in ('N\u00f5rk vaste; puudumise kandidaat',
                           'L\u00e4htesegmendiga seotud det-reeglit ei leitud'):
            kand_ids.add(r['rule_id'])
    log(f'kandidaat-kirjeid: {len(kand_ids)}')

    df = pd.read_csv(os.path.join(BASE, 'out', 'master_rules_long.csv'))
    seg = {}
    for _, r in df.iterrows():
        rid = r.get('rule_id')
        st = r.get('segment_text')
        sid = r.get('segment_id')
        if isinstance(st, str) and rid in kand_ids and sid not in seg:
            seg[sid] = st
    log(f'unikaalseid vihje-segmente: {len(seg)}')

    import rule_extractor as rx

    n_out = 0
    n_seg_rule = 0
    t0 = time.time()
    with open(OUT, 'w', encoding='utf-8') as out:
        for i, (sid, st) in enumerate(seg.items()):
            laused = re.split(r'(?<=[.!?])\s+', st)
            seen_rt = set()
            seg_n = 0
            for l in laused:
                if not MOD.search(l):
                    continue
                if len(l.split()) < 4 or len(l) > 600:
                    continue
                try:
                    rules, genre = rx.process_row(l)
                except Exception:
                    continue
                for rule in rules:
                    rt = (rule.get('rule_text') or '').strip()
                    if not rt or norm(rt) in seen_rt:
                        continue
                    seen_rt.add(norm(rt))
                    seg_n += 1
                    n_out += 1
                    out.write(json.dumps({
                        'rule_id': f'HINT:{sid}::{seg_n}',
                        'segment_id': sid,
                        'rule_text': rt,
                        'source_sentence': rule.get('source_sentence')
                                           or l.strip(),
                        'method': rule.get('method') or '',
                        'genre': str(genre),
                        'uus_vs_praegune': norm(rt) not in cur,
                    }, ensure_ascii=False) + '\n')
                out.flush()
            if seg_n:
                n_seg_rule += 1
            if (i + 1) % 250 == 0:
                el = time.time() - t0
                eta = el / (i + 1) * (len(seg) - i - 1) / 60
                log(f'{i + 1}/{len(seg)} segmenti, {n_out} reeglit, '
                    f'ETA {eta:.0f} min')
    el = (time.time() - t0) / 60
    log(f'VALMIS: {len(seg)} segmenti, {n_seg_rule} saagisega, '
        f'{n_out} reeglit, {el:.1f} min')

    # kokkuvote
    n_uus = 0
    n = 0
    for line in open(OUT, encoding='utf-8'):
        r = json.loads(line)
        n += 1
        if r['uus_vs_praegune']:
            n_uus += 1
    log(f'uusi (pole praeguses valjundis): {n_uus}/{n}')


if __name__ == '__main__':
    main()
