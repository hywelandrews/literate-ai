"""Non-executing Git adapter for repository-parent lineage resolution."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit, urlunsplit

from literate_ai._cache_lock import CacheLockError, exclusive_cache_lock
from literate_ai._filesystem import path_is_link_or_reparse, stat_is_link_or_reparse
from literate_ai.adapters.builders._process import (
    BoundedProcessResult,
    run_bounded_process,
)
from literate_ai.adapters.builders.python import BuildError
from literate_ai.application.repository_lineage import (
    RepositoryCatalogFile,
    ResolvedRepositoryCatalog,
    ResolvedRepositorySnapshot,
)
from literate_ai.contracts import (
    ContentIdentity,
    HashAlgorithm,
    RepositoryFetchDeadlinePolicy,
    RepositoryLineage,
    RepositoryParentReference,
    RepositoryParentSelection,
)
from literate_ai.diagnostics import report_progress
from literate_ai.projects import ProjectConfigurationStore, parse_project_configuration

REPOSITORY_PARENT_FILE = ".literate/repository-parent.json"
REPOSITORY_LINEAGE_FILE = ".literate/repository-lineage.json"
_PROJECT_FILE = "literate.project.json"
_MAX_AUTHORITY_BYTES = 16 * 1024 * 1024
_MAX_GIT_DIAGNOSTIC_BYTES = 8 * 1024 * 1024
_MAX_CATALOG_FILES = 16_384
_MAX_CATALOG_BYTES = 256 * 1024 * 1024
_MAX_CACHE_OBJECT_ENTRIES = 131_072
_BLOB_FETCH_BATCH_SIZE = 512
_NON_FETCH_GIT_TIMEOUT_SECONDS = 120
_SCP_REPOSITORY = re.compile(r"^(?P<user>[^/@:]+)@(?P<host>[^/:]+):(?P<path>.+)$")
RepositoryGitProcessRunner = Callable[..., BoundedProcessResult]


class GitRepositoryLineageError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


class RepositoryLineageStoreError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


def repository_parent_reference(
    source: str, *, base: Path | None = None
) -> RepositoryParentReference:
    """Normalize a CLI repository source and optional ``#revision`` selector."""

    if not isinstance(source, str) or not source.strip():
        raise GitRepositoryLineageError(
            "repository_lineage.source_invalid",
            "repository parent source must be a URL or local path",
        )
    raw = source.strip()
    locator, separator, revision = raw.rpartition("#")
    if not separator:
        locator, revision = raw, "HEAD"
    elif not locator or not revision:
        raise GitRepositoryLineageError(
            "repository_lineage.source_invalid",
            "repository parent #revision selector must be nonempty",
        )
    scp = _SCP_REPOSITORY.fullmatch(locator)
    if scp is not None:
        locator = f"ssh://{scp.group('user')}@{scp.group('host')}/{scp.group('path')}"
    elif not urlsplit(locator).scheme or (
        os.name == "nt" and len(locator) >= 2 and locator[1] == ":"
    ):
        configured = Path(locator).expanduser()
        if not configured.is_absolute():
            configured = (Path.cwd() if base is None else Path(base)) / configured
        locator = configured.resolve().as_uri()
    try:
        return RepositoryParentReference(locator, revision)
    except ValueError as exc:
        raise GitRepositoryLineageError(
            "repository_lineage.source_invalid",
            "repository parent URL or revision selector is invalid",
        ) from exc


def _document_bytes(value: dict[str, object]) -> bytes:
    return (
        json.dumps(value, indent=2, ensure_ascii=False, sort_keys=False) + "\n"
    ).encode("utf-8")


def serialize_repository_lineage(
    selection: RepositoryParentSelection, lineage: RepositoryLineage
) -> tuple[bytes, bytes]:
    """Render matching parent/lineage authority without changing its storage."""

    if not isinstance(selection, RepositoryParentSelection) or not isinstance(
        lineage, RepositoryLineage
    ):
        raise TypeError("repository-lineage replacement requires typed contracts")
    if lineage.selection != selection:
        raise RepositoryLineageStoreError(
            "repository_lineage.selection_mismatch",
            "replacement lineage does not bind the selected repository parents",
        )
    return _document_bytes(selection.to_dict()), _document_bytes(lineage.to_dict())


def _metadata_path(root: Path, relative: str) -> Path:
    path = ProjectConfigurationStore.context(root.resolve()).framework_root
    for part in Path(relative).parts:
        path /= part
        if path_is_link_or_reparse(path):
            raise RepositoryLineageStoreError(
                "repository_lineage.path_unsafe",
                f"repository-lineage path crosses a link or reparse point: {relative}",
            )
    return path


def _read_contract(root: Path, relative: str, contract_type):
    path = _metadata_path(root, relative)
    if not path.is_file():
        raise RepositoryLineageStoreError(
            "repository_lineage.evidence_missing",
            f"repository-lineage evidence is missing: {relative}",
        )
    try:
        content = path.read_bytes()
    except OSError as exc:
        raise RepositoryLineageStoreError(
            "repository_lineage.evidence_unreadable",
            f"repository-lineage evidence is unreadable: {relative}",
        ) from exc
    if len(content) > _MAX_AUTHORITY_BYTES:
        raise RepositoryLineageStoreError(
            "repository_lineage.evidence_oversized",
            f"repository-lineage evidence exceeds the byte limit: {relative}",
        )
    try:
        return contract_type.from_dict(json.loads(content))
    except (TypeError, ValueError, UnicodeError, json.JSONDecodeError) as exc:
        raise RepositoryLineageStoreError(
            "repository_lineage.evidence_invalid",
            f"repository-lineage evidence is invalid: {relative}",
        ) from exc


