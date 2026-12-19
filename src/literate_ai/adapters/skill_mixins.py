"""Tracked external skill mixins and moving catalog reference adapter (ADR 0090).

Horizontal per-project skill composition without changing repository lineage:
- ``standalone-skills``: non-executing bare-Git discovery of standard Agent
  Skill directories (``SKILL.md`` + directory-owned closure) from any Git repo.
- ``litai-catalog``: moving-ref tracking for items copied from another Literate
  AI repository via ``litai catalog copy --track``.
- Three-way merge updates integrated into ``litai update`` using the ``mixin``
  scope of ``.literate/update-bases.json``.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlsplit

from literate_ai.adapters.project_update_apply import _write_exact
from literate_ai.adapters.project_updates import _classification
from literate_ai.adapters.repository_lineage import (
    GitRepositoryLineageError,
    GitRepositorySnapshotProvider,
    default_repository_lineage_cache_root,
    repository_parent_reference,
)
from literate_ai.adapters.update_merge import (
    UpdateBases,
    digest,
    enrich_merge,
    merge_text,
    merge_text_with_markers,
    resolution_content,
    safe_path,
)
from literate_ai.application.agent_skill_catalog import (
    AgentSkill,
    AgentSkillCatalog,
    AgentSkillCatalogError,
)
from literate_ai.contracts import (
    ContentIdentity,
    ProjectUpdateClassification,
    ProjectUpdateFile,
    RepositoryFetchDeadlinePolicy,
    RepositoryParentReference,
    SkillMixinFile,
    SkillMixinOverride,
    SkillMixinRecord,
    SkillMixinsFile,
    validate_mixin_id,
)
from literate_ai.contracts.catalog_imports import CatalogImportsFile
from literate_ai.contracts.paths import canonical_relative_posix_paths
from literate_ai.contracts.yaml_subset import YamlSubsetError, load_yaml_subset
from literate_ai.projects import (
    CATALOG_PLACEMENT_ROOTS,
    ProjectError,
    catalog_placement_root,
    discover_project,
    parse_project_configuration,
)

SKILL_MIXIN_UPDATE_SCHEMA = "literate-ai/skill-mixin-update@1"

_MIXIN_ID_CLEAN_RE = re.compile(r"[^a-z0-9._-]+")
_ALLOWED_GIT_MODES = frozenset({b"100644", b"100755"})
_CATALOG_ROOT_ATTRIBUTES: dict[str, str] = {
    "component": "component_roots",
    "flavor": "flavor_roots",
    "skill": "skill_roots",
    "mcp": "mcp_roots",
    "workflow": "workflow_roots",
    "routing": "routing_roots",
}


class SkillMixinError(ValueError):
    """Fail-closed error for tracked external skill mixins."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}")


@dataclass(frozen=True)
class DiscoveredStandaloneSkill:
    """One agent skill discovered inside a standalone Git repository."""

    name: str
    description: str
    rel_dir: str  # relative to source_path ("." if at root of source_path)
    source_dir: str  # relative to repo root ("." if at repo root)
    manifest_source_path: str  # relative to repo root
    files: tuple[str, ...]  # sorted source paths relative to repo root


@dataclass(frozen=True)
class DiscoveredStandaloneRepository:
    """Resolved standalone Git repository tree and discovered agent skills."""

    commit: str
    source_path: str
    skills: tuple[DiscoveredStandaloneSkill, ...]
    blobs: dict[str, bytes]


@dataclass(frozen=True)
class MaterializedMixinPlan:
    """Resolved destination mapping for a single mixin at one Git commit."""

    record: SkillMixinRecord
    contents: dict[str, bytes]  # dest_path -> upstream bytes
    override_deletions: tuple[str, ...]  # stale files inside overridden target dirs


@dataclass(frozen=True)
class PlannedSingleMixinUpdate:
    """Three-way update plan for one tracked mixin."""

    previous: SkillMixinRecord
    prospective: SkillMixinRecord
    files: tuple[ProjectUpdateFile, ...]
    upstream_contents: dict[str, bytes]
    source_paths: dict[str, str]
    source_moved: bool


@dataclass(frozen=True)
class PlannedSkillMixinsUpdate:
    """Aggregate three-way update plan for all tracked mixins in a project."""

    mixins: tuple[PlannedSingleMixinUpdate, ...]
    files: tuple[ProjectUpdateFile, ...]
    source_moved: bool
    conflict_diffs: tuple[dict[str, Any], ...] = ()

    @property
    def has_changes(self) -> bool:
        return any(
            item.classification
            not in {
                ProjectUpdateClassification.ALREADY_CURRENT,
                ProjectUpdateClassification.LOCAL_ONLY,
            }
            for item in self.files
        )

    @property
    def has_conflicts(self) -> bool:
        return any(
            item.classification is ProjectUpdateClassification.CONFLICT
            for item in self.files
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": SKILL_MIXIN_UPDATE_SCHEMA,
            "source_moved": self.source_moved,
            "has_changes": self.has_changes,
            "has_conflicts": self.has_conflicts,
            "mixins": [
                {
                    "mixin_id": item.previous.mixin_id,
                    "kind": item.previous.kind,
                    "source_url": item.previous.source_url,
                    "revision": item.previous.revision,
                    "previous_commit": item.previous.commit,
                    "prospective_commit": item.prospective.commit,
                    "source_moved": item.source_moved,
                    "files": [entry.to_dict() for entry in item.files],
                }
                for item in self.mixins
            ],
            "files": [entry.to_dict() for entry in self.files],
            "conflict_diffs": list(self.conflict_diffs),
        }


def derive_mixin_id(source_url: str) -> str:
    """Derive a stable, valid mixin identifier from a repository URL or path."""

    parsed = urlsplit(source_url)
    path_part = parsed.path if parsed.scheme else source_url
    cleaned_path = path_part.rstrip("/")
    if cleaned_path.endswith(".git"):
        cleaned_path = cleaned_path[:-4]
    segment = cleaned_path.rsplit("/", 1)[-1] if cleaned_path else ""
    candidate = _MIXIN_ID_CLEAN_RE.sub("-", segment.lower()).strip("-._")
    if not candidate:
        candidate = "mixin"
    if not candidate[0].isalnum():
        candidate = f"mixin-{candidate}"
    candidate = candidate[:128]
    return validate_mixin_id(candidate, path="mixin_id")


def _provider(
    deadline_policy: RepositoryFetchDeadlinePolicy | None = None,
) -> GitRepositorySnapshotProvider:
    return GitRepositorySnapshotProvider(
        default_repository_lineage_cache_root(),
        deadline_policy=deadline_policy,
    )


def _normalize_source_path(source_path: str | None) -> str | None:
    if source_path is None:
        return None
    cleaned = source_path.strip().strip("/")
    if not cleaned or cleaned == ".":
        return "."
    parsed = PurePosixPath(cleaned)
    if (
        parsed.is_absolute()
        or parsed.as_posix() != cleaned
        or ".." in parsed.parts
        or "\\" in cleaned
        or ":" in cleaned
        or parsed.parts[0] == ".git"
    ):
        raise SkillMixinError(
            "skill_mixin.invalid_source",
            f"unsafe --source-path: {source_path!r}",
        )
    return cleaned


