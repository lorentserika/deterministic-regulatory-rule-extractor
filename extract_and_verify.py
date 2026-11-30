import json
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

# Stream file line by line to handle large files
with p.open('r', encoding='utf-8', errors='replace') as f:
    for line in f:
        i = 0
        while i < len(line):
            ch = line[i]
            acc += ch
            if ch == "'":
                # handle doubled single quotes as escape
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
            # clause end heuristic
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

report = []
for idx, c in enumerate(clauses, start=1):
    c_stripped = c.strip()
    ok_dot = c_stripped.endswith('.')
    open_paren = c.count('(')
    close_paren = c.count(')')
    paren_ok = open_paren == close_paren
    single_quotes = c.count("'")
    sq_ok = (single_quotes % 2) == 0
    # Extract head before ':-'
    head_part = c.split(':-',1)[0].strip()
    if head_part.endswith('.'):
        head_part = head_part[:-1].strip()
    m = re.match(r"^\s*([a-z][a-z0-9_]*)\s*(?:\(|$)", head_part)
    pred = m.group(1) if m else None
    pred_ok = bool(pred)
    report.append({
        'index': idx,
        'clause': c_stripped,
        'ok_dot': ok_dot,
        'open_paren': open_paren,
        'close_paren': close_paren,
        'paren_ok': paren_ok,
        'single_quotes': single_quotes,
        'sq_ok': sq_ok,
        'pred': pred,
        'pred_ok': pred_ok
    })

out = Path('prolog_out/first20_report.json')
out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
print(f'WROTE {out} entries={len(report)}')
