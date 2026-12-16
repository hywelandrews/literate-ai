"""Model-provider adapters."""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .coding_cli import (
        CODING_CLIS,
        LIFECYCLE_DRIVER_ENVIRONMENT_KEYS,
        CodingCliError,
        CodingCliGeneration,
        CodingCliIsolation,
        CodingCliSelection,
        CodingCliSourceGenerator,
        CodingCliTaskResult,
        CodingCliTaskRunner,
        GenerationRecipe,
        RecipeCppLibraryBuild,
        RecipeDeploymentUnit,
        RecipeDocument,
        RecipeFlavor,
        RecipeLibraryDependency,
        RecipeSkill,
        apply_flavor_selectors,
        inspect_coding_cli_authentication,
        lifecycle_driver_environment,
        select_coding_cli,
    )
    from .inherited_session import (
        CODING_PROVIDER_ENVIRONMENT,
        INHERITED_SESSION_PROVIDER,
        DirectoryInheritedSessionCoordinator,
        DirectoryInheritedSessionTransport,
        InheritedSessionCancellation,
        InheritedSessionCustody,
        InheritedSessionDelivery,
        InheritedSessionError,
        InheritedSessionHandoffResult,
        InheritedSessionProviderAdapter,
        InheritedSessionProviderConfig,
        InheritedSessionReceivedRequest,
        InheritedSessionSelection,
        InheritedSessionSourceGenerator,
        InheritedSessionTransport,
        selected_coding_provider,
    )
    from .inverse import CodingCliInverseTranslator
    from .native_sdk_recipe import RecipeNativeSdkDependency
    from .openai_compatible import (
        EnvironmentCredentialResolver,
        HTTPResponse,
        ModelAdapterError,
        OpenAICompatibleResponsesProvider,
        StructuredModelResult,
        UrllibJSONTransport,
    )
    from .portable_application import (
        PORTABLE_APPLICATION_SCHEMA,
        SUPPORTED_IMPLEMENTATION_LANGUAGES,
        PortableApplicationError,
        portable_source_entrypoint,
        validate_portable_application,
    )
    from .portfolio import (
        ModelProviderPortfolio,
        PortfolioProviderError,
    )
    from .semantic_comparison import (
        CodingCliSemanticComparator,
        CodingCliSemanticComparisonResult,
        SemanticComparisonTaskRunner,
    )

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "CODING_CLIS": (".coding_cli", "CODING_CLIS"),
    "CODING_PROVIDER_ENVIRONMENT": (
        ".inherited_session",
        "CODING_PROVIDER_ENVIRONMENT",
    ),
    "CodingCliError": (".coding_cli", "CodingCliError"),
    "CodingCliGeneration": (".coding_cli", "CodingCliGeneration"),
    "CodingCliInverseTranslator": (".inverse", "CodingCliInverseTranslator"),
    "CodingCliIsolation": (".coding_cli", "CodingCliIsolation"),
    "CodingCliSelection": (".coding_cli", "CodingCliSelection"),
    "CodingCliSemanticComparator": (
        ".semantic_comparison",
        "CodingCliSemanticComparator",
    ),
    "CodingCliSemanticComparisonResult": (
        ".semantic_comparison",
        "CodingCliSemanticComparisonResult",
    ),
    "CodingCliSourceGenerator": (".coding_cli", "CodingCliSourceGenerator"),
    "CodingCliTaskResult": (".coding_cli", "CodingCliTaskResult"),
    "CodingCliTaskRunner": (".coding_cli", "CodingCliTaskRunner"),
    "DirectoryInheritedSessionCoordinator": (
        ".inherited_session",
        "DirectoryInheritedSessionCoordinator",
    ),
    "DirectoryInheritedSessionTransport": (
        ".inherited_session",
        "DirectoryInheritedSessionTransport",
    ),
    "EnvironmentCredentialResolver": (
        ".openai_compatible",
        "EnvironmentCredentialResolver",
    ),
    "GenerationRecipe": (".coding_cli", "GenerationRecipe"),
    "HTTPResponse": (".openai_compatible", "HTTPResponse"),
    "INHERITED_SESSION_PROVIDER": (".inherited_session", "INHERITED_SESSION_PROVIDER"),
    "InheritedSessionCancellation": (
        ".inherited_session",
        "InheritedSessionCancellation",
    ),
    "InheritedSessionCustody": (".inherited_session", "InheritedSessionCustody"),
    "InheritedSessionDelivery": (".inherited_session", "InheritedSessionDelivery"),
    "InheritedSessionError": (".inherited_session", "InheritedSessionError"),
    "InheritedSessionHandoffResult": (
        ".inherited_session",
        "InheritedSessionHandoffResult",
    ),
    "InheritedSessionProviderAdapter": (
        ".inherited_session",
        "InheritedSessionProviderAdapter",
    ),
    "InheritedSessionProviderConfig": (
        ".inherited_session",
        "InheritedSessionProviderConfig",
    ),
    "InheritedSessionReceivedRequest": (
        ".inherited_session",
        "InheritedSessionReceivedRequest",
    ),
    "InheritedSessionSelection": (".inherited_session", "InheritedSessionSelection"),
    "InheritedSessionSourceGenerator": (
        ".inherited_session",
        "InheritedSessionSourceGenerator",
    ),
    "InheritedSessionTransport": (".inherited_session", "InheritedSessionTransport"),
    "LIFECYCLE_DRIVER_ENVIRONMENT_KEYS": (
        ".coding_cli",
        "LIFECYCLE_DRIVER_ENVIRONMENT_KEYS",
    ),
    "ModelAdapterError": (".openai_compatible", "ModelAdapterError"),
    "ModelProviderPortfolio": (".portfolio", "ModelProviderPortfolio"),
    "OpenAICompatibleResponsesProvider": (
        ".openai_compatible",
        "OpenAICompatibleResponsesProvider",
    ),
    "PORTABLE_APPLICATION_SCHEMA": (
        ".portable_application",
        "PORTABLE_APPLICATION_SCHEMA",
    ),
    "PortableApplicationError": (".portable_application", "PortableApplicationError"),
    "PortfolioProviderError": (".portfolio", "PortfolioProviderError"),
    "RecipeCppLibraryBuild": (".coding_cli", "RecipeCppLibraryBuild"),
    "RecipeDeploymentUnit": (".coding_cli", "RecipeDeploymentUnit"),
    "RecipeDocument": (".coding_cli", "RecipeDocument"),
    "RecipeFlavor": (".coding_cli", "RecipeFlavor"),
    "RecipeLibraryDependency": (".coding_cli", "RecipeLibraryDependency"),
    "RecipeNativeSdkDependency": (".native_sdk_recipe", "RecipeNativeSdkDependency"),
    "RecipeSkill": (".coding_cli", "RecipeSkill"),
    "SUPPORTED_IMPLEMENTATION_LANGUAGES": (
        ".portable_application",
        "SUPPORTED_IMPLEMENTATION_LANGUAGES",
    ),
    "SemanticComparisonTaskRunner": (
        ".semantic_comparison",
        "SemanticComparisonTaskRunner",
    ),
    "StructuredModelResult": (".openai_compatible", "StructuredModelResult"),
    "UrllibJSONTransport": (".openai_compatible", "UrllibJSONTransport"),
    "apply_flavor_selectors": (".coding_cli", "apply_flavor_selectors"),
    "inspect_coding_cli_authentication": (
        ".coding_cli",
        "inspect_coding_cli_authentication",
    ),
    "lifecycle_driver_environment": (".coding_cli", "lifecycle_driver_environment"),
    "portable_source_entrypoint": (
        ".portable_application",
        "portable_source_entrypoint",
    ),
    "select_coding_cli": (".coding_cli", "select_coding_cli"),
    "selected_coding_provider": (".inherited_session", "selected_coding_provider"),
    "validate_portable_application": (
        ".portable_application",
        "validate_portable_application",
    ),
}

