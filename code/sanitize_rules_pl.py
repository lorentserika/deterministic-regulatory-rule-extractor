#!/usr/bin/env python3
"""
Deep sanitization of rules.pl:
1. Read rules.pl (very large file)
2. Parse line by line, aggressively clean up
3. Ensure every clause ends with exactly one dot
4. Remove/fix any non-Prolog constructs
5. Test with SWI-Prolog
6. Save cleaned rules to rules_cleaned.pl
7. Save log with stats and errors to rules_cleaned.log
"""

from pathlib import Path
import re
import subprocess
import sys

OUT = Path('prolog_out')
SRC = OUT / 'rules.pl'
CLEAN = OUT / 'rules_cleaned.pl'
LOG = OUT / 'rules_cleaned.log'

if not SRC.exists():
    print(f"ERROR: {SRC} not found!")
    sys.exit(1)

print(f"[START] Reading {SRC} (may be large)...")
text = SRC.read_bytes()
if text.startswith(b'\xef\xbb\xbf'):
    text = text[3:]

s = text.decode('utf-8', errors='replace')
print(f"[INFO] File size: {len(s)} bytes ({len(s)//1024//1024} MB)")

# Normalize
s = s.replace('\r\n', '\n').replace('\r', '\n')
s = re.sub(r"[\u200E\u200F\u202A-\u202E\u2028\u2029]", "", s)
s = ''.join(ch for ch in s if (ch == '\n' or ch == '\t' or ord(ch) >= 0x20))

lines = s.split('\n')
print(f"[INFO] Total lines: {len(lines)}")

# Strategy: build proper clauses by joining lines until we see a terminating dot
# that's not inside quotes or parentheses
clean_clauses = []
buf = ''
line_no = 0
stats = {
    'input_lines': len(lines),
    'skipped_empty': 0,
    'skipped_metadata': 0,
    'skipped_malformed': 0,
    'output_clauses': 0,
    'errors': []
}

for ln in lines:
    line_no += 1

    # Strip leading numbers (metadata)
    ln = re.sub(r"^\s*\d+\s*", "", ln)
    ln = ln.strip()

    if not ln:
        stats['skipped_empty'] += 1
        continue

    # Skip pure metadata lines
    if re.match(r"^\(?\s*domain\s*:\s*[^)]+\)?$", ln, flags=re.I):
        stats['skipped_metadata'] += 1
        continue
    if re.match(r"^\(?\s*\d+\s*\)?$", ln):
        stats['skipped_metadata'] += 1
        continue
    if re.match(r"^(Warning|ERROR|STDERR|STDOUT|RETURN|note|log|NOTE)[:=]", ln, flags=re.I):
        stats['skipped_metadata'] += 1
        continue

    # Skip key:value metadata (but allow Prolog :-)
    if ':' in ln and ':-' not in ln:
        if ln.count("'") % 2 == 0 and ln.count('"') % 2 == 0:
            if re.search(r"\b\w+\s*:\s*[^.]+$", ln):
                stats['skipped_metadata'] += 1
                continue

    # Collapse whitespace
    ln = re.sub(r"[\t ]+", ' ', ln)

    # Add to buffer
    if buf:
        buf += ' ' + ln
    else:
        buf = ln

    # Check if we have a complete clause (ends with dot not in quotes/parens)
    buf_test = buf.rstrip()
    if buf_test.endswith('.'):
        # Check: dot is not inside single quotes
        # Simple heuristic: count quotes before the dot
        upto = len(buf_test) - 1
        part = buf_test[:upto]
        quote_count = part.count("'")
        paren_open = part.count('(')
        paren_close = part.count(')')

        # Only accept if:
        # - even number of quotes (not inside a quoted atom)
        # - parentheses roughly balanced (not inside a term)
        if quote_count % 2 == 0 and paren_open >= paren_close:
            clause = buf.strip().rstrip()

            # Final cleanup: remove multiple dots, ensure single trailing dot
            clause = re.sub(r"\.{2,}$", '.', clause)

            # Sanity check: must have at least one letter
            if re.search(r'[a-zA-Z]', clause):
                clean_clauses.append(clause)
                stats['output_clauses'] += 1
                buf = ''
            else:
                stats['skipped_malformed'] += 1
                buf = ''

# Handle any remaining buffer
if buf.strip():
    clause = buf.strip()
    if not clause.endswith('.'):
        clause = clause + '.'
    clause = re.sub(r"\.{2,}$", '.', clause)

    if re.search(r'[a-zA-Z]', clause):
        clean_clauses.append(clause)
        stats['output_clauses'] += 1
    else:
        stats['skipped_malformed'] += 1

print(f"[CLEAN] Created {stats['output_clauses']} clauses")
print(f"[CLEAN] Skipped: {stats['skipped_empty']} empty, {stats['skipped_metadata']} metadata, {stats['skipped_malformed']} malformed")

# Write cleaned file
clean_text = '\n'.join(clean_clauses) + '\n'
CLEAN.write_text(clean_text, encoding='utf-8')
print(f"[WRITE] Saved to {CLEAN}")

# Test with SWI-Prolog
print(f"[TEST] Running SWI-Prolog on {CLEAN.name}...")
cmd = f'swipl -q -l "{CLEAN.as_posix()}" -g "halt."'
proc = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=60)

print(f"[TEST] Return code: {proc.returncode}")

# Prepare log
log_text = f"""=== RULES.PL SANITIZATION LOG ===
Source: {SRC.name}
Output: {CLEAN.name}
Log: {LOG.name}

=== STATISTICS ===
Input lines: {stats['input_lines']}
Output clauses: {stats['output_clauses']}
Skipped (empty): {stats['skipped_empty']}
Skipped (metadata): {stats['skipped_metadata']}
Skipped (malformed): {stats['skipped_malformed']}

=== SWI-PROLOG TEST ===
Command: {cmd}
Return code: {proc.returncode}

STDOUT:
{proc.stdout if proc.stdout else '(empty)'}

STDERR:
{proc.stderr if proc.stderr else '(empty)'}

=== RESULT ===
"""

if proc.returncode == 0 and not proc.stderr.strip():
    log_text += "SUCCESS: All rules loaded without errors!\n"
elif proc.returncode == 0:
    log_text += "PARTIAL SUCCESS: Loaded but with warnings (see STDERR above)\n"
else:
    log_text += "FAILURE: SWI-Prolog returned errors (see STDERR above)\n"

LOG.write_text(log_text, encoding='utf-8')
print(f"[SAVE] Log saved to {LOG}")

print(f"""
=== SUMMARY ===
Cleaned file: {CLEAN}
Log file: {LOG}
Status: {'SUCCESS' if proc.returncode == 0 else 'FAILURE'}
Clauses created: {stats['output_clauses']}
""")
