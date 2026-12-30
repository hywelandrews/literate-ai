"""E2E command-addressed POSIX worker TEST -> RUN and nonzero RUN evidence (#278)."""

from __future__ import annotations

import io
import json
import os
import platform
import shutil
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from literate_ai.adapters.project_initialization import (
    FilesystemProjectInitializationAdapter,
)
from literate_ai.adapters.standard_lifecycle_binding import (
    InstalledFrameworkDistribution,
    InstalledFrameworkDistributionMember,
    resolve_standard_project_lifecycle_driver,
)
from literate_ai.adapters.worker_registry import change_registry
from literate_ai.cli import main
from literate_ai.contracts import (
    ExecutionRequirements,
    ExecutionWorker,
    ExecutionWorkerCatalog,
    ExecutionWorkerKind,
    ProjectInitializationOrigin,
    ProjectTestReceiptPolicy,
    RepositoryParentSelection,
    StandardProjectLifecycleDriver,
    WorkerReachability,
    load_current_standard_lifecycle_policy,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_ROOT = REPO_ROOT / "src"
FAKE_CLAUDE = REPO_ROOT / "tests" / "support" / "fake_claude.py"


def _host_os_family() -> str:
    return {"Darwin": "macos", "FreeBSD": "freebsd", "Windows": "windows"}.get(
        platform.system(), "linux"
    )


def _install_fake_claude(directory: Path) -> Path:
    path = directory / "claude"
    path.write_text(
        f"#!{sys.executable}\n" + FAKE_CLAUDE.read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _write_posix_command_connector(directory: Path) -> tuple[Path, Path]:
    """Write a real POSIX command-vector connector for execute/upload/download."""
    connector = directory / "posix-connector.py"
    log = directory / "connector-log.jsonl"
    connector.write_text(
        "import json, pathlib, shutil, subprocess, sys\n"
        f"log = pathlib.Path({str(log)!r})\n"
        "with log.open('a', encoding='utf-8') as handle:\n"
        "    handle.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "op = sys.argv[1]\n"
        "if op == 'execute':\n"
        "    completed = subprocess.run(['/bin/sh', '-c', sys.argv[2]])\n"
        "    raise SystemExit(completed.returncode)\n"
        "if op in ('upload', 'download'):\n"
        "    shutil.copyfile(sys.argv[2], sys.argv[3])\n"
        "    raise SystemExit(0)\n"
        "raise SystemExit(2)\n",
        encoding="utf-8",
    )
    return connector, log


def _write_receiver_launcher(directory: Path) -> Path:
    """Write a worker-side `litai` launcher using the current source checkout."""
    launcher = directory / "litai-worker"
    launcher.write_text(
        f"#!{sys.executable}\n"
        "import os, sys\n"
        "from unittest.mock import patch\n"
        f"os.environ['PATH'] = ({str(directory)!r} + os.pathsep"
        " + os.environ.get('PATH', ''))\n"
        f"sys.path.insert(0, {str(SRC_ROOT)!r})\n"
        "from literate_ai.adapters.standard_lifecycle_binding import (\n"
        "    InstalledFrameworkDistribution,\n"
        "    InstalledFrameworkDistributionMember,\n"
        "    resolve_standard_project_lifecycle_driver,\n"
        ")\n"
        "from literate_ai.cli import main\n"
        "distribution = InstalledFrameworkDistribution(\n"
        "    'literate-ai',\n"
        "    '1.1.0',\n"
        "    (\n"
        "        InstalledFrameworkDistributionMember(\n"
        "            'literate_ai/__init__.py', 1, 'sha256:' + 'a' * 64\n"
        "        ),\n"
        "    ),\n"
        ")\n"
        "with patch(\n"
        "    'literate_ai.cli.rebuild.resolve_standard_project_lifecycle_driver',\n"
        "    lambda driver: resolve_standard_project_lifecycle_driver(\n"
        "        driver, distribution_observer=lambda: distribution\n"
        "    ),\n"
        "):\n"
        "    raise SystemExit(main(sys.argv[1:]))\n",
        encoding="utf-8",
    )
    launcher.chmod(launcher.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return launcher


@unittest.skipUnless(
    shutil.which("make") and os.name == "posix",
    "command-addressed POSIX remote worker lifecycle test requires GNU make on POSIX",
)
class CommandWorkerRunEvidenceTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.distribution = InstalledFrameworkDistribution(
            "literate-ai",
            "1.1.0",
            (
                InstalledFrameworkDistributionMember(
                    "literate_ai/__init__.py", 1, "sha256:" + "a" * 64
                ),
            ),
        )
        policy = load_current_standard_lifecycle_policy()
        driver = StandardProjectLifecycleDriver(
            self.distribution.identity, policy.identity
        )
        receipt = ProjectTestReceiptPolicy(
            policy.policy_id,
            policy.policy_version,
            driver.identity,
            policy.required_evidence_kinds,
            policy.minimum_test_count,
        )
        self.project = self.root / "project"
        self.project.mkdir()
        FilesystemProjectInitializationAdapter(
            standard_binding_provider=lambda: (driver, receipt),
            initialization_origin_provider=lambda: ProjectInitializationOrigin(
                repository_url="https://github.com/jordanhubbard/literate-ai.git",
                git_revision="a" * 40,
                distribution_name="literate-ai",
                distribution_version="1.1.0",
            ),
        ).initialize(
            self.project,
            parent_selection=RepositoryParentSelection.root(),
            source_intelligence_provider="none",
        )
        self.tools = self.root / "tools"
        self.tools.mkdir()
        _install_fake_claude(self.tools)
        self.launcher = _write_receiver_launcher(self.tools)
        self.connector, self.connector_log = _write_posix_command_connector(self.root)
        self.worker_workspace = self.root / "remote-worker-workspace"
        self.worker_config = self.root / "workers.json"
        worker = ExecutionWorker(
            "posix-cmd-worker",
            ExecutionWorkerKind.REMOTE,
            target_profile="host",
            requirements=ExecutionRequirements(os_family=_host_os_family()),
            workspace=str(self.worker_workspace),
            lifecycle_executable=str(self.launcher),
            reachability=WorkerReachability(
                (sys.executable, str(self.connector), "execute", "{remote_command}"),
                (
                    sys.executable,
                    str(self.connector),
                    "upload",
                    "{local_file}",
                    "{remote_file}",
                ),
                (
                    sys.executable,
                    str(self.connector),
                    "download",
                    "{remote_file}",
                    "{local_file}",
                ),
            ),
        )
        change_registry(
            self.worker_config,
            lambda _current: ExecutionWorkerCatalog((worker,)),
        )
        self.obj_dir = self.root / "obj"
        self.environment = {
            "CODING_CLI": "claude",
            "PATH": str(self.tools) + os.pathsep + os.environ.get("PATH", ""),
            "BUILD_DIR": str(self.root / "build"),
            "OBJ_DIR": str(self.obj_dir),
            "LITAI_WORKERS_CONFIG": str(self.worker_config),
        }

    def _run_cli(
        self,
        command: str,
        component: str,
        *app_arguments: str,
    ) -> tuple[int, dict[str, object]]:
        output = io.StringIO()
        errors = io.StringIO()
        argv = [
            "--json",
            command,
            "--worker",
            "posix-cmd-worker",
            "--worker-config",
            str(self.worker_config),
            "--project",
            str(self.project),
            component,
            *app_arguments,
        ]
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
                argv,
                stdout=output,
                stderr=errors,
            )
        payload = output.getvalue() or errors.getvalue()
        return status, json.loads(payload)

    def test_command_worker_test_bare_run_and_nonzero_run_evidence(self) -> None:
        """Public TEST -> bare RUN -> nonzero RUN via command-addressed POSIX worker."""
        oracle_path = (
            self.project
            / "litai"
            / "verification"
            / "acceptance"
            / "hello-component.json"
        )
        oracle_before = oracle_path.read_bytes()
        oracle = json.loads(oracle_before.decode("utf-8"))

        # 1. Public `litai test` over the command-addressed POSIX remote worker.
        test_status, test_envelope = self._run_cli("test", "samples/hello-component")
        self.assertEqual(test_status, 0, test_envelope)
        self.assertTrue(test_envelope["ok"], test_envelope)
        test_result = test_envelope["result"]
        self.assertTrue(test_result["passed"], test_result)
        self.assertEqual(
            test_result["execution_worker"]["worker_id"], "posix-cmd-worker"
        )
        self.assertIn("custody_receipt", test_result["dispatch"])

        # 2. Bare public `litai run` for the nested Component path must resolve its
        #    declared demonstration input and pass with the unchanged oracle.
        run_status, run_envelope = self._run_cli("run", "samples/hello-component")
        self.assertEqual(run_status, 0, run_envelope)
        self.assertTrue(run_envelope["ok"], run_envelope)
        run_result = run_envelope["result"]
        self.assertEqual(run_result["exit_status"], 0)
        self.assertEqual(run_result["arguments_source"], "acceptance case 'primary'")
        self.assertEqual(
            json.loads(run_result["stdout"]),
            oracle["cases"][0]["expected_result"],
        )
        self.assertEqual(run_result["dispatch"]["status"], "passed")
        self.assertIsNotNone(run_result["dispatch"]["custody_receipt"])

        # 3. Genuine nonzero remote RUN on the same retained artifact must preserve
        #    bounded redacted failure diagnostics and imported failure artifacts rather
        #    than failing with RemoteLifecycleEvidenceManifest.failure validation.
        fail_status, fail_envelope = self._run_cli(
            "run",
            "samples/hello-component",
            "{not-valid-json-token=hunter2-/Users/worker/private/secret.txt",
        )
        self.assertEqual(fail_status, 1, fail_envelope)
        self.assertTrue(fail_envelope["ok"], fail_envelope)
        fail_result = fail_envelope["result"]
        self.assertNotEqual(fail_result["exit_status"], 0)
        self.assertEqual(fail_result["arguments_source"], "supplied")
        dispatch = fail_result["dispatch"]
        self.assertEqual(dispatch["status"], "failed")
        manifest = dispatch["evidence_manifest"]
        self.assertIsNotNone(manifest)
        failure = manifest["failure"]
        self.assertIsNotNone(failure)
        self.assertEqual(failure["code"], "execution.remote_process_failed")
        self.assertIn(f"status {fail_result['exit_status']}", failure["message"])
        self.assertNotIn("hunter2", failure["stdout"])
        self.assertNotIn("hunter2", failure["stderr"])
        self.assertNotIn("/Users/worker", failure["stderr"])
        self.assertIsNotNone(dispatch["custody_receipt"])
        self.assertTrue(dispatch["custody_receipt"]["imported_file_identities"])
        self.assertTrue((self.obj_dir / "remote-evidence-cas").is_dir())

        # Unchanged independent oracle and real connector execute/upload/download.
        self.assertEqual(oracle_path.read_bytes(), oracle_before)
        ops = {
            json.loads(line)[0]
            for line in self.connector_log.read_text(encoding="utf-8").splitlines()
            if line.strip()
        }
        self.assertEqual(ops, {"execute", "upload", "download"})


if __name__ == "__main__":
    unittest.main()