class FilesystemRepositoryLineageStore:
    """Read or atomically replace the authored parent and its resolved lineage lock."""

    def __init__(self, project_root: Path) -> None:
        self.root = Path(project_root).resolve()

    def load(self) -> tuple[RepositoryParentSelection, RepositoryLineage]:
        selection = _read_contract(
            self.root, REPOSITORY_PARENT_FILE, RepositoryParentSelection
        )
        lineage = _read_contract(self.root, REPOSITORY_LINEAGE_FILE, RepositoryLineage)
        if lineage.selection != selection:
            raise RepositoryLineageStoreError(
                "repository_lineage.selection_mismatch",
                "repository parent authority does not match its resolved lineage",
            )
        return selection, lineage

    def load_optional(
        self,
    ) -> tuple[RepositoryParentSelection, RepositoryLineage] | None:
        """Return no lineage only when both authority documents are absent."""

        selection = self._optional(REPOSITORY_PARENT_FILE)
        lineage = self._optional(REPOSITORY_LINEAGE_FILE)
        if selection is None and lineage is None:
            return None
        if selection is None or lineage is None:
            raise RepositoryLineageStoreError(
                "repository_lineage.evidence_incomplete",
                "repository parent authority and resolved lineage must both be present",
            )
        if lineage.selection != selection:
            raise RepositoryLineageStoreError(
                "repository_lineage.selection_mismatch",
                "repository parent authority does not match its resolved lineage",
            )
        return selection, lineage

    def replace(
        self,
        selection: RepositoryParentSelection,
        lineage: RepositoryLineage,
        *,
        expected_selection_identity: ContentIdentity | None = None,
        expected_lineage_identity: ContentIdentity | None = None,
        expected_absent: bool = False,
    ) -> None:
        parent_content, lineage_content = serialize_repository_lineage(
            selection, lineage
        )
        if not isinstance(expected_absent, bool):
            raise TypeError("expected-absence guard must be boolean")
        if expected_absent and (
            expected_selection_identity is not None
            or expected_lineage_identity is not None
        ):
            raise TypeError(
                "expected absence cannot be combined with expected identities"
            )
        metadata = _metadata_path(self.root, ".literate")
        if metadata.exists() and not metadata.is_dir():
            raise RepositoryLineageStoreError(
                "repository_lineage.path_unsafe",
                "repository-lineage metadata root must be a directory",
            )
        metadata.mkdir(parents=True, exist_ok=True)
        lock = metadata / "repository-lineage.lock"
        try:
            with exclusive_cache_lock(lock):
                current_selection = self._optional(REPOSITORY_PARENT_FILE)
                current_lineage = self._optional(REPOSITORY_LINEAGE_FILE)
                if expected_absent and (
                    current_selection is not None or current_lineage is not None
                ):
                    raise RepositoryLineageStoreError(
                        "repository_lineage.concurrent_change",
                        "repository-lineage evidence appeared before replacement",
                    )
                if expected_selection_identity is not None and (
                    current_selection is None
                    or current_selection.identity != expected_selection_identity
                ):
                    raise RepositoryLineageStoreError(
                        "repository_lineage.concurrent_change",
                        "repository parent authority changed before replacement",
                    )
                if expected_lineage_identity is not None and (
                    current_lineage is None
                    or current_lineage.identity != expected_lineage_identity
                ):
                    raise RepositoryLineageStoreError(
                        "repository_lineage.concurrent_change",
                        "repository lineage changed before replacement",
                    )
                parent_path = _metadata_path(self.root, REPOSITORY_PARENT_FILE)
                lineage_path = _metadata_path(self.root, REPOSITORY_LINEAGE_FILE)
                previous_parent = (
                    parent_path.read_bytes() if parent_path.is_file() else None
                )
                previous_lineage = (
                    lineage_path.read_bytes() if lineage_path.is_file() else None
                )
                self._atomic_write(parent_path, parent_content)
                try:
                    self._atomic_write(lineage_path, lineage_content)
                except Exception:
                    self._restore(parent_path, previous_parent)
                    self._restore(lineage_path, previous_lineage)
                    raise
        except RepositoryLineageStoreError:
            raise
        except (CacheLockError, OSError) as exc:
            raise RepositoryLineageStoreError(
                "repository_lineage.write_failed",
                "repository-lineage evidence could not be replaced atomically",
            ) from exc

    def clear(
        self,
        *,
        expected_selection_identity: ContentIdentity,
        expected_lineage_identity: ContentIdentity,
    ) -> None:
        """Remove both documents as one guarded rollback unit."""

        if not isinstance(
            expected_selection_identity, ContentIdentity
        ) or not isinstance(expected_lineage_identity, ContentIdentity):
            raise TypeError("repository-lineage clearing requires typed identities")
        metadata = _metadata_path(self.root, ".literate")
        if not metadata.is_dir():
            raise RepositoryLineageStoreError(
                "repository_lineage.concurrent_change",
                "repository-lineage evidence disappeared before rollback",
            )
        lock = metadata / "repository-lineage.lock"
        try:
            with exclusive_cache_lock(lock):
                current_selection = self._optional(REPOSITORY_PARENT_FILE)
                current_lineage = self._optional(REPOSITORY_LINEAGE_FILE)
                if (
                    current_selection is None
                    or current_selection.identity != expected_selection_identity
                    or current_lineage is None
                    or current_lineage.identity != expected_lineage_identity
                ):
                    raise RepositoryLineageStoreError(
                        "repository_lineage.concurrent_change",
                        "repository-lineage evidence changed before rollback",
                    )
                parent_path = _metadata_path(self.root, REPOSITORY_PARENT_FILE)
                lineage_path = _metadata_path(self.root, REPOSITORY_LINEAGE_FILE)
                previous_parent = parent_path.read_bytes()
                previous_lineage = lineage_path.read_bytes()
                try:
                    parent_path.unlink()
                    lineage_path.unlink()
                except Exception:
                    self._restore(parent_path, previous_parent)
                    self._restore(lineage_path, previous_lineage)
                    raise
        except RepositoryLineageStoreError:
            raise
        except (CacheLockError, OSError) as exc:
            raise RepositoryLineageStoreError(
                "repository_lineage.write_failed",
                "repository-lineage evidence could not be cleared atomically",
            ) from exc

    def _optional(
        self, relative: str
    ) -> RepositoryParentSelection | RepositoryLineage | None:
        path = _metadata_path(self.root, relative)
        if not path.exists():
            return None
        contract_type = (
            RepositoryParentSelection
            if relative == REPOSITORY_PARENT_FILE
            else RepositoryLineage
        )
        return _read_contract(self.root, relative, contract_type)

    @staticmethod
    def _atomic_write(path: Path, content: bytes) -> None:
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{path.name}.", dir=path.parent
        )
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            if temporary.exists():
                temporary.unlink()

    @classmethod
    def _restore(cls, path: Path, content: bytes | None) -> None:
        if content is None:
            path.unlink(missing_ok=True)
        else:
            cls._atomic_write(path, content)


def canonical_repository_cache_url(repository_url: str) -> str:
    """Canonicalize a Git repository URL for local bare-cache keying only.

    Network Git URLs differing only by trailing ``/``, trailing ``.git``, or
    scheme/hostname case (for example ``https://github.com/org/repo`` vs
    ``https://github.com/org/repo.git``) share one local bare cache repository.
    The exact requested URL remains untouched in all lineage evidence and
    remote Git transport invocations.
    """
    parsed = urlsplit(repository_url)
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https", "ssh", "git"}:
        if scheme == "file" and parsed.path.endswith("/") and parsed.path != "/":
            return urlunsplit(
                (
                    scheme,
                    parsed.netloc,
                    parsed.path.rstrip("/"),
                    parsed.query,
                    parsed.fragment,
                )
            )
        if not scheme:
            scp = _SCP_REPOSITORY.match(repository_url)
            if scp is not None:
                scp_path = scp.group("path").rstrip("/")
                if (
                    scp_path.endswith(".git")
                    and not scp_path.endswith("/.git")
                    and len(scp_path) > 4
                ):
                    scp_path = scp_path[:-4]
                return f"{scp.group('user')}@{scp.group('host').lower()}:{scp_path}"
        return repository_url
    netloc = parsed.netloc
    if "@" in netloc:
        userinfo, hostport = netloc.rsplit("@", 1)
        netloc = f"{userinfo}@{hostport.lower()}"
    else:
        netloc = netloc.lower()
    path = parsed.path.rstrip("/")
    if path.endswith(".git") and not path.endswith("/.git") and len(path) > 4:
        path = path[:-4]
    return urlunsplit((scheme, netloc, path, parsed.query, parsed.fragment))


