"""E2E regression test for multi-component JS + Elixir flavor isolation & cache reuse.

Proves all 5 adopting-project multi-component incremental cache and invalidation
fixes (ADR 0005):
1. Per-node ``node_recipe_identity`` and
   ``SourceDerivationCacheKey.accepted_source_lookup``
   are decoupled from whole-graph ``ComponentLock.identity`` while retaining full
   lock custody on ``GenerationRecipe.component_lock_identity``.
2. Cross-lock accepted-source cache reuse succeeds for unchanged sibling nodes
   while strict ``source-cache.component-lock-mismatch`` remains enforced for
   ``StandardSourceAdmissionCacheEntry`` and explicit ``--source-cache-entry``.
3. Pure lock-diff ``compute_invalidation_decision`` excludes unchanged sibling
   Elixir Component B from ``regenerate``, ``rebuild``, and ``retest`` when only
   JS Component A's private specification changes, and
   ``StandardProjectLifecycleService`` honors ``rebuild``/``retest`` fail-closed.
4. ``plan_component_execution`` scopes ``provider_resolutions`` per node.
5. Single-Component Standard rebuilds bind ``project_lineage_authority_identity``
   rather than hashing unrelated docs or sibling Components/Flavors.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import tempfile
import unittest
from pathlib import Path

from literate_ai.adapters.cache import (
    FileSystemSourceCache,
    FilesystemStandardSourceRestorer,
    SourceCacheError,
    SourceCacheMaterializer,
    SourceCacheResolver,
)
from literate_ai.adapters.cache.generated_source import (
    CachedCodingCliSourceGenerator,
)
from literate_ai.adapters.generation_preparation import (
    FilesystemLockedGenerationApplicationAdapter,
    FilesystemLockedGenerationPreparationAdapter,
    LockedComponentModelSelectionAdapter,
    LockedComponentNodePreparationAdapter,
)
from literate_ai.adapters.models.coding_cli import (
    CodingCliSelection,
    CodingCliSourceGenerator,
)
from literate_ai.adapters.project_validation import (
    component_scoped_project_authority_identity,
    validated_project_authority_identity,
)
from literate_ai.adapters.source_generation import (
    CachedCodingCliSourceGenerationRunner,
)
from literate_ai.adapters.standard_project import (
    FilesystemStandardProjectPlanningAdapter,
    FilesystemStandardSourceGenerationAdapter,
    project_locked_standard_toolchain_closure,
)
from literate_ai.application import (
    StandardProjectApplicationService,
    build_invalidation_table,
    compute_invalidation_decision,
    rebind_standard_source_cache_generation,
)
from literate_ai.application.component_generation_context import (
    GenerationComplexityBudget,
)
from literate_ai.application.generation_preparation import (
    GenerationPreparationRequest,
)
from literate_ai.contracts import (
    AcceptedSourceDerivation,
    CachedSourceFile,
    ContentIdentity,
    GeneratedSourceCandidate,
    SourceCacheConfiguration,
    SourceCacheMode,
    SourceCacheRootKind,
    SourceCacheTarget,
    SourceGenerationProvenance,
    SourceGenerationResumeCandidate,
    SourceGenerationRunOutput,
    StandardAcceptedSourceCacheEntry,
    StandardSourceAdmissionCacheEntry,
    StandardSourceAdmissionEvidence,
    canonical_identity,
)
from literate_ai.contracts.executable_components.invalidation import (
    ComponentChangeSurface,
)
from literate_ai.contracts.standard_lifecycle import (
    StandardSourceCacheMembershipDocument,
)
from literate_ai.storage import FileSystemCAS

_REPO_ROOT = Path(__file__).resolve().parents[2]


def _host_os_flavor() -> tuple[str, str]:
    system = platform.system().lower()
    if system == "darwin":
        return "os-macos", "macos"
    if system == "windows":
        return "os-windows", "windows"
    if system == "freebsd":
        return "os-freebsd", "freebsd"
    return "os-linux", "linux"


def _fake_coding_cli_selection(root: Path) -> CodingCliSelection:
    root.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        launcher = root / "claude.cmd"
        launcher.write_text("@echo off\r\necho ok\r\n", encoding="utf-8")
    else:
        launcher = root / "claude"
        launcher.write_text("#!/usr/bin/env python3\nprint('ok')\n", encoding="utf-8")
        launcher.chmod(0o755)
    digest = hashlib.sha256(launcher.read_bytes()).hexdigest()
    return CodingCliSelection(
        name="claude",
        executable=str(launcher.resolve()),
        executable_identity=f"sha256:{digest}",
    )


def _write_file(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _build_polyglot_project(root: Path) -> tuple[Path, Path, Path, str]:
    """Create a valid adopting project with JS Component A -> Elixir Component B."""

    from literate_ai.adapters.project_initialization import (
        FilesystemProjectInitializationAdapter,
        discover_installed_initialization_origin,
    )
    from literate_ai.contracts.repository_lineage import RepositoryParentSelection

    os_flavor_dir, os_target = _host_os_flavor()
    FilesystemProjectInitializationAdapter(
        initialization_origin_provider=lambda: discover_installed_initialization_origin(
            source_roots=(_REPO_ROOT,), direct_url={}
        )
    ).initialize(
        root,
        parent_selection=RepositoryParentSelection.root(),
        source_intelligence_provider="none",
        flavor_selectors=(f"+{os_target}",),
        empty=True,
    )
    from literate_ai.projects import discover_project

    project_dir = (
        root / "litai" if (root / "litai" / "literate.project.json").is_file() else root
    )
    discovered = discover_project(project_dir)
    assert discovered is not None
    comp_root = discovered.roots("component")[0]
    comp_root.mkdir(parents=True, exist_ok=True)
    _write_file(
        project_dir / "docs" / "notes.md",
        "# Project Notes\n\nInitial unrelated documentation note.\n",
    )
    # Link docs/notes.md from docs/README.md or SKILL.md for valid project authority.
    for candidate in (project_dir / "docs" / "README.md", project_dir / "SKILL.md"):
        if candidate.is_file():
            text = candidate.read_text(encoding="utf-8")
            rel = "notes.md" if candidate.parent.name == "docs" else "docs/notes.md"
            if "notes.md" not in text:
                _write_file(candidate, text.rstrip() + f"\n\nSee [notes]({rel}).\n")
            break
    # Ensure required Flavors, workflow, routing, and skills are present in the project.
    for flavor in (
        os_flavor_dir,
        "lang-javascript",
        "lang-elixir",
        "build-mix",
    ):
        dest = project_dir / "flavors" / flavor
        if not dest.exists():
            shutil.copytree(_REPO_ROOT / "flavors" / flavor, dest)
    for rel_dir in ("workflows", "routing"):
        dest = project_dir / rel_dir
        if not dest.exists():
            shutil.copytree(_REPO_ROOT / rel_dir, dest)
        else:
            for item in (_REPO_ROOT / rel_dir).iterdir():
                target = dest / item.name
                if not target.exists():
                    if item.is_dir():
                        shutil.copytree(item, target)
                    else:
                        shutil.copy2(item, target)
    for skill in (
        "portable-application-implementation",
        "portable-specification-planning",
        "javascript-ecosystem",
        "javascript-portable-json-application",
        "elixir-portable-application",
        "mix-build-system",
        "repository-layout",
    ):
        dest = project_dir / "skills" / "specification-to-source" / skill
        if not dest.exists():
            shutil.copytree(
                _REPO_ROOT / "skills" / "specification-to-source" / skill,
                dest,
            )

    # Elixir Component B: provides stable capability `demo.elixir-worker`
    elixir_root = comp_root / "elixir-worker"
    _write_file(
        elixir_root / "component.md",
        """---
