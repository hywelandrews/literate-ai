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


class GitignoredCargoHardlinkLayoutTests(unittest.TestCase):
    """Bug 7: gitignored/Cargo build outputs (and hardlinks) must not crash planning."""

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

    def _init_git(self) -> None:
        _git(self.root, "init", "-q")
        _git(self.root, "add", ".")
        _git(
            self.root,
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.invalid",
            "commit",
            "-qm",
            "initial",
        )

    @unittest.skipIf(os.name == "nt", "POSIX hardlink/symlink/FIFO semantics")
    def test_layout_plan_skips_gitignored_cargo_incremental_hardlinks(self) -> None:
        impl = self.root / "components" / "legacy-project-wrapper" / "implementation"
        (impl / "src").mkdir(parents=True)
        (impl / "Cargo.toml").write_text(
            '[package]\nname = "demo"\nversion = "0.1.0"\n', encoding="utf-8"
        )
        (impl / "src" / "main.rs").write_text("fn main() {}\n", encoding="utf-8")
        gitignore = self.root / ".gitignore"
        existing_ignore = (
            gitignore.read_text(encoding="utf-8") if gitignore.exists() else ""
        )
        gitignore.write_text(
            existing_ignore + "\ntarget/\n*.o\n",
            encoding="utf-8",
        )
        self._init_git()

        # Reproduce Cargo's rustc incremental hardlinked *.o artifacts under target/
        inc = impl / "target" / "debug" / "incremental" / "wgpu_hal-123" / "s-abc"
        inc.mkdir(parents=True)
        obj_a = inc / "0780qpp9slfho1yu18asog1vw.o"
        obj_b = inc / "0780qpp9slfho1yu18asog1vw.peer.o"
        obj_a.write_bytes(b"\x7fELFobject")
        os.link(obj_a, obj_b)
        self.assertEqual(obj_a.lstat().st_nlink, 2)

        # Also add a gitignored loose hardlinked *.o file outside target/
        loose_a = impl / "scratch.o"
        loose_b = impl / "scratch_peer.o"
        loose_a.write_bytes(b"loose")
        os.link(loose_a, loose_b)

        report = plan_project_layout(self.root)
        by_path = {member["path"]: member for member in report["members"]}
        self.assertIn(
            "components/legacy-project-wrapper/implementation/src/main.rs", by_path
        )
        self.assertNotIn(
            "components/legacy-project-wrapper/implementation/target/debug/incremental/wgpu_hal-123/s-abc/0780qpp9slfho1yu18asog1vw.o",
            by_path,
        )
        self.assertNotIn(
            "components/legacy-project-wrapper/implementation/scratch.o", by_path
        )

        # Both `litai project layout plan` and `--migration` must succeed cleanly.
        plan_code, plan_packet = _invoke_cli(
            "project", "layout", "plan", str(self.root)
        )
        self.assertIn(plan_code, (0, 1), plan_packet)
        self.assertTrue(plan_packet["ok"])

        mig_code, mig_packet = _invoke_cli(
            "project", "layout", "plan", "--migration", str(self.root)
        )
        self.assertEqual(mig_code, 0, mig_packet)
        self.assertTrue(mig_packet["ok"])

    @unittest.skipIf(os.name == "nt", "POSIX hardlink semantics")
    def test_layout_plan_skips_cargo_target_even_outside_git_repo(self) -> None:
        impl = self.root / "components" / "wrap" / "impl"
        (impl / "src").mkdir(parents=True)
        (impl / "Cargo.toml").write_text(
            '[package]\nname = "demo"\nversion = "0.1.0"\n', encoding="utf-8"
        )
        (impl / "src" / "lib.rs").write_text("pub fn ok() {}\n", encoding="utf-8")
        inc = impl / "target" / "debug" / "incremental"
        inc.mkdir(parents=True)
        obj_a = inc / "unit.o"
        obj_a.write_bytes(b"obj")
        os.link(obj_a, inc / "unit_peer.o")

        report = plan_project_layout(self.root)
        by_path = {member["path"]: member for member in report["members"]}
        self.assertIn("components/wrap/impl/src/lib.rs", by_path)
        self.assertNotIn(
            "components/wrap/impl/target/debug/incremental/unit.o", by_path
        )

    @unittest.skipIf(os.name == "nt", "POSIX hardlink/symlink/FIFO semantics")
    def test_security_controls_fail_closed_on_tracked_hardlinks_symlinks_and_fifos(
        self,
    ) -> None:
        gitignore = self.root / ".gitignore"
        existing_ignore = (
            gitignore.read_text(encoding="utf-8") if gitignore.exists() else ""
        )
        gitignore.write_text(
            existing_ignore + "\ntarget/\nignored.fifo\n.literate/\n",
            encoding="utf-8",
        )
        tracked = self.root / "tracked.txt"
        tracked.write_text("tracked\n", encoding="utf-8")
        self._init_git()

        # 1. Protected framework paths (.literate/) are NEVER skipped if gitignored.
        report = plan_project_layout(self.root)
        by_path = {member["path"]: member for member in report["members"]}
        self.assertIn(".literate/initialization-origin.json", by_path)

        # 2. Tracked (non-ignored) hardlink still fails closed.
        peer = self.root / "tracked_hardlink.txt"
        os.link(tracked, peer)
        try:
            with self.assertRaises(ProjectLayoutPlanError) as raised:
                plan_project_layout(self.root)
            self.assertEqual(raised.exception.code, "project.layout.path_unsafe")
        finally:
            peer.unlink()

        # 3. Symlink at a gitignored directory path still fails closed.
        outside = self.base / "outside"
        outside.mkdir()
        target_link = self.root / "target"
        target_link.symlink_to(outside)
        try:
            with self.assertRaises(ProjectLayoutPlanError) as raised:
                plan_project_layout(self.root)
            self.assertEqual(raised.exception.code, "project.layout.path_unsafe")
        finally:
            target_link.unlink()

        # 4. FIFO at a gitignored file path still fails closed.
        fifo = self.root / "ignored.fifo"
        os.mkfifo(fifo)
        try:
            with self.assertRaises(ProjectLayoutPlanError) as raised:
                plan_project_layout(self.root)
            self.assertEqual(raised.exception.code, "project.layout.path_unsafe")
        finally:
            fifo.unlink()

    @unittest.skipIf(os.name == "nt", "POSIX hardlink semantics")
    def test_contained_curated_scope_plan_skips_cargo_incremental_hardlinks(
        self,
    ) -> None:
        from literate_ai.adapters.project_scaffold_placement import ScaffoldLayout

        contained = self.base / "contained-project"
        initialize_root(contained, layout=ScaffoldLayout.DERIVED_CONTAINED)
        # Configure a non-native contained project whose curated component root
        # contains a retained Cargo implementation with incremental hardlinks.
        manifest_path = contained / "litai" / "literate.project.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["component_roots"] = ["components"]
        manifest_path.write_text(
            json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
        )

        impl = contained / "components" / "legacy-project-wrapper" / "implementation"
        (impl / "src").mkdir(parents=True)
        (impl / "Cargo.toml").write_text(
            '[package]\nname = "demo"\nversion = "0.1.0"\n', encoding="utf-8"
        )
        (impl / "src" / "main.rs").write_text("fn main() {}\n", encoding="utf-8")
        gitignore = contained / ".gitignore"
        existing = gitignore.read_text(encoding="utf-8") if gitignore.exists() else ""
        gitignore.write_text(existing + "\ntarget/\n*.o\n", encoding="utf-8")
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

        inc = impl / "target" / "debug" / "incremental" / "crate-1"
        inc.mkdir(parents=True)
        obj = inc / "unit.o"
        obj.write_bytes(b"\x7fELF")
        os.link(obj, inc / "unit_peer.o")

        report = plan_project_layout(contained)
        by_path = {member["path"]: member for member in report["members"]}
        self.assertIn(
            "components/legacy-project-wrapper/implementation/src/main.rs", by_path
        )
        self.assertNotIn(
            "components/legacy-project-wrapper/implementation/target/debug/incremental/crate-1/unit.o",
            by_path,
        )