def _parse_skill_frontmatter(raw: bytes, *, source_path: str) -> tuple[str, str]:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SkillMixinError(
            "skill_mixin.invalid_skill",
            f"{source_path} must be valid UTF-8",
        ) from exc
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise SkillMixinError(
            "skill_mixin.invalid_skill",
            f"{source_path} is missing YAML frontmatter (expected leading '---')",
        )
    end_index: int | None = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_index = idx
            break
    if end_index is None:
        raise SkillMixinError(
            "skill_mixin.invalid_skill",
            f"{source_path} has unterminated YAML frontmatter",
        )
    frontmatter_text = "\n".join(lines[1:end_index])
    try:
        parsed = load_yaml_subset(frontmatter_text)
    except YamlSubsetError as exc:
        raise SkillMixinError(
            "skill_mixin.invalid_skill",
            f"{source_path} has invalid YAML frontmatter: {exc}",
        ) from exc
    if not isinstance(parsed, dict):
        raise SkillMixinError(
            "skill_mixin.invalid_skill",
            f"{source_path} YAML frontmatter must be a mapping",
        )
    name = parsed.get("name")
    description = parsed.get("description")
    if not isinstance(name, str) or not name.strip():
        raise SkillMixinError(
            "skill_mixin.invalid_skill",
            f"{source_path} frontmatter requires a non-empty string 'name'",
        )
    if not isinstance(description, str) or not description.strip():
        raise SkillMixinError(
            "skill_mixin.invalid_skill",
            f"{source_path} frontmatter requires a non-empty string 'description'",
        )
    return name.strip(), description.strip()


def _under_prefix(path: str, prefix: str) -> bool:
    if prefix == ".":
        return True
    return path == prefix or path.startswith(prefix + "/")


def _relative_to_prefix(path: str, prefix: str) -> str:
    if prefix == ".":
        return path
    if path == prefix:
        return "."
    return path[len(prefix) + 1 :]


def discover_standalone_skills(
    reference: RepositoryParentReference,
    *,
    source_path: str | None = None,
    provider: GitRepositorySnapshotProvider | None = None,
) -> DiscoveredStandaloneRepository:
    """Discover Agent Skill directories from a standalone Git repository."""

    active_provider = provider or _provider()
    normalized_source = _normalize_source_path(source_path)
    subpaths = () if normalized_source in {None, "."} else (normalized_source,)
    try:
        commit, raw_entries = active_provider.list_raw_tree(
            reference, subpaths=subpaths
        )
    except GitRepositoryLineageError as exc:
        code = (
            "skill_mixin.unsafe_entry"
            if exc.code == "repository_lineage.catalog_unsafe"
            else "skill_mixin.invalid_source"
        )
        raise SkillMixinError(code, exc.message) from exc

    if normalized_source is None:
        has_skills_dir = any(
            path == "skills/SKILL.md" or path.startswith("skills/")
            for path, _, _ in raw_entries
        )
        effective_source = "skills" if has_skills_dir else "."
    else:
        effective_source = normalized_source

    scoped_entries = [
        (path, mode, oid)
        for path, mode, oid in raw_entries
        if _under_prefix(path, effective_source)
    ]
    if not scoped_entries:
        raise SkillMixinError(
            "skill_mixin.no_skills_found",
            f"no files found under source path {effective_source!r} at {commit[:12]}",
        )
    try:
        canonical_relative_posix_paths(
            (path for path, _, _ in scoped_entries), label="standalone skill tree path"
        )
    except ValueError as exc:
        raise SkillMixinError("skill_mixin.unsafe_entry", str(exc)) from exc

    for path, mode, oid in scoped_entries:
        if mode not in _ALLOWED_GIT_MODES or not oid:
            raise SkillMixinError(
                "skill_mixin.unsafe_entry",
                f"standalone skill tree contains a symlink, submodule, or "
                f"non-regular entry: {path}",
            )
        if PurePosixPath(path).name.casefold() == "skill.json":
            raise SkillMixinError(
                "skill_mixin.spec_to_source_rejected",
                f"standalone skill mixins contribute agent skills only and cannot "
                f"import specification-to-source recipe {path!r}; use "
                f"`litai catalog copy --track` from a Literate AI repository instead",
            )

    sentinel_dirs: list[str] = []
    oid_by_path: dict[str, str] = {}
    for path, _mode, oid in scoped_entries:
        oid_by_path[path] = oid
        parsed = PurePosixPath(path)
        if parsed.name == "SKILL.md":
            parent = parsed.parent.as_posix()
            sentinel_dirs.append(parent)

    if not sentinel_dirs:
        raise SkillMixinError(
            "skill_mixin.no_skills_found",
            f"no SKILL.md sentinels found under {effective_source!r} at {commit[:12]}",
        )

    # Longest path first so every file is owned by its nearest enclosing SKILL.md.
    sentinel_dirs.sort(
        key=lambda item: (0 if item == "." else len(PurePosixPath(item).parts), item),
        reverse=True,
    )
    owned_by_dir: dict[str, list[str]] = {directory: [] for directory in sentinel_dirs}
    for path, _mode, _oid in scoped_entries:
        for directory in sentinel_dirs:
            if _under_prefix(path, directory):
                owned_by_dir[directory].append(path)
                break

    # Fetch only files owned by discovered skill directories.
    selected_blob_entries = tuple(
        sorted(
            (path, oid_by_path[path])
            for files in owned_by_dir.values()
            for path in files
        )
    )
    try:
        blobs = active_provider.read_raw_blobs(reference, commit, selected_blob_entries)
    except GitRepositoryLineageError as exc:
        raise SkillMixinError("skill_mixin.invalid_source", exc.message) from exc

    skills: list[DiscoveredStandaloneSkill] = []
    seen_names: dict[str, str] = {}
    for directory in sorted(sentinel_dirs):
        manifest_path = "SKILL.md" if directory == "." else f"{directory}/SKILL.md"
        name, description = _parse_skill_frontmatter(
            blobs[manifest_path], source_path=manifest_path
        )
        if name in seen_names:
            raise SkillMixinError(
                "skill_mixin.invalid_skill",
                f"duplicate skill name {name!r} in standalone repository "
                f"({seen_names[name]} and {manifest_path})",
            )
        seen_names[name] = manifest_path
        rel_dir = _relative_to_prefix(directory, effective_source)
        skills.append(
            DiscoveredStandaloneSkill(
                name=name,
                description=description,
                rel_dir=rel_dir,
                source_dir=directory,
                manifest_source_path=manifest_path,
                files=tuple(sorted(owned_by_dir[directory])),
            )
        )

    skills.sort(key=lambda item: (item.name, item.rel_dir))
    return DiscoveredStandaloneRepository(
        commit=commit,
        source_path=effective_source,
        skills=tuple(skills),
        blobs=blobs,
    )


def _skill_matches_selector(skill: DiscoveredStandaloneSkill, selector: str) -> bool:
    cleaned = selector.strip().strip("/")
    return cleaned == skill.name or cleaned == skill.rel_dir


