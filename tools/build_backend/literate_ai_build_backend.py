"""Setuptools backend that embeds the exact Git origin in built distributions."""

from __future__ import annotations

import base64
import errno
import hashlib
import io
import json
import os
import re
import runpy
import shutil
import subprocess
import tarfile
import time
import zipfile
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

_ROOT = Path(__file__).resolve().parents[2]
_ORIGIN = _ROOT / "src" / "literate_ai" / "_distribution_origin.json"
_ORIGIN_WHEEL_MEMBER = "literate_ai/_distribution_origin.json"
_BUILD_LOCK = _ROOT / "_build" / "setuptools" / ".wheel-build.lock"
_REVISION = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
# The isolated PEP 517 environment has only build dependencies. Load the shared,
# stdlib-only URL authority without importing the framework's runtime package.
_canonical_repository_origin = runpy.run_path(
    str(_ROOT / "src" / "literate_ai" / "repository_urls.py")
)["canonical_repository_origin"]


def _backend():
    from setuptools import build_meta

    return build_meta


def _reset_setuptools_wheel_staging() -> None:
    """Remove prior build_py output so deleted package data cannot enter a wheel."""

    staging = _ROOT / "_build" / "setuptools" / "lib"
    if staging.is_symlink():
        raise RuntimeError("setuptools wheel staging directory is a symbolic link")
    if not staging.exists():
        return
    if not staging.is_dir():
        raise RuntimeError("setuptools wheel staging path is not a directory")
    shutil.rmtree(staging)


