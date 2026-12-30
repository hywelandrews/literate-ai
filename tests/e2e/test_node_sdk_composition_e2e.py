"""End-to-end tests for ADR 0073 sealed Node SDK composition with real node/npm/tsc."""

from __future__ import annotations

import functools
import hashlib
import io
import json
import shutil
import tarfile
import tempfile
import unittest
from dataclasses import fields, replace
from pathlib import Path

from literate_ai.adapters.builders import (
    BuildError,
    discover_node_toolchain,
    discover_npm_toolchain,
)
from literate_ai.adapters.directory_artifacts import (
    DirectoryExportFile,
    encode_directory_export,
)
from literate_ai.adapters.lifecycle.standard_npm import (
    StandardNpmTarget,
    load_npm_source_authority,
)
from literate_ai.adapters.node_sdk_composition import (
    NodeSdkCompositionError,
    materialize_and_pack_node_sdk,
    prepare_node_sdk_composition,
    verify_relocated_node_sdk_consumer,
)
from literate_ai.adapters.node_sdk_tools import discover_typescript_toolchain
from literate_ai.adapters.standard_project import (
    project_locked_standard_toolchain_closure,
)
from literate_ai.application.library_artifacts import (
    javascript_library_source_component,
)
from literate_ai.contracts import (
    ArtifactExport,
    BlobRef,
    ContentIdentity,
    NodeSdkProviderModule,
    NodeSdkProviderSurface,
    NodeSdkPublicExport,
    canonical_identity,
)
from literate_ai.contracts.executable_components.commands import (
    ComponentCommandContract,
    LibraryCapabilityImport,
    LibraryConsumerBinding,
    LibraryImportSurface,
)
from literate_ai.contracts.identity import canonical_json_bytes
from tests.support.fixtures_test_standard_command_projection import (
    _locked_snapshot,
    _observation,
    _tool,
)


def _seal_provider(
    tmp_root: Path,
    *,
    consumer_rev: ContentIdentity,
    package_name: str,
    files: tuple[DirectoryExportFile, ...],
    runtime_file: str,
    declaration_file: str,
    symbols: tuple[str, ...],
    base_contract: ComponentCommandContract,
) -> tuple[
    ComponentCommandContract,
    ArtifactExport,
    LibraryConsumerBinding,
    NodeSdkProviderSurface,
    dict[ContentIdentity, bytes],
]:
    prov_rev = canonical_identity({"provider": package_name, "root": str(tmp_root)})
    iface = canonical_identity({"iface": package_name})
    cap = LibraryCapabilityImport(
        capability=f"{package_name.replace('-', '_')}.core",
        interface_identity=iface,
        module=package_name,
        symbols=tuple(sorted(symbols)),
    )
    import_surface = LibraryImportSurface(
        language="javascript",
        package=package_name,
        capabilities=(cap,),
    )
    contract = replace(
        base_contract,
        component_revision=prov_rev,
        library_import_surface=import_surface,
    )
    surface = NodeSdkProviderSurface(
        import_surface=import_surface,
        module_format="commonjs",
        modules=(
            NodeSdkProviderModule(
                capability=cap.capability,
                interface_identity=iface,
                module=package_name,
                runtime_file=runtime_file,
                declaration_file=declaration_file,
                symbols=tuple(sorted(symbols)),
            ),
        ),
    )
    content = encode_directory_export(files, max_bytes=1048576, max_entries=1000)
    decl = contract.artifact_export
    artifact = ArtifactExport(
        **{f.name: getattr(decl, f.name) for f in fields(decl)},
        component_revision=prov_rev,
        source_tree_identity=canonical_identity({"prov_src": package_name}),
        toolchain_identity=contract.language_compiler_identity,
        authorization_identity=canonical_identity({"auth": package_name}),
        dependency_artifact_identities=(),
        blob=BlobRef(
            hashlib.sha256(content).hexdigest(),
            len(content),
            media_type=decl.media_type,
        ),
    )
    binding = LibraryConsumerBinding(
        consumer_component_revision=consumer_rev,
        provider_component_revision=prov_rev,
        capability=cap.capability,
        interface_identity=cap.interface_identity,
        artifact_identity=artifact.identity,
        import_surface_identity=import_surface.identity,
        target_identity=artifact.target_identity,
        dependency_artifact_identities=(),
    )
    return contract, artifact, binding, surface, {artifact.blob.identity: content}


