"""CI policy and fail-closed impact-gating tests for .github/ci-test-tiers.json."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

from literate_ai.test_impact import (
    DEFAULT_TEST_TIER_MANIFEST_RELPATH,
    SHARED_CORE_ESCALATION_FILES,
    TEST_TIER_MANIFEST_SCHEMA,
    load_test_tier_manifest,
    select_heavyweight_test_exclusions,
)

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import select_ci_profile as selector  # noqa: E402


class TestTierManifestPolicyTests(unittest.TestCase):
    def test_manifest_is_valid_and_every_module_exists_on_disk(self) -> None:
        manifest = load_test_tier_manifest(ROOT)
        self.assertEqual(manifest["schema"], TEST_TIER_MANIFEST_SCHEMA)
        entries = manifest["heavyweight_impact_gated"]
        self.assertGreaterEqual(len(entries), 50)
        total_3p_minutes = 0.0
        for row in entries:
            module = row["module"]
            rel_path = row["path"]
            self.assertEqual(module, rel_path.removesuffix(".py").replace("/", "."))
            self.assertTrue(
                (ROOT / rel_path).is_file(),
                f"manifest references missing test module {rel_path}",
            )
            self.assertGreaterEqual(float(row["baseline_3p_minutes"]), 5.0)
            total_3p_minutes += float(row["baseline_3p_minutes"])
        # Substantial 3-platform CPU savings (>600 CPU-min) for routine PRs.
        self.assertGreater(total_3p_minutes, 600.0)
        self.assertIn(DEFAULT_TEST_TIER_MANIFEST_RELPATH, SHARED_CORE_ESCALATION_FILES)

    def test_touching_source_selects_impacted_heavyweight_module(self) -> None:
        selection = select_heavyweight_test_exclusions(
            ROOT,
            ["src/literate_ai/adapters/retained_relocation.py"],
            full_matrix=False,
            tier_override="impact",
        )
        self.assertEqual(selection.tier_mode, "impact")
        self.assertFalse(selection.escalated)
        self.assertIn(
            "tests.critical.test_retained_relocation",
            selection.included_heavyweight,
        )
        self.assertNotIn(
            "tests.critical.test_retained_relocation",
            selection.excluded_heavyweight,
        )
        self.assertGreater(len(selection.excluded_heavyweight), 0)

        broad = select_heavyweight_test_exclusions(
            ROOT,
            ["src/literate_ai/adapters/lifecycle/standard_mix.py"],
            full_matrix=False,
            tier_override="impact",
        )
        self.assertEqual(broad.tier_mode, "full")
        self.assertTrue(broad.escalated)
        self.assertEqual(broad.excluded_heavyweight, ())

    def test_unrelated_focused_change_excludes_unimpacted_heavyweight_modules(
        self,
    ) -> None:
        selection = select_heavyweight_test_exclusions(
            ROOT,
            ["tests/smoke/test_cli_help.py"],
            full_matrix=False,
            tier_override="impact",
        )
        self.assertEqual(selection.tier_mode, "impact")
        self.assertFalse(selection.escalated)
        self.assertEqual(selection.included_heavyweight, ())
        self.assertEqual(selection.excluded_heavyweight, selection.heavyweight_modules)

    def test_shared_core_or_manifest_edit_fails_closed_to_full_matrix(self) -> None:
        for path in (
            DEFAULT_TEST_TIER_MANIFEST_RELPATH,
            "src/literate_ai/test_impact.py",
            "src/literate_ai/contracts/identity.py",
        ):
            with self.subTest(path=path):
                selection = select_heavyweight_test_exclusions(
                    ROOT,
                    [path],
                    full_matrix=False,
                    tier_override="impact",
                )
                self.assertEqual(selection.tier_mode, "full")
                self.assertTrue(selection.escalated)
                self.assertEqual(selection.excluded_heavyweight, ())
                self.assertEqual(
                    selection.included_heavyweight, selection.heavyweight_modules
                )

    def test_full_matrix_and_override_flags_run_all_modules(self) -> None:
        full_sel = select_heavyweight_test_exclusions(
            ROOT,
            ["tests/smoke/test_cli_help.py"],
            full_matrix=True,
        )
        self.assertEqual(full_sel.tier_mode, "full")
        self.assertEqual(full_sel.excluded_heavyweight, ())

        override_sel = select_heavyweight_test_exclusions(
            ROOT,
            ["tests/smoke/test_cli_help.py"],
            full_matrix=False,
            tier_override="full",
        )
        self.assertEqual(override_sel.tier_mode, "full")
        self.assertEqual(override_sel.excluded_heavyweight, ())

        with patch.dict(os.environ, {"LITAI_TEST_TIER": "full"}, clear=False):
            env_sel = select_heavyweight_test_exclusions(
                ROOT,
                ["tests/smoke/test_cli_help.py"],
                full_matrix=False,
            )
            self.assertEqual(env_sel.tier_mode, "full")
            self.assertEqual(env_sel.excluded_heavyweight, ())

    def test_select_ci_profile_combines_pack_and_heavyweight_exclusions_on_pr(
        self,
    ) -> None:
        pr_excluded = selector.excluded_test_modules_for_run(
            ["rust"],
            repo_root=ROOT,
            include_heavyweight_tiers=True,
            event="pull_request",
            full_qualification=False,
            changed_paths=["tests/smoke/test_cli_help.py"],
        )
        self.assertIn("tests.critical.test_retained_relocation", pr_excluded)

        # Touching retained_relocation keeps it out of PR exclusions.
        touching_excluded = selector.excluded_test_modules_for_run(
            [],
            repo_root=ROOT,
            include_heavyweight_tiers=True,
            event="pull_request",
            full_qualification=False,
            changed_paths=["src/literate_ai/adapters/retained_relocation.py"],
        )
        self.assertNotIn("tests.critical.test_retained_relocation", touching_excluded)

        # Nightly schedule, push to main, and release/* never exclude heavyweight.
        for event, full_qual in (
            ("schedule", True),
            ("push", False),
            ("pull_request", True),
        ):
            with self.subTest(event=event, full_qual=full_qual):
                excluded = selector.excluded_test_modules_for_run(
                    [],
                    repo_root=ROOT,
                    include_heavyweight_tiers=True,
                    event=event,
                    full_qualification=full_qual,
                    changed_paths=["tests/smoke/test_cli_help.py"],
                )
                self.assertEqual(excluded, ())

    def test_ci_workflow_runs_nightly_full_matrix_and_wires_heavyweight_tiers(
        self,
    ) -> None:
        workflow_text = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        workflow = yaml.safe_load(workflow_text)
        triggers = workflow.get("on") or workflow.get(True)
        schedules = triggers["schedule"]
        crons = [item["cron"] for item in schedules]
        # Nightly full-matrix schedule (day-of-week is '*').
        self.assertTrue(
            any(cron.strip().endswith(" * * *") for cron in crons),
            f"expected nightly schedule cron in {crons}",
        )
        self.assertIn("--include-heavyweight-tiers", workflow_text)
        # Nightly schedule classifies as Tier 3 full qualification.
        nightly_profile = selector.classify_profile("schedule", "refs/heads/main", None)
        self.assertTrue(nightly_profile["full_qualification"])
        self.assertEqual(nightly_profile["tier"], "tier-3")

    def test_cli_write_exclude_modules_respects_tier_override(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "exclude.txt"
            rc = selector._main(
                [
                    "--write-exclude-modules",
                    str(out),
                    "--include-heavyweight-tiers",
                    "--tier-override",
                    "full",
                ]
            )
            self.assertEqual(rc, 0)
            self.assertEqual(out.read_text(encoding="utf-8").strip(), "")
        manifest_data = json.loads(
            (ROOT / DEFAULT_TEST_TIER_MANIFEST_RELPATH).read_text(encoding="utf-8")
        )
        self.assertEqual(manifest_data["policy"]["nightly_schedule_cron"], "0 7 * * *")
