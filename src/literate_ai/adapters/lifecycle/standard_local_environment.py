"""Capability environments, host process execution, and evidence retention ports."""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path

from literate_ai._lazy import load_symbol
from literate_ai.application.standard_project_lifecycle import (
    StandardComponentBuildPlan,
)
from literate_ai.contracts import DependencyKind
from literate_ai.contracts.executable_components import (
    ArtifactExport,
    ComponentCommandPhase,
    ComponentExecutionPlan,
)
from literate_ai.contracts.identity import ContentIdentity, canonical_identity
from literate_ai.contracts.product_json import product_json_bytes, product_json_identity
from literate_ai.contracts.standard_execution_inputs import StandardExecutionAuthority
from literate_ai.diagnostics import inherited_verbose_environment, trace_subprocess

from .standard_local_types import (
    LocalComponentToolBinding,
    LocalStandardLifecycleError,
    _call_run_with_tree_kill,
)


class _StandardLocalEnvironmentMixin:
    """Capability environments, host process execution, and evidence retention ports."""

    def _provider_materials(
        self,
        providers: tuple[ArtifactExport, ...],
        *,
        consumer_plan: StandardComponentBuildPlan | None = None,
    ) -> tuple[dict[str, object], ...]:
        pending = list(providers)
        closure: dict[str, ArtifactExport] = {}
        while pending:
            item = pending.pop()
            if item.identity.uri in closure:
                continue
            closure[item.identity.uri] = item
            pending.extend(
                self._exports_by_identity[dependency.uri]
                for dependency in item.dependency_artifact_identities
            )
        bindings = ()
        if consumer_plan is not None:
            if not isinstance(consumer_plan, StandardComponentBuildPlan):
                raise LocalStandardLifecycleError(
                    "provider materials require a typed BUILD plan"
                )
            revision = consumer_plan.component_revision.uri
            inputs = self._plan_inputs_by_revision.get(revision)
            if inputs is None:
                # Provider-free and non-library compatibility callers have no
                # import bindings. A library never acquires intent from history.
                if any(
                    self._contract(item.component_revision).is_library
                    for item in providers
                ):
                    raise LocalStandardLifecycleError(
                        "provider materials lack current BUILD intent"
                    )
            else:
                if (
                    self._plans_by_revision.get(revision) != consumer_plan
                    or tuple(item.identity for item in providers)
                    != inputs.intent.provider_artifact_identities
                ):
                    raise LocalStandardLifecycleError(
                        "provider materials differ from current BUILD intent"
                    )
                bindings = self.library_consumer_bindings(inputs.intent)
        materials = []
        for item in sorted(closure.values(), key=lambda value: value.export_id):
            value: dict[str, object] = {
                "export_id": item.export_id,
                "blob": item.blob.to_dict(),
                "role": item.role,
                "abi_identity": item.abi_identity.uri,
                "target_identity": item.target_identity.uri,
                "source_tree_identity": item.source_tree_identity.uri,
                "toolchain_identity": item.toolchain_identity.uri,
            }
            item_bindings = tuple(
                binding.to_dict()
                for binding in bindings
                if binding.artifact_identity == item.identity
            )
            if item_bindings:
                value["library_consumer_bindings"] = list(item_bindings)
            materials.append(value)
        return tuple(materials)

    def _environment(self, providers: tuple[ArtifactExport, ...]) -> dict[str, str]:
        environment = dict(os.environ)
        environment.update(self._provider_environment_values(providers))
        controlled = {
            name: value
            for name, value in environment.items()
            if name.casefold() not in {"pythonpath", "litai_compiler_cache_tool"}
        }
        controlled_node_environment = load_symbol(
            "literate_ai.adapters.builders.javascript", "controlled_node_environment"
        )
        return controlled_node_environment(controlled)

    def _checked_runtime_execution_plan(self) -> ComponentExecutionPlan | None:
        plan = self._runtime_execution_plan
        if (
            (plan is None) != (self._runtime_execution_plan_identity is None)
            or plan is not None
            and (
                not isinstance(plan, ComponentExecutionPlan)
                or plan.identity != self._runtime_execution_plan_identity
            )
        ):
            raise LocalStandardLifecycleError("runtime execution plan changed")
        return plan

    def _runtime_capability_environment(
        self,
        environment: dict[str, str],
        providers: tuple[ArtifactExport, ...],
        component_revision: ContentIdentity | None,
        phase: ComponentCommandPhase | None,
    ) -> dict[str, str]:
        """Name existing admitted inputs; this projection grants no authority."""
        if (
            phase is not ComponentCommandPhase.EXECUTE
            or self._checked_runtime_execution_plan() is None
        ):
            return environment
        return self._declared_capability_environment(
            environment,
            providers,
            component_revision,
            phase,
            self._provider_environment_values(providers),
        )

    def _declared_capability_environment(
        self,
        environment: dict[str, str],
        providers: tuple[ArtifactExport, ...],
        component_revision: ContentIdentity | None,
        phase: ComponentCommandPhase | None,
        values: dict[str, str],
    ) -> dict[str, str]:
        """Project names only from paths resolved by the owning custody adapter."""
        if phase is not ComponentCommandPhase.EXECUTE:
            return environment
        plan = self._checked_runtime_execution_plan()
        if plan is None:
            return environment
        if component_revision not in {
            item.component_revision for item in plan.generation_plans
        }:
            raise LocalStandardLifecycleError("runtime consumer is outside its plan")
        # Caller/tool variables cannot impersonate a locked runtime capability.
        result = {
            name: value
            for name, value in environment.items()
            if not name.casefold().startswith("litai_capability_")
        }
        primary_owners = {
            binding[0]: export_id
            for export_id, binding in self.provider_environment.items()
            if binding[0] in values
        }
        result.update(
            (name, value)
            for name, value in values.items()
            if name.startswith("LITAI_CAPABILITY_")
        )
        aliases: dict[str, tuple[ContentIdentity, str]] = {}
        seen = set()
        for action in plan.action_plans:
            for edge in action.dependency_edges:
                if (
                    edge.kind is not DependencyKind.RUNTIME
                    or edge.consumer_revision != component_revision
                    or edge.identity in seen
                ):
                    continue
                seen.add(edge.identity)
                local = edge.capability.rsplit(".", 1)[-1]
                name = "LITAI_CAPABILITY_" + local.upper().replace("-", "_")
                if re.fullmatch(r"LITAI_CAPABILITY_[A-Z0-9_]+", name) is None:
                    raise LocalStandardLifecycleError("capability name is not portable")
                export_id = self._contract(
                    edge.provider_revision
                ).artifact_export.export_id
                supplied = tuple(
                    item
                    for item in providers
                    if item.component_revision == edge.provider_revision
                    and item.export_id == export_id
                )
                if len(supplied) != 1:
                    raise LocalStandardLifecycleError("runtime provider is unavailable")
                binding = self.provider_environment[export_id]
                value = values[binding[0]]
                owner = (supplied[0].identity, value)
                if (
                    name in aliases
                    and aliases[name] != owner
                    or name in primary_owners
                    and primary_owners[name] != export_id
                ):
                    raise LocalStandardLifecycleError(
                        "runtime capability alias is ambiguous"
                    )
                aliases[name] = owner
                result[name] = value
        return result

    @staticmethod
    def _binding_environment(
        environment: dict[str, str], binding: LocalComponentToolBinding
    ) -> dict[str, str]:
        if not binding.environment:
            return environment
        overridden = {name.casefold() for name, _value in binding.environment}
        selected = {
            name: value
            for name, value in environment.items()
            if name.casefold() not in overridden
        }
        selected.update(dict(binding.environment))
        return selected

    def _provider_environment_values(
        self, providers: tuple[ArtifactExport, ...]
    ) -> dict[str, str]:
        """Resolve only declared provider bindings, never ambient host secrets."""

        environment: dict[str, str] = {}
        pending = list(providers)
        closure: dict[str, ArtifactExport] = {}
        while pending:
            item = pending.pop()
            if item.identity.uri in closure:
                continue
            closure[item.identity.uri] = item
            pending.extend(
                self._exports_by_identity[dependency.uri]
                for dependency in item.dependency_artifact_identities
            )
        for item in closure.values():
            binding = self.provider_environment.get(item.export_id)
            if binding is None:
                raise LocalStandardLifecycleError(
                    f"provider artifact {item.export_id} has no runtime binding"
                )
            environment_name, relative_path = binding
            root = self._artifact_paths[item.identity.uri].resolve(strict=True)
            candidate = root / relative_path
            if candidate.is_symlink():
                raise LocalStandardLifecycleError("provider binding cannot be a link")
            target = candidate.resolve(strict=True)
            library_directory = (
                target.is_dir() and self._contract(item.component_revision).is_library
            )
            if (
                root not in target.parents
                or not (target.is_file() or library_directory)
                or target.is_symlink()
            ):
                raise LocalStandardLifecycleError(
                    f"provider artifact {item.export_id} binding is unavailable"
                )
            environment[environment_name] = str(target)
        return environment

    def _run(
        self,
        command: tuple[str, ...],
        *,
        cwd: Path,
        providers: tuple[ArtifactExport, ...],
        binding: LocalComponentToolBinding | None = None,
        timeout_seconds: float = 60.0,
        extra_environment: Mapping[str, str] | None = None,
        component_revision: ContentIdentity | None = None,
        phase: ComponentCommandPhase | None = None,
    ) -> subprocess.CompletedProcess[str]:
        if not command:
            raise LocalStandardLifecycleError("local command cannot be empty")
        environment = self._environment(providers)
        if binding is not None:
            environment = self._binding_environment(environment, binding)
        if extra_environment is not None:
            environment.update(extra_environment)
        environment = self._runtime_capability_environment(
            environment, providers, component_revision, phase
        )
        environment = inherited_verbose_environment(environment)
        return self._run_with_environment(
            command, cwd=cwd, environment=environment, timeout_seconds=timeout_seconds
        )

    def _run_with_environment(
        self,
        command: tuple[str, ...],
        *,
        cwd: Path,
        environment: dict[str, str],
        timeout_seconds: float = 60.0,
    ) -> subprocess.CompletedProcess[str]:
        """Execute the exact environment already bound by the command boundary."""
        if not 0 < timeout_seconds < float("inf"):
            raise ValueError("local command timeout must be positive and finite")
        _started = datetime.now(UTC)
        trace_subprocess(command, cwd=cwd, environment=environment)
        completed = _call_run_with_tree_kill(
            command,
            cwd=cwd,
            env=environment,
            text=True,
            timeout=timeout_seconds,
        )
        trace_subprocess(
            command,
            cwd=cwd,
            environment=environment,
            status=completed.returncode,
            stdout=completed.stdout,
            stderr=completed.stderr,
            started_at=_started,
        )
        if completed.returncode != 0:
            from literate_ai.diagnostics import redact_secrets

            raise LocalStandardLifecycleError(
                f"local command failed ({completed.returncode}): "
                f"{redact_secrets(completed.stderr.strip(), environment)}"
            )
        return completed

    def retain_evidence_with(self, recorder) -> None:
        """Enable bounded payload retention before this runtime starts building."""

        from literate_ai.adapters.qualification_capture import (
            QualificationEvidenceRecorder,
        )

        if not isinstance(recorder, QualificationEvidenceRecorder):
            raise TypeError("evidence recorder must be a QualificationEvidenceRecorder")
        if self._build_evidence or self._build_observations:
            raise LocalStandardLifecycleError("evidence capture must precede builds")
        self._evidence_recorder = recorder

    def retained_evidence_records(self) -> tuple[tuple[ContentIdentity, bytes], ...]:
        """Snapshot the recorder installed before provider and consumer admission."""
        if self._evidence_recorder is None:
            raise LocalStandardLifecycleError("bounded evidence capture is required")
        return self._evidence_recorder.entries

    def retain_evidence_record(self, identity: ContentIdentity, content: bytes) -> None:
        """Retain verified transfer bytes in the already installed bounded recorder."""
        if self._evidence_recorder is None:
            raise LocalStandardLifecycleError("bounded evidence capture is required")
        if (
            not isinstance(content, bytes)
            or ContentIdentity.parse_uri(
                "sha256:" + hashlib.sha256(content).hexdigest()
            )
            != identity
        ):
            raise LocalStandardLifecycleError("transferred evidence identity differs")
        self._evidence_recorder.remember_bytes(content)

    def _record_evidence(self, value: object) -> ContentIdentity:
        if self._evidence_recorder is not None:
            return self._evidence_recorder.remember_json(value)
        return canonical_identity(value)

    def _record_product_evidence(self, value: object) -> ContentIdentity:
        if self._evidence_recorder is not None:
            return self._evidence_recorder.remember_bytes(product_json_bytes(value))
        return product_json_identity(value)

    def _process_observation(
        self,
        result: subprocess.CompletedProcess[str],
        *,
        phase: str,
        plan_identity: ContentIdentity,
        execution_authority: StandardExecutionAuthority | None = None,
    ) -> ContentIdentity:
        """Record bounded process facts without embedding host-specific paths."""

        document = {
            "schema": "literate-ai/local-process-observation@1",
            "phase": phase,
            "plan_identity": plan_identity.uri,
            "returncode": result.returncode,
            "stdout_identity": self._record_evidence(result.stdout).uri,
            "stderr_identity": self._record_evidence(result.stderr).uri,
        }
        if execution_authority is not None:
            document["execution_authority_identity"] = execution_authority.identity.uri
        sdk_execution = getattr(result, "native_sdk_execution_identity", None)
        if sdk_execution is not None:
            document["native_sdk_execution_identity"] = sdk_execution.uri
        sdk_build = getattr(result, "native_sdk_build_identity", None)
        if sdk_build is not None:
            document["native_sdk_build_identity"] = sdk_build.uri
        cache = getattr(result, "compiler_cache_observation", None)
        if cache is not None:
            document["compiler_cache"] = cache
        return self._record_evidence(document)
