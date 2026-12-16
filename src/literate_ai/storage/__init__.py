"""Durable local storage primitives for Literate AI."""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .cas import (
        BlobIntegrityError,
        BlobNotFoundError,
        BlobRef,
        FileSystemCAS,
        StorageError,
        StorageSafetyError,
        canonical_json_bytes,
    )
    from .events import (
        AppendOnlyEventStore,
        EventRecord,
        EventStoreError,
    )
    from .indexes import (
        DependencyEdge,
        DependencyIndex,
        IndexError,
        ReferenceConflictError,
        ReferenceIndex,
        ReferenceRecord,
    )

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "AppendOnlyEventStore": (".events", "AppendOnlyEventStore"),
    "BlobIntegrityError": (".cas", "BlobIntegrityError"),
    "BlobNotFoundError": (".cas", "BlobNotFoundError"),
    "BlobRef": (".cas", "BlobRef"),
    "DependencyEdge": (".indexes", "DependencyEdge"),
    "DependencyIndex": (".indexes", "DependencyIndex"),
    "EventRecord": (".events", "EventRecord"),
    "EventStoreError": (".events", "EventStoreError"),
    "FileSystemCAS": (".cas", "FileSystemCAS"),
    "IndexError": (".indexes", "IndexError"),
    "ReferenceConflictError": (".indexes", "ReferenceConflictError"),
    "ReferenceIndex": (".indexes", "ReferenceIndex"),
    "ReferenceRecord": (".indexes", "ReferenceRecord"),
    "StorageError": (".cas", "StorageError"),
    "StorageSafetyError": (".cas", "StorageSafetyError"),
    "canonical_json_bytes": (".cas", "canonical_json_bytes"),
}

__all__ = [
    "AppendOnlyEventStore",
    "BlobIntegrityError",
    "BlobNotFoundError",
    "BlobRef",
    "DependencyEdge",
    "DependencyIndex",
    "EventRecord",
    "EventStoreError",
    "FileSystemCAS",
    "IndexError",
    "ReferenceConflictError",
    "ReferenceIndex",
    "ReferenceRecord",
    "StorageError",
    "StorageSafetyError",
    "canonical_json_bytes",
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
