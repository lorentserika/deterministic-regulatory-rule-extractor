#!/usr/bin/env python3
"""
Show sample of predicate names found in rules_v2.pl
"""

from pathlib import Path
import re

INPUT = Path('prolog_out/rules_v2.pl')

print(f"Reading {INPUT}...")
lines = INPUT.read_text(encoding='utf-8').split('\n')

# Extract predicates from clause heads
predicate_pattern = r'^([a-z_][a-z0-9_]*)\s*[\(\.]'
predicates = set()

for line in lines:
    match = re.match(predicate_pattern, line.lstrip())
    if match:
        predicates.add(match.group(1))

print(f"Total unique predicates: {len(predicates)}")
print(f"\nFirst 50 predicates (alphabetically):")
for i, pred in enumerate(sorted(predicates)[:50], 1):
    print(f"{i:3d}. {pred}")

print(f"\nSample of predicates (random 20):")
import random
for i, pred in enumerate(sorted(random.sample(predicates, min(20, len(predicates)))), 1):
    print(f"{i:3d}. {pred}")
