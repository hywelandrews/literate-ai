"""Project-scoped lifecycle mutation lock.

Two concurrent Standard rebuilds (or a rebuild racing ``--update-receipt``) can
each pass planning and then race the same project's shared checkpoint and
finalized-receipt publication state, so one later fails an internal
predecessor-contract check after already paying for expensive model-backed
generation. This module gives every project-scoped mutating lifecycle
operation one advisory, cross-platform lock so a second concurrent mutation is
rejected -- with a typed diagnostic naming the current holder -- before either
side starts an expensive model stage. Independent read-only commands (for
example ``status`` or a version check) never take this lock and stay
available while a mutation holds it.

The lock reuses the exact portable primitive already relied on for immutable
local-cache publication (:mod:`literate_ai._cache_lock`): an ``O_CREAT``
lock file guarded by ``fcntl.flock``/``msvcrt.locking`` plus the same
symlink/reparse-point and TOCTOU-safe identity checks. That primitive is
failure-safe by construction -- the OS releases the advisory lock the moment
the holder's process exits or crashes, so a crashed holder can never leave a
permanent stale lock, and no separate PID-file staleness recovery is needed.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import platform
import socket
import stat
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path

from literate_ai._cache_lock import (
    CacheLockError,
    _acquire,
    _identity_matches,
    _lock_cleanup_allowed,
    _release,
    exclusive_cache_lock,
)
from literate_ai._filesystem import (
    UnsafeFilesystemPathError,
    require_safe_directory,
    stat_is_link_or_reparse,
)
from literate_ai._lazy import load_symbol
from literate_ai.projects import ProjectConfigurationStore

# Reject a contended mutation quickly rather than blocking the caller for the
# duration of a peer's rebuild: the point of this lock is to fail *before*
# either side pays for an expensive model stage, not to queue work silently.
_LIFECYCLE_LOCK_TIMEOUT_SECONDS = 0.0


class ProjectLifecycleLockError(RuntimeError):
    """A project-scoped lifecycle mutation lock could not be acquired safely."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class LifecycleLockHolder:
    """Best-effort diagnostics describing who currently holds the lock."""

    operation: str
    pid: int
    hostname: str
    started_at: float

    def to_dict(self) -> dict[str, object]:
        return {
            "operation": self.operation,
            "pid": self.pid,
            "hostname": self.hostname,
            "started_at": self.started_at,
        }


_ACTIVE_CUSTODIES: ContextVar[tuple] = ContextVar(
    "active_lifecycle_custodies", default=()
)


def current_lifecycle_custody(project_root):
    """Return only an actual current owner in this execution context."""
    root = Path(project_root).absolute()
    for custody in reversed(_ACTIVE_CUSTODIES.get()):
        if custody.root == root and custody.active and custody.pid == os.getpid():
            custody.snapshot(root)
            return custody
    return None


def project_lifecycle_lock_path(project_root: Path) -> Path:
    """Return the stable lifecycle-lock path for one project checkout."""

    root = Path(project_root).resolve(strict=True)
    context = ProjectConfigurationStore.context(root)
    identity = hashlib.sha256(str(context.root).encode("utf-8")).hexdigest()
    return context.framework_root / ".litai-locks" / identity / "lifecycle.lock"


def _owner_path(lock_path: Path) -> Path:
    return lock_path.with_name(lock_path.name + ".owner.json")


_OWNER_PROTOCOL = "literate-ai/lifecycle-owner@1"
_MAX_OWNER_BYTES = 16 * 1024


def _stamp(node):
    return (
        node.st_dev,
        node.st_ino,
        node.st_mode,
        0 if stat.S_ISDIR(node.st_mode) else node.st_size,
        0,
        0,
        node.st_nlink,
    )


def _directory_node(node):
    return node.st_dev, node.st_ino, node.st_mode, node.st_uid, node.st_gid


def _read_prefix(descriptor, count):
    os.lseek(descriptor, 0, os.SEEK_SET)
    chunks = []
    remaining = count
    while remaining:
        chunk = os.read(descriptor, min(4096, remaining))
        if not chunk:
            break
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