def _existing_project_agent_skills(
    project: Any, *, exclude_paths: frozenset[str] = frozenset()
) -> dict[str, AgentSkill]:
    """Discover existing project agent skills (excluding paths owned by one mixin)."""

    catalog_roots = tuple(root for root in project.roots("skill") if root.exists())
    root_manifests = (project.agent_skill,) if project.agent_skill.is_file() else ()
    if not catalog_roots and not root_manifests:
        return {}

    def _admit(path: Path) -> bool:
        try:
            rel = path.relative_to(project.root).as_posix()
        except ValueError:
            return False
        return rel not in exclude_paths

    try:
        catalog = AgentSkillCatalog.discover(
            project.root,
            catalog_roots=catalog_roots,
            root_manifests=root_manifests,
            validate_dependencies=False,
            validate_references=False,
            admit_path=_admit,
        )
    except AgentSkillCatalogError as exc:
        raise SkillMixinError(
            "skill_mixin.catalog_invalid",
            f"existing project agent skill catalog is invalid: {exc.message}",
        ) from exc
    return {skill.name: skill for skill in catalog.skills}


def _other_mixin_index(
    mixins_file: SkillMixinsFile, *, exclude_mixin_id: str, project_root: Path
) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    """Return (override_target->mixin_id, path->mixin_id, skill_name->mixin_id)."""

    override_owners: dict[str, str] = {}
    path_owners: dict[str, str] = {}
    name_owners: dict[str, str] = {}
    for record in mixins_file.mixins:
        if record.mixin_id == exclude_mixin_id:
            continue
        for override in record.overrides:
            override_owners[override.target] = record.mixin_id
        for file in record.files:
            path_owners[file.path] = record.mixin_id
            if PurePosixPath(file.path).name == "SKILL.md":
                disk_path = project_root / file.path
                if disk_path.is_file():
                    try:
                        name, _ = _parse_skill_frontmatter(
                            disk_path.read_bytes(), source_path=file.path
                        )
                        name_owners[name] = record.mixin_id
                    except SkillMixinError:
                        pass
    return override_owners, path_owners, name_owners


def _load_project(project_root: Path):
    project = discover_project(project_root)
    if project is None:
        raise SkillMixinError(
            "project.not_found",
            f"no literate.project.json found from {project_root}",
        )
    return project


def _primary_skill_root(project: Any) -> tuple[str, bool]:
    """Return (primary_skill_root_relative_to_project_root, needs_manifest_update)."""

    if project.definition.skill_roots:
        return project.definition.skill_roots[0], False
    if project.definition.framework_directory:
        return f"{project.definition.framework_directory}/skills", True
    return "skills", True


def _enable_project_skill_root(project: Any, skill_root: str) -> bytes | None:
    """Add ``skill_root`` to ``literate.project.json`` if missing; return old bytes."""

    manifest_path = project.framework_root / "literate.project.json"
    original = manifest_path.read_bytes()
    payload = json.loads(original.decode("utf-8"))
    current = list(payload.get("skill_roots", []))
    if skill_root in current:
        return None
    current.append(skill_root)
    payload["skill_roots"] = current
    updated = (json.dumps(payload, indent=2) + "\n").encode("utf-8")
    _write_exact(manifest_path, updated)
    return original


def _plan_standalone_materialization(
    project: Any,
    *,
    mixin_id: str,
    reference: RepositoryParentReference,
    discovered: DiscoveredStandaloneRepository,
    destination_root: str,
    include: tuple[str, ...],
    exclude: tuple[str, ...],
    overrides: tuple[SkillMixinOverride, ...],
    mixins_file: SkillMixinsFile,
    previous_record: SkillMixinRecord | None = None,
) -> MaterializedMixinPlan:
    """Resolve selection, fail-closed collisions, and explicit overrides."""

    selected = list(discovered.skills)
    if include:
        matched_ids: set[str] = set()
        for selector in include:
            matches = [
                skill
                for skill in discovered.skills
                if _skill_matches_selector(skill, selector)
            ]
            if not matches:
                raise SkillMixinError(
                    "skill_mixin.include_unmatched",
                    f"--include selector {selector!r} did not match any skill "
                    f"in {reference.repository_url}",
                )
            matched_ids.update(skill.name for skill in matches)
        selected = [skill for skill in selected if skill.name in matched_ids]
    if exclude:
        selected = [
            skill
            for skill in selected
            if not any(_skill_matches_selector(skill, sel) for sel in exclude)
        ]
    if not selected:
        raise SkillMixinError(
            "skill_mixin.no_skills_found",
            f"no skills remained after include/exclude filters for {mixin_id!r}",
        )

    previous_owned = (
        frozenset(item.path for item in previous_record.files)
        if previous_record is not None
        else frozenset()
    )
    existing_skills = _existing_project_agent_skills(
        project, exclude_paths=previous_owned
    )
    other_overrides, other_paths, other_names = _other_mixin_index(
        mixins_file, exclude_mixin_id=mixin_id, project_root=project.root
    )

    override_by_source: dict[str, SkillMixinOverride] = {}
    resolved_overrides: list[SkillMixinOverride] = []
    previous_override_paths = (
        {
            item.target: item.target_path
            for item in previous_record.overrides
            if item.target_path is not None
        }
        if previous_record is not None
        else {}
    )

    for override in overrides:
        if override.target in other_overrides:
            raise SkillMixinError(
                "skill_mixin.override_conflict",
                f"override target {override.target!r} is already overridden by "
                f"mixin {other_overrides[override.target]!r}",
            )
        if override.target in other_names:
            raise SkillMixinError(
                "skill_mixin.override_conflict",
                f"override target {override.target!r} belongs to mixin "
                f"{other_names[override.target]!r}",
            )
        matching_sources = [
            skill
            for skill in selected
            if _skill_matches_selector(skill, override.source)
        ]
        if not matching_sources:
            raise SkillMixinError(
                "skill_mixin.override_invalid",
                f"override source {override.source!r} did not match any selected "
                f"skill in mixin {mixin_id!r}",
            )
        if len(matching_sources) > 1:
            raise SkillMixinError(
                "skill_mixin.override_invalid",
                f"override source {override.source!r} matched multiple skills",
            )
        source_skill = matching_sources[0]
        if source_skill.name in override_by_source:
            raise SkillMixinError(
                "skill_mixin.override_invalid",
                f"skill {source_skill.name!r} cannot be mapped by multiple overrides",
            )

        target_path = override.target_path or previous_override_paths.get(
            override.target
        )
        if target_path is None:
            existing = existing_skills.get(override.target)
            if existing is None:
                raise SkillMixinError(
                    "skill_mixin.override_invalid",
                    f"override target {override.target!r} does not match an "
                    f"existing project skill",
                )
            if existing.logical_directory == PurePosixPath("."):
                raise SkillMixinError(
                    "skill_mixin.override_invalid",
                    f"cannot override root onboarding skill {override.target!r}",
                )
            target_path = existing.logical_directory.as_posix()

        resolved = SkillMixinOverride(
            target=override.target,
            source=source_skill.name,
            target_path=target_path,
        )
        override_by_source[source_skill.name] = resolved
        resolved_overrides.append(resolved)

    contents: dict[str, bytes] = {}
    file_records: list[SkillMixinFile] = []
    override_deletions: list[str] = []

    for skill in selected:
        override = override_by_source.get(skill.name)
        if override is not None:
            assert override.target_path is not None
            dest_dir = override.target_path
            # If the overridden skill directory currently has existing files not in the
            # overriding skill, record them as stale override deletions for add().
            existing = existing_skills.get(override.target)
            existing_target_paths = (
                {p.as_posix() for p in existing.owned_paths}
                if existing is not None
                else set()
            )
            written_for_override: set[str] = set()
            for source_file in skill.files:
                rel_within_skill = _relative_to_prefix(source_file, skill.source_dir)
                dest_path = f"{dest_dir}/{rel_within_skill}"
                if dest_path in other_paths:
                    raise SkillMixinError(
                        "skill_mixin.override_conflict",
                        f"destination path {dest_path!r} is already owned by "
                        f"mixin {other_paths[dest_path]!r}",
                    )
                if dest_path in contents:
                    raise SkillMixinError(
                        "skill_mixin.collision",
                        f"multiple skills in mixin {mixin_id!r} write to {dest_path!r}",
                    )
                blob = discovered.blobs[source_file]
                contents[dest_path] = blob
                written_for_override.add(dest_path)
                file_records.append(
                    SkillMixinFile(
                        path=dest_path,
                        source_path=source_file,
                        identity=digest(blob),
                    )
                )
            for stale in sorted(existing_target_paths - written_for_override):
                override_deletions.append(stale)
            continue

        # Non-override skill: fail closed on name or path collision!
        if skill.name in existing_skills:
            existing_manifest = existing_skills[skill.name].logical_manifest.as_posix()
            raise SkillMixinError(
                "skill_mixin.collision",
                f"skill {skill.name!r} collides with existing skill at "
                f"{existing_manifest}; pass --override {skill.name} to replace it "
                f"or --exclude {skill.name} to skip it",
            )
        if skill.name in other_names:
            raise SkillMixinError(
                "skill_mixin.collision",
                f"skill {skill.name!r} collides with tracked mixin "
                f"{other_names[skill.name]!r}; pass --exclude {skill.name} to skip it",
            )

        dest_subdir = skill.name if skill.rel_dir == "." else skill.rel_dir
        dest_dir = f"{destination_root}/{dest_subdir}"
        for source_file in skill.files:
            rel_within_skill = _relative_to_prefix(source_file, skill.source_dir)
            dest_path = f"{dest_dir}/{rel_within_skill}"
            if dest_path in other_paths:
                raise SkillMixinError(
                    "skill_mixin.collision",
                    f"destination path {dest_path!r} is already owned by mixin "
                    f"{other_paths[dest_path]!r}",
                )
            if dest_path in contents:
                raise SkillMixinError(
                    "skill_mixin.collision",
                    f"multiple skills in mixin {mixin_id!r} write to {dest_path!r}",
                )
            disk_path = project.root / dest_path
            if disk_path.exists() and dest_path not in previous_owned:
                raise SkillMixinError(
                    "skill_mixin.collision",
                    f"destination path {dest_path!r} already exists on disk; "
                    f"remove it or use a distinct --id",
                )
            blob = discovered.blobs[source_file]
            contents[dest_path] = blob
            file_records.append(
                SkillMixinFile(
                    path=dest_path,
                    source_path=source_file,
                    identity=digest(blob),
                )
            )

    file_records.sort(key=lambda item: item.path)
    record = SkillMixinRecord(
        mixin_id=mixin_id,
        kind="standalone-skills",
        source_url=reference.repository_url,
        revision=reference.requested_revision,
        commit=discovered.commit,
        source_path=discovered.source_path,
        destination_root=destination_root,
        include=include,
        exclude=exclude,
        overrides=tuple(resolved_overrides),
        source_project_id=None,
        files=tuple(file_records),
    )
    return MaterializedMixinPlan(
        record=record,
        contents=contents,
        override_deletions=tuple(sorted(set(override_deletions))),
    )


