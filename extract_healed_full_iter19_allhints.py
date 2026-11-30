# -*- coding: utf-8 -*-
"""extract_healed_full_iter19_allhints.py — TAISJOOKS healed-korpusel (iter19,
kõik vihjed kaetud: iter18 dupkeep + unresolved + hint-fallback).

Sama loogika mis extract_healed_full_iter18_dupkeep.py, kuid lisaks:
  * RULE_EXTRACTOR_EMIT_UNRESOLVED_COND=1 — M2/M4 gate'ide tagasilükatud
    tingimuskandidaadid emiteeritakse klassina 'conditional_unresolved'
    (asendab eraldi extract_unresolved_cond_full.py jooksu).
  * RULE_EXTRACTOR_EMIT_HINT_FALLBACK=1 — iga lause, millel on
    reegli-vihje (modaal/normatiivsõna/tingimus), kuid mida ükski meetod
    ei katnud, saab kirje klassina 'R_hint_fallback' koos
    review_comment-iga (mis puudu on) ja hint_types väljaga.
  * pikad (>nlp.max_length) segmendid tükeldatakse automaatselt
    (RULE_EXTRACTOR_CHUNK_LONG, vaikimisi sees) — ei kao enam vaikselt.
  * valjundid *_iter19_allhints.*
  * reegli-väljadele lisatud: hint_types, unresolved_gate.

Valjundid:
  out/segments_healed_full_rules_iter19_allhints.jsonl      — reeglid + flag'id
  out/segments_healed_full_nonenglish_iter19_allhints.jsonl — valja visatud segmendid
  out/segments_healed_full_iter19_allhints.log              — progressilogi

Kaivitamine: .venv/Scripts/python.exe -X utf8 extract_healed_full_iter19_allhints.py
"""
import json
import os
import re
import sys
import time

os.environ['RULE_EXTRACTOR_ENABLE_SOFT'] = '1'
os.environ['RULE_EXTRACTOR_KEEP_DUPLICATES'] = '1'
os.environ['RULE_EXTRACTOR_EMIT_UNRESOLVED_COND'] = '1'
os.environ['RULE_EXTRACTOR_EMIT_HINT_FALLBACK'] = '1'

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

OUT = os.path.join(BASE, 'out', 'segments_healed_full_rules_iter19_allhints.jsonl')
OUT_NE = os.path.join(BASE, 'out', 'segments_healed_full_nonenglish_iter19_allhints.jsonl')
LOG = os.path.join(BASE, 'out', 'segments_healed_full_iter19_allhints.log')


def log(msg):
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(msg + '\n')
    print(msg, flush=True)


# ── mitte-inglise keele filter (deterministlik) ─────────────────────────
_NONLAT_RE = re.compile(
    '[΀-ϿЀ-ӿ؀-ۿ֐-׿ऀ-ॿ'
    '฀-๿ᄀ-ᇿ⼀-⿟぀-ヿ'
    '가-힯ሀ-፿]')

_EN_FUNC = set(('the a an and or of to in on for with by is are was were be '
                'been being that this these those it its as at from into '
                'you your we our they their he she his her not no if when '
                'than then so but will would can could should must may '
                'have has had do does did').split())
_FOREIGN_FUNC = set((
    'de da do das dos que em para com não nao uma um seja ao aos à pela '
    'pelo pelas pelos são sao como mais ou sua seu suas seus esta este '
    'estas estes isso entao então e o os as no na nos nas '
    'el la los las en una un es son del por muy también tambem '
    'le les des une est dans pour avec sur qui au aux du ces ce cette '
    'son sont etre être nous vous il elle ils elles ont pas '
    'der die das und ist mit für nicht eine ein einer einem einen sie '
    'wir ich werden wurde wird sind hat haben im zu vom den dem').split())


def non_english_reason(text):
    """Tagasta põhjus (str), kui segment pole tõenäoliselt inglise keeles,
    muidu None. Deterministlik: kirja-osakaal + funktsioonisõnade hääletus."""
    if not text:
        return None
    letters = [c for c in text if c.isalpha()]
    if len(letters) >= 40:
        nonlat = sum(1 for c in letters if _NONLAT_RE.match(c))
        if nonlat / len(letters) > 0.30:
            return f'nonlat_script:{nonlat}/{len(letters)}'
    words = [w.lower() for w in re.findall(r"[A-Za-zÀ-ÿ]+", text)
             if len(w) > 1]
    if len(words) >= 10:
        en = sum(1 for w in words if w in _EN_FUNC)
        fo = sum(1 for w in words if w in _FOREIGN_FUNC)
        if fo > en and fo >= 5:
            return f'foreign_func:{fo}>{en}'
    return None


