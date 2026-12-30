"""Reviewed transactional relocation of retained implementation layouts (ADR 0057).

Plan operations are strictly read-only and bind physical ancestry, source
bytes/modes/link topology, project/conversion authority, current locks,
destination occupancy, and the proposed ownership partition. Application holds
the project lifecycle lock and open directory-descriptor reservations, writes
a bounded private recovery journal before the first mutation, uses exclusive
same-filesystem renames, rolls back only still-owned nodes and exact metadata
bytes on failure, and invalidates prior receipts/locks so fresh qualification
is always required.
"""

from __future__ import annotations

import base64
import ctypes
import errno
import hashlib
import json
import os
import stat
import sys
import tempfile
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from literate_ai._filesystem import (
    UnsafeFilesystemPathError,
    path_is_link_or_reparse,
    require_safe_directory,
    stat_is_link_or_reparse,
)
from literate_ai.adapters.conversion_authority import (
    FilesystemConversionAuthorityStore,
)
from literate_ai.adapters.harness_inventory import (
    HARNESS_PARITY_SCHEMA,
    HARNESS_WRAPPER_FILENAME,
    render_harness_wrapper,
)
from literate_ai.adapters.lifecycle_lock import (
    project_lifecycle_lock,
    project_lifecycle_lock_path,
)
from literate_ai.adapters.retained_layout import (
    RETAINED_LAYOUT_PATH,
    ResolvedRetainedLayout,
    RetainedLayoutDeclaration,
    RetainedLayoutError,
    RetainedLayoutSelection,
    read_retained_layout_declaration,
    resolve_structural_layout,
)
from literate_ai.contracts import (
    ContentIdentity,
    ProjectInitializationBaseline,
    ProjectInitializationBaselineFile,
    canonical_identity,
    canonical_json_bytes,
)
from literate_ai.projects import (
    ProjectConfigurationStore,
    discover_project,
)

RELOCATION_PLAN_SCHEMA = "literate-ai/retained-relocation-plan@1"
RELOCATION_RESULT_SCHEMA = "literate-ai/retained-relocation-result@1"
RELOCATION_RECOVERY_SCHEMA = "literate-ai/retained-relocation-recovery@1"

_MAX_RECOVERY_BYTES = 8 * 1024 * 1024
_LIFT_SHIFT_PATH = ".literate/legacy-lift-shift.json"
_INVENTORY_PATH = ".literate/harness-inventory.json"
_BASELINE_PATH = ".literate/legacy-harness-baseline.json"
_PARITY_PATH = ".literate/legacy-wrapper-parity.json"
_INIT_BASELINE_PATH = ".literate/initialization-baseline.json"
_SKIP_ROOT_NAMES = frozenset({".git", ".litai-locks", ".literate", "litai"})
_RENAME_NOREPLACE = 1  # Linux renameat2(2)
_RENAME_EXCL = 4  # macOS renamex_np(2)