def _plan_litai_catalog_materialization(
    project: Any,
    *,
    record: SkillMixinRecord,
    provider: GitRepositorySnapshotProvider,
) -> MaterializedMixinPlan:
    """Resolve a tracked ``litai-catalog`` mixin at its moving revision."""

    reference = RepositoryParentReference(record.source_url, record.revision)
    try:
        commit, raw_entries = provider.list_raw_tree(reference)
    except GitRepositoryLineageError as exc:
        raise SkillMixinError("skill_mixin.invalid_source", exc.message) from exc

    oid_by_path: dict[str, str] = {}
    mode_by_path: dict[str, bytes] = {}
    for path, mode, oid in raw_entries:
        oid_by_path[path] = oid
        mode_by_path[path] = mode

    manifest_path = (
        "litai/literate.project.json"
        if "litai/literate.project.json" in oid_by_path
        else "literate.project.json"
    )
    if manifest_path not in oid_by_path or not oid_by_path[manifest_path]:
        raise SkillMixinError(
            "skill_mixin.invalid_source",
            f"tracked catalog source {record.source_url} at {commit[:12]} "
            f"does not contain literate.project.json",
        )
    try:
        manifest_blobs = provider.read_raw_blobs(
            reference, commit, ((manifest_path, oid_by_path[manifest_path]),)
        )
        source_def = parse_project_configuration(manifest_blobs[manifest_path])
    except (GitRepositoryLineageError, ValueError) as exc:
        raise SkillMixinError(
            "skill_mixin.invalid_source",
            f"invalid source project manifest in {record.source_url}: {exc}",
        ) from exc

    selected_pairs: list[tuple[str, str, str]] = []  # (dest_path, source_path, oid)
    for selector in record.include:
        if ":" not in selector:
            raise SkillMixinError(
                "skill_mixin.invalid_source",
                f"invalid tracked catalog item selector {selector!r}",
            )
        kind, item_name = selector.split(":", 1)
        root_attr = _CATALOG_ROOT_ATTRIBUTES.get(kind)
        if root_attr is None:
            raise SkillMixinError(
                "skill_mixin.invalid_source",
                f"unsupported tracked catalog item kind {kind!r}",
            )
        source_roots: tuple[str, ...] = getattr(source_def, root_attr, ())
        matched_source_dir: str | None = None
        for root_dir in source_roots:
            candidate = f"{root_dir}/{item_name}"
            if any(
                p == candidate or p.startswith(candidate + "/") for p in oid_by_path
            ):
                matched_source_dir = candidate
                break
        if matched_source_dir is None:
            # Item removed upstream: omit from prospective contents so three-way update
            # classifies previous files as upstream removals.
            continue

        dest_roots: tuple[str, ...] = getattr(project.definition, root_attr, ())
        if dest_roots:
            dest_catalog_root = dest_roots[0]
        else:
            default_root = catalog_placement_root(
                kind, matched_source_dir
            ) or CATALOG_PLACEMENT_ROOTS.get(kind, f"{kind}s")
            dest_catalog_root = (
                f"{project.definition.framework_directory}/{default_root}"
                if project.definition.framework_directory
                else default_root
            )
        dest_dir = f"{dest_catalog_root}/{item_name}"

        for source_file in sorted(oid_by_path):
            if not _under_prefix(source_file, matched_source_dir):
                continue
            if (
                mode_by_path[source_file] not in _ALLOWED_GIT_MODES
                or not oid_by_path[source_file]
            ):
                raise SkillMixinError(
                    "skill_mixin.unsafe_entry",
                    f"tracked catalog item contains non-regular entry: {source_file}",
                )
            rel_within = _relative_to_prefix(source_file, matched_source_dir)
            dest_path = f"{dest_dir}/{rel_within}"
            selected_pairs.append((dest_path, source_file, oid_by_path[source_file]))

    try:
        blobs = provider.read_raw_blobs(
            reference,
            commit,
            tuple(sorted({(src, oid) for _, src, oid in selected_pairs})),
        )
    except GitRepositoryLineageError as exc:
        raise SkillMixinError("skill_mixin.invalid_source", exc.message) from exc

    contents: dict[str, bytes] = {}
    file_records: list[SkillMixinFile] = []
    for dest_path, source_file, _oid in sorted(selected_pairs):
        blob = blobs[source_file]
        contents[dest_path] = blob
        file_records.append(
            SkillMixinFile(
                path=dest_path,
                source_path=source_file,
                identity=digest(blob),
            )
        )
    prospective = SkillMixinRecord(
        mixin_id=record.mixin_id,
        kind="litai-catalog",
        source_url=record.source_url,
        revision=record.revision,
        commit=commit,
        source_path=None,
        destination_root=record.destination_root,
        include=record.include,
        exclude=record.exclude,
        overrides=record.overrides,
        source_project_id=source_def.project_id,
        files=tuple(file_records),
    )
    return MaterializedMixinPlan(
        record=prospective, contents=contents, override_deletions=()
    )


