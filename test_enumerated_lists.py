"""Regression cases for preserving and binding governing list clauses."""
from enumerated_lists import parse_enumerations


def test_nested_and_or_remain_grouped():
    source = ('The operator must provide all of: (A) a request; and '
              '(B) one of: (i) a card; or (ii) a passport.')
    block, = parse_enumerations(source)
    assert block['source'] == source
    assert block['tree']['operator'] == 'AND'
    assert block['tree']['items'][1]['operator'] == 'OR'


def test_alphabetic_c_and_d_are_siblings():
    block, = parse_enumerations(
        'The operator shall provide: (a) a name; (b) a date; (c) a number; and (d) an address.')
    assert len(block['tree']['items']) == 4
    assert block['tree']['operator'] == 'AND'


def test_scope_ends_at_next_higher_section():
    source = ('The agency must receive: (A) the request; and (B) identification. '
              '(b) The agency must retain the record.')
    block, = parse_enumerations(source)
    assert block['source'].endswith('identification.')
    assert 'retain' not in block['source']


def test_ambiguous_connectives_remain_unresolved():
    block, = parse_enumerations('The operator must provide: (a) A; and (b) B; or (c) C.')
    assert block['tree']['operator'] == 'UNRESOLVED'


def test_inline_mixed_connectives_are_not_flattened():
    block, = parse_enumerations('The agency must provide: name, date and address or number.')
    assert block['tree']['operator'] == 'UNRESOLVED'


def test_explanatory_sentences_do_not_hide_next_sibling():
    source = ('The program must meet all of the following: (1) safeguards. '
              '(2) independent assessments. The review must be annual. '
              '(3) disciplinary measures.')
    block, = parse_enumerations(source)
    assert len(block['tree']['items']) == 3
    assert block['tree']['operator'] == 'AND'
    assert block['source'] == source


def test_process_row_preserves_received_documents_and_condition():
    import rule_extractor as extractor
    source = ('A consumer reporting agency shall place a security freeze within five days '
              'after receiving from a consumer: (A) the request; and (B) proper identification.')
    rules, _ = extractor.process_row(source)
    rule, = [r for r in rules if r['method'] == 'enumerated_rule']
    assert rule['source_sentence'] == source
    assert '(A) the request' in rule['rule_text']
    assert '(B) proper identification' in rule['condition']
    assert rule['enumerations'][0]['role'] == 'condition'
    assert rule['enumerations'][0]['tree']['operator'] == 'AND'
    assert extractor._build_deontic(rule)['enumerations'] == rule['enumerations']


def test_process_row_keeps_alternative_permission_and_local_guard():
    import rule_extractor as extractor
    source = ('The agency may notify a consumer by one of the following methods: '
              '(a) mail; or (b) telephone, if the consumer has a telephone number.')
    rules, _ = extractor.process_row(source)
    rule, = [r for r in rules if r['method'] == 'enumerated_rule']
    assert rule['enumerations'][0]['tree']['operator'] == 'OR'
    assert 'if the consumer has a telephone number' in rule['enumerations'][0]['tree']['items'][1]['text']
    assert rule['source_sentence'] == source


def test_process_row_inline_object_list_retains_following_sentence():
    import rule_extractor as extractor
    source = ('The agency must not change the following information: name, date and address. '
              'The agency must keep a record.')
    rules, _ = extractor.process_row(source)
    listed, = [r for r in rules if r['method'] == 'enumerated_rule']
    assert 'name, date and address' in listed['action']
    assert any('keep a record' in r['rule_text'] for r in rules)
