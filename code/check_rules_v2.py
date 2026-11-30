#!/usr/bin/env python3
from pathlib import Path

p = Path('prolog_out/rules_v2.pl')
if p.exists():
    size_mb = p.stat().st_size / 1024 / 1024
    print(f"✅ {p.name} EXISTS")
    print(f"📊 Size: {size_mb:.2f} MB")

    # Show first 30 lines
    with open(p, 'r', encoding='utf-8') as f:
        lines = [f.readline() for _ in range(30)]

    print("\n=== FIRST 30 LINES ===")
    for i, line in enumerate(lines, 1):
        print(f"{i:3d}: {line.rstrip()}")
else:
    print(f"❌ {p.name} NOT FOUND")
