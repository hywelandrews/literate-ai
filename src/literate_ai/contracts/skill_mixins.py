"""Typed contracts for tracked external skill mixins and moving catalog references."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from ._validation import (
    ContractValidationError,
    contract_fields,
    fail,
    fields,
    optional_string,
    string_value,
)
from .identity import ContentIdentity
from .repository_lineage import RepositoryParentReference

SKILL_MIXINS_SCHEMA = "literate-ai/skill-mixins@1"
SKILL_MIXIN_SCHEMA = "literate-ai/skill-mixin@1"
SKILL_MIXIN_OVERRIDE_SCHEMA = "literate-ai/skill-mixin-override@1"

SKILL_MIXIN_KINDS = frozenset({"standalone-skills", "litai-catalog"})
SKILL_MIXINS_RELATIVE_PATH = ".literate/skill-mixins.json"

_MIXIN_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,127}$")
_COMMIT_SHA_RE = re.compile(r"^[0-9a-f]{40}$")


def validate_mixin_id(value: str, *, path: str = "mixin_id") -> str:
    text = string_value(value, path, max_length=128)
    if _MIXIN_ID_RE.fullmatch(text) is None:
        fail(
            path,
            "must start with [a-z0-9] and contain only [a-z0-9._-] (max 128 chars)",
        )
    return text


def validate_safe_posix_path(value: str, *, path: str, allow_dot: bool = False) -> str:
    text = string_value(value, path, max_length=4096)
    if allow_dot and text == ".":
        return "."
    parsed = PurePosixPath(text)
    if (
        not parsed.parts
        or parsed.is_absolute()
        or parsed.as_posix() != text
        or ".." in parsed.parts
        or "\\" in text
        or ":" in text
        or parsed.parts[0] == ".git"
    ):
        fail(path, f"must be a normalized safe relative POSIX path: {text!r}")
    return text


def _string_tuple(value: Any, *, path: str, max_length: int = 512) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        fail(path, "must be a list of strings")
    items: list[str] = []
    for index, entry in enumerate(value):
        items.append(string_value(entry, f"{path}[{index}]", max_length=max_length))
    return tuple(items)


def parse_override_spec(raw: str) -> SkillMixinOverride:
    """Parse ``TARGET`` or ``TARGET=SOURCE`` CLI override syntax."""

    text = raw.strip()
    if not text:
        fail("override", "must not be empty")
    if "=" in text:
        target, source = text.split("=", 1)
        target = target.strip()
        source = source.strip()
        if not target or not source:
            fail("override", f"invalid TARGET=SOURCE override specification: {raw!r}")
    else:
        target = text
        source = text
    return SkillMixinOverride(target=target, source=source)


@dataclass(frozen=True)
class SkillMixinOverride:
    """Operator authorization for a mixin item to override an existing target."""

    SCHEMA = SKILL_MIXIN_OVERRIDE_SCHEMA

    target: str
    source: str
    target_path: str | None = None

    def __post_init__(self) -> None:
        string_value(self.target, "SkillMixinOverride.target", max_length=512)
        string_value(self.source, "SkillMixinOverride.source", max_length=512)
        if self.target_path is not None:
            validate_safe_posix_path(
                self.target_path, path="SkillMixinOverride.target_path"
            )

    def to_dict(self) -> dict[str, object]:
        return {
            "schema": self.SCHEMA,
            "target": self.target,
            "source": self.source,
            "target_path": self.target_path,
        }

    @classmethod
    def from_dict(
        cls, value: Any, *, path: str = "SkillMixinOverride"
    ) -> SkillMixinOverride:
        data = contract_fields(
            value,
            path=path,
            schema_uri=cls.SCHEMA,
            required=frozenset({"target", "source", "target_path"}),
        )
        target_path = optional_string(data["target_path"], f"{path}.target_path")
        if target_path is not None:
            target_path = validate_safe_posix_path(
                target_path, path=f"{path}.target_path"
            )
        return cls(
            target=string_value(data["target"], f"{path}.target", max_length=512),
            source=string_value(data["source"], f"{path}.source", max_length=512),
            target_path=target_path,
        )


@dataclass(frozen=True)
class SkillMixinFile:
    """Content-addressed record of one materialized file owned by a tracked mixin."""

    path: str
    source_path: str
    identity: str

    def __post_init__(self) -> None:
        validate_safe_posix_path(self.path, path="SkillMixinFile.path")
        validate_safe_posix_path(self.source_path, path="SkillMixinFile.source_path")
        try:
            ContentIdentity.parse_uri(self.identity)
        except ValueError as exc:
            fail("SkillMixinFile.identity", str(exc))

    def to_dict(self) -> dict[str, object]:
        return {
            "path": self.path,
            "source_path": self.source_path,
            "identity": self.identity,
        }

    @classmethod
    def from_dict(cls, value: Any, *, path: str = "SkillMixinFile") -> SkillMixinFile:
        data = fields(
            value,
            path=path,
            required=frozenset({"path", "source_path", "identity"}),
        )
        return cls(
            path=validate_safe_posix_path(data["path"], path=f"{path}.path"),
            source_path=validate_safe_posix_path(
                data["source_path"], path=f"{path}.source_path"
            ),
            identity=string_value(data["identity"], f"{path}.identity"),
        )


@dataclass(frozen=True)
class SkillMixinRecord:
    """One tracked external skill mixin or moving catalog reference."""

    SCHEMA = SKILL_MIXIN_SCHEMA

    mixin_id: str
    kind: str
    source_url: str
    revision: str
    commit: str
    source_path: str | None
    destination_root: str
    include: tuple[str, ...]
    exclude: tuple[str, ...]
    overrides: tuple[SkillMixinOverride, ...]
    source_project_id: str | None
    files: tuple[SkillMixinFile, ...]

    def __post_init__(self) -> None:
        validate_mixin_id(self.mixin_id, path="SkillMixinRecord.mixin_id")
        if self.kind not in SKILL_MIXIN_KINDS:
            fail(
                "SkillMixinRecord.kind",
                f"must be one of {sorted(SKILL_MIXIN_KINDS)}, got {self.kind!r}",
            )
        try:
            RepositoryParentReference(self.source_url, self.revision)
        except ValueError as exc:
            fail("SkillMixinRecord.source_url", str(exc))
        if (
            not isinstance(self.commit, str)
            or _COMMIT_SHA_RE.fullmatch(self.commit) is None
        ):
            fail("SkillMixinRecord.commit", "must be a 40-character lowercase hex SHA")
        if self.source_path is not None:
            validate_safe_posix_path(
                self.source_path,
                path="SkillMixinRecord.source_path",
                allow_dot=True,
            )
        validate_safe_posix_path(
            self.destination_root,
            path="SkillMixinRecord.destination_root",
            allow_dot=True,
        )
        for index, item in enumerate(self.include):
            string_value(item, f"SkillMixinRecord.include[{index}]", max_length=512)
        for index, item in enumerate(self.exclude):
            string_value(item, f"SkillMixinRecord.exclude[{index}]", max_length=512)
        seen_override_targets: set[str] = set()
        for index, item in enumerate(self.overrides):
            if not isinstance(item, SkillMixinOverride):
                fail(
                    f"SkillMixinRecord.overrides[{index}]",
                    "must be a SkillMixinOverride",
                )
            if item.target in seen_override_targets:
                fail(
                    f"SkillMixinRecord.overrides[{index}].target",
                    f"duplicate override target {item.target!r}",
                )
            seen_override_targets.add(item.target)
        if self.source_project_id is not None:
            string_value(
                self.source_project_id,
                "SkillMixinRecord.source_project_id",
                max_length=4096,
            )
        seen_paths: set[str] = set()
        for index, item in enumerate(self.files):
            if not isinstance(item, SkillMixinFile):
                fail(f"SkillMixinRecord.files[{index}]", "must be a SkillMixinFile")
            if item.path in seen_paths:
                fail(
                    f"SkillMixinRecord.files[{index}].path",
                    f"duplicate materialized file path {item.path!r}",
                )
            seen_paths.add(item.path)

    def to_dict(self) -> dict[str, object]:
        return {
            "schema": self.SCHEMA,
            "mixin_id": self.mixin_id,
            "kind": self.kind,
            "source_url": self.source_url,
            "revision": self.revision,
            "commit": self.commit,
            "source_path": self.source_path,
            "destination_root": self.destination_root,
            "include": list(self.include),
            "exclude": list(self.exclude),
            "overrides": [item.to_dict() for item in self.overrides],
            "source_project_id": self.source_project_id,
            "files": [
                item.to_dict() for item in sorted(self.files, key=lambda f: f.path)
            ],
        }

    @classmethod
    def from_dict(
        cls, value: Any, *, path: str = "SkillMixinRecord"
    ) -> SkillMixinRecord:
        data = contract_fields(
            value,
            path=path,
            schema_uri=cls.SCHEMA,
            required=frozenset(
                {
                    "mixin_id",
                    "kind",
                    "source_url",
                    "revision",
                    "commit",
                    "source_path",
                    "destination_root",
                    "include",
                    "exclude",
                    "overrides",
                    "source_project_id",
                    "files",
                }
            ),
        )
        raw_overrides = data["overrides"]
        if not isinstance(raw_overrides, list):
            fail(f"{path}.overrides", "must be a list")
        raw_files = data["files"]
        if not isinstance(raw_files, list):
            fail(f"{path}.files", "must be a list")
        return cls(
            mixin_id=validate_mixin_id(data["mixin_id"], path=f"{path}.mixin_id"),
            kind=string_value(data["kind"], f"{path}.kind"),
            source_url=string_value(data["source_url"], f"{path}.source_url"),
            revision=string_value(data["revision"], f"{path}.revision", max_length=512),
            commit=string_value(data["commit"], f"{path}.commit", max_length=64),
            source_path=optional_string(data["source_path"], f"{path}.source_path"),
            destination_root=string_value(
                data["destination_root"], f"{path}.destination_root"
            ),
            include=_string_tuple(data["include"], path=f"{path}.include"),
            exclude=_string_tuple(data["exclude"], path=f"{path}.exclude"),
            overrides=tuple(
                SkillMixinOverride.from_dict(item, path=f"{path}.overrides[{index}]")
                for index, item in enumerate(raw_overrides)
            ),
            source_project_id=optional_string(
                data["source_project_id"], f"{path}.source_project_id"
            ),
            files=tuple(
                SkillMixinFile.from_dict(item, path=f"{path}.files[{index}]")
                for index, item in enumerate(raw_files)
            ),
        )


@dataclass(frozen=True)
class SkillMixinsFile:
    """Contents of ``.literate/skill-mixins.json``."""

    SCHEMA = SKILL_MIXINS_SCHEMA

    mixins: tuple[SkillMixinRecord, ...] = ()

    def __post_init__(self) -> None:
        seen_ids: set[str] = set()
        seen_paths: dict[str, str] = {}
        for index, record in enumerate(self.mixins):
            if not isinstance(record, SkillMixinRecord):
                fail(f"SkillMixinsFile.mixins[{index}]", "must be a SkillMixinRecord")
            if record.mixin_id in seen_ids:
                fail(
                    f"SkillMixinsFile.mixins[{index}].mixin_id",
                    f"duplicate mixin_id {record.mixin_id!r}",
                )
            seen_ids.add(record.mixin_id)
            for file in record.files:
                owner = seen_paths.get(file.path)
                if owner is not None:
                    fail(
                        f"SkillMixinsFile.mixins[{index}].files",
                        f"materialized path {file.path!r} is claimed by both "
                        f"{owner!r} and {record.mixin_id!r}",
                    )
                seen_paths[file.path] = record.mixin_id

    def get(self, mixin_id: str) -> SkillMixinRecord | None:
        for record in self.mixins:
            if record.mixin_id == mixin_id:
                return record
        return None

    def upsert(self, record: SkillMixinRecord) -> SkillMixinsFile:
        remaining = [item for item in self.mixins if item.mixin_id != record.mixin_id]
        remaining.append(record)
        remaining.sort(key=lambda item: item.mixin_id)
        return SkillMixinsFile(tuple(remaining))

    def remove(self, mixin_id: str) -> SkillMixinsFile:
        return SkillMixinsFile(
            tuple(item for item in self.mixins if item.mixin_id != mixin_id)
        )

    def owned_paths(self) -> frozenset[str]:
        return frozenset(file.path for record in self.mixins for file in record.files)

    def to_dict(self) -> dict[str, object]:
        return {
            "schema": self.SCHEMA,
            "mixins": [
                item.to_dict()
                for item in sorted(self.mixins, key=lambda record: record.mixin_id)
            ],
        }

    def serialized(self) -> bytes:
        return (json.dumps(self.to_dict(), indent=2) + "\n").encode("utf-8")

    @classmethod
    def from_dict(cls, value: Any, *, path: str = "SkillMixinsFile") -> SkillMixinsFile:
        data = contract_fields(
            value,
            path=path,
            schema_uri=cls.SCHEMA,
            required=frozenset({"mixins"}),
        )
        raw_mixins = data["mixins"]
        if not isinstance(raw_mixins, list):
            fail(f"{path}.mixins", "must be a list")
        return cls(
            mixins=tuple(
                SkillMixinRecord.from_dict(item, path=f"{path}.mixins[{index}]")
                for index, item in enumerate(raw_mixins)
            )
        )

    @classmethod
    def manifest_path(cls, framework_root: Path) -> Path:
        return framework_root / SKILL_MIXINS_RELATIVE_PATH

    @classmethod
    def load(cls, framework_root: Path) -> SkillMixinsFile:
        path = cls.manifest_path(framework_root)
        if not path.is_file():
            return cls()
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ContractValidationError(
                SKILL_MIXINS_RELATIVE_PATH,
                f"invalid skill-mixins manifest: {exc}",
            ) from exc
        return cls.from_dict(payload, path=SKILL_MIXINS_RELATIVE_PATH)

    def save(self, framework_root: Path) -> Path:
        path = self.manifest_path(framework_root)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(self.serialized())
        return path
