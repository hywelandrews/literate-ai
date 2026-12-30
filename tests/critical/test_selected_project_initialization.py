"""Real onboarding authoring, pending evidence and native selected placement."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from literate_ai.adapters import selected_project_initialization as preparation
from literate_ai.adapters.harness_tree import observe_retained_tree
from literate_ai.adapters.project_initialization import (
    INITIALIZATION_BASELINE_FILE,
    FilesystemProjectInitializationAdapter,
    ProjectInitializationError,
)
from literate_ai.adapters.project_validation import FilesystemProjectValidationAdapter
from literate_ai.adapters.repository_catalogs import (
    InheritedCatalogFile,
    InheritedCatalogItem,
    InheritedCatalogPlan,
)
from literate_ai.adapters.retained_harness_receipts import (
    RetainedHarnessReceiptError,
    _require_qualified_parity,
)
from literate_ai.adapters.retained_layout import (
    RETAINED_LAYOUT_PATH,
    resolve_legacy_implementation,
    resolve_structural_layout,
)
from literate_ai.adapters.retained_layout_inventory import (
    observe_original_retained_namespace,
)
from literate_ai.adapters.retained_layout_placement import (
    execute_initial_layout_placement,
)
from literate_ai.adapters.retained_layout_placement_plan import (
    plan_initial_layout_placement,
)
from literate_ai.contracts import (
    ProjectInitializationBaseline,
    ProjectInitializationOrigin,
    ProjectTestReceiptPolicy,
    RepositoryParentSelection,
    StandardProjectLifecycleDriver,
    canonical_identity,
    load_current_standard_lifecycle_policy,
)
from literate_ai.projects import discover_project, validate_project_structure
from tests.support.fixtures_test_repository_lineage import fixture


@unittest.skipIf(
    os.name == "nt", "Selected preparation requires native POSIX source custody"
)
class SelectedInitializationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.root, self.store = self.base / "project", self.base / "recovery"
        self.root.mkdir()
        self.store.mkdir(mode=0o700)
        environment = patch.dict(
            os.environ, {"LITAI_STATE_DIR": str(self.base / "host-state")}
        )
        environment.start()
        self.addCleanup(environment.stop)
        (self.root / "Makefile").write_text(
            "build test package:\n\t@touch MUST-NOT-RUN\n", encoding="utf-8"
        )
        (self.root / "main.py").write_bytes(b"print('retained')\n")
        ignored = self.root / "_build"
        ignored.mkdir(mode=0o751)
        (ignored / "input.h").write_bytes(b"ignored future build input\n")
        (self.root / "empty").mkdir(mode=0o711)
        os.link(ignored / "input.h", self.root / "alias.h")
        (self.root / "link.h").symlink_to("_build/input.h")
        self.origin = ProjectInitializationOrigin(
            "https://example.test/framework.git", "a" * 40, "literate-ai", "0.2.0"
        )
        self.adapter = FilesystemProjectInitializationAdapter(
            initialization_origin_provider=lambda: self.origin,
            standard_binding_provider=lambda: None,
        )

    def prepare(self, **overrides):
        options = dict(
            implementation_directory="retained",
            wrapper_component="components/chosen",
            parent_selection=RepositoryParentSelection.root(),
            materialized_at="2026-11-10T12:00:00+00:00",
        )
        options.update(overrides)
        return preparation.prepare_selected_initialization(
            self.adapter, self.root, **options
        )

    def documents(self, prepared):
        return {row.path: row for row in prepared.metadata}

    def test_custom_wrapper_uses_shim_with_detected_project_defaults(self):
        prepared = self.prepare(flavor_selectors=("+flavor://literate-ai/build-cargo",))
        manifest = self.value(self.documents(prepared), "literate.project.json")
        self.assertIn(
            "+flavor://literate-ai/build-cargo", manifest["default_flavor_selectors"]
        )
        self.assertEqual(
            manifest["component_flavor_selectors"],
            {"components/chosen": ["+flavor://legacy-adoption/build-legacy-shim"]},
        )

    def value(self, files, path):
        return json.loads(files[path].content)

    def test_real_metadata_and_complete_snapshot_are_readonly_and_pending(self):
        with (
            patch.object(
                self.adapter,
                "initialize",
                side_effect=AssertionError("legacy mutation"),
            ),
            patch(
                "literate_ai.adapters.harness_inventory.execute_harness_baseline",
                side_effect=AssertionError("execution"),
            ),
        ):
            prepared = self.prepare(implementation_directory=".")
        current = observe_original_retained_namespace(
            self.root, prepared.original.namespace.limits
        )
        self.assertEqual(current, prepared.original)
        files = self.documents(prepared)
        self.assertIn("SKILL.md", files)
        self.assertIn("flavors/lang-python/flavor.md", files)
        self.assertNotIn("components/legacy-project-wrapper/component.md", files)
        self.assertIn("components/chosen/component.md", files)
        self.assertFalse((self.root / "MUST-NOT-RUN").exists())
        self.assertFalse((self.root / ".literate").exists())
        self.assertFalse(any(self.store.iterdir()))
        inventory = self.value(files, ".literate/harness-inventory.json")
        scope = inventory["source_scope"]
        self.assertEqual(scope["schema"], preparation.SELECTED_SOURCE_SCOPE_SCHEMA)
        self.assertIn(
            "_build/input.h", [row["path"] for row in scope["tree"]["members"]]
        )
        snapshot = self.value(files, preparation.INITIAL_RETAINED_SOURCE_PATH)
        self.assertEqual(
            snapshot["content_identity"], prepared.original.namespace.content_identity
        )
        self.assertIn(["empty", 0o711], snapshot["directory_geometry"])
        self.assertIn(["_build", 0o751], snapshot["directory_geometry"])
        self.assertNotIn("root_stamp", snapshot)
        self.assertFalse(snapshot["qualified"])
        for path in (
            ".literate/legacy-harness-baseline.json",
            ".literate/legacy-wrapper-parity.json",
        ):
            record = self.value(files, path)
            self.assertEqual(record["state"], "pending")
            self.assertEqual(record["phases"], [])
            self.assertFalse(record["qualified"])
        observation = observe_retained_tree(self.root, scope)
        self.assertEqual(observation["source_tree"]["missing_count"], 0)
        self.assertEqual(
            observation["source_tree"]["file_count"],
            len(prepared.original.namespace.members),
        )
        with self.assertRaisesRegex(RetainedHarnessReceiptError, "baseline"):
            _require_qualified_parity(
                {
                    key: {"value": self.value(files, path)}
                    for key, path in (
                        ("baseline", ".literate/legacy-harness-baseline.json"),
                        ("parity", ".literate/legacy-wrapper-parity.json"),
                        ("lift_shift", ".literate/legacy-lift-shift.json"),
                    )
                }
            )
        self.assertEqual(set(prepared.declaration.framework_owned_paths), set(files))
        baseline = ProjectInitializationBaseline.from_dict(
            self.value(files, INITIALIZATION_BASELINE_FILE)
        )
        for record in baseline.files:
            self.assertEqual(
                record.identity.digest,
                hashlib.sha256(files[record.path].content).hexdigest(),
            )

    def test_native_driver_consumes_real_metadata_for_all_selected_coordinates(self):
        # Each case starts with genuinely untouched source and a separate empty
        # store. The default packaged metadata is not replaced by a tiny fixture.
        for implementation in (
            ".",
            "retained",
            "nested/source",
            "components/chosen/implementation",
        ):
            with self.subTest(implementation=implementation):
                case = SelectedInitializationTests("runTest")
                case.setUp()
                try:
                    prepared = case.prepare(implementation_directory=implementation)
                    plan = plan_initial_layout_placement(
                        case.root,
                        prepared.original,
                        metadata=prepared.metadata,
                        recovery_root=case.store,
                    )
                    result = execute_initial_layout_placement(
                        case.root,
                        plan=plan,
                        metadata=prepared.metadata,
                        expected_plan_identity=plan.identity,
                        acknowledge=True,
                    ).to_dict()
                    self.assertEqual(
                        result["stage"], "placed-awaiting-evidence-renewal"
                    )
                    self.assertFalse(result["qualified"])
                    project = discover_project(case.root)
                    self.assertIsNotNone(project)
                    validate_project_structure(project)
                    for relative in ("samples/.gitkeep", "mcps/.gitkeep"):
                        self.assertEqual((case.root / relative).read_bytes(), b"")
                    retained = (
                        case.root
                        if implementation == "."
                        else case.root / implementation
                    )
                    self.assertEqual(
                        (retained / "_build/input.h").read_bytes(),
                        b"ignored future build input\n",
                    )
                    self.assertEqual(
                        (retained / "alias.h").stat().st_ino,
                        (retained / "_build/input.h").stat().st_ino,
                    )
                    self.assertEqual(os.readlink(retained / "link.h"), "_build/input.h")
                    self.assertEqual(
                        stat.S_IMODE((retained / "empty").stat().st_mode), 0o711
                    )
                    files = case.documents(prepared)
                    for row in files.values():
                        self.assertEqual(
                            (case.root / row.path).read_bytes(), row.content
                        )
                    lift = case.value(files, ".literate/legacy-lift-shift.json")
                    resolved = resolve_structural_layout(case.root, lift)
                    self.assertIsNotNone(resolved)
                    with self.assertRaisesRegex(
                        ValueError, "qualif|supported|declared"
                    ):
                        resolve_legacy_implementation(case.root, lift)
                    self.assertFalse((retained / "MUST-NOT-RUN").exists())
                    FilesystemProjectValidationAdapter().validate(
                        case.root,
                        require_authority_review=False,
                        include_test_receipt=False,
                        synchronize_source_intelligence=False,
                    )
                    # A file-only Git export must retain every declared catalog
                    # root; incidental directories in the live tree cannot help.
                    subprocess.run(
                        ("git", "init", "--quiet", str(case.root)),
                        check=True,
                        capture_output=True,
                    )
                    subprocess.run(
                        ("git", "add", "--", *files),
                        cwd=case.root,
                        check=True,
                        capture_output=True,
                    )
                    exported = case.base / "exported"
                    exported.mkdir()
                    subprocess.run(
                        ("git", "checkout-index", "--all", f"--prefix={exported}/"),
                        cwd=case.root,
                        check=True,
                        capture_output=True,
                    )
                    validate_project_structure(discover_project(exported))
                finally:
                    case.doCleanups()

    def test_original_catalog_marker_collision_is_preserved_without_effects(self):
        directory = self.root / "samples"
        directory.mkdir()
        marker = directory / ".gitkeep"
        marker.write_bytes(b"original retained input\n")
        with self.assertRaisesRegex(ValueError, "colli|occupied|original"):
            self.prepare(implementation_directory=".")
        self.assertEqual(marker.read_bytes(), b"original retained input\n")
        self.assertFalse((self.root / ".literate").exists())
        self.assertFalse(any(self.store.iterdir()))

    def test_actual_parent_catalog_provider_replaces_packaged_authority(self):
        selection, _, child, lineage = fixture()
        planner = Mock(
            return_value=InheritedCatalogPlan(
                lineage,
                (
                    InheritedCatalogItem(
                        "skill",
                        "agent/align-workers",
                        child,
                        (
                            InheritedCatalogFile(
                                "skills/agent/align-workers/SKILL.md",
                                b"actual parent catalog\n",
                                False,
                            ),
                        ),
                    ),
                ),
            )
        )
        self.adapter = FilesystemProjectInitializationAdapter(
            initialization_origin_provider=lambda: self.origin,
            standard_binding_provider=lambda: None,
            repository_lineage_resolver=lambda selected: lineage,
            repository_catalog_planner=planner,
        )
        prepared = self.prepare(parent_selection=selection)
        planner.assert_called_once_with(lineage)
        self.assertEqual(
            self.documents(prepared)["skills/agent/align-workers/SKILL.md"].content,
            b"actual parent catalog\n",
        )
        self.assertEqual(prepared.authoring.origin, self.origin)
        self.assertEqual(prepared.authoring.selection, selection)
        self.assertFalse((self.root / ".literate").exists())

    def test_provider_failure_and_changed_original_refuse_without_project_effects(self):
        def fail():
            raise RuntimeError("origin unavailable")

        self.adapter._initialization_origin_provider = fail
        with self.assertRaisesRegex(RuntimeError, "origin unavailable"):
            self.prepare()

        def edit():
            path = self.root / "main.py"
            node = path.stat()
            path.write_bytes(b"print('changed!')\n")
            os.utime(path, ns=(node.st_atime_ns, node.st_mtime_ns))
            return self.origin

        self.adapter._initialization_origin_provider = edit
        with self.assertRaisesRegex(ValueError, "Original source changed"):
            self.prepare()
        self.assertFalse((self.root / ".literate").exists())
        self.assertFalse(any(self.store.iterdir()))

    def test_standard_binding_provider_is_preserved_with_retained_receipt_policy(self):
        policy = load_current_standard_lifecycle_policy()
        driver = StandardProjectLifecycleDriver(
            canonical_identity({"fixture-distribution": 1}), policy.identity
        )
        receipt = ProjectTestReceiptPolicy(
            policy.policy_id,
            policy.policy_version,
            driver.identity,
            policy.required_evidence_kinds,
            policy.minimum_test_count,
        )
        provider = Mock(return_value=(driver, receipt))
        self.adapter._standard_binding_provider = provider
        prepared = self.prepare()
        provider.assert_called_once_with()
        self.assertEqual(prepared.authoring.standard_binding, (driver, receipt))
        self.assertEqual(prepared.authoring.definition.lifecycle_driver, driver)
        self.assertNotEqual(prepared.authoring.definition.test_receipt_policy, receipt)
        manifest = self.value(self.documents(prepared), "literate.project.json")
        self.assertEqual(manifest["lifecycle_driver"], driver.to_dict())
        self.assertFalse((self.root / "literate.project.json").exists())

    def test_wrapper_component_selects_the_legacy_shim(self):
        prepared = self.prepare()
        shim = "+flavor://legacy-adoption/build-legacy-shim"

        self.assertEqual(
            prepared.authoring.definition.component_flavor_selectors,
            {"components/chosen": (shim,)},
        )
        manifest = self.value(self.documents(prepared), "literate.project.json")
        self.assertEqual(
            manifest["component_flavor_selectors"],
            {"components/chosen": [shim]},
        )

    def test_wrapper_component_selector_survives_a_declared_default_build_flavor(self):
        defaults = (
            "+flavor://literate-ai/build-cargo",
            "+flavor://literate-ai/lang-rust",
        )
        prepared = self.prepare(flavor_selectors=defaults)
        shim = "+flavor://legacy-adoption/build-legacy-shim"

        project_defaults = prepared.authoring.definition.default_flavor_selectors
        for selector in defaults:
            self.assertIn(selector, project_defaults)
        self.assertEqual(
            prepared.authoring.definition.component_flavor_selectors,
            {"components/chosen": (shim,)},
        )
        manifest = self.value(self.documents(prepared), "literate.project.json")
        self.assertEqual(manifest["default_flavor_selectors"], list(project_defaults))
        self.assertEqual(
            manifest["component_flavor_selectors"], {"components/chosen": [shim]}
        )

    def test_inherited_catalog_collision_refuses_after_actual_provider_resolution(self):
        selection, _, child, lineage = fixture()
        path = "skills/custom/SKILL.md"
        (self.root / path).parent.mkdir(parents=True)
        (self.root / path).write_bytes(b"original custom skill")
        planner = Mock(
            return_value=InheritedCatalogPlan(
                lineage,
                (
                    InheritedCatalogItem(
                        "skill",
                        "custom",
                        child,
                        (InheritedCatalogFile(path, b"parent custom skill", False),),
                    ),
                ),
            )
        )
        self.adapter = FilesystemProjectInitializationAdapter(
            initialization_origin_provider=lambda: self.origin,
            standard_binding_provider=lambda: None,
            repository_lineage_resolver=lambda selected: lineage,
            repository_catalog_planner=planner,
        )
        with self.assertRaisesRegex(ValueError, "collid"):
            self.prepare(parent_selection=selection)
        planner.assert_called_once_with(lineage)
        self.assertEqual((self.root / path).read_bytes(), b"original custom skill")
        self.assertFalse((self.root / ".literate").exists())

    def test_timestamp_only_provider_change_preserves_preparation(self):
        def touch():
            path = self.root / "main.py"
            node = path.stat()
            os.utime(path, ns=(node.st_atime_ns, node.st_mtime_ns + 1000000000))
            return self.origin

        self.adapter._initialization_origin_provider = touch
        prepared = self.prepare()
        self.assertFalse((self.root / RETAINED_LAYOUT_PATH).exists())
        self.assertEqual(prepared.authoring.origin, self.origin)

    def test_stale_review_collisions_and_invalid_options_have_no_metadata_effects(self):
        for options in (
            {"expected_original_identity": "sha256:" + "0" * 64},
            {"implementation_directory": "../outside"},
            {"wrapper_component": "arbitrary/wrapper"},
            {"flavor_selectors": ("+unknown",)},
            {"project_type": "unknown"},
        ):
            with (
                self.subTest(options=options),
                self.assertRaises((ValueError, ProjectInitializationError)),
            ):
                self.prepare(**options)
        (self.root / preparation.INITIAL_RETAINED_SOURCE_PATH).parent.mkdir()
        (self.root / preparation.INITIAL_RETAINED_SOURCE_PATH).write_bytes(b"foreign")
        with self.assertRaisesRegex(ValueError, "collid"):
            self.prepare()
        self.assertEqual(
            (self.root / preparation.INITIAL_RETAINED_SOURCE_PATH).read_bytes(),
            b"foreign",
        )
        self.assertFalse((self.root / "literate.project.json").exists())
        self.assertFalse(any(self.store.iterdir()))

    def test_same_explicit_materialization_and_original_produce_identical_bytes(self):
        first, second = self.prepare(), self.prepare()
        self.assertEqual(first.metadata, second.metadata)
        self.assertEqual(first.readiness_bytes, second.readiness_bytes)
        self.assertEqual(first.declaration, second.declaration)
