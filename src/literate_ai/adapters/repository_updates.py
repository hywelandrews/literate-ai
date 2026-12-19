"""Plan repository-lineage and inherited-catalog updates without mutation."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from literate_ai.adapters.project_updates import _classification, _local_identity
from literate_ai.application.repository_lineage import (
    RepositoryLineageResolutionError,
    resolve_repository_lineage,
)
from literate_ai.contracts import (
    AppliedRepositoryLineageUpdate,
    CatalogImportsFile,
    CatalogImportSource,
    ContentIdentity,
    HashAlgorithm,
    ProjectInitializationBaseline,
    ProjectInitializationOrigin,
    ProjectUpdateClassification,
    ProjectUpdateFile,
    RepositoryLineage,
    RepositoryLineageUpdatePlan,
    RepositoryParentSelection,
    RepositoryReparentPlan,
)
from literate_ai.projects import (
    CATALOG_SOURCE_ROOTS,
    PROJECT_FILENAME,
    ProjectConfigurationStore,
    ProjectError,
    catalog_placement_root,
    contained_catalog_coordinates,
    discover_project,
)
from literate_ai.repository_urls import repository_origin_continues

from .catalog_import import CatalogImportError, read_contained_catalog_imports
from .project_update_apply import _write_exact
from .project_updates import _project_path
from .project_validation import ProjectValidationError, validate_project
from .repository_catalogs import (
    InheritedCatalogFile,
    InheritedCatalogItem,
    InheritedCatalogPlan,
    RepositoryCatalogError,
    catalog_imports_for_plan,
    plan_inherited_catalogs,
)
from .repository_lineage import (
    FilesystemRepositoryLineageStore,
    GitRepositoryLineageError,
    GitRepositorySnapshotProvider,
    RepositoryLineageStoreError,
    default_repository_lineage_cache_root,
)

RepositoryLineageResolver = Callable[[RepositoryParentSelection], RepositoryLineage]
RepositoryCatalogPlanner = Callable[[RepositoryLineage], InheritedCatalogPlan]


class RepositoryUpdateError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class PlannedRepositoryLineageUpdate:
    contract: RepositoryLineageUpdatePlan
    catalogs: InheritedCatalogPlan


def _provider() -> GitRepositorySnapshotProvider:
    return GitRepositorySnapshotProvider(default_repository_lineage_cache_root())


def _default_lineage_resolver(
    selection: RepositoryParentSelection,
) -> RepositoryLineage:
    return resolve_repository_lineage(selection, _provider())


def _default_catalog_planner(lineage: RepositoryLineage) -> InheritedCatalogPlan:
    return plan_inherited_catalogs(lineage, _provider())


def _source_belongs_to_lineage(
    source: CatalogImportSource, lineage: RepositoryLineage
) -> bool:
    """Match inherited provenance across an exact same-repository reparent.

    A standalone reparent advances the locked revision before the subsequent catalog
    update.  Exact old refs therefore no longer occur in the current lineage.  The
    canonical repository URL and project ID remain stable origin authority across that
    revision change; both must match so an unrelated local catalog import stays local.
    """

    if not source.ref.startswith("git:"):
        return False
    repository_url, separator, revision = source.ref[4:].rpartition("@")
    if not separator or not repository_url or not revision:
        return False
    return any(
        repository_origin_continues(repository_url, node.repository_url)
        and node.project_id == source.project_id
        for node in lineage.nodes
    )


def _required_imports(root: Path) -> CatalogImportsFile:
    store = ProjectConfigurationStore(root)
    try:
        snapshot = store.read()
        if snapshot.definition.framework_directory is None:
            path = root / CatalogImportsFile.PATH
            imports = CatalogImportsFile.load(root) if path.is_file() else None
        else:
            imports = read_contained_catalog_imports(snapshot)
    except (CatalogImportError, OSError, TypeError, ValueError) as exc:
        raise RepositoryUpdateError(
            "repository_update.provenance_invalid",
            "inherited catalog provenance is invalid",
        ) from exc
    if imports is None:
        raise RepositoryUpdateError(
            "repository_update.provenance_missing",
            "inherited catalog provenance is missing; update cannot classify local "
            "authority safely",
        )
    return imports


def _previous_inherited_files(
    root: Path,
    lineage: RepositoryLineage,
) -> dict[str, ContentIdentity]:
    imports = _required_imports(root)
    result: dict[str, ContentIdentity] = {}
    for imported in imports.imports:
        if not _source_belongs_to_lineage(imported.source, lineage):
            continue
        for file in imported.files:
            try:
                identity = ContentIdentity.parse_uri(file.identity)
            except ValueError as exc:
                raise RepositoryUpdateError(
                    "repository_update.provenance_invalid",
                    f"inherited catalog identity is invalid: {file.path}",
                ) from exc
            previous = result.get(file.path)
            if previous is not None and previous != identity:
                raise RepositoryUpdateError(
                    "repository_update.provenance_ambiguous",
                    f"inherited catalog provenance repeats a path: {file.path}",
                )
            result[file.path] = identity
    return result


def _initialization_baseline_catalog_files(
    root: Path,
    previous: RepositoryLineage,
    prospective: RepositoryLineage,
    upstream: dict[str, ContentIdentity],
    bases,
) -> dict[str, ContentIdentity]:
    """Recover unmodified catalog baselines from initialization provenance.

    1.0/1.1-era projects initialized catalog skills, flavors, workflows, and
    routing directly from the framework template and recorded their digests in
    `.literate/initialization-baseline.json` while leaving `.literate/imports.json`
    empty and without `.literate/update-bases.json`. When the recorded
    initialization origin continues into the active repository lineage, those
    verified baseline digests (overlaid with any recorded framework update
    bases) let `litai update` classify unmodified inherited catalog files as
    `upstream-only` instead of false `conflict`s, while still protecting every
    locally customized file and never triggering removals for paths absent from
    the prospective parent catalog.
    """
    from .initialized_records import _read_contract_at
    from .project_initialization import (
        INITIALIZATION_BASELINE_FILE,
        INITIALIZATION_ORIGIN_FILE,
    )
    from .project_updates import ProjectUpdateError

    framework_root = ProjectConfigurationStore.context(root).framework_root
    origin_path = framework_root / INITIALIZATION_ORIGIN_FILE
    baseline_path = framework_root / INITIALIZATION_BASELINE_FILE
    if not origin_path.is_file() or not baseline_path.is_file():
        return {}
    try:
        origin = _read_contract_at(
            framework_root, INITIALIZATION_ORIGIN_FILE, ProjectInitializationOrigin
        )
        init_baseline = _read_contract_at(
            framework_root,
            INITIALIZATION_BASELINE_FILE,
            ProjectInitializationBaseline,
        )
    except ProjectUpdateError:
        return {}
    if (
        init_baseline.origin_identity != origin.identity
        or init_baseline.profile == "native"
    ):
        return {}
    if not any(
        repository_origin_continues(origin.repository_url, node.repository_url)
        and node.project_id == origin.distribution_name
        for lineage in (previous, prospective)
        for node in lineage.nodes
    ):
        return {}
    result: dict[str, ContentIdentity] = {
        item.path: item.identity
        for item in init_baseline.files
        if item.path in upstream
    }
    for path, identity in bases.identities("framework").items():
        if path in upstream:
            result[path] = identity
    return result


def _place_imported_catalogs(
    project, plan: InheritedCatalogPlan
) -> InheritedCatalogPlan:
    coordinates = contained_catalog_coordinates(project.root)

    def _is_fully_contained_root(name: str) -> bool:
        if project.definition.framework_directory != "litai":
            return False
        field_name = {
            "components": "component_roots",
            "samples": "component_roots",
            "flavors": "flavor_roots",
            "skills": "skill_roots",
            "workflows": "workflow_roots",
            "routing": "routing_roots",
        }.get(name)
        if field_name is None:
            return False
        declared = getattr(project.definition, field_name)
        return f"litai/{name}" in declared and name not in declared

    any_contained_root = any(
        _is_fully_contained_root(name)
        for name in (
            "components",
            "samples",
            "flavors",
            "skills",
            "workflows",
            "routing",
        )
    )
    if not coordinates and not any_contained_root:
        return plan

    recorded = {
        (item.kind, item.name): item.files
        for item in _required_imports(project.root).imports
    }

    def scope(root, name):
        return root if root != "skills" else f"{root}/{name.split('/')[0]}"

    active = {
        scope(name, path.removeprefix(name + "/"))
        for path in coordinates
        for name in CATALOG_SOURCE_ROOTS
        if path.startswith(f"{name}/")
    }

    def place(item: InheritedCatalogItem) -> InheritedCatalogItem:
        name = catalog_placement_root(item.kind, item.files[0].destination)
        if name is None:
            return item
        fully_contained = _is_fully_contained_root(name)
        if not fully_contained and scope(name, item.name) not in active:
            return item
        owned = recorded.get((item.kind, item.name), ())
        if (
            not fully_contained
            and owned
            and not any(row.path.startswith("litai/") for row in owned)
        ):
            return item
        coordinate = f"{name}/{item.name}"
        prefix = coordinate + "/"
        files = []
        for file in item.files:
            relative = file.destination
            if relative != coordinate and not relative.startswith(prefix):
                raise RepositoryUpdateError(
                    "repository_update.skill_placement_conflict",
                    f"inherited catalog file is outside its item: {relative}",
                )
            if (
                not fully_contained
                and relative not in coordinates
                and os.path.lexists(project.root / relative)
            ):
                raise RepositoryUpdateError(
                    "repository_update.skill_placement_conflict",
                    f"old-root file occupies inherited destination: {relative}",
                )
            files.append(replace(file, destination=f"litai/{relative}"))
        return replace(item, files=tuple(files))

    return replace(
        plan,
        items=tuple(place(item) for item in plan.items),
        decisions=tuple(
            replace(decision, item=place(decision.item)) for decision in plan.decisions
        ),
    )


def _prospective_files(plan: InheritedCatalogPlan) -> dict[str, ContentIdentity]:
    result: dict[str, ContentIdentity] = {}
    for item in plan.items:
        for file in item.files:
            previous = result.get(file.destination)
            if previous is not None and previous != file.identity:
                raise RepositoryUpdateError(
                    "repository_update.catalog_ambiguous",
                    f"prospective inherited catalogs repeat a path: {file.destination}",
                )
            result[file.destination] = file.identity
    return result


def _prospective_content(
    plan: InheritedCatalogPlan,
) -> dict[str, InheritedCatalogFile]:
    result: dict[str, InheritedCatalogFile] = {}
    for item in plan.items:
        for file in item.files:
            previous = result.get(file.destination)
            if previous is not None and previous != file:
                raise RepositoryUpdateError(
                    "repository_update.catalog_ambiguous",
                    f"prospective inherited catalogs repeat a path: {file.destination}",
                )
            result[file.destination] = file
    return result


def _catalog_classification(
    baseline: ContentIdentity | None,
    local: ContentIdentity | None,
    upstream: ContentIdentity | None,
) -> ProjectUpdateClassification:
    """Classify catalog removal from exact import provenance.

    Initialized framework templates have an identity-only baseline and therefore keep
    treating an absent upstream file as dynamic. Catalog imports are stronger: each
    prior file has exact source provenance. An unchanged imported file can consequently
    be removed safely when its parent no longer exports it, while a divergent file has
    become local authority and must remain.
    """

    if baseline is not None and upstream is None:
        if local is None:
            return ProjectUpdateClassification.ALREADY_CURRENT
        if local == baseline:
            return ProjectUpdateClassification.UPSTREAM_ONLY
        return ProjectUpdateClassification.LOCAL_ONLY
    return _classification(baseline, local, upstream)


def selected_catalog_update_files(
    files, *, adopt_added, take_upstream, keep_local, resolutions
):
    """Share the exact inherited-file selection between planning and apply."""
    return tuple(
        item
        for item in files
        if (
            item.classification
            in (
                ProjectUpdateClassification.UPSTREAM_ONLY,
                ProjectUpdateClassification.MERGEABLE,
            )
            and item.path not in keep_local
        )
        or (
            adopt_added
            and item.classification is ProjectUpdateClassification.UPSTREAM_ADDED
        )
        or item.path in take_upstream
        or item.path in resolutions
    )


def prospective_catalog_update_contents(
    root: Path,
    planned: PlannedRepositoryLineageUpdate,
    *,
    adopt_added=False,
    take_upstream=frozenset(),
    keep_local=frozenset(),
    resolutions=None,
):
    """Read the selected exact lineage overlay without materializing any files."""
    from .project_updates import _local_bytes
    from .update_merge import resolution_content

    resolutions = resolutions or {}
    content = _prospective_content(planned.catalogs)
    result = {}
    for item in selected_catalog_update_files(
        planned.contract.files,
        adopt_added=adopt_added,
        take_upstream=take_upstream,
        keep_local=keep_local,
        resolutions=resolutions,
    ):
        source = content.get(item.path)
        if (source is None and item.upstream_identity is not None) or (
            source is not None and source.identity != item.upstream_identity
        ):
            raise RepositoryUpdateError(
                "repository_update.upstream_changed",
                "prospective catalog bytes changed; re-plan",
            )
        local = _local_bytes(root, item.path)
        if (
            None
            if local is None
            else ContentIdentity(
                HashAlgorithm.SHA256, hashlib.sha256(local).hexdigest()
            )
        ) != item.local_identity:
            raise RepositoryUpdateError(
                "repository_update.local_changed",
                "local catalog bytes changed; re-plan",
            )
        result[item.path] = resolution_content(
            item, local, None if source is None else source.content, resolutions
        )
    return result


def _retired_local_authority_paths(
    root: Path,
    previous_lineage: RepositoryLineage,
    prospective: InheritedCatalogPlan,
    baseline: dict[str, ContentIdentity],
    local: dict[str, ContentIdentity | None],
) -> frozenset[str]:
    """Keep a retired imported item whole when any surviving file diverged."""

    prospective_keys = {(item.kind, item.name) for item in prospective.items}
    current = _required_imports(root)
    preserved: set[str] = set()
    for imported in current.imports:
        if (
            not _source_belongs_to_lineage(imported.source, previous_lineage)
            or (imported.kind, imported.name) in prospective_keys
        ):
            continue
        paths = tuple(file.path for file in imported.files)
        diverged = any(
            local.get(path) is not None and local.get(path) != baseline.get(path)
            for path in paths
        )
        if diverged:
            preserved.update(path for path in paths if local.get(path) is not None)
    return frozenset(preserved)


def _updated_imports(
    root: Path,
    planned: PlannedRepositoryLineageUpdate,
    *,
    excluded_paths: frozenset[str] = frozenset(),
) -> CatalogImportsFile:
    current = _required_imports(root)
    planned_imports = catalog_imports_for_plan(planned.catalogs)
    kept = tuple(
        imported
        for imported in current.imports
        if not _source_belongs_to_lineage(
            imported.source, planned.contract.previous_lineage
        )
    )
    inherited = tuple(
        replace(
            imported,
            files=tuple(
                file for file in imported.files if file.path not in excluded_paths
            ),
        )
        for imported in planned_imports.imports
        if any(file.path not in excluded_paths for file in imported.files)
    )
    previous_by_key = {(item.kind, item.name): item for item in current.imports}
    refreshed = []
    for imported in inherited:
        previous = previous_by_key.get((imported.kind, imported.name))
        if (
            previous is not None
            and replace(imported, copied_at=previous.copied_at) == previous
        ):
            # The timestamp records established provenance, not another observation
            # of the same exact source and file closure during an unchanged update.
            imported = previous
        refreshed.append(imported)
    kept_keys = {(item.kind, item.name) for item in kept}
    # A locally tracked import (`kept`, not sourced from the lineage being
    # updated -- e.g. a project that deliberately re-forked an inherited
    # catalog item under its own provenance) can share a (kind, name) with
    # what the fresh inherited computation would otherwise register for the
    # same item. That single identity collision must not veto every other,
    # unrelated safe file this update would otherwise apply (#133): drop only
    # the colliding inherited entries and keep the project's existing local
    # provenance record for that key untouched. Every file belonging to a
    # dropped entry is already excluded from `apply()`'s write set by its own
    # per-file classification (a locally diverged import's files classify as
    # `conflict`/`local_only`, never `upstream_only`), so nothing here writes
    # content the plan didn't already mark safe.
    non_colliding_inherited = tuple(
        item for item in refreshed if (item.kind, item.name) not in kept_keys
    )
    return CatalogImportsFile(
        tuple(
            sorted(
                (*kept, *non_colliding_inherited),
                key=lambda item: (item.kind, item.name, item.source.ref),
            )
        ),
        planned_imports.decisions,
    )


class FilesystemRepositoryUpdateAdapter:
    """Re-resolve the recorded chain and classify every inherited catalog file."""

    def __init__(
        self,
        *,
        lineage_resolver: RepositoryLineageResolver = _default_lineage_resolver,
        catalog_planner: RepositoryCatalogPlanner = _default_catalog_planner,
        base_reader=None,
    ) -> None:
        self._base_reader = base_reader
        self._lineage_resolver = lineage_resolver
        self._catalog_planner = catalog_planner

    def plan(
        self, selected: Path, *, reparent_plan: RepositoryReparentPlan | None = None
    ) -> PlannedRepositoryLineageUpdate:
        try:
            project = discover_project(Path(selected))
        except ProjectError as exc:
            raise RepositoryUpdateError(exc.code, exc.message) from exc
        if project is None:
            raise RepositoryUpdateError(
                "project.not_found", f"no {PROJECT_FILENAME} found from {selected}"
            )
        store = FilesystemRepositoryLineageStore(project.root)
        try:
            selection, previous = store.load()
            if reparent_plan is not None:
                if not isinstance(reparent_plan, RepositoryReparentPlan):
                    raise TypeError("prospective update requires a typed reparent plan")
                if (
                    not reparent_plan.previous_evidence_present
                    or reparent_plan.project_identity != project.definition.identity
                    or reparent_plan.previous_selection != selection
                    or reparent_plan.previous_lineage != previous
                ):
                    raise RepositoryUpdateError(
                        "repository_update.changed_after_plan",
                        "project or parent authority changed after follow planning",
                    )
                # Model the explicit reparent stage without writing it. The enclosing
                # follow plan retains the original selection and its comparison guard.
                selection = reparent_plan.prospective_selection
                previous = reparent_plan.prospective_lineage
            prospective = self._lineage_resolver(selection)
            if reparent_plan is not None and prospective != previous:
                raise RepositoryUpdateError(
                    "repository_update.changed_after_plan",
                    "prospective parent changed after follow planning",
                )
            catalogs = self._catalog_planner(prospective)
        except (
            RepositoryCatalogError,
            RepositoryLineageResolutionError,
            RepositoryLineageStoreError,
            GitRepositoryLineageError,
        ) as exc:
            raise RepositoryUpdateError(exc.code, exc.message) from exc
        if (
            not isinstance(prospective, RepositoryLineage)
            or prospective.selection != selection
            or not isinstance(catalogs, InheritedCatalogPlan)
            or catalogs.lineage != prospective
        ):
            raise RepositoryUpdateError(
                "repository_update.resolution_invalid",
                "repository update resolution returned inconsistent evidence",
            )
        try:
            catalogs = _place_imported_catalogs(project, catalogs)
        except ProjectError as exc:
            raise RepositoryUpdateError(exc.code, exc.message) from exc
        from literate_ai.contracts import SkillMixinsFile

        from .project_updates import _local_bytes
        from .update_merge import UpdateBases, enrich_merge, recover_bases

        bases = UpdateBases(project.root)
        upstream = _prospective_files(catalogs)
        baseline = _initialization_baseline_catalog_files(
            project.root, previous, prospective, upstream, bases
        )
        baseline.update(_previous_inherited_files(project.root, previous))
        baseline.update(bases.identities("catalog"))
        mixin_owned = SkillMixinsFile.load(project.framework_root).owned_paths()
        paths = tuple(sorted((set(baseline) | set(upstream)) - mixin_owned))
        local = {path: _local_identity(project.root, path) for path in paths}
        retired_local = _retired_local_authority_paths(
            project.root, previous, catalogs, baseline, local
        )
        files = tuple(
            ProjectUpdateFile(
                path,
                (
                    ProjectUpdateClassification.LOCAL_ONLY
                    if path in retired_local
                    else _catalog_classification(
                        baseline.get(path), local[path], upstream.get(path)
                    )
                ),
                baseline.get(path),
                local[path],
                upstream.get(path),
            )
            for path in paths
        )
        recover_bases(project.root, files, bases, self._base_reader)
        prospective_content = _prospective_content(catalogs)
        files = tuple(
            enrich_merge(
                item,
                bases.get(item.baseline_identity),
                _local_bytes(project.root, item.path),
                prospective_content[item.path].content
                if item.path in prospective_content
                else None,
            )
            for item in files
        )
        return PlannedRepositoryLineageUpdate(
            RepositoryLineageUpdatePlan(
                project.definition.identity,
                previous,
                prospective,
                files,
            ),
            catalogs,
        )

    def apply(
        self,
        selected: Path,
        planned: PlannedRepositoryLineageUpdate,
        *,
        adopt_added: bool = False,
        take_upstream: frozenset[str] = frozenset(),
        keep_local: frozenset[str] = frozenset(),
        finalizer: Callable[[Path], object] | None = None,
        resolutions: dict | None = None,
        preflight: Callable[[Path], object] | None = None,
    ) -> AppliedRepositoryLineageUpdate:
        """Apply safe inherited deltas and one optional final transaction stage."""

        if not isinstance(planned, PlannedRepositoryLineageUpdate):
            raise TypeError("repository update apply requires a typed plan")
        if not isinstance(take_upstream, frozenset) or any(
            not isinstance(path, str) or not path for path in take_upstream
        ):
            raise TypeError("take-upstream paths must be a frozenset of strings")
        if not isinstance(keep_local, frozenset) or any(
            not isinstance(path, str) or not path for path in keep_local
        ):
            raise TypeError("keep-local paths must be a frozenset of strings")
        current = self.plan(selected)
        if current != planned:
            raise RepositoryUpdateError(
                "repository_update.changed_after_plan",
                "repository lineage, catalogs, or local files changed; plan again",
            )
        try:
            project = discover_project(Path(selected))
        except ProjectError as exc:
            raise RepositoryUpdateError(exc.code, exc.message) from exc
        if (
            project is None
            or project.definition.identity != planned.contract.project_identity
        ):
            raise RepositoryUpdateError(
                "repository_update.project_changed",
                "project authority changed after repository update planning",
            )
        from .update_merge import UpdateBases, resolution_content

        resolutions = resolutions or {}
        bases = UpdateBases(project.root)
        bases.remember_catalog(
            tuple(
                imported
                for imported in _required_imports(project.root).imports
                if _source_belongs_to_lineage(
                    imported.source, planned.contract.previous_lineage
                )
            )
        )
        write_content = {}
        if set(resolutions) - {item.path for item in planned.contract.files}:
            raise RepositoryUpdateError(
                "project.update_resolution_invalid", "unknown resolution path"
            )
        content = _prospective_content(planned.catalogs)
        conflict_paths = frozenset(
            item.path
            for item in planned.contract.files
            if item.classification is ProjectUpdateClassification.CONFLICT
        )
        invalid_take_upstream = tuple(sorted(take_upstream - conflict_paths))
        if invalid_take_upstream:
            raise RepositoryUpdateError(
                "repository_update.take_upstream_not_conflict",
                "take-upstream paths must be planned inherited-catalog conflicts: "
                + ", ".join(invalid_take_upstream),
            )
        removable_paths = frozenset(
            item.path
            for item in planned.contract.files
            if item.classification is ProjectUpdateClassification.UPSTREAM_ONLY
            and item.upstream_identity is None
        )
        invalid_keep_local = tuple(sorted(keep_local - removable_paths))
        if invalid_keep_local:
            raise RepositoryUpdateError(
                "repository_update.keep_local_not_removal",
                "keep-local paths must be planned inherited-catalog removals: "
                + ", ".join(invalid_keep_local),
            )
        selected_files = selected_catalog_update_files(
            planned.contract.files,
            adopt_added=adopt_added,
            take_upstream=take_upstream,
            keep_local=keep_local,
            resolutions=resolutions,
        )
        snapshots: dict[str, tuple[bytes | None, int | None]] = {}
        for item in selected_files:
            inherited = content.get(item.path)
            removing = item.upstream_identity is None
            if removing:
                if (
                    inherited is not None
                    or item.baseline_identity is None
                    or item.local_identity != item.baseline_identity
                ):
                    raise RepositoryUpdateError(
                        "repository_update.removal_unsafe",
                        f"prospective inherited removal is not provenance-safe for "
                        f"{item.path}",
                    )
            elif inherited is None or inherited.identity != item.upstream_identity:
                raise RepositoryUpdateError(
                    "repository_update.upstream_changed",
                    f"prospective inherited content changed for {item.path}",
                )
            target = _project_path(project.root, item.path)
            observed = target.read_bytes() if target.is_file() else None
            observed_identity = (
                None
                if observed is None
                else ContentIdentity(
                    HashAlgorithm.SHA256,
                    hashlib.sha256(observed).hexdigest(),
                )
            )
            if observed_identity != item.local_identity:
                raise RepositoryUpdateError(
                    "repository_update.local_changed",
                    f"local inherited path changed after planning: {item.path}",
                )
            write_content[item.path] = resolution_content(
                item,
                observed,
                None if inherited is None else inherited.content,
                resolutions,
            )
            snapshots[item.path] = (
                observed,
                stat.S_IMODE(target.stat().st_mode) if target.is_file() else None,
            )

        imports_relative = (
            project.context.framework_path(CatalogImportsFile.PATH)
            .relative_to(project.root)
            .as_posix()
        )
        imports_path = _project_path(project.root, imports_relative)
        try:
            previous_imports = imports_path.read_bytes()
            imports = _updated_imports(
                project.root,
                planned,
                excluded_paths=frozenset(
                    item.path
                    for item in planned.contract.files
                    if (
                        item.classification is ProjectUpdateClassification.MERGEABLE
                        or item.path in resolutions
                        and resolutions[item.path]["decision"] != "take-upstream"
                    )
                    or item not in selected_files
                    and item.classification
                    not in (
                        ProjectUpdateClassification.UNCHANGED,
                        ProjectUpdateClassification.ALREADY_CURRENT,
                    )
                ),
            )
            imports_bytes = (
                json.dumps(imports.to_dict(), indent=2, ensure_ascii=False) + "\n"
            ).encode("utf-8")
        except (OSError, TypeError, ValueError) as exc:
            raise RepositoryUpdateError(
                "repository_update.provenance_invalid",
                "repository update provenance could not be prepared",
            ) from exc
        if finalizer is None:
            from .project_update_compatibility import require_selected_skill_closure
            from .project_updates import ProjectUpdateError

            try:
                require_selected_skill_closure(project.root, write_content)
            except ProjectUpdateError as exc:
                raise RepositoryUpdateError(exc.code, exc.message) from exc
        from literate_ai.application.roadmap_dependencies import RoadmapDependencyError

        from .roadmap_dependencies import require_project_roadmap_acyclic

        try:
            require_project_roadmap_acyclic(
                project.root,
                write_content,
                framework_directory=project.definition.framework_directory,
            )
        except RoadmapDependencyError as exc:
            raise RepositoryUpdateError(exc.code, exc.message) from exc
        store = FilesystemRepositoryLineageStore(project.root)
        lineage_replaced = False
        written: list[str] = []
        created_directories: set[Path] = set()
        if preflight is not None:
            # Check the complete composed update after local/provenance checks,
            # before any inherited bytes, lineage or baseline are written.
            preflight(project.root)
        try:
            for item in selected_files:
                target = _project_path(project.root, item.path)
                if write_content[item.path] is None:
                    target.unlink(missing_ok=True)
                else:
                    parent = target.parent
                    while parent != project.root and not parent.exists():
                        created_directories.add(parent)
                        parent = parent.parent
                    inherited = content[item.path]
                    _write_exact(target, write_content[item.path])
                    if os.name != "nt":
                        mode = snapshots[item.path][1]
                        preserve = (
                            item.classification is ProjectUpdateClassification.MERGEABLE
                            or item.path in resolutions
                        )
                        os.chmod(
                            target,
                            mode
                            if preserve and mode is not None
                            else 0o755
                            if inherited.executable
                            else 0o644,
                        )
                written.append(item.path)
            if imports_bytes != previous_imports:
                _write_exact(imports_path, imports_bytes)
            store.replace(
                planned.contract.prospective_lineage.selection,
                planned.contract.prospective_lineage,
                expected_selection_identity=(
                    planned.contract.previous_lineage.selection.identity
                ),
                expected_lineage_identity=planned.contract.previous_lineage.identity,
            )
            lineage_replaced = True
            for item in planned.contract.files:
                if item in selected_files or item.classification in (
                    ProjectUpdateClassification.UNCHANGED,
                    ProjectUpdateClassification.ALREADY_CURRENT,
                ):
                    inherited = content.get(item.path)
                    bases.advance(
                        "catalog",
                        item.path,
                        None if inherited is None else inherited.content,
                    )
            for imported in catalog_imports_for_plan(planned.catalogs).imports:
                for file in imported.files:
                    if any(
                        item.path == file.path and item in selected_files
                        for item in planned.contract.files
                    ):
                        bases.sources[file.path] = imported.source.ref
            bases.write()
            if finalizer is None:
                validate_project(
                    project.root,
                    require_authority_review=False,
                    synchronize_source_intelligence=True,
                )
            else:
                finalizer(project.root)
        except Exception as exc:
            bases.rollback()
            if lineage_replaced:
                try:
                    store.replace(
                        planned.contract.previous_lineage.selection,
                        planned.contract.previous_lineage,
                        expected_selection_identity=(
                            planned.contract.prospective_lineage.selection.identity
                        ),
                        expected_lineage_identity=(
                            planned.contract.prospective_lineage.identity
                        ),
                    )
                except RepositoryLineageStoreError:
                    pass
            try:
                if imports_bytes != previous_imports:
                    _write_exact(imports_path, previous_imports)
                for path in reversed(written):
                    target = _project_path(project.root, path)
                    previous, mode = snapshots[path]
                    if previous is None:
                        target.unlink(missing_ok=True)
                    else:
                        _write_exact(target, previous)
                        if os.name != "nt" and mode is not None:
                            os.chmod(target, mode)
                for directory in sorted(
                    created_directories,
                    key=lambda item: len(item.parts),
                    reverse=True,
                ):
                    try:
                        directory.rmdir()
                    except OSError:
                        pass
            except OSError:
                pass
            if isinstance(exc, RepositoryLineageStoreError):
                raise RepositoryUpdateError(exc.code, exc.message) from exc
            if isinstance(exc, ProjectValidationError):
                raise RepositoryUpdateError(
                    "repository_update.validation_failed",
                    "updated repository catalogs failed validation and were "
                    f"rolled back: {exc.code}: {exc.message}",
                ) from exc
            raise RepositoryUpdateError(
                "repository_update.apply_failed",
                "repository update could not be applied and was rolled back",
            ) from exc

        refused: dict[ProjectUpdateClassification, list[str]] = {}
        for item in planned.contract.files:
            if item in selected_files or item.classification in (
                ProjectUpdateClassification.UNCHANGED,
                ProjectUpdateClassification.ALREADY_CURRENT,
            ):
                continue
            refused.setdefault(item.classification, []).append(item.path)
        provenance_identity = ContentIdentity(
            HashAlgorithm.SHA256,
            hashlib.sha256(imports_bytes).hexdigest(),
        )
        return AppliedRepositoryLineageUpdate(
            planned.contract.identity,
            planned.contract.previous_lineage.identity,
            planned.contract.prospective_lineage.identity,
            provenance_identity,
            tuple(
                sorted(
                    item.path
                    for item in selected_files
                    if item.classification
                    in (
                        ProjectUpdateClassification.UPSTREAM_ONLY,
                        ProjectUpdateClassification.MERGEABLE,
                    )
                )
            ),
            tuple(
                sorted(
                    item.path
                    for item in selected_files
                    if item.classification is ProjectUpdateClassification.UPSTREAM_ADDED
                )
            ),
            tuple(sorted(take_upstream)),
            tuple(sorted(keep_local)),
            tuple(
                (classification, tuple(sorted(paths)))
                for classification, paths in sorted(
                    refused.items(), key=lambda item: item[0].value
                )
            ),
        )


__all__ = [
    "FilesystemRepositoryUpdateAdapter",
    "PlannedRepositoryLineageUpdate",
    "RepositoryUpdateError",
]
