"""Verified base custody and deterministic text merging for project updates.

The checkpoint records upstream bytes, never the merged local overlay. It is
committed with the update transaction, so a second update has the correct base.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import subprocess
import tempfile
from dataclasses import replace
from pathlib import Path, PurePosixPath

from literate_ai._lazy import load_symbol, load_symbols
from literate_ai.contracts import ContentIdentity, ProjectUpdateClassification
from literate_ai.projects import (
    ProjectConfigurationStore,
    contained_catalog_coordinates,
)

CHECKPOINT = ".literate/update-bases.json"
SCHEMA = "literate-ai/update-bases@1"
MAX_BYTES = 64 * 1024 * 1024


def digest(content: bytes) -> str:
    return "sha256:" + hashlib.sha256(content).hexdigest()


def safe_path(root: Path, relative: str) -> Path:
    ProjectUpdateError, _project_path = load_symbols(
        "literate_ai.adapters.project_updates", "ProjectUpdateError", "_project_path"
    )

    parsed = PurePosixPath(relative)
    if (
        not relative
        or not parsed.parts
        or parsed.is_absolute()
        or parsed.as_posix() != relative
        or ".." in parsed.parts
        or "\\" in relative
        or ":" in relative
        or parsed.parts[0] == ".git"
    ):
        raise ProjectUpdateError("project.update_path_unsafe", "unsafe update path")
    return _project_path(root, relative)


class UpdateBases:
    def __init__(self, root: Path):
        ProjectUpdateError = load_symbol(
            "literate_ai.adapters.project_updates", "ProjectUpdateError"
        )

        self.root = root
        context = ProjectConfigurationStore.context(root)
        self.checkpoint = (
            context.framework_path(CHECKPOINT).relative_to(root).as_posix()
        )
        self.metadata_prefix = (
            context.framework_path(".literate").relative_to(root).as_posix() + "/"
        )
        path = safe_path(root, self.checkpoint)
        if path.is_file() and path.stat().st_size > MAX_BYTES:
            raise ProjectUpdateError(
                "project.update_base_oversized", "update baseline exceeds byte limit"
            )
        self._decode(path.read_bytes() if path.is_file() else None)

    @classmethod
    def from_observed(
        cls, root: Path, content: bytes | None, *, maximum_entries: int | None = None
    ) -> UpdateBases:
        """Decode an already bounded observation without reopening its checkpoint.

        This is store data, not ownership or write authority. Publication still
        requires the original bytes to match the actual current checkpoint.
        """
        result = cls.__new__(cls)
        result.root = root
        context = ProjectConfigurationStore.context(root)
        result.checkpoint = (
            context.framework_path(CHECKPOINT).relative_to(root).as_posix()
        )
        result.metadata_prefix = (
            context.framework_path(".literate").relative_to(root).as_posix() + "/"
        )
        result._decode(content, maximum_entries=maximum_entries)
        return result

    def _decode(
        self, content: bytes | None, *, maximum_entries: int | None = None
    ) -> None:
        ProjectUpdateError = load_symbol(
            "literate_ai.adapters.project_updates", "ProjectUpdateError"
        )

        root = self.root
        self.original = content
        self.blobs: dict[str, bytes] = {}
        # Layout provenance checks depend on the legacy scope inventory for
        # projects without tracked mixin paths.
        self.scopes: dict[str, dict[str, str]] = {
            "framework": {},
            "catalog": {},
        }
        self.sources: dict[str, str] = {}
        self.created_directories: list[Path] = []
        self.entry_count = 0
        if maximum_entries is not None and (
            type(maximum_entries) is not int or maximum_entries < 0
        ):
            raise ProjectUpdateError(
                "project.update_base_invalid", "invalid entry bound"
            )
        if self.original is None:
            return
        try:
            if not isinstance(self.original, bytes):
                raise ValueError("checkpoint observation must contain bytes")
            if len(self.original) > MAX_BYTES:
                raise ValueError("checkpoint exceeds byte limit")
            value = json.loads(self.original)
            required_keys = {"schema", "blobs", "framework", "catalog", "sources"}
            allowed_keys = required_keys | {"mixin"}
            if (
                not isinstance(value, dict)
                or not required_keys.issubset(value)
                or not set(value).issubset(allowed_keys)
                or value["schema"] != SCHEMA
            ):
                raise ValueError("unsupported checkpoint")
            present_scopes = tuple(self.scopes)
            if "mixin" in value:
                present_scopes += ("mixin",)
            inventories = (*present_scopes, "blobs", "sources")
            if any(not isinstance(value[key], dict) for key in inventories):
                raise ValueError("checkpoint inventories must be mappings")
            self.entry_count = sum(len(value[key]) for key in inventories)
            if maximum_entries is not None and self.entry_count > maximum_entries:
                raise ValueError("checkpoint entries exceed the explicit bound")
            for key, encoded in value["blobs"].items():
                content = base64.b64decode(encoded, validate=True)
                if digest(content) != key:
                    raise ValueError("base content identity mismatch")
                self.blobs[key] = content
            for scope in present_scopes:
                for relative, key in value[scope].items():
                    safe_path(root, relative)
                    if relative.startswith(self.metadata_prefix):
                        raise ValueError("update metadata cannot be a merge target")
                    ContentIdentity.parse_uri(key)
                    self.scopes.setdefault(scope, {})[relative] = key
            for relative, ref in value["sources"].items():
                safe_path(root, relative)
                if not isinstance(ref, str) or not ref.startswith("git:"):
                    raise ValueError("invalid historical source")
                self.sources[relative] = ref
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            raise ProjectUpdateError("project.update_base_invalid", str(exc)) from exc

    def identities(self, scope: str) -> dict[str, ContentIdentity]:
        paths = self.scopes.get(scope, {}) if scope == "mixin" else self.scopes[scope]
        return {path: ContentIdentity.parse_uri(key) for path, key in paths.items()}

    def get(self, identity: ContentIdentity | None) -> bytes | None:
        return None if identity is None else self.blobs.get(identity.uri)

    def retain(self, content: bytes) -> None:
        self.blobs[digest(content)] = content

    def remember_catalog(self, imports) -> None:
        """Retain unresolved provenance before the import manifest is advanced."""
        for imported in imports:
            for file in imported.files:
                self.scopes["catalog"].setdefault(file.path, file.identity)
                if imported.source.ref.startswith("git:"):
                    self.sources.setdefault(file.path, imported.source.ref)

    def advance(self, scope: str, path: str, content: bytes | None) -> None:
        safe_path(self.root, path)
        paths = (
            self.scopes.setdefault(scope, {})
            if scope == "mixin"
            else self.scopes[scope]
        )
        if content is None:
            paths.pop(path, None)
            if scope == "mixin" and not paths:
                del self.scopes[scope]
            if scope == "catalog":
                self.sources.pop(path, None)
        else:
            self.retain(content)
            paths[path] = digest(content)

    def serialized(self) -> bytes:
        ProjectUpdateError = load_symbol(
            "literate_ai.adapters.project_updates", "ProjectUpdateError"
        )

        payload: dict[str, object] = {
            "schema": SCHEMA,
            "framework": self.scopes["framework"],
            "catalog": self.scopes["catalog"],
            "sources": self.sources,
            "blobs": {
                key: base64.b64encode(blob).decode("ascii")
                for key, blob in sorted(self.blobs.items())
            },
        }
        if self.scopes.get("mixin"):
            payload["mixin"] = self.scopes["mixin"]
        content = (json.dumps(payload, sort_keys=True, indent=2) + "\n").encode()
        if len(content) > MAX_BYTES:
            raise ProjectUpdateError(
                "project.update_base_oversized", "update baseline exceeds byte limit"
            )
        return content

    def write(self) -> None:
        _write_exact = load_symbol(
            "literate_ai.adapters.project_update_apply", "_write_exact"
        )
        ProjectUpdateError = load_symbol(
            "literate_ai.adapters.project_updates", "ProjectUpdateError"
        )

        path = safe_path(self.root, self.checkpoint)
        observed = path.read_bytes() if path.is_file() else None
        if observed != self.original:
            raise ProjectUpdateError(
                "project.update_base_changed", "update baseline changed; re-plan"
            )
        content = self.serialized()
        if content != self.original:
            parent = path.parent
            while parent != self.root and not parent.exists():
                self.created_directories.append(parent)
                parent = parent.parent
            _write_exact(path, content)

    def rollback(self) -> None:
        _write_exact = load_symbol(
            "literate_ai.adapters.project_update_apply", "_write_exact"
        )

        path = safe_path(self.root, self.checkpoint)
        if self.original is None:
            path.unlink(missing_ok=True)
        else:
            _write_exact(path, self.original)
        for directory in self.created_directories:
            try:
                directory.rmdir()
            except OSError:
                pass


def _sanitized_git_environment() -> dict[str, str]:
    environment = {
        key: value for key, value in os.environ.items() if not key.startswith("GIT_")
    }
    environment.update(
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_ALLOW_PROTOCOL="",
        GIT_NO_LAZY_FETCH="1",
        GIT_NO_REPLACE_OBJECTS="1",
    )
    return environment


def _run_git_merge_file(
    base: bytes,
    ours: bytes,
    theirs: bytes,
    *,
    labels: tuple[str, str, str] | None = None,
) -> tuple[int, bytes] | None:
    ProjectUpdateError = load_symbol(
        "literate_ai.adapters.project_updates", "ProjectUpdateError"
    )

    for content in (base, ours, theirs):
        if len(content) > 16 * 1024 * 1024 or b"\0" in content:
            return None
        try:
            content.decode("utf-8")
        except UnicodeDecodeError:
            return None
    with tempfile.TemporaryDirectory(prefix="litai-merge-") as directory:
        paths = [Path(directory) / name for name in ("ours", "base", "theirs")]
        for path, content in zip(paths, (ours, base, theirs), strict=True):
            path.write_bytes(content)
        command = ["git", "merge-file", "--stdout", "--diff3"]
        if labels is not None:
            for label in labels:
                command.extend(["-L", label])
        command.extend(str(p) for p in paths)
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                env=_sanitized_git_environment(),
                timeout=30,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ProjectUpdateError(
                "project.update_merge_unavailable", "Git text merge could not run"
            ) from exc
    if 0 <= result.returncode <= 127:
        return result.returncode, result.stdout
    raise ProjectUpdateError("project.update_merge_failed", "Git text merge failed")


def merge_text(base: bytes, ours: bytes, theirs: bytes) -> bytes | None:
    """Return a clean Git diff3 result; never expose conflict markers as output."""
    outcome = _run_git_merge_file(base, ours, theirs)
    if outcome is None:
        return None
    returncode, stdout = outcome
    if returncode == 0:
        return stdout
    return None


def merge_text_with_markers(base: bytes, ours: bytes, theirs: bytes) -> str | None:
    """Return a display-only hunk-level diff3 merge with conflict markers."""
    outcome = _run_git_merge_file(base, ours, theirs, labels=("ours", "base", "theirs"))
    if outcome is None:
        return None
    _returncode, stdout = outcome
    try:
        return stdout.decode("utf-8")
    except UnicodeDecodeError:
        return None


def enrich_merge(item, base: bytes | None, ours: bytes | None, theirs: bytes | None):
    if item.classification is not ProjectUpdateClassification.CONFLICT or base is None:
        return item
    if digest(base) != (item.baseline_identity.uri if item.baseline_identity else None):
        return item
    try:
        base_text = base.decode("utf-8") if b"\0" not in base else None
    except UnicodeDecodeError:
        base_text = None
    if base_text is None:
        return item
    merged = None if ours is None or theirs is None else merge_text(base, ours, theirs)
    return replace(
        item,
        base_text=base_text,
        classification=(
            ProjectUpdateClassification.MERGEABLE
            if merged is not None
            else item.classification
        ),
        merged_text=None if merged is None else merged.decode("utf-8"),
    )


def recover_bases(root, files, bases, reader=None, origin=None):
    """Recover legacy identity-only bases, accepting only exact digest matches."""
    from urllib.parse import urlsplit

    from literate_ai.contracts import CatalogImportsFile, RepositoryParentReference
    from literate_ai.repository_urls import github_repository_coordinate

    from .project_initialization import _STARTER_TEMPLATE_FILES, _TEMPLATE_FILES
    from .repository_lineage import GitRepositoryLineageError

    missing = {
        item.path: item.baseline_identity
        for item in files
        if item.classification is ProjectUpdateClassification.CONFLICT
        and item.baseline_identity is not None
        and bases.get(item.baseline_identity) is None
    }
    if not missing or reader is None:
        return

    def historical(url, revision):
        # Recorded provenance may use GitHub's SCP spelling, which is not a URL.
        # Spell it as the same SSH transport; never change an existing URL's
        # transport, because a private repository may authenticate only over SSH.
        coordinate = None if urlsplit(url).scheme else github_repository_coordinate(url)
        if coordinate is not None:
            url = "ssh://git@github.com/{}/{}".format(*coordinate)
        try:
            return RepositoryParentReference(url, revision)
        except ValueError:
            # An unusable historical locator leaves an explicit unresolved conflict.
            return None

    groups = {}
    if origin is not None:
        reference = historical(origin.repository_url, origin.git_revision)
        resources = {**_TEMPLATE_FILES, **_STARTER_TEMPLATE_FILES}
        paths = set(missing)
        for path in missing:
            logical = path.removeprefix("litai/")
            paths.add("src/literate_ai/project_template/" + resources.get(path, path))
            if logical != path:
                paths.add(
                    "src/literate_ai/project_template/"
                    + resources.get(logical, logical)
                )
        if reference is not None:
            groups[reference] = paths
    else:
        sources = dict(bases.sources)
        context = ProjectConfigurationStore.context(root)
        if context.framework_path(CatalogImportsFile.PATH).is_file():
            _required_imports = load_symbol(
                "literate_ai.adapters.repository_updates", "_required_imports"
            )

            for imported in _required_imports(root).imports:
                for file in imported.files:
                    sources.setdefault(file.path, imported.source.ref)
        logical_skills = {
            destination: source
            for source, destination in contained_catalog_coordinates(root).items()
        }
        for path, ref in sources.items():
            if not ref.startswith("git:"):
                continue
            url, separator, revision = ref[4:].rpartition("@")
            if not separator:
                continue
            reference = historical(url, revision) if path in missing else None
            if reference is not None:
                coordinates = groups.setdefault(reference, set())
                coordinates.add(path)
                if path in logical_skills:
                    coordinates.add(logical_skills[path])
    wanted = {identity.uri for identity in missing.values()}
    for reference, paths in groups.items():
        try:
            recovered = reader(reference, tuple(sorted(paths)))
        except GitRepositoryLineageError:
            # Missing historical objects leave an explicit unresolved conflict.
            continue
        for content in recovered.values():
            if digest(content) in wanted:
                bases.retain(content)


def resolution_content(item, ours, theirs, resolutions):
    """Revalidate a clean merge or one explicitly accepted review before writing."""
    ProjectUpdateError = load_symbol(
        "literate_ai.adapters.project_updates", "ProjectUpdateError"
    )

    if item.classification is ProjectUpdateClassification.MERGEABLE:
        if ours is None or theirs is None or item.base_text is None:
            raise ProjectUpdateError(
                "project.update_merge_invalid", "merge inputs are unavailable"
            )
        merged = merge_text(item.base_text.encode(), ours, theirs)
        if merged is None or merged.decode() != item.merged_text:
            raise ProjectUpdateError(
                "project.update_merge_invalid", "merge no longer matches the plan"
            )
        return merged
    review = resolutions.get(item.path)
    if review is None:
        return theirs
    if (
        item.classification is not ProjectUpdateClassification.CONFLICT
        or review.get("file_identity") != item.identity.to_dict()
    ):
        raise ProjectUpdateError(
            "project.update_resolution_stale", "review inputs changed; review again"
        )
    decision = review.get("decision")
    if decision == "keep-local":
        return ours
    if decision == "take-upstream":
        return theirs
    merged = review.get("merged_text")
    if decision != "merge" or not isinstance(merged, str) or "\0" in merged:
        raise ProjectUpdateError(
            "project.update_resolution_invalid", "review must provide valid merged text"
        )
    return merged.encode("utf-8")


def load_resolutions(path, files):
    ProjectUpdateError = load_symbol(
        "literate_ai.adapters.project_updates", "ProjectUpdateError"
    )

    if path is None:
        return {}
    try:
        source = Path(path)
        if source.stat().st_size > MAX_BYTES:
            raise ValueError("review exceeds byte limit")
        value = json.loads(source.read_bytes())
        if isinstance(value, dict):
            value = value.get("result", value).get("conflict_reviews")
        if not isinstance(value, list):
            raise ValueError("expected conflict_reviews list or update JSON envelope")
        by_path = {item.path: item for item in files}
        selected = {}
        for review in value:
            if (
                not isinstance(review, dict)
                or review.get("schema")
                != "literate-ai/project-update-conflict-review@1"
            ):
                raise ValueError("unsupported review")
            relative = review.get("path")
            if relative not in by_path or relative in selected:
                raise ValueError("unknown or duplicate review path")
            item = by_path[relative]
            if (
                item.classification is not ProjectUpdateClassification.CONFLICT
                or review.get("file_identity") != item.identity.to_dict()
            ):
                raise ValueError("review inputs changed; review again")
            if review.get("decision") not in {"keep-local", "take-upstream", "merge"}:
                raise ValueError("unknown resolution decision")
            if (
                not isinstance(review.get("rationale"), str)
                or not review["rationale"].strip()
            ):
                raise ValueError("resolution rationale is required")
            if review["decision"] == "merge" and (
                not isinstance(review.get("merged_text"), str)
                or "\0" in review["merged_text"]
            ):
                raise ValueError("valid merged text is required")
            selected[relative] = review
        return selected
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        raise ProjectUpdateError("project.update_resolution_invalid", str(exc)) from exc
