"""Concrete adapters for the provider-neutral generation lifecycle."""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .execution import (
        AUTHORIZED_HOST_PRIVILEGES,
        AUTHORIZED_HOST_PROCESS_PROFILE,
        AUTHORIZED_HOST_RUNNER_ID,
        DEFAULT_HOST_STDERR_LIMIT_BYTES,
        DEFAULT_HOST_STDOUT_LIMIT_BYTES,
        AuthorizedHostArtifactRunner,
        HostArtifactExecution,
        HostArtifactExecutionError,
        HostArtifactExecutionResult,
        HostAuxiliaryArtifact,
        HostAuxiliaryExecutionResult,
    )
    from .local import (
        CppBuildAdapter,
        GeneratedTreeSecurityClassifier,
        JavaScriptBuildAdapter,
        LifecycleEventStoreAdapter,
        PipelineValidatorAdapter,
        PolicyBuildAuthorizer,
        PythonBuildAdapter,
        RustBuildAdapter,
        RustJavaScriptBuildAdapter,
        SwiftBuildAdapter,
        WorkspaceTreeAdapter,
    )
    from .standard_bazel import (
        StandardBazelLifecyclePorts,
        StandardBazelTarget,
    )
    from .standard_cargo import (
        StandardCargoLifecyclePorts,
        StandardCargoTarget,
    )
    from .standard_local import (
        LocalComponentToolBinding,
        LocalIndependentAcceptanceCase,
        LocalIndependentAcceptanceOracle,
        LocalSourceTreeRegistry,
        LocalStandardLifecycleError,
        LocalStandardLifecyclePorts,
        PersistentServiceAcceptanceError,
        RegisteredSourceGenerationRunner,
        local_generated_source_tree_identity,
        local_tree_identity,
    )
    from .standard_mix import (
        StandardMixLifecyclePorts,
        StandardMixTarget,
    )
    from .standard_npm import (
        StandardNpmDependencyEvidence,
        StandardNpmLifecycleError,
        StandardNpmSourceAuthority,
        StandardNpmTarget,
    )

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "AUTHORIZED_HOST_PRIVILEGES": (".execution", "AUTHORIZED_HOST_PRIVILEGES"),
    "AUTHORIZED_HOST_PROCESS_PROFILE": (
        ".execution",
        "AUTHORIZED_HOST_PROCESS_PROFILE",
    ),
    "AUTHORIZED_HOST_RUNNER_ID": (".execution", "AUTHORIZED_HOST_RUNNER_ID"),
    "AuthorizedHostArtifactRunner": (".execution", "AuthorizedHostArtifactRunner"),
    "CppBuildAdapter": (".local", "CppBuildAdapter"),
    "DEFAULT_HOST_STDERR_LIMIT_BYTES": (
        ".execution",
        "DEFAULT_HOST_STDERR_LIMIT_BYTES",
    ),
    "DEFAULT_HOST_STDOUT_LIMIT_BYTES": (
        ".execution",
        "DEFAULT_HOST_STDOUT_LIMIT_BYTES",
    ),
    "GeneratedTreeSecurityClassifier": (".local", "GeneratedTreeSecurityClassifier"),
    "HostArtifactExecution": (".execution", "HostArtifactExecution"),
    "HostArtifactExecutionError": (".execution", "HostArtifactExecutionError"),
    "HostArtifactExecutionResult": (".execution", "HostArtifactExecutionResult"),
    "HostAuxiliaryArtifact": (".execution", "HostAuxiliaryArtifact"),
    "HostAuxiliaryExecutionResult": (".execution", "HostAuxiliaryExecutionResult"),
    "JavaScriptBuildAdapter": (".local", "JavaScriptBuildAdapter"),
    "LifecycleEventStoreAdapter": (".local", "LifecycleEventStoreAdapter"),
    "LocalComponentToolBinding": (".standard_local", "LocalComponentToolBinding"),
    "LocalIndependentAcceptanceCase": (
        ".standard_local",
        "LocalIndependentAcceptanceCase",
    ),
    "LocalIndependentAcceptanceOracle": (
        ".standard_local",
        "LocalIndependentAcceptanceOracle",
    ),
    "LocalSourceTreeRegistry": (".standard_local", "LocalSourceTreeRegistry"),
    "LocalStandardLifecycleError": (".standard_local", "LocalStandardLifecycleError"),
    "LocalStandardLifecyclePorts": (".standard_local", "LocalStandardLifecyclePorts"),
    "PersistentServiceAcceptanceError": (
        ".standard_local",
        "PersistentServiceAcceptanceError",
    ),
    "PipelineValidatorAdapter": (".local", "PipelineValidatorAdapter"),
    "PolicyBuildAuthorizer": (".local", "PolicyBuildAuthorizer"),
    "PythonBuildAdapter": (".local", "PythonBuildAdapter"),
    "RegisteredSourceGenerationRunner": (
        ".standard_local",
        "RegisteredSourceGenerationRunner",
    ),
    "RustBuildAdapter": (".local", "RustBuildAdapter"),
    "RustJavaScriptBuildAdapter": (".local", "RustJavaScriptBuildAdapter"),
    "StandardBazelLifecyclePorts": (".standard_bazel", "StandardBazelLifecyclePorts"),
    "StandardBazelTarget": (".standard_bazel", "StandardBazelTarget"),
    "StandardCargoLifecyclePorts": (".standard_cargo", "StandardCargoLifecyclePorts"),
    "StandardCargoTarget": (".standard_cargo", "StandardCargoTarget"),
    "StandardMixLifecyclePorts": (".standard_mix", "StandardMixLifecyclePorts"),
    "StandardMixTarget": (".standard_mix", "StandardMixTarget"),
    "StandardNpmDependencyEvidence": (".standard_npm", "StandardNpmDependencyEvidence"),
    "StandardNpmLifecycleError": (".standard_npm", "StandardNpmLifecycleError"),
    "StandardNpmSourceAuthority": (".standard_npm", "StandardNpmSourceAuthority"),
    "StandardNpmTarget": (".standard_npm", "StandardNpmTarget"),
    "SwiftBuildAdapter": (".local", "SwiftBuildAdapter"),
    "WorkspaceTreeAdapter": (".local", "WorkspaceTreeAdapter"),
    "local_generated_source_tree_identity": (
        ".standard_local",
        "local_generated_source_tree_identity",
    ),
    "local_tree_identity": (".standard_local", "local_tree_identity"),
}

