"""Fast unit tests for the shared qualified-wheel fixture helper."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.support.qualified_wheel_fixture import (
    acquire_qualified_wheel,
    compute_package_input_key,
)


def _create_mini_repo(root: Path, *, source_body: str = "x = 1\n") -> None:
    (root / "src" / "literate_ai").mkdir(parents=True, exist_ok=True)
    (root / "schemas").mkdir(parents=True, exist_ok=True)
    (root / "tools" / "build_backend").mkdir(parents=True, exist_ok=True)
    (root / "pyproject.toml").write_text("[project]\nname='literate-ai'\n", "utf-8")
    (root / "src" / "literate_ai" / "__init__.py").write_text(source_body, "utf-8")
    (root / "schemas" / "s.json").write_text("{}\n", "utf-8")
    (root / "tools" / "build_backend" / "backend.py").write_text("y = 2\n", "utf-8")


class QualifiedWheelFixtureTests(unittest.TestCase):
    def test_session_cache_cold_miss_then_warm_hit_with_isolated_copies(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            repo = root / "repo"
            cache_dir = root / "cache"
            _create_mini_repo(repo)
            calls = 0

            def fake_build(
                _repo: Path,
                wheel_dir: Path,
                *,
                revision: str,
                repository_url: str,
            ) -> Path:
                nonlocal calls
                calls += 1
                wheel = wheel_dir / "literate_ai-1.6.1-py3-none-any.whl"
                wheel.write_bytes(f"wheel-{revision}-{repository_url}".encode())
                return wheel

            env = {
                "LITAI_TEST_WHEEL_CACHE_DIR": str(cache_dir),
                "LITAI_TEST_WHEEL_CACHE": "1",
                "QUALIFIED_WHEEL_MANIFEST": "",
            }
            with patch.dict(os.environ, env):
                work1 = root / "w1"
                with acquire_qualified_wheel(
                    repo, work_dir=work1, build_wheel=fake_build
                ) as first:
                    self.assertFalse(first.cache_hit)
                    self.assertEqual(first.source, "session-cache")
                    self.assertEqual(calls, 1)
                    self.assertEqual(first.wheel_path.parent, work1)
                    first_bytes = first.wheel_path.read_bytes()
                    # Mutating per-test copy must not affect cached copy.
                    first.wheel_path.write_bytes(b"mutated-in-test")

                work2 = root / "w2"
                with acquire_qualified_wheel(
                    repo, work_dir=work2, build_wheel=fake_build
                ) as second:
                    self.assertTrue(second.cache_hit)
                    self.assertEqual(second.source, "session-cache")
                    self.assertEqual(calls, 1)
                    self.assertEqual(second.wheel_path.parent, work2)
                    self.assertEqual(second.wheel_path.read_bytes(), first_bytes)

    def test_corrupted_cached_wheel_fails_closed_and_rebuilds(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            repo = root / "repo"
            cache_dir = root / "cache"
            _create_mini_repo(repo)
            calls = 0

            def fake_build(_repo: Path, wheel_dir: Path, **_kwargs: str) -> Path:
                nonlocal calls
                calls += 1
                wheel = wheel_dir / "literate_ai-1.6.1-py3-none-any.whl"
                wheel.write_bytes(f"clean-wheel-{calls}".encode())
                return wheel

            env = {
                "LITAI_TEST_WHEEL_CACHE_DIR": str(cache_dir),
                "LITAI_TEST_WHEEL_CACHE": "1",
                "QUALIFIED_WHEEL_MANIFEST": "",
            }
            with patch.dict(os.environ, env):
                with acquire_qualified_wheel(repo, build_wheel=fake_build) as first:
                    self.assertFalse(first.cache_hit)
                    self.assertEqual(calls, 1)

                # Corrupt cached wheel payload in place.
                cached_wheels = list(cache_dir.rglob("literate_ai-*.whl"))
                self.assertEqual(len(cached_wheels), 1)
                cached_wheels[0].write_bytes(b"CORRUPTED")

                with acquire_qualified_wheel(repo, build_wheel=fake_build) as second:
                    self.assertFalse(second.cache_hit)
                    self.assertEqual(calls, 2)
                    self.assertEqual(second.wheel_path.read_bytes(), b"clean-wheel-2")

    def test_source_edit_invalidates_package_input_key(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            repo = root / "repo"
            _create_mini_repo(repo, source_body="x = 1\n")
            key1 = compute_package_input_key(
                repo, revision="0" * 40, repository_url="https://example.invalid/repo"
            )
            (repo / "src" / "literate_ai" / "__init__.py").write_text(
                "x = 2\n", encoding="utf-8"
            )
            key2 = compute_package_input_key(
                repo, revision="0" * 40, repository_url="https://example.invalid/repo"
            )
            self.assertNotEqual(key1, key2)

    def test_env_disable_bypasses_session_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            repo = root / "repo"
            cache_dir = root / "cache"
            _create_mini_repo(repo)
            calls = 0

            def fake_build(_repo: Path, wheel_dir: Path, **_kwargs: str) -> Path:
                nonlocal calls
                calls += 1
                wheel = wheel_dir / "literate_ai-1.6.1-py3-none-any.whl"
                wheel.write_bytes(b"direct-wheel")
                return wheel

            env = {
                "LITAI_TEST_WHEEL_CACHE_DIR": str(cache_dir),
                "LITAI_TEST_WHEEL_CACHE": "0",
                "QUALIFIED_WHEEL_MANIFEST": "",
            }
            with patch.dict(os.environ, env):
                with acquire_qualified_wheel(repo, build_wheel=fake_build) as first:
                    self.assertEqual(first.source, "direct-build")
                    self.assertFalse(first.cache_hit)
                with acquire_qualified_wheel(repo, build_wheel=fake_build) as second:
                    self.assertEqual(second.source, "direct-build")
                    self.assertFalse(second.cache_hit)
                self.assertEqual(calls, 2)
                self.assertFalse(cache_dir.exists())

    def test_qualified_wheel_manifest_is_consumed_and_fails_closed_on_error(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            repo = root / "repo"
            _create_mini_repo(repo)
            manifest = root / "manifest.json"
            manifest.write_text("{}", encoding="utf-8")
            fake_wheel = root / "literate_ai-1.6.1-py3-none-any.whl"
            fake_wheel.write_bytes(b"verified-manifest-wheel")

            from contextlib import contextmanager

            @contextmanager
            def ok_staged(_src: Path, _manifest: Path):
                yield fake_wheel

            calls = 0

            def must_not_build(*_args, **_kwargs):
                nonlocal calls
                calls += 1
                raise AssertionError("builder must not run when manifest is used")

            with (
                patch.dict(os.environ, {"QUALIFIED_WHEEL_MANIFEST": str(manifest)}),
                patch(
                    "tests.support.qualified_wheel_fixture.staged_qualified_wheel",
                    side_effect=ok_staged,
                ),
            ):
                with acquire_qualified_wheel(
                    repo, work_dir=root / "out", build_wheel=must_not_build
                ) as acquired:
                    self.assertEqual(acquired.source, "qualified-wheel-manifest")
                    self.assertTrue(acquired.cache_hit)
                    self.assertEqual(calls, 0)
                    self.assertEqual(
                        acquired.wheel_path.read_bytes(), b"verified-manifest-wheel"
                    )

            # Fail closed: invalid manifest must raise instead of falling back.
            with (
                patch.dict(os.environ, {"QUALIFIED_WHEEL_MANIFEST": str(manifest)}),
                patch(
                    "tests.support.qualified_wheel_fixture.staged_qualified_wheel",
                    side_effect=ValueError("tampered manifest"),
                ),
                self.assertRaisesRegex(ValueError, "tampered manifest"),
            ):
                with acquire_qualified_wheel(repo, build_wheel=must_not_build):
                    pass


if __name__ == "__main__":
    unittest.main()
