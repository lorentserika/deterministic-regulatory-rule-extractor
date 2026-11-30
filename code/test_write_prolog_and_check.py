from pathlib import Path
from rules_to_prolog_v2 import generate_prolog_clauses
import re
# Sample parsed rows including edge cases
parsed_rows = [
    {"row_id": 1, "rules": [
        {"rule_index": 0,
         "conditions": [{"predicate": "is_area_source", "args": ["Facility"]}],
         "action": {"predicate": "determine_category", "args": ["Facility"]},
         "alternative": {"predicate": "apply_standard", "args": ["Facility"]},
         "domain": "environmental"},
        {"rule_index": 1,
         "conditions": [],
         "action": {"predicate": "always_notify", "args": []},
         "alternative": None,
         "domain": "safety"}
    ]},
    # Edge case: atom containing apostrophe
    {"row_id": 2, "rules": [
        {"rule_index": 0,
         "conditions": [{"predicate": "name_is", "args": ["O'Reilly"]}],
         "action": {"predicate": "flag_person", "args": ["Person"]},
         "alternative": None,
         "domain": "other"}
    ]},
    # Edge case: list argument and numeric
    {"row_id": 3, "rules": [
        {"rule_index": 0,
         "conditions": [{"predicate": "in_list", "args": [["a","b","c"]]}],
         "action": {"predicate": "count_items", "args": [3]},
         "alternative": None,
         "domain": "other"}
    ]}
]
clauses, exports, stats = generate_prolog_clauses(parsed_rows)
out_dir = Path('prolog_out')
out_dir.mkdir(exist_ok=True)
out_file = out_dir / 'rules_v2_test.pl'
with out_file.open('w', encoding='utf-8') as f:
    f.write('% Test-generated Prolog rules\n')
    f.write(':- module(rules, [\n')
    f.write(',\n'.join(f'    {e}' for e in sorted(exports)))
    f.write('\n]).\n\n')
    for cl in clauses:
        f.write(cl + '\n')
print(f'WROTE {out_file} (size={out_file.stat().st_size} bytes)')
# Static checks
text = out_file.read_text(encoding='utf-8')
lines = text.splitlines()
# 1) Module header
has_module = ':- module(' in text
# 2) Parentheses balance (simple): total counts
open_paren = text.count('(')
close_paren = text.count(')')
paren_ok = open_paren == close_paren
# 3) Clause terminators: lines that look like clauses should end with '.'
clause_like = [ln for ln in lines if re.match(r"^[a-zA-Z0-9_'\\-]+\(|^%|^:-", ln) and ln.strip() and not ln.strip().startswith('%')]
bad_terminators = [ln for ln in clause_like if not ln.strip().endswith('.')]
# 4) Single quotes balance heuristic
single_quotes = text.count("'")
quotes_ok = (single_quotes % 2) == 0
print('\nSTATIC CHECKS:')
print('  module header present:', has_module)
print('  parentheses (open, close):', open_paren, close_paren, 'OK' if paren_ok else 'MISMATCH')
print('  clause-like lines found:', len(clause_like))
print('  clause-like lines missing terminating ".":', len(bad_terminators))
print('  total single-quote characters:', single_quotes, 'OK' if quotes_ok else 'ODD -> possible unescaped quote')
if bad_terminators:
    print('\nEXAMPLES of bad terminators:')
    for ln in bad_terminators[:10]:
        print('  ', ln)
print('\nSTATS from generator:', stats)
