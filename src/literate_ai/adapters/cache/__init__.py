"""Accepted generated-source cache adapters."""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .build_result import (
        BuildResultCacheError,
        CachedBuildAdapter,
    )
    from .filesystem import (
        FileSystemSourceCache,
        FinalPathSourceIntelligenceVerifier,
        MaterializedCachedSource,
        SourceCacheCandidate,
        SourceCacheError,
        SourceCacheMaterializer,
        SourceCacheResolver,
        project_source_cache_protected_paths,
    )
    from .generated_source import (
        CachedCodingCliSourceGenerator,
        GeneratedSourceCacheError,
    )
    from .http_artifacts import HttpSharedArtifactCache
    from .layered_artifacts import (
        LayeredSharedArtifactCache,
        SharedArtifactLookup,
    )
    from .project_publication import (
        RUNTIME_SOURCE_CACHE_TARGET_ID,
        FilesystemProjectSourceCachePublicationAdapter,
    )
    from .rebuild import (
        ProtocolDirectoryIdentity,
        RebuildSourceCacheProtocolError,
        RebuildSourceCacheSession,
        protocol_directory_identity,
        read_rebuild_source_cache_control,
        read_rebuild_source_cache_decision,
        read_rebuild_source_cache_derivation_manifest,
        read_rebuild_source_cache_lifecycle,
        read_rebuild_source_cache_publication,
        source_cache_derivation_manifest_path,
        source_cache_protocol_path_present,
        source_cache_protocol_paths,
        write_rebuild_source_cache_control,
        write_rebuild_source_cache_decision,
        write_rebuild_source_cache_derivation_manifest,
        write_rebuild_source_cache_lifecycle,
        write_rebuild_source_cache_publication,
    )
    from .shared_artifacts import (
        LocalSharedArtifactCache,
        SharedArtifactCacheError,
        SharedCacheArtifactManifest,
    )
    from .standard import (
        FilesystemStandardAcceptedSourcePublisher,
        FilesystemStandardSourceAdmissionPublisher,
        FilesystemStandardSourceRestorer,
        RestoredStandardSource,
        StandardSourceCachePublicationError,
        StandardSourceCacheRestorationError,
        restore_standard_source_cache_membership,
    )
    from .standard_checkpoint import (
        FilesystemStandardLifecycleCheckpointStore,
        StandardLifecycleCheckpointError,
    )

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "BuildResultCacheError": (".build_result", "BuildResultCacheError"),
    "CachedBuildAdapter": (".build_result", "CachedBuildAdapter"),
    "CachedCodingCliSourceGenerator": (
        ".generated_source",
        "CachedCodingCliSourceGenerator",
    ),
    "FileSystemSourceCache": (".filesystem", "FileSystemSourceCache"),
    "FilesystemProjectSourceCachePublicationAdapter": (
        ".project_publication",
        "FilesystemProjectSourceCachePublicationAdapter",
    ),
    "FilesystemStandardAcceptedSourcePublisher": (
        ".standard",
        "FilesystemStandardAcceptedSourcePublisher",
    ),
    "FilesystemStandardLifecycleCheckpointStore": (
        ".standard_checkpoint",
        "FilesystemStandardLifecycleCheckpointStore",
    ),
    "FilesystemStandardSourceAdmissionPublisher": (
        ".standard",
        "FilesystemStandardSourceAdmissionPublisher",
    ),
    "FilesystemStandardSourceRestorer": (
        ".standard",
        "FilesystemStandardSourceRestorer",
    ),
    "FinalPathSourceIntelligenceVerifier": (
        ".filesystem",
        "FinalPathSourceIntelligenceVerifier",
    ),
    "GeneratedSourceCacheError": (".generated_source", "GeneratedSourceCacheError"),
    "HttpSharedArtifactCache": (".http_artifacts", "HttpSharedArtifactCache"),
    "LayeredSharedArtifactCache": (".layered_artifacts", "LayeredSharedArtifactCache"),
    "LocalSharedArtifactCache": (".shared_artifacts", "LocalSharedArtifactCache"),
    "MaterializedCachedSource": (".filesystem", "MaterializedCachedSource"),
    "ProtocolDirectoryIdentity": (".rebuild", "ProtocolDirectoryIdentity"),
    "RUNTIME_SOURCE_CACHE_TARGET_ID": (
        ".project_publication",
        "RUNTIME_SOURCE_CACHE_TARGET_ID",
    ),
    "RebuildSourceCacheProtocolError": (".rebuild", "RebuildSourceCacheProtocolError"),
    "RebuildSourceCacheSession": (".rebuild", "RebuildSourceCacheSession"),
    "RestoredStandardSource": (".standard", "RestoredStandardSource"),
    "SharedArtifactCacheError": (".shared_artifacts", "SharedArtifactCacheError"),
    "SharedArtifactLookup": (".layered_artifacts", "SharedArtifactLookup"),
    "SharedCacheArtifactManifest": (".shared_artifacts", "SharedCacheArtifactManifest"),
    "SourceCacheCandidate": (".filesystem", "SourceCacheCandidate"),
    "SourceCacheError": (".filesystem", "SourceCacheError"),
    "SourceCacheMaterializer": (".filesystem", "SourceCacheMaterializer"),
    "SourceCacheResolver": (".filesystem", "SourceCacheResolver"),
    "StandardLifecycleCheckpointError": (
        ".standard_checkpoint",
        "StandardLifecycleCheckpointError",
    ),
    "StandardSourceCachePublicationError": (
        ".standard",
        "StandardSourceCachePublicationError",
    ),
    "StandardSourceCacheRestorationError": (
        ".standard",
        "StandardSourceCacheRestorationError",
    ),
    "project_source_cache_protected_paths": (
        ".filesystem",
        "project_source_cache_protected_paths",
    ),
    "protocol_directory_identity": (".rebuild", "protocol_directory_identity"),
    "read_rebuild_source_cache_control": (
        ".rebuild",
        "read_rebuild_source_cache_control",
    ),
    "read_rebuild_source_cache_decision": (
        ".rebuild",
        "read_rebuild_source_cache_decision",
    ),
    "read_rebuild_source_cache_derivation_manifest": (
        ".rebuild",
        "read_rebuild_source_cache_derivation_manifest",
    ),
    "read_rebuild_source_cache_lifecycle": (
        ".rebuild",
        "read_rebuild_source_cache_lifecycle",
    ),
    "read_rebuild_source_cache_publication": (
        ".rebuild",
        "read_rebuild_source_cache_publication",
    ),
    "restore_standard_source_cache_membership": (
        ".standard",
        "restore_standard_source_cache_membership",
    ),
    "source_cache_derivation_manifest_path": (
        ".rebuild",
        "source_cache_derivation_manifest_path",
    ),
    "source_cache_protocol_path_present": (
        ".rebuild",
        "source_cache_protocol_path_present",
    ),
    "source_cache_protocol_paths": (".rebuild", "source_cache_protocol_paths"),
    "write_rebuild_source_cache_control": (
        ".rebuild",
        "write_rebuild_source_cache_control",
    ),
    "write_rebuild_source_cache_decision": (
        ".rebuild",
        "write_rebuild_source_cache_decision",
    ),
    "write_rebuild_source_cache_derivation_manifest": (
        ".rebuild",
        "write_rebuild_source_cache_derivation_manifest",
    ),
    "write_rebuild_source_cache_lifecycle": (
        ".rebuild",
        "write_rebuild_source_cache_lifecycle",
    ),
    "write_rebuild_source_cache_publication": (
        ".rebuild",
        "write_rebuild_source_cache_publication",
    ),
}

