"""Conservative WordNet alignment audit for the frozen cascade review table.

This is an audit layer only: it never changes LLM rules, deterministic flags,
or human judgements. WordNet evidence is lexical and sense-ambiguous; statuses
are therefore supported/partial/unknown, never an automatic correctness label.
"""
from collections import Counter
from copy import copy
from datetime import datetime
import re
from pathlib import Path

from nltk.corpus import wordnet as wn
from nltk.stem import WordNetLemmatizer
from openpyxl import load_workbook
from openpyxl.styles import Alignment, Font, PatternFill

ROOT = Path(__file__).resolve().parent
INPUT = sorted((ROOT / 'out_verify').glob('cascade_deterministic_manual_review_rechecked_*.xlsx'))[-1]
STOP = set('a an the and or if then else of to in on for from with by as at is are be been being was were this that these those it its their our your you we they he she them his her may might can could will would should must need needs required require generally also not no all any one some more most about into during after before through under over between'.split())
LEMMATIZER = WordNetLemmatizer()
WORD = re.compile(r"[A-Za-z][A-Za-z'-]*")


def tokens(text):
    return [LEMMATIZER.lemmatize(x.lower().strip("'-")) for x in WORD.findall(str(text or ''))
            if len(x.strip("'-")) > 2 and x.lower() not in STOP]


def forms(word):
    """Conservative WordNet lexical closure: lemma/synonym only.

    Hypernyms are reported separately and never count as full support, because
    replacing a specific EPA entity with a broad class can alter the rule.
    """
    result = {word}
    hyper = set()
    for pos in ('n', 'v', 'a', 'r'):
        for syn in wn.synsets(word, pos=pos):
            result.update(l.name().replace('_', ' ') for l in syn.lemmas())
            for parent in syn.hypernyms():
                hyper.update(l.name().replace('_', ' ') for l in parent.lemmas())
    return {x.lower() for x in result}, {x.lower() for x in hyper}


def align(component, source):
    wanted = tokens(component)
    available = set(tokens(source))
    exact = []
    synonym = []
    hypernym = []
    unmatched = []
    for word in wanted:
        if word in available:
            exact.append(word)
            continue
        synonyms, hypers = forms(word)
        syn_hit = sorted(synonyms & available)
        if syn_hit:
            synonym.append(f'{word}→{syn_hit[0]}')
            continue
        hyper_hit = sorted(hypers & available)
        if hyper_hit:
            hypernym.append(f'{word}→{hyper_hit[0]}')
            continue
        unmatched.append(word)
    if not wanted:
        status = 'not_applicable'
    elif not unmatched and not hypernym:
        status = 'supported_wordnet' if synonym else 'supported_exact'
    elif len(unmatched) / len(wanted) <= .25:
        status = 'partial_support'
    else:
        status = 'unknown'
    return {'status': status, 'content_tokens': wanted, 'exact': exact,
            'synonym_matches': synonym, 'hypernym_matches': hypernym,
            'unmatched': unmatched}


def parse_rule(rule):
    text = str(rule or '').strip()
    match = re.match(r'^\s*IF\s+(?P<condition>.*?)\s+THEN\s+(?P<action>.*)$', text, re.I | re.S)
    if not match:
        return {'condition': '', 'action': text, 'agent': '', 'modal': ''}
    condition, action = match.group('condition').strip(), match.group('action').strip()
    els = re.search(r'\s+ELSE\s+', action, re.I)
    if els:
        action = action[:els.start()].strip()
    modal = re.search(r'\b(must not|must|shall not|shall|may not|may|should not|should|required to|need to|can|could|might|will)\b', action, re.I)
    if modal:
        agent = action[:modal.start()].strip(' ,;')
        act = action[modal.end():].strip(' ,;.')
    else:
        agent, act = '', action
    return {'condition': condition, 'action': act, 'agent': agent,
            'modal': modal.group(1).lower() if modal else ''}