namespace: demo
version: 1.0.0
display_name: Elixir Worker Service
profiles:
  - application
  - portable
sample: false
provides:
  - name: demo.elixir-worker
    version: 1.0.0
    interface: interfaces/worker-api.json
requires: []
specification_provider: openspec
specification_roots:
  - openspec/spec.md
authoring_inputs:
  - kind: specification-to-source-skill
    uri: skills/specification-to-source/portable-application-implementation/SKILL.md
  - kind: specification-to-source-skill
    uri: skills/specification-to-source/portable-specification-planning/SKILL.md
workflow_definition: workflows/sample-host.md
routing_policy: routing/sample-host.json
flavor_slots:
  - slot_id: language
    axis: implementation.language-ecosystem
    cardinality: exactly-one
    capability_contract: application.portable-json
  - slot_id: os
    axis: platform.os
    cardinality: exactly-one
    capability_contract: application.portable-json
  - slot_id: build-system
    axis: build.system
    cardinality: exactly-one
    capability_contract: application.portable-json
entrypoints:
  - name: run
    kind: portable-application
    path: run
acceptance_contracts: []
source_dependencies: []
---
# Elixir Worker Service

Deterministic background worker written in Elixir/Mix.
""",
    )
    _write_file(
        elixir_root / "openspec" / "spec.md",
        "# Elixir Worker\n\n### Requirement: Stable formatting\n\n"
        "The worker SHALL normalize input strings deterministically.\n\n"
        "#### Scenario: Normalize\n\n- **WHEN** invoked\n"
        "- **THEN** it returns normalized output.\n",
    )
    _write_file(
        elixir_root / "interfaces" / "worker-api.json",
        json.dumps(
            {
                "schema": "urn:literate-ai:schema:v2:public-interface-contract",
                "capability": "demo.elixir-worker",
                "version": "1.0.0",
                "compatibility": "semver-minor",
                "exported_types": ["WorkerRequest", "WorkerReply"],
                "exported_protocols": ["normalize(WorkerRequest) -> WorkerReply"],
                "preconditions": ["input is valid UTF-8 JSON"],
                "postconditions": ["output is canonical JSON"],
                "typed_errors": ["invalid-input"],
                "re_exports": [],
            },
            indent=2,
        )
        + "\n",
    )

    # JavaScript Component A: root app depending on Elixir Component B via
    # generation + build edges, and declaring its own provider_resolution.
    js_root = comp_root / "js-app"
    _write_file(
        js_root / "component.md",
        """---
namespace: demo
version: 1.0.0
display_name: JavaScript App
profiles:
  - application
  - portable
sample: false
provides:
  - name: demo.js-app
    version: 1.0.0
requires:
  - requirement_id: worker-generation
    capability: demo.elixir-worker
    version_range: ">=1.0.0,<2.0.0"
    dependency_kind: generation
  - requirement_id: worker-build
    capability: demo.elixir-worker
    version_range: ">=1.0.0,<2.0.0"
    dependency_kind: build
specification_provider: openspec
specification_roots:
  - openspec/spec.md
authoring_inputs:
  - kind: specification-to-source-skill
    uri: skills/specification-to-source/portable-application-implementation/SKILL.md
  - kind: specification-to-source-skill
    uri: skills/specification-to-source/portable-specification-planning/SKILL.md
workflow_definition: workflows/sample-host.md
routing_policy: routing/sample-host.json
flavor_slots:
  - slot_id: language
    axis: implementation.language-ecosystem
    cardinality: exactly-one
    capability_contract: application.portable-json
  - slot_id: os
    axis: platform.os
    cardinality: exactly-one
    capability_contract: application.portable-json
entrypoints:
  - name: run
    kind: portable-application
    path: run
acceptance_contracts: []
provider_resolutions:
  - resolution_id: js-physics
    preferred_provider: newton
    required_capabilities:
      - rigid-body
    fallback_order:
      - physx
    capability_sets:
      - provider_id: newton
        capabilities:
          - rigid-body
      - provider_id: physx
        capabilities:
          - rigid-body
