"""The release inventory is derived from the head's own workflow and profile."""

from __future__ import annotations

import copy
import importlib.util
import json
import shlex
import unittest
from pathlib import Path

import yaml

from literate_ai.application.receipt_evidence_inventory import (
    E1_UNITTEST,
    E2_JUNIT,
    E3_WHEEL,
    E4_RELEASE_GATE,
    E5_COMMAND,
    UNBOUND,
    ReceiptEvidenceInventoryError,
    derive_release_inventory,
    evaluate_condition,
)

ROOT = Path(__file__).resolve().parents[2]


def _selector():
    spec = importlib.util.spec_from_file_location(
        "g56_select_ci_profile", ROOT / "scripts" / "select_ci_profile.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ReleaseInventoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflow = yaml.safe_load(
            (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        )
        cls.rows = _selector().select_matrix("push", "refs/tags/v9.9.9")["include"]
        cls.release = json.loads((ROOT / "literate.release.json").read_text())

    def derive(self, workflow=None, rows=None, *, full=True):
        return derive_release_inventory(
            workflow or self.workflow,
            self.rows if rows is None else rows,
            release_platforms=self.release["qualification"]["ci"]["platforms"],
            release_actions=self.release["qualification"]["actions"],
            full_qualification=full,
        )

    def steps(self, inventory, evidence=None):
        return [
            step
            for _, steps in inventory.cells
            for step in steps
            if evidence is None or step.evidence == evidence
        ]

    def test_every_macos_row_and_pattern_is_required(self):
        inventory = self.derive()
        include = self.workflow["jobs"]["macos-qualification"]["strategy"]["matrix"][
            "include"
        ]
        required = {
            (step.job, step.selector)
            for step in self.steps(inventory, E1_UNITTEST)
            if step.job.startswith("macos-qualification/")
        }
        expected = {
            (
                f"macos-qualification/macos-latest/{row['python']}/g{row['group']}",
                pattern,
            )
            for row in include
            if row.get("gates") != "gates-only"
            for pattern in (shlex.split(row.get("test_patterns") or "") or ["test*.py"])
        }
        self.assertEqual(required, expected)
        gate_only_jobs = {
            f"macos-qualification/macos-latest/{row['python']}/g{row['group']}"
            for row in include
            if row.get("gates") == "gates-only"
        }
        self.assertTrue(gate_only_jobs)
        e5_macos_jobs = {
            step.job
            for step in self.steps(inventory, E5_COMMAND)
            if step.job.startswith("macos-qualification/")
        }
        self.assertEqual(e5_macos_jobs, gate_only_jobs)

    def test_the_matrix_is_read_not_hardcoded(self):
        workflow = copy.deepcopy(self.workflow)
        include = workflow["jobs"]["macos-qualification"]["strategy"]["matrix"][
            "include"
        ]
        for group, pattern in ((9, "test_c*.py"), (10, "test_p*.py")):
            include.append(
                {
                    "name": f"macos-latest / Python 3.11 (group {group})",
                    "python": "3.11",
                    "group": group,
                    "gates": "tests",
                    "test_patterns": pattern,
                }
            )
        selectors = {
            (step.job, step.selector)
            for step in self.steps(self.derive(workflow), E1_UNITTEST)
        }
        self.assertIn(
            ("macos-qualification/macos-latest/3.11/g9", "test_c*.py"), selectors
        )
        self.assertIn(
            ("macos-qualification/macos-latest/3.11/g10", "test_p*.py"), selectors
        )

    def test_conformance_rows_require_every_partition_pattern(self):
        inventory = self.derive()
        for row in self.rows:
            if row["task"] != "conformance":
                continue
            job = f"checks/conformance/{row['os']}/{row['python']}/g{row['group']}"
            selectors = [
                step.selector
                for step in self.steps(inventory, E1_UNITTEST)
                if step.job == job
            ]
            expected_patterns = shlex.split(row.get("test_patterns") or "") or [
                "test*.py"
            ]
            self.assertEqual(selectors, expected_patterns)

    def test_full_wheel_and_lpt_shard_are_bindable_by_the_receipt_planner(self):
        from literate_ai.application.receipt_evidence_pipeline import plan_job

        checks = self.workflow["jobs"]["checks"]
        wheel = next(row for row in self.rows if row["task"] == "wheel-smoke")
        wheel_plan = plan_job("checks", wheel, checks, root=ROOT)
        [step] = [step for step in wheel_plan.steps if step.evidence == E3_WHEEL]
        self.assertEqual(step.ledger_step, "wheel-check")

        shard = next(row for row in self.rows if row.get("shard") == "2/4")
        shard_plan = plan_job("checks", shard, checks, root=ROOT)
        [step] = [step for step in shard_plan.steps if step.evidence == E1_UNITTEST]
        self.assertEqual(step.shard, "2/4")
        self.assertEqual(step.durations_path, ".github/ci-module-durations.json")
        self.assertEqual(step.report, "python-test-report-shard-2-of-4.json")

        macos = self.workflow["jobs"]["macos-qualification"]
        macos_shard = next(
            row
            for row in macos["strategy"]["matrix"]["include"]
            if row.get("shard") == "3/4"
        )
        macos_plan = plan_job(
            "macos-qualification",
            {"os": macos["runs-on"], **macos_shard},
            macos,
            root=ROOT,
        )
        [macos_step] = [
            step for step in macos_plan.steps if step.evidence == E1_UNITTEST
        ]
        self.assertEqual(macos_step.shard, "3/4")
        self.assertEqual(
            macos_step.durations_path, ".github/ci-macos-module-durations.json"
        )
        self.assertEqual(macos_step.report, "python-test-report-shard-3-of-4.json")

        macos_gates = next(
            row
            for row in macos["strategy"]["matrix"]["include"]
            if row.get("gates") == "gates-only"
        )
        macos_gates_plan = plan_job(
            "macos-qualification",
            {"os": macos["runs-on"], **macos_gates},
            macos,
            root=ROOT,
        )
        self.assertEqual(
            [
                step.ledger_step
                for step in macos_gates_plan.steps
                if step.evidence == E5_COMMAND
            ],
            [
                "repository-layout-check",
                "lint",
                "openspec-dependencies",
                "openspec-check",
                "documentation-check",
                "installed-e2e",
                "driver-review",
                "runner-review",
            ],
        )
        self.assertEqual(
            [
                step.ledger_step
                for step in macos_gates_plan.steps
                if step.evidence == E3_WHEEL
            ],
            ["wheel-check"],
        )

    def test_wheel_checks_belong_to_the_jobs_whose_conditions_select_them(self):
        owners = sorted(step.job for step in self.steps(self.derive(), E3_WHEEL))
        expected = sorted(
            [
                f"checks/wheel-smoke/{row['os']}/{row['python']}/g{row['group']}"
                for row in self.rows
                if row["task"] == "wheel-smoke"
            ]
            + [
                f"checks/windows-gates/{row['os']}/{row['python']}/g{row['group']}"
                for row in self.rows
                if row["task"] == "windows-gates"
            ]
            + [
                f"macos-qualification/macos-latest/{row['python']}/g{row['group']}"
                for row in self.workflow["jobs"]["macos-qualification"]["strategy"][
                    "matrix"
                ]["include"]
                if row.get("gates") != "tests"
            ]
        )
        self.assertEqual(owners, expected)
        self.assertFalse(any("windows-tests" in owner for owner in owners))

    def test_release_gate_action_is_required_per_platform(self):
        gates = self.steps(self.derive(), E4_RELEASE_GATE)
        self.assertEqual(
            {step.job for step in gates},
            {
                f"release-action/release-gate/{platform}"
                for platform in ("linux", "macos", "windows")
            },
        )
        windows = next(step for step in gates if step.job.endswith("/windows"))
        self.assertEqual(windows.selector, "python scripts/windows_release_gate.py")

    def test_steps_without_structured_evidence_are_explicit_and_incomplete(self):
        inventory = self.derive()
        self.assertFalse(inventory.complete)
        unbound = {(step.job.split("/")[1], step.step) for step in inventory.unbound}
        # Setup facts stay explicitly unbound here; the reviewed exact-step
        # registry binds them as step conclusions in the pipeline.
        self.assertIn(
            ("cpp-native", "Preflight exact Bazel and Conan versions"), unbound
        )
        # An unwrapped unittest step stays unbound until the workflow wraps it
        # in scripts/litai_step.py; once wrapped, the inventory classifies it as
        # typed command evidence rather than unbound.
        self.assertIn(
            (
                "sample-composition",
                "Verify recipe composition and the guarded C++ adapter",
            ),
            unbound,
        )
        wrapped_workflow = copy.deepcopy(self.workflow)
        for step in wrapped_workflow["jobs"]["checks"]["steps"]:
            if (
                step.get("name")
                == "Verify recipe composition and the guarded C++ adapter"
            ):
                step["run"] = (
                    "python scripts/litai_step.py --name recipe-composition -- "
                    "python -m unittest"
                )
        wrapped_inventory = self.derive(workflow=wrapped_workflow)
        wrapped_unbound = {
            (step.job.split("/")[1], step.step) for step in wrapped_inventory.unbound
        }
        self.assertNotIn(
            (
                "sample-composition",
                "Verify recipe composition and the guarded C++ adapter",
            ),
            wrapped_unbound,
        )
        self.assertTrue(
            all(step.evidence == UNBOUND for step in inventory.unbound),
        )

    def test_omitting_a_selected_row_removes_exactly_its_requirements(self):
        full = self.steps(self.derive())
        dropped = next(row for row in self.rows if row["task"] == "windows-tests")
        rows = [row for row in self.rows if row is not dropped]
        partial = self.steps(self.derive(rows=rows))
        job = (
            "/".join(("checks/windows-tests", dropped["os"], dropped["python"]))
            + f"/g{dropped['group']}"
        )
        self.assertTrue(any(step.job == job for step in full))
        self.assertFalse(any(step.job == job for step in partial))

    def _checks_step(self, workflow, name):
        return next(
            step
            for step in workflow["jobs"]["checks"]["steps"]
            if step.get("name") == name
        )

    def test_a_display_name_cannot_weaken_a_step(self):
        workflow = copy.deepcopy(self.workflow)
        step = self._checks_step(
            workflow, "Qualify static and shared Bazel/Conan consumers"
        )
        step["name"] = "Install required tests"
        renamed = {
            (item.job, item.evidence, item.selector)
            for item in self.steps(self.derive(workflow))
            if item.step == "Install required tests"
        }
        self.assertTrue(renamed)
        self.assertTrue(all(evidence == E2_JUNIT for _, evidence, _ in renamed))
        # A provisioning-looking name on an unreviewed command stays unbound.
        step = self._checks_step(workflow, "Install the framework")
        step["run"] = "python scripts/anything_at_all.py"
        unbound = [
            item
            for item in self.derive(workflow).unbound
            if item.step == "Install the framework"
        ]
        self.assertTrue(unbound)

    def test_unknown_actions_are_unbound_not_omitted(self):
        workflow = copy.deepcopy(self.workflow)
        steps = workflow["jobs"]["checks"]["steps"]
        steps.insert(
            0,
            {
                "name": "Native acceptance",
                "uses": "vendor/native-acceptance@" + "a" * 40,
            },
        )
        inventory = self.derive(workflow)
        self.assertFalse(inventory.complete)
        self.assertTrue(
            any(
                item.step == "Native acceptance"
                and "unreviewed action" in item.selector
                for item in inventory.unbound
            )
        )

    def test_missing_required_job_or_platform_coverage_refuses(self):
        workflow = copy.deepcopy(self.workflow)
        del workflow["jobs"]["macos-qualification"]
        with self.assertRaises(ReceiptEvidenceInventoryError) as caught:
            self.derive(workflow)
        self.assertEqual(caught.exception.code, "inventory.required_job_missing")
        rows = [row for row in self.rows if not str(row["os"]).startswith("windows")]
        with self.assertRaises(ReceiptEvidenceInventoryError) as caught:
            self.derive(rows=rows)
        self.assertEqual(caught.exception.code, "inventory.platform_uncovered")

    def test_conditions_are_evaluated_exactly_or_refused(self):
        context = {
            "matrix.task": "conformance",
            "matrix.gates": "tests",
            "needs.profile.outputs.full_qualification": "true",
        }
        self.assertTrue(evaluate_condition("matrix.task == 'conformance'", context))
        self.assertFalse(
            evaluate_condition(
                "matrix.task == 'conformance' && matrix.gates != 'tests'", context
            )
        )
        self.assertFalse(
            evaluate_condition(
                "matrix.task == 'labs' && (steps.x.outputs.y == 'true')", context
            )
        )
        self.assertFalse(
            evaluate_condition("matrix.task == 'conformance' && (failure())", context)
        )
        self.assertTrue(
            evaluate_condition(
                "always() && (matrix.task == 'conformance' || matrix.task == 'labs')",
                context,
            )
        )
        self.assertTrue(
            evaluate_condition(
                "${{ !cancelled() && !(matrix.task == 'labs') }}", context
            )
        )
        self.assertFalse(
            evaluate_condition(
                "success() && matrix.task == 'conformance' "
                "&& github.event_name == 'push' "
                "&& github.ref == 'refs/heads/main' "
                "&& needs.profile.outputs.full_qualification != 'true' "
                "&& hashFiles('_build/cache/test-pins/pins.json') != ''",
                context,
            )
        )
        self.assertFalse(
            evaluate_condition(
                "hashFiles('_build/cache/test-pins/pins.json') != '' "
                "&& matrix.task == 'labs'",
                context,
            )
        )
        self.assertTrue(
            evaluate_condition(
                "matrix.task == 'conformance' || hashFiles('a', 'b') != ''",
                context,
            )
        )
        for expression in (
            "contains(matrix.task, 'x')",
            "matrix.task == 'labs' && contains(matrix.task, 'x')",
            "steps.x.outputs.y == 'true'",
            "!steps.x.outputs.y",
            "matrix.task == 'conformance' "
            "&& hashFiles('_build/cache/test-pins/pins.json') != ''",
            "hashFiles('_build/cache/test-pins/pins.json') != ''",
            "hashFiles()",
            "hashFiles('a',)",
            "always('x')",
            "matrix.task === 'x'",
            "",
            "matrix.task ==",
            "(matrix.task == 'conformance'",
        ):
            with self.subTest(expression=expression):
                with self.assertRaises(ReceiptEvidenceInventoryError):
                    evaluate_condition(expression, context)

    def test_tier3_inventory_skips_pr_only_pin_and_verdict_caches(
        self,
    ) -> None:
        inventory = self.derive()
        # PR-only pin-cache save/restore and Tier-2 patch-id verdict steps must
        # never enter the Tier-3 full-qualification inventory.
        step_names = {item.step for item in self.steps(inventory)}
        self.assertFalse(
            any("patch-id verdict" in name for name in step_names),
            f"PR-only verdict step leaked into Tier-3 inventory: {step_names}",
        )
        self.assertFalse(
            any("test pin cache" in name for name in step_names),
            f"PR-only pin-cache step leaked into Tier-3 inventory: {step_names}",
        )
        # All cache actions (including Cargo, Mix/Hex, Mermaid, restore/save)
        # classify cleanly as SUPPORT rather than UNBOUND.
        unbound_names = {item.step for item in inventory.unbound}
        self.assertFalse(
            any("cache" in name.lower() for name in unbound_names),
            f"Cache step was classified unbound: {unbound_names}",
        )


if __name__ == "__main__":
    unittest.main()
