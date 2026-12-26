"""Streaming, revalidated custody of explicitly selected retained input roots."""

from __future__ import annotations

import errno
import hashlib
import os
import shutil
import stat
import sys
import tempfile
from collections import OrderedDict
from collections.abc import Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO

from literate_ai._filesystem import path_is_link_or_reparse, require_safe_directory
from literate_ai.contracts.paths import canonical_relative_posix_paths
from literate_ai.contracts.retained_project import (
    RetainedProjectLimits,
    RetainedProjectManifest,
    RetainedProjectMember,
    RetainedProjectTreePolicy,
)

_CHUNK = 1024 * 1024


class RetainedProjectInputError(ValueError):
    """An input could not be captured under its reviewed identity."""


class _DirectoryAccess:
    """Bounded, transaction-local handles; current names are checked on every use.

    Handles are never evidence by themselves: root and relative directory
    identities must still match the no-follow lookup through their current parent.
    Cached lineages are checked again before successful transaction completion.
    """

    def __init__(self, root: Path, budget: int, *, lexical_cache_bytes: int = 0):
        self.root = root
        self._root_parts = root.parts
        self._last_path_parts = None
        self._last_relative_parts = None
        self._absolute = []
        self._cached = OrderedDict()
        self._lexical = OrderedDict()
        self._lexical_bytes = 0
        self.set_lexical_budget(lexical_cache_bytes)
        self._flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        self._flags |= getattr(os, "O_CLOEXEC", 0)
        try:
            descriptor = os.open(root.anchor, self._flags)
            try:
                identity = self._identity(os.fstat(descriptor))
            except BaseException:
                os.close(descriptor)
                raise
            self._absolute.append((root.anchor, descriptor, identity))
            for name in root.parts[1:]:
                parent = self._absolute[-1][1]
                current = self._identity(
                    os.stat(name, dir_fd=parent, follow_symlinks=False)
                )
                child = self._open_directory(parent, name, current)
                self._absolute.append((name, child, current))
            self._capacity = budget - len(self._absolute)
            self._root_current()
        except BaseException:
            self.close()
            raise

    @staticmethod
    def _identity(metadata):
        if not stat.S_ISDIR(metadata.st_mode):
            raise RetainedProjectInputError("Retained ancestor is redirected")
        return (
            metadata.st_dev,
            metadata.st_ino,
            metadata.st_mode,
            metadata.st_uid,
            metadata.st_gid,
        )

    @staticmethod
    def _observed_identity(metadata):
        return (
            metadata.st_dev,
            metadata.st_ino,
            metadata.st_mode,
            metadata.st_uid,
            metadata.st_gid,
        )

    @staticmethod
    def _root_change(*, reason, depth, name, expected, actual=None):
        def encoded(value):
            return "unavailable" if value is None else ":".join(map(str, value))

        return RetainedProjectInputError(
            "Retained root ancestor changed "
            f"(reason={reason}; depth={depth}; name={name!r}; "
            f"expected={encoded(expected)}; actual={encoded(actual)})"
        )

    def _require_root_identity(self, *, depth, name, expected, parent=None):
        try:
            current = os.stat(name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError as error:
            raise self._root_change(
                reason="missing", depth=depth, name=name, expected=expected
            ) from error
        try:
            actual = self._identity(current)
        except RetainedProjectInputError as error:
            raise self._root_change(
                reason="redirected",
                depth=depth,
                name=name,
                expected=expected,
                actual=self._observed_identity(current),
            ) from error
        if actual != expected:
            if (
                depth == 0
                and name == "/"
                and sys.platform == "darwin"
                and actual[1:] == expected[1:]
                and self._first_named_ancestor_is_current()
            ):
                return
            raise self._root_change(
                reason="identity",
                depth=depth,
                name=name,
                expected=expected,
                actual=actual,
            )

    def _first_named_ancestor_is_current(self):
        # Darwin may report the Data or sealed-system device for "/".
        # Re-observe a name through the live absolute namespace and bind it
        # to the exact directory held for the retained path.
        if len(self._absolute) < 2:
            return False
        name, _, expected = self._absolute[1]
        try:
            current = os.stat(
                os.path.join(self.root.anchor, name), follow_symlinks=False
            )
        except OSError:
            return False
        return self._observed_identity(current) == expected

    def _open_directory(self, parent, name, expected):
        descriptor = os.open(name, self._flags, dir_fd=parent)
        try:
            if self._identity(os.fstat(descriptor)) != expected:
                raise RetainedProjectInputError("Retained ancestor changed during open")
            return descriptor
        except BaseException:
            os.close(descriptor)
            raise

    def _root_current(self):
        first = self._absolute[0]
        self._require_root_identity(depth=0, name=first[0], expected=first[2])
        for depth, (parent, child) in enumerate(
            zip(self._absolute, self._absolute[1:], strict=False), start=1
        ):
            self._require_root_identity(
                depth=depth,
                name=child[0],
                expected=child[2],
                parent=parent[1],
            )

    def directory(self, parts):
        self._root_current()
        descriptor = self._absolute[-1][1]
        lineage = []
        for index, name in enumerate(parts):
            key = parts[: index + 1]
            current = self._identity(
                os.stat(name, dir_fd=descriptor, follow_symlinks=False)
            )
            lineage.append(current)
            expected = tuple(lineage)
            cached = self._cached.pop(key, None)
            if cached is not None:
                if cached[1] != expected:
                    os.close(cached[0])
                    raise RetainedProjectInputError(
                        "Retained directory lineage changed"
                    )
                self._cached[key] = cached
            else:
                while len(self._cached) >= self._capacity:
                    oldest = next(
                        k for k, v in self._cached.items() if v[0] != descriptor
                    )
                    os.close(self._cached.pop(oldest)[0])
                child = self._open_directory(descriptor, name, current)
                self._cached[key] = (child, expected)
            descriptor = self._cached[key][0]
        return descriptor, tuple(lineage)

    def set_lexical_budget(self, maximum_bytes):
        """Release pure parsing results before their owner's remaining budget falls."""
        if type(maximum_bytes) is not int or maximum_bytes < 0:
            raise ValueError("Retained lexical budget must be a nonnegative integer")
        self._lexical_limit = min(maximum_bytes, 128 * 1024**2)
        if self._lexical_bytes > self._lexical_limit:
            # Clearing also releases the hash table's old capacity; merely
            # popping entries could leave uncharged allocation after shrink.
            self._lexical.clear()
            self._lexical_bytes = 0

    def relative_parts(self, name):
        """Memoize successful lexical parsing only; no filesystem fact is retained."""
        cached = self._lexical.get(name)
        if cached is not None:
            self._lexical.move_to_end(name)
            return cached[0]
        parts = canonical_relative_posix_paths((name,), label="retained entry")[0].parts
        if self._lexical_limit:
            # Account before retaining keys/parts, including Unicode strings,
            # tuple/dict/LRU overhead and separately allocated path segments.
            charge = 512 + 8 * len(name.encode("utf-8")) + 128 * len(parts)
            if charge <= self._lexical_limit:
                while self._lexical and (
                    self._lexical_bytes + charge > self._lexical_limit
                    or len(self._lexical) >= 65536
                ):
                    _, (_, removed) = self._lexical.popitem(last=False)
                    self._lexical_bytes -= removed
                self._lexical[name] = (parts, charge)
                self._lexical_bytes += charge
        return parts

    def parent(self, path):
        # This cache contains only immutable lexical parsing, never filesystem
        # observations. Python 3.12 relative_to walks parents; avoid repeating
        # that walk and portable-path parsing around each read of the same file.
        path_parts = path.parts
        if path_parts != self._last_path_parts:
            if path_parts[: len(self._root_parts)] != self._root_parts:
                raise RetainedProjectInputError("Retained entry is outside its root")
            parts = path_parts[len(self._root_parts) :]
            self.relative_parts("/".join(parts))
            self._last_path_parts = path_parts
            self._last_relative_parts = parts
        parts = self._last_relative_parts
        descriptor, _ = self.directory(parts[:-1])
        return descriptor

    def metadata(self, path):
        return os.stat(path.name, dir_fd=self.parent(path), follow_symlinks=False)

    def require_current(self):
        previous = tuple((parts, value[1]) for parts, value in self._cached.items())
        for parts, expected in previous:
            if self.directory(parts)[1] != expected:
                raise RetainedProjectInputError("Retained directory lineage changed")
        self._root_current()

    def close(self):
        self._lexical.clear()
        self._lexical_bytes = 0
        for descriptor, _ in self._cached.values():
            os.close(descriptor)
        self._cached.clear()
        for _, descriptor, _ in reversed(self._absolute):
            os.close(descriptor)
        self._absolute.clear()


@contextmanager
def _directory_access(root, *, lexical_cache_bytes=0):
    if os.name == "nt":
        yield None
        return
    import resource

    soft, _ = resource.getrlimit(resource.RLIMIT_NOFILE)
    budget = 32 if soft == resource.RLIM_INFINITY else min(32, max(0, (soft - 32) // 4))
    if len(root.parts) + 2 > budget:
        yield None
        return
    try:
        access = _DirectoryAccess(root, budget, lexical_cache_bytes=lexical_cache_bytes)
    except OSError as error:
        if error.errno not in (errno.EMFILE, errno.ENFILE):
            raise
        yield None
        return
    try:
        yield access
        access.require_current()
    finally:
        access.close()


def _remove_tree(path: Path) -> None:
    """Remove a capture tree, including read-only blobs Windows refuses to unlink."""

    def writable_retry(function, name, _error):
        os.chmod(name, stat.S_IWRITE | stat.S_IREAD)
        function(name)

    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=writable_retry)
    else:
        shutil.rmtree(path, onerror=writable_retry)


def _same_open_file(path_stat: os.stat_result, open_stat: os.stat_result) -> bool:
    """Compare a path ``lstat`` with the open handle's ``fstat``.

    On Windows, path and handle stats report file identity through different APIs
    (128-bit versus 64-bit file IDs), so only type and size are
    comparable there; path-to-path comparisons still use the full stamp.
    """

    if os.name == "nt":
        return (
            stat.S_IFMT(path_stat.st_mode) == stat.S_IFMT(open_stat.st_mode)
            and path_stat.st_size == open_stat.st_size
        )
    return _stamp(path_stat) == _stamp(open_stat)


def _stamp(value: os.stat_result) -> tuple[int, ...]:
    # Keep legacy tuple positions, but never use filesystem time as a guard.
    # Byte streams and link targets are verified by their content hashes.
    return (
        value.st_dev,
        value.st_ino,
        value.st_mode,
        0 if stat.S_ISDIR(value.st_mode) else value.st_size,
        0,
        0,
    )


def _root(root: Path) -> Path:
    root = root.absolute()
    if root != root.resolve(strict=True):
        raise RetainedProjectInputError("Retained root is redirected")
    require_safe_directory(root)
    return root


def _safe(root: Path, relative: str) -> Path:
    path = root / relative
    require_safe_directory(path.parent)
    if path_is_link_or_reparse(path) or path.resolve(strict=True) != path:
        raise RetainedProjectInputError("Retained input is redirected")
    return path


@contextmanager
def _parent_descriptor(path: Path, access=None):
    if access is not None:
        yield access.parent(path)
        return
    parent = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in path.parts[1:-1]:
            child = os.open(
                part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent
            )
            os.close(parent)
            parent = child
        yield parent
    finally:
        os.close(parent)


def _open_file(path: Path, access=None) -> int:
    flags = (
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
        | getattr(os, "O_BINARY", 0)
    )
    if os.name == "nt":
        # Windows has no portable openat; reparse/ancestor checks bracket the read.
        return os.open(path, flags)
    with _parent_descriptor(path, access) as parent:
        return os.open(path.name, flags, dir_fd=parent)


def _link_bytes(root: Path, name: str, limit: int, access=None) -> bytes:
    if os.name == "nt":
        raise RetainedProjectInputError("POSIX symlink custody requires a POSIX worker")
    path = root / name
    if access is None:
        require_safe_directory(path.parent)
        before = path.lstat()
    else:
        before = access.metadata(path)
    if not stat.S_ISLNK(before.st_mode) or before.st_size > limit:
        raise RetainedProjectInputError("Retained symlink type or size is inadmissible")
    with _parent_descriptor(path, access) as parent:
        pin = None
        pin_flag = getattr(os, "O_PATH", 0)
        try:
            if pin_flag:
                pin = os.open(path.name, pin_flag | os.O_NOFOLLOW, dir_fd=parent)
                if _stamp(os.fstat(pin)) != _stamp(before):
                    raise RetainedProjectInputError(
                        "Retained symlink changed before read"
                    )
            if _stamp(
                os.stat(path.name, dir_fd=parent, follow_symlinks=False)
            ) != _stamp(before):
                raise RetainedProjectInputError("Retained symlink changed before read")
            data = os.readlink(path.name, dir_fd=parent).encode("utf-8")
            if os.readlink(path.name, dir_fd=parent).encode("utf-8") != data:
                raise RetainedProjectInputError(
                    "Retained symlink bytes changed during read"
                )
            if _stamp(
                os.stat(path.name, dir_fd=parent, follow_symlinks=False)
            ) != _stamp(before):
                raise RetainedProjectInputError("Retained symlink changed during read")
        finally:
            if pin is not None:
                os.close(pin)
    if access is None:
        require_safe_directory(path.parent)
        current = path.lstat()
    else:
        current = access.metadata(path)
    if len(data) > min(limit, 4096) or _stamp(current) != _stamp(before):
        raise RetainedProjectInputError(
            "Retained symlink changed or exceeds byte bound"
        )
    return data


def _stream(
    root: Path,
    name: str,
    limit: int,
    output: BinaryIO | None = None,
    *,
    access=None,
    windows_executable: bool = False,
) -> tuple[int, int, str]:
    """Read the live bytes on every call, including reads for snapshot custody."""
    return _observe_input(
        root, name, limit, output, access=access, windows_executable=windows_executable
    )


def _observe_input(
    root: Path,
    name: str,
    limit: int,
    output: BinaryIO | None = None,
    *,
    access=None,
    windows_executable: bool = False,
    authoring=None,
) -> tuple[int, int, str]:
    if authoring is not None and output is not None:
        raise ValueError("Retained authoring cannot write captured bytes")
    path = root / name
    if access is None:
        require_safe_directory(path.parent)
        metadata = path.lstat()
    else:
        metadata = access.metadata(path)
    if stat.S_ISLNK(metadata.st_mode):
        if authoring is not None:
            authoring.stream_observations += 1
        data = _link_bytes(root, name, limit, access)
        if output is not None:
            output.write(data)
        return len(data), 0o120000, hashlib.sha256(data).hexdigest()
    if access is None:
        path = _safe(root, name)
        before = path.lstat()
    else:
        before = metadata
    if not stat.S_ISREG(before.st_mode) or before.st_size > limit:
        raise RetainedProjectInputError("Retained input type or size is inadmissible")
    descriptor = _open_file(path, access)
    with os.fdopen(descriptor, "rb") as stream:
        if not _same_open_file(before, os.fstat(stream.fileno())) or _stamp(
            before
        ) != _stamp(
            _safe(root, name).lstat() if access is None else access.metadata(path)
        ):
            raise RetainedProjectInputError("Retained input changed before read")
        key, digest = None, None
        if authoring is not None:
            key, digest = authoring.observe(name, descriptor, before.st_size)
        streamed = digest is None
        if streamed:
            if authoring is not None:
                authoring.stream_observations += 1
            count, digest = _stream_file_bytes(stream, limit, output)
        else:
            count = before.st_size
        after = os.fstat(stream.fileno())
    if (
        not _same_open_file(before, after)
        or _stamp(before)
        != _stamp(
            _safe(root, name).lstat() if access is None else access.metadata(path)
        )
        or count != before.st_size
    ):
        raise RetainedProjectInputError("Retained input changed during read")
    executable = bool(before.st_mode & 0o111)
    if os.name == "nt":
        # NTFS has no POSIX execute bit. Discovery supplies reviewed intent;
        # verification reuses only the sealed manifest selection.
        executable = windows_executable
    if key is not None and streamed:
        authoring.record(key, count, digest)
    return count, 0o755 if executable else 0o644, digest


def _stream_file_bytes(stream, limit, output):
    digest = hashlib.sha256()
    count = 0
    while data := stream.read(min(_CHUNK, limit - count + 1)):
        count += len(data)
        if count > limit:
            raise RetainedProjectInputError("Retained input exceeds byte bound")
        digest.update(data)
        if output is not None:
            output.write(data)
    stream.seek(0)
    closing_digest = hashlib.sha256()
    closing_count = 0
    while data := stream.read(min(_CHUNK, limit - closing_count + 1)):
        closing_count += len(data)
        if closing_count > limit:
            raise RetainedProjectInputError("Retained input exceeds byte bound")
        closing_digest.update(data)
    if closing_count != count or closing_digest.digest() != digest.digest():
        raise RetainedProjectInputError("Retained input bytes changed during read")
    return count, digest.hexdigest()


def _inventory(
    root: Path,
    roots: tuple[str, ...],
    limit: int,
    *,
    allow_internal_symlinks: bool = False,
    access=None,
    observe=None,
    excluded_roots: frozenset[str] = frozenset(),
    excluded_regular_files: frozenset[str] = frozenset(),
    verify_linked_excluded_file=None,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    names: list[str] = []
    directories: list[str] = []
    count = 0

    def directory_names(path_or_descriptor):
        result = set()
        with os.scandir(path_or_descriptor) as entries:
            for entry in entries:
                if len(result) >= limit:
                    raise RetainedProjectInputError(
                        "Retained inputs exceed entry bound"
                    )
                result.add(entry.name)
        return result

    def visit(name: str) -> None:
        nonlocal count
        count += 1
        if count > limit:
            raise RetainedProjectInputError("Retained inputs exceed entry bound")
        if access is None:
            canonical_relative_posix_paths((name,), label="retained entry")
        else:
            access.relative_parts(name)
        path = root / name
        if access is None:
            require_safe_directory(path.parent)
            metadata = path.lstat()
        else:
            metadata = access.metadata(path)
        if observe is not None:
            observe(name, metadata)
        if name in excluded_regular_files:
            # This private selection comes only from independently held output
            # custody. Multiple names require a separate live verification of
            # their complete membership; ordinary exclusions remain unlinked.
            if not stat.S_ISREG(metadata.st_mode) or (
                metadata.st_nlink != 1
                and (
                    verify_linked_excluded_file is None
                    or verify_linked_excluded_file(name, metadata) is not True
                )
            ):
                raise RetainedProjectInputError("Retained excluded file is unsafe")
            if access is None and path_is_link_or_reparse(path):
                raise RetainedProjectInputError("Retained excluded file is redirected")
            return
        if name in excluded_roots:
            # Exclusions are selected by a separate live owner. Never follow a
            # redirected excluded root; a linked-worktree .git marker is the
            # sole supported regular-file metadata exclusion.
            if not stat.S_ISDIR(metadata.st_mode) and not (
                name == ".git"
                and stat.S_ISREG(metadata.st_mode)
                and metadata.st_nlink == 1
            ):
                raise RetainedProjectInputError("Retained excluded root is unsafe")
            if access is None and path_is_link_or_reparse(path):
                raise RetainedProjectInputError("Retained excluded root is redirected")
            return
        if stat.S_ISLNK(metadata.st_mode) and allow_internal_symlinks:
            names.append(name)
            return  # The link is an input; never traverse its target.
        if access is None:
            path = _safe(root, name)
        elif stat.S_ISLNK(metadata.st_mode):
            raise RetainedProjectInputError("Retained input is redirected")
        if stat.S_ISDIR(metadata.st_mode):
            directories.append(name)
            children_seen = set()
            # Do not materialize an unbounded scandir listing before checking bounds.
            if os.name != "nt":
                descriptor = _open_file(path, access)
                try:
                    if _stamp(os.fstat(descriptor)) != _stamp(metadata):
                        raise RetainedProjectInputError(
                            "Retained directory changed before inventory"
                        )
                    with os.scandir(descriptor) as children:
                        for child in children:
                            children_seen.add(child.name)
                            visit(name + "/" + child.name)
                    if directory_names(descriptor) != children_seen:
                        raise RetainedProjectInputError(
                            "Retained directory membership changed during inventory"
                        )
                finally:
                    os.close(descriptor)
            else:
                with os.scandir(path) as children:
                    for child in children:
                        children_seen.add(child.name)
                        visit(name + "/" + child.name)
                if directory_names(path) != children_seen:
                    raise RetainedProjectInputError(
                        "Retained directory membership changed during inventory"
                    )
            current = (
                _safe(root, name).lstat() if access is None else access.metadata(path)
            )
            if _stamp(metadata) != _stamp(current):
                raise RetainedProjectInputError(
                    "Retained directory changed during inventory"
                )
        elif stat.S_ISREG(metadata.st_mode):
            names.append(name)
        else:
            raise RetainedProjectInputError("Retained input contains a special file")

    for name in roots:
        visit(name)
    return tuple(sorted(names)), tuple(sorted(directories))


class _HardlinkObservation:
    """Collect only physical group names and exact regular-file stamps."""

    def __init__(self):
        self.groups = {}
        self.stamps = {}

    def observe(self, name, value):
        if stat.S_ISREG(value.st_mode):
            self.groups.setdefault((value.st_dev, value.st_ino), []).append(name)
            self.stamps[name] = (*_stamp(value), value.st_nlink)

    def finish(self):
        if os.name == "nt":
            raise RetainedProjectInputError(
                "Faithful retained topology requires a POSIX worker"
            )
        aliases = {}
        for group in self.groups.values():
            first = min(group)
            if any(self.stamps[name][-1] != len(group) for name in group):
                raise RetainedProjectInputError(
                    "Retained hard link group is incomplete"
                )
            aliases.update((name, first) for name in group if name != first)
        return aliases, self.stamps


def _hardlink_topology(root, names, access):
    """Observe complete physical groups without following symbolic inputs."""
    if os.name == "nt":
        raise RetainedProjectInputError(
            "Faithful retained topology requires a POSIX worker"
        )
    observation = _HardlinkObservation()
    for name in names:
        value = (
            access.metadata(root / name)
            if access is not None
            else _safe(root, name).lstat()
        )
        observation.observe(name, value)
    return observation.finish()


def _require_case_sensitive(root: Path) -> None:
    probe = root / ".case-probe"
    probe.mkdir()
    try:
        (probe / "Aa").write_bytes(b"")
        try:
            with (probe / "aa").open("xb"):
                pass
        except FileExistsError as error:
            raise ValueError(
                "Input requires a case-sensitive destination filesystem"
            ) from error
        if (probe / "Aa").stat().st_ino == (probe / "aa").stat().st_ino:
            raise ValueError("Input requires distinct case-sensitive directory entries")
    finally:
        _remove_tree(probe)


def discover_retained_project_inputs(
    root: Path,
    roots: Mapping[str, str],
    limits: RetainedProjectLimits,
    *,
    allow_internal_symlinks: bool = False,
    tree_policy: RetainedProjectTreePolicy | None = None,
    executable_paths: tuple[str, ...] = (),
) -> RetainedProjectManifest:
    """Read a complete declared closure; the caller must review the result."""
    return _discover_inputs(
        root,
        roots,
        limits,
        allow_internal_symlinks,
        tree_policy,
        executable_paths,
        _stream,
    )


def _discover_inputs(
    root, roots, limits, allow_internal_symlinks, tree_policy, executable_paths, read
):
    root = _root(root)
    if tree_policy is not None and not isinstance(
        tree_policy, RetainedProjectTreePolicy
    ):
        raise TypeError("Typed retained tree policy required")
    if type(allow_internal_symlinks) is not bool:
        raise TypeError(
            "Retained symlink admission requires explicit boolean selection"
        )
    if type(executable_paths) is not tuple:
        raise TypeError("Retained executable paths require an explicit tuple")
    canonical_relative_posix_paths(executable_paths, label="retained executables")
    if executable_paths != tuple(sorted(set(executable_paths))):
        raise RetainedProjectInputError(
            "Retained executable paths must be sorted and unique"
        )
    selected = tuple(sorted(roots))
    if tree_policy is None or not tree_policy.case_sensitive:
        canonical_relative_posix_paths(selected, label="retained roots")
    else:
        for name in selected:
            canonical_relative_posix_paths((name,), label="retained roots")
    with _directory_access(root) as access:
        names, directories = _inventory(
            root,
            selected,
            limits.max_entries,
            allow_internal_symlinks=allow_internal_symlinks,
            access=access,
        )
        executable_set = set(executable_paths)
        if not executable_set <= set(names):
            raise RetainedProjectInputError(
                "Retained executable path is absent from the selected inputs"
            )
        topology = (
            _hardlink_topology(root, names, access) if tree_policy is not None else None
        )
        members = []
        total = 0
        physical = {}
        for name in names:
            representative = (
                topology[0].get(name, name) if topology is not None else name
            )
            if representative in physical:
                size, mode, digest = physical[representative]
                if size > min(limits.max_file_bytes, limits.max_total_bytes - total):
                    raise RetainedProjectInputError("Retained inputs exceed byte bound")
            else:
                size, mode, digest = read(
                    root,
                    name,
                    min(limits.max_file_bytes, limits.max_total_bytes - total),
                    access=access,
                    windows_executable=name in executable_set,
                )
                physical[name] = (size, mode, digest)
            total += size
            role = next(
                role
                for prefix, role in roots.items()
                if name == prefix or name.startswith(prefix + "/")
            )
            target = None
            if mode == 0o120000:
                if name in executable_set:
                    raise RetainedProjectInputError(
                        "Retained executable path must name an ordinary file"
                    )
                target = _link_bytes(root, name, size, access).decode("utf-8")
            elif name in executable_set and mode != 0o755:
                raise RetainedProjectInputError(
                    "Retained executable path lacks native execute permission"
                )
            members.append(
                RetainedProjectMember(
                    name,
                    size,
                    mode,
                    digest,
                    role,
                    target,
                    topology[0].get(name) if topology is not None else None,
                )
            )
        if topology is not None and _hardlink_topology(root, names, access) != topology:
            raise RetainedProjectInputError(
                "Retained hard link topology changed during discovery"
            )
        manifest = RetainedProjectManifest(
            selected, tuple(members), limits, directories, tree_policy=tree_policy
        )
        _revalidate_inputs(root, manifest, access, read)
        return manifest


def verify_retained_project_inputs(
    root: Path, manifest: RetainedProjectManifest
) -> None:
    """Reject any extra, missing, redirected or changed input, including empty dirs."""
    root = _root(root)
    # Reuse only bounded pure path parsing within this verification. All file
    # contents, membership and directory identities are still observed afresh.
    lexical_budget = min(32 * 1024**2, manifest.limits.max_entries * 4096)
    with _directory_access(root, lexical_cache_bytes=lexical_budget) as access:
        _verify_inputs(root, manifest, access)


def _verify_inputs(root, manifest, access):
    _revalidate_inputs(root, manifest, access, _stream)


def _revalidate_inputs(root, manifest, access, read):
    allow_links = any(m.symlink_target is not None for m in manifest.members)
    opening = _HardlinkObservation() if manifest.tree_policy is not None else None
    names, directories = _inventory(
        root,
        manifest.roots,
        manifest.limits.max_entries,
        allow_internal_symlinks=allow_links,
        access=access,
        observe=opening.observe if opening is not None else None,
    )
    if (
        names != tuple(m.path for m in manifest.members)
        or directories != manifest.directories
    ):
        raise RetainedProjectInputError("Retained input inventory changed")
    topology = None
    if opening is not None:
        topology = opening.finish()
        del opening  # Release group-name lists; only aliases and stamps remain.
        expected = {
            m.path: m.hardlink_target
            for m in manifest.members
            if m.hardlink_target is not None
        }
        if topology[0] != expected:
            raise RetainedProjectInputError("Retained hard link topology changed")
    for member in manifest.members:
        if member.hardlink_target is not None:
            # The complete inode group shares its verified representative bytes.
            continue
        if read(
            root,
            member.path,
            member.size,
            access=access,
            windows_executable=member.mode == 0o755,
        ) != (
            member.size,
            member.mode,
            member.sha256,
        ):
            raise RetainedProjectInputError(
                "Retained input bytes or executable mode changed"
            )
    if _inventory(
        root,
        manifest.roots,
        manifest.limits.max_entries,
        allow_internal_symlinks=allow_links,
        access=access,
    ) != (
        names,
        directories,
    ):
        raise RetainedProjectInputError(
            "Retained inventory changed during verification"
        )

    if topology is not None and _hardlink_topology(root, names, access) != topology:
        raise RetainedProjectInputError(
            "Retained hard link topology changed during verification"
        )
    for member in manifest.members:
        if member.hardlink_target is not None:
            continue
        if read(
            root,
            member.path,
            member.size,
            access=access,
            windows_executable=member.mode == 0o755,
        ) != (member.size, member.mode, member.sha256):
            raise RetainedProjectInputError(
                "Retained input bytes or mode changed during verification"
            )


def capture_retained_project_inputs(
    root: Path, manifest: RetainedProjectManifest, destination: Path
) -> Path:
    """Capture to a new private snapshot: ``blobs/<sha256>`` and ``tree/<path>``.

    Never reuse caller-controlled blobs or hardlink runnable files to CAS. All tree
    files are read-only, and content is rechecked before returning. Execution owners
    must still verify inputs after execution; permissions are not a trust boundary.
    """
    root = _root(root)
    destination = destination.absolute()
    require_safe_directory(destination.parent)
    if destination.exists() or destination.is_symlink():
        raise RetainedProjectInputError("Retained snapshot destination already exists")
    if destination == root or root in destination.parents:
        raise RetainedProjectInputError("Retained snapshot must be outside source root")
    verify_retained_project_inputs(root, manifest)
    temporary = Path(tempfile.mkdtemp(prefix=".retained-", dir=destination.parent))
    try:
        blobs = temporary / "blobs"
        tree = temporary / "tree"
        blobs.mkdir()
        tree.mkdir()
        if manifest.tree_policy is not None and manifest.tree_policy.case_sensitive:
            _require_case_sensitive(tree)
        for directory in manifest.directories:
            (tree / directory).mkdir(parents=True, exist_ok=True)
        with _directory_access(root) as access:
            for member in manifest.members:
                if member.hardlink_target is not None:
                    continue  # A canonical representative supplies the CAS bytes.
                blob = blobs / member.sha256
                with tempfile.TemporaryFile(dir=temporary) as stream:
                    if _stream(
                        root,
                        member.path,
                        member.size,
                        stream,
                        access=access,
                        windows_executable=member.mode == 0o755,
                    ) != (
                        member.size,
                        member.mode,
                        member.sha256,
                    ):
                        raise RetainedProjectInputError(
                            "Retained input changed while capturing"
                        )
                    stream.seek(0)
                    if not blob.exists():
                        with blob.open("xb") as target:
                            shutil.copyfileobj(stream, target, _CHUNK)
                        blob.chmod(0o444)
                target = tree / member.path
                target.parent.mkdir(parents=True, exist_ok=True)
                if (
                    member.symlink_target is not None
                    or member.hardlink_target is not None
                ):
                    continue  # Materialize links after every ordinary input is copied.
                with blob.open("rb") as source, target.open("xb") as output:
                    shutil.copyfileobj(source, output, _CHUNK)
                target.chmod(0o555 if member.mode == 0o755 else 0o444)
        for member in manifest.members:
            if member.hardlink_target is not None:
                os.link(tree / member.hardlink_target, tree / member.path)
        by_path = {member.path: member for member in manifest.members}
        destinations: dict[str, str] = {}
        for member in manifest.members:
            current = member.path
            chain = []
            while (
                current in by_path
                and by_path[current].symlink_target is not None
                and current not in destinations
            ):
                chain.append(current)
                current = by_path[current].symlink_destination
            terminal = destinations.get(current, current)
            destinations.update((name, terminal) for name in chain)
        for member in manifest.members:
            if member.symlink_target is not None:
                (tree / member.path).symlink_to(
                    member.symlink_target,
                    target_is_directory=destinations[member.path]
                    in manifest.directories,
                )
        verify_retained_project_inputs(root, manifest)
        verify_retained_project_inputs(tree, manifest)
        with _directory_access(temporary) as access:
            for digest, size in {m.sha256: m.size for m in manifest.members}.items():
                if _stream(temporary, "blobs/" + digest, size, access=access) != (
                    size,
                    0o644,
                    digest,
                ):
                    raise RetainedProjectInputError(
                        "Retained CAS blob changed during capture"
                    )
        # Atomic no-replacement reservation; no rename-over-existing-directory race.
        destination.mkdir(mode=0o700)
        try:
            for name in ("blobs", "tree"):
                (temporary / name).rename(destination / name)
        except BaseException:
            _remove_tree(destination)
            raise
        return destination / "tree"
    finally:
        _remove_tree(temporary)
