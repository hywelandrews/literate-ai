"""Tests for SELF-EVAL-001 recurring-mistake mining and structural enforcers."""

from __future__ import annotations

import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from literate_ai.cli.dispatch import main
from literate_ai.recurring_mistake_correction import (
    DEFAULT_RULE_TO_ENFORCER_TABLE,
    ENFORCER_LEVELS,
    ENFORCER_REPORT_SCHEMA,
    HISTORICAL_PROOF_SCHEMA,
    MISTAKE_CLUSTERS_SCHEMA,
    RecurringMistakeError,
    RuleToEnforcerEntry,
    check_agent_skill_template_parity,
    check_ci_workflow_policy_coverage,
    check_cli_verb_docs_inventory,
    check_roadmap_goal_heading_and_anchors,
    check_runtime_source_test_imports,
    check_schema_public_id_index,
    check_template_package_data_coverage,
    mine_recurring_mistake_clusters,
    render_rule_to_enforcer_markdown,
    run_structural_enforcers,
    validate_rule_to_enforcer_table,
    verify_enforcers_against_history,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
# Mining reads a bounded number of commits before the given revision. Mine from a
# fixed commit so new history cannot push an expected class out of that window.
_MINING_REVISION = "61112a9e30135489396dbb65ebd90a493d9d4a66"


class RuleToEnforcerTableTests(unittest.TestCase):
    def test_default_table_is_valid_and_renders_markdown(self) -> None:
        self.assertEqual(ENFORCER_LEVELS[0], "architecture")
        self.assertEqual(ENFORCER_LEVELS[-1], "prose_last")
        self.assertEqual(
            validate_rule_to_enforcer_table(DEFAULT_RULE_TO_ENFORCER_TABLE), ()
        )
        rendered = render_rule_to_enforcer_markdown(DEFAULT_RULE_TO_ENFORCER_TABLE)
        self.assertIn("schema-public-id-unregistered", rendered)
        self.assertIn("agent-skill-template-drift", rendered)
        self.assertIn("roadmap-goal-heading-and-anchor-drift", rendered)

    def test_prose_last_without_infeasibility_reason_is_rejected(self) -> None:
        bad = (
            RuleToEnforcerEntry(
                class_id="prose-only-mistake",
                rule="Remember not to do X.",
                enforcer_level="prose_last",
                enforcer_symbol="skills/agent/example/SKILL.md",
                historical_fix_commits=("a" * 40,),
                pre_fix_proof_commits=("b" * 40,),
                higher_level_infeasible_reason=None,
            ),
        )
        errors = validate_rule_to_enforcer_table(bad)
        self.assertEqual(len(errors), 1)
        self.assertIn("higher_level_infeasible_reason", errors[0])


class SyntheticDefectEnforcerTests(unittest.TestCase):
    def test_schema_index_enforcer_catches_unregistered_nested_id(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            v2 = root / "schemas" / "v2"
            v2.mkdir(parents=True)
            (v2 / "example.schema.json").write_text(
                json.dumps(
                    {
                        "$id": "urn:literate-ai:schema:v2:example-bundle",
                        "$defs": {
                            "item": {"$id": "urn:literate-ai:schema:v2:missing-item"}
                        },
                    }
                ),
                encoding="utf-8",
            )
            (v2 / "index.json").write_text(
                json.dumps(
                    {
                        "schemas": [
                            {
                                "file": "example.schema.json",
                                "root_id": "urn:literate-ai:schema:v2:example-bundle",
                                "public_ids": [],
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            failed = check_schema_public_id_index(root)
            self.assertFalse(failed.passed)
            self.assertEqual(len(failed.findings), 1)
            self.assertIn("missing-item", failed.findings[0].message)

    def test_skill_template_parity_enforcer_catches_unallowlisted_drift(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            cat = root / "skills" / "agent" / "demo"
            tpl = (
                root
                / "src"
                / "literate_ai"
                / "project_template"
                / "skills"
                / "agent"
                / "demo"
            )
            cat.mkdir(parents=True)
            tpl.mkdir(parents=True)
            (cat / "SKILL.md").write_text(
                "---\nname: demo\n---\n# v2\n", encoding="utf-8"
            )
            (tpl / "SKILL.md").write_text(
                "---\nname: demo\n---\n# v1\n", encoding="utf-8"
            )
            failed = check_agent_skill_template_parity(root)
            self.assertFalse(failed.passed)
            self.assertEqual(failed.findings[0].path, "skills/agent/demo/SKILL.md")

    def test_roadmap_enforcer_catches_noncanonical_goal_heading_and_broken_anchor(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            roadmap = root / "docs" / "roadmap"
            roadmap.mkdir(parents=True)
            (roadmap / "release-goals.json").write_text(
                json.dumps({"releases": {"1.5.0": [{"id": "DEMO-001"}]}}),
                encoding="utf-8",
            )
            (roadmap / "active-work.md").write_text(
                "### [~] DEMO-001 — Demo item\n", encoding="utf-8"
            )
            (roadmap / "detail.md").write_text(
                "# Detail\n\n"
                "- **Owning queue item:** [DEMO-001](active-work.md#broken-slug)\n",
                encoding="utf-8",
            )
            failed = check_roadmap_goal_heading_and_anchors(root)
            self.assertFalse(failed.passed)
            self.assertEqual(len(failed.findings), 2)

    def test_runtime_source_test_import_enforcer_catches_pytest_import(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pkg = root / "src" / "literate_ai"
            pkg.mkdir(parents=True)
            (pkg / "bad.py").write_text(
                "from _pytest.junitxml import mangle_test_address\n",
                encoding="utf-8",
            )
            failed = check_runtime_source_test_imports(root)
            self.assertFalse(failed.passed)
            self.assertIn("_pytest.junitxml", failed.findings[0].message)

    def test_template_package_data_enforcer_catches_unmatched_template_file(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "pyproject.toml").write_text(
                "[tool.setuptools.package-data]\n"
                '"literate_ai.project_template" = ["*.md", "docs/*.md"]\n',
                encoding="utf-8",
            )
            init_file = (
                root / "src" / "literate_ai" / "adapters" / "project_initialization.py"
            )
            init_file.parent.mkdir(parents=True)
            init_file.write_text(
                '_TEMPLATE_FILES = {"readme": "README.md", '
                '"map": "docs/impact-map.json"}\n',
                encoding="utf-8",
            )
            failed = check_template_package_data_coverage(root)
            self.assertFalse(failed.passed)
            self.assertEqual(len(failed.findings), 1)
            self.assertIn("docs/impact-map.json", failed.findings[0].message)

    def test_cli_verb_docs_inventory_enforcer_catches_omitted_verb(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            docs = root / "docs" / "user"
            docs.mkdir(parents=True)
            (docs / "configuration-and-cli.md").write_text(
                "# CLI\n\n```text\nlitai status\n```\n",
                encoding="utf-8",
            )
            cli_dir = root / "src" / "literate_ai" / "cli"
            cli_dir.mkdir(parents=True)
            (cli_dir / "dispatch.py").write_text(
                "def _parser():\n"
                "    parser = ArgumentParser()\n"
                "    commands = parser.add_subparsers(required=True)\n"
                '    commands.add_parser("status")\n'
                '    docs = commands.add_parser("docs")\n'
                "    docs_commands = docs.add_subparsers(required=True)\n"
                '    docs_commands.add_parser("impact")\n'
                "    return parser\n",
                encoding="utf-8",
            )
            failed = check_cli_verb_docs_inventory(root)
            self.assertFalse(failed.passed)
            self.assertEqual(len(failed.findings), 1)
            self.assertIn("litai docs impact", failed.findings[0].message)

    def test_cli_verb_docs_inventory_enforcer_handles_crlf_markdown(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            docs = root / "docs" / "user"
            docs.mkdir(parents=True)
            (docs / "configuration-and-cli.md").write_bytes(
                b"# CLI\r\n\r\n```text\r\nlitai status\r\n```\r\n"
            )
            cli_dir = root / "src" / "literate_ai" / "cli"
            cli_dir.mkdir(parents=True)
            (cli_dir / "dispatch.py").write_bytes(
                b"def _parser():\r\n"
                b"    parser = ArgumentParser()\r\n"
                b"    commands = parser.add_subparsers(required=True)\r\n"
                b'    commands.add_parser("status")\r\n'
                b'    docs = commands.add_parser("docs")\r\n'
                b"    docs_commands = docs.add_subparsers(required=True)\r\n"
                b'    docs_commands.add_parser("impact")\r\n'
                b"    return parser\r\n"
            )
            failed = check_cli_verb_docs_inventory(root)
            self.assertFalse(failed.passed)
            self.assertEqual(len(failed.findings), 1)
            self.assertIn("litai docs impact", failed.findings[0].message)

    def test_ci_workflow_policy_enforcer_catches_unmapped_github_file(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            scripts = root / "scripts"
            scripts.mkdir(parents=True)
            (scripts / "select_ci_profile.py").write_text(
                '_CI_POLICY_FILES = frozenset({".github/workflows/ci.yml"})\n',
                encoding="utf-8",
            )
            workflows = root / ".github" / "workflows"
            workflows.mkdir(parents=True)
            (workflows / "ci.yml").write_text("name: ci\n", encoding="utf-8")
            (workflows / "unmapped.yml").write_text(
                "name: unmapped\n", encoding="utf-8"
            )
            failed = check_ci_workflow_policy_coverage(root)
            self.assertFalse(failed.passed)
            self.assertEqual(len(failed.findings), 1)
            self.assertEqual(failed.findings[0].path, ".github/workflows/unmapped.yml")


class HistoryMiningAndRealHistoricalProofTests(unittest.TestCase):
    def test_miner_rejects_min_occurrences_below_two(self) -> None:
        with self.assertRaises(RecurringMistakeError) as caught:
            mine_recurring_mistake_clusters(REPO_ROOT, min_occurrences=1)
        self.assertEqual(
            caught.exception.code, "recurring_mistakes.min_occurrences_invalid"
        )

    def test_miner_clusters_recurring_commits_in_synthetic_git_repo(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            repo = Path(temporary) / "repo"
            repo.mkdir()
            subprocess.run(("git", "init", str(repo)), check=True, capture_output=True)
            subprocess.run(
                ("git", "-C", str(repo), "config", "user.email", "test@example.com"),
                check=True,
            )
            subprocess.run(
                ("git", "-C", str(repo), "config", "user.name", "Test"), check=True
            )
            schema_file = repo / "schemas" / "v2" / "index.json"
            schema_file.parent.mkdir(parents=True)
            for idx, msg in enumerate(
                (
                    "Register alpha schema in v2 catalog index",
                    "Register beta schema in v2 catalog index",
                    "Unrelated feature commit",
                )
            ):
                schema_file.write_text(f'{{"rev": {idx}}}\n', encoding="utf-8")
                subprocess.run(("git", "-C", str(repo), "add", "."), check=True)
                subprocess.run(
                    ("git", "-C", str(repo), "commit", "-m", msg),
                    check=True,
                    capture_output=True,
                )
            mined = mine_recurring_mistake_clusters(repo, min_occurrences=2)
            self.assertEqual(mined["schema"], MISTAKE_CLUSTERS_SCHEMA)
            self.assertEqual(len(mined["clusters"]), 1)
            self.assertEqual(
                mined["clusters"][0]["class_id"], "schema-public-id-unregistered"
            )
            self.assertEqual(mined["clusters"][0]["occurrences"], 2)

    def test_real_repository_structural_enforcers_pass_and_prove_historical_defects(
        self,
    ) -> None:
        current = run_structural_enforcers(REPO_ROOT)
        self.assertEqual(current["schema"], ENFORCER_REPORT_SCHEMA)
        self.assertTrue(current["passed"], current)

        mined = mine_recurring_mistake_clusters(
            REPO_ROOT, min_occurrences=2, revision=_MINING_REVISION
        )
        mined_ids = {item["class_id"] for item in mined["clusters"]}
        self.assertTrue(
            {
                "schema-public-id-unregistered",
                "agent-skill-template-drift",
                "roadmap-goal-heading-and-anchor-drift",
            }.issubset(mined_ids),
            mined_ids,
        )

        proof = verify_enforcers_against_history(REPO_ROOT)
        self.assertEqual(proof["schema"], HISTORICAL_PROOF_SCHEMA)
        self.assertTrue(proof["all_proven"], proof)
        self.assertGreaterEqual(len(proof["proofs"]), 3)
        for item in proof["proofs"]:
            self.assertTrue(item["proven"], item)
            self.assertTrue(item["head_check"]["passed"], item)
            self.assertTrue(item["working_tree_check"]["passed"], item)
            for pre in item["pre_fix_checks"]:
                self.assertTrue(pre["failed_as_expected"], pre)
                self.assertGreater(pre["finding_count"], 0)

    def test_correct_skill_and_template_copy_are_byte_identical(self) -> None:
        canonical = (
            REPO_ROOT / "skills" / "agent" / "correct-recurring-mistakes" / "SKILL.md"
        )
        template = (
            REPO_ROOT
            / "src"
            / "literate_ai"
            / "project_template"
            / "skills"
            / "agent"
            / "correct-recurring-mistakes"
            / "SKILL.md"
        )
        self.assertEqual(canonical.read_bytes(), template.read_bytes())

    def test_cli_mine_mistakes_and_check_enforcers_end_to_end(self) -> None:
        out_mine, err_mine = io.StringIO(), io.StringIO()
        status_mine = main(
            ("--json", "skills", "mine-mistakes", "--project", str(REPO_ROOT)),
            stdout=out_mine,
            stderr=err_mine,
        )
        self.assertEqual(status_mine, 0, err_mine.getvalue())
        self.assertEqual(
            json.loads(out_mine.getvalue())["result"]["schema"], MISTAKE_CLUSTERS_SCHEMA
        )

        out_check, err_check = io.StringIO(), io.StringIO()
        status_check = main(
            ("--json", "skills", "check-enforcers", "--project", str(REPO_ROOT)),
            stdout=out_check,
            stderr=err_check,
        )
        self.assertEqual(status_check, 0, err_check.getvalue())
        payload = json.loads(out_check.getvalue())
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["result"]["passed"])


if __name__ == "__main__":
    unittest.main()
