"""End-to-end public CLI journeys for qualified native child addition and revision.

Exercises real retained-parent Make harness receipts, canonical conversion
authority, native-project registry, physical child tree capture, qualification
readers, journaled publication, recovery, rollback, and separate consumer
execution without mocking native_child_* transaction or publication layers.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from literate_ai.adapters import conversion_authority as conversion
from literate_ai.adapters import native_child_publication as publication
from literate_ai.adapters.authority import FileAuthorityProjectionStore
from literate_ai.adapters.component_lock_planning import (
    FilesystemComponentLockPlanner,
)
from literate_ai.adapters.component_locks import ComponentLockStore
from literate_ai.adapters.component_resolution_audits import (
    ComponentResolutionAuditStore,
)
from literate_ai.adapters.native_child_inputs import ChildQualificationSelection
from literate_ai.adapters.native_child_plans import read_current_parent
from literate_ai.adapters.project_validation import validated_project_authority_identity
from literate_ai.adapters.qualification_authority import qualification_verifier_case_map
from literate_ai.adapters.repository_lineage import FilesystemRepositoryLineageStore
from literate_ai.adapters.standard_lifecycle_binding import (
    resolve_standard_project_lifecycle_driver,
)
from literate_ai.application.component_lock_resolution import ComponentLockResolver
from literate_ai.authority import ComponentAuthorityLifecycle
from literate_ai.contracts import (
    ContentIdentity,
    RepositoryLineage,
    RepositoryParentSelection,
    StandardProjectLifecycleDriver,
    canonical_identity,
    load_current_standard_lifecycle_policy,
)
from literate_ai.contracts.authoring_markdown import (
    parse_authoring_markdown,
    render_authoring_markdown,
)
from literate_ai.contracts.operator_adoption import ConversionAuthorityStage
from literate_ai.projects import LoadedProject, ProjectConfigurationStore, ProjectError
from literate_ai.source_to_specification.host_qualification import (
    LocalQualificationCase,
    LocalQualificationProfile,
)
from literate_ai.source_to_specification.promotion_materialization import (
    SOURCE_PROMOTION_PROVENANCE_SCHEMA,
    PromotionInputKind,
    SourcePromotionInput,
    SourcePromotionMaterializer,
    VerifiedSourcePromotionEvidence,
)
from literate_ai.test_receipts import inspect_project_test_receipt
from tests.support import fixtures_test_cli_locked_generation as locked_fixtures
from tests.support import (
    fixtures_test_qualification_lifecycle_runner as lifecycle_fixtures,
)
from tests.support import fixtures_test_retained_harness_receipts as retained
from tests.support import (
    fixtures_test_retained_provider_generation as generation_fixtures,
)
from tests.support import (
    fixtures_test_standard_lifecycle_binding_adapter as binding_fixtures,
)
from tests.support.fixtures_test_project_cli import invoke
from tests.support.fixtures_test_project_configuration import _definition


def _host_os_target() -> str:
    name = platform.system().lower()
    if name == "darwin":
        return "macos"
    if name in {"windows", "freebsd"}:
        return name
    return "linux"


def _openspec_body(title: str, behavior: str) -> str:
    return (
        f"# {title}\n\n"
        f"## Purpose\n\n{behavior}\n\n"
        f"## Requirements\n\n"
        f"### Requirement: {title} returns deterministic value\n"
        f"The library SHALL return {behavior}.\n\n"
        f"#### Scenario: Deterministic call\n"
        f"- **WHEN** the consumer invokes `value()`\n"
        f"- **THEN** it returns {behavior}\n"
    )


def _child_authority_digest(root: Path) -> ContentIdentity:
    files = {}
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.is_symlink():
            relative = path.relative_to(root).as_posix()
            files[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
    return canonical_identity({"child-authority-files": files})


class QualifiedNativeChildLifecycleJourneyTests(unittest.TestCase):
    """Real parent/child CLI journeys across add, revise, consumer, and recovery."""

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls._class_temp = tempfile.TemporaryDirectory(prefix="litai-nclj-")
        cls.addClassCleanup(cls._class_temp.cleanup)
        cls._base = Path(cls._class_temp.name).resolve()
        cls._parent = cls._base / "parent"
        cls._outside_dir = cls._base / "outside"
        cls._outside_dir.mkdir()
        cls._host_os = _host_os_target()

        cls._installed_temp = tempfile.TemporaryDirectory(prefix="litai-nclj-dist-")
        cls.addClassCleanup(cls._installed_temp.cleanup)
        cls._distribution = binding_fixtures.FakeDistribution(
            Path(cls._installed_temp.name)
        )
        cls._policy = load_current_standard_lifecycle_policy()
        cls._observation = binding_fixtures.observe(cls._distribution)
        cls._driver = StandardProjectLifecycleDriver(
            cls._observation.identity, cls._policy.identity
        )

        # Build the expensive adopted+receipt parent once and snapshot both the
        # RETAINED-ready state and the QUALIFIED+a-v1 state at canonical path
        # `cls._parent` so every test restores an identical clean copy.
        retained._legacy_project(cls._parent)
        retained._adapter().initialize(
            cls._parent,
            flavor_selectors=retained._selectors(cls._parent),
            source_intelligence_provider="none",
            convert=True,
        )
        candidate = cls._outside_dir / "retained-receipt.json"
        for argv in (
            ("run-retained", str(candidate), "--worker-id", "local"),
            ("update", str(candidate)),
        ):
            status, result = retained._invoke(
                "project", "test-receipt", *argv, "--project", str(cls._parent)
            )
            if status != 0:
                raise AssertionError(
                    f"class setup test-receipt {argv} failed: {result}"
                )
        cls._retained_snapshot = cls._base / "snapshot-retained"
        shutil.copytree(cls._parent, cls._retained_snapshot, symlinks=True)

        builder = cls(
            "test_add_then_revise_with_unchanged_sibling_and_separate_consumer_v2"
        )
        builder.base = cls._base
        builder.root = cls._parent
        builder.outside = cls._outside_dir
        builder.host_os = cls._host_os
        builder.distribution = cls._distribution
        builder.policy = cls._policy
        builder.observation = cls._observation
        builder.driver = cls._driver

        def _class_validate(
            project_root: Path, *, synchronize_source_intelligence: bool = False
        ):
            resolved = Path(project_root).resolve()
            if resolved == cls._parent:
                return validated_project_authority_identity(
                    project_root,
                    synchronize_source_intelligence=synchronize_source_intelligence,
                )
            return _child_authority_digest(resolved)

        with (
            mock.patch(
                "literate_ai.adapters.retained_provider_authority."
                "resolve_standard_project_lifecycle_driver",
                side_effect=lambda driver: resolve_standard_project_lifecycle_driver(
                    driver,
                    distribution_observer=lambda: binding_fixtures.observe(
                        cls._distribution
                    ),
                    policy_loader=lambda: cls._policy,
                ),
            ),
            mock.patch(
                "literate_ai.adapters.native_child_plans."
                "validated_project_authority_identity",
                side_effect=_class_validate,
            ),
        ):
            cls._child_a_v1 = builder._create_qualified_child(
                "a-v1",
                project_id="lib-counter",
                component_name="counter",
                spec_body=_openspec_body("Counter v1", "integer 1"),
                contract_body="# Public API v1\n\n`value() -> 1`\n",
                run_tag="a-v1",
                return_value=1,
            )
            builder._register_and_qualify_parent(cls._child_a_v1)
        cls._qualified_snapshot = cls._base / "snapshot-qualified"
        shutil.copytree(cls._parent, cls._qualified_snapshot, symlinks=True)

    def setUp(self) -> None:
        self.base = self._base
        self.root = self._parent
        if self.root.exists():
            shutil.rmtree(self.root)
        shutil.copytree(self._qualified_snapshot, self.root, symlinks=True)
        outside_tmp = tempfile.TemporaryDirectory(prefix="litai-nclj-out-")
        self.addCleanup(outside_tmp.cleanup)
        self.outside = Path(outside_tmp.name).resolve()
        self.host_os = self._host_os
        self.distribution = self._distribution
        self.policy = self._policy
        self.observation = self._observation
        self.driver = self._driver

        self._binding_patch = mock.patch(
            "literate_ai.adapters.retained_provider_authority."
            "resolve_standard_project_lifecycle_driver",
            side_effect=lambda driver: resolve_standard_project_lifecycle_driver(
                driver,
                distribution_observer=lambda: binding_fixtures.observe(
                    self.distribution
                ),
                policy_loader=lambda: self.policy,
            ),
        )
        self._binding_patch.start()
        self.addCleanup(self._binding_patch.stop)

        # Parent uses the real project validator; minimal fixture children omit
        # full repository onboarding layouts and bind their complete file bytes.
        real_validate = validated_project_authority_identity

        def _validate(
            project_root: Path, *, synchronize_source_intelligence: bool = False
        ):
            resolved = Path(project_root).resolve()
            if resolved == self.root:
                return real_validate(
                    project_root,
                    synchronize_source_intelligence=synchronize_source_intelligence,
                )
            return _child_authority_digest(resolved)

        self._validate_patch = mock.patch(
            "literate_ai.adapters.native_child_plans."
            "validated_project_authority_identity",
            side_effect=_validate,
        )
        self._validate_patch.start()
        self.addCleanup(self._validate_patch.stop)

        self.child_a_v1 = dict(self._child_a_v1)

    def _create_qualified_child(
        self,
        folder: str,
        *,
        project_id: str,
        component_name: str,
        spec_body: str,
        contract_body: str,
        run_tag: str,
        return_value: int,
    ) -> dict[str, object]:
        child_root = self.root / "litai/.literate/native-projects" / folder
        child_root.mkdir(parents=True)
        component, flavors = locked_fixtures._generation_fixture(child_root)
        # Align the child's platform OS Flavor with the host parent OS.
        os_manifest = flavors / "os-macos" / "flavor.md"
        os_meta, os_body = parse_authoring_markdown(
            os_manifest.read_bytes(), source=os_manifest.as_posix()
        )
        os_meta["target"] = self.host_os
        os_manifest.write_bytes(render_authoring_markdown(os_meta, os_body))

        # Customize component coordinate, specification text, and public contract.
        comp_manifest = component / "component.md"
        comp_meta, _old_body = parse_authoring_markdown(
            comp_manifest.read_bytes(), source=comp_manifest.as_posix()
        )
        comp_meta["namespace"] = component_name
        comp_manifest.write_bytes(render_authoring_markdown(comp_meta, spec_body))
        (component / "specs/spec.md").write_text(
            spec_body, encoding="utf-8", newline="\n"
        )
        (component / "specs/public-contract.md").write_text(
            contract_body, encoding="utf-8", newline="\n"
        )
        locked_fixtures._add_generation_dependency(component)

        # Include a real dependency-free Python library module for consumer runs.
        exported = child_root / "exported_lib"
        exported.mkdir()
        (exported / "counter.py").write_text(
            f"def value() -> int:\n    return {return_value}\n",
            encoding="utf-8",
        )

        definition = replace(
            _definition(),
            project_id=project_id,
            lifecycle_driver=self.driver,
            component_roots=("greeting",),
        )
        ProjectConfigurationStore(child_root).create(definition)
        parent_sel = RepositoryParentSelection.root()
        FilesystemRepositoryLineageStore(child_root).replace(
            parent_sel, RepositoryLineage(parent_sel, (), ()), expected_absent=True
        )

        target_name = f"{self.host_os}-host"
        selectors = (f"+{self.host_os}", "+python")
        plan = FilesystemComponentLockPlanner().plan(
            component,
            target_name=target_name,
            flavor_selectors=selectors,
            flavor_roots=(flavors,),
        )
        resolved = ComponentLockResolver().resolve(
            plan, expected_input_evidence_identity=plan.identity
        )
        ComponentResolutionAuditStore(component, target_name).update(
            resolved.catalog_audit
        )
        ComponentLockStore(component).update(resolved.lock)

        generation = generation_fixtures.read_retained_provider_generation(
            generation_fixtures.GenerationPreparationRequest(
                component, target_name, selectors, (flavors,)
            ),
            provider_id="codex",
        )
        authority = generation.prepared.locked_authority_snapshot.authority
        source_id = canonical_identity({"reviewed-source": run_tag})
        profile = LocalQualificationProfile(
            "provider@1",
            ("build",),
            (("test",),),
            ("baseline",),
            ("generated",),
            (LocalQualificationCase("known", ({"n": 1},), {"n": return_value}),),
            ("api.value",),
        )
        (child_root / "profile.json").write_text(
            json.dumps(profile.to_dict()), encoding="utf-8"
        )

        # Build verified promotion audit covering specs, public contract, flavors,
        # and skills.
        inputs = []
        for path in sorted(child_root.rglob("*")):
            if not path.is_file():
                continue
            relative = path.relative_to(child_root).as_posix()
            if relative.startswith((".literate/", "exported_lib/")):
                continue
            kind = (
                PromotionInputKind.REVIEWED_FLAVOR
                if relative.startswith("flavors/")
                else PromotionInputKind.FORWARD_SKILL
                if relative.startswith("skills/")
                else PromotionInputKind.COMPONENT_INTENT
                if path.name == "component.md"
                else PromotionInputKind.SPECIFICATION
            )
            inputs.append(
                SourcePromotionInput(
                    kind,
                    child_root.resolve(),
                    "provider",
                    relative,
                    relative,
                    "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest(),
                )
            )
        evidence = VerifiedSourcePromotionEvidence(
            (SourcePromotionMaterializer().audit(inputs),)
        )
        audit = evidence.promotion_input_audits[0]
        case_map = qualification_verifier_case_map(profile, source_id)
        runner = lifecycle_fixtures.QualificationLifecycleRunnerTests("runTest")
        runner.setUp()
        root_node = next(
            n
            for n in authority.lock.nodes
            if n.revision.identity == authority.lock.root_revision
        )
        qual_plan = replace(
            runner.plan,
            target_profile_identity=authority.lock.target_profile_identity,
            component_lock_identity=authority.lock.identity,
            specification_set_identity=root_node.revision.specification_set_identity,
            source_snapshot_identity=source_id,
            run_identities=tuple(
                sorted(
                    (
                        canonical_identity({"run": run_tag, "index": 1}),
                        canonical_identity({"run": run_tag, "index": 2}),
                    ),
                    key=lambda item: item.uri,
                )
            ),
            case_map=case_map,
            generation_input_audit_identity=ContentIdentity.parse_uri(audit.identity),
            promotion_tree_identity=ContentIdentity.parse_uri(
                audit.materialized_tree_identity
            ),
        )
        result = runner.runner(verifier=lifecycle_fixtures.Verifier([], case_map)).run(
            qual_plan
        )
        result = replace(
            result,
            runs=tuple(
                replace(
                    run,
                    driver_identity=self.driver.identity,
                    lifecycle_policy_identity=self.policy.identity,
                    framework_distribution_identity=self.observation.identity,
                )
                for run in result.runs
            ),
        )
        closure = generation.generation_closure(
            child_root, evidence, qualification_identity=result.identity
        )
        audit_name = f"generation-input-audits/{audit.identity.split(':')[1]}.json"
        record = {
            "schema": SOURCE_PROMOTION_PROVENANCE_SCHEMA,
            "source_snapshot_identity": source_id.uri,
            "specification_set_identity": (
                root_node.revision.specification_set_identity.uri
            ),
            "review_identity": canonical_identity({"human-review": run_tag}).uri,
            "component_graph_identity": canonical_identity({"graph": run_tag}).uri,
            "translation_identity": None,
            "inverse_evidence_reference": None,
            "generation_input_audit_references": [
                {
                    "kind": "generation-input-audit",
                    "identity": audit.identity,
                    "path": audit_name,
                }
            ],
        }
        provenance_id = canonical_identity(record)
        provenance = child_root / "provenance/source-promotion" / provenance_id.digest
        (provenance / "generation-input-audits").mkdir(parents=True)
        (provenance / "reference.json").write_text(json.dumps(record), encoding="utf-8")
        (provenance / audit_name).write_text(
            json.dumps(audit.to_dict()), encoding="utf-8"
        )
        qual_dir = child_root / "provenance/qualification"
        qual_dir.mkdir(parents=True)
        (qual_dir / f"{result.identity.digest}.json").write_text(
            json.dumps(result.to_dict()), encoding="utf-8"
        )
        inventory = ComponentAuthorityLifecycle.inventory(
            component_coordinate=authority.root_authoring.coordinate.uri,
            source_snapshot_identity=source_id,
            provenance_reference_identity=provenance_id,
            evidence_identities=(canonical_identity({"inventory": run_tag}),),
        )
        derived = ComponentAuthorityLifecycle.derive(
            inventory,
            component_revision_identity=authority.lock.root_revision,
            specification_set_identity=root_node.revision.specification_set_identity,
            evidence_identities=(canonical_identity({"derived": run_tag}),),
        )
        accepted = ComponentAuthorityLifecycle.accept(
            derived, evidence_identities=(canonical_identity({"accepted": run_tag}),)
        )
        store = FileAuthorityProjectionStore(child_root)
        for projection in (inventory, derived, accepted):
            store.append(projection)
        store.append_qualified(
            authority,
            replace(
                evidence,
                authority_projection=accepted,
                target_lock_identity=authority.lock.identity,
                generation_closure=closure,
                verifier_identity=case_map.verifier_identity,
                policy_identity=self.policy.identity,
                qualification_lifecycle_result=result,
            ),
        )
        relative = child_root.relative_to(self.root).as_posix()
        selector = ChildQualificationSelection(
            relative,
            component.relative_to(child_root).as_posix(),
            target_name,
            "codex",
            "profile.json",
            flavors=selectors,
        )
        return {
            "root": child_root,
            "relative": relative,
            "selector": selector,
            "project_id": project_id,
            "coordinate": authority.root_authoring.coordinate.uri,
        }

    def _register_and_qualify_parent(
        self, child: dict[str, object], *, stop_at_retained: bool = False
    ) -> None:
        snapshot = ProjectConfigurationStore(self.root).read()
        project = LoadedProject(snapshot.root, snapshot.definition)
        conversion.register_native_project(project, child["root"])
        store = conversion.FilesystemConversionAuthorityStore(self.root)
        store.advance(
            ConversionAuthorityStage.RETAINED,
            evidence_identities=(conversion._current_receipt_identity(project),),
        )
        if stop_at_retained:
            return
        evidence = conversion.evidence_for_conversion_stage(
            project, ConversionAuthorityStage.QUALIFIED
        )
        store.advance(ConversionAuthorityStage.DRAFTED, evidence_identities=evidence)
        store.advance(ConversionAuthorityStage.QUALIFIED, evidence_identities=evidence)

    def _write_selection(self, name: str, *children: dict[str, object]) -> Path:
        path = self.outside / f"{name}.json"
        document = {
            "schema": "literate-ai/native-child-qualification-selection@1",
            "components": [child["selector"].to_dict() for child in children],
            "limits": {},
        }
        path.write_text(json.dumps(document, indent=2), encoding="utf-8")
        return path

    def _run_consumer_for_project_id(self, project_id: str) -> int:
        registry = json.loads(
            (self.root / "litai" / conversion.NATIVE_PROJECTS_FILE).read_text(
                encoding="utf-8"
            )
        )
        matches = [
            entry for entry in registry["projects"] if entry["project_id"] == project_id
        ]
        self.assertEqual(len(matches), 1, registry)
        active_child_root = self.root / matches[0]["path"]
        completed = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-c",
                (
                    "import sys; sys.path.insert(0, sys.argv[1]); "
                    "import counter; print(counter.value())"
                ),
                str(active_child_root / "exported_lib"),
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
        return int(completed.stdout.strip())

    def test_add_then_revise_with_unchanged_sibling_and_separate_consumer_v2(self):
        child_b = self._create_qualified_child(
            "b-v1",
            project_id="lib-sibling",
            component_name="sibling",
            spec_body=_openspec_body("Sibling v1", "integer 10"),
            contract_body="# Sibling API v1\n\n`value() -> 10`\n",
            run_tag="b-v1",
            return_value=10,
        )
        before_parent = read_current_parent(self.root)
        before_receipt_bytes = before_parent.receipt_path.read_bytes()
        before_receipt_stat = before_parent.receipt_path.lstat()

        # 1. Read-only plan-add for child B.
        add_selection = self._write_selection("add-sel", self.child_a_v1, child_b)
        add_plan_path = self.outside / "add-plan.json"
        status, envelope = invoke(
            "--json",
            "project",
            "native-child",
            "plan-add",
            child_b["relative"],
            "--project",
            str(self.root),
            "--selection",
            str(add_selection),
            "--output",
            str(add_plan_path),
        )
        self.assertEqual(status, 0, envelope)
        add_plan = envelope["result"]
        self.assertEqual(add_plan["operation"], "add")
        self.assertTrue(add_plan["renewal"]["supported"])
        self.assertTrue(add_plan["renewal"]["retained_receipt_unchanged"])
        self.assertTrue(add_plan["renewal"]["consumer_acceptance_required"])
        # Planning must be strictly read-only.
        self.assertEqual(
            (self.root / "litai" / conversion.NATIVE_PROJECTS_FILE).read_bytes(),
            before_parent.registry_bytes,
        )

        # 2. Acknowledged apply for child B.
        status, envelope = invoke(
            "--json",
            "project",
            "native-child",
            "apply",
            str(add_plan_path),
            "--project",
            str(self.root),
            "--acknowledge",
            add_plan["identity"],
        )
        self.assertEqual(status, 0, envelope)
        applied_add = envelope["result"]
        self.assertEqual(applied_add["state"], "committed")
        self.assertTrue(applied_add["current_state_verified"])
        self.assertTrue(applied_add["retained_receipt_unchanged"])
        self.assertTrue(applied_add["consumer_acceptance_required"])

        # 3. Reopen through status + canonical parent readers.
        status, status_env = invoke(
            "--json",
            "project",
            "native-child",
            "status",
            "--project",
            str(self.root),
            "--plan-identity",
            add_plan["identity"],
        )
        self.assertEqual(status, 0, status_env)
        self.assertEqual(status_env["result"]["state"], "committed")
        after_add = read_current_parent(self.root)
        self.assertEqual(
            [e["path"] for e in after_add.registry["projects"]],
            [self.child_a_v1["relative"], child_b["relative"]],
        )
        self.assertEqual(
            after_add.state.prior_state_identity, before_parent.state.identity
        )
        self.assertEqual(after_add.receipt_path.read_bytes(), before_receipt_bytes)
        self.assertEqual(
            after_add.receipt_path.lstat().st_ino, before_receipt_stat.st_ino
        )

        # Consumer against active lib-counter currently observes v1 (1).
        self.assertEqual(self._run_consumer_for_project_id("lib-counter"), 1)

        # 4. Independently qualify counter v2 at a distinct physical path with
        #    same logical project_id and coordinate, changed spec, and new runs.
        child_a_v2 = self._create_qualified_child(
            "a-v2",
            project_id="lib-counter",
            component_name="counter",
            spec_body=_openspec_body("Counter v2", "integer 2"),
            contract_body="# Public API v2\n\n`value() -> 2`\n",
            run_tag="a-v2",
            return_value=2,
        )
        revise_selection = self._write_selection(
            "revise-sel", self.child_a_v1, child_b, child_a_v2
        )
        revise_plan_path = self.outside / "revise-plan.json"
        status, envelope = invoke(
            "--json",
            "project",
            "native-child",
            "plan-revise",
            self.child_a_v1["relative"],
            child_a_v2["relative"],
            "--project",
            str(self.root),
            "--selection",
            str(revise_selection),
            "--output",
            str(revise_plan_path),
        )
        self.assertEqual(status, 0, envelope)
        revise_plan = envelope["result"]
        self.assertEqual(revise_plan["operation"], "revise")
        self.assertEqual(revise_plan["old_child"], self.child_a_v1["relative"])
        self.assertTrue(revise_plan["renewal"]["supported"])

        # 5. Apply revision to a-v2.
        status, envelope = invoke(
            "--json",
            "project",
            "native-child",
            "apply",
            str(revise_plan_path),
            "--project",
            str(self.root),
            "--acknowledge",
            revise_plan["identity"],
        )
        self.assertEqual(status, 0, envelope)
        applied_revise = envelope["result"]
        self.assertEqual(applied_revise["state"], "committed")
        self.assertTrue(applied_revise["current_state_verified"])
        self.assertTrue(applied_revise["retained_receipt_unchanged"])
        self.assertTrue(applied_revise["consumer_acceptance_required"])

        # 6. Verify revised active membership, preserved history, sibling, receipt.
        after_revise = read_current_parent(self.root)
        self.assertEqual(
            [(e["path"], e["project_id"]) for e in after_revise.registry["projects"]],
            [
                (child_a_v2["relative"], "lib-counter"),
                (child_b["relative"], "lib-sibling"),
            ],
        )
        self.assertEqual(
            after_revise.state.prior_state_identity, after_add.state.identity
        )
        self.assertTrue((self.child_a_v1["root"] / "literate.project.json").is_file())
        self.assertEqual(after_revise.receipt_path.read_bytes(), before_receipt_bytes)

        # 7. Separate consumer execution now observes v2 behavior (2) while
        #    unchanged sibling still returns 10.
        self.assertEqual(self._run_consumer_for_project_id("lib-counter"), 2)
        self.assertEqual(self._run_consumer_for_project_id("lib-sibling"), 10)

        # 8. Stale add plan cannot be replayed after revision moved state.
        status, stale_env = invoke(
            "--json",
            "project",
            "native-child",
            "apply",
            str(add_plan_path),
            "--project",
            str(self.root),
            "--acknowledge",
            add_plan["identity"],
        )
        self.assertEqual(status, 2, stale_env)

    def test_revision_accepts_public_contract_only_change_and_refuses_same_intent(
        self,
    ):
        # Same local component.md / specs/spec.md as a-v1, changed public-contract.md.
        child_v2_contract = self._create_qualified_child(
            "a-v2-contract",
            project_id="lib-counter",
            component_name="counter",
            spec_body=_openspec_body("Counter v1", "integer 1"),
            contract_body="# Public API v2\n\n`value() -> 2` (contract updated)\n",
            run_tag="a-v2-contract",
            return_value=2,
        )
        sel = self._write_selection("contract-sel", self.child_a_v1, child_v2_contract)
        plan_path = self.outside / "contract-revise-plan.json"
        status, envelope = invoke(
            "--json",
            "project",
            "native-child",
            "plan-revise",
            self.child_a_v1["relative"],
            child_v2_contract["relative"],
            "--project",
            str(self.root),
            "--selection",
            str(sel),
            "--output",
            str(plan_path),
        )
        self.assertEqual(status, 0, envelope)
        plan = envelope["result"]
        self.assertEqual(plan["operation"], "revise")
        self.assertTrue(plan["renewal"]["supported"])
        self.assertEqual(
            [e["path"] for e in plan["proposed_registry"]["projects"]],
            [child_v2_contract["relative"]],
        )
        # Local specification_set_identity is unchanged while
        # accepted_specifications differs.
        self.assertEqual(
            plan["children"][0]["components"][0]["specification"],
            plan["candidate_qualification"]["components"][0]["specification"],
        )
        self.assertNotEqual(
            plan["children"][0]["components"][0]["accepted_specifications"],
            plan["candidate_qualification"]["components"][0]["accepted_specifications"],
        )

        # Identical accepted specification/contract with new runs must still refuse.
        child_same = self._create_qualified_child(
            "a-v3-same",
            project_id="lib-counter",
            component_name="counter",
            spec_body=_openspec_body("Counter v1", "integer 1"),
            contract_body="# Public API v1\n\n`value() -> 1`\n",
            run_tag="a-v3-same",
            return_value=1,
        )
        same_sel = self._write_selection("same-sel", self.child_a_v1, child_same)
        status, refused = invoke(
            "--json",
            "project",
            "native-child",
            "plan-revise",
            self.child_a_v1["relative"],
            child_same["relative"],
            "--project",
            str(self.root),
            "--selection",
            str(same_sel),
        )
        self.assertEqual(status, 2, refused)
        self.assertEqual(
            refused["error"]["code"], "native_child.revision_intent_invalid"
        )

    def test_post_plan_mutations_refuse_apply_without_companion_writes(self):
        child_b = self._create_qualified_child(
            "b-mut",
            project_id="lib-b-mut",
            component_name="bmut",
            spec_body=_openspec_body("B mut", "integer 5"),
            contract_body="# B API\n",
            run_tag="b-mut",
            return_value=5,
        )
        sel = self._write_selection("mut-sel", self.child_a_v1, child_b)
        plan_path = self.outside / "mut-plan.json"
        status, envelope = invoke(
            "--json",
            "project",
            "native-child",
            "plan-add",
            child_b["relative"],
            "--project",
            str(self.root),
            "--selection",
            str(sel),
            "--output",
            str(plan_path),
        )
        self.assertEqual(status, 0, envelope)
        plan = envelope["result"]
        registry_path = self.root / "litai" / conversion.NATIVE_PROJECTS_FILE
        authority_path = self.root / "litai" / conversion.CONVERSION_AUTHORITY_FILE
        before_registry = registry_path.read_bytes()
        before_authority = authority_path.read_bytes()

        # Mutate candidate child, active child, and retained parent source in turn.
        candidate_extra = child_b["root"] / "untracked-drift.txt"
        candidate_extra.write_bytes(b"drift\n")
        status, env = invoke(
            "--json",
            "project",
            "native-child",
            "apply",
            str(plan_path),
            "--project",
            str(self.root),
            "--acknowledge",
            plan["identity"],
        )
        self.assertEqual(status, 2, env)
        self.assertEqual(registry_path.read_bytes(), before_registry)
        self.assertEqual(authority_path.read_bytes(), before_authority)
        candidate_extra.unlink()

        parent_source = (
            self.root / "litai/components/legacy-project-wrapper/implementation/app.py"
        )
        original_source = parent_source.read_bytes()
        parent_source.write_bytes(b"print('mutated')\n")
        status, env = invoke(
            "--json",
            "project",
            "native-child",
            "apply",
            str(plan_path),
            "--project",
            str(self.root),
            "--acknowledge",
            plan["identity"],
        )
        self.assertEqual(status, 2, env)
        self.assertEqual(registry_path.read_bytes(), before_registry)
        self.assertEqual(authority_path.read_bytes(), before_authority)
        parent_source.write_bytes(original_source)

    def test_interrupted_real_parent_publication_blocks_readers_and_recovers(self):
        child_b = self._create_qualified_child(
            "b-rec",
            project_id="lib-b-rec",
            component_name="brec",
            spec_body=_openspec_body("B rec", "integer 7"),
            contract_body="# B rec API\n",
            run_tag="b-rec",
            return_value=7,
        )
        sel = self._write_selection("rec-sel", self.child_a_v1, child_b)
        plan_path = self.outside / "rec-plan.json"
        status, envelope = invoke(
            "--json",
            "project",
            "native-child",
            "plan-add",
            child_b["relative"],
            "--project",
            str(self.root),
            "--selection",
            str(sel),
            "--output",
            str(plan_path),
        )
        self.assertEqual(status, 0, envelope)
        plan = envelope["result"]
        before_parent = read_current_parent(self.root)
        reg_path = self.root / "litai" / conversion.NATIVE_PROJECTS_FILE
        auth_path = self.root / "litai" / conversion.CONVERSION_AUTHORITY_FILE
        before_reg_ino = reg_path.lstat().st_ino
        before_auth_ino = auth_path.lstat().st_ino

        foreign = self.root / "litai/.literate/operator-foreign.txt"
        foreign.write_bytes(b"preserve me\n")

        # Prepare publication and simulate crash after first file rename.
        pub_id = publication.prepare_native_child_publication(
            self.root,
            plan_identity=plan["identity"],
            previous={
                "native-projects.json": before_parent.registry_bytes,
                "conversion-authority.json": before_parent.state_bytes,
            },
            proposed={
                "native-projects.json": (
                    json.dumps(
                        plan["proposed_registry"], sort_keys=True, separators=(",", ":")
                    ).encode()
                    + b"\n"
                ),
                "conversion-authority.json": (
                    json.dumps(
                        plan["renewed_conversion_authority"],
                        sort_keys=True,
                        separators=(",", ":"),
                    ).encode()
                    + b"\n"
                ),
            },
            reviewed_plan=plan_path.read_bytes(),
        )
        pending = publication.inspect_native_child_publication(
            self.root, publication_identity=pub_id
        )
        attempt_dir = (
            self.root / "litai/.literate/native-child-publications" / pending["attempt"]
        )
        # Move only the first target into place to create a genuine mixed state.
        os.replace(reg_path, attempt_dir / "0.before")
        os.replace(attempt_dir / "0.after", reg_path)

        # Canonical readers must refuse the mixed state.
        with self.assertRaises(conversion.ConversionAuthorityError):
            read_current_parent(self.root)
        with self.assertRaises(conversion.ConversionAuthorityError):
            conversion.FilesystemConversionAuthorityStore(self.root).load_optional()
        snapshot = ProjectConfigurationStore(self.root).read()
        with self.assertRaises(ProjectError) as refused:
            inspect_project_test_receipt(
                LoadedProject(snapshot.root, snapshot.definition),
                project_revision_identity=validated_project_authority_identity(
                    self.root, synchronize_source_intelligence=False
                ),
            )
        self.assertEqual(refused.exception.code, "project.native_publication_pending")

        # Public CLI rollback restores exact prior bytes/inodes and foreign file.
        status, rb_env = invoke(
            "--json",
            "project",
            "native-child",
            "recover",
            pub_id,
            "--project",
            str(self.root),
            "--attempt",
            pending["attempt"],
            "--acknowledge",
            plan["identity"],
            "--action",
            "rollback",
        )
        self.assertEqual(status, 0, rb_env)
        self.assertEqual(rb_env["result"]["state"], "rolled-back")
        self.assertEqual(reg_path.read_bytes(), before_parent.registry_bytes)
        self.assertEqual(auth_path.read_bytes(), before_parent.state_bytes)
        self.assertEqual(reg_path.lstat().st_ino, before_reg_ino)
        self.assertEqual(auth_path.lstat().st_ino, before_auth_ino)
        self.assertEqual(foreign.read_bytes(), b"preserve me\n")

        # Parent is usable again; prepare and recover with --action finish.
        pub_id_2 = publication.prepare_native_child_publication(
            self.root,
            plan_identity=plan["identity"],
            previous={
                "native-projects.json": before_parent.registry_bytes,
                "conversion-authority.json": before_parent.state_bytes,
            },
            proposed={
                "native-projects.json": (
                    json.dumps(
                        plan["proposed_registry"], sort_keys=True, separators=(",", ":")
                    ).encode()
                    + b"\n"
                ),
                "conversion-authority.json": (
                    json.dumps(
                        plan["renewed_conversion_authority"],
                        sort_keys=True,
                        separators=(",", ":"),
                    ).encode()
                    + b"\n"
                ),
            },
            reviewed_plan=plan_path.read_bytes(),
        )
        pending_2 = publication.inspect_native_child_publication(
            self.root, publication_identity=pub_id_2
        )
        status, fin_env = invoke(
            "--json",
            "project",
            "native-child",
            "recover",
            pub_id_2,
            "--project",
            str(self.root),
            "--attempt",
            pending_2["attempt"],
            "--acknowledge",
            plan["identity"],
            "--action",
            "finish",
        )
        self.assertEqual(status, 0, fin_env)
        self.assertEqual(fin_env["result"]["state"], "committed")
        self.assertTrue(fin_env["result"]["current_state_verified"])
        self.assertEqual(
            [e["path"] for e in read_current_parent(self.root).registry["projects"]],
            [self.child_a_v1["relative"], child_b["relative"]],
        )
        self.assertEqual(foreign.read_bytes(), b"preserve me\n")

    def test_retained_original_source_parent_refuses_explicitly_without_escalation(
        self,
    ):
        # Issue #350 compatibility boundary: an original-source-authoritative
        # RETAINED parent must fail closed with an explicit gap message without
        # suggesting authority escalation or direct registry edits.
        if self.root.exists():
            shutil.rmtree(self.root)
        shutil.copytree(self._retained_snapshot, self.root, symlinks=True)
        retained_parent = self.root
        snapshot = ProjectConfigurationStore(retained_parent).read()
        project = LoadedProject(snapshot.root, snapshot.definition)
        store = conversion.FilesystemConversionAuthorityStore(retained_parent)
        store.advance(
            ConversionAuthorityStage.RETAINED,
            evidence_identities=(conversion._current_receipt_identity(project),),
        )
        before_auth = (
            retained_parent / "litai" / conversion.CONVERSION_AUTHORITY_FILE
        ).read_bytes()

        sel = self._write_selection("retained-sel", self.child_a_v1)
        for operation_argv in (
            ("plan-add", "litai/.literate/native-projects/new"),
            (
                "plan-revise",
                "litai/.literate/native-projects/a-v1",
                "litai/.literate/native-projects/a-v2",
            ),
        ):
            status, env = invoke(
                "--json",
                "project",
                "native-child",
                *operation_argv,
                "--project",
                str(retained_parent),
                "--selection",
                str(sel),
            )
            self.assertEqual(status, 2, env)
            self.assertEqual(env["error"]["code"], "native_child.parent_unqualified")
            self.assertIn("retained", env["error"]["message"].lower())
            self.assertIn("escalate", env["error"]["message"].lower())
        # Parent authority remains untouched at RETAINED.
        self.assertEqual(
            (
                retained_parent / "litai" / conversion.CONVERSION_AUTHORITY_FILE
            ).read_bytes(),
            before_auth,
        )
        self.assertEqual(store.load_optional().stage, ConversionAuthorityStage.RETAINED)
