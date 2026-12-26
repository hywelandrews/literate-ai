"""Shared Flavor resolution, skills, toolchain constraints, and classification."""

from __future__ import annotations

import hashlib
import json
import os
from collections import Counter
from collections.abc import (
    Mapping,
    Sequence,
)
from dataclasses import (
    dataclass,
    replace,
)
from functools import lru_cache
from pathlib import Path

from literate_ai.adapters.flavor_markdown import parse_flavor_markdown
from literate_ai.adapters.models import (
    CodingCliError,
    RecipeDocument,
    RecipeFlavor,
    RecipeSkill,
)
from literate_ai.adapters.specifications import (
    LoadedSpecification,
    OpenSpecProvider,
)
from literate_ai.application.skill_closure import (
    SkillClosureError,
    load_admitted_skill_catalog,
)
from literate_ai.contracts import (
    REPOSITORY_SOURCE_DEPENDENCY_CONTENT_KIND,
    ComponentDefinition,
    ContentIdentity,
    ContentReference,
    ContractValidationError,
    ContributionKind,
    ContributionReference,
    FlavorAxis,
    FlavorCardinality,
    FlavorDefinition,
    FlavorRevision,
    HashAlgorithm,
    RepositorySourceDependency,
    ToolchainConstraint,
    merge_toolchain_constraints,
    source_cache_model_selector,
)
from literate_ai.projects import (
    PROJECT_FILENAME,
    PinnedInputClosure,
    PinnedInputClosureError,
    discover_project,
    project_boundary,
)
from literate_ai.registry import FlavorDescriptor
from literate_ai.security import (
    FindingSeverity,
    SecurityClassification,
    SecurityProfile,
)
from tests.conformance.support.sample_runner_diagnostics import (
    SampleFailure,
    _specification_contents,
)
from tests.conformance.support.sample_runner_variants import (
    _ExecutionVariant,
    _host_os,
    _pinned_project_content,
)


@dataclass(frozen=True, slots=True)
class _ResolvedToolchainConstraint:
    source: str
    reference: ContentReference
    constraint: ToolchainConstraint
    contribution: ContributionReference | None = None

    def to_dict(self) -> dict[str, object]:
        value: dict[str, object] = {
            "source": self.source,
            "content_identity": self.reference.identity.uri,
        }
        if self.contribution is not None:
            value["contribution_id"] = self.contribution.contribution_id
            value["slot"] = self.contribution.slot
        return value


@dataclass(frozen=True, slots=True)
class _EffectiveToolchainConstraint:
    constraint: ToolchainConstraint
    sources: tuple[_ResolvedToolchainConstraint, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "constraint": self.constraint.to_dict(),
            "sources": [item.to_dict() for item in self.sources],
        }


@dataclass(frozen=True, slots=True)
class _SharedFlavor:
    root: Path
    definition: FlavorDefinition
    loaded: LoadedSpecification
    descriptor: FlavorDescriptor
    input_closure: PinnedInputClosure
    models: tuple[tuple[str, str], ...] = ()
    skills: tuple[RecipeSkill, ...] = ()
    toolchain_constraints: tuple[_ResolvedToolchainConstraint, ...] = ()

    @property
    def specification_identity(self) -> str:
        return self.loaded.specification_set.identity.uri

    def recipe_flavor(self) -> RecipeFlavor:
        prefix = f"flavors/{self.definition.coordinate.name}"
        return RecipeFlavor(
            self.definition.coordinate.name,
            self.definition.primary_axis.value,
            self.descriptor.axis_value,
            tuple(
                RecipeDocument.create(
                    f"{prefix}/{path}",
                    content.decode("utf-8") if isinstance(content, bytes) else content,
                )
                for path, content in _specification_contents(self.loaded)
            ),
            self.models,
            self.definition.conflicts,
            self.definition.coordinate.uri,
            self.skills,
            revision_identity=self.descriptor.revision_identity.uri,
            specification_set_identity=self.loaded.specification_set.identity.uri,
        )


@dataclass(frozen=True, slots=True)
class _BoundSharedFlavor:
    flavor: _SharedFlavor
    slot_ids: tuple[str, ...] = ()

    @property
    def specification_identity(self) -> str:
        return self.flavor.specification_identity

    def recipe_flavor(self) -> RecipeFlavor:
        return replace(self.flavor.recipe_flavor(), slot_ids=self.slot_ids)