class _WindowsDiagnosticFile:
    """Canonical native identity wrapper with deletion through the held HANDLE."""

    def __init__(self):
        from .retained_receipt_candidate_output import _WindowsOutput

        self.native = _WindowsOutput()

    def open(self, path, *, create):
        import msvcrt

        native = self.native
        # Share all access so another process can probe the diagnostic lease.
        # CREATE_NEW never replaces a foreign file. Only our creator requests
        # DELETE; a reader/prober never acquires deletion rights.
        handle = native.kernel._create_file(
            str(path),
            0xC0010000 if create else 0xC0000000,
            7,
            None,
            1 if create else 3,
            0x00200080,
            None,
        )
        if not handle or handle == native.kernel._invalid_handle:
            raise OSError(
                native.ctypes.get_last_error(), "owner diagnostic open refused"
            )
        try:
            return msvcrt.open_osfhandle(handle, os.O_RDWR | os.O_BINARY)
        except BaseException:
            native.kernel.close(handle)
            raise

    def delete(self, descriptor):
        import msvcrt

        # FILE_DISPOSITION_INFO is one BOOLEAN; FileDispositionInfo is class 4.
        # Deletion targets this original HANDLE, never a newly resolved name.
        native = self.native
        disposition = native.ctypes.c_ubyte(1)
        if not native.rename(
            msvcrt.get_osfhandle(descriptor),
            4,
            native.ctypes.byref(disposition),
            native.ctypes.sizeof(disposition),
        ):
            raise OSError(
                native.ctypes.get_last_error(), "owner diagnostic delete refused"
            )


class _OwnedDiagnostic:
    """Best-effort diagnostics with live file custody, never execution authority."""

    def __init__(self, path, *, require_path: Callable[[Path], None] | None = None):
        self.path = path
        self.require_path = require_path
        self.descriptor = -1
        self.parent = None
        self.parent_context = None
        self.parent_node = None
        self.content = b""
        self.named_stamp = None
        self.opened_stamp = None
        self.leased = False
        self.windows = _WindowsDiagnosticFile() if os.name == "nt" else None

    def _parent_current(self):
        require_safe_directory(self.path.parent)
        current = _directory_node(self.path.parent.lstat())
        if current != self.parent_node or (
            self.parent is not None
            and _directory_node(os.fstat(self.parent)) != self.parent_node
        ):
            raise ValueError("owner diagnostic parent changed")

    def _metadata(self):
        return (
            self.path.lstat()
            if self.parent is None
            else os.stat(self.path.name, dir_fd=self.parent, follow_symlinks=False)
        )

    def publish(self, content):
        if len(content) > _MAX_OWNER_BYTES:
            return
        require_safe_directory(self.path.parent)
        self.parent_node = _directory_node(self.path.parent.lstat())
        if self.windows is not None:
            self.descriptor = self.windows.open(self.path, create=True)
        else:
            from .retained_project_inputs import _parent_descriptor

            self.parent_context = _parent_descriptor(self.path)
            self.parent = self.parent_context.__enter__()
            self._parent_current()
            flags = os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
            flags |= getattr(os, "O_CLOEXEC", 0)
            self.descriptor = os.open(self.path.name, flags, 0o600, dir_fd=self.parent)
        os.set_inheritable(self.descriptor, False)
        self._parent_current()
        named, opened = self._metadata(), os.fstat(self.descriptor)
        if (
            stat_is_link_or_reparse(named)
            or not stat.S_ISREG(opened.st_mode)
            or named.st_nlink != 1
            or opened.st_nlink != 1
            or not _identity_matches(self.path, named, self.descriptor, opened)
        ):
            raise ValueError("owner diagnostic changed during creation")
        # Keep the lease byte outside the JSON payload. Windows byte-range locks
        # deny readers that byte, so contenders read only the preceding JSON.
        self.content = content + b" "
        written = 0
        while written < len(self.content):
            count = os.write(self.descriptor, self.content[written:])
            if count <= 0:
                raise OSError("owner diagnostic write made no progress")
            written += count
        os.fsync(self.descriptor)
        os.lseek(self.descriptor, len(self.content) - 1, os.SEEK_SET)
        _acquire(
            self.descriptor,
            self.path,
            timeout_seconds=0.0,
            offset=len(self.content) - 1,
        )
        self.leased = True
        self.named_stamp = _stamp(self._metadata())
        self.opened_stamp = _stamp(os.fstat(self.descriptor))

    def _current(self):
        if self.descriptor < 0 or not self.leased:
            return False
        self._parent_current()
        named, opened = self._metadata(), os.fstat(self.descriptor)
        if (
            stat_is_link_or_reparse(named)
            or not stat.S_ISREG(named.st_mode)
            or _stamp(named) != self.named_stamp
            or _stamp(opened) != self.opened_stamp
            or named.st_nlink != 1
            or opened.st_nlink != 1
            or not _identity_matches(self.path, named, self.descriptor, opened)
        ):
            return False
        matches = (
            _read_prefix(self.descriptor, len(self.content) - 1) == self.content[:-1]
        )
        self._parent_current()
        return (
            matches
            and _stamp(self._metadata()) == self.named_stamp
            and _stamp(os.fstat(self.descriptor)) == self.opened_stamp
            and _identity_matches(
                self.path, self._metadata(), self.descriptor, os.fstat(self.descriptor)
            )
        )

    def close(self):
        try:
            if self._current() and _lock_cleanup_allowed(self.path, self.require_path):
                if self.windows is not None:
                    self.windows.delete(self.descriptor)
                else:
                    os.unlink(self.path.name, dir_fd=self.parent)
        except (OSError, ValueError, UnsafeFilesystemPathError):
            pass  # Preserve changed or foreign nodes; diagnostics are advisory.
        finally:
            if self.descriptor >= 0:
                if self.leased:
                    with suppress(OSError):
                        os.lseek(self.descriptor, len(self.content) - 1, os.SEEK_SET)
                        _release(self.descriptor, offset=len(self.content) - 1)
                os.close(self.descriptor)
                self.descriptor = -1
                self.leased = False
            if self.parent_context is not None:
                self.parent_context.__exit__(None, None, None)
                self.parent_context = None
                self.parent = None


