"""A reviewed onboard plan cannot mutate the target it describes."""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest import mock

from literate_ai.perf import read_performance_spans
from tests.support.fixtures_test_project_cli import invoke


class OnboardReadOnlyPlanTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve() / "legacy"
        self.root.mkdir()
        (self.root / "app.py").write_text("print('hello')\n", encoding="utf-8")
        (self.root / "Makefile").write_text("build:\n\t@true\n", encoding="utf-8")

    def snapshot(self):
        return {
            path.relative_to(self.root).as_posix(): (
                path.stat().st_mode,
                path.read_bytes() if path.is_file() else None,
            )
            for path in self.root.rglob("*")
        }

    def test_selected_plan_reports_original_runtime_collisions_without_effects(
        self,
    ):
        from literate_ai.adapters.lifecycle_lock import project_lifecycle_lock_path

        primary = (
            self.root
            / "litai"
            / project_lifecycle_lock_path(self.root).relative_to(self.root)
        )
        primary.parent.mkdir(parents=True)
        for path in (primary, primary.with_name(primary.name + ".owner.json")):
            with self.subTest(path=path):
                path.write_bytes(b"original runtime coordinate")
                before = self.snapshot()
                with chdir(self.root):
                    status, envelope = invoke(
                        "onboard",
                        "adopt",
                        ".",
                        "--profile",
                        "convert",
                        "--implementation-directory",
                        ".",
                    )
                self.assertEqual(status, 0, envelope)
                relative = path.relative_to(self.root).as_posix()
                self.assertIn(
                    relative,
                    envelope["result"]["conversion"]["retained_placement"][
                        "source_collisions"
                    ],
                )
                self.assertIn(
                    {"code": "retained-layout.source-collision", "path": relative},
                    envelope["result"]["blockers"],
                )
                self.assertEqual(self.snapshot(), before)
                if path != primary:
                    self.assertFalse(primary.exists())
                path.unlink()

    def plan(self):
        status, envelope = invoke(
            "onboard",
            "adopt",
            ".",
            "--source-intelligence-provider",
            "none",
            "--profile",
            "convert",
        )
        self.assertEqual(status, 0, envelope)
        self.assertFalse(envelope["result"]["writes"])
        self.assertNotIn(
            "retained_original_namespace", envelope["result"]["conversion"]
        )
        return envelope["result"]

    @unittest.skipIf(os.name == "nt", "POSIX original namespace foundation")
    def test_selected_plan_binds_ignored_source_and_original_directory_geometry(self):
        (self.root / ".gitignore").write_bytes(b"build/\n")
        (self.root / "build").mkdir()
        payload = self.root / "build/original.bin"
        payload.write_bytes(b"original\0")
        empty = self.root / ".literate"
        empty.mkdir(mode=0o711)
        with chdir(self.root):
            before = self.snapshot()
            args = (
                "onboard",
                "adopt",
                ".",
                "--profile",
                "convert",
                "--implementation-directory",
                ".",
            )
            status, envelope = invoke(*args)
            self.assertEqual(status, 0, envelope)
            first = envelope["result"]
            evidence = first["conversion"]["retained_original_namespace"]
            self.assertEqual(evidence["state"], "observed")
            self.assertEqual(evidence["files"], 4)
            self.assertIn(
                {"path": ".literate", "mode": 0o711}, evidence["directory_geometry"]
            )
            self.assertEqual(self.snapshot(), before)
            status, same = invoke(*args)
            self.assertEqual(status, 0, same)
            self.assertEqual(first["plan_identity"], same["result"]["plan_identity"])
            payload.write_bytes(b"changed\0")
            status, changed = invoke(*args)
            self.assertEqual(status, 0, changed)
            self.assertNotEqual(
                first["plan_identity"], changed["result"]["plan_identity"]
            )
            self.assertNotEqual(
                evidence["content_identity"],
                changed["result"]["conversion"]["retained_original_namespace"][
                    "content_identity"
                ],
            )
            self.assertTrue(changed["result"]["apply_supported"])

    @unittest.skipIf(os.name == "nt", "POSIX original namespace foundation")
    def test_selected_plan_refuses_source_change_during_harness_inspection(self):
        from literate_ai.adapters import project_initialization as initialization

        original = initialization.inspect_harness
        foreign = self.root / "concurrent-original"

        def inspect_and_change(*args, **kwargs):
            result = original(*args, **kwargs)
            foreign.write_bytes(b"preserve concurrent source")
            return result

        with (
            chdir(self.root),
            mock.patch.object(
                initialization, "inspect_harness", side_effect=inspect_and_change
            ),
        ):
            status, envelope = invoke(
                "onboard",
                "adopt",
                ".",
                "--profile",
                "convert",
                "--implementation-directory",
                ".",
            )
        self.assertEqual(status, 2, envelope)
        self.assertEqual(
            envelope["error"]["code"], "project.convert_original_namespace_changed"
        )
        self.assertEqual(foreign.read_bytes(), b"preserve concurrent source")
        self.assertFalse((self.root / "literate.project.json").exists())

    @unittest.skipIf(os.name == "nt", "POSIX original namespace foundation")
    def test_selected_plan_refuses_declared_bounds_without_mutation(self):
        from literate_ai.adapters import project_initialization as initialization
        from literate_ai.contracts.retained_project import RetainedProjectLimits

        with (
            chdir(self.root),
            mock.patch.object(
                initialization,
                "_RETAINED_LAYOUT_PLAN_LIMITS",
                RetainedProjectLimits(1, 1, 1),
            ),
        ):
            before = self.snapshot()
            status, envelope = invoke(
                "onboard",
                "adopt",
                ".",
                "--profile",
                "convert",
                "--implementation-directory",
                ".",
            )
            self.assertEqual(self.snapshot(), before)
        self.assertEqual(status, 2, envelope)
        self.assertEqual(
            envelope["error"]["code"], "project.convert_original_namespace_rejected"
        )

    def test_selected_retained_placement_plan_is_read_only_and_requires_review(self):
        with chdir(self.root):
            before = self.snapshot()
            status, native_refused = invoke(
                "onboard",
                "adopt",
                ".",
                "--implementation-directory",
                "scheduler",
            )
            self.assertEqual(status, 2, native_refused)
            self.assertEqual(
                native_refused["error"]["code"], "operator.native_profile_options"
            )
            self.assertEqual(self.snapshot(), before)
            status, envelope = invoke(
                "onboard",
                "adopt",
                ".",
                "--profile",
                "convert",
                "--implementation-directory",
                "scheduler",
                "--wrapper-component",
                "components/scheduler-wrapper",
            )
            self.assertEqual(status, 0, envelope)
            plan = envelope["result"]
            self.assertEqual(
                plan["conversion"]["retained_original_namespace"]["state"],
                "unsupported-platform" if os.name == "nt" else "observed",
            )
            self.assertEqual(self.snapshot(), before)
            self.assertEqual(
                plan["conversion"]["retained_placement"],
                {
                    "wrapper_component": "litai/components/scheduler-wrapper",
                    "implementation_directory": "scheduler",
                    "source_collisions": [],
                },
            )
            self.assertTrue(plan["apply_supported"])
            self.assertEqual(plan["blockers"], [])
            status, stale = invoke(
                "onboard",
                "adopt",
                ".",
                "--profile",
                "convert",
                "--implementation-directory",
                "scheduler",
                "--wrapper-component",
                "components/scheduler-wrapper",
                "--apply",
                "--acknowledge",
                "--expect-plan",
                "sha256:" + "0" * 64,
            )
            self.assertEqual(status, 2, stale)
            self.assertEqual(stale["error"]["code"], "operator.onboard_plan_changed")
            self.assertEqual(self.snapshot(), before)
            status, invalid = invoke(
                "onboard",
                "adopt",
                ".",
                "--profile",
                "convert",
                "--implementation-directory",
                "LITAI",
                "--wrapper-component",
                "components/scheduler-wrapper",
            )
            self.assertEqual(status, 2, invalid)
            self.assertEqual(invalid["error"]["code"], "project.convert_layout_invalid")
            status, empty_wrapper = invoke(
                "onboard",
                "adopt",
                ".",
                "--profile",
                "convert",
                "--wrapper-component",
                "",
            )
            self.assertEqual(status, 2, empty_wrapper)
            self.assertEqual(
                empty_wrapper["error"]["code"], "project.convert_layout_invalid"
            )
            status, root_envelope = invoke(
                "onboard",
                "adopt",
                ".",
                "--profile",
                "convert",
                "--implementation-directory",
                ".",
            )
            self.assertEqual(status, 0, root_envelope)
            self.assertEqual(
                root_envelope["result"]["conversion"]["retained_placement"],
                {
                    "wrapper_component": "litai/components/legacy-project-wrapper",
                    "implementation_directory": ".",
                    "source_collisions": [],
                },
            )
            self.assertTrue(root_envelope["result"]["apply_supported"])
            self.assertNotEqual(
                root_envelope["result"]["plan_identity"], plan["plan_identity"]
            )
            self.assertEqual(self.snapshot(), before)

    def test_selected_wrapper_source_collision_is_reported_without_writes(self):
        (self.root / "litai" / "Components/scheduler-wrapper").mkdir(parents=True)
        with chdir(self.root):
            before = self.snapshot()
            status, envelope = invoke(
                "onboard",
                "adopt",
                ".",
                "--profile",
                "convert",
                "--implementation-directory",
                "scheduler",
                "--wrapper-component",
                "components/scheduler-wrapper",
            )
            self.assertEqual(status, 0, envelope)
            self.assertIn(
                "litai/components/scheduler-wrapper",
                envelope["result"]["conversion"]["retained_placement"][
                    "source_collisions"
                ],
            )
            self.assertIn(
                {
                    "code": "retained-layout.source-collision",
                    "path": "litai/components/scheduler-wrapper",
                },
                envelope["result"]["blockers"],
            )
            self.assertEqual(self.snapshot(), before)

    def test_selected_layout_reports_existing_framework_file_collisions(self):
        (self.root / "AGENTS.md").write_text(
            "Original instructions\n", encoding="utf-8"
        )
        (self.root / "litai" / "docs").mkdir(parents=True)
        (self.root / "litai" / "docs/README.md").write_text(
            "Original guide\n", encoding="utf-8"
        )
        (self.root / "litai" / ".literate").mkdir(parents=True)
        with chdir(self.root):
            before = self.snapshot()
            status, envelope = invoke(
                "onboard",
                "adopt",
                ".",
                "--profile",
                "convert",
                "--implementation-directory",
                "scheduler",
            )
            self.assertEqual(status, 0, envelope)
            self.assertEqual(
                envelope["result"]["conversion"]["retained_placement"][
                    "source_collisions"
                ],
                ["litai/docs/README.md"],
            )
            self.assertFalse(envelope["result"]["apply_supported"])
            self.assertEqual(self.snapshot(), before)

    def test_shared_metadata_ancestor_preserves_unreserved_original_inputs(self):
        original = self.root / ".literate/native/original.bin"
        original.parent.mkdir(parents=True)
        original.write_bytes(b"original\r\n\x00")
        with chdir(self.root):
            before = self.snapshot()
            status, envelope = invoke(
                "onboard",
                "adopt",
                ".",
                "--profile",
                "convert",
                "--implementation-directory",
                ".",
            )
            self.assertEqual(status, 0, envelope)
            self.assertEqual(
                envelope["result"]["conversion"]["retained_placement"][
                    "source_collisions"
                ],
                [],
            )
            self.assertFalse(envelope["result"]["writes"])
            self.assertTrue(envelope["result"]["apply_supported"])
            self.assertEqual(self.snapshot(), before)

    def test_exact_framework_file_and_blocked_ancestor_are_collisions(self):
        for coordinate in (
            "litai/.literate/retained-layout.json",
            "litai/.literate/initialization-origin.json",
            "litai/.literate/initialization-baseline.json",
            "litai/.literate/harness-inventory.json",
            "litai/.literate/legacy-harness-baseline.json",
            "litai/.literate/legacy-wrapper-parity.json",
            "litai/.literate/legacy-lift-shift.json",
            "litai/.literate/imports.json",
            "litai/.literate/repository-parent.json",
            "litai/.literate/repository-lineage.json",
            "litai/docs/decisions/0001-legacy-project-lift-and-shift.md",
            "litai/docs/decisions/0002-native-literate-ai-rewrite.md",
            "litai/docs/roadmap/native-rewrite-program.md",
            "litai/skills/specification-to-source/legacy-project-shim/SKILL.md",
            "litai/flavors/legacy-project-shim/flavor.md",
            "litai/flavors/legacy-project-shim/openspec/spec.md",
            "litai/workflows/legacy-adoption/workflow.md",
            "litai/routing/legacy-adoption.json",
        ):
            with self.subTest(coordinate=coordinate):
                original = self.root / coordinate
                original.parent.mkdir(parents=True, exist_ok=True)
                original.write_bytes(b"original\n")
                with chdir(self.root):
                    before = self.snapshot()
                    status, envelope = invoke(
                        "onboard",
                        "adopt",
                        ".",
                        "--profile",
                        "convert",
                        "--implementation-directory",
                        ".",
                    )
                    self.assertEqual(status, 0, envelope)
                    self.assertEqual(
                        envelope["result"]["conversion"]["retained_placement"][
                            "source_collisions"
                        ],
                        [coordinate],
                    )
                    self.assertEqual(self.snapshot(), before)
                original.unlink()
        (self.root / "litai" / ".literate").rmdir()
        (self.root / "litai" / ".literate").write_bytes(b"original ancestor file\n")
        with chdir(self.root):
            before = self.snapshot()
            status, envelope = invoke(
                "onboard",
                "adopt",
                ".",
                "--profile",
                "convert",
                "--implementation-directory",
                ".",
            )
            self.assertEqual(status, 0, envelope)
            collisions = envelope["result"]["conversion"]["retained_placement"][
                "source_collisions"
            ]
            self.assertIn("litai/.literate/retained-layout.json", collisions)
            self.assertEqual(self.snapshot(), before)

    @unittest.skipUnless(os.name != "nt" and shutil.which("make"), "POSIX Make fixture")
    def test_plan_from_target_is_read_only_and_exact_reviewed_identity_applies(self):
        with chdir(self.root), mock.patch.dict(os.environ, {"OBJ_DIR": ""}):
            before = self.snapshot()
            first = self.plan()
            self.assertEqual(self.snapshot(), before)
            second = self.plan()
            self.assertEqual(first["plan_identity"], second["plan_identity"])
            self.assertEqual(self.snapshot(), before)
            status, applied = invoke(
                "onboard",
                "adopt",
                ".",
                "--source-intelligence-provider",
                "none",
                "--apply",
                "--acknowledge",
                "--expect-plan",
                first["plan_identity"],
                "--profile",
                "convert",
            )
            self.assertEqual(status, 0, applied)
            retained = (
                self.root
                / "litai/components/legacy-project-wrapper/implementation/app.py"
            )
            self.assertEqual(retained.read_bytes(), before["app.py"][1])
            # Applying remains mutagenic and writes timing spans inside litai/_build.
            self.assertTrue(read_performance_spans(self.root / "litai" / "_build"))
            self.assertFalse((self.root / "_build").exists())

    def test_explicit_object_root_does_not_make_read_only_plan_write(self):
        with chdir(self.root):
            for location in ("custom-output", str(self.root / "absolute-output")):
                with (
                    self.subTest(location=Path(location).name),
                    mock.patch.dict(os.environ, {"OBJ_DIR": location}),
                ):
                    before = self.snapshot()
                    first = self.plan()
                    self.assertEqual(self.snapshot(), before)
                    self.assertEqual(
                        self.plan()["plan_identity"], first["plan_identity"]
                    )

    def test_actual_source_drift_still_refuses_reviewed_plan(self):
        with chdir(self.root), mock.patch.dict(os.environ, {"OBJ_DIR": ""}):
            plan = self.plan()
            (self.root / "new_source.py").write_text("print('new')\n", encoding="utf-8")
            before = self.snapshot()
            status, result = invoke(
                "onboard",
                "adopt",
                ".",
                "--source-intelligence-provider",
                "none",
                "--apply",
                "--acknowledge",
                "--expect-plan",
                plan["plan_identity"],
                "--profile",
                "convert",
            )
            self.assertEqual(status, 2, result)
            self.assertEqual(result["error"]["code"], "operator.onboard_plan_changed")
            self.assertEqual((self.root / "app.py").read_bytes(), before["app.py"][1])
            self.assertFalse((self.root / "literate.project.json").exists())

    def test_preexisting_build_content_remains_in_reviewed_quarantine(self):
        build = self.root / "_build"
        build.mkdir()
        (build / "valuable-object.txt").write_bytes(b"retained operator content")
        with chdir(self.root), mock.patch.dict(os.environ, {"OBJ_DIR": ""}):
            before = self.snapshot()
            plan = self.plan()
            self.assertIn("_build", plan["conversion"]["quarantine"]["entries"])
            self.assertEqual(self.snapshot(), before)

    def test_create_plan_leaves_target_and_ambient_build_directory_absent(self):
        parent = self.root.parent
        target = parent / "new-project"
        with chdir(parent), mock.patch.dict(os.environ, {"OBJ_DIR": ""}):
            status, envelope = invoke(
                "onboard",
                "create",
                str(target),
                "--flavor",
                "python",
                "--flavor",
                "macos",
                "--flavor",
                "bazel",
                "--source-intelligence-provider",
                "none",
            )
            self.assertEqual(status, 0, envelope)
            self.assertFalse(envelope["result"]["writes"])
            self.assertFalse(target.exists())
            self.assertFalse((parent / "_build").exists())


if __name__ == "__main__":
    unittest.main()
