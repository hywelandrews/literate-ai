"""Content-addressed cross-process cache for the authored diamond Rust fixture.

Both ``test_authored_diamond_qualification_e2e.py`` and
``test_authored_diamond_retained_admit_e2e.py`` require the exact same
2-run, 3-crate (`beta`, `alpha`, `gamma`) qualified diamond archive before
exercising independent replay, materialization, admission, and negative-control
journeys.  Caching the immutable archive and ``AuthoredQualificationReference``
keyed on the exact ``plan_identity``, component sources, and relevant
``literate_ai`` qualification runtime modules eliminates duplicate 3-crate
Cargo builds across parallel test workers while preserving fail-closed
custody verification and per-test scratch isolation.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import sys
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

import literate_ai
from literate_ai._cache_lock import exclusive_cache_lock
from literate_ai.contracts.authored_qualification_reference import (
    AuthoredQualificationReference,
)
from literate_ai.contracts.identity import canonical_json_bytes

CACHE_SCHEMA = "literate-ai/test-authored-diamond-fixture-cache@1"
CACHE_DISABLE_ENV = "LITAI_AUTHORED_DIAMOND_CACHE"
CACHE_DIR_ENV = "LITAI_AUTHORED_DIAMOND_CACHE_DIR"

_REPO_ROOT = Path(__file__).resolve().parents[2]
_RUNTIME_RELATIVE_GLOBS: tuple[str, ...] = (
    "adapters/authored_qualification_*.py",
    "adapters/qualification*.py",
    "adapters/directory_artifacts.py",
    "adapters/standard_project.py",
    "adapters/lifecycle/native_cargo_shared.py",
    "contracts/authored_qualification_*.py",
    "contracts/authored_retained_cargo.py",
    "contracts/retained_libraries.py",
)


@dataclass(frozen=True, slots=True)
class CachedDiamondResult:
    reference: AuthoredQualificationReference
    archive_bytes: bytes
    cache_hit: bool
    cache_key: str


def _cache_disabled(env: Mapping[str, str] | None = None) -> bool:
    source = os.environ if env is None else env
    raw = source.get(CACHE_DISABLE_ENV, "").strip().lower()
    return raw in {"0", "false", "off", "no"}


def authored_diamond_cache_root(env: Mapping[str, str] | None = None) -> Path | None:
    """Return the resolved cache directory, or ``None`` when caching is disabled."""
    if _cache_disabled(env):
        return None
    source = os.environ if env is None else env
    explicit = source.get(CACHE_DIR_ENV, "").strip()
    if explicit:
        return Path(explicit).expanduser().resolve()
    obj_dir = source.get("OBJ_DIR", "").strip()
    if obj_dir:
        return (
            Path(obj_dir).expanduser().resolve() / "cache" / "authored-diamond-fixture"
        )
    if (_REPO_ROOT / "pyproject.toml").is_file():
        return (_REPO_ROOT / "_build" / "cache" / "authored-diamond-fixture").resolve()
    user_tag = str(os.getuid()) if hasattr(os, "getuid") else "user"
    return (
        Path(tempfile.gettempdir()).resolve()
        / f"litai-authored-diamond-cache-{user_tag}"
    )


def _runtime_closure_digest() -> str:
    pkg_root = Path(literate_ai.__file__).resolve().parent
    hasher = hashlib.sha256()
    seen: set[Path] = set()
    for pattern in _RUNTIME_RELATIVE_GLOBS:
        for path in sorted(pkg_root.glob(pattern)):
            if path in seen or not path.is_file():
                continue
            seen.add(path)
            rel = path.relative_to(pkg_root).as_posix()
            hasher.update(rel.encode("utf-8"))
            hasher.update(b"\0")
            hasher.update(path.read_bytes())
            hasher.update(b"\0")
    return "sha256:" + hasher.hexdigest()


def authored_diamond_cache_key(
    *,
    plan_identity: str,
    component_files: Mapping[str, Mapping[str, str]],
    tool_path: str = "",
    runtime_digest: str | None = None,
) -> str:
    """Return the SHA-256 hex key binding plan, fixture inputs, and runtime."""
    payload = {
        "schema": CACHE_SCHEMA,
        "plan_identity": plan_identity,
        "component_files_sha256": (
            "sha256:"
            + hashlib.sha256(canonical_json_bytes(component_files)).hexdigest()
        ),
        "tool_path": tool_path,
        "runtime_closure_sha256": runtime_digest or _runtime_closure_digest(),
        "python_version": list(sys.version_info[:3]),
        "platform": sys.platform,
        "machine": platform.machine(),
    }
    return hashlib.sha256(canonical_json_bytes(payload)).hexdigest()


def stable_model_free_path(
    host_path: str,
    *,
    fallback_base: Path,
    projector: Callable[[str, Path], str],
    cache_root: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> str:
    """Project a deterministic model-free PATH shared across worker processes.

    ``StandardToolchainClosure`` hashes observed tool executable paths (such as
    ``python3``) into ``language_runtime_identity``.  When ``_model_free_path``
    materializes a filtered ``binN`` directory inside a per-test random temp
    dir, two test runs produce distinct ``language_runtime_identity`` digests
    and cannot reuse the same qualified archive.  Hosting the filtered ``binN``
    directory under the content-addressed cache root keeps the projected tool
    paths identical across tests and parallel workers while still excluding
    every coding CLI.
    """
    resolved_root = (
        cache_root.resolve()
        if cache_root is not None
        else authored_diamond_cache_root(env)
    )
    if resolved_root is None:
        return projector(host_path, fallback_base)

    path_key = hashlib.sha256(
        canonical_json_bytes(
            {
                "host_path": host_path,
                "platform": sys.platform,
                "machine": platform.machine(),
            }
        )
    ).hexdigest()[:16]
    paths_root = resolved_root / "model-free-path"
    paths_root.mkdir(parents=True, exist_ok=True)
    target_base = paths_root / path_key
    ready_file = target_base / ".projected-path"
    lock_path = paths_root / f"{path_key}.lock"

    if ready_file.is_file():
        cached_path = ready_file.read_text(encoding="utf-8").strip()
        if cached_path:
            return cached_path

    with exclusive_cache_lock(lock_path, timeout_seconds=120.0):
        if ready_file.is_file():
            cached_path = ready_file.read_text(encoding="utf-8").strip()
            if cached_path:
                return cached_path
        if target_base.exists():
            import shutil

            shutil.rmtree(target_base)
        target_base.mkdir(parents=True, exist_ok=True)
        projected = projector(host_path, target_base)
        _atomic_write_bytes(ready_file, (projected + "\n").encode("utf-8"))
        return projected


def _try_load_verified(
    meta_path: Path,
    archive_path: Path,
    *,
    expected_plan_identity: str,
    expected_cache_key: str,
) -> tuple[AuthoredQualificationReference, bytes] | None:
    if not (meta_path.is_file() and archive_path.is_file()):
        return None
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if (
            not isinstance(meta, dict)
            or meta.get("schema") != CACHE_SCHEMA
            or meta.get("cache_key") != expected_cache_key
            or meta.get("plan_identity") != expected_plan_identity
        ):
            return None
        reference = AuthoredQualificationReference.from_dict(meta["reference"])
        if reference.plan_identity.uri != expected_plan_identity:
            return None
        archive_bytes = archive_path.read_bytes()
        if len(archive_bytes) != reference.archive.size:
            return None
        actual_digest = hashlib.sha256(archive_bytes).hexdigest()
        if actual_digest != reference.archive.digest:
            return None
        return reference, archive_bytes
    except Exception:
        return None


def _atomic_write_bytes(destination: Path, data: bytes) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{destination.name}.",
        suffix=".tmp",
        dir=destination.parent,
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, destination)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def get_or_build_authored_diamond_archive(
    *,
    plan_identity: str,
    component_files: Mapping[str, Mapping[str, str]],
    builder: Callable[[], tuple[AuthoredQualificationReference, bytes]],
    tool_path: str = "",
    cache_root: Path | None = None,
    env: Mapping[str, str] | None = None,
    runtime_digest: str | None = None,
    lock_timeout_seconds: float = 1800.0,
) -> CachedDiamondResult:
    """Return a verified cached diamond archive or build and publish it once."""
    cache_key = authored_diamond_cache_key(
        plan_identity=plan_identity,
        component_files=component_files,
        tool_path=tool_path,
        runtime_digest=runtime_digest,
    )
    resolved_root = (
        cache_root.resolve()
        if cache_root is not None
        else authored_diamond_cache_root(env)
    )
    if resolved_root is None:
        reference, archive_bytes = builder()
        return CachedDiamondResult(
            reference=reference,
            archive_bytes=archive_bytes,
            cache_hit=False,
            cache_key=cache_key,
        )

    entry_dir = resolved_root / cache_key[:2]
    entry_dir.mkdir(parents=True, exist_ok=True)
    meta_path = entry_dir / f"{cache_key}.json"
    archive_path = entry_dir / f"{cache_key}.zip"
    lock_path = entry_dir / f"{cache_key}.lock"

    # Fast unlocked read path for an already-published immutable cache entry.
    loaded = _try_load_verified(
        meta_path,
        archive_path,
        expected_plan_identity=plan_identity,
        expected_cache_key=cache_key,
    )
    if loaded is not None:
        reference, archive_bytes = loaded
        return CachedDiamondResult(
            reference=reference,
            archive_bytes=archive_bytes,
            cache_hit=True,
            cache_key=cache_key,
        )

    with exclusive_cache_lock(lock_path, timeout_seconds=lock_timeout_seconds):
        loaded = _try_load_verified(
            meta_path,
            archive_path,
            expected_plan_identity=plan_identity,
            expected_cache_key=cache_key,
        )
        if loaded is not None:
            reference, archive_bytes = loaded
            return CachedDiamondResult(
                reference=reference,
                archive_bytes=archive_bytes,
                cache_hit=True,
                cache_key=cache_key,
            )

        # Fail closed on partial/corrupt leftovers before rebuilding cleanly.
        meta_path.unlink(missing_ok=True)
        archive_path.unlink(missing_ok=True)

        reference, archive_bytes = builder()
        if reference.plan_identity.uri != plan_identity:
            raise ValueError(
                "Builder returned reference for mismatched plan_identity: "
                f"{reference.plan_identity.uri} != {plan_identity}"
            )
        if len(archive_bytes) != reference.archive.size or (
            hashlib.sha256(archive_bytes).hexdigest() != reference.archive.digest
        ):
            raise ValueError("Builder returned archive bytes failing digest check")

        # Publish archive blob first, then metadata manifest atomically.
        _atomic_write_bytes(archive_path, archive_bytes)
        meta_doc = {
            "schema": CACHE_SCHEMA,
            "cache_key": cache_key,
            "plan_identity": plan_identity,
            "reference": reference.to_dict(),
        }
        _atomic_write_bytes(meta_path, canonical_json_bytes(meta_doc))
        return CachedDiamondResult(
            reference=reference,
            archive_bytes=archive_bytes,
            cache_hit=False,
            cache_key=cache_key,
        )
