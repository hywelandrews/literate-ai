"""Isolated non-editable wheel E2E qualification for PERF-TELEMETRY-001 (ADR 0089).

Control 5: installs a real non-editable wheel into an isolated venv outside the
checkout and executes ``litai perf diff|trend|explain|snapshot`` and
``litai render html --surface performance-longitudinal --view longitudinal``,
verifying deterministic offline inline-SVG HTML output with zero external assets.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import unittest
import venv
from pathlib import Path

from tests.support.qualified_wheel_fixture import acquire_qualified_wheel

REPO_ROOT = Path(__file__).resolve().parents[2]


def _sanitized_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if key
        not in {
            "PYTHONPATH",
            "PYTHONHOME",
            "VIRTUAL_ENV",
            "PYTHONPYCACHEPREFIX",
            "__PYVENV_LAUNCHER__",
            "PYTHONUSERBASE",
            "PIP_TARGET",
            "PIP_PREFIX",
            "PIP_USER",
            "BUILD_DIR",
            "OBJ_DIR",
        }
        and key.casefold()
        not in {"makeflags", "mflags", "makeoverrides", "gnumakeflags"}
    }
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if extra:
        env.update(extra)
    return env


def _run(
    *args: str,
    cwd: Path,
    env: dict[str, str] | None = None,
    timeout: int = 180,
) -> subprocess.CompletedProcess[str]:
    completed = subprocess.run(
        list(args),
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if completed.returncode != 0:
        raise AssertionError(
            f"command failed ({completed.returncode}): {args}\n"
            f"stdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
        )
    return completed


def _git_head() -> str:
    completed = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )
    rev = completed.stdout.strip()
    return rev if completed.returncode == 0 and len(rev) == 40 else "0" * 40


class InstalledWheelPerfTelemetryTests(unittest.TestCase):
    """Build a real non-editable wheel and verify all ADR 0089 CLI & HTML surfaces."""

    def test_non_editable_wheel_perf_cli_and_longitudinal_html(self) -> None:
        with tempfile.TemporaryDirectory(prefix="litai-perf-wheel-") as tmp:
            work = Path(tmp).resolve()
            wheel_dir = work / "wheels"
            wheel_dir.mkdir()
            with acquire_qualified_wheel(REPO_ROOT, work_dir=wheel_dir) as acquired:
                wheel_path = acquired.wheel_path

            venv_dir = work / "venv"
            venv.EnvBuilder(with_pip=False, symlinks=(os.name != "nt")).create(venv_dir)
            scripts = venv_dir / ("Scripts" if os.name == "nt" else "bin")
            venv_python = scripts / ("python.exe" if os.name == "nt" else "python")
            litai = scripts / ("litai.exe" if os.name == "nt" else "litai")

            _run(
                sys.executable,
                "-m",
                "pip",
                "--disable-pip-version-check",
                "--python",
                str(venv_python),
                "install",
                "--no-deps",
                "--no-index",
                "--force-reinstall",
                str(wheel_path),
                cwd=work,
                env=_sanitized_env(),
            )

            # Inherit ONLY third-party runtime dependencies (never editable literate_ai)
            deps_dir = work / "third-party-deps"
            deps_dir.mkdir()
            host_site_dirs: list[Path] = []
            for key in ("purelib", "platlib"):
                raw = sysconfig.get_path(key)
                if raw:
                    resolved = Path(raw).resolve()
                    if resolved.is_dir() and resolved not in host_site_dirs:
                        host_site_dirs.append(resolved)
            for host_site in host_site_dirs:
                for entry in host_site.iterdir():
                    lower = entry.name.lower()
                    if "literate_ai" in lower or "literate-ai" in lower:
                        continue
                    if entry.suffix == ".pth":
                        continue
                    target = deps_dir / entry.name
                    if target.exists() or target.is_symlink():
                        continue
                    try:
                        target.symlink_to(entry, target_is_directory=entry.is_dir())
                    except OSError:
                        if entry.is_dir():
                            shutil.copytree(entry, target)
                        else:
                            shutil.copy2(entry, target)
            venv_site = Path(
                _run(
                    str(venv_python),
                    "-c",
                    "import sysconfig; print(sysconfig.get_path('purelib'))",
                    cwd=work,
                    env=_sanitized_env(),
                ).stdout.strip()
            ).resolve()
            (venv_site / "zzz_host_deps.pth").write_text(
                f"{deps_dir}\n", encoding="utf-8"
            )

            # Confirm non-editable wheel origin (outside REPO_ROOT)
            origin_check = _run(
                str(venv_python),
                "-I",
                "-B",
                "-c",
                (
                    "import literate_ai, pathlib; "
                    "print(pathlib.Path(literate_ai.__file__).resolve())"
                ),
                cwd=work,
                env=_sanitized_env(),
            )
            installed_origin = Path(origin_check.stdout.strip()).resolve()
            self.assertTrue(installed_origin.is_relative_to(venv_dir))
            self.assertFalse(installed_origin.is_relative_to(REPO_ROOT))

            # Create an isolated canonical project & state dir outside checkout
            project = work / "demo-project"
            project.mkdir()
            (project / ".literate").mkdir()
            definition = json.loads(
                (REPO_ROOT / "literate.project.json").read_text(encoding="utf-8")
            )
            definition["project_id"] = "wheel-perf-demo"
            for field in (
                "component_roots",
                "flavor_roots",
                "workflow_roots",
                "routing_roots",
            ):
                definition[field] = []
            (project / "literate.project.json").write_text(
                json.dumps(definition, indent=2) + "\n",
                encoding="utf-8",
            )
            for name in ("repository-parent.json", "repository-lineage.json"):
                (project / ".literate" / name).write_bytes(
                    (REPO_ROOT / ".literate" / name).read_bytes()
                )
            (project / "SKILL.md").write_text(
                "---\nname: wheel-perf-demo\ndescription: Wheel E2E test.\n---\n",
                encoding="utf-8",
            )
            skill = project / "skills" / "agent" / "SKILL.md"
            skill.parent.mkdir(parents=True)
            skill.write_text(
                "---\nname: wheel-perf-agent\ndescription: Nested test.\n---\n",
                encoding="utf-8",
            )
            (project / "docs").mkdir()
            (project / "app.py").write_text("x = 1\n", encoding="utf-8")

            state_dir = work / "state"
            run_env = _sanitized_env(
                {
                    "HOME": str(work / "home"),
                    "LITAI_STATE_DIR": str(state_dir),
                }
            )
            (work / "home").mkdir()

            # Seed two Tier 1 records via the installed non-editable wheel API
            seed_script = f"""
