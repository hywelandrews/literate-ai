"""Shared file-custody, format-magic, process, and graph helpers for observation."""

from __future__ import annotations

import hashlib
import os
import shutil
import stat
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TypeVar

from literate_ai._filesystem import (
    UnsafeFilesystemPathError,
    require_safe_directory,
    stat_is_link_or_reparse,
)

from .types import DependencyObservationError, HostDependencyObservation

_T = TypeVar("_T")

_MACHO_MAGICS = {
    b"\xca\xfe\xba\xbe",
    b"\xbe\xba\xfe\xca",
    b"\xcf\xfa\xed\xfe",
    b"\xfe\xed\xfa\xcf",
    b"\xce\xfa\xed\xfe",
    b"\xfe\xed\xfa\xce",
    b"\xca\xfe\xba\xbf",
    b"\xbf\xba\xfe\xca",
}

_MAX_OBSERVED_FILES = 100_000

_MAX_TOOL_OUTPUT = 16 * 1024 * 1024


def _facade_attr(name: str, default: _T) -> _T:
    """Resolve patchable facade attributes through ``observation`` when loaded."""

    facade = sys.modules.get(f"{__package__}.observation")
    if facade is None:
        return default
    return getattr(facade, name, default)


def _ordered_unique(values: Sequence[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(values))


def _explicit_library_roots(roots):
    selected = tuple(Path(root) for root in roots)
    if len(selected) > 128 or any(
        not root.is_absolute() or ".." in root.parts for root in selected
    ):
        raise ValueError("native library roots must be bounded absolute paths")
    return tuple(dict.fromkeys(selected))


def _run_bounded_tool(
    tool: Path,
    arguments: Sequence[str],
    *,
    code: str,
    allowed_returncodes: frozenset[int] = frozenset({0}),
) -> str:
    from literate_ai.adapters.builders import BuildError, run_bounded_process

    if not tool.is_absolute() or tool.is_symlink() or not tool.is_file():
        raise DependencyObservationError(
            "dependencies.inspector-unsafe",
            "dependency inspector must be an absolute non-symlink file",
        )
    max_output = _facade_attr("_MAX_TOOL_OUTPUT", _MAX_TOOL_OUTPUT)
    environment = {"LC_ALL": "C", "LANG": "C"}
    for name in ("SystemRoot", "WINDIR"):
        if value := os.environ.get(name):
            environment[name] = value
    tool_identity = _file_digest(tool)
    try:
        completed = run_bounded_process(
            [str(tool), *arguments],
            cwd=None,
            environment=environment,
            timeout_seconds=30,
            stdout_limit_bytes=max_output,
            stderr_limit_bytes=max_output,
            error_prefix=code,
            terminate_descendants=True,
            trace=False,
        )
    except (OSError, BuildError) as exc:
        raise DependencyObservationError(
            code, f"dependency inspector {tool} could not complete"
        ) from exc
    if _file_digest(tool) != tool_identity:
        raise DependencyObservationError(
            "dependencies.inspector-changed",
            f"dependency inspector {tool} changed while it was executing",
        )
    output = completed.stdout + completed.stderr
    if completed.returncode not in allowed_returncodes or len(output) > max_output:
        raise DependencyObservationError(
            code, f"dependency inspector {tool} rejected a required image"
        )
    try:
        return output.decode("utf-8")
    except UnicodeError as exc:
        raise DependencyObservationError(
            f"{code}.output-invalid",
            f"dependency inspector {tool} emitted non-UTF-8 output",
        ) from exc


def _resolved_bound_tool(name: str) -> Path:
    found = shutil.which(name)
    if found is None:
        raise DependencyObservationError(
            "dependencies.inspector-missing",
            f"required dependency inspector {name!r} is unavailable",
        )
    try:
        path = Path(found).resolve(strict=True)
    except OSError as exc:
        raise DependencyObservationError(
            "dependencies.inspector-unsafe",
            f"required dependency inspector {name!r} cannot be resolved",
        ) from exc
    if not path.is_absolute() or path.is_symlink() or not path.is_file():
        raise DependencyObservationError(
            "dependencies.inspector-unsafe",
            f"required dependency inspector {name!r} is not a safe exact file",
        )
    return path


def _normalized_observation(
    components: Sequence[Mapping[str, object]], edges: Sequence[tuple[str, str]]
) -> HostDependencyObservation:
    by_ref: dict[str, dict[str, object]] = {}
    for raw in components:
        component = dict(raw)
        ref = component.get("bom-ref")
        if not isinstance(ref, str) or not ref:
            raise DependencyObservationError(
                "dependencies.observation-ref-invalid",
                "observed component lacks a BOM reference",
            )
        existing = by_ref.get(ref)
        if existing is not None and existing != component:
            raise DependencyObservationError(
                "dependencies.observation-ref-conflict",
                "observed BOM reference has conflicting facts",
            )
        by_ref[ref] = component
    return HostDependencyObservation(
        tuple(by_ref[ref] for ref in sorted(by_ref)), tuple(sorted(set(edges)))
    )


def _native_dependency_edges(
    root_ref: str,
    *,
    refs: Mapping[str, str],
    direct_seed_paths: Sequence[str] | set[str],
    image_edges: Sequence[tuple[str, str]],
    native_owners: Mapping[str, str],
    launcher_runtime_edges: Sequence[tuple[str, str]],
) -> tuple[tuple[str, str], ...]:
    """Keep inspection seeds distinct from logical direct-root dependencies."""

    required_paths = {
        *direct_seed_paths,
        *(path for edge in image_edges for path in edge),
        *native_owners,
        *(native for _owner, native in launcher_runtime_edges),
    }
    missing = sorted(required_paths - refs.keys())
    if missing:
        raise DependencyObservationError(
            "dependencies.native-edge-target-missing",
            "native dependency edge references an unobserved image: "
            + ", ".join(missing),
        )
    edges = {(root_ref, refs[path]) for path in direct_seed_paths}
    edges.update(
        (refs[source], refs[target])
        for source, target in image_edges
        if source != target
    )
    edges.update((owner, refs[native]) for native, owner in native_owners.items())
    edges.update((owner, refs[native]) for owner, native in launcher_runtime_edges)
    return tuple(sorted(edges))


def _file_component(
    path: Path, ref: str, *, name: str, scopes: Sequence[str]
) -> dict[str, object]:
    digest = _file_digest(path).removeprefix("sha256:")
    return {
        "type": "file",
        "bom-ref": ref,
        "name": name,
        "version": f"sha256-{digest}",
        "hashes": [{"alg": "SHA-256", "content": digest}],
        "properties": [
            {"name": "literate-ai:dependency-kind", "value": "toolchain"},
            *(
                {"name": "literate-ai:dependency-scope", "value": scope}
                for scope in sorted(set(scopes))
            ),
            {"name": "literate-ai:launcher-path", "value": str(path)},
        ],
    }


def _file_component_ref(path: Path, *, prefix: str) -> str:
    digest = _file_digest(path).removeprefix("sha256:")
    return f"urn:literate-ai:{prefix}:{digest}"


def _artifact_root(build: Mapping[str, object]) -> Path:
    value = build.get("artifact_path")
    if not isinstance(value, str):
        raise DependencyObservationError(
            "dependencies.artifact-path-missing", "build result omits its artifact path"
        )
    path = Path(value)
    if path.is_symlink() or not path.is_dir():
        raise DependencyObservationError(
            "dependencies.artifact-path-invalid",
            "build artifact path is unsafe or missing",
        )
    return path.resolve()


def _explicit_artifact_files(files):
    if files is None:
        return None
    if (
        not isinstance(files, Sequence)
        or not 0 <= len(files) <= 4096
        or any(
            not isinstance(path, Path) or not path.is_absolute() or ".." in path.parts
            for path in files
        )
        or len(set(files)) != len(files)
    ):
        raise ValueError("native artifact selection must contain unique absolute paths")
    return tuple(files)


def _native_artifact_files(root, selected, predicate):
    if selected is None:
        return tuple(path for path in _regular_tree_files(root) if predicate(path))
    for path in selected:
        try:
            if not path.is_relative_to(root):
                raise ValueError("selected native artifact escapes its artifact root")
            require_safe_directory(path.parent)
            node = path.lstat()
            if (
                stat_is_link_or_reparse(node)
                or not stat.S_ISREG(node.st_mode)
                or not predicate(path)
            ):
                raise ValueError(
                    "selected native artifact is unsafe or has the wrong format"
                )
        except (OSError, ValueError, UnsafeFilesystemPathError) as exc:
            raise DependencyObservationError(
                "dependencies.artifact-selection-invalid",
                "selected native artifact is missing, unsafe or has the wrong format",
            ) from exc
    return selected


def _regular_tree_files(root: Path) -> tuple[Path, ...]:
    result: list[Path] = []
    for path in root.rglob("*"):
        if len(result) >= _MAX_OBSERVED_FILES:
            raise DependencyObservationError(
                "dependencies.file-limit", "dependency observation file limit exceeded"
            )
        if path.is_symlink():
            raise DependencyObservationError(
                "dependencies.symlink-unsupported",
                "dependency observation rejects symlinks",
            )
        if path.is_file():
            result.append(path)
    return tuple(sorted(result))


def _is_elf(path: Path) -> bool:
    return _stable_file_bytes(path, limit=4) == b"\x7fELF"


def _is_pe(path: Path) -> bool:
    dos_header = _stable_file_bytes(path, limit=0x40)
    if dos_header[:2] != b"MZ" or len(dos_header) < 0x40:
        return False
    offset = int.from_bytes(dos_header[0x3C:0x40], "little")
    if offset < 0x40:
        return False
    return _stable_file_bytes(path, offset=offset, limit=4) == b"PE\x00\x00"


def _is_macho(path: Path) -> bool:
    return _stable_file_bytes(path, limit=4) in _MACHO_MAGICS


def is_host_native_executable(path: Path) -> bool:
    """Return whether exact file bytes use this host's executable format."""

    if sys.platform == "darwin":
        return _is_macho(path)
    if sys.platform.startswith(("linux", "freebsd")):
        return _is_elf(path)
    if sys.platform in {"win32", "cygwin"}:
        return _is_pe(path)
    return False


def _resolve_command(command: Sequence[str]) -> Path:
    if not command or not isinstance(command[0], str) or not command[0]:
        raise DependencyObservationError(
            "dependencies.command-invalid", "dependency observation command is invalid"
        )
    found = shutil.which(command[0])
    if found is None:
        raise DependencyObservationError(
            "dependencies.command-missing",
            f"required command {command[0]!r} is unavailable",
        )
    path = Path(found).resolve()
    if not path.is_file():
        raise DependencyObservationError(
            "dependencies.command-invalid",
            f"required command {command[0]!r} is not a file",
        )
    return path


def _resolve_non_symlink_tool(name: str, *, path: str | None = None) -> Path:
    found = shutil.which(name, path=path)
    if found is None:
        raise DependencyObservationError(
            "dependencies.inspector-missing",
            f"required inspector {name!r} is unavailable",
        )
    configured = Path(found)
    if (
        not configured.is_absolute()
        or configured.is_symlink()
        or not configured.is_file()
    ):
        raise DependencyObservationError(
            "dependencies.inspector-unsafe",
            f"required inspector {name!r} must be an absolute non-symlink file",
        )
    return configured


def _symlink_chain_snapshot(
    path: Path,
) -> tuple[tuple[str, str, tuple[int, int, int, int, int]], ...]:
    """Capture every stable symlink encountered by an absolute loader path."""

    pending = [path]
    inspected_paths: set[str] = set()
    symlinks: dict[str, tuple[str, tuple[int, int, int, int, int]]] = {}
    while pending:
        candidate = pending.pop()
        candidate_key = os.path.normpath(str(candidate))
        if candidate_key in inspected_paths:
            continue
        inspected_paths.add(candidate_key)
        prefix = Path(candidate.anchor)
        for part in candidate.parts[1:]:
            prefix /= part
            observed = os.lstat(prefix)
            if not stat.S_ISLNK(observed.st_mode):
                continue
            target = os.readlink(prefix)
            symlinks[str(prefix)] = (target, _stat_identity(observed))
            target_path = Path(target)
            if not target_path.is_absolute():
                target_path = prefix.parent / target_path
            pending.append(Path(os.path.abspath(target_path)))
    return tuple(
        (link_path, target, identity)
        for link_path, (target, identity) in sorted(symlinks.items())
    )


def _file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    chunks = _stable_file_chunks(path)
    try:
        for chunk in chunks:
            digest.update(chunk)
    finally:
        chunks.close()
    return "sha256:" + digest.hexdigest()


def _stable_file_bytes(
    path: Path, *, offset: int = 0, limit: int | None = None
) -> bytes:
    chunks = _stable_file_chunks(path, offset=offset, limit=limit)
    try:
        return b"".join(chunks)
    finally:
        chunks.close()


def _stable_file_chunks(path: Path, *, offset: int = 0, limit: int | None = None):
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise ValueError("offset must be a non-negative integer")
    if limit is not None and (
        isinstance(limit, bool) or not isinstance(limit, int) or limit < 0
    ):
        raise ValueError("limit must be a non-negative integer or None")
    flags = os.O_RDONLY
    flags |= getattr(os, "O_CLOEXEC", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0)
    flags |= getattr(os, "O_BINARY", 0)
    flags |= getattr(os, "O_NONBLOCK", 0)
    try:
        path_before = os.stat(path, follow_symlinks=False)
        if not stat.S_ISREG(path_before.st_mode):
            raise DependencyObservationError(
                "dependencies.file-unsafe",
                f"dependency evidence path is not a regular file: {path}",
            )
        descriptor = os.open(path, flags)
    except OSError as exc:
        raise DependencyObservationError(
            "dependencies.file-unreadable",
            f"cannot securely open dependency evidence path {path}",
        ) from exc
    try:
        descriptor_before = os.fstat(descriptor)
        if not stat.S_ISREG(descriptor_before.st_mode) or (
            _stat_binding_identity(path_before)
            != _stat_binding_identity(descriptor_before)
        ):
            raise DependencyObservationError(
                "dependencies.file-changed",
                f"dependency evidence path changed while opening: {path}",
            )
        if offset:
            os.lseek(descriptor, offset, os.SEEK_SET)
        remaining = limit
        expected = max(0, descriptor_before.st_size - offset) if limit is None else None
        count = 0
        while True:
            if remaining == 0:
                break
            chunk = os.read(
                descriptor,
                min(1024 * 1024, remaining)
                if remaining is not None
                else min(1024 * 1024, expected - count + 1),
            )
            if not chunk:
                break
            count += len(chunk)
            if expected is not None and count > expected:
                raise DependencyObservationError(
                    "dependencies.file-changed",
                    f"dependency evidence path grew while reading: {path}",
                )
            yield chunk
            if remaining is not None:
                remaining -= len(chunk)
        descriptor_after = os.fstat(descriptor)
        path_after = os.stat(path, follow_symlinks=False)
        if (
            (expected is not None and count != expected)
            or _stat_identity(descriptor_after) != _stat_identity(descriptor_before)
            or _stat_identity(path_after) != _stat_identity(path_before)
            or _stat_binding_identity(path_after)
            != _stat_binding_identity(descriptor_after)
        ):
            raise DependencyObservationError(
                "dependencies.file-changed",
                f"dependency evidence path changed while reading: {path}",
            )
    except OSError as exc:
        raise DependencyObservationError(
            "dependencies.file-unreadable",
            f"cannot securely read dependency evidence path {path}",
        ) from exc
    finally:
        os.close(descriptor)


def _stat_identity(value: os.stat_result) -> tuple[int, int, int, int, int]:
    return (
        value.st_dev,
        value.st_ino,
        value.st_size,
        value.st_mtime_ns,
        value.st_ctime_ns,
    )


def _stat_binding_identity(value: os.stat_result) -> tuple[int, int, int, int]:
    """Return fields whose path-stat and fd-stat meanings are interoperable.

    Windows may report slightly different ``st_ctime_ns`` values for the same file
    through ``stat`` and ``fstat``.  The full identity remains valuable when two
    observations use the same API, while device, inode, size, and modification time
    provide the cross-handle binding.
    """

    return (value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns)


def _require_tool(name: str, *, code: str) -> None:
    if shutil.which(name) is None:
        raise DependencyObservationError(
            code, f"required dependency inspector {name!r} is unavailable"
        )