def _read_holder(lock_path: Path) -> LifecycleLockHolder | None:
    """Read bounded, direct diagnostics only while their separate lease is live.

    An old diagnostic left by a crash, or any pre-existing foreign file, cannot
    identify the current holder merely by remaining at the expected pathname.
    Neither this advisory report nor its lease grants execution authority.
    """

    path = _owner_path(lock_path)
    descriptor = -1
    try:
        require_safe_directory(path.parent)
        before = path.lstat()
        if (
            stat_is_link_or_reparse(before)
            or not stat.S_ISREG(before.st_mode)
            or before.st_nlink != 1
            or not 2 < before.st_size <= _MAX_OWNER_BYTES + 1
        ):
            return None
        if os.name == "nt":
            descriptor = _WindowsDiagnosticFile().open(path, create=False)
        else:
            descriptor = os.open(
                path,
                os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0),
            )
        os.set_inheritable(descriptor, False)
        opened = os.fstat(descriptor)
        if not stat.S_ISREG(opened.st_mode) or not _identity_matches(
            path, before, descriptor, opened
        ):
            return None
        raw = _read_prefix(descriptor, before.st_size - 1)
        data = json.loads(raw)
        if not isinstance(data, dict) or data.get("protocol") != _OWNER_PROTOCOL:
            return None
        require_safe_directory(path.parent)
        if (
            _stamp(path.lstat()) != _stamp(before)
            or _stamp(os.fstat(descriptor)) != _stamp(opened)
            or not _identity_matches(
                path, path.lstat(), descriptor, os.fstat(descriptor)
            )
        ):
            return None
        os.lseek(descriptor, before.st_size - 1, os.SEEK_SET)
        try:
            _acquire(descriptor, path, timeout_seconds=0.0, offset=before.st_size - 1)
        except CacheLockError as error:
            if not isinstance(
                error.__cause__, OSError
            ) or error.__cause__.errno not in {
                errno.EACCES,
                errno.EAGAIN,
            }:
                return None
            # Another live descriptor still owns this diagnostic.
        else:
            _release(descriptor, offset=before.st_size - 1)
            return None
        return LifecycleLockHolder(
            operation=str(data["operation"]),
            pid=int(data["pid"]),
            hostname=str(data["hostname"]),
            started_at=float(data["started_at"]),
        )
    except (OSError, ValueError, KeyError, TypeError, UnsafeFilesystemPathError):
        return None
    finally:
        if descriptor >= 0:
            os.close(descriptor)


