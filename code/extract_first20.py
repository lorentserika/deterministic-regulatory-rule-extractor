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
i = 0
paren = 0
j = 0
for ch in text:
    acc += ch
    # handle quote toggling for Prolog: single quotes double as escape
    if ch == "'":
        # if next char is also quote, it's an escaped quote; we'll treat pair as within quote
        # but here we toggle when seeing a single quote not part of a doubled pair
        # simplistic: toggle if previous char not quote or next char not quote
        # We'll instead handle by counting consecutive quotes - but in streaming we approximate
        in_quote = not in_quote
    elif not in_quote:
        if ch == '(':
            paren += 1
        elif ch == ')':
            paren -= 1
    # Clause end heuristics: a dot '.' that occurs when not in quote and paren==0
    if ch == '.' and not in_quote and paren == 0:
        piece = acc.strip()
        acc = ''
        # ignore empty or pure header/directive lines
        if not piece:
            continue
        if piece.startswith('%'):
            # skip comment-only
            continue
        if piece.startswith(':-'):
            # directive; skip
            continue
        clauses.append(piece)
        if len(clauses) >= 20:
            break
# If fewer than 20 found, still proceed
print(f'Found {len(clauses)} clauses (requested 20)')
# Verification per clause
results = []
for idx, c in enumerate(clauses, start=1):
    # basic checks
    ok_dot = c.rstrip().endswith('.')
    # parentheses balance
    open_paren = c.count('(')
    close_paren = c.count(')')
    paren_ok = open_paren == close_paren
    # single quote balance
    sq = c.count("'")
    sq_ok = (sq % 2) == 0
    # extract head (before ':-' if present)
    head_part = c.split(':-',1)[0].strip()
    # remove trailing period
    if head_part.endswith('.'):
        head_part = head_part[:-1].strip()
    # get predicate name (before '(') or atom
    m = re.match(r"^\s*([a-z][a-z0-9_]*)\s*(?:\(|$)", head_part)
    pred = m.group(1) if m else None
    pred_ok = bool(pred)
    results.append({
        'index': idx,
        'clause': c.strip(),
        'ok_dot': ok_dot,
        'paren_ok': paren_ok,
        'open_paren': open_paren,
        'close_paren': close_paren,
        'sq_ok': sq_ok,
        'single_quotes': sq,
        'pred': pred,
        'pred_ok': pred_ok
    })
# Print formatted output
for r in results:
    print('---')
    print(f"#{r['index']}")
    print(r['clause'])
    print('Checks:')
    print('  ends with dot:', r['ok_dot'])
    print(f"  parens: {r['open_paren']} open, {r['close_paren']} close, balanced: {r['paren_ok']}")
    print('  single-quote chars even:', r['sq_ok'], 'count=', r['single_quotes'])
    print('  predicate head detected:', r['pred'], 'ok:', r['pred_ok'])
print('\nSummary:')
bad = [r for r in results if not (r['ok_dot'] and r['paren_ok'] and r['sq_ok'] and r['pred_ok'])]
print(f'  total clauses checked: {len(results)}')
print(f'  clauses failing checks: {len(bad)}')
if bad:
    print('Failing indices:', [r['index'] for r in bad])
