"""Original seven-output default composition, with modeled historical execution.

Actual source/read owners, normal catalog/producer readers and native journal
moves remain production paths. These are not installed/native release evidence.
"""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from jsonschema import Draft202012Validator

from literate_ai import projects
from literate_ai.adapters import project_layout_component_transition as core
from literate_ai.adapters import project_layout_framework_ingress as ingress
from literate_ai.adapters import project_layout_framework_resources as resource_owner
from literate_ai.adapters import project_layout_framework_selection as selection
from literate_ai.adapters import project_layout_framework_transaction as transaction
from literate_ai.adapters import project_layout_recorded_wrapper_projection as projector
from literate_ai.adapters import project_layout_recorded_wrapper_source as source
from literate_ai.adapters import (
    project_layout_retained_source_observation as retained_owner,
)
from literate_ai.adapters.component_locks import ComponentLockStore
from literate_ai.adapters.locked_generation_authority import (
    FilesystemLockedGenerationAuthorityReader,
)
from literate_ai.adapters.project_layout_framework_plan import (
    decode_framework_authority_plan,
)
from literate_ai.adapters.project_layout_planning import (
    ProjectLayoutObservation,
    ProjectLayoutPlanError,
    _git_state,
)
from literate_ai.adapters.retained_layout import resolve_structural_layout
from literate_ai.contracts import CatalogImportsFile, canonical_json_bytes
from literate_ai.projects import (
    ProjectConfigurationStore,
    serialize_project_configuration,
)
from tests.critical import test_project_layout_recorded_wrapper_source as support


