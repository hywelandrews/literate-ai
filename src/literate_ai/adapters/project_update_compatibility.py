"""Exact-byte prospective skill and documentation closure for update plans."""

from __future__ import annotations

import html
import posixpath
from collections import deque
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit

from literate_ai.application.agent_skill_catalog import (
    AgentSkillCatalog,
    AgentSkillCatalogError,
)
from literate_ai.contracts import (
    ContentReference,
    ProjectUpdateClassification,
    ProjectUpdateFile,
    ResolvedSpecificationToSourceSkill,
)
from literate_ai.contracts.project_updates import update_adopts_additions
from literate_ai.documentation import extract_markdown_links
from literate_ai.projects import LoadedProject, discover_project

from .project_updates import ProjectUpdateError, _identity, _local_bytes
from .project_validation import (
    ProjectValidationError,
    validate_resolved_skill_catalog,
)

_CHANGES = frozenset(
    {
        ProjectUpdateClassification.UPSTREAM_ONLY,
        ProjectUpdateClassification.UPSTREAM_ADDED,
        ProjectUpdateClassification.MERGEABLE,
    }
)


def _manifest(project: LoadedProject, relative: str) -> bool:
    path = PurePosixPath(relative)
    return (
        path.name in {"SKILL.md", "skill.json"}
        and any(
            path.is_relative_to(PurePosixPath(root))
            for root in project.definition.skill_roots
        )
    ) or relative == project.definition.agent_skill


def _forward(project: LoadedProject, relative: str) -> bool:
    return any(
        PurePosixPath(relative).is_relative_to(
            PurePosixPath(root) / "specification-to-source"
        )
        for root in project.definition.skill_roots
    )


def _sources(project: LoadedProject) -> dict[str, bytes]:
    paths = AgentSkillCatalog.discover_manifest_paths(
        project.root,
        catalog_roots=project.roots("skill"),
        root_manifests=(project.agent_skill,),
    )
    result = {}
    for path in paths:
        relative = path.relative_to(project.root).as_posix()
        content = _local_bytes(project.root, relative)
        if content is None:
            raise ProjectUpdateError(
                "project.update_local_changed", "skill catalog changed during planning"
            )
        result[relative] = content
    return result


def _overlay(sources, updates, project):
    result = dict(sources)
    for path, content in updates.items():
        if _manifest(project, path):
            if content is None:
                result.pop(path, None)
            else:
                result[path] = content
    return result


def _validate(project: LoadedProject, sources: Mapping[str, bytes]) -> None:
    loaded = []
    locations = {}
    for path, content in sorted(sources.items()):
        if not _forward(project, path):
            continue
        try:
            item = ResolvedSpecificationToSourceSkill.from_reference(
                ContentReference(
                    "specification-to-source-skill", path, _identity(content)
                ),
                content,
                source=f"project catalog {path}",
            )
        except (ValueError, UnicodeError) as exc:
            raise ProjectValidationError(
                "project.skill_invalid",
                f"invalid specification-to-source skill: {path}",
                catalog_paths=(path,),
            ) from exc
        loaded.append(item)
        locations[id(item)] = path
    validate_resolved_skill_catalog(tuple(loaded), locations=locations)
    # The generic taxonomy owns every other skill kind and ambiguous sentinels.
    AgentSkillCatalog.from_documents(sources, validate_references=False)