def _source_bom_bytes(
    name: str,
    contracts: tuple[ComponentCommandContract, ...],
) -> bytes:
    comp_ref = f"urn:literate-ai:component:{name}"
    components = [
        javascript_library_source_component(
            contract.component_revision, contract.library_import_surface
        )
        for contract in contracts
    ]
    depends_on = [item["bom-ref"] for item in components]
    deps = [{"ref": comp_ref, "dependsOn": depends_on}] + [
        {"ref": item["bom-ref"], "dependsOn": []} for item in components
    ]
    return canonical_json_bytes(
        {
            "$schema": "http://cyclonedx.org/schema/bom-1.7.schema.json",
            "bomFormat": "CycloneDX",
            "specVersion": "1.7",
            "serialNumber": "urn:uuid:11111111-2222-4333-8444-555555555073",
            "version": 1,
            "metadata": {
                "component": {
                    "type": "library",
                    "bom-ref": comp_ref,
                    "name": name,
                    "version": "1.0.0",
                }
            },
            "components": components,
            "dependencies": deps,
        }
    )


def _base_js_library_contract(root: Path) -> ComponentCommandContract:
    snap = root / "base-snap"
    snap.mkdir(parents=True, exist_ok=True)
    _, snapshot, execution = _locked_snapshot(
        snap, language="javascript", no_entrypoint=True
    )
    return project_locked_standard_toolchain_closure(
        snapshot,
        execution,
        host_platform="macos",
        toolchain_discoverer=lambda name, constraint, environment: _tool(name),
        dependency_observer=_observation,
    ).contracts[0]


@functools.lru_cache(maxsize=1)
def _cached_toolchains():
    node = discover_node_toolchain()
    npm = discover_npm_toolchain(
        node,
        version_constraint=">=9,<13",
        constraint_identity=canonical_identity({"npm": ">=9,<13"}).uri,
    )
    tsc = discover_typescript_toolchain(node)
    return node, npm, tsc