class RetainedRelocationError(ValueError):
    """A retained implementation layout cannot be safely planned or applied."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        details: dict[str, Any] | None = None,
    ) -> None:
        self.code = code
        self.message = message
        self.details = dict(details) if details is not None else {}
        super().__init__(message)


def _fail(suffix: str, message: str, *, details: dict[str, Any] | None = None) -> None:
    raise RetainedRelocationError(f"relocate.{suffix}", message, details=details)


def _sha256_bytes(content: bytes) -> str:
    return "sha256:" + hashlib.sha256(content).hexdigest()


def _portable_alias(name: str) -> str:
    return unicodedata.normalize("NFC", name.casefold())


def _recovery_journal_path(root: Path) -> Path:
    return project_lifecycle_lock_path(root).with_name("relocation-recovery.json")


def _fsync_directory(directory: Path) -> None:
    if os.name == "nt":
        return
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_CLOEXEC", 0)
    fd = os.open(directory, flags)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _atomic_write_bytes(path: Path, content: bytes, *, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".litai-relocate-", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
            handle.flush()
            if os.name != "nt":
                os.fchmod(handle.fileno(), mode)
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
        _fsync_directory(path.parent)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _device_id(path: Path) -> int:
    return path.lstat().st_dev


def _resolve_libc():
    if os.name != "posix":
        return None
    try:
        return ctypes.CDLL(None, use_errno=True)
    except OSError:
        return None


def _exclusive_rename_available() -> bool:
    libc = _resolve_libc()
    if libc is None:
        return False
    if sys.platform.startswith("linux"):
        return hasattr(libc, "renameat2")
    if sys.platform == "darwin":
        return hasattr(libc, "renamex_np")
    return True


def _exclusive_rename(
    src_dir_fd: int,
    src_name: str,
    dst_dir_fd: int,
    dst_name: str,
    *,
    src_path: Path,
    dst_path: Path,
) -> None:
    """Atomically rename one node without replacing an existing destination."""
    if not _exclusive_rename_available():
        _fail(
            "exclusive_rename_unavailable",
            "host filesystem lacks an exclusive rename primitive",
        )
    libc = _resolve_libc()
    if (
        sys.platform.startswith("linux")
        and libc is not None
        and hasattr(libc, "renameat2")
    ):
        fn = libc.renameat2
        fn.argtypes = [
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_uint,
        ]
        fn.restype = ctypes.c_int
        ctypes.set_errno(0)
        rc = fn(
            src_dir_fd,
            os.fsencode(src_name),
            dst_dir_fd,
            os.fsencode(dst_name),
            _RENAME_NOREPLACE,
        )
        if rc == 0:
            return
        err = ctypes.get_errno()
        if err == errno.EEXIST:
            _fail(
                "destination_collision",
                f"destination already exists during move: {dst_path.name}",
            )
        if err == errno.EXDEV:
            _fail(
                "cross_device",
                "cross-device retained relocation is refused without mutation",
            )
        if err in (errno.ENOSYS, errno.EINVAL):
            _fail(
                "exclusive_rename_unavailable",
                "filesystem refused exclusive rename (RENAME_NOREPLACE)",
            )
        raise OSError(err, os.strerror(err), str(src_path), None, str(dst_path))
    if sys.platform == "darwin" and libc is not None and hasattr(libc, "renamex_np"):
        fn = libc.renamex_np
        fn.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
        fn.restype = ctypes.c_int
        ctypes.set_errno(0)
        rc = fn(os.fsencode(src_path), os.fsencode(dst_path), _RENAME_EXCL)
        if rc == 0:
            return
        err = ctypes.get_errno()
        if err == errno.EEXIST:
            _fail(
                "destination_collision",
                f"destination already exists during move: {dst_path.name}",
            )
        if err == errno.EXDEV:
            _fail(
                "cross_device",
                "cross-device retained relocation is refused without mutation",
            )
        raise OSError(err, os.strerror(err), str(src_path), None, str(dst_path))
    if os.path.lexists(dst_path):
        _fail(
            "destination_collision",
            f"destination already exists during move: {dst_path.name}",
        )
    try:
        os.rename(src_name, dst_name, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)
    except OSError as exc:
        if exc.errno == errno.EXDEV:
            _fail(
                "cross_device",
                "cross-device retained relocation is refused without mutation",
            )
        raise


def _directory_ancestry(directory: Path) -> list[dict[str, Any]]:
    require_safe_directory(directory)
    nodes: list[dict[str, Any]] = []
    for ancestor in (*reversed(directory.parents), directory):
        st = ancestor.lstat()
        if not stat.S_ISDIR(st.st_mode) or stat_is_link_or_reparse(st):
            _fail("ancestry_unsafe", f"directory ancestry is redirected: {ancestor}")
        nodes.append({"path": str(ancestor), "dev": st.st_dev, "ino": st.st_ino})
    return nodes


def _existing_ancestor(path: Path) -> Path:
    current = path
    while not os.path.lexists(current):
        parent = current.parent
        if parent == current:
            break
        current = parent
    return current


class _DirectoryReservations:
    """Open O_DIRECTORY|O_NOFOLLOW reservations verifying inode custody."""

    def __init__(self) -> None:
        self._fds: dict[Path, tuple[int, int, int]] = {}

    def reserve(self, directory: Path) -> int:
        resolved = Path(directory)
        if resolved in self._fds:
            return self._fds[resolved][0]
        require_safe_directory(resolved)
        flags = (
            os.O_RDONLY
            | getattr(os, "O_DIRECTORY", 0)
            | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_CLOEXEC", 0)
        )
        fd = os.open(resolved, flags)
        try:
            st = os.fstat(fd)
            path_st = resolved.lstat()
            if (st.st_dev, st.st_ino) != (path_st.st_dev, path_st.st_ino):
                _fail(
                    "ancestry_changed",
                    f"directory changed during reservation: {resolved}",
                )
        except BaseException:
            os.close(fd)
            raise
        self._fds[resolved] = (fd, st.st_dev, st.st_ino)
        return fd

    def verify_all(self) -> None:
        for directory, (fd, expected_dev, expected_ino) in self._fds.items():
            fd_st = os.fstat(fd)
            path_st = directory.lstat()
            if (
                (fd_st.st_dev, fd_st.st_ino) != (expected_dev, expected_ino)
                or (path_st.st_dev, path_st.st_ino) != (expected_dev, expected_ino)
                or stat_is_link_or_reparse(path_st)
            ):
                _fail(
                    "ancestry_changed",
                    f"reserved directory changed during relocation: {directory}",
                )

    def close(self) -> None:
        for fd, _dev, _ino in self._fds.values():
            try:
                os.close(fd)
            except OSError:
                pass
        self._fds.clear()

    def __enter__(self) -> _DirectoryReservations:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


def _nested_independent_projects(root: Path) -> tuple[str, ...]:
    """Identify subdirectories with their own independent project manifests."""
    nested: list[str] = []
    for current_dir, dirnames, filenames in os.walk(
        root, topdown=True, followlinks=False
    ):
        current = Path(current_dir)
        if current == root:
            dirnames[:] = sorted(
                d
                for d in dirnames
                if d not in _SKIP_ROOT_NAMES
                and not path_is_link_or_reparse(current / d)
            )
            continue
        rel = current.relative_to(root).as_posix()
        has_manifest = "literate.project.json" in filenames or (
            (current / "litai" / "literate.project.json").is_file()
            and not path_is_link_or_reparse(current / "litai")
        )
        if has_manifest:
            nested.append(rel)
            dirnames[:] = []
            continue
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d != ".git" and not path_is_link_or_reparse(current / d)
        )
    return tuple(sorted(nested))


def _is_under_any(
    relative: str, prefixes: set[str] | frozenset[str] | tuple[str, ...]
) -> bool:
    return any(
        relative == prefix or relative.startswith(prefix + "/") for prefix in prefixes
    )


def _has_ancestor_of_any(
    relative: str, targets: set[str] | frozenset[str] | tuple[str, ...]
) -> bool:
    prefix = relative + "/"
    return any(item.startswith(prefix) for item in targets)


def _check_portable_collision(parent: Path, name: str) -> str | None:
    """Return an existing entry name colliding with or portably aliasing *name*."""
    if not parent.is_dir():
        return None
    alias = _portable_alias(name)
    with os.scandir(parent) as entries:
        for entry in entries:
            if _portable_alias(entry.name) == alias:
                return entry.name
    return None


def _check_new_path_occupancy(root: Path, relative: str) -> dict[str, Any]:
    """Check whether *relative* (or any portable alias) already occupies *root*."""
    parts = PurePosixPath(relative).parts
    current = root
    occupancy: list[dict[str, Any]] = []
    for index, part in enumerate(parts):
        if not current.is_dir():
            break
        existing = _check_portable_collision(current, part)
        if existing is None:
            occupancy.append(
                {
                    "parent": current.relative_to(root).as_posix()
                    if current != root
                    else ".",
                    "name": part,
                    "state": "absent",
                }
            )
            break
        if index == len(parts) - 1:
            _fail(
                "destination_collision",
                f"destination path is occupied or aliased: {relative} ({existing})",
            )
        if existing != part:
            _fail(
                "destination_collision",
                f"destination ancestor aliases existing entry: {existing} vs {part}",
            )
        candidate = current / part
        if path_is_link_or_reparse(candidate) or not candidate.is_dir():
            rel_cand = candidate.relative_to(root).as_posix()
            _fail(
                "destination_collision",
                f"destination ancestor is not a direct directory: {rel_cand}",
            )
        occupancy.append(
            {
                "parent": current.relative_to(root).as_posix()
                if current != root
                else ".",
                "name": part,
                "state": "existing-dir",
            }
        )
        current = candidate
    return {"target": relative, "checks": occupancy}


def _normalize_relative_symlink(
    link_rel_within_impl: str, raw_target: str
) -> str | None:
    """Resolve *raw_target* lexically relative to *link_rel_within_impl*.

    Returns the normalized POSIX path relative to the implementation root, or
    ``None`` if *raw_target* is absolute or escapes above the implementation root.
    """
    if (
        not raw_target
        or os.path.isabs(raw_target)
        or raw_target.startswith("/")
        or "\\" in raw_target
    ):
        return None
    base_parts = list(PurePosixPath(link_rel_within_impl).parent.parts)
    if base_parts == ["."]:
        base_parts = []
    stack = list(base_parts)
    for part in PurePosixPath(raw_target).parts:
        if part in ("", "."):
            continue
        if part == "..":
            if not stack:
                return None
            stack.pop()
        else:
            stack.append(part)
    return "/".join(stack)


@dataclass(frozen=True)
class _PlannedMove:
    source_rel: str
    dest_rel: str
    kind: str
    dev: int
    ino: int
    mode: int
    sha256: str | None = None
    link_target: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "from": self.source_rel,
            "to": self.dest_rel,
            "kind": self.kind,
            "dev": self.dev,
            "ino": self.ino,
            "mode": self.mode,
            "sha256": self.sha256,
            "link_target": self.link_target,
        }


def _collect_move_units_from_root(
    root: Path,
    *,
    target_impl: str,
    framework_owned: frozenset[str],
    nested_projects: tuple[str, ...],
    current_wrapper: str | None = None,
) -> tuple[list[_PlannedMove], set[str]]:
    """Compute minimal move units for moving retained source out of repository root."""
    moves: list[_PlannedMove] = []
    non_retained_paths = set(framework_owned) | set(nested_projects)
    if current_wrapper is not None:
        non_retained_paths.add(current_wrapper)
    target_ancestors: set[str] = set()
    parts = PurePosixPath(target_impl).parts
    for i in range(1, len(parts) + 1):
        target_ancestors.add("/".join(parts[:i]))

    def walk_dir(directory: Path) -> None:
        with os.scandir(directory) as entries:
            children = sorted(entries, key=lambda e: e.name)
        for entry in children:
            child = Path(entry.path)
            rel = child.relative_to(root).as_posix()
            if directory == root and entry.name in _SKIP_ROOT_NAMES:
                continue
            if (
                rel in framework_owned
                or _is_under_any(rel, nested_projects)
                or (
                    current_wrapper is not None
                    and (
                        rel == current_wrapper or rel.startswith(current_wrapper + "/")
                    )
                )
            ):
                continue
            st = child.lstat()
            if stat_is_link_or_reparse(st):
                if rel in target_ancestors:
                    _fail(
                        "destination_collision",
                        f"destination path aliases retained symlink: {rel}",
                    )
                moves.append(
                    _PlannedMove(
                        source_rel=rel,
                        dest_rel=f"{target_impl}/{rel}",
                        kind="symlink",
                        dev=st.st_dev,
                        ino=st.st_ino,
                        mode=stat.S_IMODE(st.st_mode),
                        link_target=os.readlink(child),
                    )
                )
                continue
            if stat.S_ISDIR(st.st_mode):
                is_shared = _has_ancestor_of_any(rel, non_retained_paths) or (
                    rel in target_ancestors
                )
                if is_shared:
                    walk_dir(child)
                else:
                    moves.append(
                        _PlannedMove(
                            source_rel=rel,
                            dest_rel=f"{target_impl}/{rel}",
                            kind="dir",
                            dev=st.st_dev,
                            ino=st.st_ino,
                            mode=stat.S_IMODE(st.st_mode),
                        )
                    )
                continue
            if stat.S_ISREG(st.st_mode):
                if rel in target_ancestors:
                    _fail(
                        "destination_collision",
                        f"destination path aliases retained file: {rel}",
                    )
                content = child.read_bytes()
                moves.append(
                    _PlannedMove(
                        source_rel=rel,
                        dest_rel=f"{target_impl}/{rel}",
                        kind="file",
                        dev=st.st_dev,
                        ino=st.st_ino,
                        mode=stat.S_IMODE(st.st_mode),
                        sha256=_sha256_bytes(content),
                    )
                )
                continue
            _fail(
                "unsupported_file_type",
                f"retained partition contains unsupported file type: {rel}",
            )

    walk_dir(root)
    return moves, non_retained_paths


def _collect_move_units_to_root(
    root: Path,
    *,
    current_impl: str,
    target_wrapper: str,
    framework_owned: frozenset[str],
) -> tuple[list[_PlannedMove], list[dict[str, Any]]]:
    """Compute collision-free move units for moving a subdirectory to root."""
    impl_root = root.joinpath(*PurePosixPath(current_impl).parts)
    moves: list[_PlannedMove] = []
    occupancy_checks: list[dict[str, Any]] = []
    forbidden_root_aliases = {
        _portable_alias(name)
        for name in (
            ".git",
            ".literate",
            ".litai-locks",
            "litai",
            "literate.project.json",
            HARNESS_WRAPPER_FILENAME,
        )
    }

    def walk_merge(src_dir: Path, dst_dir: Path) -> None:
        with os.scandir(src_dir) as entries:
            children = sorted(entries, key=lambda e: e.name)
        for entry in children:
            src_child = Path(entry.path)
            src_rel = src_child.relative_to(root).as_posix()
            dst_child = dst_dir / entry.name
            dst_rel = dst_child.relative_to(root).as_posix()
            if (
                dst_dir == root
                and _portable_alias(entry.name) in forbidden_root_aliases
            ):
                _fail(
                    "destination_collision",
                    f"retained entry collides with reserved root: {entry.name}",
                )
            if (
                dst_rel == target_wrapper
                or dst_rel.startswith(target_wrapper + "/")
                or dst_rel in framework_owned
            ):
                _fail(
                    "destination_collision",
                    f"retained entry collides with framework coordinate: {dst_rel}",
                )
            existing = _check_portable_collision(dst_dir, entry.name)
            st = src_child.lstat()
            if existing is not None:
                if existing != entry.name:
                    _fail(
                        "destination_collision",
                        f"retained entry aliases root entry: {dst_rel} vs {existing}",
                    )
                dst_st = dst_child.lstat()
                if (
                    stat.S_ISDIR(st.st_mode)
                    and not stat_is_link_or_reparse(st)
                    and stat.S_ISDIR(dst_st.st_mode)
                    and not stat_is_link_or_reparse(dst_st)
                ):
                    occupancy_checks.append(
                        {"target": dst_rel, "state": "shared-ancestor-dir"}
                    )
                    walk_merge(src_child, dst_child)
                    continue
                _fail(
                    "destination_collision",
                    f"destination at repository root is already occupied: {dst_rel}",
                )
            occupancy_checks.append({"target": dst_rel, "state": "absent"})
            if stat_is_link_or_reparse(st):
                moves.append(
                    _PlannedMove(
                        source_rel=src_rel,
                        dest_rel=dst_rel,
                        kind="symlink",
                        dev=st.st_dev,
                        ino=st.st_ino,
                        mode=stat.S_IMODE(st.st_mode),
                        link_target=os.readlink(src_child),
                    )
                )
            elif stat.S_ISDIR(st.st_mode):
                moves.append(
                    _PlannedMove(
                        source_rel=src_rel,
                        dest_rel=dst_rel,
                        kind="dir",
                        dev=st.st_dev,
                        ino=st.st_ino,
                        mode=stat.S_IMODE(st.st_mode),
                    )
                )
            elif stat.S_ISREG(st.st_mode):
                moves.append(
                    _PlannedMove(
                        source_rel=src_rel,
                        dest_rel=dst_rel,
                        kind="file",
                        dev=st.st_dev,
                        ino=st.st_ino,
                        mode=stat.S_IMODE(st.st_mode),
                        sha256=_sha256_bytes(src_child.read_bytes()),
                    )
                )
            else:
                _fail(
                    "unsupported_file_type",
                    f"retained partition contains unsupported file type: {src_rel}",
                )

    walk_merge(impl_root, root)
    return moves, occupancy_checks


def _inspect_retained_topology(
    root: Path,
    *,
    impl_root: Path,
    move_units: list[_PlannedMove],
    expected_dev: int,
    forbidden_symlink_targets: set[str],
    nested_projects: tuple[str, ...],
) -> list[dict[str, Any]]:
    """Inspect retained nodes; refuse escaping links or split hardlinks."""
    nodes: list[dict[str, Any]] = []
    hardlink_counts: dict[tuple[int, int], int] = {}
    hardlink_expected: dict[tuple[int, int], tuple[int, str]] = {}
    symlinks_to_check: list[tuple[str, str]] = []

    def inspect_node(path: Path) -> None:
        st = path.lstat()
        if st.st_dev != expected_dev:
            rel_path = path.relative_to(root).as_posix()
            _fail(
                "cross_device",
                f"retained source spans multiple filesystems: {rel_path}",
            )
        rel_impl = path.relative_to(impl_root).as_posix()
        if stat_is_link_or_reparse(st):
            raw_target = os.readlink(path)
            symlinks_to_check.append((rel_impl, raw_target))
            nodes.append(
                {
                    "path": rel_impl,
                    "kind": "symlink",
                    "mode": stat.S_IMODE(st.st_mode),
                    "link_target": raw_target,
                    "dev": st.st_dev,
                    "ino": st.st_ino,
                }
            )
            return
        if stat.S_ISDIR(st.st_mode):
            nodes.append(
                {
                    "path": rel_impl,
                    "kind": "dir",
                    "mode": stat.S_IMODE(st.st_mode),
                    "dev": st.st_dev,
                    "ino": st.st_ino,
                }
            )
            with os.scandir(path) as entries:
                for entry in sorted(entries, key=lambda e: e.name):
                    inspect_node(Path(entry.path))
            return
        if stat.S_ISREG(st.st_mode):
            content = path.read_bytes()
            after = path.lstat()
            if (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_mode) != (
                after.st_dev,
                after.st_ino,
                after.st_size,
                after.st_mtime_ns,
                after.st_mode,
            ):
                _fail(
                    "source_changed",
                    f"retained file changed while planning: {rel_impl}",
                )
            inode_key = (st.st_dev, st.st_ino)
            hardlink_counts[inode_key] = hardlink_counts.get(inode_key, 0) + 1
            hardlink_expected.setdefault(inode_key, (st.st_nlink, rel_impl))
            nodes.append(
                {
                    "path": rel_impl,
                    "kind": "file",
                    "mode": stat.S_IMODE(st.st_mode),
                    "size": st.st_size,
                    "sha256": _sha256_bytes(content),
                    "dev": st.st_dev,
                    "ino": st.st_ino,
                    "nlink": st.st_nlink,
                }
            )
            return
        _fail(
            "unsupported_file_type",
            f"retained partition contains unsupported file type: {rel_impl}",
        )

    for unit in move_units:
        inspect_node(root.joinpath(*PurePosixPath(unit.source_rel).parts))

    for inode_key, observed in hardlink_counts.items():
        expected_nlink, sample_path = hardlink_expected[inode_key]
        if observed < expected_nlink:
            _fail(
                "cross_boundary_hardlink",
                f"hardlink group crosses proposed ownership boundary: {sample_path} "
                f"(observed {observed} of {expected_nlink} links inside partition)",
            )

    for rel_impl, raw_target in symlinks_to_check:
        normalized = _normalize_relative_symlink(rel_impl, raw_target)
        if normalized is None:
            _fail(
                "escaping_symlink",
                f"symlink escapes ownership boundary: {rel_impl} -> {raw_target}",
            )
        if normalized and (
            normalized in forbidden_symlink_targets
            or _is_under_any(normalized, _SKIP_ROOT_NAMES)
            or _is_under_any(normalized, nested_projects)
        ):
            _fail(
                "escaping_symlink",
                f"symlink crosses ownership boundary into non-retained path: "
                f"{rel_impl} -> {raw_target}",
            )

    nodes.sort(key=lambda item: item["path"])
    return nodes


def _collect_framework_files_for_root(
    root: Path,
    *,
    current_wrapper: str,
    target_wrapper: str,
    current_impl: str,
    baseline: ProjectInitializationBaseline,
    removed_paths: set[str],
    created_paths: set[str],
    nested_projects: tuple[str, ...] = (),
) -> list[str]:
    """Build the complete sorted framework-owned path list for root placement."""
    owned: set[str] = set()
    for item in baseline.files:
        path = item.path
        if path in removed_paths:
            continue
        if target_wrapper != current_wrapper and path.startswith(current_wrapper + "/"):
            path = target_wrapper + path[len(current_wrapper) :]
        owned.add(path)
    # Include all existing files under .literate/ and all top-level/wrapper files
    # owned by the framework (including newly written retained-layout.json).
    literate_dir = ProjectConfigurationStore.context(root).framework_path(".literate")
    if literate_dir.is_dir():
        for entry in literate_dir.rglob("*"):
            if entry.is_file() and not path_is_link_or_reparse(entry):
                rel = entry.relative_to(root).as_posix()
                if rel not in removed_paths:
                    owned.add(rel)
    # Also include existing non-implementation framework files currently on disk
    # outside current_impl (e.g. verification/current.json, .gitkeep, wrapper files),
    # while never claiming nested independent projects as parent framework files.
    for entry in root.rglob("*"):
        if path_is_link_or_reparse(entry) or not entry.is_file():
            continue
        rel = entry.relative_to(root).as_posix()
        if rel.startswith((".git/", ".litai-locks/", "litai/.litai-locks/")):
            continue
        if _is_under_any(rel, nested_projects):
            continue
        if current_impl != "." and (
            rel == current_impl or rel.startswith(current_impl + "/")
        ):
            continue
        if rel in removed_paths:
            continue
        if target_wrapper != current_wrapper and rel.startswith(current_wrapper + "/"):
            rel = target_wrapper + rel[len(current_wrapper) :]
        owned.add(rel)
    owned.update(created_paths)
    owned.difference_update(removed_paths)
    return sorted(owned)


def _current_wrapper_files(
    root: Path, current_wrapper: str, *, current_impl: str
) -> tuple[list[Path], list[Path]]:
    """Separate wrapper authored files from derived lock/audit files."""
    wrapper_root = root.joinpath(*PurePosixPath(current_wrapper).parts)
    authored: list[Path] = []
    locks: list[Path] = []
    for entry in sorted(wrapper_root.iterdir(), key=lambda p: p.name):
        rel = entry.relative_to(root).as_posix()
        if rel == current_impl:
            continue
        if path_is_link_or_reparse(entry):
            _fail("wrapper_unsafe", f"wrapper contains symlink: {rel}")
        if (
            entry.name == "component.lock.json"
            or (
                entry.name.startswith("component.resolution-audit.")
                and entry.name.endswith(".json")
            )
            or (
                entry.name.startswith(".component.")
                and entry.name.endswith(".write.lock")
            )
        ):
            locks.append(entry)
        elif entry.is_file():
            authored.append(entry)
        else:
            _fail(
                "wrapper_unsafe",
                f"wrapper contains non-file entry outside implementation: {rel}",
            )
    return authored, locks


def _read_json_file(path: Path, label: str) -> tuple[dict[str, Any], bytes]:
    if path_is_link_or_reparse(path) or not path.is_file():
        _fail("metadata_missing", f"required {label} is missing or redirected")
    raw = path.read_bytes()
    try:
        parsed = json.loads(raw)
    except (UnicodeError, json.JSONDecodeError) as exc:
        _fail("metadata_invalid", f"{label} is not valid JSON")
        raise AssertionError from exc
    if not isinstance(parsed, dict):
        _fail("metadata_invalid", f"{label} must be one JSON object")
    return parsed, raw


def _legacy_layout_identity(
    layout: ResolvedRetainedLayout, lift_shift: dict[str, Any]
) -> str:
    return canonical_identity(
        {
            "schema": "literate-ai/legacy-retained-layout@1",
            "wrapper_component": layout.wrapper_component,
            "implementation_directory": layout.implementation_directory,
            "lift_shift_identity": canonical_identity(lift_shift).uri,
        }
    ).uri


def _require_no_pending_recovery(root: Path) -> None:
    journal_path = _recovery_journal_path(root)
    if os.path.lexists(journal_path):
        _fail(
            "recovery_required",
            "crash-retained relocation reservation exists; run "
            "'litai project relocate-implementation --recover --acknowledge "
            "--allow-host-execution' before planning or applying another relocation",
            details={"recovery_journal": str(journal_path)},
        )


def _plan_internal(
    selected: Path,
    *,
    implementation_directory: str | None = None,
    wrapper_component: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build the public read-only plan AND internal transaction blueprint."""
    project = discover_project(Path(selected))
    if project is None:
        _fail("project_missing", f"no canonical project found at {selected}")
    root = project.root
    try:
        require_safe_directory(root)
    except (OSError, UnsafeFilesystemPathError) as exc:
        _fail("ancestry_unsafe", f"project root ancestry is unsafe: {exc}")
    _require_no_pending_recovery(root)

    fw_prefix = "litai/" if project.context.framework_root != root else ""

    def _fw(rel: str) -> str:
        return (
            f"{fw_prefix}{rel}" if fw_prefix and not rel.startswith(fw_prefix) else rel
        )

    lift_shift_path = project.context.framework_path(_LIFT_SHIFT_PATH)
    inventory_path = project.context.framework_path(_INVENTORY_PATH)
    baseline_path = project.context.framework_path(_BASELINE_PATH)
    parity_path = project.context.framework_path(_PARITY_PATH)
    init_baseline_path = project.context.framework_path(_INIT_BASELINE_PATH)
    wrapper_mk_path = project.context.framework_path(HARNESS_WRAPPER_FILENAME)
    manifest_path = ProjectConfigurationStore.manifest_path(root)

    lift_shift, lift_shift_raw = _read_json_file(
        lift_shift_path, "lift-and-shift record"
    )
    inventory, _inventory_raw = _read_json_file(inventory_path, "harness inventory")
    baseline_doc, baseline_raw = _read_json_file(baseline_path, "harness baseline")
    parity_doc, parity_raw = _read_json_file(parity_path, "wrapper parity")
    init_baseline_dict, init_baseline_raw = _read_json_file(
        init_baseline_path, "initialization baseline"
    )
    init_baseline = ProjectInitializationBaseline.from_dict(init_baseline_dict)
    if path_is_link_or_reparse(wrapper_mk_path) or not wrapper_mk_path.is_file():
        _fail("metadata_missing", "retained harness wrapper Makefile is unavailable")
    wrapper_mk_raw = wrapper_mk_path.read_bytes()
    manifest_raw = manifest_path.read_bytes()

    conversion = FilesystemConversionAuthorityStore(root).load_optional()
    if (
        conversion is not None
        and conversion.project_id != project.definition.project_id
    ):
        _fail("conversion_mismatch", "conversion authority identifies another project")

    try:
        current_declaration = read_retained_layout_declaration(root)
        current_layout = resolve_structural_layout(root, lift_shift)
    except RetainedLayoutError as exc:
        _fail("layout_invalid", str(exc))

    current_impl = current_layout.implementation_directory
    current_wrapper = current_layout.wrapper_component
    target_impl = (
        current_impl if implementation_directory is None else implementation_directory
    )
    target_wrapper = (
        current_wrapper
        if wrapper_component is None
        else (
            f"{fw_prefix}{wrapper_component}"
            if fw_prefix
            and not wrapper_component.startswith(fw_prefix)
            and wrapper_component.startswith("components/")
            else wrapper_component
        )
    )
    try:
        selected_target = RetainedLayoutSelection.from_values(
            target_wrapper, target_impl
        )
    except RetainedLayoutError as exc:
        _fail("selection_invalid", str(exc))

    target_wrapper = selected_target.wrapper_component
    target_impl = selected_target.implementation_directory

    wrapper_parent = Path(target_wrapper).parent.as_posix()
    if wrapper_parent not in project.definition.component_roots:
        _fail(
            "selection_invalid",
            f"wrapper Component {target_wrapper!r} is outside declared component_roots",
        )

    changes_required = not (
        target_impl == current_impl
        and target_wrapper == current_wrapper
        and current_declaration is not None
    )

    # Check filesystem and physical ancestry before planning moves.
    root_dev = _device_id(root)
    if _device_id(current_layout.implementation_root) != root_dev:
        _fail(
            "cross_device",
            "current implementation is on a different filesystem from project root",
        )
    if _device_id(current_layout.wrapper_root) != root_dev:
        _fail(
            "cross_device",
            "current wrapper Component is on a different filesystem from project root",
        )
    if not _exclusive_rename_available():
        _fail(
            "exclusive_rename_unavailable",
            "host filesystem lacks an exclusive rename primitive",
        )

    ancestry: dict[str, Any] = {
        "project_root": _directory_ancestry(root),
        "current_wrapper": _directory_ancestry(current_layout.wrapper_root),
        "current_implementation": _directory_ancestry(
            current_layout.implementation_root
        ),
    }

    if target_impl != ".":
        target_impl_path = root.joinpath(*PurePosixPath(target_impl).parts)
        existing_dst_ancestor = _existing_ancestor(target_impl_path)
        if _device_id(existing_dst_ancestor) != root_dev:
            _fail(
                "cross_device",
                "target implementation destination resides on a different filesystem",
            )
        ancestry["target_implementation_ancestor"] = _directory_ancestry(
            existing_dst_ancestor
        )

    if target_wrapper != current_wrapper:
        target_wrapper_path = root.joinpath(*PurePosixPath(target_wrapper).parts)
        existing_wrapper_ancestor = _existing_ancestor(target_wrapper_path)
        if _device_id(existing_wrapper_ancestor) != root_dev:
            _fail(
                "cross_device",
                "target wrapper Component resides on a different filesystem",
            )
        ancestry["target_wrapper_ancestor"] = _directory_ancestry(
            existing_wrapper_ancestor
        )

    nested_projects = _nested_independent_projects(root)
    wrapper_authored_files, wrapper_lock_files = _current_wrapper_files(
        root, current_wrapper, current_impl=current_impl
    )
    current_locks = {
        path.relative_to(root).as_posix(): _sha256_bytes(path.read_bytes())
        for path in wrapper_lock_files
    }

    destination_occupancy: list[dict[str, Any]] = []
    source_moves: list[_PlannedMove] = []
    wrapper_moves: list[_PlannedMove] = []
    forbidden_symlink_targets: set[str] = set()

    if target_wrapper != current_wrapper:
        destination_occupancy.append(_check_new_path_occupancy(root, target_wrapper))
        for authored in wrapper_authored_files:
            st = authored.lstat()
            if st.st_nlink > 1:
                authored_rel = authored.relative_to(root).as_posix()
                _fail(
                    "cross_boundary_hardlink",
                    f"wrapper file has external hardlinks: {authored_rel}",
                )
            src_rel = authored.relative_to(root).as_posix()
            dst_rel = f"{target_wrapper}/{authored.name}"
            wrapper_moves.append(
                _PlannedMove(
                    source_rel=src_rel,
                    dest_rel=dst_rel,
                    kind="file",
                    dev=st.st_dev,
                    ino=st.st_ino,
                    mode=stat.S_IMODE(st.st_mode),
                    sha256=_sha256_bytes(authored.read_bytes()),
                )
            )

    if target_impl != current_impl:
        if current_impl == ".":
            # Moving OUT of repository root into a subdirectory.
            destination_occupancy.append(_check_new_path_occupancy(root, target_impl))
            excluded = current_layout.effective_excluded_files(project)
            source_moves, forbidden_symlink_targets = _collect_move_units_from_root(
                root,
                target_impl=target_impl,
                framework_owned=excluded,
                nested_projects=nested_projects,
                current_wrapper=current_wrapper,
            )
        elif target_impl == ".":
            # Moving FROM a subdirectory INTO repository root.
            excluded = current_layout.effective_excluded_files(project)
            source_moves, root_checks = _collect_move_units_to_root(
                root,
                current_impl=current_impl,
                target_wrapper=target_wrapper,
                framework_owned=excluded,
            )
            destination_occupancy.extend(root_checks)
        else:
            # Moving FROM a subdirectory TO another subdirectory.
            cur_parts = PurePosixPath(current_impl).parts
            tgt_parts = PurePosixPath(target_impl).parts
            if (
                cur_parts[: len(tgt_parts)] == tgt_parts
                or tgt_parts[: len(cur_parts)] == cur_parts
            ):
                _fail(
                    "overlapping_destination",
                    f"source {current_impl!r} and destination {target_impl!r} overlap",
                )
            destination_occupancy.append(_check_new_path_occupancy(root, target_impl))
            st = current_layout.implementation_root.lstat()
            source_moves.append(
                _PlannedMove(
                    source_rel=current_impl,
                    dest_rel=target_impl,
                    kind="dir",
                    dev=st.st_dev,
                    ino=st.st_ino,
                    mode=stat.S_IMODE(st.st_mode),
                )
            )

    # Always inspect retained source topology (binds bytes, modes, symlinks, hardlinks).
    if source_moves:
        topology = _inspect_retained_topology(
            root,
            impl_root=current_layout.implementation_root,
            move_units=source_moves,
            expected_dev=root_dev,
            forbidden_symlink_targets=forbidden_symlink_targets,
            nested_projects=nested_projects,
        )
    else:
        # Wrapper-only move or no-op: inspect current implementation read-only.
        if current_impl == ".":
            excluded = current_layout.effective_excluded_files(project)
            probe_moves, probe_forbidden = _collect_move_units_from_root(
                root,
                target_impl="_probe",
                framework_owned=excluded,
                nested_projects=nested_projects,
                current_wrapper=current_wrapper,
            )
            topology = _inspect_retained_topology(
                root,
                impl_root=root,
                move_units=probe_moves,
                expected_dev=root_dev,
                forbidden_symlink_targets=probe_forbidden,
                nested_projects=nested_projects,
            )
        else:
            st = current_layout.implementation_root.lstat()
            topology = _inspect_retained_topology(
                root,
                impl_root=current_layout.implementation_root,
                move_units=[
                    _PlannedMove(
                        source_rel=current_impl,
                        dest_rel=current_impl,
                        kind="dir",
                        dev=st.st_dev,
                        ino=st.st_ino,
                        mode=stat.S_IMODE(st.st_mode),
                    )
                ],
                expected_dev=root_dev,
                forbidden_symlink_targets=set(),
                nested_projects=nested_projects,
            )

    previous_layout_identity = (
        current_declaration.identity
        if current_declaration is not None
        else _legacy_layout_identity(current_layout, lift_shift)
    )

    removed_lock_paths = {
        path.relative_to(root).as_posix() for path in wrapper_lock_files
    }
    created_metadata_paths: set[str] = set()
    layout_path = project.context.framework_path(RETAINED_LAYOUT_PATH)
    if not layout_path.exists():
        created_metadata_paths.add(_fw(RETAINED_LAYOUT_PATH))

    if target_impl == ".":
        proposed_framework_owned = _collect_framework_files_for_root(
            root,
            current_wrapper=current_wrapper,
            target_wrapper=target_wrapper,
            current_impl=current_impl,
            baseline=init_baseline,
            removed_paths=removed_lock_paths,
            created_paths=created_metadata_paths,
            nested_projects=nested_projects,
        )
    else:
        proposed_framework_owned = []

    proposed_declaration = RetainedLayoutDeclaration(
        wrapper_component=target_wrapper,
        implementation_directory=target_impl,
        framework_owned_paths=tuple(proposed_framework_owned),
        previous_layout_identity=previous_layout_identity,
    )

    # Build proposed updated metadata payloads deterministically.
    # Note: plan_identity is computed BEFORE embedding relocation_plan_identity
    # into lift_shift/baseline/parity so there is no circularity.
    affected_files = sorted(
        {
            _fw(RETAINED_LAYOUT_PATH),
            _fw(_LIFT_SHIFT_PATH),
            _fw(_BASELINE_PATH),
            _fw(_PARITY_PATH),
            _fw(HARNESS_WRAPPER_FILENAME),
            _fw(_INIT_BASELINE_PATH),
            *removed_lock_paths,
            *(m.source_rel for m in wrapper_moves),
            *(m.dest_rel for m in wrapper_moves),
        }
    )

    plan: dict[str, Any] = {
        "schema": RELOCATION_PLAN_SCHEMA,
        "project_root": str(root),
        "project_id": project.definition.project_id,
        "project_manifest_identity": _sha256_bytes(manifest_raw),
        "conversion_authority_identity": (
            conversion.identity.uri if conversion is not None else None
        ),
        "current_layout": {
            "wrapper_component": current_wrapper,
            "implementation_directory": current_impl,
            "layout_identity": (
                current_declaration.identity
                if current_declaration is not None
                else previous_layout_identity
            ),
            "declared": current_declaration is not None,
        },
        "target_layout": {
            "wrapper_component": target_wrapper,
            "implementation_directory": target_impl,
            "layout_identity": proposed_declaration.identity,
            "previous_layout_identity": previous_layout_identity,
        },
        "physical_ancestry": ancestry,
        "source_topology": topology,
        "source_moves": [m.to_dict() for m in source_moves],
        "wrapper_moves": [m.to_dict() for m in wrapper_moves],
        "current_component_locks": current_locks,
        "affected_files": affected_files,
        "destination_occupancy": destination_occupancy,
        "proposed_ownership_partition": {
            "framework_owned_paths": proposed_framework_owned,
            "nested_independent_projects": list(nested_projects),
            "retained_node_count": len(topology),
        },
        "changes_required": changes_required,
        "requalification_required": True,
        "writes": False,
    }
    plan_identity = canonical_identity(plan).uri
    plan["plan_identity"] = plan_identity

    # Construct exact metadata before/after bytes for transactional publication.
    new_layout_bytes = canonical_json_bytes(proposed_declaration.to_dict()) + b"\n"
    new_lift_shift = {
        "schema": "literate-ai/legacy-lift-shift@1",
        "state": "relocated-unqualified",
        "implementation_directory": target_impl,
        "wrapper_component": target_wrapper,
        "layout_identity": proposed_declaration.identity,
        "previous_layout_identity": previous_layout_identity,
        "relocation_plan_identity": plan_identity,
        "prior_lift_shift_identity": canonical_identity(lift_shift).uri,
        "requalification_required": True,
        **(
            {"adr": lift_shift["adr"]} if isinstance(lift_shift.get("adr"), str) else {}
        ),
        **(
            {"phase_11_parity_identity": lift_shift["phase_11_parity_identity"]}
            if isinstance(lift_shift.get("phase_11_parity_identity"), str)
            else {}
        ),
    }
    new_lift_shift_bytes = canonical_json_bytes(new_lift_shift) + b"\n"
    new_baseline = {
        "schema": baseline_doc.get("schema", "literate-ai/legacy-harness-baseline@2"),
        "state": "invalidated",
        "invalidated_by_relocation": plan_identity,
        "prior_baseline_identity": canonical_identity(baseline_doc).uri,
        "phases": [],
    }
    new_baseline_bytes = canonical_json_bytes(new_baseline) + b"\n"
    new_parity = {
        "schema": HARNESS_PARITY_SCHEMA,
        "state": "invalidated",
        "invalidated_by_relocation": plan_identity,
        "prior_parity_identity": canonical_identity(parity_doc).uri,
        "phases": [],
    }
    new_parity_bytes = canonical_json_bytes(new_parity) + b"\n"
    new_wrapper_mk_bytes = render_harness_wrapper(
        inventory, legacy_directory=target_impl
    ).encode("utf-8")

    # Update initialization baseline: remap moved wrapper files and drop invalidated
    # wrapper lock/audit files so root ownership stays exact and consistent.
    updated_baseline_files: list[ProjectInitializationBaselineFile] = []
    for entry in init_baseline.files:
        if entry.path in removed_lock_paths:
            continue
        new_path = entry.path
        if target_wrapper != current_wrapper and entry.path.startswith(
            current_wrapper + "/"
        ):
            new_path = target_wrapper + entry.path[len(current_wrapper) :]
        updated_baseline_files.append(
            ProjectInitializationBaselineFile(
                path=new_path,
                size=entry.size,
                identity=entry.identity,
            )
        )
    updated_baseline_files.sort(key=lambda item: item.path)
    updated_init_baseline = ProjectInitializationBaseline(
        origin_identity=init_baseline.origin_identity,
        template_protocol=init_baseline.template_protocol,
        files=tuple(updated_baseline_files),
        profile=init_baseline.profile,
    )
    new_init_baseline_bytes = (
        canonical_json_bytes(updated_init_baseline.to_dict()) + b"\n"
    )

    metadata_updates: list[dict[str, Any]] = []

    def add_update(
        rel_path: str, before_bytes: bytes | None, after_bytes: bytes | None
    ) -> None:
        existing_path = root.joinpath(*PurePosixPath(rel_path).parts)
        before_mode = (
            stat.S_IMODE(existing_path.lstat().st_mode)
            if before_bytes is not None and existing_path.is_file()
            else 0o644
        )
        metadata_updates.append(
            {
                "path": rel_path,
                "before_exists": before_bytes is not None,
                "before_mode": before_mode,
                "before_sha256": (
                    _sha256_bytes(before_bytes) if before_bytes is not None else None
                ),
                "before_b64": (
                    base64.b64encode(before_bytes).decode("ascii")
                    if before_bytes is not None
                    else None
                ),
                "after_exists": after_bytes is not None,
                "after_sha256": (
                    _sha256_bytes(after_bytes) if after_bytes is not None else None
                ),
                "after_b64": (
                    base64.b64encode(after_bytes).decode("ascii")
                    if after_bytes is not None
                    else None
                ),
            }
        )

    add_update(
        _fw(RETAINED_LAYOUT_PATH),
        layout_path.read_bytes() if layout_path.is_file() else None,
        new_layout_bytes,
    )
    add_update(_fw(_LIFT_SHIFT_PATH), lift_shift_raw, new_lift_shift_bytes)
    add_update(_fw(_BASELINE_PATH), baseline_raw, new_baseline_bytes)
    add_update(_fw(_PARITY_PATH), parity_raw, new_parity_bytes)
    add_update(_fw(HARNESS_WRAPPER_FILENAME), wrapper_mk_raw, new_wrapper_mk_bytes)
    add_update(_fw(_INIT_BASELINE_PATH), init_baseline_raw, new_init_baseline_bytes)
    for lock_file in sorted(wrapper_lock_files, key=lambda p: p.as_posix()):
        add_update(
            lock_file.relative_to(root).as_posix(),
            lock_file.read_bytes(),
            None,
        )

    blueprint = {
        "root": root,
        "project": project,
        "current_layout": current_layout,
        "target_impl": target_impl,
        "target_wrapper": target_wrapper,
        "source_moves": source_moves,
        "wrapper_moves": wrapper_moves,
        "metadata_updates": metadata_updates,
        "remove_empty_old_impl": (current_impl != "." and target_impl == "."),
        "remove_empty_old_wrapper": target_wrapper != current_wrapper,
    }
    return plan, blueprint


