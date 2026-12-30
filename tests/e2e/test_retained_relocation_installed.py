"""Non-editable installed-wheel E2E journeys for ADR 0057 (ADOPT-RELOCATE-001).

Builds a real non-editable wheel of this checkout, installs it into an isolated
virtual environment with PYTHONPATH unset, verifies imports resolve strictly from
the installed site-packages prefix, and drives real ``litai`` CLI journeys:
  1. Initial placement in a custom subdirectory + custom wrapper Component
     -> earn receipt -> relocate to repository root ('.') -> old receipt refused
     -> fresh lock + readmit + fresh receipt.
  2. Initial placement at repository root ('.') + custom wrapper Component
     -> earn receipt -> relocate to custom non-default subdirectory -> old
     receipt refused -> fresh lock + readmit + fresh receipt.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import sysconfig
import tempfile
import unittest
import venv
from pathlib import Path

from tests.support.qualified_wheel_fixture import (
    acquire_qualified_wheel,
    sanitized_wheel_env,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def _author_real_python_project(root: Path, python_exe: str) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "calc.py").write_text(
        "def multiply(a, b):\n    return a * b\n", encoding="utf-8"
    )
    (root / "test_calc.py").write_text(
        "import unittest\n"
        "from calc import multiply\n\n"
        "class CalcTests(unittest.TestCase):\n"
        "    def test_multiply(self):\n"
        "        self.assertEqual(multiply(6, 7), 42)\n\n"
        "if __name__ == '__main__':\n"
        "    unittest.main()\n",
        encoding="utf-8",
    )
    (root / "Makefile").write_text(
        f'build:\n\t"{python_exe}" -m py_compile calc.py\n'
        f'test:\n\t"{python_exe}" -m unittest test_calc.py -v\n',
        encoding="utf-8",
    )


@unittest.skipIf(os.name == "nt", "retained relocation requires POSIX exclusive rename")
class InstalledWheelRetainedRelocationTests(unittest.TestCase):
    """Non-editable installed-wheel journeys across subdir, root, and custom dirs."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.base = Path(cls._tmp.name).resolve()
        wheels_dir = cls.base / "wheels"
        wheels_dir.mkdir()
        with acquire_qualified_wheel(REPOSITORY_ROOT, work_dir=wheels_dir) as acquired:
            cls.wheel = acquired.wheel_path

        cls.venv_dir = cls.base / "installed-env"
        venv.EnvBuilder(with_pip=False, symlinks=(os.name != "nt")).create(cls.venv_dir)
        scripts = cls.venv_dir / ("Scripts" if os.name == "nt" else "bin")
        cls.installed_python = scripts / ("python.exe" if os.name == "nt" else "python")
        cls.litai_bin = scripts / ("litai.exe" if os.name == "nt" else "litai")

        # Expose third-party runtime dependencies already present in the test venv
        # without ever exposing the repository src/ checkout or editable literate_ai.
        host_purelib = Path(sysconfig.get_path("purelib")).resolve()
        installed_purelib = Path(
            subprocess.check_output(
                [
                    str(cls.installed_python),
                    "-c",
                    "import sysconfig; print(sysconfig.get_path('purelib'))",
                ],
                text=True,
            ).strip()
        ).resolve()

        # Install the built non-editable wheel into the isolated venv first so
        # site-packages precedence guarantees literate_ai resolves from the wheel.
        install = subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "--python",
                str(cls.installed_python),
                "install",
                "--no-deps",
                "--no-index",
                str(cls.wheel),
            ],
            cwd=cls.base,
            env=sanitized_wheel_env(),
            text=True,
            capture_output=True,
            check=False,
        )
        if install.returncode != 0:
            raise RuntimeError(
                f"wheel install failed ({install.returncode}): "
                f"{install.stdout}\n{install.stderr}"
            )
        # Add host third-party packages at the end of sys.path.
        (installed_purelib / "_test_third_party.pth").write_text(
            f"import sys; sys.path.append({str(host_purelib)!r})\n",
            encoding="utf-8",
        )

        cls.cli_env = dict(os.environ)
        for var in (
            "PYTHONPATH",
            "PYTHONHOME",
            "VIRTUAL_ENV",
            "PYTHONPYCACHEPREFIX",
            "__PYVENV_LAUNCHER__",
        ):
            cls.cli_env.pop(var, None)
        cls.cli_env["PYTHONDONTWRITEBYTECODE"] = "1"

        # Prove the installed interpreter loads literate_ai strictly from the
        # installed wheel prefix, never from the repository checkout.
        origin_file = subprocess.check_output(
            [
                str(cls.installed_python),
                "-c",
                "import literate_ai; from pathlib import Path; "
                "print(Path(literate_ai.__file__).resolve())",
            ],
            cwd=cls.base,
            env=cls.cli_env,
            text=True,
        ).strip()
        if not Path(origin_file).is_relative_to(cls.venv_dir):
            raise RuntimeError(
                f"installed python loaded literate_ai outside venv: {origin_file}"
            )

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def _cli(self, *args: str, cwd: Path | None = None, expected_exit: int = 0) -> dict:
        completed = subprocess.run(
            [str(self.litai_bin), "--json", *args],
            cwd=cwd or self.base,
            env=self.cli_env,
            text=True,
            capture_output=True,
            timeout=300,
            check=False,
        )
        self.assertEqual(
            completed.returncode,
            expected_exit,
            f"litai {' '.join(args)} exited {completed.returncode}:\n"
            f"stdout={completed.stdout}\nstderr={completed.stderr}",
        )
        raw = completed.stdout if expected_exit == 0 else completed.stderr
        return json.loads(raw)

    def _earn_and_verify_receipt(self, project: Path, label: str) -> None:
        candidate = self.base / f"cand-{label}.json"
        self._cli(
            "project",
            "test-receipt",
            "run-retained",
            str(candidate),
            "--project",
            str(project),
        )
        self._cli(
            "project",
            "test-receipt",
            "update",
            str(candidate),
            "--project",
            str(project),
        )
        self._cli(
            "project",
            "test-receipt",
            "require-current",
            "--project",
            str(project),
        )

    def _requalify(self, project: Path, wrapper: str, label: str) -> None:
        self._cli("lock", str(project / wrapper))
        rplan = self._cli(
            "project", "retained-harness", "readmit", "--project", str(project)
        )["result"]
        self._cli(
            "project",
            "retained-harness",
            "readmit",
            "--project",
            str(project),
            "--apply",
            "--acknowledge",
            "--expected-plan-identity",
            rplan["plan_identity"],
        )
        self._earn_and_verify_receipt(project, label)

    def test_installed_subdir_to_root_and_root_to_custom_dir_journeys(self) -> None:
        # Journey 1: Initial placement in custom subdirectory + custom wrapper,
        # then transactional relocation to repository root ('.').
        proj_sub = self.base / "installed-subdir"
        _author_real_python_project(proj_sub, "python3")
        adopt_plan = self._cli(
            "onboard",
            "adopt",
            str(proj_sub),
            "--profile",
            "convert",
            "--flavor",
            "python",
            "--source-intelligence-provider",
            "none",
            "--allow-unready",
            "--implementation-directory",
            "app",
            "--wrapper-component",
            "components/app-wrapper",
        )["result"]
        self.assertTrue(adopt_plan["apply_supported"])
        self._cli(
            "onboard",
            "adopt",
            str(proj_sub),
            "--profile",
            "convert",
            "--flavor",
            "python",
            "--source-intelligence-provider",
            "none",
            "--allow-unready",
            "--implementation-directory",
            "app",
            "--wrapper-component",
            "components/app-wrapper",
            "--apply",
            "--acknowledge",
            "--expect-plan",
            adopt_plan["plan_identity"],
        )
        self.assertTrue((proj_sub / "app/calc.py").is_file())
        self._earn_and_verify_receipt(proj_sub, "j1-initial")

        reloc_plan = self._cli(
            "project",
            "relocate-implementation",
            ".",
            "--project",
            str(proj_sub),
        )["result"]
        self._cli(
            "project",
            "relocate-implementation",
            ".",
            "--project",
            str(proj_sub),
            "--apply",
            "--acknowledge",
            "--allow-host-execution",
            "--expected-plan-identity",
            reloc_plan["plan_identity"],
        )
        self.assertTrue((proj_sub / "calc.py").is_file())
        self.assertFalse((proj_sub / "app").exists())
        # Old receipt must fail closed after relocation.
        self._cli(
            "project",
            "test-receipt",
            "require-current",
            "--project",
            str(proj_sub),
            expected_exit=2,
        )
        self._requalify(proj_sub, "litai/components/app-wrapper", "j1-at-root")

        # Journey 2: Initial placement at repository root ('.') + custom wrapper,
        # then transactional relocation to custom non-default subdirectory.
        proj_root = self.base / "installed-root"
        _author_real_python_project(proj_root, "python3")
        root_plan = self._cli(
            "onboard",
            "adopt",
            str(proj_root),
            "--profile",
            "convert",
            "--flavor",
            "python",
            "--source-intelligence-provider",
            "none",
            "--allow-unready",
            "--implementation-directory",
            ".",
            "--wrapper-component",
            "components/root-wrapper",
        )["result"]
        self.assertTrue(root_plan["apply_supported"])
        self._cli(
            "onboard",
            "adopt",
            str(proj_root),
            "--profile",
            "convert",
            "--flavor",
            "python",
            "--source-intelligence-provider",
            "none",
            "--allow-unready",
            "--implementation-directory",
            ".",
            "--wrapper-component",
            "components/root-wrapper",
            "--apply",
            "--acknowledge",
            "--expect-plan",
            root_plan["plan_identity"],
        )
        self.assertTrue((proj_root / "calc.py").is_file())
        self._earn_and_verify_receipt(proj_root, "j2-initial-root")

        move_plan = self._cli(
            "project",
            "relocate-implementation",
            "legacy-core/service",
            "--wrapper-component",
            "components/service-wrapper",
            "--project",
            str(proj_root),
        )["result"]
        self._cli(
            "project",
            "relocate-implementation",
            "legacy-core/service",
            "--wrapper-component",
            "components/service-wrapper",
            "--project",
            str(proj_root),
            "--apply",
            "--acknowledge",
            "--allow-host-execution",
            "--expected-plan-identity",
            move_plan["plan_identity"],
        )
        self.assertTrue((proj_root / "legacy-core/service/calc.py").is_file())
        self.assertFalse((proj_root / "calc.py").exists())
        self._cli(
            "project",
            "test-receipt",
            "require-current",
            "--project",
            str(proj_root),
            expected_exit=2,
        )
        self._requalify(
            proj_root, "litai/components/service-wrapper", "j2-at-custom-sub"
        )


if __name__ == "__main__":
    unittest.main()
