"""Owned local source + actual read owners; retained metadata explicitly modeled.

Installed-origin lookup is the established resource-fixture seam. No baseline,
native process, executable, source move, receipt or release success is fabricated.
"""

from __future__ import annotations

import copy
import gc
import json
import os
import unittest
from dataclasses import fields, replace
from unittest.mock import patch

from literate_ai.adapters import (
    project_layout_converter_coordinates as converter_coordinates,
)
from literate_ai.adapters import (
    project_layout_framework_observation as source_observation,
)
from literate_ai.adapters import project_layout_framework_resources as resources
from literate_ai.adapters import (
    project_layout_retained_source_observation as production,
)
from literate_ai.adapters.harness_inventory import HARNESS_INVENTORY_SCHEMA
from literate_ai.adapters.harness_tree import (
    SOURCE_SCOPE_SCHEMA,
    _identity,
    observe_retained_source_bytes,
    observe_retained_tree,
)
from literate_ai.adapters.project_layout_planning import (
    ProjectLayoutObservation,
    ProjectLayoutPlanError,
)
from literate_ai.contracts import (
    ContentIdentity,
    ProjectInitializationBaselineFile,
    canonical_json_bytes,
)
from literate_ai.projects import serialize_project_configuration
from tests.critical import test_project_layout_framework_resources as support


