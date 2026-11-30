# -*- coding: utf-8 -*-
"""extract_full_chunks.py — deterministlik ekstrakt CHUNK-tasandil
(extract_full_corpus.py eeskuju; killustatud paralleelsus, checkpoint,
resume, nohup-taustal).

Sisend: out_verify_v1/master_rules_table_claude_verified.xlsx
  (3 125 rida; veerg 'original' = chunk-tekst, 'DOC_ids' = segment-viited).
Iga rea 'original' -> rx.process_row (ekstraktor iter5b-jaegune,
muutumatu — git HEAD 08c1367, working tree puhas).

Väljund (osa K): out/extract_full_chunks.partK.jsonl
  (rule_id=CHUNK:<chunk_row>::<j>, chunk_row [1-pohine xlsx rida],
   doc_ids, rule_text, source_sentence, method, genre, flags)
  + .log + .progress.json + .pid

Käivitamine: .venv/Scripts/python.exe -X utf8 extract_full_chunks.py <K> [N]
Koik osad: bash launch_full_chunks.sh [N]
TEST: EXTRACT_CHUNK_LIMIT=12 piirab osa ulatust.
"""
import json
import os
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

PART = int(sys.argv[1]) if len(sys.argv) > 1 else 0
N_PARTS = int(sys.argv[2]) if len(sys.argv) > 2 else 5

OUT = os.path.join(BASE, 'out', f'extract_full_chunks.part{PART}.jsonl')
LOG = os.path.join(BASE, 'out', f'extract_full_chunks.part{PART}.log')
PROG = os.path.join(BASE, 'out', f'extract_full_chunks.part{PART}.progress.json')
PIDF = os.path.join(BASE, 'out', f'extract_full_chunks.part{PART}.pid')
FLUSH_EVERY = 25


def log(msg):
    line = f'[{time.strftime("%Y-%m-%d %H:%M:%S")}] {msg}'
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(line + '\n')
    print(line, flush=True)


def main():
    with open(PIDF, 'w') as f:
        f.write(str(os.getpid()))

    import pandas as pd
    df = pd.read_excel(os.path.join(
        BASE, 'out_verify_v1', 'master_rules_table_claude_verified.xlsx'))
    chunks = []
    for idx, row in df.iterrows():
        orig = row.get('original')
        if not isinstance(orig, str) or not orig.strip():
            continue
        chunks.append({'chunk_row': int(idx) + 1,
                       'doc_ids': str(row.get('DOC_ids') or ''),
                       'original': orig})
    log(f'chunk\'e xlsx-is: {len(chunks)} (xlsx ridu {len(df)})')

    # ── RESUME: done-hulk loetakse KOGIST part-failidest (killustuse
    # muutus N1->N2 korral jaavad tehtud chunkid siiski ara tegemata) ──────
    import glob as _glob
    done = set()
    for pf in _glob.glob(os.path.join(BASE, 'out',
                                      'extract_full_chunks.part*.jsonl')):
        with open(pf, encoding='utf-8') as f:
            for line in f:
                try:
                    done.add(json.loads(line)['chunk_row'])
                except (json.JSONDecodeError, KeyError):
                    pass
    todo_all = [c for c in chunks if c['chunk_row'] not in done]
    todo = todo_all[PART::N_PARTS]
    log(f'osa {PART}/{N_PARTS} | todo kokku (peale resume): '
        f'{len(todo_all)} | selles osas: {len(todo)}')
    if not todo:
        log('VALMIS: selles osas pole midagi teha')
        return

    limit = int(os.environ.get('EXTRACT_CHUNK_LIMIT', '0'))
    if limit:
        todo = todo[:limit]
        log(f'TESTREZHIIM: ainult {limit} chunki')

    import rule_extractor as rx
    from deterministic_rule_risk import assess_rule_risk

    t0 = time.time()
    n_rules = 0
    n_err = 0
    with open(OUT, 'a', encoding='utf-8') as out:
        for i, c in enumerate(todo):
            cr = c['chunk_row']
            try:
                rules, genre = rx.process_row(c['original'])
            except Exception as e:
                n_err += 1
                log(f'{i}/{len(todo)} chunk {cr} VIGA: '
                    f'{type(e).__name__}: {e}')
                continue
            if rules:
                rows = []
                for j, rule in enumerate(rules, 1):
                    try:
                        deontic = rx._build_deontic(rule)
                    except Exception:
                        deontic = {}
                    try:
                        risk = assess_rule_risk(
                            rule.get('source_sentence') or '',
                            rule.get('rule_text') or '',
                            deontic, rule.get('annotation'),
                            rule.get('method') or '')
                        flags = [str(x) for x in (risk.get('flags') or [])]
                    except Exception:
                        flags = []
                    rows.append({
                        'rule_id': f'CHUNK:{cr}::{j}',
                        'chunk_row': cr,
                        'doc_ids': c['doc_ids'],
                        'rule_text': rule.get('rule_text') or '',
                        'source_sentence': rule.get('source_sentence') or '',
                        'method': rule.get('method') or '',
                        'genre': str(genre),
                        'flags': flags})
                out.write(''.join(
                    json.dumps(r, ensure_ascii=False) + '\n' for r in rows))
                n_rules += len(rows)
            else:
                out.write(json.dumps({'chunk_row': cr,
                                      'marker': 'no_rules'},
                                     ensure_ascii=False) + '\n')
            if (i + 1) % FLUSH_EVERY == 0:
                out.flush()
                os.fsync(out.fileno())
                el = time.time() - t0
                eta_min = el / (i + 1) * (len(todo) - i - 1) / 60
                with open(PROG, 'w', encoding='utf-8') as pf:
                    json.dump({'part': PART, 'n_parts': N_PARTS,
                               'done': i + 1, 'total': len(todo),
                               'last_chunk_row': cr, 'rules': n_rules,
                               'errors': n_err, 'elapsed_s': round(el),
                               'eta_min': round(eta_min),
                               'updated': time.strftime(
                                   '%Y-%m-%d %H:%M:%S')}, pf)
                log(f'{i + 1}/{len(todo)} chunki, {n_rules} reeglit, '
                    f'{n_err} viga, {el / 60:.0f} min, ETA {eta_min:.0f} min')
    el = time.time() - t0
    log(f'VALMIS: osa {PART}: {len(todo)} chunki, {n_rules} reeglit, '
        f'{n_err} viga, {el / 60:.1f} min')


if __name__ == '__main__':
    main()
