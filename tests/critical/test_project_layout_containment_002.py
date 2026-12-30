"""PROJECT-LAYOUT-002: 100% litai/ containment and provenance-gated ownership tests."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from literate_ai.adapters.derived_layout_migration import (
    apply_derived_layout_migration,
    has_derived_migration_journal,
    has_stray_top_level_litai_files,
    plan_derived_layout_migration,
    recover_derived_layout_migration,
)
from literate_ai.adapters.peer_work import _release_branches
from literate_ai.adapters.project_initialization import (
    FilesystemProjectInitializationAdapter,
)
from literate_ai.adapters.project_layout_planning import ProjectLayoutPlanError
from literate_ai.adapters.project_scaffold_placement import (
    _ROOT_DELEGATES,
    ScaffoldLayout,
)
from literate_ai.project_releases import _release_perf_build_root


def _adapter() -> FilesystemProjectInitializationAdapter:
    return FilesystemProjectInitializationAdapter()


class ProjectLayoutContainment002Tests(unittest.TestCase):
    def test_fresh_init_places_100_percent_of_files_under_litai_by_default(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "fresh"
            _adapter().initialize(root, source_intelligence_provider="none")
            self.assertEqual([p.name for p in root.iterdir()], ["litai"])
            manifest = json.loads(
                (root / "litai" / "literate.project.json").read_text(encoding="utf-8")
            )
            self.assertEqual(manifest["framework_directory"], "litai")
            self.assertEqual(manifest["agent_entrypoints"], [])
            self.assertTrue((root / "litai" / "CHANGELOG.md").is_file())
            self.assertFalse((root / "CHANGELOG.md").exists())
            self.assertFalse((root / ".literate").exists())

    def test_explicit_agent_entrypoints_opt_in_creates_only_requested_delegates(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "opted-in"
            _adapter().initialize(
                root,
                source_intelligence_provider="none",
                agent_entrypoints=("CLAUDE.md",),
            )
            self.assertEqual(
                sorted(p.name for p in root.iterdir()), ["CLAUDE.md", "litai"]
            )
            manifest = json.loads(
                (root / "litai" / "literate.project.json").read_text(encoding="utf-8")
            )
            self.assertEqual(manifest["agent_entrypoints"], ["CLAUDE.md"])

    def test_convert_in_place_contains_all_litai_files_and_preserves_project_files(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "adopted-inplace"
            root.mkdir()
            (root / "Makefile").write_text(
                "all:\n\t@echo ok > build.out\ntest:\n\t@echo ok > test.out\n",
                encoding="utf-8",
            )
            (root / "app.py").write_text("print('app')\n", encoding="utf-8")
            project_owned = {
                "CLAUDE.md": b"# Project Claude instructions\n",
                "AGENT.md": b"# Project Agent instructions\n",
                "AGENTS.md": b"# Project Agents instructions\n",
                "CHANGELOG.md": b"# Project Changelog\n",
                ".cursor/rules/team.mdc": b"# Team Cursor rule\n",
                "docs/product.md": b"# Product Guide\n",
            }
            for rel, content in project_owned.items():
                path = root / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)

            result = _adapter().initialize(
                root,
                source_intelligence_provider="none",
                convert=True,
                implementation_directory=".",
            )

            top = sorted(p.name for p in root.iterdir())
            self.assertEqual(
                top,
                [
                    ".cursor",
                    "AGENT.md",
                    "AGENTS.md",
                    "CHANGELOG.md",
                    "CLAUDE.md",
                    "Makefile",
                    "app.py",
                    "docs",
                    "litai",
                ],
            )
            self.assertFalse((root / ".literate").exists())
            self.assertFalse((root / "litai.harness.mk").exists())
            self.assertFalse((root / "literate.project.json").exists())
            self.assertFalse((root / "SKILL.md").exists())
            self.assertFalse((root / "components").exists())
            self.assertTrue((root / "litai" / "literate.project.json").is_file())
            self.assertTrue((root / "litai" / "litai.harness.mk").is_file())
            self.assertTrue(
                (root / "litai" / ".literate" / "harness-inventory.json").is_file()
            )
            self.assertTrue(
                (root / "litai" / ".literate" / "retained-layout.json").is_file()
            )
            self.assertEqual(
                result["harness_inventory"]["path"],
                "litai/.literate/harness-inventory.json",
            )
            self.assertEqual(result["harness_wrapper"], "litai/litai.harness.mk")
            for rel, expected in project_owned.items():
                self.assertEqual((root / rel).read_bytes(), expected)

    def test_convert_quarantine_leaves_only_litai_at_top_level(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "adopted-quarantine"
            root.mkdir()
            (root / "Makefile").write_text(
                "all:\n\t@echo ok > build.out\ntest:\n\t@echo ok > test.out\n",
                encoding="utf-8",
            )
            (root / "app.py").write_text("print('app')\n", encoding="utf-8")

            result = _adapter().initialize(
                root,
                source_intelligence_provider="none",
                convert=True,
            )

            self.assertEqual([p.name for p in root.iterdir()], ["litai"])
            self.assertEqual(
                result["lift_shift"]["implementation_directory"],
                "litai/components/legacy-project-wrapper/implementation",
            )
            self.assertTrue(
                (
                    root
                    / "litai"
                    / "components"
                    / "legacy-project-wrapper"
                    / "implementation"
                    / "app.py"
                ).is_file()
            )

    def test_containment_cleanup_consolidates_strays_and_respects_provenance(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "already-contained-with-stray"
            _adapter().initialize(
                root,
                source_intelligence_provider="none",
                agent_entrypoints=_ROOT_DELEGATES,
            )

            # Customize CLAUDE.md and AGENTS.md (project-owned -> MUST NOT move).
            custom_claude = b"# Project owned Claude rules\nKeep at root.\n"
            custom_agents = b"# Project owned Agents rules\nKeep at root.\n"
            (root / "CLAUDE.md").write_bytes(custom_claude)
            (root / "AGENTS.md").write_bytes(custom_agents)

            # Create a project-owned CHANGELOG.md with NO Literate AI provenance
            # (must stay at root, untouched).
            project_changelog = b"# Product Changelog\n## 1.0.0\n"
            (root / "CHANGELOG.md").write_bytes(project_changelog)

            # Create a project-owned .cursor rule alongside Literate AI's unmodified
            # .cursor/rules/literate-ai.mdc (which HAS baseline provenance).
            team_rule = b"# Team Cursor Rule\n"
            (root / ".cursor" / "rules" / "team.mdc").write_bytes(team_rule)

            # Seed stray top-level .literate/ (one unique file + one duplicate)
            # and stray top-level .litai-locks/ + _build/lifecycle/.
            (root / ".literate").mkdir()
            (root / ".literate" / "stray-note.json").write_text(
                '{"stray": true}\n', encoding="utf-8"
            )
            origin_bytes = (
                root / "litai" / ".literate" / "initialization-origin.json"
            ).read_bytes()
            (root / ".literate" / "initialization-origin.json").write_bytes(
                origin_bytes
            )
            (root / ".litai-locks").mkdir()
            (root / ".litai-locks" / "stale.lock").write_text("x\n", encoding="utf-8")
            (root / "_build" / "lifecycle").mkdir(parents=True)
            (root / "_build" / "lifecycle" / "run.json").write_text(
                "{}\n", encoding="utf-8"
            )

            self.assertTrue(has_stray_top_level_litai_files(root))
            plan = plan_derived_layout_migration(root)
            self.assertEqual(plan["mode"], "containment-cleanup")
            move_sources = {item["source"] for item in plan["moves"]}
            # Stray Literate AI files + provenance-verified unmodified delegates move.
            self.assertIn(".literate/stray-note.json", move_sources)
            self.assertIn(".literate/initialization-origin.json", move_sources)
            self.assertIn(".litai-locks/stale.lock", move_sources)
            self.assertIn("_build/lifecycle/run.json", move_sources)
            self.assertIn("AGENT.md", move_sources)
            self.assertIn(".cursor/rules/literate-ai.mdc", move_sources)
            self.assertIn("agents/openai.yaml", move_sources)
            # Project-owned / customized files MUST NOT be moved or claimed!
            self.assertNotIn("CLAUDE.md", move_sources)
            self.assertNotIn("AGENTS.md", move_sources)
            self.assertNotIn("CHANGELOG.md", move_sources)
            self.assertNotIn(".cursor/rules/team.mdc", move_sources)

            applied = apply_derived_layout_migration(
                root, plan["plan_identity"], acknowledge=True
            )
            self.assertTrue(applied["applied"])
            self.assertFalse(has_stray_top_level_litai_files(root))

            # Stray top-level dirs cleaned up; files consolidated inside litai/.
            self.assertFalse((root / ".literate").exists())
            self.assertFalse((root / ".litai-locks").exists())
            self.assertFalse((root / "_build").exists())
            self.assertFalse((root / "AGENT.md").exists())
            self.assertFalse((root / ".cursor" / "rules" / "literate-ai.mdc").exists())
            self.assertFalse((root / "agents").exists())
            self.assertTrue(
                (root / "litai" / ".literate" / "stray-note.json").is_file()
            )
            self.assertTrue((root / "litai" / "AGENT.md").is_file())
            self.assertTrue(
                (root / "litai" / ".cursor" / "rules" / "literate-ai.mdc").is_file()
            )
            self.assertTrue((root / "litai" / "agents" / "openai.yaml").is_file())

            # Project-owned files preserved byte-for-byte at root!
            self.assertEqual((root / "CLAUDE.md").read_bytes(), custom_claude)
            self.assertEqual((root / "AGENTS.md").read_bytes(), custom_agents)
            self.assertEqual((root / "CHANGELOG.md").read_bytes(), project_changelog)
            self.assertEqual(
                (root / ".cursor" / "rules" / "team.mdc").read_bytes(), team_rule
            )

    def test_containment_cleanup_refuses_conflicts_and_recovers_safely(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "conflict-and-recover"
            _adapter().initialize(root, source_intelligence_provider="none")

            # Conflicting stray .literate/initialization-origin.json -> fail closed.
            (root / ".literate").mkdir()
            (root / ".literate" / "initialization-origin.json").write_text(
                '{"conflict": true}\n', encoding="utf-8"
            )
            with self.assertRaises(ProjectLayoutPlanError) as exc:
                plan_derived_layout_migration(root)
            self.assertEqual(exc.exception.code, "project.layout.target_occupied")

            # Replace with non-conflicting stray file and simulate interrupted apply.
            (root / ".literate" / "initialization-origin.json").unlink()
            (root / ".literate" / "extra.json").write_text(
                '{"extra": 1}\n', encoding="utf-8"
            )
            plan = plan_derived_layout_migration(root)

            def _boom(phase: str, _journal: Path) -> None:
                if phase == "after_publish_litai":
                    raise RuntimeError("simulated crash")

            with self.assertRaises(ProjectLayoutPlanError):
                apply_derived_layout_migration(
                    root, plan["plan_identity"], acknowledge=True, fault_hook=_boom
                )
            self.assertTrue(has_derived_migration_journal(root))

            recovered = recover_derived_layout_migration(
                root, plan["plan_identity"], acknowledge=True
            )
            self.assertTrue(recovered["rolled_back"])
            # Pre-existing litai/ must survive recovery intact!
            self.assertTrue((root / "litai" / "literate.project.json").is_file())
            self.assertFalse((root / "litai" / ".literate" / "extra.json").exists())
            self.assertTrue((root / ".literate" / "extra.json").is_file())

    def test_legacy_migration_moves_provenance_files_and_keeps_project_owned(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "legacy-provenance"
            _adapter().initialize(
                root,
                source_intelligence_provider="none",
                layout=ScaffoldLayout.LEGACY_ROOT_FIXTURE,
            )
            # Customize CLAUDE.md (project-owned -> stays at root); leave
            # AGENT.md, CHANGELOG.md, .cursor/rules/literate-ai.mdc,
            # agents/openai.yaml unmodified (provenance -> move into litai/).
            custom_claude = "# Project CLAUDE\n\n" + (root / "CLAUDE.md").read_text(
                encoding="utf-8"
            )
            (root / "CLAUDE.md").write_text(custom_claude, encoding="utf-8")
            plan = plan_derived_layout_migration(root)
            move_sources = {item["source"] for item in plan["moves"]}
            self.assertIn("AGENT.md", move_sources)
            self.assertIn("CHANGELOG.md", move_sources)
            self.assertIn(".cursor/rules/literate-ai.mdc", move_sources)
            self.assertIn("agents/openai.yaml", move_sources)
            self.assertNotIn("CLAUDE.md", move_sources)

            apply_derived_layout_migration(
                root, plan["plan_identity"], acknowledge=True
            )
            self.assertFalse((root / "AGENT.md").exists())
            self.assertFalse((root / "CHANGELOG.md").exists())
            self.assertFalse((root / ".cursor").exists())
            self.assertFalse((root / "agents").exists())
            self.assertTrue((root / "litai" / "AGENT.md").is_file())
            self.assertTrue((root / "litai" / "CHANGELOG.md").is_file())
            self.assertTrue((root / "CLAUDE.md").is_file())
            self.assertIn(
                "# Project CLAUDE", (root / "CLAUDE.md").read_text(encoding="utf-8")
            )

    def test_runtime_helpers_resolve_contained_litai_paths(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "runtime-contained"
            _adapter().initialize(root, source_intelligence_provider="none")
            with mock.patch.dict(os.environ, {"OBJ_DIR": ""}):
                self.assertEqual(
                    _release_perf_build_root(root), root / "litai" / "_build"
                )
            policy_path = root / "litai" / "literate.release.json"
            policy = json.loads(policy_path.read_text(encoding="utf-8"))
            self.assertEqual(policy["changelog"]["path"], "litai/CHANGELOG.md")
            policy["release_branches"] = ["release/2.0.x"]
            policy_path.write_text(
                json.dumps(policy, indent=2) + "\n", encoding="utf-8"
            )
            self.assertIn("release/2.0.x", _release_branches(root))


if __name__ == "__main__":
    unittest.main()
