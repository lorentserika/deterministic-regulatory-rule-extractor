#!/usr/bin/env python3
"""
Fix specific lines with illegal multibyte sequences
Lines: 178033, 178034, 178070, 178111, 178176
"""

from pathlib import Path

INPUT = Path('prolog_out/rules_v2.pl')
OUTPUT = Path('prolog_out/rules_v2_fixed.pl')

print(f"[fix] Reading {INPUT}...")
lines = INPUT.read_text(encoding='utf-8', errors='replace').split('\n')

print(f"[fix] Total lines: {len(lines)}")

# Problem line numbers (convert to 0-based index)
problem_lines = {178033-1, 178034-1, 178070-1, 178111-1, 178176-1}

print(f"[fix] Problem lines (1-based): {sorted([l+1 for l in problem_lines])}")
print(f"[fix] Problem lines (0-based): {sorted(problem_lines)}")

# Clean problematic lines
fixed_count = 0
for line_idx in problem_lines:
    if line_idx < len(lines):
        original = lines[line_idx]

        # Remove non-printable, non-ASCII characters except common ones
        cleaned = ''.join(
            ch for ch in original
            if (ord(ch) >= 32 and ord(ch) < 127) or ch in '\t\n\r'
        )

        if cleaned != original:
            print(f"[fix] Line {line_idx+1}:")
            print(f"      Before: {original[:100]}...")
            print(f"      After:  {cleaned[:100]}...")
            lines[line_idx] = cleaned
            fixed_count += 1

print(f"[fix] Fixed {fixed_count} lines")

# Write fixed file
OUTPUT.write_text('\n'.join(lines), encoding='utf-8')
print(f"[fix] ✅ Saved to {OUTPUT}")

# Test with SWI-Prolog
import subprocess
print(f"[fix] Testing with SWI-Prolog...")
cmd = f'swipl -q -l "{OUTPUT.as_posix()}" -g "halt."'
proc = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=30)

print(f"[fix] SWI-Prolog RC={proc.returncode}")

if "Illegal multibyte" in proc.stderr:
    count = proc.stderr.count("Illegal multibyte")
    print(f"[fix] ⚠️  Still has {count} Illegal multibyte warnings")
    # Show first few
    for line in proc.stderr.split('\n'):
        if 'Illegal multibyte' in line:
            print(f"      {line}")
            break
else:
    print(f"[fix] ✅ NO Illegal multibyte warnings!")

if proc.returncode == 0:
    print(f"[fix] ✅ File loads successfully!")
else:
    print(f"[fix] ⚠️  File has errors")
