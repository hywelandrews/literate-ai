"""Filesystem-portable advisory locking for local POSIX, Windows, and NFS mounts.

Uses a three-tier POSIX locking strategy so operations remain fast on local
filesystems while working reliably on NFS (including ``-o nolock`` / lockd-less
mounts), FUSE, and container bind mounts where ``fcntl.flock`` fails with
``ENOLCK``, ``EOPNOTSUPP``, ``ENOTSUP``, ``ENOSYS``, or ``EINVAL``:

1. **Tier 1 (local fast path):** ``fcntl.flock`` on POSIX, ``msvcrt.locking`` on
   Windows.
2. **Tier 2 (POSIX record lock):** ``fcntl.lockf`` when ``fcntl.flock`` reports
   an unsupported-locking errno (works on NFSv3/v4 with NLM/lockd).
3. **Tier 3 (atomic filesystem lease):** ``O_CREAT | O_EXCL`` sidecar lease file
   (``<lock_path>.nfs-lease``) carrying JSON owner metadata (``host``, ``pid``,
   ``nonce``, ``acquired_at``, ``ttl_seconds``) with race-free stale-owner
   recovery when both kernel lock syscalls are unsupported or when
   ``LITAI_LOCK_STRATEGY=lease`` is explicitly selected.

Every held lock is tracked by its open file descriptor until
:func:`release_descriptor_lock` runs, keeping callers' lock-file byte contents,
inode-swap checks, and existing public signatures unchanged.
"""

from __future__ import annotations

import errno
import json
import os
import secrets
import socket
import stat
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from literate_ai._filesystem import path_is_link_or_reparse

LOCK_STRATEGY_ENV = "LITAI_LOCK_STRATEGY"
NFS_STALE_TTL_ENV = "LITAI_NFS_LOCK_STALE_SECONDS"

_DEFAULT_RETRY_SECONDS = 0.01
_DEFAULT_STALE_TTL_SECONDS = 300.0
_MIN_STALE_TTL_SECONDS = 5.0
_CORRUPT_LEASE_GRACE_SECONDS = 5.0
_RECLAIM_GUARD_STALE_SECONDS = 30.0

_VALID_STRATEGIES = frozenset({"auto", "flock", "lockf", "lease"})

_CONTENTION_ERRNOS: frozenset[int] = frozenset(
    code
    for code in (
        getattr(errno, "EACCES", None),
        getattr(errno, "EAGAIN", None),
        getattr(errno, "EWOULDBLOCK", None),
        getattr(errno, "EDEADLK", None),
        getattr(errno, "EDEADLOCK", None),
    )
    if code is not None
)

_UNSUPPORTED_LOCK_ERRNOS: frozenset[int] = frozenset(
    code
    for code in (
        getattr(errno, "ENOLCK", None),
        getattr(errno, "ENOSYS", None),
        getattr(errno, "EOPNOTSUPP", None),
        getattr(errno, "ENOTSUP", None),
        getattr(errno, "EINVAL", None),
    )
    if code is not None
)


@dataclass(frozen=True)
class _ActiveLock:
    mechanism: str  # "msvcrt" | "flock" | "lockf" | "lease"
    offset: int = 0
    lease_path: Path | None = None
    lease_nonce: str | None = None
    lease_dev: int | None = None
    lease_ino: int | None = None


_REGISTRY_GUARD = threading.Lock()
_ACTIVE_LOCKS: dict[int, _ActiveLock] = {}
_BOUND_DESCRIPTOR_PATHS: dict[int, Path] = {}


@contextmanager
def bind_descriptor_path(descriptor: int, path: Path | None) -> Iterator[None]:
    """Bind ``path`` to ``descriptor`` for lock helpers that accept only an fd."""

    if path is None:
        yield
        return
    with _REGISTRY_GUARD:
        previous = _BOUND_DESCRIPTOR_PATHS.get(descriptor)
        _BOUND_DESCRIPTOR_PATHS[descriptor] = path
    try:
        yield
    finally:
        with _REGISTRY_GUARD:
            if previous is None:
                _BOUND_DESCRIPTOR_PATHS.pop(descriptor, None)
            else:
                _BOUND_DESCRIPTOR_PATHS[descriptor] = previous