class NodeSdkCompositionE2ETests(unittest.TestCase):
    def _toolchains(self):
        try:
            return _cached_toolchains()
        except BuildError as exc:
            self.skipTest(f"Node/npm/TypeScript toolchain unavailable: {exc}")

    def test_e2e_multi_provider_dual_format_relocated_node_sdk(self) -> None:
        tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        node, npm, tsc = self._toolchains()
        base_contract = _base_js_library_contract(tmp_path)
        consumer_rev = canonical_identity({"consumer": "@acme/counter-sdk"})

        # Provider 1: counter-lib (CJS with shared CounterError + transitive types.d.ts)
        c_contract, c_art, c_bind, c_surf, c_blobs = _seal_provider(
            tmp_path,
            consumer_rev=consumer_rev,
            package_name="counter-lib",
            runtime_file="index.js",
            declaration_file="index.d.ts",
            symbols=("CounterError", "createCounter", "increment"),
            base_contract=base_contract,
            files=(
                DirectoryExportFile(
                    path="index.js",
                    content=(
                        b'"use strict";\n'
                        b"class CounterError extends Error {\n"
                        b"  constructor(message) {\n"
                        b"    super(message);\n"
                        b"    this.name = 'CounterError';\n"
                        b"  }\n"
                        b"}\n"
                        b"function createCounter(initial) {\n"
                        b"  if (!Number.isInteger(initial)) {\n"
                        b"    throw new CounterError('initial must be an integer');\n"
                        b"  }\n"
                        b"  return { value: initial };\n"
                        b"}\n"
                        b"function increment(state, delta = 1) {\n"
                        b"  if (!Number.isInteger(delta)) {\n"
                        b"    throw new CounterError('delta must be an integer');\n"
                        b"  }\n"
                        b"  return { value: state.value + delta };\n"
                        b"}\n"
                        b"module.exports = {\n"
                        b"  CounterError, createCounter, increment,\n"
                        b"};\n"
                    ),
                    mode=0o644,
                ),
                DirectoryExportFile(
                    path="index.d.ts",
                    content=(
                        b'import type { CounterState } from "./types.js";\n'
                        b"export type { CounterState };\n"
                        b"export declare class CounterError extends Error {\n"
                        b"  constructor(message: string);\n"
                        b"}\n"
                        b"export declare function createCounter(\n"
                        b"  initial: number\n"
                        b"): CounterState;\n"
                        b"export declare function increment(\n"
                        b"  state: CounterState, delta?: number\n"
                        b"): CounterState;\n"
                    ),
                    mode=0o644,
                ),
                DirectoryExportFile(
                    path="types.d.ts",
                    content=(
                        b"export interface CounterState { readonly value: number; }\n"
                    ),
                    mode=0o644,
                ),
            ),
        )

        # Provider 2: format-lib (CommonJS .cjs + .d.cts)
        f_contract, f_art, f_bind, f_surf, f_blobs = _seal_provider(
            tmp_path,
            consumer_rev=consumer_rev,
            package_name="format-lib",
            runtime_file="format.cjs",
            declaration_file="format.d.cts",
            symbols=("formatCount",),
            base_contract=base_contract,
            files=(
                DirectoryExportFile(
                    path="format.cjs",
                    content=(
                        b'"use strict";\n'
                        b"function formatCount(label, count) {\n"
                        b"  return `${label}:${count}`;\n"
                        b"}\n"
                        b"module.exports = { formatCount };\n"
                    ),
                    mode=0o644,
                ),
                DirectoryExportFile(
                    path="format.d.cts",
                    content=(
                        b"export declare function formatCount(\n"
                        b"  label: string, count: number\n"
                        b"): string;\n"
                    ),
                    mode=0o644,
                ),
            ),
        )

        blobs = {**c_blobs, **f_blobs}

        # Producer checkout with consumer TypeScript source (root "." + subpath "./sub")
        producer_root = tmp_path / "producer-checkout"
        src_dir = producer_root / "source"
        src_dir.mkdir(parents=True)
        (producer_root / "LICENSE").write_text("MIT License\n", encoding="utf-8")
        (src_dir / "index.ts").write_text(
            "import { CounterError, createCounter, increment, type CounterState } from "
            '"../../_litai_providers/counter-lib/.litai-provider/index.js";\n'
            "import { formatCount } from "
            '"../../_litai_providers/format-lib/.litai-provider/format.cjs";\n'
            "\n"
            "export { CounterError };\n"
            "export type { CounterState };\n"
            "\n"
            "export function stepAndFormat(\n"
            "  initial: number, delta: number, label: string\n"
            "): string {\n"
            "  const next = increment(createCounter(initial), delta);\n"
            "  return formatCount(label, next.value);\n"
            "}\n",
            encoding="utf-8",
        )
        (src_dir / "sub.ts").write_text(
            "import { CounterError, createCounter, type CounterState } from "
            '"../../_litai_providers/counter-lib/.litai-provider/index.js";\n'
            "\n"
            "export { CounterError };\n"
            "export type { CounterState };\n"
            "\n"
            "export function startAt(initial: number): CounterState {\n"
            "  return createCounter(initial);\n"
            "}\n",
            encoding="utf-8",
        )

        prepared = prepare_node_sdk_composition(
            consumer_component_revision=consumer_rev,
            target_identity=c_art.target_identity,
            source_root=producer_root,
            package_name="@acme/counter-sdk",
            package_version="1.2.0",
            description="Multi-provider Counter SDK",
            license_name="MIT",
            exports=(
                NodeSdkPublicExport.from_source_entry(".", "source/index.ts"),
                NodeSdkPublicExport.from_source_entry("./sub", "source/sub.ts"),
            ),
            providers=(c_art, f_art),
            bindings=(c_bind, f_bind),
            provider_contracts={
                c_contract.component_revision.uri: c_contract,
                f_contract.component_revision.uri: f_contract,
            },
            provider_surfaces={
                c_contract.component_revision.uri: c_surf,
                f_contract.component_revision.uri: f_surf,
            },
            read_blob=lambda blob: blobs[blob.identity],
            node_toolchain=node,
            typescript_toolchain=tsc,
            npm_toolchain=npm,
            source_bom_bytes=_source_bom_bytes(
                "@acme/counter-sdk", (c_contract, f_contract)
            ),
            license_files=("LICENSE",),
        )

        object_root = tmp_path / "object-store"
        object_root.mkdir()
        result, tarball_path = materialize_and_pack_node_sdk(
            prepared,
            object_root=object_root,
            read_blob=lambda blob: blobs[blob.identity],
            node_toolchain=node,
            typescript_toolchain=tsc,
            npm_toolchain=npm,
        )
        self.assertIs(result.cache_hit, False)
        self.assertEqual(result.tarball_filename, "acme-counter-sdk-1.2.0.tgz")

        # Repeat invocation hits content-addressed cache and matches tarball bytes.
        cached_result, cached_tarball_path = materialize_and_pack_node_sdk(
            prepared,
            object_root=object_root,
            read_blob=lambda blob: blobs[blob.identity],
            node_toolchain=node,
            typescript_toolchain=tsc,
            npm_toolchain=npm,
        )
        self.assertIs(cached_result.cache_hit, True)
        self.assertEqual(cached_result.tarball_blob, result.tarball_blob)
        self.assertEqual(cached_tarball_path, tarball_path)

        tarball_bytes = tarball_path.read_bytes()

        # Verify tarball contains expected layout, manifest, and CycloneDX BOM.
        with tarfile.open(fileobj=io.BytesIO(tarball_bytes), mode="r:gz") as archive:
            names = sorted(m.name for m in archive.getmembers() if m.isfile())
            for expected in (
                "package/package.json",
                "package/LICENSE",
                "package/dist/cjs/package.json",
                "package/dist/esm/package.json",
                "package/dist/cjs/index.js",
                "package/dist/cjs/index.d.ts",
                "package/dist/esm/index.js",
                "package/dist/esm/index.d.ts",
                "package/dist/cjs/sub.js",
                "package/dist/esm/sub.js",
                "package/_litai_providers/counter-lib/package.json",
                "package/_litai_providers/format-lib/package.json",
                "package/literate-ai/resolved.cdx.json",
                "package/literate-ai/composition-provenance.json",
            ):
                self.assertIn(expected, names)
            self.assertFalse(any("node_modules" in n for n in names))

            pkg_stream = archive.extractfile("package/package.json")
            self.assertIsNotNone(pkg_stream)
            assert pkg_stream is not None
            pkg_json = json.loads(pkg_stream.read())
            self.assertEqual(pkg_json["name"], "@acme/counter-sdk")
            self.assertEqual(pkg_json["version"], "1.2.0")
            self.assertEqual(pkg_json["license"], "MIT")
            self.assertNotIn("dependencies", pkg_json)
            self.assertIn(".", pkg_json["exports"])
            self.assertIn("./sub", pkg_json["exports"])

            bom_stream = archive.extractfile("package/literate-ai/resolved.cdx.json")
            self.assertIsNotNone(bom_stream)
            assert bom_stream is not None
            resolved_bom = json.loads(bom_stream.read())
            self.assertEqual(resolved_bom["bomFormat"], "CycloneDX")
            self.assertEqual(resolved_bom["specVersion"], "1.7")
            provider_names = sorted(c["name"] for c in resolved_bom["components"])
            self.assertEqual(provider_names, ["counter-lib", "format-lib"])

        # Completely remove producer checkout before relocated consumer acceptance!
        shutil.rmtree(producer_root)
        self.assertFalse(producer_root.exists())

        report = verify_relocated_node_sdk_consumer(
            package_name="@acme/counter-sdk",
            tarball_bytes=tarball_bytes,
            node_toolchain=node,
            typescript_toolchain=tsc,
            cjs_runtime_script=(
                'const root = require("@acme/counter-sdk");\n'
                'const sub = require("@acme/counter-sdk/sub");\n'
                'if (root.stepAndFormat(10, 5, "hits") !== "hits:15") '
                "process.exit(1);\n"
                "if (sub.startAt(7).value !== 7) process.exit(2);\n"
                "if (root.CounterError !== sub.CounterError) process.exit(3);\n"
                "let caught = null;\n"
                "try { sub.startAt(1.5); } catch (err) { caught = err; }\n"
                "if (!(caught instanceof root.CounterError)) process.exit(4);\n"
                "if (!(caught instanceof sub.CounterError)) process.exit(5);\n"
                'console.log("CJS_OK");\n'
            ),
            esm_runtime_script=(
                "import { CounterError as RootErr, stepAndFormat } from "
                '"@acme/counter-sdk";\n'
                "import { CounterError as SubErr, startAt } from "
                '"@acme/counter-sdk/sub";\n'
                'if (stepAndFormat(10, 5, "hits") !== "hits:15") process.exit(1);\n'
                "if (startAt(7).value !== 7) process.exit(2);\n"
                "if (RootErr !== SubErr) process.exit(3);\n"
                "let caught = null;\n"
                "try { startAt(1.5); } catch (err) { caught = err; }\n"
                "if (!(caught instanceof RootErr)) process.exit(4);\n"
                "if (!(caught instanceof SubErr)) process.exit(5);\n"
                'console.log("ESM_OK");\n'
            ),
            valid_cts_source=(
                'import root = require("@acme/counter-sdk");\n'
                'import sub = require("@acme/counter-sdk/sub");\n'
                'const text: string = root.stepAndFormat(1, 2, "k");\n'
                "const state: root.CounterState = sub.startAt(3);\n"
                "void text; void state;\n"
            ),
            valid_mts_source=(
                "import { stepAndFormat, type CounterState } from "
                '"@acme/counter-sdk";\n'
                'import { startAt } from "@acme/counter-sdk/sub";\n'
                'const text: string = stepAndFormat(1, 2, "k");\n'
                "const state: CounterState = startAt(3);\n"
                "void text; void state;\n"
            ),
            invalid_cts_source=(
                'import root = require("@acme/counter-sdk");\n'
                'const bad: number = root.stepAndFormat("wrong", 2, "k");\n'
                "void bad;\n"
            ),
            invalid_mts_source=(
                'import { stepAndFormat } from "@acme/counter-sdk";\n'
                'const bad: number = stepAndFormat("wrong", 2, "k");\n'
                "void bad;\n"
            ),
        )
        self.assertEqual(report["cjs_stdout"], "CJS_OK")
        self.assertEqual(report["esm_stdout"], "ESM_OK")
        self.assertEqual(len(report["type_checks"]), 8)
        self.assertTrue(
            all(
                (check["returncode"] == 0) == check["expected_pass"]
                for check in report["type_checks"]
            )
        )

    def test_e2e_retained_sdk_coexistence_with_admitted_registry_closure(self) -> None:
        tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        node, npm, tsc = self._toolchains()
        base_contract = _base_js_library_contract(tmp_path)
        consumer_rev = canonical_identity({"consumer": "@acme/retained-sdk"})

        # Sealed provider: counter-lib (dependency-free CommonJS)
        c_contract, c_art, c_bind, c_surf, blobs = _seal_provider(
            tmp_path,
            consumer_rev=consumer_rev,
            package_name="counter-lib",
            runtime_file="index.js",
            declaration_file="index.d.ts",
            symbols=("inc",),
            base_contract=base_contract,
            files=(
                DirectoryExportFile(
                    path="index.js",
                    content=(
                        b'"use strict";\n'
                        b"exports.inc = function inc(n) { return n + 1; };\n"
                    ),
                    mode=0o644,
                ),
                DirectoryExportFile(
                    path="index.d.ts",
                    content=b"export declare function inc(n: number): number;\n",
                    mode=0o644,
                ),
            ),
        )

        # Retained SDK checkout with separately admitted registry dependency "tiny-tag"
        retained_root = tmp_path / "retained-sdk"
        src_dir = retained_root / "source"
        src_dir.mkdir(parents=True)
        (src_dir / "index.ts").write_text(
            "import { inc } from "
            '"../../_litai_providers/counter-lib/.litai-provider/index.js";\n'
            'import { tag } from "tiny-tag";\n'
            "export function taggedNext(n: number): string {\n"
            "  return tag(inc(n));\n"
            "}\n",
            encoding="utf-8",
        )

        pkg_bytes = canonical_json_bytes(
            {
                "name": "@acme/retained-sdk",
                "version": "2.0.0",
                "dependencies": {"tiny-tag": "1.0.0"},
            }
        )
        lock_bytes = canonical_json_bytes(
            {
                "name": "@acme/retained-sdk",
                "version": "2.0.0",
                "lockfileVersion": 3,
                "requires": True,
                "packages": {
                    "": {
                        "name": "@acme/retained-sdk",
                        "version": "2.0.0",
                        "dependencies": {"tiny-tag": "1.0.0"},
                    },
                    "node_modules/tiny-tag": {
                        "version": "1.0.0",
                        "resolved": "https://registry.npmjs.org/tiny-tag/-/tiny-tag-1.0.0.tgz",
                        "integrity": "sha512-" + ("A" * 86) + "==",
                    },
                },
            }
        )
        (retained_root / "package.json").write_bytes(pkg_bytes)
        (retained_root / "package-lock.json").write_bytes(lock_bytes)

        nm_pkg = retained_root / "node_modules" / "tiny-tag"
        nm_pkg.mkdir(parents=True)
        (nm_pkg / "package.json").write_bytes(
            canonical_json_bytes(
                {
                    "name": "tiny-tag",
                    "version": "1.0.0",
                    "main": "index.js",
                    "types": "index.d.ts",
                }
            )
        )
        (nm_pkg / "index.js").write_text(
            '"use strict";\nexports.tag = function tag(v) { return `tag(${v})`; };\n',
            encoding="utf-8",
        )
        (nm_pkg / "index.d.ts").write_text(
            "export declare function tag(v: number): string;\n",
            encoding="utf-8",
        )

        target = StandardNpmTarget(
            component_revision=consumer_rev,
            packaging_flavor_revision_identity=canonical_identity({"f": "npm"}),
            packaging_profile_identity=canonical_identity({"p": "npm"}),
            build_system_resolver_identity=canonical_identity({"r": "npm"}),
            build_system_toolchain_identity=canonical_identity({"t": npm.identity}),
            node_toolchain_identity=canonical_identity({"n": node.identity}),
            manifest="package.json",
            lockfile="package-lock.json",
            npm_command=npm.command,
        )
        authority = load_npm_source_authority(retained_root, target)

        prepared = prepare_node_sdk_composition(
            consumer_component_revision=consumer_rev,
            target_identity=c_art.target_identity,
            source_root=retained_root,
            package_name="@acme/retained-sdk",
            package_version="2.0.0",
            description="Retained SDK with registry coexistence",
            license_name="MIT",
            exports=(NodeSdkPublicExport.from_source_entry(".", "source/index.ts"),),
            providers=(c_art,),
            bindings=(c_bind,),
            provider_contracts={c_contract.component_revision.uri: c_contract},
            provider_surfaces={c_contract.component_revision.uri: c_surf},
            read_blob=lambda blob: blobs[blob.identity],
            node_toolchain=node,
            typescript_toolchain=tsc,
            npm_toolchain=npm,
            source_bom_bytes=_source_bom_bytes("@acme/retained-sdk", (c_contract,)),
            registry_authority=authority,
            registry_node_modules=retained_root / "node_modules",
            registry_manifest_bytes=pkg_bytes,
            registry_lockfile_bytes=lock_bytes,
        )

        object_root = tmp_path / "retained-obj"
        object_root.mkdir()
        _result, tarball_path = materialize_and_pack_node_sdk(
            prepared,
            object_root=object_root,
            read_blob=lambda blob: blobs[blob.identity],
            node_toolchain=node,
            typescript_toolchain=tsc,
            npm_toolchain=npm,
        )
        tarball_bytes = tarball_path.read_bytes()

        with tarfile.open(fileobj=io.BytesIO(tarball_bytes), mode="r:gz") as archive:
            pkg_stream = archive.extractfile("package/package.json")
            self.assertIsNotNone(pkg_stream)
            assert pkg_stream is not None
            emitted_pkg = json.loads(pkg_stream.read())
            self.assertEqual(emitted_pkg["dependencies"], {"tiny-tag": "1.0.0"})
            self.assertNotIn("counter-lib", emitted_pkg["dependencies"])

        # Copy registry node_modules for relocated consumer, then remove producer!
        consumer_nm = tmp_path / "consumer-registry-nm"
        shutil.copytree(retained_root / "node_modules", consumer_nm)
        shutil.rmtree(retained_root)

        report = verify_relocated_node_sdk_consumer(
            package_name="@acme/retained-sdk",
            tarball_bytes=tarball_bytes,
            node_toolchain=node,
            typescript_toolchain=tsc,
            cjs_runtime_script=(
                'const { taggedNext } = require("@acme/retained-sdk");\n'
                'if (taggedNext(41) !== "tag(42)") process.exit(1);\n'
                'console.log("RETAINED_CJS_OK");\n'
            ),
            esm_runtime_script=(
                'import { taggedNext } from "@acme/retained-sdk";\n'
                'if (taggedNext(41) !== "tag(42)") process.exit(1);\n'
                'console.log("RETAINED_ESM_OK");\n'
            ),
            valid_cts_source=(
                'import sdk = require("@acme/retained-sdk");\n'
                "const s: string = sdk.taggedNext(5);\n"
                "void s;\n"
            ),
            valid_mts_source=(
                'import { taggedNext } from "@acme/retained-sdk";\n'
                "const s: string = taggedNext(5);\n"
                "void s;\n"
            ),
            invalid_cts_source=(
                'import sdk = require("@acme/retained-sdk");\n'
                'const n: number = sdk.taggedNext("nope");\n'
                "void n;\n"
            ),
            invalid_mts_source=(
                'import { taggedNext } from "@acme/retained-sdk";\n'
                'const n: number = taggedNext("nope");\n'
                "void n;\n"
            ),
            registry_node_modules=consumer_nm,
        )
        self.assertEqual(report["cjs_stdout"], "RETAINED_CJS_OK")
        self.assertEqual(report["esm_stdout"], "RETAINED_ESM_OK")

        # Negative control: injecting an unadmitted package into node_modules
        # causes pre-composition npm ls verification to fail closed.
        bad_root = tmp_path / "bad-retained"
        (bad_root / "source").mkdir(parents=True)
        (bad_root / "source" / "index.ts").write_text(
            "import { inc } from "
            '"../../_litai_providers/counter-lib/.litai-provider/index.js";\n'
            'import { tag } from "tiny-tag";\n'
            "export const run = (n: number): string => tag(inc(n));\n",
            encoding="utf-8",
        )
        (bad_root / "package.json").write_bytes(pkg_bytes)
        (bad_root / "package-lock.json").write_bytes(lock_bytes)
        shutil.copytree(consumer_nm, bad_root / "node_modules")
        rogue = bad_root / "node_modules" / "rogue-pkg"
        rogue.mkdir()
        (rogue / "package.json").write_bytes(
            canonical_json_bytes({"name": "rogue-pkg", "version": "1.0.0"})
        )
        (rogue / "index.js").write_text("module.exports = {};\n", encoding="utf-8")

        bad_authority = load_npm_source_authority(bad_root, target)
        bad_prepared = prepare_node_sdk_composition(
            consumer_component_revision=consumer_rev,
            target_identity=c_art.target_identity,
            source_root=bad_root,
            package_name="@acme/retained-sdk",
            package_version="2.0.0",
            description="Retained SDK with rogue package",
            license_name="MIT",
            exports=(NodeSdkPublicExport.from_source_entry(".", "source/index.ts"),),
            providers=(c_art,),
            bindings=(c_bind,),
            provider_contracts={c_contract.component_revision.uri: c_contract},
            provider_surfaces={c_contract.component_revision.uri: c_surf},
            read_blob=lambda blob: blobs[blob.identity],
            node_toolchain=node,
            typescript_toolchain=tsc,
            npm_toolchain=npm,
            source_bom_bytes=_source_bom_bytes("@acme/retained-sdk", (c_contract,)),
            registry_authority=bad_authority,
            registry_node_modules=bad_root / "node_modules",
            registry_manifest_bytes=pkg_bytes,
            registry_lockfile_bytes=lock_bytes,
        )
        bad_obj = tmp_path / "bad-obj"
        bad_obj.mkdir()
        with self.assertRaises(NodeSdkCompositionError) as exc_info:
            materialize_and_pack_node_sdk(
                bad_prepared,
                object_root=bad_obj,
                read_blob=lambda blob: blobs[blob.identity],
                node_toolchain=node,
                typescript_toolchain=tsc,
                npm_toolchain=npm,
            )
        self.assertEqual(
            exc_info.exception.code, "node_sdk.registry_inventory_mismatch"
        )


if __name__ == "__main__":
    unittest.main()
