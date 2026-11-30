from corpus_adaptation import assess_inventory_need


def test_inventory_is_needed_for_novel_vocabulary():
    result = assess_inventory_need(
        {"operator", "agency"},
        {"noun.person"},
        {"operator", "agency", "permittee", "facility"},
        {"noun.person", "noun.artifact"},
        0,
        4,
        new_lemma_threshold=0.10,
        new_group_threshold=0.20,
        unresolved_threshold=0.25,
    )
    assert result["inventory_needed"] is True
    assert "new_lemma_rate" in result["reasons"]
    assert "new_wordnet_group_rate" in result["reasons"]


def test_inventory_is_not_needed_when_profile_is_covered():
    result = assess_inventory_need(
        {"operator", "agency"},
        {"noun.person"},
        {"operator", "agency"},
        {"noun.person"},
        0,
        2,
        new_lemma_threshold=0.10,
        new_group_threshold=0.20,
        unresolved_threshold=0.25,
    )
    assert result["inventory_needed"] is False
    assert result["reasons"] == []


def test_unresolved_candidates_trigger_inventory():
    result = assess_inventory_need(
        {"operator"},
        {"noun.person"},
        {"operator"},
        {"noun.person"},
        3,
        10,
        new_lemma_threshold=0.10,
        new_group_threshold=0.20,
        unresolved_threshold=0.25,
    )
    assert result["inventory_needed"] is True
    assert result["reasons"] == ["unresolved_candidate_rate"]
