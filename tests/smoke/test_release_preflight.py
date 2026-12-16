"""Exercise the real Make entry point with inert gate bodies."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


@unittest.skipUnless(shutil.which("make"), "requires the native Make entry point")
class ReleasePreflightTests(unittest.TestCase):
    def _validate(self, *, failing: str | None, jobs: int, managed: bool = False):
        root = Path(__file__).resolve().parents[2]
        gates = (
            "repository-layout-check",
            "python-check",
            "lint",
            "openspec-dependencies",
            "openspec-check",
            "documentation-check",
            "driver-review",
            "runner-review",
            "installed-e2e",
        )
        reviews = ("driver-review", "runner-review")
        retired = ("documentation-review", "format-check", "skills-check")
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary).resolve()
            override = directory / "gates.mk"
            trace = directory / "trace"
            trace_lock = directory / "trace.lock"
            trace_helper = directory / "trace_gate.py"
            trace_helper.write_text(
                "import pathlib, sys, time\n"
                "trace, lock = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])\n"
                "gate, session_key = sys.argv[3], sys.argv[4]\n"
                "exit_code = int(sys.argv[5])\n"
                "while True:\n"
                "    try:\n"
                "        lock.mkdir()\n"
                "        break\n"
                "    except FileExistsError:\n"
                "        time.sleep(0.002)\n"
                "try:\n"
                "    with trace.open('a', encoding='utf-8') as stream:\n"
                "        stream.write(f'{gate}|{session_key}\\n')\n"
                "finally:\n"
                "    lock.rmdir()\n"
                "sys.exit(exit_code)\n",
                encoding="utf-8",
            )
            bodies = []
            for gate in dict.fromkeys((*reviews, *gates, *retired)):
                exit_code = 7 if (gate == failing or gate in retired) else 0
                bodies.append(
                    f'{gate}:\n\t$(PYTHON_COMMAND) "{trace_helper.as_posix()}" '
                    f'"{trace.as_posix()}" "{trace_lock.as_posix()}" '
                    f'"{gate}" "$(LITAI_SESSION_KEY)" {exit_code}\n'
                )
            override.write_text("\n".join(bodies), encoding="utf-8")
            make = shutil.which("make")
            environment = os.environ.copy()
            for name in (
                "MAKEFLAGS",
                "MFLAGS",
                "MAKEOVERRIDES",
                "LITAI_SESSION_ID",
                "PYTHON",
            ):
                environment.pop(name, None)
            result = subprocess.run(
                [
                    make,
                    "-j",
                    str(jobs),
                    "-f",
                    str(root / "Makefile"),
                    "-f",
                    str(override),
                    "validate",
                    *([] if managed else [f'PYTHON="{sys.executable}"']),
                    f"OBJ_DIR={directory}",
                    "RUNTIME_PREREQUISITE=",
                    "DEV_PREREQUISITE=",
                    "OPENSPEC_TOOL_STAMP=",
                    "DOCUMENTATION_TOOL_STAMP=",
                    f'MAKE="{make}" -f "{root / "Makefile"}" -f "{override}"',
                ],
                cwd=root,
                env=environment,
                capture_output=True,
                text=True,
                timeout=20,
            )
            rows = trace.read_text().splitlines() if trace.exists() else []
            observed = [row.split("|", 1)[0] for row in rows]
            keys = {row.split("|", 1)[1] for row in rows}
            return result, observed, gates, reviews, retired, keys

    def test_stale_authority_refuses_before_validate_expensive_gates(self):
        expensive = {"python-check", "installed-e2e"}
        for jobs in (1, 4):
            for failing in (
                "driver-review",
                "runner-review",
                "openspec-dependencies",
                "openspec-check",
            ):
                with self.subTest(jobs=jobs, failing=failing):
                    result, observed, _, _, _, _ = self._validate(
                        failing=failing, jobs=jobs
                    )
                    self.assertNotEqual(result.returncode, 0, result.stdout)
                    self.assertIn(failing, observed, result.stderr)
                    self.assertFalse(set(observed) & expensive, observed)

    def test_validate_after_preflight_retains_every_original_gate(self):
        preflight = {
            "repository-layout-check",
            "lint",
            "openspec-dependencies",
            "openspec-check",
            "documentation-check",
            "driver-review",
            "runner-review",
        }
        expensive = {"python-check", "installed-e2e"}
        for jobs in (1, 4):
            with self.subTest(jobs=jobs):
                result, observed, gates, reviews, retired, _ = self._validate(
                    failing=None, jobs=jobs
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(set(observed), set(gates) | set(reviews))
                self.assertFalse(set(observed) & set(retired), observed)
                expensive_start = next(
                    i for i, gate in enumerate(observed) if gate in expensive
                )
                self.assertTrue(
                    preflight.issubset(set(observed[:expensive_start])), observed
                )
                self.assertEqual(observed.count("driver-review"), 2)
                self.assertEqual(observed.count("runner-review"), 2)

    def test_parallel_validate_waits_for_preflight_and_preserves_standalone_scope(self):
        root = Path(__file__).resolve().parents[2]
        preflight = (
            "repository-layout-check",
            "lint",
            "openspec-dependencies",
            "openspec-check",
            "documentation-check",
            "driver-review",
            "runner-review",
        )
        expensive = ("python-check", "installed-e2e")
        for target, failing in (
            ("validate", "openspec-dependencies"),
            ("validate", "openspec-check"),
            ("validate", "driver-review"),
            ("validate", "none"),
            ("through-validate", "none"),
            ("python-check", "none"),
        ):
            with (
                self.subTest(target=target, failing=failing),
                tempfile.TemporaryDirectory() as temporary,
            ):
                directory = Path(temporary)
                events = directory / "events"
                events.mkdir()
                probe = directory / "gate.py"
                probe.write_text(
                    "import pathlib,sys\n"
                    "root=pathlib.Path(__file__).parent/'events'\n"
                    "gate,failing,enforce=sys.argv[1:]\n"
                    f"preflight={preflight!r}\n"
                    "(root/(gate+'.started')).open('a').close()\n"
                    f"if gate in {expensive!r} and enforce=='1':\n"
                    "    assert all((root/(n+'.passed')).is_file() "
                    "for n in preflight)\n"
                    "if gate==failing: sys.exit(7)\n"
                    "(root/(gate+'.passed')).open('a').close()\n",
                    encoding="utf-8",
                )
                include = (root / "Makefile").as_posix().replace(" ", "\\ ")
                bodies = [f"include {include}\n"]
                for gate in (*preflight, *expensive):
                    bodies.append(
                        f'{gate}:\n\t$(PYTHON) "{probe.as_posix()}" '
                        f"{gate} {failing} {int(target != 'python-check')}\n"
                    )
                bodies.append(".PHONY: through-validate\nthrough-validate: validate\n")
                (directory / "Makefile").write_text("\n".join(bodies), encoding="utf-8")
                (directory / "scripts").mkdir()
                (directory / "scripts/stage_node_tool.py").write_text(
                    "raise SystemExit('unexpected tool installation')\n"
                )
                stamps = []
                for name in (
                    "NODE_AUDIT_STAMP",
                    "OPENSPEC_TOOL_STAMP",
                    "DOCUMENTATION_TOOL_STAMP",
                ):
                    path = directory / name
                    path.write_text("fixture tools already installed\n")
                    stamps.append(f"{name}={path.as_posix()}")
                environment = os.environ.copy()
                for name in ("MAKEFLAGS", "MFLAGS", "MAKEOVERRIDES", "PYTHON"):
                    environment.pop(name, None)
                result = subprocess.run(
                    [
                        shutil.which("make"),
                        "-j4",
                        target,
                        f'PYTHON="{sys.executable}"',
                        f"OBJ_DIR={directory.as_posix()}/objects",
                        *stamps,
                    ],
                    cwd=directory,
                    env=environment,
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
                if failing != "none":
                    self.assertNotEqual(result.returncode, 0, result.stdout)
                    self.assertTrue(
                        (events / f"{failing}.started").is_file(),
                        result.stdout + result.stderr,
                    )
                    self.assertFalse(
                        any((events / f"{gate}.started").exists() for gate in expensive)
                    )
                else:
                    self.assertEqual(
                        result.returncode, 0, result.stdout + result.stderr
                    )
                    expected = (
                        {"python-check"}
                        if target == "python-check"
                        else set(preflight + expensive)
                    )
                    self.assertEqual(
                        {p.stem for p in events.glob("*.passed")}, expected
                    )

    def test_validate_reuses_managed_environment_identity(self):
        result, _, _, _, _, keys = self._validate(failing=None, jobs=4, managed=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(keys), 1, keys)
        self.assertNotIn("", keys)

    def test_stale_authority_refuses_before_release_gate_runner(self):
        root = Path(__file__).resolve().parents[2]
        for failing in ("driver-review", "runner-review"):
            with (
                self.subTest(failing=failing),
                tempfile.TemporaryDirectory() as temporary,
            ):
                directory = Path(temporary)
                override = directory / "gates.mk"
                bodies = []
                for gate in ("driver-review", "runner-review", "documentation-review"):
                    marker = str(directory / gate).encode("utf-8").hex()
                    code = (
                        "import pathlib,sys;"
                        f"pathlib.Path(bytes.fromhex('{marker}').decode()).write_text('ran');"
                        f"sys.exit({7 if gate == failing else 0})"
                    )
                    bodies.append(f'{gate}:\n\t$(PYTHON) -c "{code}"\n')
                override.write_text("\n".join(bodies), encoding="utf-8")
                checkpoint = directory / "release-checkpoint.json"
                result = subprocess.run(
                    [
                        shutil.which("make"),
                        "-f",
                        str(root / "Makefile"),
                        "-f",
                        str(override),
                        "release-check",
                        f'PYTHON="{sys.executable}"',
                        f"OBJ_DIR={directory}",
                        f"RELEASE_CHECKPOINT={checkpoint}",
                        "RUNTIME_PREREQUISITE=",
                        "RELEASE_GATES=must-not-run",
                    ],
                    cwd=root,
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertTrue((directory / failing).is_file(), result.stderr)
                self.assertFalse(checkpoint.exists())
                self.assertNotIn("run_checkpointed_gates.py", result.stdout)
                if failing == "driver-review":
                    self.assertFalse((directory / "runner-review").exists())

    def test_release_omits_retired_gates_but_keeps_execution_and_identity_gates(self):
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            observer = directory / "observe.py"
            observer.write_text(
                "import json,pathlib,sys\n"
                f"pathlib.Path({str(directory / 'arguments.json')!r}).write_text("
                "json.dumps(sys.argv[1:]))\n"
            )
            override = directory / "gates.mk"
            override.write_text(
                "python-version driver-review runner-review:\n\t@true\n"
                "documentation-review format-check skills-check:\n\t@exit 7\n"
            )
            result = subprocess.run(
                [
                    shutil.which("make"),
                    "-f",
                    str(root / "Makefile"),
                    "-f",
                    str(override),
                    "release-check",
                    f'PYTHON="{sys.executable}"',
                    f'RUN_PYTHON_COMMAND="{sys.executable}" "{observer}"',
                    "RUNTIME_PREREQUISITE=",
                    f"OBJ_DIR={directory}",
                ],
                cwd=root,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            arguments = json.loads((directory / "arguments.json").read_text())
            self.assertEqual(arguments[0], "scripts/run_checkpointed_gates.py")
            for gate in (
                "documentation-review",
                "format-check",
                "skills-check",
                "driver-review",
            ):
                self.assertNotIn(gate, arguments)
            for gate in (
                "python-check",
                "lint",
                "installed-e2e",
                "wheel-check",
                "install-check",
                "installed-project-e2e",
                "samples",
                "test-receipt-current",
            ):
                self.assertIn(gate, arguments)

    def test_documentation_check_scoping_defaults_and_release_all_override(self):
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary).resolve()
            override = directory / "capture.mk"
            override.write_text(
                "repository-layout-check lint openspec-dependencies openspec-check "
                "driver-review runner-review:\n"
                "\t@true\n"
                "STEP := echo STEP\n"
                "NPM := echo NPM\n"
                "RUN_PYTHON_COMMAND := echo PY\n",
                encoding="utf-8",
            )
            make = shutil.which("make")
            base_env = os.environ.copy()
            for name in (
                "MAKEFLAGS",
                "MFLAGS",
                "MAKEOVERRIDES",
                "MERMAID_SCOPE",
                "LITAI_DOCS_CHECK_ALL",
            ):
                base_env.pop(name, None)

            def run_make(*extra_args: str) -> str:
                result = subprocess.run(
                    [
                        make,
                        "-f",
                        str(root / "Makefile"),
                        "-f",
                        str(override),
                        f'PYTHON="{sys.executable}"',
                        f"OBJ_DIR={directory}",
                        "RUNTIME_PREREQUISITE=",
                        "DOCUMENTATION_TOOL_STAMP=",
                        *extra_args,
                    ],
                    cwd=root,
                    env=base_env,
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                return result.stdout

            standalone = run_make("documentation-check")
            self.assertIn("--cache-dir", standalone)
            self.assertNotIn("--exclude-prefix-if-unchanged", standalone)

            preflight = run_make("validate-preflight")
            self.assertIn("--cache-dir", preflight)
            self.assertIn("--exclude-prefix-if-unchanged labs/", preflight)

            preflight_all = run_make("validate-preflight", "MERMAID_SCOPE=all")
            self.assertIn("--all", preflight_all)
            self.assertNotIn("--exclude-prefix-if-unchanged", preflight_all)

            changed = run_make("documentation-check", "MERMAID_SCOPE=changed")
            self.assertIn("--changed", changed)
