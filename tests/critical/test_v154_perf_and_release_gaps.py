"""Regression tests for CLI startup isolation, test-impact leaf skipping, and
content-addressed release artifact reuse."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Lock
from unittest.mock import patch

from literate_ai.contracts import canonical_identity
from literate_ai.release_files import SCHEMA as RELEASE_FILES_SCHEMA
from literate_ai.release_files import file_identity
from literate_ai.test_impact import DependencyChainImpactAnalyzer
from scripts import qualify_release_files as qrf

ROOT = Path(__file__).resolve().parents[2]


class CliLazyStartupAndParserParityTests(unittest.TestCase):
    def test_importing_cli_and_running_help_avoids_heavy_adapters(self) -> None:
        script = """
import io, sys
import literate_ai.cli
assert "literate_ai.cli.dispatch" not in sys.modules
assert "literate_ai.contracts" not in sys.modules

buf = io.StringIO()
try:
    literate_ai.cli.main(["--help"], stdout=buf, stderr=io.StringIO())
except SystemExit as exc:
    assert exc.code == 0, exc.code

forbidden = (
    "literate_ai.adapters.execution_dispatch",
    "literate_ai.adapters.project_tasks",
    "literate_ai.adapters.worker_registry",
    "literate_ai.adapters.worker_lease_management",
    "literate_ai.adapters.standard_project",
    "literate_ai.adapters.flavor_add",
    "literate_ai.adapters.retained_project_unit_packages",
    "literate_ai.project_releases",
    "literate_ai.source_to_specification",
    "literate_ai.security.evidence.ed25519",
)
loaded = [m for m in forbidden if m in sys.modules]
assert not loaded, f"heavy modules eagerly loaded on --help: {loaded}"
"""
        completed = subprocess.run(
            [sys.executable, "-c", script],
            cwd=ROOT,
            env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(
            completed.returncode,
            0,
            f"stdout={completed.stdout}\nstderr={completed.stderr}",
        )

    def test_parser_inline_choices_match_authoritative_contracts(self) -> None:
        from literate_ai.adapters.project_update_work_items import DEFAULT_QUEUE_PATH
        from literate_ai.cli import _parsers, dispatch, release
        from literate_ai.contracts.projects import PROJECT_TYPES
        from literate_ai.project_releases import RELEASE_TARGETS
        from literate_ai.source_to_specification.contracts import ReviewAuthority

        self.assertEqual(
            _parsers._REVIEW_AUTHORITIES,
            tuple(item.value for item in ReviewAuthority),
        )
        self.assertEqual(
            release._RELEASE_TARGETS,
            tuple(sorted(RELEASE_TARGETS)),
        )
        parser = dispatch._parser()
        # Verify --type choices on `init` match PROJECT_TYPES
        init_parser = parser._subparsers._group_actions[0].choices["init"]
        type_action = next(a for a in init_parser._actions if a.dest == "project_type")
        self.assertEqual(tuple(type_action.choices), tuple(sorted(PROJECT_TYPES)))
        update_parser = parser._subparsers._group_actions[0].choices["update"]
        queue_action = next(a for a in update_parser._actions if a.dest == "queue")
        self.assertEqual(queue_action.default, DEFAULT_QUEUE_PATH)

    def test_known_cli_error_matching_handles_loaded_and_unloaded_errors(self) -> None:
        from literate_ai.adapters.standard_project import StandardCommandProjectionError
        from literate_ai.cli.dispatch import _is_known_cli_error
        from literate_ai.cli.errors import CliFailure

        self.assertTrue(_is_known_cli_error(CliFailure("x", "y")))
        self.assertTrue(
            _is_known_cli_error(StandardCommandProjectionError("code", "msg"))
        )
        self.assertFalse(_is_known_cli_error(RuntimeError("unexpected")))

    def test_leaf_src_edits_skip_most_tests_without_escalating(self) -> None:
        analyzer = DependencyChainImpactAnalyzer(ROOT)
        for rel in (
            "src/literate_ai/adapters/adoption_green_guard.py",
            "src/literate_ai/source_to_specification/review.py",
            "src/literate_ai/cli/perf.py",
            "src/literate_ai/cli/docs_impact.py",
        ):
            with self.subTest(changed_path=rel):
                plan = analyzer.plan_test_impact([rel], use_pin_cache=False)
                self.assertFalse(plan.escalated, plan.escalation_reason)
                skip_ratio = 1.0 - (len(plan.modules_to_run) / plan.total_test_modules)
                self.assertGreater(skip_ratio, 0.75)


class ContentAddressedReleaseArtifactReuseTests(unittest.TestCase):
    def test_overlapping_manifest_writes_publish_complete_json(self) -> None:
        replace = Path.replace
        barrier = Barrier(2)
        entered: set[Path] = set()
        entered_lock = Lock()

        def overlapping_replace(temporary: Path, destination: Path) -> Path:
            should_wait = False
            with entered_lock:
                if temporary not in entered:
                    entered.add(temporary)
                    should_wait = True
            if should_wait:
                barrier.wait(timeout=10)
            return replace(temporary, destination)

        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / "manifest.json"
            payloads = ({"result": "first"}, {"result": "second"})
            with (
                patch.object(Path, "replace", overlapping_replace),
                ThreadPoolExecutor(max_workers=2) as pool,
            ):
                writes = [
                    pool.submit(qrf._atomic_write_json, destination, payload)
                    for payload in payloads
                ]
                for write in writes:
                    write.result(timeout=15)

            self.assertIn(json.loads(destination.read_text(encoding="utf-8")), payloads)
            self.assertEqual(list(destination.parent.iterdir()), [destination])

    def test_replace_with_windows_retry_recovers_transient_permission_error(
        self,
    ) -> None:
        real_replace = Path.replace
        attempts = 0

        def flaky_replace(temporary: Path, destination: Path) -> Path:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise PermissionError(13, "Access is denied")
            return real_replace(temporary, destination)

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / ".manifest.json.tmp"
            destination = Path(tmp) / "manifest.json"
            source.write_text('{"ok": true}\n', encoding="utf-8")
            with patch.object(Path, "replace", flaky_replace):
                qrf._replace_with_windows_retry(source, destination, platform_name="nt")
            self.assertEqual(attempts, 2)
            self.assertEqual(
                json.loads(destination.read_text(encoding="utf-8")), {"ok": True}
            )

    def _seed_valid_cache(
        self, root: Path, *, revision: str, version: str
    ) -> tuple[Path, dict[str, object]]:
        rev_dir = root / "_build" / "qualified-release" / revision
        rev_dir.mkdir(parents=True, exist_ok=True)
        files = []
        for role, filename, payload in (
            ("wheel", f"literate_ai-{version}-py3-none-any.whl", b"wheel-bytes-ok"),
            ("codex-plugin", f"codex-{version}.tar.gz", b"codex-bytes-ok"),
            ("claude-plugin", f"claude-{version}.tar.gz", b"claude-bytes-ok"),
        ):
            artifact = rev_dir / filename
            artifact.write_bytes(payload)
            files.append(
                {
                    "role": role,
                    "path": artifact.relative_to(root).as_posix(),
                    "size": len(payload),
                    "identity": file_identity(artifact),
                }
            )
        manifest: dict[str, object] = {
            "schema": RELEASE_FILES_SCHEMA,
            "revision": revision,
            "version": version,
            "files": sorted(files, key=lambda item: item["role"]),
        }
        manifest["identity"] = canonical_identity(manifest).uri
        qrf._atomic_write_json(rev_dir / "manifest.json", manifest)
        qrf._atomic_write_json(
            rev_dir / ".host-stamp.json", qrf._host_stamp(revision, version)
        )
        return rev_dir, manifest

    def test_reuse_hit_skips_rebuild_and_writes_top_level_manifest(self) -> None:
        revision = "a" * 40
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, expected = self._seed_valid_cache(
                root, revision=revision, version=qrf.DISTRIBUTION_VERSION
            )

            def fake_run(argv, **kwargs):
                if argv[:2] == ["git", "rev-parse"]:
                    return subprocess.CompletedProcess(argv, 0, stdout=f"{revision}\n")
                if argv[:2] == ["git", "status"]:
                    return subprocess.CompletedProcess(argv, 0, stdout="")
                raise AssertionError(f"unexpected subprocess during cache hit: {argv}")

            with (
                patch.object(qrf.subprocess, "run", side_effect=fake_run),
                patch(
                    "literate_ai.project_releases._build_wheel",
                    side_effect=AssertionError("_build_wheel must not run on hit"),
                ),
            ):
                result = qrf.qualify_release_files(root, force=False)

            self.assertEqual(result, expected)
            top = root / "_build" / "qualified-release" / "manifest.json"
            self.assertTrue(top.is_file())
            self.assertEqual(json.loads(top.read_text(encoding="utf-8")), expected)

    def test_reuse_fails_closed_on_tampered_bytes_or_stamp_mismatch(self) -> None:
        revision = "b" * 40
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rev_dir, _ = self._seed_valid_cache(
                root, revision=revision, version=qrf.DISTRIBUTION_VERSION
            )
            # Valid before tampering
            self.assertIsNotNone(
                qrf._try_reuse_qualified_revision(
                    root,
                    revision=revision,
                    version=qrf.DISTRIBUTION_VERSION,
                    revision_dir=rev_dir,
                )
            )
            # Version mismatch -> miss
            self.assertIsNone(
                qrf._try_reuse_qualified_revision(
                    root,
                    revision=revision,
                    version="9.9.9",
                    revision_dir=rev_dir,
                )
            )
            # Host stamp mismatch -> miss
            stamp_path = rev_dir / ".host-stamp.json"
            bad_stamp = dict(qrf._host_stamp(revision, qrf.DISTRIBUTION_VERSION))
            bad_stamp["python"] = "3.0.0"
            qrf._atomic_write_json(stamp_path, bad_stamp)
            self.assertIsNone(
                qrf._try_reuse_qualified_revision(
                    root,
                    revision=revision,
                    version=qrf.DISTRIBUTION_VERSION,
                    revision_dir=rev_dir,
                )
            )
            # Restore stamp, tamper wheel byte -> miss
            qrf._atomic_write_json(
                stamp_path, qrf._host_stamp(revision, qrf.DISTRIBUTION_VERSION)
            )
            wheel = next(rev_dir.glob("*.whl"))
            wheel.write_bytes(b"tampered-wheel")
            self.assertIsNone(
                qrf._try_reuse_qualified_revision(
                    root,
                    revision=revision,
                    version=qrf.DISTRIBUTION_VERSION,
                    revision_dir=rev_dir,
                )
            )

    def test_reuses_release_check_wheel_without_duplicate_wheel_smoke(self) -> None:
        revision = "c" * 40
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            wheel_dir = root / "_build" / "release-wheels" / revision
            wheel_dir.mkdir(parents=True)
            manifest_path = wheel_dir / "manifest.json"
            manifest_path.write_text("{}", encoding="utf-8")
            staged_wheel = (
                wheel_dir / f"literate_ai-{qrf.DISTRIBUTION_VERSION}-py3-none-any.whl"
            )
            staged_wheel.write_bytes(b"qualified-release-wheel-bytes")
            staged_id = qrf.file_identity(staged_wheel)

            from contextlib import contextmanager

            @contextmanager
            def fake_staged(src: Path, manifest: Path):
                self.assertEqual(src, root)
                self.assertEqual(manifest, manifest_path)
                yield staged_wheel

            def fake_run(argv, **kwargs):
                if argv[:2] == ["git", "rev-parse"]:
                    return subprocess.CompletedProcess(argv, 0, stdout=f"{revision}\n")
                if argv[:2] == ["git", "status"]:
                    return subprocess.CompletedProcess(argv, 0, stdout="")
                raise AssertionError(
                    "duplicate wheel_smoke must not run when release-check wheel "
                    f"matches: {argv}"
                )

            def fake_plugins(*, repository: Path, output: Path):
                artifacts = []
                for role, name in (
                    ("claude-plugin", "claude.tar.gz"),
                    ("codex-plugin", "codex.tar.gz"),
                ):
                    p = output / name
                    p.write_bytes(role.encode("utf-8"))
                    artifacts.append(
                        {
                            "role": role,
                            "path": str(p),
                            "size": p.stat().st_size,
                            "identity": qrf.file_identity(p),
                        }
                    )
                return {"artifacts": artifacts}

            with (
                patch.object(qrf.subprocess, "run", side_effect=fake_run),
                patch(
                    "literate_ai.adapters.qualified_wheel_installation.staged_qualified_wheel",
                    side_effect=fake_staged,
                ),
                patch.object(qrf, "build_release_plugins", side_effect=fake_plugins),
                patch(
                    "literate_ai.project_releases._build_wheel",
                    side_effect=AssertionError(
                        "_build_wheel must not run on release-wheel reuse"
                    ),
                ),
            ):
                result = qrf.qualify_release_files(root, force=False)

            wheel_entry = next(f for f in result["files"] if f["role"] == "wheel")
            self.assertEqual(wheel_entry["identity"], staged_id)
            self.assertEqual(result["revision"], revision)
            self.assertEqual(result["version"], qrf.DISTRIBUTION_VERSION)


if __name__ == "__main__":
    unittest.main()
