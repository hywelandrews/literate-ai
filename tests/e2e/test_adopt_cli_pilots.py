"""Public CLI adoption pilots, legacy conversion compatibility, and guidance parity."""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from literate_ai.cli.dispatch import main
from tests.support.fixtures_test_operator_adoption import TtyStringIO
from tests.support.native_repository import NativeRepositoryFixture

REPO_ROOT = Path(__file__).resolve().parents[2]


def _invoke_tty(*arguments: str) -> tuple[int, str, str]:
    stdout = TtyStringIO()
    stderr = TtyStringIO()
    with mock.patch.dict(os.environ, {"LITAI_NO_SELF_UPDATE": "1"}):
        status = main(arguments, stdout=stdout, stderr=stderr)
    return status, stdout.getvalue(), stderr.getvalue()


def _invoke_json(*arguments: str) -> tuple[int, dict[str, object]]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    with mock.patch.dict(os.environ, {"LITAI_NO_SELF_UPDATE": "1"}):
        status = main(("--json", *arguments), stdout=stdout, stderr=stderr)
    payload = (
        stdout.getvalue() if status == 0 else (stderr.getvalue() or stdout.getvalue())
    )
    return status, json.loads(payload)


class AdoptCliHumanOutputTests(NativeRepositoryFixture):
    def test_human_plan_and_apply_show_external_files_and_layout_effects(self) -> None:
        status, text, err = _invoke_tty("onboard", "adopt", str(self.root))
        self.assertEqual(status, 0, err)
        self.assertIn("Literate AI onboard adopt: plan", text)
        self.assertIn("Profile: native (in-place; preserves native source", text)
        self.assertIn(
            "External integration files: none (writes stay under litai/)", text
        )
        self.assertIn("--expect-plan sha256:", text)
        self.assertIn("Next: litai status --project", text)
        self.assertIn("Next: litai project validate", text)
        self.assertFalse((self.root / "litai").exists())
        self.assert_original()

        status, convert_text, err = _invoke_tty(
            "onboard", "adopt", str(self.root), "--profile", "convert"
        )
        self.assertEqual(status, 0, err)
        self.assertIn("Profile: convert (", convert_text)
        self.assertIn("components/legacy-project-wrapper/implementation", convert_text)
        self.assertFalse((self.root / "litai").exists())
        self.assert_original()

        status, convert_json = _invoke_json(
            "onboard", "adopt", str(self.root), "--profile", "convert"
        )
        self.assertEqual(status, 0, convert_json)
        self.assertEqual(convert_json["result"]["profile"], "convert")
        self.assertIn(
            "components/legacy-project-wrapper/implementation",
            convert_json["result"]["source_layout_effect"],
        )

        status, delegate_plan_text, err = _invoke_tty(
            "onboard",
            "adopt",
            str(self.root),
            "--provider-delegate",
            "cursor",
        )
        self.assertEqual(status, 0, err)
        self.assertIn(
            "External integration files:\n  - .cursor/rules/literate-ai.mdc",
            delegate_plan_text,
        )
        self.assertFalse((self.root / ".cursor/rules/literate-ai.mdc").exists())

        status, delegate_plan_json = _invoke_json(
            "onboard",
            "adopt",
            str(self.root),
            "--provider-delegate",
            "cursor",
        )
        self.assertEqual(status, 0, delegate_plan_json)
        plan_id = delegate_plan_json["result"]["plan_identity"]

        status, applied_text, err = _invoke_tty(
            "onboard",
            "adopt",
            str(self.root),
            "--provider-delegate",
            "cursor",
            "--apply",
            "--acknowledge",
            "--expect-plan",
            str(plan_id),
        )
        self.assertEqual(status, 0, err)
        self.assertIn("Literate AI onboard adopt: applied", applied_text)
        self.assertIn("  - .cursor/rules/literate-ai.mdc", applied_text)
        self.assertTrue((self.root / ".cursor/rules/literate-ai.mdc").is_file())
        self.assert_original()

        self.git("add", "litai", ".cursor")
        self.git(
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=fixture@example.test",
            "commit",
            "-qm",
            "commit native adoption with cursor delegate",
        )

        status, remove_plan_json = _invoke_json("onboard", "remove", str(self.root))
        self.assertEqual(status, 0, remove_plan_json)
        self.assertEqual(
            remove_plan_json["result"]["external_files"],
            [".cursor/rules/literate-ai.mdc"],
        )
        remove_plan_id = remove_plan_json["result"]["plan_identity"]

        status, remove_plan_text, err = _invoke_tty("onboard", "remove", str(self.root))
        self.assertEqual(status, 0, err)
        self.assertIn("Literate AI onboard remove: plan", remove_plan_text)
        self.assertIn(f"Project: {self.root}", remove_plan_text)
        self.assertIn(
            "External integration files:\n  - .cursor/rules/literate-ai.mdc",
            remove_plan_text,
        )
        self.assertIn(f"--expect-plan {remove_plan_id}", remove_plan_text)

        status, removed_text, err = _invoke_tty(
            "onboard",
            "remove",
            str(self.root),
            "--apply",
            "--acknowledge",
            "--expect-plan",
            str(remove_plan_id),
        )
        self.assertEqual(status, 0, err)
        self.assertIn("Literate AI onboard remove: removed", removed_text)
        self.assertIn("Staged deletions:", removed_text)
        self.assertIn("  - .cursor/rules/literate-ai.mdc", removed_text)
        self.assertFalse((self.root / ".cursor/rules/literate-ai.mdc").exists())
        self.assertTrue((self.root / ".github/workflows/native.yml").is_file())
        self.assertEqual(
            (self.root / "AGENTS.md").read_bytes(),
            b"Custom project instructions: preserve this file.\n",
        )

    def test_native_profile_rejects_conversion_options_without_writes(self) -> None:
        cases = (
            ("--flavor", "lang-python"),
            ("--run-baseline",),
            ("--allow-unready",),
            ("--source-intelligence-provider", "codegraph-cli"),
        )
        for flags in cases:
            with self.subTest(flags=flags):
                refused = self.cli("onboard", "adopt", self.root, *flags, success=False)
                self.assertEqual(
                    refused["error"]["code"], "operator.native_profile_options"
                )
        self.assertFalse((self.root / "litai").exists())
        self.assert_original()


