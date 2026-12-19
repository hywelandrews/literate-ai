"""Tests for the pre-adoption green-tree guard (ADOPT-GREEN-GUARD-001)."""

from __future__ import annotations

import io
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from literate_ai.adapters.adoption_green_guard import (
    AdoptionGreenGuardError,
    GreenGuardCheck,
    discover_green_guard_checks,
    enforce_adoption_green_guard,
    evaluate_adoption_green_guard,
)
from literate_ai.cli.dispatch import main


def _git(root: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    return proc.stdout


def _init_git_repo(root: Path, files: dict[str, str]) -> None:
    root.mkdir(parents=True, exist_ok=True)
    for rel, content in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.name", "Green Guard Fixture")
    _git(root, "config", "user.email", "green-guard@example.invalid")
    _git(root, "add", ".")
    _git(root, "commit", "-qm", "initial commit")


def _invoke_json(*arguments: str) -> tuple[int, dict[str, object]]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    with mock.patch.dict(os.environ, {"LITAI_NO_SELF_UPDATE": "1"}):
        status = main(("--json", *arguments), stdout=stdout, stderr=stderr)
    raw = stdout.getvalue() if status == 0 else (stderr.getvalue() or stdout.getvalue())
    return status, json.loads(raw)


def _snapshot_tree(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file() and ".git" not in p.parts
    }


class AdoptionGreenGuardTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name).resolve()

    def test_zero_sdlc_repo_is_green_and_adopts_cleanly(self) -> None:
        repo = self.base / "docs-only"
        _init_git_repo(
            repo,
            {"README.md": "# Notes\n\nNo build, tests, or packaging yet.\n"},
        )
        report = evaluate_adoption_green_guard(repo)
        self.assertEqual(report["status"], "green")
        self.assertEqual(report["in_scope_categories"], [])
        self.assertEqual(
            report["not_in_scope_categories"], ["build", "test", "product"]
        )
        self.assertEqual(report["summary"]["total"], 0)

        code, plan = _invoke_json("onboard", "adopt", str(repo))
        self.assertEqual(code, 0, plan)
        plan_id = str(plan["result"]["plan_identity"])  # type: ignore[index]

        code, applied = _invoke_json(
            "onboard",
            "adopt",
            str(repo),
            "--apply",
            "--acknowledge",
            "--expect-plan",
            plan_id,
        )
        self.assertEqual(code, 0, applied)
        self.assertEqual(applied["result"]["green_guard"]["status"], "green")  # type: ignore[index]
        self.assertTrue((repo / "litai" / "literate.project.json").is_file())

    @unittest.skipUnless(os.name != "nt" and shutil.which("make"), "POSIX Make fixture")
    def test_partial_sdlc_build_only_and_tests_only_repos_succeed(self) -> None:
        py = shlex.quote(sys.executable)

        # Build-only repo (no tests, no packaging).
        build_only = self.base / "build-only"
        _init_git_repo(
            build_only,
            {
                "Makefile": f"build:\n\t@{py} -c \"print('built ok')\"\n",
                "app.py": "VALUE = 1\n",
            },
        )
        rep_build = evaluate_adoption_green_guard(build_only)
        self.assertEqual(rep_build["status"], "green")
        self.assertEqual(rep_build["in_scope_categories"], ["build"])
        self.assertEqual(rep_build["not_in_scope_categories"], ["test", "product"])
        self.assertEqual(rep_build["summary"]["passed"], 1)

        # Tests-only repo (no build, no packaging).
        tests_only = self.base / "tests-only"
        _init_git_repo(
            tests_only,
            {
                "Makefile": f"test:\n\t@{py} -m unittest discover -s tests\n",
                "tests/test_ok.py": (
                    "import unittest\n"
                    "class T(unittest.TestCase):\n"
                    "    def test_pass(self): self.assertEqual(2 + 2, 4)\n"
                ),
            },
        )
        rep_tests = evaluate_adoption_green_guard(tests_only)
        self.assertEqual(rep_tests["status"], "green")
        self.assertEqual(rep_tests["in_scope_categories"], ["test"])
        self.assertEqual(rep_tests["not_in_scope_categories"], ["build", "product"])
        self.assertEqual(rep_tests["summary"]["passed"], 1)

    @unittest.skipUnless(os.name != "nt" and shutil.which("make"), "POSIX Make fixture")
    def test_red_repo_emits_full_multi_failure_breakdown_and_exits_early_untouched(
        self,
    ) -> None:
        py = shlex.quote(sys.executable)
        repo = self.base / "red-multi"
        _init_git_repo(
            repo,
            {
                "driver.py": (
                    "import os, sys\n"
                    "stage = sys.argv[1]\n"
                    "if stage == 'build':\n"
                    "    print('compile error: missing symbol foo', file=sys.stderr)\n"
                    "    raise SystemExit(2)\n"
                    "if stage == 'package':\n"
                    "    print('package failed token=' + "
                    "os.environ.get('DIAG_API_TOKEN', ''), file=sys.stderr)\n"
                    "    raise SystemExit(4)\n"
                    "print('tests passed')\n"
                ),
                "Makefile": (
                    f"build:\n\t@{py} driver.py build\n"
                    f"test:\n\t@{py} driver.py test\n"
                    f"package:\n\t@{py} driver.py package\n"
                ),
            },
        )
        before_files = _snapshot_tree(repo)

        code, plan = _invoke_json("onboard", "adopt", str(repo))
        self.assertEqual(code, 0, plan)
        plan_id = str(plan["result"]["plan_identity"])  # type: ignore[index]

        # Native profile adoption must fail fast with complete breakdown & 0 writes.
        with mock.patch.dict(os.environ, {"DIAG_API_TOKEN": "super-secret-value"}):
            code, failed = _invoke_json(
                "onboard",
                "adopt",
                str(repo),
                "--apply",
                "--acknowledge",
                "--expect-plan",
                plan_id,
            )
        self.assertEqual(code, 2, failed)
        err = failed["error"]  # type: ignore[index]
        self.assertEqual(err["code"], "operator.adopt_tree_not_green")
        self.assertNotIn("super-secret-value", err["message"])
        guard = err["details"]["green_guard"]
        self.assertEqual(guard["status"], "red")
        self.assertEqual(guard["summary"]["passed"], 1)
        self.assertEqual(guard["summary"]["failed"], 2)
        failed_cats = {item["category"] for item in guard["failed_checks"]}
        self.assertEqual(failed_cats, {"build", "product"})
        for item in guard["failed_checks"]:
            self.assertNotIn("super-secret-value", item.get("error_excerpt") or "")
        # Target repository remained 100% untouched!
        self.assertEqual(_snapshot_tree(repo), before_files)
        self.assertFalse((repo / "litai").exists())
        self.assertEqual(_git(repo, "status", "--porcelain"), "")

        # Convert profile (without --run-baseline) also fails fast before quarantine.
        code, cplan = _invoke_json(
            "onboard", "adopt", str(repo), "--profile", "convert"
        )
        self.assertEqual(code, 0, cplan)
        code, cfailed = _invoke_json(
            "onboard",
            "adopt",
            str(repo),
            "--profile",
            "convert",
            "--apply",
            "--acknowledge",
            "--expect-plan",
            str(cplan["result"]["plan_identity"]),  # type: ignore[index]
        )
        self.assertEqual(code, 2, cfailed)
        self.assertEqual(cfailed["error"]["code"], "operator.adopt_tree_not_green")  # type: ignore[index]
        self.assertEqual(_snapshot_tree(repo), before_files)
        self.assertFalse((repo / "_legacy").exists())
        self.assertFalse((repo / ".literate").exists())

        # Fix the repo so all 3 checks are green -> adoption succeeds cleanly!
        (repo / "driver.py").write_text("print('all green')\n", encoding="utf-8")
        _git(repo, "add", "driver.py")
        _git(repo, "commit", "-qm", "make build and package green")

        code, green_plan = _invoke_json("onboard", "adopt", str(repo))
        self.assertEqual(code, 0, green_plan)
        code, green_apply = _invoke_json(
            "onboard",
            "adopt",
            str(repo),
            "--apply",
            "--acknowledge",
            "--expect-plan",
            str(green_plan["result"]["plan_identity"]),  # type: ignore[index]
        )
        self.assertEqual(code, 0, green_apply)
        self.assertEqual(green_apply["result"]["green_guard"]["status"], "green")  # type: ignore[index]
        self.assertEqual(green_apply["result"]["green_guard"]["summary"]["passed"], 3)  # type: ignore[index]
        self.assertTrue((repo / "litai" / "literate.project.json").is_file())

    def test_containerfile_check_skips_when_runtime_absent_and_blocks_when_red(
        self,
    ) -> None:
        repo = self.base / "container-repo"
        _init_git_repo(
            repo,
            {"Dockerfile": "FROM scratch\nCOPY missing /app\n"},
        )

        # Without docker/podman daemon, container check records skipped (not false red).
        with mock.patch(
            "literate_ai.adapters.adoption_green_guard._detect_container_engine",
            return_value=None,
        ):
            checks = discover_green_guard_checks(repo)
            self.assertEqual(len(checks), 1)
            self.assertEqual(checks[0].category, "product")
            self.assertIsNotNone(checks[0].skip_reason)
            report = evaluate_adoption_green_guard(repo)
            self.assertEqual(report["status"], "green")
            self.assertEqual(report["summary"]["skipped"], 1)

        # When a container engine IS available and the build fails -> red guard blocks!
        failing_container = GreenGuardCheck(
            category="product",
            name="container:Dockerfile",
            command="docker build -f Dockerfile .",
            argv=(
                sys.executable,
                "-c",
                "import sys; print('ERROR: COPY missing failed', "
                "file=sys.stderr); sys.exit(1)",
            ),
            evidence="Dockerfile",
        )
        with mock.patch(
            "literate_ai.adapters.adoption_green_guard.discover_green_guard_checks",
            return_value=[failing_container],
        ):
            with self.assertRaises(AdoptionGreenGuardError) as ctx:
                enforce_adoption_green_guard(repo)
            self.assertEqual(ctx.exception.code, "operator.adopt_tree_not_green")
            self.assertEqual(ctx.exception.report["summary"]["failed"], 1)
            self.assertIn("COPY missing failed", ctx.exception.message)

    def test_green_guard_binds_integer_process_pid_to_job_ownership(self) -> None:
        repo = self.base / "bind-pid-repo"
        _init_git_repo(
            repo,
            {
                "Makefile": "test:\n\t@python3 -c \"print('ok')\"\n",
            },
        )
        bound_pids: list[object] = []

        class _RecordingOwnership:
            popen_options: dict[str, object] = {}

            def bind(self, pid: object) -> None:
                bound_pids.append(pid)

            def close(self) -> None:
                return None

        passing_check = GreenGuardCheck(
            category="test",
            name="unit-pid-check",
            command="python -c pass",
            argv=(sys.executable, "-c", "print('ok')"),
            evidence="Makefile",
        )
        with (
            mock.patch(
                "literate_ai.adapters.adoption_green_guard.discover_green_guard_checks",
                return_value=[passing_check],
            ),
            mock.patch(
                "literate_ai.adapters.adoption_green_guard.create_process_tree_ownership",
                return_value=_RecordingOwnership(),
            ),
        ):
            report = evaluate_adoption_green_guard(repo)
        self.assertEqual(report["status"], "green")
        self.assertEqual(len(bound_pids), 1)
        self.assertIsInstance(bound_pids[0], int)
        self.assertGreater(bound_pids[0], 0)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
