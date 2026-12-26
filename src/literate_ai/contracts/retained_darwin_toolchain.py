"""Reviewed installed inputs for a retained macOS command graph."""

import re
from dataclasses import dataclass
from pathlib import PurePosixPath

from .identity import ContentIdentity, canonical_identity

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,127}", re.ASCII)


def _name(value):
    if not isinstance(value, str) or not _NAME.fullmatch(value):
        raise ValueError("retained.darwin.invalid-command-name")


def _path(value, *, absolute):
    if not isinstance(value, str) or not value or len(value) > 4096:
        raise ValueError("retained.darwin.invalid-path")
    # These paths also become literal operands in Darwin's sandbox profile.
    if any(ord(char) < 32 or ord(char) > 126 or char in '\\":' for char in value):
        raise ValueError("retained.darwin.invalid-path")
    path = PurePosixPath(value)
    if (
        path.is_absolute() != absolute
        or path.as_posix() != value
        or path.anchor == "//"
        or ".." in path.parts
        or not path.name
    ):
        raise ValueError("retained.darwin.invalid-path")


def _fields(value, *fields):
    if type(value) is not dict or value.keys() != set(fields):
        raise ValueError("retained.darwin.invalid-fields")
    return value


@dataclass(frozen=True, slots=True)
class RetainedDarwinFile:
    path: str
    identity: ContentIdentity

    def __post_init__(self):
        if not isinstance(self.identity, ContentIdentity):
            raise TypeError("retained.darwin.typed-file-identity-required")

    def to_dict(self):
        return {"path": self.path, "identity": self.identity.uri}

    @classmethod
    def from_dict(cls, value):
        fields = _fields(value, "path", "identity")
        return cls(fields["path"], ContentIdentity.parse_uri(fields["identity"]))


@dataclass(frozen=True, slots=True)
class RetainedDarwinTool:
    name: str
    file: RetainedDarwinFile
    lookup: str

    def __post_init__(self):
        _name(self.name)
        if self.lookup not in ("absolute", "path", "xcrun"):
            raise ValueError("retained.darwin.invalid-tool-lookup")
        if not isinstance(self.file, RetainedDarwinFile):
            raise TypeError("retained.darwin.typed-tool-file-required")
        _path(self.file.path, absolute=True)

    def to_dict(self):
        return {"name": self.name, "lookup": self.lookup, "file": self.file.to_dict()}

    @classmethod
    def from_dict(cls, value):
        fields = _fields(value, "name", "file", "lookup")
        return cls(
            fields["name"],
            RetainedDarwinFile.from_dict(fields["file"]),
            fields["lookup"],
        )


