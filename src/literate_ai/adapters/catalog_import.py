"""DAG-safe catalog composition adapter."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from literate_ai._cache_lock import _is_windows, _windows_identity_matches
from literate_ai._filesystem import (
    UnsafeFilesystemPathError,
    path_is_link_or_reparse,
    require_safe_directory,
    stat_is_link_or_reparse,
)
from literate_ai.adapters.builders._process import run_bounded_process
from literate_ai.adapters.builders.python import BuildError
from literate_ai.adapters.repository_catalogs import _component_file_is_inheritable
from literate_ai.application.project_tracker import sanitize_git_url
from literate_ai.contracts.catalog_imports import (
    CatalogImport,
    CatalogImportFile,
    CatalogImportsFile,
    CatalogImportSource,
    CatalogInheritanceDecision,
    TransitiveAncestor,
)
from literate_ai.contracts.paths import canonical_relative_posix_path
from literate_ai.contracts.project_initialization import ProjectInitializationOrigin
from literate_ai.projects import (
    CATALOG_PLACEMENT_ROOTS,
    PROJECT_FILENAME,
    ProjectConfigurationSnapshot,
    ProjectConfigurationStore,
    ProjectError,
    catalog_placement_root,
)

_GIT_TIMEOUT_SECONDS = 300
_ORIGIN_PATH = ".literate/initialization-origin.json"
_MAX_PROVENANCE_BYTES = 64 * 1024 * 1024
_GIT_FILE_PROTOCOL = ("-c", "protocol.file.allow=always")
_GIT_SCHEMES = frozenset({"file", "git", "http", "https", "ssh"})


class CatalogImportError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


# ── Source project resolution ─────────────────────────────────────────────────


def _is_git_source_spec(source_spec: str) -> bool:
    raw = source_spec.strip()
    if raw.startswith("local:"):
        return False
    if raw.startswith("git:") or raw.startswith("git@"):
        return True
    locator = raw.split("#", 1)[0]
    return urlsplit(locator).scheme in _GIT_SCHEMES


def _split_git_locator(locator: str) -> tuple[str, str]:
    url, separator, revision = locator.rpartition("#")
    if not separator:
        return locator, "HEAD"
    if not url or not revision:
        raise CatalogImportError(
            "catalog.import_git_invalid",
            "git catalog source #revision selector must be nonempty",
        )
    if (
        revision.startswith("-")
        or revision.endswith((".", "/"))
        or ".." in revision
        or "//" in revision
    ):
        raise CatalogImportError(
            "catalog.import_git_invalid",
            "git catalog source revision is not a safe Git selector",
        )
    return url, revision


def _reject_git_credentials(url: str) -> None:
    if "://" in url:
        parsed = urlsplit(url)
        if parsed.password:
            raise CatalogImportError(
                "catalog.import_git_credentials",
                "git catalog source URLs must not contain passwords or tokens",
            )
        return
    if "@" in url and ":" in url:
        userinfo = url.split("@", 1)[0]
        if ":" in userinfo:
            raise CatalogImportError(
                "catalog.import_git_credentials",
                "git catalog source URLs must not contain passwords or tokens",
            )


def _git_environment() -> dict[str, str]:
    environment = {
        key: value
        for key, value in os.environ.items()
        if key not in {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"}
    }
    environment["GIT_TERMINAL_PROMPT"] = "0"
    environment["GCM_INTERACTIVE"] = "Never"
    return environment


def _run_git(
    command: tuple[str, ...] | list[str],
    *,
    cwd: Path,
) -> str:
    argv = list(command)
    try:
        completed = run_bounded_process(
            argv,
            cwd=cwd,
            environment=_git_environment(),
            timeout_seconds=_GIT_TIMEOUT_SECONDS,
            stdout_limit_bytes=1024 * 1024,
            stderr_limit_bytes=1024 * 1024,
            error_prefix="catalog.import_git",
        )
    except BuildError as exc:
        if exc.code.endswith("launch_failed"):
            raise CatalogImportError(
                "catalog.import_git_unavailable",
                "git is required to copy from a git catalog source",
            ) from exc
        if exc.code.endswith("timeout") or exc.code.endswith("no_progress_timeout"):
            raise CatalogImportError(
                "catalog.import_git_timeout",
                "git catalog source exceeded the Git deadline",
            ) from exc
        raise CatalogImportError(
            "catalog.import_git_failed",
            "git failed while copying a catalog source",
        ) from exc
    if completed.returncode != 0:
        raise CatalogImportError(
            "catalog.import_git_failed",
            "git failed while copying a catalog source",
        )
    try:
        return completed.stdout.decode("utf-8", errors="strict")
    except UnicodeError as exc:
        raise CatalogImportError(
            "catalog.import_git_failed",
            "git reported non-UTF-8 output",
        ) from exc


def _initialize_submodules(root: Path, paths: tuple[str, ...] | None) -> None:
    arguments: tuple[str, ...] = ()
    if paths is not None:
        if not (root / ".gitmodules").is_file():
            return
        values = _run_git(
            (
                "git",
                "config",
                "--null",
                "--no-includes",
                "--file",
                ".gitmodules",
                "--list",
            ),
            cwd=root,
        )
        selected = []
        for entry in values.split("\0"):
            name, _, value = entry.partition("\n")
            if not name.startswith("submodule.") or not name.endswith(".path"):
                continue
            try:
                canonical_relative_posix_path(value, label="catalog submodule path")
            except ValueError as exc:
                raise CatalogImportError(
                    "catalog.import_git_invalid", "catalog submodule path is invalid"
                ) from exc
            if any(
                value == path
                or value.startswith(path + "/")
                or path.startswith(value + "/")
                for path in paths
            ):
                selected.append(value)
        if not selected:
            return
        arguments = ("--", *sorted(set(selected)))
    _run_git(
        (
            "git",
            *_GIT_FILE_PROTOCOL,
            "submodule",
            "update",
            "--init",
            "--recursive",
            "--depth=1",
            *arguments,
        ),
        cwd=root,
    )


def _clone_git_source(
    source_spec: str, paths: tuple[str, ...] | None = None
) -> tuple[Path, str]:
    raw = source_spec.strip()
    locator = raw[4:].strip() if raw.startswith("git:") else raw
    if not locator:
        raise CatalogImportError(
            "catalog.import_git_invalid",
            "git catalog source requires a repository URL and optional #revision",
        )
    url, revision = _split_git_locator(locator)
    if url.startswith("-"):
        raise CatalogImportError(
            "catalog.import_git_invalid",
            "git catalog source URL is not a safe Git locator",
        )
    _reject_git_credentials(url)
    if not urlsplit(url).scheme and not url.startswith("git@"):
        local = Path(url).expanduser()
        if local.exists():
            url = local.resolve().as_uri()
    clone_parent = Path(tempfile.mkdtemp(prefix="litai-c-")).resolve()
    clone_root = clone_parent / "src"
    try:
        immutable = (
            re.fullmatch(r"[0-9a-fA-F]{40}|[0-9a-fA-F]{64}", revision) is not None
        )
        if immutable:
            object_format = "sha256" if len(revision) == 64 else "sha1"
            _run_git(
                (
                    "git",
                    "init",
                    "--quiet",
                    "--object-format=" + object_format,
                    str(clone_root),
                ),
                cwd=clone_parent,
            )
            _run_git(("git", "remote", "add", "origin", url), cwd=clone_root)
            filtering = ()
            if paths is not None:
                _run_git(
                    ("git", "config", "remote.origin.promisor", "true"), cwd=clone_root
                )
                _run_git(
                    ("git", "config", "remote.origin.partialclonefilter", "blob:none"),
                    cwd=clone_root,
                )
                filtering = ("--filter=blob:none",)
            _run_git(
                (
                    "git",
                    *_GIT_FILE_PROTOCOL,
                    "fetch",
                    "--quiet",
                    "--depth=1",
                    "--no-tags",
                    *filtering,
                    "origin",
                    revision,
                ),
                cwd=clone_root,
            )
            if paths is not None:
                _run_git(
                    (
                        "git",
                        "sparse-checkout",
                        "set",
                        "--cone",
                        "--",
                        *sorted({*paths, "litai/.literate"}),
                    ),
                    cwd=clone_root,
                )
            checkout = "FETCH_HEAD"
        else:
            _run_git(
                (
                    "git",
                    *_GIT_FILE_PROTOCOL,
                    "clone",
                    "--quiet",
                    "--",
                    url,
                    str(clone_root),
                ),
                cwd=clone_parent,
            )
            checkout = revision
        if checkout != "HEAD":
            _run_git(
                (
                    "git",
                    *_GIT_FILE_PROTOCOL,
                    "checkout",
                    "--quiet",
                    "--detach",
                    checkout,
                ),
                cwd=clone_root,
            )
        commit = _run_git(
            ("git", *_GIT_FILE_PROTOCOL, "rev-parse", "HEAD"),
            cwd=clone_root,
        ).strip()
        if immutable and commit.lower() != revision.lower():
            raise CatalogImportError(
                "catalog.import_git_revision_mismatch",
                "git catalog source did not resolve the requested immutable commit",
            )
        _initialize_submodules(clone_root, paths if immutable else None)
        if not (ProjectConfigurationStore.manifest_path(clone_root)).exists():
            raise CatalogImportError(
                "catalog.import_source_invalid",
                f"git catalog source is not a literate-ai project "
                f"(no {PROJECT_FILENAME})",
            )
        return clone_root, f"git:{sanitize_git_url(url)}@{commit}"
    except Exception:
        shutil.rmtree(clone_parent, ignore_errors=True)
        raise


def _resolve_local_source(source_spec: str) -> tuple[Path, str]:
    path_str = source_spec.removeprefix("local:").strip()
    path = Path(path_str).expanduser().resolve()
    if not (ProjectConfigurationStore.manifest_path(path)).exists():
        raise CatalogImportError(
            "catalog.import_source_invalid",
            f"source path is not a literate-ai project (no {PROJECT_FILENAME}): {path}",
        )
    return path, f"local:{path}"


@contextmanager
def _open_source(
    source_spec: str, paths: tuple[str, ...] | None = None
) -> Iterator[tuple[Path, str]]:
    """Resolve a local path or git URL into a project tree and provenance ref."""

    if _is_git_source_spec(source_spec):
        clone_root, ref = _clone_git_source(source_spec, paths)
        clone_parent = clone_root.parent
        try:
            yield clone_root, ref
        finally:
            shutil.rmtree(clone_parent, ignore_errors=True)
        return
    yield _resolve_local_source(source_spec)


def _read_source_project(source_root: Path) -> ProjectConfigurationSnapshot:
    try:
        return ProjectConfigurationStore(source_root).read()
    except ProjectError as exc:
        raise CatalogImportError(
            "catalog.import_source_invalid",
            f"source project manifest is invalid: {source_root}",
        ) from exc


def _file_stamp(metadata: os.stat_result) -> tuple[int, ...]:
    return (
        metadata.st_dev,
        metadata.st_ino,
        metadata.st_mode,
        metadata.st_size,
        metadata.st_mtime_ns,
        metadata.st_ctime_ns,
    )


def _provenance_file_matches(
    selected: Path,
    path_metadata: os.stat_result,
    descriptor: int,
    descriptor_metadata: os.stat_result,
) -> bool:
    if (
        stat_is_link_or_reparse(path_metadata)
        or not stat.S_ISREG(path_metadata.st_mode)
        or not stat.S_ISREG(descriptor_metadata.st_mode)
        or descriptor_metadata.st_size != path_metadata.st_size
    ):
        return False
    if _is_windows():
        return _windows_identity_matches(selected, descriptor)
    return _file_stamp(descriptor_metadata) == _file_stamp(path_metadata)


def _provenance_bytes(
    project: ProjectConfigurationSnapshot, relative: str
) -> bytes | None:
    selected = project.manifest_path.parent / relative
    if project.definition.framework_directory is None:
        return selected.read_bytes() if selected.exists() else None
    try:
        require_safe_directory(selected.parent, allow_missing=True)
        try:
            before = selected.lstat()
        except FileNotFoundError:
            old = project.root / relative
            if old != selected and os.path.lexists(old):
                raise CatalogImportError(
                    "catalog.provenance_missing",
                    "catalog provenance is absent from its declared location",
                ) from None
            return None
        if (
            stat_is_link_or_reparse(before)
            or not stat.S_ISREG(before.st_mode)
            or not 0 < before.st_size <= _MAX_PROVENANCE_BYTES
        ):
            raise ValueError("catalog metadata must be one bounded regular file")
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_CLOEXEC", 0)
        flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        with os.fdopen(os.open(selected, flags), "rb") as stream:
            descriptor = stream.fileno()
            opened = os.fstat(descriptor)
            if not _provenance_file_matches(selected, before, descriptor, opened):
                raise ValueError("catalog metadata changed before reading")
            content = stream.read(_MAX_PROVENANCE_BYTES + 1)
            require_safe_directory(selected.parent)
            after = selected.lstat()
            final = os.fstat(descriptor)
            if (
                len(content) != before.st_size
                or _file_stamp(after) != _file_stamp(before)
                or _file_stamp(final) != _file_stamp(opened)
                or not _provenance_file_matches(selected, after, descriptor, final)
            ):
                raise ValueError("catalog metadata changed during reading")
        return content
    except CatalogImportError:
        raise
    except (OSError, ValueError, UnsafeFilesystemPathError) as exc:
        raise CatalogImportError(
            "catalog.provenance_invalid",
            f"cannot safely read catalog provenance: {relative}",
        ) from exc


def _catalog_provenance(
    project: ProjectConfigurationSnapshot,
) -> tuple[bytes | None, bytes | None]:
    return (
        _provenance_bytes(project, _ORIGIN_PATH),
        _provenance_bytes(project, CatalogImportsFile.PATH),
    )


def _unique_catalog_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    for key, value in pairs:
        if key in fields:
            raise ValueError(f"duplicate catalog provenance field: {key}")
        fields[key] = value
    return fields


def _contained_catalog_records(imports: dict[str, Any]) -> CatalogImportsFile:
    if (
        not isinstance(imports, dict)
        or imports.get("schema") != CatalogImportsFile.SCHEMA
        or not isinstance(imports.get("imports"), list)
        or not isinstance(imports.get("decisions", []), list)
    ):
        raise ValueError("catalog provenance has an invalid record shape")
    for group, schema in (
        ("imports", CatalogImport.SCHEMA),
        ("decisions", CatalogInheritanceDecision.SCHEMA),
    ):
        for record in imports.get(group, []):
            if not isinstance(record, dict) or record.get("schema") != schema:
                raise ValueError("catalog provenance has an invalid nested record")
            source, files = record.get("source"), record.get("files")
            if (
                not isinstance(source, dict)
                or source.get("schema") != CatalogImportSource.SCHEMA
                or not isinstance(source.get("transitive_ancestors"), list)
                or not isinstance(files, list)
                or any(
                    not isinstance(ancestor, dict)
                    or ancestor.get("schema") != TransitiveAncestor.SCHEMA
                    for ancestor in source["transitive_ancestors"]
                )
            ):
                raise ValueError(
                    "catalog provenance has invalid ancestry or file records"
                )
            paths: set[str] = set()
            for file in files:
                if not isinstance(file, dict) or not isinstance(file.get("path"), str):
                    raise ValueError("catalog provenance requires a file coordinate")
                # Root-layout Windows publishers historically wrote native separators.
                coordinate = file["path"].replace("\\", "/")
                path = canonical_relative_posix_path(
                    coordinate, label="catalog import file"
                ).as_posix()
                if path in paths:
                    raise ValueError(
                        "catalog provenance has duplicate file coordinates"
                    )
                paths.add(path)
                file["path"] = path
    return CatalogImportsFile.from_dict(imports)


def _parse_provenance(
    documents: tuple[bytes | None, bytes | None],
    *,
    contained: bool,
) -> tuple[dict[str, Any] | None, CatalogImportsFile]:
    origin_bytes, imports_bytes = documents
    try:
        origin = (
            json.loads(origin_bytes.decode("utf-8"))
            if origin_bytes is not None
            else None
        )
        imports = (
            json.loads(
                imports_bytes.decode("utf-8"),
                object_pairs_hook=_unique_catalog_fields if contained else None,
            )
            if imports_bytes is not None
            else {}
        )
        if contained:
            if origin_bytes is not None:
                ProjectInitializationOrigin.from_dict(origin)
            if imports_bytes is not None:
                return origin, _contained_catalog_records(imports)
        return origin, CatalogImportsFile.from_dict(imports)
    except (KeyError, TypeError, ValueError, RecursionError) as exc:
        raise CatalogImportError(
            "catalog.provenance_invalid", "catalog provenance records are invalid"
        ) from exc


def read_contained_catalog_imports(
    project: ProjectConfigurationSnapshot,
) -> CatalogImportsFile | None:
    """Read imported authority through its declared placement."""
    documents = _catalog_provenance(project)
    if documents[1] is None:
        return None
    return _parse_provenance(documents, contained=True)[1]


def _require_provenance_current(
    project: ProjectConfigurationSnapshot,
    documents: tuple[bytes | None, bytes | None],
) -> None:
    if (
        _read_source_project(project.root) != project
        or _catalog_provenance(project) != documents
    ):
        raise CatalogImportError(
            "catalog.provenance_changed",
            "catalog provenance changed during observation",
        )


def _read_source_ancestors(
    origin: dict[str, Any] | None,
    origin_bytes: bytes | None,
    imports: CatalogImportsFile,
) -> tuple[TransitiveAncestor, ...]:
    """
    Read the source project's own initialization-origin and imports.json to
    build its ancestor chain. The result is what we embed as transitive_ancestors
    in our imports.json.
    """
    ancestors: list[TransitiveAncestor] = []

    # Root edge: initialization-origin.json → literate-ai
    if origin is not None:
        assert origin_bytes is not None
        repo_url = origin.get("repository_url", "")
        git_rev = origin.get("git_revision", "")
        dist_name = origin.get("distribution_name", "literate-ai")
        ref = (
            f"git:{repo_url}@{git_rev}" if repo_url and git_rev else f"dist:{dist_name}"
        )
        # The project identity for literate-ai is derived from the origin record itself
        origin_identity = "sha256:" + hashlib.sha256(origin_bytes).hexdigest()
        ancestors.append(
            TransitiveAncestor(
                project_id=dist_name,
                project_identity=origin_identity,
                ref=ref,
            )
        )

    # Additional edges: source's own imports.json
    for imp in imports.imports:
        # Add the direct source and all its transitive ancestors
        src = imp.source
        # Direct source of the source's imports
        already = {a.project_id for a in ancestors}
        if src.project_id not in already:
            ancestors.append(
                TransitiveAncestor(
                    project_id=src.project_id,
                    project_identity=src.project_identity,
                    ref=src.ref,
                )
            )
        for ta in src.transitive_ancestors:
            if ta.project_id not in {a.project_id for a in ancestors}:
                ancestors.append(ta)

    return tuple(ancestors)


# ── DAG cycle detection ───────────────────────────────────────────────────────


def check_dag_safe(
    dest_root: Path,
    source_project_id: str,
    source_ancestors: tuple[TransitiveAncestor, ...],
) -> None:
    """
    Raise CatalogImportError if adding this source would create a cycle.

    Cycle conditions:
    1. dest_project_id appears in source's ancestor chain
    2. source_project_id appears in dest's ancestor chain
    """
    # Read dest's own project_id
    try:
        dest_project_id = (
            ProjectConfigurationStore(dest_root).read().definition.project_id
        )
    except ProjectError as exc:
        raise CatalogImportError(
            "catalog.import_destination_invalid", "destination project is invalid"
        ) from exc

    # Compute dest's ancestor project IDs
    dest_imports = CatalogImportsFile.load(dest_root)
    dest_ancestor_ids = dest_imports.all_source_project_ids()

    # Also add the literate-ai root from dest's initialization-origin
    dest_origin = dest_root / ".literate" / "initialization-origin.json"
    if dest_origin.exists():
        origin = json.loads(dest_origin.read_text(encoding="utf-8"))
        dist_name = origin.get("distribution_name", "literate-ai")
        dest_ancestor_ids = dest_ancestor_ids | {dist_name}

    source_ancestor_ids = {a.project_id for a in source_ancestors}

    # Check: would dest appear as ancestor of source?
    # This detects cycles: if dest is already in source's ancestry, adding source → dest
    # would create a loop.  The reverse check (source already in dest's ancestry) is NOT
    # a cycle — it means this source was imported previously and is being updated.
    if dest_project_id and dest_project_id in source_ancestor_ids:
        raise CatalogImportError(
            "catalog.import_cycle",
            f"importing from '{source_project_id}' would create a cycle: "
            f"'{dest_project_id}' is already an ancestor of the source project",
        )


# ── Item selection and copy ────────────────────────────────────────────────────


def _parse_item_spec(spec: str) -> tuple[str, str]:
    """Parse a ``kind:name`` catalog selector."""
    if ":" not in spec:
        raise CatalogImportError(
            "catalog.import_item_invalid",
            f"item spec must be 'kind:name', e.g. 'flavor:openscad'; got: {spec!r}",
        )
    kind, _, name = spec.partition(":")
    kind = kind.strip().lower()
    name = name.strip()
    if kind not in ("flavor", "skill", "component", "mcp", "workflow", "routing"):
        raise CatalogImportError(
            "catalog.import_item_invalid",
            "item kind must be 'flavor', 'skill', 'component', 'mcp', "
            "'workflow', or 'routing'; "
            f"got: {kind!r}",
        )
    if not name:
        raise CatalogImportError(
            "catalog.import_item_invalid",
            f"item name must not be empty in spec: {spec!r}",
        )
    try:
        canonical_relative_posix_path(name, label="catalog item name")
    except ValueError as exc:
        raise CatalogImportError(
            "catalog.import_item_invalid",
            "catalog item name must be a canonical relative path",
        ) from exc
    return kind, name


# Map kind → source subdirectory root
_KIND_DIR: dict[str, str] = {
    "flavor": "flavors",
    # Skill names are relative to skills/, including their catalog subdirectory.
    "skill": "skills",
    "component": "components",
    "mcp": "mcps",
    "workflow": "workflows",
    "routing": "routing",
}


def _source_item_dir(source_root: Path, kind: str, name: str) -> Path:
    base = source_root / _KIND_DIR[kind]
    # name may contain slashes (skill subdirs)
    item_dir = base
    for part in Path(name).parts:
        item_dir = item_dir / part
    if not item_dir.exists():
        contained_dir = source_root / "litai" / _KIND_DIR[kind]
        for part in Path(name).parts:
            contained_dir = contained_dir / part
        if contained_dir.exists():
            return contained_dir
        raise CatalogImportError(
            "catalog.import_item_not_found",
            f"item {kind}:{name!r} not found in source project at {item_dir}",
        )
    return item_dir


def _dest_item_dir(dest_root: Path, kind: str, name: str) -> Path:
    base = dest_root / _KIND_DIR[kind]
    item_dir = base
    for part in Path(name).parts:
        item_dir = item_dir / part
    return item_dir


def _copy_item(
    src_dir: Path,
    dest_root: Path,
    kind: str,
    name: str,
    overwrite: bool,
    *,
    portable: bool,
    framework_root: Path | None = None,
) -> list[CatalogImportFile]:
    """Copy item directory tree. Returns list of copied CatalogImportFile records."""
    source_root = src_dir.parents[len(Path(name).parts) - 1]
    base_dir = framework_root if framework_root is not None else dest_root
    dst_dir = (
        base_dir / "samples" / name
        if portable and kind == "component" and source_root.name == "samples"
        else _dest_item_dir(base_dir, kind, name)
    )

    if dst_dir.exists() and not overwrite:
        raise CatalogImportError(
            "catalog.import_conflict",
            f"destination already has {kind}:{name!r}; use --overwrite to replace it",
        )

    dst_dir.parent.mkdir(parents=True, exist_ok=True)
    if dst_dir.exists():
        shutil.rmtree(dst_dir)
    shutil.copytree(src_dir, dst_dir, ignore=shutil.ignore_patterns(".git"))

    return _catalog_item_files(dest_root, dst_dir, portable=portable)


def _catalog_item_files(
    root: Path, item: Path, *, portable: bool
) -> list[CatalogImportFile]:
    files: list[CatalogImportFile] = []
    for file_path in sorted(item.rglob("*")):
        if file_path.is_file():
            content = file_path.read_bytes()
            digest = hashlib.sha256(content).hexdigest()
            relative = file_path.relative_to(root)
            coordinate = (
                canonical_relative_posix_path(
                    relative.as_posix(), label="catalog item file"
                ).as_posix()
                if portable
                else str(relative)
            )
            files.append(
                CatalogImportFile(path=coordinate, identity=f"sha256:{digest}")
            )
    return files


def _recorded_source_item(project, kind, name, recorded):
    original_rows = recorded.get((kind, name), ())
    rows = original_rows
    root_name = catalog_placement_root(kind, rows[0].path if rows else "")
    if root_name is None:
        return _source_item_dir(project.root, kind, name), rows or None
    legacy = Path(root_name) / name
    target = Path("litai") / legacy
    prefix = target.as_posix() + "/"
    if kind in {"workflow", "routing"} and not rows:
        # These catalog records own single files, while the public copy command
        # selects the enclosing catalog directory.
        rows = tuple(
            row
            for (record_kind, record_name), files in recorded.items()
            if record_kind == kind and record_name.startswith(name + "/")
            for row in files
        )
    if not any(row.path.startswith(prefix) for row in rows):
        return _source_item_dir(project.root, kind, name), original_rows or None
    if any(
        not row.path.startswith(prefix)
        or os.path.lexists(project.root / row.path.removeprefix("litai/"))
        for row in rows
    ):
        raise CatalogImportError(
            "catalog.import_source_invalid",
            "old-root or mixed files shadow the recorded contained item",
        )
    return project.root / target, rows


@contextmanager
def _staged_contained_items(
    project: ProjectConfigurationSnapshot,
    items: list[tuple[str, str]],
    documents: tuple[bytes | None, bytes | None],
    imports: CatalogImportsFile,
) -> Iterator[dict[tuple[str, str], Path]]:
    """Finish source inspection before any existing destination mutation."""
    recorded = {(item.kind, item.name): item.files for item in imports.imports}
    with tempfile.TemporaryDirectory(prefix="litai-catalog-items-") as directory:
        staging = Path(directory)
        selected = {}
        for index, (kind, name) in enumerate(items):
            source, expected = _recorded_source_item(project, kind, name, recorded)
            coordinate = source.relative_to(project.root)
            roots = getattr(project.definition, f"{kind}_roots")
            if not any(coordinate.is_relative_to(Path(root)) for root in roots):
                raise CatalogImportError(
                    "catalog.import_source_invalid",
                    "selected item is outside the source's declared catalog roots",
                )
            nested = set()
            if kind in {"skill", "component"} and coordinate.parts[0] == "litai":
                catalog_root = coordinate.parts[1]
                for (child_kind, child_name), child_files in recorded.items():
                    if (
                        child_kind == kind
                        and child_name.startswith(name + "/")
                        and child_files
                    ):
                        child = project.root / "litai" / catalog_root / child_name
                        if all(
                            (project.root / row.path).is_relative_to(child)
                            for row in child_files
                        ):
                            nested.add(child)

            def ignore(
                parent,
                children,
                nested=frozenset(nested),
                exclude_component_evidence=kind == "component"
                and coordinate.parts[0] == "litai",
            ):
                return {
                    name
                    for name in children
                    if name == ".git"
                    or Path(parent) / name in nested
                    or exclude_component_evidence
                    and not _component_file_is_inheritable((name,))
                }

            try:
                require_safe_directory(source)
                namespace = staging / str(index)
                target = namespace / coordinate
                shutil.copytree(source, target, symlinks=True, ignore=ignore)
                if any(path_is_link_or_reparse(path) for path in target.rglob("*")):
                    raise ValueError("contained catalog item crosses a link")
                observed = _catalog_item_files(namespace, target, portable=True)
            except (OSError, ValueError, UnsafeFilesystemPathError) as exc:
                raise CatalogImportError(
                    "catalog.import_source_invalid",
                    "cannot safely stage the selected contained catalog item",
                ) from exc
            if expected is not None and set(expected) != set(observed):
                raise CatalogImportError(
                    "catalog.import_source_drift",
                    "selected catalog item differs from its recorded import",
                )
            selected[kind, name] = target
        _require_provenance_current(project, documents)
        yield selected


# ── Public copy function ───────────────────────────────────────────────────────


def catalog_copy(
    dest_root: Path,
    source_spec: str,
    item_specs: list[str],
    *,
    overwrite: bool = False,
) -> dict[str, Any]:
    """
    Copy catalog items from source_spec into dest_root, recording provenance.
    Returns a result dict suitable for CLI output.
    """
    try:
        destination = ProjectConfigurationStore(dest_root).read()
    except ProjectError as exc:
        raise CatalogImportError(
            "catalog.import_destination_invalid", "destination project is invalid"
        ) from exc
    if destination.definition.framework_directory is not None:
        from literate_ai.adapters.project_initialization import (
            INITIALIZATION_BASELINE_FILE,
        )
        from literate_ai.adapters.project_updates import (
            ProjectUpdateError,
            _read_contract,
        )
        from literate_ai.contracts import ProjectInitializationBaseline

        try:
            baseline = _read_contract(
                destination.root,
                INITIALIZATION_BASELINE_FILE,
                ProjectInitializationBaseline,
            )
        except (ProjectError, ProjectUpdateError) as exc:
            raise CatalogImportError(
                "catalog.native_profile_unsupported",
                "The contained native profile does not admit catalog imports",
            ) from exc
        if baseline.profile == "native":
            raise CatalogImportError(
                "catalog.native_profile_unsupported",
                "The contained native profile does not admit catalog imports",
            )
    items = [_parse_item_spec(s) for s in item_specs]
    paths = tuple(
        sorted(
            {
                ".literate",
                *(
                    str(Path(_KIND_DIR[kind]) / name).replace("\\", "/")
                    for kind, name in items
                ),
                *(
                    f"litai/{CATALOG_PLACEMENT_ROOTS[kind]}/{name}"
                    for kind, name in items
                    if kind in CATALOG_PLACEMENT_ROOTS
                ),
                *(
                    f"litai/samples/{name}"
                    for kind, name in items
                    if kind == "component"
                ),
            }
        )
    )
    with _open_source(source_spec, paths) as (source_root, ref):
        source_project = _read_source_project(source_root)
        source_root = source_project.root
        source_project_id = source_project.definition.project_id
        source_project_identity = source_project.content_identity.uri
        documents = _catalog_provenance(source_project)
        contained = source_project.definition.framework_directory is not None
        origin, source_imports = _parse_provenance(documents, contained=contained)
        source_ancestors = _read_source_ancestors(origin, documents[0], source_imports)

        # DAG cycle check
        check_dag_safe(dest_root, source_project_id, source_ancestors)

        # Perform copies
        now = datetime.now(tz=UTC).isoformat()
        dest_framework_root = ProjectConfigurationStore.context(
            dest_root
        ).framework_root
        dest_contained = destination.definition.framework_directory is not None
        imports_file = CatalogImportsFile.load(dest_framework_root)
        copied: list[dict[str, Any]] = []

        incoming = (
            _staged_contained_items(source_project, items, documents, source_imports)
            if contained
            else nullcontext(
                {
                    (kind, name): _source_item_dir(source_root, kind, name)
                    for kind, name in items
                }
            )
        )
        with incoming as selected:
            for kind, name in items:
                files = _copy_item(
                    selected[kind, name],
                    dest_root,
                    kind,
                    name,
                    overwrite,
                    portable=contained or dest_contained,
                    framework_root=dest_framework_root,
                )
                new_import = CatalogImport(
                    kind=kind,
                    name=name,
                    source=CatalogImportSource(
                        project_id=source_project_id,
                        project_identity=source_project_identity,
                        ref=ref,
                        transitive_ancestors=source_ancestors,
                    ),
                    files=tuple(files),
                    copied_at=now,
                )
                imports_file = imports_file.with_import(new_import)
                copied.append({"kind": kind, "name": name, "files": len(files)})

        imports_file.save(dest_framework_root)
        imports_rel = (
            (dest_framework_root / CatalogImportsFile.PATH)
            .relative_to(destination.root)
            .as_posix()
        )
        return {
            "source": source_project_id,
            "source_ref": ref,
            "copied": copied,
            "imports_path": imports_rel,
        }


# ── DAG graph rendering ────────────────────────────────────────────────────────


def catalog_graph(project_root: Path) -> dict[str, Any]:
    """Build the provenance DAG for this project and return it as a structured dict."""
    try:
        project = ProjectConfigurationStore.discover(project_root)
        if project is None:
            raise ValueError("catalog project is missing")
    except (ProjectError, ValueError) as exc:
        raise CatalogImportError(
            "catalog.import_destination_invalid", "project manifest is invalid"
        ) from exc
    project_id = project.definition.project_id
    documents = _catalog_provenance(project)
    contained = project.definition.framework_directory is not None
    origin, imports = _parse_provenance(documents, contained=contained)

    # Root edge
    root_node: dict[str, Any] | None = None
    if origin is not None:
        root_node = {
            "project_id": origin.get("distribution_name", "literate-ai"),
            "ref": "git:{}@{}".format(
                origin.get("repository_url", ""),
                origin.get("git_revision", ""),
            ),
            "role": "framework-root",
        }

    edges: list[dict[str, Any]] = []
    nodes: dict[str, dict[str, Any]] = {}

    if root_node:
        nodes[root_node["project_id"]] = root_node
        # The initialization-origin IS the root edge of the DAG — always draw it.
        edges.append(
            {
                "from": root_node["project_id"],
                "to": project_id,
                "items": ["init:framework-root"],
                "copied_at": "",
            }
        )

    for imp in imports.imports:
        src = imp.source
        # Ensure source node exists
        if src.project_id not in nodes:
            nodes[src.project_id] = {"project_id": src.project_id, "ref": src.ref}
        # Ensure all transitive ancestors exist
        for ta in src.transitive_ancestors:
            if ta.project_id not in nodes:
                nodes[ta.project_id] = {"project_id": ta.project_id, "ref": ta.ref}
        # Edge: source → dest (for this item)
        edges.append(
            {
                "from": src.project_id,
                "to": project_id,
                "items": [f"{imp.kind}:{imp.name}"],
                "copied_at": imp.copied_at,
            }
        )

    # Merge edges with same from/to
    merged: dict[tuple[str, str], dict[str, Any]] = {}
    for edge in edges:
        key = (edge["from"], edge["to"])
        if key not in merged:
            merged[key] = {
                "from": edge["from"],
                "to": edge["to"],
                "items": [],
                "copied_at": edge["copied_at"],
            }
        merged[key]["items"].extend(edge["items"])

    if contained:
        _require_provenance_current(project, documents)
    return {
        "project_id": project_id,
        "nodes": list(nodes.values()),
        "edges": list(merged.values()),
        "mermaid": _render_mermaid(
            project_id, list(nodes.values()), list(merged.values())
        ),
    }


def _render_mermaid(
    project_id: str,
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
) -> str:
    lines = ["flowchart LR"]
    seen_nodes: set[str] = set()

    def safe_id(s: str) -> str:
        return s.replace("-", "_").replace(".", "_").replace("/", "_")

    all_ids = {n["project_id"] for n in nodes} | {project_id}
    for nid in all_ids:
        if nid not in seen_nodes:
            label = nid
            if nid == project_id:
                label = f"**{nid}**"
            lines.append(f'    {safe_id(nid)}["{label}"]')
            seen_nodes.add(nid)

    for edge in edges:
        items_label = ", ".join(edge["items"][:3])
        if len(edge["items"]) > 3:
            items_label += f" +{len(edge['items']) - 3} more"
        lines.append(
            f'    {safe_id(edge["from"])} -->|"{items_label}"| {safe_id(edge["to"])}'
        )

    return "\n".join(lines)


__all__ = [
    "CatalogImportError",
    "catalog_copy",
    "catalog_graph",
    "check_dag_safe",
]
