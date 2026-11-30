#!/usr/bin/env python3
"""
Check if there are camelCase predicates in rules_v2.pl
"""

from pathlib import Path
import re

INPUT = Path('prolog_out/rules_v2.pl')

print(f"Reading {INPUT}...")
lines = INPUT.read_text(encoding='utf-8').split('\n')

# Extract ALL predicates (both snake_case and camelCase)
all_preds = set()

for line in lines:
    # Match both snake_case and camelCase predicate names
    pattern = r'\b([a-zA-Z_][a-zA-Z0-9_]*)\s*[\(\.]'
    matches = re.findall(pattern, line)
    all_preds.update(matches)

print(f"Total unique predicate names (incl. variables): {len(all_preds)}")

# Filter for camelCase (has uppercase in middle)
camel_case = [p for p in all_preds if re.search(r'[a-z][A-Z]', p)]
snake_case = [p for p in all_preds if '_' in p and p.islower()]

print(f"\ncamelCase predicates: {len(camel_case)}")
print(f"snake_case predicates: {len(snake_case)}")
print(f"Other (uppercase/special): {len(all_preds) - len(camel_case) - len(snake_case)}")

if camel_case:
    print(f"\nSample camelCase predicates:")
    for pred in sorted(camel_case)[:20]:
        print(f"  {pred}")
else:
    print(f"\n✅ NO camelCase predicates found!")
    print(f"All predicates are already in snake_case format.")