def _coding_models(
    root: Path, definition: FlavorDefinition
) -> tuple[tuple[str, str], ...]:
    references = tuple(
        item for item in definition.authoring_inputs if item.kind == "model-selection"
    )
    if len(references) > 1:
        raise SampleFailure("Flavor has multiple coding-model specifications")
    if not references:
        return ()
    reference = references[0]
    configured_path = root / reference.uri
    path = configured_path.resolve()
    if (
        not path.is_relative_to(root.resolve())
        or configured_path.is_symlink()
        or not path.is_file()
    ):
        raise SampleFailure("Flavor coding-model specification is unavailable")
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != reference.identity.digest:
        raise SampleFailure("Flavor coding-model specification identity changed")
    value = json.loads(content)
    if (
        not isinstance(value, dict)
        or set(value) != {"schema", "models"}
        or value.get("schema") != "literate-ai/coding-model-selection@1"
        or not isinstance(value.get("models"), dict)
        or any(
            key not in {"codex", "claude", "cursor-agent", "opencode", "pi"}
            for key in value["models"]
        )
    ):
        raise SampleFailure("Flavor coding-model specification is invalid")
    try:
        return tuple(
            sorted(
                (
                    key,
                    source_cache_model_selector(
                        model,
                        path=f"sample.Flavor.models[{key!r}]",
                    ),
                )
                for key, model in value["models"].items()
            )
        )
    except ContractValidationError as exc:
        raise SampleFailure("Flavor coding-model specification is invalid") from exc


def _coding_skills(
    root: Path,
    definition: ComponentDefinition | FlavorDefinition,
    *,
    boundary: Path,
    source: str,
) -> tuple[RecipeSkill, ...]:
    references = tuple(
        item
        for item in definition.authoring_inputs
        if item.kind == "specification-to-source-skill"
    )
    resolved_boundary = boundary.resolve(strict=True)
    skills: list[RecipeSkill] = []
    for reference in references:
        configured_path = root / reference.uri
        path = configured_path.resolve()
        if (
            not path.is_relative_to(resolved_boundary)
            or configured_path.is_symlink()
            or not path.is_file()
        ):
            raise SampleFailure(
                f"pinned specification-to-source skill is unavailable: {source}"
            )
        try:
            skills.append(
                RecipeSkill.from_reference(
                    reference,
                    path.read_bytes(),
                    source=source,
                )
            )
        except (OSError, CodingCliError, ContractValidationError) as exc:
            raise SampleFailure(
                f"pinned specification-to-source skill is invalid: {source}"
            ) from exc
    # Component Markdown preserves author-facing declaration order; recipe skills
    # must instead be dependency-first for deterministic resolution.
    pending = {item.skill_id: item for item in skills}
    ordered: list[RecipeSkill] = []
    while pending:
        ready = sorted(
            [
                item
                for item in pending.values()
                if all(
                    dependency.skill_id not in pending
                    for dependency in item.dependencies
                )
            ],
            key=lambda item: item.skill_id,
        )
        if not ready:
            raise SampleFailure(
                f"pinned specification-to-source skills cycle: {source}"
            )
        for item in ready:
            ordered.append(item)
            del pending[item.skill_id]
    return tuple(ordered)


def _typed_toolchain_constraint(
    root: Path,
    reference: ContentReference,
    *,
    boundary: Path,
    source: str,
    contribution: ContributionReference | None = None,
) -> _ResolvedToolchainConstraint:
    if reference.kind != "toolchain-constraint":
        raise SampleFailure(
            f"{source} must use a toolchain-constraint content reference"
        )
    content = _pinned_project_content(root, reference, boundary=boundary, source=source)
    try:
        constraint = ToolchainConstraint.from_dict(
            json.loads(content.decode("utf-8")), path=f"{source} toolchain constraint"
        )
    except (UnicodeError, json.JSONDecodeError, ContractValidationError) as exc:
        raise SampleFailure(f"{source} has an invalid toolchain constraint") from exc
    if contribution is not None and contribution.slot != constraint.toolchain:
        raise SampleFailure(
            f"{source} contribution slot does not match its typed toolchain name"
        )
    return _ResolvedToolchainConstraint(source, reference, constraint, contribution)


def _authoring_toolchain_constraints(
    root: Path,
    definition: ComponentDefinition,
    *,
    boundary: Path,
) -> tuple[_ResolvedToolchainConstraint, ...]:
    return tuple(
        _typed_toolchain_constraint(
            root,
            reference,
            boundary=boundary,
            source=f"Component {definition.coordinate.uri}",
        )
        for reference in definition.authoring_inputs
        if reference.kind == "toolchain-constraint"
    )


