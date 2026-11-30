#!/usr/bin/env python3
"""
Aggressively clean illegal multibyte sequences from rules_v2.pl
Uses binary mode to detect and remove problematic byte sequences
"""

from pathlib import Path
import re

INPUT = Path('prolog_out/rules_v2.pl')
OUTPUT = Path('prolog_out/rules_v2_cleaned.pl')

print(f"[clean] Reading {INPUT}...")
with open(INPUT, 'rb') as f:
    content_bytes = f.read()

print(f"[clean] Original size: {len(content_bytes)} bytes")

# Aggressively clean:
# 1. Replace common control/problematic byte sequences with space
# 2. Validate UTF-8 and remove invalid sequences

def clean_invalid_utf8(data: bytes) -> bytes:
    """Remove invalid UTF-8 sequences"""
    result = bytearray()
    i = 0

    while i < len(data):
        b = data[i]

        # Valid ASCII (0x00-0x7F)
        if b < 0x80:
            # Skip control characters except tab(09), LF(0A), CR(0D)
            if b in (0x09, 0x0A, 0x0D) or b >= 0x20:
                result.append(b)
            i += 1

        # Multi-byte UTF-8 sequence
        elif b < 0xC0:
            # Invalid - lone continuation byte, skip it
            i += 1
        elif b < 0xE0:
            # 2-byte sequence (0xC0-0xDF)
            if i + 1 < len(data) and 0x80 <= data[i+1] < 0xC0:
                result.extend(data[i:i+2])
                i += 2
            else:
                # Invalid sequence, skip
                i += 1
        elif b < 0xF0:
            # 3-byte sequence (0xE0-0xEF)
            if i + 2 < len(data) and 0x80 <= data[i+1] < 0xC0 and 0x80 <= data[i+2] < 0xC0:
                result.extend(data[i:i+3])
                i += 3
            else:
                # Invalid sequence, skip
                i += 1
        elif b < 0xF8:
            # 4-byte sequence (0xF0-0xF7)
            if i + 3 < len(data) and 0x80 <= data[i+1] < 0xC0 and 0x80 <= data[i+2] < 0xC0 and 0x80 <= data[i+3] < 0xC0:
                result.extend(data[i:i+4])
                i += 4
            else:
                # Invalid sequence, skip
                i += 1
        else:
            # Invalid start byte (0xF8+), skip
            i += 1

    return bytes(result)

print(f"[clean] Cleaning invalid UTF-8...")
cleaned_bytes = clean_invalid_utf8(content_bytes)

print(f"[clean] Cleaned size: {len(cleaned_bytes)} bytes")
print(f"[clean] Removed {len(content_bytes) - len(cleaned_bytes)} bytes ({100*(len(content_bytes)-len(cleaned_bytes))/len(content_bytes):.2f}%)")

# Verify by decoding
try:
    decoded = cleaned_bytes.decode('utf-8')
    print(f"[clean] ✅ UTF-8 decode successful")
except Exception as e:
    print(f"[clean] ❌ UTF-8 decode failed: {e}")

OUTPUT.write_bytes(cleaned_bytes)
print(f"[clean] ✅ Saved to {OUTPUT}")

# Test with SWI-Prolog
import subprocess
print(f"[clean] Testing with SWI-Prolog...")
cmd = f'swipl -q -l "{OUTPUT.as_posix()}" -g "halt."'
proc = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=30)

if proc.returncode == 0:
    print(f"[clean] ✅ SWI-Prolog loaded successfully (RC=0)")
else:
    print(f"[clean] ⚠️  SWI-Prolog returned RC={proc.returncode}")

# Check for illegal multibyte warnings
if "Illegal multibyte" in proc.stderr:
    count = proc.stderr.count("Illegal multibyte")
    print(f"[clean] ⚠️  Still has {count} Illegal multibyte warnings")
else:
    print(f"[clean] ✅ NO Illegal multibyte warnings!")

if proc.stderr:
    print(f"[clean] STDERR (first 300 chars): {proc.stderr[:300]}")
else:
    print(f"[clean] STDERR: (empty)")
