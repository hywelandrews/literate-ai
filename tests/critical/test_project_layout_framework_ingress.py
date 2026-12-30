"""Actual local observation/issuer guards; no migration/native qualification."""

from __future__ import annotations

import copy
import gc
import unittest
import weakref
from unittest.mock import patch

from literate_ai.adapters import project_layout_framework_ingress as production
from literate_ai.adapters import project_layout_framework_resources as resources
from literate_ai.adapters import project_layout_retained_source_observation as retained
from literate_ai.adapters.project_layout_planning import (
    ProjectLayoutObservation,
    ProjectLayoutPlanError,
)
from literate_ai.contracts import CatalogImportsFile
from tests.critical import test_project_layout_bounded_retained_source as converted
from tests.critical import test_project_layout_framework_source_proofs as support


class FrameworkIngressTests(unittest.TestCase):
    def fixture(self):
        helper = support.InitializedFrameworkProofTests("runTest")
        self.addCleanup(helper.doCleanups)
        project, resources = helper.fixture(content=b"# Original framework authority\n")
        # Current origin lookup is the existing explicitly modeled fixture seam.
        self.enterContext(
            patch.object(
                support.resources, "_read_current_origin", return_value=resources.origin
            )
        )
        observed = ProjectLayoutObservation(
            project.snapshot,
            project.context,
            project.inventory,
            project.observations,
            project.contents,
            project.bases,
        )
        public, selection = production.observe_existing_framework_authority(
            observed, resources=resources
        )
        self.addCleanup(production.close_observed_framework_selection, selection)
        return project, resources, public, selection

    def test_same_original_snapshot_context_resources_and_private_owner_are_retained(
        self,
    ):
        project, resources, public, selection = self.fixture()
        self.assertIs(selection.snapshot, project.snapshot)
        self.assertIs(selection.context, project.context)
        self.assertIs(selection.resources, resources)
        self.assertIs(selection.observation_owner.snapshot, project.snapshot)
        self.assertIs(selection.observation_owner.context, project.context)
        self.assertIs(selection.observation_owner.resources, resources)
        production.require_current_observed_framework_selection(selection)
        self.assertEqual(
            public["owned_placements"]["SKILL.md"]["destination"], "litai/SKILL.md"
        )
        self.assertNotIn("observation_owner", public)

    def test_standard_copy_slot_cache_keeps_observation_current(self):
        _project, _resources, _public, selection = self.fixture()
        # copyreg caches [] on this slotless record at its first deep copy,
        # e.g. inside a catalog provenance parse scope in the same process.
        copy.copy(object.__new__(CatalogImportsFile))
        self.assertEqual(vars(CatalogImportsFile).get("__slotnames__"), [])
        production.require_current_observed_framework_selection(selection)
        for value in (["foreign"], (), None):
            with (
                self.subTest(value=value),
                patch.object(CatalogImportsFile, "__slotnames__", value, create=True),
            ):
                with self.assertRaises(ProjectLayoutPlanError):
                    production.require_current_observed_framework_selection(selection)

    def test_pure_selection_and_copied_attached_selection_refuse_effect_origin(self):
        _project, _resources, _public, selection = self.fixture()
        copied = copy.copy(selection)
        with self.assertRaises(ProjectLayoutPlanError):
            production.require_original_observed_framework_selection(copied)
        object.__setattr__(copied, "observation_owner", None)
        with self.assertRaises(ProjectLayoutPlanError):
            production.require_original_observed_framework_selection(copied)

    def test_changed_app_source_or_managed_source_is_not_rebaselined(self):
        for path in ("application/main.py", "SKILL.md"):
            with self.subTest(path=path):
                project, _resources, _public, selection = self.fixture()
                project.write(path, project.contents[path] + b"changed\n")
                with self.assertRaises(ProjectLayoutPlanError):
                    production.require_current_observed_framework_selection(selection)

    def test_changed_private_action_and_public_plan_refuse_before_source_callback(self):
        _project, _resources, _public, selection = self.fixture()
        selection.owned_placements["SKILL.md"]["to"] = "sha256:" + "f" * 64
        with self.assertRaises(ProjectLayoutPlanError):
            production.require_current_observed_framework_selection(selection)

    def test_close_is_irreversible_even_if_caller_keeps_all_saved_fields(self):
        _project, _resources, _public, selection = self.fixture()
        production.close_observed_framework_selection(selection)
        with self.assertRaises(ProjectLayoutPlanError):
            production.require_original_observed_framework_selection(selection)

    def test_owned_unopened_coordination_sibling_does_not_rebase_source_files(self):
        project, _resources, _public, selection = self.fixture()
        project.write("litai/.literate/owned-coordination.lock", b"owned\n")
        production.require_current_observed_framework_selection(selection)

    def test_replaced_selection_descriptor_never_dispatches_foreign_getter(self):
        _project, _resources, _public, selection = self.fixture()
        calls = []

        class Foreign:
            def __get__(self, *_args):
                calls.append(True)
                return None

        with patch.object(
            production.FrameworkAuthoritySelection, "observation_owner", Foreign()
        ):
            with self.assertRaises(ProjectLayoutPlanError):
                production.require_original_observed_framework_selection(selection)
        self.assertEqual(calls, [])

    def test_no_registry_cycle_keeps_original_observation_after_selection_release(self):
        # No cleanup closure may retain this specific selection in this control.
        helper = support.InitializedFrameworkProofTests("runTest")
        self.addCleanup(helper.doCleanups)
        project, resources = helper.fixture(content=b"# Original framework authority\n")
        with patch.object(
            support.resources, "_read_current_origin", return_value=resources.origin
        ):
            observed = ProjectLayoutObservation(
                project.snapshot,
                project.context,
                project.inventory,
                project.observations,
                project.contents,
                project.bases,
            )
            _public, selection = production.observe_existing_framework_authority(
                observed, resources=resources
            )
        owner = weakref.ref(selection.observation_owner)
        selected = weakref.ref(selection)
        del selection
        gc.collect()
        self.assertIsNone(selected())
        self.assertIsNone(owner())


