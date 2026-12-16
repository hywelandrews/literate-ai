"""Read-only containment decisions for older initialized projects.

This is a consumer of producer provenance, not a migration writer. Historical
membership and matching bytes describe provenance; neither grants move authority.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any

from literate_ai._filesystem import (
    cross_api_ctime_ns,
    require_safe_directory,
    stat_is_link_or_reparse,
)
from literate_ai._lazy import load_symbol, load_symbols
from literate_ai.adapters.builders._process import run_bounded_process
from literate_ai.adapters.update_merge import UpdateBases
from literate_ai.contracts import (
    CatalogImportsFile,
    ContentIdentity,
    ProjectInitializationBaseline,
    ProjectInitializationOrigin,
    canonical_identity,
)
from literate_ai.contracts.catalog_imports import CATALOG_IMPORTS_SCHEMA
from literate_ai.contracts.paths import canonical_relative_posix_path
from literate_ai.projects import ProjectConfigurationStore

PLAN_SCHEMA = "literate-ai/project-layout-plan@1"
_MAX_ENTRIES = 8192
_MAX_OBSERVATION_ENTRIES = 65536
_MAX_FILE_BYTES = 16 * 1024 * 1024
_MAX_TOTAL_BYTES = 64 * 1024 * 1024
_MAX_STREAM_FILE_BYTES = 512 * 1024 * 1024
_MAX_STREAM_TOTAL_BYTES = 4 * 1024 * 1024 * 1024
_STREAM_CHUNK_BYTES = 256 * 1024
_AUTHORITY_REVIEWED_MARKER = b"<!-- literate-ai:authority-reviewed "
_DISPOSABLE_OBSERVATION_DIRS = frozenset(
    {
        "_build",
        "generated",
        ".litai-venv",
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
        ".tox",
    }
)
_ROOT_ADAPTERS = frozenset(
    {
        "AGENT.md",
        "AGENTS.md",
        "CLAUDE.md",
        ".cursor/rules/literate-ai.mdc",
        "agents/openai.yaml",
    }
)
_SHARED = _ROOT_ADAPTERS | {".gitignore", "CHANGELOG.md", "README.md", "Makefile"}
_ROOT_FIELDS = (
    "component_roots",
    "flavor_roots",
    "skill_roots",
    "workflow_roots",
    "routing_roots",
    "mcp_roots",
    "documentation_roots",
)
_PRODUCERS = {
    "initialization-origin.json": "initialization",
    "initialization-baseline.json": "initialization",
    "imports.json": "catalog import",
    "update-bases.json": "template/catalog update",
    "repository-parent.json": "repository lineage",
    "repository-lineage.json": "repository lineage",
    "conversion-authority.json": "conversion authority",
    "harness-inventory.json": "native harness inventory",
    "legacy-harness-baseline.json": "native harness baseline",
    "legacy-wrapper-parity.json": "retained parity",
    "legacy-lift-shift.json": "retained layout",
}


class ProjectLayoutPlanError(ValueError):
    def __init__(self, suffix: str, message: str) -> None:
        self.code = "project.layout." + suffix
        self.message = message
        super().__init__(message)


def _fail(suffix: str, message: str) -> None:
    raise ProjectLayoutPlanError(suffix, message)


def _stamp(value: os.stat_result) -> tuple[int, ...]:
    return (
        value.st_dev,
        value.st_ino,
        value.st_mode,
        value.st_size,
        value.st_mtime_ns,
        cross_api_ctime_ns(value),
        value.st_nlink,
    )


def _is_protected_observation_path(relative: str) -> bool:
    """Return True for authority, coordination, or root-integration paths.

    Protected paths are never skipped even when listed in `.gitignore`.
    """
    if (
        relative == "literate.project.json"
        or relative == ".literate"
        or relative.startswith(".literate/")
        or relative == "litai"
        or relative.startswith("litai/")
        or relative in _SHARED
        or any(shared.startswith(relative + "/") for shared in _SHARED)
    ):
        return True
    basename = relative.rsplit("/", 1)[-1]
    return (
        (basename.startswith(".component.") and basename.endswith(".write.lock"))
        or basename
        in {
            "component.lock.json",
            "component.resolution-audit.json",
            "literate.release.json",
            "literate.test.json",
            "literate.workers.json",
        }
        or (
            basename.startswith("component.resolution-audit.")
            and basename.endswith(".json")
        )
    )


def _git_environment() -> dict[str, str]:
    environment = {
        key: value for key, value in os.environ.items() if not key.startswith("GIT_")
    }
    environment.update(
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_OPTIONAL_LOCKS="0",
        GIT_ALLOW_PROTOCOL="",
        GIT_NO_LAZY_FETCH="1",
        GIT_NO_REPLACE_OBJECTS="1",
    )
    return environment


def _has_safe_git_marker(root: Path) -> bool:
    original_device = _directory_device(root)
    for ancestor in (root, *root.parents):
        # The sanitized Git environment uses its default mount boundary.
        # An ancestor outside that discovery namespace cannot supply authority.
        if _directory_device(ancestor) != original_device:
            break
        try:
            marker = (ancestor / ".git").lstat()
        except FileNotFoundError:
            continue
        if stat_is_link_or_reparse(marker) or not (
            stat.S_ISREG(marker.st_mode) or stat.S_ISDIR(marker.st_mode)
        ):
            _fail("git_unavailable", "Git administration is redirected or unsafe")
        return True
    return False


def _git_ignored_entries(
    root: Path,
) -> tuple[frozenset[str], frozenset[str]] | None:
    """Return untracked gitignored `(dirs, files)` relative to `root`, or None."""
    if not _has_safe_git_marker(root):
        return None
    process = run_bounded_process(
        [
            "git",
            "--no-optional-locks",
            "-c",
            "core.fsmonitor=false",
            "-c",
            "core.untrackedCache=false",
            "-C",
            str(root),
            "ls-files",
            "--others",
            "--ignored",
            "--exclude-standard",
            "--directory",
            "-z",
        ],
        cwd=root,
        environment=_git_environment(),
        timeout_seconds=15,
        stdout_limit_bytes=16 * 1024 * 1024,
        stderr_limit_bytes=8192,
        error_prefix="layout_git",
        trace=False,
        terminate_descendants=True,
    )
    if process.returncode != 0:
        return None
    ignored_dirs: set[str] = set()
    ignored_files: set[str] = set()
    for raw in process.stdout.split(b"\0"):
        if not raw:
            continue
        try:
            entry = raw.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            continue
        if entry.endswith("/"):
            relative = entry.rstrip("/")
            if relative and not _is_protected_observation_path(relative):
                ignored_dirs.add(relative)
        elif not _is_protected_observation_path(entry):
            ignored_files.add(entry)
    return frozenset(ignored_dirs), frozenset(ignored_files)


def _git_has_tracked_files(root: Path, relative: str) -> bool:
    process = run_bounded_process(
        [
            "git",
            "--no-optional-locks",
            "-c",
            "core.fsmonitor=false",
            "-c",
            "core.untrackedCache=false",
            "-C",
            str(root),
            "ls-files",
            "-z",
            "--",
            relative,
        ],
        cwd=root,
        environment=_git_environment(),
        timeout_seconds=15,
        stdout_limit_bytes=64 * 1024,
        stderr_limit_bytes=8192,
        error_prefix="layout_git",
        trace=False,
        terminate_descendants=True,
    )
    if process.returncode != 0:
        return True
    return bool(process.stdout)


def _capture(
    root: Path,
    *,
    selected_scopes: tuple[str, ...] | None = None,
    skip_gitignored: bool | None = None,
    stream_scopes: frozenset[str] = frozenset(),
) -> tuple[dict[str, dict[str, Any]], dict[str, bytes]]:
    """Bound a no-follow observation, including unknown and special members."""
    if selected_scopes is not None:
        for scope in selected_scopes:
            canonical_relative_posix_path(scope, label="curated layout scope")

    def selected(relative):
        return selected_scopes is None or any(
            relative == scope
            or relative.startswith(scope + "/")
            or scope.startswith(relative + "/")
            for scope in selected_scopes
        )

    def in_stream_scope(relative: str) -> bool:
        return bool(stream_scopes) and any(
            relative == scope or relative.startswith(scope + "/")
            for scope in stream_scopes
        )

    def is_required_authority(relative: str) -> bool:
        if relative in {"literate.project.json", "litai/literate.project.json"}:
            return True
        for meta_prefix in (".literate/", "litai/.literate/"):
            if relative.startswith(meta_prefix):
                # Direct top-level producer records under `.literate/<record>` are
                # required authority (bounded by `_MAX_FILE_BYTES` and
                # `_MAX_TOTAL_BYTES`). Nested historical archive trees such as
                # `.literate/retained-scope-refresh/` or `.literate/pilots/` are
                # observed via O(1)-memory streaming SHA-256 without counting
                # against the 64 MiB in-memory authority budget.
                return "/" not in relative[len(meta_prefix) :]
        return selected_scopes is not None and not in_stream_scope(relative)

    entry_limit = (
        _MAX_ENTRIES if selected_scopes is not None else _MAX_OBSERVATION_ENTRIES
    )
    effective_skip = (
        selected_scopes is None if skip_gitignored is None else skip_gitignored
    )
    git_ignored = _git_ignored_entries(root) if effective_skip else None
    observations: dict[str, dict[str, Any]] = {}
    contents: dict[str, bytes] = {}
    authority_bytes = 0
    retained_bytes = 0
    streamed_bytes = 0
    device = root.lstat().st_dev
    pending = [root]
    while pending:
        directory = pending.pop()
        require_safe_directory(directory)
        if directory != root and os.path.lexists(directory / ".git"):
            git_marker = (directory / ".git").lstat()
            if stat_is_link_or_reparse(git_marker):
                _fail("path_unsafe", "Git administration is redirected")
            relative = directory.relative_to(root).as_posix()
            observations[relative]["kind"] = "git-boundary"
            observations[relative]["git_marker_stamp"] = _stamp(git_marker)
            continue
        before = directory.lstat()
        with os.scandir(directory) as entries:
            children = []
            aliases: set[str] = set()
            scanned = 0
            for entry in entries:
                scanned += 1
                if selected_scopes is not None and scanned > _MAX_ENTRIES:
                    _fail("entry_limit", "curated directory census exceeds entry limit")
                if len(observations) + len(children) >= entry_limit:
                    _fail("entry_limit", "containment observation exceeds entry limit")
                alias = unicodedata.normalize("NFC", entry.name.casefold())
                if alias in aliases:
                    _fail("path_alias", "containment paths have a portable alias")
                aliases.add(alias)
                if directory == root and entry.name == ".git":
                    if stat_is_link_or_reparse(entry.stat(follow_symlinks=False)):
                        _fail("path_unsafe", "Git administration is redirected")
                    continue
                relative = (directory / entry.name).relative_to(root).as_posix()
                if effective_skip and not _is_protected_observation_path(relative):
                    is_cargo_target = (
                        entry.name == "target"
                        and (directory / "Cargo.toml").is_file()
                        and not (directory / "Cargo.toml").is_symlink()
                        and (
                            git_ignored is None
                            or relative in git_ignored[0]
                            or not _git_has_tracked_files(root, relative)
                        )
                    )
                    if (
                        entry.name in _DISPOSABLE_OBSERVATION_DIRS
                        or (git_ignored is not None and relative in git_ignored[0])
                        or is_cargo_target
                    ):
                        entry_stat = (directory / entry.name).lstat()
                        if (
                            stat_is_link_or_reparse(entry_stat)
                            or entry_stat.st_dev != device
                        ):
                            _fail(
                                "path_unsafe",
                                f"containment member is redirected: {relative}",
                            )
                        if stat.S_ISDIR(entry_stat.st_mode):
                            continue
                    elif git_ignored is not None and relative in git_ignored[1]:
                        entry_stat = (directory / entry.name).lstat()
                        if (
                            stat_is_link_or_reparse(entry_stat)
                            or entry_stat.st_dev != device
                        ):
                            _fail(
                                "path_unsafe",
                                f"containment member is redirected: {relative}",
                            )
                        if stat.S_ISREG(entry_stat.st_mode):
                            continue
                if selected(relative):
                    children.append(entry.name)
        for name in sorted(children):
            path = directory / name
            relative = path.relative_to(root).as_posix()
            canonical_relative_posix_path(relative, label="containment member")
            named = path.lstat()
            if stat_is_link_or_reparse(named) or named.st_dev != device:
                _fail("path_unsafe", f"containment member is redirected: {relative}")
            record: dict[str, Any] = {
                "kind": "directory" if stat.S_ISDIR(named.st_mode) else "file",
                "mode": stat.S_IMODE(named.st_mode),
                "stamp": _stamp(named),
            }
            if stat.S_ISDIR(named.st_mode):
                pending.append(path)
            elif stat.S_ISREG(named.st_mode) and named.st_nlink == 1:
                required = is_required_authority(relative)
                retain = required or (
                    named.st_size <= _MAX_FILE_BYTES
                    and retained_bytes + named.st_size <= _MAX_TOTAL_BYTES
                )
                file_limit = _MAX_FILE_BYTES if required else _MAX_STREAM_FILE_BYTES
                if (
                    named.st_size > file_limit
                    or (required and authority_bytes + named.st_size > _MAX_TOTAL_BYTES)
                    or streamed_bytes + named.st_size > _MAX_STREAM_TOTAL_BYTES
                ):
                    _fail("byte_limit", "containment observation exceeds byte limit")
                fd = os.open(
                    path,
                    os.O_RDONLY
                    | getattr(os, "O_NOFOLLOW", 0)
                    | getattr(os, "O_NONBLOCK", 0)
                    | getattr(os, "O_BINARY", 0),
                )
                try:
                    opened = os.fstat(fd)
                    if not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1:
                        _fail(
                            "path_unsafe",
                            f"containment member is not direct: {relative}",
                        )
                    if retain:
                        with os.fdopen(fd, "rb", closefd=False) as stream:
                            content = stream.read(_MAX_FILE_BYTES + 1)
                        read_bytes = len(content)
                        digest = hashlib.sha256(content).hexdigest()
                        authority_reviewed = _AUTHORITY_REVIEWED_MARKER in content
                    else:
                        hasher = hashlib.sha256()
                        read_bytes = 0
                        authority_reviewed = False
                        overlap = len(_AUTHORITY_REVIEWED_MARKER) - 1
                        tail = b""
                        with os.fdopen(fd, "rb", closefd=False) as stream:
                            while True:
                                chunk = stream.read(_STREAM_CHUNK_BYTES)
                                if not chunk:
                                    break
                                read_bytes += len(chunk)
                                if read_bytes > _MAX_STREAM_FILE_BYTES:
                                    _fail(
                                        "byte_limit",
                                        "containment observation exceeds byte limit",
                                    )
                                hasher.update(chunk)
                                if not authority_reviewed:
                                    window = tail + chunk
                                    if _AUTHORITY_REVIEWED_MARKER in window:
                                        authority_reviewed = True
                                        tail = b""
                                    else:
                                        tail = window[-overlap:]
                        content = None
                        digest = hasher.hexdigest()
                    after = os.fstat(fd)
                    closing = path.lstat()
                    if (
                        _stamp(opened) != _stamp(after)
                        or _stamp(named) != _stamp(closing)
                        or (
                            opened.st_dev,
                            opened.st_ino,
                            opened.st_size,
                            opened.st_mtime_ns,
                        )
                        != (
                            named.st_dev,
                            named.st_ino,
                            named.st_size,
                            named.st_mtime_ns,
                        )
                        or read_bytes != named.st_size
                    ):
                        _fail(
                            "capture_changed", f"containment member changed: {relative}"
                        )
                finally:
                    os.close(fd)
                streamed_bytes += read_bytes
                if content is not None:
                    if required:
                        authority_bytes += read_bytes
                    retained_bytes += read_bytes
                    contents[relative] = content
                    record.update(
                        size=read_bytes,
                        identity="sha256:" + digest,
                    )
                else:
                    record.update(
                        size=read_bytes,
                        identity="sha256:" + digest,
                        authority_reviewed=authority_reviewed,
                    )
            else:
                _fail("path_unsafe", f"unsupported member topology: {relative}")
            observations[relative] = record
        if _stamp(before) != _stamp(directory.lstat()):
            _fail("capture_changed", "containment directory changed during capture")
    return observations, contents


def _json(contents: dict[str, bytes], relative: str) -> dict[str, Any]:
    if relative not in contents:
        _fail("provenance_missing", f"required producer record is missing: {relative}")
    try:

        def unique(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("duplicate JSON key")
                result[key] = value
            return result

        value = json.loads(contents[relative], object_pairs_hook=unique)
        if not isinstance(value, dict):
            raise ValueError("producer record must be an object")
        return value
    except (ValueError, UnicodeError) as exc:
        raise ProjectLayoutPlanError(
            "provenance_invalid", f"invalid producer record: {relative}"
        ) from exc


def _directory_device(path: Path) -> int:
    return path.lstat().st_dev


def _git_state(root: Path) -> dict[str, str] | None:
    # Git itself resolves the applicable worktree. A canonical project may be
    # nested in a larger repository; absence of a local marker is not absence
    # of index authority. Refuse an unreadable/redirected marker, rather than
    # treating failed discovery as an unversioned project.
    if not _has_safe_git_marker(root):
        return None
    environment = _git_environment()
    result = {}
    for label, arguments in (
        ("head", ["rev-parse", "--verify", "HEAD"]),
        ("index", ["ls-files", "--stage", "-z"]),
    ):
        process = run_bounded_process(
            [
                "git",
                "--no-optional-locks",
                "-c",
                "core.fsmonitor=false",
                "-c",
                "core.untrackedCache=false",
                "-C",
                str(root),
                *arguments,
            ],
            cwd=root,
            environment=environment,
            timeout_seconds=15,
            stdout_limit_bytes=8 * 1024 * 1024,
            stderr_limit_bytes=8192,
            error_prefix="layout_git",
            trace=False,
            terminate_descendants=True,
        )
        if process.returncode != 0:
            _fail("git_unavailable", "Git HEAD/index authority could not be inspected")
        result[label] = "sha256:" + hashlib.sha256(process.stdout).hexdigest()
    return result


@dataclass(frozen=True, slots=True)
class ProjectLayoutObservation:
    snapshot: object
    context: object
    inventory: dict
    observations: object
    contents: object
    update_bases: object | None = None


def plan_project_layout(start: Path) -> dict[str, Any]:
    """Return the public observation; captured bytes stay private."""
    return observe_project_layout(start).inventory


def _curated_canonical_scopes(snapshot, context, contents):
    # These are observation scopes ONLY, never ownership or permission to move.
    # Do not walk unrelated application output simply because litai exists.
    prefix = context.framework_root.relative_to(snapshot.root).as_posix()
    scopes = {prefix, *_SHARED, ".github/workflows", snapshot.definition.agent_skill}
    for field in _ROOT_FIELDS:
        scopes.update(getattr(snapshot.definition, field))
    protected = set()
    layout_path = prefix + "/.literate/legacy-lift-shift.json"
    harness_path = prefix + "/.literate/harness-inventory.json"
    implementation = None
    if layout_path in contents:
        from literate_ai.adapters.harness_tree import _validated_scope
        from literate_ai.adapters.retained_layout import resolve_structural_layout

        layout = resolve_structural_layout(snapshot.root, _json(contents, layout_path))
        implementation = layout.implementation_directory
        if harness_path not in contents:
            _fail("provenance_missing", "retained source scope is unavailable")
        paths, _excluded = _validated_scope(
            _json(contents, harness_path).get("source_scope")
        )
        for path in paths:
            physical = path if implementation == "." else implementation + "/" + path
            canonical_relative_posix_path(physical, label="retained application member")
            scopes.add(physical)
            protected.add(physical)
    for scope in scopes:
        canonical_relative_posix_path(scope, label="curated layout scope")
    return tuple(sorted(scopes)), frozenset(protected), implementation


def observe_project_layout(start: Path) -> ProjectLayoutObservation:
    """Return prospective file decisions; never acquire a writer lock or fetch."""
    selected = Path(start).absolute()
    require_safe_directory(selected if selected.is_dir() else selected.parent)
    snapshot = ProjectConfigurationStore.discover(selected)
    if snapshot is None:
        _fail("project_missing", "no project authority found")
    root = snapshot.root
    context = ProjectConfigurationStore.context(root)

    def capture_git():
        return (
            _git_state(root),
            _git_state(context.framework_root)
            if context.framework_root != root
            else None,
        )

    git_state, framework_git_state = capture_git()
    prefix = context.framework_root.relative_to(root).as_posix()
    prefix = "" if prefix == "." else prefix + "/"

    curated_scopes = None
    protected_application = frozenset()
    curated_implementation = None

    def capture():
        if curated_scopes is not None:
            return _capture(
                root,
                selected_scopes=curated_scopes,
                skip_gitignored=True,
                stream_scopes=protected_application,
            )
        nodes, data = _capture(context.framework_root)
        return (
            {prefix + path: value for path, value in nodes.items()},
            {prefix + path: value for path, value in data.items()},
        )

    observed, contents = capture()
    manifest = snapshot.manifest_path.relative_to(root).as_posix()
    if contents.get(manifest) != snapshot.content:
        _fail("capture_changed", "project authority changed during capture")
    baseline_path = prefix + ".literate/initialization-baseline.json"
    origin_path = prefix + ".literate/initialization-origin.json"
    baseline = ProjectInitializationBaseline.from_dict(_json(contents, baseline_path))
    origin = ProjectInitializationOrigin.from_dict(_json(contents, origin_path))
    if baseline.origin_identity != origin.identity:
        _fail("provenance_invalid", "initialization origin and baseline disagree")
    if context.framework_root != root and baseline.profile != "native":
        curated_scopes, protected_application, curated_implementation = (
            _curated_canonical_scopes(snapshot, context, contents)
        )
        initial_producers = (contents[baseline_path], contents[origin_path])
        observed, contents = capture()
        if (
            contents.get(manifest) != snapshot.content
            or (contents.get(baseline_path), contents.get(origin_path))
            != initial_producers
        ):
            _fail(
                "capture_changed", "contained authority changed before curated capture"
            )
    binding = context.directory_binding
    if binding is None:
        _fail("capture_changed", "project directory binding is unavailable")
    topology = [{"path": ".", "kind": "directory", "mode": stat.S_IMODE(binding[0][2])}]
    if context.framework_root != root:
        topology.append(
            {
                "path": prefix.rstrip("/"),
                "kind": "directory",
                "mode": stat.S_IMODE(binding[1][2]),
            }
        )
    topology.extend(
        [
            {"path": path, "mode": value["mode"], "kind": "directory"}
            for path, value in sorted(observed.items())
            if value["kind"] == "directory"
        ]
    )
    if context.framework_root != root and baseline.profile == "native":
        closing, _ = capture()
        if (
            observed != closing
            or ProjectConfigurationStore.context(root) != context
            or capture_git() != (git_state, framework_git_state)
        ):
            _fail("capture_changed", "contained native inputs changed during planning")
        result = {
            "schema": PLAN_SCHEMA,
            "mode": "read-only",
            "project_id": snapshot.definition.project_id,
            "profile": "native",
            "framework_directory": "litai",
            "target": "litai",
            "manifest": manifest,
            "git_state": git_state,
            "framework_git_state": framework_git_state,
            "producer_identities": {
                path: observed[path]["identity"]
                for path in (manifest, baseline_path, origin_path)
            },
            "members": [
                {
                    "path": path,
                    "decision": "keep",
                    "role": "existing native profile member",
                    "mode": value["mode"],
                    "size": value["size"],
                    "identity": value["identity"],
                    "target": None,
                    "provenance": None,
                    "renewal": None,
                }
                for path, value in sorted(observed.items())
                if value["kind"] == "file"
            ],
            "reference_edits": [],
            "topology": topology,
            "producer_coordinates": [],
            "blockers": [],
            "apply_supported": False,
            "writes": False,
            "qualification": False,
            "planning_complete": True,
            "scope": "already-contained native profile; no legacy relocation proposed",
        }
        result["plan_identity"] = canonical_identity(result).uri
        return ProjectLayoutObservation(
            snapshot,
            context,
            result,
            MappingProxyType(observed),
            MappingProxyType(contents),
        )
    initialized = {item.path: item for item in baseline.files}
    blockers: list[dict[str, str]] = []

    def block(path: str, owner: str, reason: str) -> None:
        item = {"path": path, "owner": owner, "reason": reason}
        if item not in blockers:
            blockers.append(item)

    imports_path = prefix + CatalogImportsFile.PATH
    imported: dict[str, list[dict[str, str]]] = {}
    if imports_path in contents:
        value = _json(contents, imports_path)
        if value.get("schema") != CATALOG_IMPORTS_SCHEMA or not isinstance(
            value.get("imports"), list
        ):
            _fail(
                "provenance_invalid", "catalog import record has an unsupported shape"
            )
        imports = CatalogImportsFile.from_dict(value)
        for item in imports.imports:
            for file in item.files:
                canonical_relative_posix_path(file.path, label="catalog destination")
                ContentIdentity.parse_uri(file.identity)
                imported.setdefault(file.path, []).append(
                    {
                        "identity": file.identity,
                        "source_project": item.source.project_id,
                        "source_project_identity": item.source.project_identity,
                    }
                )
    bases_path = prefix + ".literate/update-bases.json"
    bases = UpdateBases(root)
    if bases.original != contents.get(bases_path):
        _fail("capture_changed", "update provenance changed during capture")
    catalog_bases = bases.scopes["catalog"]
    framework_bases = bases.scopes["framework"]
    layout_path = prefix + ".literate/legacy-lift-shift.json"
    implementation = None
    layout_excluded: frozenset[str] = frozenset()
    if layout_path in contents:
        from literate_ai.adapters.retained_layout import resolve_structural_layout

        layout = resolve_structural_layout(root, _json(contents, layout_path))
        implementation = layout.implementation_directory
        layout_excluded = layout.effective_excluded_files()
    contained = context.framework_root != root
    native = baseline.profile == "native"
    if not contained and any(
        unicodedata.normalize("NFC", name.casefold()) == "litai"
        for name in {path.split("/", 1)[0] for path in observed}
    ):
        _fail("target_occupied", "the litai target is already occupied or aliased")
    if contained and not native:
        block(
            manifest,
            "project context",
            "catalog/reference continuation requires its explicit reviewed transaction",
        )
    if not native and implementation is None:
        block(
            manifest,
            "retained layout",
            "profile has no supported retained application partition",
        )
    members = []
    roots = tuple(
        path for field in _ROOT_FIELDS for path in getattr(snapshot.definition, field)
    )
    for path, observation in sorted(observed.items()):
        if observation["kind"] != "file":
            continue
        provenance = {
            "initialization": initialized[path].identity.uri
            if path in initialized
            else None,
            "framework_base": framework_bases.get(path),
            "catalog_base": catalog_bases.get(path),
            "imports": imported.get(path, []),
        }
        target = None
        renewal = None
        if path in protected_application or (
            implementation is not None
            and (
                (
                    implementation == "."
                    and path not in layout_excluded
                    and not path.startswith(".literate/")
                    and not path.startswith(".git/")
                )
                or (
                    implementation != "."
                    and (
                        path == implementation or path.startswith(implementation + "/")
                    )
                )
            )
        ):
            role, decision = "application", "keep"
        elif path in _SHARED:
            role, decision = "shared integration", "owner decision required"
            block(
                path,
                "host repository",
                "partition custom text and establish the minimal external adapter",
            )
        elif path.rsplit("/", 1)[-1].startswith(".component.") and path.endswith(
            ".write.lock"
        ):
            role, decision = "coordination candidate", "writer fencing required"
            renewal = "Component writer"
            block(
                path,
                renewal,
                "named coordination file does not prove active ownership; "
                "reserve both writer coordinates",
            )
        elif (
            path.rsplit("/", 1)[-1]
            in {"component.lock.json", "component.resolution-audit.json"}
            or (
                path.rsplit("/", 1)[-1].startswith("component.resolution-audit.")
                and path.endswith(".json")
            )
            or observation.get(
                "authority_reviewed",
                _AUTHORITY_REVIEWED_MARKER in contents.get(path, b""),
            )
        ):
            role, decision = "producer evidence", "producer transition required"
            renewal = (
                "documentation authority"
                if observation.get(
                    "authority_reviewed",
                    _AUTHORITY_REVIEWED_MARKER in contents.get(path, b""),
                )
                else "Component resolution"
            )
            block(
                path,
                renewal,
                "path-bound evidence requires fresh producer review; "
                "preserve historical bytes",
            )
        elif path.startswith(prefix + ".literate/"):
            name = path.rsplit("/", 1)[-1]
            if name.endswith(".lock"):
                role, decision = "coordination", "writer fencing required"
                renewal = "reserve old and new producer lock coordinates"
            else:
                role, decision = "producer record", "producer transition required"
                renewal = _PRODUCERS.get(name, "unresolved producer")
            block(
                path,
                renewal or "producer",
                "preserve historical record; transition through its producing owner",
            )
        elif (
            path == manifest
            or path == snapshot.definition.agent_skill
            or (
                path.rsplit("/", 1)[-1]
                in {
                    "component.md",
                    "flavor.md",
                    "SKILL.md",
                    "workflow.md",
                    "routing.md",
                }
                and any(
                    path == catalog or path.startswith(catalog + "/")
                    for catalog in roots
                )
                and (
                    path in initialized
                    or path in imported
                    or path in catalog_bases
                    or path in framework_bases
                )
            )
        ):
            role, decision = "framework authority", "prospective whole-file relocation"
            target = path if contained else "litai/" + path
            if path != manifest:
                block(
                    path,
                    "authority references",
                    "typed and embedded references require owner review "
                    "before relocation",
                )
        else:
            role, decision = "unresolved", "owner decision required"
            block(
                path,
                "host repository",
                "producer provenance does not establish semantic ownership",
            )
        members.append(
            {
                "path": path,
                "role": role,
                "decision": decision,
                "target": target,
                "mode": observation["mode"],
                "size": observation["size"],
                "identity": observation["identity"],
                "provenance": provenance,
                "renewal": renewal,
            }
        )
    edits = []
    producer_coordinates = []
    if snapshot.definition.test_receipt is not None:
        producer_coordinates.append(
            {
                "field": "test_receipt",
                "path": snapshot.definition.test_receipt,
                "owner": "test receipt",
                "disposition": "renew through producer after relocation",
            }
        )
    if snapshot.definition.source_cache is not None:
        for cache in snapshot.definition.source_cache.targets:
            producer_coordinates.append(
                {
                    "field": "source_cache",
                    "target_id": cache.target_id,
                    "root_kind": cache.root_kind,
                    "reference": cache.root_reference,
                    "disposition": "not a project path"
                    if cache.root_kind == "operator-bound"
                    else "producer-owned coordinate; explicit transition required",
                }
            )
    if not contained:
        edits.append({"field": "framework_directory", "from": None, "to": "litai"})
        for field in (*_ROOT_FIELDS, "agent_skill"):
            old = getattr(snapshot.definition, field)
            values = (old,) if isinstance(old, str) else old
            targets = ["litai/" + value for value in values]
            known_agent = next(
                (
                    member["target"]
                    for member in members
                    if field == "agent_skill" and member["path"] == old
                ),
                None,
            )
            edits.append(
                {
                    "field": field,
                    "from": old,
                    "to": known_agent
                    if isinstance(old, str)
                    else []
                    if not targets
                    else None,
                    "status": "requires member and reference resolution",
                }
            )
        block(
            manifest,
            "migration transaction",
            "old/new writer fencing, durable journal and producer renewal "
            "remain required",
        )
    closing, _ = capture()
    if (
        observed != closing
        or ProjectConfigurationStore.context(root) != context
        or capture_git() != (git_state, framework_git_state)
    ):
        _fail("capture_changed", "containment inputs changed during planning")
    result = {
        "schema": PLAN_SCHEMA,
        "mode": "read-only",
        "project_id": snapshot.definition.project_id,
        "scope": "legacy containment planning; unresolved transitions block migration",
        "profile": baseline.profile,
        "framework_directory": snapshot.definition.framework_directory,
        "target": "litai",
        "manifest": manifest,
        "git_state": git_state,
        "framework_git_state": framework_git_state,
        "producer_identities": {
            path: observed[path]["identity"]
            for path in sorted(contents)
            if path
            in {
                manifest,
                baseline_path,
                origin_path,
                imports_path,
                bases_path,
                layout_path,
            }
        },
        "members": members,
        "topology": topology,
        "producer_coordinates": producer_coordinates,
        "reference_edits": edits,
        "blockers": sorted(
            blockers, key=lambda item: (item["path"], item["owner"], item["reason"])
        ),
        "apply_supported": False,
        "writes": False,
        "qualification": False,
        "planning_complete": contained and native and not blockers,
    }
    if curated_scopes is not None:
        result.update(
            inventory_scope="curated-contained-canonical",
            observed_scopes=list(curated_scopes),
            protected_application_members=sorted(protected_application),
            retained_implementation=curated_implementation,
            opaque_git_boundaries=sorted(
                name for name, row in observed.items() if row["kind"] == "git-boundary"
            ),
            reference_documents=sorted(
                name
                for name in contents
                if name == snapshot.definition.agent_skill
                or (
                    name.endswith(".md")
                    and any(
                        name.startswith(path + "/")
                        for path in snapshot.definition.documentation_roots
                    )
                )
            ),
        )
    result["plan_identity"] = canonical_identity(result).uri
    return ProjectLayoutObservation(
        snapshot,
        context,
        result,
        MappingProxyType(observed),
        MappingProxyType(contents),
        bases,
    )


def plan_contained_catalog_continuation(
    start: Path,
    references: tuple[str, ...] = (),
):
    """Plan the SAME captured contained authority; return no live writer grant.

    Public data contains identities/modes/paths only. Exact observed and rewritten
    bytes stay private for the original migration writer's fresh revalidation.
    """
    select_contained_catalog_continuation = load_symbol(
        "literate_ai.adapters.project_layout_catalog_continuation",
        "select_contained_catalog_continuation",
    )
    from literate_ai.contracts import RepositoryLineage, RepositoryParentSelection

    observation = observe_project_layout(start)
    snapshot, context = observation.snapshot, observation.context
    prefix = context.framework_root.relative_to(snapshot.root).as_posix() + "/"
    imports = CatalogImportsFile.from_dict(
        _json(observation.contents, prefix + CatalogImportsFile.PATH)
    )
    baseline = ProjectInitializationBaseline.from_dict(
        _json(observation.contents, prefix + ".literate/initialization-baseline.json")
    )
    parent = RepositoryParentSelection.from_dict(
        _json(observation.contents, prefix + ".literate/repository-parent.json")
    )
    lineage = RepositoryLineage.from_dict(
        _json(observation.contents, prefix + ".literate/repository-lineage.json")
    )
    if lineage.selection != parent:
        _fail("provenance_invalid", "current parent and lineage disagree")
    capture_component_layout_transitions, require_current_component_transition = (
        load_symbols(
            "literate_ai.adapters.project_layout_component_transition",
            "capture_component_layout_transitions",
            "require_current_component_transition",
        )
    )

    transitions = capture_component_layout_transitions(observation, imports, lineage)
    selection = select_contained_catalog_continuation(
        snapshot,
        context,
        observation.inventory,
        contents=observation.contents,
        observations=observation.observations,
        imports=imports,
        lineage=lineage,
        baseline=baseline,
        update_bases=observation.update_bases,
        approved_references=references,
        component_transitions=transitions,
    )
    for transition in transitions:
        require_current_component_transition(transition)
    if (_git_state(snapshot.root), _git_state(context.framework_root)) != (
        observation.inventory["git_state"],
        observation.inventory["framework_git_state"],
    ):
        _fail("capture_changed", "original Git state changed during catalog selection")
    return selection.public_plan, selection