def main():
    # vanad raw-tekstid + override'id H-komposiitide jaoks
    old_raw = {}
    with open(os.path.join(BASE, 'out', 'segments.jsonl'),
              encoding='utf-8') as f:
        for line in f:
            r = json.loads(line)
            old_raw[r['segment_id']] = r['text']
    ovr = {}
    ov_path = os.path.join(BASE, 'analysis', 'judge_improvement_20261007',
                           'source_overrides.jsonl')
    if os.path.exists(ov_path):
        with open(ov_path, encoding='utf-8') as f:
            for line in f:
                r = json.loads(line)
                ovr[r['segment_id']] = r['text']
    joiner = {}
    jm = os.path.join(BASE, 'out', 'segments_healing_map.jsonl')
    if os.path.exists(jm):
        with open(jm, encoding='utf-8') as f:
            for line in f:
                m = json.loads(line)
                joiner[m['new_id']] = m['joiner']

    active = []
    with open(os.path.join(BASE, 'out', 'segments_healed.jsonl'),
              encoding='utf-8') as f:
        for line in f:
            r = json.loads(line)
            if r.get('status') == 'active':
                active.append(r)
    log(f'active segmente: {len(active)}')

    # H-komposiidid override'idega (nagu extract_healed.py)
    segtext = {}
    for h in active:
        sid = h['segment_id']
        comps = h.get('heals')
        if comps and any(c in ovr for c in comps):
            A, B = comps[0], comps[-1]
            j = joiner.get(sid, ' ')
            segtext[sid] = ((ovr.get(A) or old_raw.get(A, '')).strip() + j
                            + (ovr.get(B) or old_raw.get(B, '')).strip())
        else:
            segtext[sid] = h.get('text') or ''

    # mitte-inglise filter
    dropped = []
    keep = []
    for h in active:
        sid = h['segment_id']
        reason = non_english_reason(segtext[sid])
        if reason:
            dropped.append({'segment_id': sid, 'reason': reason,
                            'text_algus': segtext[sid][:150]})
        else:
            keep.append(h)
    with open(OUT_NE, 'w', encoding='utf-8') as f:
        for r in dropped:
            f.write(json.dumps(r, ensure_ascii=False) + '\n')
    log(f'mitte-inglise filtriga valjas: {len(dropped)} -> {OUT_NE}')
    log(f'ekstraktimisele laheb: {len(keep)}')

    # RESUME (iter19): logipõhine jätk (sama mis iter17/iter18). Logi viimane
    # progressirida naitab, mitu ESIMEST keep-segmenti on taielikult
    # toodeldud (keep-jarjekord on deterministlik). Jatkame sealt ja
    # LISAME valjundisse juurde.
    done_n = 0
    if os.path.exists(LOG):
        with open(LOG, encoding='utf-8') as _lf:
            for _m in re.finditer(r'^(\d+)/\d+ seg,', _lf.read(), re.M):
                done_n = max(done_n, int(_m.group(1)))
    if done_n:
        log(f'RESUME: jaetan vahele esimesed {done_n} segmenti')
        keep = keep[done_n:]

    import rule_extractor as rx
    from deterministic_rule_risk import assess_rule_risk

    t0 = time.time()
    n_rules = 0
    with open(OUT, 'a', encoding='utf-8') as out:
        for i, h in enumerate(keep):
            sid = h['segment_id']
            try:
                rules, genre = rx.process_row(segtext[sid])
            except Exception as e:
                log(f'{i}/{len(keep)} {sid} VIGA: {e}')
                continue
            for rule in rules:
                try:
                    deontic = rx._build_deontic(rule)
                except Exception:
                    deontic = {}
                try:
                    risk = assess_rule_risk(rule.get('source_sentence') or '',
                                            rule.get('rule_text') or '',
                                            deontic, rule.get('annotation'),
                                            rule.get('method') or '')
                    flags = [str(x) for x in (risk.get('flags') or [])]
                except Exception:
                    flags = []
                out.write(json.dumps({
                    'segment_id': sid,
                    'old_segment_ids': h.get('heals'),
                    'heal_type': h.get('heal_type'),
                    'segment_type': h.get('segment_type'),
                    'rule_text': rule.get('rule_text') or '',
                    'source_sentence': rule.get('source_sentence') or '',
                    'method': rule.get('method') or '',
                    'agent_inherited': bool(rule.get('agent_inherited')),
                    'coordination_split': bool(rule.get('coordination_split')),
                    'relcl_extended': bool(rule.get('relcl_extended')),
                    'nominal_deontic': bool(rule.get('nominal_deontic')),
                    'rule_class': rule.get('rule_class') or '',
                    'soft_modal': bool(rule.get('soft_modal')),
                    'modal_strength': rule.get('modal_strength') or '',
                    'there_be': bool(rule.get('there_be')),
                    'review_comment': rule.get('review_comment') or '',
                    'duplicate_group_id': rule.get('duplicate_group_id') or '',
                    'duplicate_count': rule.get('duplicate_count') or 0,
                    'hint_types': list(rule.get('hint_types') or []),
                    'unresolved_gate': rule.get('unresolved_gate') or '',
                    'flags': flags,
                }, ensure_ascii=False) + '\n')
                n_rules += 1
            if (i + 1) % 200 == 0:
                el = time.time() - t0
                eta = el / (i + 1) * (len(keep) - i - 1) / 3600
                log(f'{i+1}/{len(keep)} seg, {n_rules} reeglit, '
                    f'{el/60:.0f} min, ETA {eta:.1f} h')
    log(f'VALMIS: {len(keep)} seg, {n_rules} reeglit, '
        f'{(time.time()-t0)/60:.0f} min')


if __name__ == '__main__':
    main()
