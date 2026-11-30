#!/usr/bin/env python3
"""
Sanitize ALL .pl files in prolog_out and verify with SWI-Prolog.
No stdout output - all results in log files.
"""

from pathlib import Path
import re
import subprocess

OUT = Path('prolog_out')

# Find all .pl files to sanitize
pl_files = []
pl_files.extend(sorted(OUT.glob('clause_*.pl')))
pl_files.extend(sorted(OUT.glob('first20_only.pl')))
pl_files.extend(sorted(OUT.glob('rules_v2.pl')))
pl_files.extend(sorted(OUT.glob('rules.pl')))

# Keep only originals, not already fixed
pl_files = [p for p in pl_files if p.exists() and not p.name.endswith('_fixed.pl')]

results = []

for p in pl_files:
    try:
        # Read and decode
        text = p.read_bytes()
        if text.startswith(b'\xef\xbb\xbf'):
            text = text[3:]
        s = text.decode('utf-8', errors='replace')

        # Normalize
        s = s.replace('\r\n', '\n').replace('\r', '\n')
        s = re.sub(r"[\u200E\u200F\u202A-\u202E\u2028\u2029]", "", s)
        s = ''.join(ch for ch in s if (ch == '\n' or ch == '\t' or ord(ch) >= 0x20))

        lines = s.split('\n')
        clean_clauses = []
        buf = ''

        for ln in lines:
            # Strip leading numbers
            ln = re.sub(r"^\s*\d+\s*", "", ln)
            ln = ln.strip()
            if not ln:
                continue
            # Skip metadata lines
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

            # Check terminator
            s_buf = buf.rstrip()
            if s_buf.endswith('.'):
                upto = len(s_buf) - 1
                part = s_buf[:upto]
                if part.count("'") % 2 == 0 and part.count('(') >= part.count(')'):
                    clause = buf.strip().rstrip()
                    clause = re.sub(r"\.{2,}$", '.', clause)
                    clean_clauses.append(clause)
                    buf = ''

        if buf:
            clause = buf.strip()
            if not clause.endswith('.'):
                clause = clause + '.'
            clean_clauses.append(clause)

        # Write fixed file
        clean_text = '\n'.join(clean_clauses).strip() + '\n'
        FIX = OUT / (p.stem + '_fixed.pl')
        FIX.write_text(clean_text, encoding='utf-8')

        # Test with SWI-Prolog
        cmd = f'swipl -q -l "{FIX.as_posix()}" -g "halt."'
        proc = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=30)

        # Log result
        LOG = OUT / (f'consult_log_{p.stem}_fixed.txt')
        LOG.write_text(
            f"STDOUT:\n{proc.stdout or ''}\nSTDERR:\n{proc.stderr or ''}\nRETURN:\n{proc.returncode}",
            encoding='utf-8'
        )

        status = "OK" if proc.returncode == 0 and not proc.stderr else "FAIL"
        results.append((p.name, FIX.name, proc.returncode, status))

    except Exception as e:
        results.append((p.name, "ERROR", -1, str(e)[:100]))

# Write summary
SUMMARY = OUT / 'sanitize_final_summary.txt'
with open(SUMMARY, 'w', encoding='utf-8') as fh:
    fh.write(f"Sanitization Summary\n")
    fh.write(f"Total files: {len(results)}\n")
    fh.write(f"OK: {sum(1 for _, _, _, s in results if s == 'OK')}\n")
    fh.write(f"FAIL: {sum(1 for _, _, _, s in results if s == 'FAIL')}\n")
    fh.write(f"ERROR: {sum(1 for _, _, _, s in results if s == 'ERROR')}\n\n")

    for orig, fixed, rc, status in results:
        fh.write(f"{orig:40s} -> {fixed:40s} [{status:5s}] rc={rc}\n")
