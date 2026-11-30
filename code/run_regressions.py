"""Regressioonijooksja: unittest-klassid + main() + test_* funktsioonid.

Kasutus: PYTHONPATH=<repo> python run_regressions.py <valjund.json> [moodulid...]
"""
import importlib
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path

# TURVAVÄRAV: suuna iga rule_extractor'i kirjutus liivakasti ENNE mooduli importi.
# `_write_sqlite` kustutab vaikimisi teekonnal olemasolevad read; testikomplekti
# jooksutamine ilma selleta hävitab täisjooksu tulemuse (juhtus 03.09.2026).
_SANDBOX = Path(tempfile.mkdtemp(prefix="regr_sqlite_"))
os.environ["RULE_EXTRACTOR_SQLITE_PATH"] = str(_SANDBOX / "rules.sqlite")

sys.path.insert(0, str(Path.cwd()))

SKIP = {"test_bge_batch", "test_prolog", "test_write_prolog_and_check",
        "test_corpus_adaptation"}


def run_module(name):
    entry = {"import": "ok", "units": {}}
    buf = io.StringIO()
    try:
        with redirect_stdout(buf), redirect_stderr(buf):
            mod = importlib.import_module(name)
    except BaseException as exc:
        entry["import"] = f"{type(exc).__name__}: {str(exc)[:200]}"
        return entry

    # 1) unittest TestCase'id
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromModule(mod)
    if suite.countTestCases():
        runner = unittest.TextTestRunner(stream=buf, verbosity=0)
        with redirect_stdout(buf), redirect_stderr(buf):
            result = runner.run(suite)
        for case, tb in list(result.failures) + list(result.errors):
            entry["units"][f"unittest:{case}"] = "FAIL: " + tb.strip().splitlines()[-1][:200]
        ran = result.testsRun
        bad = len(result.failures) + len(result.errors)
        for i in range(ran - bad):
            entry["units"][f"unittest:ok#{i}"] = "PASS"

    # 2) eraldi test_* funktsioonid
    for fn in sorted(f for f in dir(mod)
                     if f.startswith("test_") and callable(getattr(mod, f))):
        try:
            with redirect_stdout(buf), redirect_stderr(buf):
                getattr(mod, fn)()
            entry["units"][fn] = "PASS"
        except BaseException as exc:
            entry["units"][fn] = (f"{type(exc).__name__}: "
                                  + str(exc).strip().replace("\n", " ")[:200])

    # 3) monoliitne main()
    if callable(getattr(mod, "main", None)):
        try:
            with redirect_stdout(buf), redirect_stderr(buf):
                mod.main()
            entry["units"]["main()"] = "PASS"
        except SystemExit as exc:
            if exc.code in (None, 0):
                entry["units"]["main()"] = "PASS"
            else:
                entry["units"]["main()"] = f"SystemExit: {exc.code}"
        except BaseException as exc:
            entry["units"]["main()"] = (f"{type(exc).__name__}: "
                                        + str(exc).strip().replace("\n", " ")[:200])
    return entry


def _restore_shared_parser(saved):
    """Testifailid on mõeldud ERALDI skriptideks ja mitu neist vahetavad
    `rule_extractor.nlp` globaali (`en_core_web_sm` vs `en_core_web_trf`)
    ilma taastamata. Eraldi protsessides on see kahjutu; ühte protsessi kokku
    pannes lekib valik järgmistesse moodulitesse ja nt M1 span-väited
    kukuvad kehvema parsi tõttu läbi. Taasta parser iga mooduli järel.
    """
    if saved is None:
        return
    module = sys.modules.get("rule_extractor")
    if module is not None and getattr(module, "nlp", None) is not saved:
        module.nlp = saved


def _result_totals(results):
    imports_failed = sum(
        entry["import"] != "ok" for entry in results.values()
    )
    total = sum(len(entry["units"]) for entry in results.values())
    passed = sum(
        value == "PASS"
        for entry in results.values()
        for value in entry["units"].values()
    )
    return imports_failed, total, passed


def main():
    out_path = Path(sys.argv[1])
    names = sys.argv[2:] or sorted(
        p.stem for p in Path.cwd().glob("test_*.py") if p.stem not in SKIP
    )
    # Võta vaikimisi parser kinni ENNE ühegi testimooduli importi.
    baseline_nlp = None
    try:
        buf = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(buf):
            baseline_nlp = importlib.import_module("rule_extractor").nlp
    except Exception:
        pass

    results = {}
    for name in names:
        entry = run_module(name)
        _restore_shared_parser(baseline_nlp)
        results[name] = entry
        n = len(entry["units"])
        ok = sum(1 for v in entry["units"].values() if v == "PASS")
        print(f"[{name}] {ok}/{n}" + ("" if entry["import"] == "ok"
                                      else f"  IMPORT-FAIL {entry['import'][:60]}"),
              flush=True)
    out_path.write_text(json.dumps(results, indent=1, ensure_ascii=False),
                        encoding="utf-8")
    imports_failed, tot, ok = _result_totals(results)
    print(f"\nKOKKU {ok}/{tot} PASS")
    if imports_failed or ok != tot:
        print(
            f"REGRESSIOON EBAÕNNESTUS: import_errors={imports_failed} "
            f"failed_units={tot - ok}",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
