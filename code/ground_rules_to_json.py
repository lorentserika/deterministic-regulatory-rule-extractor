#!/usr/bin/env python3
"""
Compile grounded predicate JSON into valid SWI-Prolog.
"""

import json
from pathlib import Path

INPUT_JSONL = "grounded_rules.jsonl"
OUT_DIR = Path("prolog_out")
OUT_FILE = OUT_DIR / "rules.pl"
MODULE = "rules"

def fmt_pred(p):
    return f"{p['predicate']}({', '.join(p['args'])})"

def main():
    OUT_DIR.mkdir(exist_ok=True)

    clauses = []
    exports = set()

    with open(INPUT_JSONL, encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            if "error" in r:
                continue

            head = fmt_pred(r["then"])
            exports.add(f"{r['then']['predicate']}/{len(r['then']['args'])}")

            body = ", ".join(fmt_pred(p) for p in r["if"])
            clauses.append(f"{head} :- {body}.")

            if r.get("else"):
                else_head = fmt_pred(r["else"])
                exports.add(f"{r['else']['predicate']}/{len(r['else']['args'])}")
                clauses.append(f"{else_head} :- \\+ {head}.")

    with OUT_FILE.open("w", encoding="utf-8") as f:
        f.write(f":- module({MODULE}, [\n")
        f.write(",\n".join("    " + e for e in sorted(exports)))
        f.write("\n]).\n\n")
        for c in clauses:
            f.write(c + "\n")

    print("✔ Prolog rules generated")

if __name__ == "__main__":
    main()
