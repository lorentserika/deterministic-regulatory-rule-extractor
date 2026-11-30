# -*- coding: utf-8 -*-
"""extract_full_corpus.py — deterministlik ekstrakt KOGU aktiivse korpuse
mitte-veel-ekstrakteeritud osa peal (checkpoint + taustajooks + killustatud
paralleelsus ilma multiprocessing'ta).

Korpus (out/segments_healed.jsonl status='active'): 24 285 =
  20 696 muutumatut (non-H) + 3 589 healed (H-id).
SKIP (taaskasutus, ekstraktor muutumatu — git HEAD 08c1367 'Iter5b',
  rule_extractor.py puhas, iter5b/healed valjundid samast ekstraktorist):
  - 3 589 healed  -> out/segments_healed_rules.jsonl (olemas)
  - 103 iter5b-valimi segmenti, mis jaavad healingus muutumatuks
                    -> analysis/judge_improvement_20261007/
                       extract982_iter5b.jsonl (olemas)
  (Ulejaanud 518 iter5b segmenti on healingus superseded — neid aktiivses
   korpuses pole.)
TODO kokku = 20 593 segmenti, killustatud N osaks (vaikimisi 5):
  osa K saab todo[K::N].

Override'id: analysis/judge_improvement_20261007/source_overrides.jsonl
rakendatakse segmentide tekstile (extract982.py eeskuju).

Valjundid (iga osa eraldi — faas C liidab):
  out/extract_full_corpus.partK.jsonl      — incremental (segment_id,
      rule_text, source_sentence, method, flags)
  out/extract_full_corpus.partK.log        — progress + ETA
  out/extract_full_corpus.partK.progress.json — checkpoint
  out/extract_full_corpus.partK.pid

RESUME: kui partK-valjund on olemas, juba kirjutatud segment_id-d
jietakse vahele ja jatkatakse.

Käivitamine (uks osa, eesplaanil):
  .venv/Scripts/python.exe -X utf8 extract_full_corpus.py <K> [N]
Koik osad taustal (sessiooni-ületav): kasuta launch_full_corpus.sh
TEST: EXTRACT_FULL_LIMIT=12 piirab osa ulatust.
"""
import json
import os
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))          # repo juur
sys.path.insert(0, BASE)

PART = int(sys.argv[1]) if len(sys.argv) > 1 else 0
N_PARTS = int(sys.argv[2]) if len(sys.argv) > 2 else 5

OUT = os.path.join(BASE, 'out', f'extract_full_corpus.part{PART}.jsonl')
LOG = os.path.join(BASE, 'out', f'extract_full_corpus.part{PART}.log')
PROG = os.path.join(BASE, 'out',
                    f'extract_full_corpus.part{PART}.progress.json')
PIDF = os.path.join(BASE, 'out', f'extract_full_corpus.part{PART}.pid')
FLUSH_EVERY = 25


def log(msg):
    line = f'[{time.strftime("%Y-%m-%d %H:%M:%S")}] {msg}'
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(line + '\n')
    print(line, flush=True)


