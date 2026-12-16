"""Public CLI adoption and update against a live Cargo repository."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from literate_ai.adapters import native_project_bootstrap
from tests.e2e.test_adopt_cli_pilots import _invoke_json


class RustCargoNativePilotTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name).resolve()
        self.root = self.base / "cargo-pilot"
        self.root.mkdir()
        self.target_dir = self.base / "cargo-target"
        files = {
            "Cargo.toml": (
                b'[package]\nname = "cargo-pilot"\nversion = "0.1.0"\n'
                b'edition = "2021"\n'
            ),
            "src/lib.rs": (
                b"pub fn add(left: i32, right: i32) -> i32 {\n"
                b"    left + right\n"
                b"}\n\n"
                b"#[cfg(test)]\nmod tests {\n"
                b"    use super::add;\n"
                b"    #[test]\n    fn adds_numbers() {\n"
                b"        assert_eq!(add(2, 2), 4);\n"
                b"    }\n}\n"
            ),
            ".github/workflows/rust.yml": (
                b"name: rust\non: [push]\njobs:\n  test:\n"
                b"    runs-on: ubuntu-latest\n    steps:\n"
                b"      - run: cargo test --offline\n"
            ),
            ".gitignore": b"/Cargo.lock\n/target/\n",
            "AGENTS.md": b"Keep Cargo workspace layout intact.\n",
            "README.md": b"# Cargo pilot\n",
        }
        for relative, content in files.items():
            path = self.root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        self.git("init", "-q", "-b", "main")
        self.git("add", ".")
        self.git(
            "-c",
            "user.name=Pilot",
            "-c",
            "user.email=pilot@example.test",
            "commit",
            "-qm",
            "initial cargo repository",
        )
        self.original = {
            relative: (
                hashlib.sha256(content).hexdigest(),
                (self.root / relative).stat().st_mode,
            )
            for relative, content in files.items()
        }

    def git(self, *args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(self.root), *args],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        ).stdout.strip()

    def assert_original(self) -> None:
        for relative, (digest, mode) in self.original.items():
            path = self.root / relative
            self.assertEqual(
                hashlib.sha256(path.read_bytes()).hexdigest(), digest, relative
            )
            self.assertEqual(path.stat().st_mode, mode, relative)

    @unittest.skipUnless(shutil.which("cargo"), "cargo is not installed")
    def test_rust_cargo_native_pilot_repeat_failure_upgrade_and_removal(self) -> None:
        status, first_plan = _invoke_json("onboard", "adopt", str(self.root))
        self.assertEqual(status, 0, first_plan)
        status, second_plan = _invoke_json("onboard", "adopt", str(self.root))
        self.assertEqual(status, 0, second_plan)
        self.assertEqual(
            first_plan["result"]["plan_identity"],
            second_plan["result"]["plan_identity"],
        )
        self.assertEqual(first_plan["result"]["external_files"], [])
        self.assertFalse((self.root / "litai").exists())
        self.assert_original()

        plan_id = str(first_plan["result"]["plan_identity"])
        status, applied = _invoke_json(
            "onboard",
            "adopt",
            str(self.root),
            "--apply",
            "--acknowledge",
            "--expect-plan",
            plan_id,
        )
        self.assertEqual(status, 0, applied)
        self.assertTrue(applied["result"]["applied"])
        self.assertFalse(applied["result"]["initialization"]["admitted"])
        self.assertTrue(
            all(
                path.startswith("litai/")
                for path in applied["result"]["initialization"]["created"]
            )
        )
        self.assert_original()

        status, validated = _invoke_json("project", "validate", str(self.root))
        self.assertEqual(status, 0, validated)
        status, status_envelope = _invoke_json("status", "--project", str(self.root))
        self.assertEqual(status, 0, status_envelope)
        handoff = status_envelope["result"]["native_delivery"]["handoff"]
        self.assertIn(
            {"kind": "cargo-manifest", "command": "cargo test"},
            handoff["native_checks"],
        )
        self.assertIn(
            {"kind": "forge-workflow", "path": ".github/workflows/rust.yml"},
            handoff["native_checks"],
        )

        # Repeat adoption refuses without changing any bytes.
        status, repeated = _invoke_json("onboard", "adopt", str(self.root))
        self.assertNotEqual(status, 0, repeated)
        self.assertEqual(
            repeated["error"]["code"], "original_adoption.already-initialized"
        )
        self.assert_original()

        # Native Cargo tests catch a seeded failure and pass once repaired.
        cargo_env = {**os.environ, "CARGO_TARGET_DIR": str(self.target_dir)}
        passed = subprocess.run(
            ["cargo", "test", "--offline", "-j", "1"],
            cwd=self.root,
            env=cargo_env,
            capture_output=True,
            timeout=120,
        )
        self.assertEqual(passed.returncode, 0, passed.stderr.decode("utf-8", "replace"))

        lib_rs = self.root / "src/lib.rs"
        original_lib = lib_rs.read_bytes()
        lib_rs.write_bytes(original_lib.replace(b"left + right", b"left - right"))
        failed = subprocess.run(
            ["cargo", "test", "--offline", "-j", "1"],
            cwd=self.root,
            env=cargo_env,
            capture_output=True,
            timeout=120,
        )
        self.assertNotEqual(failed.returncode, 0)
        lib_rs.write_bytes(original_lib)
        repaired = subprocess.run(
            ["cargo", "test", "--offline", "-j", "1"],
            cwd=self.root,
            env=cargo_env,
            capture_output=True,
            timeout=120,
        )
        self.assertEqual(
            repaired.returncode, 0, repaired.stderr.decode("utf-8", "replace")
        )

        # Unchanged update causes zero churn; simulated upstream template upgrade
        # preserves a local policy overlay without touching native source.
        before_update = {
            str(p.relative_to(self.root)): p.read_bytes()
            for p in (self.root / "litai").rglob("*")
            if p.is_file() and ".litai-locks" not in p.parts
        }
        status, no_churn = _invoke_json("update", str(self.root), "--apply")
        self.assertEqual(status, 0, no_churn)
        after_update = {
            str(p.relative_to(self.root)): p.read_bytes()
            for p in (self.root / "litai").rglob("*")
            if p.is_file() and ".litai-locks" not in p.parts
        }
        self.assertEqual(before_update, after_update)

        policy_path = self.root / "litai/docs/adoption.md"
        local_policy = policy_path.read_bytes() + b"\nCargo workspace review policy.\n"
        policy_path.write_bytes(local_policy)
        upgraded_templates = native_project_bootstrap.native_template_files()
        upgraded_templates["litai/docs/adoption.md"] = upgraded_templates[
            "litai/docs/adoption.md"
        ].replace(b"# Native repository adoption", b"# Upgraded native adoption")
        with mock.patch.object(
            native_project_bootstrap,
            "native_template_files",
            return_value=upgraded_templates,
        ):
            status, upgraded = _invoke_json("update", str(self.root), "--apply")
            self.assertEqual(status, 0, upgraded)
        self.assertIn(
            "litai/docs/adoption.md", upgraded["result"]["application"]["merged"]
        )
        self.assertIn(b"Cargo workspace review policy.", policy_path.read_bytes())
        self.assertIn(b"# Upgraded native adoption", policy_path.read_bytes())
        self.assert_original()

        # Commit, remove owned files while retaining customized policy, then verify
        # re-adoption works cleanly once litai/ is removed.
        self.git("add", "litai")
        self.git(
            "-c",
            "user.name=Pilot",
            "-c",
            "user.email=pilot@example.test",
            "commit",
            "-qm",
            "commit native cargo profile",
        )
        status, removal_plan = _invoke_json("onboard", "remove", str(self.root))
        self.assertEqual(status, 0, removal_plan)
        self.assertEqual(
            removal_plan["result"]["retained"]["litai/docs/adoption.md"], "customized"
        )
        status, removed = _invoke_json(
            "onboard",
            "remove",
            str(self.root),
            "--apply",
            "--acknowledge",
            "--expect-plan",
            str(removal_plan["result"]["plan_identity"]),
        )
        self.assertEqual(status, 0, removed)
        self.assertEqual(removed["result"]["state"], "removed")
        self.assertFalse(removed["result"]["committed"])
        self.assertTrue(policy_path.is_file())
        self.assertFalse((self.root / "litai/literate.project.json").exists())
        self.assert_original()

        # Complete native Git removal including custom file, then re-adopt cleanly.
        self.git("rm", "-rf", "--quiet", "litai")
        shutil.rmtree(self.root / "litai", ignore_errors=True)
        self.git(
            "-c",
            "user.name=Pilot",
            "-c",
            "user.email=pilot@example.test",
            "commit",
            "-qm",
            "remove native profile completely",
        )
        status, readopt_plan = _invoke_json("onboard", "adopt", str(self.root))
        self.assertEqual(status, 0, readopt_plan)
        status, readopted = _invoke_json(
            "onboard",
            "adopt",
            str(self.root),
            "--apply",
            "--acknowledge",
            "--expect-plan",
            str(readopt_plan["result"]["plan_identity"]),
        )
        self.assertEqual(status, 0, readopted)
        self.assertTrue((self.root / "litai/literate.project.json").is_file())
        self.assert_original()