class RepositoryLineageCacheAndPartialCloneTests(unittest.TestCase):
    """Bug 8: canonical .git cache keys + blob-filtered fetches with fallback."""

    def test_canonical_repository_cache_url_unifies_git_suffix_and_slash(self) -> None:
        from literate_ai.adapters.repository_lineage import (
            canonical_repository_cache_url,
        )

        expected_https = "https://github.com/jordanhubbard/literate-ai"
        for variant in (
            "https://github.com/jordanhubbard/literate-ai",
            "https://github.com/jordanhubbard/literate-ai.git",
            "https://github.com/jordanhubbard/literate-ai/",
            "https://github.com/jordanhubbard/literate-ai.git/",
            "HTTPS://GitHub.COM/jordanhubbard/literate-ai.git",
        ):
            self.assertEqual(canonical_repository_cache_url(variant), expected_https)

        self.assertEqual(
            canonical_repository_cache_url(
                "ssh://git@github.com/jordanhubbard/literate-ai.git"
            ),
            "ssh://git@github.com/jordanhubbard/literate-ai",
        )
        self.assertEqual(
            canonical_repository_cache_url(
                "git@GitHub.com:jordanhubbard/literate-ai.git"
            ),
            "git@github.com:jordanhubbard/literate-ai",
        )
        self.assertEqual(
            canonical_repository_cache_url("git@github.com:jordanhubbard/literate-ai/"),
            "git@github.com:jordanhubbard/literate-ai",
        )
        # Local file:// directories with vs without .git remain distinct.
        self.assertNotEqual(
            canonical_repository_cache_url("file:///tmp/repo"),
            canonical_repository_cache_url("file:///tmp/repo.git"),
        )
        self.assertEqual(
            canonical_repository_cache_url("file:///tmp/repo/"),
            "file:///tmp/repo",
        )

    def test_dot_git_and_non_dot_git_urls_share_one_bare_cache_repo(self) -> None:
        from literate_ai.adapters.builders._process import run_bounded_process
        from literate_ai.adapters.repository_lineage import (
            GitRepositorySnapshotProvider,
        )
        from literate_ai.contracts import (
            RepositoryParentReference,
            RepositoryParentSelection,
        )
        from tests.e2e.test_repository_lineage_git_adapter import create_repository

        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory).resolve()
            remote = create_repository(temp, "parent", RepositoryParentSelection.root())
            remote_uri = remote.as_uri()
            cache_root = temp / "cache"
            commands: list[tuple[str, ...]] = []

            def translating_runner(command, **kwargs):
                rewritten = tuple(
                    part.replace(
                        "https://example.test/org/literate-ai.git", remote_uri
                    ).replace("https://example.test/org/literate-ai", remote_uri)
                    for part in command
                )
                commands.append(rewritten)
                return run_bounded_process(rewritten, **kwargs)

            provider = GitRepositorySnapshotProvider(
                cache_root, process_runner=translating_runner
            )
            with_git = provider.resolve(
                RepositoryParentReference(
                    "https://example.test/org/literate-ai.git", "HEAD"
                )
            )
            self.assertEqual(
                with_git.reference.repository_url,
                "https://example.test/org/literate-ai.git",
            )
            self.assertEqual(len(list(cache_root.glob("*.git"))), 1)

            commands.clear()
            without_git = provider.resolve(
                RepositoryParentReference(
                    "https://example.test/org/literate-ai", "HEAD"
                )
            )
            self.assertEqual(
                without_git.reference.repository_url,
                "https://example.test/org/literate-ai",
            )
            self.assertEqual(without_git.resolved_revision, with_git.resolved_revision)
            # Still exactly one bare cache repo and zero extra git fetch calls.
            self.assertEqual(len(list(cache_root.glob("*.git"))), 1)
            self.assertEqual([cmd for cmd in commands if "fetch" in cmd], [])

    def test_partial_clone_skips_large_unrelated_blobs_and_stays_non_promisor(
        self,
    ) -> None:
        from literate_ai.adapters.repository_lineage import (
            GitRepositorySnapshotProvider,
        )
        from literate_ai.application.repository_lineage import (
            resolve_repository_lineage,
        )
        from literate_ai.contracts import (
            RepositoryParentReference,
            RepositoryParentSelection,
        )
        from tests.e2e.test_repository_lineage_git_adapter import (
            create_repository,
        )
        from tests.e2e.test_repository_lineage_git_adapter import (
            git as run_git,
        )

        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory).resolve()
            remote = create_repository(temp, "parent", RepositoryParentSelection.root())
            run_git(remote, "config", "uploadpack.allowFilter", "true")

            flavor = remote / "flavors" / "example" / "flavor.md"
            flavor.parent.mkdir(parents=True)
            flavor.write_text("# Example Flavor\n", encoding="utf-8")

            template_file = (
                remote / "src" / "literate_ai" / "project_template" / "AGENTS.md"
            )
            template_file.parent.mkdir(parents=True)
            template_file.write_text("# Template AGENTS\n", encoding="utf-8")

            # 4 MiB incompressible unrelated binary (simulating onboarding MP4)
            media = remote / "media" / "onboarding.mp4"
            media.parent.mkdir(parents=True)
            media.write_bytes(os.urandom(4 * 1024 * 1024))

            run_git(remote, "add", ".")
            run_git(remote, "commit", "-qm", "Add catalog, template, and large media")
            revision = run_git(remote, "rev-parse", "HEAD")
            media_oid = run_git(remote, "rev-parse", f"{revision}:media/onboarding.mp4")

            from literate_ai.adapters.builders._process import run_bounded_process

            fetch_commands: list[tuple[str, ...]] = []

            def recording_runner(command, **kwargs):
                if "fetch" in command:
                    fetch_commands.append(tuple(command))
                return run_bounded_process(command, **kwargs)

            cache_root = temp / "cache"
            provider = GitRepositorySnapshotProvider(
                cache_root, process_runner=recording_runner
            )
            pinned = RepositoryParentReference(remote.as_uri(), revision)

            lineage = resolve_repository_lineage(
                RepositoryParentSelection.inherit((pinned,)), provider
            )
            node = lineage.nodes[0]
            catalog = provider.catalog(node)
            self.assertEqual(len(catalog.files), 1)
            self.assertEqual(catalog.files[0].path, "flavors/example/flavor.md")
            self.assertEqual(catalog.files[0].content, b"# Example Flavor\n")

            # update_blobs fetches only the requested template file, not media/*.mp4
            blobs = provider.update_blobs(
                pinned, ("src/literate_ai/project_template/AGENTS.md",)
            )
            self.assertEqual(
                blobs["src/literate_ai/project_template/AGENTS.md"],
                b"# Template AGENTS\n",
            )

            # Verify no unfiltered --refetch fallback occurred and the 4 MiB media
            # blob was never downloaded (neither packed nor loose) into the cache!
            self.assertFalse(any("--refetch" in cmd for cmd in fetch_commands))
            bare = next(cache_root.glob("*.git"))
            object_bytes = sum(
                p.stat().st_size for p in (bare / "objects").rglob("*") if p.is_file()
            )
            self.assertLess(object_bytes, 256 * 1024)
            media_check = subprocess.run(
                ["git", "-C", str(bare), "cat-file", "-e", media_oid],
                env={**os.environ, "GIT_NO_LAZY_FETCH": "1"},
                capture_output=True,
                check=False,
            )
            self.assertNotEqual(media_check.returncode, 0)
            self.assertEqual(list((bare / "objects" / "pack").glob("*.promisor")), [])
            config_text = (bare / "config").read_text(encoding="utf-8")
            self.assertNotIn("promisor", config_text)
            self.assertNotIn("partialclone", config_text)

            # Cached authority + catalog remain 100% readable offline after remote loss.
            unavailable = temp / "unavailable"
            remote.rename(unavailable)
            try:
                self.assertEqual(provider.resolve(pinned).resolved_revision, revision)
                offline_catalog = provider.catalog(node)
                self.assertEqual(
                    offline_catalog.files[0].content, b"# Example Flavor\n"
                )
            finally:
                unavailable.rename(remote)

    def test_partial_clone_falls_back_cleanly_when_remote_rejects_filter(self) -> None:
        from literate_ai.adapters.builders._process import (
            BoundedProcessResult,
            run_bounded_process,
        )
        from literate_ai.adapters.repository_lineage import (
            GitRepositorySnapshotProvider,
        )
        from literate_ai.application.repository_lineage import (
            resolve_repository_lineage,
        )
        from literate_ai.contracts import (
            RepositoryParentReference,
            RepositoryParentSelection,
        )
        from tests.e2e.test_repository_lineage_git_adapter import (
            create_repository,
        )
        from tests.e2e.test_repository_lineage_git_adapter import (
            git as run_git,
        )

        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory).resolve()
            remote = create_repository(temp, "parent", RepositoryParentSelection.root())
            flavor = remote / "flavors" / "example" / "flavor.md"
            flavor.parent.mkdir(parents=True)
            flavor.write_text("# Fallback Flavor\n", encoding="utf-8")
            run_git(remote, "add", ".")
            run_git(remote, "commit", "-qm", "Add flavor")
            revision = run_git(remote, "rev-parse", "HEAD")

            rejected_filters = 0

            def filter_rejecting_runner(command, **kwargs):
                nonlocal rejected_filters
                if "fetch" in command and any(
                    arg.startswith("--filter=") for arg in command
                ):
                    rejected_filters += 1
                    return BoundedProcessResult(
                        returncode=128,
                        stdout=b"",
                        stderr=b"fatal: server does not support --filter\n",
                        elapsed_seconds=0.01,
                    )
                return run_bounded_process(command, **kwargs)

            provider = GitRepositorySnapshotProvider(
                temp / "cache", process_runner=filter_rejecting_runner
            )
            pinned = RepositoryParentReference(remote.as_uri(), revision)
            lineage = resolve_repository_lineage(
                RepositoryParentSelection.inherit((pinned,)), provider
            )
            catalog = provider.catalog(lineage.nodes[0])
            self.assertEqual(rejected_filters, 1)
            self.assertEqual(catalog.files[0].content, b"# Fallback Flavor\n")


class Bug9NestedMetadataArchiveByteLimitTests(unittest.TestCase):
    """Bug 9: nested .literate archives stream without hitting the 64 MiB cap."""

    def test_nested_literate_archives_do_not_trip_authority_byte_limit(self) -> None:
        from literate_ai.adapters import project_layout_planning as plp
        from literate_ai.adapters.project_scaffold_placement import ScaffoldLayout

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve() / "project"
            initialize_root(root, layout=ScaffoldLayout.LEGACY_ROOT_FIXTURE)

            # Nested historical archive under `.literate/retained-scope-refresh/`
            # totaling more than the patched authority cap (simulating RemoteDesktop's
            # 81 MiB of retained-scope-refresh snapshots without writing 81 MiB in CI).
            archive_dir = root / ".literate" / "retained-scope-refresh"
            archive_dir.mkdir(parents=True)
            chunk = b'{"snapshot": "' + b"a" * 600_000 + b'"}\n'
            for idx in range(5):
                (archive_dir / f"snap_{idx:02d}.json").write_bytes(chunk)

            # Tracked application assets also exceeding the patched cap
            assets = root / "captures"
            assets.mkdir()
            for idx in range(4):
                (assets / f"frame_{idx}.bin").write_bytes(b"Z" * 600_000)

            cap = 2 * 1024 * 1024
            with patch.object(plp, "_MAX_TOTAL_BYTES", cap):
                report = plan_project_layout(root)

            members = {m["path"]: m for m in report["members"]}
            self.assertIn(".literate/retained-scope-refresh/snap_00.json", members)
            self.assertEqual(
                members[".literate/retained-scope-refresh/snap_00.json"]["size"],
                len(chunk),
            )
            self.assertIn("captures/frame_0.bin", members)

            # Direct top-level producer records exceeding the cap STILL fail closed.
            (root / ".literate" / "direct-huge-record.json").write_bytes(
                b"{" + b" " * (cap + 64 * 1024) + b"}"
            )
            with (
                patch.object(plp, "_MAX_TOTAL_BYTES", cap),
                self.assertRaises(ProjectLayoutPlanError) as raised,
            ):
                plan_project_layout(root)
            self.assertEqual(raised.exception.code, "project.layout.byte_limit")

    def test_contained_curated_scope_streams_nested_archives_and_retained_source(
        self,
    ) -> None:
        from literate_ai.adapters import project_layout_planning as plp
        from literate_ai.adapters.project_scaffold_placement import ScaffoldLayout

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve() / "project"
            initialize_root(root, layout=ScaffoldLayout.DERIVED_CONTAINED)

            archive_dir = root / "litai" / ".literate" / "retained-scope-refresh"
            archive_dir.mkdir(parents=True)
            for idx in range(5):
                (archive_dir / f"snap_{idx:02d}.json").write_bytes(
                    b'{"snapshot": "' + b"b" * 600_000 + b'"}\n'
                )

            with patch.object(plp, "_MAX_TOTAL_BYTES", 2 * 1024 * 1024):
                report = plan_project_layout(root)

            members = {m["path"]: m for m in report["members"]}
            self.assertIn(
                "litai/.literate/retained-scope-refresh/snap_00.json", members
            )