class BoundedRetainedSourceTests(unittest.TestCase):
    def test_read_port_and_guard_code_are_checked_by_original_source_caller(self):
        _project, owner = self.fixture()
        for function in (
            production.retained_metadata_absence,
            production.retained_metadata_absence_guard,
        ):
            with self.subTest(boundary=function.__name__):
                original = function.__code__
                try:
                    function.__code__ = original.replace(co_name="changed")
                    with self.assertRaisesRegex(ValueError, "read port changed"):
                        production.require_original_bounded_retained_source(owner)
                finally:
                    function.__code__ = original

    def test_new_metadata_methods_reject_same_object_code_mutation(self):
        _project, owner = self.fixture()
        for name in ("__init__", "read_coordinate", "project_context"):
            with self.subTest(method=name):
                function = getattr(production._Metadata, name)
                original_code = function.__code__
                try:
                    function.__code__ = original_code.replace(co_name="changed")
                    with self.assertRaisesRegex(ValueError, "metadata method changed"):
                        production.require_original_bounded_retained_source(owner)
                finally:
                    function.__code__ = original_code

    def test_new_metadata_optional_default_rejects_in_place_mutation(self):
        _project, owner = self.fixture()
        keywords = production._Metadata.read_coordinate.__kwdefaults__
        with patch.dict(keywords, optional=True):
            with self.assertRaisesRegex(ValueError, "metadata method changed"):
                production.require_original_bounded_retained_source(owner)

    def fixture(self):
        project, _observed, origin = support.framework_fixture(self)
        implementation = "components/legacy-project-wrapper/implementation"
        source_root = project.root / implementation
        payload = b"# original never executed\r\n" + str(source_root).encode() + b"\r\n"
        project.write(implementation + "/main.py", payload)
        project.write(
            "litai/components/legacy-project-wrapper/component.md",
            b"# Original legacy wrapper role fixture; no execution admission\n",
        )
        scope = {
            "schema": SOURCE_SCOPE_SCHEMA,
            "policy": "filesystem-pruned@1",
            "paths": ["main.py"],
            "paths_identity": _identity(["main.py"]),
            "excluded_roots": [],
            "excluded": [],
        }
        inventory = {
            "schema": HARNESS_INVENTORY_SCHEMA,
            "findings": [],
            "commands": {},
            "stages": [],
            "ci": {},
            "source_scope": scope,
        }
        project.write(
            "litai/.literate/legacy-lift-shift.json",
            canonical_json_bytes({"implementation_directory": implementation}) + b"\n",
        )
        project.write(
            "litai/.literate/harness-inventory.json",
            canonical_json_bytes(inventory) + b"\n",
        )
        project.refresh()
        project.inventory["retained_implementation"] = implementation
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
        resource_owner = resources.observe_original_framework_resources(observed)
        owner = production.observe_original_bounded_retained_source(
            observed, resource_owner
        )
        self.addCleanup(production.close_original_bounded_retained_source, owner)
        return project, owner

    def test_actual_raw_and_normalized_source_protocol_match_original_observer(self):
        _project, owner = self.fixture()
        raw = observe_retained_source_bytes(owner.root, owner.scope)
        source_tree = observe_retained_tree(owner.root, owner.scope)["source_tree"]
        self.assertEqual(owner.raw, raw)
        self.assertEqual(
            production.bounded_retained_source_tree_for(
                owner, owner.root, owner.inventory
            ),
            source_tree,
        )

    def test_changed_source_refuses_even_after_restoring_bytes(self):
        _project, owner = self.fixture()
        original = (owner.root / "main.py").read_bytes()
        (owner.root / "main.py").write_bytes(original + b"changed\n")
        with self.assertRaises(ProjectLayoutPlanError):
            production.require_current_bounded_retained_source(owner)
        # Restoring exact bytes does not adopt a new inode/stamp baseline.
        (owner.root / "main.py").write_bytes(original)
        with self.assertRaises(ProjectLayoutPlanError):
            production.require_current_bounded_retained_source(owner)

    def test_closed_parent_source_owner_cannot_be_reopened_from_saved_data(self):
        _project, owner = self.fixture()
        production.close_original_bounded_retained_source(owner)
        with self.assertRaises(ProjectLayoutPlanError):
            production.require_current_bounded_retained_source(owner)
        with self.assertRaises(ProjectLayoutPlanError):
            production.require_original_bounded_retained_source(copy.copy(owner))

    def test_copied_or_forged_scope_and_changed_callback_never_dispatch(self):
        _project, owner = self.fixture()
        forged = object.__new__(type(owner))
        for name in production._FIELDS:
            object.__setattr__(forged, name, object.__getattribute__(owner, name))
        for foreign in (copy.copy(owner), forged):
            with self.assertRaises(ProjectLayoutPlanError) as refusal:
                production.require_current_bounded_retained_source(foreign)
            self.assertIn("factory", str(refusal.exception))
        calls = []
        object.__setattr__(owner, "_guard", lambda: calls.append(True))
        with self.assertRaises(ProjectLayoutPlanError):
            production.require_current_bounded_retained_source(owner)
        self.assertEqual(calls, [])

    def test_original_process_identity_cannot_be_recreated_from_saved_scope(self):
        _project, owner = self.fixture()
        original_pid = os.getpid()
        with patch.object(production.os, "getpid", return_value=original_pid + 1):
            with self.assertRaises(ProjectLayoutPlanError):
                production.require_original_bounded_retained_source(owner)

    def test_changed_original_scope_record_is_not_readopted(self):
        project, owner = self.fixture()
        path = "litai/.literate/harness-inventory.json"
        project.write(path, project.contents[path] + b" ")
        with self.assertRaises(ProjectLayoutPlanError):
            production.require_current_bounded_retained_source(owner)

    def test_source_root_replacement_and_new_undeclared_file_are_terminal(self):
        for mutation in ("replace", "extra"):
            with self.subTest(mutation=mutation):
                _project, owner = self.fixture()
                if mutation == "replace":
                    owner.root.rename(owner.root.with_name("original-retained"))
                    owner.root.mkdir()
                    (owner.root / "main.py").write_bytes(b"replacement\n")
                else:
                    (owner.root / "undeclared.py").write_bytes(b"not adopted\n")
                with self.assertRaises(ProjectLayoutPlanError):
                    production.require_current_bounded_retained_source(owner)

    def test_even_declared_private_source_stays_unopened_before_native_probe(self):
        _project, owner = self.fixture()
        (owner.root / ".env.local").write_bytes(b"public dummy fixture; never a key\n")
        native = owner.root.lstat()
        original = source_observation._named

        def named(cursor, name):
            if name == ".env.local":
                raise AssertionError("private fixture native probe")
            return original(cursor, name)

        with patch.object(source_observation, "_named", named):
            _nodes, contents, held = source_observation._capture_bound_source_scope(
                owner.root,
                (native.st_dev, native.st_ino, native.st_mode),
                required_paths=(".env.local", "main.py"),
            )
        self.assertNotIn(".env.local", contents)
        self.assertTrue(
            any(row["path"] == ".env.local" and row["source"] for row in held)
        )

    def test_last_original_resource_callback_cannot_change_source_or_producer(self):
        for subject in ("source", "producer"):
            with self.subTest(subject=subject):
                project, owner = self.fixture()
                calls = []

                def origin(calls=calls, subject=subject, owner=owner, project=project):
                    calls.append(True)
                    if len(calls) == 2:
                        if subject == "source":
                            (owner.root / "main.py").write_bytes(b"late mutation\n")
                        else:
                            path = "litai/.literate/harness-inventory.json"
                            project.write(path, project.contents[path] + b" ")
                    return owner.resources.origin

                with patch.object(resources, "_read_current_origin", origin):
                    with self.assertRaises(ProjectLayoutPlanError):
                        production.require_current_bounded_retained_source(owner)
                self.assertEqual(len(calls), 2)


