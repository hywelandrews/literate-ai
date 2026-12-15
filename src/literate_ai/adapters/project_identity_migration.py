"""Reviewed identity migration for original-source converted projects.

The authored project definition supplies the new name. One atomic conversion
state publication commits the migration after its immutable lineage is durable.
Historical producer records and receipts are never changed by this operation.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from pathlib import Path, PurePosixPath
from typing import Any

from literate_ai._filesystem import stat_is_link_or_reparse
from literate_ai.adapters.conversion_authority import (
    CONVERSION_AUTHORITY_FILE,
    FilesystemConversionAuthorityStore,
    _named_file_matches,
)
from literate_ai.adapters.harness_tree import (
    _validated_scope,
    capture_retained_source_scope,
)
from literate_ai.adapters.lifecycle_lock import project_lifecycle_lock
from literate_ai.adapters.project_validation import FilesystemProjectValidationAdapter
from literate_ai.adapters.retained_harness_receipts import (
    _load_retained_documents,
    _require_qualified_parity,
)
from literate_ai.adapters.retained_project_inputs import _DirectoryAccess
from literate_ai.adapters.retained_scope_refresh import _members, _safe_path
from literate_ai.contracts import (
    ContentIdentity,
    canonical_identity,
    canonical_json_bytes,
)
from literate_ai.contracts.operator_adoption import (
    ConversionAuthorityStage,
    ConversionAuthorityState,
)
from literate_ai.projects import (
    LoadedProject,
    ProjectConfigurationStore,
    ProjectError,
    load_project,
)

HISTORY = ".literate/project-identity-migrations"
PLAN_SCHEMA = "literate-ai/project-identity-migration-plan@1"
RECORD_SCHEMA = "literate-ai/project-identity-migration@1"


class ProjectIdentityMigrationError(ValueError):
    def __init__(self, suffix: str, message: str) -> None:
        self.code = "project_identity." + suffix
        self.message = message
        super().__init__(message)


def _fail(suffix: str, message: str) -> None:
    raise ProjectIdentityMigrationError(suffix, message)


def _history_coordinate(root: Path) -> tuple[Path, str]:
    """Return ``(project_root, canonical_relative_history_dir)`` for the layout."""
    if len(root.parts) + len(PurePosixPath(HISTORY).parts) > 1024:
        _fail("history_invalid", "identity history ancestor closure exceeds its bound")
    try:
        context = ProjectConfigurationStore.context(root)
        history_rel = (
            context.framework_path(HISTORY).relative_to(context.root).as_posix()
        )
    except (ProjectError, OSError, ValueError) as exc:
        raise ProjectIdentityMigrationError(
            "history_invalid",
            "identity migration history location is ambiguous or unsafe",
        ) from exc
    return context.root, history_rel


def _history_path(root: Path, identity: ContentIdentity) -> Path:
    project_root, history_rel = _history_coordinate(root)
    return _safe_path(project_root, f"{history_rel}/{identity.digest}.json")


@contextmanager
def _held_history_directory(root: Path, *, create: bool):
    """Keep original directory owners through bounded history reads and writes."""
    project_root, history_rel = _history_coordinate(root)
    history_parts = PurePosixPath(history_rel).parts
    directory = project_root.joinpath(*history_parts)
    if len(directory.parts) > 1024:
        _fail("history_invalid", "identity history ancestor closure exceeds its bound")
    if os.name == "nt":
        from literate_ai._cache_lock import _Kernel32Windows

        kernel = _Kernel32Windows()
        with ExitStack() as stack:
            held = []
            current = Path(directory.anchor)
            for name in (None, *directory.parts[1:]):
                current = current if name is None else current / name
                if create and current == directory:
                    current.mkdir(exist_ok=True)
                metadata = current.lstat()
                if stat_is_link_or_reparse(metadata) or not stat.S_ISDIR(
                    metadata.st_mode
                ):
                    _fail("history_invalid", "identity history ancestor is indirect")
                probe = kernel.open_reparse_aware(str(current))
                try:
                    expected = kernel.file_identity(probe)
                    handle = kernel.open_reparse_aware(
                        str(current), share_delete=False, share_write=False
                    )
                    stack.callback(kernel.close, handle)
                    if kernel.file_identity(handle) != expected:
                        _fail("history_invalid", "identity history ancestor changed")
                finally:
                    kernel.close(probe)
                if stat_is_link_or_reparse(current.lstat()):
                    _fail("history_invalid", "identity history ancestor is indirect")
                held.append((current, handle, expected))

            def require_current():
                for path, handle, expected in held:
                    if stat_is_link_or_reparse(path.lstat()):
                        _fail("history_invalid", "identity history ancestor changed")
                    probe = kernel.open_reparse_aware(str(path))
                    try:
                        if (
                            kernel.file_identity(handle) != expected
                            or kernel.file_identity(probe) != expected
                        ):
                            _fail(
                                "history_invalid", "identity history ancestor changed"
                            )
                    finally:
                        kernel.close(probe)

            require_current()
            yield None, require_current, kernel
        return
    if os.name != "posix":
        _fail("history_invalid", "native identity history custody is unavailable")
    import resource

    budget = len(project_root.parts) + len(history_parts) + 1
    soft, _ = resource.getrlimit(resource.RLIMIT_NOFILE)
    if soft != resource.RLIM_INFINITY and budget > max(0, soft - 16):
        _fail("history_invalid", "identity history descriptor budget is unavailable")
    access = _DirectoryAccess(project_root, budget)
    try:
        metadata_fd, _ = access.directory(history_parts[:-1])
        if create:
            try:
                os.mkdir(history_parts[-1], 0o700, dir_fd=metadata_fd)
                os.fsync(metadata_fd)
            except FileExistsError:
                pass
        descriptor, _ = access.directory(history_parts)
        original = os.fstat(descriptor)
        expected = (
            original.st_dev,
            original.st_ino,
            original.st_mode,
            original.st_uid,
            original.st_gid,
        )

        def require_current():
            access.require_current()
            current = os.fstat(descriptor)
            if (
                current.st_dev,
                current.st_ino,
                current.st_mode,
                current.st_uid,
                current.st_gid,
            ) != expected:
                _fail("history_invalid", "held identity history directory changed")

        require_current()
        yield descriptor, require_current, None
    finally:
        access.close()


def _publish_history(root: Path, identity: ContentIdentity, record: dict[str, Any]):
    try:
        _publish_history_owned(root, identity, record)
    except ProjectIdentityMigrationError:
        raise
    except (OSError, ValueError) as exc:
        raise ProjectIdentityMigrationError(
            "history_invalid", "identity history storage is missing, unsafe or changed"
        ) from exc


def _publish_history_owned(
    root: Path, identity: ContentIdentity, record: dict[str, Any]
):
    path = _history_path(root, identity)
    content = canonical_json_bytes(record) + b"\n"
    if not 0 < len(content) <= 262144:
        _fail("history_invalid", "identity history record exceeds its bound")
    with _held_history_directory(root, create=True) as (parent, current, _kernel):
        current()
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        try:
            descriptor = os.open(
                path if parent is None else path.name,
                flags,
                0o600,
                **({} if parent is None else {"dir_fd": parent}),
            )
        except FileExistsError:
            current()
            return
        try:
            remaining = memoryview(content)
            while remaining:
                count = os.write(descriptor, remaining)
                if count <= 0:
                    raise OSError("identity history write made no progress")
                remaining = remaining[count:]
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        if parent is not None:
            os.fsync(parent)
        current()


def _read_record(root: Path, identity: ContentIdentity) -> dict[str, Any]:
    try:
        path = _history_path(root, identity)
        with _held_history_directory(root, create=False) as (parent, current, kernel):
            named_before = (
                path.lstat()
                if parent is None
                else os.stat(path.name, dir_fd=parent, follow_symlinks=False)
            )
            if stat_is_link_or_reparse(named_before) or not stat.S_ISREG(
                named_before.st_mode
            ):
                raise ValueError
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
            flags |= getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
            if kernel is None:
                fd = os.open(path.name, flags, dir_fd=parent)
            else:
                import msvcrt

                handle = kernel.open_reparse_aware(
                    str(path), share_delete=False, share_write=False
                )
                try:
                    fd = msvcrt.open_osfhandle(handle, flags)
                except BaseException:
                    kernel.close(handle)
                    raise
            try:
                before = os.fstat(fd)
                if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= 262144:
                    raise ValueError
                content = os.read(fd, 262145)
                after = os.fstat(fd)
                named = (
                    path.lstat()
                    if parent is None
                    else os.stat(path.name, dir_fd=parent, follow_symlinks=False)
                )
                current()

                def stamp(s):
                    return (
                        s.st_dev,
                        s.st_ino,
                        s.st_mode,
                        s.st_size,
                        s.st_mtime_ns,
                        s.st_ctime_ns,
                        s.st_nlink,
                        s.st_uid,
                        s.st_gid,
                    )

                # Windows fstat and lstat can expose different ctime meanings.
                # Preserve change detection within each observer; bind their file
                # identity with the conversion store's native Windows fallback.
                if (
                    stat_is_link_or_reparse(named)
                    or not stat.S_ISREG(named.st_mode)
                    or len(content) != before.st_size
                    or stamp(before) != stamp(after)
                    or stamp(named_before) != stamp(named)
                    or (before.st_size, before.st_mtime_ns)
                    != (named.st_size, named.st_mtime_ns)
                    or (
                        parent is not None
                        and (before.st_dev, before.st_ino)
                        != (named.st_dev, named.st_ino)
                    )
                    or not _named_file_matches(path, fd, before)
                ):
                    raise ValueError
            finally:
                os.close(fd)
            record = json.loads(content)
            if (
                content != canonical_json_bytes(record) + b"\n"
                or canonical_identity(record) != identity
            ):
                raise ValueError
            if set(record) != {
                "schema",
                "previous_state",
                "from_project_id",
                "to_project_id",
                "project_definition_identity",
                "source_identity",
                "historical_evidence",
                "authority_identity",
            }:
                raise ValueError
            if record["schema"] != RECORD_SCHEMA:
                raise ValueError
            previous = ConversionAuthorityState.from_dict(record["previous_state"])
            if (
                previous.project_id != record["from_project_id"]
                or previous.project_id == record["to_project_id"]
            ):
                raise ValueError
            if previous.release_authority != "original-source":
                raise ValueError
            for key in (
                "project_definition_identity",
                "source_identity",
                "authority_identity",
            ):
                ContentIdentity.parse_uri(record[key])
            if (
                not isinstance(record["historical_evidence"], dict)
                or not record["historical_evidence"]
            ):
                raise ValueError
            for item in record["historical_evidence"].values():
                ContentIdentity.parse_uri(item)
            current()
            return record
    except ProjectIdentityMigrationError:
        raise
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise ProjectIdentityMigrationError(
            "history_invalid",
            "identity migration history is missing, unsafe or changed",
        ) from exc


def validate_identity_migrations(root: Path, state: ConversionAuthorityState) -> None:
    """Validate the finite immutable rename chain on every conversion-state read."""
    seen: set[str] = set()
    while state.identity_migration_identity is not None:
        identity = state.identity_migration_identity
        if identity.uri in seen or len(seen) >= 128:
            _fail(
                "history_invalid",
                "identity migration history is cyclic or exceeds its bound",
            )
        seen.add(identity.uri)
        record = _read_record(root, identity)
        if record["to_project_id"] != state.project_id:
            _fail("history_invalid", "identity migration history names another project")
        state = ConversionAuthorityState.from_dict(record["previous_state"])


def _capture_record(
    project: LoadedProject,
    state: ConversionAuthorityState,
    *,
    expected_conversion_project_id: str | None = None,
) -> dict[str, Any]:
    root = project.root
    documents = _load_retained_documents(project)
    _require_qualified_parity(documents)
    from literate_ai.adapters.retained_layout import resolve_qualified_retained_layout

    layout = resolve_qualified_retained_layout(
        project,
        documents,
        expected_conversion_project_id=(
            expected_conversion_project_id
            if expected_conversion_project_id is not None
            else state.project_id
        ),
    )
    implementation = layout.implementation_root
    if implementation != root:
        _safe_path(root, implementation.relative_to(root).as_posix())
    inventory = documents["inventory"]["value"]
    scope = capture_retained_source_scope(
        implementation,
        required_paths=tuple(stage["evidence"] for stage in inventory["stages"]),
        excluded_files=layout.effective_excluded_files(project),
    )
    paths, _ = _validated_scope(scope)
    members = _members(implementation, paths)
    review = FilesystemProjectValidationAdapter().documentation_review(
        root, include_test_receipt=False
    )
    authority_identity = review.get("authority_identity")
    if not isinstance(authority_identity, str):
        _fail(
            "authority_unavailable", "the current project authority must be inspectable"
        )
    return {
        "schema": RECORD_SCHEMA,
        "previous_state": state.to_dict(),
        "from_project_id": state.project_id,
        "to_project_id": project.definition.project_id,
        "project_definition_identity": "sha256:"
        + hashlib.sha256(
            (ProjectConfigurationStore.manifest_path(root)).read_bytes()
        ).hexdigest(),
        "source_identity": canonical_identity({"scope": scope, "members": members}).uri,
        "historical_evidence": {
            name: data["identity"] for name, data in documents.items()
        },
        "authority_identity": authority_identity,
    }


def plan_project_identity_migration(
    selected: Path, *, from_project_id: str
) -> dict[str, Any]:
    """Plan recovery of an explicitly authored new ID; never infer the old ID."""
    project = load_project(selected)
    root = project.root
    manifest_rel = project.context.manifest_path.relative_to(root).as_posix()
    conversion_rel = (
        project.context.framework_path(CONVERSION_AUTHORITY_FILE)
        .relative_to(root)
        .as_posix()
    )
    history_rel = project.context.framework_path(HISTORY).relative_to(root).as_posix()
    _safe_path(root, manifest_rel)
    _safe_path(root, conversion_rel)
    _safe_path(root, history_rel)
    state = FilesystemConversionAuthorityStore(root).load_optional()
    if state is None or state.project_id != from_project_id:
        _fail(
            "previous_project_mismatch",
            "the explicit previous project ID must match conversion authority",
        )
    if state.project_id == project.definition.project_id:
        _fail("unchanged", "author a distinct new project ID before planning migration")
    if state.stage not in {
        ConversionAuthorityStage.WRAPPED,
        ConversionAuthorityStage.RETAINED,
        ConversionAuthorityStage.DRAFTED,
    }:
        _fail(
            "stage_unsupported",
            "identity migration requires original-source converted authority",
        )
    record = _capture_record(project, state)
    identity = canonical_identity(record)
    replacement = replace(
        state,
        project_id=project.definition.project_id,
        prior_state_identity=None
        if state.stage is ConversionAuthorityStage.WRAPPED
        else state.identity,
        identity_migration_identity=identity,
    )
    history = _history_path(root, identity)
    if history.exists():
        _read_record(root, identity)
    plan = {
        "schema": PLAN_SCHEMA,
        "project": str(root),
        "record": record,
        "record_identity": identity.uri,
        "conversion_identity": state.identity.uri,
        "new_conversion_state": replacement.to_dict(),
        "write_set": [history.relative_to(root).as_posix(), conversion_rel],
        "execution_performed": False,
        "requalification_required": True,
    }
    plan["plan_identity"] = canonical_identity(plan).uri
    return plan


def apply_project_identity_migration(
    selected: Path,
    *,
    from_project_id: str,
    expected_plan_identity: str,
    acknowledge: bool,
) -> dict[str, Any]:
    if acknowledge is not True:
        _fail("acknowledgement_required", "identity migration requires acknowledgement")
    project = load_project(selected)
    with project_lifecycle_lock(project.root, operation="project.identity.migrate"):
        plan = plan_project_identity_migration(
            project.root, from_project_id=from_project_id
        )
        if plan["plan_identity"] != expected_plan_identity:
            _fail(
                "plan_stale",
                "source or authority changed after review; inspect a new plan",
            )
        identity = ContentIdentity.parse_uri(plan["record_identity"])
        history = _history_path(project.root, identity)
        _publish_history(project.root, identity, plan["record"])
        _read_record(project.root, identity)
        # Recheck the full input closure after history publication, before the
        # one state mutation. Interrupted history-only attempts earn no authority.
        if (
            plan_project_identity_migration(
                project.root, from_project_id=from_project_id
            )["plan_identity"]
            != expected_plan_identity
        ):
            _fail("plan_stale", "source or authority changed before publication")
        store = FilesystemConversionAuthorityStore(project.root)
        previous = ConversionAuthorityState.from_dict(plan["record"]["previous_state"])
        replacement = ConversionAuthorityState.from_dict(plan["new_conversion_state"])
        store._replace(replacement, expected=previous.identity)
        try:
            # A concurrent authored change after the commit remains a refusal,
            # never an assertion of qualification for unobserved contents.
            current = load_project(project.root)
            if (
                _capture_record(
                    current,
                    previous,
                    expected_conversion_project_id=replacement.project_id,
                )
                != plan["record"]
            ):
                _fail(
                    "source_changed",
                    "source or authority changed during identity publication",
                )
            store.load_optional()
        except BaseException:
            store._replace(previous, expected=replacement.identity)
            raise
        return {
            **plan,
            "applied": True,
            "history": history.relative_to(project.root).as_posix(),
        }
