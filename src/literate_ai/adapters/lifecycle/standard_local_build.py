"""Locked command execution, native SDK build scope, and locked Component builds."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import time
from contextlib import contextmanager, nullcontext
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from literate_ai._lazy import load_symbol, load_symbols
from literate_ai.adapters.compiler_cache import compiler_cache_session
from literate_ai.adapters.lifecycle.standard_npm import (
    StandardNpmLifecycleError,
    dependency_bearing_package_manifests,
)
from literate_ai.application.standard_build_inputs import (
    StandardBuildInputError,
    validate_standard_build_inputs,
)
from literate_ai.application.standard_project_lifecycle import (
    StandardBuildOutput,
    StandardComponentBuildPlan,
)
from literate_ai.contracts.executable_components import (
    ArtifactExport,
    ComponentCommandContract,
    ComponentCommandPhase,
    ComponentCommandRole,
    ComponentEntrypointCommandContract,
)
from literate_ai.contracts.identity import canonical_identity
from literate_ai.diagnostics import inherited_verbose_environment, log_operation
from literate_ai.security import AuthorizationError, SecurityProfile

from .standard_local_types import (
    GeneratedCandidateCommandError,
    LocalStandardLifecycleError,
    _call_build_authorization,
    _call_local_generated_source_tree_identity,
    _call_local_tree_identity,
    _call_path_is_link_or_reparse,
    _require_generated_export,
)

if TYPE_CHECKING:
    pass


class _StandardLocalBuildMixin:
    """Locked command execution, native SDK build scope, and locked Component builds."""

    def _run_locked(
        self,
        contract: ComponentCommandContract,
        phase: ComponentCommandPhase,
        *,
        source_root: Path,
        object_root: Path,
        artifact_root: Path,
        export_path: Path,
        providers: tuple[ArtifactExport, ...],
        entrypoint_contract: ComponentEntrypointCommandContract | None = None,
    ) -> subprocess.CompletedProcess[str]:
        """Resolve typed roles to argv without a shell or ambient tool inference."""
        self._require_command_phase(phase)

        command = (
            contract if entrypoint_contract is None else entrypoint_contract
        ).command(phase)
        if (
            phase is not ComponentCommandPhase.BUILD
            and self._sdk_input_identities(contract)
        ) or ComponentCommandRole.NATIVE_SDK_INPUTS in command.roles:
            try:
                return self._run_sdk_locked(
                    contract,
                    phase,
                    source_root=source_root,
                    object_root=object_root,
                    artifact_root=artifact_root,
                    export_path=export_path,
                    providers=providers,
                    entrypoint_contract=entrypoint_contract,
                )
            except LocalStandardLifecycleError as exc:
                code = {
                    ComponentCommandPhase.BUILD: "builder.generated-source-rejected",
                    ComponentCommandPhase.TEST: "generated-test.failed",
                }.get(phase)
                if code is None:
                    raise
                raise GeneratedCandidateCommandError(code, str(exc)) from exc

        with log_operation(
            "lifecycle_phase",
            phase=phase.value,
            component=contract.component_revision.digest[:12],
        ):
            argv = self._locked_argv(
                contract,
                phase,
                source_root=source_root,
                object_root=object_root,
                artifact_root=artifact_root,
                export_path=export_path,
                providers=providers,
                entrypoint_contract=entrypoint_contract,
            )
            phase_binding = (
                contract.tool_binding(phase)
                if entrypoint_contract is None
                else entrypoint_contract.tool_binding(phase)
            )
            binding = self.tool_bindings[phase_binding.toolchain_identity.uri]
            binding.require_unchanged()
            if phase is not ComponentCommandPhase.BUILD and export_path.is_dir():
                from literate_ai.adapters.lifecycle.python_libraries import (
                    IMPORTS_ROOT_DIR,
                    verify_materialized_python_library_imports,
                )

                imports_root = export_path / IMPORTS_ROOT_DIR
                if imports_root.exists() or _call_path_is_link_or_reparse(imports_root):
                    try:
                        verify_materialized_python_library_imports(export_path)
                    except (TypeError, ValueError, OSError) as exc:
                        raise LocalStandardLifecycleError(
                            "sealed Python library imports failed verification"
                        ) from exc
            try:
                native_cpp_cache_contract = load_symbol(
                    "literate_ai.adapters.standard_project", "native_cpp_cache_contract"
                )

                if (
                    phase is ComponentCommandPhase.BUILD
                    and self.shared_cache is not None
                    and self.shared_cache.compiler_tool is not None
                    and native_cpp_cache_contract(contract)
                ):
                    with compiler_cache_session(
                        self.shared_cache,
                        environment=self._binding_environment(
                            self._environment(providers), binding
                        ),
                        workspace=artifact_root,
                    ) as session:
                        environment = dict(session.environment)
                        environment["LITAI_COMPILER_CACHE_TOOL"] = (
                            self.shared_cache.compiler_tool.executable
                            if session.observation["available"]
                            else ""
                        )
                        result = self._run_with_environment(
                            argv, cwd=artifact_root, environment=environment
                        )
                        token = self.shared_cache.credential()
                        if token is not None:
                            result.stdout = result.stdout.replace(token, "<redacted>")
                            result.stderr = result.stderr.replace(token, "<redacted>")
                    result.compiler_cache_observation = session.observation
                else:
                    result = self._run(
                        argv,
                        cwd=artifact_root,
                        providers=providers,
                        binding=binding,
                        component_revision=contract.component_revision,
                        phase=phase,
                    )
            except LocalStandardLifecycleError as exc:
                code = {
                    ComponentCommandPhase.BUILD: "builder.generated-source-rejected",
                    ComponentCommandPhase.TEST: "generated-test.failed",
                }.get(phase)
                if code is None:
                    raise
                raise GeneratedCandidateCommandError(code, str(exc)) from exc
            binding.require_unchanged()
            return result

    def _locked_argv(
        self,
        contract: ComponentCommandContract,
        phase: ComponentCommandPhase,
        *,
        source_root: Path,
        object_root: Path,
        artifact_root: Path,
        export_path: Path,
        providers: tuple[ArtifactExport, ...],
        entrypoint_contract: ComponentEntrypointCommandContract | None = None,
        native_sdk_manifest: Path | None = None,
        provider_roots: tuple[str, ...] | None = None,
    ) -> tuple[str, ...]:
        """Materialize one typed command without executing it."""

        command = (
            contract.command(phase)
            if entrypoint_contract is None
            else entrypoint_contract.command(phase)
        )
        phase_binding = (
            contract.tool_binding(phase)
            if entrypoint_contract is None
            else entrypoint_contract.tool_binding(phase)
        )
        binding = self.tool_bindings[phase_binding.toolchain_identity.uri]
        binding.require_unchanged()
        if (
            phase is not ComponentCommandPhase.BUILD
            and contract.component_revision.uri in self.python_targets
        ):
            artifact_key = str(artifact_root.resolve())
            expected_tree = self._python_execution_trees.get(artifact_key)
            if (
                expected_tree is None
                or _call_local_tree_identity(artifact_root) != expected_tree
            ):
                raise LocalStandardLifecycleError(
                    "Python execution differs from its sealed artifact"
                )
            observer = self._python_observers.get(artifact_key)
            if observer is None:
                raise LocalStandardLifecycleError(
                    "Python execution lacks sealed dependency custody"
                )
            observer()
        values = {
            ComponentCommandRole.TOOL: binding.command,
            ComponentCommandRole.SOURCE_ROOT: (str(source_root),),
            ComponentCommandRole.OBJECT_ROOT: (str(object_root),),
            ComponentCommandRole.ARTIFACT_ROOT: (str(artifact_root),),
            ComponentCommandRole.EXPORT_PATH: (str(export_path),),
            ComponentCommandRole.PROVIDER_ARTIFACTS: (
                self._provider_roots(providers)
                if provider_roots is None
                else provider_roots
            ),
        }
        if native_sdk_manifest is not None:
            values[ComponentCommandRole.NATIVE_SDK_INPUTS] = (str(native_sdk_manifest),)
        try:
            bindings = {role: values[role] for role in command.roles}
            argv = command.substitute(bindings)
        except (KeyError, TypeError, ValueError) as exc:
            raise LocalStandardLifecycleError(
                f"locked {phase.value} command roles cannot be materialized"
            ) from exc
        binding.require_unchanged()
        return argv

    def _run_sdk_locked(
        self,
        contract: ComponentCommandContract,
        phase: ComponentCommandPhase,
        *,
        source_root: Path,
        object_root: Path,
        artifact_root: Path,
        export_path: Path,
        providers: tuple[ArtifactExport, ...],
        entrypoint_contract: ComponentEntrypointCommandContract | None,
    ) -> subprocess.CompletedProcess[str]:
        isolated_sdk_environment, prepare_native_sdk_execution = load_symbols(
            "literate_ai.adapters.native_sdk_execution",
            "isolated_sdk_environment",
            "prepare_native_sdk_execution",
        )

        command = (
            contract if entrypoint_contract is None else entrypoint_contract
        ).command(phase)
        if ComponentCommandRole.NATIVE_SDK_INPUTS not in command.roles:
            raise LocalStandardLifecycleError(
                "SDK command has no locked native SDK input role"
            )
        plan = self._plans_by_revision.get(contract.component_revision.uri)
        if (
            plan is None
            or self._sdk_input_identities(contract)
            != plan.materialization.native_sdk_input_identities
        ):
            raise LocalStandardLifecycleError(
                "SDK command requires its exact finalized build plan"
            )
        if self.source_trees.resolve(
            plan.request.source_tree_identity
        ) != source_root.resolve(strict=True):
            raise LocalStandardLifecycleError(
                "SDK command source differs from finalized custody"
            )
        phase_binding = (
            contract if entrypoint_contract is None else entrypoint_contract
        ).tool_binding(phase)
        binding = self.tool_bindings[phase_binding.toolchain_identity.uri]

        def authorize(request, runtime_identity):
            now = self.clock()
            return _call_build_authorization(
                authorization_id=f"local-sdk:{canonical_identity(request.to_dict()).digest}",
                classification_digest=runtime_identity.uri,
                request_digest=canonical_identity(request.to_dict()).uri,
                effective_revision_digest=contract.component_revision.uri,
                actor="local-standard-lifecycle",
                reason="execute the configured command with verified SDK inputs",
                profile=SecurityProfile.CONSTRAINED,
                privileges=request.requested_privileges,
                issued_at=now,
                expires_at=now + timedelta(minutes=5),
            )

        owner = self._native_sdk_inputs
        if owner is None:
            raise LocalStandardLifecycleError(
                "SDK command requires live admitted inputs"
            )
        if owner is not None:
            LinkedNativeSdkExecutionInputs, native_sdk_runtime_revisions = load_symbols(
                "literate_ai.adapters.native_sdk_linked_runtime",
                "LinkedNativeSdkExecutionInputs",
                "native_sdk_runtime_revisions",
            )
            from literate_ai.adapters.native_sdk_package_scope import (
                NativeSdkPackageExecutionScope,
            )
            from literate_ai.application.artifact_graph import (
                create_artifact_build_graph,
                realize_manifest,
            )

            revisions = native_sdk_runtime_revisions(
                owner.snapshot, contract.component_revision
            )
            if any(
                self._sdk_input_identities(self._contract(revision))
                for revision in revisions
                if revision != contract.component_revision
            ):
                if any(
                    revision.uri not in self._plans_by_revision
                    for revision in revisions
                ):
                    raise LocalStandardLifecycleError(
                        "linked SDK owner lacks its finalized build plan"
                    )
                plans = tuple(
                    self._plans_by_revision[revision.uri] for revision in revisions
                )
                manifests = tuple(
                    realize_manifest(
                        item.manifest,
                        tuple(
                            export
                            for export in self._exports_by_identity.values()
                            if export.component_revision == item.component_revision
                        ),
                    )
                    for item in plans
                )
                root_export = self._planned_exports[contract.component_revision.uri]
                if entrypoint_contract is not None:
                    root_export = next(
                        export
                        for export in self._exports_by_identity.values()
                        if export.component_revision == contract.component_revision
                        and export.export_id
                        == entrypoint_contract.artifact_export.export_id
                    )
                graph = create_artifact_build_graph(
                    build_system_driver_identity=plan.manifest.build_system_driver_identity,
                    manifests=manifests,
                    link_roots=(root_export.identity,),
                )
                scope = NativeSdkPackageExecutionScope(
                    owner.snapshot.authority.lock,
                    graph,
                    graph.link_plans[0],
                    plans,
                    tuple(self._contract(revision) for revision in revisions),
                    contract.component_revision,
                )
                scope.select_bindings(
                    owner.for_scope(contract.component_revision),
                    contract.component_revision,
                )
                owner = LinkedNativeSdkExecutionInputs(owner, scope)
                for item in plans:
                    self._record_evidence(item.to_dict())

        environment = inherited_verbose_environment(
            self._binding_environment(
                isolated_sdk_environment(self._environment(providers)), binding
            )
        )

        environment = self._runtime_capability_environment(
            environment, providers, contract.component_revision, phase
        )

        with prepare_native_sdk_execution(
            owner,
            contract.component_revision,
            target=contract.artifact_export.target_identity,
            parent=self.object_root,
        ) as inputs:
            argv = self._locked_argv(
                contract,
                phase,
                source_root=source_root,
                object_root=object_root,
                artifact_root=artifact_root,
                export_path=export_path,
                providers=providers,
                entrypoint_contract=entrypoint_contract,
                native_sdk_manifest=inputs.manifest,
            )
            result, evidence = inputs.run(
                argv,
                tool=binding,
                cwd=artifact_root,
                environment=environment,
                source_identity=plan.request.source_tree_identity,
                phase=phase.value,
                command_identity=command.identity,
                command_contract_identity=contract.identity,
                entrypoint_identity=None
                if entrypoint_contract is None
                else entrypoint_contract.entrypoint_identity,
                authorize=authorize,
                clock=self.clock,
                execute=lambda command, env: self._run_with_environment(
                    command, cwd=artifact_root, environment=env
                ),
                record=self._record_evidence,
            )
            result.native_sdk_execution_identity = evidence
            self._record_evidence(plan.to_dict())
            return result

    @property
    def command_phases(self) -> tuple[ComponentCommandPhase, ...]:
        """Component command phases this host may run; empty when workers run them."""
        return tuple(sorted(self._command_phases, key=lambda item: item.value))

    def _require_command_phase(self, phase: ComponentCommandPhase) -> None:
        if phase not in self._command_phases:
            raise LocalStandardLifecycleError(
                f"command phase {phase.value} is outside the local runtime scope"
            )

    def _require_full_command_scope(self) -> None:
        if self._command_phases != tuple(ComponentCommandPhase):
            raise LocalStandardLifecycleError(
                "independent acceptance requires the full local command scope"
            )

    def build(
        self,
        plan: StandardComponentBuildPlan,
        provider_artifacts: tuple[ArtifactExport, ...],
    ) -> StandardBuildOutput:
        self._require_command_phase(ComponentCommandPhase.BUILD)
        contract = self._contract(plan.component_revision)
        sdk_inputs = self._sdk_input_identities(contract)
        if sdk_inputs != plan.materialization.native_sdk_input_identities:
            raise LocalStandardLifecycleError(
                "build plan differs from the exact live native SDK inputs"
            )
        try:
            if sdk_inputs:
                self._require_sdk_build_plan(plan, contract)
            return self._build_locked(plan, provider_artifacts, contract)
        except Exception as exc:
            self._record_failure_diagnostic(
                plan.component_revision.uri, f"{type(exc).__name__}: {exc}"
            )
            raise

    def _require_sdk_build_plan(
        self, plan: StandardComponentBuildPlan, contract: ComponentCommandContract
    ) -> None:
        """Require the live plan and grant before any SDK consumer dispatch."""
        if self._plans_by_revision.get(plan.component_revision.uri) != plan:
            raise LocalStandardLifecycleError(
                "SDK build requires its exact finalized build plan"
            )
        authority = self._sdk_build_authorizations.get(plan.identity.uri)
        if authority is None or self._native_sdk_inputs is None:
            raise LocalStandardLifecycleError(
                "SDK build has no finalized authorization"
            )
        if (
            ComponentCommandRole.NATIVE_SDK_INPUTS
            in contract.command(ComponentCommandPhase.BUILD).roles
        ):
            raise LocalStandardLifecycleError(
                "SDK build cannot use a native runtime command"
            )
        self._require_sdk_build_authorized(plan)

    @contextmanager
    def _sdk_build_scope(
        self, plan: StandardComponentBuildPlan, contract: ComponentCommandContract
    ):
        """Retain data custody and build grants without exposing native imports."""
        prepare_native_sdk_execution = load_symbol(
            "literate_ai.adapters.native_sdk_execution", "prepare_native_sdk_execution"
        )

        self._require_sdk_build_plan(plan, contract)
        assert self._native_sdk_inputs is not None
        retained = {}
        with prepare_native_sdk_execution(
            self._native_sdk_inputs,
            plan.component_revision,
            target=contract.artifact_export.target_identity,
            parent=self.object_root,
        ) as inputs:
            before = self._require_sdk_build_authorized(plan)
            yield retained
            after = self._require_sdk_build_authorized(plan)
            request, grant = self._sdk_build_authorizations[plan.identity.uri]
            manifest = json.loads(inputs.manifest.read_bytes())
            if self._record_evidence(manifest) != inputs.manifest_identity:
                raise LocalStandardLifecycleError("SDK build input manifest changed")
            for value in inputs.values:
                for record in (
                    value.dependencies.to_dict(),
                    value.binding.to_dict(),
                    value.binding.build.selection.to_dict(),
                    value.binding.build.resolution.build_plan.to_dict(),
                ):
                    self._record_evidence(record)
            document = {
                "schema": "literate-ai/native-sdk-consumer-build@1",
                "phase": "build",
                "command_binding": {
                    "phase": "build",
                    "command_identity": contract.command(
                        ComponentCommandPhase.BUILD
                    ).identity.to_dict(),
                    "command_contract_identity": contract.identity.to_dict(),
                    "entrypoint_identity": None,
                    "manifest": inputs.manifest_identity.to_dict(),
                    "runtime": inputs.runtime_identity.to_dict(),
                },
                "request": request.to_dict(),
                "authorization": grant.to_dict(),
                "runtime_identity": inputs.runtime_identity.to_dict(),
                "manifest_identity": inputs.manifest_identity.to_dict(),
                "dependencies": [
                    value.dependencies.to_dict() for value in inputs.values
                ],
                "checks": [before, after],
            }
        retained["identity"] = self._record_evidence(document)

    def _require_sdk_build_authorized(
        self, plan: StandardComponentBuildPlan
    ) -> dict[str, object]:
        request, authorization = self._sdk_build_authorizations[plan.identity.uri]
        assert self._native_sdk_inputs is not None
        if (
            request.requested_privileges != ("execute-build-tools",)
            or authorization.privileges != request.requested_privileges
            or authorization.profile is SecurityProfile.BLOCKED
        ):
            raise AuthorizationError("security.native_sdk_build_privilege_mismatch")
        now = self.clock()
        revocations = self._native_sdk_inputs.require_execution_authorized(
            plan.component_revision, request, authorization, now=now
        )
        return {"checked_at": now.isoformat(), "revocations": list(revocations)}

    def _build_locked(
        self,
        plan: StandardComponentBuildPlan,
        provider_artifacts: tuple[ArtifactExport, ...],
        contract: ComponentCommandContract,
    ) -> StandardBuildOutput:
        if plan.component_revision.uri in self.python_targets:
            return self._build_python_target(plan, provider_artifacts, contract)
        npm_target = self.npm_targets.get(plan.component_revision.uri)
        if npm_target is not None:
            return self._build_npm_target(
                plan, provider_artifacts, contract, npm_target
            )
        source = self.source_trees.resolve(plan.request.source_tree_identity)
        try:
            npm_manifests = dependency_bearing_package_manifests(source)
        except StandardNpmLifecycleError as exc:
            raise LocalStandardLifecycleError(str(exc)) from exc
        if npm_manifests:
            raise LocalStandardLifecycleError(
                "generated npm dependencies require an explicit package-npm target: "
                + ", ".join(npm_manifests)
            )
        try:
            validate_standard_build_inputs(plan, provider_artifacts, contract)
        except StandardBuildInputError as exc:
            raise LocalStandardLifecycleError(str(exc)) from exc
        source = self.source_trees.resolve(plan.request.source_tree_identity)
        source_identity = _call_local_generated_source_tree_identity(source)
        provider_materials = self._provider_materials(
            provider_artifacts, consumer_plan=plan
        )
        javascript_imports = self._javascript_library_imports(
            plan, provider_artifacts, contract
        )
        python_imports = self._python_library_imports(
            plan, provider_artifacts, contract
        )
        cache_key: dict[str, object] = {
            "schema": "literate-ai/local-standard-build-cache-key@2",
            "command_contract_identity": contract.identity.uri,
            "source_tree_identity": plan.request.source_tree_identity.uri,
            "provider_materials": provider_materials,
        }
        if javascript_imports is not None:
            cache_key["javascript_library_imports"] = javascript_imports.identity.uri
        if python_imports is not None:
            cache_key["python_library_imports"] = python_imports.identity.uri
        if (
            self.shared_cache is not None
            and self.shared_cache.compiler_tool is not None
        ):
            cache_key["compiler_cache_identity"] = self.shared_cache.identity.uri
        if plan.materialization.native_sdk_input_identities:
            cache_key["native_sdk_input_identities"] = [
                value.uri for value in plan.materialization.native_sdk_input_identities
            ]
        if self._native_sdk_inputs is not None:
            sdk_dependencies = self._native_sdk_inputs.for_scope(
                plan.component_revision
            )
            if sdk_dependencies:
                cache_key["native_sdk_dependency_identities"] = [
                    value.identity.uri for value in sdk_dependencies
                ]
        cache_identity = canonical_identity(cache_key)

        def input_scope():
            return (
                self._sdk_build_scope(plan, contract)
                if plan.materialization.native_sdk_input_identities
                else nullcontext()
            )

        artifact = self.object_root / cache_identity.digest
        started = time.monotonic()
        if artifact.exists():
            with input_scope():
                reused = self._reuse_cached_artifact(
                    plan,
                    provider_artifacts,
                    provider_materials,
                    cache_identity,
                    artifact,
                )
            if reused is not None:
                self.build_cache_hits += 1
                self.build_cache_hit_seconds += time.monotonic() - started
                return reused
        staging = Path(tempfile.mkdtemp(prefix="standard-build-", dir=self.object_root))
        object_workspace = staging / "objects"
        artifact_workspace = staging / "artifact"
        object_workspace.mkdir()
        artifact_workspace.mkdir()
        export_path = artifact_workspace / contract.artifact_export.export_id
        try:
            with input_scope() as sdk_build:
                build_result = self._run_locked(
                    contract,
                    ComponentCommandPhase.BUILD,
                    source_root=source,
                    object_root=object_workspace,
                    artifact_root=artifact_workspace,
                    export_path=export_path,
                    providers=provider_artifacts,
                )
                if plan.materialization.native_sdk_input_identities:
                    self._require_sdk_build_authorized(plan)
                if javascript_imports is not None:
                    from literate_ai.adapters.lifecycle.javascript_libraries import (
                        materialize_javascript_library_imports,
                    )

                    try:
                        materialize_javascript_library_imports(
                            javascript_imports, export_path
                        )
                    except (TypeError, ValueError, OSError) as exc:
                        raise LocalStandardLifecycleError(
                            "JavaScript library materialization refused"
                        ) from exc
                if python_imports is not None:
                    from literate_ai.adapters.lifecycle.python_libraries import (
                        materialize_python_library_imports,
                    )

                    try:
                        materialize_python_library_imports(python_imports, export_path)
                    except (TypeError, ValueError, OSError) as exc:
                        raise LocalStandardLifecycleError(
                            "Python library materialization refused"
                        ) from exc
                for declaration in plan.manifest.export_declarations:
                    _require_generated_export(
                        artifact_workspace / declaration.export_id
                    )
                if (
                    _call_local_generated_source_tree_identity(source)
                    != source_identity
                ):
                    raise LocalStandardLifecycleError(
                        "build command mutated the admitted generated source tree"
                    )
            if sdk_build is not None:
                build_result.native_sdk_build_identity = sdk_build["identity"]
            self._write_artifact_manifest(
                plan,
                artifact_workspace,
                provider_materials,
                self._process_observation(
                    build_result, phase="build", plan_identity=plan.identity
                ),
                managed_component_properties=(
                    None
                    if python_imports is None
                    else python_imports.managed_component_properties
                ),
            )
            if plan.materialization.native_sdk_input_identities:
                self._require_sdk_build_authorized(plan)
            self._install_sealed_artifact(
                cache_identity,
                artifact,
                artifact_workspace,
                conflict="command-addressed local artifact has conflicting bytes",
            )
            shutil.rmtree(staging)
        except Exception:
            if staging.exists():
                shutil.rmtree(staging)
            raise
        sealed = _call_local_tree_identity(artifact)
        output = self._build_output(plan, artifact)
        if _call_local_tree_identity(artifact) != sealed:
            raise LocalStandardLifecycleError(
                "command-addressed local artifact changed before checkpoint publication"
            )
        self._publish_artifact_checkpoint(cache_identity, plan, artifact)
        self.build_cache_misses += 1
        self.build_seconds += time.monotonic() - started
        return output
