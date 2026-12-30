"""Build once, qualify, and retain wheel/plugin files for release publication."""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from literate_ai.contracts import canonical_identity
from literate_ai.release_files import (
    SCHEMA,
    file_identity,
    release_file_path,
    validate_release_files,
)
from literate_ai.version import DISTRIBUTION_VERSION
from scripts.build_plugin_bundle import build_release_plugins

REQUIRED_ROLES = ("wheel", "codex-plugin", "claude-plugin")
HOST_STAMP_SCHEMA = "literate-ai/qualified-release-host-stamp@1"


def _host_stamp(revision: str, version: str) -> dict[str, str]:
    return {
        "schema": HOST_STAMP_SCHEMA,
        "revision": revision,
        "version": version,
        "python": sys.version.split()[0],
        "platform": sys.platform,
        "machine": platform.machine(),
    }


def _replace_with_windows_retry(
    temporary: Path,
    destination: Path,
    *,
    platform_name: str | None = None,
) -> None:
    if (os.name if platform_name is None else platform_name) != "nt":
        temporary.replace(destination)
        return
    # On Windows, MoveFileExW transiently fails with ERROR_ACCESS_DENIED (5)
    # or ERROR_SHARING_VIOLATION (32) during overlapping atomic replaces.
    deadline = time.monotonic() + 2.0
    delay = 0.005
    while True:
        try:
            temporary.replace(destination)
            return
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(delay)
            delay = min(delay * 2, 0.05)


def _atomic_write_json(destination: Path, payload: dict[str, Any]) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{destination.name}.", dir=destination.parent
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(payload, stream, indent=2, sort_keys=True)
            stream.write("\n")
        _replace_with_windows_retry(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def _try_reuse_qualified_revision(
    root: Path,
    *,
    revision: str,
    version: str,
    revision_dir: Path,
) -> dict[str, Any] | None:
    """Reuse an already-qualified revision only when every byte and stamp matches.

    Fail-closed: any missing file, schema mismatch, host/Python mismatch, or
    SHA-256 byte discrepancy returns ``None`` so a fresh build and smoke run.
    """

    cached_manifest_path = revision_dir / "manifest.json"
    stamp_path = revision_dir / ".host-stamp.json"
    if not (cached_manifest_path.is_file() and stamp_path.is_file()):
        return None
    if cached_manifest_path.is_symlink() or stamp_path.is_symlink():
        return None
    try:
        stamp = json.loads(stamp_path.read_text(encoding="utf-8"))
        if stamp != _host_stamp(revision, version):
            return None
        cached = json.loads(cached_manifest_path.read_text(encoding="utf-8"))
        return validate_release_files(
            root,
            cached,
            revision=revision,
            version=version,
            required_roles=REQUIRED_ROLES,
            check_bytes=True,
        )
    except (OSError, UnicodeError, ValueError, json.JSONDecodeError):
        return None


def _try_reuse_release_wheel(
    root: Path,
    *,
    manifest: Path,
    output: Path,
) -> tuple[Path, str] | None:
    """Reuse an already-smoke-tested wheel from ``make release-check`` fail-closed.

    ``make release-check`` runs full ``scripts/wheel_smoke.py`` and exports its
    verified wheel to ``_build/release-wheels/<HEAD>/manifest.json``. Reusing
    those exact verified bytes avoids building and full-smoke-testing the same
    immutable wheel twice during ``litai release check``.
    """

    root = root.resolve()
    if not manifest.is_file() or manifest.is_symlink():
        return None
    from literate_ai.adapters.qualified_wheel_installation import (
        staged_qualified_wheel,
    )

    try:
        with staged_qualified_wheel(root, manifest) as staged:
            staged_identity = file_identity(staged)
            output.mkdir(parents=True, exist_ok=True)
            wheel = release_file_path(
                root, (output.resolve() / staged.name).relative_to(root).as_posix()
            )
            shutil.copy2(staged, wheel)
            if file_identity(wheel) != staged_identity:
                raise RuntimeError("qualified release wheel changed during copy")
            return wheel, staged_identity
    except (OSError, ValueError, RuntimeError):
        return None


def qualify_release_files(
    root: Path,
    *,
    force: bool = False,
    wheel_manifest: Path | None = None,
) -> dict[str, Any]:
    root = root.resolve()
    revision = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if subprocess.run(
        ["git", "status", "--porcelain=v1", "--untracked-files=all"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout:
        raise RuntimeError("artifact qualification requires a clean prepared revision")

    output = release_file_path(root, f"_build/qualified-release/{revision}")
    destination = release_file_path(root, "_build/qualified-release/manifest.json")

    if not force:
        reused = _try_reuse_qualified_revision(
            root,
            revision=revision,
            version=DISTRIBUTION_VERSION,
            revision_dir=output,
        )
        if reused is not None:
            _atomic_write_json(destination, reused)
            return reused

    reused_wheel = (
        None
        if force
        else _try_reuse_release_wheel(
            root,
            manifest=wheel_manifest
            or root / "_build" / "release-wheels" / revision / "manifest.json",
            output=output,
        )
    )
    if reused_wheel is not None:
        wheel, wheel_identity = reused_wheel
    else:
        output.mkdir(parents=True, exist_ok=True)
        from literate_ai.project_releases import _build_wheel

        built = _build_wheel(root)
        if built is None:
            raise RuntimeError("framework release requires a wheel")
        wheel = release_file_path(
            root, (output / built.name).relative_to(root).as_posix()
        )
        shutil.copy2(built, wheel)
        wheel_identity = file_identity(wheel)
        subprocess.run(
            [
                sys.executable,
                str(root / "scripts/wheel_smoke.py"),
                "--wheel",
                str(wheel),
            ],
            cwd=root,
            check=True,
        )
        if file_identity(wheel) != wheel_identity:
            raise RuntimeError("wheel changed during qualification")
    plugins = build_release_plugins(repository=root, output=output)
    files = [
        {
            "role": "wheel",
            "path": str(wheel),
            "size": wheel.stat().st_size,
            "identity": wheel_identity,
        },
        *plugins["artifacts"],
    ]
    for item in files:
        item["path"] = Path(item["path"]).relative_to(root).as_posix()
    value: dict[str, Any] = {
        "schema": SCHEMA,
        "revision": revision,
        "version": DISTRIBUTION_VERSION,
        "files": sorted(files, key=lambda item: item["role"]),
    }
    value["identity"] = canonical_identity(value).uri
    validate_release_files(
        root,
        value,
        revision=revision,
        version=DISTRIBUTION_VERSION,
        required_roles=REQUIRED_ROLES,
    )
    _atomic_write_json(output / "manifest.json", value)
    _atomic_write_json(
        output / ".host-stamp.json", _host_stamp(revision, DISTRIBUTION_VERSION)
    )
    _atomic_write_json(destination, value)
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build, qualify, and retain wheel and plugin release artifacts."
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="ignore any cached content-addressed qualification for HEAD and rebuild",
    )
    parser.add_argument("--qualified-wheel-manifest", type=Path)
    args = parser.parse_args(argv)
    force = bool(args.force) or os.environ.get("LITAI_FORCE_RELEASE_ARTIFACTS") == "1"
    root = Path(__file__).resolve().parents[1]
    value = qualify_release_files(
        root, force=force, wheel_manifest=args.qualified_wheel_manifest
    )
    print(json.dumps(value, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
