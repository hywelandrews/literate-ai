"""Prepare real initial selected-layout metadata without effects or qualification.

The public adopter still needs evidence renewal and current qualification readers.
This preparation feeds the acknowledged placement owner; it never invokes the
legacy quarantine mutator or executes a detected harness command.
"""

from __future__ import annotations

import json
import stat
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

from literate_ai.contracts import RepositoryParentSelection
from literate_ai.contracts.identity import canonical_json_bytes
from literate_ai.projects import PROJECT_FILENAME

from . import project_initialization as initialization
from .harness_complete_tree import (
    COMPLETE_SCOPE_SCHEMA,
    CompleteHarnessTree,
    complete_scope,
)
from .harness_inventory import (
    HARNESS_BASELINE_SCHEMA,
    HARNESS_PARITY_SCHEMA,
    HARNESS_WRAPPER_FILENAME,
    inspect_harness,
    legacy_shim_authority,
    render_harness_wrapper,
)
from .retained_harness_receipts import retained_harness_receipt_policy
from .retained_layout import (
    RETAINED_LAYOUT_PATH,
    RetainedLayoutDeclaration,
    RetainedLayoutSelection,
)
from .retained_layout_inventory import (
    RetainedOriginalNamespace,
    observe_original_retained_namespace,
)
from .retained_layout_metadata import render_initial_layout_metadata
from .retained_layout_recovery import RetainedLayoutMetadataIntent, _original_collisions
from .retained_project_inputs import _root

INITIAL_RETAINED_SOURCE_PATH = ".literate/initial-retained-source.json"
SELECTED_SOURCE_SCOPE_SCHEMA = COMPLETE_SCOPE_SCHEMA
# Conversion selects its shim over the detected build default for the wrapper, the
# same choice `native_child_plans` and `retained_harness_readmission` already make.
LEGACY_WRAPPER_SHIM_SELECTORS = ("+flavor://legacy-adoption/build-legacy-shim",)


@dataclass(frozen=True, slots=True)
class PreparedSelectedInitialization:
    """Passive authoring snapshot, not an acknowledged plan or live owner."""

    original: RetainedOriginalNamespace
    authoring: initialization.PreparedProjectAuthoring
    declaration: RetainedLayoutDeclaration
    metadata: tuple[RetainedLayoutMetadataIntent, ...]
    readiness_bytes: bytes


def _source_snapshot(original):
    namespace = original.namespace
    return {
        "schema": "literate-ai/initial-retained-source@1",
        "content_identity": namespace.content_identity,
        "layout_identity": namespace.layout_identity,
        "limits": namespace.limits.to_dict(),
        "root_mode": stat.S_IMODE(namespace.root_stamp[2]),
        "manifest": None
        if namespace.manifest is None
        else namespace.manifest.to_dict(),
        "empty_roots": list(namespace.empty_roots),
        "empty_directories": list(namespace.empty_directories),
        "modes": [list(row) for row in namespace.modes],
        "directory_geometry": [list(row) for row in original.directory_geometry],
        "qualified": False,
    }


