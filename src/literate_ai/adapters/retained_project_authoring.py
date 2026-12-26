"""Authoring-only checkpoints backed by immutable live content observations."""

from __future__ import annotations

import errno
import os
import struct
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache, partial
from pathlib import Path
from typing import Any

from literate_ai.adapters.retained_project_inputs import (
    RetainedProjectInputError,
    _discover_inputs,
    _observe_input,
)
from literate_ai.contracts.identity import ContentIdentity, canonical_identity
from literate_ai.contracts.retained_project import (
    RetainedProjectLimits,
    RetainedProjectManifest,
    RetainedProjectTreePolicy,
)

_SCHEMA = "literate-ai/retained-project-authoring@1"


@dataclass(frozen=True, slots=True)
class RetainedProjectAuthoringCheckpoint:
    manifest: RetainedProjectManifest
    fsverity: tuple[tuple[str, str], ...]

    def __post_init__(self) -> None:
        if not isinstance(self.manifest, RetainedProjectManifest):
            raise TypeError("Typed retained authoring manifest required")
        if self.manifest.component_ownership:
            raise ValueError(
                "Retained authoring checkpoint requires a discovery manifest"
            )
        if type(self.fsverity) is not tuple:
            raise TypeError("Retained fs-verity observations require a tuple")
        members = {
            member.path: member
            for member in self.manifest.members
            if member.symlink_target is None and member.hardlink_target is None
        }
        previous = ""
        bindings: dict[str, tuple[int, str]] = {}
        for item in self.fsverity:
            if (
                type(item) is not tuple
                or len(item) != 2
                or not all(isinstance(value, str) for value in item)
            ):
                raise ValueError("Invalid retained fs-verity observation")
            path, digest = item
            ContentIdentity.parse_uri("sha256:" + digest)
            if path <= previous or path not in members:
                raise ValueError(
                    "Retained fs-verity paths must name ordered regular files"
                )
            previous = path
            member = members[path]
            binding = (member.size, member.sha256)
            if bindings.setdefault(digest, binding) != binding:
                raise ValueError("Conflicting retained fs-verity content bindings")

    def to_dict(self) -> dict[str, object]:
        return {
            "schema": _SCHEMA,
            "manifest": self.manifest.to_dict(),
            "fsverity": dict(self.fsverity),
        }

    @property
    def identity(self) -> ContentIdentity:
        return canonical_identity(self.to_dict())

    @classmethod
    def from_dict(cls, value: Any) -> RetainedProjectAuthoringCheckpoint:
        if (
            not isinstance(value, dict)
            or set(value) != {"schema", "manifest", "fsverity"}
            or value["schema"] != _SCHEMA
            or not isinstance(value["fsverity"], dict)
            or not all(isinstance(path, str) for path in value["fsverity"])
        ):
            raise ValueError("Invalid retained authoring checkpoint")
        return cls(
            RetainedProjectManifest.from_dict(value["manifest"]),
            tuple(sorted(value["fsverity"].items())),
        )


# Linux uapi: _IOWR('f', 134, struct fsverity_digest), whose header is 4 bytes.
_FS_IOC_MEASURE_VERITY = 0xC0046686
# ext4, F2FS and Btrfs implement fs-verity in the kernel. In particular, a
# userspace filesystem can answer arbitrary ioctls and cannot provide this key.
_FSVERITY_FILESYSTEMS = {0xEF53, 0xF2F52010, 0x9123683E}


@cache
def _native_fstatfs():
    import ctypes

    return ctypes.CDLL(None, use_errno=True).fstatfs


def _measure_fsverity(descriptor: int) -> str | None:
    if sys.platform != "linux":
        return None
    import ctypes
    import fcntl

    # Only the first native word (f_type) is needed. Provide aligned space
    # for the rest of struct statfs on both 32- and 64-bit Linux.
    metadata = (ctypes.c_long * 32)()
    if _native_fstatfs()(descriptor, metadata) != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))
    if (metadata[0] & 0xFFFFFFFF) not in _FSVERITY_FILESYSTEMS:
        return None

    # The kernel fills a native-endian algorithm and digest length followed by
    # the fs-verity file digest (the hash of its descriptor, including size).
    buffer = bytearray(struct.pack("=HH", 0, 64) + bytes(64))
    try:
        fcntl.ioctl(descriptor, _FS_IOC_MEASURE_VERITY, buffer)
    except OSError as error:
        if error.errno in (errno.ENODATA, errno.ENOTTY, errno.EOPNOTSUPP, errno.ENOSYS):
            return None
        raise
    algorithm, length = struct.unpack_from("=HH", buffer)
    if algorithm == 2 and length == 64:  # FS_VERITY_HASH_ALG_SHA512
        return None
    if (algorithm, length) != (1, 32):  # FS_VERITY_HASH_ALG_SHA256
        raise RetainedProjectInputError("Unexpected retained fs-verity digest format")
    return buffer[4:36].hex()


class _AuthoringRead:
    def __init__(self, prior):
        self.prior_digests = {}
        if prior is not None:
            members = {member.path: member for member in prior.manifest.members}
            for path, key in prior.fsverity:
                self.prior_digests[key] = (members[path].size, members[path].sha256)
        self.digests = {}
        self.keys = {}
        self.reused_files = set()
        self.stream_observations = 0

    def observe(self, name, descriptor, size):
        key = _measure_fsverity(descriptor)
        if self.keys.setdefault(name, key) != key:
            raise RetainedProjectInputError(
                "Retained fs-verity identity changed during authoring"
            )
        if key is None:
            return None, None
        match = self.prior_digests.get(key)
        if match is not None:
            self.reused_files.add(name)
        else:
            match = self.digests.get(key)
        if match is None:
            return key, None
        if match[0] != size:
            raise RetainedProjectInputError(
                "Retained fs-verity size differs from checkpoint"
            )
        return key, match[1]

    def record(self, key, size, digest):
        self.digests[key] = (size, digest)


@dataclass(frozen=True, slots=True)
class RetainedProjectAuthoringResult:
    checkpoint: RetainedProjectAuthoringCheckpoint
    reused_files: int
    stream_observations: int


def author_retained_project_inputs(
    root: Path,
    roots: Mapping[str, str],
    limits: RetainedProjectLimits,
    *,
    allow_internal_symlinks: bool = False,
    tree_policy: RetainedProjectTreePolicy | None = None,
    executable_paths: tuple[str, ...] = (),
    prior: RetainedProjectAuthoringCheckpoint | None = None,
    expected_prior_identity: ContentIdentity | None = None,
) -> RetainedProjectAuthoringResult:
    """Author a candidate using reviewed immutable byte bindings."""
    if prior is None:
        if expected_prior_identity is not None:
            raise RetainedProjectInputError(
                "Expected prior identity requires a checkpoint"
            )
    elif (
        not isinstance(prior, RetainedProjectAuthoringCheckpoint)
        or not isinstance(expected_prior_identity, ContentIdentity)
        or prior.identity != expected_prior_identity
    ):
        raise RetainedProjectInputError(
            "Retained authoring checkpoint identity differs from review"
        )

    authoring = _AuthoringRead(prior)
    manifest = _discover_inputs(
        root,
        roots,
        limits,
        allow_internal_symlinks,
        tree_policy,
        executable_paths,
        partial(_observe_input, authoring=authoring),
    )
    checkpoint = RetainedProjectAuthoringCheckpoint(
        manifest,
        tuple(
            sorted(
                (path, key) for path, key in authoring.keys.items() if key is not None
            )
        ),
    )
    return RetainedProjectAuthoringResult(
        checkpoint, len(authoring.reused_files), authoring.stream_observations
    )
