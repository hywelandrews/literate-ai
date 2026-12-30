"""Read-only authority reopening for retained Python library bridges.

Verifies committed-cache native library children and qualification-archive
Python exports (source or wheel) from current project authority without
executing user code, importing packages, or mutating the workspace.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import stat
import sys
import zipfile
from dataclasses import dataclass
from email.parser import BytesParser
from email.policy import compat32
from pathlib import Path, PurePosixPath
from typing import Any

from literate_ai._filesystem import path_is_link_or_reparse, stat_is_link_or_reparse
from literate_ai.adapters.authority import (
    AuthorityProjectionStoreError,
    FileAuthorityProjectionStore,
)
from literate_ai.adapters.cache.filesystem import (
    FileSystemSourceCache,
    SourceCacheError,
)
from literate_ai.adapters.conversion_authority import (
    NATIVE_PROJECTS_FILE,
    NATIVE_PROJECTS_SCHEMA,
)
from literate_ai.adapters.dependencies.python_archive import (
    WheelPayload,
    inspect_wheel_payload,
)
from literate_ai.adapters.dependencies.python_lock import _strict_object
from literate_ai.adapters.dependencies.python_source import PythonSourceAuthority
from literate_ai.adapters.dependencies.python_target import PythonWheelTarget
from literate_ai.adapters.dependencies.types import DependencyObservationError
from literate_ai.adapters.directory_artifacts import (
    DirectoryExportFile,
    read_directory_export,
)
from literate_ai.adapters.evidence_storage import (
    EvidenceStorageError,
    HttpsEvidenceStore,
)
from literate_ai.adapters.harness_inventory import HARNESS_INVENTORY_SCHEMA
from literate_ai.adapters.lifecycle.standard_python import (
    StandardPythonBuildBinding,
    reopen_standard_python_dependency_records,
)
from literate_ai.adapters.retained_layout import (
    RetainedLayoutError,
    resolve_structural_layout,
)
from literate_ai.contracts import (
    BlobRef,
    ContentIdentity,
    canonical_identity,
)
from literate_ai.contracts.authority import (
    ComponentAuthorityProjection,
    ComponentAuthorityState,
)
from literate_ai.contracts.generation_cache import AcceptedSourceCacheEntry
from literate_ai.contracts.paths import canonical_relative_posix_path
from literate_ai.contracts.retained_python import (
    RetainedPythonBridgeBinding,
    RetainedPythonBudget,
    RetainedPythonProviderBinding,
    RetainedPythonWorkspacePlan,
)
from literate_ai.contracts.standard_source_admission import (
    StandardSourceAdmissionCacheEntry,
)
from literate_ai.projects import LoadedProject, ProjectError, load_project

RETAINED_PYTHON_BRIDGE_FILE = ".literate/retained-python-bridge.json"
RETAINED_PYTHON_WORKSPACE_PLAN_FILE = ".literate/retained-python-workspace-plan.json"
RETAINED_PYTHON_BRIDGE_AUTHORITY_SCHEMA = (
    "literate-ai/retained-python-bridge-authority@1"
)
_MAX_DOCUMENT_BYTES = 4 * 1024 * 1024
_FORBIDDEN_NATIVE_SUFFIXES = (".so", ".pyd", ".dylib", ".dll", ".exe")
_FORBIDDEN_BYTECODE_SUFFIXES = (".pyc", ".pyo")


class RetainedPythonBridgeError(RuntimeError):
    """Fail-closed error for retained Python library bridge operations."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


def _fail(code: str, message: str) -> None:
    raise RetainedPythonBridgeError(code, message)


def _require_safe_relative_path(root: Path, relative: str, *, code: str) -> Path:
    try:
        canonical = canonical_relative_posix_path(relative, label=code).as_posix()
    except (TypeError, ValueError) as exc:
        raise RetainedPythonBridgeError(
            code, f"unsafe relative path {relative!r}"
        ) from exc
    if canonical != relative:
        _fail(code, f"path {relative!r} must be canonical")
    resolved_root = root.resolve(strict=True)
    current = resolved_root
    for part in PurePosixPath(canonical).parts:
        current = current / part
        try:
            meta = current.lstat()
        except FileNotFoundError:
            continue
        if stat_is_link_or_reparse(meta):
            _fail(code, f"path {relative!r} traverses a symlink or reparse point")
    return current


def _read_regular_bytes(
    path: Path,
    *,
    max_bytes: int,
    code: str,
    expected_blob: BlobRef | None = None,
) -> bytes:
    if path_is_link_or_reparse(path):
        _fail(code, f"refusing symlink or reparse point: {path}")
    try:
        before = path.lstat()
    except OSError as exc:
        raise RetainedPythonBridgeError(code, f"missing required file: {path}") from exc
    if (
        stat_is_link_or_reparse(before)
        or not stat.S_ISREG(before.st_mode)
        or before.st_nlink != 1
    ):
        _fail(code, f"required file must be a regular unlinked file: {path}")
    if before.st_size > max_bytes:
        _fail(code, f"file exceeds size bound ({max_bytes} bytes): {path}")
    with path.open("rb") as handle:
        data = handle.read(max_bytes + 1)
    if len(data) > max_bytes:
        _fail(code, f"file exceeds size bound ({max_bytes} bytes): {path}")
    after = path.lstat()
    if (
        after.st_dev,
        after.st_ino,
        after.st_size,
        after.st_mtime_ns,
        after.st_ctime_ns,
    ) != (
        before.st_dev,
        before.st_ino,
        before.st_size,
        before.st_mtime_ns,
        before.st_ctime_ns,
    ):
        _fail(code, f"file changed while reading: {path}")
    if expected_blob is not None:
        digest = hashlib.sha256(data).hexdigest()
        if len(data) != expected_blob.size or digest != expected_blob.digest:
            _fail(code, f"file bytes do not match pinned BlobRef: {path}")
    return data


