"""Tests for Make help-default detection and explicit build selection (#366)."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path

from literate_ai.adapters.harness_inventory import (
    HarnessBaselineError,
    admit_explicit_retained_build_command,
    execute_harness_baseline,
    inspect_harness,
)
from literate_ai.adapters.project_initialization import (
    ProjectInitializationError,
    detect_repo_flavors,
    host_platform_selector,
    plan_convert,
)
from literate_ai.cli import main
from literate_ai.contracts import ProjectInitializationOrigin, canonical_identity
from tests.support.root_parent_adapter import (
    RootParentProjectInitializationAdapter as FilesystemProjectInitializationAdapter,
)


def _adapter() -> FilesystemProjectInitializationAdapter:
    return FilesystemProjectInitializationAdapter(
        initialization_origin_provider=lambda: ProjectInitializationOrigin(
            repository_url="ssh://git.example.test/operator/literate-ai.git",
            git_revision="c" * 40,
            distribution_name="literate-ai",
            distribution_version="1.5.0",
        ),
        standard_binding_provider=lambda: None,
    )


def _write_help_default_repo(
    root: Path,
    *,
    include_test: bool = True,
    use_default_goal_directive: bool = False,
) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "app.py").write_text("print('compiled')\n", encoding="utf-8")
    if use_default_goal_directive:
        makefile_lines = [
            ".DEFAULT_GOAL := help",
            ".PHONY: build-all help setup" + (" test" if include_test else ""),
            "build-all:",
            "\tmkdir -p build",
            "\tprintf 'compiled-artifact\\n' > build/app.bin",
            "help:",
            "\t@printf 'Usage: make <target>\\n'",
            "setup:",
            "\t@printf 'should-never-run\\n' > setup.invoked",
            "\t@exit 99",
        ]
    else:
        makefile_lines = [
            ".PHONY: help build-all setup" + (" test" if include_test else ""),
            "help:",
            "\t@printf 'Usage: make <target>\\n'",
            "\t@printf '  build-all  compile the project\\n'",
            "build-all:",
            "\tmkdir -p build",
            "\tprintf 'compiled-artifact\\n' > build/app.bin",
            "setup:",
            "\t@printf 'should-never-run\\n' > setup.invoked",
            "\t@exit 99",
        ]
    if include_test:
        makefile_lines.extend(
            [
                "test:",
                "\t@printf 'Ran 2 tests\\nOK\\n'",
            ]
        )
    (root / "Makefile").write_text("\n".join(makefile_lines) + "\n", encoding="utf-8")


class MakeHelpDefaultBuildSelectionTests(unittest.TestCase):
    def test_help_first_target_is_detected_and_never_claims_compilation_or_runs_setup(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "repo"
            _write_help_default_repo(root, include_test=False)

            inventory = inspect_harness(root)
            detector_ids = {item["detector_id"] for item in inventory["findings"]}
            self.assertIn("build-system.make", detector_ids)
            self.assertIn("build-system.make.help-default", detector_ids)
            self.assertEqual(inventory["stages"], [])
            self.assertEqual(inventory["commands"], {})

            plan = plan_convert(root)
            self.assertEqual(plan["readiness"], "blocked-no-driver")
            self.assertEqual(plan["proposed_wrapper_stages"], [])
            self.assertFalse((root / "setup.invoked").exists())

    def test_default_goal_directive_help_detected_when_build_appears_first(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "repo"
            _write_help_default_repo(
                root, include_test=True, use_default_goal_directive=True
            )

            inventory = inspect_harness(root)
            detector_ids = {item["detector_id"] for item in inventory["findings"]}
            self.assertIn("build-system.make.help-default", detector_ids)
            stage_ids = [stage["id"] for stage in inventory["stages"]]
            self.assertNotIn("build", stage_ids)
            self.assertEqual(stage_ids, ["test"])

    def test_explicit_non_provisioning_build_command_compiles_and_passes_conversion(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "repo"
            _write_help_default_repo(root, include_test=True)

            plan = plan_convert(
                root, explicit_build_command="make -f Makefile build-all"
            )
            self.assertEqual(plan["readiness"], "ready")
            stages = {
                stage["id"]: stage["command"]
                for stage in plan["proposed_wrapper_stages"]
            }
            self.assertEqual(stages["build"], "make -f Makefile build-all")
            self.assertEqual(stages["test"], "make -f Makefile test")

            selectors = (
                *(f"+{selector}" for selector in detect_repo_flavors(root)),
                host_platform_selector(),
            )
            result = _adapter().initialize(
                root,
                flavor_selectors=selectors,
                source_intelligence_provider="none",
                convert=True,
                explicit_build_command="make -f Makefile build-all",
            )
            self.assertEqual(result["project_id"], "repo")
            self.assertFalse((root / "setup.invoked").exists())
            inventory = json.loads(
                (root / "litai/.literate/harness-inventory.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(
                inventory["commands"]["build"]["command"], "make -f Makefile build-all"
            )
            baseline = json.loads(
                (root / "litai/.literate/legacy-harness-baseline.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(baseline["state"], "passed")
            build_phases = [
                phase for phase in baseline["phases"] if phase["phase"] == "build"
            ]
            self.assertEqual(len(build_phases), 1)
            self.assertEqual(build_phases[0]["command"], "make -f Makefile build-all")
            self.assertEqual(build_phases[0]["exit_code"], 0)
            self.assertFalse(
                (
                    root
                    / "litai/components/legacy-project-wrapper/implementation"
                    / "setup.invoked"
                ).exists()
            )

    def test_explicit_build_command_refuses_help_unknown_and_provisioning_targets(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "repo"
            _write_help_default_repo(root, include_test=True)

            cases = (
                ("make -f Makefile", "project.convert_help_only_build_command"),
                ("make -f Makefile help", "project.convert_help_only_build_command"),
                (
                    "make -f Makefile does-not-exist",
                    "project.convert_unknown_build_target",
                ),
                (
                    "make -f Makefile setup",
                    "project.convert_provisioning_build_target",
                ),
            )
            for command, expected_code in cases:
                with self.subTest(command=command):
                    with self.assertRaises(HarnessBaselineError) as err:
                        inspect_harness(root, explicit_build_command=command)
                    self.assertEqual(err.exception.code, expected_code)
                    with self.assertRaises(ProjectInitializationError) as init_err:
                        plan_convert(root, explicit_build_command=command)
                    self.assertEqual(init_err.exception.code, expected_code)

    def test_admit_explicit_build_preserves_prior_inventory_and_changes_identity(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "repo"
            _write_help_default_repo(root, include_test=True)

            original = inspect_harness(root)
            original_identity = canonical_identity(original).uri
            original_snapshot = json.dumps(original, sort_keys=True)

            updated = admit_explicit_retained_build_command(
                original,
                legacy_root=root,
                command="make -f Makefile build-all",
            )
            self.assertEqual(json.dumps(original, sort_keys=True), original_snapshot)
            self.assertNotEqual(canonical_identity(updated).uri, original_identity)
            self.assertEqual(
                updated["commands"]["build"]["command"], "make -f Makefile build-all"
            )

            baseline = execute_harness_baseline(
                updated, legacy_root=root, run_baseline=True
            )
            self.assertEqual(baseline["state"], "passed")
            self.assertEqual(
                [phase["command"] for phase in baseline["phases"]],
                ["make -f Makefile build-all", "make -f Makefile test"],
            )
            self.assertFalse((root / "setup.invoked").exists())

    def test_cli_init_plan_accepts_and_validates_retained_build_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "repo"
            _write_help_default_repo(root, include_test=False)

            stdout, stderr = io.StringIO(), io.StringIO()
            code = main(
                [
                    "--json",
                    "init",
                    str(root),
                    "--convert",
                    "--plan",
                    "--retained-build-command",
                    "make -f Makefile build-all",
                ],
                stdout=stdout,
                stderr=stderr,
            )
            self.assertEqual(code, 0, stderr.getvalue())
            packet = json.loads(stdout.getvalue())
            self.assertEqual(packet["result"]["readiness"], "ready")
            self.assertEqual(
                packet["result"]["proposed_wrapper_stages"][0]["command"],
                "make -f Makefile build-all",
            )

            stdout2, stderr2 = io.StringIO(), io.StringIO()
            code2 = main(
                [
                    "--json",
                    "init",
                    str(root),
                    "--retained-build-command",
                    "make -f Makefile build-all",
                ],
                stdout=stdout2,
                stderr=stderr2,
            )
            self.assertNotEqual(code2, 0)
            err_packet = json.loads(stderr2.getvalue())
            self.assertEqual(
                err_packet["error"]["code"],
                "project.convert_build_command_requires_convert",
            )


if __name__ == "__main__":
    unittest.main()
