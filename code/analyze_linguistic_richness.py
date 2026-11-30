# -*- coding: utf-8 -*-
"""analyze_linguistic_richness.py — kui keeleliselt rikkaliku tekstiga
ekstraktor toime tuleb: trusted vs mitte-trusted reeglite vordlus.

Andmed: rules.sqlite / full_corpus_certified (full_v1, 7 277 rida;
trusted=1 on sertifitseeritud). Analyys vaatab LAHTELAUSEID
(source_sentence), mitte reegli teksti.

Mootikad (spaCy en_core_web_sm):
  pikkus, sdepend-sugavus, advcl/relcl/ccomp/xcomp/acl, koordinatsioon,
  passiiv, negatsioon, modaalde lemma, tingimusmarkerid, arvud/moodud,
  PP-de arv, mitmelauselisus.

Valjund: out/linguistic_richness_20261115.json + stdout-tabel.
"""
import json
import sqlite3
from collections import Counter
from pathlib import Path

import spacy

DB = 'rules.sqlite'
OUT = Path('out/linguistic_richness_20261115.json')

COND_MARKERS = [
    'if', 'when', 'whenever', 'where', 'wherever', 'before', 'after',
    'unless', 'once', 'until', 'while', 'since', 'although', 'though',
    'provided', 'providing', 'in case', 'as long as', 'prior to',
    'in the event', 'upon',
]
MODALS = {'must', 'shall', 'may', 'should', 'can', 'could', 'will',
          'would', 'might', 'need', 'require', 'required'}


def depth(token):
    d, t = 0, token
    while t.head is not t:
        t = t.head
        d += 1
    return d


def sent_metrics(doc):
    deps = Counter(t.dep_ for t in doc)
    toks = [t for t in doc if not t.is_punct]
    heads = [t for t in doc if t.dep_ == 'ROOT']
    max_depth = max((depth(t) for t in doc), default=0)
    cond = [m for m in COND_MARKERS
            if m in (' ' + doc.text.lower() + ' ')]
    modals = sorted({t.lemma_.lower() for t in doc
                     if t.tag_ == 'MD' or t.lemma_.lower() in MODALS}
                    & MODALS)
    return {
        'words': len(toks),
        'max_depth': max_depth,
        'advcl': deps.get('advcl', 0),
        'relcl': deps.get('relcl', 0),
        'ccomp_xcomp': deps.get('ccomp', 0) + deps.get('xcomp', 0),
        'acl': deps.get('acl', 0),
        'conj': deps.get('conj', 0),
        'passive': deps.get('nsubjpass', 0) + deps.get('auxpass', 0),
        'neg': deps.get('neg', 0),
        'prep': deps.get('prep', 0),
        'num': sum(1 for t in doc if t.pos_ == 'NUM'
                   or any(e.label_ in ('CARDINAL', 'QUANTITY', 'PERCENT')
                          for e in doc.ents)),
        'cond_markers': cond,
        'modals': modals,
        'multi_sentence': len(list(doc.sents)) > 1,
        'root_pos': heads[0].pos_ if heads else None,
    }


def pct(part, whole):
    return round(100.0 * part / whole, 1) if whole else 0.0


def summarize(rows, key_fn):
    """rows: list of (metrics, method); koondstatistika."""
    n = len(rows)
    words = sorted(r[0]['words'] for r in rows)
    depths = sorted(r[0]['max_depth'] for r in rows)

    def med(xs):
        return xs[len(xs) // 2] if xs else 0

    def q90(xs):
        return xs[int(len(xs) * 0.9)] if xs else 0

    agg = {
        'n': n,
        'words_median': med(words),
        'words_q90': q90(words),
        'depth_median': med(depths),
        'depth_q90': q90(depths),
        'multi_sentence_pct': pct(sum(r[0]['multi_sentence'] for r in rows), n),
    }
    for field, label in (('advcl', 'advcl'), ('relcl', 'relcl'),
                         ('ccomp_xcomp', 'ccomp/xcomp'), ('acl', 'acl'),
                         ('conj', 'coordination'), ('passive', 'passive'),
                         ('neg', 'negation'), ('num', 'numbers'),
                         ('cond_markers', 'cond_marker'),
                         ('modals', 'modal')):
        agg[f'{label}_pct'] = pct(sum(bool(r[0][field]) for r in rows), n)
    agg['methods'] = dict(Counter(r[1] for r in rows).most_common())
    agg['modal_lemmas'] = dict(Counter(
        m for r in rows for m in r[0]['modals']).most_common())
    agg['cond_marker_dist'] = dict(Counter(
        c for r in rows for c in r[0]['cond_markers']).most_common(10))
    return agg


def main():
    con = sqlite3.connect(DB)
    cur = con.cursor()
    seen = {}
    for trusted, method, src in cur.execute(
            'SELECT trusted, method, source_sentence '
            'FROM full_corpus_certified'):
        k = (trusted, src)
        if k not in seen:
            seen[k] = (trusted, method, src)
    rows = list(seen.values())
    print(f'unikaalseid (trusted, source_sentence) paare: {len(rows)}')

    nlp = spacy.load('en_core_web_sm', disable=['ner'])
    trusted_rows, rejected_rows = [], []
    texts = [r[2] for r in rows]
    for (trusted, method, src), doc in zip(rows, nlp.pipe(texts,
                                                        batch_size=200)):
        m = sent_metrics(doc)
        (trusted_rows if trusted else rejected_rows).append((m, method))

    flags = Counter()
    for (f,) in cur.execute(
            'SELECT flags FROM full_corpus_certified WHERE trusted=0'):
        for fl in json.loads(f or '[]'):
            flags[fl] += 1

    report = {
        'source': 'rules.sqlite/full_corpus_certified (full_v1)',
        'parser': 'en_core_web_sm (ner off)',
        'trusted': summarize(trusted_rows, None),
        'rejected': summarize(rejected_rows, None),
        'rejected_top_flags': dict(flags.most_common(15)),
    }
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=1),
                   encoding='utf-8')

    t, r = report['trusted'], report['rejected']
    print(f"{'':22}{'trusted':>10}{'rejected':>10}")
    print(f"{'n':22}{t['n']:>10}{r['n']:>10}")
    for k in ('words_median', 'words_q90', 'depth_median', 'depth_q90',
              'multi_sentence_pct', 'advcl_pct', 'relcl_pct',
              'ccomp/xcomp_pct', 'acl_pct', 'coordination_pct',
              'passive_pct', 'negation_pct', 'numbers_pct',
              'cond_marker_pct', 'modal_pct'):
        print(f'{k:22}{t[k]:>10}{r[k]:>10}')
    print('\ntrusted methods:', t['methods'])
    print('trusted modals:', t['modal_lemmas'])
    print('trusted cond markers:', t['cond_marker_dist'])
    print('rejected top flags:', report['rejected_top_flags'])
    print('\n->', OUT)


if __name__ == '__main__':
    main()
