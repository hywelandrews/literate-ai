"""A new adopted-project ID must retain lineage and earn its own receipt."""

from __future__ import annotations

import errno
import json
import os
import shutil
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from literate_ai import _cache_lock
from literate_ai.adapters import project_identity_migration as migration
from literate_ai.adapters.conversion_authority import FilesystemConversionAuthorityStore
from literate_ai.adapters.lifecycle_lock import project_lifecycle_lock
from literate_ai.contracts import canonical_identity, canonical_json_bytes
from literate_ai.contracts.operator_adoption import (
    ConversionAuthorityStage,
    ConversionAuthorityState,
)
from tests.e2e.test_retained_scope_refresh import RetainedScopeRefreshTests
from tests.support.fixtures_test_retained_harness_receipts import _invoke


class ProjectIdentityMigrationTests(RetainedScopeRefreshTests):
    # Reuse the real initialized retained harness and receipt lifecycle fixture.
    # Inherited scope-refresh tests continue exercising ordinary alpha authority.

    def renamed(self, name="beta"):
        path = self.root / "litai/literate.project.json"
        definition = json.loads(path.read_bytes())
        old = definition["project_id"]
        definition["project_id"] = name
        path.write_text(json.dumps(definition, indent=2) + "\n")
        return old

    def migrate(self, previous, *arguments):
        return _invoke(
            "project",
            "identity",
            "migrate",
            "--project",
            str(self.root),
            "--from-project-id",
            previous,
            *arguments,
        )

    def migration_plan(self, previous):
        code, result = self.migrate(previous)
        self.assertEqual(code, 0, result)
        return result["result"]

    def migration_apply(self, previous, plan):
        return self.migrate(
            previous,
            "--apply",
            "--acknowledge",
            "--expected-plan-identity",
            plan["plan_identity"],
        )

    def test_real_rename_preserves_history_and_requires_fresh_receipt(self):
        self.receipt("alpha")
        code, result = _invoke(
            "project",
            "convert-stage",
            "advance",
            "--to",
            "retained",
            "--project",
            str(self.root),
        )
        self.assertEqual(code, 0, result)
        historical = {
            p: p.read_bytes()
            for p in (self.root / "litai/.literate").glob("legacy-*.json")
        }
        old_receipt = (self.root / "litai/verification/current.json").read_bytes()
        previous = self.renamed()
        before = self.snapshot()
        plan = self.migration_plan(previous)
        self.assertEqual(before, self.snapshot())
        self.assertTrue(plan["requalification_required"])
        code, result = self.migrate(
            previous, "--apply", "--expected-plan-identity", plan["plan_identity"]
        )
        self.assertEqual(code, 2, result)
        self.assertEqual(
            result["error"]["code"], "project_identity.acknowledgement_required"
        )
        self.assertEqual(before, self.snapshot())
        code, result = self.migration_apply(previous, plan)
        self.assertEqual(code, 0, result)
        self.assertEqual(
            (self.root / "litai/verification/current.json").read_bytes(), old_receipt
        )
        for path, content in historical.items():
            self.assertEqual(path.read_bytes(), content)
        state = FilesystemConversionAuthorityStore(self.root).load_optional()
        self.assertEqual(state.project_id, "beta")
        self.assertEqual(state.identity_migration_identity.uri, plan["record_identity"])
        code, result = _invoke(
            "project", "test-receipt", "require-current", "--project", str(self.root)
        )
        self.assertEqual(code, 2, result)
        refreshed = self.plan()
        code, result = self.apply(refreshed)
        self.assertEqual(code, 0, result)
        self.receipt("beta")
        code, result = _invoke(
            "project", "test-receipt", "require-current", "--project", str(self.root)
        )
        self.assertEqual(code, 0, result)
        self.assertEqual(result["result"]["state"], "current")

    def test_stale_source_manifest_and_conversion_plans_refuse(self):
        previous = self.renamed()
        for change in ("source", "manifest", "conversion"):
            with self.subTest(change=change):
                before = self.snapshot()
                plan = self.migration_plan(previous)
                if change == "source":
                    path = self.source / "new.txt"
                    path.write_text("changed source")
                elif change == "manifest":
                    path = self.root / "litai/literate.project.json"
                    value = json.loads(path.read_bytes())
                    value["version"] = "9.0.0"
                    path.write_text(json.dumps(value))
                else:
                    path = self.root / "litai/.literate/conversion-authority.json"
                    value = json.loads(path.read_bytes())
                    value["project_id"] = "unrelated"
                    from literate_ai.contracts import canonical_json_bytes

                    path.write_bytes(canonical_json_bytes(value) + b"\n")
                changed = self.snapshot()
                code, result = self.migration_apply(previous, plan)
                self.assertEqual(code, 2, result)
                self.assertEqual(changed, self.snapshot())
                if path.relative_to(self.root) in before:
                    path.write_bytes(before[path.relative_to(self.root)])
                else:
                    path.unlink()

    def test_missing_or_modified_migration_history_refuses_state_read(self):
        previous = self.renamed()
        plan = self.migration_plan(previous)
        code, result = self.migration_apply(previous, plan)
        self.assertEqual(code, 0, result)
        path = self.root / result["result"]["history"]
        content = path.read_bytes()
        for body in (None, b"{}\n"):
            with self.subTest(body=body):
                if body is None:
                    path.unlink()
                else:
                    path.write_bytes(body)
                with self.assertRaises(RuntimeError):
                    FilesystemConversionAuthorityStore(self.root).load_optional()
                path.write_bytes(content)

    def test_history_only_interruption_can_retry_without_false_authority(self):
        previous = self.renamed()
        plan = self.migration_plan(previous)
        before_state = (
            self.root / "litai/.literate/conversion-authority.json"
        ).read_bytes()
        with mock.patch.object(
            FilesystemConversionAuthorityStore,
            "_replace",
            side_effect=OSError("interrupted"),
        ):
            code, result = self.migration_apply(previous, plan)
        self.assertEqual(code, 2, result)
        self.assertEqual(
            (self.root / "litai/.literate/conversion-authority.json").read_bytes(),
            before_state,
        )
        self.assertEqual(
            len(list((self.root / "litai" / migration.HISTORY).glob("*.json"))), 1
        )
        self.assertEqual(
            self.migration_plan(previous)["plan_identity"], plan["plan_identity"]
        )
        self.assertEqual(self.migration_apply(previous, plan)[0], 0)

    def test_collision_symlink_and_concurrent_lifecycle_refuse(self):
        previous = self.renamed()
        plan = self.migration_plan(previous)
        with project_lifecycle_lock(self.root, operation="fixture"):
            code, result = self.migration_apply(previous, plan)
        self.assertEqual(code, 2, result)
        history = self.root / "litai" / migration.HISTORY
        history.mkdir()
        target = self.base / "foreign"
        target.write_text("foreign")
        path = self.root / plan["write_set"][0]
        path.write_text("collision")
        self.assertEqual(self.migration_apply(previous, plan)[0], 2)
        self.assertEqual(path.read_text(), "collision")
        path.unlink()
        if hasattr(os, "symlink"):
            try:
                path.symlink_to(target)
            except OSError:
                self.skipTest("symlink fixture permission unavailable")
            self.assertEqual(self.migration_apply(previous, plan)[0], 2)
            self.assertEqual(target.read_text(), "foreign")

    def test_two_renames_keep_an_independently_validated_chain(self):
        previous = self.renamed("beta")
        code, result = self.migration_apply(previous, self.migration_plan(previous))
        self.assertEqual(code, 0, result)
        previous = self.renamed("gamma")
        code, result = self.migration_apply(previous, self.migration_plan(previous))
        self.assertEqual(code, 0, result)
        state = FilesystemConversionAuthorityStore(self.root).load_optional()
        self.assertEqual(state.project_id, "gamma")
        records = list((self.root / "litai" / migration.HISTORY).glob("*.json"))
        self.assertEqual(len(records), 2)
        first = next(
            p for p in records if json.loads(p.read_bytes())["to_project_id"] == "beta"
        )
        first.unlink()
        with self.assertRaises(RuntimeError):
            FilesystemConversionAuthorityStore(self.root).load_optional()

    def test_history_keeps_per_observer_times_and_rejects_metadata_drift(self):
        previous = self.renamed()
        plan = self.migration_plan(previous)
        code, result = self.migration_apply(previous, plan)
        self.assertEqual(code, 0, result)
        identity = migration.ContentIdentity.parse_uri(plan["record_identity"])
        original = os.fstat
        calls = 0
        drifting = False

        def observed(fd):
            nonlocal calls
            calls += 1
            value = original(fd)
            fields = {
                name: getattr(value, name)
                for name in (
                    "st_dev",
                    "st_ino",
                    "st_mode",
                    "st_size",
                    "st_mtime_ns",
                    "st_ctime_ns",
                    "st_nlink",
                    "st_uid",
                    "st_gid",
                )
            }
            fields["st_ctime_ns"] += calls if drifting else 1
            return SimpleNamespace(**fields)

        with mock.patch.object(migration.os, "fstat", side_effect=observed):
            self.assertEqual(
                migration._read_record(self.root, identity), plan["record"]
            )
            drifting = True
            with self.assertRaises(migration.ProjectIdentityMigrationError) as error:
                migration._read_record(self.root, identity)
            self.assertEqual(error.exception.code, "project_identity.history_invalid")

    def test_closing_source_change_rolls_back_only_the_owned_state(self):
        previous = self.renamed()
        plan = self.migration_plan(previous)
        state_path = self.root / "litai/.literate/conversion-authority.json"
        before = state_path.read_bytes()
        original = FilesystemConversionAuthorityStore._replace
        changed = self.source / "foreign-change.txt"

        def publish(store, state, *, expected):
            original(store, state, expected=expected)
            if state.project_id == "beta":
                changed.write_text("concurrent authored input")

        with mock.patch.object(FilesystemConversionAuthorityStore, "_replace", publish):
            code, result = self.migration_apply(previous, plan)
        self.assertEqual(code, 2, result)
        self.assertEqual(result["error"]["code"], "project_identity.source_changed")
        self.assertEqual(state_path.read_bytes(), before)
        self.assertEqual(changed.read_text(), "concurrent authored input")
        self.assertEqual(
            len(list((self.root / "litai" / migration.HISTORY).glob("*.json"))), 1
        )

    def test_qualified_authority_is_not_renamed_by_the_source_operation(self):
        from dataclasses import replace

        from literate_ai.contracts import canonical_identity, canonical_json_bytes
        from literate_ai.contracts.operator_adoption import ConversionAuthorityStage

        store = FilesystemConversionAuthorityStore(self.root)
        state = store.load_optional()
        qualified = replace(
            state,
            stage=ConversionAuthorityStage.QUALIFIED,
            prior_state_identity=canonical_identity({"fixture": "not a qualification"}),
        )
        path = self.root / "litai/.literate/conversion-authority.json"
        path.write_bytes(canonical_json_bytes(qualified.to_dict()) + b"\n")
        previous = self.renamed()
        before = self.snapshot()
        code, result = self.migrate(previous)
        self.assertEqual(code, 2, result)
        self.assertEqual(result["error"]["code"], "project_identity.stage_unsupported")
        self.assertEqual(before, self.snapshot())

    def test_missing_plan_wrong_old_id_and_unchanged_identity_refuse(self):
        old = json.loads((self.root / "litai/literate.project.json").read_bytes())[
            "project_id"
        ]
        self.assertEqual(self.migrate(old)[0], 2)
        previous = self.renamed()
        self.assertEqual(self.migrate("unrelated")[0], 2)
        code, result = self.migrate(previous, "--apply", "--acknowledge")
        self.assertEqual(code, 2, result)
        self.assertEqual(result["error"]["code"], "project_identity.plan_required")


class ProjectIdentityHistoryCustodyTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.base = Path(self._temp.name).resolve()
        self.root = self.base / "project"
        (self.root / ".literate").mkdir(parents=True)

    def _sample_record(self, *, to_project_id: str = "beta"):
        evidence = canonical_identity({"fixture": "evidence"})
        previous = ConversionAuthorityState(
            project_id="alpha",
            stage=ConversionAuthorityStage.WRAPPED,
            evidence_identities=(evidence,),
        )
        record = {
            "schema": migration.RECORD_SCHEMA,
            "previous_state": previous.to_dict(),
            "from_project_id": "alpha",
            "to_project_id": to_project_id,
            "project_definition_identity": canonical_identity({"manifest": 1}).uri,
            "source_identity": canonical_identity({"source": 1}).uri,
            "historical_evidence": {"inventory": evidence.uri},
            "authority_identity": canonical_identity({"authority": 1}).uri,
        }
        return record, canonical_identity(record)

    @staticmethod
    def _stat_namespace(value, **overrides):
        fields = {
            name: getattr(value, name)
            for name in (
                "st_dev",
                "st_ino",
                "st_mode",
                "st_size",
                "st_mtime_ns",
                "st_ctime_ns",
                "st_nlink",
                "st_uid",
                "st_gid",
            )
        }
        if hasattr(value, "st_file_attributes"):
            fields["st_file_attributes"] = value.st_file_attributes
        fields.update(overrides)
        return SimpleNamespace(**fields)

    def test_held_history_directory_bounds_budget_and_platform_guards(self):
        deep_root = Path(self.root.anchor).joinpath(*("d" for _ in range(1024)))
        with self.assertRaises(migration.ProjectIdentityMigrationError) as error:
            with migration._held_history_directory(deep_root, create=False):
                pass
        self.assertEqual(error.exception.code, "project_identity.history_invalid")

        with (
            mock.patch.object(migration.os, "name", "unsupported"),
            self.assertRaises(migration.ProjectIdentityMigrationError) as error,
        ):
            with migration._held_history_directory(self.root, create=False):
                pass
        self.assertEqual(error.exception.code, "project_identity.history_invalid")

        if os.name == "posix":
            import resource

            with (
                mock.patch.object(resource, "getrlimit", return_value=(16, 16)),
                self.assertRaises(migration.ProjectIdentityMigrationError) as error,
            ):
                with migration._held_history_directory(self.root, create=True):
                    pass
            self.assertEqual(error.exception.code, "project_identity.history_invalid")

    @unittest.skipUnless(os.name == "posix", "requires POSIX directory descriptors")
    def test_held_history_directory_closes_descriptors_on_exit_and_failure(self):
        real_open = os.open
        real_close = os.close
        opened: list[int] = []
        active: set[int] = set()

        def tracking_open(*args, **kwargs):
            fd = real_open(*args, **kwargs)
            opened.append(fd)
            active.add(fd)
            return fd

        def tracking_close(fd):
            active.discard(fd)
            return real_close(fd)

        with (
            mock.patch.object(os, "open", side_effect=tracking_open),
            mock.patch.object(os, "close", side_effect=tracking_close),
        ):
            with migration._held_history_directory(self.root, create=True) as (
                parent,
                require_current,
                kernel,
            ):
                self.assertIsInstance(parent, int)
                self.assertIsNone(kernel)
                self.assertTrue(active)
                require_current()
            self.assertFalse(active)

            with self.assertRaisesRegex(RuntimeError, "boom"):
                with migration._held_history_directory(self.root, create=False):
                    self.assertTrue(active)
                    raise RuntimeError("boom")
            self.assertFalse(active)

        for fd in opened:
            with self.assertRaises(OSError) as caught:
                os.fstat(fd)
            self.assertEqual(caught.exception.errno, errno.EBADF)

    @unittest.skipUnless(os.name == "posix", "requires POSIX directory custody")
    def test_held_history_directory_rejects_swap_symlink_mode_and_ownership_drift(self):
        history_dir = self.root / migration.HISTORY

        # Swapped directory after acquisition must fail require_current().
        with migration._held_history_directory(self.root, create=True) as (
            _parent,
            require_current,
            _kernel,
        ):
            retired = self.base / "retired-history"
            history_dir.rename(retired)
            history_dir.mkdir(mode=0o700)
            with self.assertRaises(ValueError):
                require_current()

        # Symlink replacing the history directory must fail closed.
        foreign = self.base / "foreign-history"
        foreign.mkdir()
        shutil.rmtree(history_dir)
        history_dir.symlink_to(foreign, target_is_directory=True)
        record, identity = self._sample_record()
        with self.assertRaises(migration.ProjectIdentityMigrationError) as error:
            migration._publish_history(self.root, identity, record)
        self.assertEqual(error.exception.code, "project_identity.history_invalid")
        self.assertEqual(list(foreign.iterdir()), [])
        history_dir.unlink()

        # Mode change on the held directory must fail require_current().
        with migration._held_history_directory(self.root, create=True) as (
            _parent,
            require_current,
            _kernel,
        ):
            try:
                os.chmod(history_dir, 0o755)
                with self.assertRaises(ValueError):
                    require_current()
            finally:
                os.chmod(history_dir, 0o700)

        real_fstat = os.fstat
        for field in ("st_uid", "st_gid"):
            with self.subTest(field=field):
                with migration._held_history_directory(self.root, create=False) as (
                    parent,
                    require_current,
                    _kernel,
                ):

                    def drifted_fstat(fd, _field=field, _target=parent):
                        actual = real_fstat(fd)
                        if fd == _target:
                            return self._stat_namespace(
                                actual, **{_field: getattr(actual, _field) + 1}
                            )
                        return actual

                    with (
                        mock.patch.object(
                            migration.os, "fstat", side_effect=drifted_fstat
                        ),
                        self.assertRaises(
                            migration.ProjectIdentityMigrationError
                        ) as error,
                    ):
                        require_current()
                    self.assertEqual(
                        error.exception.code, "project_identity.history_invalid"
                    )

    def test_publish_history_creates_private_storage_handles_short_writes_and_bounds(
        self,
    ):
        record, identity = self._sample_record()
        history_dir = self.root / migration.HISTORY
        history_file = history_dir / f"{identity.digest}.json"

        # Oversized record fails closed before creating the history directory.
        oversized = dict(record, to_project_id="x" * 262200)
        with self.assertRaises(migration.ProjectIdentityMigrationError) as error:
            migration._publish_history(
                self.root, canonical_identity(oversized), oversized
            )
        self.assertEqual(error.exception.code, "project_identity.history_invalid")
        self.assertFalse(history_dir.exists())

        # Short writes still publish the exact canonical payload durably.
        real_write = os.write
        chunks: list[int] = []

        def short_write(fd, data):
            piece = memoryview(data)[:17]
            written = real_write(fd, piece)
            chunks.append(written)
            return written

        with mock.patch.object(migration.os, "write", side_effect=short_write):
            migration._publish_history(self.root, identity, record)

        self.assertGreater(len(chunks), 1)
        self.assertEqual(
            history_file.read_bytes(), canonical_json_bytes(record) + b"\n"
        )
        self.assertEqual(migration._read_record(self.root, identity), record)
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(history_dir.lstat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(history_file.lstat().st_mode), 0o600)

        # Zero-byte write progress fails closed.
        record2, identity2 = self._sample_record(to_project_id="gamma")
        with (
            mock.patch.object(migration.os, "write", return_value=0),
            self.assertRaises(migration.ProjectIdentityMigrationError) as error,
        ):
            migration._publish_history(self.root, identity2, record2)
        self.assertEqual(error.exception.code, "project_identity.history_invalid")

    @unittest.skipUnless(os.name == "posix", "requires POSIX rename under open dir_fd")
    def test_publish_history_rejects_directory_swap_during_write_and_on_retry(self):
        record, identity = self._sample_record()
        history_dir = self.root / migration.HISTORY
        real_write = os.write
        swapped = False

        def swap_during_write(fd, data):
            nonlocal swapped
            if not swapped:
                swapped = True
                history_dir.rename(self.base / "swapped-during-write")
                history_dir.mkdir(mode=0o700)
            return real_write(fd, data)

        with (
            mock.patch.object(migration.os, "write", side_effect=swap_during_write),
            self.assertRaises(migration.ProjectIdentityMigrationError) as error,
        ):
            migration._publish_history(self.root, identity, record)
        self.assertEqual(error.exception.code, "project_identity.history_invalid")

        # Existing file collision preserves original bytes and checks directory custody.
        existing = history_dir / f"{identity.digest}.json"
        existing.write_bytes(b"preexisting-collision\n")
        migration._publish_history(self.root, identity, record)
        self.assertEqual(existing.read_bytes(), b"preexisting-collision\n")

        # If directory is swapped right as FileExistsError is raised, retry refuses.
        real_open = os.open

        def swap_on_open(path, flags, *args, **kwargs):
            if path == existing.name and (flags & os.O_EXCL):
                history_dir.rename(self.base / "swapped-on-retry")
                history_dir.mkdir(mode=0o700)
                raise FileExistsError(errno.EEXIST, "exists")
            return real_open(path, flags, *args, **kwargs)

        with (
            mock.patch.object(migration.os, "open", side_effect=swap_on_open),
            self.assertRaises(migration.ProjectIdentityMigrationError) as error,
        ):
            migration._publish_history(self.root, identity, record)
        self.assertEqual(error.exception.code, "project_identity.history_invalid")

    def test_read_record_rejects_mid_read_directory_swap_ownership_and_reparse_drift(
        self,
    ):
        record, identity = self._sample_record()
        migration._publish_history(self.root, identity, record)
        history_dir = self.root / migration.HISTORY
        history_file = history_dir / f"{identity.digest}.json"

        real_fstat = os.fstat
        for field in ("st_uid", "st_gid"):
            with self.subTest(field=field):
                file_fstat_calls = 0

                def ownership_drifting_fstat(fd, _field=field):
                    nonlocal file_fstat_calls
                    actual = real_fstat(fd)
                    if stat.S_ISREG(actual.st_mode):
                        file_fstat_calls += 1
                        if file_fstat_calls >= 2:
                            return self._stat_namespace(
                                actual, **{_field: getattr(actual, _field) + 1}
                            )
                    return actual

                with (
                    mock.patch.object(
                        migration.os, "fstat", side_effect=ownership_drifting_fstat
                    ),
                    self.assertRaises(migration.ProjectIdentityMigrationError) as error,
                ):
                    migration._read_record(self.root, identity)
                self.assertEqual(
                    error.exception.code, "project_identity.history_invalid"
                )

        # Reparse-point attribute after _safe_path fails closed in _read_record.
        real_stat = os.stat

        def reparse_stat(path, *args, **kwargs):
            actual = real_stat(path, *args, **kwargs)
            if str(path) == history_file.name and kwargs.get("dir_fd") is not None:
                return self._stat_namespace(
                    actual,
                    st_file_attributes=getattr(
                        stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400
                    ),
                )
            return actual

        if os.name == "posix":
            with (
                mock.patch.object(migration.os, "stat", side_effect=reparse_stat),
                self.assertRaises(migration.ProjectIdentityMigrationError) as error,
            ):
                migration._read_record(self.root, identity)
            self.assertEqual(error.exception.code, "project_identity.history_invalid")

        # Directory swap between open and read fails closed on POSIX.
        if os.name == "posix":
            real_read = os.read
            swapped = False
            saved_bytes = history_file.read_bytes()

            def swap_during_read(fd, size):
                nonlocal swapped
                if not swapped:
                    swapped = True
                    history_dir.rename(self.base / "swapped-during-read")
                    history_dir.mkdir(mode=0o700)
                    (history_dir / history_file.name).write_bytes(saved_bytes)
                return real_read(fd, size)

            with (
                mock.patch.object(migration.os, "read", side_effect=swap_during_read),
                self.assertRaises(migration.ProjectIdentityMigrationError) as error,
            ):
                migration._read_record(self.root, identity)
            self.assertEqual(error.exception.code, "project_identity.history_invalid")

    def test_windows_held_history_directory_and_read_record_custody(self):
        record, identity = self._sample_record()
        history_dir = self.root / migration.HISTORY
        history_file = history_dir / f"{identity.digest}.json"
        path_cls = type(self.root)

        class FakeKernel:
            def __init__(self):
                self.next_handle = 100
                self.open_handles: dict[int, tuple[str, bool, bool]] = {}
                self.closed_handles: list[int] = []
                self.identities: dict[str, tuple[int, int, int]] = {}
                self.mismatch_on_locked_path: str | None = None
                self.calls: list[tuple[str, bool, bool]] = []

            def _id_for(self, path: str) -> tuple[int, int, int]:
                if path not in self.identities:
                    index = len(self.identities) + 1
                    self.identities[path] = (1, 0, index)
                return self.identities[path]

            def open_reparse_aware(
                self, path: str, *, share_delete: bool = True, share_write: bool = True
            ) -> int:
                self.calls.append((path, share_delete, share_write))
                handle = self.next_handle
                self.next_handle += 1
                self.open_handles[handle] = (path, share_delete, share_write)
                return handle

            def close(self, handle: int) -> None:
                self.open_handles.pop(handle, None)
                self.closed_handles.append(handle)

            def file_identity(self, handle: int) -> tuple[int, int, int]:
                path, share_delete, share_write = self.open_handles[handle]
                base = self._id_for(path)
                if (
                    self.mismatch_on_locked_path == path
                    and not share_delete
                    and not share_write
                ):
                    return (base[0], base[1], base[2] + 999)
                return base

        fake_kernel = FakeKernel()
        fake_msvcrt = SimpleNamespace()

        def open_osfhandle(handle: int, _flags: int) -> int:
            path, share_delete, share_write = fake_kernel.open_handles[handle]
            self.assertFalse(share_delete)
            self.assertFalse(share_write)
            fake_kernel.close(handle)
            return os.open(path, os.O_RDONLY)

        fake_msvcrt.open_osfhandle = open_osfhandle

        with (
            mock.patch.object(migration.os, "name", "nt"),
            mock.patch.object(migration, "Path", path_cls),
            mock.patch.object(
                _cache_lock, "_Kernel32Windows", return_value=fake_kernel
            ),
            mock.patch.dict(sys.modules, {"msvcrt": fake_msvcrt}),
        ):
            migration._publish_history(self.root, identity, record)
            self.assertTrue(history_file.is_file())
            self.assertFalse(fake_kernel.open_handles)
            self.assertTrue(
                any(
                    path == str(history_dir) and not sd and not sw
                    for path, sd, sw in fake_kernel.calls
                )
            )

            with mock.patch.object(migration, "_named_file_matches", return_value=True):
                loaded = migration._read_record(self.root, identity)
            self.assertEqual(loaded, record)
            self.assertFalse(fake_kernel.open_handles)

            with migration._held_history_directory(self.root, create=False) as (
                parent,
                require_current,
                kernel,
            ):
                self.assertIsNone(parent)
                self.assertIs(kernel, fake_kernel)
                fake_kernel.identities[str(history_dir)] = (1, 0, 99999)
                with self.assertRaises(
                    migration.ProjectIdentityMigrationError
                ) as error:
                    require_current()
                self.assertEqual(
                    error.exception.code, "project_identity.history_invalid"
                )
            self.assertFalse(fake_kernel.open_handles)

            fake_kernel.mismatch_on_locked_path = str(history_dir)
            with self.assertRaises(migration.ProjectIdentityMigrationError) as error:
                with migration._held_history_directory(self.root, create=False):
                    pass
            self.assertEqual(error.exception.code, "project_identity.history_invalid")
            self.assertFalse(fake_kernel.open_handles)
            fake_kernel.mismatch_on_locked_path = None

            fake_msvcrt.open_osfhandle = mock.Mock(side_effect=OSError("bad handle"))
            with self.assertRaises(migration.ProjectIdentityMigrationError) as error:
                migration._read_record(self.root, identity)
            self.assertEqual(error.exception.code, "project_identity.history_invalid")
            self.assertFalse(fake_kernel.open_handles)

            real_lstat = path_cls.lstat

            def reparse_dir_lstat(path_self):
                actual = real_lstat(path_self)
                if path_self == history_dir:
                    return self._stat_namespace(
                        actual,
                        st_file_attributes=getattr(
                            stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400
                        ),
                    )
                return actual

            with (
                mock.patch.object(path_cls, "lstat", reparse_dir_lstat),
                self.assertRaises(migration.ProjectIdentityMigrationError) as error,
            ):
                with migration._held_history_directory(self.root, create=False):
                    pass
            self.assertEqual(error.exception.code, "project_identity.history_invalid")
            self.assertFalse(fake_kernel.open_handles)


