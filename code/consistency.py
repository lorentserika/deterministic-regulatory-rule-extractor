#pip install python-sat

# ============================================
# Situation-driven consistency checking
# Prolog-like rules -> CNF -> pySAT
# ============================================

# python
try:
    from pysat.formula import CNF
    from pysat.solvers import Solver
except ImportError as e:
    raise ImportError(
        "Missing dependency 'python-sat'. Install it in your project's interpreter:\n"
        "pip install python-sat"
    ) from e

# ============================================
# Situation-driven consistency checking
# Prolog-like rules -> CNF -> pySAT
# ============================================

# ----------------------------
# Andmestruktuurid
# ----------------------------

class Rule:
    def __init__(self, premises, conclusion):
        self.premises = set(premises)
        self.conclusion = conclusion

    def atoms(self):
        return set(self.premises) | {self.conclusion}

    def __repr__(self):
        body = ", ".join(sorted(self.premises)) if self.premises else ""
        return f"{self.conclusion} :- {body}"

    # Added equality and hash so Rule instances can be used in sets/dicts
    def __eq__(self, other):
        if not isinstance(other, Rule):
            return NotImplemented
        return (self.conclusion, frozenset(self.premises)) == (other.conclusion, frozenset(other.premises))

    def __hash__(self):
        return hash((self.conclusion, tuple(sorted(self.premises))))

# ----------------------------
# Dependency closure
# ----------------------------

def dependency_closure(seed_atoms, rules):
    atoms = set(seed_atoms)
    selected_rules = set()

    changed = True
    while changed:
        changed = False
        for r in rules:
            if r in selected_rules:
                continue
            # select rule when all premises are present, or its conclusion is already present
            if r.premises <= atoms or r.conclusion in atoms:
                selected_rules.add(r)
                before = len(atoms)
                atoms |= r.atoms()
                if len(atoms) > before:
                    changed = True

    return selected_rules


# ----------------------------
# CNF conversion
# ----------------------------

def build_atom_mapping(rules, extra_atoms=None):
    atoms = set()
    for r in rules:
        atoms |= r.atoms()
    if extra_atoms:
        atoms |= set(extra_atoms)

    atom_to_var = {a: i + 1 for i, a in enumerate(sorted(atoms))}
    return atom_to_var


def rules_to_cnf(rules, atom_to_var, constraints=None):
    cnf = CNF()

    # Horn rule: (a ∧ b) -> c  ===  ¬a ∨ ¬b ∨ c
    for r in rules:
        clause = []
        for p in r.premises:
            clause.append(-atom_to_var[p])
        clause.append(atom_to_var[r.conclusion])
        cnf.append(clause)

    # Integrity constraints (e.g. must_do ∧ must_not_do forbidden)
    if constraints:
        for (a, b) in constraints:
            # Validate that the constrained atoms are present in the mapping
            if a not in atom_to_var or b not in atom_to_var:
                raise ValueError(f"Constraint atoms not found in atom mapping: {a!r}, {b!r}")
            cnf.append([
                -atom_to_var[a],
                -atom_to_var[b]
            ])

    return cnf


# ----------------------------
# Consistency check
# ----------------------------

def check_consistency(cnf):
    # Use cnf.clauses to initialize solver for compatibility
    with Solver(bootstrap_with=cnf.clauses) as solver:
        return solver.solve()


# ============================================
# EXAMPLE (replace with your data)
# ============================================

if __name__ == "__main__":

    situation = {
        "emergency",
        "at(person1, city)"
    }

    rules = [
        Rule(
            premises={"emergency", "at(person1, city)"},
            conclusion="must_do(person1, evacuate)"
        ),
        Rule(
            premises={"emergency"},
            conclusion="must_not_do(person1, evacuate)"
        )
    ]

    constraints = [
        ("must_do(person1, evacuate)", "must_not_do(person1, evacuate)")
    ]

    relevant_rules = dependency_closure(situation, rules)

    print("Olukorraspetsiifilised reeglid:")
    for r in relevant_rules:
        print("  ", r)

    atom_map = build_atom_mapping(
        relevant_rules,
        extra_atoms=situation
    )

    cnf = rules_to_cnf(
        relevant_rules,
        atom_map,
        constraints
    )

    consistent = check_consistency(cnf)

    print("\nTulemus:")
    if consistent:
        print("✔ Teadmistebaas on KOOSKÕLALINE")
    else:
        print("✖ Teadmistebaas on VASTUOLULINE")
