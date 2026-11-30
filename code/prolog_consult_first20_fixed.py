from pathlib import Path
import subprocess

SRC = Path('prolog_out/first20_only.pl')
OUT_DIR = Path('prolog_out')
OUT_DIR.mkdir(exist_ok=True)

if not SRC.exists():
    print('ERROR: source file not found:', SRC)
    raise SystemExit(1)

# Parse the file into clauses by scanning lines and tracking quotes and parens
clauses = []
current_lines = []
in_quote = False
paren = 0

def process_line_for_state(line, in_quote, paren):
    i = 0
    L = len(line)
    while i < L:
        ch = line[i]
        if ch == "'":
            # handle doubled quotes
            if i+1 < L and line[i+1] == "'":
                i += 2
                continue
            in_quote = not in_quote
        elif not in_quote:
            if ch == '(':
                paren += 1
            elif ch == ')':
                paren -= 1
        i += 1
    return in_quote, paren

with SRC.open('r', encoding='utf-8', errors='replace') as f:
    for raw_line in f:
        line = raw_line
        current_lines.append(line)
        # update state based on this line
        in_quote, paren = process_line_for_state(line, in_quote, paren)
        # check clause termination: a '.' at line end (after stripping spaces) when not in quote and paren == 0
        if not in_quote and paren == 0 and line.rstrip().endswith('.'):
            # join current_lines into clause
            clause_text = ''.join(current_lines).strip()
            s = clause_text.lstrip()
            # skip pure comments or directives
            if s and not s.startswith('%') and not s.startswith(':-'):
                clauses.append(clause_text)
            current_lines = []

# limit to first 20
clauses = clauses[:20]

summary_lines = []
for idx, clause in enumerate(clauses, start=1):
    clause_file = OUT_DIR / f'clause_{idx:02d}.pl'
    clause_file.write_text(clause + '\n', encoding='utf-8')
    # run swipl to consult this single-clause file
    cmd = ['swipl', '-q', '-l', str(clause_file), '-g', 'halt.']
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        stdout = proc.stdout
        stderr = proc.stderr
        rc = proc.returncode
    except Exception as e:
        stdout = ''
        stderr = str(e)
        rc = 1
    log_file = OUT_DIR / f'consult_log_{idx:02d}.txt'
    log_file.write_text('STDOUT:\n' + (stdout or '') + '\nSTDERR:\n' + (stderr or '') + '\nRETURN:\n' + str(rc), encoding='utf-8')
    ok = (rc == 0)
    summary_lines.append(f"Clause {idx:02d}: ok={ok} return={rc} log={log_file.name}")

# write summary
summary_file = OUT_DIR / 'consult_summary.txt'
summary_file.write_text('\n'.join(summary_lines), encoding='utf-8')
print('WROTE', summary_file)
