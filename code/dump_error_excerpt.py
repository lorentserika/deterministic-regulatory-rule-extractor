from pathlib import Path
p = Path('prolog_out/first20_only.pl')
if not p.exists():
    print('MISSING')
    raise SystemExit(1)
lines = p.read_text(encoding='utf-8', errors='replace').splitlines()
start = max(0, 42600-10)
end = min(len(lines), 42600+10)
excerpt = '\n'.join(f"{i+1:6}: {lines[i]}" for i in range(start, end))
out = Path('prolog_out/error_excerpt.txt')
out.write_text(excerpt, encoding='utf-8')
print('WROTE', out)