def default_repository_lineage_cache_root() -> Path:
    """Resolve the repository-lineage bare-repo cache root without polluting CWD.

    Respects explicit ``OBJ_DIR`` when set (Make, CI, and test isolation);
    otherwise places the shared cache under the host-native operator cache root
    from :func:`literate_ai.adapters.user_paths.resolve_host_paths`.
    """
    configured = os.environ.get("OBJ_DIR")
    if configured:
        return Path(configured).expanduser().resolve() / "repository-lineage"
    from literate_ai.adapters.user_paths import resolve_host_paths

    return Path(resolve_host_paths().cache_root).resolve() / "repository-lineage"


class GitRepositorySnapshotProvider:
    """Resolve exact Git commits and read authority without a working-tree checkout."""

    def __init__(
        self,
        cache_root: Path,
        *,
        git_binary: str = "git",
        deadline_policy: RepositoryFetchDeadlinePolicy | None = None,
        deadline_provenance: str = "framework-default",
        deadline_field_provenance: Mapping[str, str] | None = None,
        process_runner: RepositoryGitProcessRunner = run_bounded_process,
    ) -> None:
        if not git_binary:
            raise ValueError("Git binary must not be empty")
        if deadline_provenance not in {"framework-default", "cli"}:
            raise ValueError("Git deadline provenance must be framework-default or cli")
        self.cache_root = Path(cache_root)
        self.git_binary = git_binary
        self.deadline_policy = deadline_policy or RepositoryFetchDeadlinePolicy()
        self.deadline_provenance = deadline_provenance
        fields = ("total_seconds", "no_progress_seconds", "connect_seconds")
        self.deadline_field_provenance = {name: deadline_provenance for name in fields}
        if deadline_field_provenance is not None:
            supplied = dict(deadline_field_provenance)
            if set(supplied) != set(fields) or any(
                value not in {"framework-default", "project-policy", "cli"}
                for value in supplied.values()
            ):
                raise ValueError("Git deadline field provenance is invalid")
            self.deadline_field_provenance = supplied
        self._process_runner = process_runner

    def list_remote_heads(self, repository_url: str) -> tuple[str, ...]:
        """List remote branch names without checking out a working tree."""

        with self._locked_repository(repository_url) as repository:
            pass
        report_progress(f"Listing remote heads of {repository_url}")
        result = self._required(
            repository,
            "ls-remote",
            "--heads",
            "--quiet",
            repository_url,
            code="repository_lineage.heads_unavailable",
        )
        heads: list[str] = []
        for line in result.stdout.decode("utf-8", errors="strict").splitlines():
            _object_id, separator, ref = line.partition("\t")
            prefix = "refs/heads/"
            if separator and ref.startswith(prefix) and ref != prefix:
                heads.append(ref[len(prefix) :])
        return tuple(heads)

    def list_remote_tags(self, repository_url: str) -> tuple[str, ...]:
        """List remote tag names without checking out a working tree."""

        with self._locked_repository(repository_url) as repository:
            pass
        report_progress(f"Listing remote tags of {repository_url}")
        result = self._required(
            repository,
            "ls-remote",
            "--tags",
            "--quiet",
            repository_url,
            code="repository_lineage.tags_unavailable",
        )
        tags: list[str] = []
        prefix = "refs/tags/"
        for line in result.stdout.decode("utf-8", errors="strict").splitlines():
            _object_id, separator, ref = line.partition("\t")
            if not separator or not ref.startswith(prefix) or ref.endswith("^{}"):
                continue
            name = ref[len(prefix) :]
            if name:
                tags.append(name)
        return tuple(tags)

    @property
    def deadline_evidence(self) -> dict[str, object]:
        return {
            "schema": "literate-ai/repository-fetch-deadline-selection@1",
            "policy": self.deadline_policy.to_dict(),
            "policy_identity": self.deadline_policy.identity.uri,
            "provenance": self.deadline_provenance,
            "field_provenance": dict(self.deadline_field_provenance),
        }

    def _manifest_blob(self, repository: Path, revision: str) -> tuple[bytes, str]:
        root_manifest: bytes | None = None
        contained_manifest: bytes | None = None
        try:
            root_manifest = self._blob(repository, revision, _PROJECT_FILE)
        except GitRepositoryLineageError as exc:
            if exc.code != "repository_lineage.authority_missing":
                raise
        try:
            contained_manifest = self._blob(
                repository, revision, f"litai/{_PROJECT_FILE}"
            )
        except GitRepositoryLineageError as exc:
            if exc.code != "repository_lineage.authority_missing":
                raise
        if root_manifest is not None and contained_manifest is not None:
            raise GitRepositoryLineageError(
                "repository_lineage.authority_invalid",
                "repository revision declares both root and litai/ project authority",
            )
        if contained_manifest is not None:
            return contained_manifest, "litai/"
        if root_manifest is not None:
            return root_manifest, ""
        raise GitRepositoryLineageError(
            "repository_lineage.authority_missing",
            f"repository revision does not contain required authority: {_PROJECT_FILE}",
        )

    def resolve(
        self, reference: RepositoryParentReference
    ) -> ResolvedRepositorySnapshot:
        with self._locked_repository(reference.repository_url) as repository:
            revision = self._resolve_revision(repository, reference)
            authority_oids = self._tree_blob_oids(
                repository,
                revision,
                (
                    _PROJECT_FILE,
                    f"litai/{_PROJECT_FILE}",
                    REPOSITORY_PARENT_FILE,
                    f"litai/{REPOSITORY_PARENT_FILE}",
                ),
            )
            if authority_oids:
                self._ensure_blobs(
                    repository,
                    reference.repository_url,
                    revision,
                    authority_oids.values(),
                    requested_revision=reference.requested_revision,
                )
        manifest, prefix = self._manifest_blob(repository, revision)
        parent = self._blob(repository, revision, f"{prefix}{REPOSITORY_PARENT_FILE}")
        try:
            definition = parse_project_configuration(manifest)
        except ValueError as exc:
            raise GitRepositoryLineageError(
                "repository_lineage.authority_invalid",
                f"repository project authority is invalid: {exc}",
            ) from exc
        if prefix and definition.framework_directory != "litai":
            raise GitRepositoryLineageError(
                "repository_lineage.authority_invalid",
                "contained repository project authority must declare "
                "framework_directory 'litai'",
            )
        try:
            parent_selection = RepositoryParentSelection.from_dict(json.loads(parent))
        except (TypeError, ValueError, UnicodeError, json.JSONDecodeError) as exc:
            raise GitRepositoryLineageError(
                "repository_lineage.authority_invalid",
                f"repository parent authority is invalid: {exc}",
            ) from exc
        return ResolvedRepositorySnapshot(
            reference=reference,
            resolved_revision=revision,
            project_id=definition.project_id,
            project_identity=ContentIdentity(
                HashAlgorithm.SHA256, hashlib.sha256(manifest).hexdigest()
            ),
            parent_selection=parent_selection,
        )

    def update_blobs(
        self, reference: RepositoryParentReference, paths: tuple[str, ...]
    ) -> dict[str, bytes]:
        """Read historical update bases without checkout, filters, or hooks."""
        import re

        if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", reference.requested_revision):
            raise ValueError("update base recovery requires an exact commit")
        for path in paths:
            parsed = PurePosixPath(path)
            if (
                parsed.is_absolute()
                or parsed.as_posix() != path
                or ".." in parsed.parts
                or "\\" in path
            ):
                raise ValueError("unsafe update base path")
        with self._locked_repository(reference.repository_url) as repository:
            self._resolve_revision(repository, reference)
            candidate_paths = tuple(
                dict.fromkeys(
                    candidate
                    for path in paths
                    for candidate in (
                        (path,)
                        if path.startswith("litai/")
                        else (path, f"litai/{path}")
                    )
                )
            )
            if candidate_paths:
                blob_oids = self._tree_blob_oids(
                    repository, reference.requested_revision, candidate_paths
                )
                if blob_oids:
                    self._ensure_blobs(
                        repository,
                        reference.repository_url,
                        reference.requested_revision,
                        blob_oids.values(),
                    )
            result = {}
            for path in paths:
                try:
                    result[path] = self._blob(
                        repository, reference.requested_revision, path
                    )
                except GitRepositoryLineageError as exc:
                    if exc.code != "repository_lineage.authority_missing":
                        raise
                    if not path.startswith("litai/"):
                        try:
                            result[path] = self._blob(
                                repository,
                                reference.requested_revision,
                                f"litai/{path}",
                            )
                        except GitRepositoryLineageError as nested:
                            if nested.code != "repository_lineage.authority_missing":
                                raise
            return result

    def list_raw_tree(
        self,
        reference: RepositoryParentReference,
        *,
        subpaths: tuple[str, ...] = (),
    ) -> tuple[str, tuple[tuple[str, bytes, str], ...]]:
        """Resolve a Git reference and list raw tree entries without checkout."""

        for subpath in subpaths:
            parsed = PurePosixPath(subpath)
            if (
                not subpath
                or parsed.is_absolute()
                or parsed.as_posix() != subpath
                or ".." in parsed.parts
                or "\\" in subpath
            ):
                raise GitRepositoryLineageError(
                    "repository_lineage.catalog_unsafe",
                    f"unsafe repository tree subpath: {subpath!r}",
                )
        with self._locked_repository(reference.repository_url) as repository:
            revision = self._resolve_revision(repository, reference)
            args: list[str] = ["ls-tree", "-r", "-z", "--full-tree", revision]
            if subpaths:
                args.extend(["--", *subpaths])
            result = self._run(repository, *args)
            if result.returncode != 0:
                raise GitRepositoryLineageError(
                    "repository_lineage.catalog_unavailable",
                    "repository tree could not be read",
                )
            records = tuple(item for item in result.stdout.split(b"\0") if item)
            if len(records) > _MAX_CATALOG_FILES * 4:
                raise GitRepositoryLineageError(
                    "repository_lineage.catalog_oversized",
                    "repository tree exceeds the tracked-file limit",
                )
            entries: list[tuple[str, bytes, str]] = []
            for record in records:
                metadata, separator, raw_path = record.partition(b"\t")
                fields = metadata.split(b" ")
                if not separator or len(fields) != 3:
                    raise GitRepositoryLineageError(
                        "repository_lineage.catalog_invalid",
                        "repository tree contains an invalid Git record",
                    )
                mode, object_type, object_id = fields
                try:
                    path = raw_path.decode("utf-8", errors="strict")
                except UnicodeDecodeError as exc:
                    raise GitRepositoryLineageError(
                        "repository_lineage.catalog_invalid",
                        "repository tree paths must be UTF-8",
                    ) from exc
                parsed = PurePosixPath(path)
                if (
                    parsed.is_absolute()
                    or parsed.as_posix() != path
                    or ".." in parsed.parts
                    or "\\" in path
                ):
                    raise GitRepositoryLineageError(
                        "repository_lineage.catalog_unsafe",
                        f"repository tree contains an unsafe path: {path!r}",
                    )
                if object_type != b"blob" or mode not in {b"100644", b"100755"}:
                    entries.append((path, mode, ""))
                    continue
                entries.append((path, mode, object_id.decode("ascii")))
            return revision, tuple(entries)

    def read_raw_blobs(
        self,
        reference: RepositoryParentReference,
        commit: str,
        entries: tuple[tuple[str, str], ...],
    ) -> dict[str, bytes]:
        """Read exact blob payloads for selected tree entries without checkout."""

        if not entries:
            return {}
        if len(entries) > _MAX_CATALOG_FILES:
            raise GitRepositoryLineageError(
                "repository_lineage.catalog_oversized",
                "selected repository files exceed the tracked-file limit",
            )
        with self._locked_repository(reference.repository_url) as repository:
            self._ensure_blobs(
                repository,
                reference.repository_url,
                commit,
                (oid for _, oid in entries),
                requested_revision=reference.requested_revision,
            )
            batch_input = "".join(f"{oid}\n" for _, oid in entries).encode("ascii")
            try:
                batch = self._run(
                    repository,
                    "cat-file",
                    "--batch",
                    input_bytes=batch_input,
                    stdout_limit_bytes=_MAX_CATALOG_BYTES + len(entries) * 128,
                )
            except GitRepositoryLineageError as exc:
                if exc.code == "repository_lineage.git_output_limit":
                    raise GitRepositoryLineageError(
                        "repository_lineage.catalog_oversized",
                        "selected repository files exceed the total byte limit",
                    ) from exc
                raise
            if batch.returncode != 0:
                raise GitRepositoryLineageError(
                    "repository_lineage.catalog_unavailable",
                    "repository blob could not be read",
                )
        payload = batch.stdout
        offset = 0
        blobs: dict[str, bytes] = {}
        total = 0
        for path, oid in entries:
            newline = payload.find(b"\n", offset)
            if newline == -1:
                raise GitRepositoryLineageError(
                    "repository_lineage.catalog_unavailable",
                    "repository blob could not be read",
                )
            header = payload[offset:newline]
            prefix = f"{oid} blob ".encode("ascii")
            if not header.startswith(prefix):
                raise GitRepositoryLineageError(
                    "repository_lineage.catalog_unavailable",
                    "repository blob could not be read",
                )
            try:
                size = int(header[len(prefix) :])
            except ValueError as exc:
                raise GitRepositoryLineageError(
                    "repository_lineage.catalog_invalid",
                    "repository blob header is invalid",
                ) from exc
            total += size
            if total > _MAX_CATALOG_BYTES:
                raise GitRepositoryLineageError(
                    "repository_lineage.catalog_oversized",
                    "selected repository files exceed the total byte limit",
                )
            content_start = newline + 1
            content_end = content_start + size
            if (
                content_end >= len(payload)
                or payload[content_end : content_end + 1] != b"\n"
            ):
                raise GitRepositoryLineageError(
                    "repository_lineage.catalog_unavailable",
                    "repository blob could not be read",
                )
            blobs[path] = payload[content_start:content_end]
            offset = content_end + 1
        if offset != len(payload):
            raise GitRepositoryLineageError(
                "repository_lineage.catalog_invalid",
                "repository blob stream contained trailing data",
            )
        return blobs

    def catalog(self, node) -> ResolvedRepositoryCatalog:
        """Read declared catalog roots at one locked revision without checkout."""

        from literate_ai.contracts import RepositoryLineageNode

        if not isinstance(node, RepositoryLineageNode):
            raise TypeError("repository catalog resolution requires a lineage node")
        reference = RepositoryParentReference(
            node.repository_url, node.resolved_revision
        )
        with self._locked_repository(node.repository_url) as repository:
            revision = self._resolve_revision(repository, reference)
            if revision != node.resolved_revision:
                raise GitRepositoryLineageError(
                    "repository_lineage.revision_changed",
                    "exact repository revision changed during catalog resolution",
                )
            manifest_oids = self._tree_blob_oids(
                repository,
                revision,
                (_PROJECT_FILE, f"litai/{_PROJECT_FILE}"),
            )
            if manifest_oids:
                self._ensure_blobs(
                    repository,
                    node.repository_url,
                    revision,
                    manifest_oids.values(),
                )
            manifest, _prefix = self._manifest_blob(repository, revision)
            if (
                ContentIdentity(
                    HashAlgorithm.SHA256, hashlib.sha256(manifest).hexdigest()
                )
                != node.project_identity
            ):
                raise GitRepositoryLineageError(
                    "repository_lineage.project_changed",
                    "repository project authority differs from the resolved lineage",
                )
            try:
                definition = parse_project_configuration(manifest)
            except ValueError as exc:
                raise GitRepositoryLineageError(
                    "repository_lineage.authority_invalid",
                    f"repository project authority is invalid: {exc}",
                ) from exc
            roots = tuple(
                sorted(
                    set(
                        definition.component_roots
                        + definition.flavor_roots
                        + definition.skill_roots
                        + definition.mcp_roots
                        + definition.workflow_roots
                        + definition.routing_roots
                    )
                )
            )
            if not roots:
                return ResolvedRepositoryCatalog(node, definition, ())
            result = self._run(
                repository,
                "ls-tree",
                "-r",
                "-z",
                "--full-tree",
                revision,
                "--",
                *roots,
            )
            if result.returncode != 0:
                raise GitRepositoryLineageError(
                    "repository_lineage.catalog_unavailable",
                    "repository catalog tree could not be read",
                )
            records = tuple(item for item in result.stdout.split(b"\0") if item)
            if len(records) > _MAX_CATALOG_FILES:
                raise GitRepositoryLineageError(
                    "repository_lineage.catalog_oversized",
                    "repository catalog exceeds the tracked-file limit",
                )
            entries: list[tuple[str, bytes, str]] = []
            for record in records:
                metadata, separator, raw_path = record.partition(b"\t")
                fields = metadata.split(b" ")
                if not separator or len(fields) != 3:
                    raise GitRepositoryLineageError(
                        "repository_lineage.catalog_invalid",
                        "repository catalog tree contains an invalid Git record",
                    )
                mode, object_type, object_id = fields
                if object_type != b"blob" or mode not in {b"100644", b"100755"}:
                    raise GitRepositoryLineageError(
                        "repository_lineage.catalog_unsafe",
                        "repository catalogs may contain only regular tracked files",
                    )
                try:
                    path = raw_path.decode("utf-8", errors="strict")
                except UnicodeDecodeError as exc:
                    raise GitRepositoryLineageError(
                        "repository_lineage.catalog_invalid",
                        "repository catalog paths must be UTF-8",
                    ) from exc
                parsed = PurePosixPath(path)
                if (
                    parsed.is_absolute()
                    or parsed.as_posix() != path
                    or ".." in parsed.parts
                    or "\\" in path
                ):
                    raise GitRepositoryLineageError(
                        "repository_lineage.catalog_unsafe",
                        "repository catalog contains an unsafe path",
                    )
                entries.append((path, mode, object_id.decode("ascii")))
            if not entries:
                return ResolvedRepositoryCatalog(node, definition, ())
            self._ensure_blobs(
                repository,
                node.repository_url,
                revision,
                (oid for _, _, oid in entries),
            )
        batch_input = "".join(f"{oid}\n" for _, _, oid in entries).encode("ascii")
        try:
            batch = self._run(
                repository,
                "cat-file",
                "--batch",
                input_bytes=batch_input,
                stdout_limit_bytes=_MAX_CATALOG_BYTES + len(entries) * 128,
            )
        except GitRepositoryLineageError as exc:
            if exc.code == "repository_lineage.git_output_limit":
                raise GitRepositoryLineageError(
                    "repository_lineage.catalog_oversized",
                    "repository catalog exceeds the total byte limit",
                ) from exc
            raise
        if batch.returncode != 0:
            raise GitRepositoryLineageError(
                "repository_lineage.catalog_unavailable",
                "repository catalog blob could not be read",
            )
        payload = batch.stdout
        offset = 0
        files: list[RepositoryCatalogFile] = []
        total = 0
        for path, mode, oid in entries:
            newline = payload.find(b"\n", offset)
            if newline == -1:
                raise GitRepositoryLineageError(
                    "repository_lineage.catalog_unavailable",
                    "repository catalog blob could not be read",
                )
            header = payload[offset:newline]
            prefix = f"{oid} blob ".encode("ascii")
            if not header.startswith(prefix):
                raise GitRepositoryLineageError(
                    "repository_lineage.catalog_unavailable",
                    "repository catalog blob could not be read",
                )
            try:
                size = int(header[len(prefix) :])
            except ValueError as exc:
                raise GitRepositoryLineageError(
                    "repository_lineage.catalog_invalid",
                    "repository catalog blob header is invalid",
                ) from exc
            total += size
            if total > _MAX_CATALOG_BYTES:
                raise GitRepositoryLineageError(
                    "repository_lineage.catalog_oversized",
                    "repository catalog exceeds the total byte limit",
                )
            content_start = newline + 1
            content_end = content_start + size
            if (
                content_end >= len(payload)
                or payload[content_end : content_end + 1] != b"\n"
            ):
                raise GitRepositoryLineageError(
                    "repository_lineage.catalog_unavailable",
                    "repository catalog blob could not be read",
                )
            files.append(
                RepositoryCatalogFile(
                    path,
                    payload[content_start:content_end],
                    executable=mode == b"100755",
                )
            )
            offset = content_end + 1
        if offset != len(payload):
            raise GitRepositoryLineageError(
                "repository_lineage.catalog_invalid",
                "repository catalog batch stream contained unexpected trailing bytes",
            )
        return ResolvedRepositoryCatalog(
            node, definition, tuple(sorted(files, key=lambda x: x.path))
        )

    @contextmanager
    def _locked_repository(self, repository_url: str) -> Iterator[Path]:
        """Hold one process-safe lock for this repository's derived bare-cache entry.

        The lock is keyed by the same content-derived hash used for the cache
        entry's directory name, so unrelated repository identities never share
        a lock and stay concurrent. The lock guards bare-cache creation and
        the fetch that follows: two processes racing an uncoordinated fetch
        into the same bare cache previously collided on Git's own lock files
        (`repository_lineage.fetch_failed`, issue #324). The underlying
        `exclusive_cache_lock` is an OS-level advisory lock (``flock``/
        ``msvcrt.locking``) tied to an open file descriptor, so a killed or
        crashed owner releases it automatically when its descriptor closes --
        there is no PID file to go stale and no unrecoverable lock.
        """

        canonical_url = canonical_repository_cache_url(repository_url)
        key = hashlib.sha256(canonical_url.encode("utf-8")).hexdigest()
        root = self.cache_root.resolve()
        if root.exists() and (root.is_symlink() or not root.is_dir()):
            raise GitRepositoryLineageError(
                "repository_lineage.cache_unsafe",
                "repository-lineage cache root must be a regular directory",
            )
        root.mkdir(parents=True, exist_ok=True)
        lock_path = root / f"{key}.lock"
        try:
            with exclusive_cache_lock(lock_path):
                yield self._ensure_repository(root, key)
        except CacheLockError as exc:
            raise GitRepositoryLineageError(
                "repository_lineage.cache_lock_unavailable",
                "repository-lineage cache entry lock could not be acquired for "
                f"entry {key} (another process may be fetching this repository, "
                "or it left a stale lock)",
            ) from exc

    def _ensure_repository(self, root: Path, key: str) -> Path:
        repository = root / f"{key}.git"
        if path_is_link_or_reparse(repository):
            raise GitRepositoryLineageError(
                "repository_lineage.cache_unsafe",
                "repository-lineage cache entry cannot be a symbolic link",
            )
        if not repository.exists():
            repository.mkdir()
            try:
                self._required(
                    repository,
                    "init",
                    "--bare",
                    ".",
                    code="repository_lineage.git_unavailable",
                )
            except Exception:
                shutil.rmtree(repository, ignore_errors=True)
                raise
        elif not repository.is_dir():
            raise GitRepositoryLineageError(
                "repository_lineage.cache_unsafe",
                "repository-lineage cache entry must be a directory",
            )
        return repository

    def _cached_commit(self, repository: Path, commit_oid: str) -> str | None:
        self._require_local_object_store(repository)
        present = self._run(repository, "cat-file", "-t", commit_oid)
        if present.returncode == 0 and present.stdout.strip() == b"commit":
            revision = self._required_text(
                repository,
                "rev-parse",
                "--verify",
                commit_oid + "^{commit}",
                code="repository_lineage.revision_unavailable",
            ).strip()
            if revision != commit_oid:
                raise GitRepositoryLineageError(
                    "repository_lineage.revision_changed",
                    "cached commit differs from the exact requested object",
                )
            return revision
        return None

    def _remote_ref_commit(
        self, repository: Path, reference: RepositoryParentReference
    ) -> str | None:
        """Resolve a remote ref to its exact advertised commit OID via ls-remote."""
        requested = reference.requested_revision
        if requested == "HEAD":
            patterns: tuple[str, ...] = ("HEAD",)
        elif requested.startswith("refs/"):
            patterns = (requested, f"{requested}^{{}}")
        else:
            patterns = (
                f"refs/heads/{requested}",
                f"refs/tags/{requested}",
                f"refs/tags/{requested}^{{}}",
            )
        result = self._run(
            repository,
            "ls-remote",
            "--quiet",
            reference.repository_url,
            *patterns,
        )
        if result.returncode != 0:
            return None
        matches: dict[str, str] = {}
        for line in result.stdout.decode("utf-8", errors="replace").splitlines():
            oid, separator, ref = line.partition("\t")
            if separator and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", oid):
                matches[ref] = oid
        if requested == "HEAD":
            return matches.get("HEAD")
        if requested.startswith("refs/"):
            return matches.get(f"{requested}^{{}}") or matches.get(requested)
        head_oid = matches.get(f"refs/heads/{requested}")
        tag_oid = matches.get(f"refs/tags/{requested}^{{}}") or matches.get(
            f"refs/tags/{requested}"
        )
        if head_oid and tag_oid and head_oid != tag_oid:
            return None
        return tag_oid or head_oid

    def _resolve_revision(
        self, repository: Path, reference: RepositoryParentReference
    ) -> str:
        requested = reference.requested_revision
        if re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", requested):
            cached = self._cached_commit(repository, requested)
            if cached is not None:
                return cached
        else:
            remote_commit = self._remote_ref_commit(repository, reference)
            if remote_commit is not None:
                cached = self._cached_commit(repository, remote_commit)
                if cached is not None:
                    return cached
        # Mutable refs and absent exact objects still use the existing bounded
        # transport. FETCH_HEAD is consumed only for this actual fetch.
        self._fetch(repository, reference)
        revision = self._required_text(
            repository,
            "rev-parse",
            "--verify",
            "FETCH_HEAD^{commit}",
            code="repository_lineage.revision_unavailable",
        ).strip()
        # Retain a local cache ref so future shallow fetches negotiate existing
        # commits as `have` and transfer only changed objects rather than
        # re-downloading the full repository snapshot.
        self._run(repository, "update-ref", f"refs/litai-cache/{revision}", revision)
        return revision

    def _require_local_object_store(self, repository: Path) -> None:
        # Internal caches are direct bare stores. A shallow boundary is valid;
        # borrowed object stores, partial clones and configuration delegation
        # must not turn an exact local read into another authority or transport.
        for relative in (
            "HEAD",
            "config",
            "commondir",
            "info",
            "info/grafts",
            "objects",
            "objects/info",
            "objects/info/alternates",
            "objects/pack",
        ):
            if path_is_link_or_reparse(repository / relative):
                raise GitRepositoryLineageError(
                    "repository_lineage.cache_unsafe", "repository cache is redirected"
                )
        # Check backing entries, not just their parent directories. This reads
        # bounded no-follow metadata, without rehashing historical blob content.
        pending = [repository / "objects"]
        observed = 0
        try:
            while pending:
                with os.scandir(pending.pop()) as children:
                    for child in children:
                        observed += 1
                        if observed > _MAX_CACHE_OBJECT_ENTRIES:
                            raise GitRepositoryLineageError(
                                "repository_lineage.cache_unsafe",
                                "repository object inventory exceeds "
                                "the local-cache bound",
                            )
                        # Windows DirEntry hints omit the real hard-link count.
                        metadata = os.stat(child.path, follow_symlinks=False)
                        if stat_is_link_or_reparse(metadata):
                            raise GitRepositoryLineageError(
                                "repository_lineage.cache_unsafe",
                                "repository object backing is redirected",
                            )
                        if stat.S_ISDIR(metadata.st_mode):
                            pending.append(Path(child.path))
                        elif (
                            not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1
                        ):
                            raise GitRepositoryLineageError(
                                "repository_lineage.cache_unsafe",
                                "repository objects require "
                                "private regular backing files",
                            )
        except OSError as exc:
            raise GitRepositoryLineageError(
                "repository_lineage.cache_unsafe",
                "repository object backing could not be inspected safely",
            ) from exc
        if any(
            (repository / name).exists()
            for name in (
                "commondir",
                "info/grafts",
                "objects/info/alternates",
            )
        ) or any((repository / "objects/pack").glob("*.promisor")):
            raise GitRepositoryLineageError(
                "repository_lineage.cache_unsafe",
                "repository cache must contain its own non-promisor objects",
            )
        configuration = self._run(
            repository,
            "config",
            "--local",
            "--no-includes",
            "--name-only",
            "--get-regexp",
            r"^(include\.|includeif\.|extensions\.(partialclone|worktreeconfig)$|"
            r"remote\..*\.promisor$|core\.worktree$)",
        )
        if configuration.returncode != 1:
            raise GitRepositoryLineageError(
                "repository_lineage.cache_unsafe",
                "repository cache configuration is unavailable "
                "or delegates object ownership",
            )

    def _tree_blob_oids(
        self, repository: Path, revision: str, paths: tuple[str, ...]
    ) -> dict[str, str]:
        if not paths:
            return {}
        result = self._run(
            repository,
            "ls-tree",
            "-z",
            "--full-tree",
            revision,
            "--",
            *paths,
        )
        if result.returncode != 0:
            return {}
        mapping: dict[str, str] = {}
        for record in result.stdout.split(b"\0"):
            if not record:
                continue
            metadata, separator, raw_path = record.partition(b"\t")
            fields = metadata.split(b" ")
            if not separator or len(fields) != 3:
                continue
            mode, object_type, object_id = fields
            if object_type != b"blob" or mode not in {b"100644", b"100755"}:
                continue
            try:
                path = raw_path.decode("utf-8", errors="strict")
            except UnicodeDecodeError:
                continue
            mapping[path] = object_id.decode("ascii")
        return mapping

    def _missing_blob_oids(
        self, repository: Path, oids: Iterable[str]
    ) -> tuple[str, ...]:
        unique = tuple(sorted(set(oids)))
        if not unique:
            return ()
        batch_input = "".join(f"{oid}\n" for oid in unique).encode("ascii")
        result = self._run(
            repository,
            "cat-file",
            "--batch-check",
            input_bytes=batch_input,
            stdout_limit_bytes=max(_MAX_AUTHORITY_BYTES, len(unique) * 128),
        )
        if result.returncode != 0:
            return unique
        missing: list[str] = []
        for line in result.stdout.decode("utf-8", errors="replace").splitlines():
            if line.endswith(" missing"):
                oid, _sep, _rest = line.partition(" ")
                if oid:
                    missing.append(oid)
        return tuple(missing)

    def _strip_promisor_state(self, repository: Path, repository_url: str) -> None:
        """Remove partial-clone promisor markers created by filtered fetches.

        Local cache reads must remain strictly non-promisor and never delegate
        object reads back to a remote transport.
        """
        pack_dir = repository / "objects" / "pack"
        if pack_dir.is_dir() and not path_is_link_or_reparse(pack_dir):
            for marker in pack_dir.glob("*.promisor"):
                if not path_is_link_or_reparse(marker):
                    marker.unlink(missing_ok=True)
        self._run(
            repository,
            "config",
            "--local",
            "--no-includes",
            "--remove-section",
            f"remote.{repository_url}",
        )
        partial = self._run(
            repository,
            "config",
            "--local",
            "--no-includes",
            "--get",
            "extensions.partialclone",
        )
        if (
            partial.returncode == 0
            and partial.stdout.decode("utf-8", errors="replace").strip()
            == repository_url
        ):
            self._run(
                repository,
                "config",
                "--local",
                "--no-includes",
                "--unset",
                "extensions.partialclone",
            )
        remaining_extensions = self._run(
            repository,
            "config",
            "--local",
            "--no-includes",
            "--name-only",
            "--get-regexp",
            r"^extensions\.",
        )
        if remaining_extensions.returncode == 1:
            self._run(
                repository,
                "config",
                "--local",
                "--no-includes",
                "core.repositoryformatversion",
                "0",
            )

    def _ensure_blobs(
        self,
        repository: Path,
        repository_url: str,
        revision: str,
        oids: Iterable[str],
        *,
        requested_revision: str | None = None,
    ) -> None:
        missing = self._missing_blob_oids(repository, oids)
        if not missing:
            return
        for offset in range(0, len(missing), _BLOB_FETCH_BATCH_SIZE):
            chunk = missing[offset : offset + _BLOB_FETCH_BATCH_SIZE]
            report_progress(
                f"Fetching {len(chunk)} required blob(s) from {repository_url}"
            )
            try:
                fetched = self._run(
                    repository,
                    "fetch",
                    "--force",
                    "--no-tags",
                    "--no-write-fetch-head",
                    "--no-recurse-submodules",
                    "--no-auto-gc",
                    "--progress",
                    repository_url,
                    *chunk,
                    config_options=("fetch.negotiationAlgorithm=noop",),
                )
            finally:
                self._strip_promisor_state(repository, repository_url)
            if fetched.returncode != 0 or self._missing_blob_oids(repository, chunk):
                self._fetch_unfiltered(
                    repository,
                    RepositoryParentReference(
                        repository_url, requested_revision or revision
                    ),
                    refetch=True,
                )
                return

    def _fetch_unfiltered(
        self,
        repository: Path,
        reference: RepositoryParentReference,
        *,
        refetch: bool,
    ) -> None:
        arguments: list[str] = [
            "fetch",
            "--force",
            "--depth=1",
            "--no-recurse-submodules",
            # This also disables modern Git's automatic maintenance. A detached
            # child can rewrite shallow state after our cache lock is released.
            "--no-auto-gc",
            "--progress",
        ]
        if refetch:
            result = self._run(
                repository,
                *arguments,
                "--refetch",
                reference.repository_url,
                reference.requested_revision,
            )
            if result.returncode == 0:
                return
            stderr_lower = result.stderr.decode("utf-8", errors="replace").lower()
            if "refetch" in stderr_lower and (
                "unknown option" in stderr_lower or "usage:" in stderr_lower
            ):
                if re.fullmatch(
                    r"[0-9a-f]{40}|[0-9a-f]{64}", reference.requested_revision
                ):
                    self._run(
                        repository,
                        "update-ref",
                        "-d",
                        f"refs/litai-cache/{reference.requested_revision}",
                    )
            else:
                detail = result.stderr.decode("utf-8", errors="replace").splitlines()
                suffix = f": {detail[-1][-500:]}" if detail else ""
                raise GitRepositoryLineageError(
                    "repository_lineage.fetch_failed",
                    "Git could not resolve repository lineage"
                    f" (elapsed_seconds={result.elapsed_seconds:.3f}, "
                    f"deadline_seconds={self.deadline_policy.total_seconds}, "
                    f"policy_identity={self.deadline_policy.identity.uri}, "
                    f"provenance={self.deadline_provenance}){suffix}",
                )
        self._required(
            repository,
            *arguments,
            reference.repository_url,
            reference.requested_revision,
            code="repository_lineage.fetch_failed",
        )

    def _fetch(self, repository: Path, reference: RepositoryParentReference) -> None:
        report_progress(
            f"Fetching {reference.repository_url}#{reference.requested_revision}"
        )
        self._require_local_object_store(repository)
        try:
            filtered = self._run(
                repository,
                "fetch",
                "--force",
                "--depth=1",
                "--filter=blob:none",
                "--no-recurse-submodules",
                # This also disables modern Git's automatic maintenance. A detached
                # child can rewrite shallow state after our cache lock is released.
                "--no-auto-gc",
                "--progress",
                reference.repository_url,
                reference.requested_revision,
            )
        finally:
            self._strip_promisor_state(repository, reference.repository_url)
        if filtered.returncode == 0:
            return
        stderr_lower = filtered.stderr.decode("utf-8", errors="replace").lower()
        if any(
            token in stderr_lower
            for token in (
                "filter",
                "partial clone",
                "unknown option",
                "does not support",
                "not supported",
                "unsupported",
            )
        ):
            self._fetch_unfiltered(repository, reference, refetch=False)
            return
        detail = filtered.stderr.decode("utf-8", errors="replace").splitlines()
        suffix = f": {detail[-1][-500:]}" if detail else ""
        raise GitRepositoryLineageError(
            "repository_lineage.fetch_failed",
            "Git could not resolve repository lineage"
            f" (elapsed_seconds={filtered.elapsed_seconds:.3f}, "
            f"deadline_seconds={self.deadline_policy.total_seconds}, "
            f"policy_identity={self.deadline_policy.identity.uri}, "
            f"provenance={self.deadline_provenance}){suffix}",
        )

    def _blob(self, repository: Path, revision: str, path: str) -> bytes:
        result = self._run(repository, "show", f"{revision}:{path}")
        if result.returncode != 0:
            raise GitRepositoryLineageError(
                "repository_lineage.authority_missing",
                f"repository revision does not contain required authority: {path}",
            )
        if len(result.stdout) > _MAX_AUTHORITY_BYTES:
            raise GitRepositoryLineageError(
                "repository_lineage.authority_oversized",
                f"repository authority exceeds the byte limit: {path}",
            )
        return result.stdout

    def _required_text(
        self,
        repository: Path,
        *arguments: str,
        code: str,
    ) -> str:
        return self._required(repository, *arguments, code=code).stdout.decode(
            "utf-8", errors="strict"
        )

    def _required(
        self,
        repository: Path,
        *arguments: str,
        code: str,
    ) -> BoundedProcessResult:
        result = self._run(repository, *arguments)
        if result.returncode != 0:
            detail = result.stderr.decode("utf-8", errors="replace").splitlines()
            suffix = f": {detail[-1][-500:]}" if detail else ""
            raise GitRepositoryLineageError(
                code,
                "Git could not resolve repository lineage"
                f" (elapsed_seconds={result.elapsed_seconds:.3f}, "
                f"deadline_seconds={self.deadline_policy.total_seconds}, "
                f"policy_identity={self.deadline_policy.identity.uri}, "
                f"provenance={self.deadline_provenance}){suffix}",
            )
        return result

    def _run(
        self,
        repository: Path,
        *arguments: str,
        input_bytes: bytes | None = None,
        stdout_limit_bytes: int = _MAX_AUTHORITY_BYTES,
        config_options: tuple[str, ...] = (),
    ) -> BoundedProcessResult:
        executable = shutil.which(self.git_binary)
        if executable is None:
            raise GitRepositoryLineageError(
                "repository_lineage.git_unavailable",
                "Git is required to resolve repository parents; install Git and retry",
            )
        local_objects = bool(arguments) and arguments[0] in {
            "cat-file",
            "show",
            "ls-tree",
            "rev-parse",
            "config",
            "update-ref",
        }
        environment = {
            key: value
            for key, value in os.environ.items()
            if not local_objects or not key.upper().startswith("GIT_")
        }
        local_options: tuple[str, ...] = ()
        if local_objects:
            environment.update(
                GIT_CONFIG_GLOBAL=os.devnull,
                GIT_CONFIG_NOSYSTEM="1",
                GIT_NO_REPLACE_OBJECTS="1",
                GIT_NO_LAZY_FETCH="1",
                GIT_ALLOW_PROTOCOL="",
            )
            local_options = ("--no-replace-objects", f"--git-dir={repository}")
        environment.update(
            {
                "GIT_TERMINAL_PROMPT": "0",
                "GIT_OPTIONAL_LOCKS": "0",
                "GIT_SSH_COMMAND": (
                    "ssh -o BatchMode=yes -o ConnectionAttempts=1 "
                    f"-o ConnectTimeout={self.deadline_policy.connect_seconds}"
                ),
                "LC_ALL": "C",
            }
        )
        is_fetch = bool(arguments) and arguments[0] == "fetch"
        extra_kwargs: dict[str, object] = {}
        if input_bytes is not None:
            extra_kwargs["input_bytes"] = input_bytes
            extra_kwargs["input_limit_bytes"] = max(64 * 1024, len(input_bytes))
        try:
            config_args = tuple(
                part for option in config_options for part in ("-c", option)
            )
            return self._process_runner(
                (
                    executable,
                    "-c",
                    f"core.hooksPath={os.devnull}",
                    *(("-c", "core.longpaths=true") if os.name == "nt" else ()),
                    *config_args,
                    *local_options,
                    "-C",
                    str(repository),
                    *arguments,
                ),
                cwd=repository,
                environment=environment,
                timeout_seconds=(
                    self.deadline_policy.total_seconds
                    if is_fetch
                    else _NON_FETCH_GIT_TIMEOUT_SECONDS
                ),
                inactivity_timeout_seconds=(
                    self.deadline_policy.no_progress_seconds if is_fetch else None
                ),
                stdout_limit_bytes=stdout_limit_bytes,
                stderr_limit_bytes=_MAX_GIT_DIAGNOSTIC_BYTES,
                error_prefix="repository_lineage.git",
                **extra_kwargs,
            )
        except BuildError as exc:
            if exc.code.endswith("_no_progress_timeout"):
                code = "repository_lineage.fetch_no_progress_timeout"
            elif exc.code.endswith("_timeout"):
                code = "repository_lineage.fetch_timeout"
            elif exc.code.endswith("_output_stream"):
                code = "repository_lineage.git_output_stream"
            elif exc.code.endswith("_output_limit"):
                code = "repository_lineage.git_output_limit"
            else:
                code = "repository_lineage.git_failed"
            raise GitRepositoryLineageError(
                code,
                "Git could not be executed safely while resolving repository lineage: "
                f"{exc}; policy_identity={self.deadline_policy.identity.uri}; "
                f"provenance={self.deadline_provenance}",
            ) from exc


__all__ = [
    "FilesystemRepositoryLineageStore",
    "GitRepositoryLineageError",
    "GitRepositorySnapshotProvider",
    "RepositoryGitProcessRunner",
    "REPOSITORY_LINEAGE_FILE",
    "REPOSITORY_PARENT_FILE",
    "RepositoryLineageStoreError",
    "canonical_repository_cache_url",
    "default_repository_lineage_cache_root",
    "repository_parent_reference",
    "serialize_repository_lineage",
]
