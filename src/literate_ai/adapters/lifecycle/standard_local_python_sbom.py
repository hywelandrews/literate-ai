"""Resolved SBOM generation and Python wheel target builds and library imports."""

from __future__ import annotations

import json
import os
import shutil
import stat
import tempfile
import time
from collections.abc import Mapping, Sequence
from contextlib import ExitStack
from pathlib import Path
from typing import TYPE_CHECKING

from literate_ai._lazy import load_symbol
from literate_ai.adapters.builders.python import discover_python_toolchain
from literate_ai.adapters.dependencies import (
    CycloneDxLifecycleResolver,
    HostDependencyObservation,
)

if TYPE_CHECKING:
    from literate_ai.adapters.dependencies.mix_resolution import MixDependencyObserver
from literate_ai.adapters.dependencies.python_install import (
    PIP_INSTALLER,
    install_python_wheels,
)
from literate_ai.adapters.dependencies.python_source import (
    prepare_python_source_authority,
)
from literate_ai.adapters.dependencies.python_target import observe_python_wheel_target
from literate_ai.adapters.lifecycle.standard_python import (
    StandardPythonBuildBinding,
    StandardPythonDependencyObserver,
    StandardPythonTarget,
    retain_standard_python_dependencies,
)
from literate_ai.adapters.lifecycle.standard_python import (
    _read_manifest as _read_python_manifest,
)
from literate_ai.application.standard_project_lifecycle import (
    StandardComponentBuildPlan,
)
from literate_ai.contracts import CYCLONEDX_SOURCE_SBOM_PATH, CycloneDxBomBinding
from literate_ai.contracts.executable_components import (
    BuildPrivilege,
    BuildSubActionKind,
    ComponentCommandPhase,
)
from literate_ai.contracts.identity import ContentIdentity, canonical_identity
from literate_ai.ports import BuildDependencyObservation

from .standard_local_types import (
    _RESOLVED_SBOM,
    LocalStandardLifecycleError,
    _call_local_generated_source_tree_identity,
    _call_local_tree_identity,
    _call_path_is_link_or_reparse,
    _RecordedHostDependencyObserver,
    _require_generated_export,
)


