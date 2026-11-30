"""Regression checks for conditions lost before rule extraction."""
import rule_extractor as extractor


def test_event_without_that_retains_numeric_trigger():
    source = ('In the event an operator notifies more than 1,000 persons at one time, '
              'the operator shall notify the agency.')
    rules, _ = extractor.process_row(source)
    relevant = [r for r in rules if 'notify the agency' in r['rule_text']]
    assert relevant
    assert all('1,000' in (r.get('condition') or '') for r in relevant), relevant


def test_numbered_fronted_condition_stays_with_both_actions():
    source = ('(d) (3) If a breach is limited to stolen login credentials '
              'the operator shall notify the consumer and shall advise the consumer to change the password.')
    rules, _ = extractor.process_row(source)
    assert rules
    assert all('breach' in (r.get('condition') or '') for r in rules), rules
    assert any('notify' in r['rule_text'] for r in rules)
    assert any('advise' in r['rule_text'] for r in rules)


def test_email_in_prose_survives_cleanup():
    source = 'If login credentials for an email account are acquired, the operator must notify the consumer.'
    assert extractor.clean_text(source) == source


def test_standalone_email_navigation_is_removed():
    assert extractor.clean_text('Email\nThe operator must notify the agency.') == 'The operator must notify the agency.'


def test_demonstrative_that_does_not_break_condition_guard():
    source = ('If a customer requests a record, the record is frozen, and '
              'the customer does not allow access for that period, the agency may reject the application.')
    doc = extractor.nlp(source)
    cut = source.index('the customer does not')
    assert extractor._preposed_cond_guard(source[:cut], source[cut:], doc, cut)


def test_fronted_condition_retains_restrictive_relative_clause():
    source = ('If a report does not exist for a consumer on behalf of whom a representative '
              'seeks a freeze, the agency shall create a record.')
    doc = extractor.nlp(source)
    condition = extractor.extract_condition(source, next(doc.sents))
    assert condition is not None
    assert 'on behalf of whom a representative seeks a freeze' in condition['text']


def test_alternative_local_when_clause_is_not_promoted_to_global_condition():
    source = ('(d) (4) If a breach concerns login credentials for an email account:\n'
              '(A) the operator shall not use that account; and\n'
              '(B) the operator shall notify by mail or by a notice delivered online '
              'when the consumer connects from a familiar location.')
    rules, _ = extractor.process_row(source)
    assert rules
    for rule in rules:
        assert 'breach concerns login credentials' in (rule.get('condition') or ''), rule
        assert 'familiar location' not in (rule.get('condition') or ''), rule
    assert any('when the consumer connects from a familiar location' in r['action'] for r in rules)
