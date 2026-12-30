"""E2E tests for PROJECT-LAYOUT-001: litai/ containment and auto-migration."""

from __future__ import annotations

import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from literate_ai.adapters import project_initialization as pi
from literate_ai.adapters.derived_layout_migration import (
    apply_derived_layout_migration,
    has_derived_migration_journal,
    is_legacy_derived_root_project,
    plan_derived_layout_migration,
)
from literate_ai.adapters.project_initialization import (
    FilesystemProjectInitializationAdapter,
)
from literate_ai.adapters.project_layout_planning import ProjectLayoutPlanError
from literate_ai.adapters.project_scaffold_placement import ScaffoldLayout
from literate_ai.adapters.project_updates import FilesystemProjectUpdateAdapter
from literate_ai.adapters.repository_lineage import repository_parent_reference
from literate_ai.cli import main
from literate_ai.contracts import (
    ProjectInitializationOrigin,
    RepositoryLineage,
    RepositoryParentSelection,
)
from tests.support.fixtures_test_repository_initialization_e2e import (
    commit_project,
    git,
)
from tests.support.root_parent_adapter import root_parent_for_fixture_project


def _origin(revision: str = "a", version: str = "1.4.0") -> ProjectInitializationOrigin:
    return ProjectInitializationOrigin(
        "https://github.com/jordanhubbard/literate-ai",
        revision * 40,
        "literate-ai",
        version,
    )


def _invoke(*arguments: str) -> tuple[int, dict[str, object]]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    code = main(arguments, stdout=stdout, stderr=stderr)
    raw = stdout.getvalue() if code == 0 else (stderr.getvalue() or stdout.getvalue())
    return code, json.loads(raw)


def _init_legacy_root_project(
    target: Path,
    *,
    origin_value: ProjectInitializationOrigin,
    parent_selection: RepositoryParentSelection | None = None,
    empty: bool = False,
) -> dict[str, object]:
    selection = parent_selection or RepositoryParentSelection.root()
    adapter_kwargs: dict[str, object] = {
        "standard_binding_provider": lambda: None,
        "initialization_origin_provider": lambda: origin_value,
    }
    if not selection.parents:
        adapter_kwargs["repository_lineage_resolver"] = lambda sel: RepositoryLineage(
            sel, (), ()
        )
    return FilesystemProjectInitializationAdapter(**adapter_kwargs).initialize(
        target,
        flavor_selectors=("+python", "+macos", "+make"),
        source_intelligence_provider="none",
        empty=empty,
        parent_selection=selection,
        layout=ScaffoldLayout.LEGACY_ROOT_FIXTURE,
    )