class _StandardLocalPythonSbomMixin:
    """Resolved SBOM generation and Python wheel target builds and library imports."""

    def _write_resolved_sbom(
        self,
        plan: StandardComponentBuildPlan,
        artifact_root: Path,
        *,
        managed_component_properties: (
            Mapping[str, Sequence[tuple[str, str]]] | None
        ) = None,
    ) -> CycloneDxBomBinding:
        if plan.component_revision.uri in self.python_targets:
            observer = self._python_observers[str(artifact_root.resolve())]
            return self._resolve_and_write_sbom(
                plan,
                artifact_root,
                python_observer=observer,
                managed_component_properties=managed_component_properties,
            )
        if plan.component_revision.uri not in self.npm_targets:
            return self._resolve_and_write_sbom(
                plan,
                artifact_root,
                managed_component_properties=managed_component_properties,
            )
        evidence = self._validated_npm_evidence(plan, artifact_root)
        manifest_digest = evidence["evidence_manifest_digest"]
        assert isinstance(manifest_digest, str)
        additional = {
            key: value
            for key, value in evidence.items()
            if key != "evidence_manifest_digest"
        }
        additional["npm_lifecycle_profile"] = True
        return self._resolve_and_write_sbom(
            plan,
            artifact_root,
            artifact_digest=manifest_digest,
            additional_build_evidence=additional,
            managed_component_properties=managed_component_properties,
        )

    @staticmethod
    def _source_text_files(root: Path, *, exact_bytes: bool = False) -> dict[str, str]:
        """Return UTF-8 source text for dependency admission.

        By default this keeps the established universal-newline reading, so
        existing ecosystems' admission inputs are unchanged by checkout line
        endings. ``exact_bytes`` is for owners (Mix) whose authority is later
        compared with retained native source bytes; there CRLF must survive.
        """
        files: dict[str, str] = {}
        for path in sorted(root.rglob("*")):
            if not path.is_file():
                continue
            try:
                content = (
                    path.read_bytes().decode("utf-8")
                    if exact_bytes
                    else path.read_text(encoding="utf-8")
                )
            except UnicodeError:
                continue
            files[path.relative_to(root).as_posix()] = content
        return files

    def _source_bytes_exact(self, component_revision: ContentIdentity) -> bool:
        """Whether this Component's source admission binds exact bytes."""
        target = self.python_targets.get(component_revision.uri)
        return target is not None and target.source_projection is not None

    def _resolve_and_write_sbom(
        self,
        plan: StandardComponentBuildPlan,
        artifact_root: Path,
        *,
        dependency_observation: BuildDependencyObservation | None = None,
        artifact_digest: str | None = None,
        additional_build_evidence: Mapping[str, object] | None = None,
        python_observer: StandardPythonDependencyObserver | None = None,
        mix_observer: MixDependencyObserver | None = None,
        native_cargo_graph=None,
        native_cargo_manifest: str | None = None,
        managed_component_properties: (
            Mapping[str, Sequence[tuple[str, str]]] | None
        ) = None,
    ) -> CycloneDxBomBinding:
        source = self.source_trees.evidence(plan.request.source_tree_identity)
        from literate_ai.adapters.native_sdk_dependencies import (
            merge_native_sdk_dependencies,
            merge_sdk_host_observations,
        )
        from literate_ai.contracts.sbom import project_component_lock_managed_graph

        contract = self._contract(plan.component_revision)
        if self._sdk_input_identities(contract) != (
            plan.materialization.native_sdk_input_identities
        ):
            raise LocalStandardLifecycleError(
                "resolved BOM plan differs from the exact live native SDK inputs"
            )
        sdk_evidence = ()
        if self._native_sdk_inputs is not None:
            expected_graph = project_component_lock_managed_graph(
                self._native_sdk_inputs.snapshot.authority.lock,
                plan.component_revision,
            )
            if source.managed_graph != expected_graph:
                raise LocalStandardLifecycleError(
                    "resolved BOM managed graph differs from native SDK authority"
                )
            sdk_evidence = self._native_sdk_inputs.dependency_evidence(
                plan.component_revision, parent=self.object_root
            )
        sdk_observation, sdk_resolutions = merge_native_sdk_dependencies(sdk_evidence)
        dependency_inventory = self.dependency_observation
        if sdk_evidence:
            host_observation = _RecordedHostDependencyObserver(
                dependency_inventory
            ).observe({}, root_ref=source.managed_graph.root_ref)
            sdk_observation = merge_sdk_host_observations(
                sdk_observation, host_observation
            )
            dependency_inventory = HostDependencyObservation((), ())
        for item in sdk_evidence:
            self._record_evidence(item.to_dict())
            self._record_evidence(item.repository_resolution.to_dict())
        destination = artifact_root.joinpath(*Path(_RESOLVED_SBOM).parts)
        evidence_directory = destination.parent
        if _call_path_is_link_or_reparse(evidence_directory) or (
            evidence_directory.exists() and not evidence_directory.is_dir()
        ):
            raise LocalStandardLifecycleError(
                "build output occupied the reserved resolved-SBOM evidence directory"
            )
        if destination.exists() or destination.is_symlink():
            raise LocalStandardLifecycleError(
                "build output occupied the reserved resolved-SBOM evidence path"
            )
        evidence_directory.mkdir(parents=True, exist_ok=True)
        if evidence_directory.resolve(strict=True).parent != artifact_root.resolve(
            strict=True
        ):
            raise LocalStandardLifecycleError(
                "reserved resolved-SBOM evidence directory escaped artifact custody"
            )
        source_root = self.source_trees.resolve(plan.request.source_tree_identity)
        files = self._source_text_files(
            source_root,
            exact_bytes=self._source_bytes_exact(plan.component_revision),
        )
        if files.get(CYCLONEDX_SOURCE_SBOM_PATH) is None:
            raise LocalStandardLifecycleError(
                "admitted source tree lost its source CycloneDX BOM"
            )
        contract = self._contract(plan.component_revision)
        build_toolchain_identity = contract.tool_binding(
            ComponentCommandPhase.BUILD
        ).toolchain_identity.uri
        build: dict[str, object] = {
            "artifact_path": str(artifact_root),
            "artifact_digest": artifact_digest
            or _call_local_tree_identity(artifact_root).uri,
            "source_bundle_digest": plan.request.source_tree_identity.uri,
            "toolchain_identity": build_toolchain_identity,
        }
        if dependency_observation is not None:
            build["dependency_observation"] = dependency_observation.to_dict()
        if additional_build_evidence is not None:
            reserved = set(build).intersection(additional_build_evidence)
            if reserved:
                raise LocalStandardLifecycleError(
                    "additional dependency evidence tried to replace build authority: "
                    + ", ".join(sorted(reserved))
                )
            build.update(additional_build_evidence)
        resolver = CycloneDxLifecycleResolver(
            managed_graph=source.managed_graph,
            observer=_RecordedHostDependencyObserver(dependency_inventory),
            evidence_path=destination,
            additional_components=sdk_observation.components,
            additional_edges=sdk_observation.edges,
            repository_resolutions=sdk_resolutions,
            # This module belongs to the verified SDK runtime driver, not pip.
            # Only this custody-checked SDK path supplies it; ordinary sources
            # must still declare every external import in their BOM.
            runtime_python_imports=(
                frozenset({"literate_ai_native_sdk"}) if sdk_evidence else frozenset()
            ),
            python_source_authority=(
                None if python_observer is None else python_observer.source
            ),
            python_dependency_observer=python_observer,
            mix_source_authority=(
                None if mix_observer is None else mix_observer.source
            ),
            mix_dependency_observer=mix_observer,
            native_cargo_graph=native_cargo_graph,
            native_cargo_manifest=native_cargo_manifest,
            allow_missing_cargo_lock=(
                additional_build_evidence is not None
                and additional_build_evidence.get("cargo_lifecycle_profile") is True
            ),
            managed_component_properties=managed_component_properties,
        )
        resolved = resolver.resolve(
            {
                "effective_revision_digest": plan.component_revision.uri,
                "source_bundle_digest": plan.request.source_tree_identity.uri,
                "files": files,
            },
            build,
        )
        binding = CycloneDxBomBinding.from_dict(resolved["resolved_bom"])
        return binding

    @staticmethod
    def _open_python_wheel(path: Path):
        # Nonblocking open plus descriptor inspection rejects a raced FIFO as
        # well as links/reparse points. Bytes still need the lock hash and archive
        # checks in the private staging context; provisioning grants no trust.
        if _call_path_is_link_or_reparse(path) or not stat.S_ISREG(
            path.lstat().st_mode
        ):
            raise LocalStandardLifecycleError("Provisioned wheel is not a regular file")
        descriptor = os.open(
            path,
            os.O_RDONLY
            | getattr(os, "O_BINARY", 0)
            | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_NONBLOCK", 0),
        )
        stream = os.fdopen(descriptor, "rb")
        try:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise LocalStandardLifecycleError(
                    "Provisioned wheel changed while opening"
                )
        except Exception:
            stream.close()
            raise
        return stream

    def _python_toolchain(self, target: StandardPythonTarget):
        binding = self.tool_bindings[target.python_toolchain_identity.uri]
        binding.require_unchanged()
        toolchain = discover_python_toolchain(pinned_command=binding.command)
        if toolchain.identity != target.python_toolchain_identity.uri:
            raise LocalStandardLifecycleError("Selected Python interpreter changed")
        return toolchain

    def _admit_python_source(self, revision, source_identity):
        target = self.python_targets[revision.uri]
        root = self.source_trees.resolve(source_identity)
        files = self._source_text_files(
            root, exact_bytes=target.source_projection is not None
        )
        authority = prepare_python_source_authority(
            files,
            manifest_path=target.manifest,
            lock_path=target.lockfile,
            projection_path=target.source_projection,
        )
        observe_python_wheel_target(self._python_toolchain(target)).require_lock(
            authority.lock
        )
        source = self.source_trees.evidence(source_identity)
        CycloneDxLifecycleResolver(
            managed_graph=source.managed_graph,
            observer=_RecordedHostDependencyObserver(self.dependency_observation),
            evidence_path=self.object_root / ".python-source-validation.cdx.json",
            python_source_authority=authority,
        ).validate_source(
            {
                "effective_revision_digest": revision.uri,
                "source_bundle_digest": source_identity.uri,
                "files": files,
            }
        )
        return root, authority

    def _build_python_target(self, plan, provider_artifacts, contract):
        target = self.python_targets[plan.component_revision.uri]
        if (
            contract.is_multi_entrypoint
            or len(plan.manifest.export_declarations) != 1
            or tuple(item.kind for item in plan.request.sub_actions)
            != (BuildSubActionKind.RESOLVE_DEPENDENCIES, BuildSubActionKind.COMPILE)
            or plan.request.requested_privileges
            != (BuildPrivilege.EXECUTE_BUILD_TOOLS,)
        ):
            raise LocalStandardLifecycleError(
                "Python build requires authorized offline resolve-before-compile"
            )
        declaration = plan.manifest.export_declarations[0]
        shape = contract.artifact_export
        if (
            declaration.export_id != shape.export_id
            or declaration.component_revision != contract.component_revision
            or declaration.role != shape.role
            or declaration.abi_identity != shape.abi_identity
            or declaration.target_identity != shape.target_identity
            or declaration.media_type != shape.media_type
            or declaration.producer_identity != shape.producer_identity
            or declaration.toolchain_identity != target.python_toolchain_identity
            or tuple(item.identity for item in provider_artifacts)
            != plan.provider_artifact_identities
        ):
            raise LocalStandardLifecycleError(
                "Python build differs from locked export/provider authority"
            )
        source, authority = self._admit_python_source(
            plan.component_revision, plan.request.source_tree_identity
        )
        source_identity = _call_local_generated_source_tree_identity(source)
        toolchain = self._python_toolchain(target)
        binding = StandardPythonBuildBinding(
            plan.request.authorization_identity,
            plan.component_revision,
            plan.identity,
            plan.request.source_tree_identity,
            contract.identity,
            target.packaging_flavor_revision_identity,
            target.packaging_profile_identity,
            target.python_toolchain_identity,
        )
        provider_materials = self._provider_materials(
            provider_artifacts, consumer_plan=plan
        )
        cache_identity = canonical_identity(
            {
                "schema": "literate-ai/local-standard-python-cache-key@1",
                "binding": binding.to_dict(),
                "target": target.identity.uri,
                "provider_materials": provider_materials,
            }
        )
        artifact = self.object_root / cache_identity.digest
        started = time.monotonic()

        def attach_observer(root, expected):
            observer = StandardPythonDependencyObserver(
                root, expected, binding, authority, toolchain
            )
            observer()
            self._python_observers[str(root.resolve())] = observer

        def validate_cache():
            # Called only after _reuse_cached_artifact has verified the complete
            # artifact against its external publication checkpoint. The manifest
            # bytes are therefore already sealed, not self-authorizing.
            expected = canonical_identity(
                json.loads(_read_python_manifest(artifact / "python-dependencies.json"))
            )
            attach_observer(artifact, expected)

        if artifact.exists():
            reused = self._reuse_cached_artifact(
                plan,
                provider_artifacts,
                provider_materials,
                cache_identity,
                artifact,
                extra_validate=validate_cache,
            )
            if reused is not None:
                self._python_execution_trees[str(artifact.resolve())] = (
                    self._artifact_checkpoints[cache_identity.uri]
                )
                self.build_cache_hits += 1
                self.build_cache_hit_seconds += time.monotonic() - started
                return reused
        wheelhouse = self.python_wheelhouse
        if (
            wheelhouse is None
            or _call_path_is_link_or_reparse(wheelhouse)
            or not wheelhouse.is_dir()
        ):
            raise LocalStandardLifecycleError(
                "Provisioned Python wheel directory is unavailable"
            )
        staging = Path(
            tempfile.mkdtemp(prefix="standard-python-", dir=self.object_root)
        )
        workspace = staging / "artifact"
        objects = staging / "objects"
        workspace.mkdir()
        objects.mkdir()
        try:
            build_source = source
            if authority.projection is not None:
                build_source = staging / "projected-source"
                shutil.copytree(source, build_source)
                for relative in authority.projection.excluded_paths:
                    (build_source / relative).unlink()
                expected_files = {
                    path: content
                    for path, content in self._source_text_files(
                        source, exact_bytes=True
                    ).items()
                    if path not in authority.projection.excluded_paths
                }
                if (
                    self._source_text_files(build_source, exact_bytes=True)
                    != expected_files
                ):
                    raise LocalStandardLifecycleError(
                        "Python build projection differs from reviewed source"
                    )
            projected_identity = _call_local_generated_source_tree_identity(
                build_source
            )
            with ExitStack() as streams:
                sources = {
                    package.name: streams.enter_context(
                        self._open_python_wheel(wheelhouse / package.filename)
                    )
                    for package in authority.lock.packages
                }
                installer = streams.enter_context(
                    self._open_python_wheel(wheelhouse / PIP_INSTALLER.filename)
                )
                with install_python_wheels(
                    toolchain,
                    authority.lock,
                    sources,
                    installer_source=installer,
                    temporary_root=objects,
                ) as installed:
                    evidence = retain_standard_python_dependencies(
                        workspace,
                        binding=binding,
                        source=authority,
                        installed=installed,
                    )
            attach_observer(workspace, evidence.identity)
            result = self._run_locked(
                contract,
                ComponentCommandPhase.BUILD,
                source_root=build_source,
                object_root=objects,
                artifact_root=workspace,
                export_path=workspace / shape.export_id,
                providers=provider_artifacts,
            )
            _require_generated_export(workspace / shape.export_id)
            if _call_local_generated_source_tree_identity(source) != source_identity:
                raise LocalStandardLifecycleError(
                    "Python build mutated admitted source"
                )
            if (
                _call_local_generated_source_tree_identity(build_source)
                != projected_identity
            ):
                raise LocalStandardLifecycleError(
                    "Python build mutated its reviewed projection"
                )
            self._python_observers[str(workspace.resolve())]()
            self._write_artifact_manifest(
                plan,
                workspace,
                provider_materials,
                self._process_observation(
                    result, phase="build", plan_identity=plan.identity
                ),
            )
            self._install_sealed_artifact(
                cache_identity,
                artifact,
                workspace,
                conflict="Python artifact has conflicting sealed bytes",
            )
            attach_observer(artifact, evidence.identity)
            sealed = _call_local_tree_identity(artifact)
            output = self._build_output(plan, artifact)
            if _call_local_tree_identity(artifact) != sealed:
                raise LocalStandardLifecycleError(
                    "Python artifact changed before publication"
                )
            checkpoint = self._publish_artifact_checkpoint(
                cache_identity, plan, artifact
            )
            if checkpoint != sealed:
                raise LocalStandardLifecycleError(
                    "Python artifact changed during publication"
                )
            self._python_execution_trees[str(artifact.resolve())] = checkpoint
            self.build_cache_misses += 1
            self.build_seconds += time.monotonic() - started
            return output
        finally:
            self._python_observers.pop(str(workspace.resolve()), None)
            shutil.rmtree(staging)

    def _python_library_imports(self, plan, providers, contract):
        from literate_ai.adapters.lifecycle.python_libraries import (
            prepare_python_library_imports,
            require_python_library_source_bom,
        )

        _STANDARD_BUILD_DRIVER = load_symbol(
            "literate_ai.adapters.standard_project", "_STANDARD_BUILD_DRIVER"
        )

        command = contract.command(ComponentCommandPhase.BUILD).argv
        if len(command) < 4 or command[2:4] != (
            _STANDARD_BUILD_DRIVER,
            "python-tree",
        ):
            return None
        if not providers or not any(
            self._contract(p.component_revision).is_library for p in providers
        ):
            return None
        try:
            inputs = self._plan_inputs_by_revision[plan.component_revision.uri]
            bindings = self.library_consumer_bindings(inputs.intent)
            if not bindings and not any(
                self._contract(p.component_revision).is_library for p in providers
            ):
                return None
            python = self.tool_bindings[contract.language_compiler_identity.uri]
            python.require_unchanged()
            observed = self._run(
                (
                    *python.command,
                    "-I",
                    "-S",
                    "-B",
                    "-c",
                    (
                        "import json,sys;"
                        "sys.stdout.write(json.dumps(sorted(sys.stdlib_module_names)))"
                    ),
                ),
                cwd=self.object_root,
                providers=(),
                binding=python,
            )
            python.require_unchanged()
            if (
                observed.returncode != 0
                or observed.stderr
                or len(observed.stdout.encode("utf-8")) > 65536
            ):
                raise ValueError("Python stdlib namespace exceeds its bound")
            names = json.loads(observed.stdout)
            if (
                not isinstance(names, list)
                or not 1 <= len(names) <= 2048
                or any(
                    not isinstance(n, str) or not 1 <= len(n) <= 128 or not n.isascii()
                    for n in names
                )
            ):
                raise ValueError("Python stdlib namespace unavailable")
            stdlib_modules = frozenset(names)
            imports = prepare_python_library_imports(
                contract,
                providers,
                bindings,
                self.contracts,
                self.read_artifact_blob,
                stdlib_modules=stdlib_modules,
            )
            custody = self.source_trees.evidence(plan.request.source_tree_identity)
            require_python_library_source_bom(imports, custody.source_bom_content)
            return imports
        except (KeyError, TypeError, ValueError, OSError) as exc:
            raise LocalStandardLifecycleError(
                "Python library import authority unavailable"
            ) from exc
