"""Source-only CLI reuse keeps exact current custody without invoking a model."""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

from literate_ai.adapters.dependencies import build_cyclonedx_bom
from literate_ai.adapters.models.coding_cli import (
    CodingCliGeneration,
    CodingCliSourceGenerator,
    _recipe_authority_sbom,
    _requested_route_digests,
    _requested_stage_ids,
)
from literate_ai.adapters.standard_project import (
    FilesystemStandardSourceGenerationAdapter,
)
from literate_ai.cli import generation as generation_cli
from literate_ai.cli.component_locks import component_lock_from_args
from literate_ai.cli.dispatch import main
from literate_ai.contracts import (
    CYCLONEDX_SOURCE_SBOM_PATH,
    LITERATE_RESOLVED_GRAPH_IDENTITY_PROPERTY,
    ContentIdentity,
    CycloneDxLifecycle,
    canonical_json_bytes,
)
from literate_ai.generated_tests import (
    GENERATED_TEST_SUITE_PATH,
    GENERATED_TEST_SUITE_SCHEMA,
    validate_generated_test_suite,
)
from tests.e2e.test_multicomponent_flavor_isolation_cache import (
    _build_polyglot_project,
    _fake_coding_cli_selection,
)


class CliGenerateSiblingReuseTests(unittest.TestCase):
    def test_generate_restores_sibling_under_new_lock_and_force_bypasses_cache(
        self,
    ) -> None:
        tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        project, changed, _, host = _build_polyglot_project(tmp_path / "project")
        build = (tmp_path / "generated").resolve()
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "BUILD_DIR": str(build),
                    "OBJ_DIR": str((tmp_path / "object").resolve()),
                },
            )
        )
        selection = _fake_coding_cli_selection(tmp_path / "bin")
        calls: list[tuple[str, str]] = []

        def generate_fixture(
            gen_self,
            recipe,
            *,
            output_root,
            execution_plan,
            stage_request,
            bounded_prompt,
        ):
            calls.append((recipe.application_id, recipe.component_lock_identity.uri))
            components, edges = _recipe_authority_sbom(recipe)
            sbom, sbom_evidence = build_cyclonedx_bom(
                lifecycle=CycloneDxLifecycle.SOURCE,
                managed_graph=recipe.managed_sbom_graph,
                additional_components=components,
                additional_edges=edges,
                composition_aggregate="complete",
            )
            suite = canonical_json_bytes(
                {
                    "schema": GENERATED_TEST_SUITE_SCHEMA,
                    "recipe_identity": recipe.identity,
                    "generation_mode": recipe.generation_mode,
                    "cases": [
                        {
                            "case_id": category,
                            "category": category,
                            "specification_refs": [
                                recipe.non_acceptance_document_paths[0]
                            ],
                            "arguments": [index],
                            "expected_result": index,
                        }
                        for index, category in enumerate(
                            ("example", "boundary", "invariant")
                        )
                    ],
                }
            )
            suite_evidence = validate_generated_test_suite(
                suite,
                recipe_identity=recipe.identity,
                specification_references=recipe.non_acceptance_document_paths,
            )
            files = {
                **{
                    name: f"fixture for {recipe.application_id}\n"
                    for name in recipe.all_required_entrypoints
                },
                GENERATED_TEST_SUITE_PATH: suite.decode(),
                CYCLONEDX_SOURCE_SBOM_PATH: sbom.decode(),
            }
            for name, content in files.items():
                path = output_root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8", newline="")
            return CodingCliGeneration(
                files=files,
                coding_cli=selection.name,
                executable=selection.executable,
                model=recipe.model_for(selection.name),
                recipe_identity=recipe.identity,
                command=(selection.executable,),
                request_identity=gen_self.planned_request_identity(
                    recipe,
                    execution_plan=execution_plan,
                    stage_request=stage_request,
                    bounded_prompt=bounded_prompt,
                ).uri,
                execution_plan_identity=execution_plan.identity.uri,
                requested_model_stages=_requested_stage_ids(
                    execution_plan, stage_request
                ),
                requested_route_decision_digests=_requested_route_digests(
                    execution_plan, stage_request
                ),
                coding_cli_tool_binding_identity=selection.tool_binding_identity,
                generation_mode=recipe.generation_mode,
                generated_test_suite_identity=suite_evidence.content_identity,
                source_intelligence_status="off",
                source_sbom=sbom_evidence,
            )

        def adapter_from_environment(**kwargs):
            kwargs.pop("pipeline_model")
            generator = CodingCliSourceGenerator(
                environment={
                    "CODING_CLI": selection.name,
                    "PATH": str(Path(selection.executable).parent),
                },
                source_intelligence_mode="off",
                source_intelligence_provider=None,
                use_default_source_intelligence_provider=False,
            )
            return FilesystemStandardSourceGenerationAdapter(
                generator=generator, **kwargs
            )

        self.enterContext(
            patch.object(CodingCliSourceGenerator, "generate", generate_fixture)
        )
        self.enterContext(
            patch.object(
                FilesystemStandardSourceGenerationAdapter,
                "from_environment",
                staticmethod(adapter_from_environment),
            )
        )
        selectors = [
            f"+{host}",
            "component://demo/js-app::+javascript",
            "component://demo/elixir-worker::+elixir",
            "component://demo/elixir-worker::+mix",
        ]
        target = f"{host}-host"
        flavors = str(project / "flavors")

        def lock():
            report, status = component_lock_from_args(
                Namespace(
                    component=str(changed),
                    target=target,
                    flavor=selectors,
                    flavor_root=[flavors],
                    check=False,
                    diff=False,
                )
            )
            self.assertEqual(status, 0, report)

        def generate(name, *flags, expect_failure=False):
            stdout, stderr = io.StringIO(), io.StringIO()
            argv = [
                "generate",
                str(changed),
                "--output",
                str(build / name),
                "--target",
                target,
                "--flavor-root",
                flavors,
                "--json",
                *flags,
            ]
            argv.extend(f"--flavor={selector}" for selector in selectors)
            status = main(argv, stdout=stdout, stderr=stderr)
            result = json.loads(stdout.getvalue() or stderr.getvalue())
            if expect_failure:
                self.assertNotEqual(status, 0, result)
                return result["error"]
            self.assertEqual(status, 0, result)
            return result["result"]

        def by_disposition(result, disposition):
            components = result["standard_source_generation"]["components"]
            return [
                node
                for node in components
                if node["result"]["disposition"] == disposition
            ]

        lock()
        cold = generate("cold")
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(by_disposition(cold, "generated")), 2)
        self.assertEqual(cold["local_generated_source_cache"]["hits"], 0)
        self.assertFalse(
            any((build / "generated-source-cache" / "sources" / "sha256").iterdir())
        )
        spec = changed / "openspec" / "spec.md"
        spec.write_text(
            spec.read_text(encoding="utf-8").replace("version 1", "version 2"),
            encoding="utf-8",
        )
        lock()
        warm = generate("warm")
        self.assertNotEqual(
            warm["component_lock_identity"], cold["component_lock_identity"]
        )
        self.assertEqual(len(calls), 3, (calls, warm["local_generated_source_cache"]))
        self.assertEqual(
            calls[2][0], calls[1][0]
        )  # The changed root, not its unchanged provider.
        self.assertEqual(len(by_disposition(warm, "generated")), 1)
        (reused,) = by_disposition(warm, "reused")
        self.assertEqual(warm["local_generated_source_cache"]["hits"], 1)
        previous = next(
            node
            for node in by_disposition(cold, "generated")
            if node["component_revision"] == reused["component_revision"]
        )
        self.assertNotEqual(
            reused["result"]["workspace_allocation_identity"],
            previous["result"]["workspace_allocation_identity"],
        )
        self.assertNotEqual(
            reused["result"]["recipe_identity"], previous["result"]["recipe_identity"]
        )
        restored_workspace = Path(reused["workspace_locator"])
        self.assertTrue(restored_workspace.is_relative_to(build / "warm"))
        restored_suite = json.loads(
            (restored_workspace / GENERATED_TEST_SUITE_PATH).read_bytes()
        )
        restored_bom = json.loads(
            (restored_workspace / CYCLONEDX_SOURCE_SBOM_PATH).read_bytes()
        )
        self.assertEqual(
            restored_suite["recipe_identity"],
            ContentIdentity.from_dict(
                reused["output"]["provenance"]["recipe_identity"]
            ).uri,
        )
        self.assertEqual(
            {
                prop["name"]: prop["value"]
                for prop in restored_bom["metadata"]["properties"]
            }[LITERATE_RESOLVED_GRAPH_IDENTITY_PROPERTY],
            warm["component_lock_identity"],
        )
        self.assertEqual(
            ContentIdentity.from_dict(
                reused["output"]["provenance"]["component_lock_identity"]
            ).uri,
            warm["component_lock_identity"],
        )

        forced = generate("forced", "--force-regeneration")
        self.assertEqual(len(calls), 5)
        self.assertEqual(len(by_disposition(forced, "generated")), 2)
        self.assertEqual(forced["local_generated_source_cache"]["hits"], 0)

        # Do not execute generated host code in this test. Observe what the real
        # generation command hands to the explicitly authorized verifier port.
        def admit_fixture(_args, generated, _project, _directories):
            self.assertEqual(generated.local_cache_report["hits"], 0)
            self.assertEqual(len(generated.admission_candidates), 2)
            return []

        with patch.object(generation_cli, "_admit_generated_source", admit_fixture):
            admission = generate("admission", "--admit")
        self.assertEqual(len(calls), 7)
        self.assertEqual(len(by_disposition(admission, "generated")), 2)

        old_recipe = ContentIdentity.from_dict(
            previous["result"]["recipe_identity"]
        ).uri
        cache_entries = build / "generated-source-cache" / "source-only" / "sha256"
        (old_sibling_suite,) = (
            path
            for entry in cache_entries.iterdir()
            if (path := entry / GENERATED_TEST_SUITE_PATH).is_file()
            and json.loads(path.read_bytes())["recipe_identity"] == old_recipe
        )
        old_sibling_suite.write_bytes(b"tampered")
        failure = generate("tampered", expect_failure=True)
        self.assertEqual(failure["code"], "generate.source_generation_failed")
        self.assertEqual(
            len(calls), 7
        )  # No model in a damaged cache's path or its dependents.


if __name__ == "__main__":
    unittest.main()