class ConverterInputCustodyTests(unittest.TestCase):
    def fixture(self, *, ambiguous=False):
        helper = BoundedRetainedSourceTests("runTest")
        self.addCleanup(helper.doCleanups)
        project, old = helper.fixture()
        selected = dict(old.converter_coordinates)
        self.assertEqual(len(selected), 7)
        if ambiguous:
            project.definition = replace(
                project.definition, skill_roots=("skills", "litai/skills")
            )
            project.write(
                project.manifest, serialize_project_configuration(project.definition)
            )
        original_rows = {row.path: row for row in project.baseline.files}
        payloads = {}
        for logical, actual in selected.items():
            content = b"original local converter candidate: " + logical.encode() + b"\n"
            payloads[actual] = content
            project.write(actual, content)
            original_rows[actual] = ProjectInitializationBaselineFile(
                actual,
                len(content),
                ContentIdentity.parse_uri(resources._identity(content)),
            )
            if ambiguous and logical.startswith("skills/"):
                other = "litai/" + actual
                project.write(other, content)
                original_rows[other] = replace(original_rows[actual], path=other)
        project.baseline = replace(
            project.baseline,
            files=tuple(original_rows[path] for path in sorted(original_rows)),
        )
        project.write(
            "litai/.literate/initialization-baseline.json",
            canonical_json_bytes(project.baseline.to_dict()) + b"\n",
        )
        project.refresh()
        project.inventory["retained_implementation"] = (
            old.layout.implementation_directory
        )
        project.rehash()
        observed = ProjectLayoutObservation(
            project.snapshot,
            project.context,
            project.inventory,
            project.observations,
            project.contents,
            project.bases,
        )
        with patch.object(
            resources, "_read_current_origin", return_value=old.resources.origin
        ):
            current_resources = resources.observe_original_framework_resources(observed)
            owner = production.observe_original_bounded_retained_source(
                observed, current_resources
            )
        self.addCleanup(production.close_original_bounded_retained_source, owner)
        return project, owner, payloads

    def test_all_seven_actual_before_files_are_captured_without_current_prefix_guess(
        self,
    ):
        _project, owner, payloads = self.fixture()
        self.assertEqual(len(owner.converter_coordinates), 7)
        self.assertEqual(owner.converter_ambiguities, ())
        self.assertEqual(
            owner.converter_coordinates["litai.harness.mk"], "litai.harness.mk"
        )
        self.assertEqual(
            owner.converter_coordinates[
                "components/legacy-project-wrapper/component.md"
            ],
            "components/legacy-project-wrapper/component.md",
        )
        for path, content in payloads.items():
            self.assertEqual(owner.records[path], content)
            self.assertEqual(
                owner.record_observations[path]["identity"],
                resources._identity(content),
            )

    def test_each_actual_converter_payload_is_freshly_guarded(self):
        project, owner, payloads = self.fixture()
        for ordinal in range(7):
            with self.subTest(ordinal=ordinal):
                path = sorted(payloads)[ordinal]
                original = payloads[path]
                project.write(path, original + b"changed\n")
                try:
                    with self.assertRaises(ProjectLayoutPlanError):
                        production.require_current_bounded_retained_source(owner)
                finally:
                    project.write(path, original)

    def test_ambiguous_original_addresses_do_not_select_first_existing_copy(self):
        _project, owner, payloads = self.fixture(ambiguous=True)
        logical = "skills/specification-to-source/legacy-project-shim/SKILL.md"
        self.assertEqual(owner.converter_ambiguities, (logical,))
        self.assertNotIn(logical, owner.converter_coordinates)
        self.assertEqual(owner.records[logical], payloads[logical])
        self.assertEqual(owner.records["litai/" + logical], payloads[logical])


