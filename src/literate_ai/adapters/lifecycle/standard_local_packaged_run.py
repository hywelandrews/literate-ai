"""Packaged runtime environments, launchers, integration tests, and execution."""

from __future__ import annotations

import json
import os
import subprocess
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path

from literate_ai._lazy import load_symbol
from literate_ai.adapters.lifecycle.standard_python import (
    StandardPythonDependencyObserver,
)
from literate_ai.adapters.lifecycle.standard_runtime import direct_service_process_argv
from literate_ai.application.standard_project_lifecycle import StandardProjectBuildPlan
from literate_ai.contracts import (
    LITAI_SMOKE_MODE_FLAG,
    NATIVE_CLI_ENTRYPOINT_KIND,
    PERSISTENT_SERVICE_ENTRYPOINT_KIND,
    WEB_APPLICATION_ENTRYPOINT_KIND,
)
from literate_ai.contracts.component_locking import ComponentLock
from literate_ai.contracts.executable_components import (
    ComponentCommandPhase,
    ComponentCommandRole,
    ComponentExecutionPlan,
    PackageEntrypoint,
    PackagePlan,
    PackageResult,
)
from literate_ai.contracts.identity import ContentIdentity, canonical_identity
from literate_ai.diagnostics import inherited_verbose_environment, trace_subprocess
from literate_ai.security import SecurityProfile

from .standard_local_types import (
    LocalProjectPackageCustody,
    LocalStandardLifecycleError,
    _call_build_authorization,
    _call_local_tree_identity,
    _call_run_with_tree_kill,
    _child_process_environment,
    _local_tree_document,
)


