#!/usr/bin/env python3
"""Quick test script to verify sanitize_all_and_consult works."""

import sys
sys.stdout.flush()
print("SCRIPT_START", flush=True)

from pathlib import Path
import re, subprocess

OUT = Path('prolog_out')
pl_files = sorted(OUT.glob('clause_*.pl'))
print(f"Found {len(pl_files)} clause files", flush=True)

if not pl_files:
    print("ERROR: No clause files found!", flush=True)
    sys.exit(1)

# Test first file only
p = pl_files[0]
print(f"Testing file: {p.name}", flush=True)

FIX = OUT / (p.stem + '_fixed.pl')
LOG = OUT / ('consult_log_' + p.stem + '_fixed.txt')

text = p.read_bytes()
print(f"Read {len(text)} bytes", flush=True)

s = text.decode('utf-8', errors='replace')
lines = s.split('\n')
print(f"Split into {len(lines)} lines", flush=True)

clean_clauses = []
buf = ''

def strip_leading_numbers(sv: str) -> str:
    return re.sub(r"^\s*\d+\s*", "", sv)

for ln in lines:
    ln = strip_leading_numbers(ln)
    ln = ln.strip()
    if not ln:
        continue
    if re.match(r"^\(?\s*domain\s*:\s*[^)]+\)?$", ln, flags=re.I):
        continue
    if re.match(r"^\(?\s*\d+\s*\)?$", ln):
        continue
    if ':' in ln and ':-' not in ln:
        if ln.count("'") % 2 == 0 and ln.count('"') % 2 == 0:
            if re.search(r"\b\w+\s*:\s*[^.]+$", ln):
                continue
    ln = re.sub(r"[\t ]+", ' ', ln)
    if buf:
        buf += ' ' + ln
    else:
        buf = ln

    def ends_with_terminator(sv: str) -> bool:
        sv = sv.rstrip()
        if not sv.endswith('.'):
            return False
        upto = len(sv) - 1
        part = sv[:upto]
        if part.count("'") % 2 == 1:
            return False
        if part.count('(') < part.count(')'):
            return False
        return True

    if ends_with_terminator(buf):
        clause = buf.strip()
        clause = clause.rstrip()
        clause = re.sub(r"\.{2,}$", '.', clause)
        clean_clauses.append(clause)
        buf = ''

if buf:
    clause = buf.strip()
    if not clause.endswith('.'):
        clause = clause + '.'
    clean_clauses.append(clause)

clean_text = '\n'.join(clean_clauses).strip() + '\n'
FIX.write_text(clean_text, encoding='utf-8')
print(f"Wrote {FIX.name} with {len(clean_clauses)} clauses", flush=True)

cmd = f'swipl -q -l "{FIX.as_posix()}" -g "halt."'
print(f"Running: {cmd}", flush=True)
proc = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=10)
print(f"SWI-Prolog return code: {proc.returncode}", flush=True)
print(f"STDERR: {proc.stderr[:200] if proc.stderr else '(empty)'}", flush=True)

LOG.write_text('STDOUT:\n' + (proc.stdout or '') + '\nSTDERR:\n' + (proc.stderr or '') + '\nRETURN:\n' + str(proc.returncode), encoding='utf-8')
print(f"Logged to {LOG.name}", flush=True)
print("SCRIPT_END", flush=True)
