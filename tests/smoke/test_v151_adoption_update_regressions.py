"""Regression tests for real-world v1.5.0 adoption/update bugs."""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

from literate_ai.adapters.project_layout_planning import (
    ProjectLayoutPlanError,
    plan_project_layout,
)
from literate_ai.adapters.project_tracker import inspect_project_tracker
from literate_ai.adapters.project_update_conflicts import conflict_diff_document
from literate_ai.adapters.update_merge import merge_text
from literate_ai.cli import main
from tests.support.fixtures_test_repository_initialization_e2e import initialize_root

REPO_ROOT = Path(__file__).resolve().parents[2]


def _invoke_cli(*arguments: str) -> tuple[int, dict]:
    stdout, stderr = io.StringIO(), io.StringIO()
    with (
        patch("literate_ai.cli.dispatch.maybe_host_self_update"),
        patch("literate_ai.cli.dispatch.ensure_user_mcp_catalog"),
        patch("literate_ai.cli.dispatch._run_operator_mcp_discovery"),
    ):
        code = main(["--json", *arguments], stdout=stdout, stderr=stderr)
    payload = stdout.getvalue().strip() or stderr.getvalue().strip()
    return code, json.loads(payload)


def _git(root: Path, *arguments: str) -> None:
    subprocess.run(
        ["git", "-C", str(root), *arguments],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )


