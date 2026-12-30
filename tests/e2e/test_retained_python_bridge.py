"""End-to-end public CLI lifecycle and negative drift tests for ADR 0061.

Exercises a real retained Python consumer consuming a real multi-module native
Python library child via admitted committed-source-cache artifacts through:
  - read-only `litai project retained-python check` (zero writes/exec/imports)
  - transactional `litai project retained-python materialize` (foreign-file safety)
  - prospective `litai project retained-python admit --prospective`
  - acknowledged `litai project retained-python retire`
  - post-retirement `litai project retained-python admit`
  - full public `litai project test-receipt run-retained` / `update` / `require-current`
  - offline repeat with hostile ambient PYTHONPATH shadow + canary
  - comprehensive negative drift, shadowing, wrong-result, zero-test, shared-ownership,
    rollback, interpreter mismatch, and remote worker refusal tests.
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
from pathlib import Path
from unittest import mock

from literate_ai.adapters.authority import FileAuthorityProjectionStore
from literate_ai.adapters.cache.filesystem import FileSystemSourceCache
from literate_ai.adapters.conversion_authority import register_native_project
from literate_ai.adapters.dependencies import build_cyclonedx_bom
from literate_ai.adapters.project_initialization import (
    detect_repo_flavors,
    host_platform_selector,
)
from literate_ai.adapters.retained_harness_receipts import (
    RetainedHarnessReceiptError,
    run_retained_harness_receipt,
)
from literate_ai.adapters.retained_python_authority import (
    RETAINED_PYTHON_BRIDGE_FILE,
    RETAINED_PYTHON_WORKSPACE_PLAN_FILE,
    RetainedPythonBridgeError,
    reopen_retained_python_bridge,
)
from literate_ai.adapters.retained_python_runtime import current_interpreter_spec
from literate_ai.cli import main
from literate_ai.contracts import (
    CYCLONEDX_SOURCE_SBOM_PATH,
    AcceptedSourceCacheEntry,
    AcceptedSourceDerivation,
    BlobRef,
    CachedSourceFile,
    ContentIdentity,
    CycloneDxLifecycle,
    CycloneDxManagedComponent,
    CycloneDxManagedGraph,
    ExecutionRequirements,
    ExecutionWorker,
    ExecutionWorkerCatalog,
    ExecutionWorkerKind,
    LibraryImportSurface,
    ManagedComponentKind,
    ProjectInitializationOrigin,
    RepositoryBuildCommand,
    SourceCacheModelBinding,
    SourceDerivationCacheKey,
    canonical_identity,
    canonical_json_bytes,
    component_bom_ref,
    generated_source_tree_identity,
)
from literate_ai.contracts.authority import (
    ComponentAuthorityProjection,
    ComponentAuthorityState,
    ComponentAuthorityTransition,
    ComponentGenerationClosure,
)
from literate_ai.contracts.executable_components.commands import (
    LibraryCapabilityImport,
)
from literate_ai.contracts.retained_python import (
    RetainedPythonBridgeBinding,
    RetainedPythonFileDelta,
    RetainedPythonInterpreterSpec,
    RetainedPythonProviderBinding,
    RetainedPythonSourceRetirement,
    RetainedPythonWorkspacePlan,
)
from literate_ai.projects import ProjectConfigurationStore, load_project
from tests.support.fixtures_test_project_agent_development_workflow import _definition
from tests.support.root_parent_adapter import (
    RootParentProjectInitializationAdapter as FilesystemProjectInitializationAdapter,
)

_CONSUMER_LEGACY_MATH = """\"\"\"Legacy inline math module.\"\"\"


def affine_scale(value: float, factor: float, offset: float) -> float:
    return value * factor + offset


def weighted_mean(values: list[float], weights: list[float]) -> float:
    total_w = sum(weights)
    if total_w == 0:
        raise ValueError("weights must sum to non-zero")
    return sum(v * w for v, w in zip(values, weights, strict=True)) / total_w
"""

_CONSUMER_ENGINE_BEFORE = """\"\"\"Consumer calculation engine (pre-migration).\"\"\"

from calcapp.legacy_math import affine_scale, weighted_mean


def score_batch(values: list[float], weights: list[float]) -> float:
    mean = weighted_mean(values, weights)
    return affine_scale(mean, 2.0, 5.0)
"""

_CONSUMER_ENGINE_AFTER = """\"\"\"Consumer engine using mathlib.\"\"\"

from mathlib.algebra import affine_scale
from mathlib.stats import weighted_mean


def score_batch(values: list[float], weights: list[float]) -> float:
    mean = weighted_mean(values, weights)
    return affine_scale(mean, 2.0, 5.0)
"""

_CONSUMER_TEST_SUITE = """import json
import unittest
from calcapp.engine import score_batch


class EngineTests(unittest.TestCase):
    def test_score_batch_exact_result(self) -> None:
        # weighted_mean([10, 20], [1, 3]) = 17.5 -> 17.5 * 2 + 5 = 40.0
        self.assertAlmostEqual(score_batch([10.0, 20.0], [1.0, 3.0]), 40.0)

    def test_score_batch_uniform_weights(self) -> None:
        # weighted_mean([2, 4, 6], [1, 1, 1]) = 4.0 -> 4.0 * 2 + 5 = 13.0
        self.assertAlmostEqual(score_batch([2.0, 4.0, 6.0], [1.0, 1.0, 1.0]), 13.0)

    def test_stdlib_still_works(self) -> None:
        self.assertEqual(json.loads('{"ok": true}')["ok"], True)