def lock_strategy() -> str:
    """Return the configured lock strategy (``auto`` by default)."""

    raw = os.environ.get(LOCK_STRATEGY_ENV, "auto").strip().lower()
    return raw if raw in _VALID_STRATEGIES else "auto"


def nfs_stale_ttl_seconds() -> float:
    """Return the stale-lease expiration TTL in seconds."""

    raw = os.environ.get(NFS_STALE_TTL_ENV, "").strip()
    if raw:
        try:
            parsed = float(raw)
            if parsed >= _MIN_STALE_TTL_SECONDS:
                return parsed
        except ValueError:
            pass
    return _DEFAULT_STALE_TTL_SECONDS


def is_contention_errno(err: int | None) -> bool:
    return err in _CONTENTION_ERRNOS


def is_unsupported_lock_errno(err: int | None) -> bool:
    return err in _UNSUPPORTED_LOCK_ERRNOS


def lease_lock_path(lock_path: Path) -> Path:
    """Return the sibling atomic-lease path for ``lock_path``."""

    resolved = Path(lock_path)
    return resolved.with_name(f"{resolved.name}.nfs-lease")


def active_lock_mechanism(descriptor: int) -> str | None:
    """Return the locking mechanism currently held for ``descriptor``, if any."""

    with _REGISTRY_GUARD:
        entry = _ACTIVE_LOCKS.get(descriptor)
        return None if entry is None else entry.mechanism


def _record_lock(descriptor: int, entry: _ActiveLock) -> None:
    with _REGISTRY_GUARD:
        _ACTIVE_LOCKS[descriptor] = entry


def _pop_lock(descriptor: int) -> _ActiveLock | None:
    with _REGISTRY_GUARD:
        return _ACTIVE_LOCKS.pop(descriptor, None)


def _pid_is_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError as exc:
        if exc.errno == errno.ESRCH:
            return False
        if exc.errno == errno.EPERM:
            return True
        return True
    return True


def _read_lease_metadata(
    lease_path: Path,
) -> tuple[os.stat_result | None, dict[str, object] | None]:
    """Read an existing lease file safely without following symlinks."""

    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        fd = os.open(lease_path, flags)
    except FileNotFoundError:
        return None, None
    except OSError:
        return None, None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return st, None
        raw = os.read(fd, 4096)
    except OSError:
        return None, None
    finally:
        os.close(fd)
    try:
        parsed = json.loads(raw.decode("utf-8"))
        if isinstance(parsed, dict):
            return st, parsed
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        pass
    return st, None


def _is_lease_stale(
    st: os.stat_result,
    metadata: dict[str, object] | None,
    *,
    now: float,
    default_ttl: float,
) -> bool:
    if metadata is None:
        # Allow a brief window for a concurrent owner finishing its write+fsync.
        return (now - st.st_mtime) >= min(_CORRUPT_LEASE_GRACE_SECONDS, default_ttl)

    host = metadata.get("host")
    pid = metadata.get("pid")
    if (
        isinstance(host, str)
        and host == socket.gethostname()
        and isinstance(pid, int)
        and not isinstance(pid, bool)
        and pid > 0
    ):
        if not _pid_is_alive(pid):
            return True

    ttl = default_ttl
    raw_ttl = metadata.get("ttl_seconds")
    if isinstance(raw_ttl, (int, float)) and not isinstance(raw_ttl, bool):
        ttl = max(_MIN_STALE_TTL_SECONDS, float(raw_ttl))

    acquired_at = metadata.get("acquired_at")
    reference_ts = st.st_mtime
    if isinstance(acquired_at, (int, float)) and not isinstance(acquired_at, bool):
        reference_ts = max(reference_ts, float(acquired_at))
    return (now - reference_ts) >= ttl


