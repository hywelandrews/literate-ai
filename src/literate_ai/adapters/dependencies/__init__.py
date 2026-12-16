"""Dependency inventory adapters."""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .admission import (
        python_import_names,
        reconcile_generated_dependencies,
    )
    from .cyclonedx import (
        CycloneDxBomError,
        build_cyclonedx_bom,
        validate_cyclonedx_bom,
        validate_resolved_cyclonedx_bom,
    )
    from .freebsd import FreeBsdElfDependencyObserver
    from .observation import (
        LinuxElfDependencyObserver,
        MacOsMachODependencyObserver,
        NpmDependencyResolver,
        NpmDistributionAuthority,
        NpmLiteralDependencyResolver,
        PortableHostDependencyObserver,
        WindowsPeDependencyObserver,
        declare_optional_python_distributions,
        installed_python_distribution_payload,
        observe_installed_python_distributions,
        observe_npm_distribution,
        parse_dumpbin_dependents,
        parse_dyld_info_links,
        parse_dyld_info_rpaths,
        parse_dyld_info_summary,
        parse_ldconfig_cache,
        parse_llvm_readobj_imports,
        parse_readelf_dynamic,
        resolve_windows_npm_cmd_target,
    )
    from .resolution import CycloneDxLifecycleResolver
    from .types import (
        DependencyObservationError,
        HostDependencyObservation,
    )

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "CycloneDxBomError": (".cyclonedx", "CycloneDxBomError"),
    "CycloneDxLifecycleResolver": (".resolution", "CycloneDxLifecycleResolver"),
    "DependencyObservationError": (".types", "DependencyObservationError"),
    "FreeBsdElfDependencyObserver": (".freebsd", "FreeBsdElfDependencyObserver"),
    "HostDependencyObservation": (".types", "HostDependencyObservation"),
    "LinuxElfDependencyObserver": (".observation", "LinuxElfDependencyObserver"),
    "MacOsMachODependencyObserver": (".observation", "MacOsMachODependencyObserver"),
    "NpmDependencyResolver": (".observation", "NpmDependencyResolver"),
    "NpmDistributionAuthority": (".observation", "NpmDistributionAuthority"),
    "NpmLiteralDependencyResolver": (".observation", "NpmLiteralDependencyResolver"),
    "PortableHostDependencyObserver": (
        ".observation",
        "PortableHostDependencyObserver",
    ),
    "WindowsPeDependencyObserver": (".observation", "WindowsPeDependencyObserver"),
    "build_cyclonedx_bom": (".cyclonedx", "build_cyclonedx_bom"),
    "declare_optional_python_distributions": (
        ".observation",
        "declare_optional_python_distributions",
    ),
    "installed_python_distribution_payload": (
        ".observation",
        "installed_python_distribution_payload",
    ),
    "observe_installed_python_distributions": (
        ".observation",
        "observe_installed_python_distributions",
    ),
    "observe_npm_distribution": (".observation", "observe_npm_distribution"),
    "parse_dumpbin_dependents": (".observation", "parse_dumpbin_dependents"),
    "parse_dyld_info_links": (".observation", "parse_dyld_info_links"),
    "parse_dyld_info_rpaths": (".observation", "parse_dyld_info_rpaths"),
    "parse_dyld_info_summary": (".observation", "parse_dyld_info_summary"),
    "parse_ldconfig_cache": (".observation", "parse_ldconfig_cache"),
    "parse_llvm_readobj_imports": (".observation", "parse_llvm_readobj_imports"),
    "parse_readelf_dynamic": (".observation", "parse_readelf_dynamic"),
    "python_import_names": (".admission", "python_import_names"),
    "reconcile_generated_dependencies": (
        ".admission",
        "reconcile_generated_dependencies",
    ),
    "resolve_windows_npm_cmd_target": (
        ".observation",
        "resolve_windows_npm_cmd_target",
    ),
    "validate_cyclonedx_bom": (".cyclonedx", "validate_cyclonedx_bom"),
    "validate_resolved_cyclonedx_bom": (
        ".cyclonedx",
        "validate_resolved_cyclonedx_bom",
    ),
}

__all__ = [
    "CycloneDxBomError",
    "CycloneDxLifecycleResolver",
    "DependencyObservationError",
    "HostDependencyObservation",
    "FreeBsdElfDependencyObserver",
    "LinuxElfDependencyObserver",
    "MacOsMachODependencyObserver",
    "NpmDependencyResolver",
    "NpmDistributionAuthority",
    "NpmLiteralDependencyResolver",
    "PortableHostDependencyObserver",
    "WindowsPeDependencyObserver",
    "build_cyclonedx_bom",
    "declare_optional_python_distributions",
    "validate_cyclonedx_bom",
    "validate_resolved_cyclonedx_bom",
    "installed_python_distribution_payload",
    "parse_dumpbin_dependents",
    "parse_dyld_info_links",
    "parse_dyld_info_rpaths",
    "parse_dyld_info_summary",
    "parse_ldconfig_cache",
    "parse_llvm_readobj_imports",
    "parse_readelf_dynamic",
    "resolve_windows_npm_cmd_target",
    "python_import_names",
    "observe_installed_python_distributions",
    "observe_npm_distribution",
    "reconcile_generated_dependencies",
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