def plan_relocate_implementation(
    selected: Path,
    *,
    implementation_directory: str | None = None,
    wrapper_component: str | None = None,
) -> dict[str, Any]:
    """Inspect a project and produce a read-only relocation plan."""
    plan, _blueprint = _plan_internal(
        selected,
        implementation_directory=implementation_directory,
        wrapper_component=wrapper_component,
    )
    return plan


def _write_recovery_journal(journal_path: Path, journal: dict[str, Any]) -> None:
    payload = canonical_json_bytes(journal) + b"\n"
    if len(payload) > _MAX_RECOVERY_BYTES:
        _fail(
            "recovery_state_too_large",
            "relocation recovery journal exceeds bounded byte limit",
        )
    _atomic_write_bytes(journal_path, payload)


def _load_recovery_journal(root: Path) -> tuple[Path, dict[str, Any]]:
    journal_path = _recovery_journal_path(root)
    if not os.path.lexists(journal_path):
        _fail("no_recovery_pending", "no crash-retained relocation recovery is pending")
    if path_is_link_or_reparse(journal_path) or not journal_path.is_file():
        _fail(
            "recovery_invalid", "recovery journal is redirected or not a regular file"
        )
    raw = journal_path.read_bytes()
    if len(raw) > _MAX_RECOVERY_BYTES:
        _fail("recovery_invalid", "recovery journal exceeds bounded byte limit")
    try:
        journal = json.loads(raw)
    except (UnicodeError, json.JSONDecodeError) as exc:
        _fail("recovery_invalid", "recovery journal is not valid JSON")
        raise AssertionError from exc
    if (
        not isinstance(journal, dict)
        or journal.get("schema") != RELOCATION_RECOVERY_SCHEMA
    ):
        _fail("recovery_invalid", "recovery journal schema is unsupported")
    return journal_path, journal


