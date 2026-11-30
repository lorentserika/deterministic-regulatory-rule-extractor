"""Focused tests for the source-unit evaluation split."""

from freeze_evaluation_units import (
    DisjointSet,
    canonical_url,
    connect_continuations,
    connect_rare_clauses,
    contains,
    tokens,
)


def test_canonical_url_removes_fragment_and_trailing_slash():
    assert canonical_url("HTTPS://EPA.GOV/a//b/#part") == "https://epa.gov/a/b"


def test_token_sequence_containment_is_not_bag_of_words():
    haystack = tokens("an operator must safely retain all records")
    assert contains(haystack, tokens("must safely retain"))
    assert not contains(haystack, tokens("retain safely"))


def test_adjacent_continuation_overlap_connects_units():
    shared = tuple(f"word{index}" for index in range(40))
    units = [
        {"index": 0, "row_id": 10, "kind": "continuation", "tokens": ("before",) + shared},
        {"index": 1, "row_id": 11, "kind": "continuation", "tokens": shared + ("after",)},
    ]
    dsu = DisjointSet(2)
    assert connect_continuations(dsu, units) == 1
    assert dsu.find(0) == dsu.find(1)


def test_numeric_and_near_duplicate_clauses_are_checked():
    base = tuple("the regulated operator must retain complete inspection records for a period of 30 days after final closure".split())
    numeric = tuple("the regulated operator must retain complete inspection records for a period of 60 days after final closure".split())
    near = tuple("the regulated operator must retain complete inspection and records for a period of 30 days after final closure".split())
    units = [
        {"index": 0, "clauses": {base}},
        {"index": 1, "clauses": {numeric}},
        {"index": 2, "clauses": {near}},
    ]
    dsu = DisjointSet(3)
    counts, common_units = connect_rare_clauses(dsu, units, max_frequency=4)
    assert counts["numeric_repeated_clauses"] >= 1
    assert counts["near_duplicate_clause_pairs"] >= 1
    assert not common_units
    assert dsu.find(0) == dsu.find(1) == dsu.find(2)


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
    print(f"PASS: {len(tests)} source-unit split tests")