def prepare_selected_initialization(
    adapter: initialization.FilesystemProjectInitializationAdapter,
    target: Path,
    *,
    implementation_directory: str,
    wrapper_component: str,
    project_id: str | None = None,
    profile: str = "canonical",
    source_intelligence_provider: str = "none",
    parent_selection: RepositoryParentSelection | None = None,
    flavor_selectors: tuple[str, ...] | None = None,
    project_type: str | None = None,
    default_branch: str | None = None,
    allow_unready: bool = False,
    materialized_at: str | None = None,
    expected_original_identity: str | None = None,
) -> PreparedSelectedInitialization:
    """Resolve actual providers and render bounded, explicitly pending metadata.

    Original source is observed before and after every provider and renderer.
    The provenance date affects authored bytes, never freshness or custody.
    The complete source scope has its own schema and topology-preserving copier;
    it does not reinterpret the legacy Git-pruned scope wire format.
    """
    if not isinstance(adapter, initialization.FilesystemProjectInitializationAdapter):
        raise TypeError("Typed project initialization adapter required")
    root = _root(Path(target))
    selection = RetainedLayoutSelection.from_values(
        wrapper_component, implementation_directory
    )
    if (root / PROJECT_FILENAME).exists():
        raise initialization.ProjectInitializationError(
            "project.already_initialized",
            "selected adoption requires an uninitialized project",
        )
    original = observe_original_retained_namespace(
        root, initialization._RETAINED_LAYOUT_PLAN_LIMITS
    )
    if expected_original_identity is not None and (
        original.namespace.identity != expected_original_identity
    ):
        raise ValueError("Selected initialization original review is stale")
    readiness = initialization.plan_convert(
        root,
        default_branch=default_branch,
        implementation_directory=implementation_directory,
        wrapper_component=wrapper_component,
    )
    if readiness["retained_placement"]["source_collisions"]:
        raise ValueError("Selected initialization collides with original source")
    if readiness["readiness"] == "blocked-missing-catalog" and not allow_unready:
        raise initialization.ProjectInitializationError(
            "project.convert_unready", "conversion has unsupported detected catalogs"
        )
    resolved_type = project_type or initialization.DEFAULT_PROJECT_TYPE
    if resolved_type not in initialization.PROJECT_TYPES:
        raise initialization.ProjectInitializationError(
            "project.init_type_unknown", "unknown project type: " + repr(resolved_type)
        )
    selectors = initialization.apply_init_flavor_defaults(
        readiness["proposed_flavors"] if flavor_selectors is None else flavor_selectors
    )
    if any(
        selector.removeprefix("+") not in initialization.KNOWN_FLAVOR_SELECTORS
        for selector in selectors
    ):
        raise initialization.ProjectInitializationError(
            "project.init_flavor_unknown", "selected initialization has unknown Flavors"
        )
    initialization._validate_template_skill_catalog(
        initialization.initialization_flavor_directories(selectors)
    )
    policy, _ = initialization._conversion_repository_policy(root, default_branch)
    authoring = adapter.prepare_authoring(
        root,
        project_id=project_id,
        profile=profile,
        source_intelligence_provider=source_intelligence_provider,
        parent_selection=parent_selection,
        flavor_selectors=tuple(selectors),
        resolved_project_type=resolved_type,
        repository_policy=policy,
    )
    inventory = inspect_harness(root)
    snapshot = _source_snapshot(original)
    inventory["source_scope"] = complete_scope(
        CompleteHarnessTree.from_namespace(original.namespace)
    )
    authoring = replace(
        authoring,
        definition=replace(
            authoring.definition,
            test_receipt_policy=retained_harness_receipt_policy(inventory),
            # The wrapper delegates to the retained harness; it is not a Cargo (or
            # any other detected) build target. Selecting it explicitly keeps the
            # detected default build Flavor from claiming the wrapper's single
            # build.system slot and demanding a co-requisite it cannot admit.
            component_flavor_selectors={
                **authoring.definition.component_flavor_selectors,
                wrapper_component: LEGACY_WRAPPER_SHIM_SELECTORS,
            },
        ),
    )
    pending = {
        "state": "pending",
        "qualified": False,
        "phases": [],
        "phase_count": 0,
        "observation": "not-run",
    }
    baseline = {"schema": HARNESS_BASELINE_SCHEMA, **pending}
    parity = {"schema": HARNESS_PARITY_SCHEMA, **pending}
    lift_shift = {
        "schema": "literate-ai/legacy-lift-shift@1",
        "state": "placed-awaiting-evidence-renewal",
        "qualified": False,
        "wrapper_component": wrapper_component,
        "implementation_directory": implementation_directory,
        "layout_identity": "sha256:" + "0" * 64,
        "previous_layout_identity": None,
    }
    records = {
        INITIAL_RETAINED_SOURCE_PATH: snapshot,
        ".literate/harness-inventory.json": inventory,
        ".literate/legacy-harness-baseline.json": baseline,
        ".literate/legacy-wrapper-parity.json": parity,
        ".literate/legacy-lift-shift.json": lift_shift,
    }
    rendered = legacy_shim_authority(
        inventory, baseline, wrapper_component=wrapper_component
    )
    rendered[HARNESS_WRAPPER_FILENAME] = render_harness_wrapper(
        inventory, legacy_directory=implementation_directory
    )
    rendered["docs/decisions/0001-legacy-project-lift-and-shift.md"] = (
        "# Retained implementation placement\n\n"
        "- Status: pending qualification\n"
        f"- Wrapper Component: `{wrapper_component}`\n"
        f"- Implementation directory: `{implementation_directory}`\n\n"
        "Initial placement preserves the complete original source namespace. "
        "No baseline, wrapper parity, current locks or receipt is established by "
        "placement. Genuine evidence renewal and authority review remain required.\n"
    )
    timestamp = (
        materialized_at
        if materialized_at is not None
        else datetime.now(UTC).isoformat()
    )

    def render():
        retained = tuple(
            RetainedLayoutMetadataIntent(path, canonical_json_bytes(value) + b"\n")
            for path, value in records.items()
        ) + tuple(
            RetainedLayoutMetadataIntent(path, value.encode("utf-8"))
            for path, value in rendered.items()
        )
        return render_initial_layout_metadata(
            definition=authoring.definition,
            origin=authoring.origin,
            parent_selection=authoring.selection,
            lineage=authoring.lineage,
            catalogs=authoring.catalogs,
            selection=selection,
            retained_metadata=retained,
            materialized_at=timestamp,
        )

    def declaration_for(metadata):
        return RetainedLayoutDeclaration.from_dict(
            json.loads(
                next(
                    row.content for row in metadata if row.path == RETAINED_LAYOUT_PATH
                )
            )
        )

    # The declaration binds coordinates, not file hashes. Its identity can be
    # included in conversion metadata without a self-referential content hash.
    declaration = declaration_for(render())
    lift_shift["layout_identity"] = declaration.identity
    metadata = render()
    if declaration_for(metadata) != declaration:
        raise ValueError("Selected initialization declaration changed during rendering")
    _original_collisions(original, metadata)
    from .roadmap_dependencies import require_project_roadmap_acyclic

    require_project_roadmap_acyclic(root, {row.path: row.content for row in metadata})
    current = observe_original_retained_namespace(root, original.namespace.limits)
    if current != original:
        raise ValueError("Original source changed during selected initialization")
    return PreparedSelectedInitialization(
        original, authoring, declaration, metadata, canonical_json_bytes(readiness)
    )
