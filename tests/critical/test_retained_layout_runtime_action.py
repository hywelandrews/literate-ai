"""Real pre-recorded runtime effects; no lifecycle handoff or public adoption."""

from __future__ import annotations

import json
import os
import pickle
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from literate_ai._cache_lock import CacheLockError, _acquire, _release
from literate_ai.adapters import retained_layout_runtime_action as actions
from literate_ai.adapters.lifecycle_lock import project_lifecycle_lock_path
from literate_ai.adapters.retained_layout_inventory import (
    observe_original_retained_namespace,
)
from literate_ai.contracts.retained_project import RetainedProjectLimits
from tests.support.second_filesystem import second_filesystem


@unittest.skipIf(os.name == "nt", "Native POSIX initial runtime publication")
class InitialRuntimePublicationTests(unittest.TestCase):
    def fixture(self, existing=0):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.root, self.store = self.base / "project", self.base / "store"
        self.root.mkdir()
        self.store.mkdir(mode=0o700)
        self.source = self.root / "original"
        self.source.write_bytes(b"original source")
        self.primary = project_lifecycle_lock_path(self.root)
        self.hint = self.primary.with_name(self.primary.name + ".owner.json")
        if existing:
            self.primary.parent.parent.mkdir(mode=0o751)
        if existing == 2:
            self.primary.parent.mkdir(mode=0o711)
        self.original = observe_original_retained_namespace(
            self.root, RetainedProjectLimits(100, 4096, 32768)
        )

    def acquire(self, **overrides):
        arguments = dict(
            recovery_root=self.store,
            expected_original_identity=self.original.namespace.identity,
            expected_plan_identity="sha256:" + "a" * 64,
            acknowledge=True,
        )
        arguments.update(overrides)
        return actions.acquire_initial_runtime_publication(
            self.root, self.original, **arguments
        )

    def inspect(self, saved):
        return actions.inspect_initial_runtime_publication(
            saved.path, project_root=self.root, expected_identity=saved.identity
        )

    def assert_busy(self, path):
        descriptor = os.open(path, os.O_RDONLY)
        try:
            with self.assertRaises(CacheLockError):
                _acquire(descriptor, path, timeout_seconds=0)
        finally:
            os.close(descriptor)

    def test_groups_and_standalone_files_publish_only_after_record_and_under_leases(
        self,
    ):
        for existing in range(3):
            with self.subTest(existing=existing):
                self.fixture(existing)
                before = self.original.namespace.content_identity
                with self.acquire() as owner:
                    saved = owner.saved
                    self.assertFalse(self.primary.exists())
                    self.assertFalse(self.hint.exists())
                    self.assertTrue((saved.path / "runtime.json").is_file())
                    self.assert_busy(saved.path / "runtime.json")
                    record = saved.to_dict()
                    for entry in record["metadata"]:
                        path = (
                            saved.path
                            / "files"
                            / (
                                entry["payload"]
                                if entry["group"] is None
                                else entry["group"] + "/" + entry["relative"]
                            )
                        )
                        self.assert_busy(path)
                    state = owner.publish_all()
                    self.assertTrue(
                        all(row["state"] == "published" for row in state["steps"])
                    )
                    self.assertTrue(state["source"]["original_unchanged"])
                    self.assertFalse(state["lifecycle_custody_returned"])
                    self.assert_busy(self.primary)
                    self.assert_busy(self.hint)
                    self.assertEqual(self.primary.read_bytes(), b"\0")
                    self.assertEqual(stat.S_IMODE(self.hint.stat().st_mode), 0o600)
                self.assertEqual(self.source.read_bytes(), b"original source")
                self.assertEqual(
                    self.inspect(saved)["source"]["original_unchanged"], True
                )
                self.assertEqual(saved.to_dict()["source"]["content_identity"], before)
                if existing:
                    self.assertEqual(
                        stat.S_IMODE(self.primary.parent.parent.stat().st_mode), 0o751
                    )
                if existing == 2:
                    self.assertEqual(
                        stat.S_IMODE(self.primary.parent.stat().st_mode), 0o711
                    )
                with self.assertRaisesRegex(ValueError, "no longer live"):
                    owner.publish_all()

    def test_preexisting_foreign_diagnostic_refuses_before_primary_or_private_stage(
        self,
    ):
        self.fixture(2)
        self.hint.write_bytes(b"foreign diagnostic")
        self.original = observe_original_retained_namespace(
            self.root, self.original.namespace.limits
        )
        with self.assertRaisesRegex(ValueError, "collides"):
            with self.acquire():
                self.fail("Foreign diagnostic yielded publication")
        self.assertFalse(self.primary.exists())
        self.assertEqual(list(self.store.iterdir()), [])
        self.assertEqual(self.hint.read_bytes(), b"foreign diagnostic")

    def test_acknowledgement_original_hash_and_source_changes_refuse_without_stage(
        self,
    ):
        self.fixture()
        for overrides in (
            {"acknowledge": False},
            {"acknowledge": 1},
            {"expected_original_identity": "sha256:" + "b" * 64},
        ):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                with self.acquire(**overrides):
                    self.fail("Invalid acknowledgement yielded")
        self.source.write_bytes(b"operator edit")
        with self.assertRaisesRegex(ValueError, "Original source changed"):
            with self.acquire():
                self.fail("Changed source yielded")
        self.assertFalse(self.primary.exists())
        self.assertEqual(list(self.store.iterdir()), [])

    def test_source_change_after_preparation_preserves_edit_without_project_runtime(
        self,
    ):
        self.fixture()
        with self.acquire() as owner:
            saved = owner.saved
            self.source.write_bytes(b"operator edit")
            with self.assertRaisesRegex(ValueError, "source or publication"):
                owner.publish_all()
        self.assertFalse(self.primary.exists())
        self.assertEqual(self.source.read_bytes(), b"operator edit")
        self.assertFalse(self.inspect(saved)["source"]["original_unchanged"])

    def test_independent_project_below_runtime_parent_is_preserved(self):
        self.fixture(2)
        marker = self.primary.parent / "literate.project.json"
        marker.write_bytes(b"{}")
        self.original = observe_original_retained_namespace(
            self.root, self.original.namespace.limits
        )
        with self.assertRaisesRegex(ValueError, "independent project"):
            with self.acquire():
                self.fail("Independent authority yielded publication")
        self.assertFalse(self.primary.exists())
        self.assertEqual(marker.read_bytes(), b"{}")
        self.assertEqual(list(self.store.iterdir()), [])

    def test_original_alias_to_shared_runtime_parent_refuses_before_stage(self):
        self.fixture(1)
        alias = self.root / "original-alias"
        alias.symlink_to(".litai-locks", target_is_directory=True)
        self.original = observe_original_retained_namespace(
            self.root, self.original.namespace.limits
        )
        with self.assertRaisesRegex(ValueError, "original alias"):
            with self.acquire():
                self.fail("Crossing source alias yielded publication")
        self.assertTrue(alias.is_symlink())
        self.assertFalse(self.primary.exists())
        self.assertEqual(list(self.store.iterdir()), [])

    def test_foreign_hint_after_preparation_prevents_primary_publication(self):
        self.fixture(2)
        with self.acquire() as owner:
            saved = owner.saved
            self.hint.write_bytes(b"foreign")
            with self.assertRaises(ValueError):
                owner.publish_all()
        self.assertFalse(self.primary.exists())
        self.assertEqual(self.hint.read_bytes(), b"foreign")
        self.assertIn(
            "conflict", [row["state"] for row in self.inspect(saved)["steps"]]
        )

    def test_foreign_hint_after_primary_effect_keeps_recorded_partial_state(self):
        self.fixture(2)
        publish = actions.publish_file_between_owned_parents_exclusive

        def foreign_after_primary(source, target, **kwargs):
            result = publish(source, target, **kwargs)
            if target == self.primary:
                self.hint.write_bytes(b"foreign")
            return result

        with self.acquire() as owner:
            saved = owner.saved
            with (
                patch.object(
                    actions,
                    "publish_file_between_owned_parents_exclusive",
                    side_effect=foreign_after_primary,
                ),
                self.assertRaises(ValueError),
            ):
                owner.publish_all()
        state = self.inspect(saved)
        self.assertEqual(
            [row["state"] for row in state["steps"]], ["published", "conflict"]
        )
        self.assertEqual(self.primary.read_bytes(), b"\0")
        self.assertEqual(self.hint.read_bytes(), b"foreign")
        self.assertEqual(self.source.read_bytes(), b"original source")

    def test_record_is_immutable_and_read_only_inspection_probes_no_os_leases(self):
        self.fixture()
        with self.acquire() as owner:
            saved = owner.saved
            with patch("fcntl.flock", side_effect=AssertionError("lease probe")):
                observed = self.inspect(saved)
            self.assertFalse(observed["mutation_authorized"])
            self.assertFalse(observed["live_custody_checked"])
            with self.assertRaises(TypeError):
                pickle.dumps(owner)
            with self.assertRaises(AttributeError):
                owner.root = self.store
        with self.assertRaises(FileExistsError):
            with self.acquire():
                self.fail("Existing record was replaced")
        self.assertFalse(self.primary.exists())

    def test_record_parent_is_synchronized_before_first_project_publication(self):
        self.fixture()
        sync = os.fsync
        publish = actions.publish_directory_between_owned_parents_exclusive
        store_node = self.store.stat()
        synchronized = False

        def record_sync(descriptor):
            nonlocal synchronized
            result = sync(descriptor)
            node = os.fstat(descriptor)
            if (node.st_dev, node.st_ino) == (
                store_node.st_dev,
                store_node.st_ino,
            ) and actions._bucket(self.root, self.store).exists():
                synchronized = True
            return result

        def publish_after_sync(*args, **kwargs):
            self.assertTrue(synchronized)
            return publish(*args, **kwargs)

        with (
            patch.object(actions.os, "fsync", side_effect=record_sync),
            patch.object(
                actions,
                "publish_directory_between_owned_parents_exclusive",
                side_effect=publish_after_sync,
            ),
        ):
            with self.acquire() as owner:
                owner.publish_all()

    def test_record_name_sync_failure_prevents_all_project_effects(self):
        self.fixture()
        sync = os.fsync
        store_node = self.store.stat()

        def refuse_record_sync(descriptor):
            node = os.fstat(descriptor)
            if (node.st_dev, node.st_ino) == (
                store_node.st_dev,
                store_node.st_ino,
            ) and actions._bucket(self.root, self.store).exists():
                raise OSError("record publication sync refused")
            return sync(descriptor)

        with (
            patch.object(actions.os, "fsync", side_effect=refuse_record_sync),
            self.assertRaisesRegex(OSError, "record publication sync refused"),
        ):
            with self.acquire():
                self.fail("Unacknowledged durable record yielded publisher")
        self.assertFalse(self.primary.exists())
        self.assertFalse(self.hint.exists())
        self.assertTrue(
            (actions._bucket(self.root, self.store) / "runtime.json").is_file()
        )
        self.assertEqual(self.source.read_bytes(), b"original source")

    def test_group_parent_sync_failure_keeps_record_and_published_nodes(self):
        self.fixture()
        sync = os.fsync
        root_node = self.root.stat()

        def refuse_project_sync(descriptor):
            node = os.fstat(descriptor)
            if (node.st_dev, node.st_ino) == (root_node.st_dev, root_node.st_ino):
                raise OSError("project publication sync refused")
            return sync(descriptor)

        with self.acquire() as owner:
            saved = owner.saved
            with (
                patch.object(actions.os, "fsync", side_effect=refuse_project_sync),
                self.assertRaisesRegex(OSError, "project publication sync refused"),
            ):
                owner.publish_all()
        observed = self.inspect(saved)
        self.assertEqual([row["state"] for row in observed["steps"]], ["published"])
        self.assertEqual(self.primary.read_bytes(), b"\0")
        self.assertTrue(self.hint.is_file())
        self.assertTrue(observed["source"]["original_unchanged"])

    def test_actual_cross_device_store_refuses_before_any_private_or_project_effect(
        self,
    ):
        self.fixture()
        with tempfile.TemporaryDirectory(dir=second_filesystem(self.root)) as other:
            store = Path(other)
            with self.assertRaises(OSError):
                with self.acquire(recovery_root=store):
                    self.fail("Cross-device publication yielded")
            self.assertEqual(list(store.iterdir()), [])
        self.assertFalse(self.primary.exists())

    def test_actual_crash_after_primary_or_group_keeps_durable_inspectable_state(self):
        script = """
import json,os,sys
from pathlib import Path
from literate_ai.adapters import retained_layout_runtime_action as actions
from literate_ai.adapters.retained_layout_inventory import (
 observe_original_retained_namespace,
)
from literate_ai.contracts.retained_project import RetainedProjectLimits
root,store=map(Path,sys.argv[1:3]);kind=sys.argv[3]
original=observe_original_retained_namespace(root,RetainedProjectLimits(100,4096,32768))
name=('publish_file_between_owned_parents_exclusive' if kind=='file'
 else 'publish_directory_between_owned_parents_exclusive')
publish=getattr(actions,name)
def crash(*args,**kwargs):
 publish(*args,**kwargs)
 os._exit(23)
setattr(actions,name,crash)
with actions.acquire_initial_runtime_publication(root,original,recovery_root=store,
 expected_original_identity=original.namespace.identity,
 expected_plan_identity='sha256:'+'a'*64,acknowledge=True) as owner:
 print(json.dumps({'path':str(owner.saved.path),'identity':owner.saved.identity}),flush=True)
 owner.publish_all()
"""
        for existing, kind in ((2, "file"), (0, "group")):
            with self.subTest(kind=kind):
                self.fixture(existing)
                result = subprocess.run(
                    [
                        sys.executable,
                        "-c",
                        script,
                        str(self.root),
                        str(self.store),
                        kind,
                    ],
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                self.assertEqual(result.returncode, 23, result.stderr)
                marker = json.loads(result.stdout)
                saved = actions.read_initial_runtime_publication(
                    Path(marker["path"]),
                    project_root=self.root,
                    expected_identity=marker["identity"],
                )
                state = self.inspect(saved)
                self.assertEqual(
                    [row["state"] for row in state["steps"]],
                    ["published", "staged"] if kind == "file" else ["published"],
                )
                self.assertTrue(state["source"]["original_unchanged"])
                self.assertEqual(self.primary.read_bytes(), b"\0")
                descriptor = os.open(self.primary, os.O_RDONLY)
                try:
                    _acquire(descriptor, self.primary, timeout_seconds=0)
                    _release(descriptor)
                finally:
                    os.close(descriptor)
                self.assertEqual(self.source.read_bytes(), b"original source")