def _prune_empty_parents(root: Path, path: Path) -> None:
    current = path.parent
    while current != root and current.is_dir():
        try:
            current.rmdir()
        except OSError:
            break
        current = current.parent


def add_skill_mixin(
    project_root: Path,
    source: str,
    *,
    mixin_id: str | None = None,
    source_path: str | None = None,
    include: tuple[str, ...] = (),
    exclude: tuple[str, ...] = (),
    overrides: tuple[SkillMixinOverride, ...] = (),
    deadline_policy: RepositoryFetchDeadlinePolicy | None = None,
    validator: Callable[[Path], object] | None = None,
) -> dict[str, Any]:
    """Add a standalone skill mixin, materialize local copies, and seed bases."""

    project = _load_project(project_root)
    try:
        reference = repository_parent_reference(source, base=project.root)
    except GitRepositoryLineageError as exc:
        raise SkillMixinError("skill_mixin.invalid_source", exc.message) from exc

    resolved_id = (
        validate_mixin_id(mixin_id, path="mixin_id")
        if mixin_id is not None
        else derive_mixin_id(reference.repository_url)
    )
    mixins_file = SkillMixinsFile.load(project.framework_root)
    if mixins_file.get(resolved_id) is not None:
        raise SkillMixinError(
            "skill_mixin.already_exists",
            f"skill mixin {resolved_id!r} already exists; remove it first or "
            f"choose another --id",
        )

    provider = _provider(deadline_policy)
    discovered = discover_standalone_skills(
        reference, source_path=source_path, provider=provider
    )

    primary_skill_root, needs_manifest_update = _primary_skill_root(project)
    destination_root = f"{primary_skill_root}/agent/mixins/{resolved_id}"
    materialized = _plan_standalone_materialization(
        project,
        mixin_id=resolved_id,
        reference=reference,
        discovered=discovered,
        destination_root=destination_root,
        include=include,
        exclude=exclude,
        overrides=overrides,
        mixins_file=mixins_file,
    )

    manifest_backup: bytes | None = None
    mixins_manifest_path = SkillMixinsFile.manifest_path(project.framework_root)
    mixins_manifest_backup = (
        mixins_manifest_path.read_bytes() if mixins_manifest_path.is_file() else None
    )
    file_backups: dict[str, bytes | None] = {}
    bases = UpdateBases(project.root)
    created_paths: list[Path] = []

    try:
        if needs_manifest_update:
            manifest_backup = _enable_project_skill_root(project, primary_skill_root)

        for stale in materialized.override_deletions:
            target = safe_path(project.root, stale)
            file_backups[stale] = target.read_bytes() if target.is_file() else None
            if target.is_file():
                target.unlink()
                _prune_empty_parents(project.root, target)

        for rel_path, content in sorted(materialized.contents.items()):
            target = safe_path(project.root, rel_path)
            if rel_path not in file_backups:
                file_backups[rel_path] = (
                    target.read_bytes() if target.is_file() else None
                )
            if not target.exists():
                created_paths.append(target)
            target.parent.mkdir(parents=True, exist_ok=True)
            _write_exact(target, content)
            bases.advance("mixin", rel_path, content)

        updated_mixins = mixins_file.upsert(materialized.record)
        mixins_manifest_path.parent.mkdir(parents=True, exist_ok=True)
        _write_exact(mixins_manifest_path, updated_mixins.serialized())
        bases.write()

        if validator is not None:
            validator(project.root)
    except Exception:
        bases.rollback()
        if mixins_manifest_backup is None:
            mixins_manifest_path.unlink(missing_ok=True)
        else:
            _write_exact(mixins_manifest_path, mixins_manifest_backup)
        if manifest_backup is not None:
            _write_exact(
                project.framework_root / "literate.project.json", manifest_backup
            )
        for rel_path, previous_bytes in file_backups.items():
            target = safe_path(project.root, rel_path)
            if previous_bytes is None:
                target.unlink(missing_ok=True)
                _prune_empty_parents(project.root, target)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                _write_exact(target, previous_bytes)
        raise

    return {
        "schema": "literate-ai/skill-mixin-add-result@1",
        "mixin": materialized.record.to_dict(),
        "files_written": len(materialized.contents),
        "skill_root_added": primary_skill_root if needs_manifest_update else None,
    }