class PyYamlPinRegressionTests(unittest.TestCase):
    """Bug 1: PyYAML==6.0.4 provides CPython 3.15 binary wheels."""

    def test_pyproject_and_uv_lock_pin_pyyaml_6_0_4(self) -> None:
        pyproject = tomllib.loads(
            (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        )
        dependencies = pyproject["project"]["dependencies"]
        self.assertIn("PyYAML==6.0.4", dependencies)
        self.assertNotIn("PyYAML==6.0.3", dependencies)

        uv_lock = (REPO_ROOT / "uv.lock").read_text(encoding="utf-8")
        self.assertIn('name = "pyyaml"\nversion = "6.0.4"', uv_lock)
        self.assertIn("pyyaml-6.0.4-cp315-cp315-", uv_lock)


class LayoutPlanningScaleAndCliPathTests(unittest.TestCase):
    """Bugs 2 & 3: large repo layout planning, --migration routing, positional path."""

    @classmethod
    def setUpClass(cls) -> None:
        from literate_ai.adapters.project_scaffold_placement import ScaffoldLayout

        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.template = Path(temporary.name).resolve() / "template"
        initialize_root(cls.template, layout=ScaffoldLayout.LEGACY_ROOT_FIXTURE)

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.root = self.base / "project"
        shutil.copytree(self.template, self.root)

    def test_plan_project_layout_streams_large_files_and_skips_disposable_trees(
        self,
    ) -> None:
        # >16 MiB single non-metadata file and >64 MiB total across non-metadata files
        assets = self.root / "assets"
        assets.mkdir()
        blob = b"x" * (17 * 1024 * 1024)
        for index in range(4):
            (assets / f"mesh_{index}.bin").write_bytes(blob)

        # Disposable build/venv trees must be skipped without hitting limits
        build_dir = self.root / "_build" / "artifacts"
        build_dir.mkdir(parents=True)
        (build_dir / "huge.bin").write_bytes(b"y" * (20 * 1024 * 1024))
        venv_dir = self.root / ".venv" / "lib"
        venv_dir.mkdir(parents=True)
        (venv_dir / "site.py").write_text("VALUE = 1\n", encoding="utf-8")

        # Streamed markdown with authority-reviewed marker must still be detected
        reviewed = self.root / "docs" / "reviewed-note.md"
        reviewed.parent.mkdir(parents=True, exist_ok=True)
        reviewed.write_text(
            "<!-- literate-ai:authority-reviewed 2026-12-13 -->\n# Reviewed\n",
            encoding="utf-8",
        )

        report = plan_project_layout(self.root)
        by_path = {member["path"]: member for member in report["members"]}
        self.assertIn("assets/mesh_0.bin", by_path)
        self.assertEqual(by_path["assets/mesh_0.bin"]["size"], len(blob))
        self.assertNotIn("_build/artifacts/huge.bin", by_path)
        self.assertNotIn(".venv/lib/site.py", by_path)
        self.assertEqual(by_path["docs/reviewed-note.md"]["role"], "producer evidence")
        self.assertEqual(
            by_path["docs/reviewed-note.md"]["renewal"], "documentation authority"
        )

    @unittest.skipIf(os.name == "nt", "POSIX symlink test")
    def test_disposable_directory_symlink_still_fails_closed(self) -> None:
        outside = self.base / "outside"
        outside.mkdir()
        (self.root / "_build").symlink_to(outside)
        with self.assertRaises(ProjectLayoutPlanError) as raised:
            plan_project_layout(self.root)
        self.assertEqual(raised.exception.code, "project.layout.path_unsafe")

    def test_oversized_metadata_file_still_enforces_byte_limit(self) -> None:
        oversized = self.root / ".literate" / "oversized-record.json"
        oversized.write_bytes(b"{" + b" " * (17 * 1024 * 1024) + b"}")
        with self.assertRaises(ProjectLayoutPlanError) as raised:
            plan_project_layout(self.root)
        self.assertEqual(raised.exception.code, "project.layout.byte_limit")

    def test_plan_project_layout_handles_repositories_over_1500_files(self) -> None:
        source_dir = self.root / "src_many"
        source_dir.mkdir()
        for index in range(1600):
            (source_dir / f"mod_{index:04d}.py").write_text(
                f"VALUE = {index}\n", encoding="utf-8"
            )
        report = plan_project_layout(self.root)
        self.assertGreaterEqual(len(report["members"]), 1600)

    def test_layout_plan_migration_routes_derived_project_with_conversion_authority(
        self,
    ) -> None:
        # Presence of conversion-authority.json without full retained-wrapper parity
        # records must route to derived full migration just like `litai update`.
        (self.root / ".literate" / "conversion-authority.json").write_text(
            json.dumps({"stage": "original"}) + "\n", encoding="utf-8"
        )
        code, packet = _invoke_cli(
            "project", "layout", "plan", "--migration", str(self.root)
        )
        self.assertEqual(code, 0, packet)
        self.assertTrue(packet["ok"])
        self.assertIn("moves", packet["result"])
        self.assertGreater(len(packet["result"]["moves"]), 0)

    def test_project_layout_accepts_positional_path_and_rejects_conflict(self) -> None:
        # Positional path matches --project output
        pos_code, pos_packet = _invoke_cli("project", "layout", "plan", str(self.root))
        flag_code, flag_packet = _invoke_cli(
            "project", "layout", "plan", "--project", str(self.root)
        )
        self.assertEqual(pos_code, flag_code)
        self.assertEqual(
            pos_packet["result"]["plan_identity"],
            flag_packet["result"]["plan_identity"],
        )

        # Matching positional path + --project succeeds
        same_code, same_packet = _invoke_cli(
            "project",
            "layout",
            "plan",
            str(self.root),
            "--project",
            str(self.root),
        )
        self.assertEqual(same_code, flag_code)
        self.assertEqual(
            same_packet["result"]["plan_identity"],
            flag_packet["result"]["plan_identity"],
        )

        # Conflicting positional path and --project fails with cli.usage
        other = self.base / "other"
        other.mkdir()
        conflict_code, conflict_packet = _invoke_cli(
            "project",
            "layout",
            "plan",
            str(self.root),
            "--project",
            str(other),
        )
        self.assertEqual(conflict_code, 2)
        self.assertEqual(conflict_packet["error"]["code"], "cli.usage")

        # Positional path also works on `apply` (passes CLI parsing).
        apply_code, apply_packet = _invoke_cli(
            "project",
            "layout",
            "apply",
            str(self.root),
            "--plan-identity",
            "sha256:" + "0" * 64,
            "--acknowledge",
        )
        self.assertEqual(apply_code, 2)
        self.assertNotEqual(apply_packet["error"]["code"], "cli.usage")


class ProjectTrackerManifestPathTests(unittest.TestCase):
    """Bug 4: tracker reports actual project-relative manifest path."""

    def test_tracker_reports_root_and_contained_manifest_paths(self) -> None:
        from literate_ai.adapters.project_scaffold_placement import ScaffoldLayout

        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory).resolve()

            # 1. Contained litai/ manifest
            contained = temp / "contained"
            initialize_root(contained, layout=ScaffoldLayout.DERIVED_CONTAINED)
            _git(contained, "init", "-q")
            _git(contained, "add", ".")
            _git(
                contained,
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.invalid",
                "commit",
                "-qm",
                "initial",
            )
            _git(
                contained,
                "remote",
                "add",
                "origin",
                "https://github.com/example/contained.git",
            )
            contained_tracker = inspect_project_tracker(contained)
            self.assertEqual(
                contained_tracker["project_file"], "litai/literate.project.json"
            )

            # 2. Root-level manifest
            root_repo = temp / "root-project"
            initialize_root(root_repo, layout=ScaffoldLayout.LEGACY_ROOT_FIXTURE)
            _git(root_repo, "init", "-q")
            _git(root_repo, "add", ".")
            _git(
                root_repo,
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.invalid",
                "commit",
                "-qm",
                "initial",
            )
            _git(
                root_repo,
                "remote",
                "add",
                "origin",
                "https://github.com/example/root-project.git",
            )
            root_tracker = inspect_project_tracker(root_repo)
            self.assertEqual(root_tracker["project_file"], "literate.project.json")


