"""Critical security and fail-closed negative-control tests for ADR 0073."""

from __future__ import annotations

import functools
import hashlib
import io
import os
import tarfile
import tempfile
import unittest
from dataclasses import dataclass, fields, replace
from pathlib import Path
from typing import Any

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
    verify_node_sdk_tarball,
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


def _source_bom_bytes(
    *,
    name: str = "@acme/counter-sdk",
    providers: tuple[_ProviderFixture, ...] = (),
) -> bytes:
    comp_ref = f"urn:literate-ai:component:{name}"
    components: list[dict[str, Any]] = []
    depends_on: list[str] = []
    deps: list[dict[str, Any]] = []
    for fx in providers:
        entry = javascript_library_source_component(
            fx.contract.component_revision, fx.contract.library_import_surface
        )
        components.append(entry)
        depends_on.append(entry["bom-ref"])
        deps.append({"ref": entry["bom-ref"], "dependsOn": []})
    bom = {
        "$schema": "http://cyclonedx.org/schema/bom-1.7.schema.json",
        "bomFormat": "CycloneDX",
        "specVersion": "1.7",
        "serialNumber": "urn:uuid:00000000-0000-4000-8000-000000000073",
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
        "dependencies": [{"ref": comp_ref, "dependsOn": depends_on}, *deps],
    }
    return canonical_json_bytes(bom)


@dataclass
class _ProviderFixture:
    contract: ComponentCommandContract
    artifact: ArtifactExport
    binding: LibraryConsumerBinding
    surface: NodeSdkProviderSurface
    blobs: dict[ContentIdentity, bytes]


