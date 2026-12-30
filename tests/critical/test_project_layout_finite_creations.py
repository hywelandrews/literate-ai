"""Owned local absence/resource tests; no creation or runtime qualification.

Distribution origin and absent Git authority are explicit resource-fixture seams.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import unittest
from dataclasses import replace
from unittest.mock import patch

from literate_ai.adapters import project_layout_finite_creations as production
from literate_ai.adapters import project_layout_framework_ingress as ingress
from literate_ai.adapters import project_layout_framework_resources as resources
from literate_ai.adapters import project_layout_framework_selection as selection
from literate_ai.adapters.project_layout_framework_plan import (
    decode_framework_authority_plan,
)
from literate_ai.adapters.project_layout_framework_source_proofs import (
    prove_initialized_framework_file,
)
from literate_ai.adapters.project_layout_planning import (
    ProjectLayoutObservation,
    ProjectLayoutPlanError,
)
from literate_ai.adapters.update_merge import UpdateBases
from literate_ai.contracts import (
    ContentIdentity,
    ProjectInitializationBaselineFile,
    canonical_identity,
    canonical_json_bytes,
)
from tests.critical import test_project_layout_framework_resources as support


class FiniteFrameworkCreationTests(unittest.TestCase):
    def fixture(self, *, bootstrap=False, root_ignore=None):
        project, observed, origin = support.framework_fixture(self)
        if root_ignore is not None:
            project.write(".gitignore", root_ignore)
        if bootstrap:
            logical = "scripts/bootstrap_litai.py"
            content = resources.initialization._template_text(logical).encode()
            project.write(logical, content)
            project.baseline = replace(
                project.baseline,
                files=tuple(
                    sorted(
                        (
                            *project.baseline.files,
                            ProjectInitializationBaselineFile(
                                logical,
                                len(content),
                                ContentIdentity.parse_uri(
                                    "sha256:" + hashlib.sha256(content).hexdigest()
                                ),
                            ),
                        ),
                        key=lambda row: row.path,
                    )
                ),
            )
            project.write(
                "litai/.literate/initialization-baseline.json",
                canonical_json_bytes(project.baseline.to_dict()) + b"\n",
            )
            bases = UpdateBases(project.root)
            bases.advance("framework", logical, content)
            project.write("litai/.literate/update-bases.json", bases.serialized())
        project.refresh()
        project.inventory["retained_implementation"] = None
        project.rehash()
        observed = ProjectLayoutObservation(
            project.snapshot,
            project.context,
            project.inventory,
            project.observations,
            project.contents,
            project.bases,
        )
        self.enterContext(
            patch.object(resources, "_read_current_origin", return_value=origin)
        )
        owner = resources.observe_original_framework_resources(observed)
        proof = None
        if bootstrap:
            proof = prove_initialized_framework_file(
                project.snapshot,
                project.context,
                logical="scripts/bootstrap_litai.py",
                source_path="scripts/bootstrap_litai.py",
                resources=owner,
                update_bases=project.bases,
                contents=project.contents,
                observations=project.observations,
            )
        return project, owner, proof

    def ignore(self, resources):
        owner = production.observe_original_finite_framework_creation(
            resources, ".gitignore"
        )
        self.addCleanup(production.close_original_finite_framework_creation, owner)
        return owner

    def helper(self, resources, proof):
        return production.observe_original_finite_framework_creation(
            resources,
            production._HELPER,
            bootstrap_proof=proof,
            coordinate_map={
                production._BOOTSTRAP: "litai/" + production._BOOTSTRAP,
                production._HELPER: "litai/" + production._HELPER,
            },
        )

    def test_helper_absence_refuses_oversized_real_sibling_census(self):
        project, resource_owner, proof = self.fixture(bootstrap=True)
        target = project.root / "litai/scripts"
        target.mkdir()
        for index in range(8200):
            (target / f"unrelated-{index}").touch()
        with self.assertRaisesRegex(ProjectLayoutPlanError, "census bound"):
            self.helper(resource_owner, proof)
        self.assertFalse((target / "_bootstrap_processes.py").exists())
        self.assertEqual(sum(1 for _ in target.iterdir()), 8200)

    def test_actual_absence_original_ignore_bytes_and_no_writes(self):
        project, resource_owner, _ = self.fixture()
        owner = self.ignore(resource_owner)
        self.assertEqual(owner.content, production._IGNORE)
        self.assertEqual(owner.destination, "litai/.gitignore")
        production.require_current_finite_framework_creation(owner)
        self.assertFalse((project.root / owner.destination).exists())

    def test_application_root_ignore_remains_unchanged(self):
        original = b"# application private ignore\n"
        project, resource_owner, _ = self.fixture(root_ignore=original)
        self.ignore(resource_owner)
        self.assertEqual((project.root / ".gitignore").read_bytes(), original)

    def test_equal_existing_target_never_grants_overwrite(self):
        project, resource_owner, _ = self.fixture()
        (project.root / "litai/.gitignore").write_bytes(production._IGNORE)
        with self.assertRaises(ProjectLayoutPlanError):
            self.ignore(resource_owner)

    def test_target_created_after_admission_refuses(self):
        project, resource_owner, _ = self.fixture()
        owner = self.ignore(resource_owner)
        (project.root / owner.destination).write_bytes(b"custom\n")
        with self.assertRaises(ProjectLayoutPlanError):
            production.require_current_finite_framework_creation(owner)

    def test_portable_alias_refuses(self):
        project, resource_owner, _ = self.fixture()
        (project.root / "litai/.GitIgnore").write_bytes(b"custom\n")
        with self.assertRaises(ProjectLayoutPlanError):
            self.ignore(resource_owner)

    def test_unknown_template_is_not_general_creation_permission(self):
        _project, resource_owner, _ = self.fixture()
        for logical in ("SKILL.md", "application.py", "../secret", "litai/.gitignore"):
            with (
                self.subTest(logical=logical),
                self.assertRaises(ProjectLayoutPlanError),
            ):
                production.observe_original_finite_framework_creation(
                    resource_owner, logical
                )

    def test_copy_field_replacement_close_and_pid_refuse(self):
        _project, resource_owner, _ = self.fixture()
        owner = self.ignore(resource_owner)
        with self.assertRaises(ProjectLayoutPlanError):
            production.require_current_finite_framework_creation(copy.copy(owner))
        with patch.object(production.os, "getpid", return_value=os.getpid() + 1):
            with self.assertRaises(ProjectLayoutPlanError):
                production.require_original_finite_framework_creation(owner)
        original = owner.content
        object.__setattr__(owner, "content", b"forged\n")
        with self.assertRaises(ProjectLayoutPlanError):
            production.require_original_finite_framework_creation(owner)
        object.__setattr__(owner, "content", original)
        production.close_original_finite_framework_creation(owner)
        with self.assertRaises(ProjectLayoutPlanError):
            production.require_original_finite_framework_creation(owner)

    def test_real_bootstrap_proof_binds_original_helper_without_creating_it(self):
        project, resource_owner, proof = self.fixture(bootstrap=True)
        owner = self.helper(resource_owner, proof)
        self.addCleanup(production.close_original_finite_framework_creation, owner)
        self.assertEqual(owner.content, resource_owner.files[production._HELPER])
        self.assertFalse((project.root / owner.destination).exists())
        self.assertFalse((project.root / production._HELPER).exists())

    def test_helper_cannot_reinterpret_existing_root_helper_as_new(self):
        project, resource_owner, proof = self.fixture(bootstrap=True)
        project.write(production._HELPER, b"custom\n")
        with self.assertRaises(ProjectLayoutPlanError):
            self.helper(resource_owner, proof)

    def test_helper_requires_original_same_resource_bootstrap_proof(self):
        _project, resource_owner, proof = self.fixture(bootstrap=True)
        for candidate in (None, copy.copy(proof)):
            with self.assertRaises(ProjectLayoutPlanError):
                self.helper(resource_owner, candidate)

    def test_bootstrap_change_expires_helper_creation_owner(self):
        project, resource_owner, proof = self.fixture(bootstrap=True)
        owner = self.helper(resource_owner, proof)
        self.addCleanup(production.close_original_finite_framework_creation, owner)
        project.write(production._BOOTSTRAP, b"# application replacement\n")
        with self.assertRaises(ProjectLayoutPlanError):
            production.require_current_finite_framework_creation(owner)

    def test_class_property_refuses_before_foreign_dispatch(self):
        _project, resource_owner, _ = self.fixture()
        owner = self.ignore(resource_owner)
        calls = []
        with patch.object(
            type(owner), "content", property(lambda _owner: calls.append(True))
        ):
            with self.assertRaises(ProjectLayoutPlanError):
                production.require_current_finite_framework_creation(owner)
        self.assertEqual(calls, [])

    def test_symlink_target_stays_unopened(self):
        project, resource_owner, _ = self.fixture()
        (project.root / "litai/.gitignore").symlink_to("/never/open/this")
        with self.assertRaises(ProjectLayoutPlanError):
            self.ignore(resource_owner)

    def test_helper_symlink_ancestor_refuses_without_target_follow(self):
        project, resource_owner, proof = self.fixture(bootstrap=True)
        (project.root / "litai/scripts").symlink_to("/never/open/this")
        with self.assertRaises(ProjectLayoutPlanError):
            self.helper(resource_owner, proof)

    def test_late_original_resource_callback_cannot_hide_target_creation(self):
        project, resource_owner, _ = self.fixture()
        owner = self.ignore(resource_owner)
        calls = []

        def origin():
            calls.append(True)
            if len(calls) == 2:
                (project.root / owner.destination).write_bytes(b"late custom\n")
            return resource_owner.origin

        with patch.object(resources, "_read_current_origin", side_effect=origin):
            with self.assertRaises(ProjectLayoutPlanError):
                production.require_current_finite_framework_creation(owner)
        self.assertEqual(len(calls), 2)

    def test_resource_callback_cannot_dispatch_replaced_local_checker(self):
        _project, resource_owner, _ = self.fixture()
        for phase in ("factory", "first-current", "closing-current"):
            for checker in ("_absence", "_bootstrap_current", "_require"):
                with self.subTest(phase=phase, checker=checker):
                    owner = None if phase == "factory" else self.ignore(resource_owner)
                    original = vars(production)[checker]
                    calls, foreign_calls = [], []

                    def origin(
                        calls=calls,
                        phase=phase,
                        checker=checker,
                        foreign_calls=foreign_calls,
                        resource_owner=resource_owner,
                    ):
                        calls.append(True)
                        expected = 2 if phase == "closing-current" else 1
                        if len(calls) == expected:
                            setattr(
                                production,
                                checker,
                                lambda *_a, **_k: foreign_calls.append(True),
                            )
                        return resource_owner.origin

                    try:
                        with patch.object(
                            resources, "_read_current_origin", side_effect=origin
                        ):
                            with self.assertRaises(ProjectLayoutPlanError):
                                if phase == "factory":
                                    self.ignore(resource_owner)
                                else:
                                    production.require_current_finite_framework_creation(
                                        owner
                                    )
                    finally:
                        setattr(production, checker, original)
                    self.assertEqual(foreign_calls, [])

    def test_logical_string_subclass_is_rejected_before_callbacks(self):
        _project, resource_owner, _ = self.fixture()
        calls = []

        class ForeignLogical(str):
            def __eq__(self, other):
                calls.append("equal")
                return True

            def __radd__(self, other):
                calls.append("add")
                return "application.py"

        with self.assertRaises(ProjectLayoutPlanError):
            production.observe_original_finite_framework_creation(
                resource_owner, ForeignLogical(".gitignore")
            )
        self.assertEqual(calls, [])

    def test_alias_helper_and_finite_constants_are_original(self):
        _project, resource_owner, _ = self.fixture()
        calls = []
        replacements = {
            "_alias": lambda value: calls.append(value),
            "_HELPER": "application.py",
            "_BOOTSTRAP": "SKILL.md",
            "_IGNORE": b"foreign\n",
        }
        for name, value in replacements.items():
            with self.subTest(name=name), patch.object(production, name, value):
                with self.assertRaises(ProjectLayoutPlanError):
                    self.ignore(resource_owner)
        self.assertEqual(calls, [])


class FrameworkCreationCompositionTests(unittest.TestCase):
    def fixture(self, *, bootstrap=False):
        helper = FiniteFrameworkCreationTests("runTest")
        self.addCleanup(helper.doCleanups)
        project, resource_owner, proof = helper.fixture(bootstrap=bootstrap)
        return project, resource_owner, proof

    def observation(self, project):
        return ProjectLayoutObservation(
            project.snapshot,
            project.context,
            project.inventory,
            project.observations,
            project.contents,
            project.bases,
        )

    def observe(self, project, resource_owner, **kwargs):
        result = ingress.observe_existing_framework_authority(
            self.observation(project),
            resources=resource_owner,
            **kwargs,
        )
        self.addCleanup(ingress.close_observed_framework_selection, result[1])
        return result

    def select(self, project, resource_owner, proof=None, **kwargs):
        return selection.select_existing_framework_authority(
            project.snapshot,
            project.context,
            project.inventory,
            resources=resource_owner,
            source_proofs=() if proof is None else (proof,),
            update_bases=project.bases,
            contents=project.contents,
            observations=project.observations,
            **kwargs,
        )

    def rehash(self, plan):
        plan["plan_identity"] = canonical_identity(
            {key: value for key, value in plan.items() if key != "plan_identity"}
        ).uri
        return plan

    def test_default_observation_acquires_original_ignore_without_writing(self):
        project, resource_owner, _ = self.fixture()
        public, private = self.observe(project, resource_owner)
        (owner,) = private.creation_owners
        self.assertIs(owner.resources, resource_owner)
        production.require_current_finite_framework_creation(owner)
        self.assertIsNone(public["owned_creations"]["litai/.gitignore"]["from"])
        self.assertEqual(private.rewritten_contents["litai/.gitignore"], owner.content)
        self.assertFalse((project.root / "litai/.gitignore").exists())
        self.assertNotIn("creation_owners", public)
        ingress.require_current_observed_framework_selection(private)

    def test_default_public_read_reaches_actual_bootstrap_helper_acquisition(self):
        project, _resources, _ = self.fixture(bootstrap=True)
        public, private = ingress.read_existing_framework_authority(project.root)
        self.addCleanup(ingress.close_observed_framework_selection, private)
        helper = next(
            owner
            for owner in private.creation_owners
            if owner.bootstrap_proof is not None
        )
        bootstrap = next(
            proof
            for proof in private.source_proofs
            if proof.logical == "scripts/bootstrap_litai.py"
        )
        self.assertIs(helper.bootstrap_proof, bootstrap)
        self.assertIs(helper.resources, private.resources)
        self.assertEqual(dict(helper.coordinates), dict(private.coordinate_map))
        self.assertEqual(
            public["owned_placements"][bootstrap.source_path]["projection"],
            "reviewed-bootstrap",
        )
        self.assertIn(helper.destination, public["owned_creations"])
        self.assertFalse((project.root / helper.destination).exists())
        ingress.require_current_observed_framework_selection(private)

    def test_new_helper_is_current_base_not_fabricated_old_initialization_output(self):
        project, resource_owner, _ = self.fixture(bootstrap=True)
        original = json.loads(
            project.contents["litai/.literate/initialization-baseline.json"]
        )
        public, private = self.observe(project, resource_owner)
        after = json.loads(
            private.rewritten_contents["litai/.literate/initialization-baseline.json"]
        )
        self.assertEqual(len(original["files"]), len(after["files"]))
        self.assertNotIn(
            "litai/scripts/_bootstrap_processes.py",
            {row["path"] for row in after["files"]},
        )
        bases = json.loads(
            private.rewritten_contents["litai/.literate/update-bases.json"]
        )
        row = public["owned_creations"]["litai/scripts/_bootstrap_processes.py"]
        self.assertEqual(
            bases["framework"]["litai/scripts/_bootstrap_processes.py"], row["to"]
        )
        self.assertEqual(bases["sources"], project.bases.sources)

    def test_existing_custom_contained_ignore_is_observed_and_never_overwritten(self):
        project, resource_owner, _ = self.fixture()
        project.write("litai/.gitignore", b"# custom resident ignore\n")
        # Actual fresh target capture classifies this resident file.
        public, private = self.observe(project, resource_owner)
        self.assertNotIn("litai/.gitignore", public["owned_creations"])
        self.assertEqual(
            private.original_contents["litai/.gitignore"], b"# custom resident ignore\n"
        )
        self.assertNotIn("litai/.gitignore", private.rewritten_contents)
        self.assertTrue(
            any(
                row["owner"] == "existing-contained-ignore"
                for row in public["required_owners"]
            )
        )
        self.assertFalse(public["applicable"])

    def test_existing_custom_helper_blocks_bootstrap_pair_without_ghost_coordinates(
        self,
    ):
        project, resource_owner, _ = self.fixture(bootstrap=True)
        project.write(
            "litai/scripts/_bootstrap_processes.py", b"# original custom code\n"
        )
        public, private = self.observe(project, resource_owner)
        self.assertNotIn(
            "litai/scripts/_bootstrap_processes.py", public["owned_creations"]
        )
        self.assertNotIn("scripts/bootstrap_litai.py", public["owned_placements"])
        self.assertNotEqual(
            private.coordinate_map.get("scripts/bootstrap_litai.py"),
            "litai/scripts/bootstrap_litai.py",
        )
        self.assertNotEqual(
            private.coordinate_map.get("scripts/_bootstrap_processes.py"),
            "litai/scripts/_bootstrap_processes.py",
        )
        self.assertFalse(public["applicable"])

    def test_occupied_alias_target_refuses_without_overwrite(self):
        project, resource_owner, _ = self.fixture()
        project.write("litai/.GITIGNORE", b"# resident alias\n")
        with self.assertRaises(ProjectLayoutPlanError):
            self.observe(project, resource_owner)
        self.assertEqual(
            (project.root / "litai/.GITIGNORE").read_bytes(), b"# resident alias\n"
        )

    def test_foreign_resources_and_copied_creation_owners_refuse(self):
        project, resource_owner, _ = self.fixture()
        owner = production.observe_original_finite_framework_creation(
            resource_owner, ".gitignore"
        )
        self.addCleanup(production.close_original_finite_framework_creation, owner)
        with self.assertRaises(ProjectLayoutPlanError):
            self.select(project, resource_owner, creation_owners=(copy.copy(owner),))
        other, other_resources, _ = self.fixture()
        with self.assertRaises(ProjectLayoutPlanError):
            self.select(other, other_resources, creation_owners=(owner,))

    def test_original_absence_change_refuses_after_observation(self):
        project, resource_owner, _ = self.fixture()
        _public, private = self.observe(project, resource_owner)
        project.write("litai/.gitignore", b"# new foreign resident\n")
        with self.assertRaises(ProjectLayoutPlanError):
            ingress.require_current_observed_framework_selection(private)

    def test_exact_creation_tuple_is_sealed_and_close_retires_acquired_owners(self):
        project, resource_owner, _ = self.fixture()
        _public, private = self.observe(project, resource_owner)
        owners = private.creation_owners
        object.__setattr__(private, "creation_owners", ())
        try:
            with self.assertRaises(ProjectLayoutPlanError):
                ingress.require_original_observed_framework_selection(private)
        finally:
            object.__setattr__(private, "creation_owners", owners)
        ingress.close_observed_framework_selection(private)
        for owner in owners:
            with self.assertRaises(ProjectLayoutPlanError):
                production.require_original_finite_framework_creation(owner)

    def test_empty_tuple_preserves_pure_selection_public_bytes_and_constructor_default(
        self,
    ):
        project, resource_owner, _ = self.fixture()
        default, first = self.select(project, resource_owner)
        explicit, second = self.select(project, resource_owner, creation_owners=())
        self.assertEqual(default, explicit)
        self.assertEqual(first.creation_owners, ())
        self.assertEqual(second.creation_owners, ())
        self.assertEqual(default["owned_creations"], {})

    def test_codec_rehash_cannot_admit_unknown_or_mixed_creation_variants(self):
        project, resource_owner, _ = self.fixture()
        public, _private = self.observe(project, resource_owner)
        mutations = (
            ("from", "sha256:" + "a" * 64),
            ("logical", "custom.py"),
            ("owner", "initialized-file"),
            ("projection", "original-bytes"),
            ("source_proof", None),
            ("mode", 0o755),
            ("resource_identity", "sha256:" + "b" * 64),
        )
        for field, value in mutations:
            with self.subTest(field=field):
                changed = copy.deepcopy(public)
                changed["owned_creations"]["litai/.gitignore"][field] = value
                with self.assertRaises((ProjectLayoutPlanError, ValueError)):
                    decode_framework_authority_plan(self.rehash(changed))

    def test_codec_helper_creation_requires_actual_reviewed_bootstrap_move(self):
        project, resource_owner, _ = self.fixture(bootstrap=True)
        public, _private = self.observe(project, resource_owner)
        changed = copy.deepcopy(public)
        changed["owned_placements"].pop("scripts/bootstrap_litai.py")
        with self.assertRaises(ProjectLayoutPlanError):
            decode_framework_authority_plan(self.rehash(changed))

    def test_decoded_plan_never_reopens_original_selection_or_absence(self):
        project, resource_owner, _ = self.fixture()
        public, _private = self.observe(project, resource_owner)
        decoded = decode_framework_authority_plan(public)
        with self.assertRaises(ProjectLayoutPlanError):
            ingress.require_original_observed_framework_selection(decoded)
        with self.assertRaises(ProjectLayoutPlanError):
            production.require_original_finite_framework_creation(
                decoded["owned_creations"]["litai/.gitignore"]
            )

    def test_changed_factory_registration_refuses_before_foreign_dispatch(self):
        project, resource_owner, _ = self.fixture()
        captured = []
        original = production._register

        def record(owner):
            original(owner)
            captured.append(owner)

        # Original capture seam only records the genuine issued object.
        with patch.object(production, "_register", side_effect=record):
            # Factory implementation does not accept replacement registration.
            with self.assertRaises(ProjectLayoutPlanError):
                self.observe(project, resource_owner)
        self.assertEqual(captured, [])

    def test_helper_owner_with_incomplete_coordinate_map_refuses_without_rebaseline(
        self,
    ):
        project, resource_owner, proof = self.fixture(bootstrap=True)
        owner = production.observe_original_finite_framework_creation(
            resource_owner,
            "scripts/_bootstrap_processes.py",
            bootstrap_proof=proof,
            coordinate_map={
                "scripts/bootstrap_litai.py": "litai/scripts/bootstrap_litai.py",
                "scripts/_bootstrap_processes.py": (
                    "litai/scripts/_bootstrap_processes.py"
                ),
            },
        )
        self.addCleanup(production.close_original_finite_framework_creation, owner)
        with self.assertRaises(ProjectLayoutPlanError):
            self.select(project, resource_owner, proof, creation_owners=(owner,))
        production.require_current_finite_framework_creation(owner)

    def test_actual_bootstrap_source_drift_after_observation_refuses(self):
        project, resource_owner, _ = self.fixture(bootstrap=True)
        _public, private = self.observe(project, resource_owner)
        project.write("scripts/bootstrap_litai.py", b"# changed real bootstrap\n")
        with self.assertRaises(ProjectLayoutPlanError):
            ingress.require_current_observed_framework_selection(private)
