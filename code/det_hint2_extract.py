# -*- coding: utf-8 -*-
"""det_hint2_extract.py — taielik deterministlik katvuse-audit:
KOIK modaaliga laused (tugev + nork) healed-segmentidest, millele praegune
valjund reeglit ei anna. Eesmark: katta deterministlikult ka need normid,
mille LLM-vihje leidis (hint_v1 eemaldatav).

v3 (lipp --modaalita): vihjeteks tulevad LISAKS modaalita tingimus-
(if/when/unless/in case/provided that...) ja imperatiivlaused
(Store/Call/Submit/Keep/Make sure...), nav/UI-eelfiltriga. Naitab
if-then(/-else) norme, mida modaal-regex ei puda (kaskaadi
alamklass 'modaalita_lause': 2181 kandidaati, 505 gap-segmenti kattuvad).

Sisend: out/segments.jsonl + analysis/.../source_overrides.jsonl (healed)
        + praegune valjund (full_chunk_certified + full_corpus_certified +
          hint_guided_certified kg_prime allikalaused).
Valjund (vaikimisi): analysis/judge_improvement_20261007/det_hint2_rules.jsonl
Valjund (--modaalita): det_hint3_rules.jsonl (voi --out)
Kasutus:
  python det_hint2_extract.py                    # v2 kaitumus (muutumatu)
  python det_hint2_extract.py --modaalita        # v3: ka modaalita vihjed
  python det_hint2_extract.py --modaalita --limit 2000   # suitsutest
"""
import argparse
import json
import os
import re
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
AJ = os.path.join(BASE, 'analysis', 'judge_improvement_20261007')

MOD = re.compile(r'\b(must|shall|should|may not|is required|are required|'
                 r'prohibited|must not|shall not|do not|never|always|'
                 r'\bmay\b|\bcan\b|\bcould\b|\bmight\b)\b', re.I)

# --- v3: modaalita if-then / imperatiiv vihjed ----------------------------
COND = re.compile(r'^\s*(if|when|whenever|where|unless|in case|provided that|'
                  r'as long as|once|after|before|upon|in the event)\b', re.I)
COND_ANY = re.compile(r'\b(if|unless|provided that|in case|whenever)\b', re.I)
IMP_START = re.compile(r'^\s*\(?\s*(do not|don\'t|never|always|keep|store|'
                       r'use|call|contact|report|submit|notify|follow|wear|'
                       r'check|make sure|ensure|avoid|remove|wash|clean|'
                       r'place|apply|read|see|refer|consult|label|maintain|'
                       r'inspect|test|replace|dispose|recycle|return|get|'
                       r'obtain|file|send|email|write|bring|take|give|provide|'
                       r'complete|fill|sign|date|record|document)\b', re.I)
# nav/UI/abi-tekst, mis modaalita ruumis domineerib (valimi ~70% mura)
NAVUI = re.compile(r'\b(click|double click|browser|tab|window|website|'
                   r'web page|webpage|download|pdf|slide|presentation|'
                   r'learn more|read more|see also|for more information|'
                   r'contact us|sign up|subscribe|if you\'d like a response|'
                   r'if you would like a (response|reply|copy)|check out|'
                   r'last updated|e-?mail us|fact ?sheet)\b', re.I)


def norm(s):
    return re.sub(r'\s+', ' ', (s or '').strip().lower()).rstrip(' .;')


def log(msg):
    line = f'[{time.strftime("%Y-%m-%d %H:%M:%S")}] {msg}'
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(line + '\n')
    print(line, flush=True)


