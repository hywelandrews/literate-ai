"""Fine-grained upstream dependency-closure pinning, test pin cache, and impact engine.

Any code in ``literate-ai`` that does not affect a test module's upstream
dependency closure produces the identical dependency-closure pin digest, allowing
verified cached test passes to be reused safely without re-execution. Any edit to
a test file, any transitively imported ``src/`` or ``tests/`` helper module, or
any declared contract/fixture/schema/flavor/skill input invalidates the pin digest
and forces fresh execution.
"""

from __future__ import annotations

import ast
import fnmatch
import hashlib
import importlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

PIN_SCHEMA = "literate-ai/test-module-pin@2"
PIN_CACHE_SCHEMA = "literate-ai/test-pin-cache@2"
IMPACT_PLAN_SCHEMA = "literate-ai/test-impact-plan@1"
TEST_TIER_MANIFEST_SCHEMA = "literate-ai/ci-test-tiers@1"
DEFAULT_PIN_CACHE_RELPATH = "_build/cache/test-pins.json"
DEFAULT_IMPACT_MAP_RELPATH = ".literate-impact/coverage-map.sqlite"
DEFAULT_IMPACT_IDENTITY_RELPATH = ".literate-impact/coverage-map.identity.json"
DEFAULT_TEST_TIER_MANIFEST_RELPATH = ".github/ci-test-tiers.json"
DEFAULT_MAX_IMPACT_RATIO = 0.45

BASELINE_CONTRACT_MODULES: tuple[str, ...] = (
    "tests.smoke.test_schema_catalog",
    "tests.smoke.test_agent_skill_catalog",
    "tests.smoke.test_cli_help",
    "tests.critical.test_wire_contract_versions",
    "tests.critical.test_ci_action_pins",
    "tests.critical.test_dependency_chain_isolation",
)

_COMMON_PIN_INPUTS = (
    "Makefile",
    "pyproject.toml",
    "uv.lock",
    "scripts/run_checkpointed_unittests.py",
    "src/literate_ai/parallel_unittests.py",
    "src/literate_ai/parallel_unittest_worker.py",
    "src/literate_ai/test_checkpointing.py",
    "src/literate_ai/test_impact.py",
)

# Paths whose modification fails closed to the full test suite because they
# underpin identity, filesystem safety, storage, CI selection, or security.
SHARED_CORE_ESCALATION_FILES: frozenset[str] = frozenset(
    {
        *_COMMON_PIN_INPUTS,
        DEFAULT_TEST_TIER_MANIFEST_RELPATH,
        "scripts/select_ci_profile.py",
        "src/literate_ai/_filesystem.py",
        "src/literate_ai/contracts/identity.py",
        "src/literate_ai/storage.py",
        "src/literate_ai/storage/__init__.py",
        "src/literate_ai/storage/cas.py",
    }
)
SHARED_CORE_ESCALATION_PREFIXES: tuple[str, ...] = (
    "src/literate_ai/security/",
    "src/literate_ai/security.py",
)

# Explicit repository data-root bindings for contract/catalog tests whose behavior
# depends on non-Python assets outside Python AST imports.
_TEST_ASSET_INPUT_ROOTS: dict[str, tuple[str, ...]] = {
    "tests.smoke.test_schema_catalog": (
        "schemas",
        "pyproject.toml",
        "src/literate_ai/project_template",
    ),
    "tests.smoke.test_agent_skill_catalog": ("SKILL.md", "skills/agent"),
    "tests.smoke.test_cli_help": ("docs/user/configuration-and-cli.md",),
    "tests.smoke.test_wheel_smoke": (
        "pyproject.toml",
        "src/literate_ai/project_template",
    ),
    "tests.smoke.test_agent_entrypoints": (
        "SKILL.md",
        "skills/agent",
        "AGENTS.md",
        "CLAUDE.md",
    ),
    "tests.smoke.test_models_workflows": ("workflows", "routing", "model-selections"),
    "tests.critical.test_ci_action_pins": (
        ".github/workflows",
        ".github/ci-matrix.json",
        ".github/ci-module-durations.json",
        ".github/ci-test-tiers.json",
        "scripts/select_ci_profile.py",
    ),
    "tests.critical.test_ci_impact_run": (
        ".github/workflows/ci.yml",
        "Makefile",
        "pyproject.toml",
    ),
    "tests.critical.test_receipt_evidence_inventory": (
        ".github/workflows/ci.yml",
        "Makefile",
    ),
    "tests.critical.test_dependency_chain_isolation": (
        "src/literate_ai",
        "scripts/run_samples.py",
    ),
    "tests.critical.test_roadmap_dependencies": ("docs/development/roadmap.md",),
}

# Maps changed non-Python asset prefixes to the contract tests they directly affect.
_ASSET_PREFIX_TO_TESTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("schemas/", ("tests.smoke.test_schema_catalog",)),
    ("docs/user/configuration-and-cli.md", ("tests.smoke.test_cli_help",)),
    (
        "src/literate_ai/project_template/",
        ("tests.smoke.test_schema_catalog", "tests.smoke.test_wheel_smoke"),
    ),
    (
        "skills/agent/",
        (
            "tests.smoke.test_agent_skill_catalog",
            "tests.smoke.test_agent_entrypoints",
        ),
    ),
    (
        "SKILL.md",
        (
            "tests.smoke.test_agent_skill_catalog",
            "tests.smoke.test_agent_entrypoints",
        ),
    ),
    ("workflows/", ("tests.smoke.test_models_workflows",)),
    ("routing/", ("tests.smoke.test_models_workflows",)),
    ("model-selections/", ("tests.smoke.test_models_workflows",)),
    (
        ".github/workflows/",
        (
            "tests.critical.test_ci_action_pins",
            "tests.critical.test_ci_impact_run",
            "tests.critical.test_receipt_evidence_inventory",
        ),
    ),
    (".github/ci-matrix.json", ("tests.critical.test_ci_action_pins",)),
)


@dataclass(frozen=True, slots=True)
class TestModulePin:
    """Deterministic upstream dependency-closure pin for one unittest module."""

    test_module: str
    pin_digest: str
    input_count: int
    python_version: str
    inputs: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, object]:
        return {
            "schema": PIN_SCHEMA,
            "test_module": self.test_module,
            "pin_digest": self.pin_digest,
            "input_count": self.input_count,
            "python_version": self.python_version,
            "inputs": list(self.inputs),
        }


@dataclass(frozen=True, slots=True)
class TestPinCacheEntry:
    """One verified passing test module entry stored in :class:`TestPinCache`."""

    test_module: str
    pin_digest: str
    status: str
    recorded_at: str
    duration_s: float = 0.0

    def to_dict(self) -> dict[str, object]:
        return {
            "pin_digest": self.pin_digest,
            "status": self.status,
            "recorded_at": self.recorded_at,
            "duration_s": round(float(self.duration_s), 4),
        }


