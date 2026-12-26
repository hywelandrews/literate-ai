"""Real metadata file/directory effects; public adoption/recovery remain open."""

from __future__ import annotations

import errno
import hashlib
import json
import os
import pickle
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from literate_ai.adapters import retained_layout_action as actions
from literate_ai.adapters.lifecycle_lock import _project_lifecycle_custody
from literate_ai.adapters.retained_layout_inventory import (
    observe_original_retained_namespace,
)
from literate_ai.adapters.retained_layout_recovery import (
    RetainedLayoutMetadataIntent,
    prepare_initial_layout_recovery_intent,
    read_layout_recovery_intent,
)
from literate_ai.contracts.identity import canonical_identity, canonical_json_bytes
from literate_ai.contracts.retained_project import RetainedProjectLimits
from tests.support.second_filesystem import second_filesystem


@unittest.skipIf(
    os.name == "nt", "POSIX action-owner foundation remains unqualified on Windows"
)
class InitialMetadataActionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.root, self.store = self.base / "project", self.base / "store"
        self.root.mkdir()
        self.store.mkdir(mode=0o700)
        (self.root / "shared").mkdir(mode=0o751)
        self.source = self.root / "original.bin"
        self.source.write_bytes(b"original\0")
        self.original = self.capture()
        self.plan = "sha256:" + "a" * 64
        self.metadata = (
            RetainedLayoutMetadataIntent("alpha.json", b"alpha\n"),
            RetainedLayoutMetadataIntent("shared/beta.json", b"beta\n", 0o640),
        )

    def capture(self):
        return observe_original_retained_namespace(
            self.root, RetainedProjectLimits(100, 4096, 32768)
        )

    def prepare(self, custody):
        return prepare_initial_layout_recovery_intent(
            self.root,
            self.original,
            custody,
            recovery_root=self.store,
            reviewed_plan_identity=self.plan,
            metadata=self.metadata,
        )

    def acquire(self, custody, intent, **overrides):
        values = {
            "expected_intent_identity": intent.identity,
            "expected_plan_identity": self.plan,
            "acknowledge": True,
        }
        values.update(overrides)
        return actions.acquire_initial_metadata_action(
            self.root, self.original, custody, intent, **values
        )

    def test_actual_publication_keeps_originals_and_immutable_archive(self):
        with _project_lifecycle_custody(
            self.root, operation="onboard-adopt", _require_new_primary=True
        ) as custody:
            intent = self.prepare(custody)
            with self.acquire(custody, intent) as owner:
                record = json.loads((owner.path / "action.json").read_bytes())
                self.assertEqual(
                    owner.publish_all(), ("alpha.json", "shared/beta.json")
                )
                for entry, expected in zip(
                    record["metadata"], self.metadata, strict=True
                ):
                    path = self.root / entry["path"]
                    self.assertEqual(path.read_bytes(), expected.content)
                    self.assertEqual(path.stat().st_mode & 0o777, expected.mode)
                    self.assertEqual(
                        (path.stat().st_dev, path.stat().st_ino),
                        tuple(entry["physical"][:2]),
                    )
                self.assertTrue((owner.path / "action.json").is_file())
                with self.assertRaisesRegex(ValueError, "already attempted"):
                    owner.publish_all()
            self.assertEqual(
                read_layout_recovery_intent(
                    intent.path,
                    project_root=self.root,
                    expected_identity=intent.identity,
                ),
                intent,
            )
        self.assertEqual(self.source.read_bytes(), b"original\0")
        self.assertEqual((self.root / "shared").stat().st_mode & 0o777, 0o751)

    def test_owner_is_immutable_nonserializable_and_expires(self):
        with _project_lifecycle_custody(
            self.root, operation="onboard-adopt", _require_new_primary=True
        ) as custody:
            intent = self.prepare(custody)
            with self.acquire(custody, intent) as owner:
                with self.assertRaises(TypeError):
                    pickle.dumps(owner)
                with self.assertRaises(AttributeError):
                    owner.root = self.store
                with self.assertRaises(TypeError):
                    owner.record["metadata"][0]["path"] = "escape"
                with self.assertRaises(TypeError):
                    owner.published["fake"] = (1,)
            with self.assertRaisesRegex(ValueError, "no longer live"):
                owner.publish_all()
        self.assertFalse((self.root / "alpha.json").exists())

    def test_acknowledgement_and_exact_intent_plan_are_required(self):
        with _project_lifecycle_custody(
            self.root, operation="onboard-adopt", _require_new_primary=True
        ) as custody:
            intent = self.prepare(custody)
            for overrides in (
                {"acknowledge": False},
                {"expected_intent_identity": "sha256:" + "0" * 64},
                {"expected_plan_identity": "sha256:" + "b" * 64},
            ):
                with (
                    self.subTest(overrides=overrides),
                    self.assertRaises(ValueError),
                    self.acquire(custody, intent, **overrides),
                ):
                    self.fail(
                        "Unacknowledged or changed intent must not acquire ownership"
                    )
            self.assertEqual(list(self.store.glob("action-*")), [])

    def test_changed_original_source_refuses_before_first_effect(self):
        with _project_lifecycle_custody(
            self.root, operation="onboard-adopt", _require_new_primary=True
        ) as custody:
            intent = self.prepare(custody)
            with self.acquire(custody, intent) as owner:
                self.source.write_bytes(b"keep changed original")
                with self.assertRaises(ValueError):
                    owner.publish_all()
        self.assertEqual(self.source.read_bytes(), b"keep changed original")
        self.assertFalse((self.root / "alpha.json").exists())

    def test_new_foreign_target_is_preserved_and_refused(self):
        with _project_lifecycle_custody(
            self.root, operation="onboard-adopt", _require_new_primary=True
        ) as custody:
            intent = self.prepare(custody)
            with self.acquire(custody, intent) as owner:
                (self.root / "alpha.json").write_bytes(b"foreign")
                with self.assertRaises(ValueError):
                    owner.publish_all()
        self.assertEqual((self.root / "alpha.json").read_bytes(), b"foreign")
        self.assertFalse((self.root / "shared/beta.json").exists())

    def _assert_partial_retained(self, after_first):
        publish = actions.publish_file_between_owned_parents_exclusive
        count = 0

        def interrupt(*args, **kwargs):
            nonlocal count
            count += 1
            if not after_first and count == 2:
                raise OSError("controlled before second effect")
            result = publish(*args, **kwargs)
            if after_first:
                raise OSError("controlled after first effect")
            return result

        with _project_lifecycle_custody(
            self.root, operation="onboard-adopt", _require_new_primary=True
        ) as custody:
            intent = self.prepare(custody)
            with self.acquire(custody, intent) as owner:
                with (
                    patch.object(
                        actions,
                        "publish_file_between_owned_parents_exclusive",
                        side_effect=interrupt,
                    ),
                    self.assertRaisesRegex(OSError, "controlled"),
                ):
                    owner.publish_all()
                row = json.loads((owner.path / "action.json").read_bytes())["metadata"][
                    0
                ]
                node = (self.root / "alpha.json").stat()
                self.assertEqual((node.st_dev, node.st_ino), tuple(row["physical"][:2]))
                self.assertTrue((owner.path / "files/f000001").is_file())
            self.assertEqual(
                read_layout_recovery_intent(
                    intent.path,
                    project_root=self.root,
                    expected_identity=intent.identity,
                ),
                intent,
            )
        self.assertEqual((self.root / "alpha.json").read_bytes(), b"alpha\n")
        self.assertFalse((self.root / "shared/beta.json").exists())
        self.assertEqual(self.source.read_bytes(), b"original\0")

    def test_partial_failure_before_second_effect_retains_write_ahead_state(self):
        self._assert_partial_retained(False)

    def test_failure_after_effect_before_return_retains_write_ahead_state(self):
        self._assert_partial_retained(True)

    def test_legacy_intent_cannot_authorize_unrecorded_new_directories(self):
        self.metadata = (RetainedLayoutMetadataIntent("missing/new.json", b"new"),)
        with _project_lifecycle_custody(
            self.root, operation="onboard-adopt", _require_new_primary=True
        ) as custody:
            intent = self.prepare(custody)
            document = intent.to_dict()
            document["schema"] = "literate-ai/retained-layout-prepared-intent@1"
            del document["directories"]
            del document["runtime"]
            (intent.path / "intent.json").write_bytes(canonical_json_bytes(document))
            intent = read_layout_recovery_intent(
                intent.path,
                project_root=self.root,
                expected_identity=canonical_identity(document).uri,
            )
            with (
                self.assertRaisesRegex(ValueError, "acknowledged new directories"),
                self.acquire(custody, intent),
            ):
                self.fail("Old observation data cannot authorize new directory modes")
        self.assertFalse((self.root / "missing").exists())

    def test_mixed_directory_groups_keep_exact_bytes_modes_nodes_and_archive(self):
        self.metadata = (
            RetainedLayoutMetadataIntent("alpha.json", b"alpha"),
            RetainedLayoutMetadataIntent(
                "components/custom/component.md", b"component"
            ),
            RetainedLayoutMetadataIntent("components/custom/interfaces/api.md", b"API"),
            RetainedLayoutMetadataIntent("shared/new/deep/data.json", b"data", 0o640),
            RetainedLayoutMetadataIntent("tools/start.sh", b"#!/bin/sh\n", 0o751),
        )
        shared = actions.directory_node(self.root / "shared")
        with _project_lifecycle_custody(
            self.root, operation="onboard-adopt", _require_new_primary=True
        ) as custody:
            intent = self.prepare(custody)
            with self.acquire(custody, intent) as owner:
                record = json.loads((owner.path / "action.json").read_bytes())
                self.assertEqual(len(record["groups"]), 3)
                self.assertFalse((self.root / "components").exists())
                result = owner.publish_all()
                self.assertEqual(
                    result, tuple(sorted(item.path for item in self.metadata))
                )
                for entry in record["metadata"]:
                    path = self.root / entry["path"]
                    expected = next(
                        item for item in self.metadata if item.path == entry["path"]
                    )
                    self.assertEqual(path.read_bytes(), expected.content)
                    self.assertEqual(path.stat().st_mode & 0o777, expected.mode)
                    self.assertEqual(
                        (path.stat().st_dev, path.stat().st_ino),
                        tuple(entry["physical"][:2]),
                    )
                for group in record["groups"]:
                    for row in group["directories"]:
                        path = self.root / group["path"]
                        if row["path"] != ".":
                            path /= row["path"]
                        self.assertEqual(
                            actions.directory_node(path), tuple(row["physical"][:3])
                        )
                        self.assertEqual(path.stat().st_mode & 0o777, 0o755)
                self.assertEqual(list((owner.path / "files").iterdir()), [])
            self.assertEqual(
                read_layout_recovery_intent(
                    intent.path,
                    project_root=self.root,
                    expected_identity=intent.identity,
                ),
                intent,
            )
        self.assertEqual(actions.directory_node(self.root / "shared"), shared)
        self.assertEqual(self.source.read_bytes(), b"original\0")

    def test_concurrent_foreign_directory_group_is_not_replaced(self):
        self.metadata = (RetainedLayoutMetadataIntent("new/deep/data", b"new"),)
        publish = actions.publish_directory_between_owned_parents_exclusive

        def foreign(source, target, **kwargs):
            target.mkdir()
            (target / "foreign").write_bytes(b"keep")
            return publish(source, target, **kwargs)

        with _project_lifecycle_custody(
            self.root, operation="onboard-adopt", _require_new_primary=True
        ) as custody:
            intent = self.prepare(custody)
            with self.acquire(custody, intent) as owner:
                with (
                    patch.object(
                        actions,
                        "publish_directory_between_owned_parents_exclusive",
                        side_effect=foreign,
                    ),
                    self.assertRaises(FileExistsError),
                ):
                    owner.publish_all()
                self.assertTrue((owner.path / "files/d000000/deep/data").is_file())
        self.assertEqual((self.root / "new/foreign").read_bytes(), b"keep")
        self.assertFalse((self.root / "new/deep").exists())

    def test_concurrent_portable_directory_alias_is_preserved(self):
        self.metadata = (RetainedLayoutMetadataIntent("new/data", b"new"),)
        publish = actions.publish_directory_between_owned_parents_exclusive

        def alias(source, target, **kwargs):
            (target.parent / "NEW").mkdir()
            (target.parent / "NEW/foreign").write_bytes(b"keep")
            return publish(source, target, **kwargs)

        with _project_lifecycle_custody(
            self.root, operation="onboard-adopt", _require_new_primary=True
        ) as custody:
            intent = self.prepare(custody)
            with self.acquire(custody, intent) as owner:
                with (
                    patch.object(
                        actions,
                        "publish_directory_between_owned_parents_exclusive",
                        side_effect=alias,
                    ),
                    self.assertRaises(FileExistsError),
                ):
                    owner.publish_all()
                self.assertTrue((owner.path / "files/d000000/data").is_file())
        self.assertEqual((self.root / "NEW/foreign").read_bytes(), b"keep")
        self.assertNotIn("new", {entry.name for entry in self.root.iterdir()})
        self.assertFalse((self.root / "NEW/data").exists())

    def test_foreign_nested_staging_member_refuses_before_any_effect(self):
        self.metadata = (RetainedLayoutMetadataIntent("new/deep/data", b"new"),)
        with _project_lifecycle_custody(
            self.root, operation="onboard-adopt", _require_new_primary=True
        ) as custody:
            intent = self.prepare(custody)
            with self.acquire(custody, intent) as owner:
                foreign = owner.path / "files/d000000/deep/foreign"
                foreign.write_bytes(b"keep")
                with self.assertRaises(ValueError):
                    owner.publish_all()
        self.assertEqual(foreign.read_bytes(), b"keep")
        self.assertFalse((self.root / "new").exists())

    def test_failure_after_group_effect_retains_exact_write_ahead_nodes(self):
        self.metadata = (RetainedLayoutMetadataIntent("new/deep/data", b"new"),)
        publish = actions.publish_directory_between_owned_parents_exclusive

        def interrupt(*args, **kwargs):
            publish(*args, **kwargs)
            raise OSError("controlled after group effect")

        with _project_lifecycle_custody(
            self.root, operation="onboard-adopt", _require_new_primary=True
        ) as custody:
            intent = self.prepare(custody)
            with self.acquire(custody, intent) as owner:
                record = json.loads((owner.path / "action.json").read_bytes())
                with (
                    patch.object(
                        actions,
                        "publish_directory_between_owned_parents_exclusive",
                        side_effect=interrupt,
                    ),
                    self.assertRaisesRegex(OSError, "after group effect"),
                ):
                    owner.publish_all()
                self.assertEqual(dict(owner.published), {})
                self.assertEqual(
                    actions.directory_node(self.root / "new"),
                    tuple(record["groups"][0]["directories"][0]["physical"][:3]),
                )
                node = (self.root / "new/deep/data").stat()
                self.assertEqual(
                    (node.st_dev, node.st_ino),
                    tuple(record["metadata"][0]["physical"][:2]),
                )
                self.assertFalse((owner.path / "files/d000000").exists())
        self.assertEqual((self.root / "new/deep/data").read_bytes(), b"new")

    def test_partial_group_publication_retains_next_stage_and_original(self):
        self.metadata = (
            RetainedLayoutMetadataIntent("a/data", b"one"),
            RetainedLayoutMetadataIntent("b/data", b"two"),
        )
        publish = actions.publish_directory_between_owned_parents_exclusive
        count = 0

        def interrupt(*args, **kwargs):
            nonlocal count
            count += 1
            if count == 2:
                raise OSError("controlled before second group")
            return publish(*args, **kwargs)

        with _project_lifecycle_custody(
            self.root, operation="onboard-adopt", _require_new_primary=True
        ) as custody:
            intent = self.prepare(custody)
            with self.acquire(custody, intent) as owner:
                with (
                    patch.object(
                        actions,
                        "publish_directory_between_owned_parents_exclusive",
                        side_effect=interrupt,
                    ),
                    self.assertRaisesRegex(OSError, "second group"),
                ):
                    owner.publish_all()
                self.assertEqual(dict(owner.published).keys(), {"a/data"})
                self.assertEqual(
                    (owner.path / "files/d000001/data").read_bytes(), b"two"
                )
        self.assertEqual((self.root / "a/data").read_bytes(), b"one")
        self.assertFalse((self.root / "b").exists())
        self.assertEqual(self.source.read_bytes(), b"original\0")

    def test_late_group_byte_change_is_refused_and_preserved(self):
        self.metadata = (RetainedLayoutMetadataIntent("new/data", b"new"),)
        sync = os.fsync
        changed = False

        def alter(descriptor):
            nonlocal changed
            sync(descriptor)
            target = self.root / "new/data"
            if target.exists() and not changed:
                changed = True
                node = target.stat()
                target.write_bytes(b"BAD")
                os.utime(target, ns=(node.st_atime_ns, node.st_mtime_ns))

        with _project_lifecycle_custody(
            self.root, operation="onboard-adopt", _require_new_primary=True
        ) as custody:
            intent = self.prepare(custody)
            with self.acquire(custody, intent) as owner:
                with (
                    patch.object(actions.os, "fsync", side_effect=alter),
                    self.assertRaises(ValueError),
                ):
                    owner.publish_all()
        self.assertTrue(changed)
        self.assertEqual((self.root / "new/data").read_bytes(), b"BAD")

    def test_future_original_input_added_during_group_effect_is_not_hidden(self):
        self.metadata = (RetainedLayoutMetadataIntent("new/data", b"new"),)
        publish = actions.publish_directory_between_owned_parents_exclusive

        def add_original(*args, **kwargs):
            publish(*args, **kwargs)
            (self.root / "future-original").write_bytes(b"keep")

        with _project_lifecycle_custody(
            self.root, operation="onboard-adopt", _require_new_primary=True
        ) as custody:
            intent = self.prepare(custody)
            with self.acquire(custody, intent) as owner:
                with (
                    patch.object(
                        actions,
                        "publish_directory_between_owned_parents_exclusive",
                        side_effect=add_original,
                    ),
                    self.assertRaises(ValueError),
                ):
                    owner.publish_all()
        self.assertEqual((self.root / "future-original").read_bytes(), b"keep")
        self.assertEqual((self.root / "new/data").read_bytes(), b"new")

    def test_independent_project_cannot_gain_metadata_descendants(self):
        (self.root / "shared/literate.project.json").write_bytes(b"{}")
        self.original = self.capture()
        self.metadata = (RetainedLayoutMetadataIntent("shared/new/data", b"new"),)
        with _project_lifecycle_custody(
            self.root, operation="onboard-adopt", _require_new_primary=True
        ) as custody:
            intent = self.prepare(custody)
            with (
                self.assertRaisesRegex(ValueError, "independent project boundary"),
                self.acquire(custody, intent),
            ):
                self.fail("Nested project authority must remain independent")
            self.assertEqual(list(self.store.glob("action-*")), [])
        self.assertFalse((self.root / "shared/new").exists())

    def test_legacy_existing_parent_intent_keeps_its_read_and_publication_behavior(
        self,
    ):
        with _project_lifecycle_custody(
            self.root, operation="onboard-adopt", _require_new_primary=True
        ) as custody:
            intent = self.prepare(custody)
            document = intent.to_dict()
            document["schema"] = "literate-ai/retained-layout-prepared-intent@1"
            del document["directories"]
            del document["runtime"]
            (intent.path / "intent.json").write_bytes(canonical_json_bytes(document))
            intent = read_layout_recovery_intent(
                intent.path,
                project_root=self.root,
                expected_identity=canonical_identity(document).uri,
            )
            with self.acquire(custody, intent) as owner:
                self.assertEqual(
                    owner.publish_all(), ("alpha.json", "shared/beta.json")
                )
        self.assertEqual(self.source.read_bytes(), b"original\0")

    def test_changed_staged_directory_is_preserved_and_refused(self):
        self.metadata = (RetainedLayoutMetadataIntent("new/deep/data", b"new"),)
        with _project_lifecycle_custody(
            self.root, operation="onboard-adopt", _require_new_primary=True
        ) as custody:
            intent = self.prepare(custody)
            with self.acquire(custody, intent) as owner:
                group = owner.path / "files/d000000"
                (group / "deep").rename(group / "retained-original-stage")
                (group / "deep").mkdir()
                (group / "deep/foreign").write_bytes(b"keep")
                with self.assertRaises(ValueError):
                    owner.publish_all()
        self.assertEqual((group / "deep/foreign").read_bytes(), b"keep")
        self.assertEqual((group / "retained-original-stage/data").read_bytes(), b"new")
        self.assertFalse((self.root / "new").exists())

    def test_late_published_directory_mode_change_is_preserved_and_refused(self):
        self.metadata = (RetainedLayoutMetadataIntent("new/data", b"new"),)
        publish = actions.publish_directory_between_owned_parents_exclusive

        def change_mode(source, target, **kwargs):
            publish(source, target, **kwargs)
            target.chmod(0o700)

        with _project_lifecycle_custody(
            self.root, operation="onboard-adopt", _require_new_primary=True
        ) as custody:
            intent = self.prepare(custody)
            with self.acquire(custody, intent) as owner:
                with (
                    patch.object(
                        actions,
                        "publish_directory_between_owned_parents_exclusive",
                        side_effect=change_mode,
                    ),
                    self.assertRaises(ValueError),
                ):
                    owner.publish_all()
        self.assertEqual((self.root / "new").stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.root / "new/data").read_bytes(), b"new")

    def test_actual_child_exit_after_group_rename_keeps_pre_effect_record_and_archive(
        self,
    ):
        marker = self.base / "child-intent-identity"
        script = """
import os,sys
from pathlib import Path
from literate_ai.adapters import retained_layout_action as actions
from literate_ai.adapters.lifecycle_lock import _project_lifecycle_custody
from literate_ai.adapters.retained_layout_inventory import (
 observe_original_retained_namespace,
)
from literate_ai.adapters.retained_layout_recovery import (
 RetainedLayoutMetadataIntent,prepare_initial_layout_recovery_intent,
)
from literate_ai.contracts.retained_project import RetainedProjectLimits
root,store,marker=map(Path,sys.argv[1:])
original=observe_original_retained_namespace(root,RetainedProjectLimits(100,4096,32768))
plan='sha256:'+'a'*64
publish=actions.publish_directory_between_owned_parents_exclusive
def interrupt(*args,**kwargs):
 publish(*args,**kwargs)
 os._exit(23)
with _project_lifecycle_custody(
 root,operation='onboard-adopt', _require_new_primary=True,
) as custody:
 intent=prepare_initial_layout_recovery_intent(
  root,original,custody,recovery_root=store,reviewed_plan_identity=plan,
  metadata=(RetainedLayoutMetadataIntent('new/deep/data',b'new'),),
 )
 marker.write_text(intent.identity)
 with actions.acquire_initial_metadata_action(
  root,original,custody,intent,expected_intent_identity=intent.identity,
  expected_plan_identity=plan,acknowledge=True,
 ) as owner:
  actions.publish_directory_between_owned_parents_exclusive=interrupt
  owner.publish_all()
"""
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                script,
                str(self.root),
                str(self.store),
                str(marker),
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 23, result.stderr)
        action = next(self.store.glob("action-*/action.json"))
        record = json.loads(action.read_bytes())
        self.assertEqual(len(record["runtime"]), 2)
        for item in record["runtime"]:
            runtime_file = self.root / item["path"]
            node = runtime_file.stat()
            self.assertEqual((node.st_dev, node.st_ino), tuple(item["physical"][:2]))
            self.assertEqual(
                hashlib.sha256(runtime_file.read_bytes()).hexdigest(), item["sha256"]
            )
        self.assertEqual(
            actions.directory_node(self.root / "new"),
            tuple(record["groups"][0]["directories"][0]["physical"][:3]),
        )
        node = (self.root / "new/deep/data").stat()
        self.assertEqual(
            (node.st_dev, node.st_ino), tuple(record["metadata"][0]["physical"][:2])
        )
        journal = next(self.store.glob("project-*"))
        intent = read_layout_recovery_intent(
            journal, project_root=self.root, expected_identity=marker.read_text()
        )
        self.assertEqual((intent.path / "files/f000000").read_bytes(), b"new")
        self.assertFalse((action.parent / "files/d000000").exists())
        self.assertEqual((self.root / "new/deep/data").read_bytes(), b"new")
        self.assertEqual(self.source.read_bytes(), b"original\0")

    def test_actual_cross_device_store_refuses_before_project_publication(self):
        temporary = tempfile.TemporaryDirectory(dir=second_filesystem(self.root))
        self.addCleanup(temporary.cleanup)
        self.store = Path(temporary.name).resolve()
        self.metadata = (RetainedLayoutMetadataIntent("new/data", b"new"),)
        with _project_lifecycle_custody(
            self.root, operation="onboard-adopt", _require_new_primary=True
        ) as custody:
            intent = self.prepare(custody)
            with self.assertRaises(OSError) as failure, self.acquire(custody, intent):
                self.fail("Cross-device action must refuse")
            self.assertEqual(failure.exception.errno, errno.EXDEV)
            self.assertEqual(list(self.store.glob("action-*")), [])
        self.assertFalse((self.root / "new").exists())
        self.assertEqual(self.source.read_bytes(), b"original\0")

    def test_observed_destination_device_mismatch_refuses_all_steps_before_staging(
        self,
    ):
        self.metadata = (
            RetainedLayoutMetadataIntent("alpha.json", b"first"),
            RetainedLayoutMetadataIntent("shared/new/data", b"second"),
        )
        node = actions.directory_node

        def different_device(path):
            result = node(path)
            return (
                (result[0] + 1, *result[1:]) if path == self.root / "shared" else result
            )

        with _project_lifecycle_custody(
            self.root, operation="onboard-adopt", _require_new_primary=True
        ) as custody:
            intent = self.prepare(custody)
            with (
                patch.object(actions, "directory_node", side_effect=different_device),
                self.assertRaises(OSError) as failure,
                self.acquire(custody, intent),
            ):
                self.fail("Every destination device must pass before publication")
            self.assertEqual(failure.exception.errno, errno.EXDEV)
            self.assertEqual(list(self.store.glob("action-*")), [])
        self.assertFalse((self.root / "alpha.json").exists())
        self.assertFalse((self.root / "shared/new").exists())

    def test_original_directory_alias_cannot_gain_framework_descendants(self):
        (self.root / "original-alias").symlink_to("shared", target_is_directory=True)
        self.original = self.capture()
        with _project_lifecycle_custody(
            self.root, operation="onboard-adopt", _require_new_primary=True
        ) as custody:
            intent = self.prepare(custody)
            with (
                self.assertRaisesRegex(ValueError, "alias boundary"),
                self.acquire(custody, intent),
            ):
                self.fail("Original alias must not cross the proposed partition")
        self.assertFalse((self.root / "alpha.json").exists())
        self.assertTrue((self.root / "original-alias").is_symlink())

    def test_foreign_stage_entry_is_preserved_and_refused(self):
        with _project_lifecycle_custody(
            self.root, operation="onboard-adopt", _require_new_primary=True
        ) as custody:
            intent = self.prepare(custody)
            with self.acquire(custody, intent) as owner:
                foreign = owner.path / "files/foreign"
                foreign.write_bytes(b"foreign stage")
                with self.assertRaises(ValueError):
                    owner.publish_all()
        self.assertEqual(foreign.read_bytes(), b"foreign stage")
        self.assertFalse((self.root / "alpha.json").exists())
