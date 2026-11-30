"""Lokaalse eelfiltri regressioonitestid."""

from verify_extractor_with_grok420nr import local_span_precheck


def item(source, agent, condition, action):
    return ("r1", "deontic_modal", source, "", agent, condition, action,
            "obligation")


assert not local_span_precheck(item(
    "The operator must submit the report.", "The operator", "",
    "submit the report"))
assert "agent_hallucinated" in local_span_precheck(item(
    "The operator must submit the report.", "The agency", "",
    "submit the report"))
assert "agent_wrong_span" in local_span_precheck(item(
    "The operator must submit the report.", "The operator",
    "", "The operator must submit the report"))
assert "duplicated_condition" in local_span_precheck(item(
    "If a spill occurs, the operator must report it.", "the operator",
    "a spill occurs", "report it after a spill occurs"))
print("KÕIK LOKAALSE EELFILTRI TESTID LÄBISID")
