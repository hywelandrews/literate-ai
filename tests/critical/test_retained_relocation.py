"""ADR 0057 (ADOPT-RELOCATE-001): initial placement and relocation tests."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from literate_ai.adapters import retained_relocation as relocation
from literate_ai.adapters.lifecycle_lock import project_lifecycle_lock
from literate_ai.adapters.project_initialization import (
    FilesystemProjectInitializationAdapter,
    apply_init_flavor_defaults,
)
from literate_ai.adapters.retained_layout import (
    RETAINED_LAYOUT_PATH,
    read_retained_layout_declaration,
)
from literate_ai.contracts import ProjectInitializationOrigin
from tests.support.fixtures_test_retained_harness_receipts import _invoke


def _origin() -> ProjectInitializationOrigin:
    return ProjectInitializationOrigin(
        repository_url="https://github.com/jordanhubbard/literate-ai",
        git_revision="a" * 40,
        distribution_name="literate-ai",
        distribution_version="1.5.0",
    )


def _create_sample_app(root: Path, *, init_git: bool = False) -> None:
    """Author a real small Python application with Make build/test/package targets."""
    root.mkdir(parents=True, exist_ok=True)
    executable = Path(sys.executable).as_posix()
    (root / "app.py").write_text(
        "def add(a, b):\n    return a + b\n",
        encoding="utf-8",
    )
    (root / "test_app.py").write_text(
        "import unittest\n"
        "from app import add\n\n"
        "class AddTests(unittest.TestCase):\n"
        "    def test_add(self):\n"
        "        self.assertEqual(add(2, 3), 5)\n\n"
        "if __name__ == '__main__':\n"
        "    unittest.main()\n",
        encoding="utf-8",
    )
    (root / "Makefile").write_text(
        f'build:\n\t"{executable}" -m py_compile app.py\n'
        f'test:\n\t"{executable}" -m unittest test_app.py -v\n',
        encoding="utf-8",
    )
    if init_git:
        subprocess.run(["git", "init", "-q"], cwd=root, check=True)
        subprocess.run(
            ["git", "config", "user.email", "test@example.invalid"],
            cwd=root,
            check=True,
        )
        subprocess.run(
            ["git", "config", "user.name", "Test User"], cwd=root, check=True
        )
        subprocess.run(["git", "add", "."], cwd=root, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "initial"], cwd=root, check=True)


def _convert_project(
    root: Path,
    *,
    project_id: str = "relocate-demo",
    implementation_directory: str | None = None,
    wrapper_component: str | None = None,
) -> dict:
    adapter = FilesystemProjectInitializationAdapter(
        initialization_origin_provider=_origin
    )
    return adapter.initialize(
        root,
        project_id=project_id,
        flavor_selectors=apply_init_flavor_defaults(["python"]),
        convert=True,
        run_baseline=True,
        allow_unready=True,
        implementation_directory=implementation_directory,
        wrapper_component=wrapper_component,
    )


def _earn_and_require_receipt(
    test_case: unittest.TestCase, root: Path, name: str
) -> None:
    candidate = root.parent / f"candidate-{name}.json"
    code, run_res = _invoke(
        "project",
        "test-receipt",
        "run-retained",
        str(candidate),
        "--project",
        str(root),
    )
    test_case.assertEqual(code, 0, run_res)
    code, rec_res = _invoke(
        "project",
        "test-receipt",
        "update",
        str(candidate),
        "--project",
        str(root),
    )
    test_case.assertEqual(code, 0, rec_res)
    code, req_res = _invoke(
        "project",
        "test-receipt",
        "require-current",
        "--project",
        str(root),
    )
    test_case.assertEqual(code, 0, req_res)


def _requalify_after_relocation(
    test_case: unittest.TestCase, root: Path, wrapper_component: str, receipt_name: str
) -> None:
    code, lock_res = _invoke(
        "lock",
        str(root / wrapper_component),
    )
    test_case.assertEqual(code, 0, lock_res)

    code, plan_res = _invoke(
        "project",
        "retained-harness",
        "readmit",
        "--project",
        str(root),
    )
    test_case.assertEqual(code, 0, plan_res)
    plan_id = plan_res["result"]["plan_identity"]

    code, apply_res = _invoke(
        "project",
        "retained-harness",
        "readmit",
        "--project",
        str(root),
        "--apply",
        "--acknowledge",
        "--expected-plan-identity",
        plan_id,
    )
    test_case.assertEqual(code, 0, apply_res)
    _earn_and_require_receipt(test_case, root, receipt_name)


def _snapshot_tree(root: Path) -> dict[str, tuple]:
    snap: dict[str, tuple] = {}
    for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        current = Path(dirpath)
        dirnames[:] = sorted(d for d in dirnames if d != ".litai-locks")
        for name in sorted(dirnames):
            p = current / name
            rel = p.relative_to(root).as_posix()
            st = p.lstat()
            if stat.S_ISLNK(st.st_mode):
                snap[rel] = ("symlink", os.readlink(p), st.st_ino)
            else:
                snap[rel] = ("dir", stat.S_IMODE(st.st_mode))
        for name in sorted(filenames):
            p = current / name
            rel = p.relative_to(root).as_posix()
            st = p.lstat()
            if stat.S_ISLNK(st.st_mode):
                snap[rel] = ("symlink", os.readlink(p), st.st_ino)
            else:
                is_metadata = rel.startswith(
                    (".literate/", "litai/.literate/")
                ) or rel in {"litai.harness.mk", "litai/litai.harness.mk"}
                snap[rel] = (
                    "file",
                    stat.S_IMODE(st.st_mode),
                    p.read_bytes(),
                    None if is_metadata else st.st_ino,
                )
    return snap


class RetainedInitialPlacementAndRelocationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.workspace = Path(self._tmp.name).resolve()

    def test_initial_placement_legacy_subdirectory_and_root_earn_receipts(self) -> None:
        # 1. Legacy default keeps exact historical layout without retained-layout.json.
        legacy_root = self.workspace / "legacy-default"
        _create_sample_app(legacy_root)
        _convert_project(legacy_root, project_id="legacy-default")
        self.assertFalse((legacy_root / RETAINED_LAYOUT_PATH).exists())
        self.assertTrue(
            (
                legacy_root
                / "litai/components/legacy-project-wrapper/implementation/app.py"
            ).is_file()
        )
        _earn_and_require_receipt(self, legacy_root, "legacy")

        # 2. Custom plain subdirectory + custom wrapper Component.
        sub_root = self.workspace / "custom-subdir"
        _create_sample_app(sub_root)
        _convert_project(
            sub_root,
            project_id="custom-subdir",
            implementation_directory="app",
            wrapper_component="components/app-wrapper",
        )
        decl = read_retained_layout_declaration(sub_root)
        self.assertIsNotNone(decl)
        assert decl is not None
        self.assertEqual(decl.implementation_directory, "app")
        self.assertEqual(decl.wrapper_component, "litai/components/app-wrapper")
        self.assertTrue((sub_root / "app/app.py").is_file())
        self.assertTrue(
            (sub_root / "litai/components/app-wrapper/component.lock.json").is_file()
        )
        _earn_and_require_receipt(self, sub_root, "subdir")

        # Scope refresh works on custom subdirectory placement.
        (sub_root / "app/helper.py").write_text("VALUE = 1\n", encoding="utf-8")
        code, plan = _invoke(
            "project", "retained-scope", "refresh", "--project", str(sub_root)
        )
        self.assertEqual(code, 0, plan)
        code, applied = _invoke(
            "project",
            "retained-scope",
            "refresh",
            "--project",
            str(sub_root),
            "--apply",
            "--acknowledge",
            "--expected-plan-identity",
            plan["result"]["plan_identity"],
        )
        self.assertEqual(code, 0, applied)
        _earn_and_require_receipt(self, sub_root, "subdir-refreshed")

        # 3. Repository root ('.') initial placement with custom wrapper Component.
        dot_root = self.workspace / "root-placed"
        _create_sample_app(dot_root)
        _convert_project(
            dot_root,
            project_id="root-placed",
            implementation_directory=".",
            wrapper_component="components/root-wrapper",
        )
        dot_decl = read_retained_layout_declaration(dot_root)
        self.assertIsNotNone(dot_decl)
        assert dot_decl is not None
        self.assertEqual(dot_decl.implementation_directory, ".")
        self.assertEqual(dot_decl.wrapper_component, "litai/components/root-wrapper")
        self.assertIn("litai/literate.project.json", dot_decl.framework_owned_paths)
        self.assertIn("litai/litai.harness.mk", dot_decl.framework_owned_paths)
        self.assertTrue((dot_root / "app.py").is_file())
        self.assertFalse(
            (dot_root / "litai/components/root-wrapper/implementation").exists()
        )
        _earn_and_require_receipt(self, dot_root, "root")

        # Scope refresh at repository root sees newly added source file without
        # mistaking framework-owned files for retained source.
        (dot_root / "extra.py").write_text("EXTRA = True\n", encoding="utf-8")
        code, rplan = _invoke(
            "project", "retained-scope", "refresh", "--project", str(dot_root)
        )
        self.assertEqual(code, 0, rplan)
        self.assertIn("extra.py", rplan["result"]["added"])
        self.assertNotIn("literate.project.json", rplan["result"]["added"])
        code, rapplied = _invoke(
            "project",
            "retained-scope",
            "refresh",
            "--project",
            str(dot_root),
            "--apply",
            "--acknowledge",
            "--expected-plan-identity",
            rplan["result"]["plan_identity"],
        )
        self.assertEqual(code, 0, rapplied)
        _earn_and_require_receipt(self, dot_root, "root-refreshed")

    @unittest.skipIf(
        os.name == "nt", "retained relocation requires POSIX exclusive rename"
    )
    def test_relocation_preserves_modes_symlinks_hardlinks_git_and_refuses_old_receipts(
        self,
    ) -> None:
        root = self.workspace / "legacy-to-subdir"
        _create_sample_app(root, init_git=True)
        _convert_project(root, project_id="legacy-to-subdir")
        impl = root / "litai/components/legacy-project-wrapper/implementation"

        # Add executable script and hardlink group, refresh scope, and earn receipt.
        script = impl / "run.sh"
        script.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        os.chmod(script, 0o755)
        (impl / "sub").mkdir()
        (impl / "sub/data.txt").write_text("hello-hardlink\n", encoding="utf-8")
        os.link(impl / "sub/data.txt", impl / "sub/data_hardlink.txt")

        # Refresh scope so the new files are admitted and earn a valid receipt.
        code, sp = _invoke(
            "project", "retained-scope", "refresh", "--project", str(root)
        )
        self.assertEqual(code, 0, sp)
        code, sa = _invoke(
            "project",
            "retained-scope",
            "refresh",
            "--project",
            str(root),
            "--apply",
            "--acknowledge",
            "--expected-plan-identity",
            sp["result"]["plan_identity"],
        )
        self.assertEqual(code, 0, sa)
        _earn_and_require_receipt(self, root, "before-relocate")

        # Add internal relative file & dir symlinks to prove relocation preserves them.
        if hasattr(os, "symlink"):
            os.symlink("sub/data.txt", impl / "data_link.txt")
            os.symlink("sub", impl / "sub_link")

        old_receipt_bytes = (root / "litai/verification/current.json").read_bytes()
        git_head_before = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=root, text=True
        ).strip()
        hardlink_ino_before = (impl / "sub/data.txt").lstat().st_ino

        # Plan must be strictly read-only.
        snap_before = _snapshot_tree(root)
        code, plan_res = _invoke(
            "project",
            "relocate-implementation",
            "app",
            "--wrapper-component",
            "components/app-wrapper",
            "--project",
            str(root),
        )
        self.assertEqual(code, 0, plan_res)
        self.assertEqual(_snapshot_tree(root), snap_before)
        plan_id = plan_res["result"]["plan_identity"]

        # Missing --acknowledge or --allow-host-execution must refuse without mutation.
        code, no_ack = _invoke(
            "project",
            "relocate-implementation",
            "app",
            "--wrapper-component",
            "components/app-wrapper",
            "--project",
            str(root),
            "--apply",
            "--allow-host-execution",
            "--expected-plan-identity",
            plan_id,
        )
        self.assertEqual(code, 2, no_ack)
        self.assertEqual(no_ack["error"]["code"], "relocate.acknowledgement_required")
        self.assertEqual(_snapshot_tree(root), snap_before)

        code, no_host = _invoke(
            "project",
            "relocate-implementation",
            "app",
            "--wrapper-component",
            "components/app-wrapper",
            "--project",
            str(root),
            "--apply",
            "--acknowledge",
            "--expected-plan-identity",
            plan_id,
        )
        self.assertEqual(code, 2, no_host)
        self.assertEqual(no_host["error"]["code"], "relocate.host_execution_required")
        self.assertEqual(_snapshot_tree(root), snap_before)

        # Apply reviewed relocation.
        code, apply_res = _invoke(
            "project",
            "relocate-implementation",
            "app",
            "--wrapper-component",
            "components/app-wrapper",
            "--project",
            str(root),
            "--apply",
            "--acknowledge",
            "--allow-host-execution",
            "--expected-plan-identity",
            plan_id,
        )
        self.assertEqual(code, 0, apply_res)
        self.assertTrue(apply_res["result"]["applied"])
        self.assertTrue(apply_res["result"]["requalification_required"])

        # Verify modes, hardlinks, symlinks, .git, lineage, old receipt untouched.
        self.assertEqual(stat.S_IMODE((root / "app/run.sh").lstat().st_mode), 0o755)
        self.assertEqual(
            (root / "app/sub/data.txt").lstat().st_ino, hardlink_ino_before
        )
        self.assertEqual(
            (root / "app/sub/data_hardlink.txt").lstat().st_ino, hardlink_ino_before
        )
        if hasattr(os, "symlink"):
            self.assertEqual(os.readlink(root / "app/data_link.txt"), "sub/data.txt")
            self.assertEqual(os.readlink(root / "app/sub_link"), "sub")
        self.assertEqual(
            subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=root, text=True
            ).strip(),
            git_head_before,
        )
        self.assertEqual(
            (root / "litai/verification/current.json").read_bytes(), old_receipt_bytes
        )
        decl = read_retained_layout_declaration(root)
        self.assertIsNotNone(decl)
        assert decl is not None
        self.assertIsNotNone(decl.previous_layout_identity)

        # Old receipt, run-retained, and scope-refresh refuse before requalification!
        code, req_refused = _invoke(
            "project", "test-receipt", "require-current", "--project", str(root)
        )
        self.assertEqual(code, 2, req_refused)
        code, run_refused = _invoke(
            "project",
            "test-receipt",
            "run-retained",
            str(self.workspace / "must-fail.json"),
            "--project",
            str(root),
        )
        self.assertEqual(code, 2, run_refused)
        code, scope_refused = _invoke(
            "project", "retained-scope", "refresh", "--project", str(root)
        )
        self.assertEqual(code, 2, scope_refused)

        # Remove internal symlinks before readmission (scope rejects symlinks)
        # after proving relocation preserved both file and directory symlinks.
        if hasattr(os, "symlink"):
            (root / "app/data_link.txt").unlink()
            (root / "app/sub_link").unlink()

        # Fresh lock + readmit + fresh receipt succeeds!
        _requalify_after_relocation(
            self, root, "litai/components/app-wrapper", "after-subdir"
        )

    @unittest.skipIf(
        os.name == "nt", "retained relocation requires POSIX exclusive rename"
    )
    def test_relocate_subdir_to_root_shared_ancestor_and_back_with_nested_project(
        self,
    ) -> None:
        root = self.workspace / "roundtrip-root"
        _create_sample_app(root, init_git=True)
        _convert_project(
            root,
            project_id="roundtrip-root",
            implementation_directory="app",
            wrapper_component="components/app-wrapper",
        )
        # Add retained file under shared ancestor 'docs/' (framework owns docs/).
        (root / "app/docs").mkdir(exist_ok=True)
        (root / "app/docs/app-guide.md").write_text("# App Guide\n", encoding="utf-8")
        # Add a nested independent project at root that must remain untouched!
        (root / "nested-tool").mkdir()
        (root / "nested-tool/literate.project.json").write_text(
            json.dumps({"project_id": "nested-tool"}) + "\n", encoding="utf-8"
        )
        (root / "nested-tool/tool.py").write_text("TOOL = 1\n", encoding="utf-8")

        # Refresh scope so app/docs/app-guide.md is tracked and earn initial receipt.
        code, sp = _invoke(
            "project", "retained-scope", "refresh", "--project", str(root)
        )
        self.assertEqual(code, 0, sp)
        code, sa = _invoke(
            "project",
            "retained-scope",
            "refresh",
            "--project",
            str(root),
            "--apply",
            "--acknowledge",
            "--expected-plan-identity",
            sp["result"]["plan_identity"],
        )
        self.assertEqual(code, 0, sa)
        _earn_and_require_receipt(self, root, "before-to-root")

        # Relocate app -> '.' (repository root).
        code, plan_to_root = _invoke(
            "project", "relocate-implementation", ".", "--project", str(root)
        )
        self.assertEqual(code, 0, plan_to_root)
        code, applied_root = _invoke(
            "project",
            "relocate-implementation",
            ".",
            "--project",
            str(root),
            "--apply",
            "--acknowledge",
            "--allow-host-execution",
            "--expected-plan-identity",
            plan_to_root["result"]["plan_identity"],
        )
        self.assertEqual(code, 0, applied_root)
        self.assertTrue((root / "app.py").is_file())
        self.assertTrue((root / "docs/app-guide.md").is_file())
        self.assertTrue(
            (root / "litai/docs/decisions/0002-native-literate-ai-rewrite.md").is_file()
        )
        self.assertFalse((root / "app").exists())
        self.assertTrue((root / "nested-tool/literate.project.json").is_file())
        # Old receipt must fail!
        code, stale_receipt = _invoke(
            "project", "test-receipt", "require-current", "--project", str(root)
        )
        self.assertEqual(code, 2, stale_receipt)
        _requalify_after_relocation(
            self, root, "litai/components/app-wrapper", "at-root"
        )

        # Now relocate '.' -> 'src-legacy/service' AND rename wrapper!
        code, plan_to_sub = _invoke(
            "project",
            "relocate-implementation",
            "src-legacy/service",
            "--wrapper-component",
            "components/service-wrapper",
            "--project",
            str(root),
        )
        self.assertEqual(code, 0, plan_to_sub)
        self.assertIn(
            "nested-tool",
            plan_to_sub["result"]["proposed_ownership_partition"][
                "nested_independent_projects"
            ],
        )
        code, applied_sub = _invoke(
            "project",
            "relocate-implementation",
            "src-legacy/service",
            "--wrapper-component",
            "components/service-wrapper",
            "--project",
            str(root),
            "--apply",
            "--acknowledge",
            "--allow-host-execution",
            "--expected-plan-identity",
            plan_to_sub["result"]["plan_identity"],
        )
        self.assertEqual(code, 0, applied_sub)
        self.assertTrue((root / "src-legacy/service/app.py").is_file())
        self.assertTrue((root / "src-legacy/service/docs/app-guide.md").is_file())
        self.assertFalse((root / "app.py").exists())
        self.assertFalse((root / "docs/app-guide.md").exists())
        # Framework files and nested independent project remained untouched at root!
        self.assertTrue(
            (root / "litai/docs/decisions/0002-native-literate-ai-rewrite.md").is_file()
        )
        self.assertTrue((root / "nested-tool/literate.project.json").is_file())
        self.assertTrue((root / "nested-tool/tool.py").is_file())
        self.assertFalse((root / "src-legacy/service/nested-tool").exists())
        self.assertTrue(
            (root / "litai/components/service-wrapper/component.md").is_file()
        )
        self.assertFalse((root / "litai/components/app-wrapper").exists())
        _requalify_after_relocation(
            self, root, "litai/components/service-wrapper", "at-service-sub"
        )

    @unittest.skipIf(
        os.name == "nt", "retained relocation requires POSIX exclusive rename"
    )
    def test_wrapper_only_rename_preserves_implementation_and_requires_requalification(
        self,
    ) -> None:
        root = self.workspace / "wrapper-only"
        _create_sample_app(root)
        _convert_project(
            root,
            project_id="wrapper-only",
            implementation_directory="app",
            wrapper_component="components/first-wrapper",
        )
        _earn_and_require_receipt(self, root, "wrapper-initial")
        code, plan = _invoke(
            "project",
            "relocate-implementation",
            "--wrapper-component",
            "components/second-wrapper",
            "--project",
            str(root),
        )
        self.assertEqual(code, 0, plan)
        self.assertEqual(plan["result"]["source_moves"], [])
        self.assertTrue(plan["result"]["changes_required"])
        code, applied = _invoke(
            "project",
            "relocate-implementation",
            "--wrapper-component",
            "components/second-wrapper",
            "--project",
            str(root),
            "--apply",
            "--acknowledge",
            "--allow-host-execution",
            "--expected-plan-identity",
            plan["result"]["plan_identity"],
        )
        self.assertEqual(code, 0, applied)
        self.assertTrue((root / "app/app.py").is_file())
        self.assertTrue(
            (root / "litai/components/second-wrapper/component.md").is_file()
        )
        self.assertFalse((root / "litai/components/first-wrapper").exists())
        _requalify_after_relocation(
            self, root, "litai/components/second-wrapper", "wrapper-renamed"
        )

    @unittest.skipIf(
        os.name == "nt", "retained relocation requires POSIX exclusive rename"
    )
    def test_negative_controls_stale_plan_collisions_links_hardlinks_cross_device(
        self,
    ) -> None:
        root = self.workspace / "negatives"
        _create_sample_app(root)
        _convert_project(
            root,
            project_id="negatives",
            implementation_directory="app",
            wrapper_component="components/app-wrapper",
        )

        # 1. Stale plan when source bytes change after review.
        plan = relocation.plan_relocate_implementation(
            root, implementation_directory="moved-app"
        )
        (root / "app/app.py").write_text("def add(a, b):\n    return a + b + 0\n")
        snap = _snapshot_tree(root)
        with self.assertRaises(relocation.RetainedRelocationError) as ctx:
            relocation.apply_relocate_implementation(
                root,
                expected_plan_identity=plan["plan_identity"],
                acknowledge=True,
                allow_host_execution=True,
                implementation_directory="moved-app",
            )
        self.assertEqual(ctx.exception.code, "relocate.plan_stale")
        self.assertEqual(_snapshot_tree(root), snap)

        # 2. Exact destination collision & portable casefold alias collision.
        (root / "Occupied").mkdir()
        with self.assertRaises(relocation.RetainedRelocationError) as ctx:
            relocation.plan_relocate_implementation(
                root, implementation_directory="Occupied"
            )
        self.assertEqual(ctx.exception.code, "relocate.destination_collision")
        with self.assertRaises(relocation.RetainedRelocationError) as ctx:
            relocation.plan_relocate_implementation(
                root, implementation_directory="occupied"
            )
        self.assertEqual(ctx.exception.code, "relocate.destination_collision")
        (root / "Occupied").rmdir()

        # 3. Escaping symlink refusal (relative '../' and absolute).
        if hasattr(os, "symlink"):
            escape_link = root / "app/escape.txt"
            os.symlink("../literate.project.json", escape_link)
            with self.assertRaises(relocation.RetainedRelocationError) as ctx:
                relocation.plan_relocate_implementation(
                    root, implementation_directory="moved-app"
                )
            self.assertEqual(ctx.exception.code, "relocate.escaping_symlink")
            escape_link.unlink()

            abs_link = root / "app/abs.txt"
            os.symlink(str(root / "literate.project.json"), abs_link)
            with self.assertRaises(relocation.RetainedRelocationError) as ctx:
                relocation.plan_relocate_implementation(
                    root, implementation_directory="moved-app"
                )
            self.assertEqual(ctx.exception.code, "relocate.escaping_symlink")
            abs_link.unlink()

        # 4. Cross-boundary hardlink refusal.
        outside = root / "external_peer.txt"
        outside.write_text("shared\n", encoding="utf-8")
        inside = root / "app/inside_peer.txt"
        os.link(outside, inside)
        with self.assertRaises(relocation.RetainedRelocationError) as ctx:
            relocation.plan_relocate_implementation(
                root, implementation_directory="moved-app"
            )
        self.assertEqual(ctx.exception.code, "relocate.cross_boundary_hardlink")
        inside.unlink()
        outside.unlink()

        # 5. Cross-device refusal before any mutation.
        real_dev = relocation._device_id

        def fake_dev(path: Path) -> int:
            if path == root / "app":
                return real_dev(path) + 999
            return real_dev(path)

        with (
            mock.patch.object(relocation, "_device_id", side_effect=fake_dev),
            self.assertRaises(relocation.RetainedRelocationError) as ctx,
        ):
            relocation.plan_relocate_implementation(
                root, implementation_directory="moved-app"
            )
        self.assertEqual(ctx.exception.code, "relocate.cross_device")

        # 6. Missing exclusive rename primitive refusal before any mutation.
        with (
            mock.patch.object(
                relocation, "_exclusive_rename_available", return_value=False
            ),
            self.assertRaises(relocation.RetainedRelocationError) as ctx,
        ):
            relocation.plan_relocate_implementation(
                root, implementation_directory="moved-app"
            )
        self.assertEqual(ctx.exception.code, "relocate.exclusive_rename_unavailable")

        # 7. Concurrent lifecycle lock refusal.
        fresh_plan = relocation.plan_relocate_implementation(
            root, implementation_directory="moved-app"
        )
        with project_lifecycle_lock(root, operation="test.other-writer"):
            code, locked = _invoke(
                "project",
                "relocate-implementation",
                "moved-app",
                "--project",
                str(root),
                "--apply",
                "--acknowledge",
                "--allow-host-execution",
                "--expected-plan-identity",
                fresh_plan["plan_identity"],
            )
            self.assertEqual(code, 2, locked)
            self.assertEqual(locked["error"]["code"], "lifecycle.project_locked")

    @unittest.skipIf(
        os.name == "nt", "retained relocation requires POSIX exclusive rename"
    )
    def test_interrupted_root_move_and_metadata_publication_roll_back_exactly(
        self,
    ) -> None:
        root = self.workspace / "rollback-exact"
        _create_sample_app(root)
        _convert_project(
            root,
            project_id="rollback-exact",
            implementation_directory="app",
            wrapper_component="components/app-wrapper",
        )
        snap_before = _snapshot_tree(root)

        # 1. Interrupt mid-move while relocating app -> '.' (multi-file move!).
        plan = relocation.plan_relocate_implementation(
            root, implementation_directory="."
        )
        self.assertGreaterEqual(len(plan["source_moves"]), 3)

        def fail_after_first_move(stage: str, info: dict) -> None:
            if stage == "after_source_move" and info["index"] == 1:
                raise RuntimeError("injected mid-move failure")

        with self.assertRaises(relocation.RetainedRelocationError) as ctx:
            relocation.apply_relocate_implementation(
                root,
                expected_plan_identity=plan["plan_identity"],
                acknowledge=True,
                allow_host_execution=True,
                implementation_directory=".",
                _fault_injector=fail_after_first_move,
            )
        self.assertEqual(ctx.exception.code, "relocate.apply_failed_rolled_back")
        self.assertEqual(_snapshot_tree(root), snap_before)
        self.assertFalse(relocation._recovery_journal_path(root).exists())

        # 2. Interrupt mid-metadata-publication -> full exact rollback!
        def fail_mid_metadata(stage: str, info: dict) -> None:
            if stage == "after_metadata_write" and info["index"] == 2:
                raise RuntimeError("injected mid-metadata failure")

        with self.assertRaises(relocation.RetainedRelocationError) as ctx:
            relocation.apply_relocate_implementation(
                root,
                expected_plan_identity=plan["plan_identity"],
                acknowledge=True,
                allow_host_execution=True,
                implementation_directory=".",
                _fault_injector=fail_mid_metadata,
            )
        self.assertEqual(ctx.exception.code, "relocate.apply_failed_rolled_back")
        self.assertEqual(_snapshot_tree(root), snap_before)
        self.assertFalse(relocation._recovery_journal_path(root).exists())

    @unittest.skipIf(
        os.name == "nt", "retained relocation requires POSIX exclusive rename"
    )
    def test_foreign_change_preserved_and_recovery_requires_authorization(
        self,
    ) -> None:
        root = self.workspace / "crash-recover"
        _create_sample_app(root)
        _convert_project(
            root,
            project_id="crash-recover",
            implementation_directory="app",
            wrapper_component="components/app-wrapper",
        )
        snap_before = _snapshot_tree(root)

        # 1. Simulate a crash mid-move (journal retained on disk, no auto-rollback).
        plan = relocation.plan_relocate_implementation(
            root, implementation_directory="."
        )

        class _SimulatedCrash(RuntimeError):
            _simulate_crash = True

        def crash_mid_move(stage: str, info: dict) -> None:
            if stage == "after_source_move" and info["index"] == 1:
                raise _SimulatedCrash("process killed mid-move")

        with self.assertRaises(_SimulatedCrash):
            relocation.apply_relocate_implementation(
                root,
                expected_plan_identity=plan["plan_identity"],
                acknowledge=True,
                allow_host_execution=True,
                implementation_directory=".",
                _fault_injector=crash_mid_move,
            )
        self.assertTrue(relocation._recovery_journal_path(root).exists())

        # Subsequent plan or apply MUST refuse until recovered!
        code, blocked = _invoke(
            "project", "relocate-implementation", ".", "--project", str(root)
        )
        self.assertEqual(code, 2, blocked)
        self.assertEqual(blocked["error"]["code"], "relocate.recovery_required")

        # --recover without --acknowledge and --allow-host-execution refuses!
        code, unauth = _invoke(
            "project",
            "relocate-implementation",
            "--recover",
            "--acknowledge",
            "--project",
            str(root),
        )
        self.assertEqual(code, 2, unauth)
        self.assertEqual(
            unauth["error"]["code"], "relocate.recovery_authorization_required"
        )

        # Explicit --recover --acknowledge --allow-host-execution restores custody!
        code, recovered = _invoke(
            "project",
            "relocate-implementation",
            "--recover",
            "--acknowledge",
            "--allow-host-execution",
            "--project",
            str(root),
        )
        self.assertEqual(code, 0, recovered)
        self.assertTrue(recovered["result"]["recovered"])
        self.assertEqual(_snapshot_tree(root), snap_before)
        self.assertFalse(relocation._recovery_journal_path(root).exists())

        # 2. Foreign file at original path during interrupted move is preserved!
        fresh_plan = relocation.plan_relocate_implementation(
            root, implementation_directory="."
        )
        foreign_path = root / "app/Makefile"

        def inject_foreign_then_fail(stage: str, info: dict) -> None:
            if stage == "after_source_move" and info["move"]["from"] == "app/Makefile":
                foreign_path.write_text("# foreign user file\n", encoding="utf-8")
                raise RuntimeError("injected failure after foreign creation")

        with self.assertRaises(relocation.RetainedRelocationError) as ctx:
            relocation.apply_relocate_implementation(
                root,
                expected_plan_identity=fresh_plan["plan_identity"],
                acknowledge=True,
                allow_host_execution=True,
                implementation_directory=".",
                _fault_injector=inject_foreign_then_fail,
            )
        self.assertEqual(ctx.exception.code, "relocate.recovery_incomplete")
        self.assertEqual(
            foreign_path.read_text(encoding="utf-8"), "# foreign user file\n"
        )
        self.assertTrue(relocation._recovery_journal_path(root).exists())
        self.assertTrue(
            any(
                item["path"] == "app/Makefile"
                and item["reason"] == "foreign_file_occupies_origin"
                for item in ctx.exception.details["unresolved"]
            )
        )
        # Clean up the foreign file, then explicit recovery completes cleanly!
        foreign_path.unlink()
        rec = relocation.recover_relocate_implementation(
            root, acknowledge=True, allow_host_execution=True
        )
        self.assertTrue(rec["recovered"])
        self.assertEqual(_snapshot_tree(root), snap_before)

    def test_relocation_prerequisites_refuse_before_native_fstat_inspection(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve() / "no-fstat-project"
            root.mkdir()
            valid_id = "sha256:" + "a" * 64
            with mock.patch.object(
                os,
                "fstat",
                side_effect=AssertionError("native fstat before prerequisite"),
            ):
                with self.assertRaises(relocation.RetainedRelocationError) as ctx:
                    relocation.apply_relocate_implementation(
                        root,
                        expected_plan_identity=valid_id,
                        acknowledge=False,
                        allow_host_execution=True,
                    )
                self.assertEqual(
                    ctx.exception.code, "relocate.acknowledgement_required"
                )

                with self.assertRaises(relocation.RetainedRelocationError) as ctx:
                    relocation.apply_relocate_implementation(
                        root,
                        expected_plan_identity=valid_id,
                        acknowledge=True,
                        allow_host_execution=False,
                    )
                self.assertEqual(ctx.exception.code, "relocate.host_execution_required")

                with self.assertRaises(relocation.RetainedRelocationError) as ctx:
                    relocation.apply_relocate_implementation(
                        root,
                        expected_plan_identity="not-a-sha256-uri",
                        acknowledge=True,
                        allow_host_execution=True,
                    )
                self.assertEqual(ctx.exception.code, "relocate.plan_invalid")

                with self.assertRaises(relocation.RetainedRelocationError) as ctx:
                    relocation.recover_relocate_implementation(
                        root, acknowledge=False, allow_host_execution=True
                    )
                self.assertEqual(
                    ctx.exception.code, "relocate.recovery_authorization_required"
                )


if __name__ == "__main__":
    unittest.main()
