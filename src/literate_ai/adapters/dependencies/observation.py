"""Portable host closure observation facade and inspector-tool parsers."""

from __future__ import annotations

import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from literate_ai.adapters.freebsd_loader_paths import FreeBsdLoaderPaths
from literate_ai.adapters.linux_loader_paths import LinuxLoaderPaths
from literate_ai.adapters.macos_loader_paths import MacOsLoaderPaths

from .observation_common import (
    _MACHO_MAGICS as _MACHO_MAGICS,
)
from .observation_common import (
    _MAX_OBSERVED_FILES as _MAX_OBSERVED_FILES,
)
from .observation_common import (
    _MAX_TOOL_OUTPUT as _MAX_TOOL_OUTPUT,
)
from .observation_common import (
    _artifact_root as _artifact_root,
)
from .observation_common import (
    _explicit_artifact_files as _explicit_artifact_files,
)
from .observation_common import (
    _explicit_library_roots as _explicit_library_roots,
)
from .observation_common import (
    _file_component as _file_component,
)
from .observation_common import (
    _file_component_ref as _file_component_ref,
)
from .observation_common import (
    _file_digest as _file_digest,
)
from .observation_common import (
    _is_elf as _is_elf,
)
from .observation_common import (
    _is_macho as _is_macho,
)
from .observation_common import (
    _is_pe as _is_pe,
)
from .observation_common import (
    _native_artifact_files as _native_artifact_files,
)
from .observation_common import (
    _native_dependency_edges as _native_dependency_edges,
)
from .observation_common import (
    _normalized_observation as _normalized_observation,
)
from .observation_common import (
    _ordered_unique as _ordered_unique,
)
from .observation_common import (
    _regular_tree_files as _regular_tree_files,
)
from .observation_common import (
    _require_tool as _require_tool,
)
from .observation_common import (
    _resolve_command as _resolve_command,
)
from .observation_common import (
    _resolve_non_symlink_tool as _resolve_non_symlink_tool,
)
from .observation_common import (
    _resolved_bound_tool as _resolved_bound_tool,
)
from .observation_common import (
    _run_bounded_tool as _run_bounded_tool,
)
from .observation_common import (
    _stable_file_bytes as _stable_file_bytes,
)
from .observation_common import (
    _stable_file_chunks as _stable_file_chunks,
)
from .observation_common import (
    _stat_binding_identity as _stat_binding_identity,
)
from .observation_common import (
    _stat_identity as _stat_identity,
)
from .observation_common import (
    _symlink_chain_snapshot as _symlink_chain_snapshot,
)
from .observation_common import (
    is_host_native_executable,
)
from .observation_facts import (
    _BOOT_SESSION as _BOOT_SESSION,
)
from .observation_facts import (
    _BOOT_SESSION_UUID as _BOOT_SESSION_UUID,
)
from .observation_facts import (
    _FREEBSD_LOADER_FACT_KIND as _FREEBSD_LOADER_FACT_KIND,
)
from .observation_facts import (
    _INSPECTION_FACTS as _INSPECTION_FACTS,
)
from .observation_facts import (
    _INSPECTION_FACTS_LIMIT as _INSPECTION_FACTS_LIMIT,
)
from .observation_facts import (
    _INSPECTION_WORKERS as _INSPECTION_WORKERS,
)
from .observation_facts import (
    _MAX_DEPENDENCY_FACTS_BYTES as _MAX_DEPENDENCY_FACTS_BYTES,
)
from .observation_facts import (
    _PE_IMPORT_FACT_KIND as _PE_IMPORT_FACT_KIND,
)
from .observation_facts import (
    _PERSISTED as _PERSISTED,
)
from .observation_facts import (
    DEPENDENCY_FACTS_SCHEMA,
    use_persistent_dependency_facts,
)
from .observation_facts import (
    _content_fact_key as _content_fact_key,
)
from .observation_facts import (
    _decoded_inspection_entry as _decoded_inspection_entry,
)
from .observation_facts import (
    _forget_inspection_facts as _forget_inspection_facts,
)
from .observation_facts import (
    _MachOMaterializedFile as _MachOMaterializedFile,
)
from .observation_facts import (
    _macos_boot_session as _macos_boot_session,
)
from .observation_facts import (
    _remember_inspection_fact as _remember_inspection_fact,
)
from .observation_facts import (
    _save_persistent_dependency_facts as _save_persistent_dependency_facts,
)
from .observation_facts import (
    _strings as _strings,
)
from .observation_linux import (
    LinuxElfDependencyObserver,
    parse_ldconfig_cache,
    parse_readelf_dynamic,
)
from .observation_linux import (
    _elf_component as _elf_component,
)
from .observation_linux import (
    _elf_ref as _elf_ref,
)
from .observation_linux import (
    _ElfImage as _ElfImage,
)
from .observation_linux import (
    _find_linux_ldconfig as _find_linux_ldconfig,
)
from .observation_linux import (
    _inspect_elf as _inspect_elf,
)
from .observation_linux import (
    _parse_readelf_architecture as _parse_readelf_architecture,
)
from .observation_linux import (
    _resolve_exact_elf_candidate as _resolve_exact_elf_candidate,
)
from .observation_macos import (
    _UUID as _UUID,
)
from .observation_macos import (
    MacOsMachODependencyObserver,
    parse_dyld_info_links,
    parse_dyld_info_rpaths,
    parse_dyld_info_summary,
)
from .observation_macos import (
    _macho_component as _macho_component,
)
from .observation_macos import (
    _macho_materialized_file as _macho_materialized_file,
)
from .observation_macos import (
    _macho_ref as _macho_ref,
)
from .observation_macos import (
    _MachOImage as _MachOImage,
)
from .observation_npm import (
    _MAX_NPM_FILE_BYTES as _MAX_NPM_FILE_BYTES,
)
from .observation_npm import (
    _MAX_NPM_GRAPH_BYTES as _MAX_NPM_GRAPH_BYTES,
)
from .observation_npm import (
    _MAX_NPM_GRAPH_FILES as _MAX_NPM_GRAPH_FILES,
)
from .observation_npm import (
    _MAX_NPM_GRAPH_MANIFEST_BYTES as _MAX_NPM_GRAPH_MANIFEST_BYTES,
)
from .observation_npm import (
    _MAX_NPM_GRAPH_PACKAGES as _MAX_NPM_GRAPH_PACKAGES,
)
from .observation_npm import (
    _MAX_NPM_OWNERSHIP_MANIFEST_BYTES as _MAX_NPM_OWNERSHIP_MANIFEST_BYTES,
)
from .observation_npm import (
    _NPM_PACKAGE_NAME as _NPM_PACKAGE_NAME,
)
from .observation_npm import (
    NpmDependencyResolver,
    NpmDistributionAuthority,
    NpmLiteralDependencyResolver,
    observe_npm_distribution,
)
from .observation_npm import (
    _npm_bounded_file_digest as _npm_bounded_file_digest,
)
from .observation_npm import (
    _npm_component_ref as _npm_component_ref,
)
from .observation_npm import (
    _npm_dependency_declarations as _npm_dependency_declarations,
)
from .observation_npm import (
    _npm_entrypoint_specifiers as _npm_entrypoint_specifiers,
)
from .observation_npm import (
    _npm_local_internal_import_targets as _npm_local_internal_import_targets,
)
from .observation_npm import (
    _npm_package_graph as _npm_package_graph,
)
from .observation_npm import (
    _npm_package_own_files as _npm_package_own_files,
)
from .observation_npm import (
    _npm_runtime_javascript_sources as _npm_runtime_javascript_sources,
)
from .observation_npm import (
    _npm_selector_target as _npm_selector_target,
)
from .observation_npm import (
    _NpmDependencyDeclaration as _NpmDependencyDeclaration,
)
from .observation_npm import (
    _record_npm_edge_property as _record_npm_edge_property,
)
from .observation_npm import (
    _require_npm_selector as _require_npm_selector,
)
from .observation_npm import (
    _resolve_installed_npm_dependency as _resolve_installed_npm_dependency,
)
from .observation_npm import (
    _safe_installed_npm_candidate as _safe_installed_npm_candidate,
)
from .observation_npm import (
    _safe_npm_package_tree as _safe_npm_package_tree,
)
from .observation_npm_launcher import (
    _BAZELISK_PLATFORM_BINARY as _BAZELISK_PLATFORM_BINARY,
)
from .observation_npm_launcher import (
    _ELF_MACHINES as _ELF_MACHINES,
)
from .observation_npm_launcher import (
    _MACHO_CPU_TYPES as _MACHO_CPU_TYPES,
)
from .observation_npm_launcher import (
    _MAX_NPM_CMD_SHIM_BYTES as _MAX_NPM_CMD_SHIM_BYTES,
)
from .observation_npm_launcher import (
    _MAX_NPM_CMD_SHIM_LINE_BYTES as _MAX_NPM_CMD_SHIM_LINE_BYTES,
)
from .observation_npm_launcher import (
    _MAX_NPM_CMD_SHIM_LINES as _MAX_NPM_CMD_SHIM_LINES,
)
from .observation_npm_launcher import (
    _PE_MACHINES as _PE_MACHINES,
)
from .observation_npm_launcher import (
    _WINDOWS_NPM_CMD_SHIM_DISPATCH as _WINDOWS_NPM_CMD_SHIM_DISPATCH,
)
from .observation_npm_launcher import (
    _WINDOWS_NPM_CMD_SHIM_PREFIX as _WINDOWS_NPM_CMD_SHIM_PREFIX,
)
from .observation_npm_launcher import (
    _WINDOWS_NPM_CMD_SHIM_SEGMENT as _WINDOWS_NPM_CMD_SHIM_SEGMENT,
)
from .observation_npm_launcher import (
    _bazelisk_host_binary_name as _bazelisk_host_binary_name,
)
from .observation_npm_launcher import (
    _executable_architecture as _executable_architecture,
)
from .observation_npm_launcher import (
    _nearest_package_root as _nearest_package_root,
)
from .observation_npm_launcher import (
    _npm_command_matches as _npm_command_matches,
)
from .observation_npm_launcher import (
    _npm_command_name as _npm_command_name,
)
from .observation_npm_launcher import (
    _npm_declared_bin_target as _npm_declared_bin_target,
)
from .observation_npm_launcher import (
    _npm_expected_package_root as _npm_expected_package_root,
)
from .observation_npm_launcher import (
    _npm_launcher_dependencies as _npm_launcher_dependencies,
)
from .observation_npm_launcher import (
    _npm_launcher_package_root as _npm_launcher_package_root,
)
from .observation_npm_launcher import (
    _npm_manifest_document as _npm_manifest_document,
)
from .observation_npm_launcher import (
    _npm_toolchain_launcher_dependencies as _npm_toolchain_launcher_dependencies,
)
from .observation_npm_launcher import (
    _require_no_link_components as _require_no_link_components,
)
from .observation_npm_launcher import (
    _windows_npm_cmd_target as _windows_npm_cmd_target,
)
from .observation_npm_launcher import (
    resolve_windows_npm_cmd_target,
)
from .observation_python import (
    _installed_python_import_aliases as _installed_python_import_aliases,
)
from .observation_python import (
    _is_derived_python_bytecode as _is_derived_python_bytecode,
)
from .observation_python import (
    _python_distribution_component as _python_distribution_component,
)
from .observation_python import (
    _python_import_names_from_payload as _python_import_names_from_payload,
)
from .observation_python import (
    declare_optional_python_distributions,
    installed_python_distribution_payload,
    observe_installed_python_distributions,
)
from .observation_windows import (
    WindowsPeDependencyObserver,
    parse_dumpbin_dependents,
    parse_llvm_readobj_imports,
)
from .observation_windows import (
    _find_windows_pe_inspector as _find_windows_pe_inspector,
)
from .observation_windows import (
    _inspect_pe_imports as _inspect_pe_imports,
)
from .observation_windows import (
    _parse_dumpbin_import_records as _parse_dumpbin_import_records,
)
from .observation_windows import (
    _parse_llvm_readobj_import_records as _parse_llvm_readobj_import_records,
)
from .observation_windows import (
    _pe_closure as _pe_closure,
)
from .observation_windows import (
    _pe_component as _pe_component,
)
from .observation_windows import (
    _pe_ref as _pe_ref,
)
from .observation_windows import (
    _PeImage as _PeImage,
)
from .observation_windows import (
    _PeInspector as _PeInspector,
)
from .observation_windows import (
    _PeUnavailableDelayImport as _PeUnavailableDelayImport,
)
from .observation_windows import (
    _resolve_pe_import as _resolve_pe_import,
)
from .observation_windows import (
    _resolve_pe_toolchain_input as _resolve_pe_toolchain_input,
)
from .observation_windows import (
    _windows_environment_snapshot as _windows_environment_snapshot,
)
from .observation_windows_apiset import (
    _api_set_text as _api_set_text,
)
from .observation_windows_apiset import (
    _api_set_u32 as _api_set_u32,
)
from .observation_windows_apiset import (
    _is_windows_api_set_contract as _is_windows_api_set_contract,
)
from .observation_windows_apiset import (
    _load_windows_api_set_schema as _load_windows_api_set_schema,
)
from .observation_windows_apiset import (
    _parse_windows_api_set_namespace as _parse_windows_api_set_namespace,
)
from .observation_windows_apiset import (
    _pe_api_set_component as _pe_api_set_component,
)
from .observation_windows_apiset import (
    _pe_api_set_ref as _pe_api_set_ref,
)
from .observation_windows_apiset import (
    _pe_section_bytes as _pe_section_bytes,
)
from .observation_windows_apiset import (
    _PeApiSetBinding as _PeApiSetBinding,
)
from .observation_windows_apiset import (
    _WindowsApiSetResolution as _WindowsApiSetResolution,
)
from .observation_windows_apiset import (
    _WindowsApiSetSchema as _WindowsApiSetSchema,
)
from .types import DependencyObservationError, HostDependencyObservation