def _component_repository_source_dependencies(
    root: Path,
    definition: ComponentDefinition,
    *,
    boundary: Path,
) -> tuple[RepositorySourceDependency, ...]:
    dependencies: list[RepositorySourceDependency] = []
    for index, reference in enumerate(definition.source_dependencies):
        source = (
            f"Component {definition.coordinate.uri} repository source "
            f"dependency {index}"
        )
        if reference.kind != REPOSITORY_SOURCE_DEPENDENCY_CONTENT_KIND:
            raise SampleFailure(
                f"{source} must use a repository-source-dependency reference"
            )
        content = _pinned_project_content(
            root, reference, boundary=boundary, source=source
        )
        try:
            dependency = RepositorySourceDependency.from_dict(
                json.loads(content.decode("utf-8")), path=source
            )
        except (UnicodeError, json.JSONDecodeError, ContractValidationError) as exc:
            raise SampleFailure(f"{source} is invalid") from exc
        if dependency.integration_contract is not None:
            _pinned_project_content(
                root,
                dependency.integration_contract,
                boundary=boundary,
                source=f"{source} integration contract",
            )
        dependencies.append(dependency)
    identifiers = tuple(item.dependency_id for item in dependencies)
    if len(identifiers) != len(set(identifiers)):
        raise SampleFailure("Component repository dependency IDs must be unique")
    return tuple(dependencies)


def _flavor_toolchain_constraints(
    root: Path,
    definition: FlavorDefinition,
    *,
    boundary: Path,
) -> tuple[_ResolvedToolchainConstraint, ...]:
    resolved: list[_ResolvedToolchainConstraint] = []
    for contribution in definition.contributions:
        source = (
            f"Flavor {definition.coordinate.uri} contribution "
            f"{contribution.contribution_id}"
        )
        if contribution.kind is ContributionKind.TOOLCHAIN:
            resolved.append(
                _typed_toolchain_constraint(
                    root,
                    contribution.content,
                    boundary=boundary,
                    source=source,
                    contribution=contribution,
                )
            )
        else:
            _pinned_project_content(
                root,
                contribution.content,
                boundary=boundary,
                source=source,
            )
    return tuple(resolved)


def _shared_flavor_input_closure(
    root: Path,
    definition_path: Path,
    definition: FlavorDefinition,
    loaded: LoadedSpecification,
    manifest_content: bytes,
) -> PinnedInputClosure:
    closure = PinnedInputClosure()
    boundary = project_boundary(root, legacy=root)
    prefix = f"flavor:{definition.coordinate.uri}"
    try:
        project = discover_project(root)
        if project is not None:
            project_manifest = project.root / PROJECT_FILENAME
            closure.pin(
                project_manifest,
                boundary=project.root,
                label=f"{prefix}:project-manifest",
                expected_content=project_manifest.read_bytes(),
            )
        closure.pin(
            definition_path,
            boundary=boundary,
            label=f"{prefix}:manifest",
            expected_content=manifest_content,
        )
        for relative, content in loaded.contents:
            closure.pin(
                root.joinpath(*Path(relative).parts),
                boundary=boundary,
                label=f"{prefix}:specification:{relative}",
                expected_content=content,
            )
        references = (
            *(
                (f"authoring-input:{index}", reference)
                for index, reference in enumerate(definition.authoring_inputs)
            ),
            *(
                (f"contribution:{item.contribution_id}", item.content)
                for item in definition.contributions
            ),
        )
        for role, reference in references:
            content = _pinned_project_content(
                root,
                reference,
                boundary=boundary,
                source=f"{prefix}:{role}",
            )
            closure.pin(
                root / reference.uri,
                boundary=boundary,
                label=f"{prefix}:{role}:{reference.kind}",
                expected_content=content,
                expected_identity=reference.identity,
            )
    except (OSError, PinnedInputClosureError) as exc:
        raise SampleFailure(
            f"shared Flavor input closure is invalid: {definition.coordinate.uri}"
        ) from exc
    return closure


