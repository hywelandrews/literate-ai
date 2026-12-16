"""Native source rollback hands exact current frames to metadata rollback."""

import os
import pickle
import subprocess
import sys
import unittest
from dataclasses import replace
from unittest.mock import patch

from literate_ai._cache_lock import CacheLockError, _acquire, _release
from literate_ai.adapters import retained_layout_post_source_metadata as plans
from literate_ai.adapters import (
    retained_layout_post_source_metadata_execution as actions,
)
from literate_ai.adapters import retained_layout_source_capacity as capacities
from literate_ai.adapters import (
    retained_layout_source_recovery_execution as source_actions,
)
from literate_ai.adapters.retained_layout_recovery_plan import (
    plan_initial_layout_recovery,
)
from literate_ai.adapters.retained_layout_source_recovery_history import (
    source_metadata_rollback_path,
)
from literate_ai.adapters.retained_layout_source_recovery_resume_plan import (
    plan_source_recovery_resume,
)
from literate_ai.contracts.identity import canonical_identity, canonical_json_bytes
from tests.critical import test_retained_layout_source_recovery_execution as fixtures


@unittest.skipIf(os.name == "nt", "Post-source metadata rollback requires POSIX")
class PostSourceMetadataTests(unittest.TestCase):
    def fixture(self, layout="new/retained"):
        helper = fixtures.SourceRecoveryExecutionTests()
        self.addCleanup(helper.doCleanups)
        with fixtures.compact_retained_layout_templates():
            case, reservation, initial = helper.fixture("rollback", layout)
        return helper, case, reservation, initial

    def test_complete_source_rollback_hands_off_and_returns_all_framework_metadata(
        self,
    ):
        for layout in (".", "retained", "new/retained"):
            with self.subTest(layout=layout):
                helper, case, _, initial = self.fixture(layout)
                with helper.acquire(case, initial) as source:
                    source.execute_all()
                    before = case.project_snapshot()
                    original = plan_initial_layout_recovery(
                        case.root,
                        source.custody.reservation.plan.to_dict()["intent_path"],
                        expected_intent_identity=source.custody.reservation.plan.to_dict()[
                            "intent_identity"
                        ],
                    )
                    self.assertTrue(original.to_dict()["source"]["original_unchanged"])
                    plan = plans.plan_post_source_metadata(case.root, source.journal)
                    bounds = capacities.require_source_recovery_capacity(
                        source.custody.reservation
                    )
                    self.assertLessEqual(
                        len(plan.canonical_bytes), bounds["post_source_plan_bytes"]
                    )
                    self.assertEqual(case.project_snapshot(), before)
                    with actions.acquire_post_source_metadata_handoff(
                        source,
                        plan=plan,
                        expected_plan_identity=plan.identity,
                        acknowledge=True,
                    ) as owner:
                        self.assertEqual(
                            owner.journal.path,
                            source_metadata_rollback_path(source.journal),
                        )
                        self.assertEqual(case.project_snapshot(), before)
                        with self.assertRaises(ValueError):
                            source.observe()
                        self.assertLessEqual(
                            len(owner.journal.canonical_bytes),
                            bounds["post_source_journal_bytes"],
                        )
                        with self.assertRaises(ValueError):
                            plan_source_recovery_resume(case.root, source.journal)
                        result = owner.execute_all()
                        self.assertLessEqual(
                            len(canonical_json_bytes(result)),
                            bounds["post_source_observation_bytes"],
                        )
                        self.assertTrue(result["complete"])
                        self.assertFalse(result["qualified"])
                        self.assertFalse((case.root / "literate.project.json").exists())
                        self.assertEqual(
                            (case.root / "src/data").read_bytes(), b"original bytes\0"
                        )
                        self.assertEqual(
                            (case.root / "src/data").stat().st_ino,
                            (case.root / "src/peer").stat().st_ino,
                        )
                        self.assertEqual(os.readlink(case.root / "alias"), "src")
                        with self.assertRaises(ValueError):
                            owner.execute_all()

    def completed(self):
        helper, case, reservation, initial = self.fixture()
        with helper.acquire(case, initial) as source:
            source.execute_all()
            journal = source.journal
        return case, reservation, journal

    def publish_without_effects(self):
        helper, case, reservation, initial = self.fixture()
        with helper.acquire(case, initial) as source:
            source.execute_all()
            plan = plans.plan_post_source_metadata(case.root, source.journal)
            with actions.acquire_post_source_metadata_handoff(
                source,
                plan=plan,
                expected_plan_identity=plan.identity,
                acknowledge=True,
            ) as owner:
                saved = owner.journal
        return case, reservation, saved

    def acquire_resume(self, case, plan, **overrides):
        options = dict(
            plan=plan, expected_plan_identity=plan.identity, acknowledge=True
        )
        options.update(overrides)
        return actions.acquire_post_source_metadata_resume(case.root, **options)

    def test_real_partial_journal_and_metadata_crashes_resume_in_fresh_processes(self):
        case, reservation, source_journal = self.completed()
        script = """
import os,sys
from pathlib import Path
from unittest.mock import patch
from literate_ai.adapters import retained_layout_post_source_metadata as p
from literate_ai.adapters import retained_layout_post_source_metadata_execution as a
from literate_ai.adapters import retained_layout_source_recovery_journal as j
from literate_ai.adapters import retained_layout_source_recovery_resume_plan as rp
from literate_ai.adapters import retained_layout_source_recovery_execution as se
root,reservation,reservation_id,path,identity,mode=sys.argv[1:]
root=Path(root)
saved=j.read_source_recovery_journal(Path(path),project_root=root,
 reservation_path=Path(reservation),expected_reservation_identity=reservation_id,
 expected_identity=identity)
plan=rp.plan_source_recovery_resume(root,saved)
print(os.getpid(),flush=True)
with se.acquire_source_recovery_resume_execution(root,plan=plan,
 expected_plan_identity=plan.identity,acknowledge=True) as source:
 source.execute_all()
 plan=p.plan_post_source_metadata(root,saved)
 def partial(fd,parent,name,content,mode):
  os.write(fd,content[:13])
  os._exit(23)
 if mode=='stage':
  with patch.object(a,'_fill_file',partial):
   with a.acquire_post_source_metadata_handoff(source,plan=plan,
    expected_plan_identity=plan.identity,acknowledge=True):
    raise AssertionError('stage crash missed')
 else:
  with a.acquire_post_source_metadata_handoff(source,plan=plan,
   expected_plan_identity=plan.identity,acknowledge=True) as owner:
   print(owner.journal.identity,flush=True)
   native_file=a.publish_file_between_owned_parents_exclusive
   native_dir=a.publish_directory_between_owned_parents_exclusive
   def file_crash(*args,**kwargs):
    native_file(*args,**kwargs)
    os._exit(24)
   def dir_crash(*args,**kwargs):
    native_dir(*args,**kwargs)
    os._exit(24)
   with (
    patch.object(a,'publish_file_between_owned_parents_exclusive',file_crash),
    patch.object(a,'publish_directory_between_owned_parents_exclusive',dir_crash)
   ):
    owner.execute_all()
   raise AssertionError('effect crash missed')
"""
        args = [
            sys.executable,
            "-c",
            script,
            str(case.root),
            str(reservation.path),
            reservation.identity,
            str(source_journal.path),
            source_journal.identity,
        ]
        before = case.project_snapshot()
        first = subprocess.run(
            [*args, "stage"], capture_output=True, text=True, timeout=180
        )
        self.assertEqual(first.returncode, 23, first.stderr)
        self.assertEqual(case.project_snapshot(), before)
        self.assertEqual(plans._stage_path(reservation).stat().st_size, 13)
        second = subprocess.run(
            [*args, "effect"], capture_output=True, text=True, timeout=180
        )
        self.assertEqual(second.returncode, 24, second.stderr)
        self.assertNotEqual(first.stdout.strip(), second.stdout.splitlines()[0])
        saved = plans.read_post_source_metadata_journal(
            source_metadata_rollback_path(source_journal),
            project_root=case.root,
            expected_identity=second.stdout.splitlines()[-1],
        )
        raw, inode = saved.path.read_bytes(), saved.path.stat().st_ino
        plan = plans.plan_post_source_metadata_resume(case.root, saved)
        self.assertEqual(plan.to_dict()["progress"], 1)
        with self.acquire_resume(case, plan) as owner:
            self.assertIsNone(owner.source_owner)
            self.assertTrue(owner.execute_all()["complete"])
        self.assertEqual(saved.path.read_bytes(), raw)
        self.assertEqual(saved.path.stat().st_ino, inode)
        self.assertEqual((case.root / "src/data").read_bytes(), b"original bytes\0")

    def test_failed_source_scope_rehashed_plan_and_missing_acknowledgement_refuse(self):
        helper, case, _, initial = self.fixture()
        with helper.acquire(case, initial) as source:
            native = source_actions.observe_source_recovery

            def fail(*args, **kwargs):
                result = native(*args, **kwargs)
                if result.to_dict()["complete"]:
                    raise RuntimeError("controlled terminal source failure")
                return result

            with (
                patch.object(source_actions, "observe_source_recovery", fail),
                self.assertRaises(RuntimeError),
            ):
                source.execute_all()
            plan = plans.plan_post_source_metadata(case.root, source.journal)
            with (
                self.assertRaises(ValueError),
                actions.acquire_post_source_metadata_handoff(
                    source,
                    plan=plan,
                    expected_plan_identity=plan.identity,
                    acknowledge=True,
                ),
            ):
                self.fail("Failed source owner delegated")
            source_journal = source.journal
        resumed = plan_source_recovery_resume(case.root, source_journal)
        with source_actions.acquire_source_recovery_resume_execution(
            case.root,
            plan=resumed,
            expected_plan_identity=resumed.identity,
            acknowledge=True,
        ) as source:
            source.execute_all()
            plan = plans.plan_post_source_metadata(case.root, source.journal)
            before = case.project_snapshot()
            for change in ("source-frame", "reservation-frame", "qualified", "future"):
                document = plan.to_dict()
                if change == "source-frame":
                    document["origin"]["source_snapshot"]["nodes"][-1]["physical"][
                        1
                    ] += 1
                elif change == "reservation-frame":
                    document["origin"]["reservation_physical"][1] += 1
                else:
                    document[change] = True
                forged = replace(
                    plan,
                    identity=canonical_identity(document).uri,
                    canonical_bytes=canonical_json_bytes(document),
                )
                with (
                    self.subTest(change=change),
                    self.assertRaises(ValueError),
                    actions.acquire_post_source_metadata_handoff(
                        source,
                        plan=forged,
                        expected_plan_identity=forged.identity,
                        acknowledge=True,
                    ),
                ):
                    self.fail("Rehashed plan delegated")
            with (
                self.assertRaises(ValueError),
                actions.acquire_post_source_metadata_handoff(
                    source,
                    plan=plan,
                    expected_plan_identity=plan.identity,
                    acknowledge=False,
                ),
            ):
                self.fail("Missing acknowledgement delegated")
            self.assertEqual(case.project_snapshot(), before)
            self.assertFalse(source_metadata_rollback_path(source.journal).exists())

    def test_late_foreign_input_preserves_first_real_effect_and_refuses_retry(self):
        case, _, saved = self.publish_without_effects()
        plan = plans.plan_post_source_metadata_resume(case.root, saved)
        origin = saved.to_dict()["origin"]
        first = origin["step_order"][0]
        with self.acquire_resume(case, plan) as owner:
            native_file = actions.publish_file_between_owned_parents_exclusive
            native_dir = actions.publish_directory_between_owned_parents_exclusive

            def file_change(*args, **kwargs):
                result = native_file(*args, **kwargs)
                (case.root / "foreign").write_bytes(b"preserve late input")
                return result

            def dir_change(*args, **kwargs):
                result = native_dir(*args, **kwargs)
                (case.root / "foreign").write_bytes(b"preserve late input")
                return result

            with (
                patch.object(
                    actions, "publish_file_between_owned_parents_exclusive", file_change
                ),
                patch.object(
                    actions,
                    "publish_directory_between_owned_parents_exclusive",
                    dir_change,
                ),
                self.assertRaises(ValueError),
            ):
                owner.execute_all()
            self.assertFalse((case.root / first).exists())
            self.assertEqual(
                (case.root / "foreign").read_bytes(), b"preserve late input"
            )
            with self.assertRaises(ValueError):
                owner.execute_all()
        with self.assertRaises(ValueError):
            plans.plan_post_source_metadata_resume(case.root, saved)

        case, _, saved = self.publish_without_effects()
        plan = plans.plan_post_source_metadata_resume(case.root, saved)
        changed = False
        saw_literate = False
        native = actions.publish_file_between_owned_parents_exclusive

        def change_old_parent(before, after, **kwargs):
            nonlocal changed, saw_literate
            result = native(before, after, **kwargs)
            if before.parent == case.root / ".literate":
                saw_literate = True
            if before.parent == case.root and saw_literate and not changed:
                directory = case.root / ".literate"
                physical = directory.stat()
                os.utime(directory, ns=(physical.st_atime_ns, physical.st_mtime_ns + 1))
                changed = True
            return result

        with self.acquire_resume(case, plan) as owner:
            with patch.object(
                actions,
                "publish_file_between_owned_parents_exclusive",
                change_old_parent,
            ):
                self.assertTrue(owner.execute_all()["complete"])
            self.assertTrue(changed)
            with self.assertRaises(ValueError):
                owner.execute_all()
        self.assertEqual((case.root / "src/data").read_bytes(), b"original bytes\0")

    def test_all_record_leases_contend_and_same_byte_replacement_refuses(self):
        case, _, saved = self.publish_without_effects()
        plan = plans.plan_post_source_metadata_resume(case.root, saved)
        with self.acquire_resume(case, plan) as owner:
            paths = [access.root / name for access, _, name, _, _ in owner.pins]
            self.assertEqual(len(paths), 7)
            with self.assertRaises(TypeError):
                pickle.dumps(owner)
        for path in paths:
            descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
            try:
                _acquire(descriptor, path, timeout_seconds=0)
                with self.assertRaises(CacheLockError), self.acquire_resume(case, plan):
                    self.fail("Contended metadata execution acquired")
            finally:
                _release(descriptor)
                os.close(descriptor)
            for released in paths:
                case.lease(released, busy=False)
        with self.acquire_resume(case, plan) as owner:
            before = case.project_snapshot()
            replacement = saved.path.with_name("replacement")
            replacement.write_bytes(saved.path.read_bytes())
            replacement.chmod(0o600)
            replacement.replace(saved.path)
            with self.assertRaises(ValueError):
                owner.execute_all()
            self.assertEqual(case.project_snapshot(), before)
        with self.assertRaises(ValueError):
            owner.observe()

    def test_nonprefix_stage_and_changed_original_source_are_preserved(self):
        helper, case, reservation, initial = self.fixture()
        with helper.acquire(case, initial) as source:
            source.execute_all()
            path = plans._stage_path(reservation)
            path.write_bytes(b"foreign metadata stage")
            path.chmod(0o600)
            before = case.project_snapshot()
            with self.assertRaises(ValueError):
                plans.plan_post_source_metadata(case.root, source.journal)
            self.assertEqual(path.read_bytes(), b"foreign metadata stage")
            self.assertEqual(case.project_snapshot(), before)
        case, _, saved = self.publish_without_effects()
        before = (case.root / "src/data").read_bytes()
        (case.root / "src/data").write_bytes(b"changed original")
        (case.root / "src/data").write_bytes(before)
        self.assertEqual(
            plans.read_post_source_metadata_journal(
                saved.path, project_root=case.root, expected_identity=saved.identity
            ),
            saved,
        )
        self.assertTrue(plans.plan_post_source_metadata_resume(case.root, saved))
        (case.root / "src/data").write_bytes(b"different bytes")
        with self.assertRaises(ValueError):
            plans.plan_post_source_metadata_resume(case.root, saved)

    def test_budget_and_closing_namespace_mutation_refuse_before_metadata_effects(self):
        helper, case, _, initial = self.fixture()
        with helper.acquire(case, initial) as source:
            source.execute_all()
            plan = plans.plan_post_source_metadata(case.root, source.journal)
            before = case.project_snapshot()
            with (
                patch.object(capacities, "_RECORD_BYTES", 1),
                patch.object(
                    actions, "publish_file_between_owned_parents_exclusive"
                ) as publish,
            ):
                with (
                    self.assertRaises(ValueError),
                    actions.acquire_post_source_metadata_handoff(
                        source,
                        plan=plan,
                        expected_plan_identity=plan.identity,
                        acknowledge=True,
                    ),
                ):
                    self.fail("Exhausted post-source budget delegated")
                publish.assert_not_called()
            self.assertEqual(case.project_snapshot(), before)
            native = plans._close_namespace_frames
            edited = False

            def edit(*args, **kwargs):
                nonlocal edited
                result = native(*args, **kwargs)
                if not edited:
                    edited = True
                    (case.root / "foreign").write_bytes(b"preserve closing input")
                return result

            with (
                patch.object(plans, "_close_namespace_frames", edit),
                self.assertRaises(ValueError),
            ):
                plans.plan_post_source_metadata(case.root, source.journal)
            self.assertEqual(
                (case.root / "foreign").read_bytes(), b"preserve closing input"
            )

    def test_inherited_or_expired_source_scope_cannot_keep_metadata_execution_alive(
        self,
    ):
        helper, case, _, initial = self.fixture()
        context = None
        try:
            with helper.acquire(case, initial) as source:
                source.execute_all()
                before = case.project_snapshot()
                plan = plans.plan_post_source_metadata(case.root, source.journal)
                context = actions.acquire_post_source_metadata_handoff(
                    source,
                    plan=plan,
                    expected_plan_identity=plan.identity,
                    acknowledge=True,
                )
                owner = context.__enter__()
                child = os.fork()
                if child == 0:
                    try:
                        owner.observe()
                    except ValueError:
                        os._exit(25)
                    os._exit(99)
                _, status = os.waitpid(child, 0)
                self.assertEqual(os.waitstatus_to_exitcode(status), 25)
                self.assertEqual(case.project_snapshot(), before)
                saved = owner.journal
            with self.assertRaises(ValueError):
                owner.execute_all()
        finally:
            if context is not None:
                context.__exit__(None, None, None)
        resume = plans.plan_post_source_metadata_resume(case.root, saved)
        with self.acquire_resume(case, resume) as fresh:
            self.assertEqual(fresh.observe()["progress"], 0)
            self.assertIsNone(fresh.source_owner)
            self.assertTrue(fresh.execute_all()["complete"])

    def test_new_valid_prefix_during_acquisition_requires_another_acknowledgement(self):
        import json

        for route in ("handoff", "resume"):
            with self.subTest(route=route):
                helper, case, _, initial = self.fixture()
                with helper.acquire(case, initial) as source:
                    source.execute_all()
                    plan = plans.plan_post_source_metadata(case.root, source.journal)
                    path = source_metadata_rollback_path(source.journal)
                    if route == "resume":
                        with actions.acquire_post_source_metadata_handoff(
                            source,
                            plan=plan,
                            expected_plan_identity=plan.identity,
                            acknowledge=True,
                        ) as publisher:
                            saved = publisher.journal
                        plan = plans.plan_post_source_metadata_resume(case.root, saved)
                    native = actions.observe_post_source_metadata
                    changed = False

                    def move_before_observation(
                        root, origin, _path=path, _native=native
                    ):
                        nonlocal changed
                        if _path.exists() and not changed:
                            observed = _native(root, origin)
                            _, _, _, action_path, record = plans._validate_origin(
                                root, origin
                            )
                            step = observed["steps"][0]
                            entry, group = plans._items(record)[step["path"]]
                            options = dict(
                                expected_source_parent=tuple(step["source_parent"][:3]),
                                expected_destination_parent=tuple(
                                    step["target_parent"][:3]
                                ),
                            )
                            if group is None:
                                actions.publish_file_between_owned_parents_exclusive(
                                    root / step["path"],
                                    action_path / "files" / entry["payload"],
                                    expected_source=tuple(step["physical"]),
                                    expected_identity="sha256:" + entry["sha256"],
                                    maximum_bytes=entry["size"] or 1,
                                    **options,
                                )
                            else:
                                actions.publish_directory_between_owned_parents_exclusive(
                                    root / step["path"],
                                    action_path / "files" / entry["payload"],
                                    expected_source=tuple(step["physical"][:3]),
                                    **options,
                                )
                            changed = True
                        return _native(root, origin)

                    if route == "handoff":
                        context = actions.acquire_post_source_metadata_handoff(
                            source,
                            plan=plan,
                            expected_plan_identity=plan.identity,
                            acknowledge=True,
                        )
                        with patch.object(
                            actions,
                            "observe_post_source_metadata",
                            move_before_observation,
                        ):
                            with (
                                self.assertRaisesRegex(ValueError, "acquisition"),
                                context,
                            ):
                                self.fail("A newer prefix implicitly acquired")
                    else:
                        # Release the source lease before a genuinely fresh resume.
                        pass
                if route == "resume":
                    with patch.object(
                        actions, "observe_post_source_metadata", move_before_observation
                    ):
                        with (
                            self.assertRaisesRegex(ValueError, "acquisition"),
                            self.acquire_resume(case, plan),
                        ):
                            self.fail("A newer resume prefix implicitly acquired")
                self.assertTrue(changed)
                saved = plans.read_post_source_metadata_journal(
                    path,
                    project_root=case.root,
                    expected_identity=canonical_identity(
                        json.loads(path.read_bytes())
                    ).uri,
                )
                fresh = plans.plan_post_source_metadata_resume(case.root, saved)
                self.assertEqual(fresh.to_dict()["progress"], 1)
                with self.acquire_resume(case, fresh) as owner:
                    self.assertTrue(owner.execute_all()["complete"])
