"""Native causal direction changes, interrupted successors and closed history."""

import json
import os
import pickle
import subprocess
import sys
import unittest
from dataclasses import replace
from unittest.mock import patch

from literate_ai._cache_lock import CacheLockError, _acquire, _release
from literate_ai.adapters import retained_layout_source_recovery_direction as directions
from literate_ai.adapters import retained_layout_source_recovery_execution as execution
from literate_ai.adapters import retained_layout_source_recovery_history as history
from literate_ai.adapters.retained_layout_source_recovery_direction_plan import (
    plan_source_recovery_direction,
)
from literate_ai.adapters.retained_layout_source_recovery_journal import (
    read_source_recovery_journal,
)
from literate_ai.adapters.retained_layout_source_recovery_observation import (
    observe_source_recovery,
)
from literate_ai.adapters.retained_layout_source_recovery_resume_plan import (
    plan_source_recovery_resume,
)
from literate_ai.contracts.identity import canonical_identity, canonical_json_bytes
from tests.critical import test_retained_layout_source_recovery_execution as fixtures


@unittest.skipIf(os.name == "nt", "Source direction renewal requires POSIX")
class SourceRecoveryDirectionTests(unittest.TestCase):
    def fixture(self, direction="rollback", layout="new/retained"):
        helper = fixtures.SourceRecoveryExecutionTests()
        self.addCleanup(helper.doCleanups)
        with fixtures.compact_retained_layout_templates():
            case, reservation, initial = helper.fixture(direction, layout)
        with helper.acquire(case, initial) as owner:
            journal = owner.journal
            native = execution.move_source_entry_exclusive

            def stop(*args, **kwargs):
                native(*args, **kwargs)
                raise RuntimeError("controlled original interruption")

            if journal.to_dict()["reviewed_plan"]["steps"]:
                with (
                    patch.object(execution, "move_source_entry_exclusive", stop),
                    self.assertRaises(RuntimeError),
                ):
                    owner.execute_all()
            else:
                self.assertTrue(owner.execute_all().to_dict()["complete"])
        return case, reservation, journal

    def acquire(self, case, plan, **overrides):
        options = dict(
            plan=plan, expected_plan_identity=plan.identity, acknowledge=True
        )
        options.update(overrides)
        return directions.acquire_source_recovery_direction_execution(
            case.root, **options
        )

    def read(self, case, reservation, journal):
        return read_source_recovery_journal(
            journal.path,
            project_root=case.root,
            reservation_path=reservation.path,
            expected_reservation_identity=reservation.identity,
            expected_identity=journal.identity,
        )

    def test_root_plain_nested_changes_preserve_topology_and_every_original_journal(
        self,
    ):
        for layout in (".", "retained", "new/retained"):
            with self.subTest(layout=layout):
                case, reservation, current = self.fixture("rollback", layout)
                records = [current]
                for selected in ("finish", "rollback", "finish"):
                    original = {
                        record.path: record.path.read_bytes() for record in records
                    }
                    plan = plan_source_recovery_direction(
                        case.root, current, direction=selected
                    )
                    with self.acquire(case, plan) as owner:
                        successor = owner.journal
                        self.assertEqual(
                            successor.path,
                            history.source_recovery_successor_path(current),
                        )
                        self.assertEqual(owner.observe().to_dict()["progress"], 0)
                        self.assertEqual(successor.path.stat().st_mode & 0o777, 0o600)
                        for access, _, name, _, _ in (*owner.custody._pins, owner._pin):
                            case.lease(access.root / name, busy=True)
                        result = owner.execute_all().to_dict()
                        self.assertTrue(result["complete"])
                        self.assertFalse(result["qualified"])
                    for record in records:
                        self.assertEqual(
                            record.path.read_bytes(), original[record.path]
                        )
                        self.assertEqual(self.read(case, reservation, record), record)
                        with self.assertRaisesRegex(ValueError, "successor"):
                            observe_source_recovery(case.root, record)
                    records.append(successor)
                    current = successor
                    prefix = (
                        "" if layout == "." or selected == "rollback" else layout + "/"
                    )
                    source, peer = (
                        case.root / (prefix + "src/data"),
                        case.root / (prefix + "src/peer"),
                    )
                    self.assertEqual(source.read_bytes(), b"original bytes\0")
                    self.assertEqual(source.stat().st_ino, peer.stat().st_ino)
                    self.assertEqual(source.stat().st_mode & 0o777, 0o751)
                    self.assertEqual(os.readlink(case.root / (prefix + "alias")), "src")
                    self.assertEqual(
                        (case.root / (prefix + "src/empty")).stat().st_mode & 0o777,
                        0o711,
                    )
                self.assertEqual(len(current.to_dict()["history"]), 3)

    def test_fresh_process_crash_after_successor_effect_resumes_new_direction(
        self,
    ):
        case, reservation, old = self.fixture()
        script = """
import os,sys
from pathlib import Path
from unittest.mock import patch
from literate_ai.adapters import retained_layout_source_recovery_journal as journals
from literate_ai.adapters import retained_layout_source_recovery_direction_plan as plans
from literate_ai.adapters import retained_layout_source_recovery_direction as changes
from literate_ai.adapters import retained_layout_source_recovery_execution as execution
root,source_path,source_identity,journal_path,journal_identity=sys.argv[1:]
root=Path(root)
journal=journals.read_source_recovery_journal(Path(journal_path),project_root=root,reservation_path=Path(source_path),expected_reservation_identity=source_identity,expected_identity=journal_identity)
plan=plans.plan_source_recovery_direction(root,journal,direction='finish')
native=execution.move_source_entry_exclusive
def crash(*args,**kwargs):
 native(*args,**kwargs)
 os._exit(23)
with changes.acquire_source_recovery_direction_execution(
 root,plan=plan,expected_plan_identity=plan.identity,acknowledge=True
) as owner:
 print(owner.journal.identity,flush=True)
 with patch.object(execution,'move_source_entry_exclusive',crash):
  owner.execute_all()
 raise AssertionError('crash callback missed')
"""
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                script,
                str(case.root),
                str(reservation.path),
                reservation.identity,
                str(old.path),
                old.identity,
            ],
            capture_output=True,
            text=True,
            timeout=180,
        )
        self.assertEqual(result.returncode, 23, result.stderr)
        current = read_source_recovery_journal(
            history.source_recovery_successor_path(old),
            project_root=case.root,
            reservation_path=reservation.path,
            expected_reservation_identity=reservation.identity,
            expected_identity=result.stdout.strip(),
        )
        raw = current.path.read_bytes()
        self.assertEqual(
            observe_source_recovery(case.root, current).to_dict()["progress"], 1
        )
        plan = plan_source_recovery_resume(case.root, current)
        with execution.acquire_source_recovery_resume_execution(
            case.root, plan=plan, expected_plan_identity=plan.identity, acknowledge=True
        ) as owner:
            self.assertEqual(len(owner.custody._pins), 6)
            self.assertTrue(owner.execute_all().to_dict()["complete"])
        self.assertEqual(current.path.read_bytes(), raw)

    def test_no_acknowledgement_stale_plan_closed_fork_and_serialized_owner_refuse(
        self,
    ):
        case, _, current = self.fixture()
        plan = plan_source_recovery_direction(case.root, current, direction="finish")
        before = case.project_snapshot()
        for overrides in (
            {"acknowledge": False},
            {"expected_plan_identity": "sha256:" + "f" * 64},
        ):
            with self.assertRaises(ValueError), self.acquire(case, plan, **overrides):
                self.fail("Unacknowledged direction acquired")
        self.assertFalse(history.source_recovery_successor_path(current).exists())
        with self.acquire(case, plan) as owner:
            with self.assertRaises(TypeError):
                pickle.dumps(owner)
            with self.assertRaises(AttributeError):
                owner.journal = None
            child = os.fork()
            if child == 0:
                try:
                    owner.execute_all()
                except ValueError:
                    os._exit(23)
                os._exit(99)
            _, status = os.waitpid(child, 0)
            self.assertEqual(os.waitstatus_to_exitcode(status), 23)
            self.assertEqual(case.project_snapshot(), before)
        with self.assertRaises(ValueError):
            owner.execute_all()
        with self.assertRaises(ValueError), self.acquire(case, plan):
            self.fail("Superseded plan silently reused")

    def test_historical_read_is_passive_and_rehashed_noncausal_observations_refuse(
        self,
    ):
        case, reservation, old = self.fixture()
        plan = plan_source_recovery_direction(case.root, old, direction="finish")
        with self.acquire(case, plan) as owner:
            current = owner.journal
        base = current.to_dict()
        for field in (
            "inode",
            "path",
            "ctime",
            "progress",
            "qualified",
            "direction",
            "history",
        ):
            document = json.loads(json.dumps(base))
            observation = document["initial_observation"]
            if field == "inode":
                observation["nodes"][-1]["physical"][1] += 1
            elif field == "path":
                observation["nodes"][-1]["path"] = "foreign"
            elif field == "ctime":
                row = next(
                    row
                    for row in observation["nodes"]
                    if row["path"].endswith("src/data")
                )
                row["physical"][5] += 1
            elif field == "progress":
                observation["progress"] = True
            elif field == "qualified":
                observation["qualified"] = True
            elif field == "direction":
                document["reviewed_plan"]["direction"] = "rollback"
            else:
                document["history"] = []
            document["initial_observation_identity"] = canonical_identity(
                observation
            ).uri
            document["reviewed_plan"]["observation_identity"] = document[
                "initial_observation_identity"
            ]
            document["reviewed_plan_identity"] = canonical_identity(
                document["reviewed_plan"]
            ).uri
            forged = replace(
                current,
                identity=canonical_identity(document).uri,
                canonical_bytes=canonical_json_bytes(document),
            )
            with self.subTest(field=field), self.assertRaises(ValueError):
                history._validate_direction_journal(
                    forged,
                    case.root,
                    reservation,
                    document["store_node"],
                    old,
                    base["history"],
                )
        (case.root / "foreign").write_bytes(b"preserve late input")
        self.assertEqual(self.read(case, reservation, current), current)
        with self.assertRaises(ValueError):
            observe_source_recovery(case.root, current)
        self.assertEqual((case.root / "foreign").read_bytes(), b"preserve late input")

    def test_same_byte_ancestor_replacement_refuses_before_any_source_effect(self):
        case, _, old = self.fixture()
        plan = plan_source_recovery_direction(case.root, old, direction="finish")
        with self.acquire(case, plan) as owner:
            before = case.project_snapshot()
            replacement = old.path.with_name("replacement")
            replacement.write_bytes(old.path.read_bytes())
            replacement.chmod(0o600)
            replacement.replace(old.path)
            with (
                patch.object(execution, "move_source_entry_exclusive") as move,
                self.assertRaises(ValueError),
            ):
                owner.execute_all()
            move.assert_not_called()
            self.assertEqual(case.project_snapshot(), before)

    def test_canonical_successor_race_and_failed_stage_preserve_foreign_data(self):
        for failure in ("race", "sync"):
            with self.subTest(failure=failure):
                case, _, old = self.fixture()
                plan = plan_source_recovery_direction(
                    case.root, old, direction="finish"
                )
                before = case.project_snapshot()
                target = history.source_recovery_successor_path(old)
                native = directions.publish_file_between_owned_parents_exclusive

                def race(source, destination, _native=native, **kwargs):
                    destination.write_bytes(b"foreign direction")
                    return _native(source, destination, **kwargs)

                with directions.acquire_source_recovery_direction_custody(
                    case.root,
                    plan=plan,
                    expected_plan_identity=plan.identity,
                    acknowledge=True,
                ) as owner:
                    if failure == "race":
                        context = patch.object(
                            directions,
                            "publish_file_between_owned_parents_exclusive",
                            race,
                        )
                    else:
                        context = patch.object(
                            directions.os,
                            "fsync",
                            side_effect=OSError("controlled sync refusal"),
                        )
                    with context, self.assertRaises((OSError, ValueError)):
                        directions.prepare_source_recovery_direction_journal(
                            owner, expected_plan_identity=plan.identity
                        )
                self.assertEqual(case.project_snapshot(), before)
                stages = list(target.parent.glob(".source-direction-stage-*"))
                self.assertEqual(len(stages), 1)
                if failure == "race":
                    self.assertEqual(target.read_bytes(), b"foreign direction")
                else:
                    self.assertFalse(target.exists())
                    # An uncertain predecessor stage is not silently replaced on retry.
                    with self.assertRaises(FileExistsError), self.acquire(case, plan):
                        self.fail("Uncertain stage silently replaced")

    def test_finite_history_and_prospective_storage_refuse_without_source_changes(self):
        case, reservation, current = self.fixture()
        with patch.object(history, "_HISTORY_LIMIT", 3):
            for direction in ("finish", "rollback"):
                plan = plan_source_recovery_direction(
                    case.root, current, direction=direction
                )
                with self.acquire(case, plan) as owner:
                    current = owner.journal
            before = case.project_snapshot()
            with self.assertRaisesRegex(ValueError, "history exceeds"):
                plan_source_recovery_direction(case.root, current, direction="finish")
            self.assertEqual(case.project_snapshot(), before)
            self.assertEqual(self.read(case, reservation, current), current)
            resume = plan_source_recovery_resume(case.root, current)
            with execution.acquire_source_recovery_resume_execution(
                case.root,
                plan=resume,
                expected_plan_identity=resume.identity,
                acknowledge=True,
            ) as owner:
                self.assertEqual(len(owner.custody._pins), 7)
                owner.observe()
        helper = fixtures.SourceRecoveryExecutionTests()
        self.addCleanup(helper.doCleanups)
        case, _, plan = helper.fixture("finish")
        with helper.acquire(case, plan) as owner:
            before = case.project_snapshot()
            with (
                patch.object(history, "_HISTORY_BYTES", 1),
                patch.object(execution, "move_source_entry_exclusive") as move,
            ):
                with self.assertRaisesRegex(ValueError, "prospective history"):
                    owner.execute_all()
                move.assert_not_called()
            self.assertEqual(case.project_snapshot(), before)

    def test_all_predecessor_leases_contend_and_release_before_publication(self):
        case, _, old = self.fixture()
        plan = plan_source_recovery_direction(case.root, old, direction="finish")
        with self.acquire(case, plan) as owner:
            current = owner.journal
        plan = plan_source_recovery_direction(case.root, current, direction="rollback")
        with directions.acquire_source_recovery_direction_custody(
            case.root, plan=plan, expected_plan_identity=plan.identity, acknowledge=True
        ) as owner:
            paths = [access.root / name for access, _, name, _, _ in owner._pins]
            self.assertEqual(len(paths), 7)
        before = case.project_snapshot()
        for path in paths:
            descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
            try:
                _acquire(descriptor, path, timeout_seconds=0)
                with self.assertRaises(CacheLockError), self.acquire(case, plan):
                    self.fail("Contended predecessor lease acquired")
            finally:
                _release(descriptor)
                os.close(descriptor)
            for released in paths:
                case.lease(released, busy=False)
        self.assertEqual(case.project_snapshot(), before)
        self.assertFalse(history.source_recovery_successor_path(current).exists())

    def test_history_reader_rechecks_earlier_frames_after_later_record_reads(self):
        case, reservation, old = self.fixture()
        plan = plan_source_recovery_direction(case.root, old, direction="finish")
        with self.acquire(case, plan) as owner:
            current = owner.journal
        native = history._read_file
        edited = False

        def edit(parent, name, maximum):
            nonlocal edited
            result = native(parent, name, maximum)
            if name == old.path.name and not edited:
                edited = True
                replacement = old.path.with_name("replacement")
                replacement.write_bytes(old.path.read_bytes())
                replacement.chmod(0o600)
                replacement.replace(old.path)
            return result

        before = case.project_snapshot()
        with patch.object(history, "_read_file", edit), self.assertRaises(ValueError):
            self.read(case, reservation, current)
        self.assertTrue(edited)
        self.assertEqual(case.project_snapshot(), before)

    def test_history_byte_limit_applies_before_loading_an_oversized_record(self):
        case, reservation, old = self.fixture()
        plan = plan_source_recovery_direction(case.root, old, direction="finish")
        with self.acquire(case, plan) as owner:
            current = owner.journal
        before = case.project_snapshot()
        with patch.object(history, "_HISTORY_BYTES", len(current.canonical_bytes)):
            with self.assertRaises(ValueError):
                self.read(case, reservation, current)
        self.assertEqual(case.project_snapshot(), before)

    def test_rehashed_history_aliases_and_boolean_frames_are_rejected(self):
        case, reservation, old = self.fixture()
        plan = plan_source_recovery_direction(case.root, old, direction="finish")
        with self.acquire(case, plan) as owner:
            current = owner.journal
        base = current.to_dict()
        before = case.project_snapshot()
        for alteration in ("boolean", "alias", "duplicate", "foreign"):
            document = json.loads(json.dumps(base))
            reference = document["history"][0]
            if alteration == "boolean":
                self.assertEqual(reference["physical"][6], 1)
                reference["physical"][6] = True
            elif alteration == "alias":
                reference["path"] = str(old.path.parent) + "/./" + old.path.name
            elif alteration == "duplicate":
                document["history"].append(dict(reference))
            else:
                reference["path"] = str(old.path.parent / "foreign.json")
            raw = canonical_json_bytes(document)
            current.path.write_bytes(raw)
            forged = replace(
                current, identity=canonical_identity(document).uri, canonical_bytes=raw
            )
            with self.subTest(alteration=alteration), self.assertRaises(ValueError):
                self.read(case, reservation, forged)
        self.assertEqual(case.project_snapshot(), before)

    def test_published_successor_failure_requires_its_explicit_fresh_resume(self):
        case, reservation, old = self.fixture()
        old_bytes = old.path.read_bytes()
        plan = plan_source_recovery_direction(case.root, old, direction="finish")
        before = case.project_snapshot()
        native = directions.publish_file_between_owned_parents_exclusive

        def fail_after_publication(*args, **kwargs):
            native(*args, **kwargs)
            raise OSError("controlled post-publication refusal")

        with patch.object(
            directions,
            "publish_file_between_owned_parents_exclusive",
            fail_after_publication,
        ):
            with self.assertRaises(OSError), self.acquire(case, plan):
                self.fail("Post-publication refusal yielded an owner")
        self.assertEqual(case.project_snapshot(), before)
        self.assertEqual(old.path.read_bytes(), old_bytes)
        path = history.source_recovery_successor_path(old)
        document = json.loads(path.read_bytes())
        current = read_source_recovery_journal(
            path,
            project_root=case.root,
            reservation_path=reservation.path,
            expected_reservation_identity=reservation.identity,
            expected_identity=canonical_identity(document).uri,
        )
        self.assertEqual(
            observe_source_recovery(case.root, current).to_dict()["progress"], 0
        )
        with self.assertRaisesRegex(ValueError, "successor"):
            plan_source_recovery_resume(case.root, old)
        resume = plan_source_recovery_resume(case.root, current)
        with execution.acquire_source_recovery_resume_execution(
            case.root,
            plan=resume,
            expected_plan_identity=resume.identity,
            acknowledge=True,
        ) as owner:
            self.assertTrue(owner.execute_all().to_dict()["complete"])