def _shared_flavors(samples_root: Path) -> tuple[_SharedFlavor, ...]:
    flavors: list[_SharedFlavor] = []
    keys: set[tuple[FlavorAxis, str]] = set()
    project = discover_project(samples_root)
    catalog_roots = (
        project.roots("flavor") if project is not None else (samples_root / "_flavors",)
    )
    definition_paths = sorted(
        path
        for catalog_root in catalog_roots
        for path in catalog_root.glob("*/flavor.md")
    )
    for definition_path in definition_paths:
        root = definition_path.parent
        if definition_path.is_symlink() or not definition_path.is_file():
            raise SampleFailure(f"shared Flavor is unavailable: {root.name}")
        manifest_content = definition_path.read_bytes()
        definition = parse_flavor_markdown(
            manifest_content, source=definition_path.as_posix()
        ).resolve(
            lambda uri, flavor_root=root: flavor_root.joinpath(
                *Path(uri).parts
            ).read_bytes()
        )
        if len(definition.supported_targets) != 1:
            raise SampleFailure(f"shared Flavor must select one target: {root.name}")
        axis_value = definition.supported_targets[0]
        key = (definition.primary_axis, axis_value)
        if key in keys:
            raise SampleFailure(f"duplicate shared Flavor target: {root.name}")
        keys.add(key)
        loaded = OpenSpecProvider().load(
            root, tuple(item.uri for item in definition.specification_fragments)
        )
        expected = tuple(item.identity for item in definition.specification_fragments)
        actual = tuple(item.identity for item in loaded.specification_set.artifacts)
        if expected != actual:
            raise SampleFailure(f"shared Flavor specification drift: {root.name}")
        loaded.require_unchanged(root)
        revision = FlavorRevision(
            definition,
            ContentIdentity(
                HashAlgorithm.SHA256, hashlib.sha256(manifest_content).hexdigest()
            ),
            (),
        )
        descriptor = FlavorDescriptor(revision.identity, definition, axis_value)
        boundary = project_boundary(root, legacy=root)
        flavors.append(
            _SharedFlavor(
                root,
                definition,
                loaded,
                descriptor,
                _shared_flavor_input_closure(
                    root, definition_path, definition, loaded, manifest_content
                ),
                _coding_models(root, definition),
                _coding_skills(
                    root,
                    definition,
                    boundary=boundary,
                    source=f"Flavor {definition.coordinate.uri}",
                ),
                _flavor_toolchain_constraints(
                    root,
                    definition,
                    boundary=boundary,
                ),
            )
        )
    required = {
        (FlavorAxis.PLATFORM_OS, "freebsd"),
        (FlavorAxis.PLATFORM_OS, "linux"),
        (FlavorAxis.PLATFORM_OS, "macos"),
        (FlavorAxis.PLATFORM_OS, "windows"),
        (FlavorAxis.IMPLEMENTATION_LANGUAGE_ECOSYSTEM, "python"),
        (FlavorAxis.IMPLEMENTATION_LANGUAGE_ECOSYSTEM, "cpp"),
        (FlavorAxis.IMPLEMENTATION_LANGUAGE_ECOSYSTEM, "rust"),
        (FlavorAxis.IMPLEMENTATION_LANGUAGE_ECOSYSTEM, "javascript"),
        (FlavorAxis.IMPLEMENTATION_LANGUAGE_ECOSYSTEM, "swift"),
        (FlavorAxis.TOOLCHAIN, "swift-apple"),
        (FlavorAxis.TOOLCHAIN, "swift-linux"),
        (FlavorAxis.TOOLCHAIN, "swift-windows"),
    }
    if not required <= keys:
        raise SampleFailure("shared OS and language Flavor catalog is incomplete")
    return tuple(flavors)


def _ordered_selected_flavors(
    definition: ComponentDefinition,
    selected: Sequence[_SharedFlavor],
    variant: _ExecutionVariant,
) -> tuple[_BoundSharedFlavor, ...]:
    by_target = {
        (item.definition.primary_axis, item.descriptor.axis_value): item
        for item in selected
    }
    bindings: dict[str, tuple[_SharedFlavor, list[str]]] = {}
    axis_counts = Counter(slot.axis for slot in definition.flavor_slots)
    for slot in definition.flavor_slots:
        if not variant.has_value(slot.slot_id):
            continue
        for value in variant.values_for(slot.slot_id):
            if slot.axis is FlavorAxis.PLATFORM_OS:
                value = _host_os()
            flavor = by_target.get((slot.axis, value))
            if flavor is None:
                # An optional slot whose capability contract excludes all shared
                # Flavors is legitimately zero-selected by the lock planner.
                if slot.cardinality is FlavorCardinality.ZERO_OR_ONE:
                    continue
                raise SampleFailure(
                    f"resolved Flavor for slot {slot.slot_id!r} is unavailable"
                )
            identity = flavor.descriptor.revision_identity.uri
            existing = bindings.get(identity)
            if existing is None:
                existing = (flavor, [])
                bindings[identity] = existing
            if axis_counts[slot.axis] > 1:
                existing[1].append(slot.slot_id)
    ordered = tuple(
        _BoundSharedFlavor(flavor, tuple(sorted(slot_ids)))
        for flavor, slot_ids in bindings.values()
    )
    return tuple(
        sorted(
            ordered,
            key=lambda item: (
                item.flavor.definition.primary_axis.value,
                item.slot_ids,
                item.flavor.definition.coordinate.name,
            ),
        )
    )