class ProjectLayoutAutoMigrationE2ETests(unittest.TestCase):
    def test_fresh_init_places_framework_under_litai_and_works_from_root_and_subdir(
        self,
    ) -> None:
        orig = _origin("a", "1.4.0")
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(pi, "_git_origin", return_value=orig),
            root_parent_for_fixture_project(("init",)),
        ):
            root = Path(directory) / "fresh-app"
            code, init_env = _invoke(
                "init",
                str(root),
                "--flavor",
                "python",
                "--flavor",
                "macos",
                "--flavor",
                "make",
                "--source-intelligence-provider",
                "none",
            )
            self.assertEqual(code, 0, init_env)

            # Top-level root stays 100% clean: only litai/ (root delegates are opt-in).
            top_entries = sorted(p.name for p in root.iterdir())
            self.assertEqual(top_entries, ["litai"])
            self.assertTrue((root / "litai" / "literate.project.json").is_file())
            self.assertTrue((root / "litai" / "SKILL.md").is_file())
            self.assertFalse((root / "literate.project.json").exists())
            self.assertFalse((root / "SKILL.md").exists())

            # Create native app tree and verify CLI commands from root and subdir.
            nested = root / "src" / "service"
            nested.mkdir(parents=True)
            (nested / "app.py").write_text("print('native')\n", encoding="utf-8")

            for workdir in (root, nested, root / "litai"):
                with self.subTest(workdir=workdir.relative_to(root).as_posix() or "."):
                    prev_cwd = os.getcwd()
                    try:
                        os.chdir(workdir)
                        code, env = _invoke("project", "validate")
                        self.assertEqual(code, 0, env)
                        code, env = _invoke("verify")
                        self.assertEqual(code, 0, env)
                        code, env = _invoke("lock", "--check")
                        self.assertEqual(code, 0, env)
                        self.assertTrue(env["result"]["current"])
                        for target_arg in (
                            "litai/samples/hello-component",
                            "samples/hello-component",
                        ):
                            code, env = _invoke("plan", target_arg)
                            self.assertEqual(code, 0, (target_arg, env))
                    finally:
                        os.chdir(prev_cwd)

    def test_onboard_adopt_places_framework_under_litai_and_preserves_native_tree(
        self,
    ) -> None:
        orig = _origin("a", "1.4.0")
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(pi, "_git_origin", return_value=orig),
        ):
            root = Path(directory).resolve() / "native-app"
            root.mkdir()
            (root / "README.md").write_text("# Native App\n", encoding="utf-8")
            (root / "src").mkdir()
            (root / "src" / "main.py").write_text("print('ok')\n", encoding="utf-8")
            subprocess.run(
                ["git", "-C", str(root), "init", "-b", "main", "-q"], check=True
            )
            subprocess.run(
                ["git", "-C", str(root), "config", "user.name", "Test"], check=True
            )
            subprocess.run(
                [
                    "git",
                    "-C",
                    str(root),
                    "config",
                    "user.email",
                    "test@example.invalid",
                ],
                check=True,
            )
            subprocess.run(["git", "-C", str(root), "add", "."], check=True)
            subprocess.run(
                ["git", "-C", str(root), "commit", "-qm", "initial"], check=True
            )

            code, plan_env = _invoke(
                "onboard", "adopt", str(root), "--default-branch", "main"
            )
            self.assertEqual(code, 0, plan_env)
            plan_id = plan_env["result"]["plan_identity"]

            code, apply_env = _invoke(
                "onboard",
                "adopt",
                str(root),
                "--default-branch",
                "main",
                "--apply",
                "--acknowledge",
                "--expect-plan",
                plan_id,
            )
            self.assertEqual(code, 0, apply_env)
            self.assertTrue((root / "litai" / "literate.project.json").is_file())
            self.assertFalse((root / "literate.project.json").exists())
            self.assertEqual(
                (root / "src" / "main.py").read_text(encoding="utf-8"),
                "print('ok')\n",
            )
            self.assertEqual(
                (root / "README.md").read_text(encoding="utf-8"),
                "# Native App\n",
            )

    def test_litai_update_automatically_migrates_legacy_root_derived_project(
        self,
    ) -> None:
        previous = _origin("a", "1.4.0")
        upstream = _origin("b", "1.5.0")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "legacy-root-app"
            _init_legacy_root_project(root, origin_value=previous, empty=False)
            self.assertTrue(is_legacy_derived_root_project(root))

            # Add native application files and custom root instructions.
            nested = root / "src" / "app"
            nested.mkdir(parents=True)
            (nested / "server.py").write_text("VALUE = 42\n", encoding="utf-8")
            (root / "README.md").write_text("# My Native App\n", encoding="utf-8")
            (root / "AGENTS.md").write_text(
                "# Custom Team Instructions\n\nDo not delete this line.\n"
                "Read and follow `SKILL.md`.\n",
                encoding="utf-8",
            )

            before = {
                p.relative_to(root).as_posix(): p.read_bytes()
                for p in root.rglob("*")
                if p.is_file()
            }

            def adapter_factory(**kw):
                return FilesystemProjectUpdateAdapter(
                    origin_provider=lambda: upstream, **kw
                )

            with patch(
                "literate_ai.cli.project.FilesystemProjectUpdateAdapter",
                side_effect=adapter_factory,
            ):
                # 1. Read-only `litai update` plans migration without mutating files.
                code, plan_env = _invoke("update", str(root))
                self.assertEqual(code, 0, plan_env)
                self.assertEqual(plan_env["result"]["mode"], "read-only-plan")
                self.assertIn("layout_migration", plan_env["result"])
                self.assertEqual(
                    before,
                    {
                        p.relative_to(root).as_posix(): p.read_bytes()
                        for p in root.rglob("*")
                        if p.is_file()
                    },
                )

                # 2. `litai update --apply` executes journaled migration + update.
                code, apply_env = _invoke("update", str(root), "--apply")
                self.assertEqual(code, 0, apply_env)
                self.assertEqual(apply_env["result"]["mode"], "applied")
                self.assertIn("layout_migration", apply_env["result"])
                self.assertTrue(apply_env["result"]["layout_migration"]["applied"])

                # 3. Second `litai update --apply` is clean and does not re-migrate.
                code, second_env = _invoke("update", str(root), "--apply")
                self.assertEqual(code, 0, second_env)
                self.assertNotIn("layout_migration", second_env["result"])

            # Verify containment, preserved native bytes, custom instructions, and CLI.
            self.assertFalse(is_legacy_derived_root_project(root))
            self.assertTrue((root / "litai" / "literate.project.json").is_file())
            self.assertTrue((root / "litai" / "SKILL.md").is_file())
            self.assertFalse((root / "literate.project.json").exists())
            self.assertFalse((root / "SKILL.md").exists())
            self.assertEqual(
                (nested / "server.py").read_text(encoding="utf-8"), "VALUE = 42\n"
            )
            self.assertEqual(
                (root / "README.md").read_text(encoding="utf-8"), "# My Native App\n"
            )
            agents_text = (root / "AGENTS.md").read_text(encoding="utf-8")
            self.assertIn("Do not delete this line.", agents_text)
            self.assertIn("litai/SKILL.md", agents_text)

            for workdir in (root, nested):
                with self.subTest(workdir=workdir.relative_to(root).as_posix() or "."):
                    prev_cwd = os.getcwd()
                    try:
                        os.chdir(workdir)
                        code, env = _invoke("project", "validate")
                        self.assertEqual(code, 0, env)
                        code, env = _invoke("verify")
                        self.assertEqual(code, 0, env)
                        code, env = _invoke("lock", "--check")
                        self.assertEqual(code, 0, env)
                        self.assertTrue(env["result"]["current"])
                        code, env = _invoke("plan", "litai/samples/hello-component")
                        self.assertEqual(code, 0, env)
                    finally:
                        os.chdir(prev_cwd)

    def test_litai_update_automatically_migrates_legacy_parent_lineage_project(
        self,
    ) -> None:
        previous = _origin("a", "1.4.0")
        upstream = _origin("b", "1.5.0")
        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory)
            parent = temp / "parent"
            child = temp / "child"
            with patch.dict(os.environ, {"OBJ_DIR": str(temp / "objects")}):
                _init_legacy_root_project(parent, origin_value=previous, empty=False)
                commit_project(parent)
                parent_rev = git(parent, "rev-parse", "HEAD")

                _init_legacy_root_project(
                    child,
                    origin_value=previous,
                    parent_selection=RepositoryParentSelection.inherit(
                        (repository_parent_reference(f"{parent}#{parent_rev}"),)
                    ),
                    empty=False,
                )
                (child / "app.py").write_text("APP = True\n", encoding="utf-8")
                self.assertTrue(is_legacy_derived_root_project(child))

                def adapter_factory(**kw):
                    return FilesystemProjectUpdateAdapter(
                        origin_provider=lambda: upstream, **kw
                    )

                with patch(
                    "literate_ai.cli.project.FilesystemProjectUpdateAdapter",
                    side_effect=adapter_factory,
                ):
                    code, apply_env = _invoke("update", str(child), "--apply")
                self.assertEqual(code, 0, apply_env)
                self.assertTrue(apply_env["result"]["layout_migration"]["applied"])
                self.assertFalse(is_legacy_derived_root_project(child))
                self.assertEqual(
                    (child / "app.py").read_text(encoding="utf-8"), "APP = True\n"
                )
                imports = json.loads(
                    (child / "litai" / ".literate" / "imports.json").read_text(
                        encoding="utf-8"
                    )
                )
                self.assertTrue(imports["imports"])
                for entry in imports["imports"]:
                    for f in entry["files"]:
                        self.assertTrue(f["path"].startswith("litai/"), f["path"])
                code, env = _invoke("project", "validate", str(child))
                self.assertEqual(code, 0, env)
                code, env = _invoke("verify", str(child))
                self.assertEqual(code, 0, env)

    def test_cli_project_layout_plan_apply_and_recover_end_to_end(self) -> None:
        previous = _origin("a", "1.4.0")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "cli-layout"
            _init_legacy_root_project(root, origin_value=previous, empty=True)
            (root / "app.txt").write_bytes(b"NATIVE_BYTES\n")

            # 1. Read-only `litai project layout plan --migration`
            code, plan_env = _invoke(
                "project", "layout", "plan", "--migration", "--project", str(root)
            )
            self.assertEqual(code, 0, plan_env)
            plan_id = plan_env["result"]["plan_identity"]

            # 2. Simulated interrupted migration: `litai update` refuses dirty state,
            #    then `litai project layout recover` restores exact pre-migration state.
            with self.assertRaises(ProjectLayoutPlanError):
                apply_derived_layout_migration(
                    root,
                    plan_id,
                    acknowledge=True,
                    fault_hook=lambda phase, _: (
                        (_ for _ in ()).throw(RuntimeError("crash"))
                        if phase == "after_root_edits"
                        else None
                    ),
                )
            self.assertTrue(has_derived_migration_journal(root))

            code, refused_update = _invoke("update", str(root), "--apply")
            self.assertEqual(code, 2, refused_update)
            self.assertEqual(
                refused_update["error"]["code"], "project.layout.dirty_state"
            )

            code, recovered = _invoke(
                "project",
                "layout",
                "recover",
                "--project",
                str(root),
                "--plan-identity",
                plan_id,
                "--acknowledge",
            )
            self.assertEqual(code, 0, recovered)
            self.assertTrue(recovered["result"]["rolled_back"])
            self.assertFalse(has_derived_migration_journal(root))
            self.assertEqual((root / "app.txt").read_bytes(), b"NATIVE_BYTES\n")

            # 3. Standalone `litai project layout apply` completes after recovery.
            replan = plan_derived_layout_migration(root)
            code, applied = _invoke(
                "project",
                "layout",
                "apply",
                "--project",
                str(root),
                "--plan-identity",
                replan["plan_identity"],
                "--acknowledge",
            )
            self.assertEqual(code, 0, applied)
            self.assertTrue(applied["result"]["applied"])
            self.assertTrue((root / "litai" / "literate.project.json").is_file())
            self.assertEqual((root / "app.txt").read_bytes(), b"NATIVE_BYTES\n")


if __name__ == "__main__":
    unittest.main()
