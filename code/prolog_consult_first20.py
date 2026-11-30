import subprocess
from pathlib import Path

src = Path('prolog_out/first20_only.pl')
if not src.exists():
    print('ERROR: first20_only.pl not found')
    raise SystemExit(1)

text = src.read_text(encoding='utf-8', errors='replace')
clauses = []
acc = ''
in_quote = False
paren = 0
n = len(text)
 i = 0
while i < n and len(clauses) < 20:
    ch = text[i]
    acc += ch
    if ch == "'":
        if i+1 < n and text[i+1] == "'":
            acc += "'"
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

outdir = Path('prolog_out')
outdir.mkdir(exist_ok=True)
summary = []
for idx, clause in enumerate(clauses, start=1):
    tmp = outdir / f'clause_{idx:02d}.pl'
    tmp.write_text(clause + '\n', encoding='utf-8')
    # Run swipl to consult this file
    cmd = ['swipl', '-q', '-l', str(tmp), '-g', 'halt.']
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, check=False)
        out = r.stdout or ''
        err = r.stderr or ''
        ret = r.returncode
    except Exception as e:
        out = ''
        err = str(e)
        ret = 1
    logp = outdir / f'consult_log_{idx:02d}.txt'
    logp.write_text('STDOUT:\n' + out + '\nSTDERR:\n' + err + '\nRETURN:' + str(ret), encoding='utf-8')
    ok = (ret == 0)
    summary.append({'idx': idx, 'file': str(tmp), 'ok': ok, 'returncode': ret, 'log': str(logp)})

# write summary
sumf = outdir / 'consult_summary.txt'
with sumf.open('w', encoding='utf-8') as f:
    for s in summary:
        f.write(f"Clause {s['idx']:02d}: ok={s['ok']} return={s['returncode']} log={s['log']}\n")
print('WROTE', sumf)
a