class LegacyConversionCompatibilityTests(unittest.TestCase):
    def _make_legacy_repo(self, directory: Path) -> dict[str, bytes]:
        directory.mkdir(parents=True)
        files = {
            "Makefile": (
                b"build:\n\t@true\ntest:\n"
                b"\tpython3 -c 'import app; assert app.answer() == 42'\n"
            ),
            "app.py": b"def answer():\n    return 42\n",
        }
        for relative, content in files.items():
            (directory / relative).write_bytes(content)
        subprocess.run(
            ["git", "-C", str(directory), "init", "-q", "-b", "main"],
            check=True,
            timeout=20,
        )
        subprocess.run(
            ["git", "-C", str(directory), "add", "."],
            check=True,
            timeout=20,
        )
        subprocess.run(
            [
                "git",
                "-C",
                str(directory),
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=fixture@example.test",
                "commit",
                "-qm",
                "legacy baseline",
            ],
            check=True,
            timeout=20,
        )
        return files

    @unittest.skipUnless(os.name != "nt" and shutil.which("make"), "POSIX Make fixture")
    def test_explicit_convert_profile_and_init_convert_remain_compatible(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name).resolve()

        # 1. Explicit `litai onboard adopt --profile convert`
        via_onboard = base / "via-onboard"
        expected_onboard = self._make_legacy_repo(via_onboard)
        status, plan = _invoke_json(
            "onboard",
            "adopt",
            str(via_onboard),
            "--profile",
            "convert",
            "--default-branch",
            "main",
        )
        self.assertEqual(status, 0, plan)
        self.assertEqual(plan["result"]["landing_stage"], "wrapped")
        self.assertEqual(plan["result"]["profile"], "convert")
        status, applied = _invoke_json(
            "onboard",
            "adopt",
            str(via_onboard),
            "--profile",
            "convert",
            "--default-branch",
            "main",
            "--apply",
            "--acknowledge",
            "--expect-plan",
            str(plan["result"]["plan_identity"]),
        )
        self.assertEqual(status, 0, applied)
        self.assertTrue((via_onboard / "litai" / "literate.project.json").is_file())
        impl_onboard = (
            via_onboard / "litai/components/legacy-project-wrapper/implementation"
        )
        for relative, content in expected_onboard.items():
            self.assertEqual((impl_onboard / relative).read_bytes(), content)

        # 2. Lower-level `litai init --convert --plan` and `litai init --convert`
        via_init = base / "via-init"
        expected_init = self._make_legacy_repo(via_init)
        status, init_plan = _invoke_json(
            "init",
            "--convert",
            "--plan",
            str(via_init),
            "--default-branch",
            "main",
        )
        self.assertEqual(status, 0, init_plan)
        self.assertFalse(init_plan["result"]["writes"])
        self.assertEqual(init_plan["result"]["landing_stage"], "wrapped")
        status, init_applied = _invoke_json(
            "init",
            "--convert",
            str(via_init),
            "--default-branch",
            "main",
        )
        self.assertEqual(status, 0, init_applied)
        self.assertTrue((via_init / "litai" / "literate.project.json").is_file())
        impl_init = via_init / "litai/components/legacy-project-wrapper/implementation"
        for relative, content in expected_init.items():
            self.assertEqual((impl_init / relative).read_bytes(), content)


