from pathlib import Path
import re
p = Path('prolog_out/rules_v2.pl')
if not p.exists():
    print('ERROR: prolog_out/rules_v2.pl not found')
    raise SystemExit(1)
text = p.read_text(encoding='utf-8', errors='replace')
clauses = []
acc = ''
in_quote = False
paren = 0
i = 0
n = len(text)
while i < n and len(clauses) < 20:
    ch = text[i]
    acc += ch
    if ch == "'":
        # handle doubled quotes
        if i+1 < n and text[i+1] == "'":
            acc += text[i+1]
            i += 2
            continue
        in_quote = not in_quote
    elif not in_quote:
        if ch == '(':
            paren += 1
        elif ch == ')':
            paren -= 1
    if ch == '.' and not in_quote and paren == 0:
        piece = acc.strip()
        acc = ''
        if not piece:
            i += 1
            continue
        s = piece.lstrip()
        if s.startswith('%'):
            i += 1
            continue
        if s.startswith(':-'):
            i += 1
            continue
        clauses.append(piece)
    i += 1
out = Path('prolog_out/first20_clauses.txt')
out.parent.mkdir(exist_ok=True)
out.write_text('\n\n---\n\n'.join(clauses), encoding='utf-8')
print(f'WROTE {out} clauses={len(clauses)}')
