"""Flavor and target-keyed lazy registry for language/build ecosystem adapters.

Prevents core lifecycle planning and verification hubs from statically importing
every language builder or ecosystem adapter (Elixir/Mix, Rust/Cargo, C++/Bazel/
CMake, JavaScript/TypeScript/npm, Go, Swift, Zig).
"""

from __future__ import annotations

import importlib
import sys
from typing import Any

# Maps exported symbol name -> (flavor_plane, dotted_module_path, attr_name)
FLAVOR_SYMBOL_REGISTRY: dict[str, tuple[str, str, str]] = {
    # C++ / Bazel / CMake / Make
    "bazel_resolver_identity": (
        "flavor-cpp",
        "literate_ai.adapters.builders.bazel",
        "bazel_resolver_identity",
    ),
    "discover_bazel_toolchain": (
        "flavor-cpp",
        "literate_ai.adapters.builders.bazel",
        "discover_bazel_toolchain",
    ),
    "discover_cmake_toolchain": (
        "flavor-cpp",
        "literate_ai.adapters.builders.cmake",
        "discover_cmake_toolchain",
    ),
    "discover_cpp_toolchain": (
        "flavor-cpp",
        "literate_ai.adapters.builders.cpp",
        "discover_cpp_toolchain",
    ),
    "bazel_sdk_build_options": (
        "flavor-cpp",
        "literate_ai.adapters.builders.cpp",
        "bazel_sdk_build_options",
    ),
    "discover_make_toolchain": (
        "flavor-cpp",
        "literate_ai.adapters.builders.make",
        "discover_make_toolchain",
    ),
    "cpp_compile_driver_source": (
        "flavor-cpp",
        "literate_ai.adapters.lifecycle.cpp_acceptance",
        "cpp_compile_driver_source",
    ),
    "compiler_driver_source": (
        "flavor-cpp",
        "literate_ai.adapters.native_cpp_build",
        "compiler_driver_source",
    ),
    "StandardBazelLifecyclePorts": (
        "flavor-cpp",
        "literate_ai.adapters.lifecycle.standard_bazel",
        "StandardBazelLifecyclePorts",
    ),
    "StandardBazelTarget": (
        "flavor-cpp",
        "literate_ai.adapters.lifecycle.standard_bazel",
        "StandardBazelTarget",
    ),
    # Elixir / Mix / Hex / OTP
    "ElixirToolchain": (
        "flavor-elixir",
        "literate_ai.adapters.builders.elixir",
        "ElixirToolchain",
    ),
    "discover_elixir_toolchain": (
        "flavor-elixir",
        "literate_ai.adapters.builders.elixir",
        "discover_elixir_toolchain",
    ),
    "HexToolchain": (
        "flavor-elixir",
        "literate_ai.adapters.builders.hex",
        "HexToolchain",
    ),
    "discover_hex_toolchain": (
        "flavor-elixir",
        "literate_ai.adapters.builders.hex",
        "discover_hex_toolchain",
    ),
    "discover_mix_toolchain": (
        "flavor-elixir",
        "literate_ai.adapters.builders.mix",
        "discover_mix_toolchain",
    ),
    "StandardMixLifecyclePorts": (
        "flavor-elixir",
        "literate_ai.adapters.lifecycle.standard_mix",
        "StandardMixLifecyclePorts",
    ),
    "StandardMixTarget": (
        "flavor-elixir",
        "literate_ai.adapters.lifecycle.standard_mix",
        "StandardMixTarget",
    ),
    "is_mix_request": (
        "flavor-elixir",
        "literate_ai.adapters.qualification_mix",
        "is_mix_request",
    ),
    "MIX_BUILD_EVIDENCE_SCHEMAS": (
        "flavor-elixir",
        "literate_ai.adapters.qualification_mix",
        "MIX_BUILD_EVIDENCE_SCHEMAS",
    ),
    "mix_target_document": (
        "flavor-elixir",
        "literate_ai.adapters.qualification_mix",
        "mix_target_document",
    ),
    "verify_qualification_mix_build": (
        "flavor-elixir",
        "literate_ai.adapters.qualification_mix",
        "verify_qualification_mix_build",
    ),
    "MixDependencyEvidence": (
        "flavor-elixir",
        "literate_ai.adapters.dependencies.mix_resolution",
        "MixDependencyEvidence",
    ),
    "project_mix_evidence": (
        "flavor-elixir",
        "literate_ai.adapters.dependencies.mix_resolution",
        "project_mix_evidence",
    ),
    "validate_mix_source_bom": (
        "flavor-elixir",
        "literate_ai.adapters.dependencies.mix_resolution",
        "validate_mix_source_bom",
    ),
    # Rust / Cargo
    "RustToolchain": (
        "flavor-rust",
        "literate_ai.adapters.builders.rust",
        "RustToolchain",
    ),
    "discover_rust_toolchain": (
        "flavor-rust",
        "literate_ai.adapters.builders.rust",
        "discover_rust_toolchain",
    ),
    "discover_cargo_toolchain": (
        "flavor-rust",
        "literate_ai.adapters.builders.cargo",
        "discover_cargo_toolchain",
    ),
    "StandardCargoLifecyclePorts": (
        "flavor-rust",
        "literate_ai.adapters.lifecycle.standard_cargo",
        "StandardCargoLifecyclePorts",
    ),
    "StandardCargoTarget": (
        "flavor-rust",
        "literate_ai.adapters.lifecycle.standard_cargo",
        "StandardCargoTarget",
    ),
    "_retain_rust_harness_compilers": (
        "flavor-rust",
        "literate_ai.adapters.lifecycle.standard_cargo",
        "_retain_rust_harness_compilers",
    ),
    "_RustHarnessCompilerObservations": (
        "flavor-rust",
        "literate_ai.adapters.lifecycle.standard_cargo",
        "_RustHarnessCompilerObservations",
    ),
    "verify_qualification_cargo_build": (
        "flavor-rust",
        "literate_ai.adapters.qualification_cargo",
        "verify_qualification_cargo_build",
    ),
    "verify_rust_harness_execution": (
        "flavor-rust",
        "literate_ai.adapters.rust_library_harness_execution",
        "verify_rust_harness_execution",
    ),
    "execute_rust_library_harness": (
        "flavor-rust",
        "literate_ai.adapters.rust_library_harness_execution",
        "execute_rust_library_harness",
    ),
    "_result_values_differ": (
        "flavor-rust",
        "literate_ai.adapters.rust_library_harness_execution",
        "_result_values_differ",
    ),
    # JavaScript / TypeScript / Node / npm
    "discover_node_toolchain": (
        "flavor-javascript",
        "literate_ai.adapters.builders.javascript",
        "discover_node_toolchain",
    ),
    "discover_npm_toolchain": (
        "flavor-javascript",
        "literate_ai.adapters.builders.javascript",
        "discover_npm_toolchain",
    ),
    "discover_typescript_toolchain": (
        "flavor-javascript",
        "literate_ai.adapters.node_sdk_tools",
        "discover_typescript_toolchain",
    ),
    "StandardNpmTarget": (
        "flavor-javascript",
        "literate_ai.adapters.lifecycle.standard_npm",
        "StandardNpmTarget",
    ),
    "chunked_python_driver": (
        "flavor-javascript",
        "literate_ai.adapters.javascript_syntax_driver",
        "chunked_python_driver",
    ),
    "standalone_syntax_source": (
        "flavor-javascript",
        "literate_ai.adapters.javascript_syntax_driver",
        "standalone_syntax_source",
    ),
    # Python
    "discover_python_toolchain": (
        "flavor-python",
        "literate_ai.adapters.builders.python",
        "discover_python_toolchain",
    ),
    "StandardPythonTarget": (
        "flavor-python",
        "literate_ai.adapters.lifecycle.standard_python",
        "StandardPythonTarget",
    ),
    # Go
    "discover_go_toolchain": (
        "flavor-go",
        "literate_ai.adapters.builders.go",
        "discover_go_toolchain",
    ),
    # Zig
    "DEFAULT_ZIG_MINIMUM_VERSION": (
        "flavor-zig",
        "literate_ai.adapters.builders.zig",
        "DEFAULT_ZIG_MINIMUM_VERSION",
    ),
    "discover_zig_toolchain": (
        "flavor-zig",
        "literate_ai.adapters.builders.zig",
        "discover_zig_toolchain",
    ),
}


