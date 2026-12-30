"""Shared qualified-wheel fixture helper for isolated wheel E2E test modules.

Eliminates redundant ``pip wheel`` builds across wheel-qualifying E2E modules
while preserving strict non-editable installation custody:

1. When ``QUALIFIED_WHEEL_MANIFEST`` (or an explicit ``manifest_path``) points
   to an existing release-file manifest, validate and stage the wheel through
   ``literate_ai.adapters.qualified_wheel_installation.staged_qualified_wheel``.
   Any digest, revision, version, or embedded origin mismatch fails closed.
2. Otherwise (standalone ``make python-check`` or direct ``unittest`` runs),
   reuse a content-addressed, cross-process-locked session wheel cache keyed on
   the full packaging input tree (``pyproject.toml``, ``src/``, ``schemas/``,
   ``tools/build_backend/``, metadata files, git ``HEAD`` revision, build
   repository URL, and Python ``major.minor``), copying verified wheel bytes
   into an isolated per-test scratch directory.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from literate_ai._cache_lock import exclusive_cache_lock
from literate_ai.adapters.qualified_wheel_installation import staged_qualified_wheel

REPO_ROOT = Path(__file__).resolve().parents[2]
CACHE_SCHEMA_VERSION = 1
DEFAULT_BUILD_REPOSITORY_URL = "https://github.com/jordanhubbard/literate-ai"
_TOP_LEVEL_PACKAGE_FILES = (
    "pyproject.toml",
    "LICENSE",
    "README.md",
    "MANIFEST.in",
    "setup.cfg",
)
_PACKAGE_DIRECTORIES = (
    ("src",),
    ("schemas",),
    ("tools", "build_backend"),
)
_IGNORED_NAMES = frozenset({"__pycache__", "_distribution_origin.json"})
_IGNORED_SUFFIXES = (".pyc", ".pyo")


@dataclass(frozen=True, slots=True)
class AcquiredWheel:
    """Verified, per-test isolated wheel ready for non-editable installation."""

    wheel_path: Path
    sha256: str
    source: str
    revision: str
    cache_hit: bool = False


def sanitized_wheel_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """Return a clean subprocess environment for isolated wheel builds/installs."""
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


def _git_head(repository: Path) -> str:
    completed = subprocess.run(
        ("git", "-C", str(repository), "rev-parse", "--verify", "HEAD^{commit}"),
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )
    revision = completed.stdout.strip()
    if completed.returncode == 0 and len(revision) == 40:
        return revision
    return "0" * 40


def _sha256_file(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            hasher.update(chunk)
    return hasher.hexdigest()


def _wheel_cache_root(repository: Path) -> Path | None:
    flag = os.environ.get("LITAI_TEST_WHEEL_CACHE", "").strip().lower()
    if flag in {"0", "off", "false", "no"}:
        return None
    override = os.environ.get("LITAI_TEST_WHEEL_CACHE_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    obj_dir = os.environ.get("OBJ_DIR", "").strip()
    if obj_dir:
        return (
            Path(obj_dir).expanduser().resolve() / "cache" / "qualified-wheel-fixture"
        )
    repo_build = repository / "_build"
    if repo_build.is_dir():
        return repo_build / "cache" / "qualified-wheel-fixture"
    uid = getattr(os, "getuid", lambda: 0)()
    return Path(tempfile.gettempdir()).resolve() / f"litai-wheel-fixture-cache-{uid}"


def stage_package_source(repository: Path, destination: Path) -> None:
    """Copy exact packaging inputs into a clean staging directory."""
    destination.mkdir(parents=True, exist_ok=True)
    for filename in _TOP_LEVEL_PACKAGE_FILES:
        source = repository / filename
        if source.is_file():
            shutil.copy2(source, destination / filename)
    ignore = shutil.ignore_patterns(
        "__pycache__", "*.pyc", "*.pyo", "_distribution_origin.json"
    )
    for parts in _PACKAGE_DIRECTORIES:
        src_dir = repository.joinpath(*parts)
        dst_dir = destination.joinpath(*parts)
        shutil.copytree(src_dir, dst_dir, ignore=ignore)


def compute_package_input_key(
    repository: Path,
    *,
    revision: str,
    repository_url: str,
) -> str:
    """Content-address the wheel cache on all packaging inputs + build origin."""
    hasher = hashlib.sha256()
    hasher.update(
        json.dumps(
            {
                "schema_version": CACHE_SCHEMA_VERSION,
                "revision": revision,
                "repository_url": repository_url,
                "python": f"{sys.version_info.major}.{sys.version_info.minor}",
            },
            sort_keys=True,
        ).encode("utf-8")
    )
    hasher.update(b"\0")

    for filename in _TOP_LEVEL_PACKAGE_FILES:
        path = repository / filename
        if path.is_file():
            hasher.update(filename.encode("utf-8"))
            hasher.update(b"\0")
            hasher.update(path.read_bytes())
            hasher.update(b"\0")

    for parts in _PACKAGE_DIRECTORIES:
        root_dir = repository.joinpath(*parts)
        if not root_dir.is_dir():
            continue
        files: list[Path] = []
        for dirpath, dirnames, filenames in os.walk(root_dir):
            dirnames[:] = sorted(
                name for name in dirnames if name not in _IGNORED_NAMES
            )
            for name in sorted(filenames):
                if name in _IGNORED_NAMES or name.endswith(_IGNORED_SUFFIXES):
                    continue
                files.append(Path(dirpath) / name)
        files.sort(key=lambda item: item.relative_to(repository).as_posix())
        for path in files:
            rel = path.relative_to(repository).as_posix()
            hasher.update(rel.encode("utf-8"))
            hasher.update(b"\0")
            hasher.update(path.read_bytes())
            hasher.update(b"\0")

    return hasher.hexdigest()


def _default_build_wheel(
    repository: Path,
    wheel_dir: Path,
    *,
    revision: str,
    repository_url: str,
) -> Path:
    with tempfile.TemporaryDirectory(prefix="litai-wheel-stage-") as stage_tmp:
        stage_root = Path(stage_tmp).resolve()
        source_dir = stage_root / "source"
        stage_package_source(repository, source_dir)
        build_env = sanitized_wheel_env(
            {
                "LITAI_BUILD_REPOSITORY_URL": repository_url,
                "LITAI_BUILD_GIT_REVISION": revision,
            }
        )
        completed = subprocess.run(
            (
                sys.executable,
                "-m",
                "pip",
                "--disable-pip-version-check",
                "wheel",
                "--no-deps",
                "--wheel-dir",
                str(wheel_dir),
                str(source_dir),
            ),
            cwd=stage_root,
            env=build_env,
            capture_output=True,
            text=True,
            timeout=600,
            check=False,
        )
        if completed.returncode != 0:
            raise AssertionError(
                f"wheel build failed ({completed.returncode}):\n"
                f"STDOUT:\n{completed.stdout}\nSTDERR:\n{completed.stderr}"
            )
        wheels = sorted(wheel_dir.glob("literate_ai-*.whl"))
        if len(wheels) != 1:
            raise AssertionError(f"expected 1 built wheel, found {wheels}")
        return wheels[0]


def _read_verified_cache_entry(
    entry_dir: Path, expected_key: str
) -> tuple[Path, str] | None:
    meta_path = entry_dir / "manifest.json"
    if not meta_path.is_file():
        return None
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(meta, dict):
        return None
    if meta.get("schema_version") != CACHE_SCHEMA_VERSION:
        return None
    if meta.get("cache_key") != expected_key:
        return None
    wheel_name = meta.get("wheel_name")
    expected_sha = meta.get("wheel_sha256")
    expected_size = meta.get("wheel_size")
    if (
        not isinstance(wheel_name, str)
        or not wheel_name.endswith(".whl")
        or "/" in wheel_name
        or "\\" in wheel_name
        or not isinstance(expected_sha, str)
        or not isinstance(expected_size, int)
    ):
        return None
    wheel_path = entry_dir / wheel_name
    if not wheel_path.is_file():
        return None
    try:
        if wheel_path.stat().st_size != expected_size:
            return None
        actual_sha = _sha256_file(wheel_path)
    except OSError:
        return None
    if actual_sha != expected_sha:
        return None
    return wheel_path, actual_sha


def _atomic_publish_wheel(
    entry_dir: Path,
    *,
    cache_key: str,
    built_wheel: Path,
    wheel_sha256: str,
    revision: str,
) -> Path:
    entry_dir.parent.mkdir(parents=True, exist_ok=True)
    stage_dir = entry_dir.parent / f".stage-{entry_dir.name}-{uuid.uuid4().hex}"
    stage_dir.mkdir(parents=True, exist_ok=True)
    try:
        staged_wheel = stage_dir / built_wheel.name
        shutil.copyfile(built_wheel, staged_wheel)
        meta = {
            "schema_version": CACHE_SCHEMA_VERSION,
            "cache_key": cache_key,
            "revision": revision,
            "wheel_name": built_wheel.name,
            "wheel_sha256": wheel_sha256,
            "wheel_size": staged_wheel.stat().st_size,
        }
        (stage_dir / "manifest.json").write_text(
            json.dumps(meta, sort_keys=True), encoding="utf-8"
        )
        if entry_dir.exists():
            shutil.rmtree(entry_dir, ignore_errors=True)
        os.replace(stage_dir, entry_dir)
    except Exception:
        shutil.rmtree(stage_dir, ignore_errors=True)
        raise
    return entry_dir / built_wheel.name


def _copy_isolated(source_wheel: Path, target_dir: Path) -> Path:
    target_dir.mkdir(parents=True, exist_ok=True)
    isolated = target_dir / source_wheel.name
    shutil.copyfile(source_wheel, isolated)
    return isolated


@contextmanager
def acquire_qualified_wheel(
    repository: Path = REPO_ROOT,
    *,
    manifest_path: Path | None = None,
    work_dir: Path | None = None,
    repository_url: str | None = None,
    build_wheel: Callable[..., Path] | None = None,
) -> Iterator[AcquiredWheel]:
    """Yield an isolated, custody-verified Literate AI wheel for E2E testing.

    Honors ``QUALIFIED_WHEEL_MANIFEST`` (fail-closed via ``staged_qualified_wheel``)
    when present on disk; otherwise uses a content-addressed session wheel cache
    with automatic corruption recovery and isolated per-test copies.
    """
    repository = repository.resolve()
    resolved_manifest = manifest_path
    if resolved_manifest is None:
        raw_env = os.environ.get("QUALIFIED_WHEEL_MANIFEST", "").strip()
        if raw_env:
            candidate = Path(raw_env)
            if not candidate.is_absolute():
                candidate = (repository / candidate).resolve()
            resolved_manifest = candidate

    revision = _git_head(repository)

    # Priority 1: explicit QUALIFIED_WHEEL_MANIFEST present on disk -> fail-closed.
    if resolved_manifest is not None and (
        resolved_manifest.exists() or resolved_manifest.is_symlink()
    ):
        with staged_qualified_wheel(repository, resolved_manifest) as staged:
            wheel_sha = _sha256_file(staged)
            if work_dir is not None:
                isolated = _copy_isolated(staged, work_dir)
                yield AcquiredWheel(
                    wheel_path=isolated,
                    sha256=wheel_sha,
                    source="qualified-wheel-manifest",
                    revision=revision,
                    cache_hit=True,
                )
            else:
                yield AcquiredWheel(
                    wheel_path=staged,
                    sha256=wheel_sha,
                    source="qualified-wheel-manifest",
                    revision=revision,
                    cache_hit=True,
                )
        return

    # Priority 2: content-addressed cross-process session wheel cache.
    build_url = (
        repository_url
        or os.environ.get("LITAI_BUILD_REPOSITORY_URL")
        or DEFAULT_BUILD_REPOSITORY_URL
    )
    builder = build_wheel or _default_build_wheel
    cache_root = _wheel_cache_root(repository)

    with tempfile.TemporaryDirectory(prefix="litai-wheel-scratch-") as scratch_tmp:
        target_dir = work_dir if work_dir is not None else Path(scratch_tmp).resolve()
        if cache_root is None:
            raw_dir = Path(scratch_tmp).resolve() / "built"
            raw_dir.mkdir(parents=True, exist_ok=True)
            built = builder(
                repository,
                raw_dir,
                revision=revision,
                repository_url=build_url,
            )
            wheel_sha = _sha256_file(built)
            isolated = _copy_isolated(built, target_dir)
            yield AcquiredWheel(
                wheel_path=isolated,
                sha256=wheel_sha,
                source="direct-build",
                revision=revision,
                cache_hit=False,
            )
            return

        cache_key = compute_package_input_key(
            repository,
            revision=revision,
            repository_url=build_url,
        )
        entry_dir = cache_root / cache_key[:2] / cache_key
        lock_path = cache_root / f"{cache_key[:16]}.lock"

        verified = _read_verified_cache_entry(entry_dir, cache_key)
        if verified is not None:
            cached_wheel, wheel_sha = verified
            isolated = _copy_isolated(cached_wheel, target_dir)
            yield AcquiredWheel(
                wheel_path=isolated,
                sha256=wheel_sha,
                source="session-cache",
                revision=revision,
                cache_hit=True,
            )
            return

        cache_root.mkdir(parents=True, exist_ok=True)
        with exclusive_cache_lock(lock_path):
            verified = _read_verified_cache_entry(entry_dir, cache_key)
            if verified is not None:
                cached_wheel, wheel_sha = verified
                isolated = _copy_isolated(cached_wheel, target_dir)
                yield AcquiredWheel(
                    wheel_path=isolated,
                    sha256=wheel_sha,
                    source="session-cache",
                    revision=revision,
                    cache_hit=True,
                )
                return

            if entry_dir.exists():
                shutil.rmtree(entry_dir, ignore_errors=True)

            raw_dir = Path(scratch_tmp).resolve() / "built"
            raw_dir.mkdir(parents=True, exist_ok=True)
            built = builder(
                repository,
                raw_dir,
                revision=revision,
                repository_url=build_url,
            )
            wheel_sha = _sha256_file(built)
            published = _atomic_publish_wheel(
                entry_dir,
                cache_key=cache_key,
                built_wheel=built,
                wheel_sha256=wheel_sha,
                revision=revision,
            )
            isolated = _copy_isolated(published, target_dir)

        yield AcquiredWheel(
            wheel_path=isolated,
            sha256=wheel_sha,
            source="session-cache",
            revision=revision,
            cache_hit=False,
        )
