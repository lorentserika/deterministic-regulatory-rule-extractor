from pathlib import Path
import sys

OUT = Path('prolog_out')
print(f"Current dir: {Path.cwd()}")
print(f"Looking in: {OUT.absolute()}")

if not OUT.exists():
    print(f"ERROR: {OUT} does not exist!")
    sys.exit(1)

fixed_files = list(OUT.glob('*_fixed.pl'))
print(f"\nFound {len(fixed_files)} *_fixed.pl files:")
for f in sorted(fixed_files):
    size = f.stat().st_size
    lines = len(f.read_text(encoding='utf-8', errors='replace').split('\n'))
    print(f"  {f.name}: {size} bytes, {lines} lines")

# Check total content size
total_size = sum(f.stat().st_size for f in fixed_files)
print(f"\nTotal size: {total_size} bytes ({total_size / 1024 / 1024:.2f} MB)")
