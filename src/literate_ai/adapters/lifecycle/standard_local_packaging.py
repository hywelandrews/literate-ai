"""Project artifact assembly, root package planning, creation, and custody."""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
from collections.abc import Mapping
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from literate_ai._lazy import load_symbol
from literate_ai.adapters.lifecycle.standard_python import (
    StandardPythonDependencyObserver,
)
from literate_ai.adapters.packaging import DirectoryPackageAdapter
from literate_ai.application.artifact_graph import create_package_plan
from literate_ai.application.standard_project_lifecycle import (
    StandardNodeLifecycleResult,
    StandardProjectBuildPlan,
)
from literate_ai.contracts.blobs import BlobRef
from literate_ai.contracts.component_locking import ComponentLock
from literate_ai.contracts.executable_components import (
    ArtifactBuildGraph,
    ArtifactExport,
    ComponentExecutionPlan,
    ExactLinkPlan,
    PackageEntrypoint,
    PackageFileKind,
    PackageInput,
    PackageKind,
    PackagePlan,
    PackageResult,
    RuntimeRequirement,
    RuntimeRequirementKind,
)
from literate_ai.contracts.identity import ContentIdentity, canonical_identity

from .standard_local_types import (
    LocalProjectPackageCustody,
    LocalStandardLifecycleError,
    _call_local_tree_identity,
    _call_path_is_link_or_reparse,
    _directory_export_bytes,
)

if TYPE_CHECKING:
    pass


