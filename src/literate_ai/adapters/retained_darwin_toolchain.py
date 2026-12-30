"""Verify the installed Darwin selection and constrain retained native execs."""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import sys
from contextlib import ExitStack, contextmanager
from pathlib import Path

from literate_ai.adapters.builders import BuildError, run_bounded_process
from literate_ai.adapters.dependencies.observation_common import (
    _MAX_TOOL_OUTPUT,
    _file_digest,
    _is_macho,
    _stable_file_bytes,
)
from literate_ai.adapters.dependencies.observation_macos import (
    MacOsMachODependencyObserver,
)
from literate_ai.adapters.dependencies.types import DependencyObservationError
from literate_ai.contracts import ContentIdentity, canonical_identity
from literate_ai.contracts.retained_darwin_toolchain import RetainedDarwinFile

_XCRUN = "/usr/bin/xcrun"
_SANDBOX = "/usr/bin/sandbox-exec"


def darwin_toolchain_environment(binding):
    return {
        "DEVELOPER_DIR": binding.developer_dir,
        "SDKROOT": binding.sdk_path,
        "PATH": os.pathsep.join(binding.search_path),
    }


def _resolve(path):
    try:
        return Path(path).resolve(strict=True)
    except (OSError, RuntimeError, TypeError) as exc:
        raise ValueError(f"retained.darwin.unavailable: {path}") from exc


def _file(path, identity, *, executable=False):
    if _resolve(path) != path or not path.is_file():
        raise ValueError(f"retained.darwin.changed-file: {path}")
    try:
        if executable and (not os.access(path, os.X_OK) or not _is_macho(path)):
            raise ValueError(f"retained.darwin.native-tool-required: {path}")
        digest = _file_digest(path)
    except DependencyObservationError as exc:
        raise ValueError(f"retained.darwin.unavailable: {path}") from exc
    if digest != identity.uri:
        raise ValueError(f"retained.darwin.changed-file: {path}")


def _path_filter(path, *, operation="literal"):
    # Paths are data inside a Scheme string. Reject non-printable path bytes
    # because the JSON and Seatbelt escape grammars differ for those bytes.
    value = str(path)
    if any(not 32 <= ord(character) <= 126 for character in value):
        raise ValueError("retained.darwin.invalid-sandbox-path")
    return f"({operation} {json.dumps(value)})"


class RetainedDarwinDependencyObserver(MacOsMachODependencyObserver):
    """Use the same pinned inspectors and environment as retained selection."""

    def __init__(self, binding, environment, *, toolchain_commands, artifact_files):
        super().__init__(
            xcrun_command=(_XCRUN,),
            toolchain_commands=toolchain_commands,
            artifact_files=artifact_files,
        )
        if any(
            environment.get(key) != value
            for key, value in darwin_toolchain_environment(binding).items()
        ):
            raise ValueError("retained.darwin.inspector-selection-mismatch")
        self._environment = dict(environment)
        self._selection_identity = canonical_identity(
            darwin_toolchain_environment(binding)
        )
        tools = {tool.name: tool.file for tool in binding.tools}
        self._xcrun_file = tools["xcrun"]
        self._dyld_file = tools["dyld_info"]

    def _run_tool(self, tool, arguments):
        if str(tool) == _XCRUN:
            # The live selection guard already resolved this lookup under the
            # action environment. Inspect the resolved, digest-bound image.
            _file(tool, self._xcrun_file.identity, executable=True)
            return self._dyld_file.path
        if str(tool) != self._dyld_file.path:
            raise ValueError("retained.darwin.inspector-path-mismatch")
        _file(tool, self._dyld_file.identity, executable=True)
        try:
            result = run_bounded_process(
                (str(tool), *arguments),
                cwd=None,
                environment=self._environment,
                timeout_seconds=120,
                stdout_limit_bytes=_MAX_TOOL_OUTPUT,
                stderr_limit_bytes=_MAX_TOOL_OUTPUT,
                error_prefix="retained.darwin.inspector",
                terminate_descendants=True,
                trace=False,
            )
        except (BuildError, OSError) as exc:
            raise ValueError("retained.darwin.inspector-failed") from exc
        _file(tool, self._dyld_file.identity, executable=True)
        output = result.stdout + result.stderr
        if len(output) > _MAX_TOOL_OUTPUT:
            raise ValueError("retained.darwin.inspector-output-budget")
        if result.returncode:
            # The Mach-O observer probes possible load paths with -validate_only.
            # An ordinary candidate rejection must let it try the next path.
            raise DependencyObservationError(
                "dependencies.macos-inspector-failed",
                "dyld_info rejected a Mach-O image",
            )
        return output.decode("utf-8")

    def _dyld_fact_key(self, kind, path, binding):
        key = super()._dyld_fact_key(kind, path, binding)
        if key is None:
            return None
        kind, digest, path, image = key
        context = canonical_identity([digest, self._selection_identity.uri]).uri
        return kind, context, path, image


