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
                ".github/dependabot.yml",
                ".github/workflows/ci.yml",
                ".github/workflows/conference-pages.yml",
                "scripts/select_ci_profile.py",
                "tests/critical/test_ci_action_pins.py",
            ),
        )["include"]
        self.assertEqual(
            [row["task"] for row in policy_and_documentation],
            ["documentation", "ci-policy", "wheel-smoke"],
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

        # Pure control-plane PR runs Tier 1 fast core (4 LPT Linux 3.11
        # conformance shards + parallel wheel-smoke) and skips sample-composition.
        core_selected = selector.select_matrix(
            "pull_request", "main", ("src/literate_ai/cli/render.py",)
        )["include"]
        self.assertEqual(
            [row["task"] for row in core_selected],
            [
                "wheel-smoke",
                "conformance",
                "conformance",
                "conformance",
                "conformance",
            ],
        )
        # Codegen-kernel PR includes sample-composition alongside Tier 1 core.
        codegen_selected = selector.select_matrix(
            "pull_request", "main", ("src/literate_ai/adapters/standard_project.py",)
        )["include"]
        self.assertEqual(
            [row["task"] for row in codegen_selected],
            [
                "sample-composition",
                "wheel-smoke",
                "conformance",
                "conformance",
                "conformance",
                "conformance",
            ],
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
                if event == "pull_request":
                    self.assertEqual([row["task"] for row in rows], ["documentation"])
                else:
                    self.assertIn("documentation", {row["task"] for row in rows})
                    self.assertIn("conformance", {row["task"] for row in rows})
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
            if event == "pull_request":
                self.assertCountEqual(
                    [r["task"] for r in rows], ["labs", "wheel-smoke"]
                )
            else:
                self.assertIn("labs", {row["task"] for row in rows})
                self.assertIn("conformance", {row["task"] for row in rows})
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

    def test_default_branch_pushes_keep_all_shards_even_for_scoped_diffs(self) -> None:
        selector = self.selector()
        for paths, tasks in (
            (("README.md", "docs/conference/README.md"), ["documentation"]),
            (
                ("docs/README.md", "scripts/select_ci_profile.py"),
                ["documentation", "ci-policy"],
            ),
        ):
            with self.subTest(paths=paths):
                event, ref = "push", "refs/heads/main"
                rows = selector.select_matrix(event, ref, paths)["include"]
                self.assertEqual(
                    [row["task"] for row in rows if "scoped" in row], tasks
                )
                self.assertCountEqual(
                    [row["shard"] for row in rows if row["task"] == "conformance"],
                    ["1/4", "2/4", "3/4", "4/4"],
                )
                self.assertIn("wheel-smoke", {row["task"] for row in rows})
                profile = selector.classify_profile(event, ref, paths)
                self.assertFalse(profile["exclude_packs"])
                self.assertTrue(profile["run_installed_e2e"])
                self.assertEqual(profile["wheel_smoke_profile"], "full")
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

        # Core main push runs Tier 1 fast core (4 LPT shards + parallel wheel-smoke
        # + sample-composition, not full 25-job Tier 3).
        core_main = selector.select_matrix(
            "push", "refs/heads/main", ("README.md", "src/literate_ai/cli.py")
        )["include"]
        self.assertEqual(
            [row["task"] for row in core_main],
            [
                "sample-composition",
                "wheel-smoke",
                "conformance",
                "conformance",
                "conformance",
                "conformance",
            ],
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
            "tests.critical.test_cpp_guarded_builder.GuardedCppBuilderTests",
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
                tasks = {r["task"] for r in rows}
                self.assertIn("wheel-smoke", tasks)
                self.assertEqual("conformance" in tasks, event == "push")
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

    def test_native_sdk_harness_changes_select_focused_pr_checks(self):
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
                rows = selector.select_matrix(event, ref, paths)["include"]
                if event == "pull_request":
                    self.assertCountEqual(
                        [r["task"] for r in rows], ["ci-policy", "wheel-smoke"]
                    )
                else:
                    self.assertIn("ci-policy", {row["task"] for row in rows})
                    self.assertIn("conformance", {row["task"] for row in rows})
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
            self.assertIn("--no-renames", run.call_args.args[0])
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
        self.assertEqual(freebsd["needs"], ["profile", "preflight"])
        self.assertEqual(freebsd["if"], "needs.profile.outputs.freebsd_acl == 'true'")
        macos = workflow["jobs"]["macos-qualification"]
        # Receipt discovery is an ordering dependency only. The profile output
        # and fast preflight gate decide whether qualification runs, and the
        # discovery result is not consulted.
        self.assertEqual(
            macos["needs"],
            ["profile", "preflight", "receipt-evidence-discovery-macos"],
        )
        self.assertIn(
            "needs.profile.outputs.full_qualification == 'true'",
            macos["if"],
        )
        self.assertIn(
            "needs.preflight.result == 'success'",
            macos["if"],
        )
        self.assertNotIn("receipt-evidence-discovery-macos", macos["if"])
        macos_matrix = macos["strategy"]["matrix"]["include"]
        full_gate_rows = [
            row["name"] for row in macos_matrix if row.get("gates") != "tests"
        ]
        self.assertEqual(
            full_gate_rows,
            ["macos-latest / Python 3.11 (validate, wheel)"],
            "only the dedicated macOS Python 3.11 (validate, wheel) row should run "
            "repository validation gates and wheel-check, keeping all 4 LPT test "
            "shards balanced at gates='tests'",
        )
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
        self.assertIn(
            "--splits 6 --group ${{ matrix.group }} "
            "--splitting-algorithm least_duration --durations-path=.test_durations",
            shard["run"],
        )
        self.assertEqual(
            receiver["if"], "matrix.task == 'windows-tests' && matrix.group == 6"
        )
        self.assertEqual(receiver["timeout-minutes"], 45)
        self.assertIn("-o addopts=''", receiver["run"])
        self.assertIn(test_id, receiver["run"])
        self.assertIn(
            "profile-${{ matrix.group }}-receiver.ndjson", upload["with"]["path"]
        )
        self.assertLess(steps.index(shard), steps.index(receiver))
        self.assertLess(steps.index(receiver), steps.index(upload))

    def test_macos_python311_uses_lpt_shards_and_windows_durations_are_populated(
        self,
    ) -> None:
        from literate_ai.parallel_unittests import (
            load_module_durations,
            partition_modules_lpt,
        )

        workflow = load_yaml_subset((ROOT / ".github/workflows/ci.yml").read_text())
        macos = workflow["jobs"]["macos-qualification"]
        macos_rows = macos["strategy"]["matrix"]["include"]
        py311_rows = [row for row in macos_rows if str(row["python"]) == "3.11"]
        py311_test_shards = [row for row in py311_rows if row.get("gates") == "tests"]
        py311_gate_rows = [
            row for row in py311_rows if row.get("gates") == "gates-only"
        ]
        self.assertEqual(
            [row.get("shard") for row in py311_test_shards],
            ["1/4", "2/4", "3/4", "4/4"],
        )
        self.assertEqual(
            [row["name"] for row in py311_gate_rows],
            ["macos-latest / Python 3.11 (validate, wheel)"],
        )
        for row in py311_test_shards:
            self.assertEqual(
                row.get("durations_path"), ".github/ci-macos-module-durations.json"
            )
            self.assertNotIn("test_patterns", row)
            self.assertGreater(int(row.get("budget_minutes", 0)), 0)
        for row in py311_gate_rows:
            self.assertNotIn("shard", row)
            self.assertNotIn("test_patterns", row)
            self.assertGreater(int(row.get("budget_minutes", 0)), 0)

        macos_durations_path = ROOT / ".github/ci-macos-module-durations.json"
        self.assertTrue(macos_durations_path.is_file())
        macos_durations = load_module_durations(macos_durations_path)
        self.assertGreaterEqual(len(macos_durations), 900)
        shards = partition_modules_lpt(sorted(macos_durations), 4, macos_durations)
        shard_totals = [sum(macos_durations[m] for m in shard) for shard in shards]
        self.assertLess(max(shard_totals) / min(shard_totals), 1.05)

        windows_durations_path = ROOT / ".test_durations"
        windows_durations = json.loads(
            windows_durations_path.read_text(encoding="utf-8")
        )
        self.assertGreaterEqual(len(windows_durations), 5000)

        selector = self.selector()
        for path in (
            ".github/ci-macos-module-durations.json",
            ".github/receipt-evidence-steps.json",
        ):
            with self.subTest(path=path):
                ci_only = selector.select_matrix("pull_request", "main", (path,))[
                    "include"
                ]
                self.assertEqual(
                    {row["task"] for row in ci_only}, {"ci-policy", "wheel-smoke"}
                )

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
                        len([row for row in rows if row["task"] == "conformance"]), 4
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
        from literate_ai.parallel_unittests import load_module_durations
        from literate_ai.test_checkpointing import select_unittest_modules

        rows = json.loads((ROOT / ".github/ci-matrix.json").read_text())
        linux_shards = [
            row
            for row in rows
            if row["task"] == "conformance"
            and row["os"] == "ubuntu-latest"
            and row["python"] == "3.11"
        ]
        self.assertEqual(len(linux_shards), 4)
        self.assertEqual(
            [row["shard"] for row in linux_shards], ["1/4", "2/4", "3/4", "4/4"]
        )
        for row in linux_shards:
            self.assertEqual(row["tier"], 1)
            self.assertLessEqual(row["budget_minutes"], 20)
        self.assertNotEqual(linux_shards[0].get("gates"), "tests")
        for row in linux_shards[1:]:
            self.assertEqual(row.get("gates"), "tests")

        durations = load_module_durations(ROOT / ".github/ci-module-durations.json")
        self.assertTrue(durations)

        full_modules = set(select_unittest_modules(ROOT))
        self.assertTrue(full_modules)

        seen_modules: list[str] = []
        for row in linux_shards:
            shard_modules = select_unittest_modules(
                ROOT, shard=row["shard"], durations=durations
            )
            self.assertTrue(
                shard_modules, f"LPT shard {row['shard']!r} must be non-empty"
            )
            seen_modules.extend(shard_modules)

        self.assertEqual(
            len(seen_modules),
            len(set(seen_modules)),
            "LPT conformance shards must not duplicate modules across shards",
        )
        self.assertEqual(
            full_modules - set(seen_modules),
            set(),
            "LPT conformance shards must cover 100% of unittest modules "
            "with zero dropped modules",
        )
        self.assertEqual(set(seen_modules) - full_modules, set())

        # Also prove Tier 3 Python 3.14 LPT shards partition 100% of modules.
        py314_shards = [
            row
            for row in rows
            if row["task"] == "conformance"
            and row["os"] == "ubuntu-latest"
            and row["python"] == "3.14"
        ]
        self.assertEqual(
            [row["shard"] for row in py314_shards], ["1/4", "2/4", "3/4", "4/4"]
        )
        self.assertNotEqual(py314_shards[0].get("gates"), "tests")
        for row in py314_shards[1:]:
            self.assertEqual(row.get("gates"), "tests")
        seen_314: list[str] = []
        for row in py314_shards:
            seen_314.extend(
                select_unittest_modules(ROOT, shard=row["shard"], durations=durations)
            )
        self.assertEqual(len(seen_314), len(set(seen_314)))
        self.assertEqual(set(seen_314), full_modules)

        # Prove rust-native patterns match real tests including heavy E2E files.
        def collect_ids(suite: unittest.TestSuite) -> list[str]:
            found: list[str] = []
            for item in suite:
                if isinstance(item, unittest.TestSuite):
                    found.extend(collect_ids(item))
                else:
                    found.append(item.id())
            return found

        rust_rows = [row for row in rows if row["task"] == "rust-native"]
        self.assertEqual(len(rust_rows), 2)
        for pattern in rust_rows[0]["test_patterns"].split():
            matched = collect_ids(
                unittest.TestLoader().discover(str(ROOT / "tests"), pattern=pattern)
            )
            self.assertTrue(matched, f"rust-native pattern {pattern!r} matched 0 tests")

        workflow = load_yaml_subset((ROOT / ".github/workflows/ci.yml").read_text())
        rust_step = next(
            step
            for step in workflow["jobs"]["checks"]["steps"]
            if step.get("name") == "Qualify Rust and Cargo ecosystem tests"
        )
        self.assertGreaterEqual(int(rust_step["timeout-minutes"]), 90)
        self.assertIn("PYTHON_TEST_DURATIONS_PATH", rust_step["run"])

    def test_tier1_tier2_ecosystem_partitioning_and_zero_drops_on_main_and_tier3(
        self,
    ) -> None:
        selector = self.selector()
        by_pack = selector.tier2_ecosystem_test_modules(root=ROOT)
        self.assertEqual(set(by_pack), set(selector.TIER2_EXCLUDABLE_PACKS))
        self.assertIn(
            "tests.critical.test_authored_diamond_qualification_e2e", by_pack["rust"]
        )
        self.assertIn(
            "tests.critical.test_authored_diamond_retained_admit_e2e", by_pack["rust"]
        )
        self.assertIn(
            "tests.smoke.test_retained_cargo_receiving_native_v2", by_pack["rust"]
        )
        self.assertIn("tests.e2e.test_native_candidate_repair", by_pack["rust"])
        self.assertIn("tests.e2e.test_cargo_onboard_baseline", by_pack["rust"])
        self.assertIn("tests.e2e.test_rust_adopt_cli_pilot", by_pack["rust"])
        self.assertIn("tests.e2e.test_rust_adopted_promotion_journey", by_pack["rust"])
        self.assertIn("tests.smoke.test_provider_material_intents", by_pack["rust"])
        self.assertIn(
            "tests.smoke.test_rust_standard_command_projection", by_pack["rust"]
        )
        self.assertIn("tests.critical.test_cpp_guarded_builder", by_pack["cpp"])
        self.assertNotIn("tests.critical.test_guarded_builder", by_pack["cpp"])
        self.assertIn("tests.e2e.test_cpp_bazel_outputs", by_pack["cpp"])
        self.assertIn(
            "tests.conformance.test_elixir_mix_qualification", by_pack["elixir"]
        )

        # Ordinary core PR excludes inactive Tier 2 packs from Tier 1 conformance.
        core_pr = selector.classify_profile(
            "pull_request", "main", ("src/literate_ai/cli/render.py",)
        )
        self.assertEqual(core_pr["exclude_packs"], frozenset({"cpp", "elixir", "rust"}))
        self.assertEqual(core_pr["wheel_smoke_profile"], "pr-core")
        self.assertTrue(core_pr["wheel_smoke"])
        self.assertFalse(core_pr["run_installed_e2e"])

        # Rust PR keeps rust tests active and excludes only cpp + elixir.
        rust_pr = selector.classify_profile(
            "pull_request",
            "main",
            ("tests/critical/test_authored_diamond_qualification_e2e.py",),
        )
        self.assertIn("rust", rust_pr["ecosystem_packs"])
        self.assertNotIn("rust", rust_pr["exclude_packs"])
        self.assertEqual(rust_pr["exclude_packs"], frozenset({"cpp", "elixir"}))

        # C++ PR keeps cpp active; Elixir PR keeps elixir active.
        cpp_pr = selector.classify_profile(
            "pull_request", "main", ("flavors/lang-cpp/flavor.md",)
        )
        self.assertEqual(cpp_pr["exclude_packs"], frozenset({"elixir", "rust"}))
        elixir_pr = selector.classify_profile(
            "pull_request", "main", ("flavors/lang-elixir/flavor.md",)
        )
        self.assertEqual(elixir_pr["exclude_packs"], frozenset({"cpp", "rust"}))

        # CRITICAL INVARIANT: push to main, release/*, tags, schedule, Tier 3,
        # missing diff, and unmapped paths NEVER exclude any Tier 2 tests!
        for event, ref, paths in (
            ("push", "refs/heads/main", ("src/literate_ai/cli.py",)),
            ("push", "refs/heads/release/1.5.x", ("src/literate_ai/cli.py",)),
            ("push", "refs/tags/v1.5.2", ("README.md",)),
            ("schedule", "refs/heads/main", None),
            ("workflow_dispatch", "refs/heads/main", ()),
            ("pull_request", "main", None),
            ("pull_request", "main", ("unmapped-root-file.txt",)),
        ):
            with self.subTest(event=event, ref=ref, paths=paths):
                profile = selector.classify_profile(event, ref, paths)
                self.assertEqual(profile["exclude_packs"], frozenset())
                self.assertTrue(profile["wheel_smoke"])
                self.assertTrue(profile["run_installed_e2e"])
                if event != "pull_request":
                    self.assertEqual(profile["wheel_smoke_profile"], "full")

    def test_wheel_smoke_decoupled_and_skips_safe_tests_only_prs(self) -> None:
        selector = self.selector()
        workflow = load_yaml_subset((ROOT / ".github/workflows/ci.yml").read_text())
        steps = workflow["jobs"]["checks"]["steps"]
        conformance_steps = [
            s
            for s in steps
            if str(s.get("if", "")).startswith("matrix.task == 'conformance'")
        ]
        wheel_steps = [
            s
            for s in steps
            if str(s.get("if", "")).startswith("matrix.task == 'wheel-smoke'")
        ]
        self.assertTrue(wheel_steps)
        self.assertNotIn("wheel-check", json.dumps(conformance_steps))
        self.assertIn("wheel-check", json.dumps(wheel_steps))

        # Pure non-wheel test PR skips wheel-smoke; wheel-smoke test or src/ PR runs it.
        tests_only = selector.select_matrix(
            "pull_request", "main", ("tests/smoke/test_parallel_unittests.py",)
        )["include"]
        self.assertNotIn("wheel-smoke", {row["task"] for row in tests_only})
        self.assertEqual(
            len([row for row in tests_only if row["task"] == "conformance"]), 4
        )

        wheel_test_pr = selector.select_matrix(
            "pull_request", "main", ("tests/smoke/test_wheel_smoke.py",)
        )["include"]
        self.assertIn("wheel-smoke", {row["task"] for row in wheel_test_pr})

        # Installer-path PR re-enables installed-e2e in Tier 1 conformance.
        installer_pr = selector.classify_profile(
            "pull_request", "main", ("pyproject.toml",)
        )
        self.assertTrue(installer_pr["run_installed_e2e"])
        self.assertTrue(installer_pr["wheel_smoke"])
        for launcher in ("scripts/litai-launcher", "scripts/litai-launcher.cmd"):
            self.assertTrue(
                selector.classify_profile("pull_request", "main", (launcher,))[
                    "run_installed_e2e"
                ]
            )
        rust_fixture = selector.classify_profile(
            "pull_request", "main", ("tests/support/installed_rust_harness_journey.py",)
        )
        self.assertIn("rust", rust_fixture["ecosystem_packs"])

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
        self.assertIn("exclude_packs", profile_outputs)
        self.assertIn("wheel_smoke_profile", profile_outputs)
        self.assertIn("run_installed_e2e", profile_outputs)
        self.assertIn("run_sample_composition", profile_outputs)
        self.assertIn(
            "actions/cache@55cc8345863c7cc4c66a329aec7e433d2d1c52a9",
            workflow_text,
        )
        self.assertIn("_build/cache/test-pins", workflow_text)
        self.assertIn("--pin-cache-path", workflow_text)
        self.assertIn("--pin-cache-write-only", workflow_text)
        self.assertIn(
            "release-evidence-${{ matrix.os }}-"
            "${{ matrix.python }}-g${{ matrix.group }}",
            workflow_text,
        )
        self.assertIn("matrix.task == 'rust-native'", workflow_text)
        self.assertIn("matrix.task == 'wheel-smoke'", workflow_text)
        self.assertIn("::warning title=Shard duration budget exceeded::", workflow_text)

    def test_ci_workflow_caches_mermaid_renders_and_enforces_tier3_full_docs(
        self,
    ) -> None:
        workflow_text = (ROOT / ".github/workflows/ci.yml").read_text()
        workflow = load_yaml_subset(workflow_text)
        checks_steps = workflow["jobs"]["checks"]["steps"]
        cache_steps = [
            step
            for step in checks_steps
            if str(step.get("uses", "")).startswith("actions/cache")
        ]
        self.assertGreaterEqual(len(cache_steps), 10)
        for step in cache_steps:
            self.assertRegex(
                step["uses"].strip(),
                r"^actions/cache(?:/(?:restore|save))?@[0-9a-f]{40}$",
            )
        mermaid_cache_steps = [
            step
            for step in cache_steps
            if step["with"]["path"] == "_build/cache/mermaid"
        ]
        self.assertEqual(len(mermaid_cache_steps), 3)
        for step in mermaid_cache_steps:
            self.assertIn(
                "hashFiles('tools/documentation/package-lock.json')",
                step["with"]["key"],
            )
        cache_ifs = {step.get("if") for step in mermaid_cache_steps}
        self.assertEqual(
            cache_ifs,
            {
                "matrix.task == 'documentation'",
                "matrix.task == 'conformance' && matrix.gates != 'tests' && "
                "needs.profile.outputs.full_qualification == 'true'",
                "matrix.task == 'windows-gates'",
            },
        )
        # Preflight job also caches Mermaid renders with the exact pinned SHA.
        preflight_steps = workflow["jobs"]["preflight"]["steps"]
        preflight_mermaid = [
            step
            for step in preflight_steps
            if str(step.get("uses", "")).startswith("actions/cache@")
            and step["with"]["path"] == "_build/cache/mermaid"
        ]
        self.assertEqual(len(preflight_mermaid), 1)
        # Conformance pin cache uses separate restore + always() save steps so
        # verified passing modules are persisted even on partial shard failure.
        pin_cache_steps = [
            step
            for step in checks_steps
            if step.get("with", {}).get("path") == "_build/cache/test-pins/pins.json"
        ]
        restore, pr_save, main_save = pin_cache_steps
        self.assertRegex(restore["uses"], r"^actions/cache/restore@[0-9a-f]{40}$")
        self.assertIn("github.event_name == 'pull_request'", restore["if"])
        self.assertEqual(restore["with"]["key"], pr_save["with"]["key"])
        self.assertIn("test-pins-pr-v2-", restore["with"]["key"])
        self.assertIn("test-pins-main-v2-", restore["with"]["restore-keys"])
        self.assertIn("github.event_name == 'pull_request'", pr_save["if"])
        self.assertIn("github.event_name == 'push'", main_save["if"])
        self.assertIn("github.ref == 'refs/heads/main'", main_save["if"])
        self.assertIn("test-pins-main-v2-", main_save["with"]["key"])
        for save in (pr_save, main_save):
            self.assertRegex(save["uses"], r"^actions/cache/save@[0-9a-f]{40}$")
            self.assertIn("always()", save["if"])
            self.assertIn("steps.conformance.outcome == 'failure'", save["if"])
            self.assertIn("steps.conformance.outputs.pins_ready", save["if"])
        for step in pin_cache_steps:
            self.assertIn("full_qualification != 'true'", step["if"])
            self.assertIn("matrix.shard || matrix.group", step["with"]["key"])
        conformance_step = next(
            step for step in checks_steps if step.get("name") == "Run conformance gates"
        )
        self.assertIn(
            "needs.profile.outputs.full_qualification == 'true'",
            conformance_step["env"]["LITAI_DOCS_CHECK_ALL"],
        )

        # Tier-2 toolchain caches: Cargo on rust-native, pip + Mix/Hex on
        # elixir-native, and push-enabled Bazel cache-save on cpp-native.
        cargo_caches = [
            step
            for step in cache_steps
            if "cargo" in str(step["with"].get("path", "")).lower()
            and str(step.get("if", "")).startswith("matrix.task == 'rust-native'")
        ]
        self.assertEqual(len(cargo_caches), 1)
        self.assertIn("~/.cargo/registry", cargo_caches[0]["with"]["path"])
        elixir_mix_caches = [
            step
            for step in cache_steps
            if "~/.mix" in str(step["with"].get("path", ""))
            and str(step.get("if", "")).startswith("matrix.task == 'elixir-native'")
        ]
        self.assertEqual(len(elixir_mix_caches), 1)
        self.assertIn("~/.hex", elixir_mix_caches[0]["with"]["path"])
        elixir_setup_python = next(
            step
            for step in checks_steps
            if str(step.get("uses", "")).startswith("actions/setup-python@")
            and step.get("if") == "matrix.task == 'elixir-native'"
        )
        self.assertEqual(elixir_setup_python["with"].get("cache"), "pip")
        setup_bazel = next(
            step
            for step in checks_steps
            if str(step.get("uses", "")).startswith("bazel-contrib/setup-bazel@")
        )
        self.assertEqual(
            setup_bazel["with"].get("cache-save"),
            "${{ github.event_name == 'push' }}",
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

    def test_sample_composition_is_plane_gated_for_prs_and_preserved_on_main_and_tier3(
        self,
    ) -> None:
        selector = self.selector()
        # Pure control-plane / docs PRs skip sample-composition.
        for path in (
            "src/literate_ai/adapters/project_identity_migration.py",
            "src/literate_ai/cli/render.py",
            "tests/smoke/test_parallel_unittests.py",
            "README.md",
        ):
            with self.subTest(control_plane_path=path):
                profile = selector.classify_profile("pull_request", "main", (path,))
                self.assertFalse(profile["run_sample_composition"])
                rows = selector.select_matrix("pull_request", "main", (path,))[
                    "include"
                ]
                self.assertNotIn("sample-composition", {r["task"] for r in rows})

        # Codegen-kernel, flavors, spec-to-source skills, samples, bootstrap,
        # pyproject.toml, and Makefile PRs run sample-composition.
        for path in (
            "src/literate_ai/adapters/standard_project.py",
            "src/literate_ai/adapters/builders/python.py",
            "src/literate_ai/adapters/_flavor_registry.py",
            "src/literate_ai/adapters/javascript_syntax_driver.py",
            "tests/critical/test_cpp_guarded_builder.py",
            "flavors/lang-python/flavor.md",
            "skills/specification-to-source/repository-layout/SKILL.md",
            "samples/hello-component/README.md",
            "bootstrap/README.md",
            "pyproject.toml",
            "Makefile",
        ):
            with self.subTest(codegen_path=path):
                profile = selector.classify_profile("pull_request", "main", (path,))
                self.assertTrue(profile["run_sample_composition"])
                rows = selector.select_matrix("pull_request", "main", (path,))[
                    "include"
                ]
                self.assertIn(
                    ("sample-composition", "ubuntu-latest"),
                    {(r["task"], r["os"]) for r in rows},
                )

        # Main pushes, Tier 3, missing diff, and unmapped paths ALWAYS run it.
        for event, ref, paths in (
            (
                "push",
                "refs/heads/main",
                ("src/literate_ai/adapters/project_identity_migration.py",),
            ),
            ("push", "refs/heads/release/1.5.x", ("README.md",)),
            ("schedule", "refs/heads/main", None),
            ("pull_request", "main", None),
            ("pull_request", "main", ("unmapped-root-file.txt",)),
        ):
            with self.subTest(event=event, ref=ref, paths=paths):
                profile = selector.classify_profile(event, ref, paths)
                self.assertTrue(profile["run_sample_composition"])
                rows = selector.select_matrix(event, ref, paths)["include"]
                self.assertIn("sample-composition", {r["task"] for r in rows})

    def test_preflight_gate_and_pr_fail_fast_policy(self) -> None:
        workflow = load_yaml_subset((ROOT / ".github/workflows/ci.yml").read_text())
        jobs = workflow["jobs"]
        self.assertIn("preflight", jobs)
        preflight = jobs["preflight"]
        self.assertEqual(preflight["needs"], ["profile"])
        self.assertEqual(preflight["runs-on"], "ubuntu-latest")
        preflight_run = "\n".join(
            str(step.get("run", "")) for step in preflight["steps"]
        )
        for gate in (
            "make lint",
            "repository-layout-check",
            "openspec-dependencies",
            "openspec-check",
            "documentation-check",
            "driver-review",
            "runner-review",
            "BASELINE_CONTRACT_MODULES",
        ):
            self.assertIn(gate, preflight_run)

        checks = jobs["checks"]
        self.assertEqual(
            checks["needs"], ["profile", "preflight", "receipt-evidence-discovery"]
        )
        self.assertIn("needs.preflight.result == 'success'", checks["if"])
        self.assertEqual(
            checks["strategy"]["fail-fast"],
            "${{ github.event_name == 'pull_request' && "
            "needs.profile.outputs.full_qualification != 'true' }}",
        )
        self.assertEqual(jobs["freebsd-posix-acl"]["needs"], ["profile", "preflight"])

    def test_conference_pages_and_preserve_archive_prs_do_not_fanout(self) -> None:
        selector = self.selector()
        # .github/workflows/conference-pages.yml and docs/history/** must scope
        # cleanly to documentation without triggering a 21-job Tier-2 fanout.
        for path in (
            ".github/workflows/conference-pages.yml",
            "docs/history/managed-workspaces/archive-note.md",
            "media/diagram.png",
        ):
            with self.subTest(path=path):
                profile = selector.classify_profile("pull_request", "main", (path,))
                self.assertEqual(profile["tier"], "scoped")
                self.assertIsNone(profile["fail_closed_reason"])
                self.assertEqual(profile["scopes"], frozenset({"documentation"}))
                self.assertFalse(profile["wheel_smoke"])
                self.assertFalse(profile["freebsd_acl"])
                rows = selector.select_matrix("pull_request", "main", (path,))[
                    "include"
                ]
                self.assertEqual([row["task"] for row in rows], ["documentation"])

        archive_paths = ("preserve/old/snapshot.md", "docs/history/old/snapshot.md")
        self.assertEqual(
            selector.classify_profile("pull_request", "main", archive_paths)["tier"],
            "scoped",
        )
        self.assertEqual(
            selector.classify_profile(
                "pull_request",
                "main",
                (*archive_paths, "src/literate_ai/cli/dispatch.py"),
            )["tier"],
            "tier-1",
        )
        self.assertEqual(
            selector.classify_profile(
                "pull_request", "main", (*archive_paths, "verification/unmapped.json")
            )["fail_closed_reason"],
            "unmapped-path",
        )
        self.assertTrue(
            selector.classify_profile("pull_request", "release/1.5.x", archive_paths)[
                "full_qualification"
            ]
        )

        workflow = load_yaml_subset((ROOT / ".github/workflows/ci.yml").read_text())
        self.assertIn(
            "preserve/**",
            workflow["on"]["pull_request"]["branches-ignore"],
        )
        self.assertIn(
            "!preserve/**",
            workflow["on"]["push"]["branches"],
        )

    def test_tier2_patch_id_verdict_reuse_rebase_and_invalidation(
        self,
    ) -> None:
        import os
        import subprocess
        import tempfile
        from datetime import UTC, datetime, timedelta

        selector = self.selector()

        def git(repo: Path, *args: str) -> str:
            env = {
                **os.environ,
                "GIT_AUTHOR_NAME": "verdict-test",
                "GIT_AUTHOR_EMAIL": "verdict-test@example.com",
                "GIT_COMMITTER_NAME": "verdict-test",
                "GIT_COMMITTER_EMAIL": "verdict-test@example.com",
                "GIT_TERMINAL_PROMPT": "0",
            }
            return subprocess.run(
                ("git", "-C", str(repo), *args),
                check=True,
                capture_output=True,
                text=True,
                env=env,
            ).stdout.strip()

        with tempfile.TemporaryDirectory() as raw:
            repo = Path(raw) / "repo"
            repo.mkdir()
            cache_dir = Path(raw) / "verdicts"
            git(repo, "init", "--quiet", "-b", "main")
            (repo / "README.md").write_text("seed\n", encoding="utf-8")
            (repo / "flavors" / "lang-rust").mkdir(parents=True)
            (repo / "flavors" / "lang-rust" / "flavor.md").write_text(
                "rust v1\n", encoding="utf-8"
            )
            (repo / "docs").mkdir()
            (repo / "docs" / "note.md").write_text("note v1\n", encoding="utf-8")
            git(repo, "add", ".")
            git(repo, "commit", "-m", "base")
            base1 = git(repo, "rev-parse", "HEAD")

            # PR branch edits a Rust flavor file.
            git(repo, "checkout", "-b", "pr-branch")
            (repo / "flavors" / "lang-rust" / "flavor.md").write_text(
                "rust v2\n", encoding="utf-8"
            )
            git(repo, "add", ".")
            git(repo, "commit", "-m", "rust update")
            head1 = git(repo, "rev-parse", "HEAD")

            key1 = selector.compute_tier2_pack_verdict_key(
                repo, pack="rust", base_sha=base1, head_sha=head1
            )
            self.assertIsNotNone(key1)
            assert key1 is not None
            cell = "Tier 2: Rust/Cargo (ubuntu-latest, Python 3.12)"
            image = "ubuntu24/20261215.1/X64"
            now = datetime(2026, 12, 15, tzinfo=UTC)

            # A scoped ACL fixture still selects and keys the FreeBSD VM.
            git(repo, "checkout", "-b", "acl-pr", base1)
            acl_path = "tests/critical/test_retained_posix_acl.py"
            (repo / acl_path).parent.mkdir(parents=True)
            (repo / acl_path).write_text("# ACL fixture\n", encoding="utf-8")
            git(repo, "add", acl_path)
            git(repo, "commit", "-m", "ACL fixture")
            acl_head = git(repo, "rev-parse", "HEAD")
            git(repo, "checkout", "-b", "acl-merge", base1)
            git(repo, "merge", "--no-ff", "acl-pr", "-m", "ACL merge")
            acl_profile = selector.classify_profile("pull_request", "main", (acl_path,))
            self.assertTrue(acl_profile["scoped_only"])
            self.assertEqual(
                set(
                    selector._compute_active_pack_verdicts(
                        repo,
                        event="pull_request",
                        profile=acl_profile,
                        base_sha=base1,
                        head_sha=acl_head,
                        qualification_sha=git(repo, "rev-parse", "HEAD"),
                    )
                ),
                {"freebsd_acl"},
            )
            git(repo, "checkout", "pr-branch")

            # Cold miss before recording.
            hit_cold, reason_cold = selector.verify_tier2_pack_verdict(
                cache_dir, verdict_key=key1, cell=cell, runner_image=image, now=now
            )
            self.assertFalse(hit_cold)
            self.assertEqual(reason_cold, "cache-miss")

            # Record passing verdict, then verify hit.
            selector.record_tier2_pack_verdict(
                cache_dir,
                verdict_key=key1,
                cell=cell,
                runner_image=image,
                head_sha=head1,
                now=now,
            )
            hit_warm, reason_warm = selector.verify_tier2_pack_verdict(
                cache_dir, verdict_key=key1, cell=cell, runner_image=image, now=now
            )
            self.assertTrue(hit_warm, reason_warm)

            for changed_image in ("", "ubuntu24/20261216.1/X64"):
                self.assertEqual(
                    selector.verify_tier2_pack_verdict(
                        cache_dir,
                        verdict_key=key1,
                        cell=cell,
                        runner_image=changed_image,
                        now=now,
                    ),
                    (False, "runner-image-mismatch"),
                )
            self.assertEqual(
                selector.verify_tier2_pack_verdict(
                    cache_dir,
                    verdict_key=key1,
                    cell=cell,
                    runner_image=image,
                    now=now + timedelta(days=8),
                ),
                (False, "verdict-expired"),
            )

            # Follow-up doc and unrelated test changes still hit for Rust.
            (repo / "tests").mkdir()
            (repo / "tests/test_unrelated.py").write_text(
                "# follow-up\n", encoding="utf-8"
            )
            (repo / "docs" / "note.md").write_text("note v2\n", encoding="utf-8")
            git(repo, "add", ".")
            git(repo, "commit", "-m", "doc follow-up")
            head_doc = git(repo, "rev-parse", "HEAD")
            key_doc = selector.compute_tier2_pack_verdict_key(
                repo, pack="rust", base_sha=base1, head_sha=head_doc
            )
            self.assertIsNotNone(key_doc)
            assert key_doc is not None
            self.assertEqual(key_doc["verdict_digest"], key1["verdict_digest"])
            hit_doc, _ = selector.verify_tier2_pack_verdict(
                cache_dir, verdict_key=key_doc, cell=cell, runner_image=image, now=now
            )
            self.assertTrue(hit_doc)

            # Clean rebase onto a newer main (unrelated README change) MUST HIT!
            git(repo, "checkout", "main")
            (repo / "README.md").write_text("seed main v2\n", encoding="utf-8")
            docs_tool = repo / "tools/documentation/package-lock.json"
            docs_tool.parent.mkdir(parents=True)
            docs_tool.write_text("{}\n", encoding="utf-8")
            git(repo, "add", ".")
            git(repo, "commit", "-m", "unrelated main commit")
            base2 = git(repo, "rev-parse", "HEAD")
            git(repo, "checkout", "pr-branch")
            git(repo, "rebase", "main")
            head_rebased = git(repo, "rev-parse", "HEAD")
            self.assertNotEqual(head_rebased, head_doc)
            key_rebased = selector.compute_tier2_pack_verdict_key(
                repo, pack="rust", base_sha=base2, head_sha=head_rebased
            )
            self.assertIsNotNone(key_rebased)
            assert key_rebased is not None
            self.assertEqual(key_rebased["verdict_digest"], key1["verdict_digest"])
            hit_rebased, _ = selector.verify_tier2_pack_verdict(
                cache_dir,
                verdict_key=key_rebased,
                cell=cell,
                runner_image=image,
                now=now,
            )
            self.assertTrue(hit_rebased)

            # A synthetic merge tests the current base, not the old merge
            # base. A shared input change invalidates the old verdict even
            # while the PR head has not changed.
            git(repo, "checkout", "main")
            (repo / "Makefile").write_text(
                "# updated native build input\n", encoding="utf-8"
            )
            git(repo, "add", "Makefile")
            git(repo, "commit", "-m", "advance shared build input")
            base3 = git(repo, "rev-parse", "HEAD")
            git(repo, "checkout", "-b", "qualification-merge")
            git(repo, "merge", "--no-ff", "pr-branch", "-m", "qualify merge")
            merge = git(repo, "rev-parse", "HEAD")
            merged_key = selector.compute_tier2_pack_verdict_key(
                repo,
                pack="rust",
                base_sha=base3,
                head_sha=head_rebased,
                qualification_sha=merge,
            )
            self.assertIsNotNone(merged_key)
            self.assertNotEqual(merged_key["verdict_digest"], key1["verdict_digest"])
            self.assertIsNone(
                selector.compute_tier2_pack_verdict_key(
                    repo,
                    pack="rust",
                    base_sha=base2,
                    head_sha=head_rebased,
                    qualification_sha=merge,
                )
            )
            git(repo, "checkout", "pr-branch")

            # Stable patch-id ignores whitespace; the exact inputs must not.
            (repo / "flavors/lang-rust/flavor.md").write_text(
                "rust  v2\n", encoding="utf-8"
            )
            git(repo, "commit", "-am", "whitespace-sensitive change")
            key_space = selector.compute_tier2_pack_verdict_key(
                repo,
                pack="rust",
                base_sha=base2,
                head_sha=git(repo, "rev-parse", "HEAD"),
            )
            self.assertEqual(key_space["patch_id_digest"], key1["patch_id_digest"])
            self.assertNotEqual(key_space["verdict_digest"], key1["verdict_digest"])

            # Modifying the Rust file MUST MISS!
            (repo / "flavors" / "lang-rust" / "flavor.md").write_text(
                "rust v3\n", encoding="utf-8"
            )
            git(repo, "add", ".")
            git(repo, "commit", "-m", "rust v3")
            head_changed = git(repo, "rev-parse", "HEAD")
            key_changed = selector.compute_tier2_pack_verdict_key(
                repo, pack="rust", base_sha=base2, head_sha=head_changed
            )
            self.assertIsNotNone(key_changed)
            assert key_changed is not None
            self.assertNotEqual(key_changed["verdict_digest"], key1["verdict_digest"])
            hit_changed, _ = selector.verify_tier2_pack_verdict(
                cache_dir,
                verdict_key=key_changed,
                cell=cell,
                runner_image=image,
                now=now,
            )
            self.assertFalse(hit_changed)

            # Tier 3 (full_qualification=True) and push events MUST NEVER reuse!
            hit_tier3, reason_tier3 = selector.verify_tier2_pack_verdict(
                cache_dir,
                verdict_key=key1,
                cell=cell,
                runner_image=image,
                full_qualification=True,
            )
            self.assertFalse(hit_tier3)
            self.assertEqual(reason_tier3, "full-qualification-disabled")
            hit_push, reason_push = selector.verify_tier2_pack_verdict(
                cache_dir, verdict_key=key1, cell=cell, runner_image=image, event="push"
            )
            self.assertFalse(hit_push)
            self.assertEqual(reason_push, "event-push-disabled")
