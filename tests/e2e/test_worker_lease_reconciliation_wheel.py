"""Isolated non-editable wheel verification for managed lease reconciliation."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.support.qualified_wheel_fixture import acquire_qualified_wheel
from tests.support.symlinks import symlinks_followable

REPO_ROOT = Path(__file__).resolve().parents[2]
PEER_FIXTURE = (
    REPO_ROOT / "tests" / "support" / "fixtures_worker_lease_reconcile_peer.py"
)


def _sanitized_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"PYTHONPATH", "PYTHONHOME", "PYTHONPYCACHEPREFIX"}
        and key.casefold()
        not in {"makeflags", "mflags", "makeoverrides", "gnumakeflags"}
    }
    if extra:
        env.update(extra)
    return env


class InstalledWheelWorkerLeaseReconciliationTests(unittest.TestCase):
    def test_non_editable_wheel_cli_and_api_reconcile_outside_checkout(self) -> None:
        with tempfile.TemporaryDirectory(prefix="litai-lease-wheel-") as temporary:
            root = Path(temporary).resolve()
            wheels = root / "wheels"
            venv = root / "venv"
            work = root / "work"
            wheels.mkdir()
            work.mkdir()

            with acquire_qualified_wheel(REPO_ROOT, work_dir=wheels) as acquired:
                wheel_path = acquired.wheel_path

            created = subprocess.run(
                (sys.executable, "-I", "-B", "-m", "venv", str(venv)),
                cwd=root,
                env=_sanitized_env(),
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            self.assertEqual(created.returncode, 0, created.stderr)

            scripts = venv / ("Scripts" if os.name == "nt" else "bin")
            venv_python = scripts / ("python.exe" if os.name == "nt" else "python")
            litai = scripts / ("litai.exe" if os.name == "nt" else "litai")
            installed = subprocess.run(
                (
                    str(venv_python),
                    "-m",
                    "pip",
                    "--disable-pip-version-check",
                    "install",
                    str(wheel_path),
                ),
                cwd=root,
                env=_sanitized_env(),
                capture_output=True,
                text=True,
                timeout=180,
                check=False,
            )
            self.assertEqual(
                installed.returncode,
                0,
                f"wheel install failed:\n{installed.stdout}\n{installed.stderr}",
            )
            self.assertTrue(litai.is_file(), f"missing installed CLI: {litai}")

            # Verify non-editable wheel origin (strictly inside venv, outside checkout).
            origin_probe = (
                "import json, sys; from pathlib import Path; "
                "import literate_ai; "
                "from literate_ai.adapters import worker_lease_management as m; "
                "prefix = Path(sys.prefix).resolve(strict=True); "
                "paths = [Path(literate_ai.__file__).resolve(strict=True), "
                "Path(m.__file__).resolve(strict=True)]; "
                "assert all(p.is_relative_to(prefix) for p in paths), paths; "
                "print(json.dumps({'paths': [str(p) for p in paths], "
                "'schema': m.RECONCILIATION_SCHEMA}))"
            )
            origin = subprocess.run(
                (str(venv_python), "-I", "-B", "-c", origin_probe),
                cwd=work,
                env=_sanitized_env(),
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self.assertEqual(origin.returncode, 0, origin.stderr)
            origin_data = json.loads(origin.stdout)
            for module_path in origin_data["paths"]:
                self.assertFalse(
                    Path(module_path).is_relative_to(REPO_ROOT),
                    f"imported checkout module instead of wheel: {module_path}",
                )
            self.assertEqual(
                origin_data["schema"], "literate-ai/worker-lease-reconciliation@1"
            )

            # Set up isolated config/state/catalog + child peer outside checkout.
            peer = work / "peer.py"
            shutil.copy2(PEER_FIXTURE, peer)
            peer_root = work / "peer-state"
            (peer_root / "modes").mkdir(parents=True)
            config_dir = work / "config"
            state_dir = work / "state"
            config_dir.mkdir()
            state_dir.mkdir()
            catalog = work / "workers.json"
            cli_env = _sanitized_env(
                {
                    "LITAI_CONFIG_DIR": str(config_dir),
                    "LITAI_STATE_DIR": str(state_dir),
                    "LITAI_WORKER_CONFIG": str(catalog),
                }
            )

            def run_litai(*args: str) -> tuple[int, dict]:
                completed = subprocess.run(
                    (str(litai), *args, "--json"),
                    cwd=work,
                    env=cli_env,
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                )
                raw = completed.stdout.strip() or completed.stderr.strip()
                return completed.returncode, json.loads(raw)

            # Seed base worker template for child peer.
            (peer_root / "worker.json").write_text(
                json.dumps(
                    {
                        "schema": "urn:literate-ai:schema:v1:execution-worker",
                        "worker_id": "placeholder-worker",
                        "kind": "ssh",
                        "target_profile": "host",
                        "requirements": {
                            "schema": (
                                "urn:literate-ai:schema:v1:execution-requirements"
                            ),
                            "os_family": None,
                            "os_version": None,
                            "cpu_architecture": None,
                            "min_cpu_cores": None,
                            "min_memory_mb": None,
                            "gpu_vendor": None,
                            "gpu_model": None,
                            "gpu_count": None,
                            "min_gpu_memory_mb": None,
                            "min_gpu_capability": None,
                        },
                        "parameters": [],
                        "endpoint": "user@example.invalid",
                        "workspace": "~/litai",
                        "command": [],
                        "environment": [],
                    }
                ),
                encoding="utf-8",
            )
            provisioner_input = work / "provisioner-input.json"
            provisioner_input.write_text(
                json.dumps(
                    {
                        "schema": "urn:literate-ai:schema:v1:worker-provisioner",
                        "command": [
                            str(venv_python),
                            str(peer),
                            str(peer_root),
                            "allocate",
                        ],
                        "enabled": False,
                        "environment": [],
                        "help_argument": "--help",
                        "timeout_seconds": 5,
                        "management_command": [
                            str(venv_python),
                            str(peer),
                            str(peer_root),
                            "manage",
                        ],
                    }
                ),
                encoding="utf-8",
            )

            status, payload = run_litai(
                "worker", "provisioner", "configure", "--file", str(provisioner_input)
            )
            self.assertEqual(status, 0, payload)
            status, payload = run_litai("worker", "provisioner", "enable")
            self.assertEqual(status, 0, payload)

            # Add one static SSH worker and provision two managed workers.
            status, payload = run_litai(
                "worker",
                "add",
                "static-ssh",
                "--kind",
                "ssh",
                "--endpoint",
                "static@example.invalid",
                "--workspace",
                "~/static",
            )
            self.assertEqual(status, 0, payload)
            for wid in ("expired-worker", "live-worker"):
                status, payload = run_litai(
                    "worker", "provision", wid, "--request-id", f"req-{wid}"
                )
                self.assertEqual(status, 0, payload)

            (peer_root / "modes" / "expired-worker.txt").write_text(
                "expired", encoding="utf-8"
            )
            (peer_root / "modes" / "live-worker.txt").write_text("ok", encoding="utf-8")

            # 1. Read-only reconcile enforces expiry without provider release.
            status, payload = run_litai("worker", "provisioner", "reconcile")
            self.assertEqual(status, 0, payload)
            rec = payload["result"]["reconciliation"]
            self.assertTrue(rec["ok"])
            self.assertEqual(rec["counts"]["expired"], 1)
            self.assertEqual(rec["counts"]["active"], 1)
            self.assertFalse((peer_root / "released.json").exists())

            # 2. --reap without --acknowledge refuses fail-closed.
            status, payload = run_litai("worker", "provisioner", "reconcile", "--reap")
            self.assertNotEqual(status, 0)
            self.assertEqual(
                payload["error"]["code"],
                "worker.provisioner_acknowledgement_required",
            )

            # 3. --reap --acknowledge reaps expired worker, preserves live + static.
            status, payload = run_litai(
                "worker", "provisioner", "reconcile", "--reap", "--acknowledge"
            )
            self.assertEqual(status, 0, payload)
            rec = payload["result"]["reconciliation"]
            self.assertTrue(rec["ok"])
            self.assertEqual(rec["counts"]["reaped"], 1)
            self.assertEqual(rec["counts"]["active"], 1)
            released = json.loads((peer_root / "released.json").read_text("utf-8"))
            self.assertEqual(len(released["expired-worker"]), 1)
            self.assertNotIn("live-worker", released)

            status, listed = run_litai("worker", "list")
            self.assertEqual(status, 0, listed)
            self.assertEqual(
                [w["worker_id"] for w in listed["result"]["workers"]],
                ["live-worker", "static-ssh"],
            )

            # 4. Repeat reconcile --reap via installed Python API: idempotent.
            cfg_file = str(config_dir / "worker-provisioner.json")
            lease_dir = str(state_dir / "worker-provisioning")
            api_probe = (
                "import json, os; from pathlib import Path; "
                "from literate_ai.adapters.worker_lease_management import "
                "reconcile_leases; "
                f"r = reconcile_leases(Path({cfg_file!r}), "
                f"Path({lease_dir!r}), os.environ, reap=True); "
                "print(json.dumps(r))"
            )
            api = subprocess.run(
                (str(venv_python), "-I", "-B", "-c", api_probe),
                cwd=work,
                env=cli_env,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self.assertEqual(api.returncode, 0, api.stderr)
            api_rec = json.loads(api.stdout)
            self.assertTrue(api_rec["ok"])
            self.assertEqual(api_rec["counts"]["already_released"], 1)
            self.assertEqual(api_rec["counts"]["active"], 1)

            # 5. Symlink in managed-lease dir refuses fail-closed via installed CLI.
            if symlinks_followable(work):
                evil_link = state_dir / "worker-provisioning" / "evil.json"
                evil_link.symlink_to(provisioner_input)
                status, payload = run_litai("worker", "provisioner", "reconcile")
                self.assertNotEqual(status, 0)
                self.assertEqual(
                    payload["error"]["code"], "worker.provisioner_invalid_file"
                )


if __name__ == "__main__":
    unittest.main()