def _try_reclaim_stale_lease(
    lease_path: Path,
    *,
    default_ttl: float,
) -> bool:
    """Atomically reclaim a demonstrably stale lease without clobbering new owners."""

    if path_is_link_or_reparse(lease_path):
        return False
    st, metadata = _read_lease_metadata(lease_path)
    if st is None:
        return True  # Disappeared already; caller can retry O_CREAT|O_EXCL.
    now = time.time()
    if not _is_lease_stale(st, metadata, now=now, default_ttl=default_ttl):
        return False

    expected_identity = (st.st_dev, st.st_ino)
    expected_nonce = metadata.get("nonce") if isinstance(metadata, dict) else None
    guard_path = lease_path.with_name(f".{lease_path.name}.reclaim")

    # Serialize stale reclamation via an atomic O_CREAT|O_EXCL guard file so two
    # racing waiters can never unlink a fresh owner's newly created lease.
    guard_flags = (
        os.O_CREAT
        | os.O_EXCL
        | os.O_WRONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_CLOEXEC", 0)
    )
    try:
        guard_fd = os.open(guard_path, guard_flags, 0o600)
        os.close(guard_fd)
    except FileExistsError:
        try:
            gst = guard_path.lstat()
            if (
                not stat.S_ISLNK(gst.st_mode)
                and (now - gst.st_mtime) >= _RECLAIM_GUARD_STALE_SECONDS
            ):
                guard_path.unlink(missing_ok=True)
        except OSError:
            pass
        return False
    except OSError:
        return False

    try:
        current_st, current_meta = _read_lease_metadata(lease_path)
        if current_st is None:
            return True
        current_identity = (current_st.st_dev, current_st.st_ino)
        current_nonce = (
            current_meta.get("nonce") if isinstance(current_meta, dict) else None
        )
        if current_identity != expected_identity or current_nonce != expected_nonce:
            return False
        if not _is_lease_stale(
            current_st, current_meta, now=time.time(), default_ttl=default_ttl
        ):
            return False
        try:
            lease_path.unlink()
            return True
        except FileNotFoundError:
            return True
        except OSError:
            return False
    finally:
        try:
            guard_path.unlink(missing_ok=True)
        except OSError:
            pass


def _try_acquire_lease_once(
    lease_path: Path,
    *,
    default_ttl: float,
) -> _ActiveLock | None:
    if path_is_link_or_reparse(lease_path.parent) or path_is_link_or_reparse(
        lease_path
    ):
        raise OSError(
            errno.ELOOP,
            f"refusing to acquire lease across symlink/reparse path: {lease_path}",
        )
    nonce = secrets.token_hex(12)
    flags = (
        os.O_CREAT
        | os.O_EXCL
        | os.O_WRONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_CLOEXEC", 0)
    )
    try:
        fd = os.open(lease_path, flags, 0o600)
    except FileExistsError:
        if _try_reclaim_stale_lease(lease_path, default_ttl=default_ttl):
            try:
                fd = os.open(lease_path, flags, 0o600)
            except FileExistsError:
                return None
        else:
            return None

    payload = (
        json.dumps(
            {
                "host": socket.gethostname(),
                "pid": os.getpid(),
                "nonce": nonce,
                "acquired_at": time.time(),
                "ttl_seconds": default_ttl,
            },
            sort_keys=True,
        )
        + "\n"
    ).encode("utf-8")
    try:
        os.write(fd, payload)
        try:
            os.fsync(fd)
        except OSError:
            pass
        st = os.fstat(fd)
    except BaseException:
        os.close(fd)
        try:
            lease_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    os.close(fd)
    return _ActiveLock(
        mechanism="lease",
        lease_path=lease_path,
        lease_nonce=nonce,
        lease_dev=st.st_dev,
        lease_ino=st.st_ino,
    )