class RecordedCompositionTests(unittest.TestCase):
    def fixture(self, *, without_imports=False):
        helper = support.RecordedWrapperSourceTests("runTest")
        self.addCleanup(helper.doCleanups)
        project, resources, retained = helper.fixture()
        if without_imports:
            # This case starts without the separate inherited Skill in the
            # generic resource fixture. The mixed-catalog case remains below;
            # neither this setup nor wrapper ownership adopts that Skill.
            (project.root / "skills/demo/SKILL.md").unlink()
            (project.root / "skills/demo").rmdir()
            # The import-free project chooses an ACTUAL retained wrapper Skill;
            # it must not keep pointing at the removed sample imported Skill.
            project.definition = replace(
                project.definition,
                agent_skill="skills/specification-to-source/legacy-project-shim/SKILL.md",
            )
            project.write(
                project.manifest, serialize_project_configuration(project.definition)
            )
            project.imports = CatalogImportsFile(())
            project.write(
                "litai/.literate/imports.json",
                canonical_json_bytes(project.imports.to_dict()) + b"\n",
            )
            project.refresh()
            project.inventory["retained_implementation"] = (
                "components/legacy-project-wrapper/implementation"
            )
            project.rehash()
            observation = ProjectLayoutObservation(
                project.snapshot,
                project.context,
                project.inventory,
                project.observations,
                project.contents,
                project.bases,
            )
            resources = resource_owner.observe_original_framework_resources(observation)
            retained = retained_owner.observe_original_bounded_retained_source(
                observation, resources
            )
            self.addCleanup(
                retained_owner.close_original_bounded_retained_source, retained
            )
        return project, resources, retained

    def observe(self, project, resources):
        observed = ProjectLayoutObservation(
            project.snapshot,
            project.context,
            project.inventory,
            project.observations,
            project.contents,
            project.bases,
        )
        result = ingress.observe_existing_framework_authority(
            observed, resources=resources
        )
        self.addCleanup(ingress.close_observed_framework_selection, result[1])
        return result

    def test_default_observer_composes_all_seven_original_outputs(self):
        project, resources, _retained = self.fixture()
        original = dict(project.contents)
        public, selected = self.observe(project, resources)
        wrapper = selected.recorded_wrapper_source
        self.assertIs(wrapper.resources, resources)
        self.assertIs(wrapper.snapshot, project.snapshot)
        (endpoint,) = selected.component_endpoints
        self.assertEqual(endpoint.source_kind, "recorded-wrapper")
        self.assertIs(endpoint.recorded_source, wrapper)
        self.assertIsNone(endpoint.initialized_source)
        self.assertIsNone(endpoint.imported_source)
        self.assertEqual(endpoint.target_names, ())
        self.assertFalse(
            any(
                row["owner"] == "component-producer"
                for row in public["required_owners"]
            )
        )
        for entry in wrapper.projection.entries:
            row = public["placements"][entry.original_coordinate]
            self.assertEqual(row["owner"], "recorded-converter-file")
            self.assertEqual(row["source_proof"], wrapper.identity)
            self.assertEqual(row["destination"], "litai/" + entry.logical)
            self.assertEqual(
                selected.rewritten_contents[row["destination"]], entry.original_bytes
            )
        implementation = "components/legacy-project-wrapper/implementation/main.py"
        self.assertNotIn(implementation, public["placements"])
        self.assertNotIn("litai/" + implementation, selected.rewritten_contents)
        self.assertEqual(decode_framework_authority_plan(public), public)
        schema = json.loads(
            (
                Path(__file__).parents[2]
                / "schemas/v2/project-layout-framework-authority.schema.json"
            ).read_bytes()
        )
        Draft202012Validator(schema).validate(public)
        changed = copy.deepcopy(public)
        changed["placements"]["litai.harness.mk"]["logical"] = ".env"
        changed.pop("plan_identity")
        from literate_ai.contracts import canonical_identity

        changed["plan_identity"] = canonical_identity(changed).uri
        with self.assertRaises(ProjectLayoutPlanError):
            decode_framework_authority_plan(changed)
        for path, content in original.items():
            self.assertEqual((project.root / path).read_bytes(), content)
        ingress.require_current_observed_framework_selection(selected)

    def test_missing_actual_component_owner_keeps_plan_blocked(self):
        project, resources, retained = self.fixture()
        wrapper = support.RecordedWrapperSourceTests.admit(
            self, project, resources, retained
        )
        public, selected = selection.select_existing_framework_authority(
            project.snapshot,
            project.context,
            project.inventory,
            resources=resources,
            source_proofs=(),
            update_bases=project.bases,
            contents=project.contents,
            observations=project.observations,
            protected_paths=frozenset(
                {"components/legacy-project-wrapper/implementation/main.py"}
            ),
            recorded_wrapper_source=wrapper,
        )
        self.assertFalse(public["applicable"])
        self.assertTrue(
            any(
                row["owner"] == "component-producer"
                for row in public["required_owners"]
            )
        )
        with self.assertRaises(ProjectLayoutPlanError):
            ingress.require_original_observed_framework_selection(selected)

    def test_changed_any_seven_output_expires_original_default_observation(self):
        project, resources, _retained = self.fixture()
        _public, selected = self.observe(project, resources)
        project.write(
            "routing/legacy-adoption.json",
            project.contents["routing/legacy-adoption.json"] + b"\n",
        )
        with self.assertRaises(ProjectLayoutPlanError):
            ingress.require_current_observed_framework_selection(selected)

    def test_closed_and_copied_selection_cannot_restore_wrapper_custody(self):
        project, resources, _retained = self.fixture()
        _public, selected = self.observe(project, resources)
        wrapper = selected.recorded_wrapper_source
        with self.assertRaises(ProjectLayoutPlanError):
            ingress.require_original_observed_framework_selection(copy.copy(selected))
        ingress.close_observed_framework_selection(selected)
        with self.assertRaises(ProjectLayoutPlanError):
            source.require_original_recorded_wrapper_source(wrapper)

    @staticmethod
    def initialize_git(project):
        for arguments in (
            ("init", "-q"),
            ("add", "."),
            (
                "-c",
                "user.name=Layout Fixture",
                "-c",
                "user.email=layout@example.test",
                "-c",
                "commit.gpgsign=false",
                "commit",
                "-qm",
                "Original recorded wrapper fixture",
            ),
        ):
            subprocess.run(
                ["git", *arguments], cwd=project.root, check=True, capture_output=True
            )

    @unittest.skipUnless(
        os.name == "posix", "exclusive legacy migration requires POSIX custody"
    )
    def test_real_default_placement_and_rollback_preserve_retained_source(self):
        project, _resources, _retained = self.fixture(without_imports=True)
        self.initialize_git(project)
        # The actual reader supplies the same finite header identity that apply
        # reobserves inside the original Root/Component fences.
        public, selected = ingress.read_existing_framework_authority(project.root)
        self.addCleanup(ingress.close_observed_framework_selection, selected)
        self.assertTrue(public["applicable"], public["required_owners"])
        original = dict(selected.original_contents)
        seven = tuple(selected.recorded_wrapper_source.projection.entries)
        implementation = (
            project.root / "components/legacy-project-wrapper/implementation/main.py"
        )
        native = implementation.stat()
        with ProjectConfigurationStore.layout_lock(project.root):
            result = transaction.apply_framework_authority(
                selected, public["plan_identity"]
            )
        self.assertFalse(result["full_containment"])
        destination = project.root / "litai/components/legacy-project-wrapper"
        catalog = FilesystemLockedGenerationAuthorityReader().load_catalog(destination)
        self.assertEqual(
            catalog.project.definition,
            ProjectConfigurationStore(project.root).read().definition,
        )
        self.assertEqual(
            catalog.component_authoring_content(catalog.root_authoring.identity),
            next(
                entry.original_bytes
                for entry in seven
                if entry.logical.endswith("/component.md")
            ),
        )
        catalog.require_unchanged()
        layout = resolve_structural_layout(
            project.root,
            json.loads(
                (project.root / "litai/.literate/legacy-lift-shift.json").read_bytes()
            ),
        )
        self.assertEqual(layout.wrapper_root, destination)
        self.assertEqual(layout.implementation_root, implementation.parent)
        self.assertEqual(_git_state(project.root), public["git_state"])
        for entry in seven:
            self.assertFalse((project.root / entry.original_coordinate).exists())
            self.assertEqual(
                (project.root / "litai" / entry.logical).read_bytes(),
                entry.original_bytes,
            )
        self.assertEqual(
            (implementation.stat().st_dev, implementation.stat().st_ino),
            (native.st_dev, native.st_ino),
        )
        self.assertEqual(
            implementation.read_bytes(),
            original[implementation.relative_to(project.root).as_posix()],
        )
        for _repeat in range(2):
            with ProjectConfigurationStore.layout_lock(project.root):
                recovered = transaction.recover_framework_authority(
                    project.root, public["plan_identity"]
                )
            self.assertTrue(recovered["rolled_back"])
        for path, content in original.items():
            self.assertEqual((project.root / path).read_bytes(), content)

    @unittest.skipUnless(
        os.name == "posix", "exclusive legacy migration requires POSIX custody"
    )
    def test_inherited_skill_preserved_through_mixed_catalog_apply_and_recovery(self):
        project, _resources, _retained = self.fixture()
        self.initialize_git(project)
        before = (project.root / "skills/demo/SKILL.md").read_bytes()
        original = dict(project.contents)
        with ProjectConfigurationStore.layout_lock(project.root):
            public, selected = ingress.read_existing_framework_authority(project.root)
            self.addCleanup(ingress.close_observed_framework_selection, selected)
            self.assertTrue(public["applicable"], public["required_owners"])
            self.assertNotIn("skills/demo/SKILL.md", public["placements"])
            result = transaction.apply_framework_authority(
                selected, public["plan_identity"]
            )
        self.assertTrue(result["applied"])
        logical = "skills/specification-to-source/legacy-project-shim/SKILL.md"
        self.assertEqual(
            projects.contained_catalog_coordinates(project.root)[logical],
            "litai/" + logical,
        )
        self.assertEqual(
            projects.configured_catalog_path(
                project.root,
                project.root,
                logical,
                kind="specification-to-source-skill",
            ),
            project.root / "litai" / logical,
        )
        destination = project.root / "litai/components/legacy-project-wrapper"
        catalog = FilesystemLockedGenerationAuthorityReader().load_catalog(destination)
        catalog.require_unchanged()
        self.assertEqual((project.root / "skills/demo/SKILL.md").read_bytes(), before)
        with ProjectConfigurationStore.layout_lock(project.root):
            recovered = transaction.recover_framework_authority(
                project.root, public["plan_identity"]
            )
        self.assertTrue(recovered["rolled_back"])
        for path, content in original.items():
            self.assertEqual((project.root / path).read_bytes(), content)

    def test_changed_normal_catalog_resolver_refuses_before_foreign_call(self):
        project, resources, _retained = self.fixture()
        before = dict(project.contents)
        calls = []

        def foreign(*args, **kwargs):
            calls.append(True)
            return {}

        with patch.object(projects, "contained_catalog_coordinates", foreign):
            with self.assertRaises(ProjectLayoutPlanError):
                self.observe(project, resources)
        self.assertEqual(calls, [])
        for path, content in before.items():
            self.assertEqual((project.root / path).read_bytes(), content)

    def test_changed_normal_store_constructor_refuses_before_foreign_call(self):
        project, resources, _retained = self.fixture()
        calls = []

        def foreign(*args, **kwargs):
            calls.append(True)

        with patch.object(core.ComponentLockStore, "__init__", foreign):
            with self.assertRaises(ProjectLayoutPlanError):
                self.observe(project, resources)
        self.assertEqual(calls, [])

    def test_additional_projection_data_cannot_redirect_or_overlap_wrapper(self):
        project, resources, retained = self.fixture()
        wrapper = support.RecordedWrapperSourceTests.admit(
            self, project, resources, retained
        )
        records = {
            name: content
            for name, content in wrapper.projection.record_bytes
            if name not in {"initialization_origin", "initialization_baseline"}
        }
        for additional in (
            {"SKILL.md": "application/SKILL.md"},
            {"litai.harness.mk": "litai/litai.harness.mk"},
        ):
            with self.subTest(additional=additional), self.assertRaises(ValueError):
                projector.project_recorded_legacy_wrapper_authority(
                    resources=resources,
                    before_definition_bytes=project.snapshot.content,
                    prospective_definition_bytes=project.snapshot.content,
                    original_coordinates=dict(wrapper.coordinates),
                    prospective_coordinates=dict(wrapper.coordinates),
                    record_bytes=records,
                    implementation_directory=wrapper.retained_source.layout.implementation_directory,
                    source_tree_identity=wrapper.projection.source_tree_identity,
                    original_entry_bytes={
                        entry.logical: entry.original_bytes
                        for entry in wrapper.projection.entries
                    },
                    additional_coordinates=additional,
                )