@dataclass(frozen=True, slots=True)
class ImpactPlan:
    """Structured hybrid impact & pin-cache selection plan."""

    changed_paths: tuple[str, ...]
    planes: tuple[str, ...]
    escalated: bool
    escalation_reason: str | None
    total_test_modules: int
    baseline_modules: tuple[str, ...]
    impacted_modules: tuple[str, ...]
    selected_modules: tuple[str, ...]
    cached_hit_modules: tuple[str, ...]
    modules_to_run: tuple[str, ...]
    pin_cache_hit_rate: float
    coverage_map_used: bool
    pin_cache_corrupt: bool

    def to_dict(self) -> dict[str, object]:
        return {
            "schema": IMPACT_PLAN_SCHEMA,
            "changed_paths": list(self.changed_paths),
            "planes": list(self.planes),
            "escalated": self.escalated,
            "escalation_reason": self.escalation_reason,
            "total_test_modules": self.total_test_modules,
            "baseline_modules": list(self.baseline_modules),
            "impacted_modules": list(self.impacted_modules),
            "selected_modules": list(self.selected_modules),
            "cached_hit_modules": list(self.cached_hit_modules),
            "modules_to_run": list(self.modules_to_run),
            "pin_cache_hit_rate": round(self.pin_cache_hit_rate, 4),
            "coverage_map_used": self.coverage_map_used,
            "pin_cache_corrupt": self.pin_cache_corrupt,
        }


