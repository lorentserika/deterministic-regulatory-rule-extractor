"""Focused tests for blind annotation sample construction."""

from freeze_annotation_samples import make_candidates, requires_second_review, select_candidates


def test_candidate_builder_keeps_sentence_and_colon_block():
    unit = {
        "unit_id": "U-test",
        "text": (
            "Emergency steps: Operators must close the valve immediately. "
            "They must report the release to EPA. Ordinary context follows."
        ),
    }
    result = make_candidates(unit, "G-test", "development")
    assert any(item["kind"] == "sentence" for item in result)
    assert any(item["kind"] == "heading_list_block" for item in result)


def test_selection_is_deterministic_and_group_diverse():
    candidates = []
    for group in range(8):
        for index in range(3):
            candidates.append({
                "sample_id": f"S-{group}-{index}",
                "group_id": f"G-{group}",
                "kind": "heading_list_block" if index == 0 else "sentence",
            })
    left = select_candidates(candidates, count=12, min_groups=6, seed=42)
    right = select_candidates(list(reversed(candidates)), count=12, min_groups=6, seed=42)
    assert [item["sample_id"] for item in left] == [item["sample_id"] for item in right]
    assert len({item["group_id"] for item in left}) >= 6


def test_second_review_selection_is_stable():
    assert requires_second_review("S-fixed") == requires_second_review("S-fixed")


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
    print(f"PASS: {len(tests)} annotation sampling tests")
