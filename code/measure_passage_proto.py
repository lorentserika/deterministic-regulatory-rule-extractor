# -*- coding: utf-8 -*-
"""measure_passage_proto.py — passage-konteksti toestusprototüüp (analuus).

Iga phrase_found rea kohta (out/passage_phrase_analysis.jsonl, n=360):
  A) det-reegel hinnatud LAHTELAUSE vastu (kontroll);
  B-llm) "IF <llm_condition> THEN <reegel>" hinnatud LAIENDATUD allika
     vastu (konteksti-aken + lahtelause) — LLM-i sõnastus nagu on;
  B-ctx) "IF <konteksti-aken verbatim> THEN <reegel>" hinnatud sama allika
     vastu — tingimus tuleb OTSE passage'ist (produktsiooni-kujundus
     provenientsi-lipuga: ekstraktor ei lisa midagi, mida passage'is pole).

Konteksti-aken: kontekstisegmendi 1-2 järjestikust LAUST, mille skoor
(0.5*lisatud-tokenite kate + 0.5*lisatud-bigrammide kate) on parim (sama
sobitusloogika nagu analyze_passage_phrase.py). Segmendid on mediaaniga
~8,7 KB, seega terve segmendi parsimine pole produktsiooni-kujundus
ega arvutuslikult mõistlik.

Südamikku EI muudeta. Väljund: out/passage_proto_results.jsonl.

Kasutus:
  .venv/Scripts/python.exe -X utf8 measure_passage_proto.py [limit]
"""
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict

os.environ['RULE_EXTRACTOR_ENABLE_SOFT'] = '1'
os.environ['RULE_EXTRACTOR_KEEP_DUPLICATES'] = '1'

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

PP = os.path.join(BASE, 'out', 'passage_phrase_analysis.jsonl')
ANNOT = os.path.join(BASE, 'out', 'c_tier_gap_annotations.jsonl')
SEGS = os.path.join(BASE, 'out', 'segments_healed.jsonl')
OUT = os.path.join(BASE, 'out', 'passage_proto_results.jsonl')

STOP = set('''a an the and or of to in for on at by with from as is are was
were be been being it its this that these those he she they we you i not no
shall must may can will would should could if then than when where which who
whom whose what do does did have has had each any all such other into about
between under over after before during per within without upon'''.split())
TOK = re.compile(r"[a-z][a-z0-9\-]+")
IFRE = re.compile(r'^\s*IF\s+(.*?)\s+THEN\s+(.*)$', re.I | re.S)
SENT_SPLIT = re.compile(r'(?:\n+|(?<=[.!?])\s+)')
UNITS = re.compile(r"[a-z0-9]+(?:['’][a-z0-9]+)?")


def toks(text):
    return [t for t in TOK.findall((text or '').lower())
            if t not in STOP and len(t) > 2]


def bigrams(ts):
    return set(zip(ts, ts[1:]))


def units(text):
    return UNITS.findall((text or '').lower())


def is_subseq(needle, hay):
    it = iter(hay)
    return bool(needle) and all(any(u == c for u in it) for c in needle)


def tok_overlap(a, b):
    sa, sb = set(toks(a)), set(toks(b))
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / max(len(sa | sb), 1)