def register_tracked_catalog_mixin(
    project_root: Path,
    *,
    source_spec: str,
    items: tuple[str, ...],
    source_project_id: str,
    copied_files: tuple[tuple[str, str, bytes], ...],  # (dest_path, source_path, bytes)
    mixin_id: str | None = None,
    overrides: tuple[SkillMixinOverride, ...] = (),
    deadline_policy: RepositoryFetchDeadlinePolicy | None = None,
) -> SkillMixinRecord:
    """Record a moving ``litai-catalog`` mixin after ``litai catalog copy --track``."""

    project = _load_project(project_root)
    try:
        reference = repository_parent_reference(source_spec, base=project.root)
    except GitRepositoryLineageError as exc:
        raise SkillMixinError("skill_mixin.invalid_source", exc.message) from exc

    provider = _provider(deadline_policy)
    try:
        commit, _entries = provider.list_raw_tree(reference)
    except GitRepositoryLineageError as exc:
        raise SkillMixinError(
            "skill_mixin.invalid_source",
            f"--track requires a reachable Git repository source: {exc.message}",
        ) from exc

    resolved_id = (
        validate_mixin_id(mixin_id, path="mixin_id")
        if mixin_id is not None
        else derive_mixin_id(reference.repository_url)
    )
    mixins_file = SkillMixinsFile.load(project.framework_root)
    existing = mixins_file.get(resolved_id)
    if existing is not None:
        # Merge tracked items into the same mixin if it tracks the same repo/revision,
        # else fail closed.
        if (
            existing.kind != "litai-catalog"
            or existing.source_url != reference.repository_url
            or existing.revision != reference.requested_revision
        ):
            raise SkillMixinError(
                "skill_mixin.already_exists",
                f"mixin {resolved_id!r} already tracks a different source; "
                f"pass an explicit --id",
            )
        merged_include = tuple(dict.fromkeys((*existing.include, *items)))
        merged_overrides_map = {ov.target: ov for ov in existing.overrides}
        for ov in overrides:
            merged_overrides_map[ov.target] = ov
        merged_files_map = {f.path: f for f in existing.files}
        for dest_path, src_path, content in copied_files:
            merged_files_map[dest_path] = SkillMixinFile(
                path=dest_path, source_path=src_path, identity=digest(content)
            )
        record = SkillMixinRecord(
            mixin_id=resolved_id,
            kind="litai-catalog",
            source_url=reference.repository_url,
            revision=reference.requested_revision,
            commit=commit,
            source_path=None,
            destination_root=".",
            include=merged_include,
            exclude=(),
            overrides=tuple(merged_overrides_map.values()),
            source_project_id=source_project_id,
            files=tuple(sorted(merged_files_map.values(), key=lambda f: f.path)),
        )
    else:
        record = SkillMixinRecord(
            mixin_id=resolved_id,
            kind="litai-catalog",
            source_url=reference.repository_url,
            revision=reference.requested_revision,
            commit=commit,
            source_path=None,
            destination_root=".",
            include=tuple(dict.fromkeys(items)),
            exclude=(),
            overrides=overrides,
            source_project_id=source_project_id,
            files=tuple(
                sorted(
                    (
                        SkillMixinFile(
                            path=dest_path,
                            source_path=src_path,
                            identity=digest(content),
                        )
                        for dest_path, src_path, content in copied_files
                    ),
                    key=lambda f: f.path,
                )
            ),
        )

    bases = UpdateBases(project.root)
    for dest_path, _src_path, content in copied_files:
        bases.advance("mixin", dest_path, content)
    updated = mixins_file.upsert(record)
    mixins_path = SkillMixinsFile.manifest_path(project.framework_root)
    mixins_path.parent.mkdir(parents=True, exist_ok=True)
    _write_exact(mixins_path, updated.serialized())
    bases.write()
    return record


def list_skill_mixins(project_root: Path) -> dict[str, Any]:
    """Return the declared tracked skill mixins for a project."""

    project = _load_project(project_root)
    mixins_file = SkillMixinsFile.load(project.framework_root)
    return {
        "schema": "literate-ai/skill-mixin-list@1",
        "project_id": project.definition.project_id,
        "count": len(mixins_file.mixins),
        "mixins": [item.to_dict() for item in mixins_file.mixins],
    }


def remove_skill_mixin(
    project_root: Path,
    mixin_id: str,
    *,
    keep_local: bool = False,
) -> dict[str, Any]:
    """Remove a tracked mixin, deleting unmodified files unless --keep-local."""

    project = _load_project(project_root)
    mixins_file = SkillMixinsFile.load(project.framework_root)
    record = mixins_file.get(mixin_id)
    if record is None:
        raise SkillMixinError(
            "skill_mixin.not_found",
            f"skill mixin {mixin_id!r} is not registered in this project",
        )

    bases = UpdateBases(project.root)
    deleted: list[str] = []
    preserved_modified: list[str] = []
    kept_local: list[str] = []

    for item in record.files:
        target = safe_path(project.root, item.path)
        if keep_local:
            if target.is_file():
                kept_local.append(item.path)
        elif target.is_file():
            current = target.read_bytes()
            base_identity = bases.identities("mixin").get(item.path)
            expected_uri = (
                base_identity.uri if base_identity is not None else item.identity
            )
            if digest(current) == expected_uri:
                target.unlink()
                _prune_empty_parents(project.root, target)
                deleted.append(item.path)
            else:
                preserved_modified.append(item.path)
        bases.advance("mixin", item.path, None)

    updated = mixins_file.remove(mixin_id)
    mixins_path = SkillMixinsFile.manifest_path(project.framework_root)
    if updated.mixins:
        _write_exact(mixins_path, updated.serialized())
    else:
        mixins_path.unlink(missing_ok=True)
    bases.write()

    return {
        "schema": "literate-ai/skill-mixin-remove-result@1",
        "mixin_id": mixin_id,
        "keep_local": keep_local,
        "deleted_files": deleted,
        "preserved_modified_files": preserved_modified,
        "kept_local_files": kept_local,
    }


def mixin_protected_paths(project_root: Path) -> frozenset[str]:
    """Return all paths currently owned or overridden by tracked mixins."""

    try:
        project = _load_project(project_root)
    except (ProjectError, SkillMixinError):
        return frozenset()
    mixins_file = SkillMixinsFile.load(project.framework_root)
    return mixins_file.owned_paths()


def _conflict_diff_entry(
    root: Path,
    item: ProjectUpdateFile,
    *,
    base_bytes: bytes | None,
    upstream_bytes: bytes | None,
) -> dict[str, Any]:
    local_path = safe_path(root, item.path)
    local_bytes = local_path.read_bytes() if local_path.is_file() else None
    merged_text: str | None = None
    if (
        base_bytes is not None
        and local_bytes is not None
        and upstream_bytes is not None
    ):
        merged_text = merge_text_with_markers(base_bytes, local_bytes, upstream_bytes)
    return {
        "path": item.path,
        "scope": "mixin",
        "classification": item.classification.value,
        "has_base": base_bytes is not None,
        "local_present": local_bytes is not None,
        "upstream_present": upstream_bytes is not None,
        "conflict_text": merged_text,
    }


