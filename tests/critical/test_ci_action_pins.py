"""Release CI must not change when a third-party action tag moves."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

from literate_ai.compatibility.ova import load_yaml_subset

ROOT = Path(__file__).resolve().parents[2]
USES = re.compile(r"(?m)^\s*(?:-\s*)?uses:\s*([^\n#]+)")
PIN = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+@[0-9a-f]{40}")


class CiActionPinTests(unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        env_patch = mock.patch.dict(os.environ, {"CI_BASE_SHA": "", "CI_HEAD_SHA": ""})
        env_patch.start()
        self.addCleanup(env_patch.stop)

    @staticmethod
    def selector():
        spec = importlib.util.spec_from_file_location(
            "select_ci_profile", ROOT / "scripts/select_ci_profile.py"
        )
        selector = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(selector)
        return selector

    def test_change_scoped_profiles_are_narrow_and_fail_closed(self) -> None:
        selector = self.selector()

        documentation = selector.select_matrix(
            "pull_request",
            "main",
            (
                "README.md",
                "CONTRIBUTING.md",
                "PROJECT.md",
                "docs/user/html-repository-explorer.md",
                "docs/presentations/release/deck.pptx",
            ),
        )["include"]
        self.assertEqual([row["task"] for row in documentation], ["documentation"])

        policy_and_documentation = selector.select_matrix(
            "pull_request",
            "main",
            (
                "README.md",
                ".github/workflows/ci.yml",
                "scripts/select_ci_profile.py",
                "tests/critical/test_ci_action_pins.py",
            ),
        )["include"]
        self.assertEqual(
            [row["task"] for row in policy_and_documentation],
            ["documentation", "ci-policy"],
        )

        elixir = selector.select_matrix(
            "pull_request",
            "main",
            (
                "flavors/build-mix/flavor.md",
                "tests/conformance/test_elixir_mix_qualification.py",
            ),
        )["include"]
        self.assertEqual(
            len([row for row in elixir if row["task"] == "elixir-native"]), 6
        )
        self.assertIn("conformance", {row["task"] for row in elixir})

        for changed_paths in ((), None):
            with self.subTest(changed_paths=changed_paths):
                selected = selector.select_matrix(
                    "pull_request", "main", changed_paths
                )["include"]
                tasks = {row["task"] for row in selected}
                self.assertIn("conformance", tasks)
                self.assertIn("cpp-native", tasks)
                self.assertIn("elixir-native", tasks)
                self.assertIn("rust-native", tasks)
                self.assertEqual(
                    len([row for row in selected if row["task"] == "elixir-native"]), 6
                )
                self.assertTrue(
                    selector.select_freebsd_acl("pull_request", "main", changed_paths)
                )

        # Recognized core path runs Tier 1 fast core only (sharded Linux 3.11 +
        # Linux sample-composition), without non-core ecosystems or OS cells.
        core_selected = selector.select_matrix(
            "pull_request", "main", ("src/literate_ai/cli/render.py",)
        )["include"]
        self.assertEqual(
            [row["task"] for row in core_selected],
            ["sample-composition", "conformance", "conformance"],
        )
        self.assertEqual({row["os"] for row in core_selected}, {"ubuntu-latest"})
        self.assertEqual({row.get("tier") for row in core_selected}, {1})
        self.assertFalse(
            selector.select_freebsd_acl(
                "pull_request", "main", ("src/literate_ai/cli/render.py",)
            )
        )

        full = selector.select_matrix("push", "", ("README.md",))["include"]
        self.assertTrue(full)
        self.assertNotIn("scoped", {key for row in full for key in row})

        self.assertFalse(
            selector.select_freebsd_acl(
                "pull_request", "main", ("README.md", "docs/user/guide.md")
            )
        )
        self.assertFalse(
            selector.select_freebsd_acl(
                "pull_request", "main", ("src/literate_ai/cli/render.py",)
            )
        )
        self.assertTrue(
            selector.select_freebsd_acl(
                "pull_request",
                "main",
                ("src/literate_ai/adapters/retained_posix_acl.py",),
            )
        )
        self.assertTrue(selector.select_freebsd_acl("pull_request", "main", None))
        self.assertTrue(
            selector.select_freebsd_acl("pull_request", "release/1.3.x", ("README.md",))
        )
        self.assertTrue(selector.select_freebsd_acl("push", "", ("README.md",)))

    def test_conference_publication_changes_scope_without_hiding_product_code(
        self,
    ) -> None:
        selector = self.selector()
        paths = (
            "README.md",
            "labs/README.md",
            "docs/conference/attendee-setup.md",
            "scripts/build_conference_site.mjs",
            "scripts/verify_conference_browser.mjs",
            "verification/1.3.1-release-publication.json",
            "verification/1.3.1-windows-qualification-exception.json",
        )
        for event, ref in (("pull_request", "main"), ("push", "refs/heads/main")):
            with self.subTest(event=event):
                rows = selector.select_matrix(event, ref, paths)["include"]
                self.assertEqual([row["task"] for row in rows], ["documentation"])
                self.assertFalse(selector.select_full_qualification(event, ref, paths))
                self.assertFalse(selector.select_freebsd_acl(event, ref, paths))
                for product in (
                    "src/literate_ai/cli.py",
                    "verification/another-release.json",
                ):
                    mixed = paths + (product,)
                    rows_mixed = selector.select_matrix(event, ref, mixed)["include"]
                    tasks = {row["task"] for row in rows_mixed}
                    self.assertIn("conformance", tasks)
                    self.assertNotIn("documentation", tasks)
                    if product == "verification/another-release.json":
                        # Unmapped path fails closed to full Tier 2.
                        self.assertIn("cpp-native", tasks)
                        self.assertIn("elixir-native", tasks)
                        self.assertIn("rust-native", tasks)
                        self.assertTrue(selector.select_freebsd_acl(event, ref, mixed))

    def test_only_documentation_root_manifest_changes_are_documentation_scope(self):
        selector = self.selector()
        before = {
            "project_id": "test",
            "documentation_roots": ["docs", "labs"],
            "component_roots": ["components"],
        }
        after = {**before, "documentation_roots": ["docs"]}
        with mock.patch.dict(
            selector.os.environ, {"CI_BASE_SHA": "base", "CI_HEAD_SHA": "head"}
        ):
            for proposed, expected in (
                (after, "documentation"),
                ({**after, "component_roots": ["different"]}, "core"),
                ({**after, "project_id": "other"}, "core"),
                ({**after, "documentation_roots": []}, "core"),
                (before, "core"),
            ):
                with (
                    self.subTest(proposed=proposed),
                    mock.patch.object(selector.subprocess, "run") as run,
                ):
                    run.side_effect = [
                        mock.Mock(returncode=0, stdout=json.dumps(m).encode())
                        for m in (before, proposed)
                    ]
                    self.assertEqual(selector._scope("literate.project.json"), expected)
            with mock.patch.object(
                selector.subprocess, "run", side_effect=OSError("unavailable")
            ):
                self.assertEqual(selector._scope("literate.project.json"), "core")
            for malformed in (
                b"{",
                b"[]",
                b'{"documentation_roots":["docs"],"project_id":"a","project_id":"b"}',
            ):
                with (
                    self.subTest(malformed=malformed),
                    mock.patch.object(selector.subprocess, "run") as run,
                ):
                    run.side_effect = [
                        mock.Mock(returncode=0, stdout=json.dumps(before).encode()),
                        mock.Mock(returncode=0, stdout=malformed),
                    ]
                    self.assertEqual(selector._scope("literate.project.json"), "core")
        with mock.patch.dict(
            selector.os.environ, {"CI_BASE_SHA": "", "CI_HEAD_SHA": ""}
        ):
            self.assertEqual(selector._scope("literate.project.json"), "core")

    def test_lab_changes_select_browser_checks_and_keep_product_changes_broad(self):
        selector = self.selector()
        paths = ("labs/00-grumpy-counter/main.js", "labs/scripts/test_lab_media.cjs")
        for event, ref in (("pull_request", "main"), ("push", "refs/heads/main")):
            rows = selector.select_matrix(event, ref, paths)["include"]
            self.assertEqual([r["task"] for r in rows], ["labs"])
            self.assertFalse(selector.select_full_qualification(event, ref, paths))
            mixed = paths + ("src/literate_ai/cli.py",)
            self.assertIn(
                "conformance",
                {
                    r["task"]
                    for r in selector.select_matrix(event, ref, mixed)["include"]
                },
            )
        workflow = load_yaml_subset((ROOT / ".github/workflows/ci.yml").read_text())
        steps = [
            s
            for s in workflow["jobs"]["checks"]["steps"]
            if s.get("if") == "matrix.task == 'labs'"
        ]
        text = json.dumps(steps)
        self.assertIn("test_labs_browser.cjs", text)
        self.assertIn("test_lab_media.cjs", text)
        self.assertNotIn("make validate", text)
        self.assertNotIn("wheel-check", text)

    def test_scoped_workflow_steps_do_not_requalify_unchanged_freebsd_job(self):
        selector = self.selector()
        # CI selector tests run in ci-policy; the actual native fixture still
        # requires its target probe.
        self.assertFalse(
            selector.select_freebsd_acl(
                "pull_request", "main", ("tests/critical/test_ci_action_pins.py",)
            )
        )
        self.assertTrue(
            selector.select_freebsd_acl(
                "pull_request", "main", ("tests/critical/test_retained_posix_acl.py",)
            )
        )
        before = (
            "jobs:\n  profile:\n    runs-on: ubuntu-latest\n"
            "  checks:\n    steps:\n      - name: Docs\n"
            "        if: matrix.task == 'documentation'\n        run: old-check\n"
            "  freebsd-posix-acl:\n    runs-on: ubuntu-latest\n"
        )
        scoped = before.replace("run: old-check", "run: new-check")
        for after, expected in (
            (scoped, False),
            (before, True),
            ("permissions:\n  contents: write\n" + scoped, True),
            (
                scoped.replace(
                    "run: new-check", "run: new-check\n        env: &shared {}"
                ),
                True,
            ),
            (
                scoped.replace(
                    "  freebsd-posix-acl:\n    runs-on: ubuntu-latest",
                    "  freebsd-posix-acl:\n    runs-on: different",
                ),
                True,
            ),
            (
                scoped.replace(
                    "  profile:\n    runs-on: ubuntu-latest",
                    "  profile:\n    runs-on: different",
                ),
                True,
            ),
        ):
            with (
                self.subTest(after=after),
                mock.patch.dict(
                    selector.os.environ, {"CI_BASE_SHA": "base", "CI_HEAD_SHA": "head"}
                ),
                mock.patch.object(selector.subprocess, "run") as run,
            ):
                run.side_effect = [
                    mock.Mock(returncode=0, stdout=t.encode()) for t in (before, after)
                ]
                self.assertEqual(
                    selector.select_freebsd_acl(
                        "pull_request", "main", (".github/workflows/ci.yml",)
                    ),
                    expected,
                )
        with mock.patch.dict(
            selector.os.environ, {"CI_BASE_SHA": "", "CI_HEAD_SHA": ""}
        ):
            self.assertTrue(
                selector.select_freebsd_acl(
                    "pull_request", "main", (".github/workflows/ci.yml",)
                )
            )

    def test_default_branch_pushes_scope_docs_but_preserve_qualification(self) -> None:
        selector = self.selector()
        for paths, tasks in (
            (("README.md", "docs/conference/README.md"), ["documentation"]),
            (
                ("docs/README.md", "scripts/select_ci_profile.py"),
                ["documentation", "ci-policy"],
            ),
        ):
            with self.subTest(paths=paths):
                selected = selector.select_matrix("push", "refs/heads/main", paths)
                self.assertEqual([row["task"] for row in selected["include"]], tasks)
                self.assertFalse(
                    selector.select_freebsd_acl("push", "refs/heads/main", paths)
                )
                self.assertFalse(
                    selector.select_full_qualification("push", "refs/heads/main", paths)
                )

        # Tier 3 full qualification remains mandatory for release refs, tags,
        # scheduled runs, default manual dispatches, and missing push diffs.
        for event, ref, paths in (
            ("push", "refs/heads/main", None),
            ("push", "refs/heads/main", ()),
            ("push", "refs/heads/release/1.3.x", ("README.md",)),
            ("push", "refs/heads/release/1.5.x", ("src/literate_ai/cli.py",)),
            ("pull_request", "release/1.5.x", ("README.md",)),
            ("push", "refs/tags/v1.3.1", ("README.md",)),
            ("workflow_dispatch", "refs/heads/main", ("README.md",)),
            ("schedule", "refs/heads/main", None),
        ):
            with self.subTest(event=event, ref=ref, paths=paths):
                rows = selector.select_matrix(event, ref, paths)["include"]
                self.assertTrue(rows)
                self.assertTrue(all("scoped" not in row for row in rows))
                self.assertEqual(
                    len([row for row in rows if row["task"] == "elixir-native"]), 6
                )
                self.assertEqual(
                    len([row for row in rows if row["task"] == "cpp-native"]), 2
                )
                self.assertEqual(
                    len([row for row in rows if row["task"] == "rust-native"]), 2
                )
                self.assertTrue(selector.select_freebsd_acl(event, ref, paths))
                self.assertTrue(selector.select_full_qualification(event, ref, paths))

        # Core main push runs Tier 1 fast core (not full 25-job Tier 3).
        core_main = selector.select_matrix(
            "push", "refs/heads/main", ("README.md", "src/literate_ai/cli.py")
        )["include"]
        self.assertEqual(
            [row["task"] for row in core_main],
            ["sample-composition", "conformance", "conformance"],
        )
        self.assertFalse(
            selector.select_full_qualification(
                "push", "refs/heads/main", ("README.md", "src/literate_ai/cli.py")
            )
        )
        self.assertFalse(
            selector.select_freebsd_acl(
                "push", "refs/heads/main", ("README.md", "src/literate_ai/cli.py")
            )
        )

        # Unmapped paths on PR or main push fail closed to full Tier 2.
        for event, ref in (("pull_request", "main"), ("push", "refs/heads/main")):
            for unknown_paths in (
                ("unclassified-input",),
                ("verification/current.json",),
                ("flavors/lang-unknown/flavor.md",),
            ):
                with self.subTest(event=event, unknown_paths=unknown_paths):
                    rows = selector.select_matrix(event, ref, unknown_paths)["include"]
                    tasks = {row["task"] for row in rows}
                    self.assertIn("conformance", tasks)
                    self.assertEqual(
                        len([row for row in rows if row["task"] == "cpp-native"]), 2
                    )
                    self.assertEqual(
                        len([row for row in rows if row["task"] == "elixir-native"]), 6
                    )
                    self.assertEqual(
                        len([row for row in rows if row["task"] == "rust-native"]), 2
                    )
                    self.assertIn("platform-smoke", tasks)
                    self.assertTrue(
                        selector.select_freebsd_acl(event, ref, unknown_paths)
                    )
                    self.assertFalse(
                        selector.select_full_qualification(event, ref, unknown_paths)
                    )

        self.assertTrue(
            selector.select_freebsd_acl(
                "push", "refs/heads/main", (".github/workflows/ci.yml",)
            )
        )

    def test_full_qualification_omits_platform_smoke_already_in_native_shards(
        self,
    ) -> None:
        selector = self.selector()
        paths = ("src/literate_ai/cli.py",)
        full = selector.select_matrix("push", "refs/heads/release/1.5.x", paths)[
            "include"
        ]
        tasks = {row["task"] for row in full}
        self.assertNotIn("platform-smoke", tasks)
        self.assertIn("windows-tests", tasks)
        self.assertIn("conformance", tasks)
        self.assertTrue(
            selector.select_full_qualification(
                "push", "refs/heads/release/1.5.x", paths
            )
        )
        # Non-core OS edit triggers platform-smoke in Tier 2, while core edit does not.
        core_pull = selector.select_matrix("pull_request", "main", paths)["include"]
        self.assertNotIn("platform-smoke", {row["task"] for row in core_pull})
        os_pull = selector.select_matrix(
            "pull_request",
            "main",
            ("flavors/os-macos/flavor.md", "flavors/os-windows/flavor.md"),
        )["include"]
        self.assertEqual(
            len([row for row in os_pull if row["task"] == "platform-smoke"]), 2
        )
        workflow = (ROOT / ".github/workflows/ci.yml").read_text()
        for module in (
            "tests.critical.test_host_install",
            "tests.critical.test_host_self_update",
            "tests.e2e.test_cli_build_identity",
            "tests.critical.test_guarded_builder.GuardedCppBuilderTests",
        ):
            self.assertIn(module, workflow)
        self.assertIn("tests/critical", workflow)
        self.assertIn("tests/e2e", workflow)

    def test_fixture_only_changes_receive_three_native_scoped_cells(self):
        selector = self.selector()
        paths = (
            "tests/critical/test_roadmap_dependencies.py",
            "tests/critical/test_retained_posix_acl.py",
            "verification/windows-portable-fixtures-qualification.json",
            "docs/roadmap/active-work.md",
        )
        for event, ref in (("pull_request", "main"), ("push", "refs/heads/main")):
            with self.subTest(event=event):
                rows = selector.select_matrix(event, ref, paths)["include"]
                fixtures = [r for r in rows if r["task"] == "qualification-fixtures"]
                self.assertEqual(len(fixtures), 3)
                self.assertEqual(
                    {r["os"] for r in fixtures},
                    {
                        "windows-latest",
                        "macos-latest",
                        "ubuntu-latest",
                    },
                )
                self.assertTrue(all(r.get("scoped") for r in rows))
                self.assertFalse(selector.select_full_qualification(event, ref, paths))
                self.assertTrue(selector.select_freebsd_acl(event, ref, paths))
        for event, ref in (
            ("push", "refs/heads/release/1.3.x"),
            ("pull_request", "release/1.3.x"),
            ("workflow_dispatch", "refs/heads/main"),
        ):
            with self.subTest(event=event, ref=ref):
                rows = selector.select_matrix(event, ref, paths)["include"]
                self.assertTrue(all("scoped" not in r for r in rows))
                self.assertTrue(selector.select_full_qualification(event, ref, paths))

    def test_product_prs_retain_normal_cells_and_changed_fixture_cells(self):
        selector = self.selector()
        rows = selector.select_matrix(
            "pull_request",
            "main",
            (
                "src/literate_ai/application/roadmap_dependencies.py",
                "tests/critical/test_roadmap_dependencies.py",
            ),
        )["include"]
        self.assertIn("conformance", {r["task"] for r in rows})
        self.assertEqual(sum(r["task"] == "qualification-fixtures" for r in rows), 3)

    def test_native_sdk_harness_changes_select_policy_checks_not_product_builds(self):
        selector = self.selector()
        paths = (
            ".github/workflows/native-sdk-qualification.yml",
            ".github/qualifications/native_sdk/qualify_public_sdk.py",
            ".github/qualifications/native_sdk/source_transport.py",
            ".github/qualifications/native_sdk/run_cell.py",
            ".github/qualifications/native_sdk/collect_results.py",
            "tests/critical/test_native_sdk_qualification_harness.py",
            "verification/freebsd-native-sdk-qualification.json",
        )
        for event, ref in (("pull_request", "main"), ("push", "refs/heads/main")):
            with self.subTest(event=event):
                self.assertEqual(
                    [
                        r["task"]
                        for r in selector.select_matrix(event, ref, paths)["include"]
                    ],
                    ["ci-policy"],
                )
                self.assertFalse(selector.select_full_qualification(event, ref, paths))
        self.assertTrue(
            selector.select_full_qualification(
                "push",
                "refs/heads/release/1.3.x",
                paths,
            )
        )

    def test_push_diff_uses_both_endpoints_and_unknown_diff_fails_closed(self) -> None:
        selector = self.selector()
        with mock.patch.object(selector.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=0, stdout=b"README.md\0")
            self.assertEqual(
                selector._changed_paths("before", "after", push=True), ("README.md",)
            )
            self.assertEqual(run.call_args.args[0][-2:], ("before", "after"))
            selector._changed_paths("before", "after")
            self.assertEqual(run.call_args.args[0][-1], "before...after")
            run.return_value = mock.Mock(returncode=128, stdout=b"")
            self.assertIsNone(selector._changed_paths("before", "after", push=True))
            run.side_effect = selector.subprocess.TimeoutExpired("git", 30)
            self.assertIsNone(selector._changed_paths("before", "after", push=True))
            run.side_effect = OSError("git unavailable")
            self.assertIsNone(selector._changed_paths("before", "after", push=True))
            run.side_effect = None
            run.return_value = mock.Mock(returncode=0, stdout=b"\xff\0")
            self.assertIsNone(selector._changed_paths("before", "after", push=True))
            run.reset_mock()
            self.assertIsNone(selector._changed_paths("", "after", push=True))
            run.assert_not_called()

    def test_workflow_runs_only_the_checks_owned_by_each_scoped_profile(self) -> None:
        workflow = load_yaml_subset((ROOT / ".github/workflows/ci.yml").read_text())
        profile = workflow["jobs"]["profile"]["steps"][-1]
        self.assertEqual(
            profile["env"]["CI_BASE_REF"], "${{ github.base_ref || github.ref }}"
        )
        self.assertEqual(
            profile["env"]["CI_BASE_SHA"],
            "${{ github.event.pull_request.base.sha || github.event.before }}",
        )
        self.assertEqual(
            profile["env"]["CI_HEAD_SHA"],
            "${{ github.event.pull_request.head.sha || github.sha }}",
        )
        freebsd = workflow["jobs"]["freebsd-posix-acl"]
        self.assertEqual(freebsd["needs"], "profile")
        self.assertEqual(freebsd["if"], "needs.profile.outputs.freebsd_acl == 'true'")
        macos = workflow["jobs"]["macos-qualification"]
        # Receipt discovery is an ordering dependency only. The profile output
        # still decides whether qualification runs, and the discovery result is
        # not consulted.
        self.assertEqual(
            macos["needs"], ["profile", "receipt-evidence-discovery-macos"]
        )
        self.assertIn(
            "needs.profile.outputs.full_qualification == 'true'",
            macos["if"],
        )
        self.assertNotIn("receipt-evidence-discovery-macos", macos["if"])
        steps = workflow["jobs"]["checks"]["steps"]
        documentation_steps = [
            step for step in steps if step.get("if") == "matrix.task == 'documentation'"
        ]
        policy_steps = [
            step for step in steps if step.get("if") == "matrix.task == 'ci-policy'"
        ]
        self.assertTrue(documentation_steps)
        self.assertTrue(policy_steps)
        documentation_text = json.dumps(documentation_steps)
        self.assertIn("documentation-check", documentation_text)
        self.assertIn("public-export-check", documentation_text)
        self.assertIn("test_roadmap_goal_gate", documentation_text)
        policy_text = json.dumps(policy_steps)
        self.assertIn("tests.critical.test_ci_action_pins", policy_text)
        self.assertNotIn("make validate", documentation_text + policy_text)
        self.assertNotIn("wheel-check", documentation_text + policy_text)

    def test_windows_native_receiver_runs_once_without_xdist_contention(self) -> None:
        workflow = load_yaml_subset((ROOT / ".github/workflows/ci.yml").read_text())
        steps = workflow["jobs"]["checks"]["steps"]
        shard = next(
            step for step in steps if step.get("name") == "Run this shard's tests"
        )
        receiver = next(
            step
            for step in steps
            if step.get("name")
            == "Qualify the native receiver without xdist contention"
        )
        upload = next(
            step
            for step in steps
            if step.get("name") == "Upload the profiling trace and hotspot report"
        )
        test_id = (
            "tests/smoke/test_remote_standard_toolchains.py::"
            "RemoteStandardToolchainTests::"
            "test_actual_admitted_receiver_supplies_discovery_and_live_profile_guard"
        )
        self.assertIn(f"--deselect={test_id}", shard["run"])
        self.assertEqual(
            receiver["if"], "matrix.task == 'windows-tests' && matrix.group == 3"
        )
        self.assertEqual(receiver["timeout-minutes"], 45)
        self.assertIn("-o addopts=''", receiver["run"])
        self.assertIn(test_id, receiver["run"])
        self.assertIn(
            "profile-${{ matrix.group }}-receiver.ndjson", upload["with"]["path"]
        )
        self.assertLess(steps.index(shard), steps.index(receiver))
        self.assertLess(steps.index(receiver), steps.index(upload))

    def test_all_external_actions_use_full_commit_ids(self) -> None:
        references = []
        for path in sorted((ROOT / ".github/workflows").glob("*.y*ml")):
            for match in USES.finditer(path.read_text()):
                reference = match[1].strip().strip("\"'")
                if reference.startswith("./"):
                    continue
                references.append(reference)
                with self.subTest(workflow=path.name, reference=reference):
                    self.assertRegex(reference, "^" + PIN.pattern + "$")
        self.assertTrue(references, "pin check must inspect actual action references")

    def test_policy_rejects_tags_short_hashes_and_expressions(self) -> None:
        for reference in (
            "actions/checkout@v6",
            "actions/checkout@abcdef0",
            "${{ matrix.action }}",
        ):
            self.assertIsNone(PIN.fullmatch(reference))

    def test_elixir_matrix_requires_explicit_hex_and_unskipped_native_mix(self):
        workflow = load_yaml_subset((ROOT / ".github/workflows/ci.yml").read_text())
        all_steps = workflow["jobs"]["checks"]["steps"]
        steps = [
            step
            for step in all_steps
            if str(step.get("if", "")).startswith("matrix.task == 'elixir-native'")
        ]
        for step in all_steps:
            text = json.dumps(step)
            if any(
                marker in text
                for marker in ("elixir", "setup-beam", "LITAI_HEX", "Hex")
            ):
                with self.subTest(step=step.get("name") or step.get("uses")):
                    self.assertIn(step, steps, "Elixir steps stay in Elixir cells")
        stage = next(
            step for step in steps if "stage_elixir_hex.py" in step.get("run", "")
        )
        native = next(step for step in steps if "--junitxml=" in step.get("run", ""))
        self.assertLess(steps.index(stage), steps.index(native))
        self.assertIn("${{ matrix.hex_args }}", stage["run"])
        self.assertEqual(
            native["env"]["LITAI_ELIXIR_EXPECT_OTP"], "${{ matrix.otp_major }}"
        )
        rows = json.loads((ROOT / ".github/ci-matrix.json").read_text())
        elixir_rows = [row for row in rows if row["task"] == "elixir-native"]
        self.assertEqual(len(elixir_rows), 6)
        self.assertEqual(
            {(row["os"].split("-")[0], row["elixir"]) for row in elixir_rows},
            {
                (os_name, version)
                for os_name in ("ubuntu", "macos", "windows")
                for version in ("1.18.0", "1.20.4")
            },
        )
        for row in elixir_rows:
            self.assertEqual(row["otp_major"], row["otp"].split(".")[0])
            self.assertEqual(
                row["hex_args"],
                "--build-from-source" if row["otp_major"] == "29" else "",
            )
        selector = self.selector()
        # Core PRs do not run Elixir cells; missing diff fails closed to all 6.
        core_selected = selector.select_matrix(
            "pull_request", "main", ("src/literate_ai/cli/render.py",)
        )["include"]
        self.assertEqual(
            [row for row in core_selected if row["task"] == "elixir-native"], []
        )
        missing_diff = selector.select_matrix("pull_request", "main")["include"]
        self.assertEqual(
            [row for row in missing_diff if row["task"] == "elixir-native"],
            elixir_rows,
            "missing PR diff fails closed to full Tier 2 including all 6 Elixir cells",
        )

        for event, base in (("pull_request", "release/1.2"), ("push", "")):
            with self.subTest(event=event, base=base):
                selected = selector.select_matrix(event, base)["include"]
                self.assertEqual(
                    [row for row in selected if row["task"] == "elixir-native"],
                    elixir_rows,
                    "release qualification runs every native Elixir cell",
                )
        self.assertEqual(native["env"]["LITERATE_AI_ELIXIR_MIX_QUALIFICATION"], "1")
        self.assertEqual(native["env"]["LITERATE_AI_ELIXIR_BUILD_SYSTEMS"], "1")
        self.assertEqual(
            native["env"]["LITAI_HEX_EBIN"],
            "${{ github.workspace }}/_build/elixir/hex/hex-2.5.1/ebin",
        )
        self.assertIn("test_elixir_mix_qualification.py", native["run"])
        self.assertIn("test_elixir_mix_graph_qualification.py", native["run"])
        self.assertIn("test_elixir_mix_shared_qualification.py", native["run"])
        self.assertIn("-o addopts=''", native["run"])
        gate = next(step for step in steps if step.get("shell") == "python")
        probe = compile(gate["run"], "ci.yml:elixir-native-gate", "exec")
        for counts, accepted in (
            ((18, 0, 0, 0), True),
            ((18, 0, 0, 1), False),
            ((17, 0, 0, 0), False),
            ((18, 1, 0, 0), False),
            ((18, 0, 1, 0), False),
        ):
            root = ET.Element("testsuites")
            suite = ET.SubElement(
                root,
                "testsuite",
                dict(
                    zip(
                        ("tests", "failures", "errors", "skipped"),
                        map(str, counts),
                        strict=True,
                    )
                ),
            )
            for index in range(counts[0]):
                ET.SubElement(suite, "testcase", {"name": f"fixture-{index}"})
            with (
                self.subTest(counts=counts),
                mock.patch.object(ET, "parse", return_value=ET.ElementTree(root)),
                mock.patch("builtins.print"),
            ):
                if accepted:
                    exec(probe, {})
                else:
                    with self.assertRaises(SystemExit):
                        exec(probe, {})

    def test_tier2_ecosystem_edits_trigger_full_pack_matrix(self) -> None:
        selector = self.selector()
        cases = (
            (
                "cpp",
                ("flavors/lang-cpp/flavor.md",),
                {"cpp-native": 2, "elixir-native": 0, "rust-native": 0},
                False,
            ),
            (
                "cpp-sample",
                ("samples/cpp-bazel-hello/README.md",),
                {"cpp-native": 2, "elixir-native": 0, "rust-native": 0},
                False,
            ),
            (
                "elixir",
                ("flavors/lang-elixir/flavor.md",),
                {"cpp-native": 0, "elixir-native": 6, "rust-native": 0},
                False,
            ),
            (
                "elixir-script",
                ("scripts/stage_elixir_hex.py",),
                {"cpp-native": 0, "elixir-native": 6, "rust-native": 0},
                False,
            ),
            (
                "rust",
                ("flavors/lang-rust/flavor.md",),
                {"cpp-native": 0, "elixir-native": 0, "rust-native": 2},
                False,
            ),
            (
                "rust-test",
                ("tests/critical/test_rust_cargo_qualification.py",),
                {"cpp-native": 0, "elixir-native": 0, "rust-native": 2},
                False,
            ),
            (
                "macos",
                ("flavors/os-macos/flavor.md",),
                {"cpp-native": 0, "elixir-native": 0, "rust-native": 0},
                False,
            ),
            (
                "windows",
                ("flavors/os-windows/flavor.md",),
                {"cpp-native": 0, "elixir-native": 0, "rust-native": 0},
                False,
            ),
            (
                "freebsd",
                ("flavors/os-freebsd/flavor.md",),
                {"cpp-native": 0, "elixir-native": 0, "rust-native": 0},
                True,
            ),
            (
                "cpp+rust",
                (
                    "flavors/lang-cpp/flavor.md",
                    "samples/rust-cargo-hello/Cargo.toml",
                ),
                {"cpp-native": 2, "elixir-native": 0, "rust-native": 2},
                False,
            ),
        )
        for label, paths, expected_counts, expect_freebsd in cases:
            for event, ref in (("pull_request", "main"), ("push", "refs/heads/main")):
                with self.subTest(label=label, event=event):
                    rows = selector.select_matrix(event, ref, paths)["include"]
                    self.assertEqual(
                        len([row for row in rows if row["task"] == "conformance"]), 2
                    )
                    for task, count in expected_counts.items():
                        self.assertEqual(
                            len([row for row in rows if row["task"] == task]),
                            count,
                            f"{label} on {event} expected {count} {task} cells",
                        )
                    if label == "macos":
                        self.assertEqual(
                            len([row for row in rows if row["os"] == "macos-latest"]), 2
                        )
                        self.assertEqual(
                            len([row for row in rows if row["os"] == "windows-latest"]),
                            0,
                        )
                    if label == "windows":
                        self.assertEqual(
                            len([row for row in rows if row["os"] == "windows-latest"]),
                            2,
                        )
                        self.assertEqual(
                            len([row for row in rows if row["os"] == "macos-latest"]), 0
                        )
                    self.assertEqual(
                        selector.select_freebsd_acl(event, ref, paths), expect_freebsd
                    )
                    self.assertFalse(
                        selector.select_full_qualification(event, ref, paths)
                    )

    def test_manual_dispatch_and_scheduled_tier_controls(self) -> None:
        selector = self.selector()
        # Default workflow_dispatch runs Tier 3 full qualification.
        profile = selector.classify_profile("workflow_dispatch", "refs/heads/main", ())
        self.assertEqual(profile["tier"], "tier-3")
        self.assertTrue(profile["full_qualification"])
        self.assertTrue(profile["freebsd_acl"])

        # Scheduled runs enforce Tier 3 full qualification.
        sched = selector.classify_profile("schedule", "refs/heads/main", None)
        self.assertEqual(sched["tier"], "tier-3")
        self.assertTrue(sched["full_qualification"])
        self.assertTrue(sched["freebsd_acl"])

        # Explicit Tier 1 dispatch runs only Tier 1 core jobs.
        t1_rows = selector.select_matrix(
            "workflow_dispatch", "refs/heads/main", (), dispatch_tier="tier-1"
        )["include"]
        self.assertEqual({row.get("tier") for row in t1_rows}, {1})
        self.assertFalse(
            selector.select_full_qualification(
                "workflow_dispatch", "refs/heads/main", (), dispatch_tier="tier-1"
            )
        )

        # Explicit Tier 2 dispatch with named packs selects Tier 1 + those packs.
        t2_rows = selector.select_matrix(
            "workflow_dispatch",
            "refs/heads/main",
            (),
            dispatch_tier="tier-2",
            dispatch_packs="cpp,rust",
        )["include"]
        self.assertEqual(
            len([row for row in t2_rows if row["task"] == "cpp-native"]), 2
        )
        self.assertEqual(
            len([row for row in t2_rows if row["task"] == "rust-native"]), 2
        )
        self.assertEqual(
            len([row for row in t2_rows if row["task"] == "elixir-native"]), 0
        )

        # Unknown dispatch pack fails closed to full Tier 2 (all packs + FreeBSD).
        unknown_pack = selector.classify_profile(
            "workflow_dispatch",
            "refs/heads/main",
            (),
            dispatch_tier="tier-2",
            dispatch_packs="not-a-real-pack",
        )
        self.assertEqual(unknown_pack["tier"], "tier-2")
        self.assertEqual(unknown_pack["matrix_packs"], selector.ALL_MATRIX_PACKS)
        self.assertTrue(unknown_pack["freebsd_acl"])

        # Unknown dispatch tier fails closed to Tier 3.
        unknown_tier = selector.classify_profile(
            "workflow_dispatch",
            "refs/heads/main",
            (),
            dispatch_tier="invalid-tier",
        )
        self.assertEqual(unknown_tier["tier"], "tier-3")
        self.assertTrue(unknown_tier["full_qualification"])

    def test_linux_conformance_shards_cover_full_unittest_suite_without_overlap(
        self,
    ) -> None:
        rows = json.loads((ROOT / ".github/ci-matrix.json").read_text())
        linux_shards = [
            row
            for row in rows
            if row["task"] == "conformance"
            and row["os"] == "ubuntu-latest"
            and row["python"] == "3.11"
        ]
        self.assertEqual(len(linux_shards), 2)
        by_shard = {row["shard"]: row for row in linux_shards}
        self.assertEqual(set(by_shard), {"fast-core", "slow-integration"})
        self.assertEqual(by_shard["fast-core"]["tier"], 1)
        self.assertEqual(by_shard["slow-integration"]["tier"], 1)
        self.assertLessEqual(by_shard["fast-core"]["budget_minutes"], 20)
        self.assertLessEqual(by_shard["slow-integration"]["budget_minutes"], 30)
        self.assertNotEqual(by_shard["fast-core"].get("gates"), "tests")
        self.assertEqual(by_shard["slow-integration"].get("gates"), "tests")

        def collect_ids(suite: unittest.TestSuite) -> list[str]:
            found: list[str] = []
            for item in suite:
                if isinstance(item, unittest.TestSuite):
                    found.extend(collect_ids(item))
                else:
                    found.append(item.id())
            return found

        loader = unittest.TestLoader()
        full_ids = set(
            collect_ids(loader.discover(str(ROOT / "tests"), pattern="test*.py"))
        )
        self.assertTrue(full_ids)

        seen: list[str] = []
        for shard_name in ("fast-core", "slow-integration"):
            patterns = by_shard[shard_name]["test_patterns"].split()
            self.assertTrue(patterns)
            for pattern in patterns:
                matched = collect_ids(
                    unittest.TestLoader().discover(str(ROOT / "tests"), pattern=pattern)
                )
                self.assertTrue(
                    matched,
                    f"conformance shard {shard_name!r} pattern "
                    f"{pattern!r} matched 0 tests",
                )
                seen.extend(matched)

        self.assertEqual(
            len(seen),
            len(set(seen)),
            "conformance shards must not run duplicate tests across patterns",
        )
        self.assertEqual(
            full_ids - set(seen),
            set(),
            "conformance shards must cover 100% of unittest tests "
            "with zero dropped cases",
        )
        self.assertEqual(set(seen) - full_ids, set())

        # Also prove rust-native patterns match real tests.
        rust_rows = [row for row in rows if row["task"] == "rust-native"]
        self.assertEqual(len(rust_rows), 2)
        for pattern in rust_rows[0]["test_patterns"].split():
            matched = collect_ids(
                unittest.TestLoader().discover(str(ROOT / "tests"), pattern=pattern)
            )
            self.assertTrue(matched, f"rust-native pattern {pattern!r} matched 0 tests")

    def test_ci_workflow_exposes_tiered_dispatch_schedule_and_shard_artifacts(
        self,
    ) -> None:
        workflow_text = (ROOT / ".github/workflows/ci.yml").read_text()
        workflow = load_yaml_subset(workflow_text)
        triggers = workflow["on"]
        self.assertIn("schedule", triggers)
        dispatch_inputs = triggers["workflow_dispatch"]["inputs"]
        self.assertIn("tier", dispatch_inputs)
        self.assertIn("packs", dispatch_inputs)
        profile_outputs = workflow["jobs"]["profile"]["outputs"]
        self.assertIn("tier", profile_outputs)
        self.assertIn("packs", profile_outputs)
        self.assertIn(
            "release-evidence-${{ matrix.os }}-"
            "${{ matrix.python }}-g${{ matrix.group }}",
            workflow_text,
        )
        self.assertIn("matrix.task == 'rust-native'", workflow_text)

    def test_ci_workflow_caches_mermaid_renders_and_enforces_tier3_full_docs(
        self,
    ) -> None:
        workflow_text = (ROOT / ".github/workflows/ci.yml").read_text()
        workflow = load_yaml_subset(workflow_text)
        checks_steps = workflow["jobs"]["checks"]["steps"]
        cache_steps = [
            step
            for step in checks_steps
            if str(step.get("uses", "")).startswith("actions/cache@")
        ]
        self.assertEqual(len(cache_steps), 3)
        for step in cache_steps:
            self.assertRegex(
                step["uses"].strip(),
                r"^actions/cache@[0-9a-f]{40}$",
            )
            self.assertEqual(step["with"]["path"], "_build/cache/mermaid")
            self.assertIn(
                "hashFiles('tools/documentation/package-lock.json')",
                step["with"]["key"],
            )
        cache_ifs = {step.get("if") for step in cache_steps}
        self.assertEqual(
            cache_ifs,
            {
                "matrix.task == 'documentation'",
                "matrix.task == 'conformance' && matrix.gates != 'tests'",
                "matrix.task == 'windows-gates'",
            },
        )
        conformance_step = next(
            step for step in checks_steps if step.get("name") == "Run conformance gates"
        )
        self.assertIn(
            "needs.profile.outputs.full_qualification == 'true'",
            conformance_step["env"]["LITAI_DOCS_CHECK_ALL"],
        )

        macos_steps = workflow["jobs"]["macos-qualification"]["steps"]
        macos_cache = [
            step
            for step in macos_steps
            if str(step.get("uses", "")).startswith("actions/cache@")
        ]
        self.assertEqual(len(macos_cache), 1)
        self.assertEqual(macos_cache[0]["with"]["path"], "_build/cache/mermaid")
        macos_run = next(
            step
            for step in macos_steps
            if step.get("name") == "Run full macOS conformance partition"
        )
        self.assertEqual(macos_run["env"]["LITAI_DOCS_CHECK_ALL"], "1")

    def test_conference_pages_pr_triggers_skip_internal_engineering_docs(self) -> None:
        from fnmatch import fnmatch

        workflow = load_yaml_subset(
            (ROOT / ".github/workflows/conference-pages.yml").read_text()
        )
        pr_paths = workflow["on"]["pull_request"]["paths"]
        push_paths = workflow["on"]["push"]["paths"]

        def matches(patterns: list[str], candidate: str) -> bool:
            for pattern in patterns:
                if pattern.endswith("/**"):
                    prefix = pattern[:-3]
                    if candidate == prefix or candidate.startswith(prefix + "/"):
                        return True
                elif fnmatch(candidate, pattern):
                    return True
            return False

        # Internal engineering files must NOT trigger conference website PR builds.
        for internal_path in (
            "docs/architecture/design-traceability.md",
            "docs/roadmap/active-work.md",
            "docs/roadmap/release-goals.json",
            "docs/development/release-gates.md",
            "CHANGELOG.md",
            "src/literate_ai/cli.py",
        ):
            with self.subTest(internal_path=internal_path):
                self.assertFalse(
                    matches(pr_paths, internal_path),
                    f"{internal_path} must not trigger conference-pages on PR",
                )

        # Actual conference and attendee docs MUST still trigger on PR.
        for attendee_path in (
            "docs/README.md",
            "docs/conference/attendee-setup.md",
            "docs/presentations/literate-ai-evolution-conference/index.html",
            "docs/courses/01-greenfield-first-project/README.md",
            "docs/user/getting-started.md",
            "labs/00-grumpy-counter/index.html",
            "media/courses/eight-hours-to-make-coffee/poster.png",
            "README.md",
            "scripts/build_conference_site.mjs",
            "scripts/verify_conference_site.py",
            "tools/documentation/scripts/check-mermaid.mjs",
            ".github/workflows/conference-pages.yml",
        ):
            with self.subTest(attendee_path=attendee_path):
                self.assertTrue(
                    matches(pr_paths, attendee_path),
                    f"{attendee_path} must trigger conference-pages on PR",
                )

        # Push to main continues to publish full site content.
        self.assertIn("docs/**", push_paths)
        self.assertIn("labs/**", push_paths)
        self.assertIn("CHANGELOG.md", push_paths)