class ConverterAddressCustodyTests(unittest.TestCase):
    def fixture(self):
        helper = BoundedRetainedSourceTests("runTest")
        self.addCleanup(helper.doCleanups)
        return helper.fixture()

    def read(self, owner, snapshot=None):
        return converter_coordinates.original_converter_input_addresses(
            owner.snapshot if snapshot is None else snapshot,
            owner.resources,
            wrapper_component=owner.layout.wrapper_component,
        )

    def test_replaced_delegate_is_refused_before_foreign_dispatch(self):
        _project, owner = self.fixture()
        for name in (
            "original_framework_initialization",
            "retained_scaffold_coordinate",
            "require_original_framework_resources",
        ):
            calls = []

            def foreign(*_args, calls=calls):
                calls.append(True)

            with patch.object(converter_coordinates, name, foreign):
                with self.assertRaises(ProjectLayoutPlanError):
                    self.read(owner)
            self.assertEqual(calls, [])

    def test_changed_finite_inventory_never_adopts_new_entries(self):
        _project, owner = self.fixture()
        with patch.object(
            converter_coordinates,
            "_CATALOG_ENTRIES",
            converter_coordinates._CATALOG_ENTRIES
            + (("skills/foreign/secret.md", "skill_roots"),),
        ):
            with self.assertRaises(ProjectLayoutPlanError):
                self.read(owner)

    def test_copied_or_foreign_snapshot_refuses_before_snapshot_reads(self):
        _project, owner = self.fixture()

        class Foreign:
            def __getattribute__(self, _name):
                raise AssertionError("foreign snapshot read")

        for snapshot in (copy.copy(owner.snapshot), Foreign()):
            with self.assertRaises(ProjectLayoutPlanError):
                self.read(owner, snapshot)

    def test_wrapper_must_be_original_plain_text(self):
        _project, owner = self.fixture()

        class Foreign(str):
            def encode(self, *_args, **_kwargs):
                raise AssertionError("foreign wrapper callback")

        with self.assertRaises(ProjectLayoutPlanError):
            converter_coordinates.original_converter_input_addresses(
                owner.snapshot,
                owner.resources,
                wrapper_component=Foreign(owner.layout.wrapper_component),
            )

    def test_original_decoder_callback_cannot_change_inventory_before_next_delegate(
        self,
    ):
        _project, owner = self.fixture()
        original = json.loads
        entries = converter_coordinates._CATALOG_ENTRIES

        def decode(*args, **kwargs):
            result = original(*args, **kwargs)
            converter_coordinates._CATALOG_ENTRIES = entries + (
                ("routing/foreign.json", "routing_roots"),
            )
            return result

        with (
            patch.object(json, "loads", decode),
            patch.object(converter_coordinates, "_CATALOG_ENTRIES", entries),
        ):
            with self.assertRaises(ProjectLayoutPlanError):
                self.read(owner)


