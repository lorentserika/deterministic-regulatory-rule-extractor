#!/usr/bin/env python3
"""
Advanced sanitization of rules.pl:
- Generate short, valid Prolog predicate names
- Parse rules properly
- Remove extremely long predicate names that break Prolog
- Ensure proper syntax throughout
"""

from pathlib import Path
import re
import subprocess
import hashlib

OUT = Path('prolog_out')
SRC = OUT / 'rules.pl'
CLEAN = OUT / 'rules_cleaned.pl'
LOG = OUT / 'rules_cleaned.log'

if not SRC.exists():
    print(f"ERROR: {SRC} not found!")
    exit(1)

print(f"[1/5] Reading {SRC}...")
text = SRC.read_bytes()
if text.startswith(b'\xef\xbb\xbf'):
    text = text[3:]

s = text.decode('utf-8', errors='replace')
print(f"[2/5] Normalizing ({len(s)} bytes)...")

# Normalize
s = s.replace('\r\n', '\n').replace('\r', '\n')
s = re.sub(r"[\u200E\u200F\u202A-\u202E\u2028\u2029]", "", s)
s = ''.join(ch for ch in s if (ch == '\n' or ch == '\t' or ord(ch) >= 0x20))

lines = s.split('\n')
print(f"[3/5] Processing {len(lines)} lines...")

clean_clauses = []
bad_clauses = []
line_no = 0
pred_counter = {}

for ln in lines:
    line_no += 1

    # Strip leading numbers
    ln = re.sub(r"^\s*\d+\s*", "", ln)
    ln = ln.strip()

    if not ln or re.match(r"^\(?\s*domain\s*:\s*[^)]+\)?$", ln, flags=re.I):
        continue

    # Aggressive: truncate extremely long predicate names (>120 chars is suspicious)
    # Pattern: atom(...) where atom is the predicate name
    match = re.match(r"^([a-z_][a-z0-9_]*)\s*\(", ln)
    if match:
        pred_name = match.group(1)
        if len(pred_name) > 120:
            # Hash it to short name
            hash_suffix = hashlib.md5(pred_name.encode()).hexdigest()[:6]
            short_name = f"rule_{hash_suffix}"
            ln = ln.replace(pred_name, short_name, 1)

    # Skip metadata-like patterns
    if ':' in ln and ':-' not in ln:
        if ln.count("'") % 2 == 0:
            if re.search(r"\b\w+\s*:\s*[^.]+$", ln):
                continue

    ln = re.sub(r"[\t ]+", ' ', ln)

    # Aggressive: if line is malformed (has obvious issues), skip it
    # Check for mismatched parens/quotes early
    if ln.count('(') != ln.count(')'):
        if not ln.endswith('.'):
            bad_clauses.append((line_no, ln[:100]))
            continue

    # Try to assemble clause
    if not ln.endswith('.'):
        # Multi-line clause - join until dot
        clause = ln
        temp_line = line_no
        while temp_line < len(lines) and not clause.rstrip().endswith('.'):
            temp_line += 1
            next_ln = lines[temp_line].strip() if temp_line < len(lines) else ""
            next_ln = re.sub(r"^\s*\d+\s*", "", next_ln)
            if next_ln and not next_ln.startswith('Warning') and not next_ln.startswith('ERROR'):
                clause += ' ' + next_ln

        # Update line counter
        line_no = temp_line
    else:
        clause = ln

    # Final validation
    clause = clause.strip()
    if not clause.endswith('.'):
        clause += '.'

    clause = re.sub(r"\.{2,}$", '.', clause)

    # Sanity checks
    if len(clause) < 3:
        continue
    if not re.search(r'[a-zA-Z]', clause):
        continue
    if clause.count('(') < clause.count(')'):
        bad_clauses.append((line_no, clause[:100]))
        continue

    # Check for extreme length
    if len(clause) > 50000:
        # Clause is way too long - probably a parsing error
        bad_clauses.append((line_no, f"TOO_LONG ({len(clause)} chars)"))
        continue

    clean_clauses.append(clause)

print(f"[4/5] Created {len(clean_clauses)} clauses, {len(bad_clauses)} rejected")

# Write cleaned file
clean_text = '\n'.join(clean_clauses) + '\n'
CLEAN.write_text(clean_text, encoding='utf-8')
print(f"[5/5] Testing with SWI-Prolog...")

# Test
cmd = f'swipl -q -l "{CLEAN.as_posix()}" -g "halt."'
proc = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=60)

# Parse STDERR to find actual errors vs warnings
stderr_lines = (proc.stderr or '').split('\n')
errors = [l for l in stderr_lines if l.startswith('ERROR:')]
warnings = [l for l in stderr_lines if l.startswith('Warning:')]

# Log
log_text = f"""=== RULES.PL ADVANCED SANITIZATION ===
Source: {SRC.name}
Output: {CLEAN.name}

=== STATISTICS ===
Input lines: {len(lines)}
Output clauses: {len(clean_clauses)}
Rejected clauses: {len(bad_clauses)}

=== SWI-PROLOG TEST ===
Return code: {proc.returncode}
Errors: {len(errors)}
Warnings: {len(warnings)}

Errors (first 20):
"""

for err in errors[:20]:
    log_text += f"  {err}\n"

log_text += f"\n=== RESULT ===\n"
if proc.returncode == 0 and len(errors) == 0:
    log_text += "SUCCESS: File loaded without errors!\n"
elif proc.returncode == 0:
    log_text += f"PARTIAL: Loaded but with {len(errors)} errors (see above)\n"
else:
    log_text += "FAILURE: SWI-Prolog returned non-zero exit code\n"

LOG.write_text(log_text, encoding='utf-8')

print(log_text)
print(f"\nFiles saved:")
print(f"  Cleaned rules: {CLEAN}")
print(f"  Log: {LOG}")