def _parse_strict_json_object(data: bytes, *, code: str) -> dict[str, Any]:
    try:
        parsed = json.loads(data.decode("utf-8"), object_pairs_hook=_strict_object)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise RetainedPythonBridgeError(code, f"invalid strict JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        _fail(code, "JSON document must be an object")
    return parsed


def _check_file_safety_and_budgets(
    files: tuple[DirectoryExportFile, ...],
    *,
    budgets: RetainedPythonBudget,
    provider_id: str,
) -> tuple[DirectoryExportFile, ...]:
    if not files:
        _fail(
            "retained_python.provider_empty",
            f"provider {provider_id!r} produced no Python package files",
        )
    if len(files) > budgets.max_entries:
        _fail(
            "retained_python.budget_exceeded",
            f"provider {provider_id!r} exceeds max_entries ({budgets.max_entries})",
        )
    seen_paths: set[str] = set()
    seen_dirs: set[str] = set()
    seen_folded: dict[str, str] = {}
    total_bytes = 0
    normalized: list[DirectoryExportFile] = []
    for item in sorted(files, key=lambda entry: entry.path):
        path = item.path
        try:
            canonical = canonical_relative_posix_path(
                path, label=f"provider {provider_id!r}"
            ).as_posix()
        except (TypeError, ValueError) as exc:
            raise RetainedPythonBridgeError(
                "retained_python.path_invalid",
                f"provider {provider_id!r} contains unsafe path {path!r}",
            ) from exc
        if canonical != path:
            _fail(
                "retained_python.path_invalid",
                f"provider {provider_id!r} contains non-canonical path {path!r}",
            )
        if len(path) > budgets.max_path_length:
            _fail(
                "retained_python.budget_exceeded",
                f"provider {provider_id!r} path exceeds max_path_length: {path!r}",
            )
        lower = path.lower()
        parts = path.split("/")
        if "__pycache__" in parts or lower.endswith(_FORBIDDEN_BYTECODE_SUFFIXES):
            _fail(
                "retained_python.bytecode_forbidden",
                f"provider {provider_id!r} contains precompiled bytecode: {path!r}",
            )
        if lower.endswith(".pth"):
            _fail(
                "retained_python.pth_forbidden",
                f"provider {provider_id!r} contains forbidden .pth file: {path!r}",
            )
        if lower.endswith(_FORBIDDEN_NATIVE_SUFFIXES):
            _fail(
                "retained_python.native_extension_unsupported",
                f"provider {provider_id!r} contains unsupported "
                f"native binary: {path!r}",
            )
        size = len(item.content)
        if size > budgets.max_file_bytes:
            _fail(
                "retained_python.budget_exceeded",
                f"provider {provider_id!r} file {path!r} exceeds max_file_bytes",
            )
        total_bytes += size
        if total_bytes > budgets.max_total_bytes:
            _fail(
                "retained_python.budget_exceeded",
                f"provider {provider_id!r} exceeds max_total_bytes",
            )
        folded = path.casefold()
        if path in seen_paths or path in seen_dirs:
            _fail(
                "retained_python.path_collision",
                f"provider {provider_id!r} has colliding path {path!r}",
            )
        if folded in seen_folded and seen_folded[folded] != path:
            _fail(
                "retained_python.case_collision",
                f"provider {provider_id!r} has case-colliding paths "
                f"{path!r} and {seen_folded[folded]!r}",
            )
        seen_folded[folded] = path
        seen_paths.add(path)
        for depth in range(1, len(parts)):
            parent = "/".join(parts[:depth])
            if parent in seen_paths:
                _fail(
                    "retained_python.path_collision",
                    f"provider {provider_id!r} mixes file and directory at {parent!r}",
                )
            parent_folded = parent.casefold()
            if parent_folded in seen_folded and seen_folded[parent_folded] != parent:
                _fail(
                    "retained_python.case_collision",
                    f"provider {provider_id!r} has case-colliding directory {parent!r}",
                )
            seen_folded[parent_folded] = parent
            seen_dirs.add(parent)
        normalized.append(item)
    return tuple(normalized)


def _top_level_entries(files: tuple[DirectoryExportFile, ...]) -> set[str]:
    roots: set[str] = set()
    for item in files:
        head = item.path.split("/", 1)[0]
        if head.endswith(".dist-info") or head.endswith(".data"):
            continue
        if "/" not in item.path and head.endswith(".py"):
            roots.add(head[:-3])
        else:
            roots.add(head)
    return roots


def _module_paths_in_files(
    files: tuple[DirectoryExportFile, ...], module: str
) -> tuple[str, ...]:
    rel = module.replace(".", "/")
    file_set = {item.path for item in files}
    matches: list[str] = []
    if f"{rel}.py" in file_set:
        matches.append(f"{rel}.py")
    if f"{rel}/__init__.py" in file_set:
        matches.append(f"{rel}/__init__.py")
    return tuple(matches)


def _verify_import_surface_present(
    provider: RetainedPythonProviderBinding,
    files: tuple[DirectoryExportFile, ...],
) -> None:
    file_set = {item.path for item in files}
    for cap in provider.import_surface.capabilities:
        matches = _module_paths_in_files(files, cap.module)
        if not matches:
            _fail(
                "retained_python.import_surface_missing",
                f"provider {provider.provider_project_id!r} is missing "
                f"declared module {cap.module!r}",
            )
    for ns in provider.namespace_packages:
        init_path = f"{ns.replace('.', '/')}/__init__.py"
        if init_path in file_set:
            _fail(
                "retained_python.namespace_init_forbidden",
                f"provider {provider.provider_project_id!r} declares namespace "
                f"package {ns!r} but ships {init_path!r}",
            )


def _verify_no_stdlib_shadowing(
    provider: RetainedPythonProviderBinding,
    files: tuple[DirectoryExportFile, ...],
) -> None:
    stdlib_names = {name.casefold() for name in sys.stdlib_module_names}
    for top in sorted(_top_level_entries(files)):
        if top.casefold() in stdlib_names:
            _fail(
                "retained_python.stdlib_shadowing",
                f"provider {provider.provider_project_id!r} shadows "
                f"Python stdlib module {top!r}",
            )


def _files_content_identity(files: tuple[DirectoryExportFile, ...]) -> ContentIdentity:
    return canonical_identity(
        {
            "schema": "literate-ai/retained-python-package-files@1",
            "files": [
                {
                    "path": item.path,
                    "size_bytes": len(item.content),
                    "sha256": hashlib.sha256(item.content).hexdigest(),
                    "mode": item.mode,
                }
                for item in files
            ],
        }
    )


@dataclass(frozen=True, slots=True)
class VerifiedPythonProvider:
    """Verified provider package bytes and reopened authority evidence."""

    binding: RetainedPythonProviderBinding
    files: tuple[DirectoryExportFile, ...]
    package_files_identity: ContentIdentity
    source_tree_identity: ContentIdentity | None
    authority_projection_identity: ContentIdentity | None
    top_level_packages: tuple[str, ...]
    dependency_records_identity: ContentIdentity | None = None

    @property
    def identity(self) -> ContentIdentity:
        return canonical_identity(
            {
                "schema": "literate-ai/verified-retained-python-provider@1",
                "provider_project_id": self.binding.provider_project_id,
                "provider_path": self.binding.provider_path,
                "package_root": self.binding.package_root,
                "artifact_kind": self.binding.artifact_kind,
                "component_revision": self.binding.component_revision.uri,
                "qualification_identity": self.binding.qualification_identity.uri,
                "verifier_identity": self.binding.verifier_identity.uri,
                "policy_identity": self.binding.policy_identity.uri,
                "authority_projection_identity": (
                    None
                    if self.authority_projection_identity is None
                    else self.authority_projection_identity.uri
                ),
                "source_tree_identity": (
                    None
                    if self.source_tree_identity is None
                    else self.source_tree_identity.uri
                ),
                "package_files_identity": self.package_files_identity.uri,
                "dependency_records_identity": (
                    None
                    if self.dependency_records_identity is None
                    else self.dependency_records_identity.uri
                ),
            }
        )


@dataclass(frozen=True, slots=True)
class VerifiedPythonBridgeAuthority:
    """Complete read-only reopened authority for a retained Python bridge."""

    importer_project_id: str
    binding: RetainedPythonBridgeBinding
    workspace_plan: RetainedPythonWorkspacePlan
    implementation_root: Path
    harness_inventory: dict[str, object]
    harness_inventory_identity: ContentIdentity
    source_scope: dict[str, object]
    source_scope_identity: ContentIdentity
    providers: tuple[VerifiedPythonProvider, ...]
    offline: bool

    @property
    def authority_identity(self) -> ContentIdentity:
        return canonical_identity(
            {
                "schema": RETAINED_PYTHON_BRIDGE_AUTHORITY_SCHEMA,
                "importer_project_id": self.importer_project_id,
                "binding_identity": self.binding.identity.uri,
                "workspace_plan_identity": self.workspace_plan.identity.uri,
                "harness_inventory_identity": self.harness_inventory_identity.uri,
                "source_scope_identity": self.source_scope_identity.uri,
                "providers": [item.identity.uri for item in self.providers],
            }
        )


def _load_registered_native_children(
    project: LoadedProject,
) -> dict[str, dict[str, Any]]:
    registry_rel = (
        project.context.framework_path(NATIVE_PROJECTS_FILE)
        .relative_to(project.root)
        .as_posix()
    )
    registry_path = _require_safe_relative_path(
        project.root,
        registry_rel,
        code="retained_python.native_registry_invalid",
    )
    if not registry_path.exists():
        _fail(
            "retained_python.native_registry_missing",
            f"consumer project is missing {NATIVE_PROJECTS_FILE}",
        )
    data = _read_regular_bytes(
        registry_path,
        max_bytes=_MAX_DOCUMENT_BYTES,
        code="retained_python.native_registry_invalid",
    )
    document = _parse_strict_json_object(
        data, code="retained_python.native_registry_invalid"
    )
    if (
        set(document) != {"schema", "projects"}
        or document.get("schema") != NATIVE_PROJECTS_SCHEMA
    ):
        _fail(
            "retained_python.native_registry_invalid",
            f"unexpected native-projects schema or shape: {document.get('schema')!r}",
        )
    children = document.get("projects")
    if not isinstance(children, list):
        _fail(
            "retained_python.native_registry_invalid",
            "native-projects projects must be a list",
        )
    result: dict[str, dict[str, Any]] = {}
    for entry in children:
        if not isinstance(entry, dict):
            _fail(
                "retained_python.native_registry_invalid",
                "native-projects child entry must be an object",
            )
        rel_path = entry.get("path")
        if not isinstance(rel_path, str):
            _fail(
                "retained_python.native_registry_invalid",
                "native-projects child path must be a string",
            )
        canonical = canonical_relative_posix_path(
            rel_path, label=NATIVE_PROJECTS_FILE
        ).as_posix()
        if canonical != rel_path or canonical in result:
            _fail(
                "retained_python.native_registry_invalid",
                f"invalid or duplicate native child path {rel_path!r}",
            )
        result[canonical] = entry
    return result


def _find_qualified_projection(
    child_root: Path,
    provider: RetainedPythonProviderBinding,
) -> ComponentAuthorityProjection:
    try:
        store = FileAuthorityProjectionStore(child_root)
        coordinates = store.coordinates()
    except (AuthorityProjectionStoreError, OSError) as exc:
        raise RetainedPythonBridgeError(
            "retained_python.provider_authority_missing",
            "cannot read authority projections for "
            f"{provider.provider_project_id!r}: {exc}",
        ) from exc
    matched: list[ComponentAuthorityProjection] = []
    for coordinate in coordinates:
        try:
            current = store.current(coordinate)
            store.history(coordinate)
        except (AuthorityProjectionStoreError, OSError) as exc:
            raise RetainedPythonBridgeError(
                "retained_python.provider_authority_invalid",
                "invalid authority projection history for "
                f"{provider.provider_project_id!r}: {exc}",
            ) from exc
        if current.identity == provider.authority_projection_identity:
            matched.append(current)
    if len(matched) != 1:
        _fail(
            "retained_python.provider_authority_missing",
            f"provider {provider.provider_project_id!r} lacks qualified projection "
            f"{provider.authority_projection_identity}",
        )
    projection = matched[0]
    if (
        projection.state
        is not ComponentAuthorityState.REGENERATIVELY_QUALIFIED_FUNGIBLE
    ):
        _fail(
            "retained_python.provider_unqualified",
            f"provider {provider.provider_project_id!r} authority state is "
            f"{projection.state.value!r}, not qualified",
        )
    if projection.component_revision_identity != provider.component_revision:
        _fail(
            "retained_python.provider_revision_drift",
            f"provider {provider.provider_project_id!r} projection component "
            "revision differs from binding",
        )
    if projection.verifier_identity != provider.verifier_identity:
        _fail(
            "retained_python.provider_verifier_drift",
            f"provider {provider.provider_project_id!r} projection verifier "
            "identity differs from binding",
        )
    if projection.policy_identity != provider.policy_identity:
        _fail(
            "retained_python.provider_policy_drift",
            f"provider {provider.provider_project_id!r} projection policy "
            "identity differs from binding",
        )
    if provider.qualification_identity not in projection.evidence_identities:
        _fail(
            "retained_python.provider_qualification_drift",
            f"provider {provider.provider_project_id!r} projection does not "
            "cite bound qualification_identity",
        )
    if (
        provider.source_tree_identity is not None
        and projection.source_snapshot_identity != provider.source_tree_identity
    ):
        _fail(
            "retained_python.provider_source_snapshot_drift",
            f"provider {provider.provider_project_id!r} projection source "
            "snapshot differs from bound cache source tree",
        )
    return projection


def _verify_committed_cache_provider(
    project: LoadedProject,
    provider: RetainedPythonProviderBinding,
    *,
    registered_children: dict[str, dict[str, Any]],
    budgets: RetainedPythonBudget,
) -> VerifiedPythonProvider:
    entry = registered_children.get(provider.provider_path)
    if entry is None:
        _fail(
            "retained_python.provider_not_registered",
            f"committed-cache provider {provider.provider_path!r} is not "
            f"registered in {NATIVE_PROJECTS_FILE}",
        )
    if entry.get("project_id") != provider.provider_project_id:
        _fail(
            "retained_python.provider_id_mismatch",
            f"registered native child at {provider.provider_path!r} has project_id "
            f"{entry.get('project_id')!r}, expected {provider.provider_project_id!r}",
        )
    child_root = _require_safe_relative_path(
        project.root,
        provider.provider_path,
        code="retained_python.provider_path_unsafe",
    )
    if not child_root.is_dir():
        _fail(
            "retained_python.provider_missing",
            f"registered native child directory is missing: {provider.provider_path!r}",
        )
    try:
        child_project = load_project(child_root)
    except (ProjectError, OSError, ValueError) as exc:
        raise RetainedPythonBridgeError(
            "retained_python.provider_project_invalid",
            f"cannot load native library child {provider.provider_project_id!r}: {exc}",
        ) from exc
    if child_project.definition.project_id != provider.provider_project_id:
        _fail(
            "retained_python.provider_id_mismatch",
            f"loaded native child project_id {child_project.definition.project_id!r} "
            f"differs from binding {provider.provider_project_id!r}",
        )
    expected_def_id = entry.get("project_definition_identity")
    if (
        not isinstance(expected_def_id, str)
        or child_project.definition.identity.uri != expected_def_id
    ):
        _fail(
            "retained_python.provider_definition_drift",
            f"native child {provider.provider_project_id!r} project definition "
            f"drifted from {NATIVE_PROJECTS_FILE}",
        )

    projection_before = _find_qualified_projection(child_root, provider)

    cache_root = _require_safe_relative_path(
        child_root,
        "generated/committed-source-cache",
        code="retained_python.cache_path_unsafe",
    )
    if not cache_root.is_dir():
        _fail(
            "retained_python.cache_missing",
            f"provider {provider.provider_project_id!r} has no committed-source-cache",
        )
    try:
        cache = FileSystemSourceCache("project-committed", cache_root, writable=False)
        verified_entries = cache.verified_published_entries()
    except (SourceCacheError, OSError, ValueError) as exc:
        raise RetainedPythonBridgeError(
            "retained_python.cache_invalid",
            f"provider {provider.provider_project_id!r} committed-source-cache "
            f"failed verification: {exc}",
        ) from exc

    matched_entry: (
        AcceptedSourceCacheEntry | StandardSourceAdmissionCacheEntry | None
    ) = None
    for candidate in verified_entries:
        if candidate.identity == provider.cache_entry_identity:
            matched_entry = candidate
            break
    if matched_entry is None:
        _fail(
            "retained_python.cache_entry_missing",
            f"provider {provider.provider_project_id!r} committed-source-cache "
            f"lacks active verified entry {provider.cache_entry_identity}",
        )

    if isinstance(matched_entry, AcceptedSourceCacheEntry):
        entry_source_tree = matched_entry.derivation.source_tree_identity
    else:
        entry_source_tree = matched_entry.membership.source_tree_identity
    if entry_source_tree != provider.source_tree_identity:
        _fail(
            "retained_python.cache_source_tree_drift",
            f"provider {provider.provider_project_id!r} cache entry "
            "source_tree_identity differs from binding",
        )

    extracted: list[DirectoryExportFile] = []
    prefix = f"{provider.source_prefix}/" if provider.source_prefix else ""
    for sf in matched_entry.source_files:
        if prefix:
            if not sf.path.startswith(prefix):
                continue
            rel_path = sf.path[len(prefix) :]
        else:
            rel_path = sf.path
        if not rel_path:
            continue
        try:
            content = cache.cas.get_bytes(sf.blob)
        except (SourceCacheError, OSError, ValueError) as exc:
            raise RetainedPythonBridgeError(
                "retained_python.cache_blob_invalid",
                f"provider {provider.provider_project_id!r} blob {sf.path!r} "
                f"failed CAS verification: {exc}",
            ) from exc
        extracted.append(DirectoryExportFile(rel_path, content, 0o644))

    checked_files = _check_file_safety_and_budgets(
        tuple(extracted), budgets=budgets, provider_id=provider.provider_project_id
    )
    _verify_import_surface_present(provider, checked_files)
    _verify_no_stdlib_shadowing(provider, checked_files)

    # Double-check projection and cache entry did not mutate concurrently.
    projection_after = _find_qualified_projection(child_root, provider)
    if projection_after != projection_before:
        _fail(
            "retained_python.provider_custody_changed",
            f"provider {provider.provider_project_id!r} authority projection "
            "changed during verification",
        )
    try:
        recheck_entries = cache.verified_published_entries()
    except (SourceCacheError, OSError, ValueError) as exc:
        raise RetainedPythonBridgeError(
            "retained_python.provider_custody_changed",
            f"provider {provider.provider_project_id!r} committed cache "
            f"changed during verification: {exc}",
        ) from exc
    if matched_entry not in recheck_entries:
        _fail(
            "retained_python.provider_custody_changed",
            f"provider {provider.provider_project_id!r} cache entry retired "
            "or changed during verification",
        )

    return VerifiedPythonProvider(
        binding=provider,
        files=checked_files,
        package_files_identity=_files_content_identity(checked_files),
        source_tree_identity=entry_source_tree,
        authority_projection_identity=projection_after.identity,
        top_level_packages=tuple(sorted(_top_level_entries(checked_files))),
    )


def _extract_wheel_files(
    wheel_bytes: bytes,
    *,
    provider: RetainedPythonProviderBinding,
    budgets: RetainedPythonBudget,
    wheel_target: PythonWheelTarget | None,
) -> tuple[DirectoryExportFile, ...]:
    try:
        with zipfile.ZipFile(io.BytesIO(wheel_bytes), "r") as archive:
            dist_infos = sorted(
                {
                    info.filename.split("/", 1)[0]
                    for info in archive.infolist()
                    if "/" in info.filename
                    and info.filename.split("/", 1)[0].endswith(".dist-info")
                }
            )
            if len(dist_infos) != 1:
                _fail(
                    "retained_python.wheel_invalid",
                    f"provider {provider.provider_project_id!r} wheel must "
                    "contain exactly one .dist-info directory",
                )
            dist_info = dist_infos[0]
            stem = dist_info[: -len(".dist-info")]
            try:
                wheel_meta_bytes = archive.read(f"{dist_info}/WHEEL")
            except KeyError as exc:
                raise RetainedPythonBridgeError(
                    "retained_python.wheel_invalid",
                    f"provider {provider.provider_project_id!r} wheel is "
                    "missing WHEEL metadata",
                ) from exc
            parsed_meta = BytesParser(policy=compat32).parsebytes(wheel_meta_bytes)
            tags = tuple(parsed_meta.get_all("Tag", []))
            if not tags:
                _fail(
                    "retained_python.wheel_invalid",
                    f"provider {provider.provider_project_id!r} wheel has "
                    "no compatibility tags",
                )
            if len(tags) != 1:
                _fail(
                    "retained_python.wheel_invalid",
                    f"provider {provider.provider_project_id!r} wheel must "
                    "declare one canonical tag",
                )
            wheel_filename = f"{stem}-{tags[0]}.whl"
            try:
                inspect_wheel_payload(
                    archive, directory=dist_info, filename=wheel_filename
                )
            except (DependencyObservationError, ValueError) as exc:
                raise RetainedPythonBridgeError(
                    "retained_python.wheel_invalid",
                    f"provider {provider.provider_project_id!r} wheel failed "
                    f"RECORD verification: {exc}",
                ) from exc

            if wheel_target is not None:
                if not any(tag in wheel_target.tags for tag in tags):
                    _fail(
                        "retained_python.wheel_abi_mismatch",
                        f"provider {provider.provider_project_id!r} wheel "
                        f"tags {tags!r} "
                        f"are incompatible with target interpreter",
                    )
            elif not any(tag.endswith("-none-any") for tag in tags):
                _fail(
                    "retained_python.wheel_abi_unsupported",
                    f"provider {provider.provider_project_id!r} wheel requires "
                    f"pure-Python -none-any tag: {tags!r}",
                )

            extracted: list[DirectoryExportFile] = []
            for info in archive.infolist():
                if info.is_dir():
                    continue
                mode = (info.external_attr >> 16) & 0o170000
                if mode == stat.S_IFLNK:
                    _fail(
                        "retained_python.wheel_symlink_forbidden",
                        f"provider {provider.provider_project_id!r} wheel "
                        f"contains symlink {info.filename!r}",
                    )
                content = archive.read(info)
                rel_path = info.filename
                if provider.source_prefix:
                    prefix = f"{provider.source_prefix}/"
                    if not rel_path.startswith(prefix):
                        continue
                    rel_path = rel_path[len(prefix) :]
                if not rel_path:
                    continue
                extracted.append(DirectoryExportFile(rel_path, content, 0o644))
    except zipfile.BadZipFile as exc:
        raise RetainedPythonBridgeError(
            "retained_python.wheel_invalid",
            f"provider {provider.provider_project_id!r} wheel is not a "
            f"valid ZIP archive: {exc}",
        ) from exc
    return _check_file_safety_and_budgets(
        tuple(extracted), budgets=budgets, provider_id=provider.provider_project_id
    )


def _read_qualification_archive_bytes(
    binding: RetainedPythonBridgeBinding,
    *,
    qualification_archive_path: Path | None,
    https_base_url: str | None,
    https_token_env: str | None,
    offline: bool,
    max_bytes: int,
) -> bytes:
    assert binding.qualification_archive is not None
    if qualification_archive_path is not None:
        return _read_regular_bytes(
            qualification_archive_path,
            max_bytes=max_bytes,
            code="retained_python.archive_invalid",
            expected_blob=binding.qualification_archive,
        )
    if offline:
        _fail(
            "retained_python.offline_network_forbidden",
            "offline retained Python bridge refuses remote "
            "qualification-archive fetches without a local archive path",
        )
    if not https_base_url:
        _fail(
            "retained_python.archive_source_missing",
            "qualification-archive mode requires --qualification-archive "
            "or explicit --https-store-url",
        )
    token = os.environ.get(https_token_env) if https_token_env else None
    try:
        store = HttpsEvidenceStore(https_base_url, bearer_token=token)
        return store.get_bytes(binding.qualification_archive)
    except (EvidenceStorageError, OSError, ValueError) as exc:
        raise RetainedPythonBridgeError(
            "retained_python.https_fetch_failed",
            f"failed to fetch qualification archive from explicit HTTPS store: {exc}",
        ) from exc


def _verify_archive_provider(
    archive: zipfile.ZipFile,
    binding: RetainedPythonBridgeBinding,
    provider: RetainedPythonProviderBinding,
    *,
    budgets: RetainedPythonBudget,
    wheel_target: PythonWheelTarget | None,
    dependency_authority: tuple[StandardPythonBuildBinding, PythonSourceAuthority]
    | None = None,
) -> VerifiedPythonProvider:
    assert binding.export_set is not None
    assert provider.export_identity is not None
    assert provider.export_blob is not None
    by_export_id = {
        item.artifact_export.identity.uri: item for item in binding.export_set.libraries
    }
    product = by_export_id.get(provider.export_identity.uri)
    if product is None:
        _fail(
            "retained_python.export_missing",
            f"provider {provider.provider_project_id!r} export_identity is "
            "absent from binding.export_set",
        )
    if product.import_surface != provider.import_surface:
        _fail(
            "retained_python.import_surface_drift",
            f"provider {provider.provider_project_id!r} import_surface "
            "differs from binding.export_set",
        )
    if product.artifact_export.component_revision != provider.component_revision:
        _fail(
            "retained_python.provider_revision_drift",
            f"provider {provider.provider_project_id!r} component_revision "
            "differs from export_set",
        )
    if product.artifact_export.blob != provider.export_blob:
        _fail(
            "retained_python.export_blob_drift",
            f"provider {provider.provider_project_id!r} export_blob "
            "differs from export_set",
        )

    blob_member = f"blobs/sha256/{provider.export_blob.digest}"
    try:
        info = archive.getinfo(blob_member)
    except KeyError as exc:
        raise RetainedPythonBridgeError(
            "retained_python.archive_blob_missing",
            f"qualification archive is missing provider blob {blob_member!r}",
        ) from exc
    if info.file_size > budgets.max_total_bytes:
        _fail(
            "retained_python.budget_exceeded",
            f"provider {provider.provider_project_id!r} archive blob "
            "exceeds max_total_bytes",
        )
    raw_package = archive.read(info)
    if (
        len(raw_package) != provider.export_blob.size
        or hashlib.sha256(raw_package).hexdigest() != provider.export_blob.digest
    ):
        _fail(
            "retained_python.archive_blob_corrupt",
            f"provider {provider.provider_project_id!r} archive blob digest mismatch",
        )

    dep_identity: ContentIdentity | None = None
    if provider.artifact_kind == "source":
        try:
            raw_files = read_directory_export(
                raw_package,
                provider.export_blob,
                max_bytes=budgets.max_total_bytes,
                max_entries=budgets.max_entries,
            )
        except (ValueError, zipfile.BadZipFile) as exc:
            raise RetainedPythonBridgeError(
                "retained_python.source_export_invalid",
                f"provider {provider.provider_project_id!r} source export "
                f"invalid: {exc}",
            ) from exc
        if provider.source_prefix:
            prefix = f"{provider.source_prefix}/"
            stripped = tuple(
                DirectoryExportFile(item.path[len(prefix) :], item.content, item.mode)
                for item in raw_files
                if item.path.startswith(prefix) and len(item.path) > len(prefix)
            )
        else:
            stripped = raw_files
        checked_files = _check_file_safety_and_budgets(
            stripped, budgets=budgets, provider_id=provider.provider_project_id
        )
    else:
        checked_files = _extract_wheel_files(
            raw_package,
            provider=provider,
            budgets=budgets,
            wheel_target=wheel_target,
        )
        if provider.dependency_evidence_identity is not None:
            if dependency_authority is None or wheel_target is None:
                _fail(
                    "retained_python.dependency_authority_missing",
                    f"provider {provider.provider_project_id!r} requires typed "
                    "dependency authority and wheel_target",
                )
            dep_binding, dep_source = dependency_authority
            manifest_member = (
                f"python-dependencies/{provider.provider_project_id}/"
                "python-dependencies.json"
            )
            try:
                manifest_bytes = archive.read(manifest_member)
            except KeyError as exc:
                raise RetainedPythonBridgeError(
                    "retained_python.dependency_manifest_missing",
                    f"qualification archive is missing {manifest_member!r}",
                ) from exc
            runtime_prefix = (
                f"python-dependencies/{provider.provider_project_id}/python-runtime/"
            )
            dep_files: list[DirectoryExportFile] = []
            payload_records: list[WheelPayload] = []
            for member in sorted(archive.infolist(), key=lambda item: item.filename):
                if member.is_dir() or not member.filename.startswith(runtime_prefix):
                    continue
                rel = member.filename[len(runtime_prefix) :]
                payload_bytes = archive.read(member)
                payload_records.append(
                    WheelPayload(
                        rel,
                        len(payload_bytes),
                        hashlib.sha256(payload_bytes).hexdigest(),
                    )
                )
                if rel.startswith("site/") and len(rel) > len("site/"):
                    dep_files.append(
                        DirectoryExportFile(rel[len("site/") :], payload_bytes, 0o644)
                    )
            try:
                verified_deps = reopen_standard_python_dependency_records(
                    manifest_bytes,
                    expected_identity=provider.dependency_evidence_identity,
                    binding=dep_binding,
                    source=dep_source,
                    target=wheel_target,
                    files=tuple(sorted(payload_records, key=lambda item: item.path)),
                    executable_paths=(),
                )
            except DependencyObservationError as exc:
                raise RetainedPythonBridgeError(
                    "retained_python.dependency_verification_failed",
                    f"provider {provider.provider_project_id!r} locked "
                    f"dependencies failed verification: {exc}",
                ) from exc
            dep_identity = verified_deps.identity
            if dep_files:
                checked_files = _check_file_safety_and_budgets(
                    tuple(checked_files) + tuple(dep_files),
                    budgets=budgets,
                    provider_id=provider.provider_project_id,
                )

    _verify_import_surface_present(provider, checked_files)
    _verify_no_stdlib_shadowing(provider, checked_files)

    return VerifiedPythonProvider(
        binding=provider,
        files=checked_files,
        package_files_identity=_files_content_identity(checked_files),
        source_tree_identity=None,
        authority_projection_identity=provider.authority_projection_identity,
        top_level_packages=tuple(sorted(_top_level_entries(checked_files))),
        dependency_records_identity=dep_identity,
    )


def _check_cross_provider_invariants(
    plan: RetainedPythonWorkspacePlan,
    providers: tuple[VerifiedPythonProvider, ...],
) -> None:
    total_entries = sum(len(item.files) for item in providers)
    total_bytes = sum(
        sum(len(entry.content) for entry in item.files) for item in providers
    )
    if total_entries > plan.budgets.max_entries:
        _fail(
            "retained_python.budget_exceeded",
            f"combined providers exceed max_entries ({plan.budgets.max_entries})",
        )
    if total_bytes > plan.budgets.max_total_bytes:
        _fail(
            "retained_python.budget_exceeded",
            "combined providers exceed max_total_bytes "
            f"({plan.budgets.max_total_bytes})",
        )

    owners_by_top: dict[str, list[VerifiedPythonProvider]] = {}
    owners_by_relpath: dict[str, str] = {}
    for provider in providers:
        for top in provider.top_level_packages:
            owners_by_top.setdefault(top.casefold(), []).append(provider)
        for item in provider.files:
            if item.path.split("/", 1)[0].endswith((".dist-info", ".data")):
                continue
            folded = item.path.casefold()
            if folded in owners_by_relpath:
                _fail(
                    "retained_python.module_collision",
                    f"providers {owners_by_relpath[folded]!r} and "
                    f"{provider.binding.provider_project_id!r} both ship {item.path!r}",
                )
            owners_by_relpath[folded] = provider.binding.provider_project_id

    for top_folded, owners in owners_by_top.items():
        if len(owners) > 1:
            for owner in owners:
                declared = {
                    ns.split(".", 1)[0].casefold()
                    for ns in owner.binding.namespace_packages
                }
                if top_folded not in declared:
                    _fail(
                        "retained_python.package_collision",
                        "unbounded top-level Python package collision on "
                        f"{top_folded!r} across providers",
                    )


def reopen_retained_python_bridge(
    project: LoadedProject,
    *,
    binding_path: Path | None = None,
    workspace_plan_path: Path | None = None,
    qualification_archive_path: Path | None = None,
    https_base_url: str | None = None,
    https_token_env: str | None = None,
    offline: bool | None = None,
    wheel_target: PythonWheelTarget | None = None,
    dependency_authorities: dict[
        str, tuple[StandardPythonBuildBinding, PythonSourceAuthority]
    ]
    | None = None,
) -> VerifiedPythonBridgeAuthority:
    """Reopen and verify a retained Python bridge without writes or execution."""

    if not isinstance(project, LoadedProject):
        raise TypeError("project must be a LoadedProject")

    binding_rel = (
        project.context.framework_path(RETAINED_PYTHON_BRIDGE_FILE)
        .relative_to(project.root)
        .as_posix()
    )
    resolved_binding_path = (
        _require_safe_relative_path(
            project.root,
            binding_rel,
            code="retained_python.binding_path_unsafe",
        )
        if binding_path is None
        else binding_path
    )
    binding_bytes = _read_regular_bytes(
        resolved_binding_path,
        max_bytes=_MAX_DOCUMENT_BYTES,
        code="retained_python.binding_invalid",
    )
    binding_doc = _parse_strict_json_object(
        binding_bytes, code="retained_python.binding_invalid"
    )
    try:
        binding = RetainedPythonBridgeBinding.from_dict(binding_doc)
    except (TypeError, ValueError) as exc:
        raise RetainedPythonBridgeError(
            "retained_python.binding_invalid",
            f"invalid retained Python bridge binding: {exc}",
        ) from exc

    if binding.importer_project_id != project.definition.project_id:
        _fail(
            "retained_python.importer_mismatch",
            f"binding importer_project_id {binding.importer_project_id!r} "
            f"differs from project {project.definition.project_id!r}",
        )

    resolved_plan_path = (
        _require_safe_relative_path(
            project.root,
            binding.workspace_plan_path,
            code="retained_python.plan_path_unsafe",
        )
        if workspace_plan_path is None
        else workspace_plan_path
    )
    plan_bytes = _read_regular_bytes(
        resolved_plan_path,
        max_bytes=_MAX_DOCUMENT_BYTES,
        code="retained_python.plan_invalid",
        expected_blob=binding.workspace_plan,
    )
    plan_doc = _parse_strict_json_object(
        plan_bytes, code="retained_python.plan_invalid"
    )
    try:
        plan = RetainedPythonWorkspacePlan.from_dict(plan_doc)
    except (TypeError, ValueError) as exc:
        raise RetainedPythonBridgeError(
            "retained_python.plan_invalid",
            f"invalid retained Python workspace plan: {exc}",
        ) from exc

    if plan.identity != binding.workspace_plan_identity:
        _fail(
            "retained_python.plan_identity_mismatch",
            "workspace plan identity differs from binding.workspace_plan_identity",
        )
    if plan.importer_project_id != project.definition.project_id:
        _fail(
            "retained_python.importer_mismatch",
            "workspace plan importer_project_id differs from consumer project",
        )

    if plan.artifact_source_mode == "committed-cache":
        if binding.qualification_archive is not None:
            _fail(
                "retained_python.mode_mismatch",
                "committed-cache workspace plan cannot bind a qualification_archive",
            )
    elif binding.qualification_archive is None:
        _fail(
            "retained_python.mode_mismatch",
            "qualification-archive workspace plan requires archive binding fields",
        )

    inventory_rel = (
        project.context.framework_path(".literate/harness-inventory.json")
        .relative_to(project.root)
        .as_posix()
    )
    inventory_path = _require_safe_relative_path(
        project.root,
        inventory_rel,
        code="retained_python.inventory_invalid",
    )
    inventory_bytes = _read_regular_bytes(
        inventory_path,
        max_bytes=_MAX_DOCUMENT_BYTES,
        code="retained_python.inventory_invalid",
    )
    inventory = _parse_strict_json_object(
        inventory_bytes, code="retained_python.inventory_invalid"
    )
    if inventory.get("schema") != HARNESS_INVENTORY_SCHEMA:
        _fail(
            "retained_python.inventory_invalid",
            f"unexpected harness inventory schema: {inventory.get('schema')!r}",
        )

    inventory_identity = canonical_identity(inventory)
    if inventory_identity != plan.harness_inventory_identity:
        _fail(
            "retained_python.inventory_drift",
            "consumer harness inventory drifted from workspace plan",
        )
    source_scope = inventory.get("source_scope")
    if not isinstance(source_scope, dict):
        _fail(
            "retained_python.source_scope_missing",
            "consumer harness inventory lacks a verified source_scope",
        )
    source_scope_identity = canonical_identity(source_scope)
    if source_scope_identity != plan.source_scope_identity:
        _fail(
            "retained_python.source_scope_drift",
            "consumer source_scope drifted from workspace plan",
        )

    lift_shift_rel = (
        project.context.framework_path(".literate/legacy-lift-shift.json")
        .relative_to(project.root)
        .as_posix()
    )
    lift_shift_path = _require_safe_relative_path(
        project.root,
        lift_shift_rel,
        code="retained_python.layout_invalid",
    )
    lift_shift_bytes = _read_regular_bytes(
        lift_shift_path,
        max_bytes=_MAX_DOCUMENT_BYTES,
        code="retained_python.layout_invalid",
    )
    lift_shift = _parse_strict_json_object(
        lift_shift_bytes, code="retained_python.layout_invalid"
    )
    try:
        layout = resolve_structural_layout(project.root, lift_shift)
    except (RetainedLayoutError, OSError, ValueError) as exc:
        raise RetainedPythonBridgeError(
            "retained_python.layout_invalid",
            f"cannot resolve retained consumer layout: {exc}",
        ) from exc
    if layout.implementation_directory != plan.implementation_root:
        _fail(
            "retained_python.implementation_root_drift",
            f"consumer implementation root {layout.implementation_directory!r} "
            f"differs from workspace plan {plan.implementation_root!r}",
        )
    if layout.wrapper_component != plan.wrapper_component:
        _fail(
            "retained_python.wrapper_component_drift",
            f"consumer wrapper component {layout.wrapper_component!r} "
            f"differs from workspace plan {plan.wrapper_component!r}",
        )

    effective_offline = plan.offline if offline is None else offline
    if plan.offline and not effective_offline:
        _fail(
            "retained_python.offline_policy_violation",
            "workspace plan mandates offline operation",
        )

    verified_providers: list[VerifiedPythonProvider] = []
    if plan.artifact_source_mode == "committed-cache":
        registered = _load_registered_native_children(project)
        for provider in plan.providers:
            verified_providers.append(
                _verify_committed_cache_provider(
                    project,
                    provider,
                    registered_children=registered,
                    budgets=plan.budgets,
                )
            )
    else:
        archive_bytes = _read_qualification_archive_bytes(
            binding,
            qualification_archive_path=qualification_archive_path,
            https_base_url=https_base_url,
            https_token_env=https_token_env,
            offline=effective_offline,
            max_bytes=plan.budgets.max_total_bytes * 2,
        )
        try:
            with zipfile.ZipFile(io.BytesIO(archive_bytes), "r") as archive:
                for provider in plan.providers:
                    dep_auth = (
                        None
                        if dependency_authorities is None
                        else dependency_authorities.get(provider.provider_project_id)
                    )
                    verified_providers.append(
                        _verify_archive_provider(
                            archive,
                            binding,
                            provider,
                            budgets=plan.budgets,
                            wheel_target=wheel_target,
                            dependency_authority=dep_auth,
                        )
                    )
        except zipfile.BadZipFile as exc:
            raise RetainedPythonBridgeError(
                "retained_python.archive_invalid",
                f"qualification archive is not a valid ZIP archive: {exc}",
            ) from exc

    providers_tuple = tuple(verified_providers)
    _check_cross_provider_invariants(plan, providers_tuple)

    # Final currency recheck on binding and plan files.
    if (
        _read_regular_bytes(
            resolved_binding_path,
            max_bytes=_MAX_DOCUMENT_BYTES,
            code="retained_python.binding_changed",
        )
        != binding_bytes
        or _read_regular_bytes(
            resolved_plan_path,
            max_bytes=_MAX_DOCUMENT_BYTES,
            code="retained_python.plan_changed",
            expected_blob=binding.workspace_plan,
        )
        != plan_bytes
    ):
        _fail(
            "retained_python.custody_changed",
            "retained Python bridge binding or workspace plan changed "
            "during verification",
        )

    return VerifiedPythonBridgeAuthority(
        importer_project_id=project.definition.project_id,
        binding=binding,
        workspace_plan=plan,
        implementation_root=layout.implementation_root,
        harness_inventory=inventory,
        harness_inventory_identity=inventory_identity,
        source_scope=source_scope,
        source_scope_identity=source_scope_identity,
        providers=providers_tuple,
        offline=effective_offline,
    )
