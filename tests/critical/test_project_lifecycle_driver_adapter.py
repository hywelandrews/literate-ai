"""Focused tests for the public external lifecycle-driver adapter."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from literate_ai.adapters.live_test_selection import configured_test_coding_cli
from literate_ai.adapters.models import CodingCliError
from literate_ai.adapters.project_lifecycle_driver import (
    ProjectLifecycleDriverAdapterError,
    bind_external_project_lifecycle_driver,
    lifecycle_driver_environment_identity_material,
    lifecycle_driver_implementation_identity,
)
from literate_ai.contracts import (
    MINIMUM_PROJECT_REBUILD_PHASES,
    ProjectLifecycleDriver,
    canonical_identity,
)


class ProjectLifecycleDriverAdapterTests(unittest.TestCase):
    def _binding(self, root: Path):
        implementation = root / "driver.py"
        implementation.write_text("print('driver')\n", encoding="utf-8")
        project = SimpleNamespace(root=root)
        provisional = ProjectLifecycleDriver(
            driver_id="fixture",
            version="1.0.0",
            implementation_paths=("driver.py",),
            implementation_identity=canonical_identity({"provisional": True}),
            argv=(
                "{python}",
                "driver.py",
                "{project}",
                "{specification}",
                "{runtime_root}",
                "{candidate_receipt}",
                "{project_revision_identity}",
                "{lifecycle_request_identity}",
                "{flavor_args}",
                "{allow_host_execution}",
            ),
            environment_keys=("PATH", "OPENAI_API_KEY"),
            phases=MINIMUM_PROJECT_REBUILD_PHASES,
            specification_scope="project",
        )
        identity = lifecycle_driver_implementation_identity(project, provisional)
        driver = ProjectLifecycleDriver(
            driver_id=provisional.driver_id,
            version=provisional.version,
            implementation_paths=provisional.implementation_paths,
            implementation_identity=identity,
            argv=provisional.argv,
            environment_keys=provisional.environment_keys,
            phases=provisional.phases,
            specification_scope=provisional.specification_scope,
        )
        return bind_external_project_lifecycle_driver(
            project,
            driver,
            {
                "CODING_CLI": "codex",
                "PATH": os.environ.get("PATH", ""),
                "OPENAI_API_KEY": "secret",
            },
        )

    def test_factory_rejects_implementation_drift_with_stable_code(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            binding = self._binding(root)
            (root / "driver.py").write_text("print('changed')\n", encoding="utf-8")

            with self.assertRaises(ProjectLifecycleDriverAdapterError) as raised:
                bind_external_project_lifecycle_driver(
                    binding.project,
                    binding.driver,
                    {"PATH": os.environ.get("PATH", "")},
                )

            self.assertEqual(
                raised.exception.code, "rebuild.driver_implementation_mismatch"
            )

    def test_environment_identity_never_binds_credential_values(self) -> None:
        first = lifecycle_driver_environment_identity_material(
            {
                "PATH": "/one",
                "CODEX_API_KEY": "secret-one",
                "GEMINI_API_KEY": "gemini-one",
                "OPENROUTER_API_KEY": "router-one",
                "LITAI_INHERITED_SESSION_AUTH_KEY": "aa" * 32,
            }
        )
        second = lifecycle_driver_environment_identity_material(
            {
                "PATH": "/one",
                "CODEX_API_KEY": "secret-two",
                "GEMINI_API_KEY": "gemini-two",
                "OPENROUTER_API_KEY": "router-two",
                "LITAI_INHERITED_SESSION_AUTH_KEY": "bb" * 32,
            }
        )

        self.assertEqual(first, second)
        self.assertEqual(
            first["credential_key_presence"],
            [
                "CODEX_API_KEY",
                "GEMINI_API_KEY",
                "LITAI_INHERITED_SESSION_AUTH_KEY",
                "OPENROUTER_API_KEY",
            ],
        )
        self.assertNotIn("secret-one", json.dumps(first))

    def test_driver_cli_defaults_to_the_configuration_the_driver_reads(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            binding = self._binding(root)
            seen = []

            def configured(*, environment, project_root):
                seen.append(dict(environment))
                return "opencode"

            for source, expected in (
                ({"PATH": "/tools", "LITAI_TEST_CONFIG": "/other.json"}, "opencode"),
                ({"PATH": "/tools", "CODING_CLI": "codex"}, "codex"),
            ):
                with (
                    self.subTest(expected=expected),
                    patch(
                        "literate_ai.adapters.project_lifecycle_driver."
                        "configured_test_coding_cli",
                        configured,
                    ),
                ):
                    bound = bind_external_project_lifecycle_driver(
                        binding.project, binding.driver, source
                    )
                    self.assertEqual(bound.environment["CODING_CLI"], expected)
            # Only keys the driver receives choose its test configuration.
            self.assertEqual(seen, [{"PATH": "/tools"}])

    def test_configured_cli_comes_from_the_test_configuration(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            config = Path(temporary) / "test.json"
            environment = {"LITAI_TEST_CONFIG": str(config)}
            self.assertIsNone(
                configured_test_coding_cli(environment=environment, project_root=None)
            )
            config.write_text(
                json.dumps({"coding_cli": "opencode", "model": "provider/model"})
            )
            self.assertEqual(
                configured_test_coding_cli(environment=environment, project_root=None),
                "opencode",
            )
            for content, code in (
                ("[]", "coding_cli.test_selection_invalid"),
                ('{"coding_cli": "Opencode"}', "coding_cli.unsupported"),
            ):
                with self.subTest(code=code):
                    config.write_text(content)
                    with self.assertRaises(CodingCliError) as raised:
                        configured_test_coding_cli(
                            environment=environment, project_root=None
                        )
                    self.assertEqual(raised.exception.code, code)

    def test_repository_driver_tcb_excludes_unrelated_control_plane_modules(
        self,
    ) -> None:
        from pathlib import PurePosixPath

        from literate_ai.projects import load_project

        repo_root = Path(__file__).resolve().parents[2]
        project = load_project(repo_root)
        driver = project.definition.lifecycle_driver
        self.assertIsNotNone(driver)
        assert driver is not None
        self.assertNotIn("src/literate_ai", driver.implementation_paths)
        self.assertNotIn("src/literate_ai/adapters", driver.implementation_paths)
        self.assertNotIn("src/literate_ai/cli", driver.implementation_paths)
        self.assertIn("scripts/run_samples.py", driver.implementation_paths)

        excluded_control_plane = (
            "src/literate_ai/adapters/project_identity_migration.py",
            "src/literate_ai/adapters/project_tasks.py",
            "src/literate_ai/adapters/operator_status.py",
            "src/literate_ai/video_courses.py",
            "src/literate_ai/documentation_impact.py",
            "src/literate_ai/test_impact.py",
            "src/literate_ai/project_releases.py",
            "src/literate_ai/cli/operator.py",
            "src/literate_ai/cli/docs_impact.py",
            "src/literate_ai/cli/test_impact.py",
        )
        declared = tuple(PurePosixPath(item) for item in driver.implementation_paths)
        for rel in excluded_control_plane:
            candidate = PurePosixPath(rel)
            self.assertTrue((repo_root / rel).is_file(), rel)
            for root in declared:
                self.assertFalse(
                    candidate == root or root in candidate.parents,
                    f"Unrelated control-plane module {rel} is covered by "
                    f"TCB entry {root}",
                )

        # Verify in an isolated temporary clone that mutating unrelated
        # control-plane modules leaves implementation_identity byte-identical.
        with tempfile.TemporaryDirectory() as temporary:
            clone = Path(temporary).resolve()
            for entry in driver.implementation_paths:
                src = repo_root / entry
                dst = clone / entry
                dst.parent.mkdir(parents=True, exist_ok=True)
                if src.is_dir():
                    for file_path in src.rglob("*"):
                        if (
                            file_path.is_file()
                            and "__pycache__" not in file_path.parts
                            and not any(
                                p.startswith(".")
                                for p in file_path.relative_to(src).parts
                            )
                            and file_path.suffix not in {".pyc", ".pyo"}
                        ):
                            out = dst / file_path.relative_to(src)
                            out.parent.mkdir(parents=True, exist_ok=True)
                            out.write_bytes(file_path.read_bytes())
                else:
                    dst.write_bytes(src.read_bytes())
            for rel in (
                "src/literate_ai/adapters/project_identity_migration.py",
                "src/literate_ai/test_impact.py",
            ):
                target = clone / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("# original\n", encoding="utf-8")

            clone_project = SimpleNamespace(root=clone)
            before = lifecycle_driver_implementation_identity(clone_project, driver)
            for rel in (
                "src/literate_ai/adapters/project_identity_migration.py",
                "src/literate_ai/test_impact.py",
            ):
                (clone / rel).write_text("# edited control-plane\n", encoding="utf-8")
            after = lifecycle_driver_implementation_identity(clone_project, driver)
            self.assertEqual(before, after)
            self.assertEqual(before, driver.implementation_identity)


if __name__ == "__main__":
    unittest.main()
