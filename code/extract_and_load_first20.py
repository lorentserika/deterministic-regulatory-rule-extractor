from pathlib import Path

p = Path('prolog_out/rules_v2.pl')
if not p.exists():
    print('ERROR: prolog_out/rules_v2.pl not found')
    raise SystemExit(1)

outp = Path('prolog_out/first20_only.pl')
clauses = []
acc = ''
in_quote = False
paren = 0

meta_re = __import__('re').compile(r"^\s*\d+\s*\(domain:\s*", __import__('re').IGNORECASE)

with p.open('r', encoding='utf-8', errors='replace') as f:
    for line in f:
        # skip metadata lines that start with a number + (domain:
        if meta_re.match(line):
            continue
        i = 0
        while i < len(line):
            ch = line[i]
            acc += ch
            if ch == "'":
                # handle doubled quotes
                if i+1 < len(line) and line[i+1] == "'":
                    acc += "'"
                    i += 2
                    continue
                in_quote = not in_quote
            elif not in_quote:
                if ch == '(':
                    paren += 1
                elif ch == ')':
                    paren -= 1
            if ch == '.' and (not in_quote) and paren == 0:
                piece = acc.strip()
                acc = ''
                s = piece.lstrip()
                if not s:
                    i += 1
                    continue
                if s.startswith('%'):
                    i += 1
                    continue
                if s.startswith(':-'):
                    i += 1
                    continue
                clauses.append(piece)
                if len(clauses) >= 20:
                    break
            i += 1
        if len(clauses) >= 20:
            break

# write to file
outp.parent.mkdir(exist_ok=True)
with outp.open('w', encoding='utf-8') as fo:
    fo.write('% First 20 extracted clauses (cleaned)\n')
    for c in clauses:
        fo.write(c.strip() + '\n')

print(f'WROTE {outp} clauses={len(clauses)}')
