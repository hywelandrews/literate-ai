"""Native dependency drift custody for retained commands, not SDK admission.

The existing native observer inspects captured inputs and tools without executing
them. This owner freezes that observation and compares a fresh observation at
command boundaries. It does not infer original-language package requirements,
admit SDK products, verify a source/resolved BOM or issue acceptance.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

from literate_ai.adapters.dependencies import PortableHostDependencyObserver
from literate_ai.adapters.dependencies.observation import is_host_native_executable
from literate_ai.adapters.dependencies.types import (
    DependencyObservationError,
    HostDependencyObservation,
)
from literate_ai.adapters.freebsd_loader_paths import FreeBsdLoaderPaths
from literate_ai.adapters.lifecycle.standard_local import (
    LocalComponentToolBinding,
    LocalStandardLifecycleError,
)
from literate_ai.adapters.linux_loader_paths import LinuxLoaderPaths
from literate_ai.adapters.macos_loader_paths import MacOsLoaderPaths
from literate_ai.adapters.retained_darwin_toolchain import (
    RetainedDarwinDependencyObserver,
)
from literate_ai.adapters.retained_project_inputs import verify_retained_project_inputs
from literate_ai.contracts import (
    ContentIdentity,
    canonical_identity,
    canonical_json_bytes,
)
from literate_ai.contracts.retained_project import RetainedProjectManifest
from literate_ai.contracts.retained_project_lifecycle import RetainedProjectPlan
from literate_ai.contracts.sbom import retained_project_bom_ref

_MAX_OBSERVATION_BYTES = 16 * 1024 * 1024


def _observer(commands, environment, *, artifact_files=None, darwin_toolchain=None):
    if darwin_toolchain is not None:
        return RetainedDarwinDependencyObserver(
            darwin_toolchain,
            environment,
            toolchain_commands=commands,
            artifact_files=artifact_files,
        )
    return PortableHostDependencyObserver(
        toolchain_commands=commands,
        lifecycle_commands=(),
        windows_environment=environment,
        macos_developer_dir=environment.get("DEVELOPER_DIR", ""),
        macos_loader_paths=MacOsLoaderPaths.from_environment(environment),
        linux_loader_paths=LinuxLoaderPaths.from_environment(environment),
        freebsd_loader_paths=FreeBsdLoaderPaths.from_environment(environment),
        artifact_files=artifact_files,
        toolchain_runtime_paths=any(
            key in environment for key in ("LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH")
        ),
    )


class RetainedProjectDependencyError(ValueError):
    """Retained command dependency custody could not be established or retained."""


def _freeze(observation: HostDependencyObservation, root_ref: str) -> bytes:
    if not isinstance(observation, HostDependencyObservation):
        raise ValueError("retained.dependencies.observation-type")
    if not isinstance(observation.components, tuple) or not isinstance(
        observation.edges, tuple
    ):
        raise ValueError("retained.dependencies.observation-type")
    components = {}
    for component in observation.components:
        if not isinstance(component, dict):
            raise ValueError("retained.dependencies.component-invalid")
        ref = component.get("bom-ref")
        if not isinstance(ref, str) or not ref or ref == root_ref or ref in components:
            raise ValueError("retained.dependencies.component-invalid")
        components[ref] = component
    if not components:
        raise ValueError("retained.dependencies.observation-empty")
    edges = set()
    known = {*components, root_ref}
    for edge in observation.edges:
        if (
            not isinstance(edge, tuple)
            or len(edge) != 2
            or any(not isinstance(ref, str) for ref in edge)
            or edge in edges
            or edge[0] not in known
            or edge[1] not in components
        ):
            raise ValueError("retained.dependencies.edge-invalid")
        edges.add(edge)
    reached = {root_ref}
    pending = [root_ref]
    children = {}
    for parent, child in edges:
        children.setdefault(parent, []).append(child)
    while pending:
        for child in children.get(pending.pop(), ()):
            if child not in reached:
                reached.add(child)
                pending.append(child)
    if not set(components) <= reached:
        raise ValueError("retained.dependencies.disconnected-observation")
    payload = canonical_json_bytes(
        {
            "components": [components[ref] for ref in sorted(components)],
            "edges": [list(edge) for edge in sorted(edges)],
        }
    )
    if len(payload) > _MAX_OBSERVATION_BYTES:
        raise ValueError("retained.dependencies.observation-budget")
    return payload


class RetainedProjectDependencyGuard:
    """One immutable observation of the actual captured-command environment."""

    def __init__(
        self,
        inputs: Path,
        manifest: RetainedProjectManifest,
        plan: RetainedProjectPlan,
        tools: tuple[LocalComponentToolBinding, ...],
        environment: Mapping[str, str],
        *,
        darwin_toolchain=None,
    ) -> None:
        if not isinstance(manifest, RetainedProjectManifest) or not isinstance(
            plan, RetainedProjectPlan
        ):
            raise TypeError(
                "retained dependency custody requires typed inputs and plan"
            )
        if (
            manifest.identity != plan.manifest_identity
            or not isinstance(tools, tuple)
            or not tools
            or any(not isinstance(tool, LocalComponentToolBinding) for tool in tools)
        ):
            raise ValueError("retained.dependencies.input-mismatch")
        self._inputs = Path(inputs)
        self._manifest = manifest
        self._plan_identity = plan.identity
        self._profile = plan.profile
        self._root_ref = retained_project_bom_ref(plan.identity)
        expected = sorted(plan.profile.tools)
        members = {member.path: member for member in manifest.members}
        if len(tools) != len(expected):
            raise ValueError("retained.dependencies.tool-closure-mismatch")
        for binding, (_name, path, identity) in zip(tools, expected, strict=True):
            member = members.get(path)
            if (
                binding.command != (str(self._inputs / path),)
                or binding.environment
                or binding.authority_identity != identity
                or member is None
                or member.role not in {"sdk", "toolchain"}
                or member.mode != 0o755
                or ContentIdentity.parse_uri("sha256:" + member.sha256) != identity
            ):
                raise ValueError("retained.dependencies.tool-closure-mismatch")
        self._tools = tools
        if not isinstance(environment, Mapping):
            raise TypeError(
                "retained dependency environment must be an explicit mapping"
            )
        self._environment = dict(environment)
        self._darwin_toolchain = darwin_toolchain
        if (darwin_toolchain is not None) != (
            plan.profile.darwin_toolchain is not None
        ):
            raise ValueError("retained.darwin.live-binding-required")
        self._canonical = self._observe()

    def _observe(self, *, environment=None) -> bytes:
        try:
            verify_retained_project_inputs(self._inputs, self._manifest)
            for binding in self._tools:
                binding.require_unchanged()
            execution_environment = (
                self._environment if environment is None else environment
            )
            darwin = self._darwin_toolchain
            if darwin is not None:
                darwin.require_unchanged(execution_environment)
            observer = _observer(
                darwin.native_commands
                if darwin is not None
                else tuple(binding.command for binding in self._tools),
                execution_environment,
                **({"darwin_toolchain": darwin.binding} if darwin is not None else {}),
                artifact_files=(
                    tuple(
                        self._inputs / member.path
                        for member in self._manifest.members
                        if member.symlink_target is None
                        and is_host_native_executable(self._inputs / member.path)
                    )
                    if any(m.symlink_target is not None for m in self._manifest.members)
                    else None
                ),
            )
            observation = observer.observe(
                {"artifact_path": str(self._inputs)},
                root_ref=self._root_ref,
            )
            payload = _freeze(observation, self._root_ref)
            for binding in self._tools:
                binding.require_unchanged()
            verify_retained_project_inputs(self._inputs, self._manifest)
            return payload
        except (
            DependencyObservationError,
            LocalStandardLifecycleError,
            OSError,
            ValueError,
            TypeError,
            RecursionError,
        ) as exc:
            raise RetainedProjectDependencyError(
                "retained.dependencies.observation-rejected: " + str(exc)
            ) from exc

    def to_dict(self):
        """Exact already-observed dependency assertion; never a live scope."""
        return {
            "schema": "literate-ai/retained-native-dependency-observation@1",
            "plan_identity": self._plan_identity.uri,
            "manifest_identity": self._manifest.identity.uri,
            "environment_identity": canonical_identity(self._environment).uri,
            "observation": json.loads(self._canonical),
            **(
                {"darwin_toolchain": self._darwin_toolchain.to_dict()}
                if self._darwin_toolchain is not None
                else {}
            ),
        }

    @property
    def identity(self):
        return canonical_identity(self.to_dict())

    @property
    def observation(self) -> HostDependencyObservation:
        # Return a new object: HostDependencyObservation's dictionaries are mutable.
        value = json.loads(self._canonical)
        return HostDependencyObservation(
            tuple(value["components"]),
            tuple(tuple(edge) for edge in value["edges"]),
        )

    def observe_sdk_runtime_context(self, environment):
        """Admit only the reviewed loader projection, with its actual native graph.

        Acceptance may use a private HOME/TMP. Observe that exact environment;
        never silently replace it with the ordinary command environment.
        """
        from literate_ai.adapters.native_sdk_execution import isolated_sdk_environment
        from literate_ai.adapters.retained_project_environment import (
            captured_runtime_environment,
        )

        environment = dict(environment)
        clean = isolated_sdk_environment(environment)
        overrides = {
            key: value for key, value in environment.items() if key not in clean
        }
        captured = captured_runtime_environment(
            self._inputs, self._manifest, self._profile
        )
        if not captured or overrides != captured:
            raise RetainedProjectDependencyError(
                "retained.sdk.uncaptured-loader-environment"
            )
        if self._observe(environment=environment) != self._canonical:
            raise RetainedProjectDependencyError(
                "retained.sdk.runtime-dependency-context-changed"
            )
        return {
            "schema": "literate-ai/retained-sdk-runtime-context@1",
            "plan_identity": self._plan_identity.to_dict(),
            "manifest_identity": self._manifest.identity.to_dict(),
            "environment_identity": canonical_identity(environment).to_dict(),
            "captured_loader_environment": captured,
            "input_root": str(self._inputs),
            "captured_runtime_members": [
                member.to_dict()
                for member in self._manifest.members
                if member.path.rpartition("/")[0] in self._profile.runtime_library_paths
            ],
            "observation": json.loads(self._canonical),
        }

    def require_unchanged(
        self,
        *,
        environment: Mapping[str, str] | None = None,
        tools: tuple[LocalComponentToolBinding, ...] | None = None,
    ) -> None:
        if (environment is not None and dict(environment) != self._environment) or (
            tools is not None and tools != self._tools
        ):
            raise RetainedProjectDependencyError(
                "retained.dependencies.command-context-changed"
            )
        if self._observe() != self._canonical:
            raise RetainedProjectDependencyError(
                "retained.dependencies.observation-changed"
            )


def observe_retained_export_dependencies(
    root, manifest, plan, environment, *, allow_empty=False
):
    """Observe sealed exports; an explicitly data-only closure may have no images."""
    verify_retained_project_inputs(root, manifest)
    root_ref = retained_project_bom_ref(plan.identity)
    observation = _observer(
        (),
        environment,
        **(
            {"darwin_toolchain": plan.profile.darwin_toolchain}
            if plan.profile.darwin_toolchain is not None
            else {}
        ),
        artifact_files=(
            tuple(
                Path(root) / member.path
                for member in manifest.members
                if member.symlink_target is None
                and is_host_native_executable(Path(root) / member.path)
            )
            if manifest.tree_policy is not None
            else None
        ),
    ).observe({"artifact_path": str(root)}, root_ref=root_ref)
    if (
        allow_empty
        and isinstance(observation, HostDependencyObservation)
        and (observation.components == () and observation.edges == ())
    ):
        payload = canonical_json_bytes({"components": [], "edges": []})
    else:
        payload = _freeze(observation, root_ref)
    verify_retained_project_inputs(root, manifest)
    value = json.loads(payload)
    return HostDependencyObservation(
        tuple(value["components"]), tuple(tuple(edge) for edge in value["edges"])
    )


def retained_export_dependency_document(root, manifest, plan, environment):
    """Capture the actual canonical native graph under the existing live guards."""
    observation = observe_retained_export_dependencies(
        root, manifest, plan, environment
    )
    root_ref = retained_project_bom_ref(plan.identity)
    payload = _freeze(observation, root_ref)
    return {
        "schema": "literate-ai/retained-export-dependency-observation@1",
        "plan_identity": plan.identity.uri,
        "output_manifest_identity": manifest.identity.uri,
        "environment_identity": canonical_identity(dict(environment)).uri,
        "observation": json.loads(payload),
    }


def retained_export_dependency_identity(root, manifest, plan, environment):
    """Freeze actual exported native dependencies; this is not SDK/BOM admission."""
    return canonical_identity(
        retained_export_dependency_document(root, manifest, plan, environment)
    )