def plan_skill_mixins_update(
    project_root: Path,
    *,
    deadline_policy: RepositoryFetchDeadlinePolicy | None = None,
) -> PlannedSkillMixinsUpdate | None:
    """Plan three-way updates for tracked mixins in ``.literate/skill-mixins.json``."""

    project = _load_project(project_root)
    mixins_file = SkillMixinsFile.load(project.framework_root)
    if not mixins_file.mixins:
        return None

    provider = _provider(deadline_policy)
    bases = UpdateBases(project.root)
    mixin_base_identities = bases.identities("mixin")

    planned_mixins: list[PlannedSingleMixinUpdate] = []
    all_files: list[ProjectUpdateFile] = []
    conflict_diffs: list[dict[str, Any]] = []
    any_moved = False

    for record in mixins_file.mixins:
        if record.kind == "standalone-skills":
            reference = RepositoryParentReference(record.source_url, record.revision)
            discovered = discover_standalone_skills(
                reference, source_path=record.source_path, provider=provider
            )
            materialized = _plan_standalone_materialization(
                project,
                mixin_id=record.mixin_id,
                reference=reference,
                discovered=discovered,
                destination_root=record.destination_root,
                include=record.include,
                exclude=record.exclude,
                overrides=record.overrides,
                mixins_file=mixins_file,
                previous_record=record,
            )
        else:
            materialized = _plan_litai_catalog_materialization(
                project, record=record, provider=provider
            )

        previous_by_path = {item.path: item for item in record.files}
        prospective_source_paths = {
            item.path: item.source_path for item in materialized.record.files
        }
        all_paths = sorted(set(previous_by_path) | set(materialized.contents))
        file_plans: list[ProjectUpdateFile] = []

        for rel_path in all_paths:
            local_path = safe_path(project.root, rel_path)
            local_bytes = local_path.read_bytes() if local_path.is_file() else None
            local_id = (
                ContentIdentity.parse_uri(digest(local_bytes))
                if local_bytes is not None
                else None
            )
            upstream_bytes = materialized.contents.get(rel_path)
            upstream_id = (
                ContentIdentity.parse_uri(digest(upstream_bytes))
                if upstream_bytes is not None
                else None
            )
            base_id = mixin_base_identities.get(rel_path)
            base_bytes = bases.get(base_id)
            if base_id is None and rel_path in previous_by_path:
                base_id = ContentIdentity.parse_uri(previous_by_path[rel_path].identity)
                if local_bytes is not None and digest(local_bytes) == base_id.uri:
                    base_bytes = local_bytes

            if base_id is not None and upstream_id is None:
                if local_id is None:
                    classification = ProjectUpdateClassification.ALREADY_CURRENT
                elif local_id == base_id:
                    classification = ProjectUpdateClassification.UPSTREAM_ONLY
                else:
                    classification = ProjectUpdateClassification.CONFLICT
            else:
                classification = _classification(base_id, local_id, upstream_id)

            item = ProjectUpdateFile(
                path=rel_path,
                classification=classification,
                baseline_identity=base_id,
                local_identity=local_id,
                upstream_identity=upstream_id,
            )
            if (
                classification is ProjectUpdateClassification.CONFLICT
                and base_bytes is not None
                and local_bytes is not None
                and upstream_bytes is not None
            ):
                item = enrich_merge(
                    item,
                    base_bytes,
                    local_bytes,
                    upstream_bytes,
                )
            if item.classification is ProjectUpdateClassification.CONFLICT:
                conflict_diffs.append(
                    _conflict_diff_entry(
                        project.root,
                        item,
                        base_bytes=base_bytes,
                        upstream_bytes=upstream_bytes,
                    )
                )
            file_plans.append(item)
            all_files.append(item)

        moved = materialized.record.commit != record.commit
        if moved:
            any_moved = True
        planned_mixins.append(
            PlannedSingleMixinUpdate(
                previous=record,
                prospective=materialized.record,
                files=tuple(file_plans),
                upstream_contents=materialized.contents,
                source_paths=prospective_source_paths,
                source_moved=moved,
            )
        )

    return PlannedSkillMixinsUpdate(
        mixins=tuple(planned_mixins),
        files=tuple(all_files),
        source_moved=any_moved,
        conflict_diffs=tuple(conflict_diffs),
    )


