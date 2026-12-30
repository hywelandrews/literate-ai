"""Structural enforcer: every importable test module must be unittest-discoverable.

POSIX `make test` / `litai test-impact` runs `python -m unittest` discovery.
Top-level pytest-style ``def test_*`` functions and modules without a
``unittest.TestCase`` subclass (or ``load_tests`` hook) are silently skipped by
``unittest`` discovery, creating a zero-test blind spot.
"""

from __future__ import annotations

import ast
import os
import tempfile
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_TESTS_ROOT = _REPO_ROOT / "tests"
_EXCLUDED_DIR_NAMES = frozenset({"__pycache__", "fixtures"})


def _iter_discoverable_test_modules(tests_root: Path) -> list[Path]:
    """Return every ``test*.py`` inside importable packages under ``tests_root``."""
    modules: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(tests_root):
        current = Path(dirpath)
        dirnames[:] = sorted(
            name
            for name in dirnames
            if name not in _EXCLUDED_DIR_NAMES
            and (current / name / "__init__.py").is_file()
        )
        for filename in sorted(filenames):
            if filename.startswith("test") and filename.endswith(".py"):
                modules.append(current / filename)
    return modules


def _audit_test_module_ast(path: Path, source: str) -> list[str]:
    """Check one test module for pytest-only patterns invisible to unittest."""
    violations: list[str] = []
    tree = ast.parse(source, filename=str(path))

    top_level_test_fns = [
        node.name
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name.startswith("test_")
    ]
    if top_level_test_fns:
        violations.append(
            f"{path}: top-level pytest-style test function(s) skipped by unittest "
            f"discovery: {', '.join(top_level_test_fns)}"
        )

    has_load_tests = any(
        isinstance(node, ast.FunctionDef) and node.name == "load_tests"
        for node in tree.body
    )
    has_unittest_case_class = False
    for node in tree.body:
        if not isinstance(node, ast.ClassDef) or not node.bases:
            continue
        bases = [ast.unparse(base) for base in node.bases]
        has_test_method = any(
            isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
            and item.name.startswith("test")
            for item in node.body
        )
        if has_test_method or any(
            "TestCase" in base or "Tests" in base for base in bases
        ):
            has_unittest_case_class = True
            break

    if not has_unittest_case_class and not has_load_tests:
        violations.append(
            f"{path}: no unittest.TestCase subclass (or load_tests hook) found; "
            "unittest discovery would load 0 tests"
        )

    return violations


def audit_test_tree(tests_root: Path) -> list[str]:
    """Audit all discoverable test modules under ``tests_root``."""
    violations: list[str] = []
    for module_path in _iter_discoverable_test_modules(tests_root):
        source = module_path.read_text(encoding="utf-8")
        violations.extend(_audit_test_module_ast(module_path, source))
    return violations


class UnittestDiscoveryHygieneTests(unittest.TestCase):
    def test_all_repository_test_modules_are_unittest_discoverable(self) -> None:
        modules = _iter_discoverable_test_modules(_TESTS_ROOT)
        self.assertGreater(len(modules), 900)
        violations = audit_test_tree(_TESTS_ROOT)
        self.assertEqual(
            violations,
            [],
            "Found test module(s) invisible to unittest discovery:\n"
            + "\n".join(violations),
        )

    def test_enforcer_rejects_pytest_only_top_level_functions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "tests"
            pkg = root / "smoke"
            pkg.mkdir(parents=True)
            (root / "__init__.py").write_text("", encoding="utf-8")
            (pkg / "__init__.py").write_text("", encoding="utf-8")
            bad = pkg / "test_pytest_only.py"
            bad.write_text(
                "def test_something(tmp_path):\n    assert tmp_path.exists()\n",
                encoding="utf-8",
            )
            violations = audit_test_tree(root)
            self.assertEqual(len(violations), 2)
            self.assertIn("top-level pytest-style test function(s)", violations[0])
            self.assertIn("no unittest.TestCase subclass", violations[1])

    def test_enforcer_rejects_pytest_module_with_dataclass_helper_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "tests"
            pkg = root / "critical"
            pkg.mkdir(parents=True)
            (root / "__init__.py").write_text("", encoding="utf-8")
            (pkg / "__init__.py").write_text("", encoding="utf-8")
            bad = pkg / "test_helper_dataclass.py"
            bad.write_text(
                "from dataclasses import dataclass\n\n"
                "@dataclass\n"
                "class _ProviderFixture:\n"
                "    name: str\n\n"
                "def test_rejects_bad_input():\n"
                "    assert _ProviderFixture('x').name == 'x'\n",
                encoding="utf-8",
            )
            violations = audit_test_tree(root)
            self.assertEqual(len(violations), 2)
            self.assertIn("test_rejects_bad_input", violations[0])
            self.assertIn("no unittest.TestCase subclass", violations[1])

    def test_enforcer_rejects_mixed_module_with_stray_top_level_test_fn(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "tests"
            pkg = root / "smoke"
            pkg.mkdir(parents=True)
            (root / "__init__.py").write_text("", encoding="utf-8")
            (pkg / "__init__.py").write_text("", encoding="utf-8")
            bad = pkg / "test_mixed.py"
            bad.write_text(
                "import unittest\n\n"
                "class GoodTests(unittest.TestCase):\n"
                "    def test_ok(self):\n"
                "        self.assertTrue(True)\n\n"
                "def test_silently_skipped():\n"
                "    assert False\n",
                encoding="utf-8",
            )
            violations = audit_test_tree(root)
            self.assertEqual(len(violations), 1)
            self.assertIn("test_silently_skipped", violations[0])

    def test_enforcer_accepts_unittest_testcase_and_load_tests_modules(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "tests"
            pkg = root / "smoke"
            pkg.mkdir(parents=True)
            (root / "__init__.py").write_text("", encoding="utf-8")
            (pkg / "__init__.py").write_text("", encoding="utf-8")
            (pkg / "test_good_case.py").write_text(
                "import unittest\n\n"
                "class GoodTests(unittest.TestCase):\n"
                "    def test_ok(self):\n"
                "        self.assertTrue(True)\n",
                encoding="utf-8",
            )
            (pkg / "test_good_hook.py").write_text(
                "def load_tests(loader, tests, pattern):\n    return tests\n",
                encoding="utf-8",
            )
            self.assertEqual(audit_test_tree(root), [])


if __name__ == "__main__":
    unittest.main()