def _acquire_lease(
    descriptor: int,
    lock_path: Path | None,
    *,
    timeout_seconds: float | None,
    nonblocking: bool,
    retry_seconds: float,
) -> None:
    if lock_path is None:
        raise OSError(
            errno.ENOLCK,
            "atomic lease fallback requires a lock path on lock-restricted filesystems",
        )
    lpath = lease_lock_path(lock_path)
    default_ttl = nfs_stale_ttl_seconds()
    deadline = None if timeout_seconds is None else (time.monotonic() + timeout_seconds)
    while True:
        acquired = _try_acquire_lease_once(lpath, default_ttl=default_ttl)
        if acquired is not None:
            _record_lock(descriptor, acquired)
            return
        if nonblocking:
            raise OSError(errno.EAGAIN, f"lease lock is busy: {lpath}")
        if deadline is not None and time.monotonic() >= deadline:
            raise OSError(errno.EAGAIN, f"lease lock acquisition timed out: {lpath}")
        time.sleep(retry_seconds)


def _release_lease(entry: _ActiveLock) -> None:
    lease_path = entry.lease_path
    if lease_path is None:
        return
    if path_is_link_or_reparse(lease_path):
        return
    st, metadata = _read_lease_metadata(lease_path)
    if st is None:
        return
    if (st.st_dev, st.st_ino) != (entry.lease_dev, entry.lease_ino):
        return
    if (
        isinstance(metadata, dict)
        and entry.lease_nonce is not None
        and metadata.get("nonce") != entry.lease_nonce
    ):
        return
    try:
        lease_path.unlink()
    except FileNotFoundError:
        pass


def _acquire_posix_kernel_lock(
    descriptor: int,
    *,
    mechanism: str,
    offset: int,
    timeout_seconds: float | None,
    nonblocking: bool,
    retry_seconds: float,
) -> None:
    import fcntl

    if timeout_seconds is None and not nonblocking:
        if mechanism == "flock":
            fcntl.flock(descriptor, fcntl.LOCK_EX)
        else:
            fcntl.lockf(descriptor, fcntl.LOCK_EX, 1, offset, os.SEEK_SET)
        _record_lock(descriptor, _ActiveLock(mechanism=mechanism, offset=offset))
        return

    deadline = None if timeout_seconds is None else (time.monotonic() + timeout_seconds)
    while True:
        try:
            if mechanism == "flock":
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            else:
                fcntl.lockf(
                    descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB, 1, offset, os.SEEK_SET
                )
            _record_lock(descriptor, _ActiveLock(mechanism=mechanism, offset=offset))
            return
        except OSError as exc:
            if is_contention_errno(exc.errno):
                if nonblocking:
                    raise
                if deadline is not None and time.monotonic() >= deadline:
                    raise
                time.sleep(retry_seconds)
                continue
            raise


def _acquire_windows_lock(
    descriptor: int,
    *,
    offset: int,
    timeout_seconds: float | None,
    nonblocking: bool,
    retry_seconds: float,
    os_module: object = os,
) -> None:
    import msvcrt

    deadline = None if timeout_seconds is None else (time.monotonic() + timeout_seconds)
    while True:
        try:
            os_module.lseek(descriptor, offset, os_module.SEEK_SET)  # type: ignore[attr-defined]
            msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
            _record_lock(descriptor, _ActiveLock(mechanism="msvcrt", offset=offset))
            return
        except OSError as exc:
            if is_contention_errno(exc.errno):
                if nonblocking:
                    raise
                if deadline is not None and time.monotonic() >= deadline:
                    raise
                time.sleep(retry_seconds)
                continue
            raise