def _describe_holder(lock_path: Path) -> str:
    holder = _read_holder(lock_path)
    if holder is None:
        return "another lifecycle operation currently holds the project lock"
    age = max(0.0, time.time() - holder.started_at)
    return (
        f"lifecycle {holder.operation!r} (pid {holder.pid} on {holder.hostname}) "
        f"has held the project lock for {age:.1f}s"
    )


@dataclass(frozen=True, slots=True)
class _RuntimeFileObservation:
    relative_path: str
    stamp: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class _RuntimeRecoveryObservation:
    """Serializable physical data; never a restored lease or runtime owner."""

    relative_path: str
    physical: tuple[int, ...]
    sha256: str

    def to_dict(self):
        return {
            "path": self.relative_path,
            "physical": self.physical,
            "sha256": self.sha256,
        }


_CUSTODY_CONSTRUCTOR = object()


class _LifecycleRuntimeCustody:
    """Live descriptor observations, without source exclusion or move authority.

    This private interface is a POSIX transition prerequisite. A saved snapshot
    is only an observation; consumers must revalidate through this live owner.
    Unknown files and original directory geometry remain the planner's inputs.
    """

    def __init__(
        self, key, root, lock_path, descriptor, owner, *, primary_created=False
    ):
        if key is not _CUSTODY_CONSTRUCTOR:
            raise TypeError("Lifecycle custody is created by the lock owner")
        self.root = root
        self.lock_path = lock_path
        self.descriptor = descriptor
        self.owner = owner
        self._primary_created = primary_created
        self._initial_source_recovery = None
        self.pid = os.getpid()
        self.active = True
        self.ancestors = tuple(
            (path, _directory_node(path.lstat()))
            for path in (root, lock_path.parent.parent, lock_path.parent)
        )
        self.lock_stamp = _stamp(os.fstat(descriptor))

    def __reduce__(self):
        raise TypeError("Live lifecycle custody cannot be serialized")

    def _location_current(self, root):
        require_safe_directory(root)
        if root != self.root or project_lifecycle_lock_path(root) != self.lock_path:
            raise ValueError("Lifecycle runtime project changed")
        require_safe_directory(self.lock_path.parent)
        if any(_directory_node(path.lstat()) != node for path, node in self.ancestors):
            raise ValueError("Lifecycle runtime ancestry changed")

    def snapshot(self, project_root: Path) -> tuple[_RuntimeFileObservation, ...]:
        """Reobserve only current canonical files; never accept pathname lists."""

        if os.name == "nt":
            raise ValueError("Lifecycle runtime observation requires POSIX")
        if not self.active or os.getpid() != self.pid:
            raise ValueError("Lifecycle runtime custody is no longer live")
        root = Path(project_root)
        self._location_current(root)
        named, opened = self.lock_path.lstat(), os.fstat(self.descriptor)
        if (
            not stat.S_ISREG(named.st_mode)
            or stat_is_link_or_reparse(named)
            or named.st_nlink != 1
            or opened.st_nlink != 1
            or _stamp(named) != self.lock_stamp
            or _stamp(opened) != self.lock_stamp
            or not _identity_matches(self.lock_path, named, self.descriptor, opened)
            or opened.st_size != 1
            or _read_prefix(self.descriptor, 1) != b"\0"
        ):
            raise ValueError("Lifecycle runtime lock changed or has foreign content")
        if not self.owner._current():
            raise ValueError("Lifecycle runtime diagnostic is not owned")
        # Bracket diagnostic validation and the read with primary descriptor
        # checks. A snapshot does not survive release, replacement or mutation.
        if (
            _stamp(self.lock_path.lstat()) != self.lock_stamp
            or _stamp(os.fstat(self.descriptor)) != self.lock_stamp
        ):
            raise ValueError("Lifecycle runtime lock changed during observation")
        self._location_current(root)
        return (
            _RuntimeFileObservation(
                self.lock_path.relative_to(root).as_posix(), self.lock_stamp
            ),
            _RuntimeFileObservation(
                self.owner.path.relative_to(root).as_posix(), self.owner.named_stamp
            ),
        )

    def require_primary_creation(self, project_root: Path) -> None:
        """Require this live context's atomic creation, not ownership by pathname.

        Existing canonical locks remain usable by ordinary lifecycle operations.
        Initial source partitioning cannot omit them without separately proven
        prior transaction provenance and explicit recovery.
        """
        self.snapshot(project_root)
        if self._primary_created is not True:
            raise ValueError(
                "Lifecycle primary creation is unproven; recovery required"
            )

    def require_initial_source_provenance(self, project_root, original_identity):
        """Require live creation or an exact live recovered-source handoff."""
        if self._primary_created is True:
            self.require_primary_creation(project_root)
            return
        InitialRuntimeRecovery = load_symbol(
            "literate_ai.adapters.retained_layout_runtime_recovery",
            "InitialRuntimeRecovery",
        )

        recovery = self._initial_source_recovery
        if type(recovery) is not InitialRuntimeRecovery:
            self.require_primary_creation(project_root)
        recovery._require_original_source(self, project_root, original_identity)
        self.snapshot(project_root)

    def recovery_observations(self, project_root: Path):
        """Observe both held runtime files for a pre-effect recovery record.

        Reading the resulting data after a crash cannot recreate this owner or
        authorize cleanup. Both real leases remain held during this observation.
        """
        from .exclusive_file import file_observation_stamp

        opening = self.snapshot(project_root)
        result = []
        descriptors = (self.descriptor, self.owner.descriptor)
        contents = (b"\0", self.owner.content)
        for item, descriptor, expected in zip(
            opening, descriptors, contents, strict=True
        ):
            physical = file_observation_stamp(os.fstat(descriptor))
            if (
                physical[:7] != item.stamp
                or not 0 < physical[3] <= _MAX_OWNER_BYTES + 1
            ):
                raise ValueError("Lifecycle runtime recovery observation changed")
            raw = _read_prefix(descriptor, physical[3])
            if (
                raw != expected
                or file_observation_stamp(os.fstat(descriptor)) != physical
            ):
                raise ValueError("Lifecycle runtime bytes changed during observation")
            result.append(
                _RuntimeRecoveryObservation(
                    item.relative_path, physical, hashlib.sha256(raw).hexdigest()
                )
            )
        if self.snapshot(project_root) != opening:
            raise ValueError("Lifecycle runtime changed during recovery observation")
        for descriptor, item in zip(descriptors, result, strict=True):
            if file_observation_stamp(os.fstat(descriptor)) != item.physical:
                raise ValueError("Lifecycle runtime physical observation changed")
        return tuple(result)


