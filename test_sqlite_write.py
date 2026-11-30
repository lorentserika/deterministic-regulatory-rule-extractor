"""Väike näidis: kuidas reeglid rules.sqlite'i kirjutatakse. Jooksuta ja vaata.

NB: kirjutab AJUTISSE baasi, mitte tootmisfaili `rules.sqlite`. Vaikimisi
teekonnaga kutsutud `_write_sqlite` **kustutab olemasolevad read** (vt selle
docstring'i: "täisjooksu väljund, mitte kumulatiivne lisandus"), nii et selle
näite jooksutamine kogu testikomplekti osana hävitaks täisjooksu tulemuse.
"""
import tempfile
from pathlib import Path

from rule_extractor import process_row, _write_sqlite

rules, _genre = process_row("The operator must submit a monitoring report every quarter.")
for i, r in enumerate(rules):
    r["row_id"] = 0
    r["rule_index"] = i

with tempfile.TemporaryDirectory() as temp_dir:
    db_path = Path(temp_dir) / "rules.sqlite"
    _write_sqlite(rules, db_path=db_path)
    print(f"Kirjutatud {len(rules)} rida ajutisse baasi {db_path} tabelisse 'rules'.")
