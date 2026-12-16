"""Select explicit, fail-closed tiered CI qualification profiles from changed paths.

Implements ADR 0084 (TIER-QUAL-001):
- Scoped fast feedback for exact documentation, CI-policy, labs, or portable
  qualification-fixture edits.
- Tier 1 (default fast core) for recognized core framework/CLI/contract/host-OS
  changes on ordinary PRs and ``main`` pushes.
- Tier 2 (path-triggered and on-demand ecosystem & non-core OS packs) for C++/
  Bazel/Conan, Elixir/Mix (all 6 OS x OTP cells), Rust/Cargo, macOS, Windows,
  FreeBSD, JavaScript/TypeScript/Node, Go, Swift, Zig, and CUDA edits. Any
  unknown or unmapped path fails closed to full Tier 2 (all Tier 2 packs +
  FreeBSD ACL probe).
- Tier 3 (release-line and scheduled full matrix) for ``release/*`` PRs and
  pushes, tag pushes, scheduled cadence runs, and default manual dispatches.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import subprocess
from collections.abc import Sequence
from pathlib import Path

_DOCUMENTATION_FILES = frozenset(
    {
        "CHANGELOG.md",
        "CONTRIBUTING.md",
        "PROJECT.md",
        "README.md",
        "labs/README.md",
        "scripts/build_conference_site.mjs",
        "scripts/verify_conference_browser.mjs",
        "verification/1.3.1-release-publication.json",
        "verification/1.3.1-windows-qualification-exception.json",
    }
)
_DOCUMENTATION_PREFIXES = ("docs/",)
_CI_POLICY_FILES = frozenset(
    {
        ".github/ci-matrix.json",
        ".github/ci-module-durations.json",
        ".github/workflows/ci.yml",
        "scripts/select_ci_profile.py",
        "tests/critical/test_ci_action_pins.py",
        ".github/workflows/native-sdk-qualification.yml",
        ".github/qualifications/native_sdk/qualify_public_sdk.py",
        ".github/qualifications/native_sdk/source_transport.py",
        ".github/qualifications/native_sdk/run_cell.py",
        ".github/qualifications/native_sdk/collect_results.py",
        "tests/critical/test_native_sdk_qualification_harness.py",
        "verification/freebsd-native-sdk-qualification.json",
    }
)
_QUALIFICATION_FIXTURE_FILES = frozenset(
    {
        "tests/critical/test_roadmap_dependencies.py",
        "tests/critical/test_retained_posix_acl.py",
        "verification/windows-portable-fixtures-qualification.json",
    }
)
_SCOPED_ONLY_SCOPES = frozenset(
    {"documentation", "ci-policy", "qualification-fixtures", "labs"}
)

_FREEBSD_ACL_FILES = frozenset(
    {
        ".github/workflows/ci.yml",
        "src/literate_ai/adapters/retained_posix_acl.py",
        "src/literate_ai/adapters/retained_project_execution.py",
        "tests/critical/test_retained_posix_acl.py",
        "tests/critical/test_retained_project_execution.py",
    }
)

# Declarative Tier 2 ecosystem pack rules aligned with Flavor catalog metadata.
# Each entry maps a pack identifier to:
#   - ``prefixes``: exact path prefixes triggering this pack
#   - ``files``: exact file paths triggering this pack
#   - ``substrings``: filename/path markers (under src/, tests/, scripts/, samples/)
#   - ``matrix_packs``: matrix ``pack`` values in .github/ci-matrix.json to include
#   - ``freebsd_acl``: whether this pack requires the FreeBSD ACL VM job
TIER2_ECOSYSTEM_PACKS: dict[str, dict[str, object]] = {
    "cpp": {
        "files": frozenset({".bazelversion"}),
        "prefixes": (
            "flavors/lang-cpp/",
            "flavors/build-bazel/",
            "flavors/build-cmake/",
            "flavors/package-conan/",
            "samples/bazel-",
            "samples/cmake-",
            "samples/conan-",
            "samples/cpp-",
            "samples/cuda-vector-transform-cpp/",
            "samples/generated-library/",
            "skills/specification-to-source/bazel-build-system/",
            "skills/specification-to-source/cmake-build-system/",
            "skills/specification-to-source/cpp-ecosystem/",
            "skills/specification-to-source/cpp17-portable-json-application/",
            "src/literate_ai/adapters/builders/bazel.py",
            "src/literate_ai/adapters/builders/cmake.py",
            "src/literate_ai/adapters/builders/cpp.py",
            "src/literate_ai/adapters/conan_packaging.py",
            "src/literate_ai/adapters/native_cpp_build.py",
            "src/literate_ai/source_to_specification/builtin_skills/language-cpp/",
        ),
        "substrings": (
            "test_cpp",
            "test_bazel",
            "bazel",
            "test_cmake",
            "test_conan",
        ),
        "matrix_packs": frozenset({"cpp"}),
        "freebsd_acl": False,
    },
    "elixir": {
        "files": frozenset(),
        "prefixes": (
            "flavors/build-mix/",
            "flavors/lang-elixir/",
            "samples/elixir-",
            "scripts/stage_elixir_",
            "skills/specification-to-source/elixir-portable-application/",
            "skills/specification-to-source/mix-build-system/",
            "src/literate_ai/adapters/builders/elixir.py",
            "src/literate_ai/adapters/builders/hex.py",
            "src/literate_ai/adapters/builders/mix",
            "src/literate_ai/adapters/lifecycle/standard_mix.py",
            "src/literate_ai/adapters/qualification_mix.py",
            "src/literate_ai/contracts/elixir_libraries.py",
            "src/literate_ai/contracts/mix_projects.py",
            "src/literate_ai/source_to_specification/builtin_skills/language-elixir/",
        ),
        "substrings": ("test_elixir",),
        "matrix_packs": frozenset({"elixir"}),
        "freebsd_acl": False,
    },
    "rust": {
        "files": frozenset(
            {
                "tests/critical/test_authored_diamond_qualification_e2e.py",
                "tests/e2e/test_native_candidate_repair.py",
                "tests/smoke/test_provider_material_intents.py",
                "tests/support/installed_rust_harness_journey.py",
            }
        ),
        "prefixes": (
            "flavors/build-cargo/",
            "flavors/lang-rust/",
            "flavors/package-cargo/",
            "samples/full-stack-rust-js/",
            "samples/rust-",
            "skills/specification-to-source/cargo-build-system/",
            "skills/specification-to-source/rust-ecosystem/",
            "skills/specification-to-source/rust-portable-json-application/",
            "src/literate_ai/adapters/builders/cargo.py",
            "src/literate_ai/adapters/builders/rust.py",
            "src/literate_ai/adapters/builders/rust_javascript.py",
            "src/literate_ai/adapters/cargo_workspace_",
            "src/literate_ai/adapters/qualification_cargo",
            "src/literate_ai/adapters/qualification_native_cargo.py",
            "src/literate_ai/adapters/retained_cargo_",
            "src/literate_ai/adapters/rust_library_",
            "src/literate_ai/source_to_specification/builtin_skills/language-rust/",
        ),
        "substrings": (
            "test_rust",
            "test_guarded_rust",
            "test_generated_rust",
            "cargo",
        ),
        "matrix_packs": frozenset({"rust"}),
        "freebsd_acl": False,
    },
    "macos": {
        "files": frozenset(),
        "prefixes": (
            "flavors/os-macos/",
            "flavors/package-brew/",
            "flavors/toolchain-swift-apple/",
            "samples/macos-",
            "src/literate_ai/adapters/macos_",
            "src/literate_ai/adapters/mac_project_contract.py",
        ),
        "substrings": ("macos",),
        "matrix_packs": frozenset({"macos"}),
        "freebsd_acl": False,
    },
    "windows": {
        "files": frozenset(
            {
                "scripts/find-compatible-python.cmd",
                "scripts/windows_release_gate.py",
            }
        ),
        "prefixes": (
            "flavors/os-windows/",
            "flavors/package-chocolatey/",
            "flavors/package-winget/",
            "flavors/toolchain-swift-windows/",
            "samples/windows-",
            "src/literate_ai/adapters/retained_windows_",
            "src/literate_ai/adapters/windows_",
        ),
        "substrings": ("windows",),
        "matrix_packs": frozenset({"windows"}),
        "freebsd_acl": False,
    },
    "freebsd": {
        "files": frozenset(
            {
                "src/literate_ai/adapters/retained_posix_acl.py",
                "src/literate_ai/adapters/retained_project_execution.py",
                "src/literate_ai/adapters/retained_project_freebsd_package.py",
                "tests/critical/test_retained_project_execution.py",
            }
        ),
        "prefixes": (
            "flavors/os-freebsd/",
            "flavors/package-pkg/",
            "samples/freebsd-",
            "src/literate_ai/adapters/freebsd_",
            "src/literate_ai/adapters/native_sdk_freebsd.py",
        ),
        "substrings": ("freebsd", "posix_acl"),
        "matrix_packs": frozenset(),
        "freebsd_acl": True,
    },
    "javascript": {
        "files": frozenset(),
        "prefixes": (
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
            "src/literate_ai/source_to_specification/builtin_skills/language-javascript/",
        ),
        "substrings": ("test_javascript", "test_typescript", "test_adoption_node"),
        "matrix_packs": frozenset({"macos", "windows"}),
        "freebsd_acl": False,
    },
    "go": {
        "files": frozenset(),
        "prefixes": (
            "flavors/lang-go/",
            "skills/specification-to-source/go-portable-application/",
            "src/literate_ai/adapters/builders/go.py",
        ),
        "substrings": ("test_go_",),
        "matrix_packs": frozenset({"macos"}),
        "freebsd_acl": False,
    },
    "swift": {
        "files": frozenset(),
        "prefixes": (
            "flavors/lang-swift/",
            "flavors/toolchain-swift-",
            "skills/specification-to-source/swift-portable-json-application/",
            "src/literate_ai/adapters/builders/swift.py",
        ),
        "substrings": ("test_swift",),
        "matrix_packs": frozenset({"macos", "windows"}),
        "freebsd_acl": False,
    },
    "zig": {
        "files": frozenset(),
        "prefixes": (
            "flavors/lang-zig/",
            "flavors/toolchain-zig-cc/",
            "skills/specification-to-source/zig-portable-application/",
            "src/literate_ai/adapters/builders/zig.py",
        ),
        "substrings": ("test_zig",),
        "matrix_packs": frozenset({"macos", "windows"}),
        "freebsd_acl": False,
    },
    "cuda": {
        "files": frozenset(),
        "prefixes": (
            "flavors/accel-nvidia-cuda/",
            "skills/specification-to-source/generate-nvidia-cuda-application/",
        ),
        "substrings": ("test_cuda", "nvidia_cuda"),
        "matrix_packs": frozenset(),
        "freebsd_acl": False,
    },
}

ALL_MATRIX_PACKS = frozenset(
    pack
    for spec in TIER2_ECOSYSTEM_PACKS.values()
    for pack in spec["matrix_packs"]  # type: ignore[union-attr]
)

# Authoritative Tier 2 ecosystem packs whose dedicated test modules are
# excluded from Tier 1 PR conformance when the pack is NOT triggered by the PR.
# On ``push`` (to ``main``, ``release/*``, tags), ``schedule``, ``tier-3``, and
# ``make release-check``, zero packs are excluded so 100% of tests execute.
TIER2_EXCLUDABLE_PACKS: tuple[str, ...] = ("cpp", "elixir", "rust")

_WHEEL_SMOKE_TEST_MARKERS = (
    "tests/smoke/test_wheel_smoke.py",
    "tests/support/installed_",
    "tests/e2e/test_installed_",
    "tests/critical/test_host_install",
    "tests/critical/test_host_self_update",
)

_INSTALLER_FILES = frozenset(
    {
        "Makefile",
        "pyproject.toml",
        "setup.cfg",
        "MANIFEST.in",
        "scripts/wheel_smoke.py",
        "scripts/find-compatible-python.cmd",
        "scripts/litai-launcher",
        "scripts/litai-launcher.cmd",
    }
)
_INSTALLER_PREFIXES = (
    "packaging/",
    "scripts/install",
    "src/literate_ai/adapters/host_install",
    "src/literate_ai/adapters/installed_",
    "tests/e2e/test_installed_",
    "tests/critical/test_host_install",
    "tests/critical/test_host_self_update",
    "tests/support/installed_",
)

_SAMPLE_COMPOSITION_FILES = frozenset(
    {
        "Makefile",
        "MANIFEST.in",
        "pyproject.toml",
        "setup.cfg",
        "scripts/install_litai.py",
        "scripts/run_samples.py",
        "scripts/uninstall_litai.py",
        "src/literate_ai/adapters/_flavor_registry.py",
        "src/literate_ai/adapters/javascript_syntax_driver.py",
        "tests/conformance/test_sample_ladder.py",
        "tests/critical/test_cpp_guarded_builder.py",
        "tests/critical/test_guarded_builder.py",
        "tests/e2e/test_rebuild_source_cache_protocol.py",
    }
)
_SAMPLE_COMPOSITION_PREFIXES = (
    "bootstrap/",
    "flavors/",
    "model-selections/",
    "routing/",
    "samples/",
    "skills/specification-to-source/",
    "src/literate_ai/adapters/builders/",
    "src/literate_ai/adapters/cache/",
    "src/literate_ai/adapters/generation_",
    "src/literate_ai/adapters/lifecycle/",
    "src/literate_ai/adapters/models/",
    "src/literate_ai/adapters/source_generation",
    "src/literate_ai/adapters/standard_project.py",
    "src/literate_ai/adapters/standard_rebuild.py",
    "src/literate_ai/application/component_generation_",
    "src/literate_ai/application/generation_",
    "src/literate_ai/application/orchestrator.py",
    "src/literate_ai/application/source_generation_",
    "src/literate_ai/application/standard_project_lifecycle.py",
    "src/literate_ai/bootstrap/",
    "src/literate_ai/source_to_specification/",
    "workflows/",
)

_CORE_FILES = frozenset(
    {
        ".gitattributes",
        ".gitignore",
        ".test_durations",
        "AGENTS.md",
        "CLAUDE.md",
        "LICENSE",
        "MANIFEST.in",
        "Makefile",
        "SKILL.md",
        "literate.project.json",
        "literate.release.json",
        "literate.test.example.json",
        "literate.worker-template.json",
        "literate.workers.example.json",
        "pyproject.toml",
        "setup.cfg",
        "uv.lock",
    }
)
_CORE_PREFIXES = (
    "agents/",
    "components/",
    "flavors/accelerator-cpu/",
    "flavors/build-make/",
    "flavors/build-repo-man/",
    "flavors/container-python/",
    "flavors/deploy-docker/",
    "flavors/doc-google-workspace/",
    "flavors/doc-microsoft-365/",
    "flavors/lang-python/",
    "flavors/os-base/",
    "flavors/os-linux/",
    "flavors/package-apt/",
    "flavors/package-pip/",
    "flavors/package-zip/",
    "model-selections/",
    "openspec/",
    "packaging/",
    "routing/",
    "samples/",
    "schemas/",
    "scripts/",
    "skills/agent/",
    "skills/specification-to-source/backend-application/",
    "skills/specification-to-source/debug-spec-map/",
    "skills/specification-to-source/docker-container-application/",
    "skills/specification-to-source/document-pair/",
    "skills/specification-to-source/frontend-application/",
    "skills/specification-to-source/make-build-system/",
    "skills/specification-to-source/mcp-application/",
    "skills/specification-to-source/portable-application-implementation/",
    "skills/specification-to-source/portable-specification-planning/",
    "skills/specification-to-source/python-portable-application/",
    "skills/specification-to-source/python-repository-layout/",
    "skills/specification-to-source/repo-man-build-system/",
    "skills/specification-to-source/repository-layout/",
    "src/literate_ai/",
    "tests/",
    "tools/documentation/",
    "tools/npm-audit/",
    "tools/openspec/",
    "workflows/",
)


def _documentation_manifest_change() -> bool:
    """Only an exact documentation-roots-only JSON edit is documentation scope."""
    base = os.environ.get("CI_BASE_SHA", "")
    head = os.environ.get("CI_HEAD_SHA", "")
    if not base or not head:
        return False
    try:
        manifests = []
        for revision in (base, head):
            result = subprocess.run(
                ("git", "show", f"{revision}:literate.project.json"),
                check=False,
                capture_output=True,
                timeout=30,
            )
            if result.returncode:
                return False

            def unique_object(pairs):
                value = {}
                for key, item in pairs:
                    if key in value:
                        raise ValueError("duplicate manifest key")
                    value[key] = item
                return value

            value = json.loads(result.stdout, object_pairs_hook=unique_object)
            if not isinstance(value, dict):
                return False
            roots = value.pop("documentation_roots")
            if (
                not isinstance(roots, list)
                or not roots
                or not all(isinstance(p, str) for p in roots)
            ):
                return False
            manifests.append((value, roots))
        return manifests[0][0] == manifests[1][0] and manifests[0][1] != manifests[1][1]
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError):
        return False


def _matched_ecosystem_packs(path: str) -> frozenset[str]:
    """Return every Tier 2 ecosystem pack triggered by ``path``."""
    matched: set[str] = set()
    for pack, spec in TIER2_ECOSYSTEM_PACKS.items():
        files: frozenset[str] = spec["files"]  # type: ignore[assignment]
        prefixes: tuple[str, ...] = spec["prefixes"]  # type: ignore[assignment]
        substrings: tuple[str, ...] = spec["substrings"]  # type: ignore[assignment]
        if path in files or path.startswith(prefixes):
            matched.add(pack)
            continue
        if path.startswith(("src/", "tests/", "scripts/", "samples/")) and any(
            marker in path for marker in substrings
        ):
            matched.add(pack)
    return frozenset(matched)


def _scope(path: str) -> str | None:
    if path in _DOCUMENTATION_FILES or path.startswith(_DOCUMENTATION_PREFIXES):
        return "documentation"
    if path in _CI_POLICY_FILES:
        return "ci-policy"
    if path == "literate.project.json" and _documentation_manifest_change():
        return "documentation"
    if path.startswith("labs/") or path == "verification/unprompted-ai-labs-1.3.1.json":
        return "labs"
    if path in _QUALIFICATION_FIXTURE_FILES:
        return "qualification-fixtures"
    packs = _matched_ecosystem_packs(path)
    if packs:
        return "tier-2"
    if path in _CORE_FILES or path.startswith(_CORE_PREFIXES):
        return "core"
    return None


def _changed_paths(
    base_sha: str, head_sha: str, *, push: bool = False
) -> tuple[str, ...] | None:
    """Compare PR merge-base paths or exact push endpoints; fail closed on error."""

    if not base_sha or not head_sha:
        return None
    revisions = (base_sha, head_sha) if push else (f"{base_sha}...{head_sha}",)
    try:
        completed = subprocess.run(
            ("git", "diff", "--name-only", "--no-renames", "-z", *revisions),
            check=False,
            capture_output=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if completed.returncode != 0:
        return None
    try:
        return tuple(
            item.decode("utf-8") for item in completed.stdout.split(b"\0") if item
        )
    except UnicodeDecodeError:
        return None


def _discover_test_files(root: Path) -> tuple[Path, ...]:
    """Walk ``tests/`` using the same package rules as ``unittest.discover``."""
    tests_root = (root / "tests").resolve()
    if not tests_root.is_dir():
        return ()
    found: list[Path] = []

    def walk(directory: Path) -> None:
        for entry in sorted(directory.iterdir()):
            if (
                entry.is_file()
                and entry.suffix == ".py"
                and fnmatch.fnmatchcase(entry.name, "test*.py")
            ):
                found.append(entry)
            elif (
                entry.is_dir()
                and not entry.name.startswith((".", "__"))
                and (entry / "__init__.py").is_file()
            ):
                walk(entry)

    walk(tests_root)
    return tuple(sorted(found))


def tier2_ecosystem_test_modules(
    packs: Sequence[str] | None = None, *, root: Path | None = None
) -> dict[str, tuple[str, ...]]:
    """Classify every discovered unittest module belonging to Tier 2 packs.

    Returns a deterministic mapping from pack name (default:
    ``TIER2_EXCLUDABLE_PACKS``) to sorted dotted module names.
    """
    repo_root = (root or Path(__file__).resolve().parents[1]).resolve()
    requested = tuple(TIER2_EXCLUDABLE_PACKS if packs is None else packs)
    buckets: dict[str, list[str]] = {pack: [] for pack in requested}
    for test_file in _discover_test_files(repo_root):
        rel = test_file.relative_to(repo_root).as_posix()
        module = ".".join(test_file.relative_to(repo_root).with_suffix("").parts)
        matched = _matched_ecosystem_packs(rel)
        for pack in requested:
            if pack in matched:
                buckets[pack].append(module)
    return {pack: tuple(sorted(set(items))) for pack, items in buckets.items()}


def excluded_test_modules_for_packs(
    packs: Sequence[str], *, root: Path | None = None
) -> tuple[str, ...]:
    """Return sorted deduplicated dotted test modules for ``packs``."""
    normalized = tuple(
        pack.strip().lower()
        for pack in packs
        if pack.strip().lower() in TIER2_EXCLUDABLE_PACKS
    )
    if not normalized:
        return ()
    by_pack = tier2_ecosystem_test_modules(normalized, root=root)
    merged = {module for modules in by_pack.values() for module in modules}
    return tuple(sorted(merged))


def _is_docs_or_tests_only_without_wheel_harness(paths: Sequence[str]) -> bool:
    """Return True when every changed path is docs-only or non-wheel tests."""
    if not paths:
        return False
    for path in paths:
        if _scope(path) == "documentation":
            continue
        if path.startswith("tests/") and not any(
            path == marker or path.startswith(marker)
            for marker in _WHEEL_SMOKE_TEST_MARKERS
        ):
            continue
        return False
    return True


def _touches_installer_paths(paths: Sequence[str]) -> bool:
    return any(
        path in _INSTALLER_FILES or path.startswith(_INSTALLER_PREFIXES)
        for path in paths
    )


def _touches_sample_composition_paths(paths: Sequence[str]) -> bool:
    """Return True if any path touches codegen-kernel, flavors, samples, or build."""
    return any(
        path in _SAMPLE_COMPOSITION_FILES
        or path.startswith(_SAMPLE_COMPOSITION_PREFIXES)
        for path in paths
    )


def _is_release_ref(base_ref: str) -> bool:
    return (
        base_ref.startswith("release/")
        or base_ref.startswith("refs/heads/release/")
        or base_ref.startswith("refs/tags/")
    )


def _is_tiered_event(event: str, base_ref: str) -> bool:
    """Ordinary non-release PRs and pushes to ``main`` use tiered qualification."""
    if event == "pull_request":
        return not _is_release_ref(base_ref)
    if event == "push":
        return base_ref == "refs/heads/main"
    return False


def _dispatch_selection(
    dispatch_tier: str, dispatch_packs: str
) -> tuple[str, frozenset[str], frozenset[str], bool]:
    """Parse manual ``workflow_dispatch`` tier/pack inputs; fail closed to Tier 3."""
    tier = dispatch_tier.strip().lower()
    if not tier or tier == "tier-3":
        return "tier-3", frozenset(TIER2_ECOSYSTEM_PACKS), ALL_MATRIX_PACKS, True
    if tier == "tier-1":
        return "tier-1", frozenset(), frozenset(), False
    if tier == "tier-2":
        raw_packs = [p.strip().lower() for p in dispatch_packs.split(",") if p.strip()]
        if not raw_packs or any(p not in TIER2_ECOSYSTEM_PACKS for p in raw_packs):
            return "tier-2", frozenset(TIER2_ECOSYSTEM_PACKS), ALL_MATRIX_PACKS, True
        matrix_packs: set[str] = set()
        freebsd_acl = False
        for pack in raw_packs:
            spec = TIER2_ECOSYSTEM_PACKS[pack]
            matrix_packs.update(spec["matrix_packs"])  # type: ignore[arg-type]
            freebsd_acl = freebsd_acl or bool(spec["freebsd_acl"])
        return "tier-2", frozenset(raw_packs), frozenset(matrix_packs), freebsd_acl
    return "tier-3", frozenset(TIER2_ECOSYSTEM_PACKS), ALL_MATRIX_PACKS, True


def classify_profile(
    event: str,
    base_ref: str,
    changed_paths: Sequence[str] | None = None,
    *,
    dispatch_tier: str = "",
    dispatch_packs: str = "",
) -> dict[str, object]:
    """Classify the exact qualification tier, active Tier 2 packs, and ACL flag."""
    if event == "workflow_dispatch":
        tier, ecosystem_packs, matrix_packs, freebsd_acl = _dispatch_selection(
            dispatch_tier, dispatch_packs
        )
        full_qual = tier == "tier-3"
        exclude_packs = (
            frozenset()
            if full_qual
            else frozenset(TIER2_EXCLUDABLE_PACKS) - ecosystem_packs
        )
        return {
            "tier": tier,
            "scoped_only": False,
            "scopes": frozenset(),
            "ecosystem_packs": ecosystem_packs,
            "matrix_packs": matrix_packs,
            "exclude_packs": exclude_packs,
            "wheel_smoke": True,
            "wheel_smoke_profile": "full" if full_qual else "pr-core",
            "run_installed_e2e": full_qual,
            "run_sample_composition": True,
            "full_qualification": full_qual,
            "freebsd_acl": freebsd_acl,
            "fixture_changed": False,
            "fail_closed_reason": None,
        }

    if not _is_tiered_event(event, base_ref):
        return {
            "tier": "tier-3",
            "scoped_only": False,
            "scopes": frozenset(),
            "ecosystem_packs": frozenset(TIER2_ECOSYSTEM_PACKS),
            "matrix_packs": ALL_MATRIX_PACKS,
            "exclude_packs": frozenset(),
            "wheel_smoke": True,
            "wheel_smoke_profile": "full",
            "run_installed_e2e": True,
            "run_sample_composition": True,
            "full_qualification": True,
            "freebsd_acl": True,
            "fixture_changed": False,
            "fail_closed_reason": "release-or-scheduled-ref",
        }

    paths = None if changed_paths is None else tuple(changed_paths)
    if not paths:
        # Missing or unreadable diff: fail closed. On main pushes without an
        # exact diff, retain Tier 3 full qualification; on PRs without a diff,
        # fail closed to full Tier 2 (all ecosystem packs + FreeBSD ACL).
        if event == "push":
            return {
                "tier": "tier-3",
                "scoped_only": False,
                "scopes": frozenset(),
                "ecosystem_packs": frozenset(TIER2_ECOSYSTEM_PACKS),
                "matrix_packs": ALL_MATRIX_PACKS,
                "exclude_packs": frozenset(),
                "wheel_smoke": True,
                "wheel_smoke_profile": "full",
                "run_installed_e2e": True,
                "run_sample_composition": True,
                "full_qualification": True,
                "freebsd_acl": True,
                "fixture_changed": False,
                "fail_closed_reason": "missing-push-diff",
            }
        return {
            "tier": "tier-2",
            "scoped_only": False,
            "scopes": frozenset(),
            "ecosystem_packs": frozenset(TIER2_ECOSYSTEM_PACKS),
            "matrix_packs": ALL_MATRIX_PACKS,
            "exclude_packs": frozenset(),
            "wheel_smoke": True,
            "wheel_smoke_profile": "pr-core",
            "run_installed_e2e": True,
            "run_sample_composition": True,
            "full_qualification": False,
            "freebsd_acl": True,
            "fixture_changed": False,
            "fail_closed_reason": "missing-pr-diff",
        }

    scopes = {_scope(path) for path in paths}
    fixture_changed = any(_scope(path) == "qualification-fixtures" for path in paths)

    if event == "pull_request" and scopes <= _SCOPED_ONLY_SCOPES:
        return {
            "tier": "scoped",
            "scoped_only": True,
            "scopes": frozenset(s for s in scopes if s is not None),
            "ecosystem_packs": frozenset(),
            "matrix_packs": frozenset(),
            "exclude_packs": frozenset(),
            "wheel_smoke": not _is_docs_or_tests_only_without_wheel_harness(paths),
            "wheel_smoke_profile": "pr-core",
            "run_installed_e2e": False,
            "run_sample_composition": False,
            "full_qualification": False,
            "freebsd_acl": any(_freebsd_acl_relevant(path) for path in paths),
            "fixture_changed": fixture_changed,
            "fail_closed_reason": None,
        }

    # Unrecognized / unmapped path -> fail closed to full Tier 2 (every
    # ecosystem and non-core OS pack + FreeBSD ACL probe).
    if None in scopes:
        return {
            "tier": "tier-2",
            "scoped_only": False,
            "scopes": frozenset(s for s in scopes if s is not None),
            "ecosystem_packs": frozenset(TIER2_ECOSYSTEM_PACKS),
            "matrix_packs": ALL_MATRIX_PACKS,
            "exclude_packs": frozenset(),
            "wheel_smoke": True,
            "wheel_smoke_profile": "full" if event == "push" else "pr-core",
            "run_installed_e2e": True,
            "run_sample_composition": True,
            "full_qualification": False,
            "freebsd_acl": True,
            "fixture_changed": fixture_changed,
            "fail_closed_reason": "unmapped-path",
        }

    ecosystem_packs: set[str] = set()
    matrix_packs: set[str] = set()
    freebsd_acl = any(_freebsd_acl_relevant(path) for path in paths)
    for path in paths:
        if _scope(path) in _SCOPED_ONLY_SCOPES:
            continue
        matched = _matched_ecosystem_packs(path)
        for pack in matched:
            ecosystem_packs.add(pack)
            spec = TIER2_ECOSYSTEM_PACKS[pack]
            matrix_packs.update(spec["matrix_packs"])  # type: ignore[arg-type]
            if spec["freebsd_acl"]:
                freebsd_acl = True

    tier = "tier-2" if ecosystem_packs else "tier-1"
    is_push = event == "push"
    # On ``push`` to ``main``, 100% of tests MUST run (zero excluded packs),
    # full wheel smoke runs, sample-composition runs, and installed-e2e runs.
    # On ordinary PRs, inactive Tier 2 ecosystem packs are excluded from Tier 1
    # conformance, pr-core wheel smoke runs in parallel (skipped only on
    # docs/tests-only PRs), sample-composition is plane-gated to codegen-kernel
    # / flavors / samples / bootstrap / build config changes, and installed-e2e
    # runs only when installer/packaging paths change.
    exclude_packs = (
        frozenset()
        if is_push
        else frozenset(TIER2_EXCLUDABLE_PACKS) - frozenset(ecosystem_packs)
    )
    wheel_smoke = (
        True if is_push else not _is_docs_or_tests_only_without_wheel_harness(paths)
    )
    run_installed_e2e = True if is_push else _touches_installer_paths(paths)
    run_sample_composition = (
        True if is_push else _touches_sample_composition_paths(paths)
    )
    return {
        "tier": tier,
        "scoped_only": False,
        "scopes": frozenset(s for s in scopes if s is not None),
        "ecosystem_packs": frozenset(ecosystem_packs),
        "matrix_packs": frozenset(matrix_packs),
        "exclude_packs": exclude_packs,
        "wheel_smoke": wheel_smoke,
        "wheel_smoke_profile": "full" if is_push else "pr-core",
        "run_installed_e2e": run_installed_e2e,
        "run_sample_composition": run_sample_composition,
        "full_qualification": False,
        "freebsd_acl": freebsd_acl,
        "fixture_changed": fixture_changed,
        "fail_closed_reason": None,
    }


def _freebsd_acl_relevant(path: str) -> bool:
    if path == ".github/workflows/ci.yml" and _only_scoped_feedback_steps_changed():
        return False
    return path in _FREEBSD_ACL_FILES


def select_matrix(
    event: str,
    base_ref: str,
    changed_paths: tuple[str, ...] | None = None,
    *,
    dispatch_tier: str = "",
    dispatch_packs: str = "",
) -> dict:
    rows = json.loads(
        (Path(__file__).resolve().parents[1] / ".github/ci-matrix.json").read_text()
    )
    profile = classify_profile(
        event,
        base_ref,
        changed_paths,
        dispatch_tier=dispatch_tier,
        dispatch_packs=dispatch_packs,
    )
    scopes: frozenset[str] = profile["scopes"]  # type: ignore[assignment]
    include_wheel_smoke: bool = bool(profile["wheel_smoke"])
    if profile["scoped_only"]:
        return {
            "include": [
                row
                for row in rows
                if row.get("scoped") in scopes
                or (
                    include_wheel_smoke
                    and row.get("tier") == 1
                    and row.get("task") == "wheel-smoke"
                )
            ]
        }

    if profile["full_qualification"]:
        # Full Tier 3 qualification already runs the platform-smoke modules inside
        # the Windows test shards and the macOS 3.14 pattern.
        return {
            "include": [
                row
                for row in rows
                if "scoped" not in row and row.get("task") != "platform-smoke"
            ]
        }

    matrix_packs: frozenset[str] = profile["matrix_packs"]  # type: ignore[assignment]
    fixture_changed: bool = bool(profile["fixture_changed"])
    # Keep narrow feedback lanes on scoped-only pushes, but never use them
    # instead of the main branch's complete Linux conformance selection.
    push_scoped = (
        scopes
        if event == "push"
        and not profile["fail_closed_reason"]
        and scopes <= _SCOPED_ONLY_SCOPES
        else frozenset()
    )
    include_sample_composition: bool = bool(profile.get("run_sample_composition", True))
    return {
        "include": [
            row
            for row in rows
            if (
                row.get("tier") == 1
                and (include_wheel_smoke or row.get("task") != "wheel-smoke")
                and (
                    include_sample_composition
                    or row.get("task") != "sample-composition"
                )
            )
            or (row.get("tier") == 2 and row.get("pack") in matrix_packs)
            or (fixture_changed and row.get("scoped") == "qualification-fixtures")
            or row.get("scoped") in push_scoped
        ]
    }


def select_full_qualification(
    event: str,
    base_ref: str,
    changed_paths: tuple[str, ...] | None = None,
    *,
    dispatch_tier: str = "",
    dispatch_packs: str = "",
) -> bool:
    profile = classify_profile(
        event,
        base_ref,
        changed_paths,
        dispatch_tier=dispatch_tier,
        dispatch_packs=dispatch_packs,
    )
    return bool(profile["full_qualification"])


def select_freebsd_acl(
    event: str,
    base_ref: str,
    changed_paths: tuple[str, ...] | None = None,
    *,
    dispatch_tier: str = "",
    dispatch_packs: str = "",
) -> bool:
    """Run the privileged ACL probe only where it can qualify the change."""
    profile = classify_profile(
        event,
        base_ref,
        changed_paths,
        dispatch_tier=dispatch_tier,
        dispatch_packs=dispatch_packs,
    )
    return bool(profile["freebsd_acl"])


def _only_scoped_feedback_steps_changed() -> bool:
    """Recognize exact doc/lab/policy step edits; preserve every other section."""
    base = os.environ.get("CI_BASE_SHA", "")
    head = os.environ.get("CI_HEAD_SHA", "")
    if not base or not head:
        return False
    try:
        raw_versions = []
        versions = []
        for revision in (base, head):
            result = subprocess.run(
                ("git", "show", f"{revision}:.github/workflows/ci.yml"),
                check=False,
                capture_output=True,
                timeout=30,
            )
            if result.returncode:
                return False
            text = result.stdout.decode("utf-8")
            if re.search(r"(?m)(?:^|\s)[&*][A-Za-z0-9_-]+", text):
                # Cross-section YAML references can make an apparently local
                # edit affect another job. Do not infer independence there.
                return False
            # Only step blocks within jobs.checks are eligible. A changed profile,
            # FreeBSD job, shared permission, runner or unknown section stays visible.
            match = re.search(r"(?ms)^  checks:\n.*?(?=^  [a-zA-Z0-9_-]+:|\Z)", text)
            if match is None:
                return False
            checks = match.group()
            blocks = re.split(r"(?m)(?=^      - )", checks)
            kept = [
                block
                for block in blocks
                if not re.search(
                    r"(?m)^        if: matrix\.task == "
                    r"'(?:documentation|labs|ci-policy)'\s*$",
                    block,
                )
            ]
            raw_versions.append(text)
            versions.append(text[: match.start()] + "".join(kept) + text[match.end() :])
        return raw_versions[0] != raw_versions[1] and versions[0] == versions[1]
    except (OSError, UnicodeDecodeError, subprocess.TimeoutExpired):
        return False


def _main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write-exclude-modules",
        type=Path,
        help=(
            "write excluded Tier 2 dotted unittest module names for --packs "
            "to this path"
        ),
    )
    parser.add_argument(
        "--packs",
        default="",
        help="comma-separated Tier 2 packs to export with --write-exclude-modules",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.write_exclude_modules is not None:
        pack_list = [p.strip() for p in args.packs.split(",") if p.strip()]
        modules = excluded_test_modules_for_packs(pack_list)
        args.write_exclude_modules.parent.mkdir(parents=True, exist_ok=True)
        args.write_exclude_modules.write_text(
            "".join(f"{module}\n" for module in modules),
            encoding="utf-8",
        )
        return 0

    event = os.environ["CI_EVENT"]
    base_ref = os.environ.get("CI_BASE_REF", "")
    dispatch_tier = os.environ.get("CI_DISPATCH_TIER", "")
    dispatch_packs = os.environ.get("CI_DISPATCH_PACKS", "")
    paths = None
    if _is_tiered_event(event, base_ref):
        paths = _changed_paths(
            os.environ.get("CI_BASE_SHA", ""),
            os.environ.get("CI_HEAD_SHA", ""),
            push=event == "push",
        )
    profile = classify_profile(
        event,
        base_ref,
        paths,
        dispatch_tier=dispatch_tier,
        dispatch_packs=dispatch_packs,
    )
    matrix = select_matrix(
        event,
        base_ref,
        paths,
        dispatch_tier=dispatch_tier,
        dispatch_packs=dispatch_packs,
    )
    print("matrix=" + json.dumps(matrix, separators=(",", ":")))
    print("freebsd_acl=" + str(bool(profile["freebsd_acl"])).lower())
    print("full_qualification=" + str(bool(profile["full_qualification"])).lower())
    print("tier=" + str(profile["tier"]))
    packs: frozenset[str] = profile["ecosystem_packs"]  # type: ignore[assignment]
    print("packs=" + ",".join(sorted(packs)))
    exclude_packs: frozenset[str] = profile["exclude_packs"]  # type: ignore[assignment]
    print("exclude_packs=" + ",".join(sorted(exclude_packs)))
    print("wheel_smoke_profile=" + str(profile["wheel_smoke_profile"]))
    print("run_installed_e2e=" + str(bool(profile["run_installed_e2e"])).lower())
    print(
        "run_sample_composition="
        + str(bool(profile["run_sample_composition"])).lower()
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