def main():
    book = load_workbook(INPUT)
    ws = book['Ülevaatus_1809']
    headers = {c.value: c.column for c in ws[1]}
    required = {'rule_id', 'llm_rule', 'lähtelause_automaatne', 'lähtesegment'}
    assert required <= set(headers)
    cols = ['wn_source_scope', 'wn_condition', 'wn_agent', 'wn_action',
            'wn_unmatched_content', 'wn_synonym_evidence', 'wn_hypernym_evidence',
            'wn_review_note']
    start = ws.max_column + 1
    for i, name in enumerate(cols, start):
        ws.cell(1, i, name)
        ws.cell(1, i)._style = copy(ws.cell(1, 1)._style)
    detail = book.create_sheet('WordNet_semantiline_audit')
    detail_headers = ['rule_id', 'segment_id', 'llm_rule', 'source_scope', 'condition_status',
                      'agent_status', 'action_status', 'condition_unmatched', 'agent_unmatched',
                      'action_unmatched', 'synonym_evidence', 'hypernym_evidence', 'limitation']
    detail.append(detail_headers)
    counts = Counter()
    for row in range(2, ws.max_row + 1):
        rule = ws.cell(row, headers['llm_rule']).value or ''
        sentence = ws.cell(row, headers['lähtelause_automaatne']).value or ''
        segment = ws.cell(row, headers['lähtesegment']).value or ''
        source = sentence if str(sentence).strip() and 'weak lexical candidate' not in str(sentence).lower() else segment
        scope = 'evidence_sentence' if source == sentence else 'full_segment'
        parts = parse_rule(rule)
        result = {k: align(parts[k], source) for k in ('condition', 'agent', 'action')}
        unmatched = '; '.join(f'{k}: {", ".join(v["unmatched"])}' for k,v in result.items() if v['unmatched'])
        synonyms = '; '.join(f'{k}: {", ".join(v["synonym_matches"])}' for k,v in result.items() if v['synonym_matches'])
        hypernyms = '; '.join(f'{k}: {", ".join(v["hypernym_matches"])}' for k,v in result.items() if v['hypernym_matches'])
        supported = all(v['status'] in ('supported_exact', 'supported_wordnet', 'not_applicable') for v in result.values())
        note = ('WordNet supports lexical alignment only; it does not validate modality, negation, roles, '
                'condition scope, or domain sense. ' + ('No unmatched content token found.' if supported else 'Manual review required.'))
        values = [scope, result['condition']['status'], result['agent']['status'], result['action']['status'], unmatched, synonyms, hypernyms, note]
        for i, value in enumerate(values, start):
            cell = ws.cell(row, i, value)
            cell.alignment = Alignment(wrap_text=True, vertical='top')
        counts[(scope, tuple(v['status'] for v in result.values()))] += 1
        detail.append([ws.cell(row, headers['rule_id']).value, ws.cell(row, headers['segment_id']).value,
                       rule, scope, result['condition']['status'], result['agent']['status'], result['action']['status'],
                       ', '.join(result['condition']['unmatched']), ', '.join(result['agent']['unmatched']),
                       ', '.join(result['action']['unmatched']), synonyms, hypernyms,
                       'WordNet is lexical evidence, not a correctness verdict; inspect technical terms and modality manually.'])
    # Style and filter, then preserve existing sheets/cells in a separate output.
    for sheet in (ws, detail):
        sheet.freeze_panes = 'E2'
        sheet.auto_filter.ref = sheet.dimensions
        for c in sheet[1]:
            c.font = Font(bold=True, color='FFFFFF')
            c.fill = PatternFill('solid', fgColor='305496')
    for i in range(start, start + len(cols)):
        ws.column_dimensions[ws.cell(1, i).column_letter].width = 42
    for i in range(1, detail.max_column + 1):
        detail.column_dimensions[detail.cell(1, i).column_letter].width = 35
    out = INPUT.with_name('cascade_deterministic_manual_review_wordnet_' + datetime.now().strftime('%Y%m%d_%H%M%S') + '.xlsx')
    book.save(out)
    print(out)
    print('rows', ws.max_row - 1)
    print('status combinations', counts.most_common(12))
    print('source note: WordNet statuses are candidate alignment evidence, not accepted/rejected verdicts.')


if __name__ == '__main__':
    main()
