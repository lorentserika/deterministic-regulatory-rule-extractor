# -*- coding: utf-8 -*-
"""measure_heading_condition.py — M2: LLM-i IF-tingimuse allika mõõtmine.

Küsimus: kui palju paired LLM-reeglite IF-tingimustest on PÄRIT lähimast
pealkirjast (lehe/kaardi teema) või lähimast eelnevast lõigust?

Iga out/fallback_llm_coverage.jsonl paired rea kohta (n=6225):
  - eralda llm_rule-st IF-klausul;
  - M1 kontekst (passage_context.context_for): headings (page_title +
    card_title), prev_text (lähim eelnev paragraph; H-kaartidel kaardi ENDA
    kokkuvõte-tekst enne lauset — lause elab kaardi sees);
  - sisusõna-tokenite kate + bigramm-kate (analyze_passage_phrase.py loogika)
    eraldi pealkirja ja prev_text'i vastu; eraldi ka LISATUD tokenitele
    (tingimuse tokenid, mida lauses endas pole);
  - klassifikatsioon: heading_covers (tok-kate >= 0.6) / prevpara_covers /
    neither; lisaks heading_covers_added (lisatud tokenite kate >= 0.6) ja
    combo (tingimus ⊆ pealkiri ∪ lause).

Väljund: out/heading_condition_coverage.jsonl + stdout kokkuvõte.
Ei vaja spaCy't. Südamikku ei muudeta.

Kasutus:
  .venv/Scripts/python.exe -X utf8 measure_heading_condition.py [limit]
"""
import json
import os
import re
import sys
from collections import Counter, defaultdict

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

from passage_context import context_for

COV = os.path.join(BASE, 'out', 'fallback_llm_coverage.jsonl')
OUT = os.path.join(BASE, 'out', 'heading_condition_coverage.jsonl')

STOP = set('''a an the and or of to in for on at by with from as is are was
were be been being it its this that these those he she they we you i not no
shall must may can will would should could if then than when where which who
whom whose what do does did have has had each any all such other into about
between under over after before during per within without upon'''.split())
TOK = re.compile(r"[a-z][a-z0-9\-]+")
IFRE = re.compile(r'\bIF\b(.*?)\bTHEN\b', re.I | re.S)


def toks(text):
    return [t for t in TOK.findall((text or '').lower())
            if t not in STOP and len(t) > 2]


def bigrams(ts):
    return set(zip(ts, ts[1:]))


def coverage(cond_t, target_text):
    tset = set(toks(target_text))
    return (len([t for t in cond_t if t in tset]) / len(cond_t)
            if cond_t else 0.0)


def bg_coverage(cond_t, target_text):
    cb = bigrams(cond_t)
    if not cb:
        return 0.0
    tb = bigrams(toks(target_text))
    return len(cb & tb) / len(cb)


