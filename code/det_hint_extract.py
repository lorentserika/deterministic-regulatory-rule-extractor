# -*- coding: utf-8 -*-
"""det_hint_extract.py — puhtalt deterministlik "vihje": tugeva modaaliga
lause, millele praegune valjund ei anna reeglit. LLM-i ei kasutata.

Sisend: out/segments.jsonl + praegune valjund (full_chunk_certified +
full_corpus_certified allikalaused).
Valjund: analysis/judge_improvement_20261007/det_hint_rules.jsonl
"""
import json
import os
import re
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

OUT = os.path.join(BASE, 'analysis', 'judge_improvement_20261007',
                   'det_hint_rules.jsonl')
LOG = OUT.replace('.jsonl', '.log')

MOD_TUGEV = re.compile(r'\b(must|shall|must not|shall not|prohibited|'
                       r'is required|are required|do not|never|always)\b',
                       re.I)


def norm(s):
    return re.sub(r'\s+', ' ', (s or '').strip().lower()).rstrip(' .;')


def log(msg):
    line = f'[{time.strftime("%Y-%m-%d %H:%M:%S")}] {msg}'
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(line + '\n')
    print(line, flush=True)


def main():
    kaetud = set()
    for f in ('full_chunk_certified.jsonl', 'full_corpus_certified.jsonl'):
        p = os.path.join(BASE, 'analysis', 'judge_improvement_20261007', f)
        for line in open(p, encoding='utf-8'):
            kaetud.add(norm(json.loads(line).get('source_sentence') or ''))
    log(f'kaetud allikalaused: {len(kaetud)}')

    hints = []
    for line in open(os.path.join(BASE, 'out', 'segments.jsonl'),
                     encoding='utf-8'):
        r = json.loads(line)
        for l in re.split(r'(?<=[.!?])\s+', r['text']):
            ls = l.strip()
            if len(ls.split()) < 5 or len(ls) > 600:
                continue
            if not MOD_TUGEV.search(ls):
                continue
            if norm(ls) in kaetud:
                continue
            hints.append({'segment_id': r['segment_id'], 'lause': ls})
    log(f'det-vihjeid (tugev modaal, katmata): {len(hints)}')

    import rule_extractor as rx
    cur = set()
    for f in ('full_chunk_certified.jsonl', 'full_corpus_certified.jsonl'):
        p = os.path.join(BASE, 'analysis', 'judge_improvement_20261007', f)
        for line in open(p, encoding='utf-8'):
            cur.add(norm(json.loads(line).get('rule_text') or ''))

    n_out = 0
    t0 = time.time()
    with open(OUT, 'w', encoding='utf-8') as out:
        for i, h in enumerate(hints):
            try:
                rules, genre = rx.process_row(h['lause'])
            except Exception:
                continue
            for j, rule in enumerate(rules, 1):
                rt = (rule.get('rule_text') or '').strip()
                if not rt:
                    continue
                n_out += 1
                out.write(json.dumps({
                    'rule_id': f"DETHINT:{h['segment_id']}::{i}::{j}",
                    'segment_id': h['segment_id'],
                    'rule_text': rt,
                    'source_sentence': rule.get('source_sentence')
                                       or h['lause'],
                    'method': rule.get('method') or '',
                    'genre': str(genre),
                    'uus_vs_praegune': norm(rt) not in cur,
                }, ensure_ascii=False) + '\n')
            if (i + 1) % 250 == 0:
                out.flush()
                el = time.time() - t0
                eta = el / (i + 1) * (len(hints) - i - 1) / 60
                log(f'{i + 1}/{len(hints)} vihjet, {n_out} reeglit, '
                    f'ETA {eta:.0f} min')
    n_uus = sum(1 for line in open(OUT, encoding='utf-8')
                if json.loads(line)['uus_vs_praegune'])
    log(f'VALMIS: {len(hints)} vihjet, {n_out} reeglit, uusi {n_uus}, '
        f'{(time.time() - t0) / 60:.1f} min')


if __name__ == '__main__':
    main()
