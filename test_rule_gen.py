from rules_to_prolog_v2 import generate_prolog_clauses
rows = [
    {"row_id": 1, "rules": [
        {"rule_index":0,
         "conditions":[{"predicate":"is_area_source","args":["Facility"]}],
         "action":{"predicate":"determine_category","args":["Facility"]},
         "alternative":{"predicate":"apply_standard","args":["Facility"]},
         "domain":"environmental"}
    ]}
]
clauses, exports, stats = generate_prolog_clauses(rows)
print("CLAUSES:")
print("\n".join(clauses))
print("\nEXPORTS:", exports)
print("STATS:", stats)
