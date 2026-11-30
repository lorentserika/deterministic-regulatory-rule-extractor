"""Focused tests for accepted-candidate precision sampling."""

from freeze_accepted_precision_sample import allocate, requires_second_review, transformation_class


def test_allocation_has_exact_total_and_respects_population():
    sizes = {"large": 1000, "medium": 100, "tiny": 3}
    result = allocate(sizes, total=120, minimum=10)
    assert sum(result.values()) == 120
    assert all(0 < result[key] <= sizes[key] for key in sizes)
    assert result["tiny"] == 3


def test_transformation_classes_are_explicit():
    assert transformation_class({
        "rule_type": "constitutive", "constitutive_relation": "means"
    }) == "constitutive:means"
    assert transformation_class({
        "rule_type": "normative", "categorical": False,
        "condition_operator": {"marker_type": "IF"},
    }) == "conditional:if"
    assert transformation_class({
        "rule_type": "normative", "categorical": True,
        "modal_type": "obligation",
    }) == "categorical:obligation"


def test_second_review_selection_is_stable():
    assert requires_second_review(123) == requires_second_review(123)


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
    print(f"PASS: {len(tests)} accepted-sample tests")
