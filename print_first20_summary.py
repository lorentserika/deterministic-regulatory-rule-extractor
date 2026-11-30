from pathlib import Path
import re
p = Path('prolog_out/rules_v2.pl')
if not p.exists():
    print('ERROR: prolog_out/rules_v2.pl not found')
    raise SystemExit(1)

clauses = []
acc = ''
in_quote = False
paren = 0

with p.open('r', encoding='utf-8', errors='replace') as f:
    for line in f:
        i = 0
        while i < len(line) and len(clauses) < 20:
            ch = line[i]
            acc += ch
            if ch == "'":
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
            i += 1
        if len(clauses) >= 20:
            break

print(f'Found {len(clauses)} clauses')
for idx, c in enumerate(clauses, start=1):
    c_str = c.strip().replace('\n',' ')
    ok_dot = c_str.endswith('.')
    open_paren = c.count('(')
    close_paren = c.count(')')
    paren_ok = open_paren == close_paren
    single_quotes = c.count("'")
    sq_ok = (single_quotes % 2) == 0
    head_part = c.split(':-',1)[0].strip()
    if head_part.endswith('.'):
        head_part = head_part[:-1].strip()
    m = re.match(r"^\s*([a-z][a-z0-9_]*)\s*(?:\(|$)", head_part)
    pred = m.group(1) if m else None
    print('---')
    print(f'#{idx}: predicate={pred} ok_pred={bool(pred)} dot={ok_dot} paren_ok={paren_ok} (open={open_paren},close={close_paren}) sq_ok={sq_ok} sq_count={single_quotes}')
    snippet = c_str[:200]
    print('  snippet:', snippet)