def main():
    with open(PIDF, 'w') as f:
        f.write(str(os.getpid()))

    # ── aktiivsed muutumatud segmendid (jarjekord = segments.jsonl) ──────
    active = set()
    with open(os.path.join(BASE, 'out', 'segments_healed.jsonl'),
              encoding='utf-8') as f:
        for line in f:
            r = json.loads(line)
            if r.get('status') == 'active' and ':H' not in r['segment_id']:
                active.add(r['segment_id'])

    segtext = {}
    order = []
    with open(os.path.join(BASE, 'out', 'segments.jsonl'),
              encoding='utf-8') as f:
        for line in f:
            r = json.loads(line)
            sid = r['segment_id']
            if sid in active:
                segtext[sid] = r['text']
                order.append(sid)
    ovp = os.path.join(BASE, 'analysis', 'judge_improvement_20261007',
                       'source_overrides.jsonl')
    n_ovr = 0
    if os.path.exists(ovp):
        with open(ovp, encoding='utf-8') as f:
            for line in f:
                r = json.loads(line)
                if r['segment_id'] in segtext:
                    segtext[r['segment_id']] = r['text']
                    n_ovr += 1

    # ── SKIP: iter5b 621 valimisegmenti (muutumatud on taaskasutatavad) ──
    valim = json.load(open(os.path.join(
        BASE, 'analysis', 'judge_improvement_20261007',
        'det_extractor_valim_982.json'), encoding='utf-8'))
    iter5b_sids = set()
    for r in valim:
        iter5b_sids.add(r['segment_ids'][0])
    skipped = iter5b_sids & active
    todo_all = [s for s in order if s not in iter5b_sids]

    # ── RESUME: juba kirjutatud segmendid vahele ──────────────────────────
    done = set()
    if os.path.exists(OUT):
        with open(OUT, encoding='utf-8') as f:
            for line in f:
                try:
                    done.add(json.loads(line)['segment_id'])
                except (json.JSONDecodeError, KeyError):
                    pass
    todo_all = [s for s in todo_all if s not in done]

    # ── killustatus: osa K saab iga N-nda ────────────────────────────────
    todo = todo_all[PART::N_PARTS]
    log(f'osa {PART}/{N_PARTS} | aktiivseid muutumatuid: {len(active)} | '
        f'override\'id: {n_ovr} | iter5b-skip (muutumatud): {len(skipped)} | '
        f'todo kokku (peale resume): {len(todo_all)} | selles osas: '
        f'{len(todo)}')
    if not todo:
        log('VALMIS: selles osas pole midagi teha')
        return

    limit = int(os.environ.get('EXTRACT_FULL_LIMIT', '0'))
    if limit:
        todo = todo[:limit]
        log(f'TESTREZHIIM: ainult {limit} segmenti')

    import rule_extractor as rx
    from deterministic_rule_risk import assess_rule_risk

    t0 = time.time()
    n_rules = 0
    n_err = 0
    with open(OUT, 'a', encoding='utf-8') as out:
        for i, sid in enumerate(todo):
            try:
                rules, genre = rx.process_row(segtext[sid])
            except Exception as e:
                n_err += 1
                log(f'{i}/{len(todo)} {sid} VIGA: {type(e).__name__}: {e}')
                continue
            if rules:
                rows = []
                for rule in rules:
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
                        'segment_id': sid,
                        'rule_text': rule.get('rule_text') or '',
                        'source_sentence': rule.get('source_sentence') or '',
                        'method': rule.get('method') or '',
                        'flags': flags})
                out.write(''.join(
                    json.dumps(r, ensure_ascii=False) + '\n' for r in rows))
                n_rules += len(rows)
            if (i + 1) % FLUSH_EVERY == 0:
                out.flush()
                os.fsync(out.fileno())
                el = time.time() - t0
                eta_h = el / (i + 1) * (len(todo) - i - 1) / 3600
                with open(PROG, 'w', encoding='utf-8') as pf:
                    json.dump({'part': PART, 'n_parts': N_PARTS,
                               'done': i + 1, 'total': len(todo),
                               'last_sid': sid, 'rules': n_rules,
                               'errors': n_err, 'elapsed_s': round(el),
                               'eta_h': round(eta_h, 1),
                               'updated': time.strftime(
                                   '%Y-%m-%d %H:%M:%S')}, pf)
                log(f'{i + 1}/{len(todo)} seg, {n_rules} reeglit, '
                    f'{n_err} viga, {el / 60:.0f} min, ETA {eta_h:.1f} h')
    el = time.time() - t0
    log(f'VALMIS: osa {PART}: {len(todo)} seg, {n_rules} reeglit, '
        f'{n_err} viga, {el / 3600:.2f} h')


if __name__ == '__main__':
    main()