def _rollback_from_journal(root: Path, journal: dict[str, Any]) -> list[dict[str, Any]]:
    """Restore still-owned nodes and metadata bytes; leave foreign files intact."""
    unresolved: list[dict[str, Any]] = []

    # 1. Roll back metadata updates in reverse order.
    for entry in reversed(journal.get("metadata_updates", [])):
        rel = entry["path"]
        target = root.joinpath(*PurePosixPath(rel).parts)
        before_exists = entry["before_exists"]
        after_exists = entry["after_exists"]
        before_sha = entry["before_sha256"]
        after_sha = entry["after_sha256"]
        before_bytes = (
            base64.b64decode(entry["before_b64"])
            if entry["before_b64"] is not None
            else None
        )

        if path_is_link_or_reparse(target):
            unresolved.append({"path": rel, "reason": "redirected_during_recovery"})
            continue

        if before_exists and after_exists:
            if not target.is_file():
                unresolved.append({"path": rel, "reason": "missing_or_replaced"})
                continue
            current_sha = _sha256_bytes(target.read_bytes())
            if current_sha == after_sha:
                assert before_bytes is not None
                _atomic_write_bytes(
                    target, before_bytes, mode=entry.get("before_mode", 0o644)
                )
            elif current_sha == before_sha:
                pass
            else:
                unresolved.append({"path": rel, "reason": "concurrent_modification"})
        elif not before_exists and after_exists:
            if not os.path.lexists(target):
                pass
            elif target.is_file() and _sha256_bytes(target.read_bytes()) == after_sha:
                target.unlink()
                _fsync_directory(target.parent)
            else:
                unresolved.append({"path": rel, "reason": "foreign_or_modified_file"})
        elif before_exists and not after_exists:
            if not os.path.lexists(target):
                assert before_bytes is not None
                target.parent.mkdir(parents=True, exist_ok=True)
                _atomic_write_bytes(
                    target, before_bytes, mode=entry.get("before_mode", 0o644)
                )
            elif target.is_file() and _sha256_bytes(target.read_bytes()) == before_sha:
                pass
            else:
                unresolved.append(
                    {"path": rel, "reason": "foreign_file_occupies_removed_path"}
                )

    # 2. Roll back wrapper file moves in reverse order.
    for move in reversed(journal.get("wrapper_moves", [])):
        src_path = root.joinpath(*PurePosixPath(move["from"]).parts)
        dst_path = root.joinpath(*PurePosixPath(move["to"]).parts)
        expected_node = (move["dev"], move["ino"])
        if os.path.lexists(dst_path):
            dst_st = dst_path.lstat()
            if (dst_st.st_dev, dst_st.st_ino) != expected_node:
                unresolved.append(
                    {"path": move["to"], "reason": "wrapper_node_changed"}
                )
                continue
            if move.get("sha256") is not None and (
                not dst_path.is_file()
                or _sha256_bytes(dst_path.read_bytes()) != move["sha256"]
            ):
                unresolved.append(
                    {"path": move["to"], "reason": "wrapper_bytes_changed"}
                )
                continue
            if os.path.lexists(src_path):
                unresolved.append(
                    {"path": move["from"], "reason": "original_wrapper_path_occupied"}
                )
                continue
            src_path.parent.mkdir(parents=True, exist_ok=True)
            with _DirectoryReservations() as res:
                s_fd = res.reserve(dst_path.parent)
                d_fd = res.reserve(src_path.parent)
                _exclusive_rename(
                    s_fd,
                    dst_path.name,
                    d_fd,
                    src_path.name,
                    src_path=dst_path,
                    dst_path=src_path,
                )
                _fsync_directory(dst_path.parent)
                _fsync_directory(src_path.parent)
        elif os.path.lexists(src_path):
            src_st = src_path.lstat()
            if (src_st.st_dev, src_st.st_ino) != expected_node:
                unresolved.append(
                    {"path": move["from"], "reason": "original_wrapper_node_changed"}
                )
        else:
            unresolved.append({"path": move["from"], "reason": "wrapper_node_missing"})

    # 3. Roll back source moves in reverse order.
    old_impl = journal["from_layout"]["implementation_directory"]
    if old_impl != ".":
        old_impl_path = root.joinpath(*PurePosixPath(old_impl).parts)
        if (
            not os.path.lexists(old_impl_path)
            and journal["to_layout"]["implementation_directory"] == "."
        ):
            old_impl_path.mkdir(parents=True, exist_ok=True)

    for move in reversed(journal.get("source_moves", [])):
        src_path = root.joinpath(*PurePosixPath(move["from"]).parts)
        dst_path = root.joinpath(*PurePosixPath(move["to"]).parts)
        expected_node = (move["dev"], move["ino"])
        if os.path.lexists(dst_path):
            dst_st = dst_path.lstat()
            if (dst_st.st_dev, dst_st.st_ino) != expected_node:
                unresolved.append(
                    {"path": move["to"], "reason": "destination_node_not_owned"}
                )
                continue
            if move["kind"] == "file" and move.get("sha256") is not None:
                if (
                    stat_is_link_or_reparse(dst_st)
                    or not stat.S_ISREG(dst_st.st_mode)
                    or _sha256_bytes(dst_path.read_bytes()) != move["sha256"]
                ):
                    unresolved.append(
                        {"path": move["to"], "reason": "concurrent_source_modification"}
                    )
                    continue
            if os.path.lexists(src_path):
                unresolved.append(
                    {"path": move["from"], "reason": "foreign_file_occupies_origin"}
                )
                continue
            src_path.parent.mkdir(parents=True, exist_ok=True)
            with _DirectoryReservations() as res:
                s_fd = res.reserve(dst_path.parent)
                d_fd = res.reserve(src_path.parent)
                _exclusive_rename(
                    s_fd,
                    dst_path.name,
                    d_fd,
                    src_path.name,
                    src_path=dst_path,
                    dst_path=src_path,
                )
                _fsync_directory(dst_path.parent)
                _fsync_directory(src_path.parent)
        elif os.path.lexists(src_path):
            src_st = src_path.lstat()
            if (src_st.st_dev, src_st.st_ino) != expected_node:
                unresolved.append(
                    {"path": move["from"], "reason": "origin_node_changed"}
                )
        else:
            unresolved.append({"path": move["from"], "reason": "source_node_missing"})

    # 4. Remove empty directories created by this transaction (deepest-first).
    for rel_dir in sorted(
        set(journal.get("created_directories", [])),
        key=lambda item: len(PurePosixPath(item).parts),
        reverse=True,
    ):
        candidate = root.joinpath(*PurePosixPath(rel_dir).parts)
        if not os.path.lexists(candidate):
            continue
        if path_is_link_or_reparse(candidate) or not candidate.is_dir():
            unresolved.append({"path": rel_dir, "reason": "created_dir_replaced"})
            continue
        if any(candidate.iterdir()):
            unresolved.append({"path": rel_dir, "reason": "created_dir_not_empty"})
            continue
        candidate.rmdir()

    return unresolved