# Observe opens without patching os.open: retained metadata readers refuse a
# replaced os.open before any capture, which would mask the private refusal.
_OPEN_WATCH: list = []


def _record_open(event, arguments):
    if event == "open" and _OPEN_WATCH and arguments:
        watched, opened = _OPEN_WATCH[-1]
        path = arguments[0]
        if isinstance(path, (str, bytes, os.PathLike)):
            if os.fsdecode(path) in watched:
                opened.append(path)


sys.addaudithook(_record_open)


class RecordedComponentTransitionTests(unittest.TestCase):
    def fixture(self):
        helper = support.RecordedWrapperSourceTests("runTest")
        self.addCleanup(helper.doCleanups)
        project, resources, wrapper_source = helper.fixture()
        owner = helper.admit(project, resources, wrapper_source)
        root = "components/legacy-project-wrapper"
        component = project.root / root
        catalog = FilesystemLockedGenerationAuthorityReader().load_catalog(component)
        store = ComponentLockStore(component)
        kwargs = dict(
            source_root=root,
            contents=project.contents,
            observations=project.observations,
            original_catalog=catalog,
            original_lock_store=store,
        )
        return project, owner, kwargs

    def observe(self, project, owner, kwargs):
        return core.observe_recorded_wrapper_component_layout_transition(
            project.snapshot, project.context, owner, **kwargs
        )

    def test_actual_recorded_source_uses_bounded_normal_producer_capture(self):
        project, owner, kwargs = self.fixture()
        original = core._capture
        observed = []

        def bounded(root, **options):
            observed.append(options)
            self.assertIsNotNone(options.get("selected_scopes"))
            self.assertNotIn("implementation", options["selected_scopes"])
            return original(root, **options)

        with patch.object(core, "_capture", bounded):
            transition = self.observe(project, owner, kwargs)
            core.require_current_component_transition(transition)
        self.assertTrue(observed)
        self.assertEqual(transition.source_kind, "recorded-wrapper")
        self.assertIs(transition.recorded_source, owner)
        self.assertIsNone(transition.initialized_source)
        self.assertIsNone(transition.imported_source)
        self.assertIs(transition.original_catalog, kwargs["original_catalog"])
        self.assertEqual(transition.target_names, ())
        self.assertEqual(dict(transition.records), {})
        self.assertFalse((project.root / transition.destination_root).exists())
        with self.assertRaises(ProjectLayoutPlanError):
            core.require_original_inherited_component_transition(transition)

    def test_copy_and_changed_original_source_are_not_admitted(self):
        project, owner, kwargs = self.fixture()
        with self.assertRaises(ProjectLayoutPlanError):
            self.observe(project, copy.copy(owner), kwargs)
        path = project.root / "litai.harness.mk"
        path.write_bytes(path.read_bytes() + b"# changed original converter output\n")
        with self.assertRaises(ProjectLayoutPlanError):
            self.observe(project, owner, kwargs)

    def test_unknown_private_sibling_refuses_without_open(self):
        project, owner, kwargs = self.fixture()
        private = project.root / kwargs["source_root"] / ".env"
        private.write_bytes(b"private synthetic fixture, never credentials\n")
        opened = []
        _OPEN_WATCH.append(({str(private), private.name}, opened))
        try:
            with self.assertRaises(ProjectLayoutPlanError):
                self.observe(project, owner, kwargs)
        finally:
            _OPEN_WATCH.pop()
        self.assertEqual(opened, [])

    def test_admitted_source_expires_when_any_wrapper_output_changes(self):
        project, owner, kwargs = self.fixture()
        transition = self.observe(project, owner, kwargs)
        logical = "routing/legacy-adoption.json"
        path = project.root / owner.coordinates[logical]
        path.write_bytes(path.read_bytes() + b"\n")
        with self.assertRaises(ProjectLayoutPlanError):
            core.require_current_component_transition(transition)
        # Pure original admission survives intentional effects; it is not a
        # filesystem-currentness or destination ownership assertion.
        core.require_original_component_transition(transition)

    def test_private_sibling_arriving_during_capture_refuses_without_open(self):
        project, owner, kwargs = self.fixture()
        transition = self.observe(project, owner, kwargs)
        private = project.root / kwargs["source_root"] / ".env"
        real = core._capture

        def changed(root, **options):
            result = real(root, **options)
            private.write_bytes(b"synthetic private arrival after payload capture\n")
            return result

        with patch.object(core, "_capture", changed):
            with self.assertRaisesRegex(ProjectLayoutPlanError, "unrelated unopened"):
                core.require_current_component_transition(transition)
