"""
Convert fixed_rule column from master_rules_table_claude_verified.xlsx
into a valid SWI-Prolog .pl file.
"""

import re
from pathlib import Path
import pandas as pd

# =========================
# CONFIG
# =========================
INPUT_XLSX = "out_verify/master_rules_table_claude_verified.xlsx"
RULE_COLUMN = "fixed_rule"

OUTPUT_DIR = Path("prolog_out")
OUTPUT_FILE = OUTPUT_DIR / "rules.pl"
MODULE_NAME = "rules"

# =========================
# Helpers
# =========================

VAR_RE = re.compile(r"\b[A-Z][A-Za-z0-9_]*\b")

def normalize_predicate(text: str) -> str:
    text = text.strip().lower()
    text = text.replace(" ", "_")
    text = re.sub(r"[^a-z0-9_]", "", text)
    return text

def normalize_term(term: str) -> str:
    term = term.strip()
    if VAR_RE.fullmatch(term):
        return term  # Variable
    return normalize_predicate(term)

def parse_atom(expr: str) -> str:
    """
    Convert simple atomic condition to Prolog predicate.
    Example: "completed courses" -> completed_courses(X)
    """
    pred = normalize_predicate(expr)
    return f"{pred}(X)"

def parse_conditions(cond_text: str):
    parts = re.split(r"\s+AND\s+", cond_text, flags=re.IGNORECASE)
    return [parse_atom(p) for p in parts]

def parse_rule(rule: str):
    """
    Parse IF–THEN–ELSE rule text into Prolog clauses.
    """
    rule = rule.strip()

    if not rule or rule.upper() == "NULL":
        return []

    m = re.match(
        r"IF\s+(.*?)\s+THEN\s+(.*?)(?:\s+ELSE\s+(.*))?$",
        rule,
        flags=re.IGNORECASE,
    )

    if not m:
        return []

    cond_text, then_text, else_text = m.groups()

    head = f"{normalize_predicate(then_text)}(X)"
    body = ", ".join(parse_conditions(cond_text))

    clauses = [f"{head} :- {body}."]

    if else_text:
        else_head = f"{normalize_predicate(else_text)}(X)"
        clauses.append(f"{else_head} :- \\+ {head}.")

    return clauses

# =========================
# MAIN
# =========================

def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    df = pd.read_excel(INPUT_XLSX, engine="openpyxl")

    clauses = []
    exports = set()

    for rule in df[RULE_COLUMN].dropna():
        prolog_clauses = parse_rule(str(rule))
        for c in prolog_clauses:
            clauses.append(c)
            pred = c.split("(")[0]
            exports.add(f"{pred}/1")

    with OUTPUT_FILE.open("w", encoding="utf-8") as f:
        f.write(f":- module({MODULE_NAME}, [\n")
        f.write(",\n".join(f"    {e}" for e in sorted(exports)))
        f.write("\n]).\n\n")

        for c in clauses:
            f.write(c + "\n")

    print(f"✔ Prolog rules generated: {OUTPUT_FILE.resolve()}")
