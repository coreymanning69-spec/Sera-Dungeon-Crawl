#!/usr/bin/env python3
"""Run the SERA test suite with the standard library only."""

from __future__ import annotations

import importlib.util
import inspect
import sys
import tempfile
import traceback
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"


def _run_function_tests() -> tuple[int, int]:
    passed = 0
    failed = 0
    sys.path.insert(0, str(ROOT))

    for path in sorted(TESTS.glob("test_*.py")):
        module_name = f"sera_tests_{path.stem}"
        spec = importlib.util.spec_from_file_location(module_name, path)
        if spec is None or spec.loader is None:
            print(f"FAIL import {path.name}: could not load module")
            failed += 1
            continue
        module = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(module)
        except Exception:
            print(f"FAIL import {path.name}")
            traceback.print_exc()
            failed += 1
            continue

        for name, fn in inspect.getmembers(module, inspect.isfunction):
            if not name.startswith("test_"):
                continue
            if fn.__module__ != module.__name__:
                continue
            signature = inspect.signature(fn)
            kwargs = {}
            tmp_dir = None
            try:
                if "tmp_path" in signature.parameters:
                    tmp_dir = tempfile.TemporaryDirectory()
                    kwargs["tmp_path"] = Path(tmp_dir.name)
                fn(**kwargs)
            except Exception:
                print(f"FAIL {path.name}::{name}")
                traceback.print_exc()
                failed += 1
            else:
                print(f"PASS {path.name}::{name}")
                passed += 1
            finally:
                if tmp_dir is not None:
                    tmp_dir.cleanup()
    return passed, failed


def main() -> int:
    sys.path.insert(0, str(ROOT))
    suite = unittest.defaultTestLoader.discover(str(TESTS), pattern="test_*.py")
    unittest_result = unittest.TextTestRunner(verbosity=2).run(suite)
    func_passed, func_failed = _run_function_tests()

    print()
    print(
        f"unittest: ran={unittest_result.testsRun} "
        f"failures={len(unittest_result.failures)} errors={len(unittest_result.errors)}"
    )
    print(f"functions: passed={func_passed} failed={func_failed}")

    if unittest_result.wasSuccessful() and func_failed == 0:
        print("ALL TESTS PASSED")
        return 0
    print("TESTS FAILED")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