source_dependencies: []
---
# JavaScript App

Frontend application written in JavaScript.
""",
    )
    _write_file(
        js_root / "openspec" / "spec.md",
        "# JS App\n\n### Requirement: Greeting banner\n\n"
        "The application SHALL render banner version 1.\n\n"
        "#### Scenario: Render banner\n\n- **WHEN** launched\n"
        "- **THEN** it displays banner v1.\n",
    )
    return project_dir, js_root, elixir_root, os_target


def _prepare_graph(
    project_root: Path,
    js_root: Path,
    os_target: str,
    selection: CodingCliSelection,
    workspace_root: Path,
    cache_root: Path,
    cas_root: Path,
):
    from argparse import Namespace

    from literate_ai.cli.component_locks import component_lock_from_args

    selectors = (
        f"+{os_target}",
        "component://demo/js-app::+javascript",
        "component://demo/elixir-worker::+elixir",
        "component://demo/elixir-worker::+mix",
    )
    report, status = component_lock_from_args(
        Namespace(
            component=str(js_root),
            target=f"{os_target}-host",
            flavor=list(selectors),
            flavor_root=[str(project_root / "flavors")],
            check=False,
            diff=False,
        )
    )
    if status != 0:
        raise AssertionError(f"component lock failed: {report}")
    prepared_lock = FilesystemLockedGenerationApplicationAdapter(
        FilesystemLockedGenerationPreparationAdapter()
    ).prepare(
        GenerationPreparationRequest(
            component_root=js_root,
            target_name=f"{os_target}-host",
            flavor_selectors=selectors,
            flavor_roots=(project_root / "flavors",),
        )
    )
    snapshot = prepared_lock.locked_authority_snapshot
    model_selector = LockedComponentModelSelectionAdapter()
    planned = FilesystemStandardProjectPlanningAdapter(
        coding_cli_selector=lambda: selection,
        model_selector=model_selector,
    ).plan(snapshot)
    node_adapter = LockedComponentNodePreparationAdapter(
        model_selector=model_selector,
        coding_cli=selection.name,
    )
    workspace_root.mkdir(parents=True, exist_ok=True)
    node_dirs: dict[str, Path] = {}

    def allocate_workspace(plan):
        from literate_ai.application.component_generation_preparation import (
            ComponentGenerationWorkspaceDescriptor,
        )

        directory = workspace_root / plan.component_revision.digest[:16]
        directory.mkdir(parents=True, exist_ok=True)
        node_dirs[plan.component_revision.uri] = directory
        return ComponentGenerationWorkspaceDescriptor(
            component_revision=plan.component_revision,
            generation_plan_identity=plan.identity,
            generation_key_identity=plan.generation_key.identity,
            locator=str(directory.resolve()),
            allocation_identity=canonical_identity(
                {"workspace": plan.component_revision.uri, "root": str(directory)}
            ),
        )

    budget = GenerationComplexityBudget(
        max_prompt_bytes=2_000_000,
        max_estimated_tokens=500_000,
        max_document_count=64,
        max_direct_interface_bytes=500_000,
        max_dependency_fan_in=16,
        max_model_attempts=3,
        max_wall_time_ms=600_000,
        max_model_tokens=500_000,
        max_cost_microunits=10_000_000,
    )
    prepared_nodes = StandardProjectApplicationService.prepare(
        planned.execution_plan,
        authority=snapshot,
        authority_lock_identity=node_adapter.authority_lock_identity,
        authority_guard=node_adapter.guard,
        node_projector=node_adapter.project,
        workspace_allocator=allocate_workspace,
        framework_envelope=lambda projection: projection.recipe.prompt(
            include_locked_authority_documents=False
        ).encode("utf-8"),
        budget=budget,
    )
    cli_env = {
        "CODING_CLI": selection.name,
        "PATH": str(Path(selection.executable).parent),
    }
    generator = CodingCliSourceGenerator(environment=cli_env)
    adapter = FilesystemStandardSourceGenerationAdapter(
        generator=generator,
        project_root=project_root,
        cache_root=cache_root,
        cas_root=cas_root,
        budget=budget,
        model_selector=model_selector,
    )
    cached_gen = CachedCodingCliSourceGenerator(
        generator,
        cache_root=cache_root,
        project_root=project_root,
    )
    runner = CachedCodingCliSourceGenerationRunner(
        cached_gen,
        cas=FileSystemCAS(cas_root),
        invocation_provider=adapter._invocation_provider(
            snapshot, planned.execution_plan
        ),
    )
    by_coord = {
        node.revision.coordinate.uri: node.revision.identity
        for node in snapshot.authority.lock.nodes
    }
    return snapshot, planned.execution_plan, prepared_nodes, runner, by_coord


def _publish_accepted_entry_for_node(
    store: FileSystemSourceCache,
    cas: FileSystemCAS,
    *,
    lock_identity: ContentIdentity,
    prepared_node,
    cache_key,
    source_bytes: bytes,
) -> StandardAcceptedSourceCacheEntry:
    from literate_ai.adapters.dependencies.cyclonedx import build_cyclonedx_bom
    from literate_ai.adapters.models.coding_cli import generated_source_tree_identity
    from literate_ai.contracts.identity import canonical_json_bytes
    from literate_ai.contracts.sbom import (
        CYCLONEDX_SOURCE_SBOM_PATH,
        CycloneDxLifecycle,
    )

    managed_graph = prepared_node.recipe.managed_sbom_graph
    sbom_bytes, source_sbom_binding = build_cyclonedx_bom(
        lifecycle=CycloneDxLifecycle.SOURCE,
        managed_graph=managed_graph,
    )
    resolved_sbom_bytes, resolved_sbom_binding = build_cyclonedx_bom(
        lifecycle=CycloneDxLifecycle.RESOLVED,
        managed_graph=managed_graph,
        source_bom=sbom_bytes,
        source_managed_graph=managed_graph,
    )
    source_blob = cas.put_bytes(source_bytes)
    sbom_blob = cas.put_bytes(sbom_bytes)
    source_files = tuple(
        sorted(
            (
                CachedSourceFile("source/worker.ex", source_blob),
                CachedSourceFile(CYCLONEDX_SOURCE_SBOM_PATH, sbom_blob),
            ),
            key=lambda item: item.path,
        )
    )
    source_tree_identity = ContentIdentity.parse_uri(
        generated_source_tree_identity(
            {
                "source/worker.ex": source_bytes,
                CYCLONEDX_SOURCE_SBOM_PATH: sbom_bytes,
            }
        )
    )
    resolved_sbom_blob = cas.put_bytes(resolved_sbom_bytes)
    suite_blob = cas.put_bytes(
        canonical_json_bytes({"schema": "literate-ai/test-suite@1", "cases": []})
    )
    build_blob = cas.put_bytes(
        canonical_json_bytes({"schema": "literate-ai/test-build@1", "build": "ok"})
    )
    test_blob = cas.put_bytes(
        canonical_json_bytes({"schema": "literate-ai/test-run@1", "test": "ok"})
    )
    acceptance_blob = cas.put_bytes(
        canonical_json_bytes(
            {"schema": "literate-ai/test-acceptance@1", "acceptance": "ok"}
        )
    )
    candidate = GeneratedSourceCandidate(
        component_revision=prepared_node.plan.component_revision,
        source_generation_request_identity=prepared_node.request.request.identity,
        planned_coding_cli_request_identity=cache_key.request_identity,
        component_generation_plan_identity=prepared_node.plan.identity,
        generation_key_identity=prepared_node.plan.generation_key.identity,
        context_manifest_identity=prepared_node.request.request.context_manifest_identity,
        prompt_identity=prepared_node.request.request.prompt_identity,
        recipe_identity=cache_key.recipe_identity,
        workspace_allocation_identity=prepared_node.workspace.allocation_identity,
        tree_identity=source_tree_identity,
        source_bundle_identity=canonical_identity({"bundle": source_blob.identity}),
        source_manifest_identity=canonical_identity({"manifest": source_blob.identity}),
        source_bom_identity=ContentIdentity.parse_uri(sbom_blob.identity),
        generated_test_suite_identity=ContentIdentity.parse_uri(suite_blob.identity),
    )
    provenance = SourceGenerationProvenance(
        candidate.source_generation_request_identity,
        candidate.planned_coding_cli_request_identity,
        lock_identity,
        prepared_node.plan.component_revision,
        candidate.component_revision,
        candidate.component_generation_plan_identity,
        candidate.generation_key_identity,
        candidate.context_manifest_identity,
        candidate.prompt_identity,
        candidate.recipe_identity,
        candidate.workspace_allocation_identity,
        canonical_identity({"readiness": "ok"}),
        (canonical_identity({"route": "ok"}),),
        (canonical_identity({"output": "ok"}),),
        candidate.identity,
    )
    provenance_blob = cas.put_bytes(canonical_json_bytes(provenance.to_dict()))
    output = SourceGenerationRunOutput(
        candidate,
        candidate.identity,
        provenance,
        provenance.identity,
    )
    resume = SourceGenerationResumeCandidate(
        output,
        output.identity,
        prepared_node.request.request.budget.identity,
        prepared_node.request.request.complexity_decision_identity,
    )
    membership = StandardSourceCacheMembershipDocument(
        candidate.component_revision,
        candidate.generation_key_identity,
        resume,
        ContentIdentity.parse_uri(acceptance_blob.identity),
    )
    sbom_identity = ContentIdentity.parse_uri(sbom_blob.identity)
    resolved_sbom_identity = ContentIdentity.parse_uri(resolved_sbom_blob.identity)
    derivation = AcceptedSourceDerivation(
        cache_key=cache_key,
        component_lock_identity=lock_identity,
        source_tree_identity=source_tree_identity,
        managed_sbom_graph_identity=managed_graph.identity,
        source_sbom_identity=sbom_identity,
        resolved_sbom_identity=resolved_sbom_identity,
        source_sbom_binding=source_sbom_binding,
        resolved_sbom_binding=resolved_sbom_binding,
        generated_test_suite_identity=ContentIdentity.parse_uri(suite_blob.identity),
        build_evidence_identity=ContentIdentity.parse_uri(build_blob.identity),
        test_evidence_identity=ContentIdentity.parse_uri(test_blob.identity),
        acceptance_identity=ContentIdentity.parse_uri(acceptance_blob.identity),
        provenance_identity=provenance.identity,
    )
    entry = StandardAcceptedSourceCacheEntry(
        derivation=derivation,
        managed_sbom_graph=managed_graph,
        source_files=source_files,
        source_sbom=sbom_blob,
        resolved_sbom=resolved_sbom_blob,
        generated_test_suite=suite_blob,
        build_evidence=build_blob,
        test_evidence=test_blob,
        acceptance_evidence=acceptance_blob,
        provenance_evidence=provenance_blob,
        standard_source_membership=membership,
    )
    store.publish(entry, caller_cas=cas)
    return entry


def _publish_admission_entry_for_node(
    store: FileSystemSourceCache,
    cas: FileSystemCAS,
    *,
    lock_identity: ContentIdentity,
    prepared_node,
    cache_key,
    source_bytes: bytes,
) -> StandardSourceAdmissionCacheEntry:
    from literate_ai.adapters.dependencies.cyclonedx import build_cyclonedx_bom
    from literate_ai.adapters.models.coding_cli import generated_source_tree_identity
    from literate_ai.contracts.identity import canonical_json_bytes
    from literate_ai.contracts.sbom import (
        CYCLONEDX_SOURCE_SBOM_PATH,
        CycloneDxLifecycle,
    )

    managed_graph = prepared_node.recipe.managed_sbom_graph
    sbom_bytes, _ = build_cyclonedx_bom(
        lifecycle=CycloneDxLifecycle.SOURCE,
        managed_graph=managed_graph,
    )
    source_blob = cas.put_bytes(source_bytes)
    manifest_blob = cas.put_bytes(
        canonical_json_bytes(
            {
                "schema": "literate-ai/source-manifest@1",
                "files": ["source/worker.ex"],
            }
        )
    )
    sbom_blob = cas.put_bytes(sbom_bytes)
    source_files = tuple(
        sorted(
            (
                CachedSourceFile("source/worker.ex", source_blob),
                CachedSourceFile(CYCLONEDX_SOURCE_SBOM_PATH, sbom_blob),
            ),
            key=lambda item: item.path,
        )
    )
    source_tree_identity = ContentIdentity.parse_uri(
        generated_source_tree_identity(
            {
                "source/worker.ex": source_bytes,
                CYCLONEDX_SOURCE_SBOM_PATH: sbom_bytes,
            }
        )
    )
    suite_blob = cas.put_bytes(
        canonical_json_bytes({"schema": "literate-ai/test-suite@1", "cases": []})
    )
    candidate = GeneratedSourceCandidate(
        component_revision=prepared_node.plan.component_revision,
        source_generation_request_identity=prepared_node.request.request.identity,
        planned_coding_cli_request_identity=cache_key.request_identity,
        component_generation_plan_identity=prepared_node.plan.identity,
        generation_key_identity=prepared_node.plan.generation_key.identity,
        context_manifest_identity=prepared_node.request.request.context_manifest_identity,
        prompt_identity=prepared_node.request.request.prompt_identity,
        recipe_identity=cache_key.recipe_identity,
        workspace_allocation_identity=prepared_node.workspace.allocation_identity,
        tree_identity=source_tree_identity,
        source_bundle_identity=canonical_identity({"bundle": source_blob.identity}),
        source_manifest_identity=ContentIdentity.parse_uri(manifest_blob.identity),
        source_bom_identity=ContentIdentity.parse_uri(sbom_blob.identity),
        generated_test_suite_identity=ContentIdentity.parse_uri(suite_blob.identity),
    )
    provenance = SourceGenerationProvenance(
        candidate.source_generation_request_identity,
        candidate.planned_coding_cli_request_identity,
        lock_identity,
        prepared_node.plan.component_revision,
        candidate.component_revision,
        candidate.component_generation_plan_identity,
        candidate.generation_key_identity,
        candidate.context_manifest_identity,
        candidate.prompt_identity,
        candidate.recipe_identity,
        candidate.workspace_allocation_identity,
        canonical_identity({"readiness": "ok"}),
        (canonical_identity({"route": "ok"}),),
        (canonical_identity({"output": "ok"}),),
        candidate.identity,
    )
    provenance_blob = cas.put_bytes(canonical_json_bytes(provenance.to_dict()))
    output = SourceGenerationRunOutput(
        candidate,
        candidate.identity,
        provenance,
        provenance.identity,
    )
    resume = SourceGenerationResumeCandidate(
        output,
        output.identity,
        prepared_node.request.request.budget.identity,
        prepared_node.request.request.complexity_decision_identity,
    )
    from literate_ai.contracts.standard_source_admission import (
        StandardSourceAdmissionMembership,
        StandardSourceSelectorScope,
        StandardSourceSelectorSet,
        StandardSourceTestResult,
    )

    evidence = StandardSourceAdmissionEvidence(
        component_revision_identity=candidate.component_revision,
        component_lock_identity=lock_identity,
        generation_plan_identity=candidate.component_generation_plan_identity,
        generation_key_identity=candidate.generation_key_identity,
        recipe_identity=candidate.recipe_identity,
        orchestration_request_identity=candidate.source_generation_request_identity,
        planned_coding_cli_request_identity=candidate.planned_coding_cli_request_identity,
        flavor_set_identity=prepared_node.plan.generation_key.flavor_selection_identity,
        skill_closure_identity=canonical_identity({"skills": "test"}),
        source_tree_identity=source_tree_identity,
        source_bundle_identity=candidate.source_bundle_identity,
        source_manifest_identity=candidate.source_manifest_identity,
        source_bom_identity=candidate.source_bom_identity,
        generated_test_suite_identity=candidate.generated_test_suite_identity,
        coding_cli_tool_binding_identity=cache_key.coding_cli_tool_binding_identity,
        coding_cli_transcript_identity=canonical_identity({"transcript": "test"}),
        generation_provenance_identity=provenance.identity,
        test_plan_identity=canonical_identity({"test-plan": "test"}),
        test_results=(
            StandardSourceTestResult(
                oracle_identity=canonical_identity({"oracle": "unit"}),
                result_identity=canonical_identity({"result": "ok"}),
                case_count=1,
                passed_count=1,
                failed_count=0,
                skipped_count=0,
            ),
        ),
        source_selectors=StandardSourceSelectorSet(
            scope=StandardSourceSelectorScope.TARGET_INDEPENDENT,
            selectors=(),
        ),
        framework_distribution_identity=canonical_identity({"dist": "test"}),
        verifier_identity=canonical_identity({"verifier": "test"}),
        admitted_at="2026-12-14T00:00:00Z",
    )
    admission_blob = cas.put_bytes(canonical_json_bytes(evidence.semantic_dict()))
    admission_membership = StandardSourceAdmissionMembership(
        generation=resume,
        evidence=evidence,
    )
    entry = StandardSourceAdmissionCacheEntry(
        cache_key=cache_key,
        membership=admission_membership,
        source_files=source_files,
        source_manifest=manifest_blob,
        source_bom=sbom_blob,
        generated_test_suite=suite_blob,
        provenance_evidence=provenance_blob,
        admission_evidence=admission_blob,
    )
    store.publish(entry, caller_cas=cas)
    return entry


class MultiComponentFlavorIsolationCacheTests(unittest.TestCase):
    def test_js_spec_edit_preserves_elixir_cache_and_skips_elixir_toolchain(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            temp_root = Path(temporary).resolve()
            project_root, js_root, _elixir_root, os_target = _build_polyglot_project(
                temp_root / "workspace"
            )
            selection = _fake_coding_cli_selection(temp_root / "tools")

            # --- Lock v1 ---
            (
                snapshot_v1,
                exec_v1,
                prepared_v1,
                runner_v1,
                coords_v1,
            ) = _prepare_graph(
                project_root,
                js_root,
                os_target,
                selection,
                temp_root / "work-v1",
                temp_root / "gen-cache",
                temp_root / "cas-v1",
            )
            js_rev_v1 = coords_v1["component://demo/js-app"]
            elixir_rev_v1 = coords_v1["component://demo/elixir-worker"]
            elixir_node_v1 = prepared_v1.nodes_by_revision[elixir_rev_v1.uri]
            js_node_v1 = prepared_v1.nodes_by_revision[js_rev_v1.uri]
            elixir_key_v1 = runner_v1.planned_cache_key(elixir_node_v1)

            # Leak 4 check: JS Component A gets its provider_resolutions;
            # Elixir Component B gets NONE of Component A's provider_resolutions!
            self.assertEqual(
                len(js_node_v1.plan.generation_key.provider_resolution_identities),
                1,
            )
            self.assertEqual(
                elixir_node_v1.plan.generation_key.provider_resolution_identities,
                (),
            )

            # Populate accepted-source cache for Elixir Component B under Lock v1.
            accepted_cache_root = temp_root / "accepted-cache"
            cas = FileSystemCAS(temp_root / "caller-cas")
            store = FileSystemSourceCache("local", accepted_cache_root, writable=True)
            published_entry = _publish_accepted_entry_for_node(
                store,
                cas,
                lock_identity=snapshot_v1.authority.lock.identity,
                prepared_node=elixir_node_v1,
                cache_key=elixir_key_v1,
                source_bytes=b"defmodule Worker do\n  def run(x), do: x\nend\n",
            )

            # --- Edit ONLY JS Component A's private specification ---
            _write_file(
                js_root / "openspec" / "spec.md",
                "# JS App\n\n### Requirement: Greeting banner\n\n"
                "The application SHALL render banner version 2.\n\n"
                "#### Scenario: Render banner\n\n- **WHEN** launched\n"
                "- **THEN** it displays banner v2.\n",
            )

            # --- Lock v2 ---
            (
                snapshot_v2,
                exec_v2,
                prepared_v2,
                runner_v2,
                coords_v2,
            ) = _prepare_graph(
                project_root,
                js_root,
                os_target,
                selection,
                temp_root / "work-v2",
                temp_root / "gen-cache",
                temp_root / "cas-v2",
            )
            js_rev_v2 = coords_v2["component://demo/js-app"]
            elixir_rev_v2 = coords_v2["component://demo/elixir-worker"]
            elixir_node_v2 = prepared_v2.nodes_by_revision[elixir_rev_v2.uri]
            elixir_key_v2 = runner_v2.planned_cache_key(elixir_node_v2)

            # Whole-graph lock changed, JS revision changed, Elixir revision unchanged.
            self.assertNotEqual(
                snapshot_v1.authority.lock.identity,
                snapshot_v2.authority.lock.identity,
            )
            self.assertNotEqual(js_rev_v1, js_rev_v2)
            self.assertEqual(elixir_rev_v1, elixir_rev_v2)

            # Leak 1 & 4 assertions: Elixir B's generation key, node_recipe_identity,
            # and accepted_source_lookup are BYTE-IDENTICAL, while audit lock custody
            # honestly reflects lock v2!
            self.assertEqual(
                elixir_node_v1.plan.generation_key,
                elixir_node_v2.plan.generation_key,
            )
            self.assertEqual(
                elixir_node_v1.recipe.node_recipe_identity,
                elixir_node_v2.recipe.node_recipe_identity,
            )
            self.assertEqual(
                elixir_node_v2.recipe.component_lock_identity,
                snapshot_v2.authority.lock.identity,
            )
            self.assertNotEqual(
                elixir_node_v1.recipe.identity,
                elixir_node_v2.recipe.identity,
            )
            self.assertEqual(
                elixir_key_v1.accepted_source_lookup,
                elixir_key_v2.accepted_source_lookup,
            )
            self.assertEqual(
                elixir_key_v1.accepted_source_lookup_identity,
                elixir_key_v2.accepted_source_lookup_identity,
            )

            # Leak 3 assertion: compute_invalidation_decision puts ONLY JS Component A
            # in regenerate/rebuild/retest and EXCLUDES Elixir Component B!
            invalidation = compute_invalidation_decision(
                snapshot_v1.authority.lock,
                snapshot_v2.authority.lock,
                force_regeneration=False,
            )
            self.assertEqual(invalidation.changed_component, js_rev_v2)
            self.assertEqual(
                invalidation.surface, ComponentChangeSurface.LOCAL_AUTHORITY
            )
            self.assertEqual(invalidation.regenerate, (js_rev_v2,))
            self.assertEqual(invalidation.rebuild, (js_rev_v2,))
            self.assertEqual(invalidation.retest, (js_rev_v2,))
            self.assertNotIn(elixir_rev_v2, invalidation.regenerate)
            self.assertNotIn(elixir_rev_v2, invalidation.rebuild)
            self.assertNotIn(elixir_rev_v2, invalidation.retest)

            # Also verify build_invalidation_table produces valid ADR 0005 table.
            table = build_invalidation_table(snapshot_v2.authority.lock)
            self.assertEqual(
                table.component_graph_identity,
                snapshot_v2.authority.lock.identity,
            )

            # Leak 2 assertion: cross-lock source cache restore succeeds for Elixir B
            # without source-cache.component-lock-mismatch!
            config = SourceCacheConfiguration(
                mode=SourceCacheMode.READ_ONLY,
                targets=(
                    SourceCacheTarget(
                        target_id="local",
                        root_kind=SourceCacheRootKind.OPERATOR_BOUND,
                        root_reference="local-cache",
                    ),
                ),
                write_target_id=None,
                require_unique=True,
            )
            readonly_store = FileSystemSourceCache(
                "local", accepted_cache_root, writable=False
            )
            resolver = SourceCacheResolver(config, {"local": readonly_store})
            materializer = SourceCacheMaterializer(protected_paths=(project_root,))
            registered_trees: list[Path] = []

            class _TreeRegistry:
                def register(self, candidate, root, **_kwargs):
                    registered_trees.append(root)

            restorer = FilesystemStandardSourceRestorer(
                resolver=resolver,
                materializer=materializer,
                cache_key=runner_v2.planned_cache_key,
                source_trees=_TreeRegistry(),
            )
            # Clear empty workspace before materialization.
            restore_dest = Path(elixir_node_v2.workspace.locator)
            if restore_dest.exists():
                shutil.rmtree(restore_dest)
            membership = restorer.restore_prepared(exec_v2, elixir_node_v2)
            self.assertIsNotNone(membership)
            self.assertEqual(membership.component_revision, elixir_rev_v2)
            self.assertEqual(
                membership.generation_key_identity,
                elixir_node_v2.plan.generation_key.identity,
            )
            rebound = rebind_standard_source_cache_generation(
                exec_v2, elixir_node_v2, membership
            )
            self.assertEqual(rebound.output.candidate.component_revision, elixir_rev_v2)
            self.assertEqual(len(registered_trees), 1)
            self.assertTrue((restore_dest / "source" / "worker.ex").is_file())

            # Strict enforcement preserved for explicit --source-cache-entry:
            strict_restorer = FilesystemStandardSourceRestorer(
                resolver=resolver,
                materializer=materializer,
                cache_key=runner_v2.planned_cache_key,
                source_trees=_TreeRegistry(),
                entry_selections=(
                    (
                        elixir_key_v2.accepted_source_lookup_identity,
                        published_entry.identity,
                    ),
                ),
            )
            with self.assertRaises(SourceCacheError) as explicit_mismatch:
                strict_restorer.restore_prepared(exec_v2, elixir_node_v2)
            self.assertEqual(
                explicit_mismatch.exception.code,
                "source-cache.component-lock-mismatch",
            )

            # Strict enforcement preserved for StandardSourceAdmissionCacheEntry:
            admission_cache_root = temp_root / "admission-cache"
            admission_store = FileSystemSourceCache(
                "admission", admission_cache_root, writable=True
            )
            old_admission = _publish_admission_entry_for_node(
                admission_store,
                cas,
                lock_identity=snapshot_v1.authority.lock.identity,
                prepared_node=elixir_node_v1,
                cache_key=elixir_key_v1,
                source_bytes=b"defmodule Worker do\n  def run(x), do: x\nend\n",
            )
            with self.assertRaises(SourceCacheError) as admission_mismatch:
                admission_store.candidates(
                    elixir_key_v2,
                    component_lock_identity=snapshot_v2.authority.lock.identity,
                    require_exact_lock=False,
                )
            self.assertEqual(
                admission_mismatch.exception.code,
                "source-cache.component-lock-mismatch",
            )

            # A stale admission must not mask a valid exact-lock sibling in
            # the same lookup bucket, including for explicit entry selection.
            current_lock_identity = snapshot_v2.authority.lock.identity
            current_admission = _publish_admission_entry_for_node(
                admission_store,
                cas,
                lock_identity=current_lock_identity,
                prepared_node=elixir_node_v2,
                cache_key=elixir_key_v2,
                source_bytes=b"defmodule Worker do\n  def run(x), do: x\nend\n",
            )
            admission_resolver = SourceCacheResolver(
                config,
                {
                    "local": FileSystemSourceCache(
                        "local", admission_cache_root, writable=False
                    )
                },
            )
            for selected in (None, current_admission.identity):
                with self.subTest(selected=selected):
                    admitted = admission_resolver.resolve(
                        elixir_key_v2,
                        component_lock_identity=current_lock_identity,
                        require_exact_lock=False,
                        entry_identity=selected,
                    )
                    self.assertEqual(
                        tuple(candidate.identity for candidate in admitted),
                        (current_admission.identity,),
                    )
            with self.assertRaises(SourceCacheError) as stale_admission:
                admission_resolver.resolve(
                    elixir_key_v2,
                    component_lock_identity=current_lock_identity,
                    require_exact_lock=False,
                    entry_identity=old_admission.identity,
                )
            self.assertEqual(
                stale_admission.exception.code, "source-cache.component-lock-mismatch"
            )

            # --- Toolchain closure isolation ---
            # Impacted JS-only rebuild step MUST NEVER discover, require, or invoke
            # elixir / mix / hex!
            discovered_tools: list[str] = []

            class _FakeTool:
                def __init__(self, name: str) -> None:
                    if os.name == "nt":
                        stub = temp_root / "tools" / f"fake-{name}.cmd"
                        stub.write_text(
                            f"@echo off\r\necho {name}\r\n", encoding="utf-8"
                        )
                    else:
                        stub = temp_root / "tools" / f"fake-{name}"
                        stub.write_text(f"#!/bin/sh\necho {name}\n", encoding="utf-8")
                        stub.chmod(0o755)
                    self.name = name
                    self.executable = str(stub.resolve())
                    self.executable_identity = (
                        f"sha256:{hashlib.sha256(stub.read_bytes()).hexdigest()}"
                    )
                    self.version = "20.0.0"
                    self.command = (self.executable,)
                    self.identity = canonical_identity(
                        {
                            "fake-tool": name,
                            "version": self.version,
                            "executable_identity": self.executable_identity,
                        }
                    ).uri

                def require_unchanged(self) -> None:
                    return None

            def _spy_discover(name, _constraint, _env):
                discovered_tools.append(name)
                if name in {"elixir", "mix", "hex"}:
                    raise AssertionError(
                        "Forbidden Elixir toolchain discovery during JS-only "
                        f"rebuild: {name}"
                    )
                return _FakeTool(name)

            from literate_ai.adapters.dependencies import HostDependencyObservation

            env_without_hex = {
                k: v for k, v in os.environ.items() if k != "LITAI_HEX_EBIN"
            }
            closure = project_locked_standard_toolchain_closure(
                snapshot_v2,
                exec_v2,
                environment=env_without_hex,
                host_platform=os_target,
                toolchain_discoverer=_spy_discover,
                dependency_observer=lambda _cmds: HostDependencyObservation(
                    (
                        {
                            "bom-ref": "pkg:generic/node@20.0.0",
                            "name": "node",
                            "type": "application",
                            "version": "20.0.0",
                        },
                    ),
                    (),
                ),
                observer_identity=canonical_identity({"observer": "js-only-test"}),
                active_revisions=frozenset(item.uri for item in invalidation.retest),
            )
            self.assertIn("node", discovered_tools)
            self.assertNotIn("elixir", discovered_tools)
            self.assertNotIn("mix", discovered_tools)
            self.assertNotIn("hex", discovered_tools)
            self.assertEqual(
                tuple(c.component_revision for c in closure.contracts),
                (js_rev_v2,),
            )

            # --- Leak 5: Component-scoped authority ignores unrelated doc edits ---
            scoped_before = component_scoped_project_authority_identity(project_root)
            full_before = validated_project_authority_identity(
                project_root, synchronize_source_intelligence=False
            )
            _write_file(
                project_root / "docs" / "notes.md",
                "# Project Notes\n\nEdited unrelated doc note.\n",
            )
            scoped_after = component_scoped_project_authority_identity(project_root)
            full_after = validated_project_authority_identity(
                project_root, synchronize_source_intelligence=False
            )
            self.assertEqual(scoped_before, scoped_after)
            self.assertNotEqual(full_before, full_after)

    def test_standard_lifecycle_invalidation_reuse_fails_closed_without_evidence(
        self,
    ) -> None:
        from tests.support.fixtures_test_standard_project_lifecycle import (
            LifecyclePorts,
            StandardProjectLifecycleTests,
            _service,
        )

        harness = StandardProjectLifecycleTests(
            "test_second_unchanged_run_reuses_every_accepted_node"
        )
        harness.setUp()
        try:
            baseline = harness._accepted_baseline()
            revs_by_name = {
                name: next(
                    item.component_revision
                    for item in harness.execution.generation_plans
                    if item.component_revision.uri == uri
                )
                for uri, name in harness.names.items()
            }
            # Scoped invalidation: ONLY `pricing` + `invoice-cli` in rebuild/retest;
            # `money` and `reporting` are excluded!
            from literate_ai.contracts import ComponentInvalidationDecision

            scoped_invalidation = ComponentInvalidationDecision(
                "pricing-only",
                revs_by_name["pricing"],
                ComponentChangeSurface.LOCAL_AUTHORITY,
                (revs_by_name["pricing"],),
                tuple(
                    sorted(
                        (revs_by_name["pricing"], revs_by_name["invoice-cli"]),
                        key=lambda x: x.uri,
                    )
                ),
                tuple(
                    sorted(
                        (revs_by_name["pricing"], revs_by_name["invoice-cli"]),
                        key=lambda x: x.uri,
                    )
                ),
            )
            # Case 1: Verified baseline evidence present for ALL nodes ->
            # `money` & `reporting` are REUSED (not rebuilt), while `pricing`
            # and `invoice-cli` MUST rebuild & retest even though baseline had them!
            ports_with_evidence = LifecyclePorts(harness.execution, harness.names)
            result = _service(ports_with_evidence).execute(
                harness.execution,
                component_lock=harness.lock,
                invalidation=scoped_invalidation,
                prepared_nodes=harness.nodes,
                resume_candidates=baseline,
                max_parallelism=2,
            )
            self.assertTrue(result.successful)
            built = sorted(
                name for stage, name in ports_with_evidence.events if stage == "build"
            )
            self.assertEqual(built, ["invoice-cli", "pricing"])
            self.assertNotIn("money", built)
            self.assertNotIn("reporting", built)

            # Case 2: Fail-closed when `reporting` has NO verified evidence even
            # though it is excluded from invalidation.rebuild/retest -> builds normally!
            partial_baseline = {
                uri: cand
                for uri, cand in baseline.items()
                if harness.names[uri] != "reporting"
            }
            ports_missing_evidence = LifecyclePorts(harness.execution, harness.names)
            result_fail_closed = _service(ports_missing_evidence).execute(
                harness.execution,
                component_lock=harness.lock,
                invalidation=scoped_invalidation,
                prepared_nodes=harness.nodes,
                resume_candidates=partial_baseline,
                max_parallelism=2,
            )
            self.assertTrue(result_fail_closed.successful)
            built_fail_closed = sorted(
                name
                for stage, name in ports_missing_evidence.events
                if stage == "build"
            )
            self.assertIn("reporting", built_fail_closed)
            self.assertNotIn("money", built_fail_closed)
        finally:
            harness.tearDown()


if __name__ == "__main__":
    unittest.main()