@dataclass(frozen=True, slots=True)
class RetainedDarwinToolchain:
    worker_identity: ContentIdentity
    target: str
    developer_dir: str
    sdk_path: str
    sdk_version: str
    sdk_inputs: tuple[RetainedDarwinFile, ...]
    search_path: tuple[str, ...]
    tools: tuple[RetainedDarwinTool, ...]
    script_interpreters: tuple[tuple[str, str], ...] = ()
    generated_executables: tuple[tuple[str, tuple[str, ...]], ...] = ()

    SCHEMA = "literate-ai/retained-darwin-toolchain@1"

    def __post_init__(self):
        if not isinstance(self.worker_identity, ContentIdentity):
            raise TypeError("retained.darwin.typed-worker-identity-required")
        _name(self.target)
        _name(self.sdk_version)
        _path(self.developer_dir, absolute=True)
        _path(self.sdk_path, absolute=True)
        sdk = PurePosixPath(self.sdk_path)
        if sdk.suffix != ".sdk" or not sdk.is_relative_to(self.developer_dir):
            raise ValueError("retained.darwin.sdk-outside-developer-dir")
        if type(self.search_path) is not tuple or not 1 <= len(self.search_path) <= 32:
            raise ValueError("retained.darwin.invalid-search-path")
        for path in self.search_path:
            _path(path, absolute=True)
        if len(set(self.search_path)) != len(self.search_path):
            raise ValueError("retained.darwin.invalid-search-path")
        if type(self.sdk_inputs) is not tuple or not 1 <= len(self.sdk_inputs) <= 1024:
            raise ValueError("retained.darwin.invalid-sdk-inputs")
        for member in self.sdk_inputs:
            if not isinstance(member, RetainedDarwinFile):
                raise TypeError("retained.darwin.typed-sdk-file-required")
            _path(member.path, absolute=False)
        paths = tuple(member.path for member in self.sdk_inputs)
        if paths != tuple(sorted(set(paths))) or "SDKSettings.json" not in paths:
            raise ValueError("retained.darwin.invalid-sdk-inputs")
        if type(self.tools) is not tuple or not 6 <= len(self.tools) <= 128:
            raise ValueError("retained.darwin.invalid-tools")
        if any(not isinstance(tool, RetainedDarwinTool) for tool in self.tools):
            raise TypeError("retained.darwin.typed-tools-required")
        names = tuple(tool.name for tool in self.tools)
        if names != tuple(sorted(set(names))):
            raise ValueError("retained.darwin.noncanonical-tools")
        tools = {tool.name: tool for tool in self.tools}
        for name in ("xcrun", "sandbox-exec"):
            tool = tools.get(name)
            if (
                tool is None
                or tool.file.path != f"/usr/bin/{name}"
                or tool.lookup != "absolute"
            ):
                raise ValueError("retained.darwin.system-tool-required")
        for name in ("clang", "dyld_info", "make", "vtool"):
            if name not in tools or tools[name].lookup != "xcrun":
                raise ValueError("retained.darwin.xcrun-tool-required")
        if (
            type(self.script_interpreters) is not tuple
            or len(self.script_interpreters) > 128
        ):
            raise ValueError("retained.darwin.invalid-script-interpreters")
        scripts = []
        for row in self.script_interpreters:
            if type(row) is not tuple or len(row) != 2:
                raise ValueError("retained.darwin.invalid-script-interpreter")
            script, interpreter = row
            _name(script)
            _name(interpreter)
            if interpreter not in tools or interpreter in {
                "sandbox-exec",
                "xcrun",
                "dyld_info",
            }:
                raise ValueError("retained.darwin.unbound-script-interpreter")
            scripts.append(script)
        if scripts != sorted(set(scripts)):
            raise ValueError("retained.darwin.noncanonical-script-interpreters")
        if (
            type(self.generated_executables) is not tuple
            or len(self.generated_executables) > 128
        ):
            raise ValueError("retained.darwin.invalid-generated-executables")
        actions = []
        for action, members in self.generated_executables:
            _name(action)
            if type(members) is not tuple or not 1 <= len(members) <= 128:
                raise ValueError("retained.darwin.invalid-generated-executables")
            for member in members:
                _path(member, absolute=False)
            if members != tuple(sorted(set(members))):
                raise ValueError("retained.darwin.noncanonical-generated-executables")
            actions.append(action)
        if actions != sorted(set(actions)):
            raise ValueError("retained.darwin.noncanonical-generated-executables")
        paths = [
            member.casefold()
            for _, members in self.generated_executables
            for member in members
        ]
        if len(set(paths)) != len(paths):
            raise ValueError("retained.darwin.duplicate-generated-executable")

    @property
    def identity(self):
        return canonical_identity(self.to_dict())

    def to_dict(self):
        return {
            "schema": self.SCHEMA,
            "worker_identity": self.worker_identity.uri,
            "target": self.target,
            "developer_dir": self.developer_dir,
            "sdk_path": self.sdk_path,
            "sdk_version": self.sdk_version,
            "sdk_inputs": [member.to_dict() for member in self.sdk_inputs],
            "search_path": list(self.search_path),
            "tools": [tool.to_dict() for tool in self.tools],
            "script_interpreters": dict(self.script_interpreters),
            **(
                {
                    "generated_executables": {
                        action: list(paths)
                        for action, paths in self.generated_executables
                    }
                }
                if self.generated_executables
                else {}
            ),
        }

    @classmethod
    def from_dict(cls, value):
        if type(value) is not dict:
            raise ValueError("retained.darwin.invalid-fields")
        fields = dict(value)
        generated = fields.pop("generated_executables", {})
        if type(generated) is not dict or any(
            type(action) is not str or type(paths) is not list
            for action, paths in generated.items()
        ):
            raise ValueError("retained.darwin.invalid-generated-executables")
        fields = _fields(
            fields,
            "schema",
            "worker_identity",
            "target",
            "developer_dir",
            "sdk_path",
            "sdk_version",
            "sdk_inputs",
            "search_path",
            "tools",
            "script_interpreters",
        )
        if fields["schema"] != cls.SCHEMA:
            raise ValueError("retained.darwin.invalid-schema")
        if any(
            type(fields[key]) is not list
            for key in ("sdk_inputs", "search_path", "tools")
        ):
            raise ValueError("retained.darwin.invalid-collections")
        if type(fields["script_interpreters"]) is not dict:
            raise ValueError("retained.darwin.invalid-script-interpreters")
        for key in fields["script_interpreters"]:
            _name(key)
        return cls(
            ContentIdentity.parse_uri(fields["worker_identity"]),
            fields["target"],
            fields["developer_dir"],
            fields["sdk_path"],
            fields["sdk_version"],
            tuple(
                RetainedDarwinFile.from_dict(member) for member in fields["sdk_inputs"]
            ),
            tuple(fields["search_path"]),
            tuple(RetainedDarwinTool.from_dict(tool) for tool in fields["tools"]),
            tuple(sorted(fields["script_interpreters"].items())),
            tuple(
                (action, tuple(paths)) for action, paths in sorted(generated.items())
            ),
        )
