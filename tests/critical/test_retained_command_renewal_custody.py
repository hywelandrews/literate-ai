"""Critical custody, stale-plan refusal, and concurrent-rollback tests for ADR 0070."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from literate_ai.adapters import retained_harness_readmission as readmission
from literate_ai.adapters.retained_command_renewal import (
    COMMAND_SELECTION_SCHEMA,
    PLAN_SCHEMA_V2,
)
from literate_ai.adapters.retained_layout import RETAINED_LAYOUT_PATH
from tests.support.fixtures_test_retained_harness_receipts import (
    _adapter,
    _invoke,
    _selectors,
)


def _write_make_fixture(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "app.py").write_text("print('app-v1')\n", encoding="utf-8")
    (root / "Makefile").write_text(
        "\n".join(
            [
                ".PHONY: help build-all build-fail test run setup",
                "help:",
                "\t@printf 'Usage: make <target>\\n'",
                "build-all:",
                "\tmkdir -p build",
                "\tprintf 'compiled-v1\\n' > build/app.bin",
                "build-fail:",
                "\t@printf 'compile failed\\n' >&2",
                "\t@exit 7",
                "test:",
                "\t@printf 'Ran 2 tests\\nOK\\n'",
                "run:",
                "\t@printf 'running-v1\\n'",
                "setup:",
                "\t@printf 'should-never-run\\n' > setup.invoked",
                "\t@exit 99",
            ]
        )
        + "\n",
        encoding="utf-8",
    )


class RetainedCommandRenewalCustodyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.template = Path(temporary.name).resolve() / "project"
        _write_make_fixture(cls.template)
        _adapter().initialize(
            cls.template,
            flavor_selectors=_selectors(cls.template),
            source_intelligence_provider="none",
            convert=True,
            run_baseline=True,
        )

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.root = self.base / "project"
        shutil.copytree(self.template, self.root, symlinks=True)
        self.source = (
            self.root / "litai/components/legacy-project-wrapper/implementation"
        )
        self.selection_path = self.base / "selection.json"
        self._write_selection(
            [
                {
                    "id": "build",
                    "command": "make -f Makefile build-all",
                    "cwd": ".",
                    "evidence": "Makefile",
                }
            ]
        )

    def _write_selection(
        self,
        commands: list[dict[str, str]],
        *,
        owner: str = "components/legacy-project-wrapper",
    ) -> Path:
        payload = {
            "schema": COMMAND_SELECTION_SCHEMA,
            "owner": owner,
            "commands": commands,
        }
        self.selection_path.write_text(
            json.dumps(payload, indent=2) + "\n", encoding="utf-8"
        )
        return self.selection_path

    def invoke(self, *arguments: str):
        return _invoke(
            "project",
            "retained-harness",
            "readmit",
            "--project",
            str(self.root),
            *arguments,
        )

    def test_planning_is_readonly_and_apply_requires_ack_and_host_execution(
        self,
    ) -> None:
        before_files = {
            path.relative_to(self.root).as_posix(): path.read_bytes()
            for path in self.root.rglob("*")
            if path.is_file()
        }
        with (
            mock.patch.object(readmission, "_baseline_report") as baseline_mock,
            mock.patch.object(readmission, "_parity_report") as parity_mock,
        ):
            code, planned = self.invoke("--command-selection", str(self.selection_path))
            self.assertEqual(code, 0, planned)
            plan = planned["result"]
            self.assertEqual(plan["schema"], PLAN_SCHEMA_V2)
            self.assertFalse(plan["writes"])
            self.assertFalse(plan["execution_performed"])
            baseline_mock.assert_not_called()
            parity_mock.assert_not_called()

            # Planning rejects apply-only flags.
            for extra in (
                ("--acknowledge",),
                ("--allow-host-execution",),
                ("--expected-plan-identity", plan["plan_identity"]),
            ):
                with self.subTest(extra=extra):
                    c, r = self.invoke(
                        "--command-selection", str(self.selection_path), *extra
                    )
                    self.assertEqual(c, 2, r)
                    self.assertEqual(
                        r["error"]["code"], "retained_harness.apply_flag_required"
                    )

            # Apply without --acknowledge refuses before execution.
            c, r = self.invoke(
                "--command-selection",
                str(self.selection_path),
                "--apply",
                "--allow-host-execution",
                "--expected-plan-identity",
                plan["plan_identity"],
            )
            self.assertEqual(c, 2, r)
            self.assertEqual(
                r["error"]["code"], "retained_harness.acknowledgement_required"
            )

            # Apply without --allow-host-execution refuses before execution.
            c, r = self.invoke(
                "--command-selection",
                str(self.selection_path),
                "--apply",
                "--acknowledge",
                "--expected-plan-identity",
                plan["plan_identity"],
            )
            self.assertEqual(c, 2, r)
            self.assertEqual(
                r["error"]["code"], "retained_harness.host_execution_required"
            )
            baseline_mock.assert_not_called()
            parity_mock.assert_not_called()

        after_files = {
            path.relative_to(self.root).as_posix(): path.read_bytes()
            for path in self.root.rglob("*")
            if path.is_file()
        }
        self.assertEqual(after_files, before_files)
        self.assertFalse((self.source / "setup.invoked").exists())

    def test_stale_plan_refuses_every_bound_input_drift_before_execution(
        self,
    ) -> None:
        def mutate_selection() -> None:
            self._write_selection(
                [
                    {
                        "id": "build",
                        "command": "make -f Makefile build-all",
                        "cwd": ".",
                        "evidence": "Makefile",
                    },
                    {
                        "id": "run",
                        "command": "make -f Makefile run",
                        "cwd": ".",
                        "evidence": "Makefile",
                    },
                ]
            )

        def mutate_makefile() -> None:
            mf = self.source / "Makefile"
            mf.write_text(
                mf.read_text(encoding="utf-8") + "# changed supporting file\n",
                encoding="utf-8",
            )

        def mutate_source() -> None:
            app = self.source / "app.py"
            app.write_text("print('app-v2')\n", encoding="utf-8")

        def mutate_lift_shift() -> None:
            ls = self.root / "litai" / readmission.LIFT_SHIFT
            ls.write_text(ls.read_text(encoding="utf-8") + "\n", encoding="utf-8")

        def mutate_retained_layout() -> None:
            (self.root / "litai" / RETAINED_LAYOUT_PATH).write_text(
                "{}", encoding="utf-8"
            )

        def mutate_lock() -> None:
            lock = (
                self.root
                / "litai/components/legacy-project-wrapper/component.lock.json"
            )
            lock.write_text(lock.read_text(encoding="utf-8") + "\n", encoding="utf-8")

        def mutate_policy() -> None:
            manifest = self.root / "litai" / "literate.project.json"
            data = json.loads(manifest.read_text(encoding="utf-8"))
            data["test_receipt_policy"]["minimum_test_count"] = 2
            manifest.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

        scenarios = (
            ("selection-file", mutate_selection, (), "retained_harness.plan_stale"),
            ("supporting-makefile", mutate_makefile, (), "retained_harness.plan_stale"),
            ("source-bytes", mutate_source, (), "retained_harness.plan_stale"),
            ("lift-shift-layout", mutate_lift_shift, (), "retained_harness.plan_stale"),
            (
                "declared-retained-layout",
                mutate_retained_layout,
                (),
                "retained_harness.lift_shift_invalid",
            ),
            ("component-lock", mutate_lock, (), "retained_harness.plan_stale"),
            ("receipt-policy", mutate_policy, (), "retained_harness.plan_stale"),
            (
                "worker-timeout",
                lambda: None,
                ("--timeout-seconds", "900"),
                "retained_harness.plan_stale",
            ),
        )
        for label, mutator, extra_args, expected_code in scenarios:
            with self.subTest(axis=label):
                # Reset project copy per subtest.
                shutil.rmtree(self.root)
                shutil.copytree(self.template, self.root, symlinks=True)
                self._write_selection(
                    [
                        {
                            "id": "build",
                            "command": "make -f Makefile build-all",
                            "cwd": ".",
                            "evidence": "Makefile",
                        }
                    ]
                )
                code, planned = self.invoke(
                    "--command-selection", str(self.selection_path)
                )
                self.assertEqual(code, 0, planned)
                plan_id = planned["result"]["plan_identity"]
                mutator()
                with mock.patch.object(
                    readmission, "_baseline_report"
                ) as baseline_mock:
                    code, result = self.invoke(
                        "--command-selection",
                        str(self.selection_path),
                        "--apply",
                        "--acknowledge",
                        "--allow-host-execution",
                        "--expected-plan-identity",
                        plan_id,
                        *extra_args,
                    )
                    self.assertEqual(code, 2, result)
                    self.assertEqual(result["error"]["code"], expected_code)
                    baseline_mock.assert_not_called()

    def test_mismatched_and_ambiguous_owners_refuse(self) -> None:
        self._write_selection(
            [
                {
                    "id": "build",
                    "command": "make -f Makefile build-all",
                    "cwd": ".",
                    "evidence": "Makefile",
                }
            ],
            owner="components/wrong-owner",
        )
        code, result = self.invoke("--command-selection", str(self.selection_path))
        self.assertEqual(code, 2, result)
        self.assertEqual(result["error"]["code"], "retained_harness.owner_invalid")

        # Simulated multi-component installation refuses ambiguous wrapper owner.
        mono_dir = self.root / "litai/.literate/monorepo-components"
        mono_dir.mkdir(parents=True, exist_ok=True)
        (mono_dir / "installation.json").write_text("{}", encoding="utf-8")
        self._write_selection(
            [
                {
                    "id": "build",
                    "command": "make -f Makefile build-all",
                    "cwd": ".",
                    "evidence": "Makefile",
                }
            ],
            owner="components/legacy-project-wrapper",
        )
        with mock.patch(
            "literate_ai.adapters.monorepo_components.check_installed_monorepo_components",
            return_value={"components": ["alpha", "beta"]},
        ):
            code, result = self.invoke("--command-selection", str(self.selection_path))
        self.assertEqual(code, 2, result)
        self.assertEqual(result["error"]["code"], "retained_harness.owner_ambiguous")

    def test_failed_execution_preserves_source_and_all_prior_evidence(self) -> None:
        self._write_selection(
            [
                {
                    "id": "build",
                    "command": "make -f Makefile build-fail",
                    "cwd": ".",
                    "evidence": "Makefile",
                }
            ]
        )
        code, planned = self.invoke("--command-selection", str(self.selection_path))
        self.assertEqual(code, 0, planned)
        plan = planned["result"]
        before = {
            path.relative_to(self.root).as_posix(): path.read_bytes()
            for path in self.root.rglob("*")
            if path.is_file()
            and not path.relative_to(self.root)
            .as_posix()
            .startswith("litai/.litai-locks/")
        }
        code, result = self.invoke(
            "--command-selection",
            str(self.selection_path),
            "--apply",
            "--acknowledge",
            "--allow-host-execution",
            "--expected-plan-identity",
            plan["plan_identity"],
        )
        self.assertEqual(code, 2, result)
        after = {
            path.relative_to(self.root).as_posix(): path.read_bytes()
            for path in self.root.rglob("*")
            if path.is_file()
            and not path.relative_to(self.root)
            .as_posix()
            .startswith("litai/.litai-locks/")
        }
        self.assertEqual(after, before)
        self.assertFalse((self.source / "setup.invoked").exists())
        history_dir = self.root / "litai" / readmission.HISTORY
        self.assertFalse(history_dir.exists() and any(history_dir.rglob("*")))

    def test_interrupted_publication_preserves_concurrent_and_foreign_bytes(
        self,
    ) -> None:
        code, planned = self.invoke("--command-selection", str(self.selection_path))
        self.assertEqual(code, 0, planned)
        plan = planned["result"]
        inventory_before = (self.root / "litai" / readmission.INVENTORY).read_bytes()
        wrapper_path = self.root / "litai" / "litai.harness.mk"
        concurrent_bytes = b"# concurrent operator edit must survive rollback\n"
        foreign_marker = b"foreign-node-bytes"

        from literate_ai.adapters import component_lock_commands

        def sabotage_during_lock(_args):
            # Simulate concurrent modification of one published file AND a foreign
            # file placed inside the prior-evidence history directory, then fail.
            wrapper_path.write_bytes(concurrent_bytes)
            evidence_dirs = list(
                (self.root / "litai" / readmission.HISTORY).glob("*.evidence")
            )
            self.assertEqual(len(evidence_dirs), 1)
            (evidence_dirs[0] / "foreign.txt").write_bytes(foreign_marker)
            return {"error": "injected failure"}, 1

        with mock.patch.object(
            component_lock_commands,
            "_component_locks_from_args",
            side_effect=sabotage_during_lock,
        ):
            code, result = self.invoke(
                "--command-selection",
                str(self.selection_path),
                "--apply",
                "--acknowledge",
                "--allow-host-execution",
                "--expected-plan-identity",
                plan["plan_identity"],
            )
        self.assertEqual(code, 2, result)
        self.assertEqual(
            result["error"]["code"], "retained_harness.recovery_incomplete"
        )
        self.assertIn("litai.harness.mk", result["error"]["message"])
        self.assertIn("foreign.txt", result["error"]["message"])
        # Still-owned inventory was cleanly rolled back.
        self.assertEqual(
            (self.root / "litai" / readmission.INVENTORY).read_bytes(),
            inventory_before,
        )
        # Concurrent edit and foreign node were preserved verbatim.
        self.assertEqual(wrapper_path.read_bytes(), concurrent_bytes)
        evidence_dirs = list(
            (self.root / "litai" / readmission.HISTORY).glob("*.evidence")
        )
        self.assertEqual(len(evidence_dirs), 1)
        self.assertEqual(
            (evidence_dirs[0] / "foreign.txt").read_bytes(), foreign_marker
        )


if __name__ == "__main__":
    unittest.main()