@contextmanager
def _project_lifecycle_custody(
    project_root: Path,
    *,
    operation: str,
    timeout_seconds: float = _LIFECYCLE_LOCK_TIMEOUT_SECONDS,
    on_locked: Callable[[], None] | None = None,
    require_path: Callable[[Path], None] | None = None,
    _require_new_primary: bool = False,
) -> Iterator[_LifecycleRuntimeCustody]:
    """Hold the one project-scoped mutating-lifecycle lock for ``operation``.

    Raises :class:`ProjectLifecycleLockError` immediately (no busy-waiting
    beyond ``timeout_seconds``) naming the current holder when another
    mutating lifecycle -- ``rebuild``, ``--update-receipt``, or shared
    checkpoint/cache-index publication -- already holds it. Read-only
    commands never call this and stay available while it is held.

    A caller-supplied path guard is checked before lock and owner-file writes
    and before removing the owner file. The OS handle always closes on exit.
    """

    resolved_root = Path(project_root).resolve(strict=True)
    lock_path = project_lifecycle_lock_path(resolved_root)
    owner_path = _owner_path(lock_path)
    if require_path is not None:
        require_path(lock_path)
    from .runtime_mutex_origins import runtime_mutex_creation_callback

    tracking = runtime_mutex_creation_callback(resolved_root, lock_path)
    if (
        tracking is not None
        and os.path.lexists(lock_path)
        and lock_path.lstat().st_size == 0
    ):
        raise ProjectLifecycleLockError(
            "lifecycle.primary_origin_unproven", "Existing empty primary remains source"
        )

    owner = _OwnedDiagnostic(owner_path, require_path=require_path)
    custody = None

    def _publish_owner(_descriptor: int, primary_created: bool) -> None:
        nonlocal custody
        if require_path is not None:
            require_path(owner_path)
        if tracking is not None:
            tracking(_descriptor, primary_created)
        content = json.dumps(
            {
                **LifecycleLockHolder(
                    operation=operation,
                    pid=os.getpid(),
                    hostname=socket.gethostname() or platform.node(),
                    started_at=time.time(),
                ).to_dict(),
                "protocol": _OWNER_PROTOCOL,
            }
        ).encode("utf-8")
        try:
            owner.publish(content)
        except (OSError, ValueError, UnsafeFilesystemPathError, CacheLockError):
            owner.close()
        custody = _LifecycleRuntimeCustody(
            _CUSTODY_CONSTRUCTOR,
            resolved_root,
            lock_path,
            _descriptor,
            owner,
            primary_created=primary_created,
        )
        try:
            if on_locked is not None:
                on_locked()
        except BaseException:
            owner.close()
            raise

    try:
        with exclusive_cache_lock(
            lock_path,
            timeout_seconds=timeout_seconds,
            _on_locked_creation=_publish_owner,
            _require_new=_require_new_primary,
            _preserve_existing_empty=tracking is not None,
        ):
            try:
                assert custody is not None
                token = _ACTIVE_CUSTODIES.set((*_ACTIVE_CUSTODIES.get(), custody))
                try:
                    yield custody
                finally:
                    _ACTIVE_CUSTODIES.reset(token)
            finally:
                custody.active = False
                owner.close()
    except CacheLockError as exc:
        if _require_new_primary and isinstance(exc.__cause__, FileExistsError):
            raise ProjectLifecycleLockError(
                "lifecycle.primary_reservation_exists",
                "Initial lifecycle primary already exists; explicit recovery required",
            ) from exc
        raise ProjectLifecycleLockError(
            "lifecycle.project_locked",
            "another mutating lifecycle operation is already running against "
            f"this project: {_describe_holder(lock_path)}",
        ) from exc
    finally:
        if custody is not None:
            custody.active = False
        owner.close()


@contextmanager
def project_lifecycle_lock(
    project_root: Path,
    *,
    operation: str,
    timeout_seconds: float = _LIFECYCLE_LOCK_TIMEOUT_SECONDS,
    on_locked: Callable[[], None] | None = None,
    require_path: Callable[[Path], None] | None = None,
) -> Iterator[None]:
    """Hold the canonical mutation lock; preserve the public None return value."""

    with _project_lifecycle_custody(
        project_root,
        operation=operation,
        timeout_seconds=timeout_seconds,
        on_locked=on_locked,
        require_path=require_path,
    ):
        yield


__all__ = [
    "LifecycleLockHolder",
    "ProjectLifecycleLockError",
    "project_lifecycle_lock",
    "project_lifecycle_lock_path",
]