class ThreeWayMergeAndConflictHunkTests(unittest.TestCase):
    """Bug 5: non-overlapping 3-way merges auto-merge; conflicts emit minimal hunks."""

    _BASE_GITIGNORE = (
        "# Generated artifacts.\n"
        "_build/\n"
        "generated/*\n"
        "!generated/committed-source-cache/\n"
        ".litai-cache-locks/\n"
        ".component*.write.lock\n"
        "\n"
        "# Common Python development output.\n"
        ".venv/\n"
        "__pycache__/\n"
        "*.py[cod]\n"
        "\n"
        "# Test artifacts.\n"
        ".pytest_cache/\n"
        ".testmondata\n"
    )

    def test_gitignore_non_overlapping_edits_cleanly_auto_merge(self) -> None:
        base = self._BASE_GITIGNORE.encode("utf-8")
        theirs = (
            self._BASE_GITIGNORE.replace(
                ".litai-cache-locks/\n",
                ".litai-cache-locks/\n/.litai-locks/\n",
            )
            .replace(
                ".venv/\n",
                ".venv/\n.litai-venv/\n",
            )
            .encode("utf-8")
        )
        ours = (
            self._BASE_GITIGNORE
            + "\n# Project-specific entries.\ncheckpoints/\n*.onnx\n"
        ).encode("utf-8")

        merged = merge_text(base, ours, theirs)
        self.assertIsNotNone(merged)
        text = merged.decode("utf-8")
        self.assertIn("/.litai-locks/\n", text)
        self.assertIn(".litai-venv/\n", text)
        self.assertIn("checkpoints/\n", text)
        self.assertIn("*.onnx\n", text)
        self.assertNotIn("<<<<<<<", text)

    def test_gitignore_eof_overlap_emits_minimal_hunk_conflict_markers(self) -> None:
        base = self._BASE_GITIGNORE.encode("utf-8")
        theirs = (
            self._BASE_GITIGNORE.replace(
                ".litai-cache-locks/\n",
                ".litai-cache-locks/\n/.litai-locks/\n",
            ).replace(
                ".venv/\n",
                ".venv/\n.litai-venv/\n",
            )
            + "\n# Canonical project-scoped linked worktrees.\n/.worktrees/\n"
        ).encode("utf-8")
        ours = (
            self._BASE_GITIGNORE
            + "\n# Project-specific entries.\ncheckpoints/\n*.onnx\n"
        ).encode("utf-8")

        # Both sides appended at EOF -> true EOF conflict, but upper/middle hunks merge
        self.assertIsNone(merge_text(base, ours, theirs))
        diff = conflict_diff_document(
            ".gitignore", ours=ours, base=base, theirs=theirs
        )["unified_diff"]

        # Non-overlapping additions appear cleanly BEFORE the conflict block.
        conflict_start = diff.index("<<<<<<< ours")
        prefix = diff[:conflict_start]
        self.assertIn("_build/\n", prefix)
        self.assertIn("/.litai-locks/\n", prefix)
        self.assertIn(".litai-venv/\n", prefix)
        self.assertIn(".pytest_cache/\n", prefix)

        # Only the EOF hunk is inside conflict markers
        conflict_block = diff[conflict_start:]
        self.assertIn("checkpoints/\n", conflict_block)
        self.assertIn("/.worktrees/\n", conflict_block)
        self.assertIn("||||||| base", conflict_block)
        self.assertNotIn("_build/\n", conflict_block)

    def test_agents_md_non_overlapping_merge_and_minimal_conflict(self) -> None:
        base_text = (
            "# Agent entry point\n"
            "\n"
            "Read and follow `SKILL.md`.\n"
            "\n"
            "## Workflow\n"
            "Run tests before committing.\n"
            "\n"
            "## Footer\n"
            "End of baseline instructions.\n"
        )
        # Non-overlapping: theirs updates Workflow, ours appends project section
        theirs_clean = base_text.replace(
            "Run tests before committing.\n",
            "Run tests and `litai worker align --all` before committing.\n",
        )
        ours_clean = base_text + "\n## Local Repo Notes\nUse custom hardware rigs.\n"
        merged = merge_text(
            base_text.encode("utf-8"),
            ours_clean.encode("utf-8"),
            theirs_clean.encode("utf-8"),
        )
        self.assertIsNotNone(merged)
        merged_str = merged.decode("utf-8")
        self.assertIn("litai worker align --all", merged_str)
        self.assertIn("Use custom hardware rigs.", merged_str)

        # Unavailable base (2-way conflict) still emits minimal hunk markers.
        diff = conflict_diff_document(
            "AGENTS.md",
            ours=ours_clean.encode("utf-8"),
            base=None,
            theirs=theirs_clean.encode("utf-8"),
        )["unified_diff"]
        # Shared header must stay outside conflict markers
        first_marker = diff.index("<<<<<<< ours")
        self.assertIn("# Agent entry point\n", diff[:first_marker])
        self.assertIn("Read and follow `SKILL.md`.\n", diff[:first_marker])


if __name__ == "__main__":
    unittest.main()
