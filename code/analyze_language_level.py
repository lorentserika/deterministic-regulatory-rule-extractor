# -*- coding: utf-8 -*-
"""Keeletaseme klassifikatsioon: Simple English / CNL / loomulik keel?
Vordlusmoodikud trusted vs rejected lausetel:
  Flesch Reading Ease, Flesch-Kincaid grade (silbilugeja heuristiline),
  leksikaline rikkus (unikaalseid lemmasid, TTR, hapax %),
  verbe ja klausleid lause kohta, subordinatsiooni indeks,
  keskmine sonapikkus, pikkade (>6 t2hte) sonade osakaal.
"""
import json
import re
from collections import Counter
from pathlib import Path

import spacy

IN = Path('out/_ling_rich_input.jsonl')
OUT = Path('out/language_level_20261115.json')

VOWELS = re.compile(r'[aeiouy]+')


def syllables(word):
    w = word.lower().strip('.,;:!?()')
    if not w:
        return 1
    groups = VOWELS.findall(w)
    n = len(groups)
    if w.endswith('e') and not w.endswith(('le', 'ee', 'ye')) and n > 1:
        n -= 1
    return max(n, 1)


CLAUSE_DEPS = {'advcl', 'relcl', 'ccomp', 'xcomp', 'acl', 'parataxis'}


def analyse(rows, nlp):
    texts = [r['src'] for r in rows]
    n_words = n_syll = n_sents = 0
    verbs_total = clause_total = sub_total = 0
    long_words = 0
    lemmas = Counter()
    depth_bands = Counter()
    per_sent_words = []
    for doc in nlp.pipe(texts, batch_size=256):
        toks = [t for t in doc if not t.is_punct and t.is_alpha]
        sents = list(doc.sents)
        n_sents += len(sents)
        n_words += len(toks)
        per_sent_words.extend(
            len([t for t in s if not t.is_punct]) for s in sents)
        for t in toks:
            s = syllables(t.text)
            n_syll += s
            long_words += len(t.text) > 6
            lemmas[t.lemma_.lower()] += 1
        verbs_total += sum(1 for t in doc if t.pos_ in ('VERB', 'AUX'))
        clause_total += 1 + sum(1 for t in doc if t.dep_ in CLAUSE_DEPS)
        sub_total += sum(1 for t in doc
                         if t.dep_ in ('advcl', 'relcl', 'ccomp', 'xcomp'))

    def dep_depth(doc):
        heads = [t.head.i for t in doc]
        best = 0
        for i in range(len(doc)):
            d, j = 0, i
            seen = set()
            while heads[j] != j and j not in seen:
                seen.add(j)
                j = heads[j]
                d += 1
            best = max(best, d)
        return best
    depth_bands = Counter()
    for doc in nlp.pipe(texts, batch_size=256):
        dd = dep_depth(doc)
        depth_bands[min(dd, 12)] += 1

    fre = (206.835 - 1.015 * (n_words / n_sents)
           - 84.6 * (n_syll / n_words))
    fk = (0.39 * (n_words / n_sents)
          + 11.8 * (n_syll / n_words) - 15.59)
    hapax = sum(1 for c in lemmas.values() if c == 1)
    return {
        'n_sentences': n_sents,
        'n_words': n_words,
        'words_per_sentence': round(n_words / n_sents, 1),
        'flesch_reading_ease': round(fre, 1),
        'flesch_kincaid_grade': round(fk, 1),
        'verbs_per_sentence': round(verbs_total / n_sents, 2),
        'clauses_per_sentence': round(clause_total / n_sents, 2),
        'subordinate_per_sentence': round(sub_total / n_sents, 2),
        'unique_lemmas': len(lemmas),
        'ttr': round(len(lemmas) / n_words, 3),
        'hapax_pct_of_vocab': round(100 * hapax / len(lemmas), 1),
        'long_word_pct': round(100 * long_words / n_words, 1),
        'depth_bands': {str(k): depth_bands[k]
                        for k in sorted(depth_bands)},
    }


def main():
    rows = [json.loads(l) for l in
            IN.read_text(encoding='utf-8').splitlines()]
    trusted = [r for r in rows if r['trusted']]
    rejected = [r for r in rows if not r['trusted']]
    nlp = spacy.load('en_core_web_sm', disable=['ner'])
    t = analyse(trusted, nlp)
    r = analyse(rejected, nlp)
    # keskmine sonapikkus eraldi (lihtsam)
    for name, subset, res in (('trusted', trusted, t),
                              ('rejected', rejected, r)):
        words = re.findall(r"[A-Za-z']+", ' '.join(
            x['src'] for x in subset))
        res['avg_word_len'] = round(
            sum(len(w) for w in words) / len(words), 2)
    report = {'trusted': t, 'rejected': r,
              'note': 'syllable counter heuristic; FK/FRE approximations'}
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=1),
                   encoding='utf-8')
    print(f"{'':24}{'trusted':>10}{'rejected':>10}")
    for k in t:
        if k != 'depth_bands':
            print(f'{k:24}{t[k]:>10}{r[k]:>10}')
    print('depth bands trusted:  ', t['depth_bands'])
    print('depth bands rejected: ', r['depth_bands'])
    print('->', OUT)


if __name__ == '__main__':
    main()