class _StandardLocalPackagingMixin:
    """Project artifact assembly, root package planning, creation, and custody."""

    def _project_export_destinations(self, closure, root_export, grouped_roots):
        """Default package coordinates; specialized native layouts stay explicit."""
        return {
            item.identity.uri: (
                f"root/{item.export_id}"
                if item.identity in grouped_roots
                else (
                    f"components/{item.component_revision.digest[:16]}/{item.export_id}"
                )
            )
            for item in closure
        }

    def assemble_project_artifacts(
        self,
        component_lock: ComponentLock,
        execution_plan: ComponentExecutionPlan,
        project_build_plan: StandardProjectBuildPlan,
        results: tuple[StandardNodeLifecycleResult, ...],
    ) -> tuple[ArtifactBuildGraph, ExactLinkPlan]:
        """Assemble one exact multi-Component graph from accepted local exports."""

        from literate_ai.application.release_artifacts import (
            ReleaseArtifactAssemblyError,
            assemble_standard_project_artifacts,
        )

        if not isinstance(component_lock, ComponentLock):
            raise TypeError("component_lock must be a ComponentLock")
        try:
            return assemble_standard_project_artifacts(
                component_lock,
                execution_plan,
                project_build_plan,
                results,
                primary_export_id=self._contract(
                    component_lock.root_revision
                ).artifact_export.export_id,
            )
        except ReleaseArtifactAssemblyError as exc:
            raise LocalStandardLifecycleError(str(exc)) from exc

    def _root_package_entrypoint(
        self, component_lock: ComponentLock
    ) -> tuple[str, str]:
        """Return the (name, kind) of the root Component's single packaged entrypoint.

        ACCEPTANCE-SERVICE-001 (#213): the package plan must reflect the
        Component's real declared entrypoint kind so independent acceptance
        routes a persistent-service to its service oracle instead of silently
        taking the exempt path. A Component with no declared entrypoint (a
        synthetic single-shot / library shape) keeps the historical
        "application" kind.
        """

        node = next(
            (
                item
                for item in component_lock.nodes
                if item.revision.identity == component_lock.root_revision
            ),
            None,
        )
        if node is None:
            return "application", "application"
        entrypoints = tuple(node.revision.definition.entrypoints)
        if len(entrypoints) != 1:
            # Zero entrypoints (library/synthetic) or an unexpected multi-entry
            # shape: preserve the historical application kind. Multi-entrypoint
            # Components are governed separately (MULTI-ENTRYPOINT-001 / #33).
            return "application", "application"
        entrypoint = entrypoints[0]
        return entrypoint.name, entrypoint.kind

    def _root_package_entrypoints(
        self,
        component_lock: ComponentLock,
        exports: Mapping[str, ArtifactExport],
        destinations: Mapping[str, str],
    ) -> tuple[PackageEntrypoint, ...]:
        root_contract = self._contract(component_lock.root_revision)
        if root_contract.is_library:
            return ()
        if not root_contract.is_multi_entrypoint:
            name, kind = self._root_package_entrypoint(component_lock)
            root_export = exports[root_contract.artifact_export.export_id]
            return (
                PackageEntrypoint(
                    name,
                    kind,
                    destinations[root_export.identity.uri],
                    root_export.identity,
                ),
            )
        node = next(
            item
            for item in component_lock.nodes
            if item.revision.identity == component_lock.root_revision
        )
        authored_by_unit = {
            item.resolved_deployment_unit: item
            for item in node.revision.definition.entrypoints
        }
        projected_by_unit = {
            item.deployment_unit: item
            for item in root_contract.entrypoint_command_contracts()
        }
        if set(authored_by_unit) != set(projected_by_unit):
            raise LocalStandardLifecycleError(
                "packaged entrypoints differ from locked Component authority"
            )
        packaged: list[PackageEntrypoint] = []
        for unit, entrypoint in authored_by_unit.items():
            projected = projected_by_unit[unit]
            export = exports[projected.artifact_export.export_id]
            packaged.append(
                PackageEntrypoint(
                    entrypoint.name,
                    entrypoint.kind,
                    destinations[export.identity.uri],
                    export.identity,
                    deployment_unit=unit,
                )
            )
        return tuple(sorted(packaged, key=lambda item: item.name))

    def create_project_package(
        self,
        component_lock: ComponentLock,
        execution_plan: ComponentExecutionPlan,
        project_build_plan: StandardProjectBuildPlan,
        artifact_graph: ArtifactBuildGraph,
        link_plan: ExactLinkPlan,
    ) -> tuple[PackagePlan, PackageResult]:
        """Create a verified directory package and immutable local package custody."""

        del execution_plan, project_build_plan
        exports = {
            item.identity.uri: item
            for manifest in artifact_graph.manifests
            for item in manifest.exports
        }
        if link_plan not in artifact_graph.link_plans:
            raise LocalStandardLifecycleError(
                "package link plan is absent from the artifact graph"
            )
        closure = tuple(
            exports[item.uri] for item in link_plan.ordered_artifact_identities
        )
        root_export = exports[link_plan.root_artifact_identity.uri]
        grouped_roots = set(link_plan.resolved_root_artifact_identities)
        destinations = self._project_export_destinations(
            closure, root_export, grouped_roots
        )
        root_contract = self._contract(component_lock.root_revision)
        root_plan = self._plans_by_revision.get(component_lock.root_revision.uri)
        if root_plan is None:
            raise LocalStandardLifecycleError("root build plan has no local custody")
        # ACCEPTANCE-SERVICE-001 (#213): carry the Component's REAL declared
        # entrypoint kind into the package plan instead of hard-coding
        # "application". A persistent-service Component must package with
        # kind="persistent-service" so independent acceptance routes to its
        # service oracle rather than the exempt/portable-CLI path.
        exports_by_id = {item.export_id: item for item in closure}
        NativeSdkPackageResources = load_symbol(
            "literate_ai.adapters.native_sdk_package", "NativeSdkPackageResources"
        )

        sdk_resources = (
            None
            if self._native_sdk_inputs is None
            else NativeSdkPackageResources(
                self._native_sdk_inputs,
                component_lock_identity=component_lock.identity,
                root_revision=component_lock.root_revision,
                target_identity=root_export.target_identity,
                consumer_revisions=tuple(
                    sorted(
                        {item.component_revision for item in closure},
                        key=lambda v: v.uri,
                    )
                ),
            )
        )
        sdk_scope = None
        if sdk_resources is not None and any(
            b.build.selection.component_revision != component_lock.root_revision
            for b in sdk_resources.bindings
        ):
            from literate_ai.adapters.native_sdk_package_scope import (
                NativeSdkPackageExecutionScope,
            )

            owners = sorted(
                {item.component_revision for item in closure}, key=lambda v: v.uri
            )
            if any(owner.uri not in self._plans_by_revision for owner in owners):
                raise LocalStandardLifecycleError(
                    "packaged SDK owner lacks its exact Component build plan"
                )
            sdk_scope = NativeSdkPackageExecutionScope(
                component_lock,
                artifact_graph,
                link_plan,
                tuple(self._plans_by_revision[owner.uri] for owner in owners),
                tuple(self._contract(owner) for owner in owners),
            )
            sdk_scope.select_bindings(
                sdk_resources.bindings, component_lock.root_revision
            )
        python_resources: list[PackageInput] = []
        python_resource_blobs: dict[BlobRef, bytes] = {}
        python_observer: StandardPythonDependencyObserver | None = None
        python_artifact_tree: ContentIdentity | None = None
        if component_lock.root_revision.uri in self.python_targets:
            source_artifact_root = self.artifact_path(root_export).parent
            source_key = str(source_artifact_root.resolve(strict=True))
            python_observer = self._python_observers.get(source_key)
            python_artifact_tree = self._python_execution_trees.get(source_key)
            if python_observer is None or python_artifact_tree is None:
                raise LocalStandardLifecycleError(
                    "Python package requires sealed dependency and artifact custody"
                )
            python_observer()
            if _call_local_tree_identity(source_artifact_root) != python_artifact_tree:
                raise LocalStandardLifecycleError(
                    "Python package source differs from its sealed artifact"
                )
            export_roots = tuple(
                self.artifact_path(item).resolve(strict=True)
                for item in closure
                if self.artifact_path(item).parent.resolve(strict=True)
                == source_artifact_root.resolve(strict=True)
            )
            package_prefix = PurePosixPath(
                destinations[root_export.identity.uri]
            ).parent
            for path in sorted(source_artifact_root.rglob("*")):
                if _call_path_is_link_or_reparse(path):
                    raise LocalStandardLifecycleError(
                        "Python package resource cannot be a symbolic link"
                    )
                if path.is_dir():
                    continue
                resolved = path.resolve(strict=True)
                if any(
                    resolved == export_root or export_root in resolved.parents
                    for export_root in export_roots
                ):
                    continue
                if not path.is_file():
                    raise LocalStandardLifecycleError(
                        "Python package resource must be a regular file"
                    )
                content = path.read_bytes()
                reference = BlobRef(hashlib.sha256(content).hexdigest(), len(content))
                relative = path.relative_to(source_artifact_root).as_posix()
                item = PackageInput(
                    (package_prefix / PurePosixPath(relative)).as_posix(),
                    "python-runtime-resource",
                    PackageFileKind.RESOURCE,
                    python_observer.expected_identity,
                    root_export.target_identity,
                    reference,
                    os.name != "nt" and bool(path.stat().st_mode & 0o111),
                )
                python_resources.append(item)
                python_resource_blobs[reference] = content
            if _call_local_tree_identity(source_artifact_root) != python_artifact_tree:
                raise LocalStandardLifecycleError(
                    "Python package source changed during resource capture"
                )
        plan = create_package_plan(
            artifact_graph,
            root_component_revision=component_lock.root_revision,
            component_lock_identity=component_lock.identity,
            target_identity=root_export.target_identity,
            root_artifact_identity=root_export.identity,
            package_kind=(
                PackageKind.DIRECTORY
                if root_contract.is_library
                else PackageKind.RUNTIME_BUNDLE
            ),
            packager_identity=canonical_identity(
                {"packager": "local-directory-package@1"}
            ),
            destinations=destinations,
            resource_inputs=(
                *python_resources,
                *(() if sdk_resources is None else sdk_resources.inputs),
            ),
            entrypoints=self._root_package_entrypoints(
                component_lock, exports_by_id, destinations
            ),
            runtime_requirements=(
                ()
                if root_contract.is_library
                else (
                    RuntimeRequirement(
                        "root-language-runtime",
                        RuntimeRequirementKind.INTERPRETER,
                        "locked root language runtime",
                        root_contract.language_runtime_identity,
                        False,
                    ),
                )
            )
            + (() if sdk_resources is None else sdk_resources.runtime_requirements),
            native_library_root=(
                destinations[root_export.identity.uri]
                if root_contract.native_layout is not None
                else None
            ),
            native_library_layout=root_contract.native_layout,
        )

        def read_package_blob(reference: BlobRef) -> bytes:
            if reference in python_resource_blobs:
                return python_resource_blobs[reference]
            if sdk_resources is not None and sdk_resources.owns_blob(reference):
                return sdk_resources.read_blob(reference)
            return self.read_artifact_blob(reference)

        result = (
            DirectoryPackageAdapter().package(plan, read_blob=read_package_blob)
            if self.project_packager is None
            else self.project_packager.package_local_inputs(
                artifact_graph, plan, read_blob=read_package_blob
            )
        )
        from literate_ai.application.packaging import verify_package_result

        verify_package_result(plan, result, read_blob=read_package_blob)
        package_parent = self.object_root / "project-packages"
        package_parent.mkdir(parents=True, exist_ok=True)
        staging = Path(
            tempfile.mkdtemp(prefix=f"{plan.identity.digest[:16]}-", dir=package_parent)
        )
        artifact_paths: dict[str, Path] = {}
        try:
            for export in closure:
                self.read_artifact_blob(export.blob)
                source = self.artifact_path(export)
                destination = staging.joinpath(
                    *Path(destinations[export.identity.uri]).parts
                )
                destination.parent.mkdir(parents=True, exist_ok=True)
                if source.is_symlink():
                    raise LocalStandardLifecycleError(
                        "package input cannot be a symbolic link"
                    )
                if source.is_dir():
                    shutil.copytree(source, destination)
                    copied = _directory_export_bytes(destination)
                elif source.is_file():
                    shutil.copy2(source, destination)
                    copied = destination.read_bytes()
                else:
                    raise LocalStandardLifecycleError(
                        "package input must be a regular file or directory"
                    )
                if (
                    len(copied) != export.blob.size
                    or hashlib.sha256(copied).hexdigest() != export.blob.digest
                ):
                    raise LocalStandardLifecycleError(
                        "materialized package input differs from immutable artifact"
                    )
                artifact_paths[export.identity.uri] = destination
            for item in python_resources:
                destination = staging.joinpath(*PurePosixPath(item.path).parts)
                destination.parent.mkdir(parents=True, exist_ok=True)
                if _call_path_is_link_or_reparse(destination.parent):
                    raise LocalStandardLifecycleError(
                        "Python package resource parent is unsafe"
                    )
                with destination.open("xb") as stream:
                    stream.write(python_resource_blobs[item.blob])
                destination.chmod(0o755 if item.executable else 0o644)
            if sdk_resources is not None:
                sdk_resources.materialize(staging)
            if python_observer is not None:
                staged_python_root = artifact_paths[root_export.identity.uri].parent
                if (
                    _call_local_tree_identity(staged_python_root)
                    != python_artifact_tree
                ):
                    raise LocalStandardLifecycleError(
                        "Packaged Python artifact differs from sealed build custody"
                    )
                StandardPythonDependencyObserver(
                    staged_python_root,
                    python_observer.expected_identity,
                    python_observer.binding,
                    python_observer.source,
                    python_observer.toolchain,
                )()
            staged_identity = _call_local_tree_identity(staging)
            destination_root = package_parent / plan.identity.digest
            if destination_root.exists():
                if (
                    destination_root.is_symlink()
                    or not destination_root.is_dir()
                    or _call_local_tree_identity(destination_root) != staged_identity
                ):
                    raise LocalStandardLifecycleError(
                        "existing package custody differs from its exact plan"
                    )
                shutil.rmtree(staging)
            else:
                staging.rename(destination_root)
            final_paths = {
                uri: destination_root / path.relative_to(staging)
                for uri, path in artifact_paths.items()
            }
        except Exception:
            if staging.exists():
                shutil.rmtree(staging)
            raise
        source_custody = self.source_trees.evidence(
            root_plan.request.source_tree_identity
        )
        custody = LocalProjectPackageCustody(
            plan,
            result,
            destination_root,
            final_paths,
            root_plan,
            source_custody.generated_test_suite,
            _call_local_tree_identity(destination_root),
            sdk_resources,
            sdk_scope,
            (
                None
                if python_observer is None
                else StandardPythonDependencyObserver(
                    final_paths[root_export.identity.uri].parent,
                    python_observer.expected_identity,
                    python_observer.binding,
                    python_observer.source,
                    python_observer.toolchain,
                )
            ),
            python_artifact_tree,
        )
        self._project_packages[result.identity.uri] = custody
        return plan, result

    def project_package_custody(
        self, plan: PackagePlan, result: PackageResult
    ) -> LocalProjectPackageCustody:
        try:
            custody = self._project_packages[result.identity.uri]
        except KeyError as exc:
            raise LocalStandardLifecycleError(
                "project package has no local immutable custody"
            ) from exc
        if (
            custody.package_plan != plan
            or custody.package_result != result
            or _call_local_tree_identity(custody.root) != custody.tree_identity
        ):
            raise LocalStandardLifecycleError("project package custody changed")
        return custody
