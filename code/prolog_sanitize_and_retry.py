import re
from pathlib import Path
import subprocess

OUT_DIR = Path('prolog_out')
pattern_pred = re.compile(r"^\s*([a-z][a-z0-9_]*)\b")

clause_files = sorted(OUT_DIR.glob('clause_*.pl'))
summary = []
for cf in clause_files:
    text = cf.read_text(encoding='utf-8', errors='replace')
    lines = text.splitlines()
    # find first acceptable start line index
    start_idx = None
    for i, ln in enumerate(lines):
        s = ln.lstrip()
        if not s:
            continue
        if s.startswith('%') or s.startswith(':-') or pattern_pred.match(s):
            start_idx = i
            break
    if start_idx is None:
        # nothing acceptable, keep original and mark
        sanitized = '\n'.join(lines).strip()
        note = 'no valid start found'
    else:
        sanitized_lines = lines[start_idx:]
        sanitized = '\n'.join(sanitized_lines).strip()
        note = f'started at line {start_idx+1}'
    # ensure ends with dot
    if sanitized and not sanitized.endswith('.'):
        sanitized = sanitized + '.'
    # write back if changed
    if sanitized != text.strip():
        cf.write_text(sanitized + '\n', encoding='utf-8')
    # try consult
    cmd = ['swipl', '-q', '-l', str(cf), '-g', 'halt.']
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True)
        out = proc.stdout or ''
        err = proc.stderr or ''
        rc = proc.returncode
    except Exception as e:
        out = ''
        err = str(e)
        rc = 1
    logp = OUT_DIR / f'sanitize_log_{cf.stem}.txt'
    logp.write_text('NOTE: ' + note + '\n\nSTDOUT:\n' + out + '\nSTDERR:\n' + err + '\nRETURN:\n' + str(rc), encoding='utf-8')
    summary.append((cf.name, rc, note, logp.name))

# write summary
sfile = OUT_DIR / 'sanitize_summary.txt'
with sfile.open('w', encoding='utf-8') as f:
    for name, rc, note, log in summary:
        f.write(f"{name}: return={rc} note={note} log={log}\n")
print('WROTE', sfile)