__all__ = [
    "AUTHORIZED_HOST_PRIVILEGES",
    "AUTHORIZED_HOST_PROCESS_PROFILE",
    "AUTHORIZED_HOST_RUNNER_ID",
    "DEFAULT_HOST_STDERR_LIMIT_BYTES",
    "DEFAULT_HOST_STDOUT_LIMIT_BYTES",
    "AuthorizedHostArtifactRunner",
    "CppBuildAdapter",
    "GeneratedTreeSecurityClassifier",
    "JavaScriptBuildAdapter",
    "HostArtifactExecution",
    "HostArtifactExecutionError",
    "HostArtifactExecutionResult",
    "HostAuxiliaryArtifact",
    "HostAuxiliaryExecutionResult",
    "LifecycleEventStoreAdapter",
    "LocalComponentToolBinding",
    "LocalIndependentAcceptanceCase",
    "LocalIndependentAcceptanceOracle",
    "LocalSourceTreeRegistry",
    "LocalStandardLifecycleError",
    "PersistentServiceAcceptanceError",
    "LocalStandardLifecyclePorts",
    "PipelineValidatorAdapter",
    "PolicyBuildAuthorizer",
    "PythonBuildAdapter",
    "RustBuildAdapter",
    "RustJavaScriptBuildAdapter",
    "SwiftBuildAdapter",
    "StandardBazelLifecyclePorts",
    "StandardBazelTarget",
    "StandardCargoLifecyclePorts",
    "StandardCargoTarget",
    "StandardMixLifecyclePorts",
    "StandardMixTarget",
    "StandardNpmDependencyEvidence",
    "StandardNpmLifecycleError",
    "StandardNpmSourceAuthority",
    "StandardNpmTarget",
    "RegisteredSourceGenerationRunner",
    "WorkspaceTreeAdapter",
    "local_generated_source_tree_identity",
    "local_tree_identity",
]


def __getattr__(name: str) -> Any:
    target = _LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = target
    module = importlib.import_module(module_name, __name__)
    value = getattr(module, attr_name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