def _git(*arguments: str) -> str | None:
    try:
        completed = subprocess.run(
            ("git", "-C", str(_ROOT), *arguments),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="strict",
            check=False,
            timeout=10,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return None
    value = completed.stdout.strip()
    return value if completed.returncode == 0 and value else None


def distribution_origin_bytes(environment: Mapping[str, str]) -> bytes:
    """Resolve and validate exact build provenance without a canonical fallback."""

    repository_url = environment.get("LITAI_BUILD_REPOSITORY_URL")
    revision = environment.get("LITAI_BUILD_GIT_REVISION")
    if (repository_url is None) != (revision is None):
        raise RuntimeError(
            "LITAI_BUILD_REPOSITORY_URL and LITAI_BUILD_GIT_REVISION must be "
            "set together"
        )
    if repository_url is None:
        if _git("status", "--porcelain=v1", "--untracked-files=all"):
            raise RuntimeError(
                "distribution build from Git requires a clean exact checkout"
            )
        repository_url = _git("remote", "get-url", "origin")
        revision = _git("rev-parse", "--verify", "HEAD^{commit}")
    if not repository_url or not revision:
        raise RuntimeError(
            "distribution build requires an exact Git origin and revision; build from "
            "a checkout or set both LITAI_BUILD_* provenance variables"
        )
    revision = revision.casefold()
    parsed = urlsplit(repository_url)
    if (
        any(ord(character) < 32 for character in repository_url)
        or parsed.password is not None
        or (
            parsed.scheme in {"http", "https"}
            and (parsed.username is not None or parsed.query or parsed.fragment)
        )
        or _REVISION.fullmatch(revision) is None
    ):
        raise RuntimeError("distribution build origin is unsafe or not an exact commit")
    return (
        json.dumps(
            {
                "schema": "literate-ai/distribution-origin@1",
                "repository_url": _canonical_repository_origin(repository_url),
                "git_revision": revision,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
        + b"\n"
    )


def _validate_existing_origin(content: bytes) -> None:
    try:
        document = json.loads(content)
    except (UnicodeError, ValueError) as exc:
        raise RuntimeError("embedded distribution origin is invalid") from exc
    expected = {"schema", "repository_url", "git_revision"}
    if not isinstance(document, dict) or set(document) != expected:
        raise RuntimeError("embedded distribution origin is invalid")
    if document.get("schema") != "literate-ai/distribution-origin@1":
        raise RuntimeError("embedded distribution origin has another schema")
    distribution_origin_bytes(
        {
            "LITAI_BUILD_REPOSITORY_URL": str(document.get("repository_url", "")),
            "LITAI_BUILD_GIT_REVISION": str(document.get("git_revision", "")),
        }
    )


def _resolve_origin_to_inject() -> bytes | None:
    """Resolve provenance bytes to embed in the built archive without mutating src/.

    Returns ``None`` when building from an unpacked sdist that already carries a
    validated ``src/literate_ai/_distribution_origin.json``; fails closed if a
    stale generated origin file exists inside a Git checkout.
    """

    if _ORIGIN.exists():
        if (_ROOT / ".git").exists():
            raise RuntimeError(
                "source checkout contains a stale generated distribution-origin "
                "resource"
            )
        content = _ORIGIN.read_bytes()
        _validate_existing_origin(content)
        return None
    return distribution_origin_bytes(os.environ)


@contextmanager
def _setuptools_build_lock(timeout_seconds: float = 300.0) -> Iterator[None]:
    """Serialize shared ``_build/setuptools`` staging without writing to repo root."""

    _BUILD_LOCK.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        import msvcrt

        deadline = time.monotonic() + timeout_seconds
        with _BUILD_LOCK.open("a+b") as handle:
            handle.seek(0)
            while True:
                try:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise RuntimeError(
                            "timed out waiting for setuptools build lock"
                        ) from None
                    time.sleep(0.05)
            try:
                yield
            finally:
                handle.seek(0)
                try:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
        return

    import fcntl

    fallback_errnos = {
        code
        for name in ("ENOLCK", "EOPNOTSUPP", "ENOSYS", "ENOTSUP")
        if (code := getattr(errno, name, None)) is not None
    }
    with _BUILD_LOCK.open("a+b") as handle:
        fd = handle.fileno()
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            strategy = "flock"
        except OSError as exc:
            if exc.errno not in fallback_errnos:
                raise
            try:
                fcntl.lockf(fd, fcntl.LOCK_EX)
                strategy = "lockf"
            except OSError as lockf_exc:
                if lockf_exc.errno not in fallback_errnos:
                    raise
                strategy = "lease"
        if strategy != "lease":
            try:
                yield
            finally:
                try:
                    if strategy == "flock":
                        fcntl.flock(fd, fcntl.LOCK_UN)
                    else:
                        fcntl.lockf(fd, fcntl.LOCK_UN)
                except OSError:
                    pass
            return

    lease = _BUILD_LOCK.with_name(f"{_BUILD_LOCK.name}.lease")
    deadline = time.monotonic() + timeout_seconds
    while True:
        try:
            descriptor = os.open(lease, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(descriptor)
            break
        except FileExistsError:
            if time.monotonic() >= deadline:
                raise RuntimeError(
                    "timed out waiting for setuptools build lock"
                ) from None
            time.sleep(0.05)
    try:
        yield
    finally:
        lease.unlink(missing_ok=True)


def _record_entry(member_name: str, payload: bytes) -> str:
    digest = (
        base64.urlsafe_b64encode(hashlib.sha256(payload).digest())
        .rstrip(b"=")
        .decode("ascii")
    )
    return f"{member_name},sha256={digest},{len(payload)}"


def _inject_origin_into_wheel(wheel_path: Path, origin_bytes: bytes) -> None:
    """Embed ``literate_ai/_distribution_origin.json`` into a built wheel & RECORD."""

    temp_path = wheel_path.with_name(f".{wheel_path.name}.{os.getpid()}.tmp")
    try:
        with zipfile.ZipFile(wheel_path, "r") as zin:
            infos = zin.infolist()
            names = [info.filename for info in infos]
            if _ORIGIN_WHEEL_MEMBER in names:
                raise RuntimeError(
                    f"built wheel already contains {_ORIGIN_WHEEL_MEMBER}"
                )
            record_names = [
                name for name in names if name.endswith(".dist-info/RECORD")
            ]
            if len(record_names) != 1:
                raise RuntimeError(
                    f"expected exactly one .dist-info/RECORD in {wheel_path.name}"
                )
            record_name = record_names[0]
            try:
                ref_date_time = zin.getinfo("literate_ai/__init__.py").date_time
            except KeyError:
                ref_date_time = (1980, 1, 1, 0, 0, 0)

            origin_info = zipfile.ZipInfo(
                filename=_ORIGIN_WHEEL_MEMBER, date_time=ref_date_time
            )
            origin_info.compress_type = zipfile.ZIP_DEFLATED
            origin_info.create_system = 3
            origin_info.external_attr = 0o100644 << 16

            origin_inserted = False
            with zipfile.ZipFile(temp_path, "w") as zout:
                for info in infos:
                    if not origin_inserted and ".dist-info/" in info.filename:
                        zout.writestr(origin_info, origin_bytes)
                        origin_inserted = True
                    raw = zin.read(info.filename)
                    if info.filename == record_name:
                        if not origin_inserted:
                            zout.writestr(origin_info, origin_bytes)
                            origin_inserted = True
                        lines = raw.decode("utf-8").splitlines()
                        new_row = _record_entry(_ORIGIN_WHEEL_MEMBER, origin_bytes)
                        updated: list[str] = []
                        inserted_row = False
                        for line in lines:
                            if not inserted_row and line.startswith(f"{record_name},"):
                                updated.append(new_row)
                                inserted_row = True
                            updated.append(line)
                        if not inserted_row:
                            updated.append(new_row)
                        raw = ("\n".join(updated) + "\n").encode("utf-8")
                    out_info = zipfile.ZipInfo(
                        filename=info.filename, date_time=info.date_time
                    )
                    out_info.compress_type = info.compress_type
                    out_info.create_system = info.create_system
                    out_info.external_attr = info.external_attr
                    zout.writestr(out_info, raw)
                if not origin_inserted:
                    zout.writestr(origin_info, origin_bytes)
        os.replace(temp_path, wheel_path)
    except BaseException:
        temp_path.unlink(missing_ok=True)
        raise


def _inject_origin_into_sdist(sdist_path: Path, origin_bytes: bytes) -> None:
    """Embed ``src/literate_ai/_distribution_origin.json`` into a built sdist tarball."""

    temp_path = sdist_path.with_name(f".{sdist_path.name}.{os.getpid()}.tmp")
    try:
        with tarfile.open(sdist_path, "r:gz") as tin:
            members = tin.getmembers()
            init_member = next(
                (
                    member
                    for member in members
                    if member.name.endswith("/src/literate_ai/__init__.py")
                ),
                None,
            )
            if init_member is None:
                raise RuntimeError(
                    f"built sdist {sdist_path.name} lacks src/literate_ai/__init__.py"
                )
            prefix = init_member.name[: -len("/src/literate_ai/__init__.py")]
            origin_member_name = f"{prefix}/src/literate_ai/_distribution_origin.json"
            if any(member.name == origin_member_name for member in members):
                raise RuntimeError(f"built sdist already contains {origin_member_name}")
            sources_name = next(
                (
                    member.name
                    for member in members
                    if member.name.startswith(f"{prefix}/")
                    and member.name.endswith(".egg-info/SOURCES.txt")
                ),
                None,
            )
            with tarfile.open(temp_path, "w:gz") as tout:
                for member in members:
                    extracted = tin.extractfile(member)
                    if extracted is None:
                        tout.addfile(member)
                        continue
                    data = extracted.read()
                    if member.name == sources_name:
                        lines = data.decode("utf-8").splitlines()
                        rel = "src/literate_ai/_distribution_origin.json"
                        if rel not in lines:
                            lines.append(rel)
                        data = ("\n".join(lines) + "\n").encode("utf-8")
                        updated_info = tarfile.TarInfo(name=member.name)
                        updated_info.size = len(data)
                        updated_info.mtime = member.mtime
                        updated_info.mode = member.mode
                        updated_info.uid = member.uid
                        updated_info.gid = member.gid
                        updated_info.uname = member.uname
                        updated_info.gname = member.gname
                        tout.addfile(updated_info, io.BytesIO(data))
                    else:
                        tout.addfile(member, io.BytesIO(data))
                origin_info = tarfile.TarInfo(name=origin_member_name)
                origin_info.size = len(origin_bytes)
                origin_info.mtime = init_member.mtime
                origin_info.mode = 0o644
                origin_info.uid = init_member.uid
                origin_info.gid = init_member.gid
                origin_info.uname = init_member.uname
                origin_info.gname = init_member.gname
                tout.addfile(origin_info, io.BytesIO(origin_bytes))
        os.replace(temp_path, sdist_path)
    except BaseException:
        temp_path.unlink(missing_ok=True)
        raise


def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):
    origin_bytes = _resolve_origin_to_inject()
    with _setuptools_build_lock():
        # setuptools' build_py is incremental and otherwise retains package-data files
        # removed from source.  A wheel is release authority, so it must be projected
        # from current inputs rather than an ignored prior build/lib tree.
        _reset_setuptools_wheel_staging()
        wheel_name = _backend().build_wheel(
            wheel_directory, config_settings, metadata_directory
        )
    if origin_bytes is not None:
        _inject_origin_into_wheel(Path(wheel_directory) / wheel_name, origin_bytes)
    return wheel_name


def build_sdist(sdist_directory, config_settings=None):
    origin_bytes = _resolve_origin_to_inject()
    with _setuptools_build_lock():
        sdist_name = _backend().build_sdist(sdist_directory, config_settings)
    if origin_bytes is not None:
        _inject_origin_into_sdist(Path(sdist_directory) / sdist_name, origin_bytes)
    return sdist_name


def build_editable(wheel_directory, config_settings=None, metadata_directory=None):
    return _backend().build_editable(
        wheel_directory, config_settings, metadata_directory
    )


def get_requires_for_build_wheel(config_settings=None):
    return _backend().get_requires_for_build_wheel(config_settings)


def get_requires_for_build_sdist(config_settings=None):
    return _backend().get_requires_for_build_sdist(config_settings)


def get_requires_for_build_editable(config_settings=None):
    return _backend().get_requires_for_build_editable(config_settings)


def prepare_metadata_for_build_wheel(metadata_directory, config_settings=None):
    return _backend().prepare_metadata_for_build_wheel(
        metadata_directory, config_settings
    )


def prepare_metadata_for_build_editable(metadata_directory, config_settings=None):
    return _backend().prepare_metadata_for_build_editable(
        metadata_directory, config_settings
    )