__all__ = [
    "CODING_CLIS",
    "CODING_PROVIDER_ENVIRONMENT",
    "INHERITED_SESSION_PROVIDER",
    "LIFECYCLE_DRIVER_ENVIRONMENT_KEYS",
    "CodingCliError",
    "CodingCliGeneration",
    "CodingCliInverseTranslator",
    "CodingCliIsolation",
    "CodingCliSelection",
    "CodingCliSourceGenerator",
    "CodingCliSemanticComparator",
    "CodingCliSemanticComparisonResult",
    "CodingCliTaskResult",
    "CodingCliTaskRunner",
    "DirectoryInheritedSessionCoordinator",
    "DirectoryInheritedSessionTransport",
    "EnvironmentCredentialResolver",
    "GenerationRecipe",
    "HTTPResponse",
    "InheritedSessionCancellation",
    "InheritedSessionCustody",
    "InheritedSessionDelivery",
    "InheritedSessionError",
    "InheritedSessionHandoffResult",
    "InheritedSessionProviderAdapter",
    "InheritedSessionProviderConfig",
    "InheritedSessionReceivedRequest",
    "InheritedSessionSelection",
    "InheritedSessionSourceGenerator",
    "InheritedSessionTransport",
    "ModelAdapterError",
    "ModelProviderPortfolio",
    "OpenAICompatibleResponsesProvider",
    "PORTABLE_APPLICATION_SCHEMA",
    "PortfolioProviderError",
    "PortableApplicationError",
    "SUPPORTED_IMPLEMENTATION_LANGUAGES",
    "RecipeDocument",
    "RecipeDeploymentUnit",
    "RecipeFlavor",
    "RecipeLibraryDependency",
    "RecipeNativeSdkDependency",
    "RecipeCppLibraryBuild",
    "RecipeSkill",
    "StructuredModelResult",
    "SemanticComparisonTaskRunner",
    "UrllibJSONTransport",
    "apply_flavor_selectors",
    "inspect_coding_cli_authentication",
    "lifecycle_driver_environment",
    "portable_source_entrypoint",
    "select_coding_cli",
    "selected_coding_provider",
    "validate_portable_application",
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
