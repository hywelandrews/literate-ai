"""Actual first source recovery attempts under six live record leases."""

import os
import pickle
import subprocess
import sys
import unittest
from contextlib import contextmanager
from unittest.mock import patch

from literate_ai.adapters import retained_layout_metadata as layout_metadata
from literate_ai.adapters import retained_layout_source_recovery_execution as execution
from literate_ai.adapters.retained_layout_source_recovery_observation import (
    observe_source_recovery,
)
from literate_ai.adapters.retained_layout_source_recovery_plan import (
    plan_initial_source_recovery,
)
from tests.critical import test_retained_layout_source_reservation as fixtures

_COMPACT_TEMPLATE_PATHS = frozenset(
    {
        "SKILL.md",
        "CHANGELOG.md",
        "docs/user/test-matrix.md",
        "flavors/os-base/flavor.md",
        "skills/agent/align-workers/SKILL.md",
    }
)
_COMPACT_DOCUMENT_PATHS = frozenset({"docs/README.md"})


@contextmanager
def compact_retained_layout_templates():
    """Keep a representative multi-directory template subset for recovery tests.

    Full 136-file template/document coverage is exercised by
    test_retained_layout_metadata and test_retained_layout_source_reservation;
    downstream recovery/rollback suites still cover root, docs, flavors,
    inherited skill replacement, empty-root markers, wrapper authority, leases,
    hardlinks, and symlinks.
    """
    real_templates = layout_metadata.render_initialization_template_files
    real_documents = layout_metadata.render_initialization_document_files

    def _filtered_templates(flavor_directories):
        return tuple(
            item
            for item in real_templates(flavor_directories)
            if item.path in _COMPACT_TEMPLATE_PATHS
        )

    def _filtered_documents(*, converted=False):
        return tuple(
            item
            for item in real_documents(converted=converted)
            if item.path in _COMPACT_DOCUMENT_PATHS
        )

    with (
        patch.object(
            layout_metadata, "render_initialization_template_files", _filtered_templates
        ),
        patch.object(
            layout_metadata, "render_initialization_document_files", _filtered_documents
        ),
    ):
        yield


