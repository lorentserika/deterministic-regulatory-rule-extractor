from rules_to_prolog_v2 import fix_singleton_vars
ex = "flag_person(Person) :- name_is('O''Reilly')."
print('about to call')
print('orig:', ex)
print('fixed:', fix_singleton_vars(ex))
