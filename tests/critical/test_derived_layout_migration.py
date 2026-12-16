"""Unit and critical tests for PROJECT-LAYOUT-001 derived litai/ migration."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path

from literate_ai.adapters.derived_layout_migration import (
    DERIVED_JOURNAL_DIRNAME as JOURNAL_DIR_NAME,
)
from literate_ai.adapters.derived_layout_migration import (
    apply_derived_layout_migration,
    has_derived_migration_journal,
    is_legacy_derived_root_project,
    plan_derived_layout_migration,
    recover_derived_layout_migration,
)
from literate_ai.adapters.project_initialization import (
    FilesystemProjectInitializationAdapter,
)
from literate_ai.adapters.project_layout_planning import ProjectLayoutPlanError
from literate_ai.adapters.project_scaffold_placement import ScaffoldLayout
from literate_ai.adapters.project_validation import validate_project
from literate_ai.contracts import (
    ProjectInitializationOrigin,
    RepositoryLineage,
    RepositoryParentSelection,
)
from literate_ai.projects import load_project

REPO_ROOT = Path(__file__).resolve().parents[2]


def _origin(revision: str = "a", version: str = "1.4.0") -> ProjectInitializationOrigin:
    return ProjectInitializationOrigin(
        "https://example.test/literate-ai.git",
        revision * 40,
        "literate-ai",
        version,
    )


def _snapshot(root: Path) -> dict[str, tuple[str, str | None]]:
    result: dict[str, tuple[str, str | None]] = {}
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode):
            result[rel] = ("symlink", os.readlink(path))
        elif stat.S_ISDIR(info.st_mode):
            result[rel] = ("dir", None)
        elif stat.S_ISREG(info.st_mode):
            result[rel] = ("file", hashlib.sha256(path.read_bytes()).hexdigest())
    return result


def _init_project(
    target: Path,
    *,
    layout: ScaffoldLayout,
    empty: bool = False,
) -> dict[str, object]:
    root = RepositoryParentSelection.root()
    return FilesystemProjectInitializationAdapter(
        standard_binding_provider=lambda: None,
        initialization_origin_provider=_origin,
        repository_lineage_resolver=lambda selection: RepositoryLineage(
            selection, (), ()
        ),
    ).initialize(
        target,
        flavor_selectors=("+python", "+macos", "+make"),
        source_intelligence_provider="none",
        empty=empty,
        parent_selection=root,
        layout=layout,
    )


def _seed_native_app_and_custom_delegates(root: Path) -> dict[str, bytes]:
    app_files = {
        "README.md": b"# Native Service\n\nApplication readme stays at top level.\n",
        "src/app/main.py": b"def main() -> int:\n    return 0\n",
        "src/app/__init__.py": b"",
        "assets/logo.txt": b"NATIVE_ASSET_BYTES\n",
        "pyproject.toml": b'[project]\nname = "native-service"\nversion = "0.1.0"\n',
    }
    for rel, content in app_files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    custom_agents = (
        "# Team Rules\n\n"
        "Always run native unit tests before merging.\n\n"
        "Read and follow `SKILL.md` before changing this project.\n"
    )
    custom_claude = (
        "# Claude Team Notes\n\n"
        "Preserve native architecture boundaries.\n\n"
        "Read and follow `SKILL.md`.\n"
    )
    (root / "AGENTS.md").write_text(custom_agents, encoding="utf-8", newline="\n")
    (root / "CLAUDE.md").write_text(custom_claude, encoding="utf-8", newline="\n")
    return app_files


class DerivedLayoutDetectionTests(unittest.TestCase):
    def test_canonical_framework_repository_is_not_classified_as_legacy_derived(
        self,
    ) -> None:
        self.assertFalse(is_legacy_derived_root_project(REPO_ROOT))

    def test_distinguishes_legacy_root_from_fresh_contained_project(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            legacy = Path(directory) / "legacy"
            contained = Path(directory) / "contained"
            _init_project(legacy, layout=ScaffoldLayout.LEGACY_ROOT_FIXTURE, empty=True)
            _init_project(
                contained, layout=ScaffoldLayout.DERIVED_CONTAINED, empty=True
            )
            self.assertTrue(is_legacy_derived_root_project(legacy))
            self.assertFalse(is_legacy_derived_root_project(contained))


class DerivedLayoutMigrationTests(unittest.TestCase):
    def test_plan_is_read_only_and_apply_moves_one_directory_down_without_renames(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "derived"
            _init_project(root, layout=ScaffoldLayout.LEGACY_ROOT_FIXTURE, empty=False)
            app_files = _seed_native_app_and_custom_delegates(root)

            legacy_framework_files = sorted(
                path.relative_to(root).as_posix()
                for path in root.rglob("*")
                if path.is_file()
                and path.relative_to(root).as_posix() not in app_files
                and path.relative_to(root).parts[0]
                not in {
                    "AGENT.md",
                    "AGENTS.md",
                    "CLAUDE.md",
                    "CHANGELOG.md",
                    ".gitignore",
                    ".cursor",
                    "agents",
                }
            )
            before = _snapshot(root)

            plan = plan_derived_layout_migration(root)
            self.assertEqual(_snapshot(root), before)
            self.assertFalse(plan["writes"])
            self.assertTrue(plan["applicable"])
            self.assertEqual(plan["framework_directory"], "litai")
            self.assertEqual(plan, plan_derived_layout_migration(root))

            # Every framework file moves strictly from <rel> -> litai/<rel>.
            move_map = {item["source"]: item["destination"] for item in plan["moves"]}
            for rel in legacy_framework_files:
                self.assertEqual(move_map.get(rel), f"litai/{rel}")
            for rel in app_files:
                self.assertNotIn(rel, move_map)

            applied = apply_derived_layout_migration(
                root, plan["plan_identity"], acknowledge=True
            )
            self.assertTrue(applied["applied"])
            self.assertFalse(has_derived_migration_journal(root))
            self.assertFalse((root / JOURNAL_DIR_NAME).exists())
            self.assertFalse(is_legacy_derived_root_project(root))

            # All framework files moved one directory down; none left at root.
            for rel in legacy_framework_files:
                self.assertFalse((root / rel).exists(), f"stale root file: {rel}")
                self.assertTrue(
                    (root / "litai" / rel).is_file(), f"missing: litai/{rel}"
                )

            # Native application files preserved byte-for-byte at top level.
            for rel, expected_bytes in app_files.items():
                self.assertEqual((root / rel).read_bytes(), expected_bytes)

            # Custom root instructions preserved verbatim while pointing to litai/.
            agents_text = (root / "AGENTS.md").read_text(encoding="utf-8")
            claude_text = (root / "CLAUDE.md").read_text(encoding="utf-8")
            self.assertIn("Always run native unit tests before merging.", agents_text)
            self.assertIn("litai/SKILL.md", agents_text)
            self.assertIn("Preserve native architecture boundaries.", claude_text)
            self.assertIn("litai/SKILL.md", claude_text)

            # Manifest and relative references updated cleanly.
            manifest = json.loads(
                (root / "litai" / "literate.project.json").read_text(encoding="utf-8")
            )
            self.assertEqual(manifest["framework_directory"], "litai")
            self.assertEqual(manifest["agent_skill"], "litai/SKILL.md")
            self.assertEqual(
                manifest["test_receipt"], "litai/verification/current.json"
            )
            for field in (
                "component_roots",
                "flavor_roots",
                "skill_roots",
                "workflow_roots",
                "routing_roots",
                "documentation_roots",
            ):
                self.assertTrue(
                    all(entry.startswith("litai/") for entry in manifest[field]),
                    (field, manifest[field]),
                )

            project = load_project(root)
            self.assertEqual(project.definition.framework_directory, "litai")
            validation = validate_project(
                root,
                require_authority_review=True,
                include_test_receipt=False,
                synchronize_source_intelligence=False,
            )
            self.assertEqual(validation["project_id"], project.definition.project_id)

    def test_refuses_destination_collision_without_losing_application_bytes(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "collision"
            _init_project(root, layout=ScaffoldLayout.LEGACY_ROOT_FIXTURE, empty=True)
            _seed_native_app_and_custom_delegates(root)
            occupied = root / "litai" / "user-data.txt"
            occupied.parent.mkdir(parents=True, exist_ok=True)
            occupied.write_bytes(b"DO_NOT_OVERWRITE_USER_BYTES\n")
            before = _snapshot(root)

            with self.assertRaises(ProjectLayoutPlanError) as raised:
                plan_derived_layout_migration(root)
            self.assertEqual(raised.exception.code, "project.layout.target_occupied")
            self.assertEqual(occupied.read_bytes(), b"DO_NOT_OVERWRITE_USER_BYTES\n")
            self.assertEqual(_snapshot(root), before)

    @unittest.skipUnless(hasattr(os, "symlink"), "requires POSIX symbolic links")
    def test_refuses_escaping_symlink_without_mutation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            outside = base / "outside-secret.txt"
            outside.write_bytes(b"OUTSIDE_SECRET\n")
            root = base / "symlink-escape"
            _init_project(root, layout=ScaffoldLayout.LEGACY_ROOT_FIXTURE, empty=True)
            _seed_native_app_and_custom_delegates(root)
            (root / "docs" / "escape.md").symlink_to(outside)
            before = _snapshot(root)

            with self.assertRaises(ProjectLayoutPlanError) as raised:
                plan_derived_layout_migration(root)
            self.assertEqual(raised.exception.code, "project.layout.path_unsafe")
            self.assertEqual(outside.read_bytes(), b"OUTSIDE_SECRET\n")
            self.assertEqual(_snapshot(root), before)

    def test_refuses_stale_plan_before_writes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "stale"
            _init_project(root, layout=ScaffoldLayout.LEGACY_ROOT_FIXTURE, empty=True)
            _seed_native_app_and_custom_delegates(root)
            plan = plan_derived_layout_migration(root)
            (root / "AGENTS.md").write_text(
                (root / "AGENTS.md").read_text(encoding="utf-8")
                + "\nConcurrent team edit.\n",
                encoding="utf-8",
            )
            before = _snapshot(root)

            with self.assertRaises(ProjectLayoutPlanError) as raised:
                apply_derived_layout_migration(
                    root, plan["plan_identity"], acknowledge=True
                )
            self.assertEqual(raised.exception.code, "project.layout.plan_stale")
            self.assertEqual(_snapshot(root), before)

    def test_interrupted_migration_fails_closed_and_recovers_exact_bytes_at_every_phase(
        self,
    ) -> None:
        phases = (
            "before_publish_litai",
            "after_publish_litai",
            "after_root_edits",
            "mid_move_originals",
            "before_commit",
        )
        for phase in phases:
            with (
                self.subTest(phase=phase),
                tempfile.TemporaryDirectory() as directory,
            ):
                root = Path(directory) / f"crash-{phase}"
                _init_project(
                    root, layout=ScaffoldLayout.LEGACY_ROOT_FIXTURE, empty=False
                )
                app_files = _seed_native_app_and_custom_delegates(root)
                before = _snapshot(root)
                agents_before = (root / "AGENTS.md").read_bytes()
                plan = plan_derived_layout_migration(root)

                def crash(current_phase: str, _journal: Path, target=phase) -> None:
                    if current_phase == target:
                        raise RuntimeError(f"simulated crash at {target}")

                with self.assertRaisesRegex(
                    ProjectLayoutPlanError, f"simulated crash at {phase}"
                ):
                    apply_derived_layout_migration(
                        root,
                        plan["plan_identity"],
                        acknowledge=True,
                        fault_hook=crash,
                    )

                # Journal remains present and subsequent plan/apply refuse dirty state.
                self.assertTrue(has_derived_migration_journal(root))
                with self.assertRaises(ProjectLayoutPlanError) as dirty:
                    plan_derived_layout_migration(root)
                self.assertEqual(dirty.exception.code, "project.layout.dirty_state")

                # Native application bytes were never disturbed even mid-crash.
                for rel, expected_bytes in app_files.items():
                    self.assertEqual((root / rel).read_bytes(), expected_bytes)

                # Journaled recovery restores every single byte to pre-migration state.
                recovered = recover_derived_layout_migration(
                    root, plan["plan_identity"], acknowledge=True
                )
                self.assertTrue(recovered["rolled_back"])
                self.assertFalse(has_derived_migration_journal(root))
                self.assertEqual((root / "AGENTS.md").read_bytes(), agents_before)
                self.assertEqual(_snapshot(root), before)

    def test_recovery_refuses_foreign_file_collision_without_deleting_it(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "recovery-conflict"
            _init_project(root, layout=ScaffoldLayout.LEGACY_ROOT_FIXTURE, empty=True)
            _seed_native_app_and_custom_delegates(root)
            plan = plan_derived_layout_migration(root)

            def crash(phase: str, _journal: Path) -> None:
                if phase == "before_commit":
                    raise RuntimeError("crash before commit")

            with self.assertRaises(ProjectLayoutPlanError):
                apply_derived_layout_migration(
                    root,
                    plan["plan_identity"],
                    acknowledge=True,
                    fault_hook=crash,
                )

            # A foreign file appears where a framework file used to live.
            foreign = root / "literate.project.json"
            foreign.write_bytes(b"FOREIGN_OPERATOR_BYTES\n")
            with self.assertRaises(ProjectLayoutPlanError) as conflict:
                recover_derived_layout_migration(
                    root, plan["plan_identity"], acknowledge=True
                )
            self.assertEqual(
                conflict.exception.code, "project.layout.recovery_conflict"
            )
            self.assertEqual(foreign.read_bytes(), b"FOREIGN_OPERATOR_BYTES\n")

    def test_migrates_conversion_authority_and_identity_migrations_and_status_succeeds(
        self,
    ) -> None:
        import io
        from unittest.mock import patch

        from literate_ai.adapters.conversion_authority import (
            ConversionAuthorityError,
            FilesystemConversionAuthorityStore,
        )
        from literate_ai.adapters.project_identity_migration import RECORD_SCHEMA
        from literate_ai.cli import main as cli_main
        from literate_ai.contracts import canonical_identity, canonical_json_bytes
        from literate_ai.contracts.operator_adoption import (
            ConversionAuthorityStage,
            ConversionAuthorityState,
        )

        def invoke_status(project_root: Path) -> tuple[int, dict]:
            stdout, stderr = io.StringIO(), io.StringIO()
            with (
                patch("literate_ai.cli.dispatch.maybe_host_self_update"),
                patch("literate_ai.cli.dispatch.ensure_user_mcp_catalog"),
                patch("literate_ai.cli.dispatch._run_operator_mcp_discovery"),
            ):
                code = cli_main(
                    ["--json", "status", "--project", str(project_root)],
                    stdout=stdout,
                    stderr=stderr,
                )
            payload = stdout.getvalue().strip() or stderr.getvalue().strip()
            return code, json.loads(payload)

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve() / "derived-with-identity-migration"
            _init_project(root, layout=ScaffoldLayout.LEGACY_ROOT_FIXTURE, empty=False)
            _seed_native_app_and_custom_delegates(root)
            project = load_project(root)

            # Seed root-layout conversion-authority.json with an identity migration.
            evidence = canonical_identity({"fixture": "adopted-evidence"})
            previous_state = ConversionAuthorityState(
                project_id="legacy-origin-name",
                stage=ConversionAuthorityStage.WRAPPED,
                evidence_identities=(evidence,),
            )
            record = {
                "schema": RECORD_SCHEMA,
                "previous_state": previous_state.to_dict(),
                "from_project_id": "legacy-origin-name",
                "to_project_id": project.definition.project_id,
                "project_definition_identity": canonical_identity({"manifest": 1}).uri,
                "source_identity": canonical_identity({"source": 1}).uri,
                "historical_evidence": {"inventory": evidence.uri},
                "authority_identity": canonical_identity({"authority": 1}).uri,
            }
            record_identity = canonical_identity(record)
            record_rel = (
                f".literate/project-identity-migrations/{record_identity.digest}.json"
            )
            record_path = root / record_rel
            record_path.parent.mkdir(parents=True, exist_ok=True)
            record_bytes = canonical_json_bytes(record) + b"\n"
            record_path.write_bytes(record_bytes)

            state = ConversionAuthorityState(
                project_id=project.definition.project_id,
                stage=ConversionAuthorityStage.WRAPPED,
                evidence_identities=(evidence,),
                identity_migration_identity=record_identity,
            )
            authority_bytes = canonical_json_bytes(state.to_dict()) + b"\n"
            (root / ".literate" / "conversion-authority.json").write_bytes(
                authority_bytes
            )

            # Pre-migration status succeeds on legacy root layout.
            pre_code, pre_packet = invoke_status(root)
            self.assertEqual(pre_code, 0, pre_packet)
            self.assertTrue(pre_packet["ok"])

            plan = plan_derived_layout_migration(root)
            moves = {item["source"]: item for item in plan["moves"]}
            self.assertIn(".literate/conversion-authority.json", moves)
            self.assertFalse(moves[".literate/conversion-authority.json"]["rewritten"])
            self.assertIn(record_rel, moves)
            self.assertFalse(moves[record_rel]["rewritten"])

            applied = apply_derived_layout_migration(
                root, plan["plan_identity"], acknowledge=True
            )
            self.assertTrue(applied["applied"])

            # Root .literate/ is gone and exact bytes moved under litai/.literate/.
            self.assertFalse((root / ".literate").exists())
            migrated_authority = (
                root / "litai" / ".literate" / "conversion-authority.json"
            )
            migrated_record = root / "litai" / record_rel
            self.assertEqual(migrated_authority.read_bytes(), authority_bytes)
            self.assertEqual(migrated_record.read_bytes(), record_bytes)

            # Immediately after migration, validate + store + `litai status` all pass!
            validation = validate_project(
                root,
                require_authority_review=True,
                include_test_receipt=False,
                synchronize_source_intelligence=False,
            )
            self.assertEqual(validation["project_id"], project.definition.project_id)
            self.assertEqual(
                FilesystemConversionAuthorityStore(root).load_optional(), state
            )

            post_code, post_packet = invoke_status(root)
            self.assertEqual(post_code, 0, post_packet)
            self.assertTrue(post_packet["ok"])
            conv = post_packet["result"]["project"]["conversion_authority"]
            self.assertEqual(conv["path"], "litai/.literate/conversion-authority.json")
            self.assertEqual(conv["identity_migration_identity"], record_identity.uri)

            # Removing the migrated history record must fail closed.
            migrated_record.unlink()
            with self.assertRaises(ConversionAuthorityError) as err:
                FilesystemConversionAuthorityStore(root).load_optional()
            self.assertEqual(err.exception.code, "conversion_authority.state_invalid")
            broken_code, broken_packet = invoke_status(root)
            self.assertEqual(broken_code, 2, broken_packet)
            self.assertEqual(
                broken_packet["error"]["code"], "conversion_authority.state_invalid"
            )


if __name__ == "__main__":
    unittest.main()
