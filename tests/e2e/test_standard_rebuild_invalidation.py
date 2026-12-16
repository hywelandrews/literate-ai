"""Public Standard rebuild scope and verifier-admitted lock transitions."""

from __future__ import annotations

import io
import json
import os
import shutil
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from literate_ai.adapters.builders import BuildError, discover_node_toolchain
from literate_ai.adapters.project_initialization import record_project_authority_review
from literate_ai.adapters.standard_lifecycle_binding import (
    resolve_standard_project_lifecycle_driver,
)
from literate_ai.adapters.standard_rebuild import (
    FilesystemStandardRebuildError,
    load_previous_component_lock,
)
from literate_ai.cli import main
from literate_ai.projects import ProjectConfigurationStore
from tests.e2e import test_cli_model_free_rebuild as fixture
from tests.support.fixtures_retained_native import author_retained_native_fixture


@unittest.skipUnless(shutil.which("make") and os.name == "posix", "needs POSIX Make")
class StandardRebuildInvalidationTests(unittest.TestCase):
    setUp = fixture.ModelFreeRebuildTests.setUp
    component_label = "litai/samples/hello-component"

    def invoke(self, command, selected, *flags):
        output = io.StringIO()
        with (
            patch.dict(os.environ, self.environment),
            patch(
                "literate_ai.cli.rebuild.resolve_standard_project_lifecycle_driver",
                lambda driver: resolve_standard_project_lifecycle_driver(
                    driver, distribution_observer=lambda: self.distribution
                ),
            ),
        ):
            status = main(
                ["--json", command, str(selected), *flags],
                stdout=output,
                stderr=output,
            )
        return status, json.loads(output.getvalue())

    def rebuild(self, selected, *flags):
        return self.invoke(
            "rebuild",
            selected,
            "--project",
            str(self.project),
            "--allow-host-execution",
            *flags,
        )

    def relock(self, selected, *, oracle_from="hello-component"):
        status, result = self.invoke("lock", selected)
        self.assertEqual(status, 0, result)
        lock = json.loads((selected / "component.lock.json").read_text())
        identity = next(
            node["revision"]["specification_set_identity"]
            for node in lock["nodes"]
            if node["revision"]["coordinate"]["name"] == selected.name
        )
        oracles = self.project / "litai/verification/acceptance"
        value = json.loads((oracles / f"{oracle_from}.json").read_text())
        value["component"] = selected.name
        value["specification_set_identity"] = (
            f"{identity['algorithm']}:{identity['digest']}"
        )
        (oracles / f"{selected.name}.json").write_text(json.dumps(value) + "\n")

    def test_selected_javascript_lock_does_not_discover_independent_elixir_tools(self):
        try:
            discover_node_toolchain({**os.environ, **self.environment})
        except BuildError as exc:
            self.skipTest(f"JavaScript preflight needs Node.js 20+: {exc}")
        js = self.project / self.component_label
        elixir = self.project / "litai/components/unrelated-worker"
        shutil.copytree(js, elixir)
        specification = elixir / "component.md"
        specification.write_text(
            specification.read_text().replace(
                "namespace: example", "namespace: other", 1
            )
        )
        (elixir / "component.lock.json").unlink(missing_ok=True)
        store = ProjectConfigurationStore(self.project)
        current = store.read()
        repository = Path(__file__).resolve().parents[2]
        flavors = self.project / current.definition.flavor_roots[0]
        for name in ("lang-javascript", "lang-elixir", "build-mix"):
            shutil.copytree(
                repository / "flavors" / name, flavors / name, dirs_exist_ok=True
            )
        skills = Path("skills/specification-to-source")
        for name in (
            "javascript-portable-json-application",
            "elixir-portable-application",
            "mix-build-system",
        ):
            shutil.copytree(
                repository / skills / name,
                flavors.parent / skills / name,
                dirs_exist_ok=True,
            )
        store.update(
            current,
            replace(
                current.definition,
                default_flavor_selectors=tuple(
                    selector
                    for selector in current.definition.default_flavor_selectors
                    if not selector.endswith(
                        ("/build-make", "/lang-python", "/package-pip")
                    )
                ),
                component_flavor_selectors={
                    self.component_label: ("+javascript",),
                    elixir.relative_to(self.project).as_posix(): ("+elixir", "+mix"),
                },
            ),
        )
        self.relock(js)
        self.relock(elixir)
        record_project_authority_review(self.project)

        # Run real CLI lock selection, authority, planning, and host-tool projection.
        # Stop before runtime assembly: this test needs no generated host code.
        with (
            patch(
                "literate_ai.adapters.standard_project.discover_elixir_toolchain",
                side_effect=BuildError("fixture.elixir_unavailable", "missing Elixir"),
            ) as elixir_discovery,
            patch(
                "literate_ai.adapters.standard_rebuild.assemble_filesystem_standard_project_runtime",
                side_effect=FilesystemStandardRebuildError(
                    "fixture.projected", "projected"
                ),
            ) as assembled,
        ):
            status, result = self.rebuild(js)
            self.assertNotEqual(status, 0, result)
            self.assertEqual(result["error"]["code"], "fixture.projected")
            elixir_discovery.assert_not_called()
            closure = assembled.call_args.kwargs["toolchain_closure"]
            self.assertEqual(len(closure.contracts), 1)
            status, result = self.rebuild(self.project)
            self.assertNotEqual(status, 0, result)
            self.assertEqual(
                result["error"]["code"], "standard_command.elixir_toolchain_unavailable"
            )
            elixir_discovery.assert_called_once()

    def test_explicit_component_scope_does_not_apply_to_project_receipts(self):
        component = self.project / self.component_label
        candidate = self.root / "candidate.json"
        with patch(
            "literate_ai.cli.rebuild.assemble_filesystem_standard_rebuild_adapter",
            side_effect=FilesystemStandardRebuildError(
                "fixture.composition", "reached"
            ),
        ) as assemble:
            for selected, flags, expected in (
                (component, (), "component"),
                (self.project, (), "project"),
                (component, ("--update-receipt",), "project"),
                (component, ("--candidate-receipt", str(candidate)), "project"),
            ):
                with self.subTest(selected=selected, flags=flags):
                    status, result = self.rebuild(selected, *flags)
                    self.assertNotEqual(status, 0, result)
                    self.assertEqual(result["error"]["code"], "fixture.composition")
                    self.assertEqual(
                        assemble.call_args.kwargs["specification_scope"], expected
                    )
            assemble.reset_mock()
            status, result = self.rebuild(
                component, "--from-accepted-source", "--force-regeneration"
            )
            self.assertNotEqual(status, 0, result)
            self.assertEqual(
                result["error"]["code"], "rebuild.standard_source_mode_conflict"
            )
            assemble.assert_not_called()

    def test_current_exact_admission_wins_over_previous_lock_without_model(self):
        component = self.project / self.component_label
        checkpoints = Path(self.environment["BUILD_DIR"]) / "standard-checkpoints"
        (self.root / "tools/claude").unlink()
        self.environment["CODING_CLI"] = "no-generation-provider"

        def admit(revision):
            source = self.root / f"retained-{revision}"
            with patch.dict(os.environ, self.environment):
                author_retained_native_fixture(self.project, source)
            status, plan = self.rebuild(
                component, "--retained-source", str(source), "--retained-source-plan"
            )
            self.assertEqual(status, 0, plan)
            status, result = self.rebuild(
                component,
                "--retained-source",
                str(source),
                "--authorize-retained-source",
                plan["result"]["authorization_identity"],
            )
            self.assertEqual(status, 0, result)
            (entry,) = result["result"]["source_cache_published_entry_identities"]
            return entry

        with patch(
            "literate_ai.adapters.models.coding_cli.select_coding_cli",
            side_effect=AssertionError(
                "accepted-only rebuild invoked a coding provider"
            ),
        ):
            old_entry = admit("a")
            (head,) = (checkpoints / "lock-snapshots").glob("*.json")
            prior_head = head.read_bytes()
            prior_lock = load_previous_component_lock(checkpoints, self.component_label)
            self.assertIsNotNone(prior_lock)

            specification = component / "component.md"
            original = specification.read_text()
            revised = original.replace("version: 1.0.0", "version: 1.0.1", 1)
            self.assertNotEqual(original, revised)
            specification.write_text(revised)
            self.relock(component)
            record_project_authority_review(self.project)
            current_entry = admit("b")
            current_lock = load_previous_component_lock(
                checkpoints, self.component_label
            )
            self.assertIsNotNone(current_lock)
            self.assertNotEqual(prior_lock.identity, current_lock.identity)
            # Simulate B having been published by a separate verifier using the
            # same source cache, without advancing this receiver's A snapshot.
            head.write_bytes(prior_head)

            status, refused = self.rebuild(
                component,
                "--from-accepted-source",
                "--source-cache-entry",
                old_entry,
            )
            self.assertNotEqual(status, 0, refused)
            self.assertEqual(
                refused["error"]["code"], "source-cache.selection-not-applicable"
            )
            self.assertEqual(head.read_bytes(), prior_head)
            status, result = self.rebuild(
                component,
                "--from-accepted-source",
                "--source-cache-entry",
                current_entry,
            )
            self.assertEqual(status, 0, result)
            self.assertEqual(
                result["result"]["component_lock_identity"], current_lock.identity.uri
            )
            self.assertEqual(
                result["result"]["source_cache_published_entry_identities"], []
            )