class Bug10LegacyUpgradeBootstrapReachabilityTests(unittest.TestCase):
    """Bug 10: legacy 1.2.x -> 1.5.x upgrade with --apply --adopt-added."""

    def _make_legacy_v120_repo(self, root: Path, *, customize_onboarding: bool) -> None:
        import base64
        import hashlib

        from literate_ai.adapters.project_initialization import (
            FilesystemProjectInitializationAdapter,
            discover_installed_initialization_origin,
        )
        from literate_ai.adapters.project_scaffold_placement import ScaffoldLayout

        installed_origin = discover_installed_initialization_origin()
        FilesystemProjectInitializationAdapter(
            standard_binding_provider=lambda: None,
            initialization_origin_provider=lambda: installed_origin,
        ).initialize(
            root,
            source_intelligence_provider="none",
            empty=True,
            layout=ScaffoldLayout.LEGACY_ROOT_FIXTURE,
        )
        # Simulate an older 1.2.0 repo where docs/user/bootstrap.md did not yet exist
        # and SKILL.md + docs/README.md did not yet link bootstrap.md.
        bootstrap = root / "docs" / "user" / "bootstrap.md"
        if bootstrap.exists():
            bootstrap.unlink()

        old_skill_v120 = (
            b"---\n"
            b"name: literate-ai\n"
            b"description: Legacy 1.2.0 onboarding skill.\n"
            b"metadata:\n"
            b"  author: Test\n"
            b"---\n\n"
            b"# Literate AI\n\n"
            b"Start with the [project guide](docs/README.md).\n"
            b"Follow `skills/agent/SKILL.md` for agent skills.\n"
        )
        old_readme_v120 = (
            b"# Project guide\n\n"
            b"Start with [getting started](user/getting-started.md).\n"
            b"See [active work](roadmap/active-work.md).\n"
            b"See [framework flow](user/framework-flow.md), "
            b"[project map](user/project-layout.md), "
            b"[specifications](user/specifications.md), "
            b"[models](user/models-and-generation.md), "
            b"[test matrix](user/test-matrix.md), "
            b"[security](user/security.md), "
            b"[skill boundaries](architecture/skills.md), "
            b"[learning loop](architecture/authority-learning-loop.md), "
            b"[mission map](architecture/mission-specification-composition.md), "
            b"and [traceability](architecture/design-traceability.md).\n"
        )

        if customize_onboarding:
            # Genuinely diverge BOTH SKILL.md and docs/README.md from their 1.2.0 base
            # in overlapping lines so both classify as CONFLICT against 1.5.x.
            (root / "SKILL.md").write_bytes(
                old_skill_v120.replace(
                    b"# Literate AI\n\n",
                    b"# Custom Project Onboarding\n\nCustom local rules.\n\n",
                )
            )
            (root / "docs" / "README.md").write_bytes(
                old_readme_v120.replace(
                    b"# Project guide\n\n",
                    b"# Custom Product Guide\n\nLocal architecture notes.\n\n",
                )
            )
        else:
            (root / "SKILL.md").write_bytes(old_skill_v120)
            (root / "docs" / "README.md").write_bytes(old_readme_v120)

        # Remove docs/user/bootstrap.md from initialization-baseline.json and record
        # older 1.0.0 digests there, while `.literate/update-bases.json` records the
        # 1.2.0 framework bases (matching a repo previously updated from 1.0 -> 1.2).
        baseline_path = root / ".literate" / "initialization-baseline.json"
        baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
        baseline["files"] = [
            row for row in baseline["files"] if row["path"] != "docs/user/bootstrap.md"
        ]
        for row in baseline["files"]:
            if row["path"] in {"SKILL.md", "docs/README.md"}:
                row["identity"]["digest"] = "1" * 64
        baseline_path.write_text(
            json.dumps(baseline, indent=2) + "\n", encoding="utf-8"
        )

        skill_uri = "sha256:" + hashlib.sha256(old_skill_v120).hexdigest()
        readme_uri = "sha256:" + hashlib.sha256(old_readme_v120).hexdigest()
        bases_payload = {
            "schema": "literate-ai/update-bases@1",
            "framework": {
                "SKILL.md": skill_uri,
                "docs/README.md": readme_uri,
            },
            "catalog": {},
            "sources": {},
            "blobs": (
                {}
                if customize_onboarding
                else {
                    skill_uri: base64.b64encode(old_skill_v120).decode("ascii"),
                    readme_uri: base64.b64encode(old_readme_v120).decode("ascii"),
                }
            ),
        }
        (root / ".literate" / "update-bases.json").write_text(
            json.dumps(bases_payload, sort_keys=True, indent=2) + "\n",
            encoding="utf-8",
        )

    def test_legacy_unmodified_v120_upgrade_updates_skill_and_adopts_bootstrap(
        self,
    ) -> None:
        from literate_ai.adapters.project_validation import validate_project

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve() / "lertx"
            self._make_legacy_v120_repo(root, customize_onboarding=False)

            code, packet = _invoke_cli("update", "--apply", "--adopt-added", str(root))
            self.assertEqual(code, 0, packet)
            self.assertTrue(packet["ok"], packet)
            result = packet["result"]
            self.assertEqual(result["mode"], "applied")
            self.assertTrue(
                (root / "litai" / "docs" / "user" / "bootstrap.md").is_file()
            )
            self.assertIn(
                "docs/user/bootstrap.md",
                (root / "litai" / "SKILL.md").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "litai/docs/user/bootstrap.md",
                result["framework"]["applied"]["adopted"],
            )
            # update-bases.json top-level framework map was migrated to litai/ keys.
            migrated_bases = json.loads(
                (root / "litai" / ".literate" / "update-bases.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertIn("litai/SKILL.md", migrated_bases["framework"])
            self.assertNotIn("SKILL.md", migrated_bases["framework"])
            validate_project(root, require_authority_review=False)

    def test_conflicted_onboarding_holds_back_unreachable_bootstrap_addition(
        self,
    ) -> None:
        from literate_ai.adapters.project_validation import validate_project

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve() / "custom_repo"
            self._make_legacy_v120_repo(root, customize_onboarding=True)

            code, packet = _invoke_cli("update", "--apply", "--adopt-added", str(root))
            self.assertEqual(code, 0, packet)
            self.assertTrue(packet["ok"], packet)
            result = packet["result"]
            self.assertEqual(result["mode"], "applied")
            # Bootstrap doc is cleanly refused instead of crashing validation.
            refused = result["framework"]["applied"]["refused"]
            self.assertIn(
                "litai/docs/user/bootstrap.md",
                refused.get("documentation-unreachable", []),
            )
            self.assertFalse(
                (root / "litai" / "docs" / "user" / "bootstrap.md").exists()
            )
            # Custom local onboarding text is preserved intact.
            self.assertIn(
                "Custom Project Onboarding",
                (root / "litai" / "SKILL.md").read_text(encoding="utf-8"),
            )
            validate_project(root, require_authority_review=False)


class Bug11AtomicLayoutMigrationPreFlightAndRollbackTests(unittest.TestCase):
    """Bug 11: pre-flight before layout migration and atomic rollback on failure."""

    def _init_committed_parent_and_legacy_child(
        self, temp: Path
    ) -> tuple[Path, Path, str]:
        from literate_ai.adapters.project_initialization import (
            FilesystemProjectInitializationAdapter,
            discover_installed_initialization_origin,
        )
        from literate_ai.adapters.project_scaffold_placement import ScaffoldLayout
        from literate_ai.adapters.repository_lineage import repository_parent_reference
        from literate_ai.contracts import RepositoryParentSelection

        parent = temp / "parent"
        child = temp / "child"
        origin_val = discover_installed_initialization_origin()

        FilesystemProjectInitializationAdapter(
            standard_binding_provider=lambda: None,
            initialization_origin_provider=lambda: origin_val,
        ).initialize(
            parent,
            source_intelligence_provider="none",
            empty=True,
            layout=ScaffoldLayout.LEGACY_ROOT_FIXTURE,
        )
        _git(parent, "init", "-q")
        _git(parent, "config", "user.name", "Test")
        _git(parent, "config", "user.email", "test@example.com")
        _git(parent, "add", ".")
        _git(parent, "commit", "-qm", "Initial parent")
        parent_rev = subprocess.run(
            ["git", "-C", str(parent), "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

        FilesystemProjectInitializationAdapter(
            standard_binding_provider=lambda: None,
            initialization_origin_provider=lambda: origin_val,
        ).initialize(
            child,
            source_intelligence_provider="none",
            empty=True,
            parent_selection=RepositoryParentSelection.inherit(
                (repository_parent_reference(f"{parent}#{parent_rev}"),)
            ),
            layout=ScaffoldLayout.LEGACY_ROOT_FIXTURE,
        )
        (child / "app.py").write_text("APP = 1\n", encoding="utf-8")
        _git(child, "init", "-q")
        _git(child, "config", "user.name", "Test")
        _git(child, "config", "user.email", "test@example.com")
        _git(child, "add", ".")
        _git(child, "commit", "-qm", "Initial legacy child")
        return parent, child, parent_rev

    def _git_status(self, root: Path) -> str:
        return subprocess.run(
            ["git", "-C", str(root), "status", "--porcelain"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def test_fetch_failure_never_runs_layout_migration_or_dirties_repo(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory).resolve()
            with patch.dict(os.environ, {"OBJ_DIR": str(temp / "objects")}):
                _parent, child, _rev = self._init_committed_parent_and_legacy_child(
                    temp
                )
                self.assertEqual(self._git_status(child), "")

                code, packet = _invoke_cli(
                    "update",
                    "--follow-ref",
                    "release/does-not-exist",
                    "--apply",
                    str(child),
                )
                self.assertNotEqual(code, 0)
                self.assertFalse(packet["ok"])
                self.assertEqual(
                    packet["error"]["code"], "repository_lineage.fetch_failed"
                )
                self.assertFalse((child / "litai").exists())
                self.assertFalse((child / ".litai-layout-migration-journal").exists())
                self.assertEqual(self._git_status(child), "")

    def test_post_migration_validation_failure_rolls_back_layout_migration(
        self,
    ) -> None:
        from literate_ai.adapters.project_validation import ProjectValidationError

        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory).resolve()
            with patch.dict(os.environ, {"OBJ_DIR": str(temp / "objects")}):
                _parent, child, _rev = self._init_committed_parent_and_legacy_child(
                    temp
                )
                before_manifest = (child / "literate.project.json").read_bytes()
                before_agents = (child / "AGENTS.md").read_bytes()
                self.assertEqual(self._git_status(child), "")

                with patch(
                    "literate_ai.cli.project.validate_project",
                    side_effect=ProjectValidationError(
                        "project.documentation_unreachable",
                        "simulated post-migration validation failure",
                    ),
                ):
                    code, packet = _invoke_cli(
                        "update", "--apply", "--adopt-added", str(child)
                    )

                self.assertNotEqual(code, 0)
                self.assertFalse(packet["ok"])
                self.assertEqual(
                    packet["error"]["code"], "repository_update.validation_failed"
                )
                self.assertFalse((child / "litai").exists())
                self.assertFalse((child / ".litai-layout-migration-journal").exists())
                self.assertEqual(
                    (child / "literate.project.json").read_bytes(), before_manifest
                )
                self.assertEqual((child / "AGENTS.md").read_bytes(), before_agents)
                self.assertEqual(self._git_status(child), "")


class Bug12PredecessorOriginSkillDependencyUpgradeTests(unittest.TestCase):
    """Bug 12: predecessor NVIDIA-dev origin + update-bases catalog migration."""

    def test_predecessor_origin_skill_and_dependent_upgrade_atomically(self) -> None:
        import base64
        import hashlib
        from dataclasses import replace
        from types import SimpleNamespace

        from literate_ai.adapters.project_initialization import (
            FilesystemProjectInitializationAdapter,
            discover_installed_initialization_origin,
        )
        from literate_ai.adapters.project_scaffold_placement import ScaffoldLayout
        from literate_ai.adapters.repository_catalogs import (
            InheritedCatalogFile,
            InheritedCatalogItem,
            InheritedCatalogPlan,
        )
        from literate_ai.contracts import (
            CatalogImport,
            CatalogImportFile,
            CatalogImportsFile,
            CatalogImportSource,
            ContentIdentity,
            HashAlgorithm,
            RepositoryLineage,
            RepositoryLineageNode,
            RepositoryParentReference,
            RepositoryParentSelection,
        )

        def make_skill(
            name: str, version: str, dep: tuple[str, str, bytes] | None = None
        ) -> bytes:
            text = (
                REPO_ROOT
                / "skills"
                / "specification-to-source"
                / "repository-layout"
                / "SKILL.md"
            ).read_text(encoding="utf-8")
            text = text.replace('name: "repository-layout"', f'name: "{name}"')
            text = text.replace('skill_id: "repository-layout"', f'skill_id: "{name}"')
            text = text.replace('version: "1.1.0"', f'version: "{version}"')
            if dep is not None:
                dep_id, dep_ver, dep_bytes = dep
                dep_digest = hashlib.sha256(dep_bytes).hexdigest()
                text = text.replace(
                    "dependencies: []",
                    "dependencies:\n"
                    '  - schema: "urn:literate-ai:schema:v1:skill-reference"\n'
                    f'    skill_id: "{dep_id}"\n'
                    f'    version: "{dep_ver}"\n'
                    "    identity:\n"
                    '      schema: "urn:literate-ai:schema:v1:content-identity"\n'
                    '      algorithm: "sha256"\n'
                    f'      digest: "{dep_digest}"',
                )
            return text.encode("utf-8")

        provider_184 = make_skill("fixture-portable-impl", "1.8.4")
        provider_185 = make_skill("fixture-portable-impl", "1.8.5")
        consumer_184 = make_skill(
            "fixture-elixir-app",
            "1.0.2",
            ("fixture-portable-impl", "1.8.4", provider_184),
        )
        consumer_185 = make_skill(
            "fixture-elixir-app",
            "1.0.2",
            ("fixture-portable-impl", "1.8.5", provider_185),
        )

        repo_url = "https://github.com/jordanhubbard/literate-ai"
        selection = RepositoryParentSelection.inherit(
            (RepositoryParentReference(repo_url, "release/1.2.x"),)
        )
        node_12 = RepositoryLineageNode(
            repository_url=repo_url,
            requested_revision="release/1.2.x",
            resolved_revision="2" * 40,
            project_id="literate-ai",
            project_identity=ContentIdentity(HashAlgorithm.SHA256, "a" * 64),
            parent_selection=RepositoryParentSelection.root(),
            parents=(),
        )
        lineage_12 = RepositoryLineage(selection, (node_12,), (node_12.identity,))

        node_15 = replace(
            node_12,
            resolved_revision="5" * 40,
            project_identity=ContentIdentity(HashAlgorithm.SHA256, "b" * 64),
        )
        lineage_15 = RepositoryLineage(selection, (node_15,), (node_15.identity,))

        prov_rel = "skills/specification-to-source/fixture-portable-impl/SKILL.md"
        cons_rel = "skills/specification-to-source/fixture-elixir-app/SKILL.md"

        catalog_12 = InheritedCatalogPlan(
            lineage_12,
            (
                InheritedCatalogItem(
                    "skill",
                    "specification-to-source/fixture-portable-impl",
                    node_12,
                    (InheritedCatalogFile(prov_rel, provider_184, False),),
                ),
                InheritedCatalogItem(
                    "skill",
                    "specification-to-source/fixture-elixir-app",
                    node_12,
                    (InheritedCatalogFile(cons_rel, consumer_184, False),),
                ),
            ),
        )
        catalog_15 = InheritedCatalogPlan(
            lineage_15,
            (
                InheritedCatalogItem(
                    "skill",
                    "specification-to-source/fixture-portable-impl",
                    node_15,
                    (InheritedCatalogFile(prov_rel, provider_185, False),),
                ),
                InheritedCatalogItem(
                    "skill",
                    "specification-to-source/fixture-elixir-app",
                    node_15,
                    (InheritedCatalogFile(cons_rel, consumer_185, False),),
                ),
            ),
        )

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve() / "remotedesktop"
            prev_origin = discover_installed_initialization_origin()
            FilesystemProjectInitializationAdapter(
                standard_binding_provider=lambda: None,
                initialization_origin_provider=lambda: prev_origin,
                repository_lineage_resolver=lambda _: lineage_12,
                repository_catalog_planner=lambda _: catalog_12,
            ).initialize(
                root,
                source_intelligence_provider="none",
                empty=True,
                parent_selection=selection,
                layout=ScaffoldLayout.LEGACY_ROOT_FIXTURE,
            )

            # Reproduce RemoteDesktop's exact state: the depended-on skill still
            # carries the pre-ADR-0049 `NVIDIA-dev/literate-ai.git` source ref and
            # an older digest in `.literate/imports.json`, while
            # `.literate/update-bases.json` holds the current 1.8.4 digest.
            imports = CatalogImportsFile.load(root)
            predecessor_source = CatalogImportSource(
                ref="git:ssh://git@github.com/NVIDIA-dev/literate-ai.git@" + "e" * 40,
                project_id="literate-ai",
                project_identity="sha256:" + "9" * 64,
                transitive_ancestors=(),
            )
            rewritten_imports = []
            for item in imports.imports:
                if item.name == "specification-to-source/fixture-portable-impl":
                    rewritten_imports.append(
                        CatalogImport(
                            kind=item.kind,
                            name=item.name,
                            source=predecessor_source,
                            copied_at=item.copied_at,
                            files=(
                                CatalogImportFile(
                                    path=prov_rel,
                                    identity="sha256:" + "3" * 64,
                                ),
                            ),
                        )
                    )
                else:
                    rewritten_imports.append(item)
            (root / CatalogImportsFile.PATH).write_text(
                json.dumps(
                    CatalogImportsFile(
                        tuple(rewritten_imports), imports.decisions
                    ).to_dict(),
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )

            prov_uri = "sha256:" + hashlib.sha256(provider_184).hexdigest()
            cons_uri = "sha256:" + hashlib.sha256(consumer_184).hexdigest()
            (root / ".literate" / "update-bases.json").write_text(
                json.dumps(
                    {
                        "schema": "literate-ai/update-bases@1",
                        "framework": {},
                        "catalog": {
                            prov_rel: prov_uri,
                            cons_rel: cons_uri,
                        },
                        "sources": {
                            prov_rel: f"git:{repo_url}@{'2' * 40}",
                            cons_rel: f"git:{repo_url}@{'2' * 40}",
                        },
                        "blobs": {
                            prov_uri: base64.b64encode(provider_184).decode("ascii"),
                            cons_uri: base64.b64encode(consumer_184).decode("ascii"),
                        },
                    },
                    sort_keys=True,
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )

            with (
                patch(
                    "literate_ai.cli.project._repository_fetch_provider",
                    return_value=SimpleNamespace(
                        deadline_evidence={"fixture": True},
                        update_blobs=lambda *_: {},
                    ),
                ),
                patch(
                    "literate_ai.cli.project.resolve_repository_lineage",
                    return_value=lineage_15,
                ),
                patch(
                    "literate_ai.cli.project.plan_inherited_catalogs",
                    return_value=catalog_15,
                ),
            ):
                code, packet = _invoke_cli(
                    "update", "--apply", "--adopt-added", str(root)
                )

            self.assertEqual(code, 0, packet)
            self.assertTrue(packet["ok"], packet)
            self.assertEqual(packet["result"]["mode"], "applied")
            self.assertEqual((root / "litai" / prov_rel).read_bytes(), provider_185)
            self.assertEqual((root / "litai" / cons_rel).read_bytes(), consumer_185)

            # Stale NVIDIA-dev provenance was healed to jordanhubbard/literate-ai.
            updated_imports = json.loads(
                (root / "litai" / CatalogImportsFile.PATH).read_text(encoding="utf-8")
            )
            for item in updated_imports["imports"]:
                self.assertNotIn("NVIDIA-dev", item["source"]["ref"])

            # update-bases.json remapped catalog and sources keys to litai/.
            updated_bases = json.loads(
                (root / "litai" / ".literate" / "update-bases.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertIn(f"litai/{prov_rel}", updated_bases["catalog"])
            self.assertIn(f"litai/{cons_rel}", updated_bases["catalog"])
            self.assertFalse((root / ".litai-layout-migration-journal").exists())


class Bug13UnreferencedDocumentationAssetTests(unittest.TestCase):
    """Bug 13: hold back UPSTREAM_ADDED non-Markdown assets when unreferenced."""

    def _make_pre_release_goals_repo(
        self,
        root: Path,
        *,
        customize_active_work: bool,
        include_release_policy: bool = True,
    ) -> None:
        import base64
        import hashlib

        from literate_ai.adapters.project_initialization import (
            FilesystemProjectInitializationAdapter,
            discover_installed_initialization_origin,
        )
        from literate_ai.adapters.project_scaffold_placement import ScaffoldLayout

        installed_origin = discover_installed_initialization_origin()
        FilesystemProjectInitializationAdapter(
            standard_binding_provider=lambda: None,
            initialization_origin_provider=lambda: installed_origin,
        ).initialize(
            root,
            source_intelligence_provider="none",
            empty=True,
            layout=ScaffoldLayout.LEGACY_ROOT_FIXTURE,
        )

        # Simulate a pre-1.5.0 repo where docs/roadmap/release-goals.json and
        # docs/impact-map.json (added in 1.5.2, also linked from active-work.md)
        # did not yet exist and active-work.md did not reference them.
        for added_asset in (
            root / "docs" / "roadmap" / "release-goals.json",
            root / "docs" / "impact-map.json",
        ):
            if added_asset.exists():
                added_asset.unlink()

        policy_file = root / "literate.release.json"
        if include_release_policy:
            policy = json.loads(policy_file.read_text(encoding="utf-8"))
            policy.get("contributions", {}).pop("roadmap_goal_manifest", None)
            policy_file.write_text(
                json.dumps(policy, indent=2) + "\n", encoding="utf-8"
            )
        elif policy_file.exists():
            policy_file.unlink()

        old_active_work = (
            b"# Active work\n\n"
            b"This file is the durable resumption queue.\n\n"
            b"## P0\n\n"
            b"### [ ] LEGACY-001 -- Existing work item\n\n"
            b"- **Owner:** project core\n"
            b"- **Depends on:** none\n"
        )
        active_work_file = root / "docs" / "roadmap" / "active-work.md"
        if customize_active_work:
            active_work_file.write_bytes(
                old_active_work.replace(
                    b"# Active work\n\n",
                    b"# Custom Active Work Queue\n\nLocal roadmap notes.\n\n",
                )
            )
        else:
            active_work_file.write_bytes(old_active_work)

        baseline_path = root / ".literate" / "initialization-baseline.json"
        baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
        removed_paths = {"docs/roadmap/release-goals.json", "docs/impact-map.json"}
        if not include_release_policy:
            removed_paths.add("literate.release.json")
        baseline["files"] = [
            row for row in baseline["files"] if row["path"] not in removed_paths
        ]
        for row in baseline["files"]:
            if row["path"] == "docs/roadmap/active-work.md":
                row["identity"]["digest"] = "2" * 64
        baseline_path.write_text(
            json.dumps(baseline, indent=2) + "\n", encoding="utf-8"
        )

        active_uri = "sha256:" + hashlib.sha256(old_active_work).hexdigest()
        bases_payload = {
            "schema": "literate-ai/update-bases@1",
            "framework": {"docs/roadmap/active-work.md": active_uri},
            "catalog": {},
            "sources": {},
            "blobs": (
                {}
                if customize_active_work
                else {active_uri: base64.b64encode(old_active_work).decode("ascii")}
            ),
        }
        (root / ".literate" / "update-bases.json").write_text(
            json.dumps(bases_payload, sort_keys=True, indent=2) + "\n",
            encoding="utf-8",
        )

    def test_conflicted_active_work_holds_back_unreferenced_release_goals_asset(
        self,
    ) -> None:
        from jsonschema import Draft202012Validator
        from referencing import Registry, Resource
        from referencing.jsonschema import DRAFT202012

        from literate_ai.adapters.project_validation import validate_project
        from literate_ai.contracts import ProjectUpdatePlan
        from tests.support.fixtures_test_schema_catalog import SchemaCatalog

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve() / "remotedesktop"
            self._make_pre_release_goals_repo(
                root, customize_active_work=True, include_release_policy=True
            )

            code, packet = _invoke_cli("update", "--apply", "--adopt-added", str(root))
            self.assertEqual(code, 0, packet)
            self.assertTrue(packet["ok"], packet)
            result = packet["result"]
            self.assertEqual(result["mode"], "applied")

            refused = result["framework"]["applied"]["refused"]
            self.assertIn(
                "litai/docs/roadmap/release-goals.json",
                refused.get("documentation-asset-unreferenced", []),
            )
            self.assertIn(
                "litai/docs/impact-map.json",
                refused.get("documentation-asset-unreferenced", []),
            )
            self.assertIn("hint", result["framework"]["applied"])
            self.assertIn("active-work.md", result["framework"]["applied"]["hint"])
            self.assertFalse(
                (root / "litai" / "docs" / "roadmap" / "release-goals.json").exists()
            )
            self.assertFalse((root / "litai" / "docs" / "impact-map.json").exists())
            self.assertIn(
                "Custom Active Work Queue",
                (root / "litai" / "docs" / "roadmap" / "active-work.md").read_text(
                    encoding="utf-8"
                ),
            )

            # Verify wire schema + contract round-trip for the new diagnostic code.
            from literate_ai.adapters.project_updates import (
                FilesystemProjectUpdateAdapter,
            )

            plan = FilesystemProjectUpdateAdapter(adopt_added=True).plan(root)
            plan_doc = plan.to_dict()
            parsed = ProjectUpdatePlan.from_dict(plan_doc)
            self.assertEqual(parsed, plan)
            goals_entry = next(
                item
                for item in parsed.files
                if item.path == "litai/docs/roadmap/release-goals.json"
            )
            self.assertIsNotNone(goals_entry.compatibility)
            self.assertEqual(
                goals_entry.compatibility[0],
                "project.documentation_asset_unreferenced",
            )
            catalog = SchemaCatalog()
            schema, _ = catalog.resolve(parsed.SCHEMA)
            registry = Registry().with_resources(
                (
                    uri,
                    Resource.from_contents(document, default_specification=DRAFT202012),
                )
                for uri, document in catalog.resources.items()
            )
            Draft202012Validator(schema, registry=registry).validate(plan_doc)

            validate_project(root, require_authority_review=False)

    def test_missing_release_policy_and_unreferenced_release_goals_both_held_back(
        self,
    ) -> None:
        from literate_ai.adapters.project_validation import validate_project

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve() / "kit_sample"
            self._make_pre_release_goals_repo(
                root, customize_active_work=True, include_release_policy=False
            )

            code, packet = _invoke_cli("update", "--apply", "--adopt-added", str(root))
            self.assertEqual(code, 0, packet)
            self.assertTrue(packet["ok"], packet)
            result = packet["result"]
            self.assertEqual(result["mode"], "applied")

            refused_assets = result["framework"]["applied"]["refused"].get(
                "documentation-asset-unreferenced", []
            )
            self.assertIn("litai/docs/roadmap/release-goals.json", refused_assets)
            self.assertIn("litai/literate.release.json", refused_assets)
            self.assertFalse(
                (root / "litai" / "docs" / "roadmap" / "release-goals.json").exists()
            )
            self.assertFalse((root / "litai" / "literate.release.json").exists())
            validate_project(root, require_authority_review=False)

    def test_updated_active_work_adopts_release_goals_asset_cleanly(self) -> None:
        from literate_ai.adapters.project_validation import validate_project

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve() / "lertx"
            self._make_pre_release_goals_repo(
                root, customize_active_work=False, include_release_policy=True
            )

            code, packet = _invoke_cli("update", "--apply", "--adopt-added", str(root))
            self.assertEqual(code, 0, packet)
            self.assertTrue(packet["ok"], packet)
            result = packet["result"]
            self.assertEqual(result["mode"], "applied")
            self.assertIn(
                "litai/docs/roadmap/release-goals.json",
                result["framework"]["applied"]["adopted"],
            )
            self.assertTrue(
                (root / "litai" / "docs" / "roadmap" / "release-goals.json").is_file()
            )
            self.assertIn(
                "release-goals.json",
                (root / "litai" / "docs" / "roadmap" / "active-work.md").read_text(
                    encoding="utf-8"
                ),
            )
            validate_project(root, require_authority_review=False)

    def test_asset_linked_only_from_unreachable_added_doc_is_also_held_back(
        self,
    ) -> None:
        from literate_ai.adapters.project_scaffold_placement import ScaffoldLayout
        from literate_ai.adapters.project_update_compatibility import (
            classify_documentation_compatibility,
        )
        from literate_ai.adapters.project_updates import _identity
        from literate_ai.contracts import (
            ProjectUpdateClassification,
            ProjectUpdateFile,
        )
        from literate_ai.projects import load_project

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve() / "contained"
            initialize_root(root, layout=ScaffoldLayout.DERIVED_CONTAINED)
            project = load_project(root)

            unlinked_doc = b"# Unlinked\n\nSee [spec](diagram.json).\n"
            asset = b'{"diagram": true}\n'
            doc_path = "litai/docs/user/unlinked.md"
            asset_path = "litai/docs/user/diagram.json"
            files = (
                ProjectUpdateFile(
                    asset_path,
                    ProjectUpdateClassification.UPSTREAM_ADDED,
                    None,
                    None,
                    _identity(asset),
                ),
                ProjectUpdateFile(
                    doc_path,
                    ProjectUpdateClassification.UPSTREAM_ADDED,
                    None,
                    None,
                    _identity(unlinked_doc),
                ),
            )
            classified = classify_documentation_compatibility(
                project,
                files,
                {doc_path: unlinked_doc, asset_path: asset},
                adopt_added=True,
            )
            by_path = {item.path: item for item in classified}
            self.assertEqual(
                by_path[doc_path].compatibility[0],
                "project.documentation_unreachable",
            )
            self.assertEqual(
                by_path[asset_path].compatibility[0],
                "project.documentation_asset_unreferenced",
            )


class Bug14LegacyInitBaselineCatalogUpgradeTests(unittest.TestCase):
    """Bug 14: 1.0/1.1 initialization-baseline catalog recovery + conflict safety."""

    def setUp(self) -> None:
        from dataclasses import replace

        from literate_ai.adapters.project_initialization import (
            discover_installed_initialization_origin,
        )
        from literate_ai.adapters.project_updates import (
            FilesystemProjectUpdateAdapter,
        )

        # The fixtures record the canonical repository as the project's origin.
        # The installed origin follows the checkout's Git remote, so state it
        # explicitly: otherwise `update` refuses when run from a fork.
        self.installed_origin = replace(
            discover_installed_initialization_origin(),
            repository_url="https://github.com/jordanhubbard/literate-ai",
        )
        provider = patch.dict(
            FilesystemProjectUpdateAdapter.__init__.__kwdefaults__,
            {"origin_provider": lambda: self.installed_origin},
        )
        provider.start()
        self.addCleanup(provider.stop)

    def _make_skill(
        self,
        name: str,
        version: str,
        dep: tuple[str, str, bytes] | None = None,
        *,
        extra_note: str = "",
    ) -> bytes:
        import hashlib

        text = (
            REPO_ROOT
            / "skills"
            / "specification-to-source"
            / "repository-layout"
            / "SKILL.md"
        ).read_text(encoding="utf-8")
        text = text.replace('name: "repository-layout"', f'name: "{name}"')
        text = text.replace('skill_id: "repository-layout"', f'skill_id: "{name}"')
        text = text.replace('version: "1.1.0"', f'version: "{version}"')
        if dep is not None:
            dep_id, dep_ver, dep_bytes = dep
            dep_digest = hashlib.sha256(dep_bytes).hexdigest()
            text = text.replace(
                "dependencies: []",
                "dependencies:\n"
                '  - schema: "urn:literate-ai:schema:v1:skill-reference"\n'
                f'    skill_id: "{dep_id}"\n'
                f'    version: "{dep_ver}"\n'
                "    identity:\n"
                '      schema: "urn:literate-ai:schema:v1:content-identity"\n'
                '      algorithm: "sha256"\n'
                f'      digest: "{dep_digest}"',
            )
        if extra_note:
            text = text + f"\n{extra_note}\n"
        return text.encode("utf-8")

    def _make_legacy_v110_repo(
        self,
        root: Path,
        *,
        provider_v182: bytes,
        provider_v185: bytes,
        elixir_v185: bytes,
        customize_provider: bool,
    ):
        import hashlib
        from dataclasses import replace

        from literate_ai.adapters.project_initialization import (
            INITIALIZATION_BASELINE_FILE,
            INITIALIZATION_ORIGIN_FILE,
            FilesystemProjectInitializationAdapter,
        )
        from literate_ai.adapters.project_scaffold_placement import ScaffoldLayout
        from literate_ai.adapters.repository_catalogs import (
            InheritedCatalogFile,
            InheritedCatalogItem,
            InheritedCatalogPlan,
        )
        from literate_ai.contracts import (
            CatalogImportsFile,
            ContentIdentity,
            HashAlgorithm,
            ProjectInitializationBaseline,
            ProjectInitializationBaselineFile,
            ProjectInitializationOrigin,
            RepositoryLineage,
            RepositoryLineageNode,
            RepositoryParentReference,
            RepositoryParentSelection,
            canonical_json_bytes,
        )

        # Simulate a 1.1.0-era project initialized from NVIDIA-dev/literate-ai
        # and reparented to jordanhubbard/literate-ai#release/1.5.x, with NO
        # `.literate/update-bases.json` and an EMPTY `.literate/imports.json`.
        legacy_origin = ProjectInitializationOrigin(
            repository_url="https://github.com/NVIDIA-dev/literate-ai",
            git_revision="663da09c92546955cc1893d1167a6dca9faa9c5e",
            distribution_name="literate-ai",
            distribution_version="1.1.0",
        )
        successor_url = "https://github.com/jordanhubbard/literate-ai"
        selection = RepositoryParentSelection.inherit(
            (RepositoryParentReference(successor_url, "release/1.5.x"),)
        )
        node_11 = RepositoryLineageNode(
            repository_url=successor_url,
            requested_revision="release/1.5.x",
            resolved_revision="1" * 40,
            project_id="literate-ai",
            project_identity=ContentIdentity(HashAlgorithm.SHA256, "a" * 64),
            parent_selection=RepositoryParentSelection.root(),
            parents=(),
        )
        lineage_11 = RepositoryLineage(selection, (node_11,), (node_11.identity,))
        node_15 = replace(
            node_11,
            resolved_revision="5" * 40,
            project_identity=ContentIdentity(HashAlgorithm.SHA256, "b" * 64),
        )
        lineage_15 = RepositoryLineage(selection, (node_15,), (node_15.identity,))

        prov_rel = "skills/specification-to-source/fixture-portable-impl/SKILL.md"
        elixir_rel = "skills/specification-to-source/fixture-elixir-app/SKILL.md"

        FilesystemProjectInitializationAdapter(
            standard_binding_provider=lambda: None,
            initialization_origin_provider=lambda: legacy_origin,
            repository_lineage_resolver=lambda _: lineage_11,
            repository_catalog_planner=lambda _: InheritedCatalogPlan(lineage_11, ()),
        ).initialize(
            root,
            source_intelligence_provider="none",
            empty=True,
            parent_selection=selection,
            layout=ScaffoldLayout.LEGACY_ROOT_FIXTURE,
        )

        # Write v1.8.2 provider skill on disk and record its exact v1.8.2 digest
        # in `.literate/initialization-baseline.json` (canonical JSON), while
        # keeping `.literate/imports.json` empty and removing update-bases.json.
        prov_disk = root / prov_rel
        prov_disk.parent.mkdir(parents=True, exist_ok=True)
        prov_disk.write_bytes(
            provider_v182 + b"\nLocal custom rule.\n"
            if customize_provider
            else provider_v182
        )

        baseline_path = root / INITIALIZATION_BASELINE_FILE
        baseline = ProjectInitializationBaseline.from_dict(
            json.loads(baseline_path.read_text(encoding="utf-8"))
        )
        origin_path = root / INITIALIZATION_ORIGIN_FILE
        origin_record = ProjectInitializationOrigin.from_dict(
            json.loads(origin_path.read_text(encoding="utf-8"))
        )
        updated_files = tuple(
            sorted(
                (
                    *(item for item in baseline.files if item.path != prov_rel),
                    ProjectInitializationBaselineFile(
                        prov_rel,
                        len(provider_v182),
                        ContentIdentity(
                            HashAlgorithm.SHA256,
                            hashlib.sha256(provider_v182).hexdigest(),
                        ),
                    ),
                ),
                key=lambda row: row.path,
            )
        )
        updated_baseline = ProjectInitializationBaseline(
            origin_identity=origin_record.identity,
            template_protocol=baseline.template_protocol,
            files=updated_files,
            profile=baseline.profile,
        )
        baseline_path.write_bytes(
            canonical_json_bytes(updated_baseline.to_dict()) + b"\n"
        )

        # Empty imports.json and no update-bases.json (exact 1.1.0 era state).
        (root / CatalogImportsFile.PATH).write_text(
            json.dumps(CatalogImportsFile((), ()).to_dict(), indent=2) + "\n",
            encoding="utf-8",
        )
        update_bases_path = root / ".literate" / "update-bases.json"
        if update_bases_path.exists():
            update_bases_path.unlink()

        catalog_15 = InheritedCatalogPlan(
            lineage_15,
            (
                InheritedCatalogItem(
                    "skill",
                    "specification-to-source/fixture-portable-impl",
                    node_15,
                    (InheritedCatalogFile(prov_rel, provider_v185, False),),
                ),
                InheritedCatalogItem(
                    "skill",
                    "specification-to-source/fixture-elixir-app",
                    node_15,
                    (InheritedCatalogFile(elixir_rel, elixir_v185, False),),
                ),
            ),
        )
        return lineage_15, catalog_15, prov_rel, elixir_rel

    def test_legacy_v110_unmodified_baseline_skill_and_dependent_adopt_cleanly(
        self,
    ) -> None:
        from types import SimpleNamespace

        from literate_ai.adapters.project_validation import validate_project
        from literate_ai.contracts import CatalogImportsFile

        provider_182 = self._make_skill("fixture-portable-impl", "1.8.2")
        provider_185 = self._make_skill(
            "fixture-portable-impl", "1.8.5", extra_note="Updated for 1.5.x."
        )
        elixir_185 = self._make_skill(
            "fixture-elixir-app",
            "1.0.2",
            ("fixture-portable-impl", "1.8.5", provider_185),
        )

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve() / "kit_sample"
            lineage_15, catalog_15, prov_rel, elixir_rel = self._make_legacy_v110_repo(
                root,
                provider_v182=provider_182,
                provider_v185=provider_185,
                elixir_v185=elixir_185,
                customize_provider=False,
            )

            with (
                patch(
                    "literate_ai.cli.project._repository_fetch_provider",
                    return_value=SimpleNamespace(
                        deadline_evidence={"fixture": True},
                        update_blobs=lambda *_: {},
                    ),
                ),
                patch(
                    "literate_ai.cli.project.resolve_repository_lineage",
                    return_value=lineage_15,
                ),
                patch(
                    "literate_ai.cli.project.plan_inherited_catalogs",
                    return_value=catalog_15,
                ),
            ):
                code, packet = _invoke_cli(
                    "update", "--apply", "--adopt-added", str(root)
                )

            self.assertEqual(code, 0, packet)
            self.assertTrue(packet["ok"], packet)
            result = packet["result"]
            self.assertEqual(result["mode"], "applied")

            # Unmodified 1.1.0 baseline skill upgraded atomically with new dependent.
            self.assertEqual((root / "litai" / prov_rel).read_bytes(), provider_185)
            self.assertEqual((root / "litai" / elixir_rel).read_bytes(), elixir_185)
            self.assertIn(
                f"litai/{prov_rel}", result["repository_lineage"]["applied"]["applied"]
            )
            self.assertIn(
                f"litai/{elixir_rel}",
                result["repository_lineage"]["applied"]["adopted"],
            )

            # Non-catalog baseline files absent from parent catalog were NOT removed.
            self.assertTrue((root / "litai" / "SKILL.md").is_file())
            self.assertTrue((root / "litai" / "literate.project.json").is_file())

            # Provenance and update-bases are now populated for future updates.
            updated_imports = json.loads(
                (root / "litai" / CatalogImportsFile.PATH).read_text(encoding="utf-8")
            )
            imported_names = {item["name"] for item in updated_imports["imports"]}
            self.assertIn(
                "specification-to-source/fixture-portable-impl", imported_names
            )
            self.assertIn("specification-to-source/fixture-elixir-app", imported_names)
            updated_bases = json.loads(
                (root / "litai" / ".literate" / "update-bases.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertIn(f"litai/{prov_rel}", updated_bases["catalog"])
            self.assertIn(f"litai/{elixir_rel}", updated_bases["catalog"])
            self.assertFalse((root / ".litai-layout-migration-journal").exists())

            validate_project(root, require_authority_review=False)

    def test_genuinely_conflicted_depended_on_skill_never_crashes_validation(
        self,
    ) -> None:
        from types import SimpleNamespace

        from literate_ai.adapters import project_updates
        from literate_ai.adapters.project_initialization import (
            FilesystemProjectInitializationAdapter,
        )
        from literate_ai.adapters.project_scaffold_placement import ScaffoldLayout
        from literate_ai.adapters.project_validation import validate_project
        from literate_ai.adapters.repository_updates import (
            FilesystemRepositoryUpdateAdapter,
            RepositoryUpdateError,
        )

        provider_182 = self._make_skill("fixture-portable-impl", "1.8.2")
        provider_185 = self._make_skill(
            "fixture-portable-impl", "1.8.5", extra_note="Updated for 1.5.x."
        )
        elixir_185 = self._make_skill(
            "fixture-elixir-app",
            "1.0.2",
            ("fixture-portable-impl", "1.8.5", provider_185),
        )

        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory).resolve()

            # Part A: Parent-lineage catalog conflict on depended-on skill.
            root = temp / "customized_lineage"
            lineage_15, catalog_15, prov_rel, elixir_rel = self._make_legacy_v110_repo(
                root,
                provider_v182=provider_182,
                provider_v185=provider_185,
                elixir_v185=elixir_185,
                customize_provider=True,
            )
            local_custom_provider = (root / prov_rel).read_bytes()

            # 1. `litai update --apply --adopt-added` fails closed BEFORE any catalog
            #    writes or `validate_project`, rolls back layout migration cleanly, and
            #    emits an actionable message naming the conflicted dependency.
            with (
                patch(
                    "literate_ai.cli.project._repository_fetch_provider",
                    return_value=SimpleNamespace(
                        deadline_evidence={"fixture": True},
                        update_blobs=lambda *_: {},
                    ),
                ),
                patch(
                    "literate_ai.cli.project.resolve_repository_lineage",
                    return_value=lineage_15,
                ),
                patch(
                    "literate_ai.cli.project.plan_inherited_catalogs",
                    return_value=catalog_15,
                ),
                patch(
                    "literate_ai.cli.project.validate_project",
                    side_effect=AssertionError(
                        "incompatible catalog update reached validate_project"
                    ),
                ),
            ):
                code, packet = _invoke_cli(
                    "update", "--apply", "--adopt-added", str(root)
                )

            self.assertNotEqual(code, 0)
            self.assertFalse(packet["ok"])
            self.assertEqual(
                packet["error"]["code"], "project.skill_dependency_identity_mismatch"
            )
            self.assertIn(f"litai/{prov_rel}", packet["error"]["message"])
            self.assertIn("--take-upstream", packet["error"]["message"])
            self.assertFalse((root / "litai").exists())
            self.assertFalse((root / ".litai-layout-migration-journal").exists())
            self.assertEqual((root / prov_rel).read_bytes(), local_custom_provider)

            # 2. Direct `FilesystemRepositoryUpdateAdapter.apply(..., adopt_added=True)`
            #    also fails closed BEFORE writing files or calling `validate_project`.
            adapter = FilesystemRepositoryUpdateAdapter(
                lineage_resolver=lambda _: lineage_15,
                catalog_planner=lambda _: catalog_15,
            )
            planned = adapter.plan(root)
            with (
                patch(
                    "literate_ai.adapters.repository_updates.validate_project",
                    side_effect=AssertionError(
                        "direct apply wrote incompatible skills before validate_project"
                    ),
                ),
                self.assertRaises(RepositoryUpdateError) as raised,
            ):
                adapter.apply(root, planned, adopt_added=True)
            self.assertEqual(
                raised.exception.code, "project.skill_dependency_identity_mismatch"
            )
            self.assertEqual((root / prov_rel).read_bytes(), local_custom_provider)
            self.assertFalse((root / elixir_rel).exists())

            # 3. `litai update --apply` (without `--adopt-added`) preserves the
            #    customized skill, applies safe updates, and passes `validate_project`.
            with (
                patch(
                    "literate_ai.cli.project._repository_fetch_provider",
                    return_value=SimpleNamespace(
                        deadline_evidence={"fixture": True},
                        update_blobs=lambda *_: {},
                    ),
                ),
                patch(
                    "literate_ai.cli.project.resolve_repository_lineage",
                    return_value=lineage_15,
                ),
                patch(
                    "literate_ai.cli.project.plan_inherited_catalogs",
                    return_value=catalog_15,
                ),
            ):
                safe_code, safe_packet = _invoke_cli("update", "--apply", str(root))

            self.assertEqual(safe_code, 0, safe_packet)
            self.assertTrue(safe_packet["ok"], safe_packet)
            self.assertEqual(
                (root / "litai" / prov_rel).read_bytes(), local_custom_provider
            )
            self.assertFalse((root / "litai" / elixir_rel).exists())
            validate_project(root, require_authority_review=False)

            # Part B: Framework-template addition when depended-on skill is locally
            # customized (no parent lineage) holds back dependent skill cleanly.
            fw_root = temp / "customized_framework"
            installed_origin = self.installed_origin
            FilesystemProjectInitializationAdapter(
                standard_binding_provider=lambda: None,
                initialization_origin_provider=lambda: installed_origin,
            ).initialize(
                fw_root,
                source_intelligence_provider="none",
                empty=True,
                layout=ScaffoldLayout.DERIVED_CONTAINED,
            )
            fw_prov = f"litai/{prov_rel}"
            fw_elixir = f"litai/{elixir_rel}"
            (fw_root / fw_prov).parent.mkdir(parents=True, exist_ok=True)
            (fw_root / fw_prov).write_bytes(provider_182 + b"\nLocal custom rule.\n")

            orig_template = project_updates._upstream_template

            def patched_template(paths, **kwargs):
                return orig_template(paths, **kwargs) | {
                    fw_prov: provider_185,
                    fw_elixir: elixir_185,
                }

            with (
                patch.object(
                    project_updates, "_upstream_template", side_effect=patched_template
                ),
                patch(
                    "literate_ai.adapters.project_update_apply._upstream_template",
                    side_effect=patched_template,
                ),
            ):
                fw_code, fw_packet = _invoke_cli(
                    "update", "--apply", "--adopt-added", str(fw_root)
                )

            self.assertEqual(fw_code, 0, fw_packet)
            self.assertTrue(fw_packet["ok"], fw_packet)
            refused = fw_packet["result"]["framework"]["applied"]["refused"]
            self.assertIn(fw_elixir, refused.get("dependency-incompatible", []))
            self.assertFalse((fw_root / fw_elixir).exists())
            self.assertIn(b"Local custom rule.", (fw_root / fw_prov).read_bytes())
            validate_project(fw_root, require_authority_review=False)


class Bug15And16ConvertedLegacyShimContainedUpdateTests(unittest.TestCase):
    """Bugs 15 & 16: contained litai/ migration + update preserves shim & inputs."""

    def _make_converted_legacy_root_project(
        self,
        root: Path,
        *,
        customize_wrapper_component: bool,
        add_custom_component: bool = False,
    ) -> None:
        import hashlib

        from literate_ai.adapters.component_lock_application import (
            update_component_lock,
        )
        from literate_ai.adapters.harness_inventory import legacy_shim_authority
        from literate_ai.adapters.project_initialization import (
            INITIALIZATION_BASELINE_FILE,
            INITIALIZATION_ORIGIN_FILE,
            FilesystemProjectInitializationAdapter,
            discover_installed_initialization_origin,
        )
        from literate_ai.adapters.project_scaffold_placement import ScaffoldLayout
        from literate_ai.contracts import (
            ContentIdentity,
            HashAlgorithm,
            ProjectInitializationBaseline,
            ProjectInitializationBaselineFile,
            ProjectInitializationOrigin,
            canonical_json_bytes,
        )

        installed_origin = discover_installed_initialization_origin()
        FilesystemProjectInitializationAdapter(
            standard_binding_provider=lambda: None,
            initialization_origin_provider=lambda: installed_origin,
        ).initialize(
            root,
            flavor_selectors=(
                "+flavor://literate-ai/lang-python",
                "+flavor://literate-ai/os-macos",
                "+flavor://literate-ai/build-make",
            ),
            source_intelligence_provider="none",
            empty=True,
            layout=ScaffoldLayout.LEGACY_ROOT_FIXTURE,
        )

        # Replace build-make with the legacy shim build Flavor in defaults
        # (matching `litai init --convert`) and add optional per-component selectors.
        manifest_path = root / "literate.project.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        default_selectors = [
            selector
            for selector in manifest.get("default_flavor_selectors", [])
            if selector != "+flavor://literate-ai/build-make"
        ]
        if "+flavor://legacy-adoption/build-legacy-shim" not in default_selectors:
            default_selectors.append("+flavor://legacy-adoption/build-legacy-shim")
        manifest["default_flavor_selectors"] = default_selectors
        if add_custom_component:
            manifest["component_flavor_selectors"] = {
                "components/sample-ext": [
                    "-flavor://legacy-adoption/build-legacy-shim",
                    "+flavor://literate-ai/build-make",
                ]
            }
        manifest_path.write_text(
            json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
        )

        # Materialize retained implementation + conversion evidence + shim authority.
        impl_dir = root / "components" / "legacy-project-wrapper" / "implementation"
        impl_dir.mkdir(parents=True, exist_ok=True)
        (impl_dir / "Makefile").write_text("all:\n\t@true\n", encoding="utf-8")
        (root / ".literate" / "harness-inventory.json").write_text(
            json.dumps({"schema": "literate-ai/harness-inventory@1", "commands": {}})
            + "\n",
            encoding="utf-8",
        )
        (root / ".literate" / "legacy-lift-shift.json").write_text(
            json.dumps(
                {
                    "schema": "literate-ai/legacy-lift-shift@1",
                    "state": "passed",
                    "implementation_directory": (
                        "components/legacy-project-wrapper/implementation"
                    ),
                }
            )
            + "\n",
            encoding="utf-8",
        )
        (root / "litai.harness.mk").write_text("build:\n\t@true\n", encoding="utf-8")

        shim_files = legacy_shim_authority(
            {"commands": {}, "stages": []},
            {"phases": []},
            wrapper_component="components/legacy-project-wrapper",
        )
        baseline_entries: dict[str, bytes] = {}
        for rel, content in shim_files.items():
            raw = content.encode("utf-8")
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
            baseline_entries[rel] = raw

        # Optionally add a second project-owned Component referencing a local skill
        # whose URI uses root-relative `skills/...` and whose digest is in baseline.
        if add_custom_component:
            custom_skill_rel = "skills/specification-to-source/custom-ext/SKILL.md"
            custom_skill_text = (
                REPO_ROOT
                / "skills"
                / "specification-to-source"
                / "repository-layout"
                / "SKILL.md"
            ).read_text(encoding="utf-8")
            custom_skill_text = custom_skill_text.replace(
                'name: "repository-layout"', 'name: "custom-ext"'
            ).replace('skill_id: "repository-layout"', 'skill_id: "custom-ext"')
            custom_skill_bytes = custom_skill_text.encode("utf-8")
            (root / custom_skill_rel).parent.mkdir(parents=True, exist_ok=True)
            (root / custom_skill_rel).write_bytes(custom_skill_bytes)
            baseline_entries[custom_skill_rel] = custom_skill_bytes

            custom_comp_rel = "components/sample-ext/component.md"
            custom_comp_text = (
                "---\n"
                "namespace: custom-ext\n"
                "version: 1.0.0\n"
                "display_name: Custom Extension\n"
                "profiles:\n"
                "  - application\n"
                "sample: false\n"
                "provides:\n"
                "  - name: custom.ext\n"
                "    version: 1.0.0\n"
                "requires: []\n"
                "authoring_inputs:\n"
                "  - kind: specification-to-source-skill\n"
                f"    uri: {custom_skill_rel}\n"
                "workflow_definition: workflows/legacy-adoption/workflow.md\n"
                "routing_policy: routing/legacy-adoption.json\n"
                "flavor_slots: []\n"
                "entrypoints: []\n"
                "acceptance_contracts: []\n"
                "source_dependencies: []\n"
                "---\n"
                "# Custom Extension\n\n"
                "Local extension Component referencing a project-owned skill.\n"
            )
            (root / custom_comp_rel).parent.mkdir(parents=True, exist_ok=True)
            (root / custom_comp_rel).write_text(custom_comp_text, encoding="utf-8")

        # Generate a real committed component.lock.json for legacy-project-wrapper.
        wrapper_root = root / "components" / "legacy-project-wrapper"
        update_component_lock(wrapper_root, target_name="host")
        lock_rel = "components/legacy-project-wrapper/component.lock.json"
        audit_rel = (
            "components/legacy-project-wrapper/component.resolution-audit.host.json"
        )
        baseline_entries[lock_rel] = (root / lock_rel).read_bytes()
        baseline_entries[audit_rel] = (root / audit_rel).read_bytes()

        # Record all shim + lock files in initialization-baseline.json, matching
        # `litai init --convert` on RemoteDesktop and kit-sample-extensions-internal.
        baseline_path = root / INITIALIZATION_BASELINE_FILE
        origin_path = root / INITIALIZATION_ORIGIN_FILE
        baseline = ProjectInitializationBaseline.from_dict(
            json.loads(baseline_path.read_text(encoding="utf-8"))
        )
        origin_record = ProjectInitializationOrigin.from_dict(
            json.loads(origin_path.read_text(encoding="utf-8"))
        )
        by_path = {item.path: item for item in baseline.files}
        for rel, raw in baseline_entries.items():
            by_path[rel] = ProjectInitializationBaselineFile(
                rel,
                len(raw),
                ContentIdentity(HashAlgorithm.SHA256, hashlib.sha256(raw).hexdigest()),
            )
        updated_baseline = ProjectInitializationBaseline(
            origin_identity=origin_record.identity,
            template_protocol=baseline.template_protocol,
            files=tuple(sorted(by_path.values(), key=lambda row: row.path)),
            profile=baseline.profile,
        )
        baseline_path.write_bytes(
            canonical_json_bytes(updated_baseline.to_dict()) + b"\n"
        )

        # In kit-sample-extensions-internal, wrapper component.md was customized
        # after init while its skill/workflow/routing/flavor stayed at baseline.
        if customize_wrapper_component:
            wrapper_md = wrapper_root / "component.md"
            wrapper_md.write_text(
                wrapper_md.read_text(encoding="utf-8")
                + "\nLocal wrapper provenance note.\n",
                encoding="utf-8",
            )

    def test_bug15_converted_unmodified_wrapper_survives_migration_and_update(
        self,
    ) -> None:
        from literate_ai.adapters.project_updates import (
            _retained_legacy_shim_authority_paths,
        )
        from literate_ai.adapters.project_validation import (
            ProjectValidationError,
            validate_project,
        )

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve() / "remotedesktop"
            self._make_converted_legacy_root_project(
                root, customize_wrapper_component=False
            )

            code, packet = _invoke_cli("update", "--apply", "--adopt-added", str(root))
            self.assertEqual(code, 0, packet)
            self.assertTrue(packet["ok"], packet)
            self.assertEqual(packet["result"]["mode"], "applied")

            # All 6 conversion-shim authority files + lock must survive under litai/,
            # while retained implementation stays untouched at its root coordinate.
            expected_files = (
                "litai/components/legacy-project-wrapper/component.md",
                "litai/components/legacy-project-wrapper/component.lock.json",
                "litai/flavors/legacy-project-shim/flavor.md",
                "litai/flavors/legacy-project-shim/openspec/spec.md",
                "litai/workflows/legacy-adoption/workflow.md",
                "litai/routing/legacy-adoption.json",
                "litai/skills/specification-to-source/legacy-project-shim/SKILL.md",
                "components/legacy-project-wrapper/implementation/Makefile",
            )
            for rel in expected_files:
                self.assertTrue((root / rel).is_file(), f"missing {rel}")

            validate_project(root, require_authority_review=False)

            protected = _retained_legacy_shim_authority_paths(
                root, preserve_evidence=True
            )
            self.assertIn(
                "litai/components/legacy-project-wrapper/component.md", protected
            )
            self.assertIn("litai/flavors/legacy-project-shim/flavor.md", protected)
            self.assertIn(
                "litai/flavors/legacy-project-shim/openspec/spec.md", protected
            )
            self.assertIn(
                "litai/components/legacy-project-wrapper/component.lock.json",
                protected,
            )

            # Second update is cleanly idempotent.
            second_code, second_packet = _invoke_cli(
                "update", "--apply", "--adopt-added", str(root)
            )
            self.assertEqual(second_code, 0, second_packet)
            self.assertTrue(second_packet["ok"], second_packet)

            # Fail-closed integrity: a genuinely orphaned/tampered lock whose Component
            # coordinate does not exist still fails with
            # graph.flavor_selection_unresolved.
            lock_path = (
                root
                / "litai"
                / "components"
                / "legacy-project-wrapper"
                / "component.lock.json"
            )
            tampered = json.loads(lock_path.read_text(encoding="utf-8"))
            tampered["nodes"][0]["revision"]["coordinate"]["name"] = (
                "nonexistent-wrapper"
            )
            lock_path.write_text(
                json.dumps(tampered, indent=2) + "\n", encoding="utf-8"
            )
            with self.assertRaises(ProjectValidationError) as raised:
                validate_project(root, require_authority_review=False)
            self.assertEqual(raised.exception.code, "graph.flavor_selection_unresolved")

            # Phase 2 native rewrite removing a contained dependent retires protection.
            (root / "litai" / "workflows" / "legacy-adoption" / "workflow.md").unlink()
            self.assertEqual(
                _retained_legacy_shim_authority_paths(root, preserve_evidence=True),
                frozenset(),
            )

    def test_bug16_contained_component_skills_and_selectors_survive_update(
        self,
    ) -> None:
        from literate_ai.adapters.project_validation import validate_project
        from literate_ai.projects import load_project

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve() / "kit_sample"
            self._make_converted_legacy_root_project(
                root,
                customize_wrapper_component=True,
                add_custom_component=True,
            )

            code, packet = _invoke_cli("update", "--apply", "--adopt-added", str(root))
            self.assertEqual(code, 0, packet)
            self.assertTrue(packet["ok"], packet)
            self.assertEqual(packet["result"]["mode"], "applied")

            # Both legacy-project-shim and custom-ext skills (plus workflow, routing,
            # and flavor) survived update despite logical `skills/...` URIs.
            for rel in (
                "litai/components/legacy-project-wrapper/component.md",
                "litai/components/sample-ext/component.md",
                "litai/skills/specification-to-source/legacy-project-shim/SKILL.md",
                "litai/skills/specification-to-source/custom-ext/SKILL.md",
                "litai/workflows/legacy-adoption/workflow.md",
                "litai/routing/legacy-adoption.json",
                "litai/flavors/legacy-project-shim/flavor.md",
                "litai/flavors/legacy-project-shim/openspec/spec.md",
            ):
                self.assertTrue((root / rel).is_file(), f"missing {rel}")

            # component_flavor_selectors keys were migrated to litai/components/...
            project = load_project(root)
            self.assertIn(
                "litai/components/sample-ext",
                project.definition.component_flavor_selectors,
            )
            self.assertNotIn(
                "components/sample-ext",
                project.definition.component_flavor_selectors,
            )
            self.assertEqual(
                project.flavor_selectors_for(root / "litai/components/sample-ext"),
                (
                    "-flavor://legacy-adoption/build-legacy-shim",
                    "+flavor://literate-ai/build-make",
                ),
            )

            validate_project(root, require_authority_review=False)

            # Second update is cleanly idempotent.
            second_code, second_packet = _invoke_cli(
                "update", "--apply", "--adopt-added", str(root)
            )
            self.assertEqual(second_code, 0, second_packet)
            self.assertTrue(second_packet["ok"], second_packet)


if __name__ == "__main__":
    unittest.main()