def _effective_toolchain_constraints(
    selected_flavors: Sequence[_BoundSharedFlavor],
    component_constraints: tuple[_ResolvedToolchainConstraint, ...],
) -> tuple[_EffectiveToolchainConstraint, ...]:
    sources = list(component_constraints)
    sources.extend(
        constraint
        for item in selected_flavors
        for constraint in item.flavor.toolchain_constraints
    )

    by_name: dict[str, list[_ResolvedToolchainConstraint]] = {}
    for source in sources:
        by_name.setdefault(source.constraint.toolchain, []).append(source)
    result: list[_EffectiveToolchainConstraint] = []
    for name in sorted(by_name):
        selected_sources = tuple(by_name[name])
        try:
            merged = merge_toolchain_constraints(
                tuple(item.constraint for item in selected_sources),
                path=f"effective toolchain {name}",
            )
        except ContractValidationError as exc:
            raise SampleFailure(
                f"Component and selected Flavors have conflicting {name} constraints"
            ) from exc
        result.append(_EffectiveToolchainConstraint(merged, selected_sources))
    return tuple(result)


def _required_toolchain_constraint(
    constraints: Sequence[_EffectiveToolchainConstraint], toolchain: str
) -> _EffectiveToolchainConstraint:
    matches = tuple(
        item for item in constraints if item.constraint.toolchain == toolchain
    )
    if len(matches) != 1:
        raise SampleFailure(
            f"sample requires one effective typed {toolchain} toolchain constraint"
        )
    return matches[0]


def _toolchain_discovery_options(
    constraint: ToolchainConstraint, *, operator_environment: str
) -> dict[str, object]:
    options: dict[str, object] = {}
    if (
        constraint.command is not None
        and not os.environ.get(operator_environment, "").strip()
    ):
        options["pinned_command"] = constraint.command
    if constraint.minimum_version is not None:
        options["minimum_version"] = constraint.minimum_version
    if constraint.required_version is not None:
        options["required_version"] = constraint.required_version
    return options


@lru_cache(maxsize=1)
def _framework_skill_catalog() -> tuple[RecipeSkill, ...]:
    """Load admitted specification-to-source skills from the framework project.

    Sample Components pin a subset of those skills; language Flavors pin others
    (for example ``python-portable-application``). Recipe construction closes
    exact parent dependencies against this catalog the same way live generation
    does, so a Flavor skill whose parent is not restated on ``component.md``
    still composes.
    """

    project = discover_project(Path(__file__).resolve().parents[3])
    if project is None:
        raise SampleFailure("framework skill catalog is unavailable")
    try:
        return load_admitted_skill_catalog(project)
    except SkillClosureError as exc:
        raise SampleFailure(
            f"framework skill catalog is invalid: {exc.message}"
        ) from exc


def _classification_from_output(
    value: Mapping[str, object],
) -> SecurityClassification:
    return SecurityClassification(
        effective_revision_digest=str(value["effective_revision_digest"]),
        source_digests=tuple(str(item) for item in value["source_digests"]),
        dependency_classification_digests=tuple(
            str(item) for item in value["dependency_classification_digests"]
        ),
        origin_attestation_digests=tuple(
            str(item) for item in value["origin_attestation_digests"]
        ),
        finding_ids=tuple(str(item) for item in value["finding_ids"]),
        policy_digest=str(value["policy_digest"]),
        profile=SecurityProfile(str(value["profile"])),
        maximum_severity=FindingSeverity(int(value["maximum_severity"])),
        permitted_privileges=tuple(
            str(item) for item in value.get("permitted_privileges", ())
        ),
        decision_reason=str(value.get("decision_reason", "")),
    )