class RetainedDarwinToolchainGuard:
    """One measured worker selection and the kernel exec policy for its actions."""

    def __init__(self, plan, tools, environment, *, writable):
        if sys.platform != "darwin":
            raise ValueError("retained.darwin.native-host-required")
        self.binding = plan.profile.darwin_toolchain
        self._tools = {tool.name: tool for tool in self.binding.tools}
        self._environment = dict(environment)
        self._cwd = writable[0]
        self._writable = writable
        self._generated_images = {}
        scripts = dict(self.binding.script_interpreters)
        self._interpreters = {}
        native = []
        for name, _, _ in plan.profile.tools:
            path = Path(tools[name].executable)
            if name in scripts:
                interpreter = self._tools[scripts[name]]
                first = _stable_file_bytes(path, limit=512).split(b"\n", 1)[0]
                accepted = {(f"#!{interpreter.file.path}").encode()}
                if interpreter.lookup == "path":
                    accepted.add((f"#!/usr/bin/env {interpreter.name}").encode())
                if first not in accepted:
                    raise ValueError(
                        f"retained.darwin.script-interpreter-mismatch: {name}"
                    )
                self._interpreters[str(path)] = interpreter.file.path
            else:
                if not _is_macho(path):
                    raise ValueError(
                        f"retained.darwin.unqualified-action-script: {name}"
                    )
                native.append(str(path))

        self.native_commands = tuple(
            (path,)
            for path in sorted(
                {
                    *native,
                    *(tool.file.path for tool in self.binding.tools),
                }
            )
        )
        self._selection = self._observe(environment)
        self._allowed_tools = {command[0] for command in self.native_commands} - {
            self._tools[name].file.path for name in ("sandbox-exec", "vtool")
        }
        self._policy = self._sandbox_policy(self._allowed_tools, writable)
        self._document = {
            "schema": "literate-ai/retained-darwin-toolchain-observation@1",
            "plan_identity": plan.identity.uri,
            "binding": self.binding.to_dict(),
            "selection": self._selection,
            "environment_identity": canonical_identity(environment).uri,
            "sandbox_profile": self._policy,
        }

    def _sandbox_policy(self, tools, writable, *, sealed=()):
        allow_exec = " ".join(_path_filter(path) for path in sorted(tools))
        sdk = Path(self.binding.sdk_path)
        sdk_files = " ".join(
            _path_filter(sdk / member.path) for member in self.binding.sdk_inputs
        )
        write_paths = " ".join(
            _path_filter(path, operation="subpath") for path in writable
        )
        write_paths += ' (literal "/dev/null")'
        writable_only = f"(deny file-write* (require-not (require-any {write_paths})))"
        # Disallow replacing ancestor directories of a sealed executable as well
        # as writing or renaming the executable itself.
        sealed_parents = {
            parent
            for path in sealed
            for parent in Path(path).parents
            if any(parent.is_relative_to(root) for root in self._writable)
        }
        # Seatbelt inherits these filters across fork and exec. Restrict writes to
        # private work directories and reads of SDK file data to pinned inputs.
        policy = "\n".join(
            (
                "(version 1)",
                "(allow default)",
                "(deny process-exec)",
                f"(allow process-exec {allow_exec})",
                writable_only,
                *(f"(deny file-write* {_path_filter(path)})" for path in sealed),
                *(
                    f"(deny file-write-unlink {_path_filter(path)})"
                    for path in sorted(sealed_parents)
                ),
                "(deny file-read-data (require-all (require-any "
                f"{_path_filter(sdk, operation='subpath')} "
                '(regex #"[.][sS][dD][kK](/|$)")) '
                f"(require-not (require-any {sdk_files}))))",
            )
        )
        if len(policy.encode()) > 64 * 1024:
            raise ValueError("retained.darwin.sandbox-policy-budget")
        return policy

    def _xcrun(self, environment, *arguments):
        try:
            result = run_bounded_process(
                (_XCRUN, "--no-cache", "--sdk", "macosx", *arguments),
                cwd=self._cwd,
                environment=environment,
                timeout_seconds=120,
                stdout_limit_bytes=8192,
                stderr_limit_bytes=8192,
                error_prefix="retained.darwin.xcrun",
                terminate_descendants=True,
                trace=False,
            )
        except (BuildError, OSError) as exc:
            raise ValueError(
                f"retained.darwin.xcrun-selection-failed: {arguments}"
            ) from exc
        value = result.stdout.decode("utf-8").rstrip("\n")
        if result.returncode or not value or any(ord(char) < 32 for char in value):
            raise ValueError(f"retained.darwin.xcrun-selection-failed: {arguments}")
        return value

    def _observe(self, environment):
        binding = self.binding
        if any(
            environment.get(key) != value
            for key, value in darwin_toolchain_environment(binding).items()
        ):
            raise ValueError("retained.darwin.action-selection-mismatch")
        for value in (binding.developer_dir, binding.sdk_path, *binding.search_path):
            path = Path(value)
            if _resolve(path) != path or not path.is_dir():
                raise ValueError(f"retained.darwin.changed-directory: {path}")
        for tool in binding.tools:
            _file(Path(tool.file.path), tool.file.identity, executable=True)
            if any(
                Path(tool.file.path).is_relative_to(path) for path in self._writable
            ):
                raise ValueError(f"retained.darwin.writable-tool: {tool.name}")
        sdk_selection = self._xcrun(environment, "--show-sdk-path")
        version = self._xcrun(environment, "--show-sdk-version")
        if (
            not Path(sdk_selection).is_absolute()
            or _resolve(sdk_selection) != Path(binding.sdk_path)
            or version != binding.sdk_version
        ):
            raise ValueError("retained.darwin.sdk-selection-mismatch")
        for member in binding.sdk_inputs:
            _file(Path(binding.sdk_path) / member.path, member.identity)
        resolutions = {}
        for tool in binding.tools:
            if tool.lookup == "xcrun":
                selected = self._xcrun(environment, "--find", tool.name)
            elif tool.lookup == "path":
                selected = shutil.which(tool.name, path=environment["PATH"])
            else:
                continue
            if (
                not selected
                or not Path(selected).is_absolute()
                or _resolve(selected) != Path(tool.file.path)
            ):
                raise ValueError(
                    f"retained.darwin.tool-selection-mismatch: {tool.name}"
                )
            resolutions[tool.name] = selected
        return {"sdk_path": sdk_selection, "sdk_version": version, "tools": resolutions}

    def require_unchanged(self, environment):
        if (
            dict(environment) != self._environment
            or self._observe(environment) != self._selection
        ):
            raise ValueError("retained.darwin.command-context-changed")
        for members in self._generated_images.values():
            for member in members:
                path = self._cwd / member.path
                _file(path, member.identity, executable=True)
                if path.stat().st_nlink != 1:
                    raise ValueError(f"retained.darwin.changed-file: {path}")

    def _generated(self, action):
        return dict(self.binding.generated_executables).get(action, ())

    def bootstrap_inputs(self, requires):
        return tuple(
            sorted(
                (
                    member
                    for action in requires
                    for member in self._generated_images.get(action, ())
                ),
                key=lambda member: member.path,
            )
        )

    @contextmanager
    def bootstrap_execution(self, inputs):
        """Keep the measured vnode immutable while the action can execute it."""
        with ExitStack() as restore:
            for member in inputs:
                path = self._cwd / member.path
                _file(path, member.identity, executable=True)
                node = path.lstat()
                if node.st_nlink != 1:
                    raise ValueError(f"retained.darwin.changed-file: {path}")
                try:
                    os.chflags(
                        path, node.st_flags | stat.UF_IMMUTABLE, follow_symlinks=False
                    )
                except OSError as exc:
                    raise ValueError(
                        f"retained.darwin.bootstrap-seal-failed: {path}"
                    ) from exc
                restore.callback(os.chflags, path, node.st_flags, follow_symlinks=False)
                _file(path, member.identity, executable=True)
            yield

    def command(self, argv, *, action="", sealed=(), bootstrap_inputs=()):
        interpreter = self._interpreters.get(argv[0])
        entry = (interpreter, *argv) if interpreter is not None else argv
        generated = tuple(str(self._cwd / path) for path in self._generated(action))
        for path in generated:
            if os.path.lexists(path) or Path(path).resolve() != Path(path):
                raise ValueError(f"retained.darwin.generated-path-not-fresh: {path}")
        bootstrap_paths = tuple(
            str(self._cwd / member.path) for member in bootstrap_inputs
        )
        protected = (
            *sealed,
            *(
                str(self._cwd / member.path)
                for members in self._generated_images.values()
                for member in members
            ),
        )
        policy = (
            self._sandbox_policy(
                {*self._allowed_tools, *sealed, *bootstrap_paths},
                self._writable,
                sealed=protected,
            )
            if protected
            else self._policy
        )
        return _SANDBOX, "-p", policy, *entry

    def seal_generated_executables(self, action):
        members = []
        for relative in self._generated(action):
            path = self._cwd / relative
            if (
                _resolve(path) != path
                or not path.is_file()
                or path.stat().st_nlink != 1
                or not os.access(path, os.X_OK)
                or not _is_macho(path)
            ):
                raise ValueError(
                    f"retained.darwin.invalid-generated-executable: {path}"
                )
            members.append(
                RetainedDarwinFile(
                    relative, ContentIdentity.parse_uri(_file_digest(path))
                )
            )
        if members:
            self._generated_images[action] = tuple(members)
        return tuple(members)

    def linked_sdk_versions(self, path, identity):
        """Read the effective SDK stamped by the linker into every Mach-O slice."""
        inspector = self._tools["vtool"].file
        tool = Path(inspector.path)
        _file(path, identity)
        _file(tool, inspector.identity, executable=True)
        try:
            result = run_bounded_process(
                (str(tool), "-show-build", str(path)),
                cwd=self._cwd,
                environment=self._environment,
                timeout_seconds=120,
                stdout_limit_bytes=8192,
                stderr_limit_bytes=8192,
                error_prefix="retained.darwin.sdk-image",
                terminate_descendants=True,
                trace=False,
            )
        except (BuildError, OSError) as exc:
            raise ValueError(
                f"retained.darwin.sdk-image-inspection-failed: {path}"
            ) from exc
        _file(tool, inspector.identity, executable=True)
        _file(path, identity)
        output = result.stdout.decode("utf-8")
        commands = re.split(r"(?m)^Load command \d+\s*$", output)[1:]
        versions = []
        expected = _version_parts(self.binding.sdk_version)
        for command in commands:
            fields = dict(re.findall(r"(?m)^\s*(cmd|platform|sdk) (\S+)\s*$", command))
            if fields.get("cmd") == "LC_BUILD_VERSION":
                valid_platform = fields.get("platform") in {"MACOS", "1"}
            elif fields.get("cmd") == "LC_VERSION_MIN_MACOSX":
                valid_platform = True
            else:
                continue
            version = fields.get("sdk", "")
            if not valid_platform or _version_parts(version) != expected:
                raise ValueError(f"retained.darwin.effective-sdk-mismatch: {path}")
            versions.append(version)
        # vtool prints an architecture label for each slice of a universal file.
        slices = len(re.findall(r"(?m)^.* \(architecture [^)]+\):\s*$", output)) or 1
        if result.returncode or len(versions) != slices or expected is None:
            raise ValueError(f"retained.darwin.effective-sdk-mismatch: {path}")
        return tuple(versions)

    def acceptance_command(self, argv):
        # The independent verifier opens one sealed executable. Its native
        # descendants remain subject to the installed tool allowlist.
        policy = self._sandbox_policy(
            {*self._allowed_tools, argv[0]}, self._writable, sealed=(argv[0],)
        )
        return _SANDBOX, "-p", policy, *argv

    def to_dict(self):
        # Return independent evidence so consumers cannot alter live custody.
        return json.loads(json.dumps(self._document))


def _version_parts(value):
    if re.fullmatch(r"[0-9]+(?:\.[0-9]+){0,2}", value):
        return (value.split(".") + ["0"] * 3)[:3]
    return None
