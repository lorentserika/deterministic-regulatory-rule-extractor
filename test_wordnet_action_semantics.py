from wordnet_action_semantics import wordnet_action_profile


def test_agentive_action_has_animate_subject_frames():
    profile = wordnet_action_profile("submit")
    assert profile["sense_count"] > 0
    assert profile["agentive_sense_count"] > 0
    assert "verb.communication" in profile["lexnames"]


def test_nonagentive_event_does_not_gain_agentive_evidence():
    profile = wordnet_action_profile("occur")
    assert profile["status"] == "nonagentive_only", profile
    assert profile["agentive_sense_count"] == 0


def test_derivational_relations_are_evidence_not_a_decision():
    profile = wordnet_action_profile("operate")
    assert any(
        item["lemma"] == "operator" for item in profile["derivational_nouns"]
    ), profile
    assert profile["similar_to_used"] is False


if __name__ == "__main__":
    test_agentive_action_has_animate_subject_frames()
    test_nonagentive_event_does_not_gain_agentive_evidence()
    test_derivational_relations_are_evidence_not_a_decision()