class IngressCallbackCustodyTests(unittest.TestCase):
    def observed(self):
        helper = FrameworkIngressTests("runTest")
        self.addCleanup(helper.doCleanups)
        return helper.fixture()

    def unobserved(self):
        helper = support.InitializedFrameworkProofTests("runTest")
        self.addCleanup(helper.doCleanups)
        project, owner = helper.fixture(content=b"# Original framework authority\n")
        observation = ProjectLayoutObservation(
            project.snapshot,
            project.context,
            project.inventory,
            project.observations,
            project.contents,
            project.bases,
        )
        return owner, observation

    def test_first_and_final_current_callbacks_refuse_foreign_capture_dispatch(self):
        _project, owner, _public, selection = self.observed()
        for ordinal in (1, 2):
            for name in (
                "_capture",
                "capture_framework_source_scope",
                "_producer_namespace",
                "_close_bound_source_nodes",
                "_git_pair",
            ):
                with self.subTest(ordinal=ordinal, name=name):
                    calls, foreign = [], []

                    def substituted(*_args, foreign=foreign, **_kwargs):
                        foreign.append(True)

                    original = getattr(production, name)

                    def origin(
                        calls=calls,
                        ordinal=ordinal,
                        name=name,
                        owner=owner,
                        substituted=substituted,
                    ):
                        calls.append(True)
                        if len(calls) == ordinal:
                            setattr(production, name, substituted)
                        return owner.origin

                    try:
                        with patch.object(resources, "_read_current_origin", origin):
                            with self.assertRaises(ProjectLayoutPlanError):
                                production.require_current_observed_framework_selection(
                                    selection
                                )
                    finally:
                        setattr(production, name, original)
                    self.assertEqual(len(calls), ordinal)
                    self.assertEqual(foreign, [])

    def test_factory_callback_refuses_before_any_next_local_getter_or_capture(self):
        owner, observation = self.unobserved()
        for name in (
            "_capture",
            "_metadata_paths",
            "_class_current",
            "_require",
            "_data",
            "_plain",
            "_check",
            "_invoke",
        ):
            with self.subTest(name=name):
                foreign = []

                def substituted(*_args, foreign=foreign, **_kwargs):
                    foreign.append(True)

                original = getattr(production, name)

                def origin(name=name, owner=owner, substituted=substituted):
                    setattr(production, name, substituted)
                    return owner.origin

                try:
                    with patch.object(resources, "_read_current_origin", origin):
                        with self.assertRaises(ProjectLayoutPlanError):
                            production.observe_existing_framework_authority(
                                observation, resources=owner
                            )
                finally:
                    setattr(production, name, original)
                self.assertEqual(foreign, [])

    def test_checker_self_substitution_does_not_loosen_admitted_currentness(self):
        _project, owner, _public, selection = self.observed()
        for name in (
            "_class_current",
            "_require",
            "_data",
            "_plain",
            "_check",
            "_invoke",
            "_cleanup",
        ):
            with self.subTest(name=name):
                foreign = []

                def substituted(*_args, foreign=foreign, **_kwargs):
                    foreign.append(True)

                original = getattr(production, name)

                def origin(name=name, owner=owner, substituted=substituted):
                    setattr(production, name, substituted)
                    return owner.origin

                try:
                    with patch.object(resources, "_read_current_origin", origin):
                        with self.assertRaises(ProjectLayoutPlanError):
                            production.require_current_observed_framework_selection(
                                selection
                            )
                finally:
                    setattr(production, name, original)
                self.assertEqual(foreign, [])

    def test_mutated_tables_cannot_rebaseline_original_checker(self):
        _project, owner, _public, selection = self.observed()
        for name in (
            "_ORIGINAL_CALLS",
            "_ORIGINAL_CONSTANTS",
            "_CLASSES",
            "_PRODUCERS",
            "_ACTIONS",
            "_SOURCE_FIELDS",
            "_OWNER_FIELDS",
        ):
            with self.subTest(name=name):
                original = getattr(production, name)

                def origin(name=name, owner=owner):
                    setattr(production, name, ())
                    return owner.origin

                try:
                    with patch.object(resources, "_read_current_origin", origin):
                        with self.assertRaises(ProjectLayoutPlanError):
                            production.require_current_observed_framework_selection(
                                selection
                            )
                finally:
                    setattr(production, name, original)

    # PROJECT-LAYOUT-001 (deferred to 1.5.0 with user approval): this synthetic
    # fixture places the wrapper Component under litai/ without recording the
    # placed bundle in its initialization baseline, so mixed-catalog provenance
    # resolves the root wrapper and observation refuses before the callbacks
    # under test. Re-enable once the fixture records placed wrapper provenance.
    @unittest.expectedFailure
    def test_actual_retained_current_callbacks_refuse_before_ingress_dispatch(self):
        for ordinal in (2, 3):
            with self.subTest(ordinal=ordinal):
                helper = converted.BoundedRetainedSourceTests("runTest")
                self.addCleanup(helper.doCleanups)
                project, old = helper.fixture()
                observation = ProjectLayoutObservation(
                    project.snapshot,
                    project.context,
                    project.inventory,
                    project.observations,
                    project.contents,
                    project.bases,
                )
                _public, selection = production.observe_existing_framework_authority(
                    observation,
                    resources=old.resources,
                )
                original_close = production.close_observed_framework_selection
                self.addCleanup(original_close, selection)
                calls, foreign = [], []
                original_capture = production._capture

                def origin(calls=calls, foreign=foreign, ordinal=ordinal, old=old):
                    calls.append(True)
                    if len(calls) == ordinal:
                        production._capture = lambda *_args, **_kwargs: foreign.append(
                            True
                        )
                    return old.resources.origin

                try:
                    with patch.object(resources, "_read_current_origin", origin):
                        with self.assertRaises(ProjectLayoutPlanError):
                            production.require_current_observed_framework_selection(
                                selection
                            )
                finally:
                    production._capture = original_capture
                self.assertEqual(len(calls), 3)
                self.assertEqual(foreign, [])

    def test_primary_baseexception_survives_checker_and_annotation_refusal(self):
        _project, owner, _public, selection = self.observed()
        foreign = []

        class OriginalFailure(BaseException):
            @property
            def __notes__(self):
                raise KeyboardInterrupt("annotation refusal")

        primary = OriginalFailure("original callback failure")
        original = production._check

        def origin():
            production._check = lambda: foreign.append(True)
            raise primary

        try:
            with patch.object(resources, "_read_current_origin", origin):
                with self.assertRaises(OriginalFailure) as caught:
                    production.require_current_observed_framework_selection(selection)
                self.assertIs(caught.exception, primary)
        finally:
            production._check = original
        self.assertEqual(foreign, [])

    def test_acquisition_cleanup_uses_original_closer_after_callback_substitution(self):
        helper = converted.BoundedRetainedSourceTests("runTest")
        self.addCleanup(helper.doCleanups)
        project, old = helper.fixture()
        observation = ProjectLayoutObservation(
            project.snapshot,
            project.context,
            project.inventory,
            project.observations,
            project.contents,
            project.bases,
        )
        acquired, foreign = [], []
        original_close = production.close_original_bounded_retained_source

        def origin():
            # Observe only original typed objects during the real origin callback;
            # no replacement production registration or factory is adopted.
            owner_type = type(old)
            for item in gc.get_objects():
                if (
                    type(item) is owner_type
                    and item is not old
                    and object.__getattribute__(item, "resources") is old.resources
                    and all(item is not known for known in acquired)
                ):
                    acquired.append(item)
            if acquired:
                production.close_original_bounded_retained_source = lambda *_args: (
                    foreign.append(True)
                )
            return old.resources.origin

        try:
            with patch.object(resources, "_read_current_origin", origin):
                with self.assertRaises(ProjectLayoutPlanError):
                    production.observe_existing_framework_authority(
                        observation, resources=old.resources
                    )
        finally:
            production.close_original_bounded_retained_source = original_close
        self.assertEqual(len(acquired), 1)
        self.assertEqual(foreign, [])
        with self.assertRaises(ProjectLayoutPlanError):
            retained.require_original_bounded_retained_source(acquired[0])