def find_window(doc, idx, cond, src_sent):
    """Parim 1-2-lauseline aken kontekstisegmendis (analyze_passage_phrase
    sobitusloogika segment -> siin lausetaseme aken + segmendi skoor)."""
    cond_t = toks(cond)
    src_t = set(toks(src_sent))
    added = [t for t in cond_t if t not in src_t]
    bg_added = {bg for bg in bigrams(cond_t)
                if added and (bg[0] in added or bg[1] in added)}
    best_seg_score, best_j = 0.0, None
    for j in range(max(0, idx - 20), min(len(doc), idx + 21)):
        txt = doc[j][2]
        if j == idx or (src_sent and src_sent in txt):
            continue
        tt = toks(txt)
        tset = set(tt)
        cov = len([t for t in added if t in tset]) / max(len(added), 1)
        bgc = (len(bg_added & bigrams(tt)) / len(bg_added)) if bg_added else 0.0
        score = 0.5 * cov + 0.5 * bgc
        if score > best_seg_score:
            best_seg_score, best_j = score, j
    if best_j is None:
        return '', None, 0.0, 0.0
    seg_text = doc[best_j][2]
    sents = [s.strip() for s in SENT_SPLIT.split(seg_text) if s.strip()]
    best_wscore, best_w = 0.0, ''
    best_cov = best_bgc = 0.0
    for start in range(len(sents)):
        for width in (1, 2):
            if start + width > len(sents):
                break
            w = ' '.join(sents[start:start + width])
            tt = toks(w)
            tset = set(tt)
            cov = len([t for t in added if t in tset]) / max(len(added), 1)
            bgc = (len(bg_added & bigrams(tt)) / len(bg_added)
                   if bg_added else 0.0)
            score = 0.5 * cov + 0.5 * bgc
            if score > best_wscore:
                best_wscore, best_w = score, w
                best_cov, best_bgc = cov, bgc
    return best_w, best_j - idx, best_cov, best_bgc


def match_rule(rules, rule_text):
    for rule in rules:
        if (rule.get('rule_text') or '') == rule_text:
            return rule
    best, bs = None, 0.0
    for rule in rules:
        ov = tok_overlap(rule.get('rule_text') or '', rule_text)
        if ov > bs:
            best, bs = rule, ov
    return best if bs >= 0.6 else None


def assess(rx, assess_rule_risk, finalize_risk, cand, source):
    # source on ALATI hinnatav (laiendatud) allikas; kandidaadi enda
    # source_sentence voib olla vaid uks lausetest.
    risk = assess_rule_risk(
        source,
        cand.get('rule_text') or '',
        rx._build_deontic(cand), cand.get('annotation'),
        cand.get('method') or '')
    m = risk.get('metrics') or {}
    acc = m.get('deterministic_acceptance_status') or 'unknown'
    level = finalize_risk(risk.get('flags') or [], m)['risk_level']
    comp = risk.get('comparison') or {}
    crit = (comp.get('deterministic_acceptance') or {}).get('criteria') or {}
    d1 = crit.get('D1_source_grounding') or {}
    d2 = crit.get('D2_component_roles') or {}
    return {'acc': acc, 'level': level, 'flags': risk.get('flags') or [],
            'd1': d1.get('status'), 'd1_evidence': d1.get('evidence') or [],
            'd2': d2.get('status'), 'd2_evidence': (d2.get('evidence')
                                                    or [])[:4],
            'comparison': comp.get('status')}