def load_flavor_symbol(name: str) -> Any:
    """Lazily import and return one Flavor/ecosystem symbol by registered name."""
    entry = FLAVOR_SYMBOL_REGISTRY.get(name)
    if entry is None:
        raise KeyError(f"unknown flavor registry symbol: {name!r}")
    _flavor, module_path, attr_name = entry
    module = importlib.import_module(module_path)
    return getattr(module, attr_name)


def load_module_symbol(module_path: str, attr_name: str) -> Any:
    """Lazily import *module_path* and return *attr_name*."""
    module = importlib.import_module(module_path)
    return getattr(module, attr_name)


def is_loaded_flavor_instance(obj: object, name: str) -> bool:
    """Check ``isinstance(obj, cls)`` without importing ``cls``'s module if unloaded."""
    _flavor, module_path, class_name = FLAVOR_SYMBOL_REGISTRY[name]
    module = sys.modules.get(module_path)
    if module is None:
        return False
    cls = getattr(module, class_name, None)
    return isinstance(cls, type) and isinstance(obj, cls)


def is_loaded_flavor_exact_type(obj: object, name: str) -> bool:
    """Check ``type(obj) is cls`` without importing ``cls``'s module if unloaded."""
    _flavor, module_path, class_name = FLAVOR_SYMBOL_REGISTRY[name]
    module = sys.modules.get(module_path)
    if module is None:
        return False
    cls = getattr(module, class_name, None)
    return isinstance(cls, type) and type(obj) is cls


__all__ = [
    "FLAVOR_SYMBOL_REGISTRY",
    "is_loaded_flavor_exact_type",
    "is_loaded_flavor_instance",
    "load_flavor_symbol",
    "load_module_symbol",
]
