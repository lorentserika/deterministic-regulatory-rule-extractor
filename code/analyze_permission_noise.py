#!/usr/bin/env python3
"""Analyze noise patterns in permission (may/can) rules."""
import json
import re
from collections import Counter

rules = []
with open("prolog_out/deontic_extract/deontic_rules.jsonl", "r", encoding="utf-8") as f:
    for line in f:
        rules.append(json.loads(line))

perm = [r for r in rules if r.get("modal_type") == "permission"]
print("Total permission rules:", len(perm))
print()

modal_counts = Counter(r.get("modal", "").lower() for r in perm)
print("By modal word:")
for m, c in modal_counts.most_common():
    print("  %s: %d" % (m, c))
print()

cat_names = [
    "informational", "scientific", "capability", "possibility",
    "passive_desc", "status_eligible", "regulatory", "other",
]
categories = {c: [] for c in cat_names}

for r in perm:
    src = r.get("source_sentence", "").lower()
    modal = r.get("modal", "").lower()
    agent = r.get("agent", "").lower()

    if re.search(
        r"\b(you|users?|visitors?|we)\b.*\b(may|can)\b\s+(?:also\s+)?"
        r"(?:find|visit|see|view|want|wish|need|use|access|check|review|"
        r"refer|go to|look|search|browse|explore|consider|choose|select|"
        r"contact|call|reach|email|write)", src
    ):
        categories["informational"].append(r)
    elif re.search(
        r"\b(?:may|can)\b\s+(?:be\s+)?(?:harmful|dangerous|toxic|"
        r"contaminated|exposed|present|found\s+in|detected|released|"
        r"emitted|affected|impacted|at\s+risk)", src
    ):
        categories["scientific"].append(r)
    elif modal == "can" and re.search(
        r"\bcan\b\s+(?:help|provide|reduce|improve|support|assist|serve|"
        r"offer|make|create|produce|generate|enable|allow|facilitate|"
        r"enhance|protect|prevent|address|handle|take|play|work)", src
    ):
        categories["capability"].append(r)
    elif re.search(
        r"\b(?:can|may)\b\s+(?:happen|occur|vary|change|differ|range|"
        r"fluctuate|accumulate|build\s+up|spread|travel|move|grow|decline|"
        r"degrade|deteriorate|persist|remain|last|continue|exist|result|"
        r"arise|emerge|develop)", src
    ):
        categories["possibility"].append(r)
    elif re.search(
        r"\b(?:may|can)\b\s+be\s+(?:used|found|applied|obtained|accessed|"
        r"seen|observed|measured|tested|sampled|collected|identified|"
        r"classified|considered|treated|processed|stored|disposed|managed|"
        r"handled|adapted|modified|adjusted|implemented|incorporated|"
        r"integrated|combined|mixed)", src
    ):
        categories["passive_desc"].append(r)
    elif re.search(
        r"\b(?:may|can)\b\s+be\s+(?:eligible|available|subject|applicable|"
        r"appropriate|necessary|needed|useful|helpful|relevant|important|"
        r"effective|sufficient|adequate|beneficial|feasible|practical|"
        r"viable|suitable)", src
    ):
        categories["status_eligible"].append(r)
    elif re.search(
        r"\b(?:facilit|owner|operator|permit|applicant|generator|"
        r"discharger|handler|employer|manufacturer|state|epa|"
        r"administrator|person|entity)\b", agent
    ):
        categories["regulatory"].append(r)
    else:
        categories["other"].append(r)

print("Permission rule categories:")
print()
total_noise = 0
for cat in cat_names:
    items = categories[cat]
    is_noise = cat not in ("regulatory", "other")
    noise_tag = " [NOISE]" if is_noise else " [KEEP]"
    if is_noise:
        total_noise += len(items)
    print("%s%s: %d (%.1f%%)" % (cat, noise_tag, len(items), len(items) / len(perm) * 100))
    for ex in items[:2]:
        print("  SRC: %s" % ex["source_sentence"][:130])
        print("  RULE: %s" % ex["rule_text"][:130])
    print()

print("=" * 60)
print("Total permission: %d" % len(perm))
print("Estimated noise: %d (%.1f%%)" % (total_noise, total_noise / len(perm) * 100))
print("Estimated clean: %d (%.1f%%)" % (
    len(perm) - total_noise,
    (len(perm) - total_noise) / len(perm) * 100,
))

# Also check 'other' category for more noise patterns
print()
print("=" * 60)
print("Analyzing 'other' category for hidden noise...")
other = categories["other"]
other_patterns = {
    "can_be_VERB": 0,
    "may_include": 0,
    "can_also": 0,
    "informational_verb": 0,
    "short_agent": 0,
    "no_regulatory_context": 0,
}
for r in other:
    src = r.get("source_sentence", "").lower()
    if re.search(r"\bcan\s+be\b", src):
        other_patterns["can_be_VERB"] += 1
    if re.search(r"\bmay\s+include\b", src):
        other_patterns["may_include"] += 1
    if re.search(r"\bcan\s+also\b", src):
        other_patterns["can_also"] += 1
    if re.search(r"\b(?:can|may)\b\s+(?:learn|read|get|download|obtain|request|ask|inquire)", src):
        other_patterns["informational_verb"] += 1

print("Sub-patterns in 'other':")
for p, c in sorted(other_patterns.items(), key=lambda x: -x[1]):
    print("  %s: %d" % (p, c))
