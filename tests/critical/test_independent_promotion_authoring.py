"""ADR 0069: independent promotion authoring positive and fail-closed tests."""

from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import jsonschema
from referencing import Registry, Resource

from literate_ai.adapters.authority import FileAuthorityProjectionStore
from literate_ai.adapters.conversion_authority import (
    NATIVE_PROJECTS_FILE,
)
from literate_ai.adapters.locked_generation_authority import (
    FilesystemLockedGenerationAuthorityReader,
)
from literate_ai.adapters.project_initialization import (
    FilesystemProjectInitializationAdapter,
)
from literate_ai.adapters.promotion_authoring import (
    plan_promotion_authoring,
    verify_promotion_authoring_acknowledgement,
)
from literate_ai.adapters.repository_lineage import (
    REPOSITORY_LINEAGE_FILE,
    REPOSITORY_PARENT_FILE,
    FilesystemRepositoryLineageStore,
)
from literate_ai.adapters.standard_lifecycle_binding import (
    InstalledFrameworkDistribution,
    InstalledFrameworkDistributionMember,
    StandardLifecycleBindingError,
)
from literate_ai.contracts import (
    ProjectInitializationOrigin,
    RepositoryParentReference,
    RepositoryParentSelection,
    canonical_identity,
)
from literate_ai.project_authority_graph import project_authority_graph
from literate_ai.schema_catalog import schema_catalog_root
from literate_ai.source_to_specification import (
    AUTHORING_SOURCE_PROMOTION_PROVENANCE_SCHEMA,
    FRAMEWORK_DISTRIBUTION_ROOT_LABEL,
    PROMOTION_AUTHORING_FILE,
    PROMOTION_AUTHORING_PLAN_SCHEMA,
    PROMOTION_AUTHORING_PROVENANCE_SCHEMA,
    PromotionAuthoringError,
    PromotionAuthoringMode,
    SourcePromotionError,
    verify_source_promotion_evidence,
)
from literate_ai.source_to_specification.host_qualification import (
    LocalQualificationCase,
    LocalQualificationProfile,
)
from literate_ai.source_to_specification.promotion_materialization import (
    SOURCE_PROMOTION_PROVENANCE_SCHEMA,
)
from tests.support.fixtures_test_cli_arbitrary_source import (
    KEY,
    invoke,
    reviewed_static_graph,
)
from tests.support.fixtures_test_retained_harness_receipts import (
    _adapter,
    _legacy_project,
    _selectors,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
TEMPLATE_ROOT = REPO_ROOT / "src" / "literate_ai" / "project_template"


def _clean_origin(version: str = "1.5.0") -> ProjectInitializationOrigin:
    return ProjectInitializationOrigin(
        repository_url="https://github.com/jordanhubbard/literate-ai",
        git_revision="a" * 40,
        distribution_name="literate-ai",
        distribution_version=version,
    )


def _sha256_uri(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _build_template_distribution(
    *,
    version: str = "1.5.0",
    template_root: Path = TEMPLATE_ROOT,
    extra_members: tuple[InstalledFrameworkDistributionMember, ...] = (),
    tamper_member: dict[str, bytes] | None = None,
    omit_paths: set[str] | None = None,
) -> InstalledFrameworkDistribution:
    """Build a real InstalledFrameworkDistribution covering every template file."""

    members: list[InstalledFrameworkDistributionMember] = []
    omitted = omit_paths or set()
    tampered = tamper_member or {}
    for file_path in sorted(template_root.rglob("*")):
        if not file_path.is_file():
            continue
        rel = file_path.relative_to(template_root).as_posix()
        member_path = f"literate_ai/project_template/{rel}"
        if member_path in omitted or rel in omitted:
            continue
        payload = tampered.get(rel, tampered.get(member_path, file_path.read_bytes()))
        members.append(
            InstalledFrameworkDistributionMember(
                path=member_path,
                size=len(payload),
                digest=_sha256_uri(payload),
            )
        )
    members.extend(extra_members)
    return InstalledFrameworkDistribution(
        distribution_name="literate-ai",
        distribution_version=version,
        members=tuple(sorted(members, key=lambda item: item.path)),
    )


def _git(repo: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )
    return completed.stdout.strip()


def _create_parent_git_repo(root: Path) -> tuple[Path, str]:
    """Create a real local Git parent repository with older/permissive authoring."""

    repo = root / "older-parent-repo"
    repo.mkdir(parents=True)
    # Copy canonical project configuration and flavors so parent is a valid root repo.
    FilesystemProjectInitializationAdapter().initialize(
        repo,
        project_id="older-parent",
        profile="canonical",
        flavor_selectors=_selectors(repo),
        empty=True,
        parent_selection=RepositoryParentSelection.root(),
    )
    # Customize workflow, routing (permissive fallback_allowed: true), and skills to be
    # unmistakably distinct from the installed framework template.
    fw = repo / "litai"
    parent_workflow = (fw / "workflows/production/staging/dev/workflow.md").read_text(
        encoding="utf-8"
    ) + "\n<!-- OLDER-PARENT-WORKFLOW-MARKER -->\n"
    (fw / "workflows/production/staging/dev/workflow.md").write_text(
        parent_workflow, encoding="utf-8", newline="\n"
    )
    routing_path = fw / "routing/production/staging/dev/routing.json"
    routing_doc = json.loads(routing_path.read_text(encoding="utf-8"))
    routing_doc["fallback_allowed"] = True
    routing_path.write_text(
        json.dumps(routing_doc, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    portable_skill = fw / "skills/specification-to-source/portable-application/SKILL.md"
    portable_skill.write_text(
        portable_skill.read_text(encoding="utf-8")
        + "\n<!-- OLDER-PARENT-PORTABLE-SKILL -->\n",
        encoding="utf-8",
        newline="\n",
    )
    bazel_skill = fw / "skills/specification-to-source/bazel-build-system/SKILL.md"
    bazel_skill.write_text(
        bazel_skill.read_text(encoding="utf-8")
        + "\n<!-- OLDER-PARENT-BAZEL-SKILL -->\n",
        encoding="utf-8",
        newline="\n",
    )
    extra_skill = fw / "skills/specification-to-source/legacy-parent-helper/SKILL.md"
    extra_skill.parent.mkdir(parents=True, exist_ok=True)
    extra_skill.write_text(
        portable_skill.read_text(encoding="utf-8")
        .replace("portable-application", "legacy-parent-helper")
        .replace("OLDER-PARENT-PORTABLE-SKILL", "OLDER-PARENT-LEGACY-HELPER"),
        encoding="utf-8",
        newline="\n",
    )
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test User")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "initial older parent repository")
    commit = _git(repo, "rev-parse", "HEAD")
    return repo, commit


class IndependentPromotionAuthoringTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.distribution = _build_template_distribution()

        # Patch clean origin + noneditable distribution observer everywhere needed.
        origin = _clean_origin()
        for target in (
            "literate_ai.adapters.project_initialization._git_origin",
            "literate_ai.adapters.project_initialization.discover_installed_initialization_origin",
            "literate_ai.adapters.promotion_authoring.observe_installed_framework_distribution",
            "literate_ai.adapters.project_initialization.observe_installed_framework_distribution",
        ):
            patcher = patch(
                target,
                return_value=(origin if "origin" in target else self.distribution),
            )
            patcher.start()
            self.addCleanup(patcher.stop)

        self.parent_repo, self.parent_commit = _create_parent_git_repo(self.root)
        self.parent_selection = RepositoryParentSelection.inherit(
            (RepositoryParentReference(self.parent_repo.as_uri(), self.parent_commit),)
        )

        # Create adopted host project inheriting from the older Git parent repository.
        self.host = self.root / "adopted-host"
        _legacy_project(self.host)
        (self.host / "app.py").write_text("def value():\n    return 7\n")
        package = self.host / "tiny"
        package.mkdir()
        (package / "__init__.py").write_text("")
        for module in ("app", "api"):
            (package / (module + ".py")).write_text("def value():\n    return 7\n")
        _adapter().initialize(
            self.host,
            flavor_selectors=_selectors(self.host),
            source_intelligence_provider="none",
            convert=True,
            parent_selection=self.parent_selection,
        )
        candidate = self.root / "retained.json"
        self.success(
            "project",
            "test-receipt",
            "run-retained",
            str(candidate),
            "--project",
            str(self.host),
            "--worker-id",
            "local",
        )
        self.success(
            "project",
            "test-receipt",
            "update",
            str(candidate),
            "--project",
            str(self.host),
        )
        self.success(
            "project",
            "convert-stage",
            "advance",
            "--to",
            "retained",
            "--project",
            str(self.host),
        )
        self.source = (
            self.host / "litai/components/legacy-project-wrapper/implementation"
        )
        self.key = self.root / "trust.key"
        self.key.write_bytes(KEY)
        self.bundle, self.review = self._reviewed("initial")
        self.profile = self._write_profile("default-profile")

    def _write_profile(self, name: str, *, os_name: str = "linux") -> Path:
        path = self.root / f"{name}.json"
        profile = LocalQualificationProfile(
            f"{name}-{os_name}@1",
            ("build",),
            (("test",),),
            ("baseline",),
            ("generated",),
            (LocalQualificationCase("known", ({"n": 1},), {"n": 7}),),
            ("api.value",),
        )
        path.write_text(
            json.dumps(profile.to_dict(), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        return path

    def success(self, *args: str) -> dict[str, object]:
        status, output, errors = invoke(*args)
        self.assertEqual((status, errors), (0, ""), output or errors)
        return json.loads(output)["result"]

    def failure(self, *args: str) -> tuple[int, dict[str, object]]:
        status, output, errors = invoke(*args)
        self.assertNotEqual(status, 0, output)
        return status, json.loads(errors)

    def _reviewed(self, name: str) -> tuple[Path, Path]:
        attestation = self.success(
            "spec",
            "attest",
            str(self.source),
            "--signer",
            "reviewer",
            "--machine",
            "fixture",
            "--key",
            str(self.key),
        )
        attestation_path = self.root / f"{name}-attestation.json"
        attestation_path.write_text(json.dumps(attestation), encoding="utf-8")
        bundle = self.success(
            "spec",
            "derive",
            str(self.source),
            "--attestation",
            str(attestation_path),
            "--trust-key",
            str(self.key),
        )
        bundle_path = self.root / f"{name}-bundle.json"
        bundle_path.write_text(json.dumps(bundle), encoding="utf-8")
        graph = reviewed_static_graph(bundle)
        graph["nodes"][0]["library_imports"] = [
            {
                "language": "python",
                "package": "tiny",
                "capability": capability,
                "module": "tiny.app",
                "symbols": ["value"],
            }
            for capability in graph["nodes"][0]["provided_capabilities"]
        ]
        graph["nodes"][0]["capability_contracts"][0]["contract"] += (
            f" Reviewed revision {name}."
        )
        graph_path = self.root / f"{name}-graph.json"
        graph_path.write_text(json.dumps(graph), encoding="utf-8")
        arguments = [
            "spec",
            "review",
            str(bundle_path),
            "--actor",
            "reviewer",
            "--key",
            str(self.key),
            "--component-graph",
            str(graph_path),
        ]
        for uncertainty in bundle["review_gate"]["blocking_uncertainty_ids"]:
            arguments.extend(("--resolve", uncertainty))
        review = self.success(*arguments)
        review_path = self.root / f"{name}-review.json"
        review_path.write_text(json.dumps(review), encoding="utf-8")
        return bundle_path, review_path

    def _accept_args(
        self,
        name: str,
        *,
        integrate: bool = True,
        project_target: Path | None = None,
        root_project: bool = False,
        profile: Path | None = None,
        extra: tuple[str, ...] = (),
    ) -> tuple[str, ...]:
        args: list[str] = [
            "spec",
            "accept",
            str(self.source),
            str(self.bundle),
            "--review",
            str(self.review),
            "--target",
            str(self.root / f"accepted-{name}"),
            "--trust-key",
            str(self.key),
            "--qualification-profile",
            str(profile or self.profile),
        ]
        if integrate:
            args.extend(["--integrate-project", str(self.host)])
        if project_target is not None:
            args.extend(["--project-target", str(project_target)])
        if root_project:
            args.append("--root-project")
        args.extend(extra)
        return tuple(args)

    def _validate_schema(self, schema_id: str, instance: dict[str, object]) -> None:
        v2_root = schema_catalog_root("v2")
        v1_root = schema_catalog_root("v1")
        registry = Registry()
        for folder in (v1_root, v2_root):
            for path in sorted(folder.glob("*.schema.json")):
                doc = json.loads(path.read_text(encoding="utf-8"))
                resource = Resource.from_contents(doc)
                if "$id" in doc:
                    registry = registry.with_resource(doc["$id"], resource)
        doc = json.loads(
            (v2_root / "promotion-authoring.schema.json").read_text(encoding="utf-8")
        )
        defs = doc["$defs"]
        def_name = {
            PROMOTION_AUTHORING_PLAN_SCHEMA: "plan",
            PROMOTION_AUTHORING_PROVENANCE_SCHEMA: "authoringProvenance",
            AUTHORING_SOURCE_PROMOTION_PROVENANCE_SCHEMA: (
                "authoringSourcePromotionProvenance"
            ),
        }[schema_id]
        schema = {
            "$schema": doc["$schema"],
            "$id": doc["$id"],
            "$ref": f"#/$defs/{def_name}",
            "$defs": defs,
        }
        validator = jsonschema.Draft202012Validator(schema, registry=registry)
        validator.validate(instance)

    def _verify_evidence(self, child: Path):
        store = FileAuthorityProjectionStore(child)
        coordinates = store.coordinates()
        self.assertGreaterEqual(len(coordinates), 1)
        return verify_source_promotion_evidence(child, store.current(coordinates[0]))

    # ------------------------------------------------------------------
    # Positive tests
    # ------------------------------------------------------------------

    def test_default_inherited_mode_unchanged_and_uses_parent_authoring(self) -> None:
        result = self.success(*self._accept_args("inherited-default"))
        child = Path(str(result["promoted_project"]["project_target"]))
        child_fw = child / "litai"
        self.assertNotIn("authoring_provenance", result["promoted_project"])
        # Default promotion preserves older parent's workflow, routing, and skills.
        self.assertIn(
            "OLDER-PARENT-WORKFLOW-MARKER",
            (child_fw / "workflows/production/staging/dev/workflow.md").read_text(
                encoding="utf-8"
            ),
        )
        routing = json.loads(
            (child_fw / "routing/production/staging/dev/routing.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertTrue(routing["fallback_allowed"])
        self.assertTrue(
            (
                child_fw
                / "skills/specification-to-source/legacy-parent-helper/SKILL.md"
            ).is_file()
        )
        self.assertFalse((child_fw / PROMOTION_AUTHORING_FILE).exists())
        # Emits v3 provenance unchanged.
        provenance_files = list(
            (child / "provenance/source-promotion").glob("*/reference.json")
        )
        self.assertEqual(len(provenance_files), 1)
        provenance_doc = json.loads(provenance_files[0].read_text(encoding="utf-8"))
        self.assertEqual(provenance_doc["schema"], SOURCE_PROMOTION_PROVENANCE_SCHEMA)
        evidence = self._verify_evidence(child)
        self.assertIsNone(evidence.authoring_provenance)

    def test_framework_template_plan_is_read_only_and_binds_closure(self) -> None:
        accepted_target = self.root / "accepted-plan-only"
        plan = self.success(
            *self._accept_args(
                "plan-only",
                extra=(
                    "--authoring-source",
                    "framework-template",
                    "--plan-promotion-authoring",
                ),
            )
        )
        # Zero filesystem side effects.
        self.assertFalse(accepted_target.exists())
        self.assertFalse((self.host / ".literate/native-projects/native-demo").exists())
        self.assertFalse((self.host / NATIVE_PROJECTS_FILE).exists())
        # Conforms to published JSON schema.
        self._validate_schema(PROMOTION_AUTHORING_PLAN_SCHEMA, plan)
        self.assertEqual(plan["mode"], "framework-template")
        self.assertEqual(plan["supplier"]["kind"], "noneditable-framework-distribution")
        self.assertEqual(
            plan["supplier"]["distribution_identity"],
            self.distribution.identity.uri,
        )
        role_paths = {role["path"] for role in plan["roles"]}
        self.assertIn("workflows/production/staging/dev/workflow.md", role_paths)
        self.assertIn("routing/production/staging/dev/routing.json", role_paths)
        self.assertIn(
            "skills/specification-to-source/portable-application/SKILL.md", role_paths
        )
        self.assertIn(
            "skills/specification-to-source/make-build-system/SKILL.md", role_paths
        )
        self.assertIn(
            "skills/specification-to-source/portable-specification-planning/SKILL.md",
            role_paths,
        )
        self.assertIn(
            "skills/specification-to-source/portable-application-implementation/SKILL.md",
            role_paths,
        )
        self.assertNotIn(
            "skills/specification-to-source/legacy-parent-helper/SKILL.md", role_paths
        )
        self.assertEqual(
            plan["qualification"]["profile_identity"],
            canonical_identity(
                json.loads(self.profile.read_text(encoding="utf-8"))
            ).uri,
        )

    def test_framework_template_plan_file_preserves_lineage_and_verifies(
        self,
    ) -> None:
        plan = self.success(
            *self._accept_args(
                "apply-file",
                extra=(
                    "--authoring-source",
                    "framework-template",
                    "--plan-promotion-authoring",
                ),
            )
        )
        plan_path = self.root / "authoring-plan.json"
        plan_path.write_text(json.dumps(plan, indent=2), encoding="utf-8")

        result = self.success(
            *self._accept_args(
                "apply-file",
                extra=(
                    "--authoring-source",
                    "framework-template",
                    "--acknowledge-promotion-authoring-plan",
                    str(plan_path),
                ),
            )
        )
        child = Path(str(result["promoted_project"]["project_target"]))
        self.assertEqual(
            result["promoted_project"]["authoring_provenance"]["mode"],
            "framework-template",
        )
        self.assertEqual(
            result["promoted_project"]["authoring_provenance"]["plan_identity"],
            plan["plan_identity"],
        )

        # 1. Host repository lineage is preserved verbatim on the native child.
        host_selection, host_lineage = FilesystemRepositoryLineageStore(
            self.host
        ).load()
        child_selection, child_lineage = FilesystemRepositoryLineageStore(child).load()
        self.assertEqual(child_selection, host_selection)
        self.assertEqual(child_lineage, host_lineage)

        # 2. Shipped workflow, routing, and skills come from the framework template,
        # NOT from the older permissive parent repository.
        child_fw = child / "litai"
        workflow_text = (
            child_fw / "workflows/production/staging/dev/workflow.md"
        ).read_text(encoding="utf-8")
        self.assertNotIn("OLDER-PARENT-WORKFLOW-MARKER", workflow_text)
        routing = json.loads(
            (child_fw / "routing/production/staging/dev/routing.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertFalse(routing["fallback_allowed"])
        self.assertNotIn(
            "OLDER-PARENT-PORTABLE-SKILL",
            (
                child_fw
                / "skills/specification-to-source/portable-application/SKILL.md"
            ).read_text(encoding="utf-8"),
        )
        self.assertNotIn(
            "OLDER-PARENT-BAZEL-SKILL",
            (
                child_fw / "skills/specification-to-source/bazel-build-system/SKILL.md"
            ).read_text(encoding="utf-8"),
        )
        # Parent-only skill was withheld completely (no mixing!).
        self.assertFalse(
            (
                child_fw
                / "skills/specification-to-source/legacy-parent-helper/SKILL.md"
            ).exists()
        )

        # 3. .literate/imports.json never attributes overridden roles to parent.
        from literate_ai.contracts import CatalogImportsFile

        imports = CatalogImportsFile.load(child_fw)
        imported_paths = {item.path for imp in imports.imports for item in imp.files}
        for role in plan["roles"]:
            self.assertNotIn(role["path"], imported_paths)
            self.assertNotIn(f"litai/{role['path']}", imported_paths)
        withheld_paths = {
            item.path
            for dec in imports.decisions
            if dec.disposition == "withheld"
            for item in dec.files
        }
        self.assertTrue(
            "workflows/production/staging/dev/workflow.md" in withheld_paths
            or "litai/workflows/production/staging/dev/workflow.md" in withheld_paths
        )
        self.assertTrue(
            "routing/production/staging/dev/routing.json" in withheld_paths
            or "litai/routing/production/staging/dev/routing.json" in withheld_paths
        )
        self.assertTrue(
            "skills/specification-to-source/legacy-parent-helper/SKILL.md"
            in withheld_paths
            or "litai/skills/specification-to-source/legacy-parent-helper/SKILL.md"
            in withheld_paths
        )

        # 4. Schema-valid .literate/promotion-authoring.json & promotion provenance.
        authoring_doc = json.loads(
            (child_fw / PROMOTION_AUTHORING_FILE).read_text(encoding="utf-8")
        )
        self._validate_schema(PROMOTION_AUTHORING_PROVENANCE_SCHEMA, authoring_doc)

        provenance_files = list(
            (child / "provenance/source-promotion").glob("*/reference.json")
        )
        self.assertEqual(len(provenance_files), 1)
        provenance_doc = json.loads(provenance_files[0].read_text(encoding="utf-8"))
        self.assertEqual(
            provenance_doc["schema"], AUTHORING_SOURCE_PROMOTION_PROVENANCE_SCHEMA
        )
        self._validate_schema(
            AUTHORING_SOURCE_PROMOTION_PROVENANCE_SCHEMA, provenance_doc
        )

        # 5. Full provenance verification & audit root label check.
        evidence = self._verify_evidence(child)
        self.assertIsNotNone(evidence.authoring_provenance)
        assert evidence.authoring_provenance is not None
        self.assertEqual(
            evidence.authoring_provenance.mode,
            PromotionAuthoringMode.FRAMEWORK_TEMPLATE,
        )
        self.assertEqual(
            evidence.authoring_provenance.plan_identity, plan["plan_identity"]
        )
        by_target = {
            entry.target_path: entry
            for audit in evidence.promotion_input_audits
            for entry in audit.entries
        }
        for role in evidence.authoring_provenance.roles:
            self.assertEqual(
                by_target[f"litai/{role.path}"].source_root_label,
                FRAMEWORK_DISTRIBUTION_ROOT_LABEL,
            )

        # 6. Authority graph attributes every authoring role to framework-distribution,
        # never to the inherited parent.
        graph = project_authority_graph(child)
        dist_nodes = [
            node for node in graph.nodes if node.kind == "framework-distribution"
        ]
        self.assertEqual(len(dist_nodes), 1)
        dist_id = dist_nodes[0].node_id
        nodes_by_path = {
            dict(node.properties)["path"]: node
            for node in graph.nodes
            if "path" in dict(node.properties)
        }
        for role in plan["roles"]:
            role_node = nodes_by_path[f"litai/{role['path']}"]
            self.assertFalse(role_node.inherited, role["path"])
            defining_edges = [
                edge
                for edge in graph.edges
                if edge.kind == "defines" and edge.target == role_node.node_id
            ]
            self.assertEqual(len(defining_edges), 1, role["path"])
            self.assertEqual(defining_edges[0].source, dist_id, role["path"])

        # 7. Validation, lock check, and locked generation authority reader succeed.
        self.success("project", "validate", str(child))
        self.success("lock", str(child), "--check")
        component_root = (
            child / Path(str(result["promoted_project"]["component"])).parent
        )
        reader = FilesystemLockedGenerationAuthorityReader()
        snapshot = reader.read(
            component_root,
            target_name=str(result["promoted_project"]["qualification_target"]),
        )
        self.assertIsNotNone(snapshot.authority)

    def test_framework_template_acknowledged_by_plan_identity_and_root_project_target(
        self,
    ) -> None:
        standalone_target = self.root / "standalone-promoted-project"
        plan = self.success(
            *self._accept_args(
                "standalone-id",
                integrate=False,
                project_target=standalone_target,
                root_project=True,
                extra=(
                    "--authoring-source",
                    "framework-template",
                    "--plan-promotion-authoring",
                ),
            )
        )
        self.assertFalse(standalone_target.exists())
        result = self.success(
            *self._accept_args(
                "standalone-id",
                integrate=False,
                project_target=standalone_target,
                root_project=True,
                extra=(
                    "--authoring-source",
                    "framework-template",
                    "--acknowledge-promotion-authoring-plan",
                    str(plan["plan_identity"]),
                ),
            )
        )
        child = Path(str(result["promoted_project"]["project_target"]))
        self.assertEqual(child, standalone_target)
        evidence = self._verify_evidence(child)
        self.assertIsNotNone(evidence.authoring_provenance)
        self.success("project", "validate", str(child))
        self.success("lock", str(child), "--check")

    def test_framework_template_composes_with_native_child_replacement(self) -> None:
        # First promote with default inherited authoring.
        first = self.success(*self._accept_args("replace-initial"))
        child = Path(str(first["promoted_project"]["project_target"]))
        self.assertIn(
            "OLDER-PARENT-WORKFLOW-MARKER",
            (child / "litai/workflows/production/staging/dev/workflow.md").read_text(
                encoding="utf-8"
            ),
        )
        self.success(
            "project",
            "convert-stage",
            "advance",
            "--to",
            "drafted",
            "--project",
            str(self.host),
        )

        # Plan authoring override for replacement (read-only).
        authoring_plan = self.success(
            *self._accept_args(
                "replace-upgrade",
                extra=(
                    "--authoring-source",
                    "framework-template",
                    "--plan-promotion-authoring",
                    "--plan-native-child-replacement",
                ),
            )
        )
        authoring_plan_path = self.root / "replace-authoring-plan.json"
        authoring_plan_path.write_text(json.dumps(authoring_plan), encoding="utf-8")

        # Plan native child replacement bound to the acknowledged authoring plan.
        replacement_plan = self.success(
            *self._accept_args(
                "replace-upgrade",
                extra=(
                    "--authoring-source",
                    "framework-template",
                    "--acknowledge-promotion-authoring-plan",
                    str(authoring_plan_path),
                    "--plan-native-child-replacement",
                ),
            )
        )
        replacement_plan_path = self.root / "replace-child-plan.json"
        replacement_plan_path.write_text(json.dumps(replacement_plan), encoding="utf-8")

        # Apply replacement with both reviewed plans.
        applied = self.success(
            *self._accept_args(
                "replace-upgrade",
                extra=(
                    "--authoring-source",
                    "framework-template",
                    "--acknowledge-promotion-authoring-plan",
                    str(authoring_plan_path),
                    "--replace-native-child",
                    str(replacement_plan_path),
                ),
            )
        )
        self.assertEqual(
            applied["promoted_project"]["authoring_provenance"]["plan_identity"],
            authoring_plan["plan_identity"],
        )
        self.assertNotIn(
            "OLDER-PARENT-WORKFLOW-MARKER",
            (child / "litai/workflows/production/staging/dev/workflow.md").read_text(
                encoding="utf-8"
            ),
        )
        evidence = self._verify_evidence(child)
        self.assertIsNotNone(evidence.authoring_provenance)
        self.success("project", "validate", str(child))
        self.success("lock", str(child), "--check")

    # ------------------------------------------------------------------
    # Fail-closed negative tests
    # ------------------------------------------------------------------

    def test_unacknowledged_framework_template_refuses_without_writes(self) -> None:
        _, err = self.failure(
            *self._accept_args(
                "unack",
                extra=("--authoring-source", "framework-template"),
            )
        )
        self.assertEqual(
            err["error"]["code"], "promotion.authoring_plan_acknowledgement_required"
        )
        self.assertFalse((self.root / "accepted-unack").exists())
        self.assertFalse((self.host / ".literate/native-projects/native-demo").exists())

    def test_unsupported_authoring_source_and_arbitrary_paths_refused(self) -> None:
        for bad in (
            "/tmp/arbitrary",
            "local-directory",
            "https://example.com/repo.git",
            "file:///etc/passwd",
        ):
            _, err = self.failure(
                *self._accept_args(
                    f"bad-{abs(hash(bad))}",
                    extra=("--authoring-source", bad, "--plan-promotion-authoring"),
                )
            )
            self.assertEqual(
                err["error"]["code"], "promotion.authoring_source_unsupported"
            )

    def test_authoring_flags_without_project_target_refused(self) -> None:
        _, err = self.failure(
            "spec",
            "accept",
            str(self.source),
            str(self.bundle),
            "--review",
            str(self.review),
            "--target",
            str(self.root / "accepted-no-project"),
            "--trust-key",
            str(self.key),
            "--authoring-source",
            "framework-template",
            "--plan-promotion-authoring",
        )
        self.assertEqual(err["error"]["code"], "promotion.authoring_project_required")

    def test_editable_framework_distribution_refused_fail_closed(self) -> None:
        with patch(
            "literate_ai.adapters.promotion_authoring.observe_installed_framework_distribution",
            side_effect=StandardLifecycleBindingError(
                "standard_binding.distribution_editable",
                "editable installation refused",
            ),
        ):
            _, err = self.failure(
                *self._accept_args(
                    "editable-refuse",
                    extra=(
                        "--authoring-source",
                        "framework-template",
                        "--plan-promotion-authoring",
                    ),
                )
            )
        self.assertEqual(err["error"]["code"], "promotion.authoring_supplier_editable")

    def test_stale_plan_detected_on_distribution_profile_source_or_wrong_id_change(
        self,
    ) -> None:
        plan = self.success(
            *self._accept_args(
                "stale-check",
                extra=(
                    "--authoring-source",
                    "framework-template",
                    "--plan-promotion-authoring",
                ),
            )
        )
        plan_path = self.root / "stale-plan.json"
        plan_path.write_text(json.dumps(plan), encoding="utf-8")

        # 1. Wrong sha256 plan identity.
        _, err = self.failure(
            *self._accept_args(
                "stale-check",
                extra=(
                    "--authoring-source",
                    "framework-template",
                    "--acknowledge-promotion-authoring-plan",
                    "sha256:" + "0" * 64,
                ),
            )
        )
        self.assertEqual(err["error"]["code"], "promotion.authoring_plan_stale")

        # 2. Changed installed framework distribution version.
        newer_dist = _build_template_distribution(version="1.5.1")
        with patch(
            "literate_ai.adapters.promotion_authoring.observe_installed_framework_distribution",
            return_value=newer_dist,
        ):
            _, err = self.failure(
                *self._accept_args(
                    "stale-check",
                    extra=(
                        "--authoring-source",
                        "framework-template",
                        "--acknowledge-promotion-authoring-plan",
                        str(plan_path),
                    ),
                )
            )
        self.assertEqual(err["error"]["code"], "promotion.authoring_plan_stale")

        # 3. Changed qualification profile.
        other_profile = self._write_profile("darwin-profile", os_name="darwin")
        _, err = self.failure(
            *self._accept_args(
                "stale-check",
                profile=other_profile,
                extra=(
                    "--authoring-source",
                    "framework-template",
                    "--acknowledge-promotion-authoring-plan",
                    str(plan_path),
                ),
            )
        )
        self.assertEqual(err["error"]["code"], "promotion.authoring_plan_stale")

        # 4. Pre-existing foreign target preserves foreign bytes untouched.
        foreign_target = self.root / "foreign-project"
        foreign_target.mkdir()
        sentinel = foreign_target / "foreign-sentinel.txt"
        sentinel.write_text("DO NOT OVERWRITE\n", encoding="utf-8")
        _, err = self.failure(
            *self._accept_args(
                "stale-foreign",
                integrate=False,
                project_target=foreign_target,
                root_project=True,
                extra=(
                    "--authoring-source",
                    "framework-template",
                    "--acknowledge-promotion-authoring-plan",
                    str(plan_path),
                ),
            )
        )
        self.assertEqual(err["error"]["code"], "promotion.project_target_exists")
        self.assertEqual(sentinel.read_text(encoding="utf-8"), "DO NOT OVERWRITE\n")

    def test_tampered_host_lineage_refused_before_authoring_plan_or_apply(
        self,
    ) -> None:
        # Tamper host litai/.literate/repository-lineage.json against resolved parent.
        lineage_file = self.host / "litai" / REPOSITORY_LINEAGE_FILE
        lineage_doc = json.loads(lineage_file.read_text(encoding="utf-8"))
        lineage_doc["nodes"][0]["resolved_revision"] = "f" * 40
        lineage_file.write_text(json.dumps(lineage_doc), encoding="utf-8")
        _, err = self.failure(
            *self._accept_args(
                "tampered-lineage",
                extra=(
                    "--authoring-source",
                    "framework-template",
                    "--plan-promotion-authoring",
                ),
            )
        )
        self.assertIn(
            err["error"]["code"],
            {
                "repository_lineage.evidence_invalid",
                "promotion.authoring_lineage_mismatch",
            },
        )

    def test_distribution_member_tampering_missing_role_or_bad_flavor_ref_refused(
        self,
    ) -> None:
        # 1. Tampered digest in distribution manifest vs template bytes on disk.
        tampered_dist = _build_template_distribution(
            tamper_member={"workflows/production/staging/dev/workflow.md": b"tampered"}
        )
        with patch(
            "literate_ai.adapters.promotion_authoring.observe_installed_framework_distribution",
            return_value=tampered_dist,
        ):
            _, err = self.failure(
                *self._accept_args(
                    "tampered-member",
                    extra=(
                        "--authoring-source",
                        "framework-template",
                        "--plan-promotion-authoring",
                    ),
                )
            )
        self.assertEqual(err["error"]["code"], "promotion.authoring_supplier_mismatch")

        # 2. Missing required role member from distribution manifest.
        omitted_dist = _build_template_distribution(
            omit_paths={"routing/production/staging/dev/routing.json"}
        )
        with patch(
            "literate_ai.adapters.promotion_authoring.observe_installed_framework_distribution",
            return_value=omitted_dist,
        ):
            _, err = self.failure(
                *self._accept_args(
                    "omitted-member",
                    extra=(
                        "--authoring-source",
                        "framework-template",
                        "--plan-promotion-authoring",
                    ),
                )
            )
        self.assertEqual(err["error"]["code"], "promotion.authoring_role_missing")

        # 3. Flavor referencing a nonexistent / incompatible skill fails closed.
        _, host_lineage = FilesystemRepositoryLineageStore(self.host).load()
        bad_build_flavor = (
            b"---\n"
            b"schema: literate-ai/flavor@1\n"
            b"id: build-bazel\n"
            b"authoring_inputs:\n"
            b"  - ../../skills/specification-to-source/nonexistent-skill/SKILL.md\n"
            b"---\n# Bad Build Flavor\n"
        )
        with self.assertRaises(PromotionAuthoringError) as ctx:
            plan_promotion_authoring(
                mode=PromotionAuthoringMode.FRAMEWORK_TEMPLATE,
                parent_selection=self.parent_selection,
                repository_lineage=host_lineage,
                inherited_catalogs=None,
                flavor_drafts=(
                    {
                        "flavor_id": "lang-python",
                        "axis": "implementation.language-ecosystem",
                    },
                ),
                qualification_target="python-local",
                qualification_flavors=(),
                inherited_build_selector="+flavor://literate-ai/build-bazel",
                inherited_build_flavor_bytes={
                    "flavors/build-bazel/flavor.md": bad_build_flavor
                },
                source_snapshot_identity="sha256:" + "1" * 64,
                specification_set_identity="sha256:" + "2" * 64,
                review_identity="sha256:" + "3" * 64,
                component_graph_identity="sha256:" + "4" * 64,
                qualification_profile_identity=None,
                accepted_target=str(self.root / "accepted-bad-flavor"),
                project_target=str(self.root / "project-bad-flavor"),
                project_id="native-demo",
                integrated_project=str(self.host),
            )
        self.assertEqual(ctx.exception.code, "promotion.authoring_flavor_incompatible")

    def test_post_publication_tampering_breaks_provenance_authority_graph_and_lock(
        self,
    ) -> None:
        plan = self.success(
            *self._accept_args(
                "tamper-post",
                extra=(
                    "--authoring-source",
                    "framework-template",
                    "--plan-promotion-authoring",
                ),
            )
        )
        result = self.success(
            *self._accept_args(
                "tamper-post",
                extra=(
                    "--authoring-source",
                    "framework-template",
                    "--acknowledge-promotion-authoring-plan",
                    str(plan["plan_identity"]),
                ),
            )
        )
        child = Path(str(result["promoted_project"]["project_target"]))
        child_fw = child / "litai"

        # 1. Editing workflow.md breaks provenance verification and lock --check.
        wf = child_fw / "workflows/production/staging/dev/workflow.md"
        original_wf = wf.read_bytes()
        wf.write_bytes(original_wf + b"\n<!-- TAMPERED -->\n")
        with self.assertRaises(SourcePromotionError):
            self._verify_evidence(child)
        status, _ = self.failure("lock", str(child), "--check")
        self.assertNotEqual(status, 0)
        wf.write_bytes(original_wf)
        self._verify_evidence(child)

        # 2. Tampering .literate/promotion-authoring.json fails verification.
        auth_file = child_fw / PROMOTION_AUTHORING_FILE
        original_auth = auth_file.read_bytes()
        auth_doc = json.loads(original_auth.decode("utf-8"))
        auth_doc["plan_identity"] = "sha256:" + "9" * 64
        auth_file.write_text(json.dumps(auth_doc), encoding="utf-8")
        with self.assertRaises(SourcePromotionError) as ctx:
            self._verify_evidence(child)
        self.assertEqual(ctx.exception.code, "promotion.authoring_provenance_mismatch")
        auth_file.write_bytes(original_auth)

        # 3. Adding an overridden role path into .literate/imports.json fails both
        # verify_source_promotion_evidence and project_authority_graph.
        imports_file = child_fw / ".literate/imports.json"
        original_imports = imports_file.read_bytes()
        imports_doc = json.loads(original_imports.decode("utf-8"))
        _, child_lineage = FilesystemRepositoryLineageStore(child).load()
        first_node = child_lineage.nodes[0]
        imports_doc["imports"].append(
            {
                "schema": "literate-ai/catalog-import@2",
                "kind": "workflow",
                "name": "production/staging/dev",
                "source": {
                    "schema": "literate-ai/catalog-import-source@1",
                    "project_id": first_node.project_id,
                    "project_identity": first_node.project_identity.uri,
                    "ref": (
                        f"git:{first_node.repository_url}"
                        f"@{first_node.resolved_revision}"
                    ),
                    "transitive_ancestors": [],
                },
                "files": [
                    {
                        "path": "litai/workflows/production/staging/dev/workflow.md",
                        "identity": _sha256_uri(original_wf),
                    }
                ],
                "copied_at": "2026-12-10T00:00:00Z",
            }
        )
        imports_file.write_text(json.dumps(imports_doc), encoding="utf-8")
        with self.assertRaises(SourcePromotionError) as ctx:
            self._verify_evidence(child)
        self.assertEqual(ctx.exception.code, "promotion.authoring_provenance_conflict")
        with self.assertRaises(ValueError):
            project_authority_graph(child)
        imports_file.write_bytes(original_imports)

        # 4. Tampering .literate/repository-parent.json (alone or together with
        # .literate/repository-lineage.json) breaks both provenance & authority graph.
        parent_file = child_fw / REPOSITORY_PARENT_FILE
        lineage_file = child_fw / REPOSITORY_LINEAGE_FILE
        original_parent = parent_file.read_bytes()
        original_lineage = lineage_file.read_bytes()
        parent_file.write_text(
            json.dumps(RepositoryParentSelection.root().to_dict()), encoding="utf-8"
        )
        with self.assertRaises(SourcePromotionError) as ctx:
            self._verify_evidence(child)
        self.assertEqual(ctx.exception.code, "repository_lineage.selection_mismatch")
        with self.assertRaises((ValueError, RuntimeError)):
            project_authority_graph(child)

        # Even replacing BOTH files with a self-consistent root lineage fails closed
        # because authoring provenance pins the original repository lineage!
        from literate_ai.contracts import RepositoryLineage

        lineage_file.write_text(
            json.dumps(
                RepositoryLineage(RepositoryParentSelection.root(), (), ()).to_dict()
            ),
            encoding="utf-8",
        )
        with self.assertRaises(SourcePromotionError) as ctx:
            self._verify_evidence(child)
        self.assertEqual(ctx.exception.code, "promotion.authoring_lineage_mismatch")
        with self.assertRaises((ValueError, RuntimeError)):
            project_authority_graph(child)

        parent_file.write_bytes(original_parent)
        lineage_file.write_bytes(original_lineage)
        self._verify_evidence(child)

    def test_spurious_promotion_authoring_file_on_inherited_project_refused(
        self,
    ) -> None:
        result = self.success(*self._accept_args("spurious-inherited"))
        child = Path(str(result["promoted_project"]["project_target"]))
        self._verify_evidence(child)
        # Drop an unreviewed promotion-authoring.json into an inherited v3 project.
        (child / "litai" / PROMOTION_AUTHORING_FILE).write_text("{}", encoding="utf-8")
        with self.assertRaises(SourcePromotionError) as ctx:
            self._verify_evidence(child)
        self.assertEqual(
            ctx.exception.code, "promotion.authoring_provenance_unexpected"
        )

    def test_acknowledgement_parser_rejects_malformed_and_missing_inputs(self) -> None:
        plan = self.success(
            *self._accept_args(
                "ack-parser",
                extra=(
                    "--authoring-source",
                    "framework-template",
                    "--plan-promotion-authoring",
                ),
            )
        )
        from literate_ai.source_to_specification.promotion_authoring import (
            PromotionAuthoringPlan,
        )

        parsed = PromotionAuthoringPlan.from_dict(plan)
        # Exact identity succeeds.
        verify_promotion_authoring_acknowledgement(parsed.plan_identity, parsed)
        # Non-existent file fails closed.
        with self.assertRaises(PromotionAuthoringError) as ctx:
            verify_promotion_authoring_acknowledgement(
                str(self.root / "does-not-exist.json"), parsed
            )
        self.assertEqual(ctx.exception.code, "promotion.authoring_plan_invalid")
        # Invalid JSON fails closed.
        bad_json = self.root / "bad.json"
        bad_json.write_text("{not json", encoding="utf-8")
        with self.assertRaises(PromotionAuthoringError) as ctx:
            verify_promotion_authoring_acknowledgement(str(bad_json), parsed)
        self.assertEqual(ctx.exception.code, "promotion.authoring_plan_invalid")


if __name__ == "__main__":
    unittest.main()
