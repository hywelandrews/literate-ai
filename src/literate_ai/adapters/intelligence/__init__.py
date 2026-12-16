"""Code-intelligence engine adapters."""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .command import JsonCommandIntelligenceEngine
    from .generated import (
        SourceIntelligenceArtifact,
        SourceIntelligenceError,
        SourceIntelligenceProvider,
        SourceIntelligenceProviderSelection,
        generated_source_tree_identity,
        select_source_intelligence_provider,
    )
    from .standard import (
        DisabledGenerationIndexer,
        GeneratedSourceTreeResolver,
    )
    from .structured import (
        DurableIntelligenceAdapter,
        IntelligenceAdapterError,
        StructuredIntelligenceEngine,
    )

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "DisabledGenerationIndexer": (".standard", "DisabledGenerationIndexer"),
    "DurableIntelligenceAdapter": (".structured", "DurableIntelligenceAdapter"),
    "GeneratedSourceTreeResolver": (".standard", "GeneratedSourceTreeResolver"),
    "IntelligenceAdapterError": (".structured", "IntelligenceAdapterError"),
    "JsonCommandIntelligenceEngine": (".command", "JsonCommandIntelligenceEngine"),
    "SourceIntelligenceArtifact": (".generated", "SourceIntelligenceArtifact"),
    "SourceIntelligenceError": (".generated", "SourceIntelligenceError"),
    "SourceIntelligenceProvider": (".generated", "SourceIntelligenceProvider"),
    "SourceIntelligenceProviderSelection": (
        ".generated",
        "SourceIntelligenceProviderSelection",
    ),
    "StructuredIntelligenceEngine": (".structured", "StructuredIntelligenceEngine"),
    "generated_source_tree_identity": (".generated", "generated_source_tree_identity"),
    "select_source_intelligence_provider": (
        ".generated",
        "select_source_intelligence_provider",
    ),
}

__all__ = [
    "DisabledGenerationIndexer",
    "DurableIntelligenceAdapter",
    "GeneratedSourceTreeResolver",
    "JsonCommandIntelligenceEngine",
    "SourceIntelligenceArtifact",
    "SourceIntelligenceError",
    "SourceIntelligenceProvider",
    "SourceIntelligenceProviderSelection",
    "IntelligenceAdapterError",
    "StructuredIntelligenceEngine",
    "generated_source_tree_identity",
    "select_source_intelligence_provider",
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