def recover_relocate_implementation(
    selected: Path,
    *,
    acknowledge: bool,
    allow_host_execution: bool,
) -> dict[str, Any]:
    """Explicitly recover a crash-retained relocation reservation."""
    if acknowledge is not True or allow_host_execution is not True:
        _fail(
            "recovery_authorization_required",
            "relocation recovery requires --acknowledge and --allow-host-execution",
        )
    project = discover_project(Path(selected))
    if project is None:
        _fail("project_missing", f"no canonical project found at {selected}")
    root = project.root
    with project_lifecycle_lock(
        root, operation="project.relocate-implementation.recover"
    ):
        journal_path, journal = _load_recovery_journal(root)
        unresolved = _rollback_from_journal(root, journal)
        if unresolved:
            _fail(
                "recovery_incomplete",
                "relocation recovery left foreign or modified paths intact",
                details={
                    "unresolved": unresolved,
                    "recovery_journal": str(journal_path),
                    "plan_identity": journal.get("plan_identity"),
                },
            )
        journal_path.unlink(missing_ok=True)
        _fsync_directory(journal_path.parent)
        return {
            "schema": RELOCATION_RESULT_SCHEMA,
            "operation": "recover",
            "recovered": True,
            "plan_identity": journal.get("plan_identity"),
            "restored_layout": journal.get("from_layout"),
            "unresolved": [],
        }