class AdoptGuidanceAndSkillConsistencyTests(unittest.TestCase):
    def test_cli_help_docs_and_skills_agree_with_native_default(self) -> None:
        help_top = subprocess.run(
            [sys.executable, "-m", "literate_ai.cli", "help"],
            cwd=REPO_ROOT,
            env={**os.environ, "LITAI_NO_SELF_UPDATE": "1"},
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(help_top.returncode, 0, help_top.stderr)
        self.assertIn("litai onboard create | adopt | remove", help_top.stdout)
        self.assertIn("--profile convert", help_top.stdout)

        help_adopt = subprocess.run(
            [sys.executable, "-m", "literate_ai.cli", "help", "onboard", "adopt"],
            cwd=REPO_ROOT,
            env={**os.environ, "LITAI_NO_SELF_UPDATE": "1"},
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(help_adopt.returncode, 0, help_adopt.stderr)
        self.assertIn("--profile {native,convert}", help_adopt.stdout)
        self.assertIn("--provider-delegate {cursor}", help_adopt.stdout)
        self.assertIn("native preserves source/build/CI in place", help_adopt.stdout)

        # Skills and onboarding entry points distinguish native adoption vs conversion.
        root_skill = " ".join(
            (REPO_ROOT / "SKILL.md").read_text(encoding="utf-8").split()
        )
        self.assertIn("Native adoption", root_skill)
        self.assertIn("--profile convert", root_skill)
        self.assertIn(
            "Follow `skills/agent/convert-project/SKILL.md` only for explicitly "
            "selected conversion.",
            root_skill,
        )

        template_skill = " ".join(
            (REPO_ROOT / "src/literate_ai/project_template/SKILL.md")
            .read_text(encoding="utf-8")
            .split()
        )
        self.assertIn("Default native adoption", template_skill)
        self.assertIn("--profile convert", template_skill)

        convert_skill = " ".join(
            (REPO_ROOT / "skills/agent/convert-project/SKILL.md")
            .read_text(encoding="utf-8")
            .split()
        )
        self.assertIn(
            "ordinary native adoption does not activate this skill", convert_skill
        )
        self.assertIn("litai onboard adopt PATH --profile convert", convert_skill)

        # Maintained user documentation agrees with actual defaults and documents
        # explicit conversion's source-layout effects.
        readme = " ".join((REPO_ROOT / "README.md").read_text(encoding="utf-8").split())
        self.assertIn("in place under `litai/`", readme)
        self.assertIn("--profile convert", readme)

        user_readme = " ".join(
            (REPO_ROOT / "docs/user/README.md").read_text(encoding="utf-8").split()
        )
        self.assertIn("Default native adoption writes only under `litai/`", user_readme)
        self.assertIn("litai onboard adopt PATH --profile convert", user_readme)
        self.assertIn("components/legacy-project-wrapper/implementation/", user_readme)
        self.assertIn("litai onboard remove PATH", user_readme)

        getting_started = " ".join(
            (REPO_ROOT / "docs/user/getting-started.md")
            .read_text(encoding="utf-8")
            .split()
        )
        self.assertIn("--provider-delegate cursor", getting_started)
        self.assertIn(
            "components/legacy-project-wrapper/implementation/", getting_started
        )
        self.assertIn("litai onboard remove path/to/existing", getting_started)

        cli_ref = (REPO_ROOT / "docs/user/configuration-and-cli.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("--provider-delegate cursor", cli_ref)
        self.assertIn("| `onboard remove PATH", cli_ref)
        self.assertIn("components/legacy-project-wrapper/implementation/", cli_ref)

        flavors_doc = (REPO_ROOT / "docs/user/flavors-and-targets.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("litai onboard adopt --profile convert", flavors_doc)


if __name__ == "__main__":
    unittest.main()
