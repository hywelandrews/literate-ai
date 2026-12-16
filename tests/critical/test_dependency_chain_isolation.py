"""AST SCC and architectural plane-boundary isolation contracts.

Guards against regression back toward the historical 511-module import cycle
(SCC) and ensures flavor/ecosystem adapters remain isolated behind lazy
registries and PEP 562 package barrels.
"""

from __future__ import annotations

import ast
import importlib
import os
import subprocess
import sys
import unittest
from collections import defaultdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_ROOT = REPO_ROOT / "src"

_MAX_ALLOWED_SCC_SIZE = 10
_MAX_ALLOWED_TOP_LEVEL_SCC_SIZE = 1
_MAX_MIGRATION_REVERSE_SRC = 15
_MAX_FLAVOR_BUILDER_REVERSE_SRC = 30


def _module_name(path: Path, base: Path) -> str:
    rel = path.relative_to(base).with_suffix("")
    parts = list(rel.parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _is_type_checking_guard(node: ast.If) -> bool:
    test = node.test
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
        isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
    )


def _extract_static_imports(
    path: Path,
    module_name: str,
    *,
    is_package: bool,
) -> tuple[set[str], set[str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    imports: set[str] = set()
    top_imports: set[str] = set()
    pkg_parts = module_name.split(".") if is_package else module_name.split(".")[:-1]

    def visit(node: ast.AST, top_level: bool) -> None:
        if isinstance(node, ast.If) and _is_type_checking_guard(node):
            for stmt in node.orelse:
                visit(stmt, top_level)
            return
        top_level = top_level and not isinstance(
            node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
        )
        if isinstance(node, ast.Import):
            for alias in node.names:
                record(alias.name, top_level)
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0:
                base = pkg_parts[: len(pkg_parts) - (node.level - 1)]
                target_base = (
                    ".".join(base + node.module.split("."))
                    if node.module
                    else ".".join(base)
                )
            else:
                target_base = node.module or ""
            if target_base:
                record(target_base, top_level)
                for alias in node.names:
                    if alias.name != "*":
                        record(f"{target_base}.{alias.name}", top_level)
        for child in ast.iter_child_nodes(node):
            visit(child, top_level)

    def record(target: str, top_level: bool) -> None:
        imports.add(target)
        if top_level:
            top_imports.add(target)

    visit(tree, True)
    return imports, top_imports


def _resolve_module(target: str, known: set[str]) -> str | None:
    if target in known:
        return target
    parts = target.split(".")
    while len(parts) > 1:
        parts.pop()
        candidate = ".".join(parts)
        if candidate in known:
            return candidate
    return None


def _build_src_import_graph() -> tuple[
    set[str], dict[str, set[str]], dict[str, set[str]], dict[str, set[str]]
]:
    src_mods = {
        _module_name(path, SRC_ROOT): path
        for path in sorted((SRC_ROOT / "literate_ai").rglob("*.py"))
    }
    known = set(src_mods)
    forward: dict[str, set[str]] = defaultdict(set)
    reverse: dict[str, set[str]] = defaultdict(set)
    top_forward: dict[str, set[str]] = defaultdict(set)
    for mod, path in src_mods.items():
        imports, top_imports = _extract_static_imports(
            path, mod, is_package=path.name == "__init__.py"
        )
        for imp in imports:
            resolved = _resolve_module(imp, known)
            if resolved is not None and resolved != mod:
                forward[mod].add(resolved)
                reverse[resolved].add(mod)
                if imp in top_imports:
                    top_forward[mod].add(resolved)
    return known, forward, reverse, top_forward


def _tarjan_sccs(nodes: set[str], adjacency: dict[str, set[str]]) -> list[list[str]]:
    index_counter = 0
    indices: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    components: list[list[str]] = []

    old_limit = sys.getrecursionlimit()
    sys.setrecursionlimit(max(old_limit, len(nodes) * 4 + 1000))
    try:

        def strongconnect(node: str) -> None:
            nonlocal index_counter
            indices[node] = lowlink[node] = index_counter
            index_counter += 1
            stack.append(node)
            on_stack.add(node)
            for neighbor in sorted(adjacency.get(node, ())):
                if neighbor not in indices:
                    strongconnect(neighbor)
                    lowlink[node] = min(lowlink[node], lowlink[neighbor])
                elif neighbor in on_stack:
                    lowlink[node] = min(lowlink[node], indices[neighbor])
            if lowlink[node] == indices[node]:
                comp: list[str] = []
                while True:
                    member = stack.pop()
                    on_stack.remove(member)
                    comp.append(member)
                    if member == node:
                        break
                components.append(sorted(comp))

        for mod in sorted(nodes):
            if mod not in indices:
                strongconnect(mod)
    finally:
        sys.setrecursionlimit(old_limit)

    components.sort(key=len, reverse=True)
    return components


def _reachable(start: str, adjacency: dict[str, set[str]]) -> set[str]:
    visited = {start}
    pending = [start]
    while pending:
        current = pending.pop()
        for nxt in adjacency.get(current, ()):
            if nxt not in visited:
                visited.add(nxt)
                pending.append(nxt)
    return visited


def _flavor_plane(module_name: str) -> str | None:
    if module_name == "literate_ai.adapters.builders.rust_javascript":
        return None  # Explicitly multi-flavor composite builder.
    if any(
        marker in module_name
        for marker in (
            "builders.elixir",
            "builders.hex",
            "builders.mix",
            "builders.otp_applications",
            "builders.rebar3",
            "standard_mix",
            "qualification_mix",
            "mix_resolution",
            "mix_source",
            "elixir_libraries",
            "mix_projects",
        )
    ):
        return "flavor-elixir"
    if any(
        marker in module_name
        for marker in (
            "builders.rust",
            "builders.cargo",
            "standard_cargo",
            "qualification_cargo",
            "qualification_native_cargo",
            "retained_cargo",
            "rust_library",
            "cargo_workspace",
            "authored_retained_cargo",
        )
    ):
        return "flavor-rust"
    if any(
        marker in module_name
        for marker in (
            "builders.javascript",
            "builders._javascript",
            "javascript_syntax",
            "standard_npm",
            "node_sdk",
        )
    ):
        return "flavor-javascript"
    if any(
        marker in module_name
        for marker in (
            "builders.cpp",
            "builders.bazel",
            "builders.cmake",
            "standard_bazel",
            "cpp_acceptance",
            "conan_packaging",
            "native_cpp_build",
        )
    ):
        return "flavor-cpp"
    if "builders.go" in module_name:
        return "flavor-go"
    if "builders.swift" in module_name:
        return "flavor-swift"
    if "builders.zig" in module_name:
        return "flavor-zig"
    return None


class DependencyChainIsolationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.nodes, cls.forward, cls.reverse, cls.top_forward = _build_src_import_graph()

    def test_max_scc_is_collapsed_and_top_level_imports_are_acyclic(self) -> None:
        sccs = _tarjan_sccs(self.nodes, self.forward)
        max_scc = len(sccs[0])
        self.assertLessEqual(
            max_scc,
            _MAX_ALLOWED_SCC_SIZE,
            f"Max SCC regressed to {max_scc} modules: {sccs[0][:10]}",
        )

        top_sccs = _tarjan_sccs(self.nodes, self.top_forward)
        self.assertLessEqual(
            len(top_sccs[0]),
            _MAX_ALLOWED_TOP_LEVEL_SCC_SIZE,
            f"Top-level import cycle detected: {top_sccs[0]}",
        )

    def test_zero_cross_flavor_static_import_edges(self) -> None:
        violations: list[str] = []
        for source in sorted(self.nodes):
            source_flavor = _flavor_plane(source)
            if source_flavor is None:
                continue
            for target in sorted(self.forward.get(source, ())):
                target_flavor = _flavor_plane(target)
                if target_flavor is not None and target_flavor != source_flavor:
                    violations.append(
                        f"[{source_flavor}] {source} -> [{target_flavor}] {target}"
                    )
        self.assertEqual(
            violations,
            [],
            "Cross-flavor static import edges violate plane isolation:\n"
            + "\n".join(violations),
        )

    def test_blast_radius_of_migration_and_flavor_builders_is_bounded(self) -> None:
        migration = "literate_ai.adapters.project_identity_migration"
        migration_rev = _reachable(migration, self.reverse)
        migration_fwd = _reachable(migration, self.forward)
        self.assertLessEqual(
            len(migration_rev),
            _MAX_MIGRATION_REVERSE_SRC,
            f"{migration} reverse blast radius regressed to {len(migration_rev)}",
        )
        for forbidden in (
            "literate_ai.adapters.builders.elixir",
            "literate_ai.adapters.builders.rust",
            "literate_ai.adapters.builders.javascript",
        ):
            self.assertNotIn(forbidden, migration_rev)
            self.assertNotIn(forbidden, migration_fwd)

        # Ensure scripts/run_samples.py does not statically reach migration.
        run_samples = REPO_ROOT / "scripts" / "run_samples.py"
        if run_samples.is_file():
            sample_imports, _ = _extract_static_imports(
                run_samples, "scripts.run_samples", is_package=False
            )
            self.assertNotIn(migration, sample_imports)

        for builder in (
            "literate_ai.adapters.builders.elixir",
            "literate_ai.adapters.builders.rust",
            "literate_ai.adapters.builders.javascript",
        ):
            rev = _reachable(builder, self.reverse)
            self.assertLessEqual(
                len(rev),
                _MAX_FLAVOR_BUILDER_REVERSE_SRC,
                f"{builder} reverse blast radius regressed to {len(rev)}: "
                f"{sorted(rev)}",
            )

    def test_lazy_barrels_preserve_all_exports_without_eager_flavor_imports(
        self,
    ) -> None:
        for package_name in (
            "literate_ai.adapters.builders",
            "literate_ai.application",
            "literate_ai.adapters.lifecycle",
            "literate_ai.adapters.cache",
            "literate_ai.adapters.dependencies",
            "literate_ai.adapters.models",
            "literate_ai.adapters.intelligence",
            "literate_ai.storage",
        ):
            package = importlib.import_module(package_name)
            self.assertTrue(hasattr(package, "__all__"))
            for symbol in package.__all__:
                self.assertIsNotNone(getattr(package, symbol))

        # Fresh interpreter check: importing standard_project must NOT eagerly
        # import language-specific ecosystem builders.
        env = dict(os.environ)
        env["PYTHONPATH"] = str(SRC_ROOT)
        probe = subprocess.run(
            (
                sys.executable,
                "-c",
                (
                    "import sys, typing; "
                    "from literate_ai.adapters import standard_project; "
                    "loaded = [m for m in ("
                    "'literate_ai.adapters.builders.elixir', "
                    "'literate_ai.adapters.builders.rust', "
                    "'literate_ai.adapters.builders.javascript', "
                    "'literate_ai.adapters.builders.go', "
                    "'literate_ai.adapters.builders.swift', "
                    "'literate_ai.adapters.builders.zig', "
                    "'literate_ai.adapters.builders.cpp', "
                    "'literate_ai.adapters.lifecycle.standard_mix', "
                    "'literate_ai.adapters.lifecycle.standard_cargo', "
                    "'literate_ai.adapters.lifecycle.standard_bazel'"
                    ") if m in sys.modules]; "
                    "assert not loaded, f'eagerly loaded: {loaded}'; "
                    "hints = typing.get_type_hints("
                    "standard_project.ProjectedStandardToolchainClosure); "
                    "assert typing.get_args(hints['bazel_targets'])[0] "
                    "is standard_project.StandardBazelTarget"
                ),
            ),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(probe.returncode, 0, probe.stderr or probe.stdout)

    def test_all_lazy_loader_calls_resolve_valid_modules_and_attributes(self) -> None:
        """Every load_module/load_symbol/load_symbols target in src/ must resolve."""
        known_modules = {
            _module_name(path, SRC_ROOT)
            for path in sorted((SRC_ROOT / "literate_ai").rglob("*.py"))
        }
        failures: list[str] = []
        for path in sorted((SRC_ROOT / "literate_ai").rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id in {"load_module", "load_symbol", "load_symbols"}
                ):
                    args = [
                        arg.value
                        for arg in node.args
                        if isinstance(arg, ast.Constant) and isinstance(arg.value, str)
                    ]
                    if not args:
                        continue
                    module_name = args[0]
                    if module_name not in known_modules:
                        failures.append(
                            f"{path.relative_to(REPO_ROOT)}:{node.lineno}: "
                            f"unknown module {module_name!r}"
                        )
                        continue
                    module = importlib.import_module(module_name)
                    if node.func.id == "load_module":
                        continue
                    for attr in args[1:]:
                        if f"{module_name}.{attr}" in known_modules:
                            failures.append(
                                f"{path.relative_to(REPO_ROOT)}:{node.lineno}: "
                                f"{node.func.id}({module_name!r}, {attr!r}) targets "
                                "a submodule; use load_module() instead"
                            )
                        elif not hasattr(module, attr):
                            failures.append(
                                f"{path.relative_to(REPO_ROOT)}:{node.lineno}: "
                                f"{module_name!r} has no attribute {attr!r}"
                            )
        self.assertEqual(failures, [], "\n".join(failures))


if __name__ == "__main__":
    unittest.main()