__all__ = [
    "BuildResultCacheError",
    "CachedBuildAdapter",
    "CachedCodingCliSourceGenerator",
    "FileSystemSourceCache",
    "FilesystemStandardAcceptedSourcePublisher",
    "FilesystemStandardSourceAdmissionPublisher",
    "FilesystemStandardSourceRestorer",
    "FilesystemStandardLifecycleCheckpointStore",
    "FinalPathSourceIntelligenceVerifier",
    "FilesystemProjectSourceCachePublicationAdapter",
    "GeneratedSourceCacheError",
    "HttpSharedArtifactCache",
    "LayeredSharedArtifactCache",
    "SharedArtifactLookup",
    "MaterializedCachedSource",
    "LocalSharedArtifactCache",
    "ProtocolDirectoryIdentity",
    "RebuildSourceCacheProtocolError",
    "RebuildSourceCacheSession",
    "RUNTIME_SOURCE_CACHE_TARGET_ID",
    "RestoredStandardSource",
    "SourceCacheCandidate",
    "SourceCacheError",
    "SourceCacheMaterializer",
    "SourceCacheResolver",
    "StandardSourceCachePublicationError",
    "StandardSourceCacheRestorationError",
    "StandardLifecycleCheckpointError",
    "SharedArtifactCacheError",
    "SharedCacheArtifactManifest",
    "project_source_cache_protected_paths",
    "protocol_directory_identity",
    "read_rebuild_source_cache_control",
    "read_rebuild_source_cache_derivation_manifest",
    "read_rebuild_source_cache_decision",
    "read_rebuild_source_cache_lifecycle",
    "read_rebuild_source_cache_publication",
    "restore_standard_source_cache_membership",
    "source_cache_protocol_paths",
    "source_cache_derivation_manifest_path",
    "source_cache_protocol_path_present",
    "write_rebuild_source_cache_control",
    "write_rebuild_source_cache_derivation_manifest",
    "write_rebuild_source_cache_decision",
    "write_rebuild_source_cache_lifecycle",
    "write_rebuild_source_cache_publication",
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