@unittest.skipIf(os.name == "nt", "Source recovery execution requires POSIX")
class SourceRecoveryExecutionTests(unittest.TestCase):
    def fixture(self, direction="rollback", implementation="new/retained"):
        case = fixtures.SourcePlacementReservationTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        intent, source_plan = case.fixture(implementation)
        with case.acquire(intent, source_plan) as owner:
            if direction == "rollback":
                owner.place_all()
            reservation = owner.stored
        plan = plan_initial_source_recovery(case.root, reservation, direction=direction)
        return case, reservation, plan

    def acquire(self, case, plan, **overrides):
        options = {
            "plan": plan,
            "expected_plan_identity": plan.identity,
            "acknowledge": True,
        }
        options.update(overrides)
        return execution.acquire_initial_source_recovery_execution(case.root, **options)

    def test_root_plain_nested_finish_and_rollback_grant_no_qualification(
        self,
    ):
        for direction in ("finish", "rollback"):
            for layout in (".", "retained", "new/retained"):
                with self.subTest(direction=direction, layout=layout):
                    case, _, plan = self.fixture(direction, layout)
                    with self.acquire(case, plan) as owner:
                        result = owner.execute_all().to_dict()
                        self.assertTrue(result["complete"])
                        self.assertFalse(result["qualified"])
                        self.assertFalse(result["live_custody_checked"])
                        with self.assertRaisesRegex(ValueError, "already started"):
                            owner.execute_all()
                        owner.observe()
                    prefix = (
                        "" if direction == "rollback" or layout == "." else layout + "/"
                    )
                    source = case.root / (prefix + "src/data")
                    peer = case.root / (prefix + "src/peer")
                    self.assertEqual(source.read_bytes(), b"original bytes\0")
                    self.assertEqual(source.stat().st_ino, peer.stat().st_ino)
                    self.assertEqual(os.readlink(case.root / (prefix + "alias")), "src")
                    self.assertTrue((case.root / (prefix + "src/empty")).is_dir())

    def test_all_six_leases_span_effects_and_release_without_removing_journal(self):
        case, _, plan = self.fixture()
        before = case.project_snapshot()
        with self.acquire(case, plan) as owner:
            pins = (*owner.custody._pins, owner._pin)
            self.assertEqual(len(pins), 6)
            paths = [access.root / name for access, _, name, _, _ in pins]
            for path in paths:
                case.lease(path, busy=True)
            self.assertEqual(case.project_snapshot(), before)
            owner.execute_all()
            for path in paths:
                case.lease(path, busy=True)
            self.assertTrue(owner.journal.path.is_file())
        for path in paths:
            case.lease(path, busy=False)
        self.assertTrue(owner.journal.path.is_file())

    def test_late_foreign_input_retains_native_effect_and_refuses_automatic_retry(self):
        case, _, plan = self.fixture()
        native = execution.move_source_entry_exclusive
        with self.acquire(case, plan) as owner:
            first = owner.journal.to_dict()["reviewed_plan"]["steps"][0]

            def race(*args, **kwargs):
                result = native(*args, **kwargs)
                (case.root / "foreign").write_bytes(b"late foreign source")
                return result

            with patch.object(execution, "move_source_entry_exclusive", race):
                with self.assertRaises(ValueError):
                    owner.execute_all()
            self.assertTrue(
                (case.root / first["target"]).exists()
                or (case.root / first["target"]).is_symlink()
            )
            self.assertEqual(
                (case.root / "foreign").read_bytes(), b"late foreign source"
            )
            self.assertTrue(owner.journal.path.is_file())
            with self.assertRaisesRegex(ValueError, "already started"):
                owner.execute_all()

    def test_scope_fork_serialization_and_bindings_cannot_restore_execution_owner(self):
        case, _, plan = self.fixture()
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
            owner.observe()
        with self.assertRaises(ValueError):
            owner.execute_all()

    def test_changed_source_before_first_effect_remains_untouched(self):
        case, _, plan = self.fixture()
        with self.acquire(case, plan) as owner:
            source = case.root / "new/retained/src/data"
            source.write_bytes(b"foreign changed source")
            with patch.object(execution, "move_source_entry_exclusive") as move:
                with self.assertRaises(ValueError):
                    owner.execute_all()
                move.assert_not_called()
            self.assertEqual(source.read_bytes(), b"foreign changed source")

    def test_existing_first_journal_requires_explicit_resume_not_implicit_reuse(self):
        case, _, plan = self.fixture()
        before = case.project_snapshot()
        with self.acquire(case, plan) as owner:
            path = owner.journal.path
        raw = path.read_bytes()
        with self.assertRaises(FileExistsError):
            with self.acquire(case, plan):
                self.fail("Existing journal silently reused")
        self.assertEqual(path.read_bytes(), raw)
        self.assertEqual(case.project_snapshot(), before)

    def test_different_initial_direction_cannot_bypass_existing_journal(self):
        for complete in (False, True):
            with self.subTest(complete=complete):
                case, reservation, plan = self.fixture("finish")
                with self.acquire(case, plan) as owner:
                    journal = owner.journal
                    if complete:
                        owner.execute_all()
                before = case.project_snapshot()
                raw, physical = journal.path.read_bytes(), journal.path.stat()
                other = plan_initial_source_recovery(
                    case.root, reservation, direction="rollback"
                )
                self.assertNotEqual(other.identity, plan.identity)
                with self.assertRaises(FileExistsError):
                    with self.acquire(case, other):
                        self.fail("A second initial direction bypassed journal history")
                self.assertEqual(case.project_snapshot(), before)
                self.assertEqual(journal.path.read_bytes(), raw)
                self.assertEqual(journal.path.stat(), physical)

    def test_missing_acknowledgement_and_wrong_identity_refuse_before_effects(self):
        case, _, plan = self.fixture()
        before = case.project_snapshot()
        store_before = set(case.store.iterdir())
        for options in (
            {"acknowledge": False},
            {"expected_plan_identity": "sha256:" + "f" * 64},
        ):
            with self.subTest(options=options), self.assertRaises(ValueError):
                with self.acquire(case, plan, **options):
                    self.fail("Unacknowledged source recovery yielded")
        self.assertEqual(case.project_snapshot(), before)
        self.assertEqual(set(case.store.iterdir()), store_before)

    def test_actual_child_exit_after_source_effect_has_readable_exact_partial_progress(
        self,
    ):
        case, reservation, plan = self.fixture()
        script = """
import os,sys
from pathlib import Path
from unittest.mock import patch
from literate_ai.adapters import retained_layout_source_reservation as records
from literate_ai.adapters import retained_layout_source_recovery_plan as plans
from literate_ai.adapters import retained_layout_source_recovery_execution as actions
root,path,identity=sys.argv[1:]
root=Path(root)
stored=records.read_source_placement_reservation(
 root,Path(path),expected_identity=identity)
plan=plans.plan_initial_source_recovery(root,stored,direction='rollback')
native=actions.move_source_entry_exclusive
def crash(*args,**kwargs):
 native(*args,**kwargs)
 os._exit(23)
with actions.acquire_initial_source_recovery_execution(
 root,plan=plan,expected_plan_identity=plan.identity,acknowledge=True) as owner:
 print(owner.journal.identity,flush=True)
 with patch.object(actions,'move_source_entry_exclusive',crash):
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
            ],
            capture_output=True,
            text=True,
            timeout=90,
        )
        self.assertEqual(result.returncode, 23, result.stderr)
        from literate_ai.adapters import (
            retained_layout_source_recovery_journal as journals,
        )

        journal = journals.read_source_recovery_journal(
            journals._journal_path(reservation),
            project_root=case.root,
            reservation_path=reservation.path,
            expected_reservation_identity=reservation.identity,
            expected_identity=result.stdout.strip(),
        )
        observed = observe_source_recovery(case.root, journal).to_dict()
        self.assertEqual(observed["progress"], 1)
        self.assertFalse(observed["complete"])
        self.assertFalse(observed["qualified"])
        self.assertFalse(hasattr(journal, "execute_all"))
