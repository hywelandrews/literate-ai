"""End-to-end tests for ADR 0070 reviewed retained command renewal after adoption."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from literate_ai.adapters import retained_harness_readmission as readmission
from literate_ai.adapters.retained_command_renewal import (
    COMMAND_SELECTION_SCHEMA,
    PLAN_SCHEMA_V1,
    PLAN_SCHEMA_V2,
)
from literate_ai.adapters.retained_harness_receipts import (
    retained_harness_receipt_policy,
)
from literate_ai.projects import load_project
from tests.support.fixtures_test_retained_harness_receipts import (
    _adapter,
    _invoke,
    _selectors,
)


def _write_native_make_app(root: Path) -> bool:
    """Create a Make fixture with help default, build-all, test, run, and setup.

    Uses a real C compiler when present on PATH; otherwise builds an executable
    POSIX shell artifact so behavior verification runs on every host.
    """

    root.mkdir(parents=True, exist_ok=True)
    cc = shutil.which("cc") or shutil.which("gcc")
    if cc is not None:
        (root / "main.c").write_text(
            "#include <stdio.h>\n"
            'int main(void) { puts("native-binary-ok"); return 0; }\n',
            encoding="utf-8",
        )
        build_recipe = [
            "\tmkdir -p build",
            f"\t{cc} -o build/app main.c",
        ]
    else:
        (root / "main.sh").write_text(
            "#!/bin/sh\necho native-binary-ok\n", encoding="utf-8"
        )
        build_recipe = [
            "\tmkdir -p build",
            "\tcp main.sh build/app",
            "\tchmod +x build/app",
        ]
    (root / "Makefile").write_text(
        "\n".join(
            [
                ".PHONY: help build-all test test-alt run setup",
                "help:",
                "\t@printf 'Usage: make <target>\\n'",
                "\t@printf '  build-all  compile the native executable\\n'",
                "build-all:",
                *build_recipe,
                "test:",
                "\t@printf 'Ran 2 tests\\nOK\\n'",
                "test-alt:",
                "\t@printf 'Ran 3 tests\\nOK\\n'",
                "run:",
                "\t@./build/app",
                "setup:",
                "\t@printf 'setup-must-never-run\\n' > setup.invoked",
                "\t@exit 99",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    return cc is not None


class RetainedCommandRenewalE2ETests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.root = self.base / "app"
        self.used_c_compiler = _write_native_make_app(self.root)
        _adapter().initialize(
            self.root,
            flavor_selectors=_selectors(self.root),
            source_intelligence_provider="none",
            convert=True,
            run_baseline=True,
        )
        self.source = (
            self.root / "litai/components/legacy-project-wrapper/implementation"
        )

    def _run_and_commit_receipt(self, label: str) -> dict[str, object]:
        candidate = self.base / f"candidate-{label}.json"
        evidence = self.base / f"evidence-{label}"
        code, ran = _invoke(
            "project",
            "test-receipt",
            "run-retained",
            str(candidate),
            "--project",
            str(self.root),
            "--evidence",
            str(evidence),
            "--worker-id",
            "local",
        )
        self.assertEqual(code, 0, ran)
        code, updated = _invoke(
            "project",
            "test-receipt",
            "update",
            str(candidate),
            "--project",
            str(self.root),
        )
        self.assertEqual(code, 0, updated)
        return updated["result"]

    def test_renewal_invalidates_prior_receipt_preserves_bytes_and_requalifies(
        self,
    ) -> None:
        # 1. Confirm initial adoption detected help-default and admitted only `test`.
        initial_inventory = json.loads(
            (self.root / "litai" / readmission.INVENTORY).read_bytes()
        )
        self.assertNotIn("build", initial_inventory["commands"])
        self.assertIn("test", initial_inventory["commands"])
        self.assertFalse((self.source / "setup.invoked").exists())

        # Earn a genuine passing retained test receipt before renewal.
        self._run_and_commit_receipt("before")
        code, req_before = _invoke(
            "project", "test-receipt", "require-current", "--project", str(self.root)
        )
        self.assertEqual(code, 0, req_before)
        code, status_before = _invoke("status", "--project", str(self.root))
        self.assertEqual(code, 0, status_before)
        self.assertEqual(
            status_before["result"]["project"]["test_receipt"]["state"], "current"
        )
        receipt_rel = load_project(self.root).definition.test_receipt
        assert receipt_rel is not None
        receipt_path = self.root / receipt_rel
        prior_receipt_bytes = receipt_path.read_bytes()
        conversion_before = (
            self.root / "litai" / readmission.CONVERSION_AUTHORITY_FILE
        ).read_bytes()
        lift_shift_before = (self.root / "litai" / readmission.LIFT_SHIFT).read_bytes()
        source_before = {
            path.relative_to(self.source).as_posix(): path.read_bytes()
            for path in self.source.rglob("*")
            if path.is_file()
        }

        # 2. Plan v2 renewal selecting explicit compiling `build` and `run`.
        selection_file = self.base / "renew-build-run.json"
        selection_file.write_text(
            json.dumps(
                {
                    "schema": COMMAND_SELECTION_SCHEMA,
                    "owner": "components/legacy-project-wrapper",
                    "commands": [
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
                    ],
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        code, planned = _invoke(
            "project",
            "retained-harness",
            "readmit",
            "--project",
            str(self.root),
            "--command-selection",
            str(selection_file),
        )
        self.assertEqual(code, 0, planned)
        plan = planned["result"]
        self.assertEqual(plan["schema"], PLAN_SCHEMA_V2)
        self.assertTrue(plan["commands_changed"])
        self.assertTrue(plan["changes_required"])
        renewal = plan["command_renewal"]
        self.assertIn(
            "build-system.make.help-default",
            {item["detector_id"] for item in renewal["detected_findings"]},
        )
        self.assertTrue(
            all(
                item["compilation_coverage"] == "unknown"
                for item in renewal["detected_commands"]
            )
        )
        self.assertEqual(
            [item["id"] for item in renewal["replaced_phases"]], ["build", "run"]
        )
        self.assertEqual([item["id"] for item in renewal["retained_phases"]], ["test"])
        prior_info = renewal["prior_evidence_invalidated"]
        self.assertTrue(prior_info["will_cease_to_be_current"])
        self.assertEqual(prior_info["prior_test_receipt"]["state_before"], "current")
        self.assertTrue(prior_info["prior_test_receipt"]["will_become_stale"])
        self.assertFalse(prior_info["conversion_stage_advanced"])
        self.assertFalse(prior_info["semantic_acceptance_granted"])
        self.assertFalse((self.source / "setup.invoked").exists())

        # 3. Apply v2 renewal with explicit acknowledgement and host execution auth.
        code, applied = _invoke(
            "project",
            "retained-harness",
            "readmit",
            "--project",
            str(self.root),
            "--command-selection",
            str(selection_file),
            "--apply",
            "--acknowledge",
            "--allow-host-execution",
            "--expected-plan-identity",
            plan["plan_identity"],
        )
        self.assertEqual(code, 0, applied)
        result = applied["result"]
        self.assertTrue(result["applied"])

        # Reopen persisted v2 history record and verify complete read-back.
        reopened = readmission.load_retained_harness_readmission_record(
            self.root / result["history"]
        )
        self.assertEqual(reopened["schema"], PLAN_SCHEMA_V2)
        self.assertEqual(reopened["plan_identity"], plan["plan_identity"])

        # Verify updated inventory, policy, wrapper, and preserved source/history.
        renewed_inventory = json.loads(
            (self.root / "litai" / readmission.INVENTORY).read_bytes()
        )
        self.assertEqual(
            renewed_inventory["commands"]["build"]["command"],
            "make -f Makefile build-all",
        )
        self.assertEqual(
            renewed_inventory["commands"]["test"]["command"],
            "make -f Makefile test",
        )
        self.assertEqual(
            renewed_inventory["commands"]["run"]["command"],
            "make -f Makefile run",
        )
        self.assertEqual(
            load_project(self.root).definition.test_receipt_policy,
            retained_harness_receipt_policy(renewed_inventory),
        )
        wrapper_text = (self.root / "litai" / "litai.harness.mk").read_text(
            encoding="utf-8"
        )
        self.assertIn("make -f Makefile build-all", wrapper_text)
        self.assertIn("make -f Makefile test", wrapper_text)
        self.assertIn("make -f Makefile run", wrapper_text)

        # Verify the renewed build and run targets actually compile & run the executable
        # in a disposable copy without touching authored source or invoking setup.
        with tempfile.TemporaryDirectory() as run_tmp:
            disposable = Path(run_tmp) / "copy"
            shutil.copytree(self.source, disposable)
            build_proc = subprocess.run(
                [
                    "make",
                    "-f",
                    str(self.root / "litai" / "litai.harness.mk"),
                    "build",
                    f"LITAI_LEGACY={disposable}",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(build_proc.returncode, 0, build_proc.stderr)
            self.assertTrue(
                (disposable / "build/app").is_file()
                or (os.name == "nt" and (disposable / "build/app.exe").is_file())
            )
            run_proc = subprocess.run(
                [
                    "make",
                    "-f",
                    str(self.root / "litai" / "litai.harness.mk"),
                    "run",
                    f"LITAI_LEGACY={disposable}",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(run_proc.returncode, 0, run_proc.stderr)
            self.assertIn("native-binary-ok", run_proc.stdout)
            self.assertFalse((disposable / "setup.invoked").exists())

        # Original source, conversion authority, lift-shift, and prior receipt bytes
        # remain untouched.
        source_after = {
            path.relative_to(self.source).as_posix(): path.read_bytes()
            for path in self.source.rglob("*")
            if path.is_file()
        }
        self.assertEqual(source_after, source_before)
        self.assertEqual(
            (self.root / "litai" / readmission.CONVERSION_AUTHORITY_FILE).read_bytes(),
            conversion_before,
        )
        self.assertEqual(
            (self.root / "litai" / readmission.LIFT_SHIFT).read_bytes(),
            lift_shift_before,
        )
        self.assertEqual(receipt_path.read_bytes(), prior_receipt_bytes)

        # Prior receipt is now stale and rejected by require-current.
        code, status_after = _invoke("status", "--project", str(self.root))
        self.assertEqual(code, 0, status_after)
        self.assertEqual(
            status_after["result"]["project"]["test_receipt"]["state"], "stale"
        )
        code, _required = _invoke(
            "project", "test-receipt", "require-current", "--project", str(self.root)
        )
        self.assertNotEqual(code, 0)

        # 4. Earn a fresh passing retained receipt bound to the renewed commands.
        self._run_and_commit_receipt("after-build-run")
        code, req_fresh = _invoke(
            "project", "test-receipt", "require-current", "--project", str(self.root)
        )
        self.assertEqual(code, 0, req_fresh)
        code, status_fresh = _invoke("status", "--project", str(self.root))
        self.assertEqual(code, 0, status_fresh)
        self.assertEqual(
            status_fresh["result"]["project"]["test_receipt"]["state"], "current"
        )
        mid_receipt_bytes = receipt_path.read_bytes()
        self.assertNotEqual(mid_receipt_bytes, prior_receipt_bytes)

        # 5. Renew `test` via --renew-command while retaining `build` and `run`.
        code, planned_test = _invoke(
            "project",
            "retained-harness",
            "readmit",
            "--project",
            str(self.root),
            "--renew-command",
            "test=make -f Makefile test-alt",
        )
        self.assertEqual(code, 0, planned_test)
        test_plan = planned_test["result"]
        self.assertEqual(
            [item["id"] for item in test_plan["command_renewal"]["retained_phases"]],
            ["build", "run"],
        )
        self.assertEqual(
            [item["id"] for item in test_plan["command_renewal"]["replaced_phases"]],
            ["test"],
        )
        code, applied_test = _invoke(
            "project",
            "retained-harness",
            "readmit",
            "--project",
            str(self.root),
            "--renew-command",
            "test=make -f Makefile test-alt",
            "--apply",
            "--acknowledge",
            "--allow-host-execution",
            "--expected-plan-identity",
            test_plan["plan_identity"],
        )
        self.assertEqual(code, 0, applied_test)
        self.assertTrue(applied_test["result"]["applied"])
        # Previous receipt bytes preserved verbatim, now stale again.
        self.assertEqual(receipt_path.read_bytes(), mid_receipt_bytes)
        code, status_stale2 = _invoke("status", "--project", str(self.root))
        self.assertEqual(code, 0, status_stale2)
        self.assertEqual(
            status_stale2["result"]["project"]["test_receipt"]["state"], "stale"
        )
        code, _req_stale2 = _invoke(
            "project", "test-receipt", "require-current", "--project", str(self.root)
        )
        self.assertNotEqual(code, 0)

    def test_v1_readmission_without_command_selection_preserves_v1_schema_and_identity(
        self,
    ) -> None:
        code, planned = _invoke(
            "project",
            "retained-harness",
            "readmit",
            "--project",
            str(self.root),
        )
        self.assertEqual(code, 0, planned)
        plan = planned["result"]
        self.assertEqual(plan["schema"], PLAN_SCHEMA_V1)
        self.assertNotIn("command_renewal", plan)
        self.assertEqual(
            readmission.validate_retained_harness_readmission_plan(plan), plan
        )


if __name__ == "__main__":
    unittest.main()
