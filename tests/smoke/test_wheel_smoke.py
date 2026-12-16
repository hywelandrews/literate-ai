"""Unit tests for installed-wheel smoke-test source custody."""

from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
import tempfile
import tomllib
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from unittest import mock

from literate_ai.adapters._processes import run_with_tree_kill
from literate_ai.remote_worker_bootstrap import (
    WorkerBootstrapError,
    installed_distribution_identity,
)
from scripts import wheel_smoke
from scripts.installed_html_smoke import _command_timeout
from scripts.wheel_smoke import _host_flavor
from tests.e2e.test_remote_worker_bootstrap import _wheel
from tools.build_backend.literate_ai_build_backend import distribution_origin_bytes


class CleanWheelSourceProjectionTests(unittest.TestCase):
    def test_real_install_keeps_record_bytecode_in_the_isolated_environment(
        self,
    ) -> None:
        # Use the real pip install boundary and canonical installed-file reader.
        # Only wheel content is tiny; no pip/process/identity observer is mocked.
        with tempfile.TemporaryDirectory(prefix="wheel record custody ") as directory:
            root = Path(directory)
            environment = root / "environment"
            created = run_with_tree_kill(
                [sys.executable, "-I", "-B", "-m", "venv", str(environment)],
                timeout=60,
                text=True,
                check=True,
            )
            self.assertEqual(created.returncode, 0)
            scripts = environment / ("Scripts" if os.name == "nt" else "bin")
            python = scripts / ("python.exe" if os.name == "nt" else "python")
            wheel = root / "literate_ai-0.3.0-py3-none-any.whl"
            _wheel(wheel)
            parent_cache = root / "parent bytecode cache"
            install = (
                str(python),
                "-m",
                "pip",
                "--disable-pip-version-check",
                "install",
                "--no-index",
                "--no-deps",
                "--no-cache-dir",
                str(wheel),
            )
            with mock.patch.dict(
                os.environ, {"PYTHONPYCACHEPREFIX": str(parent_cache)}
            ):
                wheel_smoke.run(*install, cwd=root)
            identity = installed_distribution_identity(environment)
            self.assertTrue(identity.startswith("sha256:"))
            self.assertFalse(parent_cache.exists())
            record = next(environment.rglob("literate_ai-0.3.0.dist-info/RECORD"))
            with record.open(newline="") as stream:
                members = [row[0] for row in csv.reader(stream)]
            self.assertTrue(any(name.endswith(".pyc") for name in members))
            self.assertTrue(
                all(
                    (record.parent.parent / name)
                    .resolve(strict=True)
                    .is_relative_to(environment.resolve(strict=True))
                    for name in members
                )
            )
            # Deliberately bypass the default sanitization for an actual corrupt
            # install. The original containment guard must still reject it.
            contaminated = {
                **wheel_smoke._subprocess_environment(),
                "PYTHONPYCACHEPREFIX": str(parent_cache),
            }
            wheel_smoke.run(
                *install[:-1],
                "--force-reinstall",
                install[-1],
                cwd=root,
                env=contaminated,
            )
            self.assertTrue(any(parent_cache.rglob("__init__*.pyc")))
            with self.assertRaisesRegex(WorkerBootstrapError, "escapes the isolated"):
                installed_distribution_identity(environment)

    def test_concurrent_timing_writes_hold_one_guard_and_keep_every_span(self) -> None:
        entered = Event()
        release = Event()
        writer = wheel_smoke._write_canonical_json

        def blocked_write(path: Path, value: dict[str, object]) -> None:
            if not entered.is_set():
                entered.set()
                if not release.wait(5):
                    raise RuntimeError("timing writer was not released")
            writer(path, value)

        def record(label: str) -> None:
            with wheel_smoke._timed(label):
                pass

        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / "timings.json"
            with (
                mock.patch.object(wheel_smoke, "_TIMING_REPORT", report),
                mock.patch.object(wheel_smoke, "_TIMINGS", []),
                mock.patch.object(
                    wheel_smoke, "_write_canonical_json", side_effect=blocked_write
                ),
                ThreadPoolExecutor(max_workers=2) as pool,
            ):
                first = pool.submit(record, "first")
                try:
                    self.assertTrue(entered.wait(5), "first writer did not start")
                    second = pool.submit(record, "second")
                    acquired = wheel_smoke._TIMING_LOCK.acquire(blocking=False)
                    if acquired:
                        wheel_smoke._TIMING_LOCK.release()
                    self.assertFalse(acquired, "timing replacement was not guarded")
                finally:
                    release.set()
                first.result(timeout=5)
                second.result(timeout=5)
            spans = json.loads(report.read_bytes())["spans"]
            self.assertEqual(
                sorted(item["stage"] for item in spans), ["first", "second"]
            )
            self.assertTrue(all(item["successful"] for item in spans))
            self.assertFalse(report.with_name("timings.json.tmp").exists())

    def test_fixture_parent_fork_survives_other_branch_ref_changes(self) -> None:
        def git(*args: str) -> str:
            return subprocess.check_output(["git", *args], text=True).strip()

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            source.mkdir()
            git("-C", str(source), "init", "-q", "-b", "main")
            git("-C", str(source), "config", "user.name", "Fixture")
            git("-C", str(source), "config", "user.email", "fixture@example.test")
            (source / "input.txt").write_text("original\n")
            git("-C", str(source), "add", "input.txt")
            git("-C", str(source), "commit", "-qm", "original")
            revision = git("-C", str(source), "rev-parse", "HEAD")
            html_parent = root / "html-parent.git"
            project_parent = root / "project-parent.git"
            wheel_smoke._remotes_stripped_parent(source, html_parent, revision)
            locator = wheel_smoke._remotes_stripped_parent(
                html_parent, project_parent, revision
            )
            self.assertEqual(locator, f"{project_parent.resolve().as_uri()}#{revision}")
            (source / "input.txt").write_text("HTML update\n")
            git("-C", str(source), "commit", "-qam", "advance HTML parent")
            git("-C", str(source), "push", "-q", str(html_parent), "HEAD:main")
            self.assertNotEqual(
                git("--git-dir", str(html_parent), "rev-parse", "HEAD"), revision
            )
            self.assertEqual(
                git("--git-dir", str(project_parent), "rev-parse", "HEAD"), revision
            )
            self.assertEqual(
                git("--git-dir", str(project_parent), "show", "HEAD:input.txt"),
                "original",
            )
            self.assertEqual(git("--git-dir", str(project_parent), "remote"), "")

    def test_partial_timing_write_preserves_completed_spans(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / "timings.json"
            with (
                mock.patch.object(wheel_smoke, "_TIMING_REPORT", report),
                mock.patch.object(wheel_smoke, "_TIMINGS", []),
            ):
                with wheel_smoke._timed("completed"):
                    pass
                retained = report.read_bytes()
                self.assertEqual(json.loads(retained)["spans"][0]["stage"], "completed")

                def partial_write(path: Path, value: dict[str, object]) -> None:
                    path.write_bytes(b'{"schema":')
                    raise OSError("interrupted timing write")

                with (
                    mock.patch.object(
                        wheel_smoke, "_write_canonical_json", side_effect=partial_write
                    ),
                    self.assertRaisesRegex(OSError, "interrupted timing write"),
                    wheel_smoke._timed("later"),
                ):
                    pass
                self.assertEqual(report.read_bytes(), retained)

    def test_installed_html_budget_remains_finite_on_every_supported_host(self) -> None:
        for platform_name, seconds in (
            ("win32", 900),
            ("freebsd", 900),
            ("freebsd14", 900),
            ("freebsd16", 900),
            ("darwin", 300),
            ("linux", 300),
        ):
            with self.subTest(platform_name=platform_name):
                self.assertEqual(_command_timeout(platform_name), seconds)

    def test_installed_wheel_expectations_keep_freebsd_explicit(self) -> None:
        for platform_name, expected in (
            ("win32", "windows"),
            ("darwin", "macos"),
            ("linux", "linux"),
            ("linux2", "linux"),
            ("freebsd", "freebsd"),
            ("freebsd14", "freebsd"),
            ("freebsd16", "freebsd"),
        ):
            with self.subTest(platform_name=platform_name):
                self.assertEqual(_host_flavor(platform_name), expected)

    def test_every_template_data_file_is_admitted_by_wheel_package_data(self) -> None:
        from literate_ai.adapters.project_initialization import (
            _STARTER_TEMPLATE_FILES,
            _TEMPLATE_FILES,
        )

        repository = Path(__file__).resolve().parents[2]
        definition = tomllib.loads(
            (repository / "pyproject.toml").read_text(encoding="utf-8")
        )
        patterns = definition["tool"]["setuptools"]["package-data"][
            "literate_ai.project_template"
        ]
        template = repository / "src/literate_ai/project_template"
        # Use anchored ``Path.glob`` (matching setuptools package-data semantics)
        # rather than ``PurePosixPath.match`` which matches from the right and
        # would mask nested-directory omissions.
        admitted = {
            path.relative_to(template).as_posix()
            for pattern in patterns
            for path in template.glob(pattern)
            if path.is_file()
        }
        uncovered = []
        for path in sorted(template.rglob("*")):
            if (
                not path.is_file()
                or path.suffix in {".py", ".pyc"}
                or "__pycache__" in path.parts
            ):
                continue
            relative = path.relative_to(template).as_posix()
            if relative not in admitted:
                uncovered.append(relative)

        self.assertEqual(uncovered, [])
        declared = sorted(
            set(_TEMPLATE_FILES.values()) | set(_STARTER_TEMPLATE_FILES.values())
        )
        self.assertEqual(
            [rel for rel in declared if not (template / rel).is_file()], []
        )
        self.assertEqual(sorted(set(declared) - admitted), [])

    def test_distribution_origin_is_exact_and_rejects_credentials(self) -> None:
        document = json.loads(
            distribution_origin_bytes(
                {
                    "LITAI_BUILD_REPOSITORY_URL": (
                        "ssh://git.example.test/operator/literate-ai.git"
                    ),
                    "LITAI_BUILD_GIT_REVISION": "a" * 40,
                }
            )
        )
        self.assertEqual(
            document,
            {
                "schema": "literate-ai/distribution-origin@1",
                "repository_url": ("ssh://git.example.test/operator/literate-ai.git"),
                "git_revision": "a" * 40,
            },
        )
        with self.assertRaisesRegex(RuntimeError, "unsafe"):
            distribution_origin_bytes(
                {
                    "LITAI_BUILD_REPOSITORY_URL": (
                        "https://token@example.test/literate-ai.git"
                    ),
                    "LITAI_BUILD_GIT_REVISION": "a" * 40,
                }
            )

    def test_runtime_directory_canonicalizes_symlinked_temp_root(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory).resolve(strict=True)
            real_tmp = base / "real-tmp"
            real_tmp.mkdir()
            alias_tmp = base / "alias-tmp"
            try:
                alias_tmp.symlink_to(real_tmp, target_is_directory=True)
            except OSError as exc:
                self.skipTest(f"requires directory symlinks: {exc}")

            def fake_mkdtemp(*, prefix: str) -> str:
                created = real_tmp / f"{prefix}case"
                created.mkdir()
                return str(alias_tmp / created.name)

            with (
                mock.patch.object(
                    wheel_smoke.tempfile, "mkdtemp", side_effect=fake_mkdtemp
                ),
                wheel_smoke._runtime_directory() as workspace,
            ):
                self.assertEqual(
                    workspace,
                    (real_tmp / "literate-wheel-smoke-case").resolve(strict=True),
                )
                self.assertTrue(workspace.is_dir())
            self.assertFalse((real_tmp / "literate-wheel-smoke-case").exists())

    def test_overbudget_failure_still_emits_warning(self) -> None:
        with (
            mock.patch.dict(os.environ, {"LITAI_WHEEL_SMOKE_BUDGET_MINUTES": "1"}),
            mock.patch.object(wheel_smoke, "_main", side_effect=RuntimeError("failed")),
            mock.patch.object(wheel_smoke.time, "monotonic", side_effect=(0, 61)),
            mock.patch.object(sys, "stderr") as stderr,
            self.assertRaisesRegex(RuntimeError, "failed"),
        ):
            wheel_smoke._run_with_budget()
        self.assertIn(
            "::warning title=Shard duration budget exceeded::", str(stderr.mock_calls)
        )

    def test_pr_wheel_cannot_export_release_custody(self) -> None:
        with (
            mock.patch.object(
                sys,
                "argv",
                [
                    "wheel_smoke.py",
                    "--profile",
                    "pr-core",
                    "--qualified-wheel-manifest",
                    "manifest.json",
                ],
            ),
            mock.patch.object(sys, "stderr") as stderr,
            self.assertRaises(SystemExit) as raised,
        ):
            wheel_smoke._main()
        self.assertEqual(raised.exception.code, 2)
        self.assertIn("requires the full profile", str(stderr.mock_calls))

    def test_wheel_smoke_profiles_and_ecosystem_gates(self) -> None:
        default_args = wheel_smoke._build_argument_parser().parse_args([])
        self.assertEqual(default_args.profile, "full")
        self.assertEqual(default_args.max_workers, 4)
        self.assertEqual(default_args.include_ecosystem, [])

        full_plan = wheel_smoke.wheel_smoke_plan(profile="full")
        self.assertTrue(full_plan["repeated_wheel_build"])
        self.assertTrue(full_plan["second_environment_install"])
        self.assertTrue(full_plan["worker_runtime_bootstrap"])
        self.assertTrue(full_plan["uv_tool_worker_bootstrap"])
        self.assertTrue(full_plan["rust_harness"])

        pr_plan = wheel_smoke.wheel_smoke_plan(profile="pr-core")
        self.assertFalse(pr_plan["repeated_wheel_build"])
        self.assertFalse(pr_plan["second_environment_install"])
        self.assertFalse(pr_plan["worker_runtime_bootstrap"])
        self.assertFalse(pr_plan["uv_tool_worker_bootstrap"])
        self.assertFalse(pr_plan["rust_harness"])

        pr_rust_plan = wheel_smoke.wheel_smoke_plan(
            profile="pr-core", include_ecosystems=("rust",), max_workers=2
        )
        self.assertFalse(pr_rust_plan["repeated_wheel_build"])
        self.assertTrue(pr_rust_plan["rust_harness"])
        self.assertEqual(pr_rust_plan["max_workers"], 2)

        with self.assertRaises(ValueError):
            wheel_smoke.wheel_smoke_plan(profile="invalid")
        with self.assertRaises(ValueError):
            wheel_smoke.wheel_smoke_plan(profile="pr-core", max_workers=0)


if __name__ == "__main__":
    unittest.main()
