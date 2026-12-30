"""Changed-file discovery against real Git repositories and impact globs."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from literate_ai import documentation_impact
from literate_ai.documentation_impact import (
    DOCUMENTATION_IMPACT_MAP_SCHEMA,
    DocumentationImpactError,
    discover_changed_files,
    glob_matches,
    validate_impact_map,
)


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        (
            "git",
            "-c",
            "user.name=Impact Test",
            "-c",
            "user.email=test@example.test",
            "-c",
            "core.hooksPath=.git/no-test-hooks",
            "-c",
            "commit.gpgsign=false",
            *args,
        ),
        cwd=root,
        capture_output=True,
        check=True,
        text=True,
    ).stdout.strip()


def _commit_all(root: Path, message: str) -> None:
    _git(root, "add", "--all")
    _git(root, "commit", "-m", message)


class DocumentationChangedFilesTests(unittest.TestCase):
    def setUp(self) -> None:
        # The managed test temp directory may itself be inside the framework repo.
        self.enterContext(
            patch.object(documentation_impact, "discover_project", lambda _path: None)
        )

    def _make_repo(self) -> Path:
        if shutil.which("git") is None:
            self.skipTest("Git is unavailable")
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        _git(root, "-c", "init.templateDir=", "init", "--initial-branch=feature")
        return root

    def test_explicit_base_combines_pr_diff_and_each_local_layer(self) -> None:
        repo = self._make_repo()
        (repo / ".gitignore").write_text("ignored.tmp\n", encoding="utf-8")
        (repo / ".old").write_text("rename me\n", encoding="utf-8")
        (repo / "deleted.py").touch()
        (repo / "cancelled.py").write_text("HEAD\n", encoding="utf-8")
        _commit_all(repo, "initial")

        _git(repo, "switch", "-c", "target")
        (repo / "target-only.py").touch()
        _commit_all(repo, "separate change on target")
        _git(repo, "switch", "feature")
        (repo / ".old").rename(repo / ".renamed")
        (repo / "première étape.py").touch()
        _commit_all(repo, "first PR commit")
        (repo / "second.py").touch()
        _commit_all(repo, "second PR commit")

        (repo / ".staged").touch()
        (repo / "cancelled.py").write_text("stage this\n", encoding="utf-8")
        _git(repo, "add", ".staged", "cancelled.py")
        (repo / "cancelled.py").write_text("HEAD\n", encoding="utf-8")
        (repo / "deleted.py").unlink()
        (repo / ".untracked with spaces").touch()
        (repo / "ignored.tmp").touch()

        self.assertEqual(
            discover_changed_files(repo, base_ref="target"),
            (
                ".old",
                ".renamed",
                ".staged",
                ".untracked with spaces",
                "cancelled.py",
                "deleted.py",
                "première étape.py",
                "second.py",
            ),
        )

    def test_local_default_prefers_uncommitted_then_last_commit(self) -> None:
        repo = self._make_repo()
        (repo / "initial.py").touch()
        _commit_all(repo, "initial")
        self.assertEqual(discover_changed_files(repo), ())

        (repo / ".last.py").touch()
        _commit_all(repo, "last commit")
        self.assertEqual(discover_changed_files(repo), (".last.py",))

        (repo / ".work tree").touch()
        _git(repo, "mv", "initial.py", "staged.py")
        self.assertEqual(
            discover_changed_files(repo), (".work tree", "initial.py", "staged.py")
        )

    def test_unborn_repository_reports_local_files(self) -> None:
        repo = self._make_repo()
        self.assertEqual(discover_changed_files(repo), ())
        (repo / ".staged").touch()
        _git(repo, "add", ".staged")
        (repo / ".untracked").touch()
        self.assertEqual(discover_changed_files(repo), (".staged", ".untracked"))

    @unittest.skipIf(os.name == "nt", "Windows does not allow these names")
    def test_git_does_not_quote_split_or_strip_names(self) -> None:
        repo = self._make_repo()
        (repo / " nested\nname ").touch()
        _commit_all(repo, "name with whitespace")
        (repo / "untracked\n name").touch()
        self.assertEqual(
            discover_changed_files(repo, base_ref="HEAD"), ("untracked\n name",)
        )
        (repo / " nested\nname ").unlink()
        self.assertEqual(
            discover_changed_files(repo, base_ref="HEAD"),
            (
                " nested\nname ",
                "untracked\n name",
            ),
        )

    def test_empty_pr_delta_excludes_changes_from_ahead_of_head(self) -> None:
        repo = self._make_repo()
        (repo / "initial.py").touch()
        _commit_all(repo, "initial")
        _git(repo, "switch", "-c", "target")
        (repo / "target-only.py").touch()
        _commit_all(repo, "only on target")
        _git(repo, "switch", "feature")

        self.assertEqual(discover_changed_files(repo, base_ref="target"), ())

    def test_invalid_base_is_a_structured_failure(self) -> None:
        for base_ref in ("no-such-ref", "", "HEAD^{tree}", "--help"):
            with self.subTest(base_ref=base_ref):
                repo = self._make_repo()
                _git(repo, "commit", "--allow-empty", "-m", "initial")
                with self.assertRaises(DocumentationImpactError) as error:
                    discover_changed_files(repo, base_ref=base_ref)
                self.assertEqual(error.exception.code, "docs.git_base_invalid")

    def test_unrelated_base_is_a_structured_failure(self) -> None:
        repo = self._make_repo()
        _git(repo, "commit", "--allow-empty", "-m", "initial")
        _git(repo, "switch", "--orphan", "unrelated")
        _git(repo, "commit", "--allow-empty", "-m", "independent root")
        with self.assertRaises(DocumentationImpactError) as error:
            discover_changed_files(repo, base_ref="feature")
        self.assertEqual(error.exception.code, "docs.git_failed")

    def test_local_source_archive_does_not_require_git_repository(self) -> None:
        tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        with patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": str(tmp_path.parent)}):
            self.assertEqual(discover_changed_files(tmp_path), ())

    def test_failed_local_diff_is_not_an_empty_selection(self) -> None:
        repo = self._make_repo()
        (repo / "initial.py").touch()
        _commit_all(repo, "initial")
        (repo / ".git" / "index").write_bytes(b"invalid index")

        with self.assertRaises(DocumentationImpactError) as error:
            discover_changed_files(repo)
        self.assertEqual(error.exception.code, "docs.git_failed")

    def test_explicit_files_override_git_and_preserve_filename(self) -> None:
        tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.assertEqual(
            discover_changed_files(
                tmp_path,
                base_ref="invalid-but-overridden",
                explicit_files=("./.hidden", str(tmp_path / ".hidden"), " padded "),
            ),
            (" padded ", ".hidden"),
        )

    def test_glob_matches_preserve_leading_dots_and_whitespace(self) -> None:
        self.assertTrue(glob_matches(".github/workflows/ci.yml", "./.github/**/*.yml"))
        self.assertFalse(glob_matches("github/workflows/ci.yml", ".github/**/*.yml"))
        self.assertFalse(glob_matches(".github/workflows/ci.yml", "github/**/*.yml"))
        self.assertTrue(glob_matches("dir\nname/file.py", "**/*.py"))
        self.assertTrue(glob_matches(" literal name ", " literal name "))

    def test_impact_map_rejects_invalid_glob_before_matching(self) -> None:
        for field in ("code_globs", "docs"):
            with self.subTest(field=field):
                entry = {
                    "id": "test",
                    "kind": "feature",
                    "code_globs": ["src/**"],
                    "docs": ["docs/README.md"],
                }
                entry[field] = ["src/[z-a].py"]
                with self.assertRaisesRegex(
                    DocumentationImpactError, rf"entries\[0\]\.{field}"
                ) as error:
                    validate_impact_map(
                        {
                            "schema": DOCUMENTATION_IMPACT_MAP_SCHEMA,
                            "entries": [entry],
                        }
                    )
                self.assertEqual(error.exception.code, "docs.impact_map_invalid")


if __name__ == "__main__":
    unittest.main()
