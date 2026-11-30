#!/usr/bin/env python3
"""Ad-hoc taastootmis-test deontic_extractor pooleli kohtadele.
Kasutab en_core_web_sm kiiruse huvides (vead on loogika-, mitte mudelipõhised).
"""
import rule_extractor as de
import spacy

# Vaheta sm-ile kiiruse huvides
de.nlp = spacy.load("en_core_web_sm")

TESTS = {
    "#3 negation (must NOT be inverted)": [
        "The waste management planning process does not have to be completed at one time.",
        "EPA grant recipients do not need to select the lowest priced item or service.",
        "Operators need not submit the form before the deadline.",
        "The applicant doesn't have to provide a separate certification.",
    ],
    "#1 prohibit X from Y": [
        "Small and large quantity handlers of universal waste are prohibited from diluting or treating universal waste.",
        "These standards prohibit disposal or treatment of the universal wastes.",
        "The operator is prohibited from discharging waste into the river.",
    ],
    "#2 epistemic may have/be/become": [
        "EPA may have accumulated lead in faucet aerators and water heaters.",
        "The water may become displaced or damaged and release contents.",
        "Floodwater may contain high levels of raw sewage.",
    ],
    "control (should still extract correctly)": [
        "The operator must submit a monitoring report every quarter.",
        "A facility may discharge wastewater only after obtaining a permit.",
        "Generators are prohibited from mixing hazardous waste with used oil.",
    ],
}

for label, sents in TESTS.items():
    print(f"\n{'='*70}\n{label}\n{'='*70}")
    for s in sents:
        rules, _genre = de.process_row(s)
        print(f"SRC : {s}")
        if not rules:
            print("  -> (no rule)")
        for r in rules:
            print(f"  -> {r['rule_text']}")
        print()