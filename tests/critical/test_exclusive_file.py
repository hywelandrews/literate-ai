"""Native exclusive metadata-file movement, without transaction admission."""

from __future__ import annotations

import errno
import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from literate_ai.adapters import exclusive_file as publication
from literate_ai.adapters.exclusive_directory import directory_node
from tests.support.second_filesystem import second_filesystem


@unittest.skipIf(
    os.name == "nt", "POSIX file publication foundation remains unqualified on Windows"
)
class ExclusiveFilePublicationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.before, self.after = self.root / "before", self.root / "after"
        self.before.mkdir()
        self.after.mkdir()
        self.source, self.destination = self.before / "stage", self.after / "metadata"
        self.content = b"metadata\0\n"
        self.source.write_bytes(self.content)
        self.source.chmod(0o751)

    def publish(self, **overrides):
        values = {
            "expected_source": publication.file_observation_stamp(self.source.lstat()),
            "expected_source_parent": directory_node(self.before),
            "expected_destination_parent": directory_node(self.destination.parent),
            "expected_identity": "sha256:" + hashlib.sha256(self.content).hexdigest(),
            "maximum_bytes": 4096,
        }
        values.update(overrides)
        return publication.publish_file_between_owned_parents_exclusive(
            self.source, self.destination, **values
        )

    def test_native_roundtrip_preserves_bytes_modes_and_inode(self):
        for content in (b"", self.content):
            with self.subTest(content=content):
                self.source.write_bytes(content)
                self.content = content
                before = publication.file_observation_stamp(self.source.lstat())
                result = self.publish()
                self.assertFalse(self.source.exists())
                self.assertEqual(self.destination.read_bytes(), content)
                self.assertEqual(result.after[:5], before[:5])
                returned = publication.publish_file_between_owned_parents_exclusive(
                    self.destination,
                    self.source,
                    expected_source=result.after,
                    expected_source_parent=directory_node(self.after),
                    expected_destination_parent=directory_node(self.before),
                    expected_identity=result.identity,
                    maximum_bytes=4096,
                )
                self.assertEqual(returned.after[:5], before[:5])
                self.assertEqual(self.source.read_bytes(), content)
                self.assertEqual(self.source.stat().st_mode & 0o777, 0o751)

    def test_existing_file_directory_or_symlink_is_never_replaced(self):
        for kind in ("file", "directory", "symlink"):
            with self.subTest(kind=kind):
                if kind == "file":
                    self.destination.write_bytes(b"foreign")
                elif kind == "directory":
                    self.destination.mkdir()
                else:
                    self.destination.symlink_to("missing-foreign")
                with self.assertRaises(FileExistsError):
                    self.publish()
                self.assertEqual(self.source.read_bytes(), self.content)
                if kind == "file":
                    self.assertEqual(self.destination.read_bytes(), b"foreign")
                if kind == "directory":
                    self.destination.rmdir()
                else:
                    self.destination.unlink()

    def test_wrong_identity_or_insufficient_bound_refuses_before_movement(self):
        for overrides in (
            {"expected_identity": "sha256:" + "0" * 64},
            {"maximum_bytes": 1},
        ):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                self.publish(**overrides)
            self.assertEqual(self.source.read_bytes(), self.content)
            self.assertFalse(self.destination.exists())

    def test_singly_owned_regular_file_is_required(self):
        alias = self.before / "extra-link"
        os.link(self.source, alias)
        with self.assertRaisesRegex(ValueError, "one bounded regular file"):
            self.publish()
        self.assertEqual(alias.read_bytes(), self.content)
        alias.unlink()
        self.source.rename(self.before / "retained")
        self.source.symlink_to("retained")
        with self.assertRaises(ValueError):
            self.publish()
        self.assertTrue(self.source.is_symlink())
        self.assertFalse(self.destination.exists())

    def test_portable_destination_alias_refuses(self):
        alias = self.after / "METADATA"
        alias.write_bytes(b"foreign alias")
        with self.assertRaises(ValueError):
            self.publish()
        self.assertEqual(alias.read_bytes(), b"foreign alias")
        self.assertEqual(self.source.read_bytes(), self.content)

    def test_concurrent_destination_creation_never_overwrites_foreign_bytes(self):
        native = publication._native_rename

        def race(*args):
            self.destination.write_bytes(b"concurrent foreign")
            return native(*args)

        with (
            patch.object(publication, "_native_rename", side_effect=race),
            self.assertRaises(FileExistsError),
        ):
            self.publish()
        self.assertEqual(self.destination.read_bytes(), b"concurrent foreign")
        self.assertEqual(self.source.read_bytes(), self.content)

    def test_concurrent_portable_alias_is_refused_without_deleting_either_node(self):
        native = publication._native_rename
        alias = self.after / "METADATA"

        def race(*args):
            alias.write_bytes(b"foreign alias")
            return native(*args)

        with (
            patch.object(publication, "_native_rename", side_effect=race),
            self.assertRaises((OSError, ValueError)),
        ):
            self.publish()
        self.assertEqual(alias.read_bytes(), b"foreign alias")
        if self.source.exists():
            self.assertEqual(self.source.read_bytes(), self.content)
        else:
            self.assertEqual(self.destination.read_bytes(), self.content)

    def test_replaced_parent_refuses_and_preserves_foreign_directory(self):
        verify = publication._verify_file

        def replace_parent(*args):
            result = verify(*args)
            self.after.rename(self.root / "old-after")
            self.after.mkdir()
            (self.after / "foreign").write_bytes(b"foreign parent")
            return result

        with (
            patch.object(publication, "_verify_file", side_effect=replace_parent),
            self.assertRaises(ValueError),
        ):
            self.publish()
        self.assertEqual((self.after / "foreign").read_bytes(), b"foreign parent")
        self.assertEqual(self.source.read_bytes(), self.content)

    def test_changed_source_after_inspection_refuses_without_cleanup(self):
        verify = publication._verify_file

        def change_source(*args):
            result = verify(*args)
            self.source.write_bytes(b"changed input")
            return result

        with (
            patch.object(publication, "_verify_file", side_effect=change_source),
            self.assertRaises(ValueError),
        ):
            self.publish()
        self.assertEqual(self.source.read_bytes(), b"changed input")
        self.assertFalse(self.destination.exists())

    def test_same_size_edit_during_sync_refuses_before_rename(self):
        sync = os.fsync
        changed = False

        def edit(descriptor):
            nonlocal changed
            result = sync(descriptor)
            if not changed:
                changed = True
                node = self.source.stat()
                self.source.write_bytes(b"x" * len(self.content))
                os.utime(self.source, ns=(node.st_atime_ns, node.st_mtime_ns))
            return result

        with patch.object(publication.os, "fsync", edit):
            with self.assertRaisesRegex(ValueError, "bytes or custody changed"):
                self.publish()
        self.assertFalse(self.destination.exists())
        self.assertEqual(self.source.read_bytes(), b"x" * len(self.content))

    def test_timestamp_only_change_during_sync_does_not_refuse_publication(self):
        sync = os.fsync
        changed = False

        def touch(descriptor):
            nonlocal changed
            result = sync(descriptor)
            if not changed:
                changed = True
                node = self.source.stat()
                os.utime(self.source, ns=(node.st_atime_ns, node.st_mtime_ns + 1))
            return result

        with patch.object(publication.os, "fsync", touch):
            self.publish()
        self.assertEqual(self.destination.read_bytes(), self.content)

    def test_late_recreated_source_is_preserved_and_refused(self):
        sync = os.fsync
        changed = False

        def recreate_source(descriptor):
            nonlocal changed
            result = sync(descriptor)
            if not changed and not self.source.exists() and self.destination.exists():
                changed = True
                self.source.write_bytes(b"foreign replacement")
            return result

        with (
            patch.object(publication.os, "fsync", side_effect=recreate_source),
            self.assertRaisesRegex(ValueError, "recreated"),
        ):
            self.publish()
        self.assertTrue(changed)
        self.assertEqual(self.source.read_bytes(), b"foreign replacement")
        self.assertEqual(self.destination.read_bytes(), self.content)

    def test_missing_native_primitive_does_not_copy_or_delete(self):
        with (
            patch.object(
                publication,
                "_native_rename",
                side_effect=OSError(errno.ENOTSUP, "unavailable"),
            ),
            self.assertRaises(OSError) as raised,
        ):
            self.publish()
        self.assertEqual(raised.exception.errno, errno.ENOTSUP)
        self.assertEqual(self.source.read_bytes(), self.content)
        self.assertFalse(self.destination.exists())

    def test_late_destination_byte_change_refuses_and_preserves_the_change(self):
        sync = os.fsync
        changed = False

        def change_destination(descriptor):
            nonlocal changed
            result = sync(descriptor)
            if not changed and self.destination.exists():
                changed = True
                before = self.destination.stat()
                self.destination.write_bytes(b"x" * before.st_size)
                os.utime(self.destination, ns=(before.st_atime_ns, before.st_mtime_ns))
            return result

        with (
            patch.object(publication.os, "fsync", side_effect=change_destination),
            self.assertRaises(ValueError),
        ):
            self.publish()
        self.assertTrue(changed)
        self.assertEqual(self.destination.read_bytes(), b"x" * len(self.content))
        self.assertFalse(self.source.exists())

    def test_actual_cross_device_move_refuses_before_mutation(self):
        mount = second_filesystem(self.source.parent)
        with tempfile.TemporaryDirectory(dir=mount) as directory:
            self.destination = Path(directory).resolve() / "metadata"
            with self.assertRaises(OSError) as raised:
                self.publish()
            self.assertEqual(raised.exception.errno, errno.EXDEV)
            self.assertFalse(self.destination.exists())
            self.assertEqual(self.source.read_bytes(), self.content)
