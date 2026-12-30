"""Unit and contract tests for ADR 0073 sealed Node SDK composition."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from literate_ai.adapters.directory_artifacts import DirectoryExportFile
from literate_ai.adapters.flavor_add import FlavorAddError, add_flavor_to_project
from literate_ai.adapters.flavor_markdown import parse_flavor_markdown
from literate_ai.adapters.node_sdk_composition import (
    NodeSdkCompositionError,
    verify_provider_declaration_closure,
    verify_sdk_declaration_closure,
)
from literate_ai.adapters.node_sdk_tools import node_sdk_tool_environment
from literate_ai.adapters.project_initialization import (
    FLAVOR_SELECTOR_CANONICAL_NAMES,
)
from literate_ai.contracts import (
    BlobRef,
    ContentIdentity,
    ContractValidationError,
    NodeSdkCompositionPlan,
    NodeSdkCompositionResult,
    NodeSdkDistributionEntry,
    NodeSdkProviderBinding,
    NodeSdkProviderModule,
    NodeSdkProviderSurface,
    NodeSdkPublicExport,
    StandardNodeSdkCommandProfile,
    canonical_identity,
    parse_standard_command_profile,
)
from literate_ai.contracts.executable_components.commands import (
    LibraryCapabilityImport,
    LibraryConsumerBinding,
    LibraryImportSurface,
)
from literate_ai.projects import ProjectConfigurationStore
from tests.support.fixtures_test_project_agent_development_workflow import (
    _definition,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def _id(seed: str) -> ContentIdentity:
    return canonical_identity({"seed": seed})


def _blob(payload: bytes, media_type: str = "application/octet-stream") -> BlobRef:
    return BlobRef(
        hashlib.sha256(payload).hexdigest(), len(payload), media_type=media_type
    )


def _sample_surface(package_name: str = "counter_lib") -> NodeSdkProviderSurface:
    iface = _id(f"iface:{package_name}")
    cap = LibraryCapabilityImport(
        capability="counter.core",
        interface_identity=iface,
        module=package_name,
        symbols=("CounterError", "increment"),
    )
    import_surface = LibraryImportSurface(
        language="javascript",
        package=package_name,
        capabilities=(cap,),
    )
    return NodeSdkProviderSurface(
        import_surface=import_surface,
        module_format="commonjs",
        modules=(
            NodeSdkProviderModule(
                capability="counter.core",
                interface_identity=iface,
                module=package_name,
                runtime_file="index.js",
                declaration_file="index.d.ts",
                symbols=("CounterError", "increment"),
            ),
        ),
    )


def _sample_binding(
    *,
    consumer_rev: ContentIdentity,
    target_id: ContentIdentity,
    package_name: str = "counter_lib",
) -> NodeSdkProviderBinding:
    surface = _sample_surface(package_name)
    cap = surface.import_surface.capabilities[0]
    prov_rev = _id(f"rev:{package_name}")
    art_id = _id(f"art:{package_name}")
    binding = LibraryConsumerBinding(
        consumer_component_revision=consumer_rev,
        provider_component_revision=prov_rev,
        capability=cap.capability,
        interface_identity=cap.interface_identity,
        artifact_identity=art_id,
        import_surface_identity=surface.import_surface.identity,
        target_identity=target_id,
        dependency_artifact_identities=(),
    )
    return NodeSdkProviderBinding(
        package_name=package_name,
        provider_component_revision=prov_rev,
        artifact_identity=art_id,
        artifact_blob=_blob(f"payload:{package_name}".encode()),
        target_identity=target_id,
        import_surface_identity=surface.import_surface.identity,
        provider_surface_identity=surface.identity,
        bindings=(binding,),
        private_provider_dir=f"_litai_providers/{package_name}",
        module_paths=((package_name, "index.js", "index.d.ts"),),
        declaration_closure=(
            ("index.d.ts", _blob(b"export declare const x: number;\n")),
        ),
    )


class NodeSdkCompositionContractTests(unittest.TestCase):
    def test_node_sdk_provider_surface_round_trip_and_validation(self) -> None:
        surface = _sample_surface()
        round_tripped = NodeSdkProviderSurface.from_dict(surface.to_dict())
        self.assertEqual(round_tripped, surface)
        self.assertEqual(round_tripped.identity, surface.identity)

        with self.assertRaises(ContractValidationError):
            NodeSdkProviderSurface(
                import_surface=surface.import_surface,
                module_format="esm",
                modules=surface.modules,
            )

        iface = _id("iface")
        with self.assertRaises(ContractValidationError):
            NodeSdkProviderModule(
                capability="counter.core",
                interface_identity=iface,
                module="counter_lib",
                runtime_file="index.mjs",
                declaration_file="index.d.ts",
                symbols=("increment",),
            )

        with self.assertRaises(ContractValidationError):
            NodeSdkProviderModule(
                capability="counter.core",
                interface_identity=iface,
                module="counter_lib",
                runtime_file="index.js",
                declaration_file="index.ts",
                symbols=("increment",),
            )

        # Mismatched .cjs + .d.ts (must pair .cjs with .d.cts)
        with self.assertRaises(ContractValidationError):
            NodeSdkProviderSurface(
                import_surface=surface.import_surface,
                module_format="commonjs",
                modules=(
                    NodeSdkProviderModule(
                        capability="counter.core",
                        interface_identity=surface.import_surface.capabilities[
                            0
                        ].interface_identity,
                        module="counter_lib",
                        runtime_file="index.cjs",
                        declaration_file="index.d.ts",
                        symbols=("CounterError", "increment"),
                    ),
                ),
            )

    def test_node_sdk_public_export_projection_and_validation(self) -> None:
        root_export = NodeSdkPublicExport.from_source_entry(".", "source/index.ts")
        self.assertEqual(root_export.cjs_js, "dist/cjs/index.js")
        self.assertEqual(root_export.cjs_types, "dist/cjs/index.d.ts")
        self.assertEqual(root_export.esm_js, "dist/esm/index.js")
        self.assertEqual(root_export.esm_types, "dist/esm/index.d.ts")
        self.assertEqual(
            root_export.to_package_export_entry(),
            {
                "import": {
                    "types": "./dist/esm/index.d.ts",
                    "default": "./dist/esm/index.js",
                },
                "require": {
                    "types": "./dist/cjs/index.d.ts",
                    "default": "./dist/cjs/index.js",
                },
            },
        )
        self.assertEqual(
            NodeSdkPublicExport.from_dict(root_export.to_dict()), root_export
        )

        sub_export = NodeSdkPublicExport.from_source_entry(
            "./sub", "source/nested/sub.ts"
        )
        self.assertEqual(sub_export.cjs_js, "dist/cjs/nested/sub.js")
        self.assertEqual(sub_export.esm_types, "dist/esm/nested/sub.d.ts")

        with self.assertRaises(ContractValidationError):
            NodeSdkPublicExport.from_source_entry("sub", "source/sub.ts")

        with self.assertRaises(ContractValidationError):
            NodeSdkPublicExport.from_source_entry("./sub", "../escape.ts")

        with self.assertRaises(ContractValidationError):
            NodeSdkPublicExport(
                subpath=".",
                source_entry="source/index.ts",
                cjs_js="dist/cjs/index.js",
                cjs_types="dist/esm/index.d.ts",
                esm_js="dist/esm/index.js",
                esm_types="dist/esm/index.d.ts",
            )

    def test_node_sdk_composition_plan_and_result_round_trips(self) -> None:
        consumer_rev = _id("consumer-rev")
        target_id = _id("target-linux")
        binding = _sample_binding(consumer_rev=consumer_rev, target_id=target_id)
        plan = NodeSdkCompositionPlan(
            consumer_component_revision=consumer_rev,
            consumer_source_tree_identity=_id("source-tree"),
            target_identity=target_id,
            package_name="@acme/counter-sdk",
            package_version="1.2.3",
            description="Counter SDK",
            license="MIT",
            node_toolchain_identity=_id("node-22"),
            typescript_toolchain_identity=_id("tsc-5.8"),
            npm_toolchain_identity=_id("npm-10"),
            node_builtin_modules=("fs", "path"),
            exports=(
                NodeSdkPublicExport.from_source_entry(".", "source/index.ts"),
                NodeSdkPublicExport.from_source_entry("./sub", "source/sub.ts"),
            ),
            providers=(binding,),
            license_files=("LICENSE",),
        )
        self.assertEqual(NodeSdkCompositionPlan.from_dict(plan.to_dict()), plan)

        # Reject missing root "." export
        with self.assertRaises(ContractValidationError):
            NodeSdkCompositionPlan(
                consumer_component_revision=consumer_rev,
                consumer_source_tree_identity=_id("source-tree"),
                target_identity=target_id,
                package_name="@acme/counter-sdk",
                package_version="1.2.3",
                description="Counter SDK",
                license="MIT",
                node_toolchain_identity=_id("node-22"),
                typescript_toolchain_identity=_id("tsc-5.8"),
                npm_toolchain_identity=_id("npm-10"),
                node_builtin_modules=("fs", "path"),
                exports=(
                    NodeSdkPublicExport.from_source_entry("./sub", "source/sub.ts"),
                ),
                providers=(binding,),
            )

        # Reject case-insensitive duplicate provider names
        with self.assertRaises(ContractValidationError):
            NodeSdkCompositionPlan(
                consumer_component_revision=consumer_rev,
                consumer_source_tree_identity=_id("source-tree"),
                target_identity=target_id,
                package_name="@acme/counter-sdk",
                package_version="1.2.3",
                description="Counter SDK",
                license="MIT",
                node_toolchain_identity=_id("node-22"),
                typescript_toolchain_identity=_id("tsc-5.8"),
                npm_toolchain_identity=_id("npm-10"),
                node_builtin_modules=("fs", "path"),
                exports=plan.exports,
                providers=(
                    _sample_binding(
                        consumer_rev=consumer_rev,
                        target_id=target_id,
                        package_name="Counter_Lib",
                    ),
                    _sample_binding(
                        consumer_rev=consumer_rev,
                        target_id=target_id,
                        package_name="counter_lib",
                    ),
                ),
            )

        # Reject provider colliding with SDK name
        with self.assertRaises(ContractValidationError):
            NodeSdkCompositionPlan(
                consumer_component_revision=consumer_rev,
                consumer_source_tree_identity=_id("source-tree"),
                target_identity=target_id,
                package_name="counter_lib",
                package_version="1.2.3",
                description="Counter SDK",
                license="MIT",
                node_toolchain_identity=_id("node-22"),
                typescript_toolchain_identity=_id("tsc-5.8"),
                npm_toolchain_identity=_id("npm-10"),
                node_builtin_modules=("fs", "path"),
                exports=plan.exports,
                providers=(binding,),
            )

        # Reject provider colliding with Node builtin
        with self.assertRaises(ContractValidationError):
            NodeSdkCompositionPlan(
                consumer_component_revision=consumer_rev,
                consumer_source_tree_identity=_id("source-tree"),
                target_identity=target_id,
                package_name="@acme/counter-sdk",
                package_version="1.2.3",
                description="Counter SDK",
                license="MIT",
                node_toolchain_identity=_id("node-22"),
                typescript_toolchain_identity=_id("tsc-5.8"),
                npm_toolchain_identity=_id("npm-10"),
                node_builtin_modules=("fs", "path"),
                exports=plan.exports,
                providers=(
                    _sample_binding(
                        consumer_rev=consumer_rev,
                        target_id=target_id,
                        package_name="fs",
                    ),
                ),
            )

        # Reject provider colliding with registry @types/<provider>
        with self.assertRaises(ContractValidationError):
            NodeSdkCompositionPlan(
                consumer_component_revision=consumer_rev,
                consumer_source_tree_identity=_id("source-tree"),
                target_identity=target_id,
                package_name="@acme/counter-sdk",
                package_version="1.2.3",
                description="Counter SDK",
                license="MIT",
                node_toolchain_identity=_id("node-22"),
                typescript_toolchain_identity=_id("tsc-5.8"),
                npm_toolchain_identity=_id("npm-10"),
                node_builtin_modules=("fs", "path"),
                exports=plan.exports,
                providers=(binding,),
                registry_authority_identity=_id("reg-auth"),
                registry_package_names=("@types/counter_lib",),
            )

        result = NodeSdkCompositionResult(
            plan_identity=plan.identity,
            tarball_filename="acme-counter-sdk-1.2.3.tgz",
            tarball_blob=_blob(b"tgz", "application/gzip"),
            distribution_entries=(
                NodeSdkDistributionEntry(
                    path="package.json",
                    blob=_blob(b"{}", "application/json"),
                    mode=0o644,
                    role="manifest",
                ),
            ),
            package_json_blob=_blob(b"{}", "application/json"),
            source_bom_identity=_id("source-bom"),
            resolved_bom_identity=_id("resolved-bom"),
            cjs_compile_observation=_id("cjs-obs"),
            esm_compile_observation=_id("esm-obs"),
            pack_observation=_id("pack-obs"),
            cache_hit=False,
        )
        self.assertEqual(NodeSdkCompositionResult.from_dict(result.to_dict()), result)

    def test_standard_node_sdk_command_profile_round_trip(self) -> None:
        profile = StandardNodeSdkCommandProfile(
            target="node-sdk",
            toolchain="npm",
            compiler_toolchain="typescript",
            manifest="source/package.json",
            exports_manifest="source/sdk-exports.json",
        )
        parsed = parse_standard_command_profile(profile.to_dict())
        self.assertEqual(parsed, profile)
        self.assertEqual(parsed.identity, profile.identity)

        with self.assertRaises(ContractValidationError):
            StandardNodeSdkCommandProfile(
                target="npm",
                toolchain="npm",
                compiler_toolchain="typescript",
                manifest="source/package.json",
                exports_manifest="source/sdk-exports.json",
            )

    def test_declaration_closure_verification_unit_cases(self) -> None:
        good_files = (
            DirectoryExportFile(
                path="index.d.ts",
                content=(
                    b'import type { Helper } from "./types.js";\n'
                    b"export declare function run(): Helper;\n"
                ),
                mode=0o644,
            ),
            DirectoryExportFile(
                path="types.d.ts",
                content=b"export interface Helper { value: number; }\n",
                mode=0o644,
            ),
        )
        closed = verify_provider_declaration_closure(
            "counter_lib", good_files, ("index.d.ts",)
        )
        self.assertEqual([path for path, _blob in closed], ["index.d.ts", "types.d.ts"])

        # Escaping relative import
        escaping = (
            DirectoryExportFile(
                path="index.d.ts",
                content=(
                    b'import type { X } from "../outside.js";\n'
                    b"export declare const x: X;\n"
                ),
                mode=0o644,
            ),
        )
        with self.assertRaises(NodeSdkCompositionError) as exc_info:
            verify_provider_declaration_closure(
                "counter_lib", escaping, ("index.d.ts",)
            )
        self.assertEqual(
            exc_info.exception.code, "node_sdk.provider_declaration_escape"
        )

        # Ambient triple-slash reference
        ambient = (
            DirectoryExportFile(
                path="index.d.ts",
                content=(
                    b'/// <reference types="node" />\nexport declare const x: number;\n'
                ),
                mode=0o644,
            ),
        )
        with self.assertRaises(NodeSdkCompositionError) as exc_info:
            verify_provider_declaration_closure("counter_lib", ambient, ("index.d.ts",))
        self.assertEqual(
            exc_info.exception.code, "node_sdk.provider_ambient_type_reference"
        )

        # Bare external package import inside provider declaration
        external = (
            DirectoryExportFile(
                path="index.d.ts",
                content=(
                    b'import type { Left } from "left-pad";\n'
                    b"export declare const x: Left;\n"
                ),
                mode=0o644,
            ),
        )
        with self.assertRaises(NodeSdkCompositionError) as exc_info:
            verify_provider_declaration_closure(
                "counter_lib", external, ("index.d.ts",)
            )
        self.assertEqual(
            exc_info.exception.code, "node_sdk.provider_declaration_undeclared_import"
        )

        # SDK declaration closure rejects sealed bare specifier
        sdk_files = {
            "dist/cjs/index.d.ts": (
                b'import { Foo } from "counter_lib";\nexport type Bar = Foo;\n'
            ),
        }
        with self.assertRaises(NodeSdkCompositionError) as exc_info:
            verify_sdk_declaration_closure(
                sdk_files,
                entry_declarations=("dist/cjs/index.d.ts",),
                allowed_provider_declarations=frozenset(),
                allowed_registry_packages=frozenset(),
                sealed_provider_names=frozenset({"counter_lib"}),
            )
        self.assertEqual(
            exc_info.exception.code, "node_sdk.sdk_provider_bare_type_forbidden"
        )

    def test_node_sdk_tool_environment_strips_ambient_resolution_vars(self) -> None:
        cleaned = node_sdk_tool_environment(
            {
                "PATH": "/usr/bin",
                "HOME": "/tmp/home",
                "NODE_PATH": "/evil/node_modules",
                "NODE_OPTIONS": "--require /evil/hook.js",
                "NPM_CONFIG_REGISTRY": "https://evil.example",
                "npm_config_prefix": "/evil/prefix",
                "LITAI_PROVIDER_ROOT": "/evil/provider",
            }
        )
        self.assertEqual(cleaned["PATH"], "/usr/bin")
        self.assertEqual(cleaned["NODE_DISABLE_COMPILE_CACHE"], "1")
        for key in cleaned:
            upper = key.upper()
            if upper == "NODE_DISABLE_COMPILE_CACHE":
                continue
            self.assertFalse(upper.startswith(("NODE_", "NPM_", "LITAI_PROVIDER_")))

    def test_package_node_sdk_flavor_and_skill_catalog_template_parity(self) -> None:
        tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        template_root = REPO_ROOT / "src" / "literate_ai" / "project_template"
        synced_paths = (
            "flavors/package-node-sdk/flavor.md",
            "flavors/package-node-sdk/toolchain.json",
            "flavors/package-node-sdk/typescript-toolchain.json",
            "flavors/package-node-sdk/standard-command-profile.json",
            "flavors/package-node-sdk/host-toolchain.cdx.json",
            "flavors/package-node-sdk/openspec/spec.md",
            "flavors/lang-typescript/flavor.md",
            "flavors/lang-typescript/openspec/spec.md",
            "skills/specification-to-source/typescript-portable-application/SKILL.md",
        )
        for rel in synced_paths:
            catalog_bytes = (REPO_ROOT / rel).read_bytes()
            template_bytes = (template_root / rel).read_bytes()
            self.assertEqual(
                catalog_bytes, template_bytes, f"catalog/template mismatch for {rel}"
            )

        parsed_flavor = parse_flavor_markdown(
            (REPO_ROOT / "flavors/package-node-sdk/flavor.md").read_bytes(),
            source="flavors/package-node-sdk/flavor.md",
        )
        self.assertEqual(parsed_flavor.name, "package-node-sdk")
        self.assertEqual(parsed_flavor.target, "node-sdk")
        self.assertIn("flavor://literate-ai/package-npm", parsed_flavor.conflicts)
        self.assertIn(
            "flavor://literate-ai/lang-typescript", parsed_flavor.co_requisites
        )

        profile_payload = json.loads(
            (
                REPO_ROOT / "flavors/package-node-sdk/standard-command-profile.json"
            ).read_text(encoding="utf-8")
        )
        profile = parse_standard_command_profile(profile_payload)
        self.assertIsInstance(profile, StandardNodeSdkCommandProfile)

        self.assertEqual(
            FLAVOR_SELECTOR_CANONICAL_NAMES["package-node-sdk"],
            "flavor://literate-ai/package-node-sdk",
        )
        self.assertEqual(
            FLAVOR_SELECTOR_CANONICAL_NAMES["node-sdk"],
            "flavor://literate-ai/package-node-sdk",
        )

        # Selecting +package-node-sdk conflicts with +package-npm in litai flavor add
        project_dir = tmp_path / "proj"
        project_dir.mkdir()
        ProjectConfigurationStore(project_dir).create(
            replace(
                _definition(project_id="conflict-check"),
                default_flavor_selectors=(
                    "+flavor://literate-ai/lang-javascript",
                    "+flavor://literate-ai/package-npm",
                    "+flavor://literate-ai/os-linux",
                ),
            )
        )
        with self.assertRaises(FlavorAddError) as exc_info:
            add_flavor_to_project(project_dir, "+package-node-sdk")
        self.assertEqual(exc_info.exception.code, "flavor.add_conflict")


if __name__ == "__main__":
    unittest.main()
