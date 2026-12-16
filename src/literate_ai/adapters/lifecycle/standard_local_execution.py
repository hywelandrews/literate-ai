"""Execution authority, scoped/transferred execution, and stage acceptance."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta

from literate_ai._lazy import load_symbol, load_symbols
from literate_ai.application.standard_project_lifecycle import (
    StandardComponentBuildPlan,
)
from literate_ai.contracts import (
    StandardBuildEvidence,
    StandardComponentAcceptanceEvidence,
    StandardEntrypointExecutionEvidence,
    StandardExecutionEvidence,
)
from literate_ai.contracts.executable_components import (
    ArtifactExport,
    ComponentCommandContract,
    ComponentCommandPhase,
)
from literate_ai.contracts.identity import ContentIdentity, canonical_identity
from literate_ai.contracts.standard_execution_inputs import (
    StandardExecutionAuthority,
    StandardExecutionInputScope,
    standard_execution_request,
    standard_execution_runtime_identity,
)
from literate_ai.security import SecurityProfile

from .standard_local_types import (
    LocalStandardLifecycleError,
    _call_build_authorization,
    _call_local_tree_identity,
    _call_path_is_link_or_reparse,
    _directory_export_bytes,
)


class _StandardLocalExecutionMixin:
    """Execution authority, scoped/transferred execution, and stage acceptance."""

    def admit_transferred_execution(
        self,
        *,
        plan,
        exports,
        evidence,
        records,
        admission_guard,
        scope=None,
        provider_artifacts=None,
    ) -> StandardExecutionEvidence:
        """Publish verified EXECUTE custody and stdout without local execution."""
        from literate_ai.adapters.action_build_limits import (
            MAX_BUILD_EVIDENCE_BYTES,
            MAX_BUILD_EVIDENCE_RECORDS,
        )
        from literate_ai.adapters.qualification_capture import (
            QualificationEvidenceReader,
        )
        from literate_ai.adapters.standard_execution_admission import (
            verify_transferred_execution,
        )

        if not callable(admission_guard) or not isinstance(
            evidence, StandardExecutionEvidence
        ):
            raise TypeError(
                "transferred EXECUTE requires typed evidence and a live guard"
            )
        if scope is not None and not isinstance(scope, StandardExecutionInputScope):
            raise TypeError("transferred EXECUTE scope must be typed")
        self.retained_evidence_records()
        admission_guard()
        inputs = self.build_execution_inputs(plan)
        build = self.build_evidence_for_test(plan, exports)
        custody = self.source_trees.evidence(plan.request.source_tree_identity)
        contract = self._contract(plan.component_revision)
        providers = (
            self._intent_artifacts_for_plan(plan)
            if provider_artifacts is None and scope is None
            else provider_artifacts
        )
        if not isinstance(providers, tuple) or any(
            not isinstance(item, ArtifactExport) for item in providers
        ):
            raise TypeError("transferred EXECUTE requires exact provider artifacts")
        reader = QualificationEvidenceReader(
            records,
            max_bytes=MAX_BUILD_EVIDENCE_BYTES,
            max_records=MAX_BUILD_EVIDENCE_RECORDS,
        )
        stdout = verify_transferred_execution(
            reader,
            plan=plan,
            build=build,
            source_custody=custody,
            contract=contract,
            evidence=evidence,
            scope=scope,
            provider_artifacts=providers,
            now=self.clock(),
        )
        self._require_execution_authority(
            evidence.execution_authority,
            providers,
            at=evidence.execution_authorized_at,
        )
        for identity, content in records:
            self.retain_evidence_record(identity, content)
        admission_guard()
        if (
            self.build_execution_inputs(plan) != inputs
            or self.build_evidence_for_test(plan, exports) != build
            or self.source_trees.evidence(plan.request.source_tree_identity) != custody
            or self._contract(plan.component_revision) != contract
        ):
            raise LocalStandardLifecycleError("transferred EXECUTE authority changed")
        if scope is None and self._intent_artifacts_for_plan(plan) != providers:
            raise LocalStandardLifecycleError("transferred EXECUTE providers changed")
        self._require_execution_authority(
            evidence.execution_authority,
            providers,
            at=evidence.execution_authorized_at,
        )
        admission_guard()
        self._execution_evidence[evidence.identity.uri] = evidence
        self.execution_stdout[plan.component_revision.uri] = stdout
        return evidence

    def authorize_execution_inputs(
        self, plan: StandardComponentBuildPlan, scope: StandardExecutionInputScope
    ) -> StandardExecutionAuthority:
        contract = self._contract(plan.component_revision)
        runtime = standard_execution_runtime_identity(contract)
        request = standard_execution_request(
            scope, plan.request.source_tree_identity, contract.identity, runtime
        )
        now = self.clock()
        grant = _call_build_authorization(
            authorization_id=f"local-execute:{canonical_identity(request.to_dict()).digest}",
            classification_digest=scope.identity.uri,
            request_digest=canonical_identity(request.to_dict()).uri,
            effective_revision_digest=scope.component_revision.uri,
            actor="local-standard-lifecycle",
            reason="execute configured commands with exact admitted provider inputs",
            profile=SecurityProfile.CONSTRAINED,
            privileges=request.requested_privileges,
            issued_at=now,
            expires_at=now + timedelta(minutes=5),
        )
        return StandardExecutionAuthority(
            scope, plan.request.source_tree_identity, contract.identity, runtime, grant
        )

    def execute_scoped(
        self,
        plan: StandardComponentBuildPlan,
        exports: tuple[ArtifactExport, ...],
        scope: StandardExecutionInputScope,
        provider_artifacts: tuple[ArtifactExport, ...],
    ) -> StandardExecutionEvidence:
        """Execute admitted late inputs without changing compilation provenance."""
        self._require_command_phase(ComponentCommandPhase.EXECUTE)
        if (
            not isinstance(scope, StandardExecutionInputScope)
            or scope.build_plan_identity != plan.identity
            or scope.component_revision != plan.component_revision
            or scope.build_provider_artifact_identities
            != plan.provider_artifact_identities
            or set(scope.export_identities) != {item.identity for item in exports}
            or not isinstance(provider_artifacts, tuple)
            or any(not isinstance(item, ArtifactExport) for item in provider_artifacts)
            or tuple(item.identity for item in provider_artifacts)
            != scope.provider_artifact_identities
            or self._build_evidence_for_exports(exports).build_plan_identity
            != plan.identity
        ):
            raise LocalStandardLifecycleError(
                "execution scope differs from exact build and provider inputs"
            )
        authority = self.authorize_execution_inputs(plan, scope)
        contract = self._contract(plan.component_revision)
        if (
            not isinstance(authority, StandardExecutionAuthority)
            or authority.input_scope != scope
            or authority.source_tree_identity != plan.request.source_tree_identity
            or authority.command_contract_identity != contract.identity
            or authority.runtime_identity
            != standard_execution_runtime_identity(contract)
        ):
            raise LocalStandardLifecycleError(
                "execution authority differs from current inputs and commands"
            )
        self._require_execution_authority(authority, provider_artifacts)
        self._record_evidence(contract.to_dict())
        self._record_evidence(scope.to_dict())
        self._record_evidence(authority.to_dict())
        return self._execute_with_inputs(plan, exports, provider_artifacts, authority)

    def _require_execution_authority(
        self,
        authority: StandardExecutionAuthority | None,
        providers: tuple[ArtifactExport, ...],
        *,
        at: datetime | None = None,
    ) -> datetime | None:
        """Check the grant at ``at`` (default now); return the time checked."""
        if authority is None:
            return None
        checked = self.clock() if at is None else at
        authority.require_valid(now=checked)
        if (
            self._checked_runtime_execution_plan() is not None
            and authority.input_scope.execution_plan_identity
            != self._runtime_execution_plan_identity
        ):
            raise LocalStandardLifecycleError("execution authority names another plan")
        if (
            tuple(item.identity for item in providers)
            != authority.input_scope.provider_artifact_identities
        ):
            raise LocalStandardLifecycleError("execution provider inputs changed")
        pending = list(providers)
        scheduled = {item.identity for item in providers}
        while pending:
            item = pending.pop()
            if self._exports_by_identity.get(item.identity.uri) != item:
                raise LocalStandardLifecycleError(
                    "execution provider has no exact local custody"
                )
            root = self._artifact_paths.get(item.identity.uri)
            if root is None or _call_path_is_link_or_reparse(root):
                raise LocalStandardLifecycleError(
                    "execution provider custody is unsafe"
                )
            export_path = root / item.export_id
            if _call_path_is_link_or_reparse(export_path) or not export_path.exists():
                raise LocalStandardLifecycleError(
                    "execution provider custody is unsafe"
                )
            if export_path.resolve(strict=True).parent != root.resolve(strict=True):
                raise LocalStandardLifecycleError(
                    "execution provider escaped its custody root"
                )
            content = (
                _directory_export_bytes(export_path)
                if export_path.is_dir()
                else export_path.read_bytes()
                if export_path.is_file()
                else None
            )
            if (
                content is None
                or len(content) != item.blob.size
                or hashlib.sha256(content).hexdigest() != item.blob.digest
            ):
                raise LocalStandardLifecycleError(
                    "artifact blob changed after admission"
                )
            for identity in item.dependency_artifact_identities:
                dependency = self._exports_by_identity.get(identity.uri)
                if dependency is None or dependency.identity != identity:
                    raise LocalStandardLifecycleError(
                        "execution provider closure is incomplete"
                    )
                if identity not in scheduled:
                    if len(scheduled) >= 16384:
                        raise LocalStandardLifecycleError(
                            "execution provider closure is oversized"
                        )
                    scheduled.add(identity)
                    pending.append(dependency)
        return checked

    def execute(
        self, plan: StandardComponentBuildPlan, exports: tuple[ArtifactExport, ...]
    ) -> StandardExecutionEvidence:
        self._require_command_phase(ComponentCommandPhase.EXECUTE)
        return self._execute_with_inputs(
            plan, exports, self._intent_artifacts_for_plan(plan), None
        )

    def _execute_with_inputs(
        self,
        plan: StandardComponentBuildPlan,
        exports: tuple[ArtifactExport, ...],
        providers: tuple[ArtifactExport, ...],
        authority: StandardExecutionAuthority | None,
    ) -> StandardExecutionEvidence:
        contract = self._contract(plan.component_revision)
        if contract.is_multi_entrypoint:
            return self._execute_multiple_entrypoints(
                plan, exports, contract, providers, authority
            )
        artifact = self._artifact_paths[exports[0].identity.uri]
        before = _call_local_tree_identity(artifact)
        source = self.source_trees.resolve(plan.request.source_tree_identity)
        try:
            self._require_execution_authority(authority, providers)
            result = self._run_locked(
                contract,
                ComponentCommandPhase.EXECUTE,
                source_root=source,
                object_root=artifact,
                artifact_root=artifact,
                export_path=artifact / contract.artifact_export.export_id,
                providers=providers,
            )
            authorized_at = self._require_execution_authority(authority, providers)
        except Exception as error:
            self._record_failure_diagnostic(
                plan.component_revision.uri, f"{type(error).__name__}: {error}"
            )
            raise
        if _call_local_tree_identity(artifact) != before:
            raise LocalStandardLifecycleError(
                "execution command mutated the built artifact"
            )
        self.execution_stdout[plan.component_revision.uri] = result.stdout.strip()
        build = self._build_evidence_for_exports(exports)
        runtime_identity = self._phase_runner_identity(
            contract, ComponentCommandPhase.EXECUTE
        )
        execution_contract_identity = contract.command(
            ComponentCommandPhase.EXECUTE
        ).identity
        evidence = StandardExecutionEvidence(
            execution_authority=authority,
            execution_authorized_at=authorized_at,
            component_revision=plan.component_revision,
            build_evidence_identity=build.identity,
            provider_artifact_identities=tuple(
                sorted((item.identity for item in providers), key=lambda item: item.uri)
            ),
            export_identities=build.export_identities,
            root_export_identity=exports[0].identity,
            execution_contract_identity=execution_contract_identity,
            runtime_identity=runtime_identity,
            artifact_custody_identity=build.artifact_custody_identity,
            observation_identity=self._process_observation(
                result,
                phase="execute",
                plan_identity=plan.identity,
                execution_authority=authority,
            ),
            stdout_identity=self._record_evidence(result.stdout),
            stderr_identity=self._record_evidence(result.stderr),
            exit_code=result.returncode,
        )
        if self._evidence_recorder is not None:
            self._record_evidence(evidence.to_dict())
            for unit in evidence.entrypoint_evidence or ():
                self._record_evidence(unit.to_dict())
        self._execution_evidence[evidence.identity.uri] = evidence
        return evidence

    def _execute_multiple_entrypoints(
        self,
        plan: StandardComponentBuildPlan,
        exports: tuple[ArtifactExport, ...],
        contract: ComponentCommandContract,
        providers: tuple[ArtifactExport, ...],
        authority: StandardExecutionAuthority | None,
    ) -> StandardExecutionEvidence:
        by_export_id = {item.export_id: item for item in exports}
        entrypoints = tuple(
            sorted(
                contract.entrypoint_command_contracts(),
                key=lambda item: item.deployment_unit,
            )
        )
        if set(by_export_id) != {
            item.artifact_export.export_id for item in entrypoints
        }:
            raise LocalStandardLifecycleError(
                "multi-entrypoint execution requires every and only declared export"
            )
        artifact_roots = {
            self._artifact_paths[item.identity.uri].resolve(strict=True)
            for item in exports
        }
        if len(artifact_roots) != 1:
            raise LocalStandardLifecycleError(
                "multi-entrypoint exports do not share one artifact custody root"
            )
        artifact = next(iter(artifact_roots))
        before = _call_local_tree_identity(artifact)
        source = self.source_trees.resolve(plan.request.source_tree_identity)
        units: list[StandardEntrypointExecutionEvidence] = []
        stdout_by_unit: dict[str, str] = {}
        stderr_by_unit: dict[str, str] = {}
        for entrypoint in entrypoints:
            export = by_export_id[entrypoint.artifact_export.export_id]
            try:
                self._require_execution_authority(authority, providers)
                result = self._run_locked(
                    contract,
                    ComponentCommandPhase.EXECUTE,
                    source_root=source,
                    object_root=artifact,
                    artifact_root=artifact,
                    export_path=artifact / export.export_id,
                    providers=providers,
                    entrypoint_contract=entrypoint,
                )
                authorized_at = self._require_execution_authority(authority, providers)
            except Exception as error:
                self._record_failure_diagnostic(
                    plan.component_revision.uri,
                    f"{type(error).__name__}: {error}",
                )
                raise
            stdout_by_unit[entrypoint.deployment_unit] = result.stdout
            stderr_by_unit[entrypoint.deployment_unit] = result.stderr
            units.append(
                StandardEntrypointExecutionEvidence(
                    entrypoint_identity=entrypoint.entrypoint_identity,
                    deployment_unit=entrypoint.deployment_unit,
                    export_identity=export.identity,
                    execution_contract_identity=entrypoint.command(
                        ComponentCommandPhase.EXECUTE
                    ).identity,
                    runtime_identity=entrypoint.tool_binding(
                        ComponentCommandPhase.EXECUTE
                    ).toolchain_identity,
                    observation_identity=self._process_observation(
                        result,
                        phase=f"execute:{entrypoint.deployment_unit}",
                        plan_identity=plan.identity,
                        execution_authority=authority,
                    ),
                    stdout_identity=self._record_evidence(result.stdout),
                    stderr_identity=self._record_evidence(result.stderr),
                    exit_code=result.returncode,
                )
            )
        if _call_local_tree_identity(artifact) != before:
            raise LocalStandardLifecycleError(
                "execution command mutated the built artifact"
            )
        units_tuple = tuple(units)
        self.execution_stdout[plan.component_revision.uri] = json.dumps(
            {name: value.strip() for name, value in sorted(stdout_by_unit.items())},
            sort_keys=True,
            separators=(",", ":"),
        )
        build = self._build_evidence_for_exports(exports)
        root_export = by_export_id[contract.artifact_export.export_id]
        evidence = StandardExecutionEvidence(
            execution_authority=authority,
            execution_authorized_at=authorized_at,
            component_revision=plan.component_revision,
            build_evidence_identity=build.identity,
            provider_artifact_identities=tuple(
                sorted((item.identity for item in providers), key=lambda item: item.uri)
            ),
            export_identities=build.export_identities,
            root_export_identity=root_export.identity,
            execution_contract_identity=self._record_evidence(
                {
                    "schema": "literate-ai/multi-entrypoint-execution-contract@1",
                    "entrypoint_evidence": [item.identity.uri for item in units_tuple],
                }
            ),
            runtime_identity=self._record_evidence(
                {
                    "schema": "literate-ai/multi-entrypoint-runtime@1",
                    "runtimes": sorted(
                        {item.runtime_identity.uri for item in units_tuple}
                    ),
                }
            ),
            artifact_custody_identity=build.artifact_custody_identity,
            observation_identity=self._record_evidence(
                {
                    "schema": "literate-ai/multi-entrypoint-execution-observation@1",
                    "entrypoint_evidence": [item.identity.uri for item in units_tuple],
                }
            ),
            stdout_identity=self._record_evidence(stdout_by_unit),
            stderr_identity=self._record_evidence(stderr_by_unit),
            exit_code=0,
            entrypoint_evidence=units_tuple,
        )
        if self._evidence_recorder is not None:
            self._record_evidence(evidence.to_dict())
            for unit in evidence.entrypoint_evidence or ():
                self._record_evidence(unit.to_dict())
        self._execution_evidence[evidence.identity.uri] = evidence
        return evidence

    def _build_evidence_for_exports(
        self, exports: tuple[ArtifactExport, ...]
    ) -> StandardBuildEvidence:
        identities = tuple(item.identity for item in exports)
        for evidence in self._build_evidence.values():
            if evidence.export_identities == identities:
                return evidence
        raise LocalStandardLifecycleError("built exports have no strict build evidence")

    def _phase_runner_identity(
        self, contract: ComponentCommandContract, phase: ComponentCommandPhase
    ) -> ContentIdentity:
        return contract.tool_binding(phase).toolchain_identity

    def _intent_artifacts_for_plan(
        self, plan: StandardComponentBuildPlan
    ) -> tuple[ArtifactExport, ...]:
        by_identity = {
            item.identity.uri: item
            for values in self._intent_artifacts.values()
            for item in values
        }
        return tuple(
            by_identity[item.uri] for item in plan.provider_artifact_identities
        )

    def accept(
        self,
        plan: StandardComponentBuildPlan,
        test_identity: ContentIdentity,
        execution_identity: ContentIdentity,
    ) -> StandardComponentAcceptanceEvidence:
        try:
            generated_tests = self._test_evidence[test_identity.uri]
            execution = self._execution_evidence[execution_identity.uri]
            build = self._build_evidence[generated_tests.build_evidence_identity.uri]
        except KeyError as exc:
            raise LocalStandardLifecycleError(
                "acceptance inputs have no strict stage evidence"
            ) from exc
        source_custody = self.source_trees.evidence(plan.request.source_tree_identity)
        evidence = StandardComponentAcceptanceEvidence(
            component_revision=plan.component_revision,
            source_generation_identity=source_custody.source_generation_identity,
            generated_test_suite_identity=ContentIdentity.parse_uri(
                source_custody.generated_test_suite.content_identity
            ),
            build=build,
            generated_tests=generated_tests,
            execution=execution,
            acceptance_policy_identity=self._record_evidence(
                {
                    "schema": "literate-ai/local-standard-acceptance-policy@1",
                    "requires": ["build", "generated-tests", "execution"],
                }
            ),
        )
        if self._evidence_recorder is not None:
            self._record_evidence(evidence.to_dict())
        return evidence

    def acceptance_stage_evidence(self, plan, test_identity, execution_identity):
        """Read the exact registered stages without composing acceptance."""
        self.build_execution_inputs(plan)
        try:
            tests = self._test_evidence[test_identity.uri]
            execution = self._execution_evidence[execution_identity.uri]
            build = self._build_evidence[tests.build_evidence_identity.uri]
        except KeyError as exc:
            raise LocalStandardLifecycleError(
                "ACCEPT requires registered stages"
            ) from exc
        if (
            self.build_evidence_for_test(plan, build.exports) != build
            or execution.build_evidence_identity != build.identity
            or tests.component_revision != plan.component_revision
            or execution.component_revision != plan.component_revision
            or tests.export_identities != build.export_identities
            or execution.export_identities != build.export_identities
        ):
            raise LocalStandardLifecycleError("ACCEPT registered stages differ")
        return build, tests, execution

    def admit_transferred_acceptance(
        self,
        *,
        plan,
        test_identity,
        execution_identity,
        generation_plan,
        evidence,
        records,
        admission_guard,
    ) -> StandardComponentAcceptanceEvidence:
        """Admit acceptance only for exact current controller stage custody."""
        _capture_files, _verify_files = load_symbols(
            "literate_ai.adapters.action_build_result",
            "_capture_files",
            "_verify_files",
        )
        verify_accepted_component_records = load_symbol(
            "literate_ai.adapters.action_provider_build",
            "verify_accepted_component_records",
        )

        if not callable(admission_guard) or not isinstance(
            evidence, StandardComponentAcceptanceEvidence
        ):
            raise TypeError(
                "transferred ACCEPT requires typed evidence and a live guard"
            )
        self.retained_evidence_records()
        admission_guard()
        inputs = self.build_execution_inputs(plan)
        source = self.source_trees.evidence(plan.request.source_tree_identity)
        contract = self._contract(plan.component_revision)
        try:
            tests = self._test_evidence[test_identity.uri]
            execution = self._execution_evidence[execution_identity.uri]
        except KeyError as exc:
            raise LocalStandardLifecycleError(
                "ACCEPT requires registered TEST and EXECUTE evidence"
            ) from exc
        build = self.build_evidence_for_test(plan, evidence.build.exports)
        if (
            evidence.component_revision != plan.component_revision
            or evidence.build != build
            or evidence.generated_tests != tests
            or evidence.execution != execution
            or evidence.source_generation_identity != source.source_generation_identity
            or evidence.generated_test_suite_identity
            != ContentIdentity.parse_uri(source.generated_test_suite.content_identity)
        ):
            raise LocalStandardLifecycleError(
                "transferred ACCEPT stage custody differs"
            )

        def current():
            admission_guard()
            if (
                self.build_execution_inputs(plan) != inputs
                or self.build_evidence_for_test(plan, build.exports) != build
                or self._test_evidence.get(test_identity.uri) != tests
                or self._execution_evidence.get(execution_identity.uri) != execution
                or self.source_trees.evidence(plan.request.source_tree_identity)
                != source
                or self._contract(plan.component_revision) != contract
            ):
                raise LocalStandardLifecycleError(
                    "transferred ACCEPT authority changed"
                )

        reader = verify_accepted_component_records(
            records,
            evidence,
            self.source_trees.validation_inputs(plan.request.source_tree_identity),
            generation_plan,
        )
        current()
        roots = {self.artifact_path(item).parent for item in build.exports}
        if len(roots) != 1:
            raise LocalStandardLifecycleError("ACCEPT artifact roots differ")
        files, custody = _capture_files(roots.pop(), current)
        _verify_files(files, build, reader)
        for identity, content in records:
            self.retain_evidence_record(identity, content)
        current()
        custody.require_unchanged()
        return evidence
