"""Reviewed onboard baselines for a real Cargo workspace."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from literate_ai.adapters.project_initialization import host_platform_selector
from tests.support.fixtures_test_project_cli import invoke


class CargoOnboardBaselineTests(unittest.TestCase):
    @unittest.skipUnless(
        shutil.which("cargo") and shutil.which("make"),
        "native Cargo and Make are not installed",
    )
    def test_converted_rust_and_c_wrapper_reaches_authority_gate(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            (root / "src").mkdir()
            (root / "Cargo.toml").write_text(
                '[package]\nname = "retained"\nversion = "0.1.0"\nedition = "2021"\n'
            )
            (root / "src/lib.rs").write_text("#[test]\nfn retained_test() {}\n")
            (root / "src/native.c").write_text("int retained(void) { return 0; }\n")
            arguments = (
                "onboard",
                "adopt",
                str(root),
                "--profile",
                "convert",
                "--default-branch",
                "main",
                "--retained-build-command",
                "cargo build --release --offline",
            )
            status, planned = invoke(*arguments)
            self.assertEqual(status, 0, planned)
            self.assertTrue(planned["result"]["apply_supported"], planned)
            status, applied = invoke(
                *arguments,
                "--apply",
                "--acknowledge",
                "--expect-plan",
                planned["result"]["plan_identity"],
            )
            self.assertEqual(status, 0, applied)

            manifest = json.loads((root / "litai/literate.project.json").read_bytes())
            wrapper = "litai/components/legacy-project-wrapper"
            defaults = manifest["default_flavor_selectors"]
            self.assertIn("+flavor://literate-ai/build-cargo", defaults)
            self.assertIn(host_platform_selector(), defaults)
            self.assertEqual(
                manifest["component_flavor_selectors"][wrapper],
                ["+flavor://legacy-adoption/build-legacy-shim"],
            )
            status, locked = invoke("lock", str(root / wrapper), "--check")
            self.assertEqual(status, 0, locked)

            status, built = invoke("build", wrapper, "--project", str(root))
            self.assertNotEqual(status, 0, built)
            self.assertEqual(
                built["error"]["code"],
                "rebuild.conversion_authority_not_qualified",
                built,
            )

    @unittest.skipUnless(
        shutil.which("cargo") and shutil.which("make"),
        "native Cargo and Make are not installed",
    )
    def test_single_cargo_root_uses_reviewed_baseline_commands(self):
        base = tempfile.TemporaryDirectory()
        self.addCleanup(base.cleanup)
        root = Path(base.name).resolve() / "cargo-workspace"
        root.mkdir()
        (root / "Cargo.toml").write_text(
            '[workspace]\nmembers = ["healthy", "unavailable"]\nresolver = "2"\n'
        )
        for name in ("healthy", "unavailable"):
            member = root / name
            (member / "src").mkdir(parents=True)
            (member / "Cargo.toml").write_text(
                f'[package]\nname = "{name}"\nversion = "0.1.0"\nedition = "2021"\n'
            )
            assertion = (
                "assert_eq!(2 + 2, 4);"
                if name == "healthy"
                else 'panic!("this upstream test is not in the selected baseline");'
            )
            (member / "src/lib.rs").write_text(
                "#[cfg(test)] mod tests { #[test] fn actual_case() { "
                + assertion
                + " } }\n"
            )
        broad = subprocess.run(
            ["cargo", "test", "--offline", "--workspace", "-j", "1"],
            cwd=root,
            env={
                **os.environ,
                "CARGO_TARGET_DIR": str(root.parent / "cargo-artifacts"),
            },
            capture_output=True,
            timeout=120,
        )
        self.assertNotEqual(broad.returncode, 0)
        self.assertIn(
            b"this upstream test is not in the selected baseline",
            broad.stdout + broad.stderr,
        )
        original = {
            path.relative_to(root): path.read_bytes()
            for path in root.rglob("*")
            if path.is_file()
        }
        selection_path = root.parent / "cargo-selection.json"
        commands = [
            {
                "id": phase,
                "command": command,
                "cwd": ".",
                "evidence": "Cargo.toml",
            }
            for phase, command in (
                ("build", "cargo build --locked --offline -j 1"),
                ("test", "cargo test --locked --offline -p healthy -j 1"),
                ("package", "cargo package --list --offline --allow-dirty"),
            )
        ]
        selection = {
            "schema": "literate-ai/monorepo-adoption-selection@1",
            "components": [{"name": "workspace", "root": ".", "commands": commands}],
            "shared_sources": [],
        }
        arguments = (
            "onboard",
            "adopt",
            str(root),
            "--root-plan",
            str(selection_path),
            "--run-baseline",
            "--allow-unready",
            "--default-branch",
            "main",
            "--source-intelligence-provider",
            "none",
            "--profile",
            "convert",
        )
        selection_path.write_text(json.dumps({**selection, "components": []}))
        status, refused = invoke(*arguments)
        self.assertNotEqual(status, 0, refused)
        self.assertEqual(refused["error"]["code"], "monorepo.selection_invalid")
        status, detected_envelope = invoke(*arguments[:3], *arguments[5:])
        self.assertEqual(status, 0, detected_envelope)
        detected_stages = detected_envelope["result"]["conversion"][
            "proposed_wrapper_stages"
        ]
        test_only = json.loads(json.dumps(selection))
        test_only["components"][0]["commands"] = [commands[1]]
        selection_path.write_text(json.dumps(test_only))
        status, scoped_envelope = invoke(*arguments)
        self.assertEqual(status, 0, scoped_envelope)
        scoped_stages = scoped_envelope["result"]["conversion"][
            "proposed_wrapper_stages"
        ]
        self.assertEqual(
            [
                stage
                for stage in scoped_stages
                if stage["id"].split(".", 1)[0] != "test"
            ],
            [
                stage
                for stage in detected_stages
                if stage["id"].split(".", 1)[0] != "test"
            ],
        )
        self.assertTrue(
            {"build", "package"}.issubset(
                {stage["id"].split(".", 1)[0] for stage in detected_stages}
            )
        )
        self.assertEqual(
            [
                stage["command"]
                for stage in scoped_stages
                if stage["id"].split(".", 1)[0] == "test"
            ],
            [commands[1]["command"]],
        )
        selection_path.write_text(json.dumps(selection))
        status, envelope = invoke(*arguments)
        self.assertEqual(status, 0, envelope)
        plan = envelope["result"]
        self.assertTrue(plan["apply_supported"], plan)
        selected_phases = {command["id"] for command in commands}
        planned_stages = plan["conversion"]["proposed_wrapper_stages"]
        self.assertEqual(
            [
                stage["command"]
                for stage in planned_stages
                if stage["id"].split(".", 1)[0] in selected_phases
            ],
            [command["command"] for command in commands],
        )
        self.assertEqual(
            [
                stage
                for stage in planned_stages
                if stage["id"].split(".", 1)[0] not in selected_phases
            ],
            [
                stage
                for stage in detected_stages
                if stage["id"].split(".", 1)[0] not in selected_phases
            ],
        )
        self.assertEqual(
            {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*")
                if path.is_file()
            },
            original,
        )
        selected_bytes = selection_path.read_bytes()
        changed_selection = json.loads(selected_bytes)
        changed_selection["components"][0]["commands"][1]["command"] += " -- --ignored"
        selection_path.write_text(json.dumps(changed_selection))
        status, refused = invoke(
            *arguments,
            "--apply",
            "--acknowledge",
            "--expect-plan",
            plan["plan_identity"],
        )
        self.assertNotEqual(status, 0, refused)
        self.assertEqual(refused["error"]["code"], "operator.onboard_plan_changed")
        selection_path.write_bytes(selected_bytes)
        from literate_ai.adapters import project_initialization as adoption

        quarantine = adoption._quarantine_existing_tree
        changed_path = Path("healthy/src/lib.rs")
        concurrent_bytes = original[changed_path] + b"\n// concurrent source edit\n"
        race_root = root.parent / "cargo-concurrent-change"
        shutil.copytree(root, race_root)
        race_arguments = (*arguments[:2], str(race_root), *arguments[3:])
        status, race_envelope = invoke(*race_arguments)
        self.assertEqual(status, 0, race_envelope)
        race_plan = race_envelope["result"]
        retained_quarantines = []
        foreign_bytes = b"concurrent root file must survive refusal\n"

        def change_after_quarantine(target):
            moved = quarantine(target)
            self.assertIsNotNone(moved)
            retained = target / moved["directory"]
            retained_quarantines.append(retained)
            (retained / changed_path).write_bytes(concurrent_bytes)
            (target / "new-concurrent.txt").write_bytes(foreign_bytes)
            return moved

        with mock.patch.object(
            adoption, "_quarantine_existing_tree", side_effect=change_after_quarantine
        ):
            status, refused = invoke(
                *race_arguments,
                "--apply",
                "--acknowledge",
                "--expect-plan",
                race_plan["plan_identity"],
            )
        self.assertNotEqual(status, 0, refused)
        self.assertEqual(refused["error"]["code"], "monorepo.source_changed")
        self.assertIn("recovery incomplete", json.dumps(refused))
        self.assertEqual(len(retained_quarantines), 1)
        retained = retained_quarantines[0]
        self.assertEqual((retained / changed_path).read_bytes(), concurrent_bytes)
        self.assertEqual((race_root / "new-concurrent.txt").read_bytes(), foreign_bytes)
        self.assertFalse((race_root / "literate.project.json").exists())
        for relative, content in original.items():
            if relative != changed_path:
                self.assertEqual((retained / relative).read_bytes(), content)
            self.assertEqual((root / relative).read_bytes(), content)
        # The refused transaction remains intact; the separate unchanged source
        # earns its own current plan and completes the real selected baseline.
        status, envelope = invoke(*arguments)
        self.assertEqual(status, 0, envelope)
        plan = envelope["result"]
        status, applied = invoke(
            *arguments,
            "--apply",
            "--acknowledge",
            "--expect-plan",
            plan["plan_identity"],
        )
        self.assertEqual(status, 0, applied)
        self.assertTrue(applied["ok"], applied)
        self.assertTrue((root / "litai" / "literate.project.json").is_file())
        baseline = json.loads(
            (root / "litai/.literate/legacy-harness-baseline.json").read_text()
        )
        self.assertEqual(baseline["state"], "passed")
        lift_shift = json.loads(
            (root / "litai/.literate/legacy-lift-shift.json").read_text()
        )
        self.assertEqual(lift_shift["state"], "passed")
        implementation = root / lift_shift["implementation_directory"]
        for relative, content in original.items():
            self.assertEqual((implementation / relative).read_bytes(), content)
        self.assertEqual(
            [phase["command"] for phase in baseline["phases"]],
            [command["command"] for command in commands],
        )
        self.assertTrue(all(phase["exit_code"] == 0 for phase in baseline["phases"]))
