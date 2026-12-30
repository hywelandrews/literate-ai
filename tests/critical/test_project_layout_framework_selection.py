"""Actual resource/file proof inputs; pure projection, no writer or gate claim."""

from __future__ import annotations

import copy
import json
import unittest
from dataclasses import replace
from pathlib import Path, PurePosixPath, PureWindowsPath
from unittest.mock import patch

from jsonschema import Draft202012Validator

from literate_ai._filesystem import stat_identity_value
from literate_ai.adapters import project_layout_framework_resources as resources
from literate_ai.adapters import project_layout_framework_selection as production
from literate_ai.adapters.project_layout_framework_plan import (
    decode_framework_authority_plan,
)
from literate_ai.adapters.project_layout_framework_result import (
    SCHEMA as RESULT_SCHEMA,
)
from literate_ai.adapters.project_layout_framework_result import (
    decode_framework_authority_result,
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
from tests.critical import test_project_layout_framework_source_proofs as support
from tests.support.fixtures_test_schema_catalog import V2_ROOT, SchemaCatalog


class ExistingFrameworkSelectionTests(unittest.TestCase):
    def fixture(self, content=b"# Original framework authority\n"):
        helper = support.InitializedFrameworkProofTests("runTest")
        self.addCleanup(helper.doCleanups)
        project, owner = helper.fixture(content=content)
        proof = helper.prove(project, owner)
        return project, owner, proof

    def select(self, project, owner, proof, **overrides):
        arguments = dict(
            resources=owner,
            source_proofs=(proof,),
            update_bases=project.bases,
            contents=project.contents,
            observations=project.observations,
        )
        arguments.update(overrides)
        return production.select_existing_framework_authority(
            project.snapshot, project.context, project.inventory, **arguments
        )

    def catalog_fixture(self, *, extra=False, dot_link=False, contained=False):
        helper = support.InitializedFrameworkProofTests("runTest")
        self.addCleanup(helper.doCleanups)
        project, original = helper.fixture()
        files = {
            logical: content
            for logical, content in original.files.items()
            if logical.startswith("flavors/os-base/")
        }
        self.assertIn("flavors/os-base/flavor.md", files)
        if dot_link:
            files["flavors/os-base/flavor.md"] += (
                b"\n[original toolchain](./toolchain.cdx.json)\n"
            )
        rows = list(project.baseline.files)
        bases = UpdateBases(project.root)
        for logical, content in files.items():
            source = "litai/" + logical if contained else logical
            project.write(source, content)
            rows.append(
                ProjectInitializationBaselineFile(
                    source,
                    len(content),
                    ContentIdentity.parse_uri(support.identity(content)),
                )
            )
            bases.advance("framework", source, content)
        if extra:
            project.write("flavors/os-base/custom-application.txt", b"keep local\n")
        project.baseline = replace(
            project.baseline, files=tuple(sorted(rows, key=lambda row: row.path))
        )
        project.write(
            "litai/.literate/initialization-baseline.json",
            canonical_json_bytes(project.baseline.to_dict()) + b"\n",
        )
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
        with patch.object(
            resources, "_read_current_origin", return_value=original.origin
        ):
            owner = resources.observe_original_framework_resources(observed)
        proofs = tuple(
            helper.prove(
                project,
                owner,
                logical=logical,
                source_path="litai/" + logical if contained else logical,
            )
            for logical in sorted(files)
        )
        return project, owner, proofs, files

    def test_actual_initialized_catalog_item_remains_byte_identical(self):
        project, owner, proofs, files = self.catalog_fixture()
        public, private = self.select(project, owner, proofs[0], source_proofs=proofs)
        self.assertEqual(set(public["placements"]), set(files))
        for logical, original in files.items():
            self.assertEqual(private.rewritten_contents["litai/" + logical], original)
            self.assertEqual(
                public["placements"][logical]["from"],
                public["placements"][logical]["to"],
            )
        self.assertNotIn("skills/demo/SKILL.md", public["placements"])

    def test_imported_and_protected_catalog_fallback_preserves_other_placements(self):
        for key, contained in (
            (key, contained)
            for key in ("protected_paths", "imported_paths")
            for contained in (False, True)
        ):
            with self.subTest(key=key, contained=contained):
                project, owner, _proofs, files = self.catalog_fixture(
                    contained=contained
                )
                helper = support.InitializedFrameworkProofTests("runTest")
                proof = helper.prove(project, owner)
                before = dict(project.contents)
                _baseline, baseline_private = self.select(project, owner, proof)
                sources = {"litai/" + path if contained else path for path in files}
                public, private = self.select(
                    project,
                    owner,
                    proof,
                    **{key: frozenset(sources)},
                )
                self.assertIn("SKILL.md", public["owned_placements"])
                self.assertTrue(set(files).isdisjoint(public["owned_placements"]))
                self.assertTrue(sources.isdisjoint(public["placements"]))
                self.assertEqual(
                    private.rewritten_contents["litai/SKILL.md"],
                    baseline_private.rewritten_contents["litai/SKILL.md"],
                )
                self.assertTrue(sources.isdisjoint(private.rewritten_contents))
                for source in sources:
                    self.assertEqual(private.original_contents[source], before[source])
                self.assertEqual(project.contents, before)

    def test_resident_producer_projection_keeps_exact_history_and_source_identities(
        self,
    ):
        project, owner, proof = self.fixture()
        before_bases = project.contents["litai/.literate/update-bases.json"]
        before_baseline = project.contents[
            "litai/.literate/initialization-baseline.json"
        ]
        public, private = self.select(project, owner, proof)
        self.assertEqual(
            private.original_contents["litai/.literate/update-bases.json"], before_bases
        )
        self.assertEqual(
            private.original_contents["litai/.literate/initialization-baseline.json"],
            before_baseline,
        )
        baseline = json.loads(
            private.rewritten_contents["litai/.literate/initialization-baseline.json"]
        )
        row = next(row for row in baseline["files"] if row["path"] == "litai/SKILL.md")
        original = json.loads(before_baseline)
        old_row = next(row for row in original["files"] if row["path"] == "SKILL.md")
        self.assertEqual(
            {key: value for key, value in row.items() if key != "path"},
            {key: value for key, value in old_row.items() if key != "path"},
        )
        bases = json.loads(
            private.rewritten_contents["litai/.literate/update-bases.json"]
        )
        self.assertNotIn("SKILL.md", bases["framework"])
        self.assertEqual(bases["framework"]["litai/SKILL.md"], proof.source_identity)
        self.assertEqual(
            project.bases.scopes["framework"]["SKILL.md"], proof.source_identity
        )
        self.assertEqual(
            public["resident_edits"]["litai/.literate/initialization-baseline.json"][
                "source_proof"
            ],
            None,
        )

    def test_extra_unowned_catalog_child_holds_entire_initialized_item(self):
        project, owner, proofs, _files = self.catalog_fixture(extra=True)
        public, private = self.select(project, owner, proofs[0], source_proofs=proofs)
        self.assertFalse(public["placements"])
        self.assertFalse(public["applicable"])
        self.assertNotIn("flavors/", private.coordinate_map)
        self.assertTrue(
            any(
                row["owner"] == "initializer-catalog"
                for row in public["required_owners"]
            )
        )

    def test_catalog_raw_dot_link_keeps_meaning_without_byte_normalization(self):
        project, owner, proofs, files = self.catalog_fixture(dot_link=True)
        public, private = self.select(project, owner, proofs[0], source_proofs=proofs)
        self.assertEqual(set(public["placements"]), set(files))
        content = private.rewritten_contents["litai/flavors/os-base/flavor.md"]
        self.assertIn(b"](./toolchain.cdx.json)", content)
        self.assertEqual(content, files["flavors/os-base/flavor.md"])

    def test_original_proof_projects_only_its_file_without_io_or_app_changes(self):
        project, owner, proof = self.fixture()
        before = dict(project.contents)
        with (
            patch.object(Path, "open", side_effect=AssertionError("selector I/O")),
            patch.object(Path, "stat", side_effect=AssertionError("selector stat")),
            patch.object(Path, "lstat", side_effect=AssertionError("selector lstat")),
        ):
            public, private = self.select(project, owner, proof)
        self.assertEqual(set(public["owned_placements"]), {"SKILL.md"})
        self.assertEqual(public["placements"], {})
        self.assertEqual(
            private.rewritten_contents["litai/SKILL.md"], proof.source_bytes
        )
        self.assertEqual(project.contents, before)
        self.assertNotIn("application/main.py", private.rewritten_contents)
        self.assertNotIn("CHANGELOG.md", private.rewritten_contents)
        self.assertFalse(public["writes"])
        self.assertFalse(public["full_containment"])
        self.assertNotIn("source_bytes", str(public))

    def test_occupied_destination_cannot_be_adopted_even_with_identical_bytes(self):
        project, owner, proof = self.fixture()
        contents = dict(project.contents)
        contents["litai/SKILL.md"] = proof.source_bytes
        observations = dict(project.observations)
        observations["litai/SKILL.md"] = dict(project.observations["SKILL.md"])
        with self.assertRaises(ProjectLayoutPlanError):
            self.select(
                project, owner, proof, contents=contents, observations=observations
            )

    def test_protected_imported_and_foreign_copied_proofs_refuse(self):
        project, owner, proof = self.fixture()
        for key in ("protected_paths", "imported_paths"):
            with self.subTest(key=key), self.assertRaises(ProjectLayoutPlanError):
                self.select(project, owner, proof, **{key: frozenset({"SKILL.md"})})
        with self.assertRaises(ProjectLayoutPlanError):
            self.select(project, owner, copy.copy(proof))

    def test_missing_original_reference_is_explicit_not_synthetic_closure(self):
        project, owner, proof = self.fixture(b"See [guide](docs/missing-guide.md).\n")
        public, _private = self.select(project, owner, proof)
        self.assertFalse(public["applicable"])
        self.assertTrue(
            any(row["owner"] == "reference-scope" for row in public["required_owners"])
        )

    def test_opaque_source_blocks_closed_plan_and_is_not_directory_disposal(self):
        project, owner, proof = self.fixture()
        public, private = self.select(
            project,
            owner,
            proof,
            source_held=({"path": "docs/private", "source": True, "reason": "opaque"},),
        )
        self.assertFalse(public["applicable"])
        self.assertNotIn("docs/", private.coordinate_map)
        self.assertTrue(
            any(row["owner"] == "source-scope" for row in public["required_owners"])
        )

    def test_renderer_descriptor_replacement_never_runs_foreign_getter(self):
        project, owner, proof = self.fixture()
        calls = []

        class Foreign:
            def __get__(self, *_args):
                calls.append(True)
                return production._TEMPLATE

        with patch.object(
            production.ProjectScaffoldPlacement, "template_content", Foreign()
        ):
            with self.assertRaises(ProjectLayoutPlanError):
                self.select(project, owner, proof)
        self.assertEqual(calls, [])


class FrameworkPlanCodecTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        helper = ExistingFrameworkSelectionTests("runTest")
        cls._helper = helper
        project, owner, proof = helper.fixture()
        cls._plan_template, _private = helper.select(project, owner, proof)

    @classmethod
    def tearDownClass(cls):
        cls._helper.doCleanups()

    def setUp(self):
        self.plan = copy.deepcopy(self._plan_template)

    def seal(self, value):
        value.pop("plan_identity", None)
        value["plan_identity"] = canonical_identity(value).uri
        return value

    def test_schema_and_codec_join_actual_projection_and_return_detached_data(self):
        schema_path = (
            Path(__file__).parents[2]
            / "schemas/v2/project-layout-framework-authority.schema.json"
        )
        schema = json.loads(schema_path.read_bytes())
        Draft202012Validator.check_schema(schema)
        Draft202012Validator(schema).validate(self.plan)
        reopened = decode_framework_authority_plan(self.plan)
        self.assertEqual(reopened, self.plan)
        self.assertIsNot(reopened, self.plan)
        reopened["owned_placements"].clear()
        self.assertTrue(self.plan["owned_placements"])

    def test_unknown_field_version_and_old_mode_refuse_even_with_rehashed_record(self):
        for key, replacement in (
            ("raw_source", "not public"),
            ("schema", "literate-ai/project-layout-framework-authority@2"),
            ("transaction_mode", "contained-catalog-continuation"),
        ):
            changed = copy.deepcopy(self.plan)
            changed[key] = replacement
            with self.subTest(key=key), self.assertRaises(ProjectLayoutPlanError):
                decode_framework_authority_plan(self.seal(changed))

    def test_foreign_mixed_action_field_is_not_legacy_compatible_by_accident(self):
        changed = copy.deepcopy(self.plan)
        changed["owned_placements"]["SKILL.md"]["links"] = []
        with self.assertRaises(ProjectLayoutPlanError):
            decode_framework_authority_plan(self.seal(changed))

    def test_immutable_byte_mode_cannot_claim_transformed_bytes(self):
        changed = copy.deepcopy(self.plan)
        row = changed["owned_placements"].pop("SKILL.md")
        row["projection"] = "original-bytes"
        row["to"] = "sha256:" + "f" * 64
        changed["placements"]["SKILL.md"] = row
        with self.assertRaises(ProjectLayoutPlanError):
            decode_framework_authority_plan(self.seal(changed))

    def test_portable_aliases_and_aliased_file_ancestors_refuse(self):
        for source in ("skill.md", "skill.md/child.md"):
            changed = copy.deepcopy(self.plan)
            row = copy.deepcopy(changed["owned_placements"]["SKILL.md"])
            row["destination"] = "litai/independent-target.md"
            row["logical"] = source
            changed["owned_placements"][source] = row
            with self.subTest(source=source), self.assertRaises(ProjectLayoutPlanError):
                decode_framework_authority_plan(self.seal(changed))

    def test_moved_destination_cannot_also_be_a_resident_edit(self):
        changed = copy.deepcopy(self.plan)
        row = dict(changed["owned_placements"]["SKILL.md"])
        destination = row.pop("destination")
        changed["resident_edits"][destination] = row
        with self.assertRaises(ProjectLayoutPlanError):
            decode_framework_authority_plan(self.seal(changed))

    def test_lossless_native_ids_accept_canonical_wide_reject_small_strings_bool(self):
        changed = copy.deepcopy(self.plan)
        changed["root_node"][1] = stat_identity_value(1 << 100)
        self.assertEqual(decode_framework_authority_plan(self.seal(changed)), changed)
        for value in ("5", True, 1 << 100):
            changed = copy.deepcopy(self.plan)
            changed["root_node"][1] = value
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(ProjectLayoutPlanError, "native identity"),
            ):
                # Invalid wide integers cannot themselves be canonically hashed.
                # The decoder must reject native representation before plan hash.
                decode_framework_authority_plan(changed)

    def test_requirements_effect_claim_and_hash_cannot_be_overridden(self):
        for key, replacement in (("writes", True), ("full_containment", True)):
            changed = copy.deepcopy(self.plan)
            changed[key] = replacement
            with self.subTest(key=key), self.assertRaises(ProjectLayoutPlanError):
                decode_framework_authority_plan(self.seal(changed))
        changed = copy.deepcopy(self.plan)
        changed["required_owners"] = [
            {"path": "SKILL.md", "owner": "original", "reason": "not admitted"}
        ]
        changed["applicable"] = True
        with self.assertRaises(ProjectLayoutPlanError):
            decode_framework_authority_plan(self.seal(changed))
        changed = copy.deepcopy(self.plan)
        changed["project_id"] += "-foreign"
        with self.assertRaises(ProjectLayoutPlanError):
            decode_framework_authority_plan(changed)


class FrameworkAuthorityResultTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        helper = ExistingFrameworkSelectionTests("runTest")
        cls._helper = helper
        project, resources_owner, proof = helper.fixture()
        plan, _selection = helper.select(project, resources_owner, proof)
        assert plan["applicable"], plan["required_owners"]
        cls._value_template = {
            "schema": RESULT_SCHEMA,
            "operation": "apply",
            "plan": plan,
            "journal": str(
                project.root
                / "litai/.literate"
                / (
                    "framework-placement-"
                    + canonical_identity({"layout_plan": plan["plan_identity"]}).digest
                )
            ),
            "writes": True,
            "applied": True,
            "producer_state": "unclassified",
            "full_containment": False,
            "qualification": False,
        }

    @classmethod
    def tearDownClass(cls):
        cls._helper.doCleanups()

    def setUp(self):
        self.value = copy.deepcopy(self._value_template)

    def test_apply_and_recover_preserve_original_plan_and_do_not_share_mutable_data(
        self,
    ):
        catalog = SchemaCatalog(V2_ROOT)
        for operation in ("apply", "recover"):
            value = copy.deepcopy(self.value)
            if operation == "recover":
                value["operation"] = operation
                value.pop("applied")
                value.pop("producer_state")
                value["rolled_back"] = True
                value["retained_scaffolding"] = []
            catalog.validate(RESULT_SCHEMA, value)
            result = decode_framework_authority_result(value)
            self.assertEqual(result, value)
            self.assertIsNot(result["plan"], value["plan"])

    def test_standard_schema_registry_resolves_the_original_embedded_plan(self):
        from jsonschema.exceptions import ValidationError
        from referencing import Registry, Resource

        registry = Registry()
        documents = {}
        for name in (
            "project-layout-framework-authority",
            "project-layout-framework-authority-result",
        ):
            document = json.loads((V2_ROOT / (name + ".schema.json")).read_bytes())
            documents[name] = document
            registry = registry.with_resource(
                document["$id"], Resource.from_contents(document)
            )
        registry = registry.crawl()
        self.assertEqual(
            registry.resolver().lookup(RESULT_SCHEMA).contents["$id"], RESULT_SCHEMA
        )
        validator = Draft202012Validator(
            documents["project-layout-framework-authority-result"], registry=registry
        )
        validator.validate(self.value)
        changed = copy.deepcopy(self.value)
        changed["plan"]["writes"] = True
        with self.assertRaises(ValidationError):
            validator.validate(changed)

    def test_codec_never_reopens_source_or_journal(self):
        with (
            patch.object(Path, "open", side_effect=AssertionError("codec opened")),
            patch.object(Path, "stat", side_effect=AssertionError("codec statted")),
            patch.object(Path, "lstat", side_effect=AssertionError("codec lstat")),
        ):
            self.assertEqual(decode_framework_authority_result(self.value), self.value)

    def test_placement_cannot_claim_renewal_containment_or_qualification(self):
        for field, replacement in (
            ("producer_state", "current"),
            ("full_containment", True),
            ("qualification", True),
            ("writes", False),
            ("writes", 1),
            ("applied", 1),
            ("operation", []),
        ):
            with self.subTest(field=field):
                value = copy.deepcopy(self.value)
                value[field] = replacement
                with self.assertRaises(ProjectLayoutPlanError):
                    decode_framework_authority_result(value)

    def test_unknown_fields_and_operation_substitution_refuse(self):
        for addition in (
            {"restored_owner": {}},
            {"rolled_back": True},
            {"operation": "recover"},
            {"operation": "finalize"},
        ):
            with self.assertRaises(ProjectLayoutPlanError):
                decode_framework_authority_result({**self.value, **addition})

    def test_callback_shaped_fields_are_not_compared_or_copied(self):
        calls = []

        class Foreign:
            def __eq__(self, _other):
                calls.append("comparison")
                return True

            def __deepcopy__(self, _memo):
                calls.append("copy")
                return self

        with self.assertRaises(ProjectLayoutPlanError):
            decode_framework_authority_result(
                {**self.value, "producer_state": Foreign()}
            )
        self.assertEqual(calls, [])

    def test_journal_must_match_the_exact_acknowledged_project_and_plan(self):
        for journal in (
            self.value["journal"] + "-other",
            "litai/.literate/relative",
            "",
        ):
            with self.assertRaises(ProjectLayoutPlanError):
                decode_framework_authority_result({**self.value, "journal": journal})

    def test_foreign_native_path_spelling_is_data_only_and_not_host_dependent(self):
        for project, path_type in (
            (r"C:\work\project", PureWindowsPath),
            (r"\\server\share\project", PureWindowsPath),
            ("/tmp/project", PurePosixPath),
        ):
            value = copy.deepcopy(self.value)
            value["plan"]["project"] = project
            value["plan"]["plan_identity"] = canonical_identity(
                {
                    key: item
                    for key, item in value["plan"].items()
                    if key != "plan_identity"
                }
            ).uri
            value["journal"] = str(
                path_type(project)
                / "litai/.literate"
                / (
                    "framework-placement-"
                    + canonical_identity(
                        {"layout_plan": value["plan"]["plan_identity"]}
                    ).digest
                )
            )
            self.assertEqual(decode_framework_authority_result(value), value)

    def test_recovery_scaffolding_must_remain_in_original_destination_scope(self):
        value = copy.deepcopy(self.value)
        value["operation"] = "recover"
        value.pop("applied")
        value.pop("producer_state")
        value["rolled_back"] = True
        for retained in (
            ["../outside"],
            ["application"],
            ["litai/foreign"],
            ["litai/scripts", "litai/scripts"],
        ):
            with self.assertRaises((ProjectLayoutPlanError, ValueError)):
                decode_framework_authority_result(
                    {**value, "retained_scaffolding": retained}
                )
