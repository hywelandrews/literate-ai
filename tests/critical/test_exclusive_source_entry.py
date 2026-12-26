"""Actual native entry effects; complete source-action recovery is separate."""

from __future__ import annotations

import errno
import hashlib
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from literate_ai.adapters import exclusive_source_entry as moves
from literate_ai.adapters.exclusive_directory import directory_node
from literate_ai.adapters.exclusive_file import (
    file_observation_stamp,
    publish_file_between_owned_parents_exclusive,
)
from tests.support.second_filesystem import second_filesystem


@unittest.skipIf(os.name == "nt", "Native source-entry moves require POSIX")
class ExclusiveSourceEntryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.a, self.b = self.base / "a", self.base / "b"
        self.a.mkdir()
        self.b.mkdir()
        self.source, self.target = self.a / "file", self.b / "file"
        self.source.write_bytes(b"original\0")
        self.source.chmod(0o751)

    def move(self, source=None, target=None, **overrides):
        source, target = source or self.source, target or self.target
        node = source.lstat()
        raw = (
            os.fsencode(os.readlink(source))
            if stat.S_ISLNK(node.st_mode)
            else source.read_bytes()
            if stat.S_ISREG(node.st_mode)
            else None
        )
        values = {
            "expected_source": file_observation_stamp(node),
            "expected_source_parent": directory_node(source.parent),
            "expected_destination_parent": directory_node(target.parent),
            "expected_identity": None
            if raw is None
            else "sha256:" + hashlib.sha256(raw).hexdigest(),
            "maximum_bytes": 4096,
        }
        values.update(overrides)
        return moves.move_source_entry_exclusive(source, target, **values)

    def test_regular_hardlink_moves_keep_inode_group_bytes_mode_and_roundtrip(self):
        peer = self.a / "peer"
        os.link(self.source, peer)
        result = self.move()
        self.assertFalse(self.source.exists())
        self.assertEqual(self.target.read_bytes(), b"original\0")
        self.assertTrue(os.path.samefile(peer, self.target))
        self.assertEqual(self.target.stat().st_nlink, 2)
        self.assertEqual(stat.S_IMODE(self.target.stat().st_mode), 0o751)
        self.assertEqual(
            result.before[:5] + result.before[6:], result.after[:5] + result.after[6:]
        )
        self.move(self.target, self.source)
        self.assertTrue(os.path.samefile(peer, self.source))

    def test_singly_owned_metadata_contract_stays_strict(self):
        os.link(self.source, self.a / "peer")
        with self.assertRaises(ValueError):
            publish_file_between_owned_parents_exclusive(
                self.source,
                self.target,
                expected_source=file_observation_stamp(self.source.stat()),
                expected_source_parent=directory_node(self.a),
                expected_destination_parent=directory_node(self.b),
                expected_identity="sha256:"
                + hashlib.sha256(self.source.read_bytes()).hexdigest(),
                maximum_bytes=4096,
            )
        self.assertEqual(self.source.stat().st_nlink, 2)
        self.assertFalse(self.target.exists())

    def test_empty_regular_file_has_an_exact_zero_byte_bound(self):
        self.source.write_bytes(b"")
        self.move(maximum_bytes=0)
        self.assertEqual(self.target.read_bytes(), b"")
        self.assertFalse(self.source.exists())

    def test_raw_symlink_can_be_temporarily_dangling_between_owned_steps(self):
        alias = self.a / "alias"
        alias.symlink_to("file")
        old_inode = alias.lstat().st_ino
        self.move(alias, self.b / "alias")
        self.assertEqual(os.readlink(self.b / "alias"), "file")
        self.assertEqual((self.b / "alias").lstat().st_ino, old_inode)
        self.assertFalse((self.b / "alias").exists())
        self.assertEqual(self.source.read_bytes(), b"original\0")
        self.move()
        self.assertTrue(os.path.samefile(self.b / "alias", self.target))

    def test_directory_node_move_preserves_actual_children_links_and_modes(self):
        tree = self.a / "tree"
        tree.mkdir(mode=0o751)
        (tree / "empty").mkdir(mode=0o711)
        (tree / "data").write_bytes(b"tree data\0")
        (tree / "data").chmod(0o750)
        os.link(tree / "data", tree / "peer")
        (tree / "alias").symlink_to("data")
        before = {
            p.relative_to(tree): (p.lstat().st_ino, stat.S_IMODE(p.lstat().st_mode))
            for p in tree.rglob("*")
        }
        result = self.move(tree, self.b / "tree")
        for path, expected in before.items():
            p = self.b / "tree" / path
            self.assertEqual(
                (p.lstat().st_ino, stat.S_IMODE(p.lstat().st_mode)), expected
            )
        self.assertTrue(os.path.samefile(self.b / "tree/data", self.b / "tree/peer"))
        self.assertEqual((self.b / "tree/alias").read_bytes(), b"tree data\0")
        self.assertEqual(result.before[:2], result.after[:2])

    def test_existing_and_portable_alias_destinations_are_preserved(self):
        for name in ("file", "FILE"):
            with self.subTest(name=name):
                foreign = self.b / name
                foreign.write_bytes(b"foreign")
                with self.assertRaises((ValueError, FileExistsError)):
                    self.move()
                self.assertEqual(foreign.read_bytes(), b"foreign")
                self.assertEqual(self.source.read_bytes(), b"original\0")
                foreign.unlink()

    def test_actual_no_replace_race_preserves_both_nodes(self):
        native = moves._native_rename

        def collide(*args):
            self.target.write_bytes(b"foreign")
            native(*args)

        with (
            patch.object(moves, "_native_rename", side_effect=collide),
            self.assertRaises(FileExistsError),
        ):
            self.move()
        self.assertEqual(self.source.read_bytes(), b"original\0")
        self.assertEqual(self.target.read_bytes(), b"foreign")

    def test_native_cross_device_refuses_before_effect(self):
        other = second_filesystem(self.a)
        with tempfile.TemporaryDirectory(dir=other) as directory:
            target = Path(directory).resolve() / "file"
            with self.assertRaises(OSError) as raised:
                self.move(target=target)
            self.assertEqual(raised.exception.errno, errno.EXDEV)
            self.assertFalse(target.exists())
        self.assertEqual(self.source.read_bytes(), b"original\0")

    def test_bytes_mode_link_count_and_budget_drift_refuse_before_effect(self):
        before = file_observation_stamp(self.source.stat())
        wrong_mode = before[:2] + (before[2] ^ 0o100,) + before[3:]
        wrong_links = before[:6] + (2,) + before[7:]
        for values in (
            {"expected_identity": "sha256:" + "a" * 64},
            {"expected_source": wrong_mode},
            {"expected_source": wrong_links},
            {"maximum_bytes": 1},
        ):
            with self.subTest(values=tuple(values)), self.assertRaises(ValueError):
                self.move(**values)
        self.assertEqual(file_observation_stamp(self.source.stat()), before)
        self.assertFalse(self.target.exists())

    def test_unavailable_primitive_has_no_copy_or_delete_fallback(self):
        with (
            patch.object(
                moves,
                "_native_rename",
                side_effect=OSError(errno.ENOTSUP, "unavailable"),
            ),
            self.assertRaises(OSError),
        ):
            self.move()
        self.assertTrue(self.source.exists())
        self.assertFalse(self.target.exists())

    def test_late_old_source_recreation_and_sync_failure_preserve_nodes(self):
        sync = os.fsync

        def recreate(fd):
            if not self.source.exists():
                self.source.write_bytes(b"foreign old name")
            sync(fd)

        with (
            patch.object(moves.os, "fsync", side_effect=recreate),
            self.assertRaises(FileExistsError),
        ):
            self.move()
        self.assertEqual(self.source.read_bytes(), b"foreign old name")
        self.assertEqual(self.target.read_bytes(), b"original\0")
        self.target.unlink()
        with (
            patch.object(moves.os, "fsync", side_effect=OSError("sync failed")),
            self.assertRaises(OSError),
        ):
            self.move()
        self.assertFalse(self.source.exists())
        self.assertEqual(self.target.read_bytes(), b"foreign old name")

    def test_bytes_changed_during_closing_name_checks_are_not_reported_unchanged(self):
        names = moves._names

        def change(parent, name, *, absent):
            names(parent, name, absent=absent)
            if not absent and name == "file" and self.target.exists():
                self.target.write_bytes(b"foreign changed bytes")

        with (
            patch.object(moves, "_names", side_effect=change),
            self.assertRaises(ValueError),
        ):
            self.move()
        self.assertFalse(self.source.exists())
        self.assertEqual(self.target.read_bytes(), b"foreign changed bytes")

    def test_parent_substitution_after_native_effect_preserves_moved_and_foreign_nodes(
        self,
    ):
        native = moves._native_rename
        renamed = self.base / "renamed-parent"

        def replace_parent(*args):
            self.b.rename(renamed)
            self.b.mkdir()
            (self.b / "foreign").write_bytes(b"foreign parent")
            native(*args)

        with (
            patch.object(moves, "_native_rename", side_effect=replace_parent),
            self.assertRaises(ValueError),
        ):
            self.move()
        self.assertEqual((renamed / "file").read_bytes(), b"original\0")
        self.assertEqual((self.b / "foreign").read_bytes(), b"foreign parent")


if __name__ == "__main__":
    unittest.main()
