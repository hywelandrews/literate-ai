"""Original issued initialized proofs + actual normal Component producers.

Installed-origin lookup alone is explicitly modeled, as in resource-owner tests.
No ComponentImport, remote acquisition, process execution or move qualification.
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import stat
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from literate_ai.adapters import project_layout_component_transition as transition
from literate_ai.adapters import project_layout_finite_creations as finite
from literate_ai.adapters import project_layout_framework_ingress as ingress
from literate_ai.adapters import project_layout_framework_resources as resources
from literate_ai.adapters import project_layout_framework_selection as selector
from literate_ai.adapters import project_layout_initialized_component_capture as capture
from literate_ai.adapters.component_lock_application import update_component_lock
from literate_ai.adapters.project_layout_framework_plan import (
    decode_framework_authority_plan,
)
from literate_ai.adapters.project_layout_planning import (
    ProjectLayoutObservation,
    ProjectLayoutPlanError,
)
from literate_ai.adapters.update_merge import UpdateBases
from literate_ai.contracts import (
    CatalogImportsFile,
    ContentIdentity,
    ProjectInitializationBaselineFile,
    canonical_identity,
    canonical_json_bytes,
)
from literate_ai.projects import serialize_project_configuration
from tests.critical import test_project_layout_framework_source_proofs as support

_LOCK_ARTIFACT_CACHE: dict[tuple[str, bytes | None], dict[str, tuple[bytes, int]]] = {}


class InitializedComponentCaptureTests(unittest.TestCase):
    def fixture(
        self,
        *,
        with_lock=False,
        contained=False,
        missing_historical=False,
        original_skill_content=None,
    ):
        helper = support.InitializedFrameworkProofTests("runTest")
        self.addCleanup(helper.doCleanups)
        project, previous = helper.fixture(content=original_skill_content)
        logical = "samples/hello-component/component.md"
        source = ("litai/" if contained else "") + logical
        # Exact current original sample has a one-file authored item. Its actual
        # declared external skills/Flavors/workflows/routing come from resources.
        for path, payload in previous.files.items():
            if path.startswith(("skills/", "flavors/", "workflows/", "routing/")):
                project.write(path, payload)
        # Remove the unrelated deliberately minimal inherited-Skill fixture;
        # this is an initialized Component with a genuine empty import catalog.
        (project.root / "skills/demo/SKILL.md").unlink()
        (project.root / "skills/demo").rmdir()
        project.imports = CatalogImportsFile(())
        project.write(
            "litai/.literate/imports.json",
            canonical_json_bytes(project.imports.to_dict()) + b"\n",
        )
        authored = resources.initialization._template_text(logical).encode()
        project.write(source, authored)
        for path, resource in resources.initialization._TEMPLATE_FILES.items():
            if path.startswith(
                ("flavors/os-macos/", "flavors/lang-python/", "flavors/os-base/")
            ):
                project.write(
                    path, resources.initialization._template_text(resource).encode()
                )
        project.definition = replace(
            project.definition,
            agent_skill="SKILL.md",
            component_roots=("samples", "litai/samples"),
            default_flavor_selectors=(
                "+flavor://literate-ai/os-macos",
                "+flavor://literate-ai/lang-python",
            ),
            flavor_roots=("flavors",),
            skill_roots=("skills",),
            workflow_roots=("workflows",),
            routing_roots=("routing",),
        )
        project.write(
            project.manifest, serialize_project_configuration(project.definition)
        )
        project.baseline = replace(
            project.baseline,
            files=tuple(
                sorted(
                    (
                        *project.baseline.files,
                        ProjectInitializationBaselineFile(
                            source,
                            len(authored),
                            ContentIdentity.parse_uri(support.identity(authored)),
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
        bases.advance("framework", source, authored)
        if missing_historical:
            bases.advance(
                "framework",
                logical.removesuffix("/component.md") + "/deleted-history.md",
                b"original historical bytes",
            )
        project.write("litai/.literate/update-bases.json", bases.serialized())
        # The normal planner validates every declared catalog directory.
        (project.root / "litai/samples").mkdir(parents=True, exist_ok=True)
        if with_lock:
            component_rel = source.removesuffix("/component.md")
            component_dir = project.root / component_rel
            cache_key = (source, original_skill_content)
            cached = _LOCK_ARTIFACT_CACHE.get(cache_key)
            if cached is None:
                before_files = {
                    p.relative_to(component_dir).as_posix()
                    for p in component_dir.rglob("*")
                    if p.is_file()
                }
                update_component_lock(
                    component_dir,
                    target_name="macos-host",
                    # Ordinary planning consumes the project's declared defaults.
                    flavor_selectors=(),
                    flavor_roots=(project.root / "flavors",),
                )
                cached = {
                    p.relative_to(component_dir).as_posix(): (
                        p.read_bytes(),
                        stat.S_IMODE(p.lstat().st_mode),
                    )
                    for p in sorted(component_dir.rglob("*"))
                    if p.is_file()
                    and p.relative_to(component_dir).as_posix() not in before_files
                }
                _LOCK_ARTIFACT_CACHE[cache_key] = cached
            else:
                for rel_path, (payload, mode) in cached.items():
                    target_path = component_dir / rel_path
                    target_path.parent.mkdir(parents=True, exist_ok=True)
                    target_path.write_bytes(payload)
                    os.chmod(target_path, mode)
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
            patch.object(
                resources, "_read_current_origin", return_value=previous.origin
            )
        )
        owner = resources.observe_original_framework_resources(observed)
        proof = helper.prove(project, owner, logical=logical, source_path=source)
        return project, owner, proof

    def select(self, project, owner, proof, **changes):
        arguments = dict(
            resources=owner,
            source_proofs=(proof,),
            update_bases=project.bases,
            contents=project.contents,
            observations=project.observations,
            source_held=(),
        )
        arguments.update(changes)
        return capture.capture_initialized_framework_component_transitions(
            project.snapshot, project.context, **arguments
        )

    def test_empty_actual_producer_inventory_is_not_an_invented_target(self):
        project, resources_owner, proof = self.fixture()
        (selected,) = self.select(project, resources_owner, proof)
        transition.require_original_component_transition(selected)
        transition.require_current_component_transition(selected)
        self.assertEqual(selected.source_kind, "initialized")
        self.assertIs(selected.initialized_source, proof)
        self.assertIsNone(selected.imported_source)
        self.assertEqual(selected.target_names, ())
        self.assertEqual(dict(selected.records), {})

    def test_actual_typed_lock_and_audit_use_original_shared_core(self):
        project, owner, proof = self.fixture(with_lock=True)
        (selected,) = self.select(project, owner, proof)
        self.assertEqual(selected.target_names, ("macos-host",))
        self.assertEqual(
            {row["kind"] for row in selected.records.values()},
            {"ComponentLock", "ComponentResolutionAudit"},
        )
        for path in selected.records:
            self.assertEqual(selected.original_contents[path], project.contents[path])
        transition.require_current_component_transition(selected)

    def test_copied_proof_and_copied_resource_owner_refuse(self):
        project, owner, proof = self.fixture()
        with self.assertRaises(ProjectLayoutPlanError):
            self.select(project, owner, copy.copy(proof))
        with self.assertRaises(ProjectLayoutPlanError):
            self.select(project, copy.copy(owner), proof)

    def test_same_type_proof_from_other_original_resource_owner_refuses(self):
        first, owner, proof = self.fixture()
        _other, other_owner, _proof = self.fixture()
        with self.assertRaises(ProjectLayoutPlanError):
            self.select(first, other_owner, proof)

    def test_original_source_file_and_native_directory_replacement_refuse(self):
        project, owner, proof = self.fixture()
        source = project.root / proof.source_path
        original = source.read_bytes()
        source.write_bytes(original + b"\nforeign\n")
        with self.assertRaises(ProjectLayoutPlanError):
            self.select(project, owner, proof)
        source.write_bytes(original)
        directory = source.parent
        retired = directory.with_name("retained-original")
        directory.rename(retired)
        shutil.copytree(retired, directory)
        with self.assertRaises(ProjectLayoutPlanError):
            self.select(project, owner, proof)

    def test_held_private_output_or_independent_child_is_never_opened(self):
        project, owner, proof = self.fixture()
        component = proof.source_path.removesuffix("/component.md")
        calls = []
        original_open = os.open
        for suffix, kind in (
            (".env", "private"),
            ("target", "output"),
            ("nested", "independent"),
        ):
            path = component + "/" + suffix
            row = {
                "path": path,
                "kind": kind,
                "reason": "unopened original scope",
                "source": False,
            }

            def observed(path_arg, *args, forbidden=path, **kwargs):
                if isinstance(path_arg, (str, os.PathLike)):
                    value = str(path_arg)
                    if value == str(project.root / forbidden) or value.startswith(
                        str(project.root / forbidden) + os.sep
                    ):
                        calls.append(value)
                        raise AssertionError("held target opened")
                return original_open(path_arg, *args, **kwargs)

            with patch.object(os, "open", observed):
                with self.assertRaisesRegex(ProjectLayoutPlanError, "held/unopened"):
                    self.select(project, owner, proof, source_held=(row,))
        self.assertEqual(calls, [])

    def test_unknown_private_child_after_observation_refuses_without_read(self):
        project, owner, proof = self.fixture()
        secret = project.root / proof.source_path.removesuffix("/component.md") / ".env"
        secret.write_bytes(b"modeled unopened private state")
        original_open = os.open
        reads = []

        def observed(path, *args, **kwargs):
            if isinstance(path, (str, os.PathLike)) and str(path) == str(secret):
                reads.append(path)
                raise AssertionError("unknown child read")
            return original_open(path, *args, **kwargs)

        with patch.object(os, "open", observed):
            with self.assertRaises(ProjectLayoutPlanError):
                self.select(project, owner, proof)
        self.assertEqual(reads, [])

    def test_missing_original_authored_member_or_extra_payload_refuses(self):
        project, owner, proof = self.fixture(missing_historical=True)
        with self.assertRaisesRegex(ProjectLayoutPlanError, "complete original"):
            self.select(project, owner, proof)
        project, owner, proof = self.fixture()
        extra = (
            project.root
            / proof.source_path.removesuffix("/component.md")
            / "unowned.md"
        )
        extra.write_bytes(b"not original initialized membership")
        with self.assertRaises(ProjectLayoutPlanError):
            self.select(project, owner, proof)

    def test_already_contained_component_returns_no_old_source_transition(self):
        project, owner, proof = self.fixture(contained=True)
        self.assertEqual(self.select(project, owner, proof), ())

    def test_original_native_oserror_preserved_as_same_primary_object(self):
        project, owner, proof = self.fixture()
        target = project.root / proof.source_path.removesuffix("/component.md")
        original = Path.lstat
        failure = OSError("original native source failure")

        def broken(path, *args, **kwargs):
            if path == target:
                raise failure
            return original(path, *args, **kwargs)

        with patch.object(Path, "lstat", broken):
            with self.assertRaises(OSError) as caught:
                self.select(project, owner, proof)
        self.assertIs(caught.exception, failure)


class InitializedComponentCompositionTests(unittest.TestCase):
    def fixture(self, *, with_lock=True, contained=False):
        helper = InitializedComponentCaptureTests("runTest")
        self.addCleanup(helper.doCleanups)
        return helper.fixture(with_lock=with_lock, contained=contained)

    def observe(self, project, resources_owner):
        observation = ProjectLayoutObservation(
            project.snapshot,
            project.context,
            project.inventory,
            project.observations,
            project.contents,
            project.bases,
        )
        result = ingress.observe_existing_framework_authority(
            observation, resources=resources_owner
        )
        self.addCleanup(ingress.close_observed_framework_selection, result[1])
        return result

    def capture(self, project, resources_owner, proof):
        return capture.capture_initialized_framework_component_transitions(
            project.snapshot,
            project.context,
            resources=resources_owner,
            source_proofs=(proof,),
            update_bases=project.bases,
            contents=project.contents,
            observations=project.observations,
            source_held=(),
        )

    def select(self, project, resources_owner, proof, endpoints=()):
        return selector.select_existing_framework_authority(
            project.snapshot,
            project.context,
            project.inventory,
            resources=resources_owner,
            source_proofs=(proof,),
            update_bases=project.bases,
            contents=project.contents,
            observations=project.observations,
            component_endpoints=endpoints,
        )

    def rehash(self, plan):
        plan["plan_identity"] = canonical_identity(
            {key: value for key, value in plan.items() if key != "plan_identity"}
        ).uri
        return plan

    def test_default_observer_joins_actual_initialized_typed_producers(self):
        project, resources_owner, _proof = self.fixture()
        before = dict(project.contents)
        public, selected = self.observe(project, resources_owner)
        (endpoint,) = selected.component_endpoints
        self.assertEqual(endpoint.source_kind, "initialized")
        self.assertIsNone(endpoint.imported_source)
        self.assertTrue(
            any(
                proof is endpoint.initialized_source for proof in selected.source_proofs
            )
        )
        self.assertEqual(len(endpoint.records), 2)
        for path, content in endpoint.original_contents.items():
            row = public["placements"][path]
            self.assertEqual(row["owner"], "original-component-producer")
            self.assertEqual(row["from"], row["to"])
            self.assertEqual(row["destination"], "litai/" + path)
            self.assertEqual(selected.rewritten_contents[row["destination"]], content)
        self.assertFalse(
            any(
                row["owner"] == "component-producer"
                for row in public["required_owners"]
            )
        )
        for path, content in before.items():
            self.assertEqual((project.root / path).read_bytes(), content)
        ingress.require_current_observed_framework_selection(selected)

    def test_original_read_entrypoint_reaches_component_capture(self):
        project, _resources, _proof = self.fixture()
        public, selected = ingress.read_existing_framework_authority(project.root)
        self.addCleanup(ingress.close_observed_framework_selection, selected)
        self.assertEqual(len(selected.component_endpoints), 1)
        self.assertEqual(
            {row["owner"] for row in public["placements"].values()},
            {"initialized-file", "original-component-producer"},
        )
        ingress.require_current_observed_framework_selection(selected)

    def test_empty_inventory_has_no_invented_target_or_record(self):
        project, resources_owner, _proof = self.fixture(with_lock=False)
        public, selected = self.observe(project, resources_owner)
        (endpoint,) = selected.component_endpoints
        self.assertEqual(endpoint.target_names, ())
        self.assertEqual(dict(endpoint.records), {})
        self.assertTrue(
            all(
                row["owner"] != "original-component-producer"
                for row in public["placements"].values()
            )
        )
        self.assertIn(endpoint.initialized_source.source_path, public["placements"])

    def test_typed_records_are_not_fabricated_initialization_rows(self):
        project, resources_owner, _proof = self.fixture()
        _public, selected = self.observe(project, resources_owner)
        (endpoint,) = selected.component_endpoints
        baseline = json.loads(
            selected.rewritten_contents["litai/.literate/initialization-baseline.json"]
        )
        original = json.loads(
            project.contents["litai/.literate/initialization-baseline.json"]
        )
        self.assertEqual(len(baseline["files"]), len(original["files"]))
        paths = {row["path"] for row in baseline["files"]}
        self.assertFalse(paths & {"litai/" + path for path in endpoint.records})
        self.assertFalse(set(endpoint.coordination_paths) & set(selected.placements))
        definition = json.loads(selected.rewritten_contents[project.manifest])
        self.assertEqual(definition["component_roots"], ["litai/samples"])

    def test_missing_original_transition_remains_explicit_blocker(self):
        project, resources_owner, proof = self.fixture()
        public, selected = self.select(project, resources_owner, proof)
        self.assertEqual(selected.component_endpoints, ())
        self.assertFalse(public["applicable"])
        self.assertTrue(
            any(
                row["owner"] == "component-producer"
                for row in public["required_owners"]
            )
        )

    def test_copied_or_foreign_original_transition_refuses(self):
        project, resources_owner, proof = self.fixture()
        (endpoint,) = self.capture(project, resources_owner, proof)
        with self.assertRaises(ProjectLayoutPlanError):
            self.select(project, resources_owner, proof, (copy.copy(endpoint),))
        other, other_resources, other_proof = self.fixture()
        with self.assertRaises(ProjectLayoutPlanError):
            self.select(other, other_resources, other_proof, (endpoint,))

    def test_pure_component_projection_does_not_reopen_source(self):
        project, resources_owner, proof = self.fixture()
        endpoints = self.capture(project, resources_owner, proof)
        with (
            patch.object(Path, "open", side_effect=AssertionError("pure file read")),
            patch.object(Path, "stat", side_effect=AssertionError("pure file stat")),
            patch.object(Path, "lstat", side_effect=AssertionError("pure file lstat")),
            patch.object(os, "open", side_effect=AssertionError("pure native open")),
        ):
            public, selected = self.select(project, resources_owner, proof, endpoints)
        self.assertIs(selected.component_endpoints, endpoints)
        self.assertEqual(
            len(
                [
                    row
                    for row in public["placements"].values()
                    if row["owner"] == "original-component-producer"
                ]
            ),
            2,
        )

    def test_duplicate_original_transition_refuses(self):
        project, resources_owner, proof = self.fixture()
        (endpoint,) = self.capture(project, resources_owner, proof)
        with self.assertRaises(ProjectLayoutPlanError):
            self.select(project, resources_owner, proof, (endpoint, endpoint))

    def test_decoded_producer_plan_does_not_restore_original_admission(self):
        project, resources_owner, _proof = self.fixture()
        public, _selected = self.observe(project, resources_owner)
        decoded = decode_framework_authority_plan(public)
        with self.assertRaises(ProjectLayoutPlanError):
            ingress.require_original_observed_framework_selection(decoded)
        with self.assertRaises(ProjectLayoutPlanError):
            transition.require_original_component_transition(
                next(iter(decoded["placements"].values()))
            )

    def test_codec_refuses_mixed_component_producer_variants(self):
        project, resources_owner, _proof = self.fixture()
        public, selected = self.observe(project, resources_owner)
        path = next(iter(selected.component_endpoints[0].records))
        for field, value in (
            ("projection", "finite-template"),
            ("logical", "elsewhere/record.json"),
            ("destination", "elsewhere/record.json"),
            ("to", "sha256:" + "f" * 64),
            ("source_proof", None),
            ("resource_identity", "sha256:" + "f" * 64),
        ):
            with self.subTest(field=field):
                changed = copy.deepcopy(public)
                changed["placements"][path][field] = value
                with self.assertRaises((ProjectLayoutPlanError, ValueError)):
                    decode_framework_authority_plan(self.rehash(changed))

    def test_component_tuple_is_sealed_by_original_observation(self):
        project, resources_owner, _proof = self.fixture()
        _public, selected = self.observe(project, resources_owner)
        old = selected.component_endpoints
        object.__setattr__(selected, "component_endpoints", ())
        try:
            with self.assertRaises(ProjectLayoutPlanError):
                ingress.require_original_observed_framework_selection(selected)
        finally:
            object.__setattr__(selected, "component_endpoints", old)
        ingress.require_current_observed_framework_selection(selected)

    def test_actual_record_drift_expires_observation(self):
        project, resources_owner, _proof = self.fixture()
        _public, selected = self.observe(project, resources_owner)
        path = next(iter(selected.component_endpoints[0].records))
        (project.root / path).write_bytes(project.contents[path] + b"\n")
        with self.assertRaises(ProjectLayoutPlanError):
            ingress.require_current_observed_framework_selection(selected)

    def test_original_producer_destination_alias_is_not_overwritten(self):
        project, resources_owner, proof = self.fixture()
        target = (
            "litai/"
            + proof.source_path.removesuffix("/component.md")
            + "/Component.lock.json"
        )
        project.write(target, b"foreign target\n")
        with self.assertRaises(ProjectLayoutPlanError):
            self.observe(project, resources_owner)
        self.assertEqual((project.root / target).read_bytes(), b"foreign target\n")

    def test_origin_callback_cannot_replace_destination_failure_dispatch(self):
        project, resources_owner, _proof = self.fixture()
        _public, selected = self.observe(project, resources_owner)
        calls = []
        original = finite._fail

        def origin():
            finite._fail = lambda *_args: calls.append(True)
            return resources_owner.origin

        try:
            with patch.object(resources, "_read_current_origin", origin):
                with self.assertRaises(ProjectLayoutPlanError):
                    ingress.require_current_observed_framework_selection(selected)
        finally:
            finite._fail = original
        self.assertEqual(calls, [])

    def test_late_producer_destination_alias_expires_original_observation(self):
        project, resources_owner, proof = self.fixture()
        _public, selected = self.observe(project, resources_owner)
        target = (
            "litai/"
            + proof.source_path.removesuffix("/component.md")
            + "/Component.lock.json"
        )
        project.write(target, b"late unrelated target\n")
        with self.assertRaises(ProjectLayoutPlanError):
            ingress.require_current_observed_framework_selection(selected)
        self.assertEqual(
            (project.root / target).read_bytes(), b"late unrelated target\n"
        )

    def test_occupied_producer_destination_is_rejected_without_payload_open(self):
        project, resources_owner, proof = self.fixture()
        relative = (
            "litai/"
            + proof.source_path.removesuffix("/component.md")
            + "/component.lock.json"
        )
        project.write(relative, b"unrelated existing payload\n")
        target = project.root / relative
        original = os.open
        calls = []

        def guarded(path, *args, **kwargs):
            if isinstance(path, (str, os.PathLike)) and str(path) == str(target):
                calls.append(True)
                raise AssertionError("occupied target payload opened")
            return original(path, *args, **kwargs)

        with patch.object(os, "open", guarded):
            with self.assertRaises(ProjectLayoutPlanError):
                self.observe(project, resources_owner)
        self.assertEqual(calls, [])
        self.assertEqual(target.read_bytes(), b"unrelated existing payload\n")

    def test_default_observer_does_not_open_held_private_component_child(self):
        project, resources_owner, proof = self.fixture()
        secret = project.root / proof.source_path.removesuffix("/component.md") / ".env"
        secret.write_bytes(b"modeled private fixture, no real credential\n")
        original = os.open
        calls = []

        def guarded(path, *args, **kwargs):
            if isinstance(path, (str, os.PathLike)) and str(path) == str(secret):
                calls.append(True)
                raise AssertionError("held private child opened")
            return original(path, *args, **kwargs)

        with patch.object(os, "open", guarded):
            with self.assertRaises(ProjectLayoutPlanError):
                self.observe(project, resources_owner)
        self.assertEqual(calls, [])