from pathlib import Path
from literate_ai.perf_ledger import (
    append_perf_ledger_record,
    build_project_scope_snapshot,
    build_sdlc_performance_record,
)
scope1 = build_project_scope_snapshot(
    loc_by_language={{"python": 1000}},
    component_count=4,
    authority_doc_count=2,
    authority_doc_bytes=1024,
    action_dag_nodes=8,
    test_cases_executed=20,
    cache_regime="warm",
)
r1 = build_sdlc_performance_record(
    project_id="wheel-perf-demo",
    run_id="wheel-run-1",
    operation_class="build",
    scope=scope1,
    elapsed_ms=1000,
    recorded_at="2026-12-21T09:00:00Z",
    platform_cell="linux/x86_64",
    release_version="1.5.0",
    stages=[
        {{"stage_id": "plan.graph", "bucket": "litai_control_plane",
          "wall_ms": 150}},
        {{"stage_id": "compile.app", "bucket": "application_execution",
          "wall_ms": 750}},
        {{"stage_id": "worker.sync", "bucket": "infrastructure_transport",
          "wall_ms": 100}},
    ],
)
r2 = build_sdlc_performance_record(
    project_id="wheel-perf-demo",
    run_id="wheel-run-2",
    operation_class="build",
    scope=scope1,
    elapsed_ms=1500,
    recorded_at="2026-12-21T09:30:00Z",
    platform_cell="linux/x86_64",
    release_version="1.6.0",
    stages=[
        {{"stage_id": "plan.graph", "bucket": "litai_control_plane",
          "wall_ms": 650}},
        {{"stage_id": "compile.app", "bucket": "application_execution",
          "wall_ms": 750}},
        {{"stage_id": "worker.sync", "bucket": "infrastructure_transport",
          "wall_ms": 100}},
    ],
)
assert append_perf_ledger_record(r1, project_root=Path({str(project)!r}))
assert append_perf_ledger_record(r2, project_root=Path({str(project)!r}))
"""
            _run(str(venv_python), "-c", seed_script, cwd=work, env=run_env)

            # 1. litai --json perf diff
            diff_env = json.loads(
                _run(
                    str(litai),
                    "--json",
                    "perf",
                    "diff",
                    "--project",
                    str(project),
                    "--baseline",
                    "wheel-run-1",
                    "--candidate",
                    "wheel-run-2",
                    cwd=work,
                    env=run_env,
                ).stdout
            )
            diff_out = diff_env["result"]
            self.assertEqual(diff_out["schema"], "literate-ai/sdlc-performance-diff@1")
            self.assertEqual(diff_out["verdict"], "regressed_litai_control_plane")

            # 2. litai --json perf explain
            explain_out = json.loads(
                _run(
                    str(litai),
                    "--json",
                    "perf",
                    "explain",
                    "--project",
                    str(project),
                    "--baseline",
                    "wheel-run-1",
                    "--candidate",
                    "wheel-run-2",
                    cwd=work,
                    env=run_env,
                ).stdout
            )["result"]
            self.assertEqual(explain_out["ranked_stages"][0]["stage_id"], "plan.graph")

            # 3. litai --json perf snapshot
            snap_file = work / "snap-1.6.0.json"
            snap_out = json.loads(
                _run(
                    str(litai),
                    "--json",
                    "perf",
                    "snapshot",
                    "--project",
                    str(project),
                    "--release",
                    "1.6.0",
                    "--output",
                    str(snap_file),
                    cwd=work,
                    env=run_env,
                ).stdout
            )["result"]
            self.assertTrue(snap_out["snapshot"]["sanitization_verified"])
            self.assertTrue(snap_file.is_file())

            # 4. litai --json perf trend
            trend_out = json.loads(
                _run(
                    str(litai),
                    "--json",
                    "perf",
                    "trend",
                    "--project",
                    str(project),
                    cwd=work,
                    env=run_env,
                ).stdout
            )["result"]
            self.assertEqual(trend_out["point_count"], 2)

            # 5. litai render html for performance-longitudinal/longitudinal
            html_out = project / "_build" / "longitudinal.html"
            _run(
                str(litai),
                "--json",
                "render",
                "html",
                "--project",
                str(project),
                "--surface",
                "performance-longitudinal",
                "--view",
                "longitudinal",
                "--external-asset-policy",
                "inline-only",
                "--output",
                "_build/longitudinal.html",
                cwd=work,
                env=run_env,
            )
            self.assertTrue(html_out.is_file())
            html_text = html_out.read_text(encoding="utf-8")
            self.assertIn("<svg", html_text)
            self.assertNotIn("http://", html_text)
            self.assertNotIn("https://", html_text)


if __name__ == "__main__":
    unittest.main()
