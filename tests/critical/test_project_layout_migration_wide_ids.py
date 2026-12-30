"""Lossless wide native ID serialization for legacy layout migration (#507)."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from literate_ai.adapters import project_layout_migration as migration
from literate_ai.adapters.project_initialization import (
    detect_repo_flavors,
    host_platform_selector,
)
from literate_ai.adapters.project_layout_planning import ProjectLayoutPlanError
from literate_ai.adapters.project_scaffold_placement import ScaffoldLayout
from literate_ai.contracts import (
    CatalogImportsFile,
    ProjectInitializationOrigin,
    canonical_identity,
    canonical_json_bytes,
)
from tests.support.root_parent_adapter import (
    RootParentProjectInitializationAdapter as FilesystemProjectInitializationAdapter,
)

_WIDE_DEV = (1 << 63) + 17
_WIDE_INO = (1 << 64) + 9001
_VERY_WIDE_INO = (1 << 127) + 42


def _create_converted_legacy_repo(root: Path) -> None:
    root.mkdir()
    (root / "app.py").write_text("print('retained')\n", encoding="utf-8")
    (root / "Makefile").write_text(
        "build:\n"
        "\tmkdir -p build\n"
        "\tprintf 'artifact\\n' > build/app\n"
        "test:\n"
        "\t@printf 'Ran 2 tests\\nOK\\n'\n",
        encoding="utf-8",
    )
    adapter = FilesystemProjectInitializationAdapter(
        initialization_origin_provider=lambda: ProjectInitializationOrigin(
            repository_url="ssh://git.example.test/operator/literate-ai.git",
            git_revision="c" * 40,
            distribution_name="literate-ai",
            distribution_version="0.9.0",
        ),
        standard_binding_provider=lambda: None,
    )
    selectors = (
        *(f"+{selector}" for selector in detect_repo_flavors(root)),
        host_platform_selector(),
    )
    adapter.initialize(
        root,
        flavor_selectors=selectors,
        source_intelligence_provider="none",
        convert=True,
        layout=ScaffoldLayout.LEGACY_ROOT_FIXTURE,
    )
    if not (root / CatalogImportsFile.PATH).exists():
        CatalogImportsFile(()).save(root)
    for args in (
        ("init", "-q", "-b", "main"),
        ("add", "."),
        (
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=fixture@example.test",
            "commit",
            "-qm",
            "converted repository",
        ),
    ):
        subprocess.run(["git", "-C", str(root), *args], check=True, timeout=15)


class ProjectLayoutMigrationWideIdTests(unittest.TestCase):
    def test_encode_decode_node_preserves_ordinary_int64_and_lossless_wide_ids(
        self,
    ) -> None:
        ordinary = (42, 1024, stat.S_IFREG | 0o644)
        encoded_ordinary = migration._encode_node(ordinary)
        self.assertEqual(encoded_ordinary, [42, 1024, stat.S_IFREG | 0o644])
        self.assertIs(type(encoded_ordinary[0]), int)
        self.assertIs(type(encoded_ordinary[1]), int)
        self.assertIs(type(encoded_ordinary[2]), int)
        self.assertEqual(migration._decode_node(encoded_ordinary), ordinary)

        wide = (_WIDE_DEV, _VERY_WIDE_INO, stat.S_IFDIR | 0o755)
        encoded_wide = migration._encode_node(wide)
        self.assertEqual(
            encoded_wide,
            [str(_WIDE_DEV), str(_VERY_WIDE_INO), stat.S_IFDIR | 0o755],
        )
        self.assertIs(type(encoded_wide[0]), str)
        self.assertIs(type(encoded_wide[1]), str)
        self.assertIs(type(encoded_wide[2]), int)
        self.assertEqual(migration._decode_node(encoded_wide), wide)
        canonical_json_bytes({"node": encoded_wide})
        canonical_identity({"node": encoded_wide})

    def test_decode_node_rejects_malformed_and_noncanonical_encodings(self) -> None:
        mode = stat.S_IFREG | 0o644
        invalid_samples: tuple[object, ...] = (
            ("not", "a", "list"),
            [1, 2],
            [1, 2, mode, 4],
            ["42", 10, mode],
            [10, "0", mode],
            ["-1", 10, mode],
            ["09223372036854775808", 10, mode],
            [_WIDE_DEV, 10, mode],
            [10, _WIDE_INO, mode],
            [str(1 << 128), 10, mode],
            [True, 10, mode],
            [10, False, mode],
            [10, 20, str(mode)],
            [10, 20, True],
            [10, 20, float(mode)],
            ["not-a-number", 10, mode],
        )
        for sample in invalid_samples:
            with self.subTest(sample=sample), self.assertRaises(ValueError):
                migration._decode_node(sample)

    @unittest.skipIf(
        os.name == "nt", "exclusive legacy migration requires POSIX custody"
    )
    def test_wide_native_ids_roundtrip_through_plan_journal_and_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "repo"
            _create_converted_legacy_repo(root)
            git_dir = root / ".git"

            real_dir_node = migration.directory_node
            real_file = migration._file

            def wide_dir_node(path: Path) -> tuple[int, int, int]:
                dev, ino, mode = real_dir_node(path)
                return (dev + _WIDE_DEV, ino + _WIDE_INO, mode)

            def wide_file(path: Path) -> tuple[tuple[int, int, int], bytes, int]:
                (dev, ino, mode), content, perm = real_file(path)
                return ((dev + _WIDE_DEV, ino + _WIDE_INO, mode), content, perm)

            with (
                mock.patch.object(
                    migration, "directory_node", side_effect=wide_dir_node
                ),
                mock.patch.object(migration, "_file", side_effect=wide_file),
                mock.patch.object(
                    migration,
                    "publish_directory_between_owned_parents_exclusive",
                    side_effect=lambda src, dst, **_: os.rename(src, dst),
                ),
            ):
                plan, observed_git_dir, content = migration._read_selection(
                    root, (), False
                )
                self.assertEqual(observed_git_dir, git_dir)
                self.assertIs(type(plan["root_node"][0]), str)
                self.assertIs(type(plan["root_node"][1]), str)
                self.assertIs(type(plan["root_node"][2]), int)
                self.assertEqual(
                    migration._decode_node(plan["root_node"]), wide_dir_node(root)
                )

                migration._guard_git(root, plan)

                journal, intent = migration._journal(root, git_dir, plan, content)
                self.assertIs(type(intent["future_node"][0]), str)
                self.assertIs(type(intent["future_node"][1]), str)
                for row in intent["files"].values():
                    self.assertIs(type(row["node"][0]), str)
                    self.assertIs(type(row["node"][1]), str)
                    self.assertIs(type(row["node"][2]), int)

                loaded_journal, loaded_intent = migration._load_journal(
                    git_dir, plan["plan_identity"]
                )
                self.assertEqual(loaded_journal, journal)
                self.assertEqual(loaded_intent["future_node"], intent["future_node"])

                tampered = json.loads(
                    (journal / "intent.json").read_text(encoding="utf-8")
                )
                tampered.pop("identity")
                tampered["future_node"] = ["42", "99", stat.S_IFDIR | 0o755]
                tampered["identity"] = canonical_identity(tampered).uri
                (journal / "intent.json").write_bytes(
                    canonical_json_bytes(tampered) + b"\n"
                )
                with self.assertRaises(ProjectLayoutPlanError) as err:
                    migration._load_journal(git_dir, plan["plan_identity"])
                self.assertEqual(err.exception.code, "project.layout.recovery_conflict")

            mutated_plan = {
                **plan,
                "root_node": migration._encode_node(
                    (_WIDE_DEV + 1, _WIDE_INO, stat.S_IFDIR | 0o755)
                ),
            }
            with mock.patch.object(
                migration, "directory_node", side_effect=wide_dir_node
            ):
                with self.assertRaises(ProjectLayoutPlanError) as err:
                    migration._guard_git(root, mutated_plan)
                self.assertEqual(err.exception.code, "project.layout.plan_stale")


if __name__ == "__main__":
    unittest.main()