def main():
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    rows = []
    with open(COV, encoding='utf-8') as f:
        for line in f:
            r = json.loads(line)
            if r.get('status') == 'paired':
                rows.append(r)
    if limit:
        rows = rows[:limit]
    print(f'paired: {len(rows)} rida', flush=True)

    stats = Counter()
    by_subcat = defaultdict(Counter)
    examples = defaultdict(list)
    with open(OUT, 'w', encoding='utf-8') as out:
        for r in rows:
            m = IFRE.search(r.get('llm_rule') or '')
            if not m:
                stats['no_if_clause'] += 1
                continue
            cond = m.group(1).strip()
            sent = r['source_sentence']
            ctx = context_for(r['segment_id'])
            heading_text = ' '.join(ctx.get('headings') or [])
            own = ctx.get('own_text') or ''
            pos = own.find(sent[:60]) if sent else -1
            own_prefix = own[:pos] if pos > 0 else own
            prev_text = ctx.get('prev_paragraph') or own_prefix

            cond_t = toks(cond)
            src_t = set(toks(sent))
            added = [t for t in cond_t if t not in src_t]
            head_t = set(toks(heading_text))

            cov_h = coverage(cond_t, heading_text)
            cov_p = coverage(cond_t, prev_text)
            bg_h = bg_coverage(cond_t, heading_text)
            bg_p = bg_coverage(cond_t, prev_text)
            cov_h_added = (len([t for t in added if t in head_t])
                           / len(added) if added else 1.0)
            combo = (len([t for t in cond_t if t in head_t or t in src_t])
                     / len(cond_t) if cond_t else 0.0)

            if cov_h >= 0.6:
                cat = 'heading_covers'
            elif cov_p >= 0.6:
                cat = 'prevpara_covers'
            else:
                cat = 'neither'
            stats[cat] += 1
            stats[f'{cat}_total_cond'] += 0  # placeholder for readability
            if cov_h_added >= 0.6:
                stats['heading_covers_added'] += 1
            if combo >= 0.9:
                stats['combo_90'] += 1
            elif combo >= 0.75:
                stats['combo_75_90'] += 1
            subcat = r.get('subcat') or 'unknown'
            by_subcat[subcat][cat] += 1
            if cov_h >= 0.6 and cov_h_added >= 0.6:
                by_subcat[subcat]['heading_covers_added'] += 1
            key = f'{cat}' + ('+added' if cov_h_added >= 0.6 else '')
            if len(examples[key]) < 4:
                examples[key].append({
                    'segment_id': r['segment_id'], 'subcat': subcat,
                    'cond': cond, 'heading': heading_text,
                    'prev': prev_text[:160], 'sent': sent[:140]})
            out.write(json.dumps({
                'segment_id': r['segment_id'],
                'subcat': subcat,
                'source_sentence': sent,
                'llm_condition': cond,
                'heading_text': heading_text,
                'prev_text': prev_text[:400],
                'cov_heading': round(cov_h, 3),
                'cov_prevpara': round(cov_p, 3),
                'bg_heading': round(bg_h, 3),
                'bg_prevpara': round(bg_p, 3),
                'cov_heading_added': round(cov_h_added, 3),
                'combo_heading_sentence': round(combo, 3),
                'category': cat,
            }, ensure_ascii=False) + '\n')

    total = sum(stats[c] for c in ('heading_covers', 'prevpara_covers',
                                   'neither'))
    print(f'\n=== M2: LLM-tingimuse allikas (n={total}) ===')
    for c in ('heading_covers', 'prevpara_covers', 'neither'):
        print(f'  {c}: {stats[c]} ({100 * stats[c] / max(total, 1):.1f}%)')
    print(f'  heading_covers_added (lisatud-tokenid >=0.6): '
          f"{stats['heading_covers_added']} "
          f"({100 * stats['heading_covers_added'] / max(total, 1):.1f}%)")
    print(f"  combo (pealkiri+lause) >=0.9: {stats['combo_90']} "
          f"({100 * stats['combo_90'] / max(total, 1):.1f}%), "
          f"0.75-0.9: {stats['combo_75_90']}")
    print('\nsubcat kaupa:')
    for sc, c in sorted(by_subcat.items()):
        t = sum(v for k, v in c.items() if k in ('heading_covers',
                                                 'prevpara_covers',
                                                 'neither'))
        print(f'  {sc}: heading={c["heading_covers"]} '
              f'({100 * c["heading_covers"] / max(t, 1):.0f}%), '
              f'prevpara={c["prevpara_covers"]}, neither={c["neither"]}, '
              f'heading+added={c["heading_covers_added"]}')
    print('\n=== NÄITED ===')
    for key, items in examples.items():
        print(f'\n--- {key} ---')
        for e in items:
            print(f"  [{e['segment_id']}] {e['subcat']}")
            print(f"    tingimus: {e['cond'][:120]}")
            print(f"    pealkiri: {e['heading'][:120]}")


if __name__ == '__main__':
    main()