class ContainedAndRootIdentityMigrationValidationTests(unittest.TestCase):
    """Verify identity-migration validation across contained litai/ and root layouts."""

    @staticmethod
    def _init_project(target: Path, *, layout) -> dict[str, object]:
        from literate_ai.adapters.project_initialization import (
            FilesystemProjectInitializationAdapter,
        )
        from literate_ai.contracts import (
            ProjectInitializationOrigin,
            RepositoryLineage,
            RepositoryParentSelection,
        )

        return FilesystemProjectInitializationAdapter(
            standard_binding_provider=lambda: None,
            initialization_origin_provider=lambda: ProjectInitializationOrigin(
                "https://example.test/literate-ai.git",
                "a" * 40,
                "literate-ai",
                "1.5.1",
            ),
            repository_lineage_resolver=lambda selection: RepositoryLineage(
                selection, (), ()
            ),
        ).initialize(
            target,
            flavor_selectors=("+python", "+macos", "+make"),
            source_intelligence_provider="none",
            empty=True,
            parent_selection=RepositoryParentSelection.root(),
            layout=layout,
        )

    @staticmethod
    def _seed_identity_migration_chain(
        root: Path,
        *,
        final_project_id: str,
        framework_subdir: str | None,
    ) -> tuple[ConversionAuthorityState, list[Path]]:
        """Write a valid 2-step identity-migration chain into layout .literate/."""
        metadata_root = (
            root / framework_subdir / ".literate"
            if framework_subdir is not None
            else root / ".literate"
        )
        metadata_root.mkdir(parents=True, exist_ok=True)
        history_dir = metadata_root / "project-identity-migrations"

        evidence = canonical_identity({"fixture": "wrapped-evidence"})
        initial_state = ConversionAuthorityState(
            project_id="legacy-alpha",
            stage=ConversionAuthorityStage.WRAPPED,
            evidence_identities=(evidence,),
        )
        first_record = {
            "schema": migration.RECORD_SCHEMA,
            "previous_state": initial_state.to_dict(),
            "from_project_id": "legacy-alpha",
            "to_project_id": "legacy-beta",
            "project_definition_identity": canonical_identity({"manifest": 1}).uri,
            "source_identity": canonical_identity({"source": 1}).uri,
            "historical_evidence": {"inventory": evidence.uri},
            "authority_identity": canonical_identity({"authority": 1}).uri,
        }
        first_identity = canonical_identity(first_record)
        migration._publish_history(root, first_identity, first_record)
        first_path = history_dir / f"{first_identity.digest}.json"

        middle_state = ConversionAuthorityState(
            project_id="legacy-beta",
            stage=ConversionAuthorityStage.WRAPPED,
            evidence_identities=(evidence,),
            identity_migration_identity=first_identity,
        )
        second_record = {
            "schema": migration.RECORD_SCHEMA,
            "previous_state": middle_state.to_dict(),
            "from_project_id": "legacy-beta",
            "to_project_id": final_project_id,
            "project_definition_identity": canonical_identity({"manifest": 2}).uri,
            "source_identity": canonical_identity({"source": 2}).uri,
            "historical_evidence": {"inventory": evidence.uri},
            "authority_identity": canonical_identity({"authority": 2}).uri,
        }
        second_identity = canonical_identity(second_record)
        migration._publish_history(root, second_identity, second_record)
        second_path = history_dir / f"{second_identity.digest}.json"

        final_state = ConversionAuthorityState(
            project_id=final_project_id,
            stage=ConversionAuthorityStage.WRAPPED,
            evidence_identities=(evidence,),
            identity_migration_identity=second_identity,
        )
        (metadata_root / "conversion-authority.json").write_bytes(
            canonical_json_bytes(final_state.to_dict()) + b"\n"
        )
        return final_state, [first_path, second_path]

    def test_contained_project_status_and_conversion_store_validate_identity_migrations(
        self,
    ) -> None:
        from literate_ai.adapters.conversion_authority import ConversionAuthorityError
        from literate_ai.adapters.project_scaffold_placement import ScaffoldLayout
        from literate_ai.projects import load_project

        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            root = base / "contained-project"
            self._init_project(root, layout=ScaffoldLayout.DERIVED_CONTAINED)
            project = load_project(root)
            self.assertEqual(project.definition.framework_directory, "litai")

            expected_state, record_paths = self._seed_identity_migration_chain(
                root,
                final_project_id=project.definition.project_id,
                framework_subdir="litai",
            )
            self.assertFalse((root / ".literate").exists())
            for record_path in record_paths:
                self.assertTrue(record_path.is_file())

            # Conversion authority store reads and validates contained history from both
            # repository root and litai/ subdirectory.
            loaded = FilesystemConversionAuthorityStore(root).load_optional()
            self.assertEqual(loaded, expected_state)
            self.assertEqual(
                FilesystemConversionAuthorityStore(root / "litai").load_optional(),
                expected_state,
            )
            migration.validate_identity_migrations(root, expected_state)

            # `litai status` and `litai project convert-stage show` both pass.
            code, status_packet = _invoke("status", "--project", str(root))
            self.assertEqual(code, 0, status_packet)
            self.assertTrue(status_packet["ok"])
            conv = status_packet["result"]["project"]["conversion_authority"]
            self.assertEqual(conv["path"], "litai/.literate/conversion-authority.json")
            self.assertEqual(conv["project_id"], project.definition.project_id)
            self.assertEqual(
                conv["identity_migration_identity"],
                expected_state.identity_migration_identity.uri,
            )

            stage_code, stage_packet = _invoke(
                "project", "convert-stage", "show", "--project", str(root)
            )
            self.assertEqual(stage_code, 0, stage_packet)
            self.assertTrue(stage_packet["ok"])
            self.assertEqual(
                stage_packet["result"]["path"],
                "litai/.literate/conversion-authority.json",
            )

            # Fail-closed: missing head record, even if copied to root .literate/.
            head_path = record_paths[-1]
            head_bytes = head_path.read_bytes()
            head_path.unlink()
            legacy_fallback = (
                root / ".literate" / "project-identity-migrations" / head_path.name
            )
            legacy_fallback.parent.mkdir(parents=True, exist_ok=True)
            legacy_fallback.write_bytes(head_bytes)
            with self.assertRaises(ConversionAuthorityError) as missing_err:
                FilesystemConversionAuthorityStore(root).load_optional()
            self.assertEqual(
                missing_err.exception.code, "conversion_authority.state_invalid"
            )
            fail_code, fail_packet = _invoke("status", "--project", str(root))
            self.assertEqual(fail_code, 2, fail_packet)
            self.assertEqual(
                fail_packet["error"]["code"], "conversion_authority.state_invalid"
            )
            shutil.rmtree(root / ".literate")

            # Fail-closed: tampered head record in litai/.literate/.
            head_path.write_bytes(b"{}\n")
            with self.assertRaises(ConversionAuthorityError) as tampered_err:
                FilesystemConversionAuthorityStore(root).load_optional()
            self.assertEqual(
                tampered_err.exception.code, "conversion_authority.state_invalid"
            )
            tamper_code, tamper_packet = _invoke("status", "--project", str(root))
            self.assertEqual(tamper_code, 2, tamper_packet)
            self.assertEqual(
                tamper_packet["error"]["code"], "conversion_authority.state_invalid"
            )
            head_path.write_bytes(head_bytes)

            # Fail-closed: missing earlier record in the 2-step chain.
            first_path = record_paths[0]
            first_bytes = first_path.read_bytes()
            first_path.unlink()
            with self.assertRaises(ConversionAuthorityError) as chain_err:
                FilesystemConversionAuthorityStore(root).load_optional()
            self.assertEqual(
                chain_err.exception.code, "conversion_authority.state_invalid"
            )
            first_path.write_bytes(first_bytes)

            # Fail-closed: symlink replacing contained history directory.
            if hasattr(os, "symlink"):
                history_dir = (
                    root / "litai" / ".literate" / "project-identity-migrations"
                )
                outside = base / "outside-history"
                shutil.move(str(history_dir), str(outside))
                try:
                    history_dir.symlink_to(outside, target_is_directory=True)
                    with self.assertRaises(ConversionAuthorityError) as link_err:
                        FilesystemConversionAuthorityStore(root).load_optional()
                    self.assertEqual(
                        link_err.exception.code, "conversion_authority.state_invalid"
                    )
                finally:
                    if history_dir.is_symlink():
                        history_dir.unlink()
                    shutil.move(str(outside), str(history_dir))

    def test_root_layout_identity_migration_validation_and_status_still_work(
        self,
    ) -> None:
        from literate_ai.adapters.conversion_authority import ConversionAuthorityError
        from literate_ai.adapters.project_scaffold_placement import ScaffoldLayout
        from literate_ai.projects import load_project

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve() / "root-project"
            self._init_project(root, layout=ScaffoldLayout.LEGACY_ROOT_FIXTURE)
            project = load_project(root)
            self.assertIsNone(project.definition.framework_directory)

            expected_state, record_paths = self._seed_identity_migration_chain(
                root,
                final_project_id=project.definition.project_id,
                framework_subdir=None,
            )

            loaded = FilesystemConversionAuthorityStore(root).load_optional()
            self.assertEqual(loaded, expected_state)
            migration.validate_identity_migrations(root, expected_state)

            code, status_packet = _invoke("status", "--project", str(root))
            self.assertEqual(code, 0, status_packet)
            self.assertTrue(status_packet["ok"])
            conv = status_packet["result"]["project"]["conversion_authority"]
            self.assertEqual(conv["path"], ".literate/conversion-authority.json")
            self.assertEqual(
                conv["identity_migration_identity"],
                expected_state.identity_migration_identity.uri,
            )

            # Fail-closed when root history is removed.
            record_paths[-1].unlink()
            with self.assertRaises(ConversionAuthorityError) as missing_err:
                FilesystemConversionAuthorityStore(root).load_optional()
            self.assertEqual(
                missing_err.exception.code, "conversion_authority.state_invalid"
            )