class _StandardLocalPackagedRunMixin:
    """Packaged runtime environments, launchers, integration tests, and execution."""

    def _packaged_environment(
        self, custody: LocalProjectPackageCustody
    ) -> dict[str, str]:
        environment = dict(os.environ)
        environment.pop("PYTHONPATH", None)
        environment.update(self._packaged_provider_environment_values(custody))
        return environment

    def _packaged_provider_environment_values(
        self, custody: LocalProjectPackageCustody
    ) -> dict[str, str]:
        environment: dict[str, str] = {}
        for identity_uri, path in custody.artifact_paths.items():
            export = self._exports_by_identity[identity_uri]
            binding = self.provider_environment.get(export.export_id)
            if binding is None:
                continue
            name, relative_path = binding
            relative = Path(relative_path)
            try:
                export_relative = relative.relative_to(export.export_id)
            except ValueError:
                # Existing sibling resources retain their declared semantics.
                target = path.parent / relative
            else:
                # A package may explicitly relocate or rename the exact export.
                # Bind its suffix to the original actual materialized location.
                target = path / export_relative
            if target.is_symlink() or not target.exists():
                raise LocalStandardLifecycleError(
                    f"packaged provider binding is unavailable: {export.export_id}"
                )
            resolved = target.resolve(strict=True)
            if custody.root.resolve(strict=True) not in resolved.parents:
                raise LocalStandardLifecycleError(
                    "packaged provider binding escaped package custody"
                )
            environment[name] = str(resolved)
        return environment

    def _packaged_runtime_environment(
        self,
        environment: dict[str, str],
        custody: LocalProjectPackageCustody,
        phase: ComponentCommandPhase,
        package_entrypoint: PackageEntrypoint | None = None,
    ) -> dict[str, str]:
        if (
            phase is not ComponentCommandPhase.EXECUTE
            or self._checked_runtime_execution_plan() is None
        ):
            return environment
        if _call_local_tree_identity(custody.root) != custody.tree_identity:
            raise LocalStandardLifecycleError("runtime package custody changed")
        consumer = (
            custody.root_plan.component_revision
            if package_entrypoint is None
            else self._exports_by_identity[
                package_entrypoint.source_identity.uri
            ].component_revision
        )
        return self._declared_capability_environment(
            environment,
            tuple(self._exports_by_identity[key] for key in custody.artifact_paths),
            consumer,
            phase,
            self._packaged_provider_environment_values(custody),
        )

    def _packaged_argv(
        self,
        custody: LocalProjectPackageCustody,
        phase: ComponentCommandPhase,
        package_entrypoint: PackageEntrypoint | None = None,
        *,
        native_sdk_manifest: Path | None = None,
    ) -> tuple[str, ...]:
        plan = custody.root_plan
        contract = self._contract(plan.component_revision)
        entrypoint_contract = None
        if package_entrypoint is None:
            root_export = self._planned_exports[plan.component_revision.uri]
        else:
            try:
                root_export = self._exports_by_identity[
                    package_entrypoint.source_identity.uri
                ]
            except KeyError as exc:
                raise LocalStandardLifecycleError(
                    "packaged entrypoint has no realized export"
                ) from exc
            if contract.is_multi_entrypoint:
                entrypoint_contract = next(
                    (
                        item
                        for item in contract.entrypoint_command_contracts()
                        if item.artifact_export.export_id == root_export.export_id
                    ),
                    None,
                )
                if entrypoint_contract is None:
                    raise LocalStandardLifecycleError(
                        "packaged entrypoint has no locked runtime authority"
                    )
        root_path = custody.artifact_paths[root_export.identity.uri]
        if custody.python_dependency_observer is not None:
            artifact_root = root_path.parent.resolve(strict=True)
            expected_tree = custody.python_artifact_tree_identity
            if (
                expected_tree is None
                or _call_local_tree_identity(artifact_root) != expected_tree
            ):
                raise LocalStandardLifecycleError(
                    "Packaged Python artifact differs from sealed package custody"
                )
            template = custody.python_dependency_observer
            observer = StandardPythonDependencyObserver(
                artifact_root,
                template.expected_identity,
                template.binding,
                template.source,
                template.toolchain,
            )
            observer()
            artifact_key = str(artifact_root)
            self._python_observers[artifact_key] = observer
            self._python_execution_trees[artifact_key] = expected_tree
        providers = self._intent_artifacts_for_plan(plan)
        return self._locked_argv(
            contract,
            phase,
            source_root=custody.root,
            object_root=custody.root,
            artifact_root=root_path.parent,
            export_path=root_path,
            providers=providers,
            entrypoint_contract=entrypoint_contract,
            native_sdk_manifest=native_sdk_manifest,
            provider_roots=tuple(
                str(
                    custody.artifact_paths[item.identity.uri].parent.resolve(
                        strict=True
                    )
                )
                for item in providers
            ),
        )

    def _packaged_service_argv(
        self,
        custody: LocalProjectPackageCustody,
        package_entrypoint: PackageEntrypoint | None = None,
    ) -> tuple[str, ...]:
        """Materialize the persistent-service serve launch command (issue #214).

        A persistent-service is packaged from the same runtime driver as a
        portable application, so its EXECUTE argv ends with the one-shot
        ``--litai-smoke`` dispatcher mode. Launching that verbatim runs a single
        smoke case and exits, so readiness polling can never observe a listening
        server. Swapping the trailing smoke mode for the framework-owned
        ``--litai-serve`` mode makes the generated artifact bind host/port and
        stay alive, without weakening acceptance: an artifact that ignores
        ``--litai-serve`` (or fails to bind) still exits or never answers, which
        the readiness probe and process check fail closed on.
        """

        argv = self._packaged_argv(
            custody, ComponentCommandPhase.EXECUTE, package_entrypoint
        )
        try:
            return direct_service_process_argv(argv)
        except ValueError as exc:
            raise LocalStandardLifecycleError(
                f"{exc}; cannot derive its serve launch"
            ) from exc

    def _run_packaged(
        self,
        custody: LocalProjectPackageCustody,
        phase: ComponentCommandPhase,
        *,
        extra_arguments: tuple[str, ...] = (),
        package_entrypoint: PackageEntrypoint | None = None,
    ) -> subprocess.CompletedProcess[str]:
        self._require_command_phase(phase)
        if (
            custody.native_sdk_resources is not None
            and custody.native_sdk_resources.inputs
        ):
            return self._run_packaged_sdk(
                custody,
                phase,
                extra_arguments=extra_arguments,
                package_entrypoint=package_entrypoint,
            )
        before = _call_local_tree_identity(custody.root)
        command = (
            *self._packaged_argv(custody, phase, package_entrypoint),
            *extra_arguments,
        )
        environment = _child_process_environment(self._packaged_environment(custody))
        environment = self._packaged_runtime_environment(
            environment, custody, phase, package_entrypoint
        )
        trace_subprocess(command, cwd=custody.root, environment=environment)
        completed = _call_run_with_tree_kill(
            command,
            cwd=custody.root,
            env=environment,
            text=True,
            timeout=60,
        )
        trace_subprocess(
            command,
            cwd=custody.root,
            environment=environment,
            status=completed.returncode,
            stdout=completed.stdout,
            stderr=completed.stderr,
        )
        if completed.returncode != 0:
            raise LocalStandardLifecycleError(
                f"packaged {phase.value} failed ({completed.returncode}): "
                f"{completed.stderr.strip()}"
            )
        if _call_local_tree_identity(custody.root) != before:
            raise LocalStandardLifecycleError(
                f"packaged {phase.value} mutated immutable package custody"
            )
        return completed

    def _run_packaged_sdk(
        self,
        custody,
        phase,
        *,
        extra_arguments=(),
        package_entrypoint=None,
        strip_smoke=False,
    ):
        with self._packaged_sdk_command(
            custody,
            phase,
            extra_arguments=extra_arguments,
            package_entrypoint=package_entrypoint,
            strip_smoke=strip_smoke,
        ) as scope:
            completed = self._run_with_environment(
                scope.argv, cwd=custody.root, environment=dict(scope.environment)
            )
        completed.native_sdk_execution_identity = scope.evidence_identity
        return completed

    @contextmanager
    def _packaged_sdk_command(
        self,
        custody,
        phase,
        *,
        extra_arguments=(),
        package_entrypoint=None,
        serve=False,
        environment_overrides=(),
        library_oracle=None,
        harness=None,
        strip_smoke=False,
        cwd_override=None,
    ):
        isolated_sdk_environment = load_symbol(
            "literate_ai.adapters.native_sdk_execution", "isolated_sdk_environment"
        )
        prepare_packaged_native_sdk_execution = load_symbol(
            "literate_ai.adapters.native_sdk_package_runtime",
            "prepare_packaged_native_sdk_execution",
        )

        plan = custody.root_plan
        contract = self._contract(plan.component_revision)
        selected = contract
        entrypoint_identity = None
        if contract.is_multi_entrypoint:
            if package_entrypoint is None:
                raise LocalStandardLifecycleError(
                    "packaged SDK launch requires an entrypoint"
                )
            export = self._exports_by_identity[package_entrypoint.source_identity.uri]
            selected = next(
                item
                for item in contract.entrypoint_command_contracts()
                if item.artifact_export.export_id == export.export_id
            )
            entrypoint_identity = selected.entrypoint_identity
        cwd = custody.root if cwd_override is None else Path(cwd_override)
        phase_value = phase.value
        if library_oracle is not None:
            from literate_ai.adapters.native_sdk_library import (
                library_acceptance_command,
            )

            command_identity = self._record_evidence(
                library_acceptance_command(contract, library_oracle)
            )
            binding = self.tool_bindings[
                contract.library_acceptance_toolchain_identity.uri
            ]
            if (
                harness is None
                or harness.read_bytes() != library_oracle.harness_content
            ):
                raise LocalStandardLifecycleError("library acceptance harness changed")
            cwd = harness.parent
            phase_value = "library-acceptance"
        else:
            command = selected.command(phase)
            if ComponentCommandRole.NATIVE_SDK_INPUTS not in command.roles:
                raise LocalStandardLifecycleError(
                    "packaged SDK command has no locked SDK input role"
                )
            command_identity = command.identity
            binding = self.tool_bindings[
                selected.tool_binding(phase).toolchain_identity.uri
            ]
        package = {
            "schema": "literate-ai/native-sdk-package-execution@1",
            "package_plan": custody.package_plan.identity.to_dict(),
            "package_result": custody.package_result.identity.to_dict(),
            "component_build_plan": plan.identity.to_dict(),
            "tree_identity": custody.tree_identity.to_dict(),
        }
        sdk_scope = custody.native_sdk_execution_scope
        if sdk_scope is not None:
            sdk_scope.require_package(custody.package_plan)
            package.update(
                schema="literate-ai/native-sdk-package-execution@2",
                execution_scope=sdk_scope.identity.to_dict(),
            )
        package_identity = canonical_identity(package)

        def require_current():
            self.project_package_custody(custody.package_plan, custody.package_result)
            if sdk_scope is not None:
                sdk_scope.require_package(custody.package_plan)
                sdk_scope.select_bindings(
                    custody.native_sdk_resources.bindings, plan.component_revision
                )

        def authorize(request, runtime):
            now = self.clock()
            return _call_build_authorization(
                authorization_id=f"local-packaged-sdk:{canonical_identity(request.to_dict()).digest}",
                classification_digest=runtime.uri,
                request_digest=canonical_identity(request.to_dict()).uri,
                effective_revision_digest=plan.component_revision.uri,
                actor="local-standard-lifecycle",
                reason="execute the verified package with fresh SDK runtime authority",
                profile=SecurityProfile.CONSTRAINED,
                privileges=request.requested_privileges,
                issued_at=now,
                expires_at=now + timedelta(minutes=5),
            )

        with prepare_packaged_native_sdk_execution(
            custody.native_sdk_resources,
            custody.root,
            plan.component_revision,
            target=contract.artifact_export.target_identity,
            parent=self.object_root,
            require_current=require_current,
            execution_scope=sdk_scope,
        ) as inputs:
            if tuple(
                sorted(
                    (item.binding.identity for item in inputs.values),
                    key=lambda item: item.uri,
                )
            ) != (
                plan.materialization.native_sdk_input_identities
                if sdk_scope is None
                else sdk_scope.input_identities
            ):
                raise LocalStandardLifecycleError(
                    "packaged SDK inputs differ from the build plan"
                )
            if library_oracle is not None:
                from literate_ai.adapters.lifecycle.standard_runtime import (
                    STANDARD_PYTHON_SDK_RUNTIME_DRIVER,
                )

                argv = (
                    *binding.command,
                    "-I",
                    "-B",
                    "-c",
                    STANDARD_PYTHON_SDK_RUNTIME_DRIVER,
                    str(inputs.manifest),
                    str(custody.root),
                    str(harness),
                    "file",
                    "harness",
                )
            else:
                argv = self._packaged_argv(
                    custody,
                    phase,
                    package_entrypoint,
                    native_sdk_manifest=inputs.manifest,
                )
                if serve:
                    argv = direct_service_process_argv(argv)
                elif strip_smoke:
                    if not argv or argv[-1] != LITAI_SMOKE_MODE_FLAG:
                        raise LocalStandardLifecycleError(
                            "packaged SDK product invocation has no smoke argument"
                        )
                    argv = argv[:-1]
            argv = (*argv, *extra_arguments)
            environment = inherited_verbose_environment(
                self._binding_environment(
                    isolated_sdk_environment(self._packaged_environment(custody)),
                    binding,
                )
            )
            environment.update(environment_overrides)
            environment = self._packaged_runtime_environment(
                environment, custody, phase, package_entrypoint
            )
            if serve or library_oracle is not None:
                environment = _child_process_environment(environment)
            with inputs.command_scope(
                argv,
                tool=binding,
                cwd=cwd,
                environment=environment,
                source_identity=plan.request.source_tree_identity,
                phase=phase_value,
                command_identity=command_identity,
                command_contract_identity=contract.identity,
                entrypoint_identity=entrypoint_identity,
                package_identity=package_identity,
                authorize=authorize,
                clock=self.clock,
                record=self._record_evidence,
            ) as scope:
                try:
                    yield scope
                finally:
                    if library_oracle is not None and (
                        harness.read_bytes() != library_oracle.harness_content
                    ):
                        raise LocalStandardLifecycleError(
                            "library acceptance harness changed"
                        )
            self._record_evidence(package)
            if sdk_scope is not None:
                self._record_evidence(sdk_scope.to_dict())
                for owner_plan in sdk_scope.plans:
                    self._record_evidence(owner_plan.to_dict())
            self._record_evidence(_local_tree_document(custody.root))
            self._record_evidence(plan.to_dict())

    @contextmanager
    def _packaged_service_command(
        self, custody, package_entrypoint, *, arguments, environment
    ):
        NativeSdkCommandScope = load_symbol(
            "literate_ai.adapters.native_sdk_execution", "NativeSdkCommandScope"
        )

        resources = getattr(custody, "native_sdk_resources", None)
        if resources is not None and resources.inputs:
            with self._packaged_sdk_command(
                custody,
                ComponentCommandPhase.EXECUTE,
                package_entrypoint=package_entrypoint,
                serve=True,
                extra_arguments=arguments,
                environment_overrides=environment,
            ) as scope:
                yield scope
            return
        command = (
            *self._packaged_service_argv(custody, package_entrypoint),
            *arguments,
        )
        child_environment = self._packaged_environment(custody)
        child_environment.update(environment)
        child_environment = self._packaged_runtime_environment(
            child_environment,
            custody,
            ComponentCommandPhase.EXECUTE,
            package_entrypoint,
        )
        yield NativeSdkCommandScope(
            command, _child_process_environment(child_environment)
        )

    def test_root_integration(
        self,
        component_lock: ComponentLock,
        execution_plan: ComponentExecutionPlan,
        project_build_plan: StandardProjectBuildPlan,
        package_plan: PackagePlan,
        package_result: PackageResult,
    ) -> ContentIdentity:
        self._require_command_phase(ComponentCommandPhase.TEST)
        del execution_plan, project_build_plan
        custody = self.project_package_custody(package_plan, package_result)
        root_revision = getattr(component_lock, "root_revision", None)
        root_contract = self.contracts.get(getattr(root_revision, "uri", ""))
        if (
            root_contract is not None
            and root_contract.is_library
            and root_contract.native_layout is not None
        ):
            return self._record_evidence(
                {
                    "schema": "literate-ai/packaged-library-root-integration@1",
                    "package_plan_identity": package_plan.identity.uri,
                    "package_result_identity": package_result.identity.uri,
                    "package_tree_identity": custody.tree_identity.uri,
                    "generated_test_suite_identity": (
                        custody.generated_test_suite.content_identity
                    ),
                    "status": "independent-consumer-required",
                }
            )
        if len(package_plan.entrypoints) > 1:
            observations = []
            for entrypoint in package_plan.entrypoints:
                completed = self._run_packaged(
                    custody,
                    ComponentCommandPhase.TEST,
                    package_entrypoint=entrypoint,
                )
                self._parse_generated_test_observation(
                    completed.stdout, custody.generated_test_suite
                )
                observations.append(
                    {
                        "deployment_unit": entrypoint.deployment_unit,
                        "entrypoint_identity": entrypoint.source_identity.uri,
                        "observation_identity": self._process_observation(
                            completed,
                            phase=(
                                "packaged-root-generated-test:"
                                f"{entrypoint.deployment_unit or entrypoint.name}"
                            ),
                            plan_identity=package_plan.identity,
                        ).uri,
                    }
                )
            return self._record_evidence(
                {
                    "schema": "literate-ai/multi-entrypoint-root-integration@1",
                    "package_plan_identity": package_plan.identity.uri,
                    "entrypoints": observations,
                }
            )
        completed = self._run_packaged(custody, ComponentCommandPhase.TEST)
        try:
            value = json.loads(completed.stdout)
        except (json.JSONDecodeError, TypeError) as exc:
            raise LocalStandardLifecycleError(
                "packaged root integration test emitted invalid JSON"
            ) from exc
        cases = value.get("cases") if isinstance(value, dict) else None
        observed = {
            item.get("case_id")
            for item in cases or ()
            if isinstance(item, dict)
            and set(item) == {"case_id", "outcome"}
            and item.get("outcome") == "passed"
        }
        if (
            not isinstance(value, dict)
            or set(value) != {"schema", "cases"}
            or value.get("schema") != "literate-ai/generated-test-results@1"
            or not isinstance(cases, list)
            or len(observed) != len(cases)
            or observed != set(custody.generated_test_suite.case_ids)
        ):
            raise LocalStandardLifecycleError(
                "packaged root integration test did not pass every exact generated case"
            )
        return self._process_observation(
            completed,
            phase="packaged-root-generated-test",
            plan_identity=package_plan.identity,
        )

    def execute_packaged_project(
        self,
        component_lock: ComponentLock,
        execution_plan: ComponentExecutionPlan,
        project_build_plan: StandardProjectBuildPlan,
        package_plan: PackagePlan,
        package_result: PackageResult,
    ) -> ContentIdentity:
        self._require_command_phase(ComponentCommandPhase.EXECUTE)
        del execution_plan, project_build_plan
        root_revision = getattr(component_lock, "root_revision", None)
        root_contract = self.contracts.get(getattr(root_revision, "uri", ""))
        if (
            root_contract is not None
            and root_contract.is_library
            and root_contract.native_layout is not None
        ):
            custody = self.project_package_custody(package_plan, package_result)
            return self._record_evidence(
                {
                    "schema": "literate-ai/packaged-library-execution@1",
                    "package_plan_identity": package_plan.identity.uri,
                    "package_result_identity": package_result.identity.uri,
                    "package_tree_identity": custody.tree_identity.uri,
                    "status": "not-applicable-no-entrypoint",
                }
            )
        if len(package_plan.entrypoints) > 1:
            custody = self.project_package_custody(package_plan, package_result)
            observations = []
            stdout_by_unit: dict[str, str] = {}
            for entrypoint in package_plan.entrypoints:
                unit = entrypoint.deployment_unit or entrypoint.name
                if entrypoint.kind in {
                    NATIVE_CLI_ENTRYPOINT_KIND,
                    PERSISTENT_SERVICE_ENTRYPOINT_KIND,
                    WEB_APPLICATION_ENTRYPOINT_KIND,
                }:
                    observations.append(
                        {
                            "deployment_unit": unit,
                            "entrypoint_identity": entrypoint.source_identity.uri,
                            "owner": "independent-acceptance",
                            "status": "deferred",
                        }
                    )
                    continue
                completed = self._run_packaged(
                    custody,
                    ComponentCommandPhase.EXECUTE,
                    package_entrypoint=entrypoint,
                )
                if not completed.stdout.strip():
                    raise LocalStandardLifecycleError(
                        f"packaged entrypoint {unit!r} produced no observable output"
                    )
                stdout_by_unit[unit] = completed.stdout.strip()
                observations.append(
                    {
                        "deployment_unit": unit,
                        "entrypoint_identity": entrypoint.source_identity.uri,
                        "observation_identity": self._process_observation(
                            completed,
                            phase=f"packaged-project-execution:{unit}",
                            plan_identity=package_plan.identity,
                        ).uri,
                        "status": "executed",
                    }
                )
            self.project_execution_stdout[package_result.identity.uri] = json.dumps(
                stdout_by_unit, sort_keys=True, separators=(",", ":")
            )
            return self._record_evidence(
                {
                    "schema": "literate-ai/multi-entrypoint-packaged-execution@1",
                    "package_plan_identity": package_plan.identity.uri,
                    "package_result_identity": package_result.identity.uri,
                    "entrypoints": observations,
                }
            )
        if len(package_plan.entrypoints) == 1 and package_plan.entrypoints[0].kind in {
            NATIVE_CLI_ENTRYPOINT_KIND,
            PERSISTENT_SERVICE_ENTRYPOINT_KIND,
        }:
            entrypoint_kind = package_plan.entrypoints[0].kind
            return self._record_evidence(
                {
                    "schema": "literate-ai/packaged-execution-deferred@1",
                    "entrypoint_kind": entrypoint_kind,
                    "package_plan_identity": package_plan.identity.uri,
                    "package_result_identity": package_result.identity.uri,
                    "owner": "independent-acceptance",
                }
            )
        custody = self.project_package_custody(package_plan, package_result)
        completed = self._run_packaged(custody, ComponentCommandPhase.EXECUTE)
        if not completed.stdout.strip():
            raise LocalStandardLifecycleError(
                "packaged application execution produced no observable output"
            )
        self.project_execution_stdout[package_result.identity.uri] = (
            completed.stdout.strip()
        )
        return self._process_observation(
            completed,
            phase="packaged-project-execution",
            plan_identity=package_plan.identity,
        )