def main():
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 0

    import rule_extractor as rx
    from deterministic_rule_risk import assess_rule_risk, finalize_risk

    pp = [json.loads(l) for l in open(PP, encoding='utf-8')]
    pf = [r for r in pp if r.get('category') == 'phrase_found']
    if limit:
        pf = pf[:limit]

    ann_by_seg = defaultdict(list)
    for l in open(ANNOT, encoding='utf-8'):
        a = json.loads(l)
        ann_by_seg[a['segment_id']].append(a)

    docs = defaultdict(list)
    for l in open(SEGS, encoding='utf-8'):
        s = json.loads(l)
        docs[s['doc_id']].append(
            (s.get('segment_index', 0), s['segment_id'], s.get('text') or ''))
    doc = sorted(docs['DOC2026_01'])
    idx_by_sid = {sid: i for i, (_, sid, _) in enumerate(doc)}

    print(f'phrase_found: {len(pf)} rida', flush=True)
    stats = Counter()
    t0 = time.time()
    with open(OUT, 'w', encoding='utf-8') as out:
        for i, r in enumerate(pf, 1):
            cond = (r.get('llm_condition') or '').strip()
            sent = r['source_sentence']
            cands = [a for a in ann_by_seg.get(r['segment_id'], [])
                     if cond and cond in (a.get('llm_rule') or '')]
            cands_s = [a for c in [cands] for a in c
                       if a['source_sentence'] == sent]
            ann = (cands_s or cands or [None])[0]
            rec = {'segment_id': r['segment_id'], 'fix_hint': r['fix_hint'],
                   'llm_condition': cond, 'source_sentence': sent,
                   'tok_cov': r.get('tok_cov'), 'bg_cov': r.get('bg_cov')}
            if ann is None:
                rec['error'] = 'annotation_join_missing'
                stats['join_missing'] += 1
                out.write(json.dumps(rec, ensure_ascii=False) + '\n')
                continue
            rule_text = ann['rule_text']
            rec['rule_text'] = rule_text
            idx = idx_by_sid.get(r['segment_id'])
            window, dist, wcov, wbgc = find_window(doc, idx, cond,
                                                   sent.strip())
            rec['context_dist'] = dist
            rec['context_window'] = window
            rec['window_tok_cov'] = round(wcov, 3)
            rec['window_bg_cov'] = round(wbgc, 3)
            extended = (window.strip() + ' ' + sent.strip()).strip()
            rec['llm_cond_subseq_in_extended'] = is_subseq(
                units(cond), units(extended))

            try:
                # --- A: det-reegel lahtelause vastu ---
                rules_a, _ = rx.process_row(sent)
                cand_a = match_rule(rules_a, rule_text)
                if cand_a is None:
                    stats['a_not_reproduced'] += 1
                else:
                    ra = assess(rx, assess_rule_risk, finalize_risk,
                                cand_a, sent)
                    rec['a'] = ra
                    stats[f"a:{ra['acc']}/{ra['level']}"] += 1

                # --- B: laiendatud allikas ---
                rules_b, _ = rx.process_row(extended)
                ann_str = rules_b[0].get('annotation') if rules_b else None
                m = IFRE.match(rule_text)
                then_text = m.group(2).strip() if m else rule_text
                base = cand_a or {}
                if not ann_str:
                    stats['b_no_parse'] += 1
                else:
                    for variant, cond_text in (
                            ('b_llm', cond), ('b_ctx', window.strip())):
                        if not cond_text:
                            continue
                        cand_b = dict(base)
                        cand_b.update({
                            'rule_text': f'IF {cond_text} THEN {then_text}',
                            'condition': cond_text,
                            'action': (base.get('action') or then_text),
                            'else_action': '',
                            'annotation': ann_str,
                            'source_sentence': extended,
                            'method': 'explicit_conditional',
                        })
                        rb = assess(rx, assess_rule_risk, finalize_risk,
                                    cand_b, extended)
                        rec[variant] = rb
                        rec[f'{variant}_rule_text'] = cand_b['rule_text']
                        stats[f"{variant}:{rb['acc']}/{rb['level']}"] += 1
                        if rb['d1'] == 'pass':
                            stats[f'{variant}_d1_pass'] += 1
                        moved = (rb['level'] != 'high'
                                 and rb['acc'] != 'rejected')
                        stats[f'{variant}_moved' if moved
                              else f'{variant}_still'] += 1
                        if moved:
                            rec[f'{variant}_moved'] = True
            except Exception as exc:  # noqa: BLE001
                rec['error'] = f'{type(exc).__name__}: {exc}'
                stats['error'] += 1
            out.write(json.dumps(rec, ensure_ascii=False) + '\n')
            if i % 60 == 0:
                print(f'{i}/{len(pf)}, {(time.time()-t0)/60:.0f} min',
                      flush=True)

    total = max(len(pf), 1)
    print('\n=== PASSAGE-PROTO A/B ===')
    for k, n in stats.most_common():
        print(f'  {k}: {n}')
    for v in ('b_llm', 'b_ctx'):
        print(f"{v} moved_out: {stats[f'{v}_moved']} "
              f"({100 * stats[f'{v}_moved'] / total:.1f}%), "
              f"D1 pass: {stats[f'{v}_d1_pass']}")


if __name__ == '__main__':
    main()
