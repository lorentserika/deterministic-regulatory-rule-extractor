#!/usr/bin/env python3
from pathlib import Path

p = Path('prolog_out/rules_v2.pl')
with open(p, 'r', encoding='utf-8') as f:
    lines = [f.readline() for _ in range(40)]

print("=== FIRST 40 LINES OF rules_v2.pl ===\n")
for i, line in enumerate(lines, 1):
    print(f"{i:3d}: {line.rstrip()}")