def apply_relocate_implementation(
    selected: Path,
    *,
    expected_plan_identity: str,
    acknowledge: bool,
    allow_host_execution: bool,
    implementation_directory: str | None = None,
    wrapper_component: str | None = None,
    _fault_injector: Callable[[str, dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Execute one reviewed relocation transaction under the lifecycle lock."""
    if acknowledge is not True:
        _fail(
            "acknowledgement_required",
            "relocation apply requires --acknowledge",
        )
    if allow_host_execution is not True:
        _fail(
            "host_execution_required",
            "relocation apply requires --allow-host-execution",
        )
    if not expected_plan_identity:
        _fail(
            "plan_required",
            "relocation apply requires the exact reviewed --expected-plan-identity",
        )
    try:
        ContentIdentity.parse_uri(expected_plan_identity)
    except ValueError as exc:
        _fail("plan_invalid", "expected plan identity must be a canonical sha256 URI")
        raise AssertionError from exc

    project = discover_project(Path(selected))
    if project is None:
        _fail("project_missing", f"no canonical project found at {selected}")
    root = project.root

    with project_lifecycle_lock(root, operation="project.relocate-implementation"):
        _require_no_pending_recovery(root)
        plan, blueprint = _plan_internal(
            root,
            implementation_directory=implementation_directory,
            wrapper_component=wrapper_component,
        )
        if plan["plan_identity"] != expected_plan_identity:
            _fail(
                "plan_stale",
                "project authority, source topology, ancestry, locks, or destination "
                "changed after review; inspect a fresh plan",
            )
        if not plan["changes_required"]:
            return {
                "schema": RELOCATION_RESULT_SCHEMA,
                "operation": "apply",
                "applied": False,
                "plan_identity": plan["plan_identity"],
                "layout": plan["target_layout"],
                "requalification_required": False,
            }

        source_moves: list[_PlannedMove] = blueprint["source_moves"]
        wrapper_moves: list[_PlannedMove] = blueprint["wrapper_moves"]
        metadata_updates: list[dict[str, Any]] = blueprint["metadata_updates"]
        target_wrapper: str = blueprint["target_wrapper"]
        current_layout: ResolvedRetainedLayout = blueprint["current_layout"]

        # Record directories that do not yet exist and will be created by this move.
        created_dirs: list[str] = []

        def collect_missing_dirs(path: Path) -> None:
            missing: list[Path] = []
            probe = path
            while probe != root and not os.path.lexists(probe):
                missing.append(probe)
                probe = probe.parent
            for item in reversed(missing):
                rel = item.relative_to(root).as_posix()
                if rel not in created_dirs:
                    created_dirs.append(rel)

        for move in source_moves:
            collect_missing_dirs(
                root.joinpath(*PurePosixPath(move.dest_rel).parts).parent
            )
        for move in wrapper_moves:
            collect_missing_dirs(
                root.joinpath(*PurePosixPath(move.dest_rel).parts).parent
            )

        journal_path = _recovery_journal_path(root)
        journal: dict[str, Any] = {
            "schema": RELOCATION_RECOVERY_SCHEMA,
            "plan_identity": plan["plan_identity"],
            "project_root": str(root),
            "project_id": project.definition.project_id,
            "from_layout": plan["current_layout"],
            "to_layout": plan["target_layout"],
            "source_moves": [m.to_dict() for m in source_moves],
            "wrapper_moves": [m.to_dict() for m in wrapper_moves],
            "metadata_updates": metadata_updates,
            "created_directories": created_dirs,
            "phase": "prepared",
        }

        with _DirectoryReservations() as reservations:
            reservations.reserve(root)
            reservations.reserve(project.context.framework_path(".literate"))
            reservations.reserve(current_layout.wrapper_root)
            if not any(
                m.source_rel == current_layout.implementation_directory
                for m in source_moves
            ):
                reservations.reserve(current_layout.implementation_root)
            for move in source_moves:
                src_parent = root.joinpath(*PurePosixPath(move.source_rel).parts).parent
                reservations.reserve(src_parent)
            reservations.verify_all()

            # Persist bounded private recovery state BEFORE the first mutation.
            _write_recovery_journal(journal_path, journal)

            try:
                journal["phase"] = "moving"
                _write_recovery_journal(journal_path, journal)

                for rel_dir in created_dirs:
                    target_dir = root.joinpath(*PurePosixPath(rel_dir).parts)
                    target_dir.mkdir(parents=False, exist_ok=False)
                    reservations.reserve(target_dir)

                # Phase A1: Move retained source partition.
                for index, move in enumerate(source_moves):
                    src_path = root.joinpath(*PurePosixPath(move.source_rel).parts)
                    dst_path = root.joinpath(*PurePosixPath(move.dest_rel).parts)
                    st = src_path.lstat()
                    if (st.st_dev, st.st_ino) != (move.dev, move.ino):
                        _fail(
                            "source_changed",
                            f"retained node changed before rename: {move.source_rel}",
                        )
                    src_fd = reservations.reserve(src_path.parent)
                    dst_fd = reservations.reserve(dst_path.parent)
                    reservations.verify_all()
                    _exclusive_rename(
                        src_fd,
                        src_path.name,
                        dst_fd,
                        dst_path.name,
                        src_path=src_path,
                        dst_path=dst_path,
                    )
                    _fsync_directory(src_path.parent)
                    _fsync_directory(dst_path.parent)
                    if _fault_injector is not None:
                        _fault_injector(
                            "after_source_move",
                            {"index": index, "move": move.to_dict()},
                        )

                # Remove old empty implementation directory (and emptied shared-ancestor
                # subdirectories) if moving into root.
                if blueprint["remove_empty_old_impl"]:
                    old_impl_path = current_layout.implementation_root
                    if old_impl_path.is_dir():
                        for dirpath, _dirnames, _filenames in os.walk(
                            old_impl_path, topdown=False, followlinks=False
                        ):
                            candidate_dir = Path(dirpath)
                            if (
                                not path_is_link_or_reparse(candidate_dir)
                                and candidate_dir.is_dir()
                                and not any(candidate_dir.iterdir())
                            ):
                                candidate_dir.rmdir()

                # Phase A2: Move wrapper authored files if wrapper Component changed.
                for index, move in enumerate(wrapper_moves):
                    src_path = root.joinpath(*PurePosixPath(move.source_rel).parts)
                    dst_path = root.joinpath(*PurePosixPath(move.dest_rel).parts)
                    st = src_path.lstat()
                    if (st.st_dev, st.st_ino) != (move.dev, move.ino):
                        _fail(
                            "source_changed",
                            f"wrapper file changed before rename: {move.source_rel}",
                        )
                    src_fd = reservations.reserve(src_path.parent)
                    dst_fd = reservations.reserve(dst_path.parent)
                    _exclusive_rename(
                        src_fd,
                        src_path.name,
                        dst_fd,
                        dst_path.name,
                        src_path=src_path,
                        dst_path=dst_path,
                    )
                    _fsync_directory(src_path.parent)
                    _fsync_directory(dst_path.parent)
                    if _fault_injector is not None:
                        _fault_injector(
                            "after_wrapper_move",
                            {"index": index, "move": move.to_dict()},
                        )

                # Phase B: Publish updated layout, lineage, wrapper Makefile,
                # invalidated baseline/parity, init baseline, and drop old locks.
                journal["phase"] = "publishing"
                _write_recovery_journal(journal_path, journal)

                for index, entry in enumerate(metadata_updates):
                    rel = entry["path"]
                    target = root.joinpath(*PurePosixPath(rel).parts)
                    if _fault_injector is not None:
                        _fault_injector(
                            "before_metadata_write",
                            {"index": index, "path": rel},
                        )
                    if entry["before_exists"]:
                        if path_is_link_or_reparse(target) or not target.is_file():
                            _fail(
                                "metadata_changed",
                                f"metadata file disappeared during relocation: {rel}",
                            )
                        if _sha256_bytes(target.read_bytes()) != entry["before_sha256"]:
                            _fail(
                                "metadata_changed",
                                f"metadata file changed during relocation: {rel}",
                            )
                    elif os.path.lexists(target):
                        _fail(
                            "destination_collision",
                            f"new metadata path was occupied concurrently: {rel}",
                        )

                    if entry["after_exists"]:
                        assert entry["after_b64"] is not None
                        _atomic_write_bytes(
                            target,
                            base64.b64decode(entry["after_b64"]),
                            mode=entry.get("before_mode", 0o644),
                        )
                    else:
                        target.unlink()
                        _fsync_directory(target.parent)

                    if _fault_injector is not None:
                        _fault_injector(
                            "after_metadata_write",
                            {"index": index, "path": rel},
                        )

                # Remove old empty wrapper directory after lock files are removed.
                if blueprint["remove_empty_old_wrapper"]:
                    old_wrapper_path = current_layout.wrapper_root
                    if old_wrapper_path.is_dir() and not any(
                        old_wrapper_path.iterdir()
                    ):
                        old_wrapper_path.rmdir()

                # Verify the newly committed layout resolves structurally!
                new_lift_shift = json.loads(
                    ProjectConfigurationStore.context(root)
                    .framework_path(_LIFT_SHIFT_PATH)
                    .read_bytes()
                )
                resolve_structural_layout(root, new_lift_shift)

            except BaseException as exc:
                # Crash simulation leaves the journal intact without rollback so
                # tests can verify crash-retained recovery refusal and --recover.
                if getattr(exc, "_simulate_crash", False):
                    raise
                unresolved = _rollback_from_journal(root, journal)
                if unresolved:
                    _fail(
                        "recovery_incomplete",
                        f"relocation failed ({exc}); rollback preserved foreign "
                        "or concurrent changes and retained recovery journal",
                        details={
                            "cause": str(exc),
                            "unresolved": unresolved,
                            "recovery_journal": str(journal_path),
                        },
                    )
                journal_path.unlink(missing_ok=True)
                _fsync_directory(journal_path.parent)
                if isinstance(exc, RetainedRelocationError):
                    raise
                _fail(
                    "apply_failed_rolled_back",
                    f"relocation failed and rolled back cleanly: {exc}",
                )

            # Commit succeeded: remove the private recovery journal.
            journal_path.unlink(missing_ok=True)
            _fsync_directory(journal_path.parent)

        quoted = str(root)
        return {
            "schema": RELOCATION_RESULT_SCHEMA,
            "operation": "apply",
            "applied": True,
            "plan_identity": plan["plan_identity"],
            "from_layout": plan["current_layout"],
            "layout": plan["target_layout"],
            "requalification_required": True,
            "next_commands": [
                f"litai lock {target_wrapper}",
                f"litai project retained-harness readmit --project {quoted}",
                f"litai project test-receipt run-retained CANDIDATE --project {quoted}",
            ],
        }
