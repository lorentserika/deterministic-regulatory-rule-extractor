from rules_to_prolog_v2 import fix_singleton_vars

examples = [
    "flag_person(Person) :- name_is('O''Reilly').",
    "determine_category(Facility) :- is_area_source(Facility).",
    "count_items(3) :- in_list([a, b, c]).",
    "foo(A,B) :- bar(B).",
    "% comment line",
    ":- module(x, [a/1]).",
]

for ex in examples:
    fixed = fix_singleton_vars(ex)
    print('ORIG: ', ex)
    print('FIXED:', fixed)
    print()
