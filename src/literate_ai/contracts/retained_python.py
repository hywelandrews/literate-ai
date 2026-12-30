"""Closed contracts for retained Python library bridges.

These records bind verified Python library artifacts, workspace plans, import
origin observations, prospective qualifications, and separately acknowledged
source retirement without carrying trust flags or performing I/O.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, ClassVar

from ._validation import (
    bool_value,
    contract_fields,
    fail,
    fields,
    int_value,
    list_value,
    string_tuple,
    string_value,
)
from .blobs import BlobRef
from .executable_components.commands import LibraryImportSurface
from .identity import ContentIdentity, canonical_identity
from .paths import canonical_relative_posix_path, canonical_relative_posix_paths
from .repositories import RepositoryBuildCommand, RepositoryBuildEnvironment
from .retained_libraries import RetainedLibraryExportSet

_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_STORE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_PY_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_PY_DOTTED = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*$")

FORBIDDEN_AMBIENT_PYTHON_ENV_VARS: frozenset[str] = frozenset(
    {
        "CONDA_PREFIX",
        "PIP_CONFIG_FILE",
        "PIP_EXTRA_INDEX_URL",
        "PIP_FIND_LINKS",
        "PIP_INDEX_URL",
        "PIP_REQUIRE_VIRTUALENV",
        "PYTHONBREAKPOINT",
        "PYTHONDEVMODE",
        "PYTHONHOME",
        "PYTHONINSPECT",
        "PYTHONNOUSERSITE",
        "PYTHONOPTIMIZE",
        "PYTHONPATH",
        "PYTHONPLATLIBDIR",
        "PYTHONSAFEPATH",
        "PYTHONSTARTUP",
        "PYTHONUSERBASE",
        "UV_EXTRA_INDEX_URL",
        "UV_INDEX_URL",
        "VIRTUAL_ENV",
    }
)


def _printable_id(value: Any, path: str, *, max_length: int = 256) -> str:
    text = string_value(value, path, max_length=max_length)
    if any(ord(char) < 32 or ord(char) == 127 for char in text):
        fail(path, "requires printable characters")
    return text


def _canonical_path(value: Any, path: str, *, max_length: int = 512) -> str:
    text = string_value(value, path, max_length=max_length)
    canonical = canonical_relative_posix_path(text, label=path).as_posix()
    if canonical != text:
        fail(path, "must be a canonical relative POSIX path")
    return canonical


def _canonical_root_or_path(value: Any, path: str, *, max_length: int = 256) -> str:
    text = string_value(value, path, max_length=max_length)
    if text == ".":
        return "."
    return _canonical_path(text, path, max_length=max_length)


def _paths_overlap(first: str, second: str) -> bool:
    left = first.casefold()
    right = second.casefold()
    return left == right or left.startswith(right + "/") or right.startswith(left + "/")


@dataclass(frozen=True, slots=True)
class RetainedPythonBudget:
    """Explicit finite bounds for Python library verification and staging."""

    max_packages: int = 32
    max_entries: int = 16_384
    max_total_bytes: int = 128 * 1024 * 1024
    max_file_bytes: int = 16 * 1024 * 1024
    max_path_length: int = 240

    def __post_init__(self) -> None:
        label = "RetainedPythonBudget"
        int_value(self.max_packages, f"{label}.max_packages", minimum=1, maximum=64)
        int_value(self.max_entries, f"{label}.max_entries", minimum=1, maximum=65_536)
        int_value(
            self.max_total_bytes,
            f"{label}.max_total_bytes",
            minimum=1,
            maximum=512 * 1024 * 1024,
        )
        int_value(
            self.max_file_bytes,
            f"{label}.max_file_bytes",
            minimum=1,
            maximum=64 * 1024 * 1024,
        )
        int_value(
            self.max_path_length, f"{label}.max_path_length", minimum=32, maximum=1024
        )
        if self.max_file_bytes > self.max_total_bytes:
            fail(f"{label}.max_file_bytes", "cannot exceed max_total_bytes")

    def to_dict(self) -> dict[str, int]:
        return {
            "max_packages": self.max_packages,
            "max_entries": self.max_entries,
            "max_total_bytes": self.max_total_bytes,
            "max_file_bytes": self.max_file_bytes,
            "max_path_length": self.max_path_length,
        }

    @classmethod
    def from_dict(
        cls, value: Any, *, path: str = "RetainedPythonBudget"
    ) -> RetainedPythonBudget:
        data = fields(
            value,
            path=path,
            required=frozenset(
                {
                    "max_packages",
                    "max_entries",
                    "max_total_bytes",
                    "max_file_bytes",
                    "max_path_length",
                }
            ),
        )
        return cls(
            max_packages=int_value(
                data["max_packages"], f"{path}.max_packages", minimum=1, maximum=64
            ),
            max_entries=int_value(
                data["max_entries"], f"{path}.max_entries", minimum=1, maximum=65_536
            ),
            max_total_bytes=int_value(
                data["max_total_bytes"],
                f"{path}.max_total_bytes",
                minimum=1,
                maximum=512 * 1024 * 1024,
            ),
            max_file_bytes=int_value(
                data["max_file_bytes"],
                f"{path}.max_file_bytes",
                minimum=1,
                maximum=64 * 1024 * 1024,
            ),
            max_path_length=int_value(
                data["max_path_length"],
                f"{path}.max_path_length",
                minimum=32,
                maximum=1024,
            ),
        )


@dataclass(frozen=True, slots=True)
class RetainedPythonFileDelta:
    """Explicit byte-bound file change for consumer import/packaging migration."""

    path: str
    before: BlobRef | None
    after: BlobRef | None

    def __post_init__(self) -> None:
        label = "RetainedPythonFileDelta"
        _canonical_path(self.path, f"{label}.path", max_length=512)
        if self.before is not None and not isinstance(self.before, BlobRef):
            fail(f"{label}.before", "requires a BlobRef or null")
        if self.after is not None and not isinstance(self.after, BlobRef):
            fail(f"{label}.after", "requires a BlobRef or null")
        if self.before is None and self.after is None:
            fail(label, "requires at least one of before or after")
        if self.before == self.after:
            fail(label, "before and after must differ")

    def to_dict(self) -> dict[str, object]:
        result: dict[str, object] = {"path": self.path}
        if self.before is not None:
            result["before"] = self.before.to_dict()
        if self.after is not None:
            result["after"] = self.after.to_dict()
        return result

    @classmethod
    def from_dict(
        cls, value: Any, *, path: str = "RetainedPythonFileDelta"
    ) -> RetainedPythonFileDelta:
        data = fields(
            value,
            path=path,
            required=frozenset({"path"}),
            optional=frozenset({"before", "after"}),
        )
        return cls(
            path=_canonical_path(data["path"], f"{path}.path", max_length=512),
            before=(
                BlobRef.from_dict(data["before"], path=f"{path}.before")
                if "before" in data and data["before"] is not None
                else None
            ),
            after=(
                BlobRef.from_dict(data["after"], path=f"{path}.after")
                if "after" in data and data["after"] is not None
                else None
            ),
        )


@dataclass(frozen=True, slots=True)
class RetainedPythonInterpreterSpec:
    """Expected host Python interpreter and platform contract."""

    implementation: str
    major: int
    minor: int
    platform_system: str
    machine: str
    toolchain_identity: ContentIdentity | None = None
    wheel_target_identity: ContentIdentity | None = None

    def __post_init__(self) -> None:
        label = "RetainedPythonInterpreterSpec"
        impl = _printable_id(
            self.implementation, f"{label}.implementation", max_length=64
        )
        if impl not in {"cpython", "pypy"}:
            fail(f"{label}.implementation", "requires cpython or pypy")
        int_value(self.major, f"{label}.major", minimum=3, maximum=9)
        int_value(self.minor, f"{label}.minor", minimum=11, maximum=99)
        _printable_id(self.platform_system, f"{label}.platform_system", max_length=64)
        _printable_id(self.machine, f"{label}.machine", max_length=64)
        if self.toolchain_identity is not None and not isinstance(
            self.toolchain_identity, ContentIdentity
        ):
            fail(f"{label}.toolchain_identity", "requires a ContentIdentity or null")
        if self.wheel_target_identity is not None and not isinstance(
            self.wheel_target_identity, ContentIdentity
        ):
            fail(f"{label}.wheel_target_identity", "requires a ContentIdentity or null")

    def to_dict(self) -> dict[str, object]:
        result: dict[str, object] = {
            "implementation": self.implementation,
            "major": self.major,
            "minor": self.minor,
            "platform_system": self.platform_system,
            "machine": self.machine,
        }
        if self.toolchain_identity is not None:
            result["toolchain_identity"] = self.toolchain_identity.to_dict()
        if self.wheel_target_identity is not None:
            result["wheel_target_identity"] = self.wheel_target_identity.to_dict()
        return result

    @classmethod
    def from_dict(
        cls, value: Any, *, path: str = "RetainedPythonInterpreterSpec"
    ) -> RetainedPythonInterpreterSpec:
        data = fields(
            value,
            path=path,
            required=frozenset(
                {"implementation", "major", "minor", "platform_system", "machine"}
            ),
            optional=frozenset({"toolchain_identity", "wheel_target_identity"}),
        )
        return cls(
            implementation=_printable_id(
                data["implementation"], f"{path}.implementation", max_length=64
            ),
            major=int_value(data["major"], f"{path}.major", minimum=3, maximum=9),
            minor=int_value(data["minor"], f"{path}.minor", minimum=11, maximum=99),
            platform_system=_printable_id(
                data["platform_system"], f"{path}.platform_system", max_length=64
            ),
            machine=_printable_id(data["machine"], f"{path}.machine", max_length=64),
            toolchain_identity=(
                ContentIdentity.from_dict(
                    data["toolchain_identity"], path=f"{path}.toolchain_identity"
                )
                if "toolchain_identity" in data
                and data["toolchain_identity"] is not None
                else None
            ),
            wheel_target_identity=(
                ContentIdentity.from_dict(
                    data["wheel_target_identity"], path=f"{path}.wheel_target_identity"
                )
                if "wheel_target_identity" in data
                and data["wheel_target_identity"] is not None
                else None
            ),
        )


@dataclass(frozen=True, slots=True)
class RetainedPythonProviderBinding:
    """Binding from a retained Python consumer to one qualified library provider."""

    provider_project_id: str
    provider_path: str
    component_revision: ContentIdentity
    import_surface: LibraryImportSurface
    public_interface_identities: tuple[ContentIdentity, ...]
    artifact_kind: str
    package_root: str
    source_prefix: str
    qualification_identity: ContentIdentity
    verifier_identity: ContentIdentity
    policy_identity: ContentIdentity
    authority_projection_identity: ContentIdentity | None = None
    cache_entry_identity: ContentIdentity | None = None
    source_tree_identity: ContentIdentity | None = None
    export_identity: ContentIdentity | None = None
    export_blob: BlobRef | None = None
    dependency_evidence_identity: ContentIdentity | None = None
    namespace_packages: tuple[str, ...] = ()

    ARTIFACT_KINDS: ClassVar[frozenset[str]] = frozenset(
        {"committed-cache", "source", "wheel"}
    )

    def __post_init__(self) -> None:
        label = "RetainedPythonProviderBinding"
        _printable_id(self.provider_project_id, f"{label}.provider_project_id")
        provider_path = _canonical_path(
            self.provider_path, f"{label}.provider_path", max_length=256
        )
        if not isinstance(self.component_revision, ContentIdentity):
            fail(f"{label}.component_revision", "requires a ContentIdentity")
        if not isinstance(self.import_surface, LibraryImportSurface):
            fail(f"{label}.import_surface", "requires a LibraryImportSurface")
        if self.import_surface.language != "python":
            fail(f"{label}.import_surface.language", "must be python")
        if (
            not isinstance(self.public_interface_identities, tuple)
            or not 1 <= len(self.public_interface_identities) <= 256
            or any(
                not isinstance(item, ContentIdentity)
                for item in self.public_interface_identities
            )
        ):
            fail(
                f"{label}.public_interface_identities",
                "requires 1 to 256 typed ContentIdentity entries",
            )
        interface_keys = tuple(item.uri for item in self.public_interface_identities)
        if interface_keys != tuple(sorted(set(interface_keys))):
            fail(
                f"{label}.public_interface_identities",
                "requires unique identities in canonical URI order",
            )
        if self.artifact_kind not in self.ARTIFACT_KINDS:
            fail(
                f"{label}.artifact_kind",
                "must be committed-cache, source, or wheel",
            )
        package_root = _canonical_path(
            self.package_root, f"{label}.package_root", max_length=160
        )
        if package_root == ".literate" or package_root.startswith(".literate/"):
            fail(
                f"{label}.package_root",
                "must not point inside .literate metadata storage",
            )
        if not isinstance(self.source_prefix, str):
            fail(f"{label}.source_prefix", "requires a string")
        if self.source_prefix != "":
            _canonical_path(
                self.source_prefix, f"{label}.source_prefix", max_length=160
            )
        for field_name in (
            "qualification_identity",
            "verifier_identity",
            "policy_identity",
        ):
            if not isinstance(getattr(self, field_name), ContentIdentity):
                fail(f"{label}.{field_name}", "requires a ContentIdentity")

        if self.artifact_kind == "committed-cache":
            parts = provider_path.split("/")
            if not (
                (len(parts) == 3 and parts[:2] == [".literate", "native-projects"])
                or (
                    len(parts) == 4
                    and parts[:3] == ["litai", ".literate", "native-projects"]
                )
            ):
                fail(
                    f"{label}.provider_path",
                    "committed-cache providers must use "
                    "[litai/].literate/native-projects/<name>",
                )
            if not isinstance(self.authority_projection_identity, ContentIdentity):
                fail(
                    f"{label}.authority_projection_identity",
                    "committed-cache provider requires authority_projection_identity",
                )
            if not isinstance(self.cache_entry_identity, ContentIdentity):
                fail(
                    f"{label}.cache_entry_identity",
                    "committed-cache provider requires cache_entry_identity",
                )
            if not isinstance(self.source_tree_identity, ContentIdentity):
                fail(
                    f"{label}.source_tree_identity",
                    "committed-cache provider requires source_tree_identity",
                )
            if (
                self.export_identity is not None
                or self.export_blob is not None
                or self.dependency_evidence_identity is not None
            ):
                fail(
                    label,
                    "committed-cache provider forbids archive export "
                    "or wheel dependency fields",
                )
        else:
            if (
                self.cache_entry_identity is not None
                or self.source_tree_identity is not None
            ):
                fail(
                    label,
                    "archive provider forbids committed-cache entry "
                    "or source_tree fields",
                )
            if self.authority_projection_identity is not None and not isinstance(
                self.authority_projection_identity, ContentIdentity
            ):
                fail(
                    f"{label}.authority_projection_identity",
                    "requires a ContentIdentity or null",
                )
            if not isinstance(self.export_identity, ContentIdentity):
                fail(
                    f"{label}.export_identity",
                    "archive provider requires export_identity",
                )
            if not isinstance(self.export_blob, BlobRef):
                fail(
                    f"{label}.export_blob",
                    "archive provider requires export_blob",
                )
            if (
                self.artifact_kind == "source"
                and self.dependency_evidence_identity is not None
            ):
                fail(
                    f"{label}.dependency_evidence_identity",
                    "only wheel providers may declare dependency_evidence_identity",
                )
            if self.dependency_evidence_identity is not None and not isinstance(
                self.dependency_evidence_identity, ContentIdentity
            ):
                fail(
                    f"{label}.dependency_evidence_identity",
                    "requires a ContentIdentity or null",
                )

        namespaces = string_tuple(
            self.namespace_packages, f"{label}.namespace_packages"
        )
        if len(namespaces) > 32 or namespaces != tuple(sorted(set(namespaces))):
            fail(
                f"{label}.namespace_packages",
                "requires up to 32 unique sorted Python namespace names",
            )
        for ns in namespaces:
            if _PY_DOTTED.fullmatch(ns) is None:
                fail(
                    f"{label}.namespace_packages",
                    "requires valid dotted Python namespace identifiers",
                )

    @property
    def top_level_packages(self) -> tuple[str, ...]:
        roots = {self.import_surface.package.split(".", 1)[0]}
        for cap in self.import_surface.capabilities:
            roots.add(cap.module.split(".", 1)[0])
        return tuple(sorted(roots))

    def to_dict(self) -> dict[str, object]:
        result: dict[str, object] = {
            "provider_project_id": self.provider_project_id,
            "provider_path": self.provider_path,
            "component_revision": self.component_revision.to_dict(),
            "import_surface": self.import_surface.to_dict(),
            "public_interface_identities": [
                item.to_dict() for item in self.public_interface_identities
            ],
            "artifact_kind": self.artifact_kind,
            "package_root": self.package_root,
            "source_prefix": self.source_prefix,
            "qualification_identity": self.qualification_identity.to_dict(),
            "verifier_identity": self.verifier_identity.to_dict(),
            "policy_identity": self.policy_identity.to_dict(),
        }
        if self.authority_projection_identity is not None:
            result["authority_projection_identity"] = (
                self.authority_projection_identity.to_dict()
            )
        if self.cache_entry_identity is not None:
            result["cache_entry_identity"] = self.cache_entry_identity.to_dict()
        if self.source_tree_identity is not None:
            result["source_tree_identity"] = self.source_tree_identity.to_dict()
        if self.export_identity is not None:
            result["export_identity"] = self.export_identity.to_dict()
        if self.export_blob is not None:
            result["export_blob"] = self.export_blob.to_dict()
        if self.dependency_evidence_identity is not None:
            result["dependency_evidence_identity"] = (
                self.dependency_evidence_identity.to_dict()
            )
        if self.namespace_packages:
            result["namespace_packages"] = list(self.namespace_packages)
        return result

    @classmethod
    def from_dict(
        cls, value: Any, *, path: str = "RetainedPythonProviderBinding"
    ) -> RetainedPythonProviderBinding:
        data = fields(
            value,
            path=path,
            required=frozenset(
                {
                    "provider_project_id",
                    "provider_path",
                    "component_revision",
                    "import_surface",
                    "public_interface_identities",
                    "artifact_kind",
                    "package_root",
                    "source_prefix",
                    "qualification_identity",
                    "verifier_identity",
                    "policy_identity",
                }
            ),
            optional=frozenset(
                {
                    "authority_projection_identity",
                    "cache_entry_identity",
                    "source_tree_identity",
                    "export_identity",
                    "export_blob",
                    "dependency_evidence_identity",
                    "namespace_packages",
                }
            ),
        )
        iface_items = list_value(
            data["public_interface_identities"],
            f"{path}.public_interface_identities",
        )
        if not 1 <= len(iface_items) <= 256:
            fail(
                f"{path}.public_interface_identities",
                "requires 1 to 256 identities",
            )
        return cls(
            provider_project_id=_printable_id(
                data["provider_project_id"], f"{path}.provider_project_id"
            ),
            provider_path=_canonical_path(
                data["provider_path"], f"{path}.provider_path", max_length=256
            ),
            component_revision=ContentIdentity.from_dict(
                data["component_revision"], path=f"{path}.component_revision"
            ),
            import_surface=LibraryImportSurface.from_dict(
                data["import_surface"], path=f"{path}.import_surface"
            ),
            public_interface_identities=tuple(
                ContentIdentity.from_dict(
                    item, path=f"{path}.public_interface_identities[{idx}]"
                )
                for idx, item in enumerate(iface_items)
            ),
            artifact_kind=string_value(data["artifact_kind"], f"{path}.artifact_kind"),
            package_root=_canonical_path(
                data["package_root"], f"{path}.package_root", max_length=160
            ),
            source_prefix=data["source_prefix"]
            if data["source_prefix"] == ""
            else _canonical_path(
                data["source_prefix"], f"{path}.source_prefix", max_length=160
            ),
            qualification_identity=ContentIdentity.from_dict(
                data["qualification_identity"], path=f"{path}.qualification_identity"
            ),
            verifier_identity=ContentIdentity.from_dict(
                data["verifier_identity"], path=f"{path}.verifier_identity"
            ),
            policy_identity=ContentIdentity.from_dict(
                data["policy_identity"], path=f"{path}.policy_identity"
            ),
            authority_projection_identity=(
                ContentIdentity.from_dict(
                    data["authority_projection_identity"],
                    path=f"{path}.authority_projection_identity",
                )
                if data.get("authority_projection_identity") is not None
                else None
            ),
            cache_entry_identity=(
                ContentIdentity.from_dict(
                    data["cache_entry_identity"], path=f"{path}.cache_entry_identity"
                )
                if data.get("cache_entry_identity") is not None
                else None
            ),
            source_tree_identity=(
                ContentIdentity.from_dict(
                    data["source_tree_identity"], path=f"{path}.source_tree_identity"
                )
                if data.get("source_tree_identity") is not None
                else None
            ),
            export_identity=(
                ContentIdentity.from_dict(
                    data["export_identity"], path=f"{path}.export_identity"
                )
                if data.get("export_identity") is not None
                else None
            ),
            export_blob=(
                BlobRef.from_dict(data["export_blob"], path=f"{path}.export_blob")
                if data.get("export_blob") is not None
                else None
            ),
            dependency_evidence_identity=(
                ContentIdentity.from_dict(
                    data["dependency_evidence_identity"],
                    path=f"{path}.dependency_evidence_identity",
                )
                if data.get("dependency_evidence_identity") is not None
                else None
            ),
            namespace_packages=string_tuple(
                data.get("namespace_packages", []), f"{path}.namespace_packages"
            ),
        )


@dataclass(frozen=True, slots=True)
class RetainedPythonWorkspacePlan:
    """Explicit sealed Python workspace plan for a retained consumer project."""

    importer_project_id: str
    implementation_root: str
    wrapper_component: str
    harness_inventory_identity: ContentIdentity
    source_scope_identity: ContentIdentity
    artifact_source_mode: str
    offline: bool
    interpreter: RetainedPythonInterpreterSpec
    providers: tuple[RetainedPythonProviderBinding, ...]
    gates: tuple[RepositoryBuildCommand, ...]
    prospective_retired_paths: tuple[str, ...] = ()
    prospective_file_deltas: tuple[RetainedPythonFileDelta, ...] = ()
    runtime_environment: tuple[RepositoryBuildEnvironment, ...] = ()
    budgets: RetainedPythonBudget = RetainedPythonBudget()
    minimum_test_count: int = 1

    SCHEMA: ClassVar[str] = "literate-ai/retained-python-workspace-plan@1"
    ARTIFACT_SOURCE_MODES: ClassVar[frozenset[str]] = frozenset(
        {"committed-cache", "qualification-archive"}
    )

    def __post_init__(self) -> None:
        label = "RetainedPythonWorkspacePlan"
        _printable_id(self.importer_project_id, f"{label}.importer_project_id")
        impl_root = _canonical_root_or_path(
            self.implementation_root, f"{label}.implementation_root", max_length=256
        )
        _canonical_path(
            self.wrapper_component, f"{label}.wrapper_component", max_length=256
        )
        if not isinstance(self.harness_inventory_identity, ContentIdentity):
            fail(f"{label}.harness_inventory_identity", "requires a ContentIdentity")
        if not isinstance(self.source_scope_identity, ContentIdentity):
            fail(f"{label}.source_scope_identity", "requires a ContentIdentity")
        if self.artifact_source_mode not in self.ARTIFACT_SOURCE_MODES:
            fail(
                f"{label}.artifact_source_mode",
                "must be committed-cache or qualification-archive",
            )
        bool_value(self.offline, f"{label}.offline")
        if not isinstance(self.interpreter, RetainedPythonInterpreterSpec):
            fail(f"{label}.interpreter", "requires RetainedPythonInterpreterSpec")
        if not isinstance(self.budgets, RetainedPythonBudget):
            fail(f"{label}.budgets", "requires RetainedPythonBudget")
        int_value(
            self.minimum_test_count,
            f"{label}.minimum_test_count",
            minimum=1,
            maximum=100_000,
        )
        if (
            not isinstance(self.providers, tuple)
            or not 1 <= len(self.providers) <= self.budgets.max_packages
            or any(
                not isinstance(item, RetainedPythonProviderBinding)
                for item in self.providers
            )
        ):
            fail(
                f"{label}.providers",
                "requires 1 to budgets.max_packages typed provider bindings",
            )
        package_roots = tuple(item.package_root for item in self.providers)
        if package_roots != tuple(sorted(set(package_roots))):
            fail(
                f"{label}.providers",
                "requires distinct provider package_root values in sorted order",
            )
        seen_provider_ids: set[str] = set()
        seen_provider_paths: set[str] = set()
        seen_top_packages: dict[str, list[RetainedPythonProviderBinding]] = {}
        seen_modules: dict[str, str] = {}
        for idx, provider in enumerate(self.providers):
            if impl_root != "." and _paths_overlap(provider.package_root, impl_root):
                fail(
                    f"{label}.providers[{idx}].package_root",
                    "must be disjoint from implementation_root",
                )
            for other in self.providers[idx + 1 :]:
                if _paths_overlap(provider.package_root, other.package_root):
                    fail(
                        f"{label}.providers",
                        "provider package_root values must be mutually disjoint",
                    )
            if provider.provider_project_id in seen_provider_ids:
                fail(
                    f"{label}.providers",
                    "duplicate provider_project_id in workspace plan",
                )
            seen_provider_ids.add(provider.provider_project_id)
            if provider.provider_path.casefold() in seen_provider_paths:
                fail(
                    f"{label}.providers",
                    "duplicate or case-colliding provider_path in workspace plan",
                )
            seen_provider_paths.add(provider.provider_path.casefold())
            if self.artifact_source_mode == "committed-cache":
                if provider.artifact_kind != "committed-cache":
                    fail(
                        f"{label}.providers[{idx}].artifact_kind",
                        "committed-cache workspace plan requires "
                        "committed-cache providers",
                    )
            elif provider.artifact_kind == "committed-cache":
                fail(
                    f"{label}.providers[{idx}].artifact_kind",
                    "qualification-archive workspace plan requires "
                    "source or wheel providers",
                )
            for pkg in provider.top_level_packages:
                seen_top_packages.setdefault(pkg.casefold(), []).append(provider)
            for cap in provider.import_surface.capabilities:
                mod_key = cap.module.casefold()
                if mod_key in seen_modules:
                    fail(
                        f"{label}.providers",
                        f"duplicate or case-colliding capability module {cap.module!r}",
                    )
                seen_modules[mod_key] = provider.provider_project_id
        for folded_pkg, owners in seen_top_packages.items():
            if len(owners) > 1:
                for owner in owners:
                    owner_ns = {
                        ns.split(".", 1)[0].casefold()
                        for ns in owner.namespace_packages
                    }
                    if folded_pkg not in owner_ns:
                        fail(
                            f"{label}.providers",
                            f"overlapping top-level Python package {folded_pkg!r} "
                            "requires explicit namespace_packages declaration",
                        )

        retired = string_tuple(
            self.prospective_retired_paths, f"{label}.prospective_retired_paths"
        )
        if len(retired) > 1024:
            fail(f"{label}.prospective_retired_paths", "exceeds maximum of 1024 paths")
        if retired and (
            tuple(
                p.as_posix()
                for p in canonical_relative_posix_paths(
                    retired, label=f"{label}.prospective_retired_paths"
                )
            )
            != retired
            or retired != tuple(sorted(retired))
        ):
            fail(
                f"{label}.prospective_retired_paths",
                "requires canonical sorted unique relative POSIX paths",
            )
        if len({p.casefold() for p in retired}) != len(retired):
            fail(
                f"{label}.prospective_retired_paths",
                "contains case-colliding retired paths",
            )

        if (
            not isinstance(self.prospective_file_deltas, tuple)
            or len(self.prospective_file_deltas) > 256
            or any(
                not isinstance(item, RetainedPythonFileDelta)
                for item in self.prospective_file_deltas
            )
        ):
            fail(
                f"{label}.prospective_file_deltas",
                "requires up to 256 typed RetainedPythonFileDelta entries",
            )
        delta_paths = tuple(item.path for item in self.prospective_file_deltas)
        if delta_paths != tuple(sorted(set(delta_paths))):
            fail(
                f"{label}.prospective_file_deltas",
                "requires unique file delta paths in sorted order",
            )
        if len({p.casefold() for p in delta_paths}) != len(delta_paths):
            fail(
                f"{label}.prospective_file_deltas",
                "contains case-colliding file delta paths",
            )
        retired_folded = {p.casefold() for p in retired}
        for delta_path in delta_paths:
            if delta_path.casefold() in retired_folded:
                fail(
                    f"{label}.prospective_file_deltas",
                    f"path {delta_path!r} cannot be both retired and modified",
                )

        if (
            not isinstance(self.gates, tuple)
            or not 1 <= len(self.gates) <= 128
            or any(not isinstance(item, RepositoryBuildCommand) for item in self.gates)
        ):
            fail(
                f"{label}.gates", "requires 1 to 128 typed RepositoryBuildCommand items"
            )
        if len({item.step_id for item in self.gates}) != len(self.gates):
            fail(f"{label}.gates", "requires distinct gate step_id values")
        for idx, gate in enumerate(self.gates):
            if self.offline and gate.network:
                fail(
                    f"{label}.gates[{idx}].network",
                    "offline workspace plan forbids network-enabled gate commands",
                )
            for env_item in gate.environment:
                if env_item.name.upper() in FORBIDDEN_AMBIENT_PYTHON_ENV_VARS:
                    fail(
                        f"{label}.gates[{idx}].environment",
                        f"forbids ambient Python override variable {env_item.name!r}",
                    )

        if (
            not isinstance(self.runtime_environment, tuple)
            or len(self.runtime_environment) > 64
            or any(
                not isinstance(item, RepositoryBuildEnvironment)
                for item in self.runtime_environment
            )
        ):
            fail(
                f"{label}.runtime_environment",
                "requires up to 64 typed RepositoryBuildEnvironment entries",
            )
        env_names = tuple(item.name for item in self.runtime_environment)
        if env_names != tuple(sorted(set(env_names))):
            fail(
                f"{label}.runtime_environment",
                "requires unique sorted environment variable names",
            )
        for name in env_names:
            if name.upper() in FORBIDDEN_AMBIENT_PYTHON_ENV_VARS:
                fail(
                    f"{label}.runtime_environment",
                    f"forbids ambient Python override variable {name!r}",
                )

    @property
    def identity(self) -> ContentIdentity:
        return canonical_identity(self.to_dict())

    def to_dict(self) -> dict[str, object]:
        result: dict[str, object] = {
            "schema": self.SCHEMA,
            "importer_project_id": self.importer_project_id,
            "implementation_root": self.implementation_root,
            "wrapper_component": self.wrapper_component,
            "harness_inventory_identity": self.harness_inventory_identity.to_dict(),
            "source_scope_identity": self.source_scope_identity.to_dict(),
            "artifact_source_mode": self.artifact_source_mode,
            "offline": self.offline,
            "interpreter": self.interpreter.to_dict(),
            "providers": [item.to_dict() for item in self.providers],
            "gates": [item.to_dict() for item in self.gates],
            "budgets": self.budgets.to_dict(),
            "minimum_test_count": self.minimum_test_count,
        }
        if self.prospective_retired_paths:
            result["prospective_retired_paths"] = list(self.prospective_retired_paths)
        if self.prospective_file_deltas:
            result["prospective_file_deltas"] = [
                item.to_dict() for item in self.prospective_file_deltas
            ]
        if self.runtime_environment:
            result["runtime_environment"] = [
                item.to_dict() for item in self.runtime_environment
            ]
        return result

    @classmethod
    def from_dict(
        cls, value: Any, *, path: str = "RetainedPythonWorkspacePlan"
    ) -> RetainedPythonWorkspacePlan:
        data = contract_fields(
            value,
            path=path,
            schema_uri=cls.SCHEMA,
            required=frozenset(
                {
                    "importer_project_id",
                    "implementation_root",
                    "wrapper_component",
                    "harness_inventory_identity",
                    "source_scope_identity",
                    "artifact_source_mode",
                    "offline",
                    "interpreter",
                    "providers",
                    "gates",
                    "budgets",
                    "minimum_test_count",
                }
            ),
            optional=frozenset(
                {
                    "prospective_retired_paths",
                    "prospective_file_deltas",
                    "runtime_environment",
                }
            ),
        )
        providers_raw = list_value(data["providers"], f"{path}.providers")
        if not 1 <= len(providers_raw) <= 64:
            fail(f"{path}.providers", "requires 1 to 64 providers")
        gates_raw = list_value(data["gates"], f"{path}.gates")
        if not 1 <= len(gates_raw) <= 128:
            fail(f"{path}.gates", "requires 1 to 128 gates")
        deltas_raw = list_value(
            data.get("prospective_file_deltas", []), f"{path}.prospective_file_deltas"
        )
        env_raw = list_value(
            data.get("runtime_environment", []), f"{path}.runtime_environment"
        )
        return cls(
            importer_project_id=_printable_id(
                data["importer_project_id"], f"{path}.importer_project_id"
            ),
            implementation_root=_canonical_root_or_path(
                data["implementation_root"],
                f"{path}.implementation_root",
                max_length=256,
            ),
            wrapper_component=string_value(
                data["wrapper_component"], f"{path}.wrapper_component"
            ),
            harness_inventory_identity=ContentIdentity.from_dict(
                data["harness_inventory_identity"],
                path=f"{path}.harness_inventory_identity",
            ),
            source_scope_identity=ContentIdentity.from_dict(
                data["source_scope_identity"], path=f"{path}.source_scope_identity"
            ),
            artifact_source_mode=string_value(
                data["artifact_source_mode"], f"{path}.artifact_source_mode"
            ),
            offline=bool_value(data["offline"], f"{path}.offline"),
            interpreter=RetainedPythonInterpreterSpec.from_dict(
                data["interpreter"], path=f"{path}.interpreter"
            ),
            providers=tuple(
                RetainedPythonProviderBinding.from_dict(
                    item, path=f"{path}.providers[{idx}]"
                )
                for idx, item in enumerate(providers_raw)
            ),
            gates=tuple(
                RepositoryBuildCommand.from_dict(item, path=f"{path}.gates[{idx}]")
                for idx, item in enumerate(gates_raw)
            ),
            prospective_retired_paths=string_tuple(
                data.get("prospective_retired_paths", []),
                f"{path}.prospective_retired_paths",
            ),
            prospective_file_deltas=tuple(
                RetainedPythonFileDelta.from_dict(
                    item, path=f"{path}.prospective_file_deltas[{idx}]"
                )
                for idx, item in enumerate(deltas_raw)
            ),
            runtime_environment=tuple(
                RepositoryBuildEnvironment.from_dict(
                    item, path=f"{path}.runtime_environment[{idx}]"
                )
                for idx, item in enumerate(env_raw)
            ),
            budgets=RetainedPythonBudget.from_dict(
                data["budgets"], path=f"{path}.budgets"
            ),
            minimum_test_count=int_value(
                data["minimum_test_count"],
                f"{path}.minimum_test_count",
                minimum=1,
                maximum=100_000,
            ),
        )


@dataclass(frozen=True, slots=True)
class RetainedPythonBridgeBinding:
    """Consumer-owned project binding to a sealed Python workspace plan."""

    importer_project_id: str
    workspace_plan_path: str
    workspace_plan: BlobRef
    workspace_plan_identity: ContentIdentity
    source_store_id: str | None = None
    qualification_archive: BlobRef | None = None
    run_identity: ContentIdentity | None = None
    export_set: RetainedLibraryExportSet | None = None

    SCHEMA: ClassVar[str] = "literate-ai/retained-python-bridge-binding@1"

    def __post_init__(self) -> None:
        label = "RetainedPythonBridgeBinding"
        _printable_id(self.importer_project_id, f"{label}.importer_project_id")
        _canonical_path(
            self.workspace_plan_path, f"{label}.workspace_plan_path", max_length=256
        )
        if (
            not isinstance(self.workspace_plan, BlobRef)
            or self.workspace_plan.media_type != "application/json"
        ):
            fail(f"{label}.workspace_plan", "requires a JSON BlobRef")
        if not isinstance(self.workspace_plan_identity, ContentIdentity):
            fail(f"{label}.workspace_plan_identity", "requires a ContentIdentity")
        archive_fields = (
            self.source_store_id,
            self.qualification_archive,
            self.run_identity,
            self.export_set,
        )
        if any(item is not None for item in archive_fields):
            if any(item is None for item in archive_fields):
                fail(
                    label,
                    "qualification-archive bindings require source_store_id, "
                    "qualification_archive, run_identity, and export_set together",
                )
            store_id = string_value(self.source_store_id, f"{label}.source_store_id")
            if _STORE_ID.fullmatch(store_id) is None:
                fail(f"{label}.source_store_id", "must be a safe store identifier")
            if (
                not isinstance(self.qualification_archive, BlobRef)
                or self.qualification_archive.media_type != "application/zip"
            ):
                fail(f"{label}.qualification_archive", "requires a ZIP BlobRef")
            if not isinstance(self.run_identity, ContentIdentity):
                fail(f"{label}.run_identity", "requires a ContentIdentity")
            if not isinstance(self.export_set, RetainedLibraryExportSet):
                fail(f"{label}.export_set", "requires a RetainedLibraryExportSet")

    @property
    def identity(self) -> ContentIdentity:
        return canonical_identity(self.to_dict())

    def to_dict(self) -> dict[str, object]:
        result: dict[str, object] = {
            "schema": self.SCHEMA,
            "importer_project_id": self.importer_project_id,
            "workspace_plan_path": self.workspace_plan_path,
            "workspace_plan": self.workspace_plan.to_dict(),
            "workspace_plan_identity": self.workspace_plan_identity.to_dict(),
        }
        if self.source_store_id is not None:
            result["source_store_id"] = self.source_store_id
        if self.qualification_archive is not None:
            result["qualification_archive"] = self.qualification_archive.to_dict()
        if self.run_identity is not None:
            result["run_identity"] = self.run_identity.to_dict()
        if self.export_set is not None:
            result["export_set"] = self.export_set.to_dict()
        return result

    @classmethod
    def from_dict(
        cls, value: Any, *, path: str = "RetainedPythonBridgeBinding"
    ) -> RetainedPythonBridgeBinding:
        data = contract_fields(
            value,
            path=path,
            schema_uri=cls.SCHEMA,
            required=frozenset(
                {
                    "importer_project_id",
                    "workspace_plan_path",
                    "workspace_plan",
                    "workspace_plan_identity",
                }
            ),
            optional=frozenset(
                {
                    "source_store_id",
                    "qualification_archive",
                    "run_identity",
                    "export_set",
                }
            ),
        )
        return cls(
            importer_project_id=_printable_id(
                data["importer_project_id"], f"{path}.importer_project_id"
            ),
            workspace_plan_path=_canonical_path(
                data["workspace_plan_path"],
                f"{path}.workspace_plan_path",
                max_length=256,
            ),
            workspace_plan=BlobRef.from_dict(
                data["workspace_plan"], path=f"{path}.workspace_plan"
            ),
            workspace_plan_identity=ContentIdentity.from_dict(
                data["workspace_plan_identity"], path=f"{path}.workspace_plan_identity"
            ),
            source_store_id=(
                string_value(data["source_store_id"], f"{path}.source_store_id")
                if data.get("source_store_id") is not None
                else None
            ),
            qualification_archive=(
                BlobRef.from_dict(
                    data["qualification_archive"], path=f"{path}.qualification_archive"
                )
                if data.get("qualification_archive") is not None
                else None
            ),
            run_identity=(
                ContentIdentity.from_dict(
                    data["run_identity"], path=f"{path}.run_identity"
                )
                if data.get("run_identity") is not None
                else None
            ),
            export_set=(
                RetainedLibraryExportSet.from_dict(
                    data["export_set"], path=f"{path}.export_set"
                )
                if data.get("export_set") is not None
                else None
            ),
        )


@dataclass(frozen=True, slots=True)
class RetainedPythonSourceRetirement:
    """Separately acknowledged source-retirement plan after prospective proof."""

    importer_project_id: str
    binding_identity: ContentIdentity
    workspace_plan_identity: ContentIdentity
    prospective_receipt_identity: ContentIdentity
    retired_paths: tuple[str, ...] = ()
    file_deltas: tuple[RetainedPythonFileDelta, ...] = ()

    SCHEMA: ClassVar[str] = "literate-ai/retained-python-source-retirement@1"

    def __post_init__(self) -> None:
        label = "RetainedPythonSourceRetirement"
        _printable_id(self.importer_project_id, f"{label}.importer_project_id")
        for field_name in (
            "binding_identity",
            "workspace_plan_identity",
            "prospective_receipt_identity",
        ):
            if not isinstance(getattr(self, field_name), ContentIdentity):
                fail(f"{label}.{field_name}", "requires a ContentIdentity")
        retired = string_tuple(self.retired_paths, f"{label}.retired_paths")
        if len(retired) > 1024:
            fail(f"{label}.retired_paths", "exceeds maximum of 1024 paths")
        if retired and (
            tuple(
                p.as_posix()
                for p in canonical_relative_posix_paths(
                    retired, label=f"{label}.retired_paths"
                )
            )
            != retired
            or retired != tuple(sorted(retired))
        ):
            fail(
                f"{label}.retired_paths",
                "requires canonical sorted unique relative POSIX paths",
            )
        if len({p.casefold() for p in retired}) != len(retired):
            fail(f"{label}.retired_paths", "contains case-colliding paths")
        if (
            not isinstance(self.file_deltas, tuple)
            or len(self.file_deltas) > 256
            or any(
                not isinstance(item, RetainedPythonFileDelta)
                for item in self.file_deltas
            )
        ):
            fail(
                f"{label}.file_deltas",
                "requires up to 256 typed RetainedPythonFileDelta entries",
            )
        delta_paths = tuple(item.path for item in self.file_deltas)
        if delta_paths != tuple(sorted(set(delta_paths))):
            fail(f"{label}.file_deltas", "requires unique sorted file_deltas paths")
        if len({p.casefold() for p in delta_paths}) != len(delta_paths):
            fail(f"{label}.file_deltas", "contains case-colliding file_deltas paths")
        retired_folded = {p.casefold() for p in retired}
        if any(p.casefold() in retired_folded for p in delta_paths):
            fail(f"{label}.file_deltas", "cannot modify a path listed in retired_paths")
        if not retired and not self.file_deltas:
            fail(label, "requires at least one retired path or file delta")

    @property
    def identity(self) -> ContentIdentity:
        return canonical_identity(self.to_dict())

    def to_dict(self) -> dict[str, object]:
        result: dict[str, object] = {
            "schema": self.SCHEMA,
            "importer_project_id": self.importer_project_id,
            "binding_identity": self.binding_identity.to_dict(),
            "workspace_plan_identity": self.workspace_plan_identity.to_dict(),
            "prospective_receipt_identity": self.prospective_receipt_identity.to_dict(),
        }
        if self.retired_paths:
            result["retired_paths"] = list(self.retired_paths)
        if self.file_deltas:
            result["file_deltas"] = [item.to_dict() for item in self.file_deltas]
        return result

    @classmethod
    def from_dict(
        cls, value: Any, *, path: str = "RetainedPythonSourceRetirement"
    ) -> RetainedPythonSourceRetirement:
        data = contract_fields(
            value,
            path=path,
            schema_uri=cls.SCHEMA,
            required=frozenset(
                {
                    "importer_project_id",
                    "binding_identity",
                    "workspace_plan_identity",
                    "prospective_receipt_identity",
                }
            ),
            optional=frozenset({"retired_paths", "file_deltas"}),
        )
        deltas_raw = list_value(data.get("file_deltas", []), f"{path}.file_deltas")
        return cls(
            importer_project_id=_printable_id(
                data["importer_project_id"], f"{path}.importer_project_id"
            ),
            binding_identity=ContentIdentity.from_dict(
                data["binding_identity"], path=f"{path}.binding_identity"
            ),
            workspace_plan_identity=ContentIdentity.from_dict(
                data["workspace_plan_identity"], path=f"{path}.workspace_plan_identity"
            ),
            prospective_receipt_identity=ContentIdentity.from_dict(
                data["prospective_receipt_identity"],
                path=f"{path}.prospective_receipt_identity",
            ),
            retired_paths=string_tuple(
                data.get("retired_paths", []), f"{path}.retired_paths"
            ),
            file_deltas=tuple(
                RetainedPythonFileDelta.from_dict(
                    item, path=f"{path}.file_deltas[{idx}]"
                )
                for idx, item in enumerate(deltas_raw)
            ),
        )


@dataclass(frozen=True, slots=True)
class RetainedPythonImportOriginObservation:
    """Verified runtime import origin of one bound Python library module."""

    provider_project_id: str
    package_root: str
    module: str
    resolved_origin: str
    origin_sha256: str | None = None

    def __post_init__(self) -> None:
        label = "RetainedPythonImportOriginObservation"
        _printable_id(self.provider_project_id, f"{label}.provider_project_id")
        package_root = _canonical_path(
            self.package_root, f"{label}.package_root", max_length=160
        )
        module = string_value(self.module, f"{label}.module", max_length=512)
        if _PY_DOTTED.fullmatch(module) is None:
            fail(f"{label}.module", "requires a valid dotted Python module name")
        resolved = _canonical_path(
            self.resolved_origin, f"{label}.resolved_origin", max_length=512
        )
        if resolved != package_root and not resolved.startswith(package_root + "/"):
            fail(
                f"{label}.resolved_origin",
                "resolved module origin must remain beneath package_root",
            )
        if self.origin_sha256 is not None:
            digest = string_value(
                self.origin_sha256, f"{label}.origin_sha256", max_length=64
            )
            if _HEX64.fullmatch(digest) is None:
                fail(f"{label}.origin_sha256", "requires 64 lowercase hex characters")

    def to_dict(self) -> dict[str, object]:
        result: dict[str, object] = {
            "provider_project_id": self.provider_project_id,
            "package_root": self.package_root,
            "module": self.module,
            "resolved_origin": self.resolved_origin,
        }
        if self.origin_sha256 is not None:
            result["origin_sha256"] = self.origin_sha256
        return result

    @classmethod
    def from_dict(
        cls, value: Any, *, path: str = "RetainedPythonImportOriginObservation"
    ) -> RetainedPythonImportOriginObservation:
        data = fields(
            value,
            path=path,
            required=frozenset(
                {"provider_project_id", "package_root", "module", "resolved_origin"}
            ),
            optional=frozenset({"origin_sha256"}),
        )
        return cls(
            provider_project_id=_printable_id(
                data["provider_project_id"], f"{path}.provider_project_id"
            ),
            package_root=_canonical_path(
                data["package_root"], f"{path}.package_root", max_length=160
            ),
            module=string_value(data["module"], f"{path}.module", max_length=512),
            resolved_origin=_canonical_path(
                data["resolved_origin"], f"{path}.resolved_origin", max_length=512
            ),
            origin_sha256=(
                string_value(data["origin_sha256"], f"{path}.origin_sha256")
                if data.get("origin_sha256") is not None
                else None
            ),
        )


@dataclass(frozen=True, slots=True)
class RetainedPythonBridgeReceipt:
    """Observed evidence from sealed retained Python workspace qualification."""

    importer_project_id: str
    binding_identity: ContentIdentity
    workspace_plan_identity: ContentIdentity
    consumer_source_tree_identity: ContentIdentity
    provider_materialization_identity: ContentIdentity
    interpreter_observation_identity: ContentIdentity
    import_origins: tuple[RetainedPythonImportOriginObservation, ...]
    executed_stages: tuple[str, ...]
    test_count: int
    prospective: bool
    source_retirement_identity: ContentIdentity | None = None
    retained_receipt_candidate_identity: ContentIdentity | None = None

    SCHEMA: ClassVar[str] = "literate-ai/retained-python-bridge-receipt@1"

    def __post_init__(self) -> None:
        label = "RetainedPythonBridgeReceipt"
        _printable_id(self.importer_project_id, f"{label}.importer_project_id")
        for field_name in (
            "binding_identity",
            "workspace_plan_identity",
            "consumer_source_tree_identity",
            "provider_materialization_identity",
            "interpreter_observation_identity",
        ):
            if not isinstance(getattr(self, field_name), ContentIdentity):
                fail(f"{label}.{field_name}", "requires a ContentIdentity")
        if (
            not isinstance(self.import_origins, tuple)
            or not 1 <= len(self.import_origins) <= 512
            or any(
                not isinstance(item, RetainedPythonImportOriginObservation)
                for item in self.import_origins
            )
        ):
            fail(
                f"{label}.import_origins",
                "requires 1 to 512 typed import origin observations",
            )
        origin_keys = tuple(
            (item.provider_project_id, item.module) for item in self.import_origins
        )
        if origin_keys != tuple(sorted(set(origin_keys))):
            fail(
                f"{label}.import_origins",
                "requires unique import origins sorted by "
                "(provider_project_id, module)",
            )
        stages = string_tuple(self.executed_stages, f"{label}.executed_stages")
        if not 1 <= len(stages) <= 128 or stages != tuple(sorted(set(stages))):
            fail(
                f"{label}.executed_stages",
                "requires 1 to 128 unique sorted stage identifiers",
            )
        int_value(self.test_count, f"{label}.test_count", minimum=1, maximum=1_000_000)
        bool_value(self.prospective, f"{label}.prospective")
        if self.prospective and self.source_retirement_identity is not None:
            fail(
                f"{label}.source_retirement_identity",
                "prospective receipt must not carry source_retirement_identity",
            )
        if self.source_retirement_identity is not None and not isinstance(
            self.source_retirement_identity, ContentIdentity
        ):
            fail(
                f"{label}.source_retirement_identity",
                "requires a ContentIdentity or null",
            )
        if self.retained_receipt_candidate_identity is not None and not isinstance(
            self.retained_receipt_candidate_identity, ContentIdentity
        ):
            fail(
                f"{label}.retained_receipt_candidate_identity",
                "requires a ContentIdentity or null",
            )

    @property
    def identity(self) -> ContentIdentity:
        return canonical_identity(self.to_dict())

    def to_dict(self) -> dict[str, object]:
        result: dict[str, object] = {
            "schema": self.SCHEMA,
            "importer_project_id": self.importer_project_id,
            "binding_identity": self.binding_identity.to_dict(),
            "workspace_plan_identity": self.workspace_plan_identity.to_dict(),
            "consumer_source_tree_identity": (
                self.consumer_source_tree_identity.to_dict()
            ),
            "provider_materialization_identity": (
                self.provider_materialization_identity.to_dict()
            ),
            "interpreter_observation_identity": (
                self.interpreter_observation_identity.to_dict()
            ),
            "import_origins": [item.to_dict() for item in self.import_origins],
            "executed_stages": list(self.executed_stages),
            "test_count": self.test_count,
            "prospective": self.prospective,
        }
        if self.source_retirement_identity is not None:
            result["source_retirement_identity"] = (
                self.source_retirement_identity.to_dict()
            )
        if self.retained_receipt_candidate_identity is not None:
            result["retained_receipt_candidate_identity"] = (
                self.retained_receipt_candidate_identity.to_dict()
            )
        return result

    @classmethod
    def from_dict(
        cls, value: Any, *, path: str = "RetainedPythonBridgeReceipt"
    ) -> RetainedPythonBridgeReceipt:
        data = contract_fields(
            value,
            path=path,
            schema_uri=cls.SCHEMA,
            required=frozenset(
                {
                    "importer_project_id",
                    "binding_identity",
                    "workspace_plan_identity",
                    "consumer_source_tree_identity",
                    "provider_materialization_identity",
                    "interpreter_observation_identity",
                    "import_origins",
                    "executed_stages",
                    "test_count",
                    "prospective",
                }
            ),
            optional=frozenset(
                {
                    "source_retirement_identity",
                    "retained_receipt_candidate_identity",
                }
            ),
        )
        origins_raw = list_value(data["import_origins"], f"{path}.import_origins")
        if not 1 <= len(origins_raw) <= 512:
            fail(f"{path}.import_origins", "requires 1 to 512 observations")
        return cls(
            importer_project_id=_printable_id(
                data["importer_project_id"], f"{path}.importer_project_id"
            ),
            binding_identity=ContentIdentity.from_dict(
                data["binding_identity"], path=f"{path}.binding_identity"
            ),
            workspace_plan_identity=ContentIdentity.from_dict(
                data["workspace_plan_identity"], path=f"{path}.workspace_plan_identity"
            ),
            consumer_source_tree_identity=ContentIdentity.from_dict(
                data["consumer_source_tree_identity"],
                path=f"{path}.consumer_source_tree_identity",
            ),
            provider_materialization_identity=ContentIdentity.from_dict(
                data["provider_materialization_identity"],
                path=f"{path}.provider_materialization_identity",
            ),
            interpreter_observation_identity=ContentIdentity.from_dict(
                data["interpreter_observation_identity"],
                path=f"{path}.interpreter_observation_identity",
            ),
            import_origins=tuple(
                RetainedPythonImportOriginObservation.from_dict(
                    item, path=f"{path}.import_origins[{idx}]"
                )
                for idx, item in enumerate(origins_raw)
            ),
            executed_stages=string_tuple(
                data["executed_stages"], f"{path}.executed_stages"
            ),
            test_count=int_value(
                data["test_count"], f"{path}.test_count", minimum=1, maximum=1_000_000
            ),
            prospective=bool_value(data["prospective"], f"{path}.prospective"),
            source_retirement_identity=(
                ContentIdentity.from_dict(
                    data["source_retirement_identity"],
                    path=f"{path}.source_retirement_identity",
                )
                if data.get("source_retirement_identity") is not None
                else None
            ),
            retained_receipt_candidate_identity=(
                ContentIdentity.from_dict(
                    data["retained_receipt_candidate_identity"],
                    path=f"{path}.retained_receipt_candidate_identity",
                )
                if data.get("retained_receipt_candidate_identity") is not None
                else None
            ),
        )
