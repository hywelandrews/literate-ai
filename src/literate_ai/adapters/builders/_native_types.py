"""Shared native compiler toolchain and artifact dataclasses."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from dataclasses import dataclass, field
from pathlib import Path

from ._errors import BuildError
from .python import executable_file_digest


def _sdk_selection_identity(environment: tuple[tuple[str, str], ...]) -> str:
    """Bind selected SDK roots and bounded SDK metadata, not the entire SDK tree."""
    selected = dict(environment)
    records = {}
    try:
        for name in ("SDKROOT", "DEVELOPER_DIR"):
            if name not in selected:
                continue
            path = Path(selected[name])
            if not path.is_absolute() or not path.is_dir():
                raise ValueError("SDK selection must name an absolute directory")
            record = {"path": str(path), "resolved": str(path.resolve(strict=True))}
            if name == "SDKROOT":
                metadata = path / "SDKSettings.json"
                descriptor = os.open(
                    metadata, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0)
                )
                with os.fdopen(descriptor, "rb") as stream:
                    status = os.fstat(stream.fileno())
                    if not stat.S_ISREG(status.st_mode) or status.st_size > 1024 * 1024:
                        raise ValueError("SDK metadata must be a bounded regular file")
                    content = stream.read(1024 * 1024 + 1)
                if len(content) > 1024 * 1024:
                    raise ValueError("SDK metadata exceeds its bound")
                record["metadata"] = hashlib.sha256(content).hexdigest()
            records[name] = record
    except (OSError, ValueError) as exc:
        raise BuildError(
            "builder.cpp_toolchain_changed",
            "Selected macOS SDK is unavailable or invalid",
        ) from exc
    encoded = json.dumps(records, sort_keys=True, separators=(",", ":")).encode()
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


def _toolchain_identity(
    command: tuple[str, ...],
    family: str,
    version: str,
    executable_digest: str,
    environment: tuple[tuple[str, str], ...],
    sdk_selection_identity: str | None = None,
) -> str:
    encoded = json.dumps(
        {
            "command": list(command),
            "executable_digest": executable_digest,
            "family": family,
            "environment": dict(environment),
            "version": version,
            **(
                {"sdk_selection_identity": sdk_selection_identity}
                if sdk_selection_identity
                else {}
            ),
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return f"sha256:{hashlib.sha256(encoded).hexdigest()}"


@dataclass(frozen=True, slots=True)
class CppToolchain:
    """One resolved host C++ compiler with an exact executable-byte identity.

    The executable is checked immediately before and after every compiler invocation.
    Like the portable Python builder, this detects temporal drift but cannot make the
    host filesystem lookup and process creation one atomic operating-system operation.
    """

    command: tuple[str, ...]
    family: str
    version: str
    executable_digest: str
    environment: tuple[tuple[str, str], ...] = ()
    sdk_selection_identity: str | None = None
    identity: str = field(init=False)

    def __post_init__(self) -> None:
        if (
            not isinstance(self.command, tuple)
            or not self.command
            or any(not isinstance(item, str) or not item for item in self.command)
            or self.family not in {"gnu", "msvc"}
            or any(
                not isinstance(name, str)
                or not name
                or not isinstance(value, str)
                or not value
                for name, value in self.environment
            )
            or len({name.casefold() for name, _value in self.environment})
            != len(self.environment)
        ):
            raise ValueError("C++ toolchain must identify a supported compiler")
        if (
            not isinstance(self.version, str)
            or not self.version
            or not isinstance(self.executable_digest, str)
            or not self.executable_digest.startswith("sha256:")
        ):
            raise ValueError("C++ toolchain requires versioned identity")
        encoded_digest = self.executable_digest.removeprefix("sha256:")
        if len(encoded_digest) != 64 or encoded_digest != encoded_digest.casefold():
            raise ValueError("C++ executable identity must be a sha256 digest")
        try:
            int(encoded_digest, 16)
        except ValueError as exc:
            raise ValueError("C++ executable identity must be a sha256 digest") from exc
        object.__setattr__(
            self,
            "identity",
            _toolchain_identity(
                self.command,
                self.family,
                self.version,
                self.executable_digest,
                self.environment,
                sdk_selection_identity=self.sdk_selection_identity,
            ),
        )

    @property
    def version_info(self) -> tuple[int, int, int] | None:
        """Numeric authority only for recognized identity-bound compiler banners."""
        patterns = (
            r"(?:Apple )?clang version (\d+\.\d+\.\d+)(?:\s|$)",
            r"(?:Apple )?Swift version (\d+\.\d+(?:\.\d+)?)(?:\s|$)",
            r"(?:gcc|g\+\+|c\+\+|cc)(?: \([^()\r\n]*\))? (\d+\.\d+\.\d+)(?:\s|$)",
        )
        version = None
        if self.family == "msvc" and re.fullmatch(
            r"\d+\.\d+\.\d+(?:\.\d+)?", self.version
        ):
            version = self.version
        else:
            for pattern in patterns:
                match = re.match(pattern, self.version)
                if match:
                    version = match.group(1)
                    break
            cuda = re.fullmatch(
                r"Cuda compilation tools, release (\d+)\.(\d+), V(\d+\.\d+\.\d+)",
                self.version,
            )
            if cuda:
                if tuple(map(int, cuda.group(3).split(".")[:2])) != (
                    int(cuda.group(1)),
                    int(cuda.group(2)),
                ):
                    return None
                version = cuda.group(3)
        if version is None:
            return None
        numbers = tuple(map(int, version.split(".")[:3]))
        numbers = (*numbers, *(0,) * (3 - len(numbers)))
        return numbers if all(number <= 2**31 - 1 for number in numbers) else None

    def require_unchanged(self) -> None:
        if self.sdk_selection_identity is not None:
            if _sdk_selection_identity(self.environment) != self.sdk_selection_identity:
                raise BuildError(
                    "builder.cpp_toolchain_changed",
                    "Selected macOS SDK metadata or directory changed",
                )
        configured = Path(self.command[0])
        try:
            executable = configured.resolve(strict=True)
        except OSError as exc:
            raise BuildError(
                "builder.cpp_toolchain_changed",
                "C++ compiler became unavailable after toolchain selection",
            ) from exc
        if str(executable) != self.command[0] or not executable.is_file():
            raise BuildError(
                "builder.cpp_toolchain_changed",
                "C++ compiler path changed after toolchain selection",
            )
        if executable_file_digest(executable) != self.executable_digest:
            raise BuildError(
                "builder.cpp_toolchain_changed",
                "C++ compiler bytes changed after toolchain selection",
            )


@dataclass(frozen=True, slots=True)
class NativeBuildArtifact:
    artifact_digest: str
    artifact_path: Path
    source_bundle_digest: str
    authorization_id: str
    executable_file: str
    compiler_identity: str


__all__ = [
    "CppToolchain",
    "NativeBuildArtifact",
    "_sdk_selection_identity",
    "_toolchain_identity",
]
