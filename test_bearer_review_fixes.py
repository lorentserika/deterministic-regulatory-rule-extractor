"""Semantic distinctions missed by the initial test-list runner."""
from bearer_expression import _subtree, _performer_type, derive_bearer_expression
from test_bearer_expression import risk, bex


def test_by_phrase_alone_does_not_prove_bearer_absent():
    r = risk('Reports must be submitted by the operator.',
             'Reports must be submitted by the operator.',
             'Reports', 'be submitted by the operator')
    b = bex(r)
    assert b['bearer_status'] == 'unresolved', b
    assert not b['addressee_assignable'], b
    assert b['action_performer']['promoted_to_bearer'] is False


def test_system_as_instrument_is_not_automatically_an_agent():
    r = risk('The program must be supported by a system of internal control.',
             'The program must be supported by a system of internal control.',
             'The program', 'be supported by a system of internal control')
    performer = bex(r)['action_performer']
    assert performer is not None, bex(r)
    assert performer['performer_type'] == 'unresolved', performer
    assert performer['promoted_to_bearer'] is False


def test_lexical_nonagentive_evidence_is_distinct_from_uncertainty():
    assert _performer_type({'wordnet_policy': 'NON_NORM_BEARER'}) == 'non_agentive_adjunct'
    assert _performer_type({'wordnet_policy': 'CONTEXT_DEPENDENT'}) == 'unresolved'


def test_empty_clause_analysis_remains_unresolved():
    b = derive_bearer_expression([], [], '')
    assert b['bearer_status'] == 'unresolved'
    assert not b['addressee_assignable']


def test_by_phrase_bearer_status_does_not_depend_on_invented_text():
    b = derive_bearer_expression([], [{'syntactic_role': 'passive_agent',
                                      'decision': 'accepted', 'text': 'operator'}], 'Reports')
    assert b['bearer_status'] == 'unresolved', b
    assert b['agent_field_role'] == 'unknown'


def test_dependency_cycle_cannot_loop_forever():
    assert _subtree([{'head': 1}, {'head': 0}], 0) == [0, 1]
