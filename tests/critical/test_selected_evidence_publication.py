"""Actual evidence commits, native interruption and explicit fresh recovery."""

import hashlib
import json
import os
import pickle
import subprocess
import sys
import unittest
from unittest.mock import patch

from literate_ai.adapters import selected_evidence_publication as publication
from literate_ai.adapters import selected_evidence_recovery as recovery
from literate_ai.adapters.exclusive_file import file_observation_stamp
from literate_ai.adapters.harness_inventory import HARNESS_BASELINE_SCHEMA
from literate_ai.adapters.lifecycle_lock import _project_lifecycle_custody
from literate_ai.adapters.retained_layout_runtime_origin import refresh_runtime_origin
from literate_ai.adapters.selected_evidence_records import (
    observe_evidence_publication,
    read_evidence_publication,
)
from literate_ai.adapters.selected_evidence_recovery import (
    plan_evidence_publication_recovery,
    recover_evidence_publication,
)
from literate_ai.adapters.selected_harness_source import capture_selected_harness_source
from tests.critical import test_selected_harness_evidence as fixtures


@unittest.skipIf(os.name == "nt", "Evidence publication requires native POSIX custody")
class SelectedEvidencePublicationTests(unittest.TestCase):
    def fixture(self, implementation="."):
        helper = fixtures.SelectedHarnessEvidenceTests("runTest")
        self.addCleanup(helper.doCleanups)
        case, source, expected = helper.fixture(implementation)
        store = case.base / "evidence-publication"
        store.mkdir(mode=0o700)
        return case, source, expected, store

    def publish(self, case, previous, store):
        with _project_lifecycle_custody(
            case.root, operation="evidence-publication-test"
        ) as custody:
            origin = (
                None
                if previous.runtime_origin is None
                else refresh_runtime_origin(previous.runtime_origin, custody)
            )
            source = capture_selected_harness_source(case.root, runtime_origin=origin)
            return publication.publish_initial_selected_evidence(
                source,
                custody,
                recovery_root=store,
                expected_source_identity=source.identity,
                acknowledge=True,
                timeout_seconds=60,
            )

    def test_real_publication_preserves_source_at_all_selected_coordinates(self):
        for implementation in (
            ".",
            "retained",
            "nested/source",
            "components/chosen/implementation",
        ):
            with self.subTest(implementation=implementation):
                case, source, expected, store = self.fixture(implementation)
                result = self.publish(case, source, store)
                self.assertEqual(
                    result["state"], "evidence-published-awaiting-qualification"
                )
                self.assertFalse(result["qualified"])
                saved = read_evidence_publication(
                    store,
                    project_root=case.root,
                    expected_identity=result["record_identity"],
                )
                observed = observe_evidence_publication(saved)
                self.assertEqual(
                    observed["progress"], 2 * len(saved.to_dict()["files"])
                )
                self.assertTrue(
                    all(status == "published" for status in observed["statuses"])
                )
                self.assertEqual(
                    json.loads(
                        (case.root / ".literate/legacy-lift-shift.json").read_bytes()
                    )["state"],
                    "passed",
                )
                baseline = json.loads(
                    (case.root / ".literate/legacy-harness-baseline.json").read_bytes()
                )
                self.assertEqual(baseline["schema"], HARNESS_BASELINE_SCHEMA)
                self.assertEqual(baseline["state"], "passed")
                self.assertEqual(
                    capture_selected_harness_source(
                        case.root, runtime_origin=source.runtime_origin
                    ).tree,
                    expected,
                )
                for index, row in enumerate(saved.to_dict()["files"]):
                    self.assertEqual(
                        hashlib.sha256(
                            (store / "old" / str(index)).read_bytes()
                        ).hexdigest(),
                        row["old_sha256"],
                    )
                self.assertFalse((case.root / "verification/current.json").exists())

    def interrupted(self, implementation="retained"):
        case, source, expected, store = self.fixture(implementation)
        move = publication.publish_file_between_owned_parents_exclusive
        calls = 0

        def interrupt(*args, **kwargs):
            nonlocal calls
            result = move(*args, **kwargs)
            calls += 1
            if calls == 3:
                raise OSError("native effect completed before interruption")
            return result

        with patch.object(
            publication,
            "publish_file_between_owned_parents_exclusive",
            side_effect=interrupt,
        ):
            with self.assertRaises(publication.EvidencePublicationError) as error:
                self.publish(case, source, store)
        saved = read_evidence_publication(
            store,
            project_root=case.root,
            expected_identity=error.exception.record_identity,
        )
        self.assertEqual(observe_evidence_publication(saved)["progress"], 3)
        return case, source, expected, store, saved

    def test_explicit_finish_and_rollback_from_actual_native_prefix(self):
        for direction, implementation in (("finish", "retained"), ("rollback", ".")):
            with self.subTest(direction=direction):
                case, source, expected, store, saved = self.interrupted(implementation)
                plan = plan_evidence_publication_recovery(
                    case.root,
                    store,
                    expected_record_identity=saved.identity,
                    direction=direction,
                )
                with self.assertRaises(ValueError):
                    recover_evidence_publication(
                        plan, expected_plan_identity=plan.identity, acknowledge=False
                    )
                result = recover_evidence_publication(
                    plan, expected_plan_identity=plan.identity, acknowledge=True
                )
                observed = result["observation"]
                self.assertEqual(
                    observed["progress"],
                    0 if direction == "rollback" else 2 * len(saved.to_dict()["files"]),
                )
                self.assertEqual(
                    capture_selected_harness_source(
                        case.root, runtime_origin=source.runtime_origin
                    ).tree,
                    expected,
                )
                if direction == "rollback":
                    for row in saved.to_dict()["files"]:
                        self.assertEqual(
                            list(
                                file_observation_stamp(
                                    (case.root / row["path"]).lstat()
                                )
                            ),
                            row["old_physical"],
                        )
                    self.assertEqual(
                        json.loads(
                            (
                                case.root / ".literate/legacy-lift-shift.json"
                            ).read_bytes()
                        )["state"],
                        "placed-awaiting-evidence-renewal",
                    )
                with self.assertRaisesRegex(ValueError, "stale"):
                    recover_evidence_publication(
                        plan, expected_plan_identity=plan.identity, acknowledge=True
                    )
                opposite = "rollback" if direction == "finish" else "finish"
                with self.assertRaisesRegex(ValueError, "another direction"):
                    plan_evidence_publication_recovery(
                        case.root,
                        store,
                        expected_record_identity=saved.identity,
                        direction=opposite,
                    )

    def test_directory_authority_edits_invalidate_review_even_with_restored_times(self):
        case, source, _, _ = self.fixture("retained")
        for relative in (
            ".literate/harness-inventory.json",
            "litai.harness.mk",
            "components/chosen/component.md",
        ):
            with self.subTest(relative=relative):
                path = case.root / relative
                before, node = path.read_bytes(), path.stat()
                path.write_bytes(before + b"\n")
                os.utime(path, ns=(node.st_atime_ns, node.st_mtime_ns))
                with self.assertRaisesRegex(ValueError, "changed"):
                    source.require_current()
                path.write_bytes(before)
                source.require_current()

    def test_closed_live_execution_and_saved_record_cannot_replay_effects(self):
        case, source, _, store = self.fixture("retained")
        owners = []
        start = publication._start_execution

        def capture(*args, **kwargs):
            owner = start(*args, **kwargs)
            owners.append(owner)
            return owner

        with patch.object(publication, "_start_execution", side_effect=capture):
            self.publish(case, source, store)
        owner = owners[0]
        with self.assertRaisesRegex(ValueError, "no longer live"):
            owner.execute()
        with self.assertRaises(TypeError):
            pickle.dumps(owner)
        with self.assertRaises(AttributeError):
            owner.direction = "rollback"
        with self.assertRaises(TypeError):
            publication._move_metadata_step(
                owner.saved, 0, forward=True, owner=owner.saved
            )

    def test_fresh_process_finishes_after_real_producer_exit_and_archives_hint(self):
        case, source, expected, store = self.fixture()
        args = {
            "root": str(case.root),
            "store": str(store),
            "placement": case.placement_result,
        }
        producer = r"""
import json,os,sys
from pathlib import Path
from literate_ai.adapters import selected_evidence_publication as p
from literate_ai.adapters.lifecycle_lock import _project_lifecycle_custody
from literate_ai.adapters.retained_layout_runtime_handoff import (
 read_initial_runtime_origin,
)
from literate_ai.adapters.retained_layout_runtime_origin import refresh_runtime_origin
from literate_ai.adapters.selected_harness_source import capture_selected_harness_source
a=json.loads(sys.argv[1]);root=Path(a['root']);r=a['placement']
origin=read_initial_runtime_origin(Path(r['runtime_publication_path']),project_root=root,expected_publication_identity=r['runtime_publication_identity'],expected_observation_identity=r['runtime_observation_identity'])
move=p._move_metadata_step
def die(saved,progress,**kw):
 move(saved,progress,**kw)
 print(saved.identity,flush=True)
 os._exit(23)
p._move_metadata_step=die
with _project_lifecycle_custody(root,operation='abrupt-evidence-producer') as custody:
 current=capture_selected_harness_source(root,runtime_origin=refresh_runtime_origin(origin,custody))
 p.publish_initial_selected_evidence(current,custody,recovery_root=Path(a['store']),expected_source_identity=current.identity,acknowledge=True,timeout_seconds=60)
"""
        child = subprocess.run(
            (sys.executable, "-c", producer, json.dumps(args)),
            capture_output=True,
            text=True,
            timeout=180,
        )
        self.assertEqual(child.returncode, 23, child.stderr)
        identity = child.stdout.strip()
        saved = read_evidence_publication(
            store, project_root=case.root, expected_identity=identity
        )
        self.assertEqual(
            observe_evidence_publication(saved)["runtime_position"], "project"
        )
        recovery = r"""
import json,sys
from literate_ai.adapters.selected_evidence_recovery import (
 plan_evidence_publication_recovery, recover_evidence_publication,
)
a=json.loads(sys.argv[1]);p=plan_evidence_publication_recovery(a['root'],a['store'],expected_record_identity=a['identity'],direction='finish')
print(json.dumps(recover_evidence_publication(p,expected_plan_identity=p.identity,acknowledge=True)))
"""
        args["identity"] = identity
        child = subprocess.run(
            (sys.executable, "-c", recovery, json.dumps(args)),
            capture_output=True,
            text=True,
            timeout=180,
        )
        self.assertEqual(child.returncode, 0, child.stderr)
        self.assertEqual(
            json.loads(child.stdout)["observation"]["runtime_position"], "archived"
        )
        self.assertEqual(
            capture_selected_harness_source(
                case.root, runtime_origin=source.runtime_origin
            ).tree,
            expected,
        )
        self.assertEqual(
            list(file_observation_stamp((store / "runtime-owner.json").lstat())),
            saved.to_dict()["runtime"][1]["physical"],
        )

    def test_foreign_destination_after_retirement_is_preserved(self):
        case, source, _, store = self.fixture("retained")
        move = publication.publish_file_between_owned_parents_exclusive
        foreign = []

        def race(before, after, **kwargs):
            if before.parent == store / "new" and not foreign:
                after.write_bytes(b"foreign concurrent metadata")
                foreign.append(after)
            return move(before, after, **kwargs)

        with patch.object(
            publication,
            "publish_file_between_owned_parents_exclusive",
            side_effect=race,
        ):
            with self.assertRaises(publication.EvidencePublicationError):
                self.publish(case, source, store)
        self.assertEqual(foreign[0].read_bytes(), b"foreign concurrent metadata")
        self.assertTrue((store / "old/0").is_file())
        self.assertTrue((store / "new/0").is_file())
        self.assertEqual(
            (source.implementation_root / "main.py").read_bytes(),
            b"print('retained')\n",
        )

    def test_source_edit_after_a_native_effect_refuses_without_rollback(self):
        case, source, _, store = self.fixture("retained")
        move = publication._move_metadata_step

        def race(*args, **kwargs):
            result = move(*args, **kwargs)
            path = source.implementation_root / "main.py"
            node = path.stat()
            path.write_bytes(b"print('changed!')\n")
            os.utime(path, ns=(node.st_atime_ns, node.st_mtime_ns))
            return result

        with patch.object(publication, "_move_metadata_step", side_effect=race):
            with self.assertRaises(publication.EvidencePublicationError) as error:
                self.publish(case, source, store)
        self.assertEqual(
            (source.implementation_root / "main.py").read_bytes(),
            b"print('changed!')\n",
        )
        self.assertTrue((store / "old/0").exists())
        with self.assertRaisesRegex(ValueError, "outside"):
            plan_evidence_publication_recovery(
                case.root,
                store,
                expected_record_identity=error.exception.record_identity,
                direction="rollback",
            )

    def test_partial_direction_file_requires_fresh_review_and_resumes_exact_prefix(
        self,
    ):
        case, source, expected, store, saved = self.interrupted()
        plan = plan_evidence_publication_recovery(
            case.root,
            store,
            expected_record_identity=saved.identity,
            direction="finish",
        )
        write = os.write

        def partial(descriptor, data):
            write(descriptor, data[:13])
            raise OSError("partial recovery direction write")

        with patch.object(recovery.os, "write", side_effect=partial):
            with self.assertRaisesRegex(OSError, "partial"):
                recover_evidence_publication(
                    plan, expected_plan_identity=plan.identity, acknowledge=True
                )
        self.assertEqual((store / "direction.json").stat().st_size, 13)
        self.assertEqual(observe_evidence_publication(saved)["progress"], 3)
        with self.assertRaisesRegex(ValueError, "stale"):
            recover_evidence_publication(
                plan, expected_plan_identity=plan.identity, acknowledge=True
            )
        fresh = plan_evidence_publication_recovery(
            case.root,
            store,
            expected_record_identity=saved.identity,
            direction="finish",
        )
        recover_evidence_publication(
            fresh, expected_plan_identity=fresh.identity, acknowledge=True
        )
        self.assertEqual(
            capture_selected_harness_source(
                case.root, runtime_origin=source.runtime_origin
            ).tree,
            expected,
        )

    def test_timestamp_change_is_valid_but_same_byte_record_replacement_refuses(self):
        case, _, _, store, saved = self.interrupted()
        node = saved.path.stat()
        os.utime(saved.path, ns=(node.st_atime_ns, node.st_mtime_ns + 1000000000))
        read_evidence_publication(
            store, project_root=case.root, expected_identity=saved.identity
        )
        raw = saved.path.read_bytes()
        with saved.path.open("rb"):
            saved.path.unlink()
            saved.path.write_bytes(raw)
            saved.path.chmod(0o600)
            with self.assertRaisesRegex(ValueError, "native identity"):
                plan_evidence_publication_recovery(
                    case.root,
                    store,
                    expected_record_identity=saved.identity,
                    direction="finish",
                )

    def test_directory_nlink_change_matches_but_inode_change_refuses(self):
        from literate_ai.adapters.selected_evidence_records import (
            _comparable_project_state,
            _directory_identity,
        )

        before = [10, 200, 0o40700, 100, 1000, 1000, 4, 501, 20]
        apfs_after = [10, 200, 0o40700, 128, 2000, 2000, 5, 501, 20]
        replaced = [10, 201, 0o40700, 100, 1000, 1000, 4, 501, 20]
        self.assertEqual(_directory_identity(before), _directory_identity(apfs_after))
        self.assertNotEqual(_directory_identity(before), _directory_identity(replaced))
        self.assertEqual(
            _comparable_project_state(
                {"root": before, "git": None, "directories": {"a": before}, "files": {}}
            ),
            _comparable_project_state(
                {
                    "root": apfs_after,
                    "git": None,
                    "directories": {"a": apfs_after},
                    "files": {},
                }
            ),
        )