def classify_skill_compatibility(
    project: LoadedProject,
    files: tuple[ProjectUpdateFile, ...],
    upstream: Mapping[str, bytes],
    *,
    catalog_overrides: Mapping[str, bytes | None] | None = None,
    adopt_added: bool = False,
    resolutions: Mapping | None = None,
) -> tuple[ProjectUpdateFile, ...]:
    """Keep the compatible subset; never replace a pinned dependency to fit it."""
    from .update_merge import resolution_content

    resolutions = resolutions or {}
    adopting = update_adopts_additions(files, explicit=adopt_added)
    candidates = {
        item.path: item
        for item in files
        if (
            item.classification in _CHANGES
            and (
                item.classification is not ProjectUpdateClassification.UPSTREAM_ADDED
                or adopting
            )
            or item.path in resolutions
        )
        and _manifest(project, item.path)
    }
    relevant_overrides = {
        path: content
        for path, content in (catalog_overrides or {}).items()
        if _manifest(project, path)
    }
    if not candidates and not relevant_overrides:
        return files
    try:
        current = _sources(project)
    except (ProjectValidationError, AgentSkillCatalogError) as exc:
        raise ProjectUpdateError(exc.code, exc.message) from exc
    base = _overlay(current, relevant_overrides, project)
    blocked = {}
    while True:
        updates = {
            path: resolution_content(
                item, current.get(path), upstream.get(path), resolutions
            )
            for path, item in candidates.items()
            if path not in blocked
        }
        try:
            _validate(project, _overlay(base, updates, project))
            break
        except (ProjectValidationError, AgentSkillCatalogError) as exc:
            # The owner supplies consumer-first provenance. Prefer refusing a new
            # incompatible consumer; an unchanged consumer instead blocks an
            # incompatible proposed provider replacement or removal.
            selected = next(
                (
                    path
                    for path in exc.catalog_paths
                    if path in candidates and path not in blocked
                ),
                None,
            )
            if selected is None:
                raise ProjectUpdateError(exc.code, exc.message) from exc
            blocked[selected] = (exc.code, exc.message)
    return tuple(replace(item, compatibility=blocked.get(item.path)) for item in files)


def _is_declared_markdown_doc(project: LoadedProject, relative: str) -> bool:
    path = PurePosixPath(relative)
    return path.suffix.casefold() == ".md" and any(
        path.is_relative_to(PurePosixPath(root))
        for root in project.definition.documentation_roots
    )


def _resolve_prospective_doc_link(source: str, destination: str) -> str | None:
    raw = html.unescape(destination.strip())
    split = urlsplit(raw)
    if split.scheme or split.netloc or raw.startswith("//"):
        return None
    target = unquote(split.path)
    if "\\" in target or target.startswith("/"):
        return None
    if not target:
        return source
    parent = PurePosixPath(source).parent.as_posix()
    joined = target if parent in {"", "."} else f"{parent}/{target}"
    normalized = posixpath.normpath(joined)
    if (
        normalized in {"", "."}
        or normalized == ".."
        or normalized.startswith("../")
        or normalized.startswith("/")
    ):
        return None
    return normalized


