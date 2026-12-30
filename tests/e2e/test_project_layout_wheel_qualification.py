"""Isolated non-editable installed-wheel qualification for PROJECT-LAYOUT-001."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.support.qualified_wheel_fixture import acquire_qualified_wheel

REPO_ROOT = Path(__file__).resolve().parents[2]


def _run(
    *args: str,
    cwd: Path,
    env: dict[str, str] | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    merged_env = {**os.environ, **(env or {})}
    # Ensure isolated subprocesses never import the editable checkout via PYTHONPATH.
    merged_env.pop("PYTHONPATH", None)
    completed = subprocess.run(
        args,
        cwd=cwd,
        env=merged_env,
        capture_output=True,
        text=True,
        check=False,
        timeout=180,
    )
    if check and completed.returncode != 0:
        raise AssertionError(
            f"command failed ({completed.returncode}): {args}\n"
            f"STDOUT:\n{completed.stdout}\nSTDERR:\n{completed.stderr}"
        )
    return completed


def _run_json(
    litai: Path,
    *args: str,
    cwd: Path,
    env: dict[str, str] | None = None,
    expected_code: int = 0,
) -> dict[str, object]:
    completed = _run(str(litai), "--json", *args, cwd=cwd, env=env, check=False)
    if completed.returncode != expected_code:
        raise AssertionError(
            f"expected rc={expected_code}, got {completed.returncode}: {args}\n"
            f"STDOUT:\n{completed.stdout}\nSTDERR:\n{completed.stderr}"
        )
    raw = completed.stdout if completed.stdout.strip() else completed.stderr
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        for line in reversed(raw.splitlines()):
            candidate = line.strip()
            if candidate.startswith("{"):
                return json.loads(candidate)
        raise AssertionError(
            f"non-JSON output from {args!r}: "
            f"STDOUT={completed.stdout!r} STDERR={completed.stderr!r}"
        ) from exc


def _git_head() -> str:
    return subprocess.run(
        ["git", "-C", str(REPO_ROOT), "rev-parse", "--verify", "HEAD^{commit}"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


class InstalledWheelProjectLayoutQualificationTests(unittest.TestCase):
    """Build a real non-editable wheel, install into an isolated venv, and qualify."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tempdir = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._tempdir.cleanup)
        cls.work = Path(cls._tempdir.name).resolve()
        wheel_dir = cls.work / "wheels"
        wheel_dir.mkdir()

        # Consume QUALIFIED_WHEEL_MANIFEST when provided (fail-closed) or reuse
        # the content-addressed session wheel cache, copying into cls.work.
        with acquire_qualified_wheel(REPO_ROOT, work_dir=wheel_dir) as acquired:
            cls.wheel = acquired.wheel_path

        # Prepare a local bare parent clone (remotes stripped) for offline init --from.
        cls.local_parent = cls.work / "parent.git"
        _run(
            "git",
            "clone",
            "--bare",
            "--quiet",
            str(REPO_ROOT),
            str(cls.local_parent),
            cwd=cls.work,
        )
        _run(
            "git",
            "-C",
            str(cls.local_parent),
            "remote",
            "remove",
            "origin",
            cwd=cls.work,
        )

        # Create an isolated non-editable venv inheriting pure runtime deps via .pth
        # and installing literate-ai strictly from the built wheel.
        cls.venv = cls.work / "isolated-venv"
        _run(sys.executable, "-m", "venv", str(cls.venv), cwd=cls.work)
        scripts = cls.venv / ("Scripts" if os.name == "nt" else "bin")
        cls.venv_python = scripts / ("python.exe" if os.name == "nt" else "python")
        cls.litai = scripts / ("litai.exe" if os.name == "nt" else "litai")

        # Install the wheel and its pure-Python dependencies offline from current env's
        # wheelhouse or local site-packages fallback.
        site_packages = next(
            Path(p)
            for p in sys.path
            if p and Path(p).is_dir() and "site-packages" in Path(p).parts
        )
        _run(
            str(cls.venv_python),
            "-m",
            "pip",
            "install",
            "--no-deps",
            "--no-index",
            str(cls.wheel),
            cwd=cls.work,
        )
        # Expose pure third-party dependencies (e.g. pyyaml, jsonschema) via .pth
        # WITHOUT adding the editable repository src/ tree.
        if os.name == "nt":
            venv_site = cls.venv / "Lib" / "site-packages"
            if not venv_site.is_dir():
                raise AssertionError(f"missing venv site-packages: {venv_site}")
        else:
            venv_site = next(
                p
                for p in (cls.venv / "lib").glob("python*/site-packages")
                if p.is_dir()
            )
        # Verify literate_ai is imported from the installed wheel, not repo src/.
        (venv_site / "_deps_only.pth").write_text(
            f"{site_packages}\n", encoding="utf-8"
        )
        check_origin = _run(
            str(cls.venv_python),
            "-c",
            "import literate_ai; print(literate_ai.__file__)",
            cwd=cls.work,
        ).stdout.strip()
        resolved_origin = Path(check_origin).resolve()
        if resolved_origin.is_relative_to(
            (REPO_ROOT / "src").resolve()
        ) or not resolved_origin.is_relative_to(cls.venv.resolve()):
            raise AssertionError(
                f"isolated venv loaded unexpected literate_ai origin: {check_origin}"
            )
        if not cls.litai.is_file():
            raise AssertionError(f"installed litai binary missing: {cls.litai}")
        cls.iso_env = {
            "OBJ_DIR": str(cls.work / "objects"),
            "HOME": str(cls.work / "home"),
        }
        (cls.work / "home").mkdir(exist_ok=True)

    def test_wheel_fresh_init_containment_and_cli_discovery(self) -> None:
        project = self.work / "wheel-fresh-init"
        init_env = _run_json(
            self.litai,
            "init",
            str(project),
            "--from",
            f"{self.local_parent}#{_git_head()}",
            "--flavor",
            "python",
            "--flavor",
            "macos",
            "--flavor",
            "make",
            "--source-intelligence-provider",
            "none",
            cwd=self.work,
            env=self.iso_env,
        )
        self.assertTrue(init_env["ok"])
        self.assertEqual(
            sorted(p.name for p in project.iterdir()),
            ["litai"],
        )
        self.assertTrue((project / "litai" / "literate.project.json").is_file())
        self.assertFalse((project / "literate.project.json").exists())

        nested = project / "src" / "pkg"
        nested.mkdir(parents=True)
        (nested / "app.py").write_text("print('wheel-fresh')\n", encoding="utf-8")

        for cwd in (project, nested):
            _run_json(self.litai, "project", "validate", cwd=cwd, env=self.iso_env)
            verify_env = _run_json(
                self.litai,
                "verify",
                cwd=cwd,
                env=self.iso_env,
                expected_code=1,
            )
            gate_states = {g["gate"]: g["state"] for g in verify_env["result"]["gates"]}
            self.assertEqual(gate_states["authority"], "pass", verify_env)
            self.assertEqual(gate_states["locks"], "pass", verify_env)
            lock_env = _run_json(
                self.litai,
                "lock",
                "litai/samples/hello-component",
                "--check",
                cwd=cwd,
                env=self.iso_env,
            )
            self.assertTrue(lock_env["result"]["current"])
            _run_json(
                self.litai,
                "plan",
                "litai/samples/hello-component",
                cwd=cwd,
                env=self.iso_env,
            )

    def test_wheel_onboard_adopt_places_framework_under_litai(self) -> None:
        project = self.work / "wheel-adopted-app"
        project.mkdir()
        (project / "README.md").write_text("# Wheel Adopted App\n", encoding="utf-8")
        (project / "src").mkdir()
        (project / "src" / "main.py").write_text("print('adopted')\n", encoding="utf-8")
        _run("git", "init", "-b", "main", "-q", cwd=project)
        _run("git", "config", "user.name", "Wheel Test", cwd=project)
        _run("git", "config", "user.email", "wheel@example.invalid", cwd=project)
        _run("git", "add", ".", cwd=project)
        _run("git", "commit", "-qm", "initial native app", cwd=project)

        plan_env = _run_json(
            self.litai,
            "onboard",
            "adopt",
            str(project),
            "--default-branch",
            "main",
            cwd=project,
            env=self.iso_env,
        )
        apply_env = _run_json(
            self.litai,
            "onboard",
            "adopt",
            str(project),
            "--default-branch",
            "main",
            "--apply",
            "--acknowledge",
            "--expect-plan",
            str(plan_env["result"]["plan_identity"]),
            cwd=project,
            env=self.iso_env,
        )
        self.assertTrue(apply_env["ok"])
        self.assertTrue((project / "litai" / "literate.project.json").is_file())
        self.assertFalse((project / "literate.project.json").exists())
        self.assertEqual(
            (project / "src" / "main.py").read_text(encoding="utf-8"),
            "print('adopted')\n",
        )
        self.assertEqual(
            (project / "README.md").read_text(encoding="utf-8"),
            "# Wheel Adopted App\n",
        )

    @unittest.skipIf(
        os.name == "nt", "exclusive legacy migration requires POSIX custody"
    )
    def test_wheel_legacy_root_project_auto_migrates_on_litai_update(self) -> None:
        project = self.work / "wheel-legacy-update"
        # Scaffold a legacy root-layout derived project using the installed wheel.
        _run(
            str(self.venv_python),
            "-c",
            (
                "from pathlib import Path\n"
                "from literate_ai.adapters.project_initialization import "
                "FilesystemProjectInitializationAdapter\n"
                "from literate_ai.adapters.project_scaffold_placement import "
                "ScaffoldLayout\n"
                "from literate_ai.contracts import (\n"
                "    RepositoryLineage, RepositoryParentSelection,\n"
                ")\n"
                f"target = Path({str(project)!r})\n"
                "FilesystemProjectInitializationAdapter(\n"
                "    standard_binding_provider=lambda: None,\n"
                "    repository_lineage_resolver="
                "lambda sel: RepositoryLineage(sel, (), ()),\n"
                ").initialize(\n"
                "    target,\n"
                "    flavor_selectors=('+python', '+macos', '+make'),\n"
                "    source_intelligence_provider='none',\n"
                "    empty=False,\n"
                "    parent_selection=RepositoryParentSelection.root(),\n"
                "    layout=ScaffoldLayout.LEGACY_ROOT_FIXTURE,\n"
                ")\n"
            ),
            cwd=self.work,
            env=self.iso_env,
        )
        nested = project / "src" / "app"
        nested.mkdir(parents=True)
        (nested / "service.py").write_text("SERVICE = 'native'\n", encoding="utf-8")
        (project / "README.md").write_text(
            "# Legacy Root Native App\n", encoding="utf-8"
        )
        (project / "AGENTS.md").write_text(
            "# Custom Wheel Rules\n\nKeep custom root notes verbatim.\n"
            "Read and follow `SKILL.md`.\n",
            encoding="utf-8",
        )

        # Read-only update plans migration without touching files.
        plan_env = _run_json(
            self.litai, "update", str(project), cwd=project, env=self.iso_env
        )
        self.assertEqual(plan_env["result"]["mode"], "read-only-plan")
        self.assertIn("layout_migration", plan_env["result"])
        self.assertTrue((project / "literate.project.json").is_file())
        self.assertFalse((project / "litai").exists())

        # `litai update --apply` migrates cleanly into litai/ and keeps native files.
        apply_env = _run_json(
            self.litai, "update", str(project), "--apply", cwd=project, env=self.iso_env
        )
        self.assertEqual(apply_env["result"]["mode"], "applied")
        self.assertTrue(apply_env["result"]["layout_migration"]["applied"])
        self.assertTrue((project / "litai" / "literate.project.json").is_file())
        self.assertTrue((project / "litai" / "SKILL.md").is_file())
        self.assertFalse((project / "literate.project.json").exists())
        self.assertFalse((project / "SKILL.md").exists())
        self.assertEqual(
            (nested / "service.py").read_text(encoding="utf-8"),
            "SERVICE = 'native'\n",
        )
        self.assertEqual(
            (project / "README.md").read_text(encoding="utf-8"),
            "# Legacy Root Native App\n",
        )
        agents_text = (project / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("Keep custom root notes verbatim.", agents_text)
        self.assertIn("litai/SKILL.md", agents_text)

        for cwd in (project, nested):
            _run_json(self.litai, "project", "validate", cwd=cwd, env=self.iso_env)
            _run_json(self.litai, "verify", cwd=cwd, env=self.iso_env)
            lock_env = _run_json(
                self.litai, "lock", "--check", cwd=cwd, env=self.iso_env
            )
            self.assertTrue(lock_env["result"]["current"])
            _run_json(
                self.litai,
                "plan",
                "litai/samples/hello-component",
                cwd=cwd,
                env=self.iso_env,
            )

    @unittest.skipIf(
        os.name == "nt", "exclusive legacy migration requires POSIX custody"
    )
    def test_wheel_fail_closed_negative_controls_and_recovery(self) -> None:
        def make_legacy(name: str) -> Path:
            target = self.work / name
            _run(
                str(self.venv_python),
                "-c",
                (
                    "from pathlib import Path\n"
                    "from literate_ai.adapters.project_initialization import "
                    "FilesystemProjectInitializationAdapter\n"
                    "from literate_ai.adapters.project_scaffold_placement import "
                    "ScaffoldLayout\n"
                    "from literate_ai.contracts import (\n"
                    "    RepositoryLineage, RepositoryParentSelection,\n"
                    ")\n"
                    f"target = Path({str(target)!r})\n"
                    "FilesystemProjectInitializationAdapter(\n"
                    "    standard_binding_provider=lambda: None,\n"
                    "    repository_lineage_resolver="
                    "lambda sel: RepositoryLineage(sel, (), ()),\n"
                    ").initialize(\n"
                    "    target,\n"
                    "    flavor_selectors=('+python', '+macos', '+make'),\n"
                    "    source_intelligence_provider='none',\n"
                    "    empty=True,\n"
                    "    parent_selection=RepositoryParentSelection.root(),\n"
                    "    layout=ScaffoldLayout.LEGACY_ROOT_FIXTURE,\n"
                    ")\n"
                ),
                cwd=self.work,
                env=self.iso_env,
            )
            (target / "app.txt").write_bytes(b"APP_SAFE_BYTES\n")
            (target / "AGENTS.md").write_text(
                "# Custom\nKeep me.\nRead `SKILL.md`.\n", encoding="utf-8"
            )
            return target

        # 1. Destination collision
        collision = make_legacy("wheel-neg-collision")
        (collision / "litai").mkdir()
        (collision / "litai" / "existing.txt").write_bytes(b"USER_FILE\n")
        err = _run_json(
            self.litai,
            "update",
            str(collision),
            "--apply",
            cwd=collision,
            env=self.iso_env,
            expected_code=2,
        )
        self.assertEqual(err["error"]["code"], "project.layout.target_occupied")
        self.assertEqual(
            (collision / "litai" / "existing.txt").read_bytes(), b"USER_FILE\n"
        )
        self.assertEqual((collision / "app.txt").read_bytes(), b"APP_SAFE_BYTES\n")

        # 2. Escaping symlink
        if hasattr(os, "symlink"):
            symlink_proj = make_legacy("wheel-neg-symlink")
            outside = self.work / "outside-target.txt"
            outside.write_bytes(b"OUTSIDE\n")
            (symlink_proj / "docs" / "escape.md").symlink_to(outside)
            err = _run_json(
                self.litai,
                "update",
                str(symlink_proj),
                "--apply",
                cwd=symlink_proj,
                env=self.iso_env,
                expected_code=2,
            )
            self.assertEqual(err["error"]["code"], "project.layout.path_unsafe")
            self.assertEqual(outside.read_bytes(), b"OUTSIDE\n")

        # 3. Stale plan
        stale = make_legacy("wheel-neg-stale")
        plan_env = _run_json(
            self.litai,
            "project",
            "layout",
            "plan",
            "--migration",
            "--project",
            str(stale),
            cwd=stale,
            env=self.iso_env,
        )
        (stale / "AGENTS.md").write_text(
            "# Custom\nChanged after plan.\nRead `SKILL.md`.\n", encoding="utf-8"
        )
        err = _run_json(
            self.litai,
            "project",
            "layout",
            "apply",
            "--project",
            str(stale),
            "--plan-identity",
            str(plan_env["result"]["plan_identity"]),
            "--acknowledge",
            cwd=stale,
            env=self.iso_env,
            expected_code=2,
        )
        self.assertEqual(err["error"]["code"], "project.layout.plan_stale")

        # 4. Interrupted migration + recovery via `litai project layout recover`
        crashed = make_legacy("wheel-neg-recovery")
        agents_before = (crashed / "AGENTS.md").read_bytes()
        plan_env = _run_json(
            self.litai,
            "project",
            "layout",
            "plan",
            "--migration",
            "--project",
            str(crashed),
            cwd=crashed,
            env=self.iso_env,
        )
        plan_id = str(plan_env["result"]["plan_identity"])
        _run(
            str(self.venv_python),
            "-c",
            (
                "from pathlib import Path\n"
                "from literate_ai.adapters.derived_layout_migration import "
                "apply_derived_layout_migration\n"
                "from literate_ai.adapters.project_layout_planning import "
                "ProjectLayoutPlanError\n"
                "try:\n"
                f"    apply_derived_layout_migration(\n"
                f"        Path({str(crashed)!r}),\n"
                f"        {plan_id!r},\n"
                "        acknowledge=True,\n"
                "        fault_hook=lambda p, _: (\n"
                "            (_ for _ in ()).throw(RuntimeError('boom'))\n"
                "            if p == 'mid_move_originals' else None\n"
                "        ),\n"
                "    )\n"
                "except ProjectLayoutPlanError:\n"
                "    pass\n"
            ),
            cwd=self.work,
            env=self.iso_env,
        )
        dirty_err = _run_json(
            self.litai,
            "update",
            str(crashed),
            "--apply",
            cwd=crashed,
            env=self.iso_env,
            expected_code=2,
        )
        self.assertEqual(dirty_err["error"]["code"], "project.layout.dirty_state")

        rec_env = _run_json(
            self.litai,
            "project",
            "layout",
            "recover",
            "--project",
            str(crashed),
            "--plan-identity",
            plan_id,
            "--acknowledge",
            cwd=crashed,
            env=self.iso_env,
        )
        self.assertTrue(rec_env["result"]["rolled_back"])
        self.assertEqual((crashed / "app.txt").read_bytes(), b"APP_SAFE_BYTES\n")
        self.assertEqual((crashed / "AGENTS.md").read_bytes(), agents_before)
        self.assertTrue((crashed / "literate.project.json").is_file())
        self.assertFalse((crashed / "litai").exists())


if __name__ == "__main__":
    unittest.main()