def apply_skill_mixins_update(
    project_root: Path,
    planned: PlannedSkillMixinsUpdate,
    *,
    adopt_added: bool = False,
    take_upstream: frozenset[str] = frozenset(),
    keep_local: frozenset[str] = frozenset(),
    resolutions: dict[str, Any] | None = None,
    validator: Callable[[Path], object] | None = None,
) -> dict[str, Any]:
    """Apply a planned three-way skill-mixin update with full rollback on error."""

    project = _load_project(project_root)
    resolutions = resolutions or {}

    # Fail closed if any conflict remains unresolved before touching disk.
    unresolved = [
        item.path
        for item in planned.files
        if item.classification is ProjectUpdateClassification.CONFLICT
        and item.path not in take_upstream
        and item.path not in keep_local
        and item.path not in resolutions
    ]
    if unresolved:
        raise SkillMixinError(
            "skill_mixin.conflict",
            "unresolved skill-mixin merge conflicts: " + ", ".join(sorted(unresolved)),
        )

    mixins_manifest_path = SkillMixinsFile.manifest_path(project.framework_root)
    mixins_manifest_backup = (
        mixins_manifest_path.read_bytes() if mixins_manifest_path.is_file() else None
    )
    catalog_imports_path = project.framework_root / CatalogImportsFile.PATH
    catalog_imports_backup = (
        catalog_imports_path.read_bytes() if catalog_imports_path.is_file() else None
    )
    bases = UpdateBases(project.root)
    mixin_base_identities = bases.identities("mixin")

    file_backups: dict[str, bytes | None] = {}
    applied_paths: list[str] = []
    merged_paths: list[str] = []
    removed_paths: list[str] = []
    skipped_added: list[str] = []

    updated_records: list[SkillMixinRecord] = []
    updated_catalog_imports: dict[str, tuple[str, dict[str, str]]] = {}

    try:
        for single in planned.mixins:
            new_files_map: dict[str, SkillMixinFile] = {
                f.path: f for f in single.previous.files
            }
            for item in single.files:
                rel_path = item.path
                target = safe_path(project.root, rel_path)
                local_bytes = target.read_bytes() if target.is_file() else None
                upstream_bytes = single.upstream_contents.get(rel_path)
                src_path = single.source_paths.get(
                    rel_path,
                    new_files_map[rel_path].source_path
                    if rel_path in new_files_map
                    else rel_path,
                )

                if rel_path in resolutions:
                    resolved_bytes = resolution_content(
                        item,
                        local_bytes,
                        upstream_bytes,
                        resolutions,
                    )
                    if rel_path not in file_backups:
                        file_backups[rel_path] = local_bytes
                    if resolved_bytes is None:
                        target.unlink(missing_ok=True)
                        _prune_empty_parents(project.root, target)
                        new_files_map.pop(rel_path, None)
                        bases.advance("mixin", rel_path, None)
                        removed_paths.append(rel_path)
                    else:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        _write_exact(target, resolved_bytes)
                        if upstream_bytes is not None:
                            new_files_map[rel_path] = SkillMixinFile(
                                path=rel_path,
                                source_path=src_path,
                                identity=digest(upstream_bytes),
                            )
                            bases.advance("mixin", rel_path, upstream_bytes)
                        else:
                            new_files_map.pop(rel_path, None)
                            bases.advance("mixin", rel_path, None)
                        applied_paths.append(rel_path)
                    continue

                if rel_path in keep_local:
                    if upstream_bytes is None:
                        new_files_map.pop(rel_path, None)
                        bases.advance("mixin", rel_path, None)
                    else:
                        new_files_map[rel_path] = SkillMixinFile(
                            path=rel_path,
                            source_path=src_path,
                            identity=digest(upstream_bytes),
                        )
                        bases.advance("mixin", rel_path, upstream_bytes)
                    continue

                if rel_path in take_upstream:
                    if rel_path not in file_backups:
                        file_backups[rel_path] = local_bytes
                    if upstream_bytes is None:
                        target.unlink(missing_ok=True)
                        _prune_empty_parents(project.root, target)
                        new_files_map.pop(rel_path, None)
                        bases.advance("mixin", rel_path, None)
                        removed_paths.append(rel_path)
                    else:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        _write_exact(target, upstream_bytes)
                        new_files_map[rel_path] = SkillMixinFile(
                            path=rel_path,
                            source_path=src_path,
                            identity=digest(upstream_bytes),
                        )
                        bases.advance("mixin", rel_path, upstream_bytes)
                        applied_paths.append(rel_path)
                    continue

                if item.classification is ProjectUpdateClassification.UPSTREAM_ADDED:
                    if adopt_added and upstream_bytes is not None:
                        if rel_path not in file_backups:
                            file_backups[rel_path] = local_bytes
                        target.parent.mkdir(parents=True, exist_ok=True)
                        _write_exact(target, upstream_bytes)
                        new_files_map[rel_path] = SkillMixinFile(
                            path=rel_path,
                            source_path=src_path,
                            identity=digest(upstream_bytes),
                        )
                        bases.advance("mixin", rel_path, upstream_bytes)
                        applied_paths.append(rel_path)
                    else:
                        skipped_added.append(rel_path)
                    continue

                if item.classification is ProjectUpdateClassification.UPSTREAM_ONLY:
                    if rel_path not in file_backups:
                        file_backups[rel_path] = local_bytes
                    if upstream_bytes is None:
                        target.unlink(missing_ok=True)
                        _prune_empty_parents(project.root, target)
                        new_files_map.pop(rel_path, None)
                        bases.advance("mixin", rel_path, None)
                        removed_paths.append(rel_path)
                    else:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        _write_exact(target, upstream_bytes)
                        new_files_map[rel_path] = SkillMixinFile(
                            path=rel_path,
                            source_path=src_path,
                            identity=digest(upstream_bytes),
                        )
                        bases.advance("mixin", rel_path, upstream_bytes)
                        applied_paths.append(rel_path)
                    continue

                if item.classification is ProjectUpdateClassification.MERGEABLE:
                    assert upstream_bytes is not None and local_bytes is not None
                    base_bytes = bases.get(mixin_base_identities.get(rel_path))
                    assert base_bytes is not None
                    merged_bytes = merge_text(base_bytes, local_bytes, upstream_bytes)
                    if merged_bytes is None:
                        raise SkillMixinError(
                            "skill_mixin.conflict",
                            f"merge of {rel_path!r} failed during apply",
                        )
                    if rel_path not in file_backups:
                        file_backups[rel_path] = local_bytes
                    target.parent.mkdir(parents=True, exist_ok=True)
                    _write_exact(target, merged_bytes)
                    new_files_map[rel_path] = SkillMixinFile(
                        path=rel_path,
                        source_path=src_path,
                        identity=digest(upstream_bytes),
                    )
                    bases.advance("mixin", rel_path, upstream_bytes)
                    merged_paths.append(rel_path)
                    continue

                if item.classification is ProjectUpdateClassification.ALREADY_CURRENT:
                    if upstream_bytes is None:
                        new_files_map.pop(rel_path, None)
                        bases.advance("mixin", rel_path, None)
                    else:
                        new_files_map[rel_path] = SkillMixinFile(
                            path=rel_path,
                            source_path=src_path,
                            identity=digest(upstream_bytes),
                        )
                        bases.advance("mixin", rel_path, upstream_bytes)
                    continue

                # LOCAL_ONLY: keep local file intact, keep base aligned with upstream.
                if upstream_bytes is not None:
                    new_files_map[rel_path] = SkillMixinFile(
                        path=rel_path,
                        source_path=src_path,
                        identity=digest(upstream_bytes),
                    )
                    bases.advance("mixin", rel_path, upstream_bytes)

            updated_record = SkillMixinRecord(
                mixin_id=single.prospective.mixin_id,
                kind=single.prospective.kind,
                source_url=single.prospective.source_url,
                revision=single.prospective.revision,
                commit=single.prospective.commit,
                source_path=single.prospective.source_path,
                destination_root=single.prospective.destination_root,
                include=single.prospective.include,
                exclude=single.prospective.exclude,
                overrides=single.prospective.overrides,
                source_project_id=single.prospective.source_project_id,
                files=tuple(sorted(new_files_map.values(), key=lambda f: f.path)),
            )
            updated_records.append(updated_record)
            if updated_record.kind == "litai-catalog":
                updated_catalog_imports[updated_record.mixin_id] = (
                    f"git:{updated_record.source_url}@{updated_record.commit}",
                    {f.path: f.identity for f in updated_record.files},
                )

        new_mixins_file = SkillMixinsFile(tuple(updated_records))
        mixins_manifest_path.parent.mkdir(parents=True, exist_ok=True)
        _write_exact(mixins_manifest_path, new_mixins_file.serialized())
        bases.write()

        # Keep .literate/catalog-imports.json hashes fresh for litai-catalog mixins.
        if updated_catalog_imports and catalog_imports_path.is_file():
            raw_imports = json.loads(catalog_imports_path.read_text(encoding="utf-8"))
            changed_imports = False
            all_updated_file_ids: dict[str, str] = {}
            all_updated_refs: dict[str, str] = {}
            for _mid, (new_ref, fids) in updated_catalog_imports.items():
                for fpath, fid in fids.items():
                    all_updated_file_ids[fpath] = fid
                    all_updated_refs[fpath] = new_ref
            for entry in raw_imports.get("imports", []):
                entry_files = entry.get("files", [])
                entry_matched_ref: str | None = None
                for fentry in entry_files:
                    fpath = fentry.get("path")
                    if fpath in all_updated_file_ids:
                        if fentry.get("identity") != all_updated_file_ids[fpath]:
                            fentry["identity"] = all_updated_file_ids[fpath]
                            changed_imports = True
                        entry_matched_ref = all_updated_refs[fpath]
                if entry_matched_ref is not None and isinstance(
                    entry.get("source"), dict
                ):
                    if entry["source"].get("ref") != entry_matched_ref:
                        entry["source"]["ref"] = entry_matched_ref
                        changed_imports = True
            if changed_imports:
                _write_exact(
                    catalog_imports_path,
                    (json.dumps(raw_imports, indent=2) + "\n").encode("utf-8"),
                )

        if validator is not None:
            validator(project.root)
    except Exception:
        bases.rollback()
        if mixins_manifest_backup is None:
            mixins_manifest_path.unlink(missing_ok=True)
        else:
            _write_exact(mixins_manifest_path, mixins_manifest_backup)
        if catalog_imports_backup is not None:
            _write_exact(catalog_imports_path, catalog_imports_backup)
        for rel_path, previous_bytes in file_backups.items():
            target = safe_path(project.root, rel_path)
            if previous_bytes is None:
                target.unlink(missing_ok=True)
                _prune_empty_parents(project.root, target)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                _write_exact(target, previous_bytes)
        raise

    return {
        "schema": "literate-ai/skill-mixin-update-applied@1",
        "applied_paths": sorted(applied_paths),
        "merged_paths": sorted(merged_paths),
        "removed_paths": sorted(removed_paths),
        "skipped_added_paths": sorted(skipped_added),
        "mixins": [record.to_dict() for record in updated_records],
    }