class RetainedSourceCallbackCustodyTests(unittest.TestCase):
    def fixture(self):
        helper = BoundedRetainedSourceTests("runTest")
        self.addCleanup(helper.doCleanups)
        return helper.fixture()

    def observation(self, project):
        return ProjectLayoutObservation(
            project.snapshot,
            project.context,
            project.inventory,
            project.observations,
            project.contents,
            project.bases,
        )

    def find_new_owner(self, original, found):
        owner_type = type(original)
        for item in gc.get_objects():
            if (
                type(item) is owner_type
                and item is not original
                and object.__getattribute__(item, "resources") is original.resources
                and all(item is not old for old in found)
            ):
                found.append(item)

    def test_first_and_final_origin_callbacks_refuse_before_foreign_dispatch(self):
        _project, owner = self.fixture()
        for ordinal in (1, 2):
            for name in (
                "_capture",
                "_capture_bound_source_scope",
                "_close_bound_source_nodes",
                "_producer_namespace",
                "_raw",
            ):
                with self.subTest(ordinal=ordinal, name=name):
                    calls, foreign = [], []
                    original = getattr(production, name)

                    def replacement(*_args, foreign=foreign, **_kwargs):
                        foreign.append(True)

                    def origin(
                        name=name,
                        ordinal=ordinal,
                        replacement=replacement,
                        owner=owner,
                        calls=calls,
                    ):
                        calls.append(True)
                        if len(calls) == ordinal:
                            setattr(production, name, replacement)
                        return owner.resources.origin

                    try:
                        with patch.object(resources, "_read_current_origin", origin):
                            with self.assertRaises(ProjectLayoutPlanError):
                                production.require_current_bounded_retained_source(
                                    owner
                                )
                    finally:
                        setattr(production, name, original)
                    self.assertEqual(len(calls), ordinal)
                    self.assertEqual(foreign, [])

    def test_factory_origin_refuses_before_capture_and_registration(self):
        project, owner = self.fixture()
        for name in (
            "_capture",
            "_capture_bound_source_scope",
            "_close_bound_source_nodes",
            "_Metadata",
            "_raw",
            "_register",
            "_class_current",
            "_require",
            "_check",
            "_invoke",
        ):
            with self.subTest(name=name):
                original = getattr(production, name)
                foreign = []

                def replacement(*_args, foreign=foreign, **_kwargs):
                    foreign.append(True)

                def origin(name=name, replacement=replacement, owner=owner):
                    setattr(production, name, replacement)
                    return owner.resources.origin

                try:
                    with patch.object(resources, "_read_current_origin", origin):
                        with self.assertRaises(ProjectLayoutPlanError):
                            production.observe_original_bounded_retained_source(
                                self.observation(project), owner.resources
                            )
                finally:
                    setattr(production, name, original)
                self.assertEqual(foreign, [])

    def test_checker_and_table_replacements_never_rebaseline_originals(self):
        _project, owner = self.fixture()
        for name in (
            "_class_current",
            "_require",
            "_json_data",
            "_check",
            "_invoke",
            "_cleanup",
            "_ORIGINAL_FUNCTIONS",
            "_ORIGINAL_CONSTANTS",
            "_METADATA_CLASSES",
            "_NAMESPACE",
            "_FIELDS",
            "_BASES",
            "_MRO",
        ):
            with self.subTest(name=name):
                original = getattr(production, name)
                foreign = []

                def replacement(*_args, foreign=foreign, **_kwargs):
                    foreign.append(True)

                def origin(name=name, replacement=replacement, owner=owner):
                    setattr(production, name, replacement)
                    return owner.resources.origin

                try:
                    with patch.object(resources, "_read_current_origin", origin):
                        with self.assertRaises(ProjectLayoutPlanError):
                            production.require_current_bounded_retained_source(owner)
                finally:
                    setattr(production, name, original)
                self.assertEqual(foreign, [])

    def test_preexisting_checker_replacement_refuses_before_origin_callback(self):
        _project, owner = self.fixture()
        for name in ("_class_current", "_require", "_check", "_invoke"):
            with self.subTest(name=name):
                original = getattr(production, name)
                foreign, origins = [], []

                def replacement(*_args, foreign=foreign, **_kwargs):
                    foreign.append(True)

                def origin(owner=owner, origins=origins):
                    origins.append(True)
                    return owner.resources.origin

                try:
                    setattr(production, name, replacement)
                    with patch.object(resources, "_read_current_origin", origin):
                        with self.assertRaises(ProjectLayoutPlanError):
                            production.require_current_bounded_retained_source(owner)
                finally:
                    setattr(production, name, original)
                self.assertEqual(origins, [])
                self.assertEqual(foreign, [])

    def test_changed_metadata_descriptor_getter_never_runs(self):
        _project, owner = self.fixture()
        cls = production._Metadata
        original = vars(cls)["read"]
        foreign = []

        class Changed:
            def __get__(self, *_args):
                foreign.append(True)
                return original

        def origin():
            cls.read = Changed()
            return owner.resources.origin

        try:
            with patch.object(resources, "_read_current_origin", origin):
                with self.assertRaises(ProjectLayoutPlanError):
                    production.require_current_bounded_retained_source(owner)
        finally:
            cls.read = original
        self.assertEqual(foreign, [])

    def test_primary_baseexception_survives_checker_and_annotation_refusal(self):
        _project, owner = self.fixture()
        original = production._check
        foreign = []

        class OriginalFailure(BaseException):
            @property
            def __notes__(self):
                raise KeyboardInterrupt("hostile notes")

        primary = OriginalFailure("original provider failure")

        def origin():
            production._check = lambda: foreign.append(True)
            raise primary

        try:
            with patch.object(resources, "_read_current_origin", origin):
                with self.assertRaises(OriginalFailure) as caught:
                    production.require_current_bounded_retained_source(owner)
                self.assertIs(caught.exception, primary)
        finally:
            production._check = original
        self.assertEqual(foreign, [])

    def test_registered_factory_owner_cleanup_uses_fixed_original_closer(self):
        project, old = self.fixture()
        acquired, foreign = [], []
        original_close = production.close_original_bounded_retained_source

        def origin():
            self.find_new_owner(old, acquired)
            if acquired:
                production.close_original_bounded_retained_source = lambda *_args: (
                    foreign.append(True)
                )
            return old.resources.origin

        try:
            with patch.object(resources, "_read_current_origin", origin):
                with self.assertRaises(ProjectLayoutPlanError):
                    production.observe_original_bounded_retained_source(
                        self.observation(project), old.resources
                    )
        finally:
            production.close_original_bounded_retained_source = original_close
        self.assertEqual(len(acquired), 1)
        self.assertEqual(foreign, [])
        with self.assertRaises(ProjectLayoutPlanError):
            production.require_original_bounded_retained_source(acquired[0])
        production.require_current_bounded_retained_source(old)

    def test_registered_factory_primary_error_preserved_and_owner_retired(self):
        project, old = self.fixture()
        acquired, foreign = [], []
        original_close = production.close_original_bounded_retained_source

        class OriginalFailure(BaseException):
            @property
            def __notes__(self):
                raise SystemExit("hostile annotation")

        primary = OriginalFailure("original factory currentness failure")

        def origin():
            self.find_new_owner(old, acquired)
            if acquired:
                production.close_original_bounded_retained_source = lambda *_args: (
                    foreign.append(True)
                )
                raise primary
            return old.resources.origin

        try:
            with patch.object(resources, "_read_current_origin", origin):
                with self.assertRaises(OriginalFailure) as caught:
                    production.observe_original_bounded_retained_source(
                        self.observation(project), old.resources
                    )
                self.assertIs(caught.exception, primary)
        finally:
            production.close_original_bounded_retained_source = original_close
        self.assertEqual(len(acquired), 1)
        self.assertEqual(foreign, [])
        with self.assertRaises(ProjectLayoutPlanError):
            production.require_original_bounded_retained_source(acquired[0])

    def test_fixed_original_close_still_retires_owner_after_export_substitution(self):
        _project, owner = self.fixture()
        original_close = production.close_original_bounded_retained_source
        original_check = production._check
        foreign = []
        try:
            production._check = lambda: foreign.append(True)
            original_close(owner)
        finally:
            production._check = original_check
        with self.assertRaises(ProjectLayoutPlanError):
            production.require_original_bounded_retained_source(owner)
        self.assertEqual(foreign, [])

    def test_original_fields_scope_data_and_normalized_protocol_are_unchanged(self):
        _project, owner = self.fixture()
        self.assertEqual(
            tuple(field.name for field in fields(owner)),
            (
                "snapshot",
                "context",
                "resources",
                "layout",
                "root",
                "inventory",
                "scope",
                "paths",
                "raw",
                "nodes",
                "contents",
                "records",
                "record_observations",
                "converter_coordinates",
                "converter_ambiguities",
                "_guard",
            ),
        )
        scope, paths, raw = production.bounded_retained_source_data_for(
            owner, owner.root, owner.inventory
        )
        self.assertIs(scope, owner.scope)
        self.assertIs(paths, owner.paths)
        self.assertIs(raw, owner.raw)
        normalized = production.bounded_retained_source_tree_for(
            owner, owner.root, owner.inventory
        )
        self.assertEqual(normalized["scope"], "authored-source")
        self.assertEqual(normalized["file_count"], len(owner.paths))
