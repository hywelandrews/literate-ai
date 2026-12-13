"""Genuine 3-library Rust diamond qualification, replay, and retained Cargo admission.

Exercises the full ADR 0072 workflow end-to-end with real Cargo/rustc, real
`shared-siblings` native Cargo provider projection, real all-node independent
Rust oracles, real recoverable publication + scratch retirement, model-free
closed relocatable replay, and real public CLI `retained-cargo` check /
materialize / admit plus stale/substituted/missing/failed/origin refusals.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from collections.abc import Mapping
from pathlib import Path
from unittest.mock import patch

from literate_ai.adapters.authored_qualification_authority import (
    read_current_authored_qualification_authority,
)
from literate_ai.adapters.authored_qualification_receiving import (
    reopen_authored_qualification_archive,
)
from literate_ai.adapters.authority import FileAuthorityProjectionStore
from literate_ai.adapters.builders.cargo import discover_cargo_toolchain
from literate_ai.adapters.builders.rust import discover_rust_toolchain
from literate_ai.adapters.component_acceptance import load_versioned_library_acceptance
from literate_ai.adapters.component_lock_planning import FilesystemComponentLockPlanner
from literate_ai.adapters.component_locks import ComponentLockStore
from literate_ai.adapters.component_resolution_audits import (
    ComponentResolutionAuditStore,
)
from literate_ai.adapters.directory_artifacts import read_directory_export
from literate_ai.adapters.lifecycle.native_cargo_shared import (
    shared_cargo_package_directory,
)
from literate_ai.adapters.models.coding_cli import CODING_CLIS
from literate_ai.adapters.project_initialization import (
    FilesystemProjectInitializationAdapter,
    detect_repo_flavors,
    host_platform_selector,
)
from literate_ai.adapters.qualification_archive import reopen_qualification_archive
from literate_ai.adapters.standard_lifecycle_binding import (
    InstalledFrameworkDistribution,
    InstalledFrameworkDistributionMember,
    resolve_standard_project_lifecycle_driver,
)
from literate_ai.adapters.standard_project import (
    FilesystemStandardProjectPlanningAdapter,
    project_locked_standard_toolchain_closure,
)
from literate_ai.application.component_lock_resolution import ComponentLockResolver
from literate_ai.application.generation_preparation import GenerationPreparationRequest
from literate_ai.authority import ComponentAuthorityLifecycle
from literate_ai.cli import main as cli_main
from literate_ai.contracts import (
    ProjectInitializationOrigin,
    ProjectTestReceiptPolicy,
    StandardProjectLifecycleDriver,
    load_current_standard_lifecycle_policy,
)
from literate_ai.contracts.authored_qualification_profiles import (
    AuthoredQualificationOracleSelection,
    AuthoredQualificationProfile,
)
from literate_ai.contracts.authored_qualification_reference import (
    AuthoredQualificationReference,
)
from literate_ai.contracts.authored_retained_cargo import (
    AuthoredRetainedCargoAdmissionReceipt,
    AuthoredRetainedCargoBinding,
)
from literate_ai.contracts.blobs import BlobRef
from literate_ai.contracts.cargo_workspace import (
    CargoDependencyExpectation,
    CargoPackageExpectation,
    CargoTargetExpectation,
    CargoWorkspaceExpectation,
)
from literate_ai.contracts.identity import (
    ContentIdentity,
    canonical_identity,
    canonical_json_bytes,
)
from literate_ai.contracts.repositories import RepositoryBuildCommand
from literate_ai.contracts.repository_lineage import RepositoryParentSelection
from literate_ai.contracts.retained_cargo import (
    CargoManifestChange,
    RetainedCargoWorkspacePlan,
)
from literate_ai.contracts.retained_cargo_admission import (
    RetainedCargoSourceRetirement,
)
from literate_ai.contracts.retained_cargo_custody import (
    RetainedCargoCustodyPolicy,
    RetainedCargoInputBudget,
    RetainedCargoOwnerBudget,
)
from literate_ai.contracts.retained_cargo_native_custody import (
    RetainedCargoNativeCustodyPolicy,
    RetainedCargoOutputBudget,
)
from literate_ai.contracts.retained_cargo_patches import CargoWorkspaceExpectationV2
from literate_ai.contracts.retained_cargo_policy import RetainedLibraryGatePolicyV2
from literate_ai.contracts.retained_cargo_test_protocol import (
    RetainedCargoLibtestProtocol,
)
from literate_ai.contracts.retained_cargo_tests import retained_cargo_test_targets
from literate_ai.contracts.retained_cargo_tests_v2 import (
    RetainedCargoTestInventoryV2,
    RetainedCargoTestTargetV2,
)
from literate_ai.contracts.retained_cargo_workspace_v2 import (
    RetainedCargoScratchRoot,
    RetainedCargoWorkspacePlanV2,
)
from literate_ai.contracts.retained_libraries import RetainedLibraryGatePolicy
from literate_ai.projects import discover_project
from tests.support.authored_coding_cli import AuthoredCodingCLI


def _test_distribution() -> InstalledFrameworkDistribution:
    return InstalledFrameworkDistribution(
        "literate-ai",
        "1.5.0",
        (
            InstalledFrameworkDistributionMember(
                "literate_ai/__init__.py", 1, "sha256:" + "a" * 64
            ),
        ),
    )


def _test_standard_binding(
    distribution: InstalledFrameworkDistribution,
) -> tuple[StandardProjectLifecycleDriver, ProjectTestReceiptPolicy]:
    policy = load_current_standard_lifecycle_policy()
    driver = StandardProjectLifecycleDriver(distribution.identity, policy.identity)
    receipt = ProjectTestReceiptPolicy(
        policy.policy_id,
        policy.policy_version,
        driver.identity,
        policy.required_evidence_kinds,
        policy.minimum_test_count,
    )
    return driver, receipt


def _test_initialization_origin() -> ProjectInitializationOrigin:
    return ProjectInitializationOrigin(
        repository_url="https://github.com/jordanhubbard/literate-ai.git",
        git_revision="a" * 40,
        distribution_name="literate-ai",
        distribution_version="1.5.0",
    )


def _host_os_selector() -> str:
    return host_platform_selector().removeprefix("+")


def _blob(content: bytes, *, media_type: str = "application/json") -> BlobRef:
    return BlobRef(
        hashlib.sha256(content).hexdigest(),
        len(content),
        media_type=media_type,
    )


def _json_blob(data: dict) -> tuple[bytes, BlobRef]:
    raw = canonical_json_bytes(data)
    return raw, _blob(raw, media_type="application/json")


def _write_canonical(path: Path, data: dict) -> tuple[bytes, BlobRef]:
    raw, ref = _json_blob(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    return raw, ref


def _invoke_cli(argv: list[str], *, env: dict[str, str]) -> tuple[int, dict]:
    stdout, stderr = io.StringIO(), io.StringIO()
    with (
        patch("literate_ai.cli.dispatch.maybe_host_self_update"),
        patch.dict(os.environ, env, clear=True),
    ):
        code = cli_main(argv, stdout=stdout, stderr=stderr)
    raw = stdout.getvalue() or stderr.getvalue()
    envelope = json.loads(raw)
    if code == 0 and isinstance(envelope, dict) and "result" in envelope:
        return code, envelope["result"]
    return code, envelope


def _diamond_component_files(
    *, alpha_broken: bool = False
) -> dict[str, dict[str, str]]:
    """Deterministic Rust sources for beta, alpha, and gamma (`shared-siblings`)."""
    beta_lib = (
        "#[derive(Debug, Clone, PartialEq, Eq)]\n"
        "pub struct Event {\n"
        "    pub value: i32,\n"
        "}\n\n"
        "pub fn make_event(v: i32) -> Event {\n"
        "    Event { value: v }\n"
        "}\n\n"
        "pub fn event_value(e: &Event) -> i32 {\n"
        "    e.value\n"
        "}\n\n"
        "#[cfg(test)]\n"
        "mod tests {\n"
        "    use super::*;\n"
        "    #[test]\n"
        "    fn unit_beta_event() {\n"
        "        let e = make_event(11);\n"
        "        assert_eq!(event_value(&e), 11);\n"
        "    }\n"
        "}\n"
    )
    beta_test = (
        "use beta::{event_value, make_event};\n"
        "#[test]\n"
        "fn integration_beta_event() {\n"
        "    assert_eq!(event_value(&make_event(21)), 21);\n"
        "}\n"
    )

    def passed_json(name: str) -> str:
        return json.dumps(
            {
                "schema": "literate-ai/generated-test-results@1",
                "cases": [
                    {"case_id": f"{name}-example", "outcome": "passed"},
                    {"case_id": f"{name}-boundary", "outcome": "passed"},
                    {"case_id": f"{name}-invariant", "outcome": "passed"},
                ],
            },
            separators=(",", ":"),
        )

    beta_bin = (
        "fn main() {\n"
        "    assert_eq!(beta::event_value(&beta::make_event(21)), 21);\n"
        f'    println!("{{}}", {json.dumps(passed_json("beta"))});\n'
        "}\n"
    )

    alpha_multiplier = "3" if alpha_broken else "2"
    alpha_lib = (
        "pub use beta::Event;\n\n"
        "pub fn transform_event(e: &beta::Event) -> i32 {\n"
        f"    beta::event_value(e) * {alpha_multiplier}\n"
        "}\n\n"
        "#[cfg(test)]\n"
        "mod tests {\n"
        "    use super::*;\n"
        "    #[test]\n"
        "    fn unit_alpha_transform() {\n"
        "        let e = beta::make_event(10);\n"
        f"        assert_eq!(transform_event(&e), {10 * int(alpha_multiplier)});\n"
        "    }\n"
        "}\n"
    )
    alpha_test = (
        "#[test]\n"
        "fn integration_alpha_transform() {\n"
        "    let e = alpha::Event { value: 21 };\n"
        f"    assert_eq!(alpha::transform_event(&e), {21 * int(alpha_multiplier)});\n"
        "}\n"
    )
    alpha_bin = (
        "fn main() {\n"
        "    let e = alpha::Event { value: 21 };\n"
        f"    assert_eq!(alpha::transform_event(&e), {21 * int(alpha_multiplier)});\n"
        f'    println!("{{}}", {json.dumps(passed_json("alpha"))});\n'
        "}\n"
    )

    gamma_lib = (
        "pub fn run_diamond(v: i32) -> i32 {\n"
        "    let event: beta::Event = beta::make_event(v);\n"
        "    alpha::transform_event(&event) + beta::event_value(&event)\n"
        "}\n\n"
        "#[cfg(test)]\n"
        "mod tests {\n"
        "    use super::*;\n"
        "    #[test]\n"
        "    fn unit_gamma_diamond() {\n"
        "        assert_eq!(run_diamond(14), 42);\n"
        "    }\n"
        "}\n"
    )
    gamma_test = (
        "#[test]\n"
        "fn integration_gamma_shared_nominal_event() {\n"
        "    let event: beta::Event = beta::make_event(14);\n"
        "    assert_eq!(alpha::transform_event(&event), 28);\n"
        "    assert_eq!(gamma::run_diamond(14), 42);\n"
        "}\n"
    )
    gamma_bin = (
        "fn main() {\n"
        "    assert_eq!(gamma::run_diamond(14), 42);\n"
        f'    println!("{{}}", {json.dumps(passed_json("gamma"))});\n'
        "}\n"
    )

    def crate_toml(name: str) -> str:
        return (
            "[package]\n"
            f'name = "{name}"\n'
            'version = "1.0.0"\n'
            'edition = "2021"\n\n'
            "[lib]\n"
            f'name = "{name}"\n'
            'path = "src/lib.rs"\n\n'
            "[[bin]]\n"
            'name = "litai_artifact"\n'
            'path = "src/bin/litai_artifact.rs"\n'
        )

    return {
        "beta": {
            "source/Cargo.toml": crate_toml("beta"),
            "source/src/lib.rs": beta_lib,
            "source/src/bin/litai_artifact.rs": beta_bin,
            "source/tests/litai_test.rs": beta_test,
        },
        "alpha": {
            "source/Cargo.toml": crate_toml("alpha"),
            "source/src/lib.rs": alpha_lib,
            "source/src/bin/litai_artifact.rs": alpha_bin,
            "source/tests/litai_test.rs": alpha_test,
        },
        "gamma": {
            "source/Cargo.toml": crate_toml("gamma"),
            "source/src/lib.rs": gamma_lib,
            "source/src/bin/litai_artifact.rs": gamma_bin,
            "source/tests/litai_test.rs": gamma_test,
        },
    }


def _author_diamond_provider_project(
    root: Path,
    *,
    target_name: str,
    distribution: InstalledFrameworkDistribution,
    environment: Mapping[str, str] | None = None,
) -> tuple[Path, list[str]]:
    """Create a canonical 3-library Rust diamond project (`beta`, `alpha`, `gamma`)."""
    init_flavors = [
        _host_os_selector(),
        "flavor://literate-ai/lang-rust",
        "flavor://literate-ai/build-cargo",
    ]
    flavor_selectors: list[str] = []
    driver, receipt = _test_standard_binding(distribution)
    FilesystemProjectInitializationAdapter(
        standard_binding_provider=lambda: (driver, receipt),
        initialization_origin_provider=_test_initialization_origin,
    ).initialize(
        root,
        project_id="diamond-provider",
        project_type="library",
        empty=True,
        bootstrap_tools=False,
        flavor_selectors=tuple(init_flavors),
        parent_selection=RepositoryParentSelection.root(),
    )
    project = discover_project(root)
    assert project is not None
    components = project.roots("component")[0]
    components.mkdir(parents=True, exist_ok=True)
    fw_prefix = (
        f"{project.definition.framework_directory}/"
        if project.definition.framework_directory
        else ""
    )

    definitions = {
        "beta": {
            "capability": "diamond.beta",
            "symbols": '["event_value", "make_event"]',
            "interface_file": "interfaces/event.md",
            "interface_body": (
                "# Event\n\n"
                "Expose `Event`, `make_event(i32) -> Event`, "
                "and `event_value(&Event) -> i32`.\n"
            ),
            "spec_body": (
                "# Beta\n\n"
                "### Requirement: Shared Event type\n\n"
                "The `beta` library SHALL define `Event` with `make_event` "
                "and `event_value`.\n\n"
                "#### Scenario: Create and inspect event\n\n"
                "- **WHEN** `make_event(21)` is passed to `event_value`\n"
                "- **THEN** `21` is returned.\n"
            ),
            "requires": [],
        },
        "alpha": {
            "capability": "diamond.alpha",
            "symbols": '["transform_event"]',
            "interface_file": "interfaces/transform.md",
            "interface_body": (
                "# Transform\n\n"
                "Expose `transform_event(&beta::Event) -> i32` "
                "returning `event_value(e) * 2`.\n"
            ),
            "spec_body": (
                "# Alpha\n\n"
                "### Requirement: Transform shared Beta event\n\n"
                "The `alpha` library SHALL accept `&beta::Event` "
                "and double its value.\n\n"
                "#### Scenario: Double event value\n\n"
                "- **WHEN** `transform_event(&event)` receives a `beta::Event`\n"
                "- **THEN** `event_value(&event) * 2` is returned.\n"
            ),
            "requires": [
                {
                    "requirement_id": "beta-interface",
                    "capability": "diamond.beta",
                    "version_range": ">=1,<2",
                    "dependency_kind": "generation",
                    "optional": False,
                    "constraints": [],
                },
                {
                    "requirement_id": "beta-build",
                    "capability": "diamond.beta",
                    "version_range": ">=1,<2",
                    "dependency_kind": "build",
                    "optional": False,
                    "constraints": [],
                },
            ],
        },
        "gamma": {
            "capability": "diamond.gamma",
            "symbols": '["run_diamond"]',
            "interface_file": "interfaces/diamond.md",
            "interface_body": (
                "# Diamond\n\n"
                "Expose `run_diamond(i32) -> i32` combining `beta` and `alpha` "
                "over one shared `beta::Event`.\n"
            ),
            "spec_body": (
                "# Gamma\n\n"
                "### Requirement: Combine Beta and Alpha over shared Event\n\n"
                "The `gamma` library SHALL build `beta::Event`, pass it to "
                "`alpha::transform_event`, and sum the results.\n\n"
                "#### Scenario: Run diamond calculation\n\n"
                "- **WHEN** `run_diamond(7)` is called\n"
                "- **THEN** `21` is returned over one shared `beta::Event` type.\n"
            ),
            "requires": [
                {
                    "requirement_id": "alpha-interface",
                    "capability": "diamond.alpha",
                    "version_range": ">=1,<2",
                    "dependency_kind": "generation",
                    "optional": False,
                    "constraints": [],
                },
                {
                    "requirement_id": "alpha-build",
                    "capability": "diamond.alpha",
                    "version_range": ">=1,<2",
                    "dependency_kind": "build",
                    "optional": False,
                    "constraints": [],
                },
                {
                    "requirement_id": "beta-interface",
                    "capability": "diamond.beta",
                    "version_range": ">=1,<2",
                    "dependency_kind": "generation",
                    "optional": False,
                    "constraints": [],
                },
                {
                    "requirement_id": "beta-build",
                    "capability": "diamond.beta",
                    "version_range": ">=1,<2",
                    "dependency_kind": "build",
                    "optional": False,
                    "constraints": [],
                },
            ],
        },
    }

    for name, info in definitions.items():
        comp_root = components / name
        (comp_root / "specs").mkdir(parents=True)
        (comp_root / "interfaces").mkdir(parents=True)
        (comp_root / "specs/spec.md").write_text(info["spec_body"], encoding="utf-8")
        (comp_root / info["interface_file"]).write_text(
            info["interface_body"], encoding="utf-8"
        )
        req_yaml = "requires: []\n"
        if info["requires"]:
            lines = ["requires:"]
            for req in info["requires"]:
                lines.extend(
                    [
                        f"  - requirement_id: {req['requirement_id']}",
                        f"    capability: {req['capability']}",
                        f'    version_range: "{req["version_range"]}"',
                        f"    dependency_kind: {req['dependency_kind']}",
                        "    optional: false",
                        "    constraints: []",
                    ]
                )
            req_yaml = "\n".join(lines) + "\n"
        cap = info["capability"]
        component_md = (
            "---\n"
            "namespace: diamond\n"
            f"name: {name}\n"
            "version: 1.0.0\n"
            f"display_name: Diamond {name} library\n"
            'profiles: ["library", "portable"]\n'
            "sample: false\n"
            "inheritable: false\n"
            "kind: library\n"
            "provides:\n"
            f"  - name: {cap}\n"
            "    version: 1.0.0\n"
            "    interface:\n"
            f"      uri: {info['interface_file']}\n"
            f"{req_yaml}"
            "specification_provider: openspec\n"
            "specification_roots:\n"
            "  - specs/spec.md\n"
            "authoring_inputs:\n"
            "  - kind: specification-to-source-skill\n"
            f"    uri: {fw_prefix}skills/specification-to-source/"
            "portable-application-implementation/SKILL.md\n"
            f"workflow_definition: {fw_prefix}"
            "workflows/production/staging/dev/workflow.md\n"
            f"routing_policy: {fw_prefix}routing/production/staging/dev/routing.json\n"
            "flavor_slots:\n"
            "  - slot_id: build-system\n"
            "    axis: build.system\n"
            "    cardinality: exactly-one\n"
            "    capability_contract: application.portable-json\n"
            "  - slot_id: language\n"
            "    axis: implementation.language-ecosystem\n"
            "    cardinality: exactly-one\n"
            "    capability_contract: application.portable-json\n"
            "  - slot_id: os\n"
            "    axis: platform.os\n"
            "    cardinality: exactly-one\n"
            "    capability_contract: application.portable-json\n"
            "entrypoints: []\n"
            "library_imports:\n"
            "  - language: rust\n"
            f"    package: {name}\n"
            f"    capability: {cap}\n"
            f"    module: {name}\n"
            f"    symbols: {info['symbols']}\n"
            "acceptance_contracts: []\n"
            "source_dependencies: []\n"
            "---\n\n"
            f"# {name}\n\nAuthored Rust library `{name}`.\n"
        )
        (comp_root / "component.md").write_text(component_md, encoding="utf-8")

    project = discover_project(root)
    assert project is not None
    gamma_root = components / "gamma"
    planner = FilesystemComponentLockPlanner()
    lock_plan = planner.plan(
        gamma_root,
        target_name=target_name,
        flavor_selectors=tuple(flavor_selectors),
        flavor_roots=project.roots("flavor"),
    )
    resolved = ComponentLockResolver().resolve(
        lock_plan, expected_input_evidence_identity=lock_plan.identity
    )
    ComponentResolutionAuditStore(gamma_root, target_name).update(
        resolved.catalog_audit
    )
    ComponentLockStore(gamma_root).update(resolved.lock)

    # Project canonical LibraryImportSurface per node from Standard projection.
    request = GenerationPreparationRequest(
        component_root=gamma_root,
        target_name=target_name,
        flavor_selectors=tuple(flavor_selectors),
        flavor_roots=project.roots("flavor"),
    )
    authority = read_current_authored_qualification_authority(root, request)
    exec_plan = FilesystemStandardProjectPlanningAdapter().plan_for_coding_cli(
        authority.locked, coding_cli="claude"
    )
    closure = project_locked_standard_toolchain_closure(
        authority.locked, exec_plan, environment=environment
    )
    contracts = {c.component_revision: c for c in closure.contracts}

    oracle_dir = root / "litai/verification/acceptance/diamond"
    oracle_dir.mkdir(parents=True, exist_ok=True)
    harnesses = {
        "beta": (
            "fn main() {\n"
            "    let v = beta::event_value(&beta::make_event(21));\n"
            '    println!(r#"{{"schema":"literate-ai/library-acceptance-results@1",'
            '"cases":[{{"case_id":"beta-oracle","capability":"diamond.beta",'
            '"result":{}}}]}}"#, v);\n'
            "}\n"
        ),
        "alpha": (
            "fn main() {\n"
            "    let e = alpha::Event { value: 21 };\n"
            "    let v = alpha::transform_event(&e);\n"
            '    println!(r#"{{"schema":"literate-ai/library-acceptance-results@1",'
            '"cases":[{{"case_id":"alpha-oracle","capability":"diamond.alpha",'
            '"result":{}}}]}}"#, v);\n'
            "}\n"
        ),
        "gamma": (
            "fn main() {\n"
            "    let v = gamma::run_diamond(14);\n"
            '    println!(r#"{{"schema":"literate-ai/library-acceptance-results@1",'
            '"cases":[{{"case_id":"gamma-oracle","capability":"diamond.gamma",'
            '"result":{}}}]}}"#, v);\n'
            "}\n"
        ),
    }
    expected_results = {"beta": 21, "alpha": 42, "gamma": 42}

    selections = []
    for node in sorted(
        authority.locked.authority.lock.nodes,
        key=lambda n: n.revision.coordinate.uri,
    ):
        name = node.revision.coordinate.name
        harness_name = f"{name}_harness.rs"
        harness_bytes = harnesses[name].encode("utf-8")
        (oracle_dir / harness_name).write_bytes(harness_bytes)
        surface = contracts[node.revision.identity].library_import_surface
        assert surface is not None
        capability = node.interface_bindings[0].capability
        oracle_doc = {
            "schema": "literate-ai/library-acceptance-oracle@1",
            "component": name,
            "specification_set_identity": node.revision.specification_set_identity.uri,
            "public_interface_identities": sorted(
                item.identity.uri for item in node.revision.public_interfaces
            ),
            "import_surface_identity": surface.identity.uri,
            "language": "rust",
            "harness": harness_name,
            "harness_identity": "sha256:" + hashlib.sha256(harness_bytes).hexdigest(),
            "cases": [
                {
                    "case_id": f"{name}-oracle",
                    "capability": capability,
                    "arguments": [],
                    "expected_result": expected_results[name],
                }
            ],
        }
        oracle_path = oracle_dir / f"{name}.json"
        oracle_path.write_text(json.dumps(oracle_doc, sort_keys=True), encoding="utf-8")
        loaded = load_versioned_library_acceptance(oracle_path, name)
        selections.append(
            AuthoredQualificationOracleSelection(
                node.revision.coordinate, loaded.identity
            )
        )

    profile = AuthoredQualificationProfile(
        "authored-diamond@1",
        tuple(selections),
        minimum_clean_runs=2,
    )
    (root / "litai/qualification.json").write_text(
        json.dumps(profile.to_dict(), sort_keys=True), encoding="utf-8"
    )
    return gamma_root, flavor_selectors


def _init_git_repo(root: Path) -> None:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.invalid",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.invalid",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
    }
    subprocess.run(["git", "init", "-q"], cwd=root, env=env, check=True)
    subprocess.run(["git", "add", "."], cwd=root, env=env, check=True)
    subprocess.run(
        ["git", "commit", "-q", "-m", "initial consumer"], cwd=root, env=env, check=True
    )


def _create_retained_cargo_consumer(
    root: Path,
    *,
    reference: AuthoredQualificationReference,
    archive_bytes: bytes,
    cargo_home: Path,
    env: dict[str, str],
    store_id: str = "diamond-store",
) -> dict[str, object]:
    """Build an adopted Make/Git retained-Cargo consumer for the 3-library diamond."""
    from pathlib import PurePosixPath

    from literate_ai.contracts.authored_qualification_products import (
        AuthoredQualificationProducts,
    )
    from literate_ai.contracts.retained_libraries import RetainedLibraryExportSet
    from literate_ai.projects import load_project

    # 1. Start from a genuine legacy Make/Git project and run `convert=True` adoption.
    (root / "app.py").write_text("print('retained')\n", encoding="utf-8")
    (root / "Makefile").write_text(
        "build:\n"
        "\tmkdir -p build\n"
        "\tprintf 'artifact\\n' > build/app\n"
        "test:\n"
        "\t@printf 'Ran 2 tests\\n'\n"
        "\t@printf 'OK\\n'\n"
        "package:\n"
        "\tmkdir -p dist\n"
        "\tprintf 'package\\n' > dist/app.txt\n",
        encoding="utf-8",
    )
    (root / ".gitignore").write_text("pkgs/\ncargo-output/\n", encoding="utf-8")
    git_env = {
        **env,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
    }
    subprocess.run(
        ["git", "init", "-q", str(root)],
        check=True,
        env=git_env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=20,
    )
    selectors = (
        *(f"+{selector}" for selector in detect_repo_flavors(root)),
        host_platform_selector(),
    )
    # Adoption runs the legacy Makefile using the process environment. Use
    # the same tool paths here as during the later retained wrapper checks.
    with patch.dict(os.environ, env, clear=True):
        FilesystemProjectInitializationAdapter(
            initialization_origin_provider=_test_initialization_origin,
            standard_binding_provider=lambda: None,
        ).initialize(
            root,
            flavor_selectors=selectors,
            source_intelligence_provider="none",
            parent_selection=RepositoryParentSelection.root(),
            convert=True,
        )
    loaded = load_project(root)
    importer_project_id = loaded.definition.project_id
    implementation = json.loads(
        (root / ".literate/legacy-lift-shift.json").read_bytes()
    )["implementation_directory"]
    workspace = root / implementation
    (workspace / "src").mkdir(parents=True, exist_ok=True)

    # 2. Reopen qualified archive to inspect selected run exports & manifests.
    reader = reopen_qualification_archive(
        archive_bytes,
        reference.archive,
        max_bytes=64 * 1024 * 1024,
        max_records=100_000,
    )
    products = AuthoredQualificationProducts.from_dict(
        reader.read_json(reference.products_identity)
    )
    selected_run_product = products.runs[0]
    selected_run_identity = selected_run_product.run_identity
    exports = RetainedLibraryExportSet.from_dict(
        reader.read_json(selected_run_product.export_set_identity)
    )

    # 3. Stage each exported library under <implementation>/pkgs/<revision.digest>.
    destinations: list[tuple[ContentIdentity, str]] = []
    manifest_deltas: list[CargoManifestChange] = []
    dep_lines: list[str] = []
    member_paths: list[str] = []
    extracted_stage = root / ".tmp-lock-stage"
    extracted_stage.mkdir()

    import tomllib

    for product in exports.libraries:
        export = product.artifact_export
        digest_dir = shared_cargo_package_directory(export.component_revision)
        dest_rel = str(PurePosixPath(implementation) / "pkgs" / digest_dir)
        destinations.append((export.identity, dest_rel))
        raw_blob = reader.read_bytes(ContentIdentity.parse_uri(export.blob.identity))
        files = read_directory_export(
            raw_blob, export.blob, max_bytes=32 * 1024 * 1024, max_entries=10_000
        )
        stage_pkg = extracted_stage / digest_dir
        for item in files:
            target_file = stage_pkg / item.path
            target_file.parent.mkdir(parents=True, exist_ok=True)
            target_file.write_bytes(item.content)
        source_manifest_bytes = next(
            item.content for item in files if item.path == "source/Cargo.toml"
        )
        parsed_toml = tomllib.loads(source_manifest_bytes.decode("utf-8"))
        pkg_name = parsed_toml["package"]["name"]
        pkg_root_rel = f"pkgs/{digest_dir}/source"
        member_paths.append(pkg_root_rel)
        dep_lines.append(f'{pkg_name} = {{ path = "{pkg_root_rel}" }}')
        manifest_deltas.append(
            CargoManifestChange(
                f"{pkg_root_rel}/Cargo.toml",
                None,
                _blob(source_manifest_bytes, media_type="text/plain"),
            )
        )

    destinations.sort(key=lambda row: row[0].uri)

    # Consumer calls gamma::run_diamond and passes &beta::Event to alpha.
    consumer_cargo_toml = (
        "[package]\n"
        'name = "diamond-consumer"\n'
        'version = "0.1.0"\n'
        'edition = "2021"\n\n'
        "[workspace]\n"
        "members = [\n"
        '    ".",\n' + "".join(f'    "{m}",\n' for m in sorted(member_paths)) + "]\n"
        'resolver = "2"\n\n'
        "[dependencies]\n"
        + "\n".join(sorted(dep_lines))
        + "\n\n[profile.test]\ndebug = 0\nincremental = false\n"
    ).encode("utf-8")
    (workspace / "Cargo.toml").write_bytes(consumer_cargo_toml)
    (workspace / "src/lib.rs").write_text(
        "pub fn consume_diamond(v: i32) -> i32 {\n"
        "    let event: beta::Event = beta::make_event(v);\n"
        "    let direct = alpha::transform_event(&event) + beta::event_value(&event);\n"
        "    assert_eq!(direct, gamma::run_diamond(v));\n"
        "    direct\n"
        "}\n\n"
        "#[cfg(test)]\n"
        "mod tests {\n"
        "    use super::consume_diamond;\n\n"
        "    #[test]\n"
        "    fn consumer_shared_diamond_passes() {\n"
        "        assert_eq!(consume_diamond(14), 42);\n"
        "    }\n"
        "}\n",
        encoding="utf-8",
    )

    # 4. Generate exact Cargo.lock and read cargo metadata, then remove stage.
    tool_env = {**env, "CARGO_HOME": str(cargo_home), "CARGO_NET_OFFLINE": "true"}
    shutil.copytree(extracted_stage, workspace / "pkgs")
    try:
        subprocess.run(
            ["cargo", "generate-lockfile", "--offline"],
            cwd=workspace,
            env=tool_env,
            check=True,
            capture_output=True,
        )
        metadata_proc = subprocess.run(
            [
                "cargo",
                "metadata",
                "--format-version",
                "1",
                "--no-deps",
                "--offline",
                "--locked",
            ],
            cwd=workspace,
            env=tool_env,
            check=True,
            capture_output=True,
            text=True,
        )
    finally:
        shutil.rmtree(workspace / "pkgs")
        shutil.rmtree(extracted_stage)
    consumer_lock_bytes = (workspace / "Cargo.lock").read_bytes()
    meta_json = json.loads(metadata_proc.stdout)

    manifest_deltas.extend(
        [
            CargoManifestChange(
                "Cargo.toml",
                _blob(consumer_cargo_toml, media_type="text/plain"),
                _blob(consumer_cargo_toml, media_type="text/plain"),
            ),
            CargoManifestChange(
                "Cargo.lock",
                _blob(consumer_lock_bytes, media_type="text/plain"),
                _blob(consumer_lock_bytes, media_type="text/plain"),
            ),
        ]
    )
    manifest_deltas.sort(key=lambda item: item.path)

    # Build exact Cargo package & dependency expectations from cargo metadata.
    ws_resolved = workspace.resolve()
    pkg_root_by_path: dict[str, str] = {}
    pkg_root_by_id: dict[str, str] = {}
    pkg_expectations: list[CargoPackageExpectation] = []
    for pkg in meta_json["packages"]:
        manifest_dir = Path(pkg["manifest_path"]).resolve().parent
        rel_root = (
            "."
            if manifest_dir == ws_resolved
            else manifest_dir.relative_to(ws_resolved).as_posix()
        )
        pkg_root_by_path[str(manifest_dir)] = rel_root
        pkg_root_by_id[pkg["id"]] = rel_root
        targets = tuple(
            sorted(
                (
                    CargoTargetExpectation(
                        t["name"],
                        tuple(sorted(t["kind"])),
                        tuple(sorted(t["crate_types"])),
                        Path(t["src_path"])
                        .resolve()
                        .relative_to(ws_resolved)
                        .as_posix(),
                        t["edition"],
                        bool(t["test"]),
                        bool(t["doctest"]),
                        tuple(sorted(t.get("required-features", ()))),
                    )
                    for t in pkg["targets"]
                ),
                key=lambda item: (item.name, item.kinds, item.source),
            )
        )
        pkg_expectations.append(
            CargoPackageExpectation(
                rel_root,
                pkg["name"],
                pkg["version"],
                tuple(sorted(pkg.get("features", {}).keys())),
                targets,
            )
        )
    pkg_expectations.sort(key=lambda item: item.root)

    dep_expectations: list[CargoDependencyExpectation] = []
    for pkg in meta_json["packages"]:
        consumer_dir = str(Path(pkg["manifest_path"]).resolve().parent)
        consumer_root = pkg_root_by_path[consumer_dir]
        for dep in pkg["dependencies"]:
            provider_root = pkg_root_by_path[str(Path(dep["path"]).resolve())]
            dep_expectations.append(
                CargoDependencyExpectation(
                    consumer_root,
                    provider_root,
                    dep["name"],
                    dep.get("rename") or dep["name"],
                    dep.get("kind"),
                    dep.get("target"),
                    tuple(sorted(dep.get("features", ()))),
                    bool(dep.get("uses_default_features", True)),
                    bool(dep.get("optional", False)),
                    dep["req"],
                    dep.get("registry") is None,
                )
            )
    dep_expectations.sort(key=lambda d: (d.consumer, d.provider, d.alias))

    # Discover exact host cargo/rustc toolchains from the same model-free env.
    cargo_tc = discover_cargo_toolchain(tool_env)
    rustc_tc = discover_rust_toolchain(tool_env)
    cargo_id = ContentIdentity.parse_uri(cargo_tc.identity)
    rustc_id = ContentIdentity.parse_uri(rustc_tc.identity)
    rustc_vv = subprocess.run(
        ["rustc", "-vV"], env=tool_env, check=True, capture_output=True, text=True
    ).stdout
    host_triple = next(
        line.split(":", 1)[1].strip()
        for line in rustc_vv.splitlines()
        if line.startswith("host:")
    )

    gate_cmd = RepositoryBuildCommand(
        "cargo-check",
        ("cargo", "check", "--workspace", "--offline", "--locked"),
        implementation,
        (),
        network=False,
    )
    budget = RetainedCargoInputBudget(
        maximum_files=50_000,
        maximum_entries=100_000,
        maximum_file_bytes=64 * 1024 * 1024,
        maximum_total_bytes=512 * 1024 * 1024,
    )
    custody_policy = RetainedCargoCustodyPolicy(
        owners=(
            RetainedCargoOwnerBudget("cargo-home", budget),
            RetainedCargoOwnerBudget("workspace", budget),
        ),
        aggregate=budget,
    )
    policy = RetainedLibraryGatePolicyV2(
        RetainedLibraryGatePolicy(
            importer_project_id,
            (gate_cmd,),
            tuple(sorted((cargo_id, rustc_id), key=lambda x: x.uri)),
        ),
        custody_policy,
        # FreeBSD's Rust SDK includes compiler metadata in target-libdir
        # (~679 MiB). Stream the complete runtime directory plus test artifacts;
        # keep the ordinary executable, build-output and per-file limits.
        native_custody=RetainedCargoNativeCustodyPolicy(
            executables=RetainedCargoOutputBudget(64 * 1024**2, 256 * 1024**2),
            runtime=RetainedCargoOutputBudget(256 * 1024**2, 1024**3),
            build_outputs=RetainedCargoOutputBudget(16 * 1024**2, 256 * 1024**2),
        ),
    )

    all_members = tuple(
        sorted(pkg_root_by_id[pid] for pid in meta_json["workspace_members"])
    )
    default_members = tuple(
        sorted(pkg_root_by_id[pid] for pid in meta_json["workspace_default_members"])
    )
    graph = CargoWorkspaceExpectation(
        packages=tuple(pkg_expectations),
        dependencies=tuple(dep_expectations),
        members=all_members,
        default_members=default_members,
        root_package=".",
        output_directory="cargo-output",
    )
    common_plan = RetainedCargoWorkspacePlan(
        workspace_root=implementation,
        graph=graph,
        manifests=tuple(manifest_deltas),
        cargo_identity=cargo_id,
        rustc_identity=rustc_id,
        target=host_triple,
        features=(),
        all_features=False,
        no_default_features=False,
        gates=(gate_cmd,),
    )
    plan = RetainedCargoWorkspacePlanV2(
        common=common_plan,
        graph=CargoWorkspaceExpectationV2(common=graph, registry_patches=()),
        scratch_roots=(
            RetainedCargoScratchRoot("cargo-output", "cargo-output"),
            RetainedCargoScratchRoot("pkgs", "member-packages"),
        ),
        input_custody=custody_policy,
    )

    # Enumerate every test target selected by `retained_cargo_test_targets(graph)`.
    case_map: dict[tuple[str, str], tuple[str, ...]] = {
        ("diamond-consumer", "diamond_consumer"): (
            "tests::consumer_shared_diamond_passes",
        ),
        ("beta", "beta"): ("tests::unit_beta_event",),
        ("beta", "litai_test"): ("integration_beta_event",),
        ("alpha", "alpha"): ("tests::unit_alpha_transform",),
        ("alpha", "litai_test"): ("integration_alpha_transform",),
        ("gamma", "gamma"): ("tests::unit_gamma_diamond",),
        ("gamma", "litai_test"): ("integration_gamma_shared_nominal_event",),
    }
    test_targets = tuple(
        sorted(
            (
                RetainedCargoTestTargetV2(
                    pkg.root,
                    tgt.name,
                    tuple(sorted(tgt.kinds)),
                    True,
                    RetainedCargoLibtestProtocol(
                        case_map.get((pkg.name, tgt.name), ()), ()
                    ),
                )
                for pkg, tgt in retained_cargo_test_targets(graph)
            ),
            key=lambda item: item.key,
        )
    )
    inventory = RetainedCargoTestInventoryV2(
        importer_project_id=importer_project_id,
        workspace_plan_identity=plan.identity,
        gate_policy_identity=policy.identity,
        targets=test_targets,
    )

    review_dir = root / "review"
    plan_bytes, plan_ref = _write_canonical(review_dir / "plan.json", plan.to_dict())
    policy_bytes, policy_ref = _write_canonical(
        review_dir / "policy.json", policy.to_dict()
    )
    inv_bytes, inv_ref = _write_canonical(
        review_dir / "tests.json", inventory.to_dict()
    )

    binding = AuthoredRetainedCargoBinding(
        importer_project_id=importer_project_id,
        source_store_id=store_id,
        provider_reference=reference,
        selected_run_identity=selected_run_identity,
        exports=exports,
        workspace_plan=plan_ref,
        gate_policy=policy_ref,
        test_inventory=inv_ref,
        destinations=tuple(destinations),
    )
    binding_bytes, binding_ref = _write_canonical(
        review_dir / "binding.json", binding.to_dict()
    )

    retirement = RetainedCargoSourceRetirement(
        importer_project_id=importer_project_id,
        binding_identity=binding.identity,
        retired_roots=("retired/old_diamond_crate",),
    )
    retirement_bytes, retirement_ref = _write_canonical(
        review_dir / "retirement.json", retirement.to_dict()
    )

    return {
        "binding": binding,
        "binding_bytes": binding_bytes,
        "binding_ref": binding_ref,
        "plan": plan,
        "plan_bytes": plan_bytes,
        "policy": policy,
        "policy_bytes": policy_bytes,
        "policy_ref": policy_ref,
        "inventory": inventory,
        "inv_bytes": inv_bytes,
        "inv_ref": inv_ref,
        "retirement": retirement,
        "retirement_bytes": retirement_bytes,
        "retirement_ref": retirement_ref,
        "store_id": store_id,
    }


def _model_free_path(host_path: str, base: Path) -> str:
    """Keep PATH order, projecting only directories that expose a coding CLI."""
    entries = []
    for index, entry in enumerate(host_path.split(os.pathsep)):
        if not entry:
            continue
        if not any(shutil.which(name, path=entry) for name in CODING_CLIS):
            entries.append(entry)
            continue
        filtered = base / f"bin{index}"
        filtered.mkdir()
        for tool in Path(entry).absolute().iterdir():
            # Exclude every Windows launcher suffix, not just the first PATHEXT hit.
            name = tool.stem if os.name == "nt" else tool.name
            if (
                name.casefold() in CODING_CLIS
                or not tool.is_file()
                or not os.access(tool, os.X_OK)
            ):
                continue
            link = filtered / tool.name
            try:
                link.symlink_to(tool)
            except OSError as symlink_error:
                if os.name != "nt":
                    raise
                # Preserve file identity even without Windows symlink privileges.
                try:
                    link.hardlink_to(tool)
                except OSError as hardlink_error:
                    hardlink_error.add_note(
                        f"Symlinking {tool} also failed: {symlink_error}. "
                        "Enable symlinks or use a temporary directory on the "
                        "same volume as the tools."
                    )
                    raise
        entries.append(str(filtered))
    path = os.pathsep.join(entries)
    # The legacy Makefile driver invokes `make` literally. Some FreeBSD
    # installations provide only `gmake`; expose it only inside this fixture.
    if os.name == "posix" and not shutil.which("make", path=path):
        gmake = shutil.which("gmake", path=path)
        if gmake:
            aliases = base / "make-bin"
            aliases.mkdir()
            (aliases / "make").symlink_to(Path(gmake).absolute())
            return os.pathsep.join((str(aliases), path))
    return path


class ModelFreePathTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "posix", "POSIX make alias")
    def test_gmake_only_host_supports_legacy_makefile(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            tools = base / "tools"
            tools.mkdir()
            gmake = tools / "gmake"
            gmake.touch(mode=0o755)
            path = _model_free_path(str(tools), base)
            make = shutil.which("make", path=path)
            if make is None:
                self.fail("Missing fixture-local make alias for gmake")
            self.assertTrue(gmake.samefile(make))

    def test_coding_cli_does_not_hide_colocated_tools(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            shared, fallback = base / "shared", base / "fallback"
            shared.mkdir()
            fallback.mkdir()
            tools = ("cargo", "rustc", "git", "make")
            suffix = ".cmd" if os.name == "nt" else ""
            for name in (*tools, CODING_CLIS[0]):
                executable = shared / (name + suffix)
                executable.touch(mode=0o755)
            if os.name == "nt":
                (shared / (CODING_CLIS[0].upper() + ".EXE")).touch()
            (fallback / ("cargo" + suffix)).touch(mode=0o755)
            host_path = os.pathsep.join((str(shared), str(fallback)))
            self.assertIsNotNone(shutil.which(CODING_CLIS[0], path=host_path))
            path = _model_free_path(host_path, base)
            self.assertIsNone(shutil.which(CODING_CLIS[0], path=path))
            for name in tools:
                found = shutil.which(name, path=path)
                if found is None:
                    self.fail(f"Missing colocated tool: {name}")
                self.assertTrue((shared / (name + suffix)).samefile(found))


class AuthoredDiamondQualificationE2ETests(unittest.TestCase):
    def setUp(self) -> None:
        if shutil.which("cargo") is None or shutil.which("rustc") is None:
            self.skipTest("Cargo/rustc unavailable")
        # Use direct non-shim cargo/rustc dir on PATH (scrubbed HOME/RUSTUP_HOME)
        # before toolchain closure projection observes host binaries on macOS.
        host_path = os.environ.get("PATH", "")
        rust_bin_dir: str | None = None
        if shutil.which("rustup") is not None:
            probe = subprocess.run(
                ["rustup", "which", "cargo"],
                capture_output=True,
                text=True,
                check=False,
            )
            if probe.returncode == 0 and probe.stdout.strip():
                candidate = Path(probe.stdout.strip()).resolve().parent
                cargo_name = "cargo.exe" if os.name == "nt" else "cargo"
                rustc_name = "rustc.exe" if os.name == "nt" else "rustc"
                if (candidate / cargo_name).is_file() and (
                    candidate / rustc_name
                ).is_file():
                    rust_bin_dir = str(candidate)
        host_path = (
            f"{rust_bin_dir}{os.pathsep}{host_path}" if rust_bin_dir else host_path
        )
        short_temp_dir = (
            os.environ.get("RUNNER_TEMP") or None if os.name == "nt" else None
        )
        tmp = tempfile.TemporaryDirectory(
            prefix="ad-" if os.name == "nt" else "litai-authored-diamond-",
            dir=short_temp_dir,
        )
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        # Project once, before toolchain identity captures invocation paths.
        tool_path = _model_free_path(host_path, self.base)
        for name in CODING_CLIS:
            self.assertIsNone(shutil.which(name, path=tool_path), name)
        for name in ("cargo", "rustc", "git", "make"):
            self.assertIsNotNone(shutil.which(name, path=tool_path), name)
        self.distribution = _test_distribution()
        self.provider_root = self.base / ("p" if os.name == "nt" else "provider")
        self.provider_root.mkdir()
        self.gamma_root, self.flavors = _author_diamond_provider_project(
            self.provider_root,
            target_name="host",
            distribution=self.distribution,
            environment={**os.environ, "PATH": tool_path},
        )

        def resolver(driver):
            return resolve_standard_project_lifecycle_driver(
                driver, distribution_observer=lambda: self.distribution
            )

        for target in (
            "literate_ai.adapters.authored_qualification_planning."
            "resolve_standard_project_lifecycle_driver",
            "literate_ai.adapters.authored_qualification_receiving."
            "resolve_standard_project_lifecycle_driver",
        ):
            patcher = patch(target, side_effect=resolver)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.cli_dir = self.base / ("c" if os.name == "nt" else "coding-cli")
        self.cli = AuthoredCodingCLI(self.cli_dir)
        self.cli.set_components(_diamond_component_files())
        self.cargo_home = self.base / ("h" if os.name == "nt" else "cargo-home")
        self.cargo_home.mkdir()
        self.scratch_parent = self.base / ("s" if os.name == "nt" else "scratch")
        self.scratch_parent.mkdir()
        self.model_free_env = {
            **os.environ,
            "PATH": tool_path,
            "CARGO_HOME": str(self.cargo_home),
            "CARGO_NET_OFFLINE": "true",
        }
        self.model_free_env.pop("CODING_CLI", None)
        self.producer_env = {
            **self.model_free_env,
            "PATH": f"{self.cli_dir}{os.pathsep}{tool_path}",
            "CODING_CLI": "claude",
        }

    def _provider_flavor_args(self) -> list[str]:
        args = []
        for f in self.flavors:
            args.extend(["--flavor", f])
        return args

    def _retained_flavor_args(self) -> list[str]:
        args = []
        for f in self.flavors:
            args.extend(["--provider-flavor", f])
        return args

    def test_genuine_diamond_plan_apply_replay_retained_cargo_and_refusals(
        self,
    ) -> None:
        # 1. Public `litai project qualify plan` is read-only.
        plan_argv = [
            "project",
            "qualify",
            "plan",
            "litai/components/gamma",
            "--project",
            str(self.provider_root),
            "--target",
            "host",
            *self._provider_flavor_args(),
        ]
        code, plan_res = _invoke_cli(plan_argv, env=self.producer_env)
        self.assertEqual(code, 0, plan_res)
        plan_identity = plan_res["plan_identity"]
        self.assertFalse((self.provider_root / "litai/qualification").exists())
        self.assertEqual(self.cli.executions, 0)

        # 2. Apply refuses without --allow-host-execution or wrong plan ack.
        bad_ack = canonical_identity({"wrong": "plan"}).uri
        code_bad_ack, _ = _invoke_cli(
            [
                "project",
                "qualify",
                "apply",
                "litai/components/gamma",
                "--project",
                str(self.provider_root),
                "--target",
                "host",
                *self._provider_flavor_args(),
                "--acknowledge-plan",
                bad_ack,
                "--allow-host-execution",
                "--scratch-parent",
                str(self.scratch_parent),
            ],
            env=self.producer_env,
        )
        self.assertNotEqual(code_bad_ack, 0)
        code_no_exec, _ = _invoke_cli(
            [
                "project",
                "qualify",
                "apply",
                "litai/components/gamma",
                "--project",
                str(self.provider_root),
                "--target",
                "host",
                *self._provider_flavor_args(),
                "--acknowledge-plan",
                plan_identity,
                "--scratch-parent",
                str(self.scratch_parent),
            ],
            env=self.producer_env,
        )
        self.assertNotEqual(code_no_exec, 0)
        self.assertEqual(self.cli.executions, 0)

        # 3. Genuine `litai project qualify apply`: 2 clean runs (3 nodes x 2 = 6).
        code, apply_res = _invoke_cli(
            [
                "project",
                "qualify",
                "apply",
                "litai/components/gamma",
                "--project",
                str(self.provider_root),
                "--target",
                "host",
                *self._provider_flavor_args(),
                "--acknowledge-plan",
                plan_identity,
                "--allow-host-execution",
                "--scratch-parent",
                str(self.scratch_parent),
            ],
            env=self.producer_env,
        )
        self.assertEqual(code, 0, apply_res)
        self.assertTrue(apply_res["qualified"])
        self.assertEqual(apply_res["origin"], "authored")
        self.assertEqual(
            self.cli.executions,
            6,
            f"expected 6 node generations, got {self.cli.calls()}",
        )
        reference = AuthoredQualificationReference.from_dict(apply_res["reference"])
        attempt_dir = self.provider_root / apply_res["archive_store_path"]
        self.assertTrue((attempt_dir / "reference.json").is_file())
        self.assertTrue((attempt_dir / "retirement.json").is_file())
        retirement_doc = json.loads(
            (attempt_dir / "retirement.json").read_text(encoding="utf-8")
        )
        self.assertFalse(Path(retirement_doc["scratch_root"]).exists())

        # 4. Relocate closed archive and run model-free replay (no coding CLI).
        archive_src = (
            attempt_dir
            / "blobs/sha256"
            / reference.archive.digest[:2]
            / reference.archive.digest
        )
        relocated_dir = self.base / "relocated-archive"
        relocated_dir.mkdir()
        relocated_archive = relocated_dir / "diamond-qualified.zip"
        archive_bytes = archive_src.read_bytes()
        relocated_archive.write_bytes(archive_bytes)

        provider_project = discover_project(self.provider_root)
        assert provider_project is not None
        provider_selection = GenerationPreparationRequest(
            component_root=self.gamma_root,
            target_name="host",
            flavor_selectors=tuple(self.flavors),
            flavor_roots=provider_project.roots("flavor"),
        )
        with patch.dict(os.environ, self.model_free_env, clear=True):
            receiving, reopened, _ = reopen_authored_qualification_archive(
                self.provider_root,
                provider_selection,
                provider_id="claude",
                reference=reference,
                archive_bytes=archive_bytes,
            )
            self.assertEqual(len(reopened.membership.result.runs), 2)
            self.assertEqual(
                reopened.membership.result.identity, reference.qualification_identity
            )
            self.assertEqual(receiving.plan.identity, reference.plan_identity)
        self.assertEqual(self.cli.executions, 6)

        # 5. Real retained Cargo consumer: check -> materialize -> check -> admit.
        consumer_check = self.base / "consumer-check"
        consumer_check.mkdir()
        meta = _create_retained_cargo_consumer(
            consumer_check,
            reference=reference,
            archive_bytes=archive_bytes,
            cargo_home=self.cargo_home,
            env=self.model_free_env,
        )

        def retained_argv(
            operation: str,
            project_dir: Path,
            archive_file: Path,
            consumer_meta: dict[str, object] = meta,
        ) -> list[str]:
            argv = [
                "project",
                "retained-cargo",
                operation,
                "--project",
                str(project_dir),
                "--binding",
                "review/binding.json",
                "--plan",
                "review/plan.json",
                "--gates",
                "review/policy.json",
                "--tests",
                "review/tests.json",
                "--reviewed-binding",
                consumer_meta["binding_ref"].identity,
                "--binding-size",
                str(consumer_meta["binding_ref"].size),
                "--reviewed-gates",
                consumer_meta["policy_ref"].identity,
                "--gate-size",
                str(consumer_meta["policy_ref"].size),
                "--reviewed-tests",
                consumer_meta["inv_ref"].identity,
                "--tests-size",
                str(consumer_meta["inv_ref"].size),
                "--provider-project",
                str(self.provider_root),
                "--provider-component",
                "litai/components/gamma",
                "--provider-profile",
                "litai/qualification.json",
                "--provider-id",
                "claude",
                *self._retained_flavor_args(),
                "--store-id",
                consumer_meta["store_id"],
                "--archive",
                str(archive_file),
                "--offline",
            ]
            if operation == "admit":
                argv.extend(
                    [
                        "--retirement",
                        "review/retirement.json",
                        "--reviewed-retirement",
                        consumer_meta["retirement_ref"].identity,
                        "--retirement-size",
                        str(consumer_meta["retirement_ref"].size),
                        "--allow-host-execution",
                        "--acknowledge-source-retirement",
                        "--timeout-seconds",
                        "1800",
                    ]
                )
            return argv

        # 5a. check before materialize -> 0 present, 3 missing (model-free!).
        code, res = _invoke_cli(
            retained_argv("check", consumer_check, relocated_archive),
            env=self.model_free_env,
        )
        self.assertEqual(code, 0, res)
        self.assertEqual(res["origin"], "authored")
        self.assertEqual(res["verified_present_packages"], 0)
        self.assertEqual(res["missing_packages"], 3)
        self.assertFalse(res["importer_admission"])

        # 5b. materialize -> publishes all 3 shared-sibling diamond crates exclusively.
        code, res = _invoke_cli(
            retained_argv("materialize", consumer_check, relocated_archive),
            env=self.model_free_env,
        )
        self.assertEqual(code, 0, res)
        self.assertEqual(res["origin"], "authored")
        self.assertEqual(res["verified_present_packages"], 3)
        self.assertEqual(res["missing_packages"], 0)
        self.assertFalse(res["importer_admission"])

        # 5c. check after materialize -> 3 verified present, 0 missing.
        code, res = _invoke_cli(
            retained_argv("check", consumer_check, relocated_archive),
            env=self.model_free_env,
        )
        self.assertEqual(code, 0, res)
        self.assertEqual(res["verified_present_packages"], 3)
        self.assertEqual(res["missing_packages"], 0)

        # 5d. admit on a clean consumer: metadata, patches, gates, libtest, retirement.
        consumer_admit = self.base / "consumer-admit"
        consumer_admit.mkdir()
        admit_meta = _create_retained_cargo_consumer(
            consumer_admit,
            reference=reference,
            archive_bytes=archive_bytes,
            cargo_home=self.cargo_home,
            env=self.model_free_env,
        )

        # Refuse admit without --allow-host-execution or retirement ack.
        for drop_flag in ("--allow-host-execution", "--acknowledge-source-retirement"):
            bad_argv = [
                a
                for a in retained_argv(
                    "admit", consumer_admit, relocated_archive, admit_meta
                )
                if a != drop_flag
            ]
            bad_code, _ = _invoke_cli(bad_argv, env=self.model_free_env)
            self.assertNotEqual(bad_code, 0)

        # Refuse admit if the retired legacy source root still exists!
        legacy_root = consumer_admit / "retired/old_diamond_crate"
        legacy_root.mkdir(parents=True)
        (legacy_root / "lib.rs").write_text("// still here\n", encoding="utf-8")
        bad_code, _ = _invoke_cli(
            retained_argv("admit", consumer_admit, relocated_archive, admit_meta),
            env=self.model_free_env,
        )
        self.assertNotEqual(bad_code, 0)
        shutil.rmtree(consumer_admit / "retired")
        # Reset consumer_admit cleanly (scratch was reserved before refusal).
        shutil.rmtree(consumer_admit)
        consumer_admit.mkdir()
        admit_meta = _create_retained_cargo_consumer(
            consumer_admit,
            reference=reference,
            archive_bytes=archive_bytes,
            cargo_home=self.cargo_home,
            env=self.model_free_env,
        )

        code, admit_res = _invoke_cli(
            retained_argv("admit", consumer_admit, relocated_archive, admit_meta),
            env=self.model_free_env,
        )
        self.assertEqual(code, 0, admit_res)
        self.assertEqual(admit_res["origin"], "authored")
        self.assertTrue(admit_res["consumer_gates_executed"])
        self.assertTrue(admit_res["importer_admission"])
        self.assertTrue(admit_res["source_retirement"])
        receipt = AuthoredRetainedCargoAdmissionReceipt.from_dict(
            admit_res["admission_receipt"]
        )
        receipt.require_declarations(
            admit_meta["binding"],
            admit_meta["plan"],
            admit_meta["policy"],
            admit_meta["inventory"],
        )
        self.assertGreaterEqual(receipt.coverage_counts["passed_cases"], 7)
        self.assertEqual(self.cli.executions, 6)

        # 6. Negative refusals: tampered/missing archive, stale inputs, origin.
        # 6a. Substituted/tampered archive bytes refused.
        tampered_archive = relocated_dir / "tampered.zip"
        tampered_archive.write_bytes(
            archive_bytes[:-1] + bytes([archive_bytes[-1] ^ 0xFF])
        )
        code_bad, _ = _invoke_cli(
            retained_argv("check", consumer_check, tampered_archive),
            env=self.model_free_env,
        )
        self.assertNotEqual(code_bad, 0)

        # 6b. Missing archive refused.
        code_missing, _ = _invoke_cli(
            retained_argv("check", consumer_check, relocated_dir / "absent.zip"),
            env=self.model_free_env,
        )
        self.assertNotEqual(code_missing, 0)

        # 6c. Changed private oracle refused.
        alpha_oracle = (
            self.provider_root / "litai/verification/acceptance/diamond/alpha.json"
        )
        original_oracle = alpha_oracle.read_bytes()
        try:
            alpha_oracle.write_bytes(original_oracle.replace(b"42", b"99"))
            code_oracle, _ = _invoke_cli(
                retained_argv("check", consumer_check, relocated_archive),
                env=self.model_free_env,
            )
            self.assertNotEqual(code_oracle, 0)
        finally:
            alpha_oracle.write_bytes(original_oracle)

        # 6d. Stale provider authority (spec drift on beta) refused.
        beta_spec = self.provider_root / "litai/components/beta/specs/spec.md"
        original_spec = beta_spec.read_bytes()
        try:
            beta_spec.write_bytes(original_spec + b"\nDrift after qualification.\n")
            code_stale, _ = _invoke_cli(
                retained_argv("check", consumer_check, relocated_archive),
                env=self.model_free_env,
            )
            self.assertNotEqual(code_stale, 0)
        finally:
            beta_spec.write_bytes(original_spec)

        # 6e. Source-authority projection on `beta` refuses authored plan & receiving.
        authority_store = FileAuthorityProjectionStore(self.provider_root)
        authority_store.append(
            ComponentAuthorityLifecycle.inventory(
                component_coordinate="component://diamond/beta",
                source_snapshot_identity=canonical_identity({"source": "legacy-beta"}),
                provenance_reference_identity=canonical_identity(
                    {"prov": "legacy-beta"}
                ),
                evidence_identities=(canonical_identity({"ev": "legacy-beta"}),),
            )
        )
        code_origin_plan, _ = _invoke_cli(plan_argv, env=self.producer_env)
        self.assertNotEqual(code_origin_plan, 0)
        code_origin_check, _ = _invoke_cli(
            retained_argv("check", consumer_check, relocated_archive),
            env=self.model_free_env,
        )
        self.assertNotEqual(code_origin_check, 0)

    def test_failed_provider_execution_refuses_and_publishes_no_reference(self) -> None:
        # Inject wrong math in `alpha` (multiplies by 3) -> independent oracle fails.
        self.cli.set_components(_diamond_component_files(alpha_broken=True))
        plan_argv = [
            "project",
            "qualify",
            "plan",
            "litai/components/gamma",
            "--project",
            str(self.provider_root),
            "--target",
            "host",
            *self._provider_flavor_args(),
        ]
        code, plan_res = _invoke_cli(plan_argv, env=self.producer_env)
        self.assertEqual(code, 0, plan_res)
        code_apply, _ = _invoke_cli(
            [
                "project",
                "qualify",
                "apply",
                "litai/components/gamma",
                "--project",
                str(self.provider_root),
                "--target",
                "host",
                *self._provider_flavor_args(),
                "--acknowledge-plan",
                plan_res["plan_identity"],
                "--allow-host-execution",
                "--scratch-parent",
                str(self.scratch_parent),
            ],
            env=self.producer_env,
        )
        self.assertNotEqual(code_apply, 0)
        # No reference.json published anywhere under litai/qualification!
        qual_dir = self.provider_root / "litai/qualification"
        published_refs = (
            list(qual_dir.rglob("reference.json")) if qual_dir.exists() else []
        )
        self.assertEqual(published_refs, [])
        # Diagnostic scratch is preserved for inspection!
        self.assertTrue(any(self.scratch_parent.iterdir()))


if __name__ == "__main__":
    unittest.main()
