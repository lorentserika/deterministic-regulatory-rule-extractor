"""Add existing structured-semantics and norm-bearer evidence to WordNet audit."""
from collections import Counter
from copy import copy
from datetime import datetime
from functools import lru_cache
from pathlib import Path
import re

import spacy
from openpyxl import load_workbook
from openpyxl.styles import Alignment, Font, PatternFill

import structured_semantics as ss
import norm_bearer_semantics as nb
from wordnet_semantic_audit import parse_rule

ROOT = Path(__file__).resolve().parent
INPUT = sorted((ROOT / 'out_verify').glob('cascade_deterministic_manual_review_wordnet_*.xlsx'))[-1]


def annotation(doc):
    return [{'sentence': sent.text, 'tokens': [
        {'text': t.text, 'lemma': t.lemma_, 'pos': t.pos_, 'tag': t.tag_,
         'dep': t.dep_, 'head': t.head.i-sent.start, 'ent_type': t.ent_type_}
        for t in sent]} for sent in doc.sents]


def source_evidence(text, nlp):
    doc = nlp(text)
    groups = annotation(doc)
    empty = {'text': '', 'annotation': []}
    deontic = {'condition': empty.copy(), 'agent': empty.copy(),
               'action': {'text': text, 'annotation': []},
               'else_action': empty.copy(), 'modal': {'text': '', 'annotation': []},
               'modal_type': '', 'rule_type': 'normative'}
    structured = ss.enrich_deontic(deontic, groups, text)
    predicates, arguments, negated = [], [], []
    for pred in (structured.get('action', {}).get('semantics', {}).get('predicates') or []):
        predicates.append(str(pred.get('lemma') or pred.get('surface') or ''))
        negated.append(bool(pred.get('negated')))
        arguments.extend(f"{a.get('role')}={a.get('canonical_text') or a.get('text')}"
                         for a in pred.get('arguments') or [])
    subjects = []
    for sent in doc.sents:
        for token in sent:
            if token.dep_ in {'nsubj', 'nsubjpass'}:
                ev = nb.norm_bearer_evidence(token.lemma_, token.text, token.ent_type_,
                                             token.pos_, 'subject', token.head.lemma_)
                subjects.append(f"{token.text}:{ev['decision']}:{ev['wordnet_policy']}:{ev['reason']}")
    status = structured.get('action', {}).get('semantics', {}).get('status') or 'unresolved'
    return {'structured_status': status, 'predicates': predicates,
            'arguments': arguments, 'negated': negated, 'subjects': subjects}


def rule_bearer(rule):
    parts = parse_rule(rule)
    agent = parts.get('agent') or ''
    if not agent:
        return 'implicit_or_unresolved'
    words = re.findall(r"[A-Za-z]+", agent)
    if not words:
        return 'unresolved'
    # Use the head-like final content word as a lexical candidate; source role
    # alignment remains a separate structural check.
    word = words[-1]
    ev = nb.norm_bearer_evidence(word, agent, '', '', 'subject', '')
    return f"{agent}:{ev['decision']}:{ev['wordnet_policy']}:{ev['reason']}"


def main():
    nlp = spacy.load('en_core_web_sm')
    book = load_workbook(INPUT)
    ws = book['Ülevaatus_1809']
    h = {c.value: c.column for c in ws[1]}
    cols = ['struct_source_status', 'struct_source_predicates', 'struct_source_arguments',
            'struct_source_negation', 'norm_bearer_source', 'norm_bearer_rule',
            'semantic_audit_priority']
    start = ws.max_column + 1
    for i, name in enumerate(cols, start):
        ws.cell(1, i, name); ws.cell(1, i)._style = copy(ws.cell(1, 1)._style)
    detail = book.create_sheet('Struktuur_normikandja_audit')
    detail.append(['rule_id', 'source_status', 'predicates', 'arguments', 'negation',
                   'source_norm_bearers', 'rule_norm_bearer', 'priority', 'limitation'])
    cache = {}
    counts = Counter()
    for row in range(2, ws.max_row + 1):
        source = ws.cell(row, h['lähtelause_automaatne']).value or ws.cell(row, h['lähtesegment']).value or ''
        source = str(source)
        if source not in cache:
            cache[source] = source_evidence(source, nlp)
        ev = cache[source]
        rule = str(ws.cell(row, h['llm_rule']).value or '')
        rb = rule_bearer(rule)
        wn = [str(ws.cell(row, h[x]).value or '') for x in ('wn_condition', 'wn_agent', 'wn_action')]
        priority = ('high' if ev['structured_status'] != 'parsed' or any(x in {'unknown', 'partial_support'} for x in wn)
                    or any(':rejected:' in x or ':review:' in x for x in ev['subjects']) else 'normal')
        vals = [ev['structured_status'], '; '.join(ev['predicates']), '; '.join(ev['arguments']),
                'negated' if any(ev['negated']) else 'not_detected', '; '.join(ev['subjects']), rb, priority]
        for i, val in enumerate(vals, start):
            ws.cell(row, i, val).alignment = Alignment(wrap_text=True, vertical='top')
        detail.append([ws.cell(row, h['rule_id']).value, *vals,
                       'spaCy dependency-derived structure and WordNet norm-bearer evidence are diagnostic only; they do not prove semantic correctness.'])
        counts[(ev['structured_status'], priority)] += 1
    for sheet in (ws, detail):
        sheet.auto_filter.ref = sheet.dimensions; sheet.freeze_panes = 'E2'
        for c in sheet[1]:
            c.font = Font(bold=True, color='FFFFFF'); c.fill = PatternFill('solid', fgColor='305496')
    for i in range(start, start+len(cols)): ws.column_dimensions[ws.cell(1,i).column_letter].width = 38
    for i in range(1, detail.max_column+1): detail.column_dimensions[detail.cell(1,i).column_letter].width = 38
    out = INPUT.with_name('cascade_deterministic_manual_review_semantic_' + datetime.now().strftime('%Y%m%d_%H%M%S') + '.xlsx')
    book.save(out)
    print(out); print('cached source texts',len(cache)); print('statuses',counts)


if __name__ == '__main__': main()
