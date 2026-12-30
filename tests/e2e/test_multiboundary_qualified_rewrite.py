"""End-to-end proofs for multi-boundary rewrites after reaching `qualified` (#468).

Proves:
1. `spec accept --integrate-project` refuses fail-closed at `qualified` with actionable
   guidance to stage under `.literate/native-projects/` + `litai project native-child`.
2. `spec accept --project-target <adopted>/.literate/native-projects/<child>` succeeds
   for both legacy-wrapper and root-retained adopted layouts while non-designated
   overlapping targets still fail closed with `promotion.project_target_overlap`.
3. `spec qualify` on a genuinely authored Component without a source-derived authority
   projection refuses with `qualification.authority_projection_required` and guides the
   operator to `litai project qualify plan` / `apply` (ADR 0072).
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from literate_ai.adapters.conversion_authority import (
    FilesystemConversionAuthorityStore,
)
from literate_ai.cli.source_to_specification import (
    _is_designated_native_child_target,
)
from literate_ai.contracts import canonical_identity, canonical_json_bytes
from literate_ai.contracts.operator_adoption import (
    ConversionAuthorityStage,
    ConversionAuthorityState,
)
from literate_ai.projects import load_project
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


def _success(*arguments: str) -> dict:
    status, output, errors = invoke(*arguments)
    if (status, errors) != (0, ""):
        raise AssertionError(f"CLI {arguments!r} failed ({status}): {output or errors}")
    return json.loads(output)["result"]


def _derive_and_review(root: Path, source: Path, key: Path) -> tuple[Path, Path]:
    root.mkdir(parents=True, exist_ok=True)
    attestation = _success(
        "spec",
        "attest",
        str(source),
        "--signer",
        "reviewer",
        "--machine",
        "fixture",
        "--key",
        str(key),
    )
    attestation_path = root / "attestation.json"
    attestation_path.write_text(json.dumps(attestation), encoding="utf-8")
    bundle = _success(
        "spec",
        "derive",
        str(source),
        "--attestation",
        str(attestation_path),
        "--trust-key",
        str(key),
    )
    bundle_path = root / "bundle.json"
    bundle_path.write_text(json.dumps(bundle), encoding="utf-8")
    graph_path = root / "graph.json"
    graph_path.write_text(json.dumps(reviewed_static_graph(bundle)), encoding="utf-8")
    review_args = [
        "spec",
        "review",
        str(bundle_path),
        "--actor",
        "reviewer",
        "--key",
        str(key),
        "--component-graph",
        str(graph_path),
    ]
    for uncertainty in bundle["review_gate"]["blocking_uncertainty_ids"]:
        review_args.extend(("--resolve", uncertainty))
    review = _success(*review_args)
    review_path = root / "review.json"
    review_path.write_text(json.dumps(review), encoding="utf-8")
    return bundle_path, review_path


class MultiBoundaryQualifiedRewriteTests(unittest.TestCase):
    def _qualified_adopted_project(self, base: Path) -> Path:
        adopted = base / "adopted"
        _legacy_project(adopted)
        (adopted / "app.py").write_text(
            "def value():\n    return 7\n", encoding="utf-8"
        )
        _adapter().initialize(
            adopted,
            flavor_selectors=_selectors(adopted),
            source_intelligence_provider="none",
            convert=True,
        )
        project = load_project(adopted)
        store = FilesystemConversionAuthorityStore(adopted)
        prior = store.load_optional()
        assert prior is not None
        qualified_state = ConversionAuthorityState(
            project_id=project.definition.project_id,
            stage=ConversionAuthorityStage.QUALIFIED,
            evidence_identities=(canonical_identity({"boundary": 1}),),
            prior_state_identity=prior.identity,
        )
        store.path.write_bytes(canonical_json_bytes(qualified_state.to_dict()) + b"\n")
        return adopted

    def test_integrate_refuses_at_qualified_and_standalone_stages_boundary_2(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            adopted = self._qualified_adopted_project(root)
            source = adopted / "litai/components/legacy-project-wrapper/implementation"
            key = root / "review.key"
            key.write_bytes(KEY)
            bundle_path, review_path = _derive_and_review(root, source, key)

            # 1. --integrate-project at `qualified` refuses fail-closed with guidance.
            status, _out, errors = invoke(
                "spec",
                "accept",
                str(source),
                str(bundle_path),
                "--review",
                str(review_path),
                "--target",
                str(root / "accepted-integrated"),
                "--integrate-project",
                str(adopted),
                "--trust-key",
                str(key),
            )
            self.assertEqual(status, 2, errors)
            payload = json.loads(errors)
            self.assertEqual(
                payload["error"]["code"], "promotion.integration_stage_invalid"
            )
            self.assertIn("--project-target", payload["error"]["message"])
            self.assertIn("native-child plan-add", payload["error"]["message"])
            self.assertIn("project qualify plan", payload["error"]["message"])
            self.assertFalse((root / "accepted-integrated").exists())

            # 2. Standalone staging under litai/.literate/native-projects/ succeeds.
            child_target = (
                adopted / "litai" / ".literate" / "native-projects" / "boundary-2"
            )
            accepted = _success(
                "spec",
                "accept",
                str(source),
                str(bundle_path),
                "--review",
                str(review_path),
                "--target",
                str(root / "accepted-boundary-2"),
                "--project-target",
                str(child_target),
                "--trust-key",
                str(key),
            )
            self.assertEqual(
                Path(accepted["promoted_project"]["project_target"]).resolve(),
                child_target.resolve(),
            )
            staged = load_project(child_target)
            self.assertEqual(staged.root.resolve(), child_target.resolve())

            # 3. Root-retained layout (`source == adopted`) also permits staging
            #    directly under `.literate/native-projects/` while refusing arbitrary
            #    overlapping paths inside `adopted`.
            root_bundle, root_review = _derive_and_review(
                root / "root-src-review", adopted, key
            )
            bad_target = adopted / "src" / "disallowed-child"
            status, _out, errors = invoke(
                "spec",
                "accept",
                str(adopted),
                str(root_bundle),
                "--review",
                str(root_review),
                "--target",
                str(root / "accepted-bad-overlap"),
                "--project-target",
                str(bad_target),
                "--trust-key",
                str(key),
            )
            self.assertEqual(status, 2, errors)
            self.assertEqual(
                json.loads(errors)["error"]["code"], "promotion.project_target_overlap"
            )

            root_child_target = (
                adopted / "litai" / ".literate" / "native-projects" / "boundary-3"
            )
            root_accept_args = [
                "spec",
                "accept",
                str(adopted),
                str(root_bundle),
                "--review",
                str(root_review),
                "--target",
                str(root / "accepted-boundary-3"),
                "--project-target",
                str(root_child_target),
                "--trust-key",
                str(key),
            ]
            for selector in _selectors(adopted):
                root_accept_args.extend(("--flavor", selector))
            accepted_root = _success(*root_accept_args)
            self.assertEqual(
                Path(accepted_root["promoted_project"]["project_target"]).resolve(),
                root_child_target.resolve(),
            )
            self.assertEqual(
                load_project(root_child_target).root.resolve(),
                root_child_target.resolve(),
            )

    def test_designated_native_child_target_allows_root_retained_refuses_unsafe(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            adopted = self._qualified_adopted_project(root)
            native_root = adopted / "litai" / ".literate" / "native-projects"
            native_root.mkdir(parents=True, exist_ok=True)

            # Direct child of .literate/native-projects is permitted even when
            # source_root == adopted (root-retained ADR 0057 layout).
            self.assertTrue(
                _is_designated_native_child_target(adopted, native_root / "boundary-2")
            )
            # Non-designated paths inside adopted still fail closed.
            self.assertFalse(
                _is_designated_native_child_target(adopted, adopted / "src" / "child")
            )
            self.assertFalse(
                _is_designated_native_child_target(
                    adopted, native_root / "nested" / "deep"
                )
            )
            self.assertFalse(
                _is_designated_native_child_target(
                    native_root / "existing", native_root / "boundary-2"
                )
            )
            if os.name != "nt":
                outside = root / "outside"
                outside.mkdir()
                symlink_child = native_root / "symlink-child"
                symlink_child.symlink_to(outside)
                self.assertFalse(
                    _is_designated_native_child_target(adopted, symlink_child)
                )

    def test_spec_qualify_on_authored_component_points_to_project_qualify_plan(self):
        from tests.critical.test_authored_qualification_planning import (
            AuthoredQualificationPlanningTests,
        )
        from tests.support.fixtures_test_locked_generation_authority import (
            _SELECTORS,
            _TARGET,
        )

        # Use the real authored-component fixture (no source-derived projection).
        case = AuthoredQualificationPlanningTests("runTest")
        case.setUp()
        self.addCleanup(case.doCleanups)
        component = case.fixture.component
        profile = case.fixture.root / "qualification-profile.json"
        profile.write_text("{}\n", encoding="utf-8")
        qualify_args = [
            "spec",
            "qualify",
            str(component),
            "--source",
            str(case.fixture.root),
            "--profile",
            str(profile),
            "--output",
            str(case.fixture.root / "qual-out"),
            "--target",
            _TARGET,
            "--allow-host-execution",
        ]
        for selector in _SELECTORS:
            qualify_args.extend(("--flavor", selector))
        status, _out, errors = invoke(*qualify_args)
        self.assertEqual(status, 2, errors)
        payload = json.loads(errors)
        self.assertEqual(
            payload["error"]["code"], "qualification.authority_projection_required"
        )
        self.assertIn("litai project qualify plan", payload["error"]["message"])
        self.assertIn("litai project qualify apply", payload["error"]["message"])


if __name__ == "__main__":
    unittest.main()
