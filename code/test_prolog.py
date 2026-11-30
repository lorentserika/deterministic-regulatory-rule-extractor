from pyswip import Prolog

prolog = Prolog()
prolog.assertz("parent(john, mary)")
prolog.assertz("parent(john, bob)")

for result in prolog.query("parent(john, X)"):
    print(result["X"])