def acquire_descriptor_lock(
    descriptor: int,
    lock_path: Path | None = None,
    *,
    timeout_seconds: float | None = None,
    nonblocking: bool = False,
    offset: int = 0,
    retry_seconds: float = _DEFAULT_RETRY_SECONDS,
    os_module: object = os,
) -> str:
    """Acquire an exclusive advisory lock for ``descriptor`` and return the mechanism.

    On Windows, uses ``msvcrt.locking``. On POSIX, follows the configured
    :func:`lock_strategy` tier chain (default: ``flock`` -> ``lockf`` ->
    atomic ``O_CREAT | O_EXCL`` lease) whenever a kernel lock syscall fails
    with an NFS/filesystem unsupported-locking errno.
    """

    if type(offset) is not int or not 0 <= offset < 2**63:
        raise ValueError("lock byte offset must be a bounded nonnegative integer")

    if lock_path is None:
        with _REGISTRY_GUARD:
            lock_path = _BOUND_DESCRIPTOR_PATHS.get(descriptor)

    if getattr(os_module, "name", os.name) == "nt":
        _acquire_windows_lock(
            descriptor,
            offset=offset,
            timeout_seconds=timeout_seconds,
            nonblocking=nonblocking,
            retry_seconds=retry_seconds,
            os_module=os_module,
        )
        return "msvcrt"

    strategy = lock_strategy()
    if strategy == "flock":
        tiers: tuple[str, ...] = ("flock",)
    elif strategy == "lockf":
        tiers = ("lockf", "lease")
    elif strategy == "lease":
        tiers = ("lease",)
    else:
        tiers = ("flock", "lockf", "lease")

    last_unsupported: OSError | None = None
    for index, tier in enumerate(tiers):
        has_fallback = index < len(tiers) - 1
        if tier == "lease":
            _acquire_lease(
                descriptor,
                lock_path,
                timeout_seconds=timeout_seconds,
                nonblocking=nonblocking,
                retry_seconds=retry_seconds,
            )
            return "lease"
        try:
            _acquire_posix_kernel_lock(
                descriptor,
                mechanism=tier,
                offset=offset,
                timeout_seconds=timeout_seconds,
                nonblocking=nonblocking,
                retry_seconds=retry_seconds,
            )
            return tier
        except OSError as exc:
            if has_fallback and is_unsupported_lock_errno(exc.errno):
                if tier == "lockf" and lock_path is None:
                    raise
                last_unsupported = exc
                continue
            raise

    if last_unsupported is not None:
        raise last_unsupported
    raise OSError(errno.ENOLCK, "no portable locking mechanism succeeded")


def release_descriptor_lock(
    descriptor: int, *, offset: int = 0, os_module: object = os
) -> None:
    """Release the lock previously acquired for ``descriptor``."""

    if type(offset) is not int or not 0 <= offset < 2**63:
        raise ValueError("lock byte offset must be a bounded nonnegative integer")

    entry = _pop_lock(descriptor)
    if entry is not None:
        if entry.mechanism == "lease":
            _release_lease(entry)
            return
        if entry.mechanism == "msvcrt":
            import msvcrt

            os_module.lseek(descriptor, entry.offset, os_module.SEEK_SET)  # type: ignore[attr-defined]
            msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
            return
        import fcntl

        if entry.mechanism == "lockf":
            fcntl.lockf(descriptor, fcntl.LOCK_UN, 1, entry.offset, os.SEEK_SET)
        else:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
        return

    # Fallback for any untracked descriptor (defensive backward compatibility).
    if getattr(os_module, "name", os.name) == "nt":
        import msvcrt

        os_module.lseek(descriptor, offset, os_module.SEEK_SET)  # type: ignore[attr-defined]
        msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(descriptor, fcntl.LOCK_UN)


__all__ = [
    "LOCK_STRATEGY_ENV",
    "NFS_STALE_TTL_ENV",
    "acquire_descriptor_lock",
    "active_lock_mechanism",
    "is_contention_errno",
    "is_unsupported_lock_errno",
    "lease_lock_path",
    "lock_strategy",
    "nfs_stale_ttl_seconds",
    "release_descriptor_lock",
]