def hint_tyyp(ls):
    """None = ei ole vihje; muidu ('modaal'|'tingimus'|'imperatiiv')."""
    if MOD.search(ls):
        return 'modaal'
    if COND.search(ls) or (COND_ANY.search(ls) and ',' in ls):
        return 'tingimus'
    if IMP_START.search(ls):
        return 'imperatiiv'
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--modaalita', action='store_true',
                    help='v3: lisa modaalita tingimus-/imperatiivvihjed '
                         '(nav/UI-eelfiltriga); valjund det_hint3_rules.jsonl')
    ap.add_argument('--out', default=None, help='valjund-JSONL (ule kaib)')
    ap.add_argument('--limit', type=int, default=0,
                    help='t88tle ainult esimesed N vihjet (suitsutest)')
    args = ap.parse_args()

    if args.out:
        out_path = args.out
    elif args.modaalita:
        out_path = os.path.join(AJ, 'det_hint3_rules.jsonl')
    else:
        out_path = os.path.join(AJ, 'det_hint2_rules.jsonl')
    global OUT, LOG
    OUT, LOG = out_path, out_path.replace('.jsonl', '.log')

    # healed-tekstid
    segs = {}
    for line in open(os.path.join(BASE, 'out', 'segments.jsonl'),
                     encoding='utf-8'):
        r = json.loads(line)
        segs[r['segment_id']] = r['text']
    ovr = {}
    for line in open(os.path.join(AJ, 'source_overrides.jsonl'),
                     encoding='utf-8'):
        r = json.loads(line)
        ovr[r['segment_id']] = r['text']
    for sid, t in ovr.items():
        if sid in segs:
            segs[sid] = t
    log(f'segmente: {len(segs)} (healed {len(ovr)})')

    # kaetud allikalaused + koik olemasolevad reegeltekstid
    kaetud = set()
    cur = set()
    for f in ('full_chunk_certified.jsonl', 'full_corpus_certified.jsonl',
              'hint_guided_certified.jsonl', 'det_hint_certified.jsonl'):
        p = os.path.join(AJ, f)
        if not os.path.exists(p):
            continue
        for line in open(p, encoding='utf-8'):
            r = json.loads(line)
            kaetud.add(norm(r.get('source_sentence') or ''))
            cur.add(norm(r.get('rule_text') or ''))
    log(f'kaetud allikalaused: {len(kaetud)} | olemas reegeltekste: {len(cur)}')

    hints = []
    n_navui = 0
    for sid, text in segs.items():
        for l in re.split(r'(?<=[.!?])\s+', text):
            ls = l.strip()
            if len(ls.split()) < 5 or len(ls) > 600:
                continue
            tyyp = hint_tyyp(ls) if args.modaalita else (
                'modaal' if MOD.search(ls) else None)
            if tyyp is None:
                continue
            if tyyp != 'modaal' and NAVUI.search(ls):
                n_navui += 1
                continue
            if norm(ls) in kaetud:
                continue
            hints.append({'segment_id': sid, 'lause': ls, 'tyyp': tyyp})
    if args.modaalita:
        tyypid = {}
        for h in hints:
            tyypid[h['tyyp']] = tyypid.get(h['tyyp'], 0) + 1
        log(f'det-vihjeid v3 (modaal + modaalita, katmata): {len(hints)} '
            f'(jaotus {tyypid}, nav/UI-filter eemaldas {n_navui})')
    else:
        log(f'det-vihjeid v2 (koik modaalid, katmata): {len(hints)}')
    if args.limit:
        hints = hints[:args.limit]
        log(f'--limit: toodeldakse {len(hints)} vihjet')

    import rule_extractor as rx
    n_out = 0
    t0 = time.time()
    pref = 'DETHINT3' if args.modaalita else 'DETHINT2'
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
                    'rule_id': f"{pref}:{h['segment_id']}::{i}::{j}",
                    'segment_id': h['segment_id'],
                    'rule_text': rt,
                    'source_sentence': rule.get('source_sentence')
                                       or h['lause'],
                    'method': rule.get('method') or '',
                    'genre': str(genre),
                    'hint_tyyp': h['tyyp'],
                    'uus_vs_praegune': norm(rt) not in cur,
                }, ensure_ascii=False) + '\n')
            if (i + 1) % 500 == 0:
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
