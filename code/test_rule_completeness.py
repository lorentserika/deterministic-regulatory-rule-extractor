"""Missing continuation guard: fragments must not pass by surface identity."""
import deterministic_rule_risk as risk_module
from test_deterministic_rule_risk import risk, _comparison_with_preserved_fields


INCOMPLETE = [
    "Generators should be aware that.",
    "EPA is responsible for reviewing data to determine whether.",
    "IF the search returns no jobs THEN note that",
    "Products must meet the following renewable content requirements.",
    "EPA is required to report on the following Superfund measures under GPRA.",
    "The plan should contain at least the following elements.",
    "Products must meet the following requirements: ",
    "Products must meet the following requirements: (i)",
    "Meet the following requirements. Contact EPA: ask for advice.",
]

def test_incomplete_candidate_requires_review():
    for text in INCOMPLETE:
        assert risk_module._rule_completeness_evidence(text), text


COMPLETE = [
    "Generators should be aware that state requirements may be stricter.",
    "EPA must determine whether the product can be registered.",
    "IF there are no jobs THEN note that new jobs are added daily",
    "Products must meet the following requirements: renewable content of 65%.",
    "The plan must contain the following elements:\n- inspection procedures;\n- records.",
    "Electricians must meet one of the following requirements: (i) Certification OR (ii) Graduation.",
    "The plan must contain the following elements: (1) inspection procedures; (2) records.",
    "Products must meet the following requirements, namely 65% renewable content.",
    "Products must meet the following requirements in Section 4.",
    "The plan must contain the following elements listed in Appendix A.",
    "The operator must submit the report the following day.",
    "The operator must report whether or not a spill occurred.",
    "You must record that.",
]

def test_complete_or_explicitly_linked_candidate_is_not_flagged():
    for text in COMPLETE:
        assert not risk_module._rule_completeness_evidence(text), text


def test_completeness_is_required_by_every_method():
    for method in risk_module._METHOD_CRITERIA_MATRIX:
        comparison = _comparison_with_preserved_fields()
        comparison['fields']['rule_completeness'] = {'status': 'unresolved'}
        acceptance = risk_module._deterministic_acceptance(comparison, [], method)
        assert acceptance['status'] == 'review'
        assert acceptance['criteria']['D0_rule_existence']['status'] == 'review'


def test_identical_fragment_is_not_accepted_or_formalizable():
    text = 'Generators should be aware that.'
    result = risk(text, text, 'Generators', '', 'be aware that',
                  modal_type='recommendation', modal='should')
    assert result['comparison']['fields']['rule_completeness']['status'] == 'unresolved'
    assert result['acceptance_status'] == 'review'
    assert result['manual_review_required']
    assert not result['output_policy']['formalization_eligible']


def test_incompleteness_does_not_weaken_existing_failure():
    comparison = _comparison_with_preserved_fields()
    comparison['fields']['rule_completeness'] = {'status': 'unresolved'}
    comparison['fields']['modality'] = {'status': 'changed'}
    assert risk_module._deterministic_acceptance(
        comparison, [], 'deontic_modal')['status'] == 'rejected'


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_") and callable(test):
            test()
            print("[OK]", name)
