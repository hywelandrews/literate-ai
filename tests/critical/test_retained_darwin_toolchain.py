"""Contract and selection controls that can run before native qualification."""

import os
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, skipIf
from unittest.mock import call, patch

from literate_ai.adapters import retained_darwin_toolchain as darwin
from literate_ai.adapters.builders._process import BoundedProcessResult
from literate_ai.contracts import ContentIdentity, canonical_identity
from literate_ai.contracts.retained_darwin_toolchain import (
    RetainedDarwinFile,
    RetainedDarwinTool,
    RetainedDarwinToolchain,
)


@skipIf(os.name == "nt", "Darwin toolchain sandbox paths require POSIX")
class RetainedDarwinToolchainTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name).resolve()
        self.developer = root / "Xcode.app/Contents/Developer"
        self.sdk = self.developer / "MacOSX.sdk"
        self.sdk.mkdir(parents=True)
        self.settings = self.sdk / "SDKSettings.json"
        self.settings.write_bytes(b"{}")
        self.bin = self.developer / "bin"
        self.bin.mkdir()
        self.identity = canonical_identity({})
        tools = []
        for name in ("clang", "dyld_info", "make", "python3", "vtool"):
            executable = self.bin / name
            executable.write_bytes(b"\xcf\xfa\xed\xfe")
            executable.chmod(0o755)
            tools.append(
                RetainedDarwinTool(
                    name,
                    RetainedDarwinFile(
                        str(executable), self._file_identity(executable)
                    ),
                    "path" if name == "python3" else "xcrun",
                )
            )
        for name in ("sandbox-exec", "xcrun"):
            tools.append(
                RetainedDarwinTool(
                    name,
                    RetainedDarwinFile(f"/usr/bin/{name}", self.identity),
                    "absolute",
                )
            )
        self.binding = RetainedDarwinToolchain(
            self.identity,
            "host",
            str(self.developer),
            str(self.sdk),
            "15.0",
            (
                RetainedDarwinFile(
                    self.settings.name, self._file_identity(self.settings)
                ),
            ),
            (str(self.bin),),
            tuple(sorted(tools, key=lambda item: item.name)),
            (("build-native", "python3"),),
        )
        script = root / "build-native"
        script.write_bytes(b"#!/usr/bin/env python3\n")
        self.script = script
        self.environment = {
            **darwin.darwin_toolchain_environment(self.binding),
            "HOME": str(root),
        }
        self.plan = SimpleNamespace(
            identity=self.identity,
            profile=SimpleNamespace(
                tools=(("build-native", script.name, self.identity),),
                darwin_toolchain=self.binding,
            ),
        )
        self.resolution = {
            ("--show-sdk-path",): str(self.sdk),
            ("--show-sdk-version",): self.binding.sdk_version,
            **{
                ("--find", tool.name): tool.file.path
                for tool in tools
                if tool.lookup == "xcrun"
            },
        }
        file = darwin._file

        def measure(path, identity, *, executable=False):
            if path.parent != Path("/usr/bin"):
                file(path, identity, executable=executable)

        def probe(argv, *, environment, **kwargs):
            self.assertEqual(
                argv[:4], ("/usr/bin/xcrun", "--no-cache", "--sdk", "macosx")
            )
            self.assertEqual(environment, self.environment)
            return BoundedProcessResult(
                0, self.resolution[argv[4:]].encode() + b"\n", b""
            )

        for override in (
            patch.object(darwin, "sys", SimpleNamespace(platform="darwin")),
            patch.object(darwin, "_file", side_effect=measure),
            patch.object(darwin, "run_bounded_process", side_effect=probe),
        ):
            self.enterContext(override)

    @staticmethod
    def _file_identity(path):
        return ContentIdentity.parse_uri(darwin._file_digest(path))

    def guard(self):
        return darwin.RetainedDarwinToolchainGuard(
            self.plan,
            {"build-native": SimpleNamespace(executable=str(self.script))},
            self.environment,
            writable=(self.script.parent / "objects",),
        )

    def test_binding_round_trip_and_explicit_environment(self):
        self.assertEqual(
            RetainedDarwinToolchain.from_dict(self.binding.to_dict()), self.binding
        )
        with patch.dict("os.environ", {"DEVELOPER_DIR": "/ambient/Xcode"}):
            guard = self.guard()
            guard.require_unchanged(self.environment)
        evidence = guard.to_dict()
        self.assertEqual(evidence["binding"], self.binding.to_dict())
        self.assertEqual(
            evidence["environment_identity"], canonical_identity(self.environment).uri
        )
        argv = guard.command((str(self.script), "build"))
        self.assertEqual(argv[:2], ("/usr/bin/sandbox-exec", "-p"))
        self.assertEqual(
            argv[3:], (str(self.bin / "python3"), str(self.script), "build")
        )
        self.assertIn("(deny process-exec)", argv[2])
        self.assertNotIn(str(self.script), argv[2])
        self.assertNotIn("/usr/bin/true", argv[2])

    def test_native_inspector_uses_the_resolved_image_and_action_environment(self):
        image = self.bin / "dyld_info"
        observer = darwin.RetainedDarwinDependencyObserver(
            self.binding, self.environment, toolchain_commands=(), artifact_files=None
        )
        self.assertEqual(
            observer._run_tool(Path("/usr/bin/xcrun"), ("--find", "dyld_info")),
            str(image),
        )
        with patch.object(
            darwin,
            "run_bounded_process",
            return_value=BoundedProcessResult(0, b"summary", b""),
        ) as inspect:
            self.assertEqual(observer._run_tool(image, ("-summary",)), "summary")
        self.assertEqual(inspect.call_args.args[0], (str(image), "-summary"))
        self.assertEqual(inspect.call_args.kwargs["environment"], self.environment)

        observer._dyld_info = image
        with patch.object(
            darwin,
            "run_bounded_process",
            side_effect=(
                BoundedProcessResult(1, b"", b"file not found"),
                BoundedProcessResult(0, b"", b""),
            ),
        ):
            result = observer._resolve_load_path(
                "@rpath/libExample.dylib",
                loader_dir="/artifact",
                executable_dir="/artifact",
                rpaths=("/first", "/second"),
            )
        self.assertEqual(result, "/second/libExample.dylib")

    def test_refuses_environment_and_xcrun_resolution_drift(self):
        guard = self.guard()
        with self.assertRaisesRegex(ValueError, "command-context-changed"):
            guard.require_unchanged(
                {**self.environment, "DEVELOPER_DIR": "/other/Xcode"}
            )
        self.resolution[("--find", "clang")] = str(self.bin / "make")
        with self.assertRaisesRegex(ValueError, "tool-selection-mismatch"):
            guard.require_unchanged(self.environment)
        self.resolution[("--find", "clang")] = str(self.bin / "clang")
        self.resolution[("--show-sdk-version",)] = "15.1"
        with self.assertRaisesRegex(ValueError, "sdk-selection-mismatch"):
            guard.require_unchanged(self.environment)

    def test_refuses_changed_or_missing_bytes(self):
        guard = self.guard()
        self.settings.write_bytes(b"null")
        with self.assertRaisesRegex(ValueError, "changed-file"):
            guard.require_unchanged(self.environment)
        self.settings.write_bytes(b"{}")
        (self.bin / "python3").unlink()
        with self.assertRaisesRegex(ValueError, "unavailable"):
            guard.require_unchanged(self.environment)

    def test_refuses_script_without_exact_interpreter_binding(self):
        self.script.write_bytes(b"#!/bin/sh\n")
        with self.assertRaisesRegex(ValueError, "script-interpreter-mismatch"):
            self.guard()
        self.plan.profile.darwin_toolchain = replace(
            self.binding, script_interpreters=()
        )
        with self.assertRaisesRegex(ValueError, "unqualified-action-script"):
            self.guard()

    def test_measures_bootstrap_before_admitting_it_to_a_dependent_action(self):
        binding = replace(
            self.binding, generated_executables=(("build", ("bin/bootstrap",)),)
        )
        self.assertEqual(RetainedDarwinToolchain.from_dict(binding.to_dict()), binding)
        self.plan.profile.darwin_toolchain = binding
        guard = self.guard()
        argv = (str(self.script),)
        generated = self.script.parent / "objects/bin/bootstrap"
        self.assertNotIn(str(generated), guard.command(argv, action="tests")[2])
        self.assertNotIn(str(generated), guard.command(argv, action="build")[2])
        generated.parent.mkdir(parents=True)
        generated.write_bytes(b"#!/bin/sh\n")
        generated.chmod(0o755)
        with self.assertRaisesRegex(ValueError, "invalid-generated-executable"):
            guard.seal_generated_executables("build")
        generated.write_bytes(b"\xcf\xfa\xed\xfe")
        self.assertEqual(
            guard.seal_generated_executables("build"),
            (RetainedDarwinFile("bin/bootstrap", self._file_identity(generated)),),
        )
        with self.assertRaisesRegex(ValueError, "generated-path-not-fresh"):
            guard.command(argv, action="build")
        self.assertEqual(guard.bootstrap_inputs(()), ())
        policy = guard.command(
            argv, bootstrap_inputs=guard.bootstrap_inputs(("build",))
        )[2]
        self.assertIn(f'(deny file-write* (literal "{generated}"))', policy)
        self.assertIn(
            f'(deny file-write-unlink (literal "{generated.parent}"))', policy
        )
        generated.write_bytes(b"\xcf\xfa\xed\xfechanged")
        with self.assertRaisesRegex(ValueError, "changed-file"):
            guard.require_unchanged(self.environment)

    def test_refuses_linked_sdk_version_different_from_selected_sdk(self):
        guard = self.guard()
        image = self.bin / "clang"
        identity = self._file_identity(image)
        summary = (
            b"app:\nLoad command 10\n      cmd LC_BUILD_VERSION\n"
            b" platform MACOS\n      sdk 15.0\n"
        )
        with patch.object(darwin, "run_bounded_process") as runner:
            runner.return_value = BoundedProcessResult(0, summary, b"")
            self.assertEqual(guard.linked_sdk_versions(image, identity), ("15.0",))
            runner.return_value = BoundedProcessResult(
                0, summary.replace(b"15.0", b"14.0"), b""
            )
            with self.assertRaisesRegex(ValueError, "effective-sdk-mismatch"):
                guard.linked_sdk_versions(image, identity)

    def test_bootstrap_immutability_is_restored_when_execution_raises(self):
        guard = self.guard()
        member = RetainedDarwinFile("bootstrap", self.identity)
        path = self.script.parent / "objects/bootstrap"
        with (
            patch.object(darwin, "_file"),
            patch.object(
                Path, "lstat", return_value=SimpleNamespace(st_flags=0, st_nlink=1)
            ),
            patch.object(darwin.os, "chflags", create=True) as chflags,
        ):
            with self.assertRaisesRegex(RuntimeError, "command failed"):
                with guard.bootstrap_execution((member,)):
                    chflags.assert_called_once_with(
                        path, darwin.stat.UF_IMMUTABLE, follow_symlinks=False
                    )
                    raise RuntimeError("command failed")
            self.assertEqual(
                chflags.call_args_list,
                [
                    call(path, darwin.stat.UF_IMMUTABLE, follow_symlinks=False),
                    call(path, 0, follow_symlinks=False),
                ],
            )
