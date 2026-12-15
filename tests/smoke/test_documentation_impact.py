"""Tests for code/feature/bug -> documentation impact mapping and `litai docs` CLI."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import jsonschema

from literate_ai.adapters.harness_inventory import render_harness_wrapper
from literate_ai.ci_test_plan import plan_ci_tests
from literate_ai.cli import main as cli_main
from literate_ai.contracts.projects import ProjectDefinition
from literate_ai.documentation_impact import (
    DOCUMENTATION_IMPACT_MAP_SCHEMA,
    DocumentationImpactError,
    _run_optional_mermaid_check,
    check_project_documentation,
    compute_documentation_impact,
    load_documentation_impact_map,
    validate_impact_map,
)
from literate_ai.projects import parse_project_configuration
from literate_ai.schema_catalog import schema_path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _run_cli(argv: list[str]) -> tuple[int, dict]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    code = cli_main(["--json", *argv], stdout=stdout, stderr=stderr)
    payload = json.loads(stdout.getvalue())
    return code, payload


def _create_mini_project(root: Path, *, with_impact_map: bool = True) -> None:
    (root / "docs" / "user").mkdir(parents=True, exist_ok=True)
    (root / "docs" / "architecture").mkdir(parents=True, exist_ok=True)
    (root / "src" / "demo").mkdir(parents=True, exist_ok=True)
    (root / "flavors" / "custom-flavor").mkdir(parents=True, exist_ok=True)
    (root / "schemas" / "v2").mkdir(parents=True, exist_ok=True)

    project_doc = {
        "schema": "urn:literate-ai:schema:v2:project-definition",
        "project_id": "demo-impact",
        "version": "1.0.0",
        "profile": "canonical",
        "agent_skill": "SKILL.md",
        "component_roots": ["components"],
        "flavor_roots": ["flavors"],
        "skill_roots": ["skills"],
        "workflow_roots": ["workflows"],
        "routing_roots": ["routing"],
        "documentation_roots": ["docs"],
        "source_intelligence": {
            "schema": "urn:literate-ai:schema:v1:project-source-intelligence-policy",
            "provider_id": "none",
            "command": None,
            "minimum_version": None,
            "artifact_path": None,
            "stages": {
                "project-maintenance": "off",
                "source-generation": "off",
                "cache-consumption": "off",
                "source-to-specification": "off",
                "repository-source-admission": "off",
                "structural-review": "off",
            },
            "artifact_publication": "metadata-only",
        },
    }
    if with_impact_map:
        project_doc["documentation_impact"] = "docs/impact-map.json"
        project_doc["test_impact"] = {
            "mode": "auto",
            "shared_core_globs": ["src/demo/core.py"],
            "ecosystem_tiers": ["python", "javascript"],
            "max_impact_ratio": 0.6,
        }
    (root / "literate.project.json").write_text(
        json.dumps(project_doc, indent=2) + "\n", encoding="utf-8"
    )
    (root / "SKILL.md").write_text(
        "# Demo\n\nRead [Docs](docs/README.md).\n", encoding="utf-8"
    )
    (root / "docs" / "README.md").write_text(
        "# Docs\n\n- [CLI](user/cli.md)\n"
        "- [Design](architecture/design-traceability.md)\n",
        encoding="utf-8",
    )
    (root / "docs" / "user" / "cli.md").write_text(
        "# CLI Guide\n\nSee [Architecture](../architecture/design-traceability.md).\n\n"
        "Run `litai custom-cmd` backed by `src/demo/reverse_ref.py`.\n",
        encoding="utf-8",
    )
    (root / "docs" / "architecture" / "design-traceability.md").write_text(
        "# Design Traceability\n\n"
        "Tracks `src/demo/feature.py`, `urn:literate-ai:schema:v2:demo-widget`, "
        "and [impact map](../impact-map.json).\n",
        encoding="utf-8",
    )
    (root / "src" / "demo" / "feature.py").write_text("VALUE = 1\n", encoding="utf-8")
    (root / "src" / "demo" / "reverse_ref.py").write_text("REF = 2\n", encoding="utf-8")
    (root / "flavors" / "custom-flavor" / "flavor.md").write_text(
        "# Custom Flavor\n", encoding="utf-8"
    )
    (root / "schemas" / "v2" / "demo-widget.schema.json").write_text(
        json.dumps(
            {
                "$schema": "https://json-schema.org/draft/2020-12/schema",
                "$id": "urn:literate-ai:schema:v2:demo-widget",
                "type": "object",
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    if with_impact_map:
        (root / "docs" / "impact-map.json").write_text(
            json.dumps(
                {
                    "schema": DOCUMENTATION_IMPACT_MAP_SCHEMA,
                    "entries": [
                        {
                            "id": "demo-feature",
                            "kind": "feature",
                            "code_globs": ["src/demo/feature.py"],
                            "docs": ["docs/user/cli.md"],
                            "roadmap_ids": ["DEMO-001"],
                            "conference_site_relevant": True,
                        }
                    ],
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )


class DocumentationImpactTests(unittest.TestCase):
    def test_project_definition_optional_fields_are_backward_compatible(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _create_mini_project(root, with_impact_map=False)
            plain = parse_project_configuration(
                (root / "literate.project.json").read_bytes()
            )
            self.assertIsNone(plain.documentation_impact)
            self.assertIsNone(plain.test_impact)

            _create_mini_project(root, with_impact_map=True)
            configured = parse_project_configuration(
                (root / "literate.project.json").read_bytes()
            )
            self.assertEqual(configured.documentation_impact, "docs/impact-map.json")
            self.assertEqual(configured.test_impact["mode"], "auto")
            self.assertEqual(configured.test_impact["max_impact_ratio"], 0.6)
            roundtrip = ProjectDefinition.from_dict(configured.to_dict())
            self.assertEqual(roundtrip, configured)

            # Inline documentation_impact object is also valid under v2 schema.
            inline_dict = configured.to_dict()
            inline_dict["documentation_impact"] = {
                "schema": DOCUMENTATION_IMPACT_MAP_SCHEMA,
                "entries": [
                    {
                        "id": "inline-rule",
                        "kind": "subsystem",
                        "code_globs": ["src/**"],
                        "docs": ["docs/README.md"],
                    }
                ],
            }
            parsed_inline = parse_project_configuration(
                (json.dumps(inline_dict) + "\n").encode("utf-8")
            )
            self.assertIsInstance(parsed_inline.documentation_impact, dict)

    def test_impact_map_validation_rejects_malformed_entries(self) -> None:
        with self.assertRaises(DocumentationImpactError):
            validate_impact_map(
                {"schema": DOCUMENTATION_IMPACT_MAP_SCHEMA, "rules": []}
            )
        with self.assertRaises(DocumentationImpactError):
            validate_impact_map(
                {
                    "schema": DOCUMENTATION_IMPACT_MAP_SCHEMA,
                    "entries": [
                        {
                            "id": "dup",
                            "kind": "feature",
                            "code_globs": ["src/**"],
                            "docs": ["docs/README.md"],
                        },
                        {
                            "id": "dup",
                            "kind": "feature",
                            "code_globs": ["tests/**"],
                            "docs": ["docs/README.md"],
                        },
                    ],
                }
            )
        with self.assertRaises(DocumentationImpactError):
            validate_impact_map(
                {
                    "schema": DOCUMENTATION_IMPACT_MAP_SCHEMA,
                    "entries": [
                        {
                            "id": "escape",
                            "kind": "feature",
                            "code_globs": ["src/**"],
                            "docs": ["../outside.md"],
                        }
                    ],
                }
            )

    def test_combines_rules_reverse_refs_neighbors_and_unmapped_surfaces(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _create_mini_project(root, with_impact_map=True)

            # 1. Explicit impact-map rule + automatic reverse reference
            report = compute_documentation_impact(
                root,
                changed_files=[
                    "src/demo/feature.py",
                    "src/demo/reverse_ref.py",
                ],
            )
            self.assertEqual(report["impact_map_source"], "docs/impact-map.json")
            self.assertEqual(
                [r["id"] for r in report["matched_rules"]], ["demo-feature"]
            )
            self.assertIn("docs/user/cli.md", report["affected_docs"])
            self.assertIn(
                "docs/architecture/design-traceability.md", report["affected_docs"]
            )
            reverse_docs = {m["doc"] for m in report["reverse_reference_matches"]}
            self.assertIn("docs/user/cli.md", reverse_docs)
            self.assertIn("docs/architecture/design-traceability.md", reverse_docs)

            # 2. Direct .md edit pulls in 1-hop incoming AND outgoing link neighbors
            doc_report = compute_documentation_impact(
                root, changed_files=["docs/user/cli.md"]
            )
            self.assertEqual(doc_report["direct_doc_edits"], ["docs/user/cli.md"])
            neighbors = doc_report["link_neighbors"]["docs/user/cli.md"]
            self.assertIn("docs/README.md", neighbors["incoming"])
            self.assertIn(
                "docs/architecture/design-traceability.md", neighbors["outgoing"]
            )
            self.assertIn("docs/README.md", doc_report["affected_docs"])
            self.assertIn(
                "docs/architecture/design-traceability.md", doc_report["affected_docs"]
            )

            # 3. Unmapped public-surface advisories flag new schemas and flavors
            surface_report = compute_documentation_impact(
                root,
                changed_files=[
                    "schemas/v2/demo-widget.schema.json",
                    "flavors/custom-flavor/flavor.md",
                ],
            )
            kinds = {
                (item["kind"], item["surface"])
                for item in surface_report["unmapped_public_surfaces"]
            }
            self.assertIn(("schema-v2", "demo-widget.schema.json"), kinds)
            self.assertIn(("flavor", "custom-flavor"), kinds)

    def test_cli_docs_impact_and_check_on_fixture_and_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _create_mini_project(root, with_impact_map=True)

            code, payload = _run_cli(
                [
                    "docs",
                    "impact",
                    str(root),
                    "--changed-file",
                    "src/demo/feature.py",
                ]
            )
            self.assertEqual(code, 0)
            self.assertTrue(payload["ok"])
            self.assertIn("docs/user/cli.md", payload["result"]["affected_docs"])

            code, check_all = _run_cli(["docs", "check", str(root), "--all"])
            self.assertEqual(code, 0)
            self.assertTrue(check_all["result"]["ok"])
            self.assertEqual(check_all["result"]["mode"], "all")

            code, check_changed = _run_cli(
                [
                    "docs",
                    "check",
                    str(root),
                    "--changed",
                    "--changed-file",
                    "src/demo/feature.py",
                ]
            )
            self.assertEqual(code, 0)
            self.assertTrue(check_changed["result"]["ok"])
            self.assertEqual(check_changed["result"]["mode"], "changed")
            self.assertIn(
                "docs/user/cli.md", check_changed["result"]["checked_documents"]
            )

        # Live execution on literate-ai itself (simulating PR #727 diff)
        loaded_map, source = load_documentation_impact_map(REPO_ROOT)
        self.assertEqual(source, "docs/impact-map.json")
        self.assertIsNotNone(loaded_map)
        impact_schema = json.loads(
            schema_path(
                "documentation-impact-map.schema.json", catalog_version="v2"
            ).read_text(encoding="utf-8")
        )
        jsonschema.Draft202012Validator(impact_schema).validate(loaded_map)

        code, repo_impact = _run_cli(
            [
                "docs",
                "impact",
                str(REPO_ROOT),
                "--changed-file",
                "src/literate_ai/project_identity_migration.py",
            ]
        )
        self.assertEqual(code, 0)
        result = repo_impact["result"]
        self.assertIsNone(result["documentation_graph_error"])
        self.assertIn(
            "project-identity-migration",
            [r["id"] for r in result["matched_rules"]],
        )
        self.assertIn("docs/user/repository-migration.md", result["affected_docs"])
        self.assertIn(
            "docs/architecture/design-traceability.md", result["affected_docs"]
        )

        repo_check = check_project_documentation(
            REPO_ROOT,
            changed_only=True,
            changed_files=["src/literate_ai/adapters/project_identity_migration.py"],
            run_mermaid=False,
        )
        self.assertTrue(repo_check["ok"])
        self.assertIn(
            "docs/user/repository-migration.md", repo_check["checked_documents"]
        )

    def test_mermaid_uses_installed_runner_and_exact_impacted_files(self) -> None:
        module = "literate_ai.documentation_impact"
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict("os.environ", clear=True),
            patch(f"{module}.shutil.which", return_value="node"),
            patch(f"{module}.subprocess.run") as run,
        ):
            root = Path(tmp)
            run.return_value.configure_mock(
                returncode=0, stdout=" scoped \n", stderr=""
            )
            staged_tools = root / "_build" / "tools"
            staged_tool = staged_tools / "documentation"
            source_tool = root / "tools" / "documentation"
            for tool_dir in (staged_tool, source_tool):
                validator = tool_dir / "scripts" / "check-mermaid.mjs"
                validator.parent.mkdir(parents=True)
                validator.touch()
            (staged_tool / "node_modules").mkdir()

            report = _run_optional_mermaid_check(root, ["docs/a.md", "docs/b space.md"])
            self.assertEqual(report["status"], "passed")
            self.assertEqual(report["stdout"], "scoped")
            self.assertEqual(
                run.call_args.args[0],
                [
                    "node",
                    str(staged_tool / "scripts" / "check-mermaid.mjs"),
                    str(root),
                    "--changed",
                    "--file=docs/a.md",
                    "--file=docs/b space.md",
                ],
            )
            self.assertEqual(run.call_args.kwargs["cwd"], root)
            self.assertEqual(
                run.call_args.kwargs["env"]["PUPPETEER_CACHE_DIR"],
                str(staged_tools / "puppeteer"),
            )
            with patch.dict(
                "os.environ", {"PUPPETEER_CACHE_DIR": "custom-browser-cache"}
            ):
                _run_optional_mermaid_check(root, ["docs/a.md"])
                self.assertEqual(
                    run.call_args.kwargs["env"]["PUPPETEER_CACHE_DIR"],
                    "custom-browser-cache",
                )

            (source_tool / "node_modules").mkdir()
            _run_optional_mermaid_check(root)
            self.assertEqual(
                run.call_args.args[0],
                [
                    "node",
                    str(source_tool / "scripts" / "check-mermaid.mjs"),
                    str(root),
                    "--all",
                ],
            )

            run.reset_mock()
            self.assertEqual(_run_optional_mermaid_check(root, [])["status"], "skipped")
            run.assert_not_called()
            with patch.dict("os.environ", {"LITAI_DOCS_CHECK_ALL": "yes"}):
                _run_optional_mermaid_check(root, [])
                self.assertEqual(run.call_args.args[0][3:], ["--all"])

    def test_changed_mermaid_scope_includes_the_impacted_entrypoint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _create_mini_project(root)
            with patch(
                "literate_ai.documentation_impact._run_optional_mermaid_check",
                return_value={"status": "passed"},
            ) as run_mermaid:
                report = check_project_documentation(
                    root, changed_only=True, changed_files=["SKILL.md"]
                )
            self.assertTrue(report["ok"])
            self.assertEqual(
                report["checked_documents"], ["SKILL.md", "docs/README.md"]
            )
            run_mermaid.assert_called_once_with(
                root.resolve(), docs_to_check=["SKILL.md", "docs/README.md"]
            )

    def test_impact_reports_a_malformed_link_without_losing_the_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _create_mini_project(root)
            changed = "docs/user/cli.md"
            (root / changed).write_text("# Guide\n\n[broken][undefined]\n")
            impact = compute_documentation_impact(root, changed_files=[changed])
            self.assertIsNotNone(impact["documentation_graph_error"])
            self.assertIn(changed, impact["direct_doc_edits"])
            checked = check_project_documentation(
                root, changed_only=True, changed_files=[changed], run_mermaid=False
            )
            self.assertFalse(checked["ok"])
            self.assertTrue(checked["errors"])

    def test_wrapper_makefile_and_ci_plan_expose_docs_and_closure_policy(self) -> None:
        wrapper = render_harness_wrapper(
            {
                "commands": {
                    "build": {"command": "make build", "cwd": "."},
                    "test": {"command": "make test", "cwd": "."},
                },
                "stages": [],
            },
            legacy_directory="legacy",
        )
        self.assertIn("docs-impact:\n", wrapper)
        self.assertIn("docs-check:\n", wrapper)
        self.assertIn("fast-check:\n", wrapper)
        self.assertIn(
            ".PHONY: build test run package docs-impact docs-check fast-check", wrapper
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _create_mini_project(root, with_impact_map=True)
            (root / "pyproject.toml").write_text(
                "[tool.pytest.ini_options]\n", encoding="utf-8"
            )
            plan = plan_ci_tests(root, mode="compose")
            self.assertEqual(
                plan["documentation_impact"]["impact_map"], "docs/impact-map.json"
            )
            self.assertEqual(
                plan["documentation_impact"]["check_changed_command"],
                "litai docs check --changed .",
            )
            self.assertTrue(plan["upstream_dependency_closure"]["configured"])
            self.assertEqual(
                plan["upstream_dependency_closure"]["shared_core_globs"],
                ["src/demo/core.py"],
            )


if __name__ == "__main__":
    unittest.main()