if __name__ == "__main__":
    unittest.main()
"""

_PROVIDER_ALGEBRA_GOOD = """\"\"\"Qualified mathlib.algebra module.\"\"\"


def affine_scale(value: float, factor: float, offset: float) -> float:
    return value * factor + offset
"""

_PROVIDER_ALGEBRA_WRONG = """\"\"\"Broken mathlib.algebra returning wrong results.\"\"\"


def affine_scale(value: float, factor: float, offset: float) -> float:
    return -9999.0
"""

_PROVIDER_STATS_GOOD = """\"\"\"Qualified mathlib.stats module.\"\"\"


def weighted_mean(values: list[float], weights: list[float]) -> float:
    total_w = sum(weights)
    if total_w == 0:
        raise ValueError("weights must sum to non-zero")
    return sum(v * w for v, w in zip(values, weights, strict=True)) / total_w
"""


def _origin() -> ProjectInitializationOrigin:
    return ProjectInitializationOrigin(
        repository_url="ssh://git.example.test/operator/literate-ai.git",
        git_revision="c" * 40,
        distribution_name="literate-ai",
        distribution_version="1.5.0",
    )


def _adapter() -> FilesystemProjectInitializationAdapter:
    return FilesystemProjectInitializationAdapter(
        initialization_origin_provider=_origin,
        standard_binding_provider=lambda: None,
    )


def _selectors(target: Path) -> tuple[str, ...]:
    return (
        *(f"+{selector}" for selector in detect_repo_flavors(target)),
        host_platform_selector(),
    )


def _invoke(*arguments: str) -> tuple[int, dict[str, object]]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    status = main(arguments, stdout=stdout, stderr=stderr)
    raw = stdout.getvalue() if status == 0 else stderr.getvalue()
    payload = json.loads(raw)
    if (
        status == 0
        and isinstance(payload, dict)
        and isinstance(payload.get("result"), dict)
    ):
        return status, payload["result"]
    return status, payload


def _blob(data: bytes, media_type: str = "application/octet-stream") -> BlobRef:
    return BlobRef(
        digest=hashlib.sha256(data).hexdigest(),
        size=len(data),
        media_type=media_type,
    )


def _id(seed: str) -> ContentIdentity:
    return canonical_identity({"seed": seed})


def _write_legacy_python_consumer(target: Path) -> None:
    target.mkdir(parents=True)
    (target / "calcapp").mkdir()
    (target / "tests").mkdir()
    (target / "calcapp" / "__init__.py").write_text("", encoding="utf-8", newline="\n")
    (target / "calcapp" / "legacy_math.py").write_text(
        _CONSUMER_LEGACY_MATH, encoding="utf-8", newline="\n"
    )
    (target / "calcapp" / "engine.py").write_text(
        _CONSUMER_ENGINE_BEFORE, encoding="utf-8", newline="\n"
    )
    (target / "tests" / "__init__.py").write_text("", encoding="utf-8", newline="\n")
    (target / "tests" / "test_engine.py").write_text(
        _CONSUMER_TEST_SUITE, encoding="utf-8", newline="\n"
    )
    (target / "Makefile").write_text(
        "test:\n\tpython3 -m unittest discover -s tests -v\n",
        encoding="utf-8",
        newline="\n",
    )


def _publish_qualified_python_child(
    consumer_root: Path,
    *,
    child_name: str = "mathlib",
    algebra_source: str = _PROVIDER_ALGEBRA_GOOD,
    stats_source: str = _PROVIDER_STATS_GOOD,
    qualified: bool = True,
) -> dict[str, object]:
    """Create, register, qualify, and publish a committed-cache Python library child."""

    child_root = consumer_root / "litai" / ".literate" / "native-projects" / child_name
    ProjectConfigurationStore(child_root).create(_definition(project_id=child_name))
    register_native_project(load_project(consumer_root), child_root)

    comp_rev = _id(f"{child_name}:comp-rev")
    verifier_id = _id(f"{child_name}:verifier")
    policy_id = _id(f"{child_name}:policy")
    qual_id = _id(f"{child_name}:qualification")
    coordinate = f"component://native/{child_name}"

    cache_root = child_root / "generated" / "committed-source-cache"
    cache = FileSystemSourceCache("project-committed", cache_root, writable=True)
    cas = cache.cas

    root_ref = component_bom_ref(comp_rev)
    managed_graph = CycloneDxManagedGraph(
        root_ref,
        (
            CycloneDxManagedComponent(
                root_ref,
                ManagedComponentKind.ROOT,
                comp_rev,
                coordinate,
                "1.0.0",
                (),
            ),
        ),
        (),
        _id(f"{child_name}:composition"),
    )
    source_sbom_bytes, source_sbom_binding = build_cyclonedx_bom(
        lifecycle=CycloneDxLifecycle.SOURCE,
        managed_graph=managed_graph,
    )
    resolved_sbom_bytes, resolved_sbom_binding = build_cyclonedx_bom(
        lifecycle=CycloneDxLifecycle.RESOLVED,
        managed_graph=managed_graph,
        source_bom=source_sbom_bytes,
    )
    files: dict[str, bytes] = {
        CYCLONEDX_SOURCE_SBOM_PATH: source_sbom_bytes,
        f"source/{child_name}/__init__.py": b"",
        f"source/{child_name}/algebra.py": algebra_source.encode("utf-8"),
        f"source/{child_name}/stats.py": stats_source.encode("utf-8"),
    }
    source_files = tuple(
        CachedSourceFile(
            path,
            cas.put_bytes(
                content,
                media_type=(
                    "application/vnd.cyclonedx+json"
                    if path == CYCLONEDX_SOURCE_SBOM_PATH
                    else "text/x-python"
                ),
            ),
        )
        for path, content in sorted(files.items())
    )
    source_sbom = next(
        item.blob for item in source_files if item.path == CYCLONEDX_SOURCE_SBOM_PATH
    )
    resolved_sbom = cas.put_bytes(
        resolved_sbom_bytes, media_type="application/vnd.cyclonedx+json"
    )
    source_tree_id = ContentIdentity.parse_uri(generated_source_tree_identity(files))

    cache_key = SourceDerivationCacheKey(
        recipe_identity=_id(f"{child_name}:recipe"),
        execution_plan_identity=_id(f"{child_name}:plan"),
        coding_cli_tool_binding_identity=_id(f"{child_name}:tool"),
        model_binding=SourceCacheModelBinding("test-provider", "model-a"),
        request_identity=_id(f"{child_name}:request"),
    )

    def _ev(kind: str) -> BlobRef:
        return cas.put_manifest(
            {"schema": f"urn:literate-ai:schema:v1:{kind}-evidence", "kind": kind}
        )

    gen_tests_ev = _ev("generated-test")
    build_ev = _ev("build")
    test_ev = _ev("test")
    accept_ev = _ev("acceptance")
    prov_ev = _ev("provenance")
    qual_id = ContentIdentity.parse_uri(accept_ev.identity)

    derivation = AcceptedSourceDerivation(
        cache_key=cache_key,
        component_lock_identity=managed_graph.resolved_graph_identity,
        source_tree_identity=source_tree_id,
        managed_sbom_graph_identity=managed_graph.identity,
        source_sbom_identity=source_sbom_binding.bom_identity,
        resolved_sbom_identity=resolved_sbom_binding.bom_identity,
        source_sbom_binding=source_sbom_binding,
        resolved_sbom_binding=resolved_sbom_binding,
        generated_test_suite_identity=ContentIdentity.parse_uri(gen_tests_ev.identity),
        build_evidence_identity=ContentIdentity.parse_uri(build_ev.identity),
        test_evidence_identity=ContentIdentity.parse_uri(test_ev.identity),
        acceptance_identity=qual_id,
        provenance_identity=ContentIdentity.parse_uri(prov_ev.identity),
    )
    entry = AcceptedSourceCacheEntry(
        derivation=derivation,
        source_files=source_files,
        managed_sbom_graph=managed_graph,
        source_sbom=source_sbom,
        resolved_sbom=resolved_sbom,
        generated_test_suite=gen_tests_ev,
        build_evidence=build_ev,
        test_evidence=test_ev,
        acceptance_evidence=accept_ev,
        provenance_evidence=prov_ev,
    )
    cache.publish(entry, caller_cas=cas)

    # Publish full legal authority projection history in FileAuthorityProjectionStore.
    store = FileAuthorityProjectionStore(child_root)
    prov_ref = _id(f"{child_name}:prov-ref")
    spec_set_id = _id(f"{child_name}:specs")
    step1 = ComponentAuthorityProjection(
        component_coordinate=coordinate,
        component_revision_identity=None,
        state=ComponentAuthorityState.SOURCE_AUTHORITATIVE,
        transition=ComponentAuthorityTransition.SOURCE_INVENTORY,
        source_snapshot_identity=source_tree_id,
        specification_set_identity=None,
        target_lock_identity=None,
        generation_closure=None,
        verifier_identity=None,
        policy_identity=None,
        evidence_identities=(_id(f"{child_name}:inventory"),),
        provenance_reference_identity=prov_ref,
        prior_projection_identity=None,
    )
    store.append(step1)
    if qualified:
        step2 = ComponentAuthorityProjection(
            component_coordinate=coordinate,
            component_revision_identity=comp_rev,
            state=ComponentAuthorityState.SPEC_ASSISTED,
            transition=ComponentAuthorityTransition.SPEC_DERIVATION,
            source_snapshot_identity=source_tree_id,
            specification_set_identity=spec_set_id,
            target_lock_identity=None,
            generation_closure=None,
            verifier_identity=None,
            policy_identity=None,
            evidence_identities=(_id(f"{child_name}:spec-derivation"),),
            provenance_reference_identity=prov_ref,
            prior_projection_identity=step1.identity,
        )
        store.append(step2)
        step3 = ComponentAuthorityProjection(
            component_coordinate=coordinate,
            component_revision_identity=comp_rev,
            state=ComponentAuthorityState.DERIVED_SOURCE_RETAINED,
            transition=ComponentAuthorityTransition.HUMAN_ACCEPTANCE,
            source_snapshot_identity=source_tree_id,
            specification_set_identity=spec_set_id,
            target_lock_identity=None,
            generation_closure=None,
            verifier_identity=None,
            policy_identity=None,
            evidence_identities=(_id(f"{child_name}:human-acceptance"),),
            provenance_reference_identity=prov_ref,
            prior_projection_identity=step2.identity,
        )
        store.append(step3)
        step4 = ComponentAuthorityProjection(
            component_coordinate=coordinate,
            component_revision_identity=comp_rev,
            state=ComponentAuthorityState.REGENERATIVELY_QUALIFIED_FUNGIBLE,
            transition=ComponentAuthorityTransition.REGENERATIVE_QUALIFICATION,
            source_snapshot_identity=source_tree_id,
            specification_set_identity=spec_set_id,
            target_lock_identity=_id(f"{child_name}:lock"),
            generation_closure=ComponentGenerationClosure(
                flavor_set_identity=_id(f"{child_name}:flavors"),
                skill_set_identity=_id(f"{child_name}:skills"),
                workflow_identity=_id(f"{child_name}:workflow"),
                routing_policy_identity=_id(f"{child_name}:routing"),
                promotion_input_audit_identity=_id(f"{child_name}:audit"),
                promotion_tree_identity=source_tree_id,
                qualification_evidence_identity=qual_id,
            ),
            verifier_identity=verifier_id,
            policy_identity=policy_id,
            evidence_identities=(qual_id,),
            provenance_reference_identity=prov_ref,
            prior_projection_identity=step3.identity,
        )
        store._append(step4, qualification_authorized=True)
        projection = step4
    else:
        projection = step1

    iface_alg = _id(f"{child_name}:iface:algebra")
    iface_stats = _id(f"{child_name}:iface:stats")
    import_surface = LibraryImportSurface(
        language="python",
        package=child_name,
        capabilities=(
            LibraryCapabilityImport(
                capability=f"{child_name}-algebra",
                interface_identity=iface_alg,
                module=f"{child_name}.algebra",
                symbols=("affine_scale",),
            ),
            LibraryCapabilityImport(
                capability=f"{child_name}-stats",
                interface_identity=iface_stats,
                module=f"{child_name}.stats",
                symbols=("weighted_mean",),
            ),
        ),
    )
    binding = RetainedPythonProviderBinding(
        provider_project_id=child_name,
        provider_path=f"litai/.literate/native-projects/{child_name}",
        component_revision=comp_rev,
        import_surface=import_surface,
        public_interface_identities=tuple(
            sorted((iface_alg, iface_stats), key=lambda item: item.uri)
        ),
        artifact_kind="committed-cache",
        package_root=f".litai-py-pkgs/{child_name}",
        source_prefix="source",
        qualification_identity=qual_id,
        verifier_identity=verifier_id,
        policy_identity=policy_id,
        authority_projection_identity=projection.identity,
        cache_entry_identity=entry.identity,
        source_tree_identity=source_tree_id,
    )
    return {
        "child_root": child_root,
        "cache": cache,
        "entry": entry,
        "projection": projection,
        "store": store,
        "provider_binding": binding,
    }


def _write_bridge_files(
    consumer_root: Path,
    provider_bindings: tuple[RetainedPythonProviderBinding, ...],
    *,
    plan_dir: Path | None = None,
    prospective_retired_paths: tuple[str, ...] = ("calcapp/legacy_math.py",),
    prospective_file_deltas: tuple[RetainedPythonFileDelta, ...] | None = None,
    interpreter: RetainedPythonInterpreterSpec | None = None,
    minimum_test_count: int = 3,
) -> tuple[RetainedPythonWorkspacePlan, RetainedPythonBridgeBinding, Path, Path]:
    project = load_project(consumer_root)
    inventory = json.loads(
        (consumer_root / "litai" / ".literate" / "harness-inventory.json").read_text(
            "utf-8"
        )
    )
    if prospective_file_deltas is None:
        prospective_file_deltas = (
            RetainedPythonFileDelta(
                path="calcapp/engine.py",
                before=_blob(_CONSUMER_ENGINE_BEFORE.encode("utf-8")),
                after=_blob(_CONSUMER_ENGINE_AFTER.encode("utf-8")),
            ),
        )
    plan = RetainedPythonWorkspacePlan(
        importer_project_id=project.definition.project_id,
        implementation_root="litai/components/legacy-project-wrapper/implementation",
        wrapper_component="litai/components/legacy-project-wrapper",
        harness_inventory_identity=canonical_identity(inventory),
        source_scope_identity=canonical_identity(inventory["source_scope"]),
        artifact_source_mode="committed-cache",
        offline=True,
        interpreter=interpreter or current_interpreter_spec(),
        providers=provider_bindings,
        gates=(
            RepositoryBuildCommand(
                step_id="test",
                argv=("python3", "-m", "unittest", "discover", "-s", "tests", "-v"),
            ),
        ),
        prospective_retired_paths=prospective_retired_paths,
        prospective_file_deltas=prospective_file_deltas,
        minimum_test_count=minimum_test_count,
    )
    plan_bytes = canonical_json_bytes(plan.to_dict()) + b"\n"
    workspace_plan_rel = (
        project.context.framework_path(RETAINED_PYTHON_WORKSPACE_PLAN_FILE)
        .relative_to(project.root)
        .as_posix()
    )
    binding = RetainedPythonBridgeBinding(
        importer_project_id=project.definition.project_id,
        workspace_plan_path=workspace_plan_rel,
        workspace_plan=_blob(plan_bytes, "application/json"),
        workspace_plan_identity=plan.identity,
    )
    binding_bytes = canonical_json_bytes(binding.to_dict()) + b"\n"
    if plan_dir is None:
        plan_path = project.context.framework_path(RETAINED_PYTHON_WORKSPACE_PLAN_FILE)
        binding_path = project.context.framework_path(RETAINED_PYTHON_BRIDGE_FILE)
    else:
        plan_dir.mkdir(parents=True, exist_ok=True)
        plan_path = plan_dir / "workspace-plan.json"
        binding_path = plan_dir / "bridge-binding.json"
    plan_path.write_bytes(plan_bytes)
    binding_path.write_bytes(binding_bytes)
    return plan, binding, binding_path, plan_path


class RetainedPythonBridgeE2ETests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.template = Path(temporary.name).resolve() / "calcapp-project"
        _write_legacy_python_consumer(cls.template)
        _adapter().initialize(
            cls.template,
            flavor_selectors=_selectors(cls.template),
            source_intelligence_provider="none",
            convert=True,
        )

    def _fresh_consumer(self, workdir: Path) -> Path:
        dest = workdir / "calcapp-project"
        shutil.copytree(self.template, dest, symlinks=True)
        return dest

    def test_full_public_lifecycle_prospective_retire_admit_and_receipts(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workdir = Path(tmp).resolve()
            consumer = self._fresh_consumer(workdir)
            impl = consumer / "litai/components/legacy-project-wrapper/implementation"
            provider_info = _publish_qualified_python_child(consumer)

            # Stage binding/plan outside .literate before retirement.
            staging_dir = workdir / "staging"
            plan, binding, binding_path, plan_path = _write_bridge_files(
                consumer,
                (provider_info["provider_binding"],),
                plan_dir=staging_dir,
            )
            delta_dir = workdir / "deltas"
            (delta_dir / "calcapp").mkdir(parents=True)
            (delta_dir / "calcapp" / "engine.py").write_bytes(
                _CONSUMER_ENGINE_AFTER.encode("utf-8")
            )

            # 1. Read-only `check`: zero writes, zero subprocesses!
            with mock.patch.object(
                subprocess, "Popen", side_effect=AssertionError("check must not exec")
            ):
                status, check_payload = _invoke(
                    "project",
                    "retained-python",
                    "check",
                    "--project",
                    str(consumer),
                    "--binding",
                    str(binding_path),
                    "--plan",
                    str(plan_path),
                    "--offline",
                )
            self.assertEqual(status, 0, check_payload)
            self.assertEqual(check_payload["state"], "verified")
            self.assertEqual(check_payload["artifact_source_mode"], "committed-cache")
            self.assertFalse(
                (consumer / "litai" / RETAINED_PYTHON_BRIDGE_FILE).exists()
            )

            # 2. Transactional materialize outside implementation/.
            mat_dir = workdir / "materialized"
            mat_dir.mkdir()
            (mat_dir / "foreign.txt").write_text("keep-me\n", encoding="utf-8")
            status, mat_payload = _invoke(
                "project",
                "retained-python",
                "materialize",
                "--project",
                str(consumer),
                "--binding",
                str(binding_path),
                "--plan",
                str(plan_path),
                "--destination",
                str(mat_dir),
                "--offline",
            )
            self.assertEqual(status, 0, mat_payload)
            self.assertTrue(
                (mat_dir / ".litai-py-pkgs/mathlib/mathlib/algebra.py").is_file()
            )
            self.assertEqual((mat_dir / "foreign.txt").read_text("utf-8"), "keep-me\n")

            # 3. Prospective `admit` refuses without --allow-host-execution.
            status, err = _invoke(
                "project",
                "retained-python",
                "admit",
                "--project",
                str(consumer),
                "--binding",
                str(binding_path),
                "--plan",
                str(plan_path),
                "--prospective",
                "--delta-blobs-dir",
                str(delta_dir),
            )
            self.assertNotEqual(status, 0)
            self.assertEqual(
                err["error"]["code"], "retained_python.execution_not_authorized"
            )

            # 4. Prospective `admit --prospective --allow-host-execution` succeeds
            #    WITHOUT modifying real consumer files!
            prospective_receipt_path = workdir / "prospective-receipt.json"
            status, admit_payload = _invoke(
                "project",
                "retained-python",
                "admit",
                "--project",
                str(consumer),
                "--binding",
                str(binding_path),
                "--plan",
                str(plan_path),
                "--prospective",
                "--allow-host-execution",
                "--delta-blobs-dir",
                str(delta_dir),
                "--receipt-out",
                str(prospective_receipt_path),
                "--offline",
            )
            self.assertEqual(status, 0, admit_payload)
            receipt_doc = admit_payload["receipt"]
            self.assertTrue(receipt_doc["prospective"])
            self.assertGreaterEqual(receipt_doc["test_count"], 3)
            origins = {
                item["module"]: item["resolved_origin"]
                for item in receipt_doc["import_origins"]
            }
            self.assertEqual(
                origins["mathlib.algebra"],
                ".litai-py-pkgs/mathlib/mathlib/algebra.py",
            )
            self.assertEqual(
                origins["mathlib.stats"],
                ".litai-py-pkgs/mathlib/mathlib/stats.py",
            )
            # Real consumer files are untouched after prospective run.
            self.assertTrue((impl / "calcapp/legacy_math.py").is_file())
            self.assertEqual(
                (impl / "calcapp/engine.py").read_text("utf-8"),
                _CONSUMER_ENGINE_BEFORE,
            )

            # 5. Retire refuses without --acknowledge-source-retirement.
            retirement = RetainedPythonSourceRetirement(
                importer_project_id=plan.importer_project_id,
                binding_identity=binding.identity,
                workspace_plan_identity=plan.identity,
                prospective_receipt_identity=ContentIdentity.parse_uri(
                    str(admit_payload["receipt_identity"])
                ),
                retired_paths=plan.prospective_retired_paths,
                file_deltas=plan.prospective_file_deltas,
            )
            retirement_path = workdir / "retirement.json"
            retirement_path.write_bytes(
                canonical_json_bytes(retirement.to_dict()) + b"\n"
            )
            status, err = _invoke(
                "project",
                "retained-python",
                "retire",
                "--project",
                str(consumer),
                "--binding",
                str(binding_path),
                "--plan",
                str(plan_path),
                "--retirement",
                str(retirement_path),
                "--prospective-receipt",
                str(prospective_receipt_path),
                "--delta-blobs-dir",
                str(delta_dir),
            )
            self.assertNotEqual(status, 0)
            self.assertEqual(
                err["error"]["code"], "retained_python.retirement_not_acknowledged"
            )
            self.assertTrue((impl / "calcapp/legacy_math.py").is_file())

            # 6. Execute acknowledged retire with --persist-binding.
            status, retire_payload = _invoke(
                "project",
                "retained-python",
                "retire",
                "--project",
                str(consumer),
                "--binding",
                str(binding_path),
                "--plan",
                str(plan_path),
                "--retirement",
                str(retirement_path),
                "--prospective-receipt",
                str(prospective_receipt_path),
                "--delta-blobs-dir",
                str(delta_dir),
                "--acknowledge-source-retirement",
                "--persist-binding",
            )
            self.assertEqual(status, 0, retire_payload)
            self.assertFalse((impl / "calcapp/legacy_math.py").exists())
            self.assertEqual(
                (impl / "calcapp/engine.py").read_text("utf-8"),
                _CONSUMER_ENGINE_AFTER,
            )
            # Generated library source was NEVER copied into authored implementation!
            self.assertFalse((impl / "mathlib").exists())

            # 7. Post-retirement admit using persisted bridge binding.
            status, post_admit = _invoke(
                "project",
                "retained-python",
                "admit",
                "--project",
                str(consumer),
                "--allow-host-execution",
                "--acknowledge-source-retirement",
                "--source-retirement-identity",
                retirement.identity.uri,
                "--offline",
            )
            self.assertEqual(status, 0, post_admit)
            self.assertFalse(post_admit["receipt"]["prospective"])
            self.assertEqual(
                post_admit["receipt"]["source_retirement_identity"],
                retirement.identity.to_dict(),
            )

            # 8. Public test-receipt run-retained + update + require-current
            #    with hostile ambient PYTHONPATH shadow injected.
            hostile_dir = workdir / "hostile-ambient"
            (hostile_dir / "mathlib").mkdir(parents=True)
            (hostile_dir / "mathlib" / "__init__.py").write_text(
                "raise RuntimeError('HOSTILE AMBIENT SHADOW LEAKED')\n",
                encoding="utf-8",
            )
            (hostile_dir / "mathlib" / "algebra.py").write_text(
                "def affine_scale(*a): raise RuntimeError('HOSTILE')\n",
                encoding="utf-8",
            )
            candidate_path = workdir / "receipt-candidate.json"
            evidence_path = workdir / "receipt-evidence.json"
            with mock.patch.dict(
                os.environ,
                {"PYTHONPATH": str(hostile_dir)},
                clear=False,
            ):
                status, run_payload = _invoke(
                    "project",
                    "test-receipt",
                    "run-retained",
                    str(candidate_path),
                    "--project",
                    str(consumer),
                    "--evidence",
                    str(evidence_path),
                    "--worker-id",
                    "local",
                )
            self.assertEqual(status, 0, run_payload)
            evidence_doc = json.loads(evidence_path.read_text("utf-8"))
            self.assertIn("python_bridge", evidence_doc)
            self.assertEqual(len(evidence_doc["python_bridge"]["import_origins"]), 2)

            status, update_payload = _invoke(
                "project",
                "test-receipt",
                "update",
                str(candidate_path),
                "--project",
                str(consumer),
            )
            self.assertEqual(status, 0, update_payload)

            status, current_payload = _invoke(
                "project",
                "test-receipt",
                "require-current",
                "--project",
                str(consumer),
            )
            self.assertEqual(status, 0, current_payload)

    def test_negative_drift_cache_projection_scope_shadowing_and_receipt_staleness(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workdir = Path(tmp).resolve()
            consumer = self._fresh_consumer(workdir)
            impl = consumer / "litai/components/legacy-project-wrapper/implementation"
            provider_info = _publish_qualified_python_child(consumer)

            # Perform direct post-retirement setup to test every drift axis cleanly.
            (impl / "calcapp/legacy_math.py").unlink()
            (impl / "calcapp/engine.py").write_text(
                _CONSUMER_ENGINE_AFTER, encoding="utf-8", newline="\n"
            )
            _write_bridge_files(
                consumer,
                (provider_info["provider_binding"],),
                prospective_retired_paths=("calcapp/legacy_math.py",),
                prospective_file_deltas=(),
            )

            # Produce a current retained receipt first.
            candidate_path = workdir / "cand.json"
            evidence_path = workdir / "evid.json"
            status, payload = _invoke(
                "project",
                "test-receipt",
                "run-retained",
                str(candidate_path),
                "--project",
                str(consumer),
                "--evidence",
                str(evidence_path),
                "--worker-id",
                "local",
            )
            self.assertEqual(status, 0, payload)
            status, payload = _invoke(
                "project",
                "test-receipt",
                "update",
                str(candidate_path),
                "--project",
                str(consumer),
            )
            self.assertEqual(status, 0, payload)

            # Drift 1: Consumer source mutation invalidates require-current.
            orig_engine = (impl / "calcapp/engine.py").read_bytes()
            try:
                (impl / "calcapp/engine.py").write_bytes(orig_engine + b"\n# drift\n")
                status, err = _invoke(
                    "project",
                    "test-receipt",
                    "require-current",
                    "--project",
                    str(consumer),
                )
                self.assertNotEqual(status, 0)
            finally:
                (impl / "calcapp/engine.py").write_bytes(orig_engine)

            # Drift 2: Committed-cache CAS tamper fails check and receipts.
            cache = provider_info["cache"]
            entry = provider_info["entry"]
            alg_sf = next(
                sf for sf in entry.source_files if sf.path.endswith("algebra.py")
            )
            blob_path = cache.cas.path_for(alg_sf.blob)
            orig_blob = blob_path.read_bytes()
            try:
                os.chmod(blob_path, 0o644)
                blob_path.write_bytes(orig_blob + b"# tampered\n")
                status, err = _invoke(
                    "project",
                    "retained-python",
                    "check",
                    "--project",
                    str(consumer),
                )
                self.assertNotEqual(status, 0)
                status, err = _invoke(
                    "project",
                    "test-receipt",
                    "require-current",
                    "--project",
                    str(consumer),
                )
                self.assertNotEqual(status, 0)
            finally:
                blob_path.write_bytes(orig_blob)

            # Drift 3: Unqualified / invalidated provider projection fails closed even
            #          though committed-cache bytes are completely valid!
            unqual_consumer = self._fresh_consumer(workdir / "unqual")
            unqual_info = _publish_qualified_python_child(
                unqual_consumer, qualified=False
            )
            _write_bridge_files(
                unqual_consumer,
                (unqual_info["provider_binding"],),
                prospective_retired_paths=(),
                prospective_file_deltas=(),
            )
            with self.assertRaises(RetainedPythonBridgeError) as ctx:
                reopen_retained_python_bridge(load_project(unqual_consumer))
            self.assertEqual(ctx.exception.code, "retained_python.provider_unqualified")

            # Drift 4: Consumer shadowing inside implementation/ fails closed.
            shadow_dir = impl / "mathlib"
            shadow_dir.mkdir()
            (shadow_dir / "__init__.py").write_text("", encoding="utf-8")
            (shadow_dir / "algebra.py").write_text(
                "def affine_scale(x, a, b): return 0\n", encoding="utf-8"
            )
            try:
                status, err = _invoke(
                    "project",
                    "retained-python",
                    "admit",
                    "--project",
                    str(consumer),
                    "--allow-host-execution",
                    "--acknowledge-source-retirement",
                )
                self.assertNotEqual(status, 0)
                self.assertEqual(
                    err["error"]["code"], "retained_python.consumer_shadowing"
                )
            finally:
                shutil.rmtree(shadow_dir)

            # Drift 5: Interpreter mismatch fails closed!
            bad_interp = RetainedPythonInterpreterSpec(
                implementation="cpython",
                major=3,
                minor=99,
                platform_system=current_interpreter_spec().platform_system,
                machine=current_interpreter_spec().machine,
            )
            staging_interp = workdir / "bad-interp"
            _p, _b, bp_interp, pp_interp = _write_bridge_files(
                consumer,
                (provider_info["provider_binding"],),
                plan_dir=staging_interp,
                prospective_retired_paths=(),
                prospective_file_deltas=(),
                interpreter=bad_interp,
            )
            status, err = _invoke(
                "project",
                "retained-python",
                "admit",
                "--project",
                str(consumer),
                "--binding",
                str(bp_interp),
                "--plan",
                str(pp_interp),
                "--allow-host-execution",
                "--acknowledge-source-retirement",
            )
            self.assertNotEqual(status, 0)
            self.assertEqual(
                err["error"]["code"], "retained_python.interpreter_mismatch"
            )

            # Drift 6: Harness inventory / source_scope drift fails closed!
            inv_path = consumer / "litai/.literate/harness-inventory.json"
            orig_inv = inv_path.read_bytes()
            try:
                tampered_inv = json.loads(orig_inv.decode("utf-8"))
                tampered_inv["source_scope"]["paths"].append("extra_unbound.py")
                inv_path.write_bytes(canonical_json_bytes(tampered_inv) + b"\n")
                status, err = _invoke(
                    "project",
                    "retained-python",
                    "check",
                    "--project",
                    str(consumer),
                )
                self.assertNotEqual(status, 0)
                self.assertEqual(
                    err["error"]["code"], "retained_python.inventory_drift"
                )
            finally:
                inv_path.write_bytes(orig_inv)

    def test_wrong_result_zero_tests_shared_ownership_rollback_and_remote_refusal(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workdir = Path(tmp).resolve()

            # 1. Wrong-result failure from sealed committed-cache library fails closed!
            wrong_consumer = self._fresh_consumer(workdir / "wrong")
            wrong_info = _publish_qualified_python_child(
                wrong_consumer, algebra_source=_PROVIDER_ALGEBRA_WRONG
            )
            delta_dir = workdir / "deltas"
            (delta_dir / "calcapp").mkdir(parents=True)
            (delta_dir / "calcapp" / "engine.py").write_bytes(
                _CONSUMER_ENGINE_AFTER.encode("utf-8")
            )
            _p, _b, bp, pp = _write_bridge_files(
                wrong_consumer,
                (wrong_info["provider_binding"],),
                plan_dir=workdir / "wrong-stage",
            )
            status, err = _invoke(
                "project",
                "retained-python",
                "admit",
                "--project",
                str(wrong_consumer),
                "--binding",
                str(bp),
                "--plan",
                str(pp),
                "--prospective",
                "--allow-host-execution",
                "--delta-blobs-dir",
                str(delta_dir),
            )
            self.assertNotEqual(status, 0)
            self.assertEqual(
                err["error"]["code"], "retained_python.consumer_gate_failed"
            )

            # 2. Shared-ownership refusal: cannot retire cited Makefile.
            shared_consumer = self._fresh_consumer(workdir / "shared")
            shared_info = _publish_qualified_python_child(shared_consumer)
            shared_plan, shared_binding, s_bp, s_pp = _write_bridge_files(
                shared_consumer,
                (shared_info["provider_binding"],),
                plan_dir=workdir / "shared-stage",
                prospective_retired_paths=("Makefile",),
                prospective_file_deltas=(),
            )
            # Build a matching prospective receipt for the source tree
            # to prove retirement itself enforces shared-ownership refusal!
            from literate_ai.adapters.harness_inventory import observe_retained_tree
            from literate_ai.contracts.retained_python import (
                RetainedPythonBridgeReceipt,
                RetainedPythonImportOriginObservation,
            )

            s_impl = (
                shared_consumer
                / "litai/components/legacy-project-wrapper/implementation"
            )
            s_inv = json.loads(
                (shared_consumer / "litai/.literate/harness-inventory.json").read_text(
                    "utf-8"
                )
            )
            s_tree_id = ContentIdentity.parse_uri(
                str(
                    observe_retained_tree(s_impl, s_inv["source_scope"])["source_tree"][
                        "identity"
                    ]
                )
            )
            s_receipt = RetainedPythonBridgeReceipt(
                importer_project_id=shared_plan.importer_project_id,
                binding_identity=shared_binding.identity,
                workspace_plan_identity=shared_plan.identity,
                consumer_source_tree_identity=s_tree_id,
                provider_materialization_identity=_id("mat"),
                interpreter_observation_identity=_id("interp"),
                import_origins=(
                    RetainedPythonImportOriginObservation(
                        provider_project_id="mathlib",
                        package_root=".litai-py-pkgs/mathlib",
                        module="mathlib.algebra",
                        resolved_origin=".litai-py-pkgs/mathlib/mathlib/algebra.py",
                        origin_sha256="a" * 64,
                    ),
                ),
                executed_stages=("test",),
                test_count=3,
                prospective=True,
            )
            s_receipt_path = workdir / "shared-receipt.json"
            s_receipt_path.write_bytes(
                canonical_json_bytes(s_receipt.to_dict()) + b"\n"
            )
            s_retirement = RetainedPythonSourceRetirement(
                importer_project_id=shared_plan.importer_project_id,
                binding_identity=shared_binding.identity,
                workspace_plan_identity=shared_plan.identity,
                prospective_receipt_identity=s_receipt.identity,
                retired_paths=("Makefile",),
            )
            s_ret_path = workdir / "shared-retirement.json"
            s_ret_path.write_bytes(canonical_json_bytes(s_retirement.to_dict()) + b"\n")
            status, err = _invoke(
                "project",
                "retained-python",
                "retire",
                "--project",
                str(shared_consumer),
                "--binding",
                str(s_bp),
                "--plan",
                str(s_pp),
                "--retirement",
                str(s_ret_path),
                "--prospective-receipt",
                str(s_receipt_path),
                "--acknowledge-source-retirement",
            )
            self.assertNotEqual(status, 0)
            self.assertEqual(
                err["error"]["code"], "retained_python.shared_ownership_conflict"
            )
            self.assertTrue((s_impl / "Makefile").is_file())

            # 3. Occupied destination refuses and preserves foreign file.
            mat_dest = workdir / "mat-occupied"
            (mat_dest / ".litai-py-pkgs/mathlib").mkdir(parents=True)
            (mat_dest / ".litai-py-pkgs/mathlib/foreign.py").write_text(
                "FOREIGN = True\n", encoding="utf-8"
            )
            status, err = _invoke(
                "project",
                "retained-python",
                "materialize",
                "--project",
                str(shared_consumer),
                "--binding",
                str(s_bp),
                "--plan",
                str(s_pp),
                "--destination",
                str(mat_dest),
            )
            self.assertNotEqual(status, 0)
            self.assertEqual(
                err["error"]["code"], "retained_python.destination_occupied"
            )
            self.assertEqual(
                (mat_dest / ".litai-py-pkgs/mathlib/foreign.py").read_text("utf-8"),
                "FOREIGN = True\n",
            )

            # 4. Remote worker refuses BEFORE SSH dispatch when Python bridge is active!
            remote_consumer = self._fresh_consumer(workdir / "remote")
            remote_info = _publish_qualified_python_child(remote_consumer)
            _write_bridge_files(
                remote_consumer,
                (remote_info["provider_binding"],),
                prospective_retired_paths=(),
                prospective_file_deltas=(),
            )
            worker = ExecutionWorker(
                "remote-linux",
                ExecutionWorkerKind.SSH,
                endpoint="builder@worker.example.test",
                workspace="~/literate-ai",
                requirements=ExecutionRequirements(os_family="linux"),
            )
            catalog = ExecutionWorkerCatalog((worker,))
            with (
                mock.patch(
                    "literate_ai.adapters.retained_harness_receipts."
                    "RetainedHarnessSshExecutor",
                    side_effect=AssertionError("remote SSH must not be invoked"),
                ),
                self.assertRaises(RetainedHarnessReceiptError) as ctx,
            ):
                run_retained_harness_receipt(
                    load_project(remote_consumer),
                    candidate_path=workdir / "remote-cand.json",
                    evidence_path=workdir / "remote-evid.json",
                    worker_id="remote-linux",
                    timeout_seconds=60,
                    execution_worker=worker,
                    worker_catalog_identity=catalog.identity,
                )
            self.assertEqual(
                ctx.exception.code, "retained_receipt.remote_python_bridge_unsupported"
            )