def _make_provider_fixture(
    tmp_root: Path,
    *,
    consumer_rev: ContentIdentity,
    package_name: str = "counter-lib",
    files: tuple[DirectoryExportFile, ...] | None = None,
    symbols: tuple[str, ...] = ("CounterError", "increment"),
    runtime_file: str = "index.js",
    declaration_file: str = "index.d.ts",
    dependency_artifact_identities: tuple[ContentIdentity, ...] = (),
) -> _ProviderFixture:
    snap_dir = tmp_root / f"snap-{package_name.replace('/', '_')}"
    snap_dir.mkdir(parents=True, exist_ok=True)
    _, snapshot, execution = _locked_snapshot(
        snap_dir, language="javascript", no_entrypoint=True
    )
    base_contract = project_locked_standard_toolchain_closure(
        snapshot,
        execution,
        host_platform="macos",
        toolchain_discoverer=lambda name, constraint, environment: _tool(name),
        dependency_observer=_observation,
    ).contracts[0]
    prov_rev = canonical_identity({"provider": package_name, "salt": str(snap_dir)})
    iface = canonical_identity({"iface": package_name})
    cap = LibraryCapabilityImport(
        capability=f"{package_name.lower().replace('-', '_')}.core",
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
    if files is None:
        files = (
            DirectoryExportFile(
                path="index.js",
                content=(
                    b'"use strict";\n'
                    b"class CounterError extends Error {\n"
                    b"  constructor(msg) { super(msg); this.name = 'CounterError'; }\n"
                    b"}\n"
                    b"function increment(n, step = 1) {\n"
                    b"  if (!Number.isInteger(n)) throw new CounterError('bad n');\n"
                    b"  return n + step;\n"
                    b"}\n"
                    b"module.exports = { CounterError, increment };\n"
                ),
                mode=0o644,
            ),
            DirectoryExportFile(
                path="index.d.ts",
                content=(
                    b"export declare class CounterError extends Error {\n"
                    b"  constructor(msg: string);\n"
                    b"}\n"
                    b"export declare function increment(\n"
                    b"  n: number, step?: number\n"
                    b"): number;\n"
                ),
                mode=0o644,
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
        dependency_artifact_identities=dependency_artifact_identities,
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
        dependency_artifact_identities=dependency_artifact_identities,
    )
    return _ProviderFixture(
        contract=contract,
        artifact=artifact,
        binding=binding,
        surface=surface,
        blobs={artifact.blob.identity: content},
    )


def _make_consumer_source(root: Path, *, index_ts: str | None = None) -> Path:
    source_root = root / "consumer"
    src_dir = source_root / "source"
    src_dir.mkdir(parents=True, exist_ok=True)
    if index_ts is None:
        index_ts = (
            "import { CounterError, increment } from "
            '"../../_litai_providers/counter-lib/.litai-provider/index.js";\n'
            "export { CounterError };\n"
            "export function addTwo(value: number): number {\n"
            "  return increment(value, 2);\n"
            "}\n"
        )
    (src_dir / "index.ts").write_text(index_ts, encoding="utf-8")
    return source_root


class NodeSdkCompositionCriticalTests(unittest.TestCase):
    def _toolchains(self):
        try:
            return _cached_toolchains()
        except BuildError as exc:
            self.skipTest(f"Node/npm/TypeScript toolchain unavailable: {exc}")

    def _prepare_default(
        self,
        tmp_path: Path,
        *,
        provider_args: dict[str, Any] | None = None,
        index_ts: str | None = None,
        package_name: str = "@acme/counter-sdk",
        omit_surface: bool = False,
        source_bom_bytes: bytes | None = None,
        extra_providers: tuple[dict[str, Any], ...] = (),
        registry_authority=None,
        registry_node_modules: Path | None = None,
        registry_manifest_bytes: bytes | None = None,
        registry_lockfile_bytes: bytes | None = None,
    ):
        node, npm, tsc = self._toolchains()
        consumer_rev = canonical_identity(
            {"consumer": package_name, "p": str(tmp_path)}
        )
        primary = _make_provider_fixture(
            tmp_path, consumer_rev=consumer_rev, **(provider_args or {})
        )
        all_fixtures = [primary]
        for extra in extra_providers:
            all_fixtures.append(
                _make_provider_fixture(tmp_path, consumer_rev=consumer_rev, **extra)
            )
        blobs: dict[ContentIdentity, bytes] = {}
        contracts: dict[str, ComponentCommandContract] = {}
        surfaces: dict[str, NodeSdkProviderSurface] = {}
        for fx in all_fixtures:
            blobs.update(fx.blobs)
            contracts[fx.contract.component_revision.uri] = fx.contract
            if not omit_surface:
                surfaces[fx.contract.component_revision.uri] = fx.surface
        source_root = _make_consumer_source(tmp_path, index_ts=index_ts)
        effective_bom = (
            _source_bom_bytes(name=package_name, providers=tuple(all_fixtures))
            if source_bom_bytes is None
            else source_bom_bytes
        )
        prepared = prepare_node_sdk_composition(
            consumer_component_revision=consumer_rev,
            target_identity=primary.artifact.target_identity,
            source_root=source_root,
            package_name=package_name,
            package_version="1.0.0",
            description="Counter SDK",
            license_name="MIT",
            exports=(NodeSdkPublicExport.from_source_entry(".", "source/index.ts"),),
            providers=tuple(fx.artifact for fx in all_fixtures),
            bindings=tuple(fx.binding for fx in all_fixtures),
            provider_contracts=contracts,
            provider_surfaces=surfaces,
            read_blob=lambda blob: blobs[blob.identity],
            node_toolchain=node,
            typescript_toolchain=tsc,
            npm_toolchain=npm,
            source_bom_bytes=effective_bom,
            registry_authority=registry_authority,
            registry_node_modules=registry_node_modules,
            registry_manifest_bytes=registry_manifest_bytes,
            registry_lockfile_bytes=registry_lockfile_bytes,
        )
        return prepared, blobs, node, npm, tsc

    def test_rejects_provider_without_opt_in_declaration_surface(self) -> None:
        tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        with self.assertRaises(NodeSdkCompositionError) as exc_info:
            self._prepare_default(tmp_path, omit_surface=True)
        self.assertEqual(
            exc_info.exception.code, "node_sdk.provider_declaration_surface_missing"
        )

    def test_rejects_provider_with_dependency_artifacts(self) -> None:
        tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        with self.assertRaises(NodeSdkCompositionError) as exc_info:
            self._prepare_default(
                tmp_path,
                provider_args={
                    "dependency_artifact_identities": (
                        canonical_identity({"transitive": "dep"}),
                    )
                },
            )
        self.assertEqual(
            exc_info.exception.code, "node_sdk.provider_dependencies_unsupported"
        )

    def test_rejects_provider_manifest_violations(self) -> None:
        cases = (
            (
                {"dependencies": {"left-pad": "1.3.0"}},
                "node_sdk.provider_registry_dependency_forbidden",
            ),
            (
                {"peerDependencies": {"react": "18.0.0"}},
                "node_sdk.provider_registry_dependency_forbidden",
            ),
            ({"type": "module"}, "node_sdk.provider_format_unsupported"),
        )
        for manifest_field, expected_code in cases:
            with self.subTest(manifest_field=manifest_field):
                tmp_path = Path(
                    self.enterContext(tempfile.TemporaryDirectory())
                ).resolve()
                manifest = {"name": "counter-lib", "version": "1.0.0", **manifest_field}
                files = (
                    DirectoryExportFile(
                        "package.json", canonical_json_bytes(manifest), 0o644
                    ),
                    DirectoryExportFile(
                        "index.js", b"module.exports = { x: 1 };\n", 0o644
                    ),
                    DirectoryExportFile(
                        "index.d.ts", b"export declare const x: number;\n", 0o644
                    ),
                )
                with self.assertRaises(NodeSdkCompositionError) as exc_info:
                    self._prepare_default(tmp_path, provider_args={"files": files})
                self.assertEqual(exc_info.exception.code, expected_code)

    def test_rejects_provider_nested_node_modules_mjs_and_external_require(
        self,
    ) -> None:
        tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        nm_files = (
            DirectoryExportFile("index.js", b"module.exports = { x: 1 };\n", 0o644),
            DirectoryExportFile(
                "index.d.ts", b"export declare const x: number;\n", 0o644
            ),
            DirectoryExportFile(
                "node_modules/evil/index.js", b"module.exports = {};\n", 0o644
            ),
        )
        with self.assertRaises(NodeSdkCompositionError) as exc_info:
            self._prepare_default(tmp_path / "nm", provider_args={"files": nm_files})
        self.assertEqual(
            exc_info.exception.code, "node_sdk.provider_nested_node_modules"
        )

        mjs_files = (
            DirectoryExportFile("index.js", b"module.exports = { x: 1 };\n", 0o644),
            DirectoryExportFile(
                "index.d.ts", b"export declare const x: number;\n", 0o644
            ),
            DirectoryExportFile("helper.mjs", b"export const y = 1;\n", 0o644),
        )
        with self.assertRaises(NodeSdkCompositionError) as exc_info:
            self._prepare_default(tmp_path / "mjs", provider_args={"files": mjs_files})
        self.assertEqual(
            exc_info.exception.code, "node_sdk.provider_format_unsupported"
        )

        ext_req_files = (
            DirectoryExportFile(
                "index.js",
                b'const lp = require("left-pad"); module.exports = { lp };\n',
                0o644,
            ),
            DirectoryExportFile(
                "index.d.ts", b"export declare const lp: unknown;\n", 0o644
            ),
        )
        with self.assertRaises(NodeSdkCompositionError) as exc_info:
            self._prepare_default(
                tmp_path / "ext", provider_args={"files": ext_req_files}
            )
        self.assertEqual(
            exc_info.exception.code, "node_sdk.provider_external_dependency_forbidden"
        )

    def test_rejects_forbidden_consumer_typescript_imports(self) -> None:
        cases = (
            (
                'import { x } from "/etc/passwd";\nexport const y = x;\n',
                "node_sdk.consumer_import_escape",
            ),
            (
                "import { x } from "
                '"../../_litai_providers/counter-lib/.litai-provider/secret.js";\n'
                "export const y = x;\n",
                "node_sdk.undeclared_provider_subpath",
            ),
            (
                'import { increment } from "counter-lib";\n'
                "export const y = increment;\n",
                "node_sdk.provider_bare_import_forbidden",
            ),
            (
                'import { pad } from "left-pad";\nexport const y = pad;\n',
                "node_sdk.undeclared_external_import",
            ),
            (
                '/// <reference types="node" />\nexport const y: number = 1;\n',
                "node_sdk.consumer_ambient_type_reference",
            ),
        )
        for index_ts, expected_code in cases:
            with self.subTest(expected_code=expected_code):
                tmp_path = Path(
                    self.enterContext(tempfile.TemporaryDirectory())
                ).resolve()
                with self.assertRaises(NodeSdkCompositionError) as exc_info:
                    self._prepare_default(tmp_path, index_ts=index_ts)
                self.assertEqual(exc_info.exception.code, expected_code)

    def test_rejects_source_npmrc_node_modules_symlink_and_bad_bom(self) -> None:
        tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        node, npm, tsc = self._toolchains()
        consumer_rev = canonical_identity({"consumer": "source-checks"})
        fx = _make_provider_fixture(tmp_path / "prov", consumer_rev=consumer_rev)

        def _run(source_root: Path, bom: bytes | None = None) -> None:
            prepare_node_sdk_composition(
                consumer_component_revision=consumer_rev,
                target_identity=fx.artifact.target_identity,
                source_root=source_root,
                package_name="@acme/counter-sdk",
                package_version="1.0.0",
                description="Counter SDK",
                license_name="MIT",
                exports=(
                    NodeSdkPublicExport.from_source_entry(".", "source/index.ts"),
                ),
                providers=(fx.artifact,),
                bindings=(fx.binding,),
                provider_contracts={fx.contract.component_revision.uri: fx.contract},
                provider_surfaces={fx.contract.component_revision.uri: fx.surface},
                read_blob=lambda blob: fx.blobs[blob.identity],
                node_toolchain=node,
                typescript_toolchain=tsc,
                npm_toolchain=npm,
                source_bom_bytes=bom,
            )

        # Mismatched source BOM (omits counter-lib)
        src_bad_bom = _make_consumer_source(tmp_path / "badbom")
        with self.assertRaises(NodeSdkCompositionError) as exc_info:
            _run(src_bad_bom, bom=_source_bom_bytes(providers=()))
        self.assertEqual(exc_info.exception.code, "node_sdk.source_bom_mismatch")

        # .npmrc in source
        src_npmrc = _make_consumer_source(tmp_path / "npmrc")
        (src_npmrc / ".npmrc").write_text(
            "registry=https://evil.example/\n", encoding="utf-8"
        )
        with self.assertRaises(NodeSdkCompositionError) as exc_info:
            _run(src_npmrc)
        self.assertEqual(exc_info.exception.code, "node_sdk.source_npmrc_forbidden")

        # node_modules in generated source
        src_nm = _make_consumer_source(tmp_path / "nm")
        (src_nm / "node_modules" / "foo").mkdir(parents=True)
        (src_nm / "node_modules" / "foo" / "index.js").write_text(
            "module.exports = {};\n", encoding="utf-8"
        )
        with self.assertRaises(NodeSdkCompositionError) as exc_info:
            _run(src_nm)
        self.assertEqual(
            exc_info.exception.code, "node_sdk.source_node_modules_forbidden"
        )

        # Symlink in source
        src_sym = _make_consumer_source(tmp_path / "sym")
        try:
            os.symlink(src_sym / "source" / "index.ts", src_sym / "source" / "link.ts")
        except OSError:
            return
        with self.assertRaises(NodeSdkCompositionError) as exc_info:
            _run(src_sym)
        self.assertEqual(exc_info.exception.code, "node_sdk.source_link_forbidden")

    def test_rejects_provider_builtin_sdk_and_duplicate_collisions(self) -> None:
        tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        with self.assertRaises(NodeSdkCompositionError) as exc_info:
            self._prepare_default(
                tmp_path / "builtin",
                provider_args={"package_name": "fs"},
                index_ts=(
                    "import { increment } from "
                    '"../../_litai_providers/fs/.litai-provider/index.js";\n'
                    "export { increment };\n"
                ),
            )
        self.assertEqual(exc_info.exception.code, "node_sdk.provider_builtin_collision")

        with self.assertRaises(NodeSdkCompositionError) as exc_info:
            self._prepare_default(
                tmp_path / "sdkname",
                package_name="counter-lib",
            )
        self.assertEqual(
            exc_info.exception.code, "node_sdk.provider_sdk_name_collision"
        )

        with self.assertRaises(NodeSdkCompositionError) as exc_info:
            self._prepare_default(
                tmp_path / "dup",
                extra_providers=({"package_name": "Counter-Lib"},),
            )
        self.assertEqual(exc_info.exception.code, "node_sdk.provider_name_collision")

    def test_rejects_blob_substitution_source_drift_and_tarball_tampering(
        self,
    ) -> None:
        tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        prepared, blobs, node, npm, tsc = self._prepare_default(tmp_path / "base")
        object_root = tmp_path / "objects"
        object_root.mkdir()

        # 1. Provider blob substitution fails closed
        bad_blobs = {k: v + b"corrupt" for k, v in blobs.items()}
        with self.assertRaises(NodeSdkCompositionError) as exc_info:
            materialize_and_pack_node_sdk(
                prepared,
                object_root=object_root,
                read_blob=lambda blob: bad_blobs[blob.identity],
                node_toolchain=node,
                typescript_toolchain=tsc,
                npm_toolchain=npm,
            )
        self.assertEqual(exc_info.exception.code, "node_sdk.provider_drifted")

        # 2. Normal pack succeeds
        result, tarball_path = materialize_and_pack_node_sdk(
            prepared,
            object_root=object_root,
            read_blob=lambda blob: blobs[blob.identity],
            node_toolchain=node,
            typescript_toolchain=tsc,
            npm_toolchain=npm,
        )
        original_tgz = tarball_path.read_bytes()

        # 3. Tarball tamper checks: extra/omitted file, .d.ts, leaked node_modules
        def _repack(mutator) -> bytes:
            entries: dict[str, bytes] = {}
            with tarfile.open(fileobj=io.BytesIO(original_tgz), mode="r:gz") as archive:
                for member in archive.getmembers():
                    if member.isfile():
                        f = archive.extractfile(member)
                        self.assertIsNotNone(f)
                        assert f is not None
                        entries[member.name] = f.read()
            mutator(entries)
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w:gz") as out:
                for name, data in sorted(entries.items()):
                    info = tarfile.TarInfo(name=name)
                    info.size = len(data)
                    info.mode = 0o644
                    out.addfile(info, io.BytesIO(data))
            return buf.getvalue()

        def _add_extra(entries: dict[str, bytes]) -> None:
            entries["package/extra.js"] = b"module.exports = {};\n"

        def _omit_file(entries: dict[str, bytes]) -> None:
            entries.pop("package/dist/esm/index.d.ts")

        def _leak_nm(entries: dict[str, bytes]) -> None:
            entries["package/node_modules/evil/index.js"] = b"module.exports = {};\n"

        def _mutate_provider_dts(entries: dict[str, bytes]) -> None:
            entries[
                "package/_litai_providers/counter-lib/.litai-provider/index.d.ts"
            ] = b"export declare const increment: any;\n"

        for mutator in (_add_extra, _omit_file, _leak_nm, _mutate_provider_dts):
            tampered = _repack(mutator)
            with self.assertRaises(NodeSdkCompositionError):
                verify_node_sdk_tarball(prepared.plan, result, tampered)
            # Even with forged tarball_blob, inventory/content checks reject.
            forged_result = replace(
                result,
                tarball_blob=BlobRef(
                    hashlib.sha256(tampered).hexdigest(),
                    len(tampered),
                    media_type="application/gzip",
                ),
            )
            with self.assertRaises(NodeSdkCompositionError):
                verify_node_sdk_tarball(prepared.plan, forged_result, tampered)

        # 4. Mutate consumer source -> live input drift refuses cache reuse!
        (prepared.source_root / "source" / "index.ts").write_text(
            "// mutated after prepare\nexport const x: number = 1;\n", encoding="utf-8"
        )
        with self.assertRaises(NodeSdkCompositionError) as exc_info:
            materialize_and_pack_node_sdk(
                prepared,
                object_root=object_root,
                read_blob=lambda blob: blobs[blob.identity],
                node_toolchain=node,
                typescript_toolchain=tsc,
                npm_toolchain=npm,
            )
        self.assertEqual(exc_info.exception.code, "node_sdk.source_drifted")

    def test_weakened_any_declaration_fails_relocated_consumer_acceptance(self) -> None:
        tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        prepared, blobs, node, npm, tsc = self._prepare_default(
            tmp_path / "weak",
            package_name="@acme/weak-sdk",
            provider_args={
                "symbols": ("increment",),
                "files": (
                    DirectoryExportFile(
                        path="index.js",
                        content=(
                            b'"use strict";\n'
                            b"exports.increment = function increment(n) {\n"
                            b"  return n + 1;\n"
                            b"};\n"
                        ),
                        mode=0o644,
                    ),
                    DirectoryExportFile(
                        path="index.d.ts",
                        content=b"export declare function increment(n: any): any;\n",
                        mode=0o644,
                    ),
                ),
            },
            index_ts=(
                "import { increment } from "
                '"../../_litai_providers/counter-lib/.litai-provider/index.js";\n'
                "export const addOne = increment;\n"
            ),
        )
        object_root = tmp_path / "weak-obj"
        object_root.mkdir()
        _result, tgz_path = materialize_and_pack_node_sdk(
            prepared,
            object_root=object_root,
            read_blob=lambda blob: blobs[blob.identity],
            node_toolchain=node,
            typescript_toolchain=tsc,
            npm_toolchain=npm,
        )
        with self.assertRaises(NodeSdkCompositionError) as exc_info:
            verify_relocated_node_sdk_consumer(
                package_name="@acme/weak-sdk",
                tarball_bytes=tgz_path.read_bytes(),
                node_toolchain=node,
                typescript_toolchain=tsc,
                cjs_runtime_script=(
                    'const { addOne } = require("@acme/weak-sdk");\n'
                    "if (addOne(1) !== 2) process.exit(1);\n"
                ),
                esm_runtime_script=(
                    'import { addOne } from "@acme/weak-sdk";\n'
                    "if (addOne(1) !== 2) process.exit(1);\n"
                ),
                valid_cts_source=(
                    'import sdk = require("@acme/weak-sdk");\n'
                    "const n: number = sdk.addOne(1); void n;\n"
                ),
                valid_mts_source=(
                    'import { addOne } from "@acme/weak-sdk";\n'
                    "const n: number = addOne(1); void n;\n"
                ),
                invalid_cts_source=(
                    'import sdk = require("@acme/weak-sdk");\n'
                    'const n: number = sdk.addOne("not-a-number"); void n;\n'
                ),
                invalid_mts_source=(
                    'import { addOne } from "@acme/weak-sdk";\n'
                    'const n: number = addOne("not-a-number"); void n;\n'
                ),
            )
        self.assertEqual(
            exc_info.exception.code, "node_sdk.relocated_ts_invalid_accepted"
        )

    def test_retained_registry_collision_with_sealed_provider_rejected(self) -> None:
        tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        node, npm, _tsc = self._toolchains()
        reg_root = tmp_path / "reg-collision"
        reg_root.mkdir()
        pkg_bytes = canonical_json_bytes(
            {
                "name": "retained-sdk",
                "version": "1.0.0",
                "dependencies": {"counter-lib": "1.0.0"},
            }
        )
        lock_bytes = canonical_json_bytes(
            {
                "name": "retained-sdk",
                "version": "1.0.0",
                "lockfileVersion": 3,
                "requires": True,
                "packages": {
                    "": {
                        "name": "retained-sdk",
                        "version": "1.0.0",
                        "dependencies": {"counter-lib": "1.0.0"},
                    },
                    "node_modules/counter-lib": {
                        "version": "1.0.0",
                        "resolved": (
                            "https://registry.npmjs.org/counter-lib/-/counter-lib-1.0.0.tgz"
                        ),
                        "integrity": "sha512-" + ("A" * 86) + "==",
                    },
                },
            }
        )
        (reg_root / "package.json").write_bytes(pkg_bytes)
        (reg_root / "package-lock.json").write_bytes(lock_bytes)
        nm_pkg = reg_root / "node_modules" / "counter-lib"
        nm_pkg.mkdir(parents=True)
        (nm_pkg / "package.json").write_bytes(
            canonical_json_bytes(
                {"name": "counter-lib", "version": "1.0.0", "main": "index.js"}
            )
        )
        (nm_pkg / "index.js").write_text("module.exports = {};\n", encoding="utf-8")

        target = StandardNpmTarget(
            component_revision=canonical_identity({"c": "retained"}),
            packaging_flavor_revision_identity=canonical_identity({"f": "npm"}),
            packaging_profile_identity=canonical_identity({"p": "npm"}),
            build_system_resolver_identity=canonical_identity({"r": "npm"}),
            build_system_toolchain_identity=canonical_identity({"t": npm.identity}),
            node_toolchain_identity=canonical_identity({"n": node.identity}),
            manifest="package.json",
            lockfile="package-lock.json",
            npm_command=npm.command,
        )
        authority = load_npm_source_authority(reg_root, target)

        with self.assertRaises(NodeSdkCompositionError) as exc_info:
            self._prepare_default(
                tmp_path / "collide",
                registry_authority=authority,
                registry_node_modules=reg_root / "node_modules",
                registry_manifest_bytes=pkg_bytes,
                registry_lockfile_bytes=lock_bytes,
            )
        self.assertEqual(
            exc_info.exception.code, "node_sdk.provider_registry_collision"
        )


if __name__ == "__main__":
    unittest.main()