def _atomic_write_json(path: Path, payload: Mapping[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(payload, separators=(",", ":"), sort_keys=True) + "\n"
    descriptor, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        if os.name == "nt":
            deadline = time.monotonic() + 2.0
            delay = 0.005
            while True:
                try:
                    os.replace(tmp_path, path)
                    break
                except PermissionError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(delay)
                    delay = min(delay * 2, 0.05)
        else:
            os.replace(tmp_path, path)
    finally:
        tmp_path.unlink(missing_ok=True)


class TestPinCache:
    """Compact JSON cache mapping ``test_module -> {pin_digest, status, ...}``.

    Corrupt, truncated, or schema-mismatched cache files fail closed: they are
    treated as an empty cache with ``corrupt=True`` so no test is skipped from
    untrusted cache state.
    """

    def __init__(
        self,
        path: Path,
        entries: Mapping[str, TestPinCacheEntry] | None = None,
        *,
        corrupt: bool = False,
    ) -> None:
        self.path = Path(path)
        self.entries: dict[str, TestPinCacheEntry] = (
            dict(entries) if entries is not None else {}
        )
        self.corrupt = corrupt

    @classmethod
    def load(cls, path: Path) -> TestPinCache:
        cache_path = Path(path)
        if not cache_path.is_file():
            return cls(cache_path, {}, corrupt=False)
        try:
            raw = json.loads(cache_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or raw.get("schema") != PIN_CACHE_SCHEMA:
                return cls(cache_path, {}, corrupt=True)
            raw_entries = raw.get("entries")
            if not isinstance(raw_entries, dict):
                return cls(cache_path, {}, corrupt=True)
            parsed: dict[str, TestPinCacheEntry] = {}
            for module, record in raw_entries.items():
                if not isinstance(module, str) or not isinstance(record, dict):
                    return cls(cache_path, {}, corrupt=True)
                digest = record.get("pin_digest")
                status = record.get("status")
                recorded_at = record.get("recorded_at", "")
                duration_s = record.get("duration_s", 0.0)
                if (
                    not isinstance(digest, str)
                    or not digest.startswith("sha256:")
                    or len(digest) != 71
                    or status not in {"passed", "failed"}
                    or not isinstance(recorded_at, str)
                    or not isinstance(duration_s, (int, float))
                ):
                    return cls(cache_path, {}, corrupt=True)
                parsed[module] = TestPinCacheEntry(
                    test_module=module,
                    pin_digest=digest,
                    status=status,
                    recorded_at=recorded_at,
                    duration_s=float(duration_s),
                )
            return cls(cache_path, parsed, corrupt=False)
        except (OSError, UnicodeError, json.JSONDecodeError, ValueError, TypeError):
            return cls(cache_path, {}, corrupt=True)

    def is_hit(self, test_module: str, pin_digest: str) -> bool:
        if self.corrupt:
            return False
        entry = self.entries.get(test_module)
        return (
            entry is not None
            and entry.status == "passed"
            and entry.pin_digest == pin_digest
        )

    def record_pass(
        self, test_module: str, pin_digest: str, *, duration_s: float = 0.0
    ) -> None:
        self.corrupt = False
        self.entries[test_module] = TestPinCacheEntry(
            test_module=test_module,
            pin_digest=pin_digest,
            status="passed",
            recorded_at=datetime.now(UTC).isoformat(),
            duration_s=duration_s,
        )

    def record_passes(
        self, passed: Mapping[str, str], durations: Mapping[str, float] | None = None
    ) -> None:
        if not passed:
            return
        self.corrupt = False
        now = datetime.now(UTC).isoformat()
        for module, pin_digest in passed.items():
            duration = 0.0 if durations is None else float(durations.get(module, 0.0))
            self.entries[module] = TestPinCacheEntry(
                test_module=module,
                pin_digest=pin_digest,
                status="passed",
                recorded_at=now,
                duration_s=duration,
            )

    def save(self) -> None:
        payload = {
            "schema": PIN_CACHE_SCHEMA,
            "python_version": f"{sys.version_info.major}.{sys.version_info.minor}",
            "updated_at": datetime.now(UTC).isoformat(),
            "entries": {
                module: self.entries[module].to_dict()
                for module in sorted(self.entries)
            },
        }
        _atomic_write_json(self.path, payload)
        try:
            if (
                os.environ.get("LITAI_LIVE_SITE") != "0"
                and (self.path.parent.parent / "index.html").is_file()
            ):
                from literate_ai.adapters.html_site import notify_live_site_cache

                notify_live_site_cache(self.path)
        except (OSError, RuntimeError):
            pass


def classify_planes(changed_paths: Sequence[str]) -> tuple[str, ...]:
    """Classify repository-relative POSIX paths into architectural planes."""

    planes: set[str] = set()
    for raw in changed_paths:
        path = raw
        while path.startswith("./"):
            path = path[2:]
        if not path:
            continue
        matched_specific = False

        # Documentation plane
        if (
            path.startswith(("docs/", "media/"))
            or path
            in {
                "README.md",
                "CHANGELOG.md",
                "CONTRIBUTING.md",
                "PROJECT.md",
                "labs/README.md",
                ".github/workflows/conference-pages.yml",
                "scripts/build_conference_site.mjs",
                "scripts/verify_conference_browser.mjs",
            }
            or (path.startswith("verification/") and path.endswith(".json"))
        ):
            planes.add("docs")
            matched_specific = True

        # Flavor / ecosystem planes
        if (
            path.startswith(
                (
                    "flavors/lang-cpp/",
                    "flavors/build-bazel/",
                    "flavors/build-cmake/",
                    "flavors/package-conan/",
                    "samples/bazel-",
                    "samples/cmake-",
                    "samples/conan-",
                    "samples/cpp-",
                    "skills/specification-to-source/bazel-build-system/",
                    "skills/specification-to-source/cmake-build-system/",
                    "skills/specification-to-source/cpp-ecosystem/",
                    "skills/specification-to-source/cpp17-portable-json-application/",
                    "src/literate_ai/adapters/builders/bazel.py",
                    "src/literate_ai/adapters/builders/cmake.py",
                    "src/literate_ai/adapters/builders/cpp.py",
                    "src/literate_ai/adapters/conan_packaging.py",
                    "src/literate_ai/adapters/native_cpp_build.py",
                    "src/literate_ai/adapters/lifecycle/standard_bazel.py",
                    "src/literate_ai/adapters/lifecycle/cpp_acceptance.py",
                )
            )
            or path == ".bazelversion"
        ):
            planes.add("flavor-cpp")
            matched_specific = True

        if path.startswith(
            (
                "flavors/build-mix/",
                "flavors/lang-elixir/",
                "samples/elixir-",
                "scripts/stage_elixir_",
                "skills/specification-to-source/elixir-portable-application/",
                "skills/specification-to-source/mix-build-system/",
                "src/literate_ai/adapters/builders/elixir.py",
                "src/literate_ai/adapters/builders/hex.py",
                "src/literate_ai/adapters/builders/mix",
                "src/literate_ai/adapters/builders/otp_applications.py",
                "src/literate_ai/adapters/builders/rebar3.py",
                "src/literate_ai/adapters/lifecycle/standard_mix.py",
                "src/literate_ai/adapters/qualification_mix.py",
                "src/literate_ai/adapters/dependencies/mix_",
                "src/literate_ai/contracts/elixir_libraries.py",
                "src/literate_ai/contracts/mix_projects.py",
            )
        ):
            planes.add("flavor-elixir")
            matched_specific = True

        if path.startswith(
            (
                "flavors/build-cargo/",
                "flavors/lang-rust/",
                "flavors/package-cargo/",
                "samples/rust-",
                "samples/full-stack-rust-js/",
                "skills/specification-to-source/cargo-build-system/",
                "skills/specification-to-source/rust-ecosystem/",
                "skills/specification-to-source/rust-portable-json-application/",
                "src/literate_ai/adapters/builders/cargo.py",
                "src/literate_ai/adapters/builders/rust.py",
                "src/literate_ai/adapters/builders/rust_javascript.py",
                "src/literate_ai/adapters/lifecycle/standard_cargo.py",
                "src/literate_ai/adapters/qualification_cargo",
                "src/literate_ai/adapters/qualification_native_cargo.py",
                "src/literate_ai/adapters/retained_cargo_",
                "src/literate_ai/adapters/rust_library_",
                "src/literate_ai/adapters/authored_retained_cargo.py",
            )
        ):
            planes.add("flavor-rust")
            matched_specific = True

        if path.startswith(
            (
                "flavors/lang-javascript/",
                "flavors/lang-typescript/",
                "flavors/package-npm/",
                "flavors/ui-react/",
                "skills/specification-to-source/javascript-",
                "skills/specification-to-source/typescript-",
                "src/literate_ai/adapters/builders/_javascript_syntax.py",
                "src/literate_ai/adapters/builders/javascript.py",
                "src/literate_ai/adapters/builders/rust_javascript.py",
                "src/literate_ai/adapters/javascript_syntax_driver.py",
                "src/literate_ai/adapters/lifecycle/standard_npm.py",
                "src/literate_ai/adapters/node_sdk_",
            )
        ):
            planes.add("flavor-javascript")
            matched_specific = True

        if path.startswith(
            (
                "flavors/lang-go/",
                "skills/specification-to-source/go-portable-application/",
                "src/literate_ai/adapters/builders/go.py",
            )
        ):
            planes.add("flavor-go")
            matched_specific = True

        if path.startswith(
            (
                "flavors/lang-swift/",
                "flavors/toolchain-swift-",
                "skills/specification-to-source/swift-portable-json-application/",
                "src/literate_ai/adapters/builders/swift.py",
            )
        ):
            planes.add("flavor-swift")
            matched_specific = True

        if path.startswith(
            (
                "flavors/lang-zig/",
                "flavors/toolchain-zig-cc/",
                "skills/specification-to-source/zig-portable-application/",
                "src/literate_ai/adapters/builders/zig.py",
            )
        ):
            planes.add("flavor-zig")
            matched_specific = True

        if path.startswith(
            (
                "flavors/accel-nvidia-cuda/",
                "samples/cuda-",
                "skills/specification-to-source/generate-nvidia-cuda-application/",
            )
        ):
            planes.add("flavor-cuda")
            matched_specific = True

        # OS planes
        if path.startswith(
            (
                "flavors/os-macos/",
                "flavors/package-brew/",
                "samples/macos-",
                "src/literate_ai/adapters/macos_",
                "src/literate_ai/adapters/mac_project_contract.py",
            )
        ):
            planes.add("os-macos")
            matched_specific = True

        if path.startswith(
            (
                "flavors/os-windows/",
                "flavors/package-chocolatey/",
                "flavors/package-winget/",
                "samples/windows-",
                "scripts/find-compatible-python.cmd",
                "scripts/windows_release_gate.py",
                "src/literate_ai/adapters/windows_",
                "src/literate_ai/adapters/retained_windows_",
            )
        ):
            planes.add("os-windows")
            matched_specific = True

        if path.startswith(
            (
                "flavors/os-freebsd/",
                "flavors/package-pkg/",
                "samples/freebsd-",
                "src/literate_ai/adapters/freebsd_",
                "src/literate_ai/adapters/native_sdk_freebsd.py",
                "src/literate_ai/adapters/retained_posix_acl.py",
                "src/literate_ai/adapters/retained_project_freebsd_package.py",
            )
        ):
            planes.add("os-freebsd")
            matched_specific = True

        # Codegen kernel plane (specs -> source generation, flavors, builders, samples)
        if path.startswith(
            (
                "flavors/",
                "skills/specification-to-source/",
                "samples/",
                "bootstrap/",
                "workflows/",
                "routing/",
                "model-selections/",
                "src/literate_ai/adapters/builders/",
                "src/literate_ai/adapters/models/",
                "src/literate_ai/adapters/source_generation",
                "src/literate_ai/adapters/generation_",
                "src/literate_ai/adapters/standard_project.py",
                "src/literate_ai/adapters/standard_rebuild.py",
                "src/literate_ai/adapters/lifecycle/",
                "src/literate_ai/adapters/cache/",
                "src/literate_ai/application/orchestrator.py",
                "src/literate_ai/application/generation_",
                "src/literate_ai/application/component_generation_",
                "src/literate_ai/application/source_generation_",
                "src/literate_ai/application/standard_project_lifecycle.py",
                "src/literate_ai/source_to_specification/",
                "src/literate_ai/bootstrap/",
            )
        ) or path in {"pyproject.toml", "Makefile"}:
            planes.add("codegen-kernel")
            matched_specific = True

        # Control-plane (CLI, governance, identity, tasks, skills, tests, scripts)
        if not matched_specific or path.startswith(
            (
                "src/literate_ai/cli/",
                "src/literate_ai/contracts/",
                "src/literate_ai/adapters/project_",
                "src/literate_ai/adapters/conversion_authority.py",
                "src/literate_ai/adapters/retained_",
                "src/literate_ai/projects.py",
                "src/literate_ai/test_",
                "src/literate_ai/parallel_unittest",
                "skills/agent/",
                "schemas/",
                "scripts/",
                "tests/",
            )
        ):
            if "docs" not in planes or not path.startswith("docs/"):
                if not (
                    path.startswith("docs/")
                    or path
                    in {
                        "README.md",
                        "CHANGELOG.md",
                        "CONTRIBUTING.md",
                        "PROJECT.md",
                        "labs/README.md",
                    }
                ):
                    planes.add("control-plane")

    return tuple(sorted(planes))


def _git_lines(repository: Path, *args: str) -> tuple[str, ...]:
    completed = subprocess.run(
        ("git", "-C", str(repository), *args),
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if completed.returncode != 0:
        return ()
    return tuple(line.strip() for line in completed.stdout.splitlines() if line.strip())


def discover_changed_paths(
    repository: Path, *, base_ref: str = "origin/main"
) -> tuple[str, ...]:
    """Return repository-relative POSIX paths changed in branch diff + working tree."""

    repo = repository.resolve(strict=True)
    changed: set[str] = set()

    # Working tree (staged, unstaged, untracked)
    status = subprocess.run(
        ("git", "-C", str(repo), "status", "--porcelain=v1", "-z"),
        check=False,
        capture_output=True,
        timeout=30,
    )
    if status.returncode == 0 and status.stdout:
        entries = status.stdout.split(b"\0")
        index = 0
        while index < len(entries):
            raw = entries[index]
            index += 1
            if len(raw) < 4:
                continue
            code = raw[:2].decode("utf-8", errors="replace")
            rel = os.fsdecode(raw[3:])
            if rel:
                changed.add(rel)
            if "R" in code or "C" in code:
                if "R" in code and index < len(entries) and entries[index]:
                    changed.add(os.fsdecode(entries[index]))
                index += 1

    # Disable rename folding: both the removal and addition affect selection.
    merge_base = _git_lines(repo, "merge-base", "HEAD", base_ref)
    if merge_base or not changed:
        diff = subprocess.run(
            (
                "git",
                "-C",
                str(repo),
                "diff",
                "--name-only",
                "--no-renames",
                "-z",
                f"{merge_base[0]}...HEAD" if merge_base else "HEAD~1..HEAD",
            ),
            check=False,
            capture_output=True,
            timeout=30,
        )
        if diff.returncode == 0:
            changed.update(os.fsdecode(rel) for rel in diff.stdout.split(b"\0") if rel)

    return tuple(sorted(changed))


def _is_type_checking_guard(node: ast.If) -> bool:
    test = node.test
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
        isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
    )


def _extract_lazy_export_map(tree: ast.Module, package_name: str) -> dict[str, str]:
    """Parse PEP 562 ``_LAZY_EXPORTS`` dicts to enable symbol-level pin tracking."""

    mapping: dict[str, str] = {}
    for stmt in tree.body:
        target_name: str | None = None
        value: ast.AST | None = None
        if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            target_name = stmt.target.id
            value = stmt.value
        elif (
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Name)
        ):
            target_name = stmt.targets[0].id
            value = stmt.value
        if target_name != "_LAZY_EXPORTS" or not isinstance(value, ast.Dict):
            continue
        for key_node, val_node in zip(value.keys, value.values, strict=True):
            if (
                isinstance(key_node, ast.Constant)
                and isinstance(key_node.value, str)
                and isinstance(val_node, ast.Tuple)
                and len(val_node.elts) >= 1
                and isinstance(val_node.elts[0], ast.Constant)
                and isinstance(val_node.elts[0].value, str)
            ):
                rel_mod = val_node.elts[0].value
                if rel_mod.startswith("."):
                    target_mod = f"{package_name}{rel_mod}"
                else:
                    target_mod = rel_mod
                mapping[key_node.value] = target_mod
    return mapping


def _discover_test_modules(repo_root: Path) -> tuple[str, ...]:
    tests_root = (repo_root / "tests").resolve()
    if not tests_root.is_dir():
        return ()
    found: list[str] = []

    def walk(directory: Path) -> None:
        for entry in sorted(directory.iterdir()):
            if (
                entry.is_file()
                and entry.suffix == ".py"
                and fnmatch.fnmatchcase(entry.name, "test*.py")
            ):
                rel = entry.relative_to(repo_root).with_suffix("")
                found.append(".".join(rel.parts))
            elif (
                entry.is_dir()
                and not entry.name.startswith((".", "__"))
                and (entry / "__init__.py").is_file()
            ):
                walk(entry)

    walk(tests_root)
    return tuple(sorted(found))


def _is_shared_core_escalation(path: str) -> bool:
    return path in SHARED_CORE_ESCALATION_FILES or path.startswith(
        SHARED_CORE_ESCALATION_PREFIXES
    )


def _read_coverage_map_impact(
    repo_root: Path, changed_paths: Sequence[str]
) -> tuple[bool, set[str]]:
    """Query optional ancestor-verified dynamic coverage map if present and valid.

    Returns ``(coverage_map_used, impacted_test_modules)``.
    """

    db_path = repo_root / DEFAULT_IMPACT_MAP_RELPATH
    id_path = repo_root / DEFAULT_IMPACT_IDENTITY_RELPATH
    if not db_path.is_file() or not id_path.is_file():
        return False, set()
    try:
        identity = json.loads(id_path.read_text(encoding="utf-8"))
        revision = identity.get("git_revision") if isinstance(identity, dict) else None
        if not isinstance(revision, str) or len(revision) < 7:
            return False, set()
        ancestor = subprocess.run(
            (
                "git",
                "-C",
                str(repo_root),
                "merge-base",
                "--is-ancestor",
                revision,
                "HEAD",
            ),
            check=False,
            capture_output=True,
            timeout=15,
        )
        if ancestor.returncode != 0:
            return False, set()

        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            if not {"file", "context", "line_bits"}.issubset(tables):
                return False, set()
            changed_abs = {
                str((repo_root / rel).resolve())
                for rel in changed_paths
                if rel.endswith(".py")
            }
            changed_rel = {rel for rel in changed_paths if rel.endswith(".py")}
            if not changed_rel:
                return True, set()
            file_ids: list[int] = []
            for file_id, filename in conn.execute("SELECT id, path FROM file"):
                norm = Path(filename).as_posix()
                if filename in changed_abs or any(
                    norm.endswith("/" + rel) or norm == rel for rel in changed_rel
                ):
                    file_ids.append(int(file_id))
            if not file_ids:
                return True, set()
            placeholders = ",".join("?" for _ in file_ids)
            query = (
                "SELECT DISTINCT c.context FROM line_bits lb "
                "JOIN context c ON lb.context_id = c.id "
                f"WHERE lb.file_id IN ({placeholders}) AND c.context != ''"
            )
            impacted = {
                str(row[0]).split("::", 1)[0]
                for row in conn.execute(query, file_ids)
                if isinstance(row[0], str) and str(row[0]).startswith("tests.")
            }
            return True, impacted
        finally:
            conn.close()
    except (
        OSError,
        sqlite3.Error,
        ValueError,
        json.JSONDecodeError,
        subprocess.TimeoutExpired,
    ):
        return False, set()


class DependencyChainImpactAnalyzer:
    """Computes upstream dependency-closure pins and hybrid source->test impact."""

    def __init__(
        self,
        repo_root: Path,
        *,
        max_impact_ratio: float = DEFAULT_MAX_IMPACT_RATIO,
    ) -> None:
        self.repo_root = Path(repo_root).resolve(strict=True)
        self.max_impact_ratio = max_impact_ratio
        self._python_version = sys.version.split()[0]
        self._file_sha_cache: dict[str, str] = {}
        self._module_to_path: dict[str, Path] = {}
        self._relpath_to_module: dict[str, str] = {}
        self._lazy_exports: dict[str, dict[str, str]] = {}
        self._forward: dict[str, set[str]] = defaultdict(set)
        self._reverse: dict[str, set[str]] = defaultdict(set)
        self._test_modules: tuple[str, ...] = ()
        self._parse_errors: dict[str, str] = {}
        self._indexed = False

    def _ensure_indexed(self) -> None:
        if self._indexed:
            return
        self._indexed = True

        src_root = self.repo_root / "src"
        tests_root = self.repo_root / "tests"

        if src_root.is_dir():
            for path in sorted(src_root.rglob("*.py")):
                rel = path.relative_to(src_root).with_suffix("")
                parts = list(rel.parts)
                if parts and parts[-1] == "__init__":
                    parts = parts[:-1]
                if not parts:
                    continue
                mod = ".".join(parts)
                self._module_to_path[mod] = path
                rel_posix = path.relative_to(self.repo_root).as_posix()
                self._relpath_to_module[rel_posix] = mod

        if tests_root.is_dir():
            for path in sorted(tests_root.rglob("*.py")):
                rel = path.relative_to(self.repo_root).with_suffix("")
                parts = list(rel.parts)
                if parts and parts[-1] == "__init__":
                    parts = parts[:-1]
                if not parts:
                    continue
                mod = ".".join(parts)
                self._module_to_path[mod] = path
                rel_posix = path.relative_to(self.repo_root).as_posix()
                self._relpath_to_module[rel_posix] = mod

        scripts_root = self.repo_root / "scripts"
        if scripts_root.is_dir():
            for path in sorted(scripts_root.rglob("*.py")):
                rel = path.relative_to(self.repo_root)
                parts = rel.with_suffix("").parts
                mod = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
                self._module_to_path[mod] = path
                self._relpath_to_module[rel.as_posix()] = mod

        self._test_modules = _discover_test_modules(self.repo_root)
        known = set(self._module_to_path)

        # Pass 1: parse all ASTs and collect PEP 562 _LAZY_EXPORTS maps.
        parsed_trees: dict[str, ast.Module] = {}
        for mod, path in self._module_to_path.items():
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            except (OSError, UnicodeError, SyntaxError) as exc:
                rel_posix = path.relative_to(self.repo_root).as_posix()
                self._parse_errors[rel_posix] = str(exc)
                continue
            parsed_trees[mod] = tree
            if path.name == "__init__.py":
                lazy_map = _extract_lazy_export_map(tree, mod)
                if lazy_map:
                    self._lazy_exports[mod] = lazy_map

        def resolve_mod(candidate: str) -> str | None:
            if candidate in known:
                return candidate
            parts = candidate.split(".")
            while len(parts) > 1:
                parts.pop()
                parent = ".".join(parts)
                if parent in known:
                    return parent
            return None

        def add_edge(source: str, target: str | None) -> None:
            if target is not None and target != source:
                self._forward[source].add(target)
                self._reverse[target].add(source)

        def visit_stmts(
            stmts: Sequence[ast.stmt],
            cur_mod: str,
            cur_pkg_parts: list[str],
        ) -> None:
            for node in stmts:
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        add_edge(cur_mod, resolve_mod(alias.name))
                elif isinstance(node, ast.ImportFrom):
                    if node.level > 0:
                        base = cur_pkg_parts[: len(cur_pkg_parts) - (node.level - 1)]
                        target_base = (
                            ".".join(base + node.module.split("."))
                            if node.module
                            else ".".join(base)
                        )
                    else:
                        target_base = node.module or ""
                    if target_base:
                        base_mod = resolve_mod(target_base)
                        lazy_map = (
                            self._lazy_exports.get(base_mod)
                            if base_mod is not None
                            else None
                        )
                        add_edge(cur_mod, base_mod)
                        for alias in node.names:
                            if lazy_map is not None:
                                if alias.name == "*":
                                    for target in lazy_map.values():
                                        add_edge(cur_mod, resolve_mod(target))
                                elif alias.name in lazy_map:
                                    add_edge(cur_mod, resolve_mod(lazy_map[alias.name]))
                            add_edge(
                                cur_mod, resolve_mod(f"{target_base}.{alias.name}")
                            )
                elif isinstance(node, ast.If):
                    if not _is_type_checking_guard(node):
                        visit_stmts(node.body, cur_mod, cur_pkg_parts)
                    visit_stmts(node.orelse, cur_mod, cur_pkg_parts)
                elif isinstance(
                    node,
                    (
                        ast.FunctionDef,
                        ast.AsyncFunctionDef,
                        ast.ClassDef,
                        ast.With,
                        ast.AsyncWith,
                    ),
                ):
                    visit_stmts(node.body, cur_mod, cur_pkg_parts)
                elif isinstance(node, (ast.For, ast.AsyncFor, ast.While)):
                    visit_stmts(node.body, cur_mod, cur_pkg_parts)
                    visit_stmts(node.orelse, cur_mod, cur_pkg_parts)
                elif isinstance(node, (ast.Try, getattr(ast, "TryStar", ast.Try))):
                    visit_stmts(node.body, cur_mod, cur_pkg_parts)
                    for handler in node.handlers:
                        visit_stmts(handler.body, cur_mod, cur_pkg_parts)
                    visit_stmts(node.orelse, cur_mod, cur_pkg_parts)
                    visit_stmts(node.finalbody, cur_mod, cur_pkg_parts)
                elif hasattr(ast, "Match") and isinstance(node, ast.Match):
                    for case in node.cases:
                        visit_stmts(case.body, cur_mod, cur_pkg_parts)

        # Loading a dotted module also runs each containing package initializer.
        for mod in known:
            parent = mod.rpartition(".")[0]
            while parent:
                path = self._module_to_path.get(parent)
                if path is not None and path.name == "__init__.py":
                    add_edge(mod, parent)
                    break
                parent = parent.rpartition(".")[0]

        # Resolve literal Flavor dispatch without importing or executing the registry.
        flavor_targets: dict[str, str] = {}
        registry_tree = parsed_trees.get("literate_ai.adapters._flavor_registry")
        if registry_tree is not None:
            for stmt in registry_tree.body:
                if not (
                    isinstance(stmt, ast.AnnAssign)
                    and isinstance(stmt.target, ast.Name)
                    and stmt.target.id == "FLAVOR_SYMBOL_REGISTRY"
                    and isinstance(stmt.value, ast.Dict)
                ):
                    continue
                for symbol, entry in zip(
                    stmt.value.keys, stmt.value.values, strict=True
                ):
                    if (
                        isinstance(symbol, ast.Constant)
                        and isinstance(symbol.value, str)
                        and isinstance(entry, ast.Tuple)
                        and len(entry.elts) == 3
                        and isinstance(target := entry.elts[1], ast.Constant)
                        and isinstance(target.value, str)
                    ):
                        flavor_targets[symbol.value] = target.value

        # Pass 2: resolve static imports, lazy barrels, and literal dynamic imports.
        flavor_loaders = {"load_flavor_symbol", "is_loaded_flavor_instance", "_flavor"}
        loaders = flavor_loaders | {
            "import_module",
            "load_module",
            "load_symbol",
            "load_symbols",
            "load_module_symbol",
        }
        for mod, tree in parsed_trees.items():
            path = self._module_to_path[mod]
            is_pkg = path.name == "__init__.py"
            pkg_parts = mod.split(".") if is_pkg else mod.split(".")[:-1]
            visit_stmts(tree.body, mod, pkg_parts)
            nodes = tuple(ast.walk(tree))
            aliases = {name: name for name in loaders}
            aliases.update(
                (alias.asname, alias.name)
                for node in nodes
                if isinstance(node, ast.ImportFrom)
                for alias in node.names
                if alias.name in loaders and alias.asname
            )
            for node in nodes:
                if not isinstance(node, ast.Call) or not node.args:
                    continue
                function = node.func
                name = (
                    function.id
                    if isinstance(function, ast.Name)
                    else function.attr
                    if isinstance(function, ast.Attribute)
                    else None
                )
                if name is None or name not in aliases:
                    continue
                loader = aliases[name]
                arg = 1 if loader == "is_loaded_flavor_instance" else 0
                if arg >= len(node.args):
                    continue
                target = node.args[arg]
                if isinstance(target, ast.Constant) and isinstance(target.value, str):
                    target_mod = (
                        flavor_targets.get(target.value)
                        if loader in flavor_loaders
                        else target.value
                    )
                    if target_mod:
                        add_edge(mod, resolve_mod(target_mod))

    def _file_sha256(self, relpath: str) -> str:
        cached = self._file_sha_cache.get(relpath)
        if cached is not None:
            return cached
        full = self.repo_root / relpath
        digest = hashlib.sha256(full.read_bytes()).hexdigest()
        self._file_sha_cache[relpath] = digest
        return digest

    def _asset_inputs_for_test(self, test_module: str) -> list[str]:
        roots = _TEST_ASSET_INPUT_ROOTS.get(test_module, ())
        if not roots:
            return []
        files: list[str] = []
        for rel in roots:
            candidate = self.repo_root / rel
            if candidate.is_file():
                files.append(rel)
            elif candidate.is_dir():
                for child in sorted(candidate.rglob("*")):
                    if child.is_file() and "__pycache__" not in child.parts:
                        files.append(child.relative_to(self.repo_root).as_posix())
        return files

    def compute_test_module_pin(
        self,
        test_module: str,
        *,
        extra_inputs: Sequence[str] = (),
        include_input_paths: bool = False,
    ) -> TestModulePin:
        """Compute deterministic upstream dependency-closure pin for *test_module*."""

        self._ensure_indexed()
        if test_module not in self._module_to_path:
            raise ValueError(f"unknown test module: {test_module!r}")

        # Transitive forward dependency closure (BFS)
        visited: set[str] = {test_module}
        stack = [test_module]
        while stack:
            current = stack.pop()
            for dep in self._forward.get(current, ()):
                if dep not in visited:
                    visited.add(dep)
                    stack.append(dep)

        input_relpaths = {
            rel for rel in _COMMON_PIN_INPUTS if (self.repo_root / rel).is_file()
        }
        for mod in visited:
            path = self._module_to_path[mod]
            input_relpaths.add(path.relative_to(self.repo_root).as_posix())
        for rel in self._asset_inputs_for_test(test_module):
            input_relpaths.add(rel)
        for rel in extra_inputs:
            if (self.repo_root / rel).is_file():
                input_relpaths.add(rel)

        sorted_inputs = tuple(sorted(input_relpaths))
        hasher = hashlib.sha256()
        hasher.update(f"{PIN_SCHEMA}\n".encode())
        hasher.update(f"python:{self._python_version}:{sys.platform}\n".encode())
        hasher.update(f"module:{test_module}\n".encode())
        for rel in sorted_inputs:
            file_hash = self._file_sha256(rel)
            hasher.update(f"{rel}:{file_hash}\n".encode())

        return TestModulePin(
            test_module=test_module,
            pin_digest=f"sha256:{hasher.hexdigest()}",
            input_count=len(sorted_inputs),
            python_version=self._python_version,
            inputs=sorted_inputs if include_input_paths else (),
        )

    def compute_pins_for_modules(
        self, modules: Iterable[str]
    ) -> dict[str, TestModulePin]:
        self._ensure_indexed()
        return {mod: self.compute_test_module_pin(mod) for mod in modules}

    def all_test_modules(self) -> tuple[str, ...]:
        self._ensure_indexed()
        return self._test_modules

    def plan_test_impact(
        self,
        changed_paths: Sequence[str] | None = None,
        *,
        base_ref: str = "origin/main",
        pin_cache_path: Path | None = None,
        use_pin_cache: bool = True,
        max_impact_ratio: float | None = None,
    ) -> ImpactPlan:
        """Select impacted test modules and evaluate pin-cache hits fail-closed."""

        self._ensure_indexed()
        paths = (
            tuple(sorted({p.removeprefix("./") for p in changed_paths if p}))
            if changed_paths is not None
            else discover_changed_paths(self.repo_root, base_ref=base_ref)
        )
        planes = classify_planes(paths)
        all_tests = self._test_modules
        test_set = set(all_tests)
        baseline = tuple(m for m in BASELINE_CONTRACT_MODULES if m in test_set)
        ratio_limit = (
            self.max_impact_ratio if max_impact_ratio is None else max_impact_ratio
        )

        # Load optional pin cache (fail-closed on corruption)
        env_no_cache = (
            os.environ.get("LITAI_TEST_NO_CACHE") == "1"
            or os.environ.get("LITAI_RELEASE_GATE") == "1"
        )
        cache_enabled = (
            use_pin_cache and not env_no_cache and pin_cache_path is not None
        )
        cache = (
            TestPinCache.load(pin_cache_path)
            if (cache_enabled and pin_cache_path is not None)
            else None
        )
        pin_cache_corrupt = bool(cache is not None and cache.corrupt)

        # A removed Python file cannot seed the graph built at the current revision.
        for rel in paths:
            reason = None
            if rel in self._parse_errors:
                reason = f"parse_error:{rel}"
            elif _is_shared_core_escalation(rel):
                reason = f"shared_core_escalation:{rel}"
            elif (
                rel.endswith(".py")
                and rel.startswith(("src/", "scripts/", "tests/"))
                and not (self.repo_root / rel).is_file()
            ):
                reason = f"removed_python_input:{rel}"
            if reason is not None:
                return self._finalize_plan(
                    paths=paths,
                    planes=planes,
                    escalated=True,
                    escalation_reason=reason,
                    all_tests=all_tests,
                    baseline=baseline,
                    impacted=all_tests,
                    selected=all_tests,
                    cache=cache,
                    cache_enabled=cache_enabled,
                    coverage_map_used=False,
                    pin_cache_corrupt=pin_cache_corrupt,
                )

        # Hybrid impact signal 1: optional dynamic coverage map
        coverage_map_used, coverage_impacted = _read_coverage_map_impact(
            self.repo_root, paths
        )

        # Hybrid impact signal 2: exact AST transitive reverse-import closure
        impacted: set[str] = {m for m in coverage_impacted if m in test_set}
        seed_modules: set[str] = set()
        for rel in paths:
            # Direct test file edits are always included.
            mod = self._relpath_to_module.get(rel)
            if mod is not None:
                if mod in test_set:
                    impacted.add(mod)
                seed_modules.add(mod)
            # Non-Python asset edits map to their contract tests.
            for prefix, mapped_tests in _ASSET_PREFIX_TO_TESTS:
                if rel == prefix or rel.startswith(prefix):
                    for candidate in mapped_tests:
                        if candidate in test_set:
                            impacted.add(candidate)
            # Script edits map to tests referencing the script path or stem.
            if rel.startswith("scripts/") and rel.endswith(".py"):
                stem = Path(rel).stem
                for test_mod in all_tests:
                    test_path = self._module_to_path[test_mod]
                    if stem in test_path.stem:
                        impacted.add(test_mod)

        # Follow module-level edges. An imported wrapper can depend on private
        # definitions; disjoint top-level names do not establish independence.
        visited = set(seed_modules)
        queue = list(seed_modules)
        while queue:
            current = queue.pop()
            for caller in self._reverse.get(current, ()):
                if caller not in visited:
                    visited.add(caller)
                    queue.append(caller)
                    if caller in test_set:
                        impacted.add(caller)

        impacted_sorted = tuple(sorted(impacted))
        # Fail-closed check 3: impacted ratio exceeds threshold
        non_baseline_impacted = [m for m in impacted_sorted if m not in baseline]
        if all_tests and (len(non_baseline_impacted) / len(all_tests)) > ratio_limit:
            return self._finalize_plan(
                paths=paths,
                planes=planes,
                escalated=True,
                escalation_reason=(
                    f"max_impact_ratio_exceeded:"
                    f"{len(non_baseline_impacted)}/{len(all_tests)}>{ratio_limit:.2f}"
                ),
                all_tests=all_tests,
                baseline=baseline,
                impacted=impacted_sorted,
                selected=all_tests,
                cache=cache,
                cache_enabled=cache_enabled,
                coverage_map_used=coverage_map_used,
                pin_cache_corrupt=pin_cache_corrupt,
            )

        selected = tuple(dict.fromkeys([*baseline, *impacted_sorted]))
        return self._finalize_plan(
            paths=paths,
            planes=planes,
            escalated=False,
            escalation_reason=None,
            all_tests=all_tests,
            baseline=baseline,
            impacted=impacted_sorted,
            selected=selected,
            cache=cache,
            cache_enabled=cache_enabled,
            coverage_map_used=coverage_map_used,
            pin_cache_corrupt=pin_cache_corrupt,
            must_run=coverage_impacted,
        )

    def _finalize_plan(
        self,
        *,
        paths: tuple[str, ...],
        planes: tuple[str, ...],
        escalated: bool,
        escalation_reason: str | None,
        all_tests: tuple[str, ...],
        baseline: tuple[str, ...],
        impacted: tuple[str, ...],
        selected: tuple[str, ...],
        cache: TestPinCache | None,
        cache_enabled: bool,
        coverage_map_used: bool,
        pin_cache_corrupt: bool,
        must_run: Iterable[str] = (),
    ) -> ImpactPlan:
        cached_hits: list[str] = []
        to_run: list[str] = []
        if not escalated and cache_enabled and cache is not None and not cache.corrupt:
            # The coverage map may know dependencies that are not in the AST pin.
            forced = set(must_run)
            for mod in selected:
                if mod in forced:
                    to_run.append(mod)
                    continue
                pin = self.compute_test_module_pin(mod)
                if cache.is_hit(mod, pin.pin_digest):
                    cached_hits.append(mod)
                else:
                    to_run.append(mod)
        else:
            to_run = list(selected)

        hit_rate = (len(cached_hits) / len(selected)) if selected else 0.0
        return ImpactPlan(
            changed_paths=paths,
            planes=planes,
            escalated=escalated,
            escalation_reason=escalation_reason,
            total_test_modules=len(all_tests),
            baseline_modules=baseline,
            impacted_modules=impacted,
            selected_modules=selected,
            cached_hit_modules=tuple(cached_hits),
            modules_to_run=tuple(to_run),
            pin_cache_hit_rate=hit_rate,
            coverage_map_used=coverage_map_used,
            pin_cache_corrupt=pin_cache_corrupt,
        )


def compute_test_module_pin(
    repo_root: Path,
    test_module: str,
    *,
    extra_inputs: Sequence[str] = (),
    include_input_paths: bool = False,
) -> TestModulePin:
    """Compute one deterministic upstream dependency-closure pin."""

    analyzer = DependencyChainImpactAnalyzer(repo_root)
    return analyzer.compute_test_module_pin(
        test_module,
        extra_inputs=extra_inputs,
        include_input_paths=include_input_paths,
    )


def plan_test_impact(
    repo_root: Path,
    changed_paths: Sequence[str] | None = None,
    *,
    base_ref: str = "origin/main",
    pin_cache_path: Path | None = None,
    use_pin_cache: bool = True,
    max_impact_ratio: float = DEFAULT_MAX_IMPACT_RATIO,
) -> ImpactPlan:
    """Plan impacted tests and cached pin reuse for *repo_root*."""

    analyzer = DependencyChainImpactAnalyzer(
        repo_root, max_impact_ratio=max_impact_ratio
    )
    return analyzer.plan_test_impact(
        changed_paths,
        base_ref=base_ref,
        pin_cache_path=pin_cache_path,
        use_pin_cache=use_pin_cache,
    )


def merge_worker_coverage_maps(repo_root: Path, worker_dir: Path) -> Path | None:
    """Combine worker ``.coverage.*`` files into the SQLite coverage map.

    Gracefully returns ``None`` if ``coverage`` is not installed or no worker data
    files exist.
    """

    try:
        coverage = importlib.import_module("coverage")
    except ImportError:
        return None

    data_files = sorted(Path(worker_dir).glob("worker-*.coverage*"))
    if not data_files:
        return None

    target_db = repo_root / DEFAULT_IMPACT_MAP_RELPATH
    target_db.parent.mkdir(parents=True, exist_ok=True)
    cov = coverage.Coverage(data_file=str(target_db))
    cov.combine(data_paths=[str(p) for p in data_files], strict=False, keep=False)
    cov.save()

    head_lines = _git_lines(repo_root, "rev-parse", "HEAD")
    revision = head_lines[0] if head_lines else ""
    identity_payload = {
        "schema": "literate-ai/impact-coverage-map-identity@1",
        "git_revision": revision,
        "python_version": f"{sys.version_info.major}.{sys.version_info.minor}",
        "recorded_at": datetime.now(UTC).isoformat(),
    }
    _atomic_write_json(repo_root / DEFAULT_IMPACT_IDENTITY_RELPATH, identity_payload)
    return target_db


@dataclass(frozen=True)
class TestTierSelection:
    """Result of fail-closed heavyweight test-tier filtering via test-impact."""

    tier_mode: str
    reason: str
    heavyweight_modules: tuple[str, ...]
    included_heavyweight: tuple[str, ...]
    excluded_heavyweight: tuple[str, ...]
    escalated: bool


def load_test_tier_manifest(
    repo_root: Path,
    *,
    manifest_relpath: str = DEFAULT_TEST_TIER_MANIFEST_RELPATH,
) -> dict[str, object]:
    """Load and validate the declarative heavyweight test-tier manifest."""

    manifest_path = repo_root.resolve() / manifest_relpath
    if not manifest_path.is_file():
        raise FileNotFoundError(f"missing test tier manifest: {manifest_path}")
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or raw.get("schema") != TEST_TIER_MANIFEST_SCHEMA:
        raise ValueError(
            f"invalid test tier manifest schema in {manifest_relpath}: "
            f"{raw.get('schema') if isinstance(raw, dict) else type(raw).__name__!r}"
        )
    entries = raw.get("heavyweight_impact_gated")
    if not isinstance(entries, list) or not entries:
        raise ValueError(
            f"heavyweight_impact_gated must be a non-empty list in {manifest_relpath}"
        )
    seen: set[str] = set()
    for row in entries:
        if not isinstance(row, dict):
            raise ValueError("each heavyweight_impact_gated entry must be an object")
        module = row.get("module")
        if not isinstance(module, str) or not module.startswith("tests."):
            raise ValueError(f"invalid heavyweight module name: {module!r}")
        if module in seen:
            raise ValueError(f"duplicate heavyweight module in manifest: {module}")
        seen.add(module)
    return raw


def select_heavyweight_test_exclusions(
    repo_root: Path,
    changed_paths: Sequence[str] | None,
    *,
    full_matrix: bool = False,
    tier_override: str | None = None,
    manifest_relpath: str = DEFAULT_TEST_TIER_MANIFEST_RELPATH,
    max_impact_ratio: float = DEFAULT_MAX_IMPACT_RATIO,
) -> TestTierSelection:
    """Compute unimpacted heavyweight test modules eligible for PR tier exclusion.

    Fail-closed invariants:
    - ``full_matrix=True`` or ``tier_override="full"`` (or ``LITAI_TEST_TIER=full`` /
      ``PYTHON_TEST_TIER=full``) always returns zero exclusions (100% of modules).
    - Missing/invalid manifest or missing/empty ``changed_paths`` returns zero
      exclusions (100% of modules).
    - Any change that escalates ``plan_test_impact`` (shared core, security, storage,
      test harness, or the tier manifest itself) returns zero exclusions.
    - Every heavyweight module impacted by ``changed_paths`` is kept in
      ``included_heavyweight`` and never excluded.
    """

    try:
        manifest = load_test_tier_manifest(repo_root, manifest_relpath=manifest_relpath)
    except (OSError, ValueError):
        return TestTierSelection(
            tier_mode="full",
            reason="manifest-unavailable-fail-closed",
            heavyweight_modules=(),
            included_heavyweight=(),
            excluded_heavyweight=(),
            escalated=True,
        )
    heavyweight = tuple(
        sorted(str(row["module"]) for row in manifest["heavyweight_impact_gated"])  # type: ignore[index]
    )

    effective_override = (
        (
            tier_override
            if tier_override is not None and tier_override != ""
            else os.environ.get("LITAI_TEST_TIER")
            or os.environ.get("PYTHON_TEST_TIER")
            or ""
        )
        .strip()
        .lower()
    )

    if full_matrix or effective_override == "full":
        return TestTierSelection(
            tier_mode="full",
            reason="full-matrix" if full_matrix else "tier-override-full",
            heavyweight_modules=heavyweight,
            included_heavyweight=heavyweight,
            excluded_heavyweight=(),
            escalated=False,
        )

    if effective_override not in ("", "impact"):
        return TestTierSelection(
            tier_mode="full",
            reason=f"unknown-tier-override-fail-closed:{effective_override}",
            heavyweight_modules=heavyweight,
            included_heavyweight=heavyweight,
            excluded_heavyweight=(),
            escalated=True,
        )

    if not changed_paths:
        return TestTierSelection(
            tier_mode="full",
            reason="no-changed-paths-fail-closed",
            heavyweight_modules=heavyweight,
            included_heavyweight=heavyweight,
            excluded_heavyweight=(),
            escalated=True,
        )

    plan = plan_test_impact(
        repo_root,
        changed_paths,
        use_pin_cache=False,
        max_impact_ratio=max_impact_ratio,
    )
    if plan.escalated:
        return TestTierSelection(
            tier_mode="full",
            reason=f"impact-escalated:{plan.escalation_reason}",
            heavyweight_modules=heavyweight,
            included_heavyweight=heavyweight,
            excluded_heavyweight=(),
            escalated=True,
        )

    impacted = set(plan.impacted_modules)
    included = tuple(mod for mod in heavyweight if mod in impacted)
    excluded = tuple(mod for mod in heavyweight if mod not in impacted)
    return TestTierSelection(
        tier_mode="impact",
        reason=f"impact-gated:{len(included)}-included/{len(excluded)}-excluded",
        heavyweight_modules=heavyweight,
        included_heavyweight=included,
        excluded_heavyweight=excluded,
        escalated=False,
    )


__all__ = [
    "BASELINE_CONTRACT_MODULES",
    "DEFAULT_IMPACT_IDENTITY_RELPATH",
    "DEFAULT_IMPACT_MAP_RELPATH",
    "DEFAULT_MAX_IMPACT_RATIO",
    "DEFAULT_PIN_CACHE_RELPATH",
    "DEFAULT_TEST_TIER_MANIFEST_RELPATH",
    "IMPACT_PLAN_SCHEMA",
    "PIN_CACHE_SCHEMA",
    "PIN_SCHEMA",
    "SHARED_CORE_ESCALATION_FILES",
    "SHARED_CORE_ESCALATION_PREFIXES",
    "TEST_TIER_MANIFEST_SCHEMA",
    "DependencyChainImpactAnalyzer",
    "ImpactPlan",
    "TestModulePin",
    "TestPinCache",
    "TestPinCacheEntry",
    "TestTierSelection",
    "classify_planes",
    "compute_test_module_pin",
    "discover_changed_paths",
    "load_test_tier_manifest",
    "merge_worker_coverage_maps",
    "plan_test_impact",
    "select_heavyweight_test_exclusions",
]
