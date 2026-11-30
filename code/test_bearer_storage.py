"""One-row end-to-end export: bearer evidence survives JSONL and SQLite."""
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from contextlib import closing


def test_bearer_evidence_survives_export_and_audit_index():
    import pandas as pd
    import rule_extractor as extractor
    parent = Path(os.environ["RULE_EXTRACTOR_SQLITE_PATH"]).parent
    with tempfile.TemporaryDirectory(dir=parent) as folder:
        folder = Path(folder)
        input_path = folder / "one_row.xlsx"
        pd.DataFrame({"original": ["Waste must not be stored on site."], "fixed_rule": [""]}).to_excel(input_path, index=False)
        saved = {key: getattr(extractor, key) for key in
                 ("INPUT_XLSX", "OUTPUT_DIR", "SQLITE_PATH", "ROW_START", "ROW_END")}
        try:
            extractor.INPUT_XLSX = str(input_path)
            extractor.OUTPUT_DIR = str(folder)
            extractor.SQLITE_PATH = str(folder / "rules.sqlite")
            extractor.ROW_START = 0
            extractor.ROW_END = None
            # _write_sqlite's default is bound at import time; sandbox it too.
            original_defaults = extractor._write_sqlite.__defaults__
            extractor._write_sqlite.__defaults__ = (extractor.SQLITE_PATH, None)
            extractor.main()
            rows = [json.loads(line) for line in (folder / "deontic_rules.jsonl").read_text(encoding="utf-8").splitlines()]
            assert rows and all(row.get("bearer_expression") for row in rows), rows
            with closing(sqlite3.connect(f"file:{folder.as_posix()}/rules.sqlite?mode=ro", uri=True)) as con:
                stored = [json.loads(row[0]) for row in con.execute("SELECT deontic FROM rules")]
                assert [row["bearer_expression"] for row in stored] == [row["bearer_expression"] for row in rows]
                assert [row["quality_risk"]["metrics"]["bearer_expression"] for row in stored] == [row["bearer_expression"] for row in rows]
                columns = [r[1] for r in con.execute("PRAGMA table_info(rule_quality_risks)")]
                metric_column = next(name for name in columns if name in {"metrics", "metrics_json"})
                audits = [json.loads(row[0]) for row in con.execute(f"SELECT {metric_column} FROM rule_quality_risks")]
                assert [row["bearer_expression"] for row in audits] == [row["bearer_expression"] for row in rows]
        finally:
            for key, value in saved.items():
                setattr(extractor, key, value)
            if "original_defaults" in locals():
                extractor._write_sqlite.__defaults__ = original_defaults