class PortableHostDependencyObserver:
    """Select a complete host-native observer or fail closed."""

    def __init__(
        self,
        *,
        toolchain_commands: Sequence[Sequence[str]] = (),
        lifecycle_commands: Sequence[str] = (),
        python_requirements: Sequence[str] = (),
        library_roots: Sequence[Path] = (),
        windows_environment: Mapping[str, str] | None = None,
        macos_loader_paths: MacOsLoaderPaths | None = None,
        macos_inspection_environment: Mapping[str, str] | None = None,
        linux_loader_paths: LinuxLoaderPaths | None = None,
        freebsd_loader_paths: FreeBsdLoaderPaths | None = None,
        artifact_files: Sequence[Path] | None = None,
        toolchain_runtime_paths: bool = False,
    ) -> None:
        self.toolchain_commands = tuple(tuple(item) for item in toolchain_commands)
        self.lifecycle_commands = tuple(lifecycle_commands)
        self.python_requirements = tuple(python_requirements)
        self.library_roots = _explicit_library_roots(library_roots)
        self.windows_environment = _windows_environment_snapshot(windows_environment)
        if macos_loader_paths is not None and not isinstance(
            macos_loader_paths, MacOsLoaderPaths
        ):
            raise ValueError("macOS loader paths must be a typed projection")
        self.macos_loader_paths = macos_loader_paths
        self.macos_inspection_environment = (
            dict(macos_inspection_environment)
            if macos_inspection_environment is not None
            else None
        )
        if linux_loader_paths is not None and not isinstance(
            linux_loader_paths, LinuxLoaderPaths
        ):
            raise ValueError("Linux loader paths must be a typed projection")
        self.linux_loader_paths = linux_loader_paths
        if freebsd_loader_paths is not None and not isinstance(
            freebsd_loader_paths, FreeBsdLoaderPaths
        ):
            raise ValueError("FreeBSD loader paths must be a typed projection")
        self.freebsd_loader_paths = freebsd_loader_paths
        self.artifact_files = _explicit_artifact_files(artifact_files)
        if type(toolchain_runtime_paths) is not bool:
            raise TypeError("Toolchain runtime-path selection requires a boolean")
        self.toolchain_runtime_paths = toolchain_runtime_paths

    def observe(
        self, build: Mapping[str, object], *, root_ref: str
    ) -> HostDependencyObservation:
        if sys.platform == "darwin":
            native = MacOsMachODependencyObserver(
                toolchain_commands=self.toolchain_commands,
                lifecycle_commands=self.lifecycle_commands,
                library_roots=self.library_roots,
                loader_paths=self.macos_loader_paths,
                **(
                    {"inspection_environment": self.macos_inspection_environment}
                    if self.macos_inspection_environment is not None
                    else {}
                ),
                artifact_files=self.artifact_files,
                toolchain_runtime_paths=self.toolchain_runtime_paths,
            ).observe(build, root_ref=root_ref)
        elif sys.platform.startswith("linux"):
            native = LinuxElfDependencyObserver(
                toolchain_commands=self.toolchain_commands,
                lifecycle_commands=self.lifecycle_commands,
                library_roots=self.library_roots,
                loader_paths=self.linux_loader_paths,
                artifact_files=self.artifact_files,
                toolchain_runtime_paths=self.toolchain_runtime_paths,
            ).observe(build, root_ref=root_ref)
        elif sys.platform.startswith("freebsd"):
            from .freebsd import FreeBsdElfDependencyObserver

            native = FreeBsdElfDependencyObserver(
                toolchain_commands=self.toolchain_commands,
                lifecycle_commands=self.lifecycle_commands,
                library_roots=self.library_roots,
                loader_paths=self.freebsd_loader_paths,
                artifact_files=self.artifact_files,
            ).observe(build, root_ref=root_ref)
        elif sys.platform in {"win32", "cygwin"}:
            native = WindowsPeDependencyObserver(
                toolchain_commands=self.toolchain_commands,
                lifecycle_commands=self.lifecycle_commands,
                library_roots=self.library_roots,
                environment=self.windows_environment,
                artifact_files=self.artifact_files,
            ).observe(build, root_ref=root_ref)
        else:
            raise DependencyObservationError(
                "dependencies.host-unsupported",
                f"no complete host dependency observer exists for {sys.platform!r}",
            )
        if not self.python_requirements:
            return native
        packages = observe_installed_python_distributions(
            self.python_requirements, root_ref=root_ref
        )
        return _normalized_observation(
            (*native.components, *packages.components),
            (*native.edges, *packages.edges),
        )


__all__ = [
    "DEPENDENCY_FACTS_SCHEMA",
    "DependencyObservationError",
    "HostDependencyObservation",
    "LinuxElfDependencyObserver",
    "MacOsMachODependencyObserver",
    "NpmDependencyResolver",
    "NpmDistributionAuthority",
    "NpmLiteralDependencyResolver",
    "PortableHostDependencyObserver",
    "WindowsPeDependencyObserver",
    "declare_optional_python_distributions",
    "installed_python_distribution_payload",
    "is_host_native_executable",
    "observe_installed_python_distributions",
    "observe_npm_distribution",
    "parse_dumpbin_dependents",
    "parse_dyld_info_links",
    "parse_dyld_info_rpaths",
    "parse_dyld_info_summary",
    "parse_ldconfig_cache",
    "parse_llvm_readobj_imports",
    "parse_readelf_dynamic",
    "resolve_windows_npm_cmd_target",
    "use_persistent_dependency_facts",
]
