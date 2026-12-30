"""Public coding-CLI selection, quota fallback and Pi execution contracts."""

from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from literate_ai.adapters.models import (
    CodingCliError,
    CodingCliSourceGenerator,
    CodingCliTaskRunner,
    lifecycle_driver_environment,
    select_coding_cli,
)
from literate_ai.adapters.models.coding_cli import (
    CODING_CLI_PRIORITY_ENVIRONMENT,
    inspect_coding_cli_authentication,
)
from tests.support.fixtures_test_coding_cli_generation import (
    flavor,
    recipe,
    write_generated_test_suite,
)

_CODEX_SPEND_CAP = (
    "You hit your spend cap set by the owner of your workspace. "
    "Ask an owner to increase your spend cap to continue."
)
_RESPONSE = {"schema": "test-response@1", "ok": True}


def _write_stub(directory: Path, name: str, source: str) -> Path:
    if os.name == "nt":
        script = directory / f"{name}.py"
        script.write_text(source, encoding="utf-8")
        path = directory / f"{name}.cmd"
        path.write_text(
            f'@"{sys.executable}" "%~dp0{name}.py" %*\n',
            encoding="utf-8",
        )
        return path
    path = directory / name
    path.write_text(f"#!{sys.executable}\n" + source, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


_CODEX_QUOTA_STUB = f"""
import sys

if tuple(sys.argv[1:3]) == ("login", "status"):
    raise SystemExit(0)
print({_CODEX_SPEND_CAP!r}, file=sys.stderr)
raise SystemExit(1)
"""

_CLAUDE_SUCCESS_STUB = """
import json
from pathlib import Path

Path(".literate-ai-task-response.json").write_text(
    json.dumps({"schema": "test-response@1", "ok": True}),
    encoding="utf-8",
)
"""


class CodingCliJsonTaskQuotaContractTests(unittest.TestCase):
    def test_json_task_reports_quota_denied_without_fallback_when_cli_is_pinned(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            tools = Path(temporary)
            _write_stub(tools, "codex", _CODEX_QUOTA_STUB)
            _write_stub(tools, "claude", _CLAUDE_SUCCESS_STUB)
            runner = CodingCliTaskRunner(
                environment={"CODING_CLI": "codex", "PATH": str(tools)}
            )
            with self.assertRaises(CodingCliError) as quota:
                runner.run_json_task("Return JSON.")
            self.assertEqual(quota.exception.code, "coding_cli.quota_denied")
            self.assertEqual(runner.selection.name, "codex")

    def test_json_task_quota_denial_falls_back_to_the_next_available_cli(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            tools = Path(temporary)
            _write_stub(tools, "codex", _CODEX_QUOTA_STUB)
            _write_stub(tools, "claude", _CLAUDE_SUCCESS_STUB)
            runner = CodingCliTaskRunner(environment={"PATH": str(tools)})
            self.assertEqual(runner.selection.name, "codex")
            result = runner.run_json_task("Return JSON.")
            self.assertEqual(runner.selection.name, "claude")
            self.assertEqual(result.response, _RESPONSE)
            self.assertEqual(result.coding_cli, "claude")

    def test_legacy_priority_excludes_pi_even_after_quota_denial(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            tools = Path(temporary)
            _write_stub(tools, "pi", _CLAUDE_SUCCESS_STUB)
            environment = {
                "PATH": str(tools),
                CODING_CLI_PRIORITY_ENVIRONMENT: "codex,claude,,cursor-agent,opencode,",
            }
            with self.assertRaises(CodingCliError) as missing:
                select_coding_cli(environment)
            self.assertEqual(missing.exception.code, "coding_cli.unavailable")
            _write_stub(tools, "codex", _CODEX_QUOTA_STUB)
            runner = CodingCliTaskRunner(environment=environment)
            with self.assertRaises(CodingCliError) as quota:
                runner.run_json_task("Return JSON.")
            self.assertEqual(quota.exception.code, "coding_cli.quota_denied")
            self.assertEqual(runner.selection.name, "codex")


_PI_RESOURCES = [
    "--no-extensions",
    "--no-mcp",
    "--no-approve",
    "--no-context-files",
    "--no-skills",
    "--no-prompt-templates",
]
_PI_PROBE = [*_PI_RESOURCES, "--help"]
_PI_FLAGS = ["--print", "--no-session", *_PI_RESOURCES]
_PI_OPTIONS = [*_PI_FLAGS, "--tools", "--model"]


class PiCodingCliTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.calls = self.root / "calls.jsonl"
        self.environment = {"PATH": str(self.root), "CODING_CLI": "pi"}

    def install_pi(
        self, *, missing: str | None = None, status: int = 0, failure: str = ""
    ) -> None:
        help_text = "\n".join(
            f"  {option}  supported" for option in _PI_OPTIONS if option != missing
        )
        if missing:
            help_text += f"\nUnsupported option: {missing}"
        _write_stub(
            self.root,
            "pi",
            f"""
import json, shutil, sys
from pathlib import Path

args = sys.argv[1:]
with Path({str(self.calls)!r}).open('a', encoding='utf-8') as calls:
    print(json.dumps(args), file=calls)
if '--help' in args:
    print({help_text!r})
    raise SystemExit({status})
if {failure!r}:
    print({failure!r}, file=sys.stderr)
    raise SystemExit(1)
if Path('.literate-ai-generation-request.md').is_file():
    shutil.copytree({str(self.root / "payload/source")!r}, 'source')
else:
    request = Path('.literate-ai-task-request.md').read_text(encoding='utf-8')
    Path('.literate-ai-task-response.json').write_text(
        json.dumps({{'request': request.strip()}}), encoding='utf-8')
    print('{{"wrong_channel": true}}')
""",
        )

    def read_calls(self) -> list[list[str]]:
        return [
            json.loads(line)
            for line in self.calls.read_text(encoding="utf-8").splitlines()
        ]

    def assert_pi_execution(self, request: str, model: str) -> None:
        probe, execution = self.read_calls()
        self.assertEqual(probe, _PI_PROBE)
        self.assertIn(request, execution[-1])
        self.assertCountEqual(
            execution[:-1], [*_PI_FLAGS, "--tools", "read,write,edit", "--model", model]
        )
        self.assertEqual(execution[execution.index("--tools") + 1], "read,write,edit")
        self.assertEqual(execution[execution.index("--model") + 1], model)

    def test_priority_subset_selects_pi_and_reads_json_from_file(self) -> None:
        self.install_pi()
        _write_stub(self.root, "claude", _CLAUDE_SUCCESS_STUB)
        environment = {
            "PATH": str(self.root),
            CODING_CLI_PRIORITY_ENVIRONMENT: "pi, ,claude,",
        }
        result = CodingCliTaskRunner(environment=environment).run_json_task(
            "Return JSON.", model="openai/example"
        )
        self.assertEqual(result.coding_cli, "pi")
        self.assertEqual(result.response, {"request": "Return JSON."})
        self.assert_pi_execution(".literate-ai-task-request.md", "openai/example")

    def test_pinned_pi_generates_source_with_recipe_model(self) -> None:
        self.install_pi()
        value = replace(recipe(flavor("cpp")), models=(("pi", "openai/generator"),))
        payload = self.root / "payload"
        write_generated_test_suite(payload, value)
        main = "int main() { return 0; }\n"
        (payload / "source/main.cpp").write_text(main, encoding="utf-8", newline="\n")
        result = CodingCliSourceGenerator(environment=self.environment).generate(
            value, output_root=self.root / "candidate"
        )
        self.assertEqual(result.coding_cli, "pi")
        self.assertEqual(result.files["source/main.cpp"], main)
        self.assert_pi_execution(
            ".literate-ai-generation-request.md", "openai/generator"
        )

    def test_nested_driver_does_not_rediscover_excluded_pi(self) -> None:
        self.install_pi()
        child = lifecycle_driver_environment(
            {"PATH": str(self.root), CODING_CLI_PRIORITY_ENVIRONMENT: "claude"},
            ("PATH",),
            workspace=self.root,
        )
        with self.assertRaises(CodingCliError) as error:
            select_coding_cli(child)
        self.assertEqual(error.exception.code, "coding_cli.unavailable")

    def test_invalid_priority_subsets_are_rejected(self) -> None:
        self.install_pi()
        for priority in ("pi, ,pi", "pi,unknown", ", ,"):
            with self.subTest(priority=priority):
                environment = {
                    "PATH": str(self.root),
                    CODING_CLI_PRIORITY_ENVIRONMENT: priority,
                }
                with self.assertRaises(CodingCliError) as exc:
                    select_coding_cli(environment)
                self.assertEqual(
                    exc.exception.code, "coding_cli.priority_configuration_invalid"
                )

    def test_authentication_guidance_points_to_interactive_pi_login(self) -> None:
        self.install_pi(
            failure="Use /login to log into a provider via OAuth or API key."
        )
        report = inspect_coding_cli_authentication(self.environment)
        self.assertEqual(report["login_command"], "pi (then /login)")

        runner = CodingCliTaskRunner(environment=self.environment)
        with self.assertRaises(CodingCliError) as error:
            runner.run_json_task("Return JSON.", model="openai/example")
        self.assertEqual(error.exception.code, "coding_cli.authentication_required")
        self.assertIn("starting `pi` and running `/login`", str(error.exception))

    def test_failed_help_or_missing_option_stops_before_execution(self) -> None:
        for missing in [*_PI_OPTIONS, None]:
            with self.subTest(missing=missing):
                self.calls.unlink(missing_ok=True)
                self.install_pi(missing=missing, status=1 if missing is None else 0)
                runner = CodingCliTaskRunner(environment=self.environment)
                with self.assertRaises(CodingCliError) as incompatible:
                    runner.run_json_task("Do not send.", model="openai/example")
                self.assertEqual(incompatible.exception.code, "coding_cli.incompatible")
                self.assertEqual(self.read_calls(), [_PI_PROBE])


if __name__ == "__main__":
    unittest.main()