def classify_documentation_compatibility(
    project: LoadedProject,
    files: tuple[ProjectUpdateFile, ...],
    upstream: Mapping[str, bytes],
    *,
    catalog_overrides: Mapping[str, bytes | None] | None = None,
    adopt_added: bool = False,
    resolutions: Mapping | None = None,
) -> tuple[ProjectUpdateFile, ...]:
    """Hold back newly added docs that would be unreachable from a conflicted SKILL.md.

    When an operator runs `litai update --apply --adopt-added` against a repository
    whose `SKILL.md` (and/or `docs/README.md`) has a genuine local conflict, blindly
    writing an `UPSTREAM_ADDED` Markdown document such as `litai/docs/user/bootstrap.md`
    would fail `validate_project` with `project.documentation_unreachable` and roll
    back every other safe update. Checking reachability over the exact prospective
    documentation graph keeps the update safe: if `SKILL.md` or `docs/README.md` IS
    being updated/merged to link the new doc, it is adopted cleanly; if onboarding
    links remain conflicted and unlinked, the unreachable addition is refused with an
    explicit compatibility diagnostic instead of crashing the whole apply.
    """
    from .update_merge import resolution_content

    resolutions = resolutions or {}
    adopting = update_adopts_additions(files, explicit=adopt_added)
    added_doc_candidates = {
        item.path: item
        for item in files
        if item.compatibility is None
        and item.classification is ProjectUpdateClassification.UPSTREAM_ADDED
        and (adopting or item.path in resolutions)
        and _is_declared_markdown_doc(project, item.path)
    }
    if not added_doc_candidates:
        return files

    skill_relative = project.definition.agent_skill
    docs: dict[str, bytes] = {}
    skill_bytes = _local_bytes(project.root, skill_relative)
    if skill_bytes is not None:
        docs[skill_relative] = skill_bytes
    for doc_root in project.roots("documentation"):
        if not doc_root.is_dir():
            continue
        for path in sorted(doc_root.rglob("*")):
            if path.is_symlink() or not path.is_file():
                continue
            if path.suffix.casefold() != ".md":
                continue
            relative = path.relative_to(project.root).as_posix()
            raw = _local_bytes(project.root, relative)
            if raw is not None:
                docs[relative] = raw

    # Overlay prospective catalog overrides and all framework updates that WILL
    # be applied (excluding conflicted / refused items).
    for path, content in (catalog_overrides or {}).items():
        if path == skill_relative or _is_declared_markdown_doc(project, path):
            if content is None:
                docs.pop(path, None)
            else:
                docs[path] = content

    for item in files:
        if item.compatibility is not None:
            continue
        selected = (
            item.classification
            in (
                ProjectUpdateClassification.UPSTREAM_ONLY,
                ProjectUpdateClassification.MERGEABLE,
            )
            or (
                item.classification is ProjectUpdateClassification.UPSTREAM_ADDED
                and adopting
            )
            or item.path in resolutions
        )
        if not selected:
            continue
        if item.path != skill_relative and not _is_declared_markdown_doc(
            project, item.path
        ):
            continue
        prospective = resolution_content(
            item, docs.get(item.path), upstream.get(item.path), resolutions
        )
        if prospective is None:
            docs.pop(item.path, None)
        else:
            docs[item.path] = prospective

    if skill_relative not in docs:
        return files

    decoded: dict[str, str] = {}
    for path, raw in docs.items():
        try:
            decoded[path] = raw.decode("utf-8")
        except UnicodeDecodeError:
            continue
    if skill_relative not in decoded:
        return files

    document_paths = {
        path for path in decoded if _is_declared_markdown_doc(project, path)
    }
    edges: dict[str, set[str]] = {path: set() for path in decoded}
    for source, text in decoded.items():
        for link in extract_markdown_links(text):
            target = _resolve_prospective_doc_link(source, link.destination)
            if target is not None and target in document_paths:
                edges[source].add(target)

    reachable: set[str] = {skill_relative} & document_paths
    pending = deque(sorted(edges.get(skill_relative, set()) - {skill_relative}))
    while pending:
        current = pending.popleft()
        if current in reachable:
            continue
        reachable.add(current)
        pending.extend(sorted(edges.get(current, set()) - reachable))

    blocked: dict[str, tuple[str, str]] = {}
    for path in sorted(added_doc_candidates):
        if path not in reachable:
            blocked[path] = (
                "project.documentation_unreachable",
                f"adopted documentation would be unreachable from {skill_relative} "
                f"until onboarding links are reconciled: {path}",
            )
    if not blocked:
        return files
    return tuple(
        replace(item, compatibility=blocked.get(item.path, item.compatibility))
        for item in files
    )


def require_selected_skill_closure(
    root: Path, updates: Mapping[str, bytes | None]
) -> None:
    """Recheck the actual selected subset before the first update write."""
    project = discover_project(root)
    if project is None or not any(_manifest(project, path) for path in updates):
        return
    try:
        _validate(project, _overlay(_sources(project), updates, project))
    except (ProjectValidationError, AgentSkillCatalogError) as exc:
        raise ProjectUpdateError(exc.code, exc.message) from exc